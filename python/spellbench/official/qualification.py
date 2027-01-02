"""Prepare one new Foundations entrant without changing the live definition or using a rated secret."""
from __future__ import annotations

import hashlib
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from .. import wire
from ..arena import runner, snapshot, store
from ..arena.drivers import bot_environment
from ..arena.ledger import LedgerRow
from ..arena.manifest import isolation_refusals
from ..arena.qualification import record_evidence
from ..arena.validate import check_reveal
from ..bench import commit, definition, panel, pinning, run
from ..errors import TransportError
from ..host.agent_process import AgentProcess
from ..host.seat import SeatFailure
from .common import BOARD, RESERVED, WORKERS, Entry, Refused, key, submission


def check_board(board: Path) -> definition.Benchmark:
    benchmark = definition.load_benchmark(board)
    if (benchmark.id != BOARD or benchmark.format != "fdn-limited-bo1" or benchmark.workers != WORKERS
            or set(benchmark.opponent_panel) != RESERVED - {"uniform"} or benchmark.ladder
            or not benchmark.validity or not benchmark.job_storage_budget
            or len(benchmark.deck_pool) != 16 or benchmark.pairs_per_deck != 4):
        raise ValueError("Expected the fixed Foundations panel.")
    return benchmark


def check_stop(path: Path) -> None:
    if os.path.lexists(path):
        raise RuntimeError("Entry host stopped.")


def require_public_files(folder: Path, tip: str, files: list[str]) -> None:
    if (commit._git(folder, "ls-files", "--error-unmatch", "--", *files).returncode
            or commit._git(folder, "diff", "--quiet", tip, "--", *files).returncode):
        raise ValueError("The result files do not match the public default branch.")


def revealed_tickets(board: Path) -> set[str]:
    """A reveal has no roster. Read it from the commit that fixed that run."""
    tickets = set()
    for folder in definition.unpublished_runs(board):
        if not (folder / commit.REVEAL_NAME).is_file():
            continue
        if check_reveal(folder):
            raise ValueError("Invalid reveal. Reconcile the attempt first.")
        commit._commitment_of(folder, BOARD)
        revision = commit.pushed_commit(folder)
        tip = commit._remote_tip(board, commit._default_branch(board))
        require_public_files(folder, tip, [store.COMMITMENT_NAME, commit.REVEAL_NAME])
        saved = commit._git(board, "show", f"{revision}:./{definition.BENCHMARK_FILE}")
        if saved.returncode:
            raise ValueError("Could not read the committed definition for the revealed run.")
        frozen = wire.strict_json_loads(saved.stdout)
        targets = frozen.get("evaluation_targets", [])
        for bot in frozen["bots"]:
            if bot["name"] in targets and (identity := submission(bot)):
                tickets.add(identity)
    return tickets


def retired_entries(board: Path, base: definition.Benchmark, revealed: set[str]) -> set[str]:
    """Retire only unsuccessful service entries, never a credited block or a reference.

    Preparation schedules missing matchups for every active entrant, and
    must never reschedule a failed or revealed attempt.
    The original definition and all attempts stay in the public history.
    """
    entrants = {bot.name: identity for bot in base.bots if (identity := submission(bot.entry))}
    if not entrants:
        return set()
    desired = panel.full_config(base)
    failed = panel.failed_attempts(board, desired)
    if not failed and not revealed:
        return set()
    selected = snapshot.select_blocks(desired, panel.sources(board, base), barred=failed)
    return {name for name in panel.pending_entrants(desired, selected)
            if name in entrants and (entrants[name] in revealed or
                                     all(tuple(sorted((name, ref))) in failed for ref in base.opponent_panel))}


def candidate(board: Path, entry: Entry, identity: str) -> dict:
    """The only untrusted values added to an operator-owned definition are display fields and identity."""
    base = check_board(board)
    if any(bot.name.casefold() == entry.name.casefold() for bot in base.bots):
        raise Refused("That name already appears on this board.")
    doc = definition._read_json(board / definition.BENCHMARK_FILE)
    doc["bots"].append(entry.bot(identity))
    doc["evaluation_targets"] = [entry.name]
    doc.pop("evaluation_matchups", None)
    try:
        definition.parse_benchmark(doc)
    except definition.BenchmarkError:
        raise Refused("Entry is incompatible with this board.") from None
    return doc


