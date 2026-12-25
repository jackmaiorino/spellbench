"""pauper-ladder-v3: every ordered deck pairing on the ladder, the information-set export blocks, deferred
entrants, no per-deck ratings, and a definition that ``bench prepare`` reproduces."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from arena_helpers import TEST_RUN_SECRET, builtin, leaderboard, make_config, roomy_machine, run
from spellbench.arena import cli, manifest, snapshot, store
from spellbench.arena.config import TournamentConfig, TournamentError
from spellbench.arena.leaderboard import NO_DECK_SLICES_NOTE
from spellbench.arena.schedule import schedule
from spellbench.arena.validate import validate_tournament_dir
from spellbench.bench import definition, panel
from spellbench.site import render
from test_ladder import completed, copied, ladder_value  # noqa: F401 - completed is a fixture
from test_panel import play, write_definition
from test_site_render import BENCH

REPO = Path(__file__).resolve().parents[2]
BOARD = REPO / "benchmarks" / "pauper-ladder-v3"
SEARCH_ENTRANT = "oh2-r2s1-b512-s4a-16k-k4"
POLICY_ENTRANT = "fmw120b-q3c-u0165248"
MAGEZERO = "magezero-policy"
BASILISK5 = "fmw120b-q3c-d1-l1-u1347680"
BASILISK5_SEARCH = BASILISK5 + "-paired-64k"
GORGE_GEN2 = "gorge-td92-400p-gen2"
RUNGS = ["uniform", "heuristic", "c12", "gorge-ar8", "g115", "oh2-r2s1-b512", "oh2-r2s1-b512-argmax"]
MAGEZERO_RUNGS = ["c12", "gorge-ar8", "g115"]  # near the author's own unrated results


# ---------------- the committed board ----------------


def test_the_board_plays_every_ordered_pairing_in_every_block() -> None:
    benchmark = definition.load_benchmark(BOARD)
    assert benchmark.pairing == "all_pairs" and list(benchmark.opponent_panel) == RUNGS
    # The plain adapter: the information-set exporter halts on a token in a hand, which off-mirror games reach.
    assert benchmark.extensions == ("x_kernel_flat_v4", "x_public_history_v1")
    assert benchmark.engine_command[1] == "${MTG_KERNEL_V2_ENGINE}"
    assert len(benchmark.deck_pool) == 8 and benchmark.evaluation_version == "pauper-ladder-v3.0.0"
    board = panel.full_config(benchmark)
    # Fifteen rung blocks (seven rungs, band 3) and three for each of the seven entrants: 36 blocks of 64 pairs.
    played = {frozenset(pair) for pair in board.matchups}
    rungs = {frozenset((a, RUNGS[j])) for i, a in enumerate(RUNGS) for j in range(i + 1, min(len(RUNGS), i + 4))}
    assert len(rungs) == 15 and rungs <= played and len(played) == 36  # each rung against the three above it
    export_bots = (SEARCH_ENTRANT, BASILISK5_SEARCH)
    entrants = {**dict.fromkeys(("chains-a-c4-u1048576", POLICY_ENTRANT, BASILISK5, GORGE_GEN2, *export_bots), RUNGS[-3:]),
                MAGEZERO: MAGEZERO_RUNGS}
    assert played - rungs == {frozenset((entrant, rung)) for entrant, met in entrants.items() for rung in met}
    # Each form schedules its own blocks only: 30 without the export, 6 with it.
    base, export = board.as_form("base"), board.as_form("export")
    assert {frozenset(pair) for pair in export.matchups} == {
        frozenset((bot, rung)) for bot in export_bots for rung in RUNGS[-3:]}
    assert {frozenset(pair) for pair in base.matchups} == played - {frozenset(pair) for pair in export.matchups}
    # Only entrants that use the information-set export belong to the export form.
    assert [bot.name for bot in base.bots] == [*RUNGS, "chains-a-c4-u1048576", POLICY_ENTRANT, MAGEZERO, BASILISK5, GORGE_GEN2]
    assert [bot.name for bot in export.bots] == [*RUNGS, *export_bots]
    assert set(base.ladder.entrants) == {"chains-a-c4-u1048576", POLICY_ENTRANT, MAGEZERO, BASILISK5, GORGE_GEN2}
    assert set(export.ladder.entrants) == set(export_bots)
    assert base.engine_command[1] == "${MTG_KERNEL_V2_ENGINE}" and "x_kernel_infoset_v1" not in base.extensions
    assert export.engine_command[1] == "${MTG_KERNEL_V2_INFOSET_ENGINE}" and "x_kernel_infoset_v1" in export.extensions
    for config, blocks in ((base, 30), (export, 6)):
        games = schedule(config, TEST_RUN_SECRET)
        assert len(games) == blocks * 128
        # An entrant that needs the export sits in every game of the export form and in none of the base form.
        assert {any(spec.name in export_bots for _, spec in game.seat_specs) for game in games} == {config is export}
        for matchup in range(blocks):
            block = [game for game in games if game.matchup_index == matchup]
            pairings = Counter((game.decks[0].catalog_id, game.decks[1].catalog_id) for game in block)
            assert len(pairings) == 64 and set(pairings.values()) == {2}  # one seat-swapped pair per ordered pairing
            seats = Counter((spec.name, seat, game.decks[int(seat[1])].catalog_id,
                             game.decks[1 - int(seat[1])].catalog_id) for game in block for seat, spec in game.seat_specs)
            # Each bot holds every deck against every deck once on the play and once on the draw.
            assert len(seats) == 2 * 2 * 64 and set(seats.values()) == {1}


def test_the_board_names_its_validity_unit_and_publishes_no_deck_ratings() -> None:
    benchmark = definition.load_benchmark(BOARD)
    config = TournamentConfig.from_json(benchmark.tournament_config("runs/check"))
    assert config.to_json()["validity"] == {
        "unit": "spellbench-validity/v1", "block_natural_permille": 970, "block_complete_pairs_permille": 970,
        "rung_natural_permille": 970, "pairing_natural_permille": 900}
    assert config.to_json()["deck_slices"] is False
    assert benchmark.excluded_runs == ()


def test_the_policy_entrant_uses_the_base_form() -> None:
    raw = json.loads((BOARD / "benchmark.json").read_bytes())
    benchmark = definition.load_benchmark(BOARD)
    entrant = next(bot for bot in raw["bots"] if bot["name"] == POLICY_ENTRANT)
    assert benchmark.ladder.entrants[POLICY_ENTRANT] == tuple(RUNGS[-3:])
    assert POLICY_ENTRANT not in benchmark.export_blocks.bots
    assert entrant["type"] == "subprocess" and entrant["engine"] == "mtg-kernel"
    assert entrant["training_style_tags"] == ["reinforcement-learning"]
    assert entrant["command"] == [
        "${PYTHON}", "${MTG_KERNEL_V2_BOT}", "--scorer", "${MTG_KERNEL_SCORER}", "--config",
        "${FMW120B_Q3C_U0165248_SCORER_CONFIG}", "--name", POLICY_ENTRANT, "--version", "pauper-v2.0.0",
        "--expect-model-state", "36ac3d34e7a7a87acc1a08193f83e6e94ba741b7908bb1197c1309919d5f0553"]
    assert entrant["checkpoint"] == "${FMW120B_Q3C_U0165248_CHECKPOINT}"
    assert entrant["display"]["label"] == "Basilisk 3"
    description = entrant["display"]["description"]
    # Basilisk 3's line forked from chain c3 at 1,048,576 updates, Basilisk 2's sibling; Basilisk 2 is chain c4.
    assert "Basilisk 2's descendant" not in description
    for phrase in ("Basilisk 1's descendant through chain c3", "Basilisk 2 is chain c4", "q3 V7 London lineage",
                   "promoted MW arm", "120-game fork", "165,248", "sampled, no search",
                   "MW line, trained with London mulligans and action windows; "
                   "this board plays without mulligans or action windows.", "forced X = 0 for Nyxborn Hydra",
                   "about 0.03% of decisions", "identical to the trainer's handling"):
        assert phrase in description


def test_basilisk_5_is_basilisk_3s_bot_with_another_checkpoint() -> None:
    raw = json.loads((BOARD / "benchmark.json").read_bytes())
    benchmark = definition.load_benchmark(BOARD)
    old, new = (next(bot for bot in raw["bots"] if bot["name"] == name) for name in (POLICY_ENTRANT, BASILISK5))
    assert benchmark.ladder.entrants[BASILISK5] == benchmark.ladder.entrants[POLICY_ENTRANT] == tuple(RUNGS[-3:])
    assert BASILISK5 not in benchmark.export_blocks.bots
    record = json.loads((BOARD / "ENGINE-AUDITS.json").read_bytes())["entrants"][BASILISK5]
    state = record["pinned_scorer"]["model_state_sha256"]
    assert state == record["conversion"]["state_sha256_before_and_after"] == new["command"][-1] != old["command"][-1]
    # Same program, options and tags: only the network and its names differ.
    swap = {POLICY_ENTRANT: BASILISK5, old["command"][-1]: state,
            "${FMW120B_Q3C_U0165248_SCORER_CONFIG}": "${FMW120B_Q3C_D1_L1_U1347680_SCORER_CONFIG}"}
    assert new["command"] == [swap.get(part, part) for part in old["command"]]
    assert new["checkpoint"] == "${FMW120B_Q3C_D1_L1_U1347680_CHECKPOINT}"
    assert old.keys() == new.keys() and {key for key in old if old[key] != new[key]} == {
        "name", "command", "checkpoint", "display", "evaluation_identity"}
    assert new["display"] == {**old["display"], "label": "Basilisk 5", "description": new["display"]["description"]}
    chosen, description = record["chosen_by"], new["display"]["description"]
    low, high = chosen["interval_95"]
    score = f"{chosen['score_against_basilisk_4']:.1%} (95% interval [{low * 100:.1f}, {high * 100:.1f}])"
    assert low > 0.5 and score in description
    for phrase in ("sampled, no search", f"{chosen['games']:,} unrated games on the trainer's own engine",
                   "Basilisk 4 is not on this board", "global update 2,061,552", "this board plays without mulligans or action windows."):
        assert phrase in description


def test_basilisk_5_with_search_is_basilisk_5_behind_the_paired_search() -> None:
    raw = json.loads((BOARD / "benchmark.json").read_bytes())
    benchmark = definition.load_benchmark(BOARD)
    plain, twin = (next(bot for bot in raw["bots"] if bot["name"] == name) for name in (BASILISK5, BASILISK5_SEARCH))
    assert benchmark.ladder.entrants[BASILISK5_SEARCH] == benchmark.ladder.entrants[BASILISK5] == tuple(RUNGS[-3:])
    # The same network, scorer and settings; only the bot around them differs, and the search it asks.
    options, old = (dict(zip(bot["command"][2::2], bot["command"][3::2])) for bot in (twin, plain))
    assert twin["command"][1] == "${MTG_KERNEL_PAIRED_BOT}" != plain["command"][1] == "${MTG_KERNEL_V2_BOT}"
    assert options.pop("--pool") == "${MTG_KERNEL_PAIRED_POOL}"
    assert options.pop("--entrant") == "${FMW120B_Q3C_D1_L1_U1347680_PAIRED_64K_ENTRANT}"
    assert options == {**old, "--name": BASILISK5_SEARCH}
    assert twin["checkpoint"] == plain["checkpoint"] and twin["evaluation_inputs"] == [
        "${MTG_KERNEL_PAIRED_FLAT_BOT}", "${MTG_KERNEL_PAIRED_SEARCH_BOT}", "${MTG_KERNEL_PAIRED_G6_DIGEST}"]
    assert twin["training_style_tags"] == ["reinforcement-learning", "search"]
    # The audit record names the committed files and the rule they freeze.
    record = json.loads((BOARD / "ENGINE-AUDITS.json").read_bytes())["entrants"][BASILISK5_SEARCH]
    kernel = REPO / "integrations" / "mtg_kernel"
    assert set(record["bot"]["files_sha256"]) == {"kernel_paired_bot.py", "kernel_flat_bot.py", "kernel_search_bot.py",
                                                  "kernel_g6_digest.py", f"entrants/{BASILISK5_SEARCH}.json"}
    entrant = json.loads((kernel / "entrants" / f"{BASILISK5_SEARCH}.json").read_bytes())
    assert entrant["name"] == BASILISK5_SEARCH and entrant["network"] == BASILISK5
    assert entrant["model_state_sha256"] == options["--expect-model-state"]
    assert entrant["rule"] == record["rule"]["constants"] and record["evaluation_version"] == "pauper-ladder-v3.1.0"
    frozen = (kernel / "entrants" / f"{BASILISK5_SEARCH}.json").read_bytes()
    assert hashlib.sha256(frozen).hexdigest() == record["bot"]["files_sha256"][f"entrants/{BASILISK5_SEARCH}.json"]
    description, rule = twin["display"]["description"], entrant["rule"]
    assert twin["display"]["label"] == "Basilisk 5 + search"
    # Both limits are stated with the dry run's own counts, and those add up.
    searches = record["dry_run"]["searches"]
    choices, blind = dict(searches["real_choices"]), searches["no_view_from_the_engine"]
    total = choices.pop("total")
    assert sum(value for value in choices.values() if type(value) is int) == total
    assert sum(reason["decisions"] for reason in blind["by_reason"].values()) == choices["no_view_from_the_engine"]
    assert blind["share"] == round(choices["no_view_from_the_engine"] / total, 4)
    worst = blind["most_in_a_game"]
    for phrase in (f"in {rule['worlds']} sampled worlds, then in up to {rule['pairs']} fresh ones", "up to three others",
                   f"may use {rule['cap']:,} simulated decisions", "not tuned for this network or this board", "evaluation 3.1.0",
                   f"{blind['share']:.1%} of the bot's real choices", f"{worst['decisions']} of {worst['of']} in the worst of its 384 games",
                   "leaves out hand cards the opponent has revealed", "from 52.9% to 65.7%"):
        assert phrase in description
    assert rule["width"] == 3 and "52.94%" in record["rule"]["from"] and "65.73%" in record["rule"]["from"]


def test_magezero_is_one_sealed_image_on_the_base_form() -> None:
    raw = json.loads((BOARD / "benchmark.json").read_bytes())
    benchmark = definition.load_benchmark(BOARD)
    entrant = next(bot for bot in raw["bots"] if bot["name"] == MAGEZERO)
    assert benchmark.ladder.entrants[MAGEZERO] == tuple(MAGEZERO_RUNGS)
    assert MAGEZERO not in benchmark.export_blocks.bots
    receipt = json.loads((BOARD / "ENGINE-AUDITS.json").read_bytes())["entrants"][MAGEZERO]
    image = receipt["image"]["id"]
    # The launcher runs this image by its ID, without network or host files; the image holds the weights.
    assert entrant["command"] == ["${PYTHON}", "${MAGEZERO_AGENT}", "--image", image]
    assert entrant["resources"] == {"cpus": 2, "memory_mb": 5120, "gpu": False, "engine_cpus": 1}
    dockerfile = (REPO / "integrations/magezero/Dockerfile").read_text(encoding="utf-8")
    for pin in receipt["sources"].values():
        assert pin["pin"] in dockerfile
    assert "no search" in entrant["display"]["description"]


def test_gorge_gen2_uses_the_sealed_champion_on_the_base_form() -> None:
    benchmark = definition.load_benchmark(BOARD)
    board = panel.full_config(benchmark)
    bot = next(bot for bot in board.bots if bot.name == GORGE_GEN2)
    assert benchmark.ladder.entrants[GORGE_GEN2] == benchmark.ladder.entrants[BASILISK5] == tuple(RUNGS[-3:])
    assert GORGE_GEN2 not in benchmark.export_blocks.bots
    assert bot.version == "0.6.0" and bot.training_style_tags == ("reinforcement-learning", "search")
    assert board.bot_resources(bot).to_json() == {"cpus": 1, "memory_mb": 4096, "gpu": False, "engine_cpus": 1}

    record = json.loads((BOARD / "ENGINE-AUDITS.json").read_bytes())["entrants"][GORGE_GEN2]
    assert record["evaluation_version"] == benchmark.evaluation_version
    files = [manifest.EngineFile.from_json(row) for row in record["evaluation_files"]]
    assert [(f.index, f.file_name) for f in files] == [
        (0, "python.exe"), (1, "gorge_gen2_agent.py"), (4, "gorge_gen2_bundle.sha256")]
    assert bot.evaluation_identity == snapshot.files_identity(files)
    assert bot.command == ("${PYTHON}", "${GORGE_GEN2_AGENT}", "--bundle", "sha256:" + files[-1].sha256)
    assert bot.evaluation_inputs == ("${GORGE_GEN2_BUNDLE}",)
    assert record["weights_sha256"] == "84236a6285fe0c72b63bc6b34e00f226ce307062a4022769e7e8ca9b39c66cd5"
    search = record["search"]
    assert (search["simulations"], search["worlds"], search["max_depth"]) == (1024, 8, 32)
    assert search["fold_duplicates"] is True and search["early_stop_uncatchable"] is True

    # Spellbench operates the launcher. Its private container is outside the arena's verified sandbox.
    assert bot.owner == "spellbench" and benchmark.bot(GORGE_GEN2).display.author == "Dama (Gaussian)"
    assert manifest.isolation_refusals(board) == []
    isolation = manifest.isolation_record(board)
    assert isolation["self_reported"] and {"name": GORGE_GEN2, "isolation": "unsandboxed"} in isolation["entries"]


def test_the_export_blocks_and_the_published_blocks_keep_their_contract() -> None:
    raw = json.loads((BOARD / "benchmark.json").read_bytes())
    benchmark = definition.load_benchmark(BOARD)
    export = benchmark.export_blocks
    assert benchmark.deferred_entrants == () and export.bots == (SEARCH_ENTRANT, BASILISK5_SEARCH)
    # Each form carries its own version: the published blocks stay 3.0.0, the export blocks are 3.1.0.
    assert (benchmark.evaluation_version, export.evaluation_version) == ("pauper-ladder-v3.0.0",
                                                                         "pauper-ladder-v3.1.0")
    assert export.engine_command[1] == "${MTG_KERNEL_V2_INFOSET_ENGINE}"
    assert export.engine_command[3] == "${MTG_KERNEL_V2_EXPORT_BRIDGE}" != benchmark.engine_command[3]
    assert export.extensions == (*benchmark.extensions, "x_kernel_infoset_v1")
    assert export.evaluation_engine_identity and export.evaluation_engine_identity != benchmark.evaluation_engine_identity
    assert all("evaluation_identity" in bot for bot in raw["bots"])
    # Only the new entrant's three base blocks remain to play.
    assert set(raw["evaluation_targets"]) == {GORGE_GEN2, *RUNGS[-3:]}
    pending = TournamentConfig.from_json(benchmark.tournament_config("runs/check"))
    assert pending.evaluation_version == benchmark.evaluation_version and pending.extensions == benchmark.extensions
    games = schedule(pending, TEST_RUN_SECRET)
    assert Counter(frozenset(bot.name for _, bot in game.seat_specs) for game in games) == {
        frozenset((GORGE_GEN2, rung)): 128 for rung in RUNGS[-3:]}
    run = TournamentConfig.from_json(store.read_json(BOARD / "runs" / "2026-11-17" / "config.json"))
    assert run.export_blocks is None and run.evaluation_version == "pauper-ladder-v3.1.0"
    assert run.extensions == export.extensions and run.evaluation_engine_identity == export.evaluation_engine_identity
    assert sorted(map(sorted, run.matchups)) == [sorted((rung, SEARCH_ENTRANT)) for rung in RUNGS[-3:]]
    assert len(schedule(run, TEST_RUN_SECRET)) == 3 * 128
    # Ladder contracts omit entrants, so the prepared board keeps the published base contract.
    board = panel.full_config(benchmark)
    contracts = snapshot.form_contracts(board)
    published = TournamentConfig.from_json(store.read_json(BOARD / "runs" / "2026-11-15" / "config.json"))
    assert snapshot.contract(published) == contracts["base"]
    assert store.read_json(BOARD / "snapshots" / "2026-11-15" / "manifest.json")["contract"] == contracts["base"]
    assert snapshot.contract(run) == contracts["export"] != contracts["base"]
    assert all(board.form_of(pair) == ("export" if set(pair) & set(export.bots) else "base") for pair in board.matchups)
    # The snapshot after it holds both forms: the base contract at the top level, the export form's in its object.
    both = store.read_json(BOARD / "snapshots" / "2026-11-18" / "manifest.json")
    assert both["schema"] == "spellbench-snapshot/v2" and both["contract"] == contracts["base"]
    assert both["export_blocks"]["contract"] == contracts["export"]
    assert sorted(map(sorted, both["export_blocks"]["matchups"])) == sorted(map(sorted, run.matchups))


@pytest.mark.parametrize("date, entrant, met, blocks", [
    ("2026-11-26", POLICY_ENTRANT, RUNGS[-3:], 24), ("2026-12-22", MAGEZERO, MAGEZERO_RUNGS, 27),
    ("2026-12-23", BASILISK5, RUNGS[-3:], 30)])
def test_an_entrants_rated_run_supplies_three_base_blocks_to_the_snapshot(date: str, entrant: str, met: list[str], blocks: int) -> None:
    board = panel.full_config(definition.load_benchmark(BOARD))
    contracts = snapshot.form_contracts(board)
    run = TournamentConfig.from_json(store.read_json(BOARD / "runs" / date / "config.json"))
    assert run.export_blocks is None and run.evaluation_version == "pauper-ladder-v3.0.0"
    assert snapshot.contract(run) == contracts["base"]
    matchups = {frozenset(pair) for pair in run.matchups}
    assert matchups == {frozenset((entrant, rung)) for rung in met}
    assert len(schedule(run, TEST_RUN_SECRET)) == 3 * 128

    composed = store.read_json(BOARD / "snapshots" / date / "manifest.json")
    assert composed["schema"] == "spellbench-snapshot/v2" and composed["contract"] == contracts["base"]
    assert composed["export_blocks"]["contract"] == contracts["export"]
    assert composed["run"]["rated"] and "pending" not in composed
    assert sum(len(source["matchups"]) for source in composed["sources"]) == blocks
    supplied = next(source for source in composed["sources"] if source["run"] == date)
    assert {frozenset(pair) for pair in supplied["matchups"]} == matchups


def test_the_board_text_follows_the_wording_rules() -> None:
    raw = json.loads((BOARD / "benchmark.json").read_bytes())
    receipt = (BOARD / "ENGINE-AUDITS.json").read_text(encoding="utf-8")
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    about_v3 = readme[readme.index("`pauper-ladder-v3` plays"):readme.index("`pauper-grid-v1` plays")]
    assert "never\ncompare a v3 number with a v2 or grid number" in about_v3 and "mirror-only records" in about_v3
    assert "no per-deck bot ratings" in about_v3 and "narrower" not in about_v3
    assert "mulligan_mode" not in json.dumps(raw) and "Terror" not in raw["deck_pool"]
    assert json.loads(receipt)["engine_bytes"]["evaluation_engine_identity"] == raw["evaluation_engine_identity"]
    text = json.dumps(raw, ensure_ascii=False) + receipt + about_v3
    assert chr(0x2014) not in text and chr(0x2013) not in text and "cancels exactly" not in text and "cancel exactly" not in text
    assert "not comparable with pauper-ladder-v2" in raw["summary"]
    assert "per-deck ratings are not published" in raw["summary"]


# ---------------- deck_slices ----------------


def test_a_board_can_publish_no_per_deck_ratings(tmp_path: Path, monkeypatch: Any) -> None:
    roomy_machine(monkeypatch)
    bots = [builtin("uniform", seed=3), builtin("first"), builtin("heuristic")]
    settings = {"deck_pool": ("Burn", "Elves", "Faeries"), "pairs": 9, "deck_pairing": "all_pairs",
                "include_self_play": False}
    plain = make_config(tmp_path / "plain", bots, **settings)
    quiet = make_config(tmp_path / "quiet", bots, deck_slices=False, **settings)
    assert "deck_slices" not in TournamentConfig.from_json(plain).to_json()  # the default keeps its bytes
    assert TournamentConfig.from_json(quiet).to_json()["deck_slices"] is False
    run(plain, rated=True)
    run(quiet, rated=True)
    with_slices, without = leaderboard(tmp_path / "plain"), leaderboard(tmp_path / "quiet")
    assert len(with_slices["slices"]["deck"]) == 3 and without["slices"] == {"deck": []}
    assert without["deck_grid"] == with_slices["deck_grid"] and without["rows"] == with_slices["rows"]
    assert NO_DECK_SLICES_NOTE in without["notes"] and NO_DECK_SLICES_NOTE not in with_slices["notes"]
    assert not any(note.startswith("deck slices ") for note in without["notes"])
    markdown = (tmp_path / "quiet" / "LEADERBOARD.md").read_text(encoding="utf-8")
    assert "## By deck" not in markdown and "## Deck grid" in markdown
    assert validate_tournament_dir(tmp_path / "quiet") == [] and validate_tournament_dir(tmp_path / "plain") == []
    with pytest.raises(TournamentError, match="deck_slices"):
        TournamentConfig.from_json({**quiet, "deck_slices": "no"})


def test_the_page_says_why_a_board_has_no_deck_tables() -> None:
    page = render.render_benchmark({**BENCH, "deck_tables": [], "deck_pairing": "all_pairs", "deck_slices": False})
    assert "This board publishes no per-deck bot ratings" in page
    for view in ({**BENCH, "deck_tables": []}, {**BENCH, "deck_tables": [], "deck_pairing": "all_pairs"}):
        assert "This benchmark uses one deck pairing" in render.render_benchmark(view)


def test_a_snapshot_of_such_a_board_publishes_no_per_deck_ratings_either(tmp_path: Path) -> None:
    directory = tmp_path / "fixture"
    raw = ladder_value(directory)
    raw["bots"] = [bot for bot in raw["bots"] if bot["name"] != "cached-llm"]
    raw.update(deck_pool=["Burn", "Elves"], pairs_per_deck=2, ladder={"band": 1, "entrants": {}})
    for slices in (True, False):
        folder = tmp_path / str(slices) / "fixture"
        write_definition(folder, {**raw, "id": "fixture", **({} if slices else {"deck_slices": False})})
        panel.prepare_benchmark(folder)
        play(folder, "2026-10-01")
        board = store.read_json(panel.compose_benchmark(folder, date="2026-10-01") / "leaderboard.json")
        assert len(board["slices"]["deck"]) == (2 if slices else 0)
        assert (NO_DECK_SLICES_NOTE in board["notes"]) is not slices


@pytest.mark.skipif(not (os.environ.get("SPELLBENCH_PINNED_LOCAL") and os.environ.get("SPELLBENCH_PINNED_PYTHON")),
                    reason="needs the board's pinned binaries: set SPELLBENCH_PINNED_LOCAL to the local values file "
                           "and SPELLBENCH_PINNED_PYTHON to the pinned interpreter")
def test_the_committed_board_reproduces_under_the_pinned_assets(tmp_path: Path) -> None:
    """The board's rule (integrations/mtg_kernel/README.md): prepared again from a clean copy, by the pinned
    interpreter and with every placeholder from the local values, the committed definition comes out byte for
    byte. The check runs in the pinned interpreter as a child process, as an operator runs it."""
    folder = tmp_path / "benchmarks" / BOARD.name
    folder.mkdir(parents=True)
    shutil.copyfile(BOARD / "benchmark.json", folder / "benchmark.json")
    # The published run is part of what prepare reads: its blocks are the ones the schedule leaves out.
    shutil.copytree(BOARD / "runs", folder / "runs")
    shutil.copyfile(os.environ["SPELLBENCH_PINNED_LOCAL"], folder.parent / "local.json")
    names = definition.placeholder_names(definition.load_benchmark(folder))
    environ = {key: value for key, value in os.environ.items()
               if key not in names and key != "MTG_KERNEL_V2_SOURCE"}
    environ.update(PYTHONPATH=str(REPO / "python"), PYTHONUTF8="1")
    command = [os.environ["SPELLBENCH_PINNED_PYTHON"], "-B", "-c",
               "import sys; from spellbench.arena.cli import main; sys.exit(main())",
               "bench", "prepare", str(folder), "--check"]
    done = subprocess.run(command, env=environ, capture_output=True, text=True, cwd=tmp_path)
    assert done.returncode == 0 and "prepare check: OK" in done.stdout, done.stdout + done.stderr
    assert (folder / "benchmark.json").read_bytes() == (BOARD / "benchmark.json").read_bytes()


# ---------------- deferred entrants ----------------


def test_a_deferred_entrant_is_pending_and_never_scheduled(completed, tmp_path: Path) -> None:  # noqa: F811
    directory = copied(completed, tmp_path)
    raw = json.loads((directory / "benchmark.json").read_bytes())
    raw["bots"][0]["seed"] = 101  # uniform changes, so its two blocks are missing
    raw["bots"][-1]["command"].append("--changed")  # and the entrant's block with them
    raw["deferred_entrants"] = ["cached-llm"]
    write_definition(directory, raw)
    assert panel.prepare_benchmark(directory) == ("first", "heuristic", "uniform")
    prepared = definition.load_benchmark(directory)
    assert {tuple(sorted(pair)) for pair in prepared.evaluation_matchups} == {("first", "uniform"),
                                                                             ("heuristic", "uniform")}
    config = TournamentConfig.from_json(prepared.tournament_config("runs/2026-10-02"))
    assert "cached-llm" not in {bot.name for bot in config.bots} and config.ladder.entrants == {}
    play(directory, "2026-10-02")
    assert panel.prepare_benchmark(directory) == ()  # nothing left to play while the entrant is deferred
    composed = panel.compose_benchmark(directory, date="2026-10-02")
    assert validate_tournament_dir(composed) == []
    board = store.read_json(composed / "leaderboard.json")
    assert board["evaluation"]["pending"] == ["cached-llm"]
    assert "cached-llm" not in {row["name"] for row in board["rows"]}
    # Taken off the list, only its own block is scheduled.
    raw = json.loads((directory / "benchmark.json").read_bytes())
    del raw["deferred_entrants"]
    write_definition(directory, raw)
    assert panel.prepare_benchmark(directory) == ("cached-llm", "heuristic")
    assert definition.load_benchmark(directory).evaluation_matchups == (("cached-llm", "heuristic"),)


@pytest.mark.parametrize("deferred", [["uniform"], ["nobody"], [], ["cached-llm", "cached-llm"], "cached-llm"])
def test_deferred_entrants_are_ladder_entrants(tmp_path: Path, deferred: Any) -> None:
    raw = ladder_value(tmp_path / "fixture")
    assert definition.parse_benchmark({**raw, "deferred_entrants": ["cached-llm"]}).deferred_entrants == ("cached-llm",)
    with pytest.raises(definition.BenchmarkError, match="deferred_entrants"):
        definition.parse_benchmark({**raw, "deferred_entrants": deferred})
    del raw["ladder"]
    with pytest.raises(definition.BenchmarkError, match="deferred_entrants"):
        definition.parse_benchmark({**raw, "deferred_entrants": ["cached-llm"]})


# ---------------- bench prepare --check ----------------


def test_the_committed_definition_is_the_one_bench_prepare_writes(completed, tmp_path: Path,  # noqa: F811
                                                                  capsys: pytest.CaptureFixture[str]) -> None:
    directory = copied(completed, tmp_path)
    assert panel.prepare_benchmark(directory) == ()
    committed = (directory / "benchmark.json").read_bytes()
    assert panel.check_prepared(directory) == []
    assert cli.main(["bench", "prepare", str(directory), "--check"]) == 0
    assert "prepare check: OK" in capsys.readouterr().out
    assert (directory / "benchmark.json").read_bytes() == committed  # the check writes nothing
    # A hand edit of an identity, or of the schedule, is reported and nothing is written.
    raw = json.loads(committed)
    raw["bots"][0]["evaluation_identity"] = "0" * 64
    raw["evaluation_targets"] = ["first"]
    write_definition(directory, raw)
    edited = (directory / "benchmark.json").read_bytes()
    problems = panel.check_prepared(directory)
    assert any(problem.startswith("bots: uniform: the committed entry differs") for problem in problems)
    assert "evaluation_targets: the committed value differs from the prepared one" in problems
    assert cli.main(["bench", "prepare", str(directory), "--check"]) == 1
    assert "FAIL bots: uniform" in capsys.readouterr().err
    assert (directory / "benchmark.json").read_bytes() == edited
    # The same content in another layout is not the file bench prepare writes.
    (directory / "benchmark.json").write_text(json.dumps(json.loads(committed)), encoding="utf-8")
    assert panel.check_prepared(directory) == ["the committed bytes differ from the prepared ones in formatting only: "
                                               "commit the file bench prepare writes"]


def test_the_check_refuses_a_placeholder_set_in_the_environment(tmp_path: Path) -> None:
    directory = tmp_path / "benchmarks" / "fixture"
    raw = ladder_value(directory)
    raw["engine"]["command"] = ["${PY}", "${FAKE_ENGINE}"]
    write_definition(directory, raw)
    values = {"PY": ladder_value(directory)["engine"]["command"][0],
              "FAKE_ENGINE": ladder_value(directory)["engine"]["command"][1]}
    (directory.parent / "local.json").write_text(json.dumps(values), encoding="utf-8")
    panel.prepare_benchmark(directory, environ={})
    assert panel.check_prepared(directory, environ={}) == []
    assert panel.check_prepared(directory, environ={"FAKE_ENGINE": values["FAKE_ENGINE"], "UNRELATED": "1"}) == [
        "set in the process environment: FAKE_ENGINE; a set variable wins over benchmarks/local.json, so unset them "
        "and check again"]
