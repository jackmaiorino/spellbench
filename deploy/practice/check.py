"""Check a disposable practice instance or the private loopback listener on the VM."""

from __future__ import annotations

import argparse
import http.client
import json
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing, contextmanager
from pathlib import Path

from spellbench import practice_client
from spellbench.practice.board import OPPONENTS
from spellbench.practice.service import application, local_server
from spellbench.practice.worker import game_group_path

REPO = Path(__file__).resolve().parents[2]
DECKS = {"Wildfire", "Rally", "Affinity", "Elves", "Burn", "CawGates", "Faeries"}


def require(ok: bool, detail: str) -> None:
    if not ok:
        raise RuntimeError(detail)


@contextmanager
def disposable(data: Path, state: Path, guarded: bool):
    (state / "signing.key").write_bytes(secrets.token_bytes(32))
    app = application(data / "pauper-ladder-v3", data / "local.json", state, production=guarded)
    app.behind_proxy = False  # Direct loopback only, even when testing the worker cgroup.
    try:
        with local_server(app, 0) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                yield server.server_port
            finally:
                server.shutdown()
                thread.join(timeout=5)
    finally:
        app.practice.close()


def check(port: int, work: Path, *, ephemeral: bool) -> None:
    origin = f"http://127.0.0.1:{port}"

    def get(path: str, expected: int = 200) -> bytes:
        with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=30)) as conn:
            conn.request("GET", path)
            with conn.getresponse() as response:
                require(response.status == expected, f"HTTP {response.status} instead of {expected}")
                return response.read()

    program = work / "practice_client.py"
    program.write_bytes(get("/practice_client.py"))
    require(program.read_bytes() == Path(practice_client.__file__).read_bytes(), "Wrong client build")
    require(b"Choose your games" in get("/") and b"renderPlan" in get("/planner.js"), "Missing planner")
    catalog = json.loads(get("/api/v1/catalog"))
    require(set(catalog["decks"]) == DECKS and len(catalog["decks"]) == 7, "Wrong deck pool")
    require(set(catalog["opponents"]) == set(OPPONENTS) and catalog["max_pairs"] == 7, "Wrong opponents")

    def run(*args: str) -> str:
        completed = subprocess.run([sys.executable, "-I", str(program), *args], capture_output=True,
                                   timeout=1900, cwd=work, text=True)
        if completed.returncode:
            # This check uses only a disposable receipt and our own public example.
            raise RuntimeError(f"Local practice client exited {completed.returncode}. {completed.stderr[-400:]}")
        return completed.stdout

    require("basilisk-3" in run("list", "--server", origin), "Catalog unavailable to client")
    first = [name for name in OPPONENTS if name != "basilisk-3"]
    plans = [
        ([word for name in first for word in ("--opponent", name)], [(name, "Burn") for name in first]),
        (["--suite", "--opponent", "basilisk-3"], [("basilisk-3", d) for d in catalog["decks"]]),
    ]
    for index, (options, expected) in enumerate(plans):
        start = time.monotonic()
        out = work / f"private-{index}.json"
        print(f"Starting {2 * len(expected)} local practice games", flush=True)
        log = run("--server", origin, "--out", str(out), *options, "--",
                  sys.executable, str(REPO / "examples/minimal_bot.py"))
        receipt = json.loads(out.read_bytes())
        report = practice_client.validate(receipt)
        require("Nothing posted" in log and receipt["proof"] not in log, "Unexpected private output")
        require(report["name"] == "minimal" and report["version"] == "1.0.0", "Wrong author")
        require([(g["opponent"], g["deck"], g["seat"]) for g in report["games"]] ==
                [(opponent, deck, seat) for opponent, deck in expected for seat in ("p0", "p1")], "Wrong schedule")
        for game in report["games"]:
            require(game["result"] in ("won", "lost", "draw") and not game["reason"],
                    f"Unfinished game {game['game']} against {game['opponent']} on {game['deck']}. {game['reason']}")
        path = "/community/" + report["id"]
        get(path, 404)
        require(report["id"].encode() not in get("/community"), "Private report listed in Community")
        if ephemeral:
            log = run("post", str(out), "--yes", "--server", origin)
            require(origin + path in log, "Missing publication link")
            require(path.encode() in get("/community"), "Missing published report")
            page = get(path)
            require(b"minimal" in page and receipt["proof"].encode() not in page, "Incorrect published report")
        print(f"Verified {2 * len(expected)} games in {time.monotonic() - start:.1f}s", flush=True)
    print("Loopback check passed. Publication tested only on disposable instance." if ephemeral else
          "VM loopback check passed. No public post created.", flush=True)


def check_limits(group: Path) -> None:
    peak = int((group / "memory.peak").read_text())
    events = dict(line.split() for line in (group / "memory.events").read_text().splitlines())
    state = dict(line.split() for line in (group / "cgroup.events").read_text().splitlines())
    require(state["populated"] == "0", "Game processes remain after the session")
    require(events["oom_kill"] == "0", "An out-of-memory kill occurred")
    require(0 < peak <= int((group / "memory.max").read_text()), "Unexpected game memory peak")
    print(f"Game processes exited cleanly. Peak game memory {peak / (1024 ** 2):.1f} MiB.", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--local", type=Path, help="prepared data for an isolated throwaway server")
    mode.add_argument("--port", type=int, help="loopback port on a running VM, no publication")
    parser.add_argument("--guarded", action="store_true", help="use the dedicated systemd unit in the local check")
    args = parser.parse_args()
    if args.guarded and not args.local:
        parser.error("--guarded requires --local")
    with tempfile.TemporaryDirectory(prefix="spellbench-check-") as directory:
        work = Path(directory)
        if args.local:
            with disposable(args.local.resolve(), work, args.guarded) as port:
                check(port, work, ephemeral=True)
            if args.guarded:
                check_limits(game_group_path())
        else:
            check(args.port, work, ephemeral=False)


if __name__ == "__main__":
    main()