def resolve(benchmark: definition.Benchmark, board: Path, service: Path):
    values = definition.placeholder_values(definition.placeholder_names(benchmark),
                                           definition.load_local_values(board.parent), os.environ)
    if (not Path(values["SPELLBENCH_REMOTE_SEAT"]).samefile(sys.executable)
            or not Path(values["FDN_ENTRIES"]).samefile(service)):
        raise ValueError("Check the host interpreter and FDN_ENTRIES in benchmarks/local.json.")
    written = run._config(benchmark, "qualification")
    if isolation_refusals(written):
        raise ValueError("Unapproved host program in benchmark.")
    executed = runner.executed_config(written, lambda text: definition.substitute(text, values))
    return written, executed


def check_capacity(spec, workers: int, timeout: float) -> None:
    """Hold all greetings open together, so one healthy slot cannot stand in for four."""
    try:
        with ExitStack() as stack, ThreadPoolExecutor(max_workers=workers) as pool:
            agents = [stack.enter_context(AgentProcess(list(spec.command), startup_timeout_s=timeout,
                                                        env=bot_environment())) for _ in range(workers)]
            for hello in pool.map(AgentProcess.hello, agents):
                if (hello.bot.name, hello.bot.version) != (spec.name, spec.version):
                    raise Refused("Bot identity changed.")
    except (SeatFailure, TransportError):
        raise Refused("Could not open all required seats.") from None


def fingerprint(benchmark: definition.Benchmark) -> str:
    public = benchmark.tournament_config("qualification")
    return hashlib.sha256(store.canonical_bytes(public)).hexdigest()


def entrant_forfeited(work: Path, entry: Entry) -> bool:
    """Attribute failure only from the host ledger, with no other failed seats or halts."""
    found = False
    for path in (work / ".qualification-records").glob("qualification-*/trial-*-workers-*.jsonl"):
        for document in store.read_jsonl(path):
            row = LedgerRow.from_json(document)
            if row.classification == "natural":
                continue
            if row.classification != "forfeit" or row.adjudication is None:
                return False
            loser = next(seat for seat in row.seats if seat.seat == row.adjudication.loser_seat)
            if (loser.name, loser.version) != (entry.name, entry.version):
                return False
            found = True
    return found


def check_trials(work: Path, entry: Entry, expected: set[str]) -> None:
    # Qualification throughput counts forfeits as work. They cannot demonstrate readiness.
    opponents = set()
    for path in (work / ".qualification-records").glob("qualification-*/trial-*-summary.json"):
        summary = json.loads(path.read_bytes())
        games = summary["game_timings"]
        if len(games) != summary["requested_games"] or not games:
            raise ValueError("Incomplete qualification trial.")
        for game in games:
            if entry.name not in game["bots"]:
                raise ValueError("The entry is missing from the qualification trial.")
            if game["classification"] != "natural":
                if entrant_forfeited(work, entry):
                    raise Refused("The entry forfeited a qualification game.")
                raise ValueError("Qualification failed without a confirmed entrant forfeit.")
            opponents.update(set(game["bots"]) - {entry.name})
    if opponents != expected:
        raise ValueError("Qualification did not cover the fixed reference panel.")


def proposal(board: Path, service: Path, identity: str, entry: Entry) -> dict:
    doc = candidate(board, entry, identity)
    benchmark = definition.parse_benchmark(doc)
    _, executed = resolve(benchmark, board, service)
    spec = next(bot for bot in executed.bots if bot.name == entry.name)
    doc["bots"][-1]["evaluation_identity"] = snapshot.files_identity(panel.bot_files(spec))
    return doc


