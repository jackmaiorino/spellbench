"""The new adapter pins and optional leaderboard wording leave historical boards reproducible."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from arena_helpers import TEST_RUN_SECRET
from spellbench.arena import deck_grid, leaderboard, snapshot, store
from spellbench.arena.config import TournamentConfig, TournamentError
from spellbench.arena.schedule import schedule
from spellbench.arena.validate import validate_tournament_dir
from spellbench.bench import definition, panel
from test_ladder import ladder_value
from test_panel import play, write_definition

BENCHMARKS = Path(__file__).resolve().parents[2] / "benchmarks"
OLD = BENCHMARKS / "pauper-ladder-v3"
NEW = BENCHMARKS / "pauper-ladder-v4"

# Spellbench 6d753a173c86401b167d71d424a9936ac3c4e4d0, kept independent of future adapter edits.
MILL_FILES = {
    "kernel_engine_v2.py": (59012, "f4bb0946146a7e28cefb526ee1f6bc4f6c2ac373a1372b9ca164e618576ac021"),
    "kernel_arrangement_v2.py": (16159, "a146fc3f6510e47d1114c6f678f97e015ba18fa2af5e47f0e0266f85e8429ea4"),
}


def test_v4_updates_only_the_mill_files_in_both_engine_identities() -> None:
    old = definition.load_benchmark(OLD)
    new = definition.load_benchmark(NEW)
    later = {"magezero-policy", "fmw120b-q3c-d1-l1-u1347680",  # they joined v3 after v4 was defined
             "fmw120b-q3c-d1-l1-u1347680-paired-64k", "gorge-td92-400p-gen2"}
    assert new.bots == tuple(bot for bot in old.bots if bot.name not in later)
    assert new.deck_pool == old.deck_pool and new.validity == old.validity
    assert new.scoped_deck_notes and not new.deck_slices and "no per-deck bot ratings" in new.summary
    board = panel.full_config(new)
    for form, date, version, blocks in (("base", "2026-11-15", "4.0.0", 21), ("export", "2026-11-17", "4.1.0", 3)):
        config = board.as_form(form)
        files = store.read_json(OLD / "runs" / date / "manifest.json")["engine_files"]
        assert MILL_FILES.keys() <= {row["file_name"] for row in files}
        for row in files:
            if row["file_name"] in MILL_FILES:
                row["bytes"], row["sha256"] = MILL_FILES[row["file_name"]]
        assert config.evaluation_engine_identity == store.sha256_hex(store.canonical_bytes(files))
        assert config.evaluation_version == "pauper-ladder-v" + version
        assert config.scoped_deck_notes and len(schedule(config, TEST_RUN_SECRET)) == blocks * 128
    first = TournamentConfig.from_json(new.tournament_config("runs/check"))
    assert set(first.matchups) == set(board.as_form("base").matchups)
    assert new.deferred_entrants == new.export_blocks.bots
    assert not (set(new.evaluation_targets) & set(new.deferred_entrants))
    old_contracts = snapshot.form_contracts(panel.full_config(old))
    assert all(contract not in old_contracts.values() for contract in snapshot.form_contracts(board).values())


def test_deck_note_flag_is_strict_and_absent_by_default() -> None:
    raw = json.loads((OLD / "benchmark.json").read_bytes())
    config = definition.parse_benchmark(raw).tournament_config("runs/check")
    assert "scoped_deck_notes" not in config
    assert "scoped_deck_notes" not in TournamentConfig.from_json(config).to_json()
    for bad in ("true", 1, None):
        with pytest.raises(definition.BenchmarkError, match="scoped_deck_notes"):
            definition.parse_benchmark({**raw, "scoped_deck_notes": bad})
        with pytest.raises(TournamentError, match="scoped_deck_notes"):
            TournamentConfig.from_json({**config, "scoped_deck_notes": bad})


def test_run_and_snapshot_scope_notes_without_changing_results(tmp_path: Path) -> None:
    folder = tmp_path / "fixture"
    raw = ladder_value(folder)
    raw["bots"] = [bot for bot in raw["bots"] if bot["name"] != "cached-llm"]
    raw.update(deck_pool=["Burn", "Elves"], pairs_per_deck=2, pairing="all_pairs",
               ladder={"band": 1, "entrants": {}}, deck_slices=False, scoped_deck_notes=True)
    write_definition(folder, raw)
    panel.prepare_benchmark(folder)
    source = play(folder, "2026-10-01").tournament_dir
    current = panel.compose_benchmark(folder, date="2026-10-01")
    for directory in (source, current):
        assert validate_tournament_dir(directory) == []
        doc = store.read_json(directory / "leaderboard.json")
        text = (directory / "LEADERBOARD.md").read_text(encoding="utf-8")
        assert leaderboard.SCOPED_NO_DECK_SLICES_NOTE in doc["notes"]
        assert "no per-deck bot ratings" in text and "deck against deck tables use off-mirror games only" in text
        assert doc["deck_grid"]["notes"] == [deck_grid.SCOPED_GRID_NOTE, *deck_grid.NOTES[1:]]
        assert doc["slices"]["deck"] == []

    # Compose the exact same games with historical wording in this process.
    raw = json.loads((folder / "benchmark.json").read_bytes())
    del raw["scoped_deck_notes"]
    write_definition(folder, raw)
    legacy = panel.compose_benchmark(folder, date="2026-10-02")
    assert validate_tournament_dir(legacy) == [] and validate_tournament_dir(current) == []
    before = store.read_json(legacy / "leaderboard.json")
    assert leaderboard.NO_DECK_SLICES_NOTE in before["notes"]
    assert before["deck_grid"]["notes"][0].startswith("off-mirror games only")
    assert before["rows"] == doc["rows"]
    before["deck_grid"]["notes"] = doc["deck_grid"]["notes"]
    assert before["deck_grid"] == doc["deck_grid"]
