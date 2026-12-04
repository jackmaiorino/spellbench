"""Tests for the unrated deal-swap replay diagnostic (issue #348)."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from spellbench.arena import cli, deal_swap, store
from spellbench.arena.config import TournamentError
from spellbench.arena.ledger import Adjudication, LedgerDeck, LedgerRow, LedgerSeat
from spellbench.arena.validate import REVEAL_NAME, REVEAL_SCHEMA, WITHHELD_REASON, validate_tournament_dir

from arena_helpers import (
    TEST_RUN_SECRET,
    builtin,
    hostile_bot,
    ledger_rows,
    make_config,
    manifest,
    run,
)


def _snapshot_hashes(directory: Path) -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(directory.iterdir())
        if path.is_file()
    }


def _make_row(
    *,
    game_index: int,
    p0: tuple[str, str],
    p1: tuple[str, str],
    deck_names: tuple[str, str] = ("Burn", "Burn"),
    outcome: str = "p0_win",
    classification: str = "natural",
    winner: str | None = "p0",
    reason: str = "score",
    adjudication: Adjudication | None = None,
    digest_byte: str = "a",
) -> LedgerRow:
    seats = (
        LedgerSeat(seat="p0", bot_id=p0[1], name=p0[0], version="2.0.0"),
        LedgerSeat(seat="p1", bot_id=p1[1], name=p1[0], version="2.0.0"),
    )
    decks = (
        LedgerDeck(deck_id="sha256:" + (hashlib.sha256(deck_names[0].encode()).hexdigest()),
                   name=deck_names[0], catalog_id=deck_names[0]),
        LedgerDeck(deck_id="sha256:" + (hashlib.sha256(deck_names[1].encode()).hexdigest()),
                   name=deck_names[1], catalog_id=deck_names[1]),
    )
    winner_bot_id = None if winner is None else (p0[1] if winner == "p0" else p1[1])
    return LedgerRow(
        game_index=game_index,
        game_id=TEST_RUN_SECRET.game_id(game_index),
        matchup_index=0,
        pair_index=game_index // 2,
        pair_slot=game_index % 2,
        format="pauper-bo1",
        seats=seats,
        decks=decks,
        outcome=outcome,
        classification=classification,
        winner=winner,
        winner_bot_id=winner_bot_id,
        reason=reason,
        adjudication=adjudication,
        step_count=4,
        decision_count=4,
        decisions_checked=4,
        last_selection=None,
        game_digest="sha256:" + digest_byte * 64,
        engine={
            "engine_name": "fake-v2-engine",
            "engine_version": "0.2.0",
            "rules_snapshot_id": "fake-v2-rules",
            "card_pool_identity": "fake-v2-cards",
        },
    )


def test_swapped_replays_receive_original_game_secrets_and_leave_published_run_untouched(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = tmp_path / "run"
    out_dir = tmp_path / "deal-swap-out"
    run(
        make_config(
            run_dir,
            [builtin("heuristic"), builtin("first")],
            decks=("Echo", "Echo"),
            pairs=2,
            include_self_play=False,
        )
    )
    assert validate_tournament_dir(run_dir) == []
    before_hashes = _snapshot_hashes(run_dir)
    originals = {row["game_index"]: row for row in ledger_rows(run_dir)}

    code = cli.main(["deal-swap", str(run_dir), "--out", str(out_dir), "--matchup", "heuristic,first"])
    assert code == 0
    stdout = capsys.readouterr().out
    assert "unrated diagnostic" in stdout

    # Published run is completely unchanged and still validates byte for byte.
    assert _snapshot_hashes(run_dir) == before_hashes
    assert validate_tournament_dir(run_dir) == []

    # Output files exist only under --out, with no manifest or ratings artifacts.
    names = sorted(path.name for path in out_dir.iterdir())
    assert names == [deal_swap.SUMMARY_MD_NAME, deal_swap.REPLAYS_NAME, deal_swap.SUMMARY_JSON_NAME]

    replays = [json.loads(line) for line in (out_dir / deal_swap.REPLAYS_NAME).read_text(encoding="utf-8").splitlines()]
    assert len(replays) == len(originals) == 4
    for entry in replays:
        index = entry["game_index"]
        orig = originals[index]
        repl = entry["replay"]
        expected_secret_tag = "secret:" + hashlib.sha256(TEST_RUN_SECRET.game_secret(index)).hexdigest()[:8]

        assert entry["schema"] == deal_swap.ROW_SCHEMA
        assert entry["diagnostic"] == "deal-swap"
        assert entry["rated"] is False
        assert entry["mode"] == "swapped_seats"
        assert entry["agent_seed_policy"] == "seat_seed"

        # Both original and swapped replay received the exact same game secret.
        assert orig["reason"] == expected_secret_tag
        assert repl["reason"] == expected_secret_tag
        assert repl["game_index"] == orig["game_index"]
        assert repl["game_id"] == orig["game_id"]
        assert repl["decks"] == orig["decks"]

        # Seats were swapped while decks remained bound to their seats.
        assert [s["name"] for s in repl["seats"]] == [orig["seats"][1]["name"], orig["seats"][0]["name"]]
        assert entry["comparison"]["category"] == "both_bot"
        assert entry["comparison"]["both_won_by_bot"] == "heuristic"

    summary = json.loads((out_dir / deal_swap.SUMMARY_JSON_NAME).read_text(encoding="utf-8"))
    assert summary["schema"] == deal_swap.SUMMARY_SCHEMA
    assert summary["rated"] is False
    assert summary["mode"] == "swapped_seats"
    assert summary["agent_seed_policy"] == "seat_seed"
    assert "ratings" not in summary
    assert summary["totals"]["games"] == 4
    assert summary["totals"]["both_p0"] == 0
    assert summary["totals"]["both_p1"] == 0
    assert summary["totals"]["both_same_bot"] == 4
    assert summary["totals"]["split"] == 0
    assert summary["totals"]["draws"] == 0
    assert summary["totals"]["forfeits"] == 0
    assert summary["totals"]["halts"] == 0
    assert summary["totals"]["truncations"] == 0
    assert summary["totals"]["failed_replays"] == 0

    comp = summary["comparisons"][0]
    assert comp["bots"] == ["heuristic", "first"]
    assert comp["totals"]["both_by_bot"] == {"heuristic": 4, "first": 0}

    markdown = (out_dir / deal_swap.SUMMARY_MD_NAME).read_text(encoding="utf-8")
    assert "Both heuristic" in markdown
    assert "Both first" in markdown
    assert "deal decided" not in markdown.lower()
    assert "pilot decided" not in markdown.lower()
    assert "\u2014" not in markdown


def test_same_seats_reproduces_original_game_digests_with_workers(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    out_dir = tmp_path / "same-seats-out"
    run(
        make_config(
            run_dir,
            [builtin("uniform", seed=11), builtin("heuristic"), builtin("first")],
            deck_pool=("Echo", "Burn"),
            pairs=2,
            include_self_play=False,
        )
    )
    originals = {row["game_index"]: row for row in ledger_rows(run_dir)}

    result = deal_swap.run_deal_swap(
        run_dir,
        out_dir=out_dir,
        matchup=("uniform", "heuristic"),
        workers=2,
        same_seats=True,
    )
    assert result.failed_replays == 0
    assert result.summary["mode"] == "same_seats"
    assert result.summary["selection"]["workers"] == 2
    assert result.summary["totals"]["games"] == 4
    assert result.summary["totals"]["digest_matches"] == 4
    assert result.summary["totals"]["digest_mismatches"] == 0

    replays = [json.loads(line) for line in result.replays_path.read_text(encoding="utf-8").splitlines()]
    assert len(replays) == 4
    for entry in replays:
        orig = originals[entry["game_index"]]
        repl = entry["replay"]
        assert repl["game_digest"] == orig["game_digest"]
        assert entry["comparison"]["same_digest"] is True
        assert repl["seats"] == orig["seats"]


def test_refuses_unrevealed_withheld_mismatched_and_non_v2_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # 1. Commitment only (run not finished, secret not revealed).
    committed_only = tmp_path / "committed-only"
    committed_only.mkdir()
    store.write_json_atomic(
        committed_only / store.COMMITMENT_NAME,
        {
            "schema": "spellbench-run-commitment/v1",
            "protocol": "spellbench/v2",
            "benchmark_id": "test-bench",
            "run_label": "2026-12-03",
            "commitment": TEST_RUN_SECRET.commitment(),
        },
    )
    out1 = tmp_path / "out1"
    assert cli.main(["deal-swap", str(committed_only), "--out", str(out1)]) == 1
    assert "not revealed" in capsys.readouterr().err
    assert not out1.exists()

    # 2. Withheld REVEAL.json (run_secret: null).
    withheld = tmp_path / "withheld"
    withheld.mkdir()
    store.write_json_atomic(
        withheld / REVEAL_NAME,
        {
            "schema": REVEAL_SCHEMA,
            "benchmark_id": "test-bench",
            "run_label": "2026-12-03",
            "commitment": TEST_RUN_SECRET.commitment(),
            "run_secret": None,
            "status": "aborted",
            "reason": WITHHELD_REASON,
        },
    )
    out2 = tmp_path / "out2"
    with pytest.raises(TournamentError, match="withheld"):
        deal_swap.run_deal_swap(withheld, out_dir=out2)
    assert not out2.exists()

    # 3. Published v2 run with secrets.run_secret nullified.
    redacted_run = tmp_path / "redacted-run"
    run(make_config(redacted_run, [builtin("heuristic"), builtin("first")], pairs=1, include_self_play=False))
    doc = manifest(redacted_run)
    doc["secrets"]["run_secret"] = None
    store.write_json_atomic(redacted_run / store.MANIFEST_NAME, doc)
    out3 = tmp_path / "out3"
    with pytest.raises(TournamentError, match="not revealed"):
        deal_swap.run_deal_swap(redacted_run, out_dir=out3)
    assert not out3.exists()

    # 4. Published v2 run with mismatched run_secret.
    bad_secret_run = tmp_path / "bad-secret-run"
    run(make_config(bad_secret_run, [builtin("heuristic"), builtin("first")], pairs=1, include_self_play=False))
    doc = manifest(bad_secret_run)
    doc["secrets"]["run_secret"] = "0" * 64
    store.write_json_atomic(bad_secret_run / store.MANIFEST_NAME, doc)
    with pytest.raises(TournamentError, match="does not hash to its commitment"):
        deal_swap.run_deal_swap(bad_secret_run, out_dir=tmp_path / "out4")

    # 5. Non-v2 manifest schema.
    v1_run = tmp_path / "v1-run"
    v1_run.mkdir()
    store.write_json_atomic(v1_run / store.MANIFEST_NAME, {"schema": "spellbench-tournament/v1"})
    with pytest.raises(TournamentError, match="protocol v2"):
        deal_swap.run_deal_swap(v1_run, out_dir=tmp_path / "out5")


def test_refuses_out_inside_benchmarks_or_overlapping_run_or_nonempty(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    run(make_config(run_dir, [builtin("heuristic"), builtin("first")], pairs=1, include_self_play=False))

    # Any path under benchmarks/ is refused without creating directories.
    bad_bench_out = tmp_path / "benchmarks" / "pauper-ladder-v3" / "deal-swap"
    with pytest.raises(TournamentError, match="benchmarks/"):
        deal_swap.run_deal_swap(run_dir, out_dir=bad_bench_out)
    assert not bad_bench_out.exists()

    # Overlapping source run_dir is refused.
    with pytest.raises(TournamentError, match="overlap"):
        deal_swap.run_deal_swap(run_dir, out_dir=run_dir / "nested")

    # Existing non-empty --out is refused.
    existing = tmp_path / "nonempty"
    existing.mkdir()
    (existing / "keep.txt").write_text("do not overwrite\n", encoding="utf-8")
    with pytest.raises(store.StoreError, match="not empty"):
        deal_swap.run_deal_swap(run_dir, out_dir=existing)


def test_summary_counts_per_deck_and_apart_categories_end_to_end(tmp_path: Path) -> None:
    # Multi-deck pool covering bot sweeps (Echo), seat sweeps (P0Wins), and halts (Halt).
    run_dir = tmp_path / "mixed-run"
    out_dir = tmp_path / "mixed-out"
    run(
        make_config(
            run_dir,
            [builtin("heuristic"), builtin("first")],
            deck_pool=("Echo", "P0Wins", "Halt"),
            pairs=3,
            include_self_play=False,
        )
    )
    result = deal_swap.run_deal_swap(run_dir, out_dir=out_dir)
    totals = result.summary["totals"]
    assert totals["games"] == 6
    assert totals["both_p0"] == 2
    assert totals["both_p1"] == 0
    assert totals["both_same_bot"] == 2
    assert totals["split"] == 0
    assert totals["draws"] == 0
    assert totals["forfeits"] == 0
    assert totals["halts"] == 2
    assert totals["truncations"] == 0
    assert totals["failed_replays"] == 0

    comp = result.summary["comparisons"][0]
    assert comp["bots"] == ["heuristic", "first"]
    assert comp["totals"]["both_by_bot"] == {"heuristic": 2, "first": 0}
    by_deck = {row["deck"]: row for row in comp["by_deck"]}
    assert by_deck["Echo"]["both_by_bot"] == {"heuristic": 2, "first": 0}
    assert by_deck["Echo"]["both_p0"] == 0
    assert by_deck["P0Wins"]["both_p0"] == 2
    assert by_deck["P0Wins"]["both_by_bot"] == {"heuristic": 0, "first": 0}
    assert by_deck["Halt"]["halts"] == 2

    # Draws (equal-scoring mirror) and forfeits (hostile crash bot) are counted apart.
    draw_run = tmp_path / "draw-run"
    run(
        make_config(
            draw_run,
            [builtin("first")],
            decks=("Burn", "Burn"),
            pairs=1,
            include_self_play=True,
        )
    )
    draw_result = deal_swap.run_deal_swap(draw_run, out_dir=tmp_path / "draw-out")
    assert draw_result.summary["totals"]["games"] == 2
    assert draw_result.summary["totals"]["draws"] == 2
    assert draw_result.summary["totals"]["both_p0"] == 0
    assert draw_result.summary["totals"]["both_same_bot"] == 0

    forfeit_run = tmp_path / "forfeit-run"
    run(
        make_config(
            forfeit_run,
            [builtin("heuristic"), hostile_bot("crash")],
            decks=("Burn", "Burn"),
            pairs=1,
            include_self_play=False,
        )
    )
    forfeit_result = deal_swap.run_deal_swap(forfeit_run, out_dir=tmp_path / "forfeit-out")
    assert forfeit_result.summary["totals"]["games"] == 2
    assert forfeit_result.summary["totals"]["forfeits"] == 2
    assert forfeit_result.summary["totals"]["both_p0"] == 0
    assert forfeit_result.summary["totals"]["both_same_bot"] == 0


def test_games_and_matchup_selection_filters_and_errors(tmp_path: Path) -> None:
    run_dir = tmp_path / "three-bot-run"
    run(
        make_config(
            run_dir,
            [builtin("uniform", seed=3), builtin("heuristic"), builtin("first")],
            decks=("Echo", "Echo"),
            pairs=1,
            include_self_play=False,
        )
    )
    # 3 matchups x 2 games = 6 games total; heuristic vs first are games 4 and 5.
    result = deal_swap.run_deal_swap(
        run_dir,
        out_dir=tmp_path / "selected-out",
        matchup=("heuristic", "first"),
        games=[4],
    )
    assert result.summary["selection"]["game_indices"] == [4]
    assert result.summary["totals"]["games"] == 1

    # Game 0 belongs to uniform vs heuristic, not heuristic vs first.
    with pytest.raises(TournamentError, match="is not in matchup"):
        deal_swap.run_deal_swap(
            run_dir,
            out_dir=tmp_path / "bad-combo",
            matchup=("heuristic", "first"),
            games=[0],
        )

    # Unknown bot name.
    with pytest.raises(TournamentError, match="unknown bot"):
        deal_swap.run_deal_swap(
            run_dir,
            out_dir=tmp_path / "bad-bot",
            matchup=("ghost", "first"),
        )


def test_summarize_pairs_covers_every_plain_count_category() -> None:
    bot_a = ("alpha", "1" * 64)
    bot_b = ("beta", "2" * 64)
    forfeit_adj = Adjudication(kind="forfeit", cause="agent_error", loser_seat="p1", detail="crash")
    halt_adj = Adjudication(kind="halt", detail="engine error")

    pairs = [
        # 0: both_p0 (p0 won original as alpha, p0 won swapped replay as beta)
        deal_swap.PairedGame(
            original=_make_row(game_index=0, p0=bot_a, p1=bot_b, deck_names=("Burn", "Burn"), outcome="p0_win", winner="p0"),
            replay=_make_row(game_index=0, p0=bot_b, p1=bot_a, deck_names=("Burn", "Burn"), outcome="p0_win", winner="p0"),
        ),
        # 1: both_p1 (p1 won original as beta, p1 won swapped replay as alpha)
        deal_swap.PairedGame(
            original=_make_row(game_index=1, p0=bot_a, p1=bot_b, deck_names=("Burn", "Burn"), outcome="p1_win", winner="p1"),
            replay=_make_row(game_index=1, p0=bot_b, p1=bot_a, deck_names=("Burn", "Burn"), outcome="p1_win", winner="p1"),
        ),
        # 2: both_bot alpha (alpha won original as p0 and replay as p1)
        deal_swap.PairedGame(
            original=_make_row(game_index=2, p0=bot_a, p1=bot_b, deck_names=("Elves", "Elves"), outcome="p0_win", winner="p0"),
            replay=_make_row(game_index=2, p0=bot_b, p1=bot_a, deck_names=("Elves", "Elves"), outcome="p1_win", winner="p1"),
        ),
        # 3: both_bot beta (beta won original as p1 and replay as p0)
        deal_swap.PairedGame(
            original=_make_row(game_index=3, p0=bot_a, p1=bot_b, deck_names=("Elves", "Elves"), outcome="p1_win", winner="p1"),
            replay=_make_row(game_index=3, p0=bot_b, p1=bot_a, deck_names=("Elves", "Elves"), outcome="p0_win", winner="p0"),
        ),
        # 4: draw (original win, replay draw)
        deal_swap.PairedGame(
            original=_make_row(game_index=4, p0=bot_a, p1=bot_b, deck_names=("Burn", "Elves"), outcome="p0_win", winner="p0"),
            replay=_make_row(game_index=4, p0=bot_b, p1=bot_a, deck_names=("Burn", "Elves"), outcome="draw", winner=None),
        ),
        # 5: forfeit (forfeit kept apart even though p0 won both)
        deal_swap.PairedGame(
            original=_make_row(game_index=5, p0=bot_a, p1=bot_b, deck_names=("Burn", "Burn"), outcome="p0_win",
                               classification="forfeit", winner="p0", reason="forfeit:agent_error", adjudication=forfeit_adj),
            replay=_make_row(game_index=5, p0=bot_b, p1=bot_a, deck_names=("Burn", "Burn"), outcome="p0_win", winner="p0"),
        ),
        # 6: halted
        deal_swap.PairedGame(
            original=_make_row(game_index=6, p0=bot_a, p1=bot_b, deck_names=("Burn", "Burn"), outcome="p0_win", winner="p0"),
            replay=_make_row(game_index=6, p0=bot_b, p1=bot_a, deck_names=("Burn", "Burn"), outcome="halted",
                             classification="halted", winner=None, reason="host_engine_fault:error", adjudication=halt_adj),
        ),
        # 7: truncated
        deal_swap.PairedGame(
            original=_make_row(game_index=7, p0=bot_a, p1=bot_b, deck_names=("Burn", "Burn"), outcome="truncated",
                               classification="truncated", winner=None, reason="max_steps"),
            replay=_make_row(game_index=7, p0=bot_b, p1=bot_a, deck_names=("Burn", "Burn"), outcome="p0_win", winner="p0"),
        ),
        # 8: failed replay
        deal_swap.PairedGame(
            original=_make_row(game_index=8, p0=bot_a, p1=bot_b, deck_names=("Elves", "Elves"), outcome="p0_win", winner="p0"),
            replay=None,
            replay_error="RuntimeError: worker died",
        ),
        # 9: self-play split (p0 won original, p1 won replay)
        deal_swap.PairedGame(
            original=_make_row(game_index=9, p0=bot_a, p1=bot_a, deck_names=("Burn", "Burn"), outcome="p0_win", winner="p0"),
            replay=_make_row(game_index=9, p0=bot_a, p1=bot_a, deck_names=("Burn", "Burn"), outcome="p1_win", winner="p1"),
        ),
    ]

    summary = deal_swap.summarize_pairs(pairs, same_seats=False, bot_order={"alpha": 0, "beta": 1})
    totals = summary["totals"]
    assert totals["games"] == 10
    assert totals["both_p0"] == 1
    assert totals["both_p1"] == 1
    assert totals["both_same_bot"] == 2
    assert totals["split"] == 1
    assert totals["draws"] == 1
    assert totals["forfeits"] == 1
    assert totals["halts"] == 1
    assert totals["truncations"] == 1
    assert totals["failed_replays"] == 1

    # Per comparison counts use bot names.
    by_bots = {tuple(comp["bots"]): comp for comp in summary["comparisons"]}
    ab = by_bots[("alpha", "beta")]["totals"]
    assert ab["games"] == 9
    assert ab["both_p0"] == 1
    assert ab["both_p1"] == 1
    assert ab["both_by_bot"] == {"alpha": 1, "beta": 1}
    assert ab["draws"] == 1
    assert ab["forfeits"] == 1
    assert ab["halts"] == 1
    assert ab["truncations"] == 1
    assert ab["failed_replays"] == 1

    aa = by_bots[("alpha", "alpha")]["totals"]
    assert aa["games"] == 1
    assert aa["split"] == 1
    assert aa["both_by_bot"] == {}

    markdown = deal_swap.render_markdown(summary)
    assert "Both alpha" in markdown
    assert "Both beta" in markdown
    assert "Burn vs Elves" in markdown
    assert "deal decided" not in markdown.lower()
    assert "pilot decided" not in markdown.lower()


def test_swapped_replay_runs_fresh_processes_and_assigns_seat_seeds(tmp_path: Path) -> None:
    log_a = tmp_path / "seed-log-a.jsonl"
    log_b = tmp_path / "seed-log-b.jsonl"
    bot_script = tmp_path / "seed_logger_bot.py"
    bot_script.write_text(
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "from spellbench.bot import serve\n"
        "log_file = Path(sys.argv[1])\n"
        "bot_name = sys.argv[2]\n"
        "class LoggerBot:\n"
        "    def on_game_start(self, game):\n"
        "        entry = {'pid': os.getpid(), 'bot': bot_name, 'game_id': game.game_id, "
        "'seat': game.seat, 'agent_seed': game.agent_seed}\n"
        "        with open(log_file, 'a', encoding='utf-8') as handle:\n"
        "            handle.write(json.dumps(entry) + '\\n')\n"
        "    def choose(self, decision):\n"
        "        return decision.candidates[0].candidate_id\n"
        "    def on_game_over(self, game_over):\n"
        "        return None\n"
        "raise SystemExit(serve(LoggerBot(), name=bot_name, version='1.0.0'))\n",
        encoding="utf-8",
    )
    from arena_helpers import FAKE_ENGINE, subprocess_bot

    run_dir = tmp_path / "run"
    bot_a = subprocess_bot("logger-a", [sys.executable, str(bot_script), str(log_a), "logger-a"])
    bot_b = subprocess_bot("logger-b", [sys.executable, str(bot_script), str(log_b), "logger-b"])
    config = make_config(run_dir, [bot_a, bot_b], decks=("Echo", "Echo"), pairs=1, include_self_play=False)
    config["engine"]["command"] = [sys.executable, "${TEST_FAKE_ENGINE}"]
    env = {"TEST_FAKE_ENGINE": str(FAKE_ENGINE)}
    run(config, resolve=lambda text: text.replace("${TEST_FAKE_ENGINE}", str(FAKE_ENGINE)))

    orig_entries = [
        json.loads(line)
        for path in (log_a, log_b)
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    orig_pids = {entry["pid"] for entry in orig_entries}
    log_a.write_text("", encoding="utf-8")
    log_b.write_text("", encoding="utf-8")

    result = deal_swap.run_deal_swap(run_dir, out_dir=tmp_path / "out", games=[0], environ=env)
    assert result.failed_replays == 0

    replay_entries = [
        json.loads(line)
        for path in (log_a, log_b)
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    assert len(replay_entries) == 2
    by_seat = {entry["seat"]: entry for entry in replay_entries}
    # Original game 0 had p0=logger-a, p1=logger-b; swapped replay has p0=logger-b, p1=logger-a.
    assert by_seat["p0"]["bot"] == "logger-b"
    assert by_seat["p1"]["bot"] == "logger-a"
    # Fresh processes were spawned for the replay.
    assert {entry["pid"] for entry in replay_entries}.isdisjoint(orig_pids)
    # Agent seeds follow the seat (seat_seed policy).
    assert by_seat["p0"]["agent_seed"] == TEST_RUN_SECRET.agent_seed(0, "p0")
    assert by_seat["p1"]["agent_seed"] == TEST_RUN_SECRET.agent_seed(0, "p1")


def test_cli_deal_swap_usage_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run_dir = str(tmp_path / "run")
    out_dir = str(tmp_path / "out")
    for argv in (
        ["deal-swap"],
        ["deal-swap", run_dir],
        ["deal-swap", "--out", out_dir],
        ["deal-swap", run_dir, "--out", out_dir, "--matchup", "onlyone"],
        ["deal-swap", run_dir, "--out", out_dir, "--matchup", "a,b,c"],
        ["deal-swap", run_dir, "--out", out_dir, "--games", "notanint"],
        ["deal-swap", run_dir, "--out", out_dir, "--games", "0,"],
        ["deal-swap", run_dir, "--out", out_dir, "--workers", "0"],
        ["deal-swap", run_dir, "--out", out_dir, "--workers", "abc"],
        ["deal-swap", run_dir, "--out", out_dir, "--unknown"],
    ):
        assert cli.main(argv) == 2, argv
        assert "usage:" in capsys.readouterr().err
