"""Trusted, outbound-only Foundations host. Run inside the normal host allocation."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from ..arena import store
from ..arena.config import TournamentError
from ..arena.validate import validate_tournament_dir
from ..bench import commit, definition, panel, run
from .common import BOARD, Entry, Refused, host_config, key, request, submission
from .qualification import (
    accepted, check_board, check_capacity, check_stop, entrant_forfeited, qualify, refresh, require_public_files,
    revealed_tickets,
)


def transition(service: Path, work: Path, identity: str, previous: str, state: str, result=None) -> None:
    # Write intent first. A lost reply is recovered by sending the same transition,
    # never by replaying the work. Only this host writes the journal.
    record = dict(ticket=identity, previous=previous, state=state, result=result)
    store.write_json_atomic(work / "updates" / f"{previous}.json", record)
    request(service, "finish", **record)


def hold_interrupted(service: Path, evidence: Path, identity: str) -> None:
    """Free a confirmed dead worker's claim without granting another attempt."""
    info = request(service, "lookup", ticket=identity)
    previous = info["status"]
    if previous not in {"qualifying", "playing"}:
        raise ValueError("No running claim.")
    work = evidence / key(identity)
    work.mkdir(mode=0o700, exist_ok=True)
    if (work / "updates" / f"{previous}.json").exists():
        raise ValueError("A terminal update exists. Use resend instead.")
    if previous == "playing" and (work / "publication.json").is_file():
        # A crash between validating the snapshot and journalling the
        # notification must not make a completed attempt unreportable.
        receipt = store.read_json(work / "publication.json")
        definition.run_sort_key(receipt["run"])
        definition.run_sort_key(receipt["snapshot"])
        transition(service, work, identity, previous, "awaiting_publication",
                   {"run": receipt["run"], "elo_milli": None})
    else:
        transition(service, work, identity, previous, "held")


def take(service: Path, stop: Path, wait: int, *, rated: str | None = None) -> dict:
    deadline = time.monotonic() + wait
    while True:
        check_stop(stop)
        job = request(service, "take", **({} if rated is None else {"ticket": rated}))
        if job or time.monotonic() >= deadline:
            return job
        time.sleep(min(10, max(0, deadline - time.monotonic())))


def qualify_next(board: Path, service: Path, evidence: Path, stop: Path, placement: str, wait: int) -> bool:
    check_board(board)
    run.Placement.parse(placement)
    job = take(service, stop, wait)
    if not job:
        return False
    identity = key(job["ticket"])
    work = evidence / identity
    work.mkdir(mode=0o700)  # A second dispatch cannot overwrite any earlier work.
    try:
        entry = Entry.parse(job["entry"])
        if job["status"] != "qualifying":
            raise ValueError("Expected a qualification claim.")
        print(f"Qualifying {identity}", flush=True)
        try:
            qualify(board, service, work, identity, entry, placement, stop)
        except TournamentError as exc:
            # Preflight attributes an incompatible greeting or unmet requirement
            # to one specific bot. Every other preflight error stops this host.
            if str(exc).startswith(f"preflight: bot {entry.name!r}: ") and not getattr(exc, "__notes__", None):
                raise Refused("The bot failed preflight.") from None
            raise
        except run.ThroughputError as exc:
            # The launcher can reject different serial and parallel outcomes
            # before check_trials runs. Never absorb a guard or cleanup error.
            if (str(exc).startswith("worker counts changed the results of identical games (")
                    and not getattr(exc, "__notes__", None) and entrant_forfeited(work, entry)):
                raise Refused("The entry forfeited during the worker comparison.") from None
            raise
    except Refused:
        state = "declined"
    except BaseException:
        transition(service, work, identity, "qualifying", "held")
        raise
    else:
        state = "qualified"
    transition(service, work, identity, "qualifying", state)
    print(f"{identity} {state}", flush=True)
    return True


