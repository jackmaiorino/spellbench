"""Play complete Pauper games with the sealed MageZero image, then replay them.

    uv run python integrations/magezero/magezero_check.py --image sha256:ID --bridge agent_bridge_v1 --catalog CATALOG.json --out DIR

One seat-swapped mirror per deck against the heuristic, with the engine, decks and clock of pauper-ladder-v3. The arena
judges every action. The check fails if a game is missing or does not end naturally, if the agent decided nothing in a game or
never asked its network in one that offered it a play, if a replay differs in any recorded field, or if a call to XMage or the
network ever failed. The agent's own two errors, named below, are counted and allowed. Nothing here is a rating.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import magezero_agent
from spellbench.arena import cli
from spellbench.bench.run import rerun_games
from spellbench.candidates import PRIORITY_KINDS

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
BOARD = REPO / "benchmarks/pauper-ladder-v3/benchmark.json"
PLAYS = {*PRIORITY_KINDS} - {"pass"}  # the log names the first of these that a decision offered
# Errors of the agent itself, after which it passes. The author's own build has them too, so they are how the agent plays and
# not a failure; the check only says how many there were. First: XMage cannot carry out its choice, such as a spell that it
# finds no way to pay for. Second: any error in its simulated game. The one we traced: it cannot encode a spell on the stack
# whose target is gone.
ITS_OWN = ("java.lang.IllegalStateException: failed to activate chosen ability - game failure",
           "java.lang.IllegalStateException: Error in unit tests")


def identity(image: str) -> tuple[str, str]:
    """The name and version the image recorded for its own configuration when it was built."""
    argv = magezero_agent.container(image)
    text = subprocess.run([*argv[:-1], "--entrypoint", "cat", image, "/opt/magezero/agent/IDENTITY"], check=True,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout
    name, version = text.strip().split("\t")
    return name, version


def config(args: argparse.Namespace, name: str, version: str) -> dict:
    board = json.loads(BOARD.read_bytes())
    values = {"${PYTHON}": sys.executable, "${MTG_KERNEL_V2_ENGINE}": str(args.adapter / "kernel_engine_v2.py"),
              "${MTG_KERNEL_V2_BRIDGE}": str(args.bridge.resolve(strict=True)),
              "${MTG_KERNEL_PUBLIC_CATALOG}": str(args.catalog.resolve(strict=True))}
    logs = args.out / "decisions"
    logs.mkdir(parents=True)
    logs.chmod(0o777)  # the container's user is not this one
    return {
        "schema": "spellbench-tournament-config/v2", "tournament_dir": str(args.out / "runs/check"),
        "format": board["format"], "deck_pool": [{"catalog_id": deck} for deck in args.decks or board["deck_pool"]],
        "engine": {"command": [values.get(part, part) for part in board["engine"]["command"]]},
        "extensions": board["extensions"], "native_id_audits": board["native_id_audits"],
        "bots": [{"name": opponent, "version": "2.0.0", "type": "builtin", **({"seed": 11} if opponent == "uniform" else {})}
                 for opponent in args.opponents]
        + [{"name": name, "version": version, "type": "subprocess", "owner": "spellbench",
            "resources": {"cpus": 2, "memory_mb": 5120, "gpu": False, "engine_cpus": 1},
            "command": [sys.executable, str(HERE / "magezero_agent.py"), "--image", args.image, "--log-dir", str(logs)]}],
        "matchups": [[opponent, name] for opponent in args.opponents], "include_self_play": False,
        "pairs_per_matchup": args.pairs * len(args.decks or board["deck_pool"]), "stats_seed": 20261221,
        "time_control": board["time_control"], "workers": args.workers,
    }


def answers(directory: Path, games: list[str]) -> dict:
    """How the agent decided in these games, by its own logs."""
    ways, slowest, without = Counter(), 0, []
    for game in games:
        rows = [json.loads(line) for path in directory.glob(f"{game}-*.jsonl") for line in path.open(encoding="utf-8")]
        rows = [row for row in rows if row["event"] == "decision"]
        ways.update(f"{row['tag']}: {row['path']}" + ("" if row["tag"] == "bot" else f" ({row['kind']})") for row in rows)
        slowest = max([slowest, *(row["ms"] for row in rows)])
        # With mana abilities alone on offer, the agent passes without its network. A hand without a land may offer nothing.
        plays = {row["path"] for row in rows if row["kind"] in PLAYS} - {"mana_only_pass"}
        if not rows or plays and "priority_anchor" not in plays:
            without.append(game)
    return {"decisions": sum(ways.values()), "ways": dict(ways.most_common()), "slowest_ms": slowest,
            "games_without_its_own_play": without}


def failures(directory: Path) -> dict:
    """The agent's own errors and every other failure, in every log here, wherever a row holds it."""
    own, failed = Counter(), Counter()

    def count(part: dict) -> dict:
        for key in part.keys() & {"runner_error", "cap"}:
            if key == "runner_error" and part[key] in ITS_OWN:
                own[part[key]] += 1
            else:
                failed[f"{key}: {part[key]}"] += 1
        if ":error:" in str(part.get("path")):
            failed[f"path: {part['path']}"] += 1
        return part

    for path in directory.glob("*.jsonl"):
        for line in path.open(encoding="utf-8"):
            json.loads(line, object_hook=count)
    return {"own_errors": dict(own), "failed_calls": dict(failed)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--image", required=True)
    parser.add_argument("--bridge", type=Path, required=True, help="mtg-kernel's agent_bridge_v1")
    parser.add_argument("--catalog", type=Path, required=True, help="what mtg-kernel's spellbench_kernel_catalog prints")
    parser.add_argument("--adapter", type=Path, default=REPO / "integrations/mtg_kernel")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--decks", nargs="+")
    parser.add_argument("--opponents", nargs="+", default=["heuristic"], choices=["heuristic", "uniform", "first"])
    parser.add_argument("--pairs", type=int, default=1, help="seat-swapped pairs per deck")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--placement", default="main-pc=used: check games; computehost=unavailable: not used for checks; "
                                               "runpod=not_authorized: no paid compute")
    args = parser.parse_args()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    name, version = identity(args.image)
    document = config(args, name, version)
    path = args.out / "config.json"
    path.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8", newline="\n")
    if cli.main(["run", str(path), "--placement", args.placement]):
        return 1
    run = Path(document["tournament_dir"])
    rows = [json.loads(line) for line in (run / "matches.jsonl").open(encoding="utf-8")]
    ends = Counter(f"{row['classification']}/{row['reason']}" for row in rows)
    played = answers(args.out / "decisions", [row["game_id"] for row in rows])
    # The replay adds to the same decision logs. The counts above come before it, and those of errors after it.
    differences = rerun_games(run, placement=args.placement)
    report = {"image": args.image, "bot": {"name": name, "version": version}, "games": len(rows), "ends": dict(ends),
              **played, "replayed": len(rows), "replay_differences": differences,
              **failures(args.out / "decisions")}
    (args.out / "CHECK.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(report, indent=1))
    scheduled = 2 * document["pairs_per_matchup"] * len(document["matchups"])
    good = (len(rows) == scheduled and all(row["classification"] == "natural" for row in rows) and not differences
            and not played["games_without_its_own_play"] and not report["failed_calls"])
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
