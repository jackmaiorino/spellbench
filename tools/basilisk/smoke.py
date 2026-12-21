"""Check an isolated extraction with real models, unrated rematches and a scripted human seat."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

from inference import MODELS


def smoke(folder: Path, model: str, policy: str, games: int, mode: str = "evaluation") -> None:
    runtime = folder / "runtime"
    python = [str(runtime / "py/python.exe"), "-B", "-u", "-X", "utf8", "-m"]
    sessions = folder / "Play data/sessions"
    previous = set(sessions.glob("*"))
    records = folder / "Play data/History/games"
    old = set(records.glob("*.json"))
    opponent = MODELS[int(model)]
    print(f"{model} {policy} {mode}, {games} game(s)", flush=True)
    allowance = (1800 if policy == "fast" else 240) * games
    with subprocess.Popen([*python, "spellbench.human.basilisk", model, "--no-browser", "--pace", "0",
                           "--mode", mode, "--policy", policy, "--games", str(games)],
                          stdout=subprocess.PIPE, text=True, encoding="utf-8") as launcher:
        timeout = threading.Timer(allowance + 150, launcher.kill)
        timeout.start()
        try:
            for line in launcher.stdout:
                print(line.rstrip(), flush=True)
                if found := re.fullmatch(r"Open (http://127\.0\.0\.1:\d+)/lobby", line.strip()):
                    break
            else:
                raise RuntimeError("Launcher did not open a lobby")
            with urllib.request.urlopen(found[1] + "/config.js", timeout=5) as response:
                config = json.loads(response.readline().decode().split("=", 1)[1].strip().removesuffix(";"))
            relay = config["relay"]
            if relay["host"] != "127.0.0.1":
                raise RuntimeError("Unexpected relay host")
            result = subprocess.run(
                [*python, "spellbench.human.manabrew.fake_client", "--room", f"Basilisk {model}",
                 "--key=" + relay["password"], "--relay", f"ws://127.0.0.1:{relay['port']}",
                 "--deck", "Burn", "--games", str(games)], stdout=subprocess.PIPE, encoding="utf-8", timeout=allowance)
            print(result.stdout, flush=True)
            if result.returncode or result.stdout.count("prompts, 0 errors") != games:
                raise RuntimeError("Client did not finish every game cleanly")
            if launcher.wait(timeout=20):
                raise RuntimeError("Session reported a failure")
        finally:
            timeout.cancel()
            if launcher.poll() is None:
                launcher.terminate()
    session, = set(sessions.glob("*")) - previous
    runs = sorted((session / "runs").glob("*/matches.jsonl"))
    rows = sorted((json.loads(p.read_bytes()) for p in set(records.glob("*.json")) - old),
                  key=lambda row: row["started_at"])
    if len(runs) != games or len(rows) != games:
        raise RuntimeError(f"Expected {games} match ledgers in {session}")
    bundle = json.loads((runtime / "bundle.json").read_bytes())
    identity = bundle["models"][model]
    bridge = runtime / "bin" / ("london_bridge.exe" if model in ("3", "4") else "agent_bridge_v1.exe")
    bridge_sha = hashlib.sha256(bridge.read_bytes()).hexdigest()
    for index, ledger in enumerate(runs):
        row, = [json.loads(line) for line in ledger.read_bytes().splitlines()]
        manifest = json.loads(ledger.with_name("manifest.json").read_bytes())
        expected = ["human", opponent] if index % 2 == 0 else [opponent, "human"]
        if (row["classification"] != "natural" or row["reason"] != "game_over"
                or manifest["run"]["rated"] is not False or [s["name"] for s in row["seats"]] != expected
                or [deck["catalog_id"] for deck in row["decks"]] != ["Burn", "Burn"]):
            raise RuntimeError(f"Unexpected result {row['classification']} {row['reason']} in {ledger}")
        saved = rows[index]
        if (saved["human_seat"] != f"p{index % 2}" or saved["winner"] != row["winner"]
                or saved["mode"] != mode or saved["status"] != "completed" or saved["model"] != f"Basilisk {model}"
                or saved["model_sha256"] != identity["checkpoint_sha256"]
                or saved["settings"]["bridge_sha256"] != bridge_sha
                or saved["settings"]["hand_knowledge"] != bundle["hand_knowledge"]
                or saved["settings"]["payment_policy"] != bundle["payment_policy"]
                or saved["settings"]["advisor"] != (mode == "practice")
                or saved["search_mode"] != ("fast" if policy == "fast" else "none")
                or saved["play_policy"] != ("argmax" if policy == "argmax" else "sampled")):
            raise RuntimeError("Saved history disagrees with the game")
        analysis = saved["analysis"]
        if mode == "evaluation":
            if analysis["snapshot_status"] != "complete" or not analysis["answered_decisions"]["human"]:
                raise RuntimeError(f"Incomplete game history {analysis}")
        elif analysis is not None or (records / (saved["id"] + ".jsonl")).exists():
            raise RuntimeError("Practice leaked into decision history")
        if policy == "fast":
            native = [json.loads(line) for line in ledger.with_name("native.jsonl").read_bytes().splitlines()]
            counters = native[-1]["counters"]
            if counters["questions"] <= 0 or counters["transitions"] > 16000:
                raise RuntimeError("Missing or invalid Fast decisions")
            print("Fast", counters)
        print(f"Basilisk {model}, game {index + 1} finished naturally, unrated, {row['decision_count']} decisions.")
    if policy == "fast":
        # A random game may never meet the rollout thresholds. Exercise actual
        # continuations for both seats on a fixed deal with this game's model.
        subprocess.run([sys.executable, Path(__file__).parent / "fast/check_fast.py", "--bridge", bridge,
                        "--scorer-config", session / "scorer.json",
                        "--model-state-sha256", identity["model_state_sha256"]], check=True, timeout=120)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="extracted Basilisk-Windows-x64 directory")
    parser.add_argument("--model", choices=["1", "2", "3", "4"])
    parser.add_argument("--policy", choices=["fast", "sampled", "argmax"], default="fast")
    parser.add_argument("--games", type=int, default=1)
    parser.add_argument("--mode", choices=["evaluation", "practice"], default="evaluation")
    args = parser.parse_args()
    folder = args.folder.resolve()
    if args.model:
        smoke(folder, args.model, args.policy, args.games, args.mode)
    else:
        smoke(folder, "4", "fast", 2)
        smoke(folder, "3", "fast", 1)
        smoke(folder, "3", "sampled", 1, "practice")
        smoke(folder, "2", "sampled", 2)
        smoke(folder, "1", "argmax", 1)
