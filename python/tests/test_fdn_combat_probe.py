"""Fake v2 coverage of the frozen FDN probe's corpus and witness rules."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import gzip
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from spellbench.arena.config import BotSpec, DeckSpec
from spellbench.arena.schedule import preflight
from spellbench import wire
from spellbench.run_secret import RunSecret
from fake_v2_world import Posed, Scenario
import fake_v2_engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import fdn_combat_probe as probe


def combat(world, mode):
    """An attack group followed by either order-forced or genuinely distinct multiblocks."""
    count = {"distinct": 3, "late_fork": 4}.get(mode, 2)
    attackers = [world.add("Grizzly Bears", owner="p0", zone="battlefield") for _ in range(count)]
    blocker = world.add("Grizzly Bears", owner="p1", zone="battlefield")
    if mode == "distinct":
        world.active_seat = world.priority_seat = "p1"
        land = world.add("Island", owner="p1", zone="hand")
        choice = yield Posed("p1", [{"kind": "pass"}, {"kind": "play_land", "source": {"$obj": land}, "face": 0}])
        if choice == 1:
            world.move(land, "battlefield")
        world.objects[blocker].name = "Spellstutter Sprite"
        world.turn += 1
        world.active_seat = "p0"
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

    def offers(choices, slot, count=2):
        return Posed("p1", [
            {"kind": "declare_block", "blocker": {"$obj": blocker},
             "attacker": {"$obj": a} if a is not None else None}
            for a in choices
        ], substep=(slot, count))

    if mode == "late_fork":
        yield offers(attackers[:1], 0, 3)
        choice = yield offers(attackers[1:], 1, 3)
        yield offers([attackers[2] if choice == 0 else attackers[1]], 2, 3)
        return
    first = yield offers(attackers, 0)
    suffix = [attackers[1] if first == 0 else attackers[0]]
    # The alternate first pick exposes two preferred suffix choices. Declining
    # wins that tie even though the lowest offered id would repeat the old pair.
    if mode == "distinct" and first == 1:
        suffix.extend([None, attackers[2]])
    yield offers(suffix, 1)


def fake_main(mismatch=None):
    modes = ("order", "distinct", "late_fork")
    fake_v2_engine._scenarios = lambda: {
        f"Scenario:{mode}": Scenario(mode, fake_v2_engine.SCORING_DECKLIST, (),
                                     lambda world, mode=mode: combat(world, mode))
        for mode in modes
    }
    def mutate(step, message):
        if step == mismatch and message["response_type"] == "decision":
            message["seat_decision"]["observation"]["players"][0]["life"] += 1
        return message

    return fake_v2_engine.serve(["--flags", "keywords"], mutate=mutate)


SECRET = RunSecret.from_hex("23" * 32)


def panel_config(tmp_path):
    command = [sys.executable, str(probe.ROOT / "python/tools/xmage_verified_entry.py"), "--stack-text",
               "--work", "private", "--db-file", "cards.h2.mv.db", probe.CARD_DATABASE,
               "--manifest-sha256", probe.ENGINE_MANIFEST, "--overlay-build-sha256", probe.OVERLAY_MANIFEST]
    return probe.record_config(command, tmp_path)


@pytest.fixture
def source(tmp_path):
    def load(mode, *, include_game=False):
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
        exchanges = probe._engine_exchanges(transcript)
        return (config, exchanges, game) if include_game else (config, exchanges)
    return load


def test_schedule_pins_and_seat_swaps(tmp_path):
    config = panel_config(tmp_path)
    games = [probe.source_pair(d, p, deck, SECRET)
             for d, deck in enumerate(config.deck_pool) for p in range(12)]
    assert {g.game_index for pair in games for g in pair} == set(range(384))
    assert len({g.game_id for pair in games for g in pair}) == 384
    for deck_index in range(16):
        for pair in range(12):
            expected = (deck_index * 8 + 2 * pair if pair < 4 else
                        128 + (pair - 4) * 32 + deck_index * 2)
            assert [game.game_index for game in games[deck_index * 12 + pair]] == [expected, expected + 1]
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


@pytest.mark.parametrize("work", [[], [""], ["--stack-text"], ["--work=other"]])
def test_record_requires_separate_work_operand(tmp_path, work):
    command = list(panel_config(tmp_path).engine_command)
    index = command.index("--work")
    command[index + 1:index + 2] = work
    with pytest.raises(ValueError, match="frozen panel build pins"):
        probe.record_config(command, tmp_path)


def kit_plan():
    command = [sys.executable, str(probe.ROOT / "python/tools/xmage_kit_entry.py"),
               "--work", "private", "--db-file", "cards.h2.mv.db", probe.CARD_DATABASE,
               "--build-sha256", probe.OVERLAY_MANIFEST, "--engine-sha256", probe.ENGINE_MANIFEST]
    return {"bots": {probe.MCTS: {"name": probe.MCTS, "version": probe.VERSIONS[probe.MCTS],
                                 "type": "subprocess", "command": command}}}


def test_candidate_spec_accepts_pinned_kit_and_builtin():
    plan = kit_plan()
    assert probe.candidate_spec(plan, probe.BASELINE) == probe.HEURISTIC
    assert probe.candidate_spec(plan, probe.MCTS).command == tuple(plan["bots"][probe.MCTS]["command"])


@pytest.mark.parametrize("override", [
    ["--engine-sha256=other"], ["--build-sha256=other"], ["--work=other"], ["--db-file=other"],
    ["--runner-evidence-dir=other"], ["--runner-log", "other"], ["--work-root", "other"],
    ["--cleanup-work", "0"], ["--log-dir", "other"], ["--db-file", "other", probe.CARD_DATABASE],
])
def test_candidate_spec_rejects_pin_and_managed_path_overrides(override):
    plan = kit_plan()
    plan["bots"][probe.MCTS]["command"].extend(override)
    with pytest.raises(ValueError, match="frozen panel build"):
        probe.candidate_spec(plan, probe.MCTS)


def test_candidate_spec_requires_work_operand_and_database_pin():
    for option, offset, new_value in (("--work", 1, "--other"), ("--db-file", 2, "bad digest")):
        plan = kit_plan()
        command = plan["bots"][probe.MCTS]["command"]
        command[command.index(option) + offset] = new_value
        with pytest.raises(ValueError, match="frozen panel build"):
            probe.candidate_spec(plan, probe.MCTS)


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


def test_late_fork_excludes_order_only_completion_even_with_another_witness(source, tmp_path, monkeypatch):
    config, transcript = source("late_fork")
    _, block = probe.original_groups(transcript)
    assert block.witness_slot() == 1
    with probe.EngineProcess(config.engine_command, timeout_s=30) as engine:
        replay = probe.PrefixReplay(engine, transcript, config.time_control)
        fork_step = block.first_step + 1
        for step in range(fork_step):
            replay.take_recorded(step, replay.original(step))
        fork = replay.original(fork_step)
        alternative = probe.combat_pair(fork["candidates"][2]["semantic"])
        assert alternative not in block.pairs
        replay.take(fork, 2)
        replay.take(replay.validator.check(replay.response), 0)
        assert replay.response.result.classification == "natural"

    picks = []
    take = probe.PrefixReplay.take

    def trace(replay, sd, candidate_id):
        if probe.combat_kind(sd) == probe.BLOCK:
            picks.append(candidate_id)
        take(replay, sd, candidate_id)

    monkeypatch.setattr(probe.PrefixReplay, "take", trace)
    assert not probe.explicit_witness(config, transcript, block, 1, tmp_path / "witness")
    assert picks == [0, 1, 0]


def test_original_groups_skip_unanswered_tail_of_host_adjudicated_game(source):
    _, transcript = source("order")
    attack, block = probe.original_groups(transcript)
    assert list(probe.original_groups(transcript[:-1])) == [attack]
    assert list(probe.original_groups(transcript[:block.first_step + 2])) == [attack]
    assert list(probe.original_groups(transcript[:2])) == []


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
    capped = probe.DeckSelection()
    capped.counts[probe.ATTACK] = probe.QUOTA
    own_block = varied(b, 11, 24, "p0")
    assert [g for g, _ in capped.choose([a, own_block], "deck", 0, lambda _: True)] == [own_block]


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


def fake_agent(mode, work):
    """A kit-like subprocess with singleton history and durable Front evidence."""
    root = Path(os.environ["KIT_LOG_DIR"])
    if mode == "refuse_before_front" or (mode == "refuse_first" and root.parent.name == "0"):
        print("XMage kit launch refused: setup before Front", file=sys.stderr, flush=True)
        return 2
    detail = {}
    names = {}
    with (root / "requests.jsonl").open("x", encoding="utf-8") as requests:
        while line := wire.read_line(sys.stdin.buffer):
            req = wire.strict_json_loads(line)
            response = {"protocol": req["protocol"], "request_id": req["request_id"], "response_type": "ack"}
            event = req["request_type"]
            requests.write(json.dumps(req) + "\n")
            if event == "hello":
                response |= {"response_type": "hello_ok", "protocol_minor": 0,
                             "bot": {"name": probe.MCTS, "version": probe.VERSIONS[probe.MCTS]}, "requires": {}}
            elif event == "game_start":
                detail = {"game_id": req["game_id"], "seat": req["seat"]}
                directory = root / "agent-private"
                directory.mkdir()
                log = (root / f"{req['game_id']}-{req['seat']}.jsonl" if mode == "legacy"
                       else directory / "front.jsonl")
                (directory / "runner-stderr.log").touch()
                if mode != "missing":
                    log.write_text(json.dumps({"event": "game_start", **detail}) + "\n", encoding="utf-8")
                if mode in ("marker", "unreadable", "unmatched"):
                    target = directory if mode != "unmatched" else root
                    (target / "runner-refusal-1.json").write_bytes(
                        b'{"event":"runner_start_refused"}' if mode != "unreadable" else b'\xFF')
                if mode == "stderr":
                    print("XMage kit launch refused: bad pinned setup", file=sys.stderr)
                if mode == "runner_stderr":
                    (directory / "runner-stderr.log").write_text("XMage kit launch refused: bad pinned setup")
                if mode in ("abrupt_exit", "leak_on_success"):
                    private = work / "kit-agent-abandoned"
                    private.mkdir(parents=True)
                    (private / "db").write_text("private test copy")
            elif event == "choose":
                sd = req["decision"]
                for player in sd["observation"]["players"]:
                    for obj in player["battlefield"]:
                        names.setdefault(obj["object_id"], obj["card_name"])
                if probe.combat_kind(sd) == "play_land":
                    assert len(sd["candidates"]) == 1 and sd["candidates"][0]["candidate_id"] == 0
                    index, tag, cap = (99 if mode == "seat_then_entry_hash" else 0), "bot", None
                else:
                    original = sd["candidates"][0]["semantic"]["blocker"]["object_id"]
                    assert names[original] == "Grizzly Bears"
                    substep = sd["group"]["substep_index"]
                    index, tag, cap = ((1, "wrapper", "deadline_interrupt") if substep == 0
                                       else (2, "cap", "runner_killed"))
                    if mode == "interrupted" and substep == 0:
                        tag = "bot"
                    if mode == "seat_failure" and substep == 1:
                        index = 99
                    if mode == "abrupt_exit" and substep == 1:
                        if os.name == "nt":
                            subprocess.Popen([sys._base_executable, "-c", "from time import sleep; sleep(30)"],
                                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL)
                        os._exit(3)
                if log.exists() and (mode != "missing_row" or cap != "runner_killed"):
                    with log.open("a", encoding="utf-8") as stream:
                        stream.write(json.dumps({"event": "decision", **detail, "seat_step": sd["seat_step"],
                                                 "cap": cap}) + "\n")
                response |= {"response_type": "choice", "selection": {"candidate_id": index},
                             "x_kit": {"tag": tag, "path": "combat_anchor"}}
            sys.stdout.buffer.write(wire.canonical_json_line(response))
            sys.stdout.buffer.flush()
    return 0


@pytest.fixture
def query_case(source, tmp_path):
    config, exchanges, game = source("distinct", include_game=True)
    _, block = probe.original_groups(exchanges)
    group = {"game_index": 6, "deck_index": 0, "seat": "p1", "kind": probe.BLOCK,
             "group_id": block.entry["group"]["group_id"], "first_step": block.first_step,
             "group_entry_sha256": probe.canonical_sha(block.decisions[0])}
    corpus = {"groups": [group], "records": {"6": {
        "transcript": game.transcript.relative_to(tmp_path).as_posix(), "starts": game.starts,
        "sha256": probe.engine_records.sha(game.transcript),
    }}}
    return config, corpus, block


PINS = {"probe_sha256": "corpus pin", "query_plan_sha256": "plan pin"}


def invoke_query(config, corpus, mode, directory):
    bot = BotSpec(probe.MCTS, probe.VERSIONS[probe.MCTS], "subprocess",
                  command=(sys.executable, str(Path(__file__).resolve()), "--probe-agent", mode, "--work", "private"))
    out = directory / "run"
    return probe.query(config, bot, corpus, directory / "PROBE-SET.json", out, pins=PINS)


@pytest.mark.parametrize("mode", ["ok", "legacy", "interrupted"])
def test_query_replays_renamed_history_and_steps_coupled_choices(query_case, tmp_path, mode):
    config, corpus, block = query_case
    assert invoke_query(config, corpus, mode, tmp_path) == 0
    out = tmp_path / "run"
    answer = probe.read_json(out / "answers" / f"{probe.MCTS}.jsonl")
    assert answer["status"] == "ok"
    assert answer["wire_tags"] == ({"cap": 1} if mode == "interrupted" else {"cap": 1, "wrapper": 1})
    assert answer["watchdog"] == {"deadline_interrupt": 1, "runner_killed": 1}
    assert {tuple(pair) for pair in answer["pairs"]} != block.pairs
    assert len(answer["pairs"]) == 2
    session = out / "sessions" / probe.MCTS / "0" / "evidence"
    requests = [json.loads(line) for line in (session / "requests.jsonl").read_text().splitlines()]
    assert requests[1]["agent_seed"] == SECRET.agent_seed(6, "p1")
    choices = [request for request in requests if request["request_type"] == "choose"]
    assert [r["decision"]["seat_step"] for r in choices] == [0, 1, 2]
    assert all(r["clock"] == probe.PROBE_CLOCK.to_json() for r in choices)
    assert probe.combat_kind(choices[0]["decision"]) == "play_land"
    assert requests[-1]["request_type"] == "game_over"


@pytest.mark.parametrize("mode", [
    "marker", "unreadable", "stderr", "runner_stderr", "refuse_before_front", "prefix_hash", "entry_hash",
    "seat_then_entry_hash",
])
def test_query_integrity_fault_invalidates_run_and_score(query_case, tmp_path, mode):
    config, corpus, _ = query_case
    if mode == "prefix_hash":
        config = replace(config, engine_command=(*config.engine_command, "0"))
    if mode.endswith("entry_hash"):
        corpus["groups"][0]["group_entry_sha256"] = "bad hash"
    error = probe.ReplayMismatch if mode.endswith("hash") else probe.RunnerRefusal
    with pytest.raises(error):
        invoke_query(config, corpus, mode, tmp_path)
    out = tmp_path / "run"
    invalid = probe.read_json(out / "INVALID.json")
    assert error.__name__ in invalid["error"] and invalid["group_index"] == 0
    if mode == "refuse_before_front":
        assert not list((out / "sessions" / probe.MCTS / "0" / "evidence").rglob("*.jsonl"))
    with pytest.raises(ValueError, match="probe run is invalid"):
        probe.score(corpus, out, pins=PINS, stage1={}, stage1_sha256="test", gate="host_hour")


def test_failed_seat_cleanup_removes_only_owned_work(query_case, tmp_path):
    config, corpus, _ = query_case
    assert invoke_query(config, corpus, "abrupt_exit", tmp_path) == 0
    out = tmp_path / "run"
    answer = probe.read_json(out / "answers" / f"{probe.MCTS}.jsonl")
    assert (answer["status"], answer["failure"], answer["pairs"]) == ("seat_failure", "transport_error", None)
    session = out / "sessions" / probe.MCTS / "0"
    assert not (session / "agent-work").exists()
    assert (session / "evidence" / "agent-private" / "front.jsonl").is_file()
    assert not (out / "INVALID.json").exists()


def test_successful_seat_with_leaked_work_still_invalidates_run(query_case, tmp_path):
    config, corpus, _ = query_case
    with pytest.raises(ValueError, match="working database remains"):
        invoke_query(config, corpus, "leak_on_success", tmp_path)
    assert (tmp_path / "run" / "INVALID.json").is_file()


def test_heuristic_builtin_queries_original_combat_groups(query_case, tmp_path):
    config, corpus, block = query_case
    out = tmp_path / "run"
    assert probe.query(config, probe.HEURISTIC, corpus, tmp_path / "PROBE-SET.json", out, pins=PINS) == 0
    row = probe.read_json(out / "answers" / "heuristic.jsonl")
    assert row["status"] == "ok"
    assert {tuple(pair) for pair in row["pairs"]} == block.pairs
    assert row["wire_tags"] == {} and row["watchdog"] is None


@pytest.mark.parametrize("mode, error", [("entry_hash", probe.ReplayMismatch), ("refuse_first", probe.RunnerRefusal)])
def test_concurrent_query_cancels_later_groups_on_first_integrity_fault(query_case, tmp_path, monkeypatch, mode, error):
    config, corpus, _ = query_case
    (group,) = corpus["groups"]
    corpus["groups"] = [dict(group) for _ in range(2 * probe.WORKERS)]
    if mode == "entry_hash":
        corpus["groups"][0]["group_entry_sha256"] = "bad"
    query_session = probe.query_session

    def hold_other_sessions(config, bot, group, record, corpus_dir, session, cancelled):
        result = query_session(config, bot, group, record, corpus_dir, session, cancelled)
        # Model in-flight sessions whose results cannot race ahead of the fault.
        if session.name != "0":
            assert cancelled.wait(20)
        return result

    monkeypatch.setattr(probe, "query_session", hold_other_sessions)
    with pytest.raises(error):
        invoke_query(config, corpus, mode, tmp_path)
    out = tmp_path / "run"
    assert probe.read_json(out / "INVALID.json")["group_index"] == 0
    assert not list((out / "answers").glob("*.jsonl"))
    started = {int(path.name) for path in (out / "sessions" / probe.MCTS).iterdir()}
    assert 0 in started and started <= set(range(probe.WORKERS))


@pytest.mark.parametrize("mode", ["missing", "missing_row", "unmatched", "seat_failure"])
def test_query_distinguishes_incomplete_evidence_from_seat_failure(query_case, tmp_path, mode, monkeypatch):
    config, corpus, _ = query_case
    assert invoke_query(config, corpus, mode, tmp_path) == (mode != "seat_failure")
    out = tmp_path / "run"
    monkeypatch.setattr(probe, "ROSTER", (probe.MCTS, probe.BASELINE))
    if mode != "seat_failure":
        with pytest.raises(ValueError, match="incomplete or invalid session evidence"):
            probe.read_answers(out, corpus, PINS)
    else:
        row = probe.read_json(out / "answers" / f"{probe.MCTS}.jsonl")
        assert (row["status"], row["failure"], row["pairs"]) == ("seat_failure", "invalid_selection", None)
    assert not (out / "INVALID.json").exists()


def test_full_score_binds_answers_and_counts_disagreement(tmp_path):
    groups = [{"deck_index": deck, "kind": kind}
              for deck in range(16) for kind in probe.KINDS for _ in range(8)]
    corpus = {"groups": groups}
    directory = tmp_path / "answers"
    directory.mkdir()
    mad = "kit-mad-k"
    for bot in probe.ROSTER:
        rows = [{**PINS, "bot": bot, "group_index": i,
                 "status": "seat_failure" if bot == "xmage-mad7-fair-s4" and i == 1 else "ok",
                 "pairs": [["b", "a"]] if (bot == probe.MCTS and i < 39 or bot == mad and 39 <= i < 78) else [],
                 "wire_tags": {"wrapper": 1, "cap": 2} if i == 1 else {},
                 "watchdog": {"deadline_interrupt": 1} if i == 1 else {}}
                for i in range(256)]
        path = directory / f"{bot}.jsonl"
        path.write_bytes(b"".join(wire.canonical_json_line(row) for row in rows))
        probe.engine_records.put(path.with_suffix(".json"), {**PINS, "bot": bot, "sha256": probe.engine_records.sha(path)})
    stage1 = {**PINS, "candidates": {bot: {"natural": 32, "violations": 0, "wall_ms": 100}
                                    for bot in probe.VERSIONS}}
    assert probe.score(corpus, tmp_path, pins=PINS, stage1=stage1,
                       stage1_sha256="test", gate="host_hour") == [probe.MCTS, mad]
    selection = probe.read_json(tmp_path / "SELECTION.json")
    assert selection["distances"][probe.MCTS][mad]["m"] == 78
    assert selection["distances"][probe.MCTS][probe.BASELINE]["m"] == 39
    assert selection["distances"][mad]["xmage-mad7-fair-s4"] is None
    assert selection["probe_evidence"][probe.MCTS] == {"wire_tags": {"wrapper": 1, "cap": 2},
                                                       "watchdog": {"deadline_interrupt": 1}, "seat_failures": 0}
    (directory / f"{mad}.jsonl").write_text("tampered")
    with pytest.raises(ValueError, match="input changed"):
        probe.read_answers(tmp_path, corpus, PINS)


def test_block_order_does_not_change_disagreement():
    groups = [{"deck_index": 0, "kind": probe.BLOCK}]
    pairs = [["B", "A0"], ["B", "A1"]]
    assert probe.disagreement(groups, [pairs], [pairs[::-1]], 1, 20)["m"] == 0
    assert probe.disagreement(groups, [pairs], [pairs[:1]], 1, 20)["block"] == 1


def test_corpus_pin_refuses_tampered_file(tmp_path):
    path = tmp_path / "PROBE-SET.json"
    path.write_text('{"corpus":"original"}')
    digest = probe.engine_records.sha(path)
    path.write_text('{"corpus":"altered"}')
    with pytest.raises(ValueError, match="input changed"):
        probe.read_corpus(path, digest)


def test_threshold_and_score_blind_tie_breaks():
    mad, second, third = "kit-mad-k", "xmage-mad7-fair-s4", "xmage-mad7-fair-s5"
    choices = (mad, second, third, probe.MCTS)
    stages = {bot: {"wall_ms": 100, "wall_ms_16": 11, "natural": 32, "violations": 0, "score": 1}
              for bot in choices}
    stages[second]["score"] = 32
    names = (*choices, probe.BASELINE)
    distances = {a: {b: {"m": 38} for b in names} for a in names}

    def distance(a, b, m):
        distances[a][b] = distances[b][a] = {"m": m}

    def finalists(gate="host_hour"):
        return probe.select_finalists(distances, stages, gate, gnn_wall_ms_16=10)[0]

    assert finalists() == []
    distance(probe.MCTS, probe.BASELINE, 39)
    distance(mad, probe.BASELINE, 40)
    distance(second, probe.BASELINE, 40)
    distance(third, probe.BASELINE, 42)
    assert finalists() == [probe.MCTS]
    for bot in (mad, second, third):
        distance(probe.MCTS, bot, 39)
    assert finalists() == [probe.MCTS, third]
    stages[third]["wall_ms"] += 1
    assert finalists() == [probe.MCTS, mad]
    stages[probe.MCTS]["wall_ms_16"] = 12
    assert finalists("gnn_relative") == [third]
    for a, b in ((mad, second), (mad, third), (second, third)):
        distance(a, b, 40)
    assert finalists("gnn_relative") == [mad, second]
    stages[third]["wall_ms"] -= 1
    assert finalists("gnn_relative") == [third, mad]


@pytest.mark.parametrize("wall_ms,natural,violations,expected", [
    (7_200_000, 32, 0, True), (7_200_001, 32, 0, False), (7_200_000, 31, 0, False),
    (7_200_000, 32, 1, False),
])
def test_stage1_cost_and_reliability_boundaries(wall_ms, natural, violations, expected):
    bot = "kit-mad-k"
    stage1 = {bot: {"wall_ms": wall_ms, "natural": natural, "violations": violations}}
    finalists, checks = probe.select_finalists({bot: {probe.BASELINE: {"m": 39}}}, stage1, "host_hour")
    assert finalists == ([bot] if expected else [])
    assert checks[bot]["throughput"] is (wall_ms == 7_200_000)
    assert checks[bot]["reliability"] is (natural == 32 and violations == 0)


def test_pair_tie_break_prefers_larger_minimum_even_against_larger_maximum():
    a, b, c, d = ("kit-mad-k", "xmage-mad7-fair-s4", "xmage-mad7-fair-s5", "xmage-mad7-fair-s6")
    stage1 = {bot: {"wall_ms": 100, "natural": 32, "violations": 0} for bot in (a, b, c, d)}
    distances = {bot: {other: {"m": 38} for other in stage1} for bot in stage1}
    for bot, m in zip(stage1, (51, 47, 100, 46), strict=True):
        distances[bot][probe.BASELINE] = {"m": m}
    distances[a][b] = distances[b][a] = distances[c][d] = distances[d][c] = {"m": 40}
    assert probe.select_finalists(distances, stage1, "host_hour")[0] == [a, b]


if __name__ == "__main__":
    if sys.argv[1:2] == ["--probe-agent"]:
        raise SystemExit(fake_agent(sys.argv[2], Path(sys.argv[4])))
    raise SystemExit(fake_main(int(sys.argv[1]) if len(sys.argv) > 1 else None))