def play(board: Path, service: Path, evidence: Path, stop: Path, wait: int, name: str, proof: str) -> None:
    """The local, publicly committed schedule selects the ticket. A queue message never starts rated play."""
    definition.run_sort_key(name)
    if not proof.strip():
        raise ValueError("Supply the public third-party timestamp for the commitment.")
    check_stop(stop)
    benchmark = check_board(board)
    if not benchmark.evaluation_targets or len(benchmark.evaluation_targets) != 1:
        raise ValueError("Expected one qualified target.")
    target = benchmark.bot(benchmark.evaluation_targets[0])
    identity = submission(target.entry)
    if identity is None:
        raise ValueError("Expected a single outbound entry.")
    work = evidence / identity
    info = request(service, "lookup", ticket=identity)
    if info["status"] != "qualified" or info["ticket"] != identity:
        raise ValueError("Expected a qualified, unused ticket.")
    entry = Entry.parse(info["entry"])
    run_dir = board / definition.RUNS_DIR / name
    run._holds_only_the_commitment(run_dir, benchmark.id)
    commit.check_not_started(run_dir, benchmark_id=benchmark.id)
    commit.load_run_secret(run_dir, benchmark_id=benchmark.id)
    commit.check_definition(board, commit.pushed_commit(run_dir))
    spec = accepted(board, service, work, identity, entry)
    job = take(service, stop, wait, rated=identity)
    if not job:
        raise ValueError("The seat or host is unavailable. The commitment is still pending.")
    try:
        if job["ticket"] != identity or job["entry"] != entry.public() or job["status"] != "playing":
            raise ValueError("The entry changed during dispatch.")
        check_stop(stop)
        check_capacity(spec, benchmark.workers, benchmark.time_control.startup_ms / 1000)
        check_stop(stop)
        # This is the existing once-only path. It checks the actual pushed
        # commitment again under lock and writes a reveal on a failed launch.
        result = run.run_benchmark(board, run=name, proof=proof)
        if result.failures:
            raise ValueError("The run failed validation. Preserve its files for reconciliation.")
        if result.summary.rated:
            snapshot = panel.compose_benchmark(board)
            if validate_tournament_dir(snapshot):
                raise ValueError("Snapshot validation failed.")
            store.write_json_atomic(work / "publication.json", {"run": name, "snapshot": snapshot.name})
    except BaseException:
        transition(service, work, identity, "playing", "held")
        raise
    if result.summary.rated:
        transition(service, work, identity, "playing", "awaiting_publication", {"run": name, "elo_milli": None})
    else:
        transition(service, work, identity, "playing", "unrated")
    print(f"Publish the validated attempt {name} through the normal result PR.")


def published(folder: Path, tip: str) -> dict:
    """A validated local result is insufficient. Check the actual default-branch files."""
    if validate_tournament_dir(folder):
        raise ValueError("Result failed validation.")
    manifest = store.read_json(folder / store.MANIFEST_NAME)
    files = [store.MANIFEST_NAME, *(row["path"] for row in manifest["files"])]
    if not manifest["run"]["rated"] or manifest["run"]["benchmark_id"] != BOARD:
        raise ValueError("Expected a rated Foundations result.")
    require_public_files(folder, tip, files)
    return manifest