def save_proposal(work: Path, doc: dict) -> None:
    store.write_bytes_atomic(work / definition.BENCHMARK_FILE,
                             (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode())


def refresh(board: Path, service: Path, work: Path, identity: str, entry: Entry) -> None:
    """Incorporate other authors' completed attempts without changing this qualification."""
    revealed = revealed_tickets(board)
    if identity in revealed:
        raise ValueError("This entry's commitment has already been revealed.")
    retired = retired_entries(board, check_board(board), revealed)
    doc = proposal(board, service, identity, entry)
    doc["bots"] = [bot for bot in doc["bots"] if bot["name"] not in retired]
    benchmark = definition.parse_benchmark(doc)
    check_receipt(work, identity, entry, benchmark)
    panel.refuse_replay(board, benchmark)
    save_proposal(work, doc)


def qualify(board: Path, service: Path, work: Path, identity: str, entry: Entry,
            placement: str, stop: Path) -> None:
    """One fresh private evidence folder. No credentials in the candidate definition."""
    check_stop(stop)
    doc = proposal(board, service, identity, entry)
    benchmark = definition.parse_benchmark(doc)
    benchmark.check_qualification_sample()
    written, executed = resolve(benchmark, board, service)
    spec = next(bot for bot in executed.bots if bot.name == entry.name)
    snapshot.contract(written)
    panel.refuse_replay(board, benchmark)
    local = definition.load_local_values(board.parent)
    catalog = run._catalog(os.environ, local)
    storage = run._job_storage(executed, benchmark, os.environ, (work, board, catalog.pin_root))
    files = run.run_files(executed)
    check_stop(stop)
    check_capacity(spec, benchmark.workers, benchmark.time_control.startup_ms / 1000)
    check_stop(stop)
    allocation = run.plan_for(executed, written=written, placement=placement,
                              evidence=work / run.EVIDENCE_NAME, files=files, job_storage=storage,
                              volumes={"run_dir": work, "pin_root": catalog.pin_root},
                              rules=benchmark.qualification_rules(), sample=benchmark.qualification_sample)
    check_stop(stop)
    pinning.verify_files(files)
    # A small allocation gets its spot check only *after* the real run.
    # Its fresh probe can still demonstrate compatibility beforehand.
    if allocation.probe is None or allocation.kind not in ("small", "substantial"):
        raise ValueError("Missing qualification measurement.")
    # With a small CPU allocation the ordinary probe can cover fewer games
    # than there are references. Play only the missing checks, with a fresh
    # throwaway secret, under the same guard and without touching rated data.
    block = 2 * executed.pairs_per_matchup
    sampled = {index // block for index in allocation.probe.indices}
    extra = tuple(i * block for i in range(len(executed.scheduled_pairs())) if i not in sampled)
    if extra:
        test = run.qualification_play(executed, storage_dir=work, files=files, job_storage=storage,
                                      guard=lambda: check_stop(stop))
        try:
            test(min(allocation.workers, len(extra)), extra)
        finally:
            test.finish()
    check_trials(work, entry, set(benchmark.opponent_panel))
    # The existing runner decides whether its inputs, hardware and job budget
    # still match before reusing this evidence.
    record_evidence(board / run.EVIDENCE_NAME, allocation)
    save_proposal(work, doc)
    store.write_json_atomic(work / "qualified.json", {
        "ticket": key(identity), "entry": entry.public(), "schedule": fingerprint(benchmark),
        "allocation": allocation.to_json(),
    })


def check_receipt(work: Path, identity: str, entry: Entry, benchmark: definition.Benchmark) -> None:
    certificate = store.read_json(work / "qualified.json")
    if (certificate["ticket"] != key(identity) or certificate["entry"] != entry.public()
            or certificate["schedule"] != fingerprint(benchmark)
            or benchmark.evaluation_targets != (entry.name,)):
        raise ValueError("The current schedule was not qualified for this entry.")


def accepted(board: Path, service: Path, work: Path, identity: str, entry: Entry):
    """Only the qualified schedule can use this ticket. Load the reviewed board afresh."""
    benchmark = check_board(board)
    check_receipt(work, identity, entry, benchmark)
    if identity in revealed_tickets(board):
        raise ValueError("This entry's commitment has already been revealed.")
    document = definition._read_json(board / definition.BENCHMARK_FILE)
    bot = next(b for b in document["bots"] if b["name"] == entry.name)
    if {k: v for k, v in bot.items() if k != "evaluation_identity"} != entry.bot(identity):
        raise ValueError("The reviewed entry differs from the submitted one.")
    _, executed = resolve(benchmark, board, service)
    panel.refuse_replay(board, benchmark)
    run.run_files(executed)
    return next(spec for spec in executed.bots if spec.name == entry.name)
