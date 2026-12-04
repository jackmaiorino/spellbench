"""Fake v2 coverage of the frozen FDN probe's corpus and witness rules."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import gzip
import shutil
import sys
from pathlib import Path

import pytest

from spellbench.arena.config import DeckSpec
from spellbench.arena.schedule import preflight
from spellbench import wire
from spellbench.run_secret import RunSecret
from fake_v2_world import Posed, Scenario
import fake_v2_engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import fdn_combat_probe as probe


def combat(world, mode):
    """An attack group followed by either order-forced or genuinely distinct multiblocks."""
    count = 3 if mode == "distinct" else 2
    attackers = [world.add("Grizzly Bears", owner="p0", zone="battlefield") for _ in range(count)]
    blocker = world.add("Grizzly Bears", owner="p1", zone="battlefield")
    world.phase_step, world.priority_seat = "declare_attackers", None
    for i, creature in enumerate(attackers):
        defender = {"player": "p1"}
        targets = [None, defender] if mode == "distinct" else [defender]
        attack = yield Posed("p0", [
            {"kind": "declare_attack", "attacker": {"$obj": creature}, "defender": target}
            for target in targets
        ], substep=(i, count))
        world.objects[creature].attack_target = targets[attack]

    world.phase_step = "declare_blockers"

    def offers(choices, slot):
        return Posed("p1", [
            {"kind": "declare_block", "blocker": {"$obj": blocker},
             "attacker": {"$obj": a} if a is not None else None}
            for a in choices
        ], substep=(slot, 2))

    first = yield offers(attackers, 0)
    suffix = [attackers[1] if first == 0 else attackers[0]]
    # The alternate first pick exposes two preferred suffix choices. Declining
    # wins that tie even though the lowest offered id would repeat the old pair.
    if mode == "distinct" and first == 1:
        suffix.extend([None, attackers[2]])
    yield offers(suffix, 1)


def fake_main():
    modes = ("order", "distinct")
    fake_v2_engine._scenarios = lambda: {
        f"Scenario:{mode}": Scenario(mode, fake_v2_engine.SCORING_DECKLIST, (),
                                     lambda world, mode=mode: combat(world, mode))
        for mode in modes
    }
    return fake_v2_engine.serve(["--flags", "keywords"])


SECRET = RunSecret.from_hex("23" * 32)


def panel_config(tmp_path):
    command = [sys.executable, str(probe.ROOT / "python/tools/xmage_verified_entry.py"), "--stack-text",
               "--work", "private", "--db-file", "cards.h2.mv.db", probe.CARD_DATABASE,
               "--manifest-sha256", probe.ENGINE_MANIFEST, "--overlay-build-sha256", probe.OVERLAY_MANIFEST]
    return probe.record_config(command, tmp_path)


@pytest.fixture
def source(tmp_path):
    def load(mode):
        deck = DeckSpec(catalog_id=f"Scenario:{mode}")
        config = replace(panel_config(tmp_path), format="pauper-bo1", deck_pool=(deck,),
                         engine_command=(sys.executable, str(Path(__file__).resolve())), workers=1)
        setup = preflight(config, SECRET)
        game = probe.record_game(probe.source_pair(0, 3, deck, SECRET)[0], config=config,
                                 setup=setup, secret=SECRET, out=tmp_path)
        assert game.result.classification == "natural", game.result
        assert game.violation is None
        assert game.starts["p1"]["agent_seed"] == SECRET.agent_seed(6, "p1")
        transcript = tmp_path / "example.jsonl"
        with gzip.open(game.transcript, "rb") as src, transcript.open("wb") as dst:
            shutil.copyfileobj(src, dst)
        return config, probe._engine_exchanges(transcript)
    return load


def test_schedule_pins_and_seat_swaps(tmp_path):
    config = panel_config(tmp_path)
    games = [probe.source_pair(d, p, deck, SECRET)
             for d, deck in enumerate(config.deck_pool) for p in range(12)]
    assert {g.game_index for pair in games for g in pair} == set(range(384))
    assert len({g.game_id for pair in games for g in pair}) == 384
    for left, right in games:
        bots = ["heuristic", "heuristic" if left.pair_index == 3 else "uniform"]
        assert [bot.name for _, bot in left.seat_specs] == bots
        assert [bot.name for _, bot in right.seat_specs] == bots[::-1]
        assert left.decks == right.decks
    assert config.time_control.bank_ms == 3_600_000
    assert config.time_control.max_decision_ms == 600_000
    assert probe.UNIFORM.seed == 11
    with pytest.raises(ValueError, match="frozen panel build pins"):
        probe.record_config([sys.executable, "wrong.py"], tmp_path)


@pytest.mark.parametrize(("mode", "attack_slot", "eligible"), [("order", None, False), ("distinct", -1, True)])
def test_witness_requires_distinct_final_sets(source, tmp_path, monkeypatch, mode, attack_slot, eligible):
    config, transcript = source(mode)
    attack, block = probe.original_groups(transcript)
    assert attack.witness_slot() == attack_slot
    assert block.witness_slot() == 0
    assert len(block.pairs) == 2
    picks = []
    take = probe.PrefixReplay.take

    def trace(replay, sd, candidate_id):
        if probe.combat_kind(sd) == probe.BLOCK:
            picks.append(candidate_id)
        take(replay, sd, candidate_id)

    monkeypatch.setattr(probe.PrefixReplay, "take", trace)
    assert probe.explicit_witness(config, transcript, block, 0, tmp_path / "witness") is eligible
    assert picks == ([1, 1] if eligible else [1, 0])


def test_original_hash_mismatch_stops_witness(source, tmp_path):
    config, transcript = source("order")
    _, block = probe.original_groups(transcript)
    transcript[1][3]["seat_decision"]["observation"]["players"][0]["life"] += 1
    with pytest.raises(probe.ReplayMismatch, match="step 0"):
        probe.explicit_witness(config, transcript, block, 0, tmp_path / "witness")


def test_projection_preserves_counters_and_ignores_ids(source):
    _, transcript = source("order")
    original = next(probe.original_groups(transcript)).entry
    changed = deepcopy(original)
    own = changed["observation"]["players"][0]
    own["battlefield"].reverse()
    for obj in own["battlefield"]:
        obj["object_id"] = "other"
    assert probe.projection("deck", changed) == probe.projection("deck", original)
    permanent = own["battlefield"][0]["permanent"]
    permanent["counters"] = {"+1/+1": 1}
    one_counter = probe.projection("deck", changed)
    permanent["counters"]["+1/+1"] = 2
    assert probe.projection("deck", changed) != one_counter


def test_deck_selection_median_dedup_and_seat_fallback(source):
    _, transcript = source("distinct")
    a, b = probe.original_groups(transcript)

    def varied(group, step, life, seat=None):
        candidate = replace(group, first_step=step, decisions=deepcopy(group.decisions))
        sd = candidate.entry
        sd["observation"]["players"][0]["life"] = life
        if seat is not None:
            sd["acting_seat"] = seat
            for player in sd["observation"]["players"]:
                player["seat"] = "p1" if player["seat"] == "p0" else "p0"
            sd["observation"]["active_seat"] = "p1"
        return candidate

    groups = [varied(a, i, 20 + i) for i in range(4)] + [b, varied(a, 10, 24, "p1"), varied(b, 11, 24, "p0")]
    chosen = probe.DeckSelection()
    take = lambda pair: [g.first_step for g, _ in chosen.choose(groups, "deck", pair, lambda _: True)]
    assert take(0) == [1, b.first_step]
    assert take(1) == [10, 11]
    assert take(0) == [2]
    assert take(0) == [0]
    assert take(0) == [3]
    assert take(0) == []


@pytest.mark.parametrize("component", ["benchmarks", "BENCHMARKS", "snapshots"])
def test_artifact_paths_reject_benchmark_and_snapshot_stores(tmp_path, component):
    with pytest.raises(ValueError, match="outside"):
        probe.artifact_directory(tmp_path / component / "probe")


def corpus_game(world, *, forced):
    world.life["p0"] = 20 + int.from_bytes(world._game_secret[:3], "big")
    attacker = world.add("Grizzly Bears", owner="p0", zone="battlefield")
    blocker = world.add("Grizzly Bears", owner="p1", zone="battlefield")
    world.phase_step, world.priority_seat = "declare_attackers", None
    defender = {"player": "p1"}
    yield Posed("p0", [{"kind": "declare_attack", "attacker": {"$obj": attacker}, "defender": target}
                       for target in [defender, None]])
    world.objects[attacker].attack_target = defender
    world.phase_step = "declare_blockers"
    yield Posed("p1", [{"kind": "declare_block", "blocker": {"$obj": blocker}, "attacker": target}
                       for target in ([None] if forced else [None, {"$obj": attacker}])])


class FakePeer:
    def __init__(self, command, *, timeout_s):
        args = ["--flags", "keywords"]
        self.engine = fake_v2_engine._Engine(fake_v2_engine._parser().parse_args(args), args, None)

    def write_line(self, payload):
        self.response = self.engine.handle(payload)

    def read_line(self):
        return self.response

    def set_timeout(self, seconds):
        pass

    def close(self):
        pass


@pytest.mark.parametrize("forced", [False, True])
def test_corpus_completion_or_frozen_overflow_stop(tmp_path, monkeypatch, forced):
    catalog = {
        f"Scenario:deck-{d}": Scenario(f"deck-{d}", fake_v2_engine.SCORING_DECKLIST, (),
                                     lambda world: corpus_game(world, forced=forced))
        for d in range(16)
    }
    monkeypatch.setattr(fake_v2_engine, "_scenarios", lambda: catalog)
    monkeypatch.setattr(wire, "SubprocessPeer", FakePeer)
    config = replace(panel_config(tmp_path), format="pauper-bo1",
                     deck_pool=tuple(DeckSpec(catalog_id=key) for key in catalog),
                     engine_command=("fake",), workers=1)
    out = tmp_path / "corpus"
    if forced:
        with pytest.raises(ValueError, match="incomplete probe corpus after 8 overflow pairs"):
            probe.record_corpus(config, SECRET, out, plan_sha256="fake plan")
        incomplete = probe.read_json(out / "INCOMPLETE.json")
        assert set(map(int, incomplete["records"])) == set(range(128)) | {
            128 + q * 32 + slot for q in range(8) for slot in range(2)}
        assert incomplete["counts"] == {probe.ATTACK: 8, probe.BLOCK: 0}
        assert not (out / "PROBE-SET.json").exists()
    else:
        digest = probe.record_corpus(config, SECRET, out, plan_sha256="fake plan")
        path = out / "PROBE-SET.json"
        manifest = probe.read_json(path)
        assert probe.engine_records.sha(path) == digest
        assert len(manifest["groups"]) == 256 and len(manifest["records"]) == 128
        assert len({(group["game_index"], group["seat"]) for group in manifest["groups"]}) == 256
        for record in manifest["records"].values():
            assert probe.engine_records.sha(out / record["transcript"]) == record["sha256"]


if __name__ == "__main__":
    raise SystemExit(fake_main())
