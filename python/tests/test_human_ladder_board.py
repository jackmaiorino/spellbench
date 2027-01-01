"""A human session against a bot of a ladder board: the session drops the ladder (its rungs and their panel) and plays
its own matchup, so a ladder entrant such as Basilisk 2 can be the opponent."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from spellbench.arena import runner
from spellbench.bench import definition
from spellbench.human import session

REPO = Path(__file__).resolve().parents[2]
BOARD = REPO / "benchmarks" / "pauper-ladder-v3"
ENTRANT = "chains-a-c4-u1048576"


def local_values(tmp_path: Path) -> dict[str, str]:
    names = ("MTG_KERNEL_V2_ENGINE", "MTG_KERNEL_V2_BRIDGE", "MTG_KERNEL_PUBLIC_CATALOG", "MTG_KERNEL_V2_BOT",
             "MTG_KERNEL_SCORER", "CHAINS_A_C4_U1048576_SCORER_CONFIG", "CHAINS_A_C4_U1048576_CHECKPOINT",
             "GORGE_SPELLBENCH_AGENT", "GORGE_REGISTRY", "MAGEZERO_AGENT")
    values = {"PYTHON": "python"}
    for name in names:
        path = tmp_path / "local" / name.lower()
        path.parent.mkdir(exist_ok=True)
        path.write_text("x", encoding="utf-8")
        values[name] = path.as_posix()
    return values


def test_a_ladder_entrant_is_a_session_opponent(tmp_path) -> None:
    doc = session.build_config(benchmark_dir=BOARD, local=local_values(tmp_path), opponent=ENTRANT, games=16,
                               run_dir=tmp_path / "run", python="python", decision_log=tmp_path / "decisions.jsonl",
                               bank_minutes=30)
    assert "ladder" not in doc and "opponent_panel" not in doc
    names = [bot["name"] for bot in doc["bots"]]
    assert names[0] == session.HUMAN and sorted(names[1:]) == sorted([ENTRANT, doc["rating_anchor"]])
    assert doc["matchups"] == [[session.HUMAN, ENTRANT]]
    command = next(bot["command"] for bot in doc["bots"] if bot["name"] == ENTRANT)
    assert command[-2:] == ["--decision-log", str(tmp_path / "decisions.jsonl")]
    # The arena accepts it: a ladder left without its panel is refused ("needs an opponent_panel").
    runner.TournamentConfig.from_json(doc)


@pytest.mark.parametrize("opponent", ["uniform", "heuristic", "gorge-ar8", "magezero-policy"])
def test_a_bot_that_keeps_no_decision_log_is_a_session_opponent_as_the_board_starts_it(tmp_path, opponent) -> None:
    """Only the kernel's own bots take ``--decision-log``. The others would stop at the unknown option, and a built-in
    bot has no command at all."""
    local = local_values(tmp_path)
    doc = session.build_config(benchmark_dir=BOARD, local=local, opponent=opponent, games=16, run_dir=tmp_path / "run",
                               python="python", decision_log=tmp_path / "decisions.jsonl", bank_minutes=30)
    [bot] = [bot for bot in doc["bots"] if bot["name"] == opponent]
    entry = definition.load_benchmark(BOARD).bot(opponent).entry
    assert bot.get("command") == session.resolve_local(entry, local).get("command")
    assert doc["matchups"] == [[session.HUMAN, opponent]]
    runner.TournamentConfig.from_json(doc)


def test_a_ladder_entrant_can_advise_a_session(tmp_path) -> None:
    """The board names no evaluation target at the moment. That must not hide its bots from a person's session."""
    local = local_values(tmp_path)
    argv, bot = session.advisor_scorer(benchmark_dir=BOARD, local=local, name=ENTRANT, run_dir=tmp_path / "run")
    assert bot["name"] == ENTRANT
    assert argv[0] == local["MTG_KERNEL_SCORER"] and argv[-1] == local["CHAINS_A_C4_U1048576_SCORER_CONFIG"]


@pytest.mark.parametrize("name, reason", [
    ("uniform", "names no scorer"), ("gorge-ar8", "names no scorer"),
    ("oh2-r2s1-b512-s4a-16k-k4", "plays with search"),
    ("fmw120b-q3c-d1-l1-u1347680-paired-64k", "plays with search"),
])
def test_a_bot_that_is_not_a_plain_network_cannot_advise(tmp_path, name, reason) -> None:
    """A built-in bot has no command. A bot with search has the same scorer as its network, but plays other moves."""
    placeholders = re.findall(r"\$\{(\w+)\}", (BOARD / "benchmark.json").read_text(encoding="utf-8"))
    local = {**dict.fromkeys(placeholders, "x"), **local_values(tmp_path)}
    with pytest.raises(SystemExit, match=f"advisor '{name}'.* {reason}"):
        session.advisor_scorer(benchmark_dir=BOARD, local=local, name=name, run_dir=tmp_path / "run")


def test_a_bot_with_search_cannot_advise_when_its_pool_is_one_word_with_the_option(tmp_path) -> None:
    board = tmp_path / BOARD.name
    board.mkdir()
    entries = (BOARD / "benchmark.json").read_text(encoding="utf-8")
    joined, count = re.subn(r'"--pool",\s*"', '"--pool=', entries)
    assert count == 2
    (board / "benchmark.json").write_text(joined, encoding="utf-8")
    local = {**dict.fromkeys(re.findall(r"\$\{(\w+)\}", entries), "x"), **local_values(tmp_path)}
    with pytest.raises(SystemExit, match="plays with search"):
        session.advisor_scorer(benchmark_dir=board, local=local, name="oh2-r2s1-b512-s4a-16k-k4",
                               run_dir=tmp_path / "run")
