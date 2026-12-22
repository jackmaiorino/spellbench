"""Tests for the unrated deal-swap replay diagnostic (issue #348)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from spellbench.arena import cli, deal_swap, engine_records, runner, store
from spellbench.arena.config import BotSpec, TournamentError
from spellbench.arena.executor import ExecutionResult
from spellbench.arena.ledger import Adjudication, LedgerDeck, LedgerRow, LedgerSeat
from spellbench.arena.machine import usable_cpus
from spellbench.arena.snapshot import files_identity
from spellbench.arena.throughput import ThroughputError
from spellbench.arena.validate import REVEAL_NAME, REVEAL_SCHEMA, WITHHELD_REASON, validate_tournament_dir
from spellbench.bench import pinning
from spellbench.bench.run import GuardError
from spellbench.file_pins import PinningError

from arena_helpers import (
    FAKE_ENGINE,
    TEST_RUN_SECRET,
    builtin,
    hostile_bot,
    ledger_rows,
    make_config,
    manifest,
    roomy_machine,
    run,
    subprocess_bot,
)


@pytest.fixture(autouse=True)
def _roomy_machine(monkeypatch: pytest.MonkeyPatch) -> None:
    """``deal-swap`` plans launches through ``plan_for``: fake the disk reserve unless a test overrides it."""
    roomy_machine(monkeypatch)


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
        LedgerDeck(
            deck_id="sha256:" + hashlib.sha256(deck_names[0].encode()).hexdigest(),
            name=deck_names[0],
            catalog_id=deck_names[0],
        ),
        LedgerDeck(
            deck_id="sha256:" + hashlib.sha256(deck_names[1].encode()).hexdigest(),
            name=deck_names[1],
            catalog_id=deck_names[1],
        ),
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


def _wrapper_engine(path: Path, extra_args: list[str]) -> Path:
    """Write a small engine wrapper script invoking ``fake_v2_engine`` with ``extra_args``."""
    path.write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(FAKE_ENGINE.parent)!r})\n"
        "import fake_v2_engine\n"
        f"raise SystemExit(fake_v2_engine.serve({extra_args!r} + sys.argv[1:]))\n",
        encoding="utf-8",
    )
    return path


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

    # Output files exist only under --out, with plan/ retained and no manifest, ratings, or INCOMPLETE.json.
    names = sorted(path.name for path in out_dir.iterdir())
    assert names == sorted(
        [deal_swap.SUMMARY_MD_NAME, deal_swap.PLAN_DIR_NAME, deal_swap.REPLAYS_NAME, deal_swap.SUMMARY_JSON_NAME]
    )
    assert (out_dir / deal_swap.PLAN_DIR_NAME).is_dir()
    assert not (out_dir / deal_swap.INCOMPLETE_NAME).exists()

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


def test_same_seats_reproduces_original_game_digests_with_workers_and_seed_dependent_bot(tmp_path: Path) -> None:
    # A subprocess bot whose choices depend directly on game.agent_seed (bit k picks play_land vs pass).
    bot_script = tmp_path / "seed_choice_bot.py"
    bot_script.write_text(
        "import sys\n"
        "from spellbench.bot import serve\n"
        "class SeedChoiceBot:\n"
        "    def __init__(self):\n"
        "        self._seed = 0\n"
        "        self._step = 0\n"
        "    def on_game_start(self, game):\n"
        "        self._seed = game.agent_seed or 0\n"
        "        self._step = 0\n"
        "    def choose(self, decision):\n"
        "        pick = (self._seed >> self._step) & 1\n"
        "        self._step += 1\n"
        "        return decision.candidates[pick % len(decision.candidates)].candidate_id\n"
        "    def on_game_over(self, game_over):\n"
        "        return None\n"
        "raise SystemExit(serve(SeedChoiceBot(), name='seed-choice', version='1.0.0'))\n",
        encoding="utf-8",
    )

    run_dir = tmp_path / "run"
    out_dir = tmp_path / "same-seats-out"
    seed_bot = subprocess_bot("seed-choice", [sys.executable, str(bot_script)])
    # Use sequential core accounting so per_game_cores == 1 (under default concurrent accounting a
    # subprocess bot reserves 3 cores per game, capping workers to 4 // 3 == 1 on 4-vCPU CI runners).
    run(
        make_config(
            run_dir,
            [seed_bot, builtin("heuristic"), builtin("first")],
            deck_pool=("Echo", "Burn"),
            pairs=2,
            include_self_play=False,
            core_accounting="sequential",
        )
    )
    originals = {row["game_index"]: row for row in ledger_rows(run_dir)}

    result = deal_swap.run_deal_swap(
        run_dir,
        out_dir=out_dir,
        matchup=("seed-choice", "heuristic"),
        workers=2,
        same_seats=True,
    )
    assert result.failed_replays == 0
    assert result.summary["mode"] == "same_seats"
    assert result.summary["selection"]["workers"] == min(2, usable_cpus())
    assert result.summary["totals"]["games"] == 4
    assert result.summary["totals"]["digest_matches"] == 4
    assert result.summary["totals"]["digest_mismatches"] == 0
    assert "do not sum to the game count" in result.markdown

    replays = [json.loads(line) for line in result.replays_path.read_text(encoding="utf-8").splitlines()]
    assert len(replays) == 4
    for entry in replays:
        orig = originals[entry["game_index"]]
        repl = entry["replay"]
        assert repl["game_digest"] == orig["game_digest"]
        assert entry["comparison"]["same_digest"] is True
        assert repl["seats"] == orig["seats"]


def test_refuses_unrevealed_withheld_mismatched_missing_commitment_tampered_and_non_v2_runs(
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
    with pytest.raises(TournamentError, match="reveals no run secret"):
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

    # 5. Missing COMMITMENT.json is refused (Finding 4).
    no_commitment_run = tmp_path / "no-commitment-run"
    run(make_config(no_commitment_run, [builtin("heuristic"), builtin("first")], pairs=1, include_self_play=False))
    (no_commitment_run / store.COMMITMENT_NAME).unlink()
    with pytest.raises(TournamentError, match="no readable commitment"):
        deal_swap.run_deal_swap(no_commitment_run, out_dir=tmp_path / "out-no-commit")

    # 6. Tampered published file fails manifest file digest check (Finding 5).
    tampered_run = tmp_path / "tampered-run"
    run(make_config(tampered_run, [builtin("heuristic"), builtin("first")], pairs=1, include_self_play=False))
    cfg_path = tampered_run / store.CONFIG_NAME
    cfg_doc = store.read_json(cfg_path)
    cfg_doc["workers"] = 2
    store.write_json_atomic(cfg_path, cfg_doc)
    with pytest.raises(TournamentError, match="digest mismatch: config.json"):
        deal_swap.run_deal_swap(tampered_run, out_dir=tmp_path / "out-tampered")

    # 7. Non-v2 manifest schema.
    v1_run = tmp_path / "v1-run"
    v1_run.mkdir()
    store.write_json_atomic(v1_run / store.MANIFEST_NAME, {"schema": "spellbench-tournament/v1"})
    with pytest.raises(TournamentError, match="protocol v2"):
        deal_swap.run_deal_swap(v1_run, out_dir=tmp_path / "out5")


def test_refuses_engine_identity_and_evaluation_engine_identity_mismatches(tmp_path: Path) -> None:
    # 1. ${TEST_ENGINE} resolving to another engine build (different hello engine name) is refused up front.
    engine_a = _wrapper_engine(tmp_path / "engine_a.py", ["--name", "engine-alpha"])
    engine_b = _wrapper_engine(tmp_path / "engine_b.py", ["--name", "engine-beta"])
    run_dir = tmp_path / "run-engine-drift"
    cfg = make_config(run_dir, [builtin("heuristic"), builtin("first")], decks=("Echo", "Echo"), pairs=1,
                      include_self_play=False)
    cfg["engine"]["command"] = [sys.executable, "${TEST_ENGINE}"]
    run(cfg, resolve=lambda text: text.replace("${TEST_ENGINE}", str(engine_a)))

    out_dir = tmp_path / "out-engine-drift"
    with pytest.raises(TournamentError, match="engine identity drifted"):
        deal_swap.run_deal_swap(run_dir, out_dir=out_dir, environ={"TEST_ENGINE": str(engine_b)})
    assert not out_dir.exists()

    # 2. evaluation_engine_identity mismatch (modified engine file with same engine name) is refused up front.
    engine_v1 = _wrapper_engine(tmp_path / "engine_v1.py", ["--name", "same-engine"])
    engine_v2 = tmp_path / "engine_v2.py"
    engine_v2.write_text(engine_v1.read_text(encoding="utf-8") + "# changed bytes\n", encoding="utf-8")
    expected_identity = files_identity(pinning.engine_files((sys.executable, str(engine_v1))))

    eval_run_dir = tmp_path / "run-eval-engine-id"
    eval_cfg = make_config(
        eval_run_dir,
        [builtin("uniform"), builtin("heuristic"), builtin("first")],
        decks=("Echo", "Echo"),
        pairs=1,
        include_self_play=False,
        opponent_panel=["uniform", "heuristic"],
        evaluation_version="test-v1",
        evaluation_engine_identity=expected_identity,
    )
    eval_cfg["engine"]["command"] = [sys.executable, "${TEST_ENGINE}"]
    run(eval_cfg, resolve=lambda text: text.replace("${TEST_ENGINE}", str(engine_v1)))

    out_eval = tmp_path / "out-eval-engine-id"
    with pytest.raises(GuardError, match="engine inputs changed"):
        deal_swap.run_deal_swap(
            eval_run_dir,
            out_dir=out_eval,
            matchup=("heuristic", "first"),
            environ={"TEST_ENGINE": str(engine_v2)},
        )
    assert not out_eval.exists()


def test_refuses_bot_identity_checkpoint_and_evaluation_identity_mismatches(tmp_path: Path) -> None:
    bot_script = tmp_path / "simple_bot.py"
    bot_script.write_text(
        "from spellbench.bot import serve\n"
        "raise SystemExit(serve(lambda d: d.candidates[0].candidate_id, name='ckpt-bot', version='1.0.0'))\n",
        encoding="utf-8",
    )
    ckpt = tmp_path / "weights.bin"
    ckpt.write_bytes(b"original-weights-v1")

    # 1. Changed checkpoint bytes changes bot_id and is refused before any replay game.
    run_dir = tmp_path / "run-ckpt"
    bot = subprocess_bot("ckpt-bot", [sys.executable, str(bot_script)], checkpoint=str(ckpt))
    run(make_config(run_dir, [builtin("heuristic"), bot], decks=("Echo", "Echo"), pairs=1, include_self_play=False))

    ckpt.write_bytes(b"tampered-weights-v2")
    out_dir = tmp_path / "out-ckpt"
    with pytest.raises(TournamentError, match="bot 'ckpt-bot' identity mismatch"):
        deal_swap.run_deal_swap(run_dir, out_dir=out_dir)
    assert not out_dir.exists()

    # 2. Changed bot script bytes breaks evaluation_identity even without a checkpoint.
    bot_script_v2 = tmp_path / "eval_bot.py"
    bot_script_v2.write_text(
        "from spellbench.bot import serve\n"
        "raise SystemExit(serve(lambda d: d.candidates[0].candidate_id, name='eval-bot', version='1.0.0'))\n",
        encoding="utf-8",
    )
    bot_eval_id = files_identity(pinning.engine_files((sys.executable, str(bot_script_v2))))
    eval_run_dir = tmp_path / "run-bot-eval-id"
    eval_bot = subprocess_bot(
        "eval-bot",
        [sys.executable, str(bot_script_v2)],
        evaluation_identity=bot_eval_id,
    )
    run(
        make_config(
            eval_run_dir,
            [builtin("heuristic"), eval_bot],
            decks=("Echo", "Echo"),
            pairs=1,
            include_self_play=False,
        )
    )
    bot_script_v2.write_text(bot_script_v2.read_text(encoding="utf-8") + "# modified\n", encoding="utf-8")
    out_eval = tmp_path / "out-bot-eval-id"
    with pytest.raises(GuardError, match="bot 'eval-bot' inputs changed"):
        deal_swap.run_deal_swap(eval_run_dir, out_dir=out_eval)
    assert not out_eval.exists()

    # 3. Direct classify_pair precondition refuses mismatched bot_ids for the same bot name.
    orig = _make_row(game_index=0, p0=("alpha", "1" * 64), p1=("beta", "2" * 64), outcome="p0_win", winner="p0")
    repl = _make_row(game_index=0, p0=("beta", "2" * 64), p1=("alpha", "9" * 64), outcome="p1_win", winner="p1")
    with pytest.raises(ValueError, match="identity mismatch"):
        deal_swap.classify_pair(orig, repl, same_seats=False)


@pytest.mark.parametrize(
    ("case_id", "command", "tags"),
    [
        ("tag-hosted-llm", [sys.executable, "neutral_bot.py"], ("hosted-llm",)),
        ("tag-contains-llm", [sys.executable, "neutral_bot.py"], ("custom-LLM-agent",)),
        ("module-spellbench-llm", [sys.executable, "-m", "spellbench.llm", "--model", "demo"], ()),
        ("module-spellbench-llm-hosted", [sys.executable, "-m", "spellbench.llm.hosted", "--model", "demo"], ()),
        ("path-spellbench-llm-posix", [sys.executable, "/opt/repo/spellbench/llm/hosted.py"], ()),
        ("path-spellbench-llm-windows", [sys.executable, r"C:\repo\spellbench\llm\hosted.py"], ()),
        ("tool-llm-prefix", [sys.executable, "/opt/tools/llm_custom.py"], ()),
        ("placeholder-llm", [sys.executable, "${SPELLBENCH_LLM_HOSTED}"], ()),
        ("flag-run-budget", [sys.executable, "neutral_bot.py", "--run-budget", "budget.db"], ()),
        ("flag-run-budget-eq", [sys.executable, "neutral_bot.py", "--run-budget=budget.db"], ()),
        ("flag-base-url", [sys.executable, "neutral_bot.py", "--base-url", "https://example.invalid"], ()),
        ("flag-api-key-env", [sys.executable, "neutral_bot.py", "--api-key-env", "API_KEY"], ()),
        ("flag-provider", [sys.executable, "neutral_bot.py", "--provider", "chatgpt-plan"], ()),
        ("flag-credentials", [sys.executable, "neutral_bot.py", "--credentials", "creds.json"], ()),
        ("flag-broker-stdio", [sys.executable, "neutral_bot.py", "--broker-stdio"], ()),
    ],
)
def test_is_hosted_bot_detection_rules(case_id: str, command: list[str], tags: tuple[str, ...]) -> None:
    spec = BotSpec(
        name="candidate",
        version="1.0.0",
        type="subprocess",
        command=tuple(command),
        owner="spellbench",
        training_style_tags=tags,
    )
    assert deal_swap._is_hosted_bot(spec), case_id
    with pytest.raises(TournamentError, match="hosted-model"):
        deal_swap._refuse_hosted_entrants([spec])


@pytest.mark.parametrize(
    ("case_id", "rel_script", "extra_args", "tags"),
    [
        ("tag-llm", "neutral_bot.py", [], ["my-llm"]),
        ("path-spellbench-llm", "spellbench/llm/hosted.py", [], []),
        ("tool-llm-prefix", "llm_wrapper.py", [], []),
        ("flag-run-budget", "neutral_bot.py", ["--run-budget=budget.db"], []),
        ("flag-base-url", "neutral_bot.py", ["--base-url", "https://example.invalid"], []),
        ("flag-api-key-env", "neutral_bot.py", ["--api-key-env", "OPENAI_API_KEY"], []),
        ("flag-provider", "neutral_bot.py", ["--provider", "chatgpt-plan"], []),
        ("flag-credentials", "neutral_bot.py", ["--credentials", "creds.json"], []),
        ("flag-broker-stdio", "neutral_bot.py", ["--broker-stdio"], []),
    ],
)
def test_refuses_hosted_model_entrants_outright(
    tmp_path: Path,
    case_id: str,
    rel_script: str,
    extra_args: list[str],
    tags: list[str],
) -> None:
    bot_script = tmp_path / rel_script
    bot_script.parent.mkdir(parents=True, exist_ok=True)
    bot_script.write_text(
        "from spellbench.bot import serve\n"
        "raise SystemExit(serve(lambda d: d.candidates[0].candidate_id, name='neutral-entrant', version='1.0.0'))\n",
        encoding="utf-8",
    )
    run_dir = tmp_path / f"run-{case_id}"
    entrant = subprocess_bot(
        "neutral-entrant",
        [sys.executable, str(bot_script), *extra_args],
        training_style_tags=tags,
    )
    run(
        make_config(
            run_dir,
            [builtin("heuristic"), entrant],
            decks=("Echo", "Echo"),
            pairs=1,
            include_self_play=False,
        )
    )
    out_dir = tmp_path / f"out-{case_id}"
    with pytest.raises(TournamentError, match="hosted-model"):
        deal_swap.run_deal_swap(run_dir, out_dir=out_dir)
    assert not out_dir.exists()


def test_planning_strips_recording_env_variables(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    run(
        make_config(
            run_dir,
            [builtin("heuristic"), builtin("first")],
            decks=("Echo", "Echo"),
            pairs=1,
            include_self_play=False,
        )
    )
    # Planning strips SPELLBENCH_ENGINE_RECORDING(_SHA256) so operator recording is never touched.
    bogus_recording_env = {
        engine_records.CONFIG_ENV: str(tmp_path / "nonexistent-recording.json"),
        engine_records.HASH_ENV: "0" * 64,
    }
    out_dir = tmp_path / "out-no-recording"
    result = deal_swap.run_deal_swap(
        run_dir,
        out_dir=out_dir,
        environ=bogus_recording_env,
    )
    assert result.failed_replays == 0
    names = sorted(path.name for path in out_dir.iterdir())
    assert names == sorted(
        [deal_swap.SUMMARY_MD_NAME, deal_swap.PLAN_DIR_NAME, deal_swap.REPLAYS_NAME, deal_swap.SUMMARY_JSON_NAME]
    )


def test_racing_mkdir_refuses_and_leaves_other_directory_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = tmp_path / "run"
    run(
        make_config(
            run_dir,
            [builtin("heuristic"), builtin("first")],
            decks=("Echo", "Echo"),
            pairs=1,
            include_self_play=False,
        )
    )

    # 1. Race between _check_out_dir and _create_out_dir: winner creates --out and writes a file during preflight.
    out_race1 = tmp_path / "race-out-1"
    winner_file1 = out_race1 / "winner.txt"
    real_preflight = deal_swap.preflight

    def preflight_with_race(*args, **kwargs):
        setup = real_preflight(*args, **kwargs)
        out_race1.mkdir()
        winner_file1.write_text("winner-1", encoding="utf-8")
        return setup

    monkeypatch.setattr(deal_swap, "preflight", preflight_with_race)
    with pytest.raises(store.StoreError, match="already exists"):
        deal_swap.run_deal_swap(run_dir, out_dir=out_race1)
    assert [path.name for path in out_race1.iterdir()] == ["winner.txt"]
    assert winner_file1.read_text(encoding="utf-8") == "winner-1"

    # 2. Race directly on os.mkdir: loser refuses without touching winner's directory or writing INCOMPLETE.json.
    monkeypatch.setattr(deal_swap, "preflight", real_preflight)
    out_race2 = tmp_path / "race-out-2"
    winner_file2 = out_race2 / "winner.txt"
    target_abs = Path(os.path.abspath(out_race2))
    real_os_mkdir = os.mkdir

    def mkdir_with_race(path, *args, **kwargs) -> None:
        if Path(os.path.abspath(path)) == target_abs:
            real_os_mkdir(path, *args, **kwargs)
            winner_file2.write_text("winner-2", encoding="utf-8")
            raise FileExistsError(str(path))
        real_os_mkdir(path, *args, **kwargs)

    monkeypatch.setattr(os, "mkdir", mkdir_with_race)
    with pytest.raises(store.StoreError, match="already exists"):
        deal_swap.run_deal_swap(run_dir, out_dir=out_race2)
    assert [path.name for path in out_race2.iterdir()] == ["winner.txt"]
    assert winner_file2.read_text(encoding="utf-8") == "winner-2"


def _make_dir_junction_or_symlink(link_path: Path, target_dir: Path) -> None:
    """Create a directory junction on Windows or symlink on POSIX; skip if the host disallows both."""
    if os.name == "nt":
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link_path), str(target_dir)],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            return
    try:
        os.symlink(target_dir, link_path, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"host cannot create directory junction or symlink: {exc}")


def test_refuses_linked_parent_and_python311_link_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = tmp_path / "run"
    run(
        make_config(
            run_dir,
            [builtin("heuristic"), builtin("first")],
            decks=("Echo", "Echo"),
            pairs=1,
            include_self_play=False,
        )
    )
    real_parent = tmp_path / "real-parent"
    real_parent.mkdir()
    nested = real_parent / "nested"
    nested.mkdir()
    linked_parent = tmp_path / "linked-parent"
    _make_dir_junction_or_symlink(linked_parent, real_parent)

    # 1. Direct linked parent is refused and target remains untouched.
    with pytest.raises(TournamentError, match="symbolic link or junction"):
        deal_swap.run_deal_swap(run_dir, out_dir=linked_parent / "out")
    assert [path.name for path in real_parent.iterdir()] == ["nested"]

    # 2. Linked ancestor above an existing child directory is also refused.
    with pytest.raises(TournamentError, match="symbolic link or junction"):
        deal_swap.run_deal_swap(run_dir, out_dir=linked_parent / "nested" / "out")
    assert list(nested.iterdir()) == []

    # 3. Link hidden behind a '..' traversal is refused before normalization.
    with pytest.raises(TournamentError, match="parent-directory"):
        deal_swap.run_deal_swap(run_dir, out_dir=linked_parent / ".." / "out-via-link")
    assert not (tmp_path / "out-via-link").exists()

    # 4. Python 3.11 compatibility: with Path.is_junction and os.path.isjunction removed, link check still works.
    for cls in type(linked_parent).__mro__:
        if "is_junction" in cls.__dict__:
            monkeypatch.delattr(cls, "is_junction")
    monkeypatch.delattr(os.path, "isjunction", raising=False)
    assert not hasattr(linked_parent, "is_junction")
    assert not hasattr(Path, "is_junction")
    assert not hasattr(os.path, "isjunction")
    assert deal_swap._is_link_or_junction(real_parent) is False
    assert deal_swap._is_link_or_junction(linked_parent) is True
    with pytest.raises(TournamentError, match="symbolic link or junction"):
        deal_swap.run_deal_swap(run_dir, out_dir=linked_parent / "out-py311")
    assert [path.name for path in real_parent.iterdir()] == ["nested"]


def test_refuses_dotdot_components_and_unreadable_ancestor_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = tmp_path / "run"
    run(
        make_config(
            run_dir,
            [builtin("heuristic"), builtin("first")],
            decks=("Echo", "Echo"),
            pairs=1,
            include_self_play=False,
        )
    )

    # 1. Raw '..' path components are refused before normalization, including through a missing segment.
    for bad_out in (
        tmp_path / "missing" / ".." / "out-via-missing",
        Path("..") / "out-relative",
        tmp_path / "sub" / "..",
    ):
        with pytest.raises(TournamentError, match="parent-directory"):
            deal_swap.run_deal_swap(run_dir, out_dir=bad_out)
    assert not (tmp_path / "out-via-missing").exists()

    # 2. Unreadable existing ancestor metadata (lstat OSError) is refused rather than treated as plain;
    #    a missing path (FileNotFoundError) is still treated as absent.
    guarded = tmp_path / "guarded-parent"
    guarded.mkdir()
    child = guarded / "child"
    child.mkdir()
    guarded_abs = Path(os.path.abspath(guarded))
    real_lstat = os.lstat

    def lstat_failing_on_guarded(path, *args, **kwargs):
        if Path(os.path.abspath(path)) == guarded_abs:
            raise PermissionError(f"simulated access denied: {path}")
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", lstat_failing_on_guarded)
    assert deal_swap._is_link_or_junction(tmp_path / "absent-path") is False
    with pytest.raises(PermissionError):
        deal_swap._is_link_or_junction(guarded)

    with pytest.raises(TournamentError, match="cannot inspect --out parent ancestry"):
        deal_swap.run_deal_swap(run_dir, out_dir=guarded / "out")
    assert [path.name for path in guarded.iterdir()] == ["child"]

    with pytest.raises(TournamentError, match="cannot inspect --out parent ancestry"):
        deal_swap.run_deal_swap(run_dir, out_dir=child / "out")
    assert list(child.iterdir()) == []


def test_exclusive_creation_never_overwrites_preexisting_output_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = tmp_path / "run"
    run(
        make_config(
            run_dir,
            [builtin("heuristic"), builtin("first")],
            decks=("Echo", "Echo"),
            pairs=1,
            include_self_play=False,
        )
    )
    from spellbench.bench import run as bench_run

    # 1. Pre-existing replays.jsonl injected right before exclusive open is never overwritten or truncated.
    out_replays = tmp_path / "race-replays-out"
    sentinel_replays = b"preexisting-replays-do-not-overwrite\n"
    real_plan_for = bench_run.plan_for

    def plan_then_inject_replays(*args, **kwargs):
        allocation = real_plan_for(*args, **kwargs)
        (out_replays / deal_swap.REPLAYS_NAME).write_bytes(sentinel_replays)
        return allocation

    monkeypatch.setattr(bench_run, "plan_for", plan_then_inject_replays)
    with pytest.raises(store.StoreError, match="already exists"):
        deal_swap.run_deal_swap(run_dir, out_dir=out_replays)
    assert (out_replays / deal_swap.REPLAYS_NAME).read_bytes() == sentinel_replays
    assert (out_replays / deal_swap.PLAN_DIR_NAME).is_dir()
    marker = json.loads((out_replays / deal_swap.INCOMPLETE_NAME).read_text(encoding="utf-8"))
    assert marker["schema"] == deal_swap.INCOMPLETE_SCHEMA
    assert marker["rated"] is False
    assert marker["status"] == "incomplete"
    assert marker["error_type"] == "StoreError"

    # 2. Pre-existing summary.json injected right before exclusive write is never overwritten.
    monkeypatch.setattr(bench_run, "plan_for", real_plan_for)
    out_summary = tmp_path / "race-summary-out"
    sentinel_summary = b"preexisting-summary-do-not-overwrite\n"
    real_play_games = runner.play_games

    def play_then_inject_summary(config, setup, contexts, **kwargs):
        res = real_play_games(config, setup, contexts, **kwargs)
        if not kwargs.get("timed"):
            (out_summary / deal_swap.SUMMARY_JSON_NAME).write_bytes(sentinel_summary)
        return res

    monkeypatch.setattr(runner, "play_games", play_then_inject_summary)
    with pytest.raises(store.StoreError, match="already exists"):
        deal_swap.run_deal_swap(run_dir, out_dir=out_summary)
    assert (out_summary / deal_swap.SUMMARY_JSON_NAME).read_bytes() == sentinel_summary
    assert (out_summary / deal_swap.REPLAYS_NAME).is_file()
    assert (out_summary / deal_swap.PLAN_DIR_NAME).is_dir()
    marker2 = json.loads((out_summary / deal_swap.INCOMPLETE_NAME).read_text(encoding="utf-8"))
    assert marker2["schema"] == deal_swap.INCOMPLETE_SCHEMA
    assert marker2["status"] == "incomplete"
    assert marker2["error_type"] == "StoreError"


def test_launch_guard_disk_reserve_and_file_pin_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = tmp_path / "run"
    run(make_config(run_dir, [builtin("heuristic"), builtin("first")], decks=("Echo", "Echo"), pairs=1,
                    include_self_play=False))

    # 1. Breaching the 60 GiB disk reserve refuses the replay, leaves plan/ in place, and writes INCOMPLETE.json.
    roomy_machine(monkeypatch, free=lambda _path: 1024)
    low_disk_out = tmp_path / "low-disk-out"
    with pytest.raises(ThroughputError, match="60 GiB"):
        deal_swap.run_deal_swap(run_dir, out_dir=low_disk_out)
    assert (low_disk_out / deal_swap.PLAN_DIR_NAME).is_dir()
    low_marker = json.loads((low_disk_out / deal_swap.INCOMPLETE_NAME).read_text(encoding="utf-8"))
    assert low_marker["schema"] == deal_swap.INCOMPLETE_SCHEMA
    assert low_marker["status"] == "incomplete"
    assert low_marker["error_type"] == "ThroughputError"

    # 2. Pinning: launch_files are passed to play_games and verified after play.
    roomy_machine(monkeypatch)
    seen_launch_files: list[tuple] = []
    real_play_games = runner.play_games

    def spy_play_games(*args, **kwargs):
        seen_launch_files.append(tuple(kwargs.get("launch_files", ())))
        return real_play_games(*args, **kwargs)

    monkeypatch.setattr(runner, "play_games", spy_play_games)
    result = deal_swap.run_deal_swap(run_dir, out_dir=tmp_path / "pinned-out")
    assert result.failed_replays == 0
    assert seen_launch_files and all(len(files) > 0 for files in seen_launch_files)

    # 3. A pinned engine file modified mid-run is caught by verify_files (PinningError) and writes INCOMPLETE.json.
    mutable_engine = _wrapper_engine(tmp_path / "mutable_engine.py", [])
    mut_run = tmp_path / "mut-run"
    run(make_config(mut_run, [builtin("heuristic"), builtin("first")], engine=mutable_engine,
                    decks=("Echo", "Echo"), pairs=1, include_self_play=False))

    def tamper_during_play(*args, **kwargs):
        res = real_play_games(*args, **kwargs)
        mutable_engine.write_text(mutable_engine.read_text(encoding="utf-8") + "# tampered\n", encoding="utf-8")
        return res

    monkeypatch.setattr(runner, "play_games", tamper_during_play)
    tamper_out = tmp_path / "tamper-out"
    with pytest.raises(PinningError):
        deal_swap.run_deal_swap(mut_run, out_dir=tamper_out)
    assert (tamper_out / deal_swap.PLAN_DIR_NAME).is_dir()
    tamper_marker = json.loads((tamper_out / deal_swap.INCOMPLETE_NAME).read_text(encoding="utf-8"))
    assert tamper_marker["schema"] == deal_swap.INCOMPLETE_SCHEMA
    assert tamper_marker["status"] == "incomplete"
    assert tamper_marker["error_type"] == "PinningError"


def test_a_replay_may_keep_a_smaller_reserve(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run_dir = tmp_path / "run"
    run(make_config(run_dir, [builtin("heuristic"), builtin("first")], decks=("Echo", "Echo"), pairs=1,
                    include_self_play=False))
    roomy_machine(monkeypatch, free=lambda _path: 40 * 2**30)
    result = deal_swap.run_deal_swap(run_dir, out_dir=tmp_path / "out",
                                     environ={**os.environ, "SPELLBENCH_DISK_RESERVE_GIB": "5"})
    assert result.failed_replays == 0


def test_failed_replay_end_to_end_and_interrupted_replay_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = tmp_path / "run"
    run(make_config(run_dir, [builtin("heuristic"), builtin("first")], decks=("Echo", "Echo"), pairs=1,
                    include_self_play=False))

    # 1. Failed replay end to end through cli.main: game 0 succeeds, game 1 fails -> exit 1, failed_replays == 1.
    real_play_games = runner.play_games
    call_count = 0

    def fail_second_game(config, setup, contexts, **kwargs):
        nonlocal call_count
        call_count += 1
        # First call(s) are qualification_play (throwaway secret); last call is the deal-swap replay.
        if kwargs.get("timed"):
            return real_play_games(config, setup, contexts, **kwargs)
        first = real_play_games(config, setup, contexts[:1], **kwargs)
        return ExecutionResult(
            outcomes=first.outcomes,
            stopped="aborted",
            error=RuntimeError("simulated worker crash"),
            warnings=(),
        )

    monkeypatch.setattr(runner, "play_games", fail_second_game)
    failed_out = tmp_path / "failed-out"
    code = cli.main(["deal-swap", str(run_dir), "--out", str(failed_out)])
    assert code == 1
    assert call_count >= 2
    assert not (failed_out / deal_swap.INCOMPLETE_NAME).exists()

    summary = json.loads((failed_out / deal_swap.SUMMARY_JSON_NAME).read_text(encoding="utf-8"))
    assert summary["totals"]["games"] == 2
    assert summary["totals"]["both_same_bot"] == 1
    assert summary["totals"]["failed_replays"] == 1
    replays = [json.loads(line) for line in (failed_out / deal_swap.REPLAYS_NAME).read_text(encoding="utf-8").splitlines()]
    assert replays[0]["comparison"]["category"] == "both_bot"
    assert replays[1]["replay"] is None
    assert replays[1]["comparison"]["category"] == "failed_replay"
    assert "simulated worker crash" in replays[1]["comparison"]["replay_error"]

    # 2. KeyboardInterrupt during play writes INCOMPLETE.json and deletes nothing.
    def interrupt_replay(config, setup, contexts, **kwargs):
        if kwargs.get("timed"):
            return real_play_games(config, setup, contexts, **kwargs)
        return ExecutionResult(outcomes=(), stopped="aborted", error=KeyboardInterrupt(), warnings=())

    monkeypatch.setattr(runner, "play_games", interrupt_replay)
    interrupted_out = tmp_path / "interrupted-out"
    with pytest.raises(KeyboardInterrupt):
        deal_swap.run_deal_swap(run_dir, out_dir=interrupted_out)
    assert interrupted_out.is_dir()
    assert (interrupted_out / deal_swap.PLAN_DIR_NAME).is_dir()
    assert (interrupted_out / deal_swap.REPLAYS_NAME).is_file()
    assert not (interrupted_out / deal_swap.SUMMARY_JSON_NAME).exists()
    marker = json.loads((interrupted_out / deal_swap.INCOMPLETE_NAME).read_text(encoding="utf-8"))
    assert marker == {
        "schema": deal_swap.INCOMPLETE_SCHEMA,
        "diagnostic": deal_swap.DIAGNOSTIC_NAME,
        "rated": False,
        "status": "incomplete",
        "error_type": "KeyboardInterrupt",
        "reason": "interrupted",
    }


def test_refuses_out_inside_benchmarks_overlapping_existing_or_missing_parent(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    run(make_config(run_dir, [builtin("heuristic"), builtin("first")], pairs=1, include_self_play=False))

    # Any path under benchmarks/ or Benchmarks/ is refused with reason, without creating directories.
    for bad_bench_out in (
        tmp_path / "benchmarks" / "pauper-ladder-v3" / "deal-swap",
        tmp_path / "Benchmarks" / "pauper-ladder-v3" / "deal-swap",
    ):
        with pytest.raises(TournamentError, match="published benchmark trees"):
            deal_swap.run_deal_swap(run_dir, out_dir=bad_bench_out)
        assert not bad_bench_out.exists()

    # Missing parent directory is refused and not created.
    missing_parent = tmp_path / "missing-parent"
    with pytest.raises(store.StoreError, match="parent directory does not exist"):
        deal_swap.run_deal_swap(run_dir, out_dir=missing_parent / "out")
    assert not missing_parent.exists()

    # Non-directory parent path is refused.
    file_parent = tmp_path / "parent-is-file"
    file_parent.write_text("not a dir\n", encoding="utf-8")
    with pytest.raises(store.StoreError, match="not a directory"):
        deal_swap.run_deal_swap(run_dir, out_dir=file_parent / "out")

    # Overlapping source run_dir is refused.
    with pytest.raises(TournamentError, match="overlap"):
        deal_swap.run_deal_swap(run_dir, out_dir=run_dir / "nested")

    # Existing empty --out is refused untouched (no INCOMPLETE.json, no plan/).
    existing_empty = tmp_path / "existing-empty"
    existing_empty.mkdir()
    with pytest.raises(store.StoreError, match="already exists"):
        deal_swap.run_deal_swap(run_dir, out_dir=existing_empty)
    assert list(existing_empty.iterdir()) == []

    # Existing non-empty --out is refused untouched.
    existing = tmp_path / "nonempty"
    existing.mkdir()
    keep = existing / "keep.txt"
    keep.write_text("do not overwrite\n", encoding="utf-8")
    with pytest.raises(store.StoreError, match="already exists"):
        deal_swap.run_deal_swap(run_dir, out_dir=existing)
    assert list(existing.iterdir()) == [keep]
    assert keep.read_text(encoding="utf-8") == "do not overwrite\n"

    # Existing regular file at --out is refused untouched.
    existing_file = tmp_path / "existing-file"
    existing_file.write_text("file-sentinel\n", encoding="utf-8")
    with pytest.raises(store.StoreError, match="already exists"):
        deal_swap.run_deal_swap(run_dir, out_dir=existing_file)
    assert existing_file.read_text(encoding="utf-8") == "file-sentinel\n"


def test_summary_counts_per_deck_and_apart_categories_end_to_end(tmp_path: Path) -> None:
    # Multi-deck pool covering bot sweeps (Echo) and seat sweeps (P0Wins).
    run_dir = tmp_path / "mixed-run"
    out_dir = tmp_path / "mixed-out"
    run(
        make_config(
            run_dir,
            [builtin("heuristic"), builtin("first")],
            deck_pool=("Echo", "P0Wins"),
            pairs=2,
            include_self_play=False,
        )
    )
    result = deal_swap.run_deal_swap(run_dir, out_dir=out_dir)
    totals = result.summary["totals"]
    assert totals["games"] == 4
    assert totals["both_p0"] == 2
    assert totals["both_p1"] == 0
    assert totals["both_same_bot"] == 2
    assert totals["split"] == 0
    assert totals["draws"] == 0
    assert totals["forfeits"] == 0
    assert totals["halts"] == 0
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
    log_dir = tmp_path / "seed-logs"
    log_dir.mkdir()
    log_a = log_dir / "logger-a.jsonl"
    log_b = log_dir / "logger-b.jsonl"
    bot_script = tmp_path / "seed_logger_bot.py"
    bot_script.write_text(
        "import json, sys, uuid\n"
        "from pathlib import Path\n"
        "from spellbench.bot import serve\n"
        "process_id = uuid.uuid4().hex\n"
        "log_dir = Path(sys.argv[1])\n"
        "bot_name = sys.argv[2]\n"
        "log_file = log_dir / f'{bot_name}.jsonl'\n"
        "class LoggerBot:\n"
        "    def on_game_start(self, game):\n"
        "        entry = {'process': process_id, 'bot': bot_name, 'game_id': game.game_id, "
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

    run_dir = tmp_path / "run"
    bot_a = subprocess_bot("logger-a", [sys.executable, str(bot_script), str(log_dir), "logger-a"])
    bot_b = subprocess_bot("logger-b", [sys.executable, str(bot_script), str(log_dir), "logger-b"])
    config = make_config(run_dir, [bot_a, bot_b], decks=("Echo", "Echo"), pairs=1, include_self_play=False)
    config["engine"]["command"] = [sys.executable, "${TEST_FAKE_ENGINE}"]
    env = {"TEST_FAKE_ENGINE": str(FAKE_ENGINE)}
    run(config, resolve=lambda text: text.replace("${TEST_FAKE_ENGINE}", str(FAKE_ENGINE)))

    orig_entries = [
        json.loads(line)
        for path in (log_a, log_b)
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    assert {entry["bot"] for entry in orig_entries} == {"logger-a", "logger-b"}
    log_a.write_text("", encoding="utf-8")
    log_b.write_text("", encoding="utf-8")

    result = deal_swap.run_deal_swap(run_dir, out_dir=tmp_path / "out", games=[0], environ=env)
    assert result.failed_replays == 0

    # Filter to the target game_id (qualification_play runs under a throwaway game_id).
    target_game_id = TEST_RUN_SECRET.game_id(0)
    replay_entries = [
        json.loads(line)
        for path in (log_a, log_b)
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    target_entries = [entry for entry in replay_entries if entry["game_id"] == target_game_id]
    assert len(target_entries) == 2
    by_seat = {entry["seat"]: entry for entry in target_entries}
    # Original game 0 had p0=logger-a, p1=logger-b; swapped replay has p0=logger-b, p1=logger-a.
    assert by_seat["p0"]["bot"] == "logger-b"
    assert by_seat["p1"]["bot"] == "logger-a"
    # Windows can recycle a PID as soon as a bot exits. The token is created
    # once at process startup, so reusing a bot for any game still fails here.
    processes = [entry["process"] for entry in orig_entries + replay_entries]
    assert len(set(processes)) == len(processes)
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
        ["deal-swap", run_dir, "--out", out_dir, "--placement"],
        ["deal-swap", run_dir, "--out", out_dir, "--evidence", str(tmp_path / "ev.jsonl")],
        ["deal-swap", run_dir, "--out", out_dir, "--unknown"],
    ):
        assert cli.main(argv) == 2, argv
        assert "usage:" in capsys.readouterr().err