def confirm(board: Path, service: Path, evidence: Path, identity: str) -> None:
    work = evidence / key(identity)
    if not (work / "publication.json").exists():
        if identity not in revealed_tickets(board):
            raise ValueError("Expected a validated result or a published reveal for this ticket.")
        state = request(service, "lookup", ticket=identity)["status"]
        if state == "unrated":
            return
        if state not in ("qualified", "held"):
            raise ValueError("Reconcile the running claim before confirming a reveal.")
        transition(service, work, identity, state, "unrated")
        return
    receipt = store.read_json(work / "publication.json")
    name, snapshot = receipt["run"], receipt["snapshot"]
    definition.run_sort_key(name)
    definition.run_sort_key(snapshot)
    run_dir = board / definition.RUNS_DIR / name
    snapshot_dir = board / panel.SNAPSHOTS_DIR / snapshot
    commit.pushed_commit(run_dir)  # fetch origin and check the commitment history
    tip = commit._remote_tip(board, commit._default_branch(board))
    published(run_dir, tip)
    data = published(snapshot_dir, tip)
    entry = Entry.parse(store.read_json(work / "qualified.json")["entry"])
    spec = next(b for b in store.read_json(run_dir / store.CONFIG_NAME)["bots"] if b["name"] == entry.name)
    if spec["command"] != entry.bot(identity)["command"] or spec["version"] != entry.version:
        raise ValueError("Published ticket or version mismatch.")
    sources = [row for row in data["sources"] if row["run"] == name]
    if len(sources) != 1 or not any(entry.name in pair for pair in sources[0]["matchups"]):
        raise ValueError("The snapshot does not include this run's entry.")
    board_rows = store.read_json(snapshot_dir / store.LEADERBOARD_JSON_NAME)["rows"]
    row, = [row for row in board_rows if row["name"] == entry.name and row["version"] == entry.version]
    transition(service, work, identity, "awaiting_publication", "published",
               {"run": name, "elo_milli": row["elo_milli"]})


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--board", type=Path, required=True)
    parser.add_argument("--service-dir", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--stop-file", type=Path, required=True)
    actions = parser.add_subparsers(dest="action", required=True)
    check = actions.add_parser("qualify", help="take the next connected entries, up to the authorized limit")
    check.add_argument("--placement", required=True)
    check.add_argument("--jobs", type=int, default=1)
    start = actions.add_parser("play", help="run one already reviewed, committed and timestamped schedule")
    start.add_argument("--run", required=True)
    start.add_argument("--proof", required=True)
    for action in (check, start):
        action.add_argument("--wait", type=int, default=0, help="maximum seconds to wait per claim")
    actions.add_parser("confirm", help="report a merged result").add_argument("ticket", type=key)
    actions.add_parser("refresh", help="update the private proposal for the latest board").add_argument("ticket", type=key)
    actions.add_parser("current", help="recover the ticket if a claim reply was lost")
    hold = actions.add_parser("hold-interrupted", help="record a confirmed interruption without replay")
    hold.add_argument("ticket", type=key)
    hold.add_argument("--worker-stopped", required=True, action="store_true")
    resend = actions.add_parser("resend", help="recover a lost status update without rerunning anything")
    resend.add_argument("ticket", type=key)
    resend.add_argument("previous", choices=("qualifying", "qualified", "playing", "held", "awaiting_publication"))
    args = parser.parse_args(argv)
    board, service, evidence = (p.resolve(strict=True) for p in (args.board, args.service_dir, args.evidence))
    if not evidence.is_dir() or any(commit._enclosing_repository(p) for p in (service, evidence)):
        parser.error("Use private service and evidence directories outside all Git worktrees.")
    if getattr(args, "wait", 0) < 0 or getattr(args, "jobs", 1) < 1:
        parser.error("Supply a positive job limit and a nonnegative wait.")
    host_config(service)
    if args.action == "qualify":
        for _ in range(args.jobs):
            if not qualify_next(board, service, evidence, args.stop_file, args.placement, args.wait):
                break
    elif args.action == "play":
        play(board, service, evidence, args.stop_file, args.wait, args.run, args.proof)
    elif args.action == "confirm":
        confirm(board, service, evidence, args.ticket)
    elif args.action == "refresh":
        item = request(service, "lookup", ticket=args.ticket)
        if item["status"] != "qualified" or item["ticket"] != args.ticket:
            raise ValueError("Expected a qualified, unused ticket.")
        refresh(board, service, evidence / args.ticket, args.ticket, Entry.parse(item["entry"]))
    elif args.action == "current":
        item = request(service, "current")
        print(f"{key(item['ticket'])} {item['status']}" if item else "No running claim.")
    elif args.action == "hold-interrupted":
        hold_interrupted(service, evidence, args.ticket)
    else:
        journal = store.read_json(evidence / args.ticket / "updates" / f"{args.previous}.json")
        if journal["ticket"] != args.ticket or journal["previous"] != args.previous:
            raise ValueError("The saved update is for a different attempt.")
        request(service, "finish", **journal)
    return 0


if __name__ == "__main__":
    sys.exit(main())
