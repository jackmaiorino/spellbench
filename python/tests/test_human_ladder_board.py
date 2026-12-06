"""A human session against a bot of a ladder board: the session drops the ladder (its rungs and their panel) and plays
its own matchup, so a ladder entrant such as Basilisk 2 can be the opponent."""

from __future__ import annotations

from pathlib import Path

from spellbench.arena import runner
from spellbench.human import session

REPO = Path(__file__).resolve().parents[2]
BOARD = REPO / "benchmarks" / "pauper-ladder-v3"
ENTRANT = "chains-a-c4-u1048576"


def local_values(tmp_path: Path) -> dict[str, str]:
    names = ("MTG_KERNEL_V2_ENGINE", "MTG_KERNEL_V2_BRIDGE", "MTG_KERNEL_PUBLIC_CATALOG", "MTG_KERNEL_V2_BOT",
             "MTG_KERNEL_SCORER", "CHAINS_A_C4_U1048576_SCORER_CONFIG", "CHAINS_A_C4_U1048576_CHECKPOINT")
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
    # The arena accepts it: a ladder left without its panel is refused ("needs an opponent_panel").
    runner.TournamentConfig.from_json(doc)
