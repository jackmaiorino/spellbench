"""Playing a run's games, serially or in a spawned worker pool (Decision 6, R3-6, R3-31).

``execute`` consumes game results in schedule order whatever the worker count,
so the recorded ledger is always a contiguous prefix of the schedule: the same
games, seeds and results in the same order. A game's live-validation violation
ends the run at that game (spec 11.3, Decision 6): queued games are cancelled,
running ones finish, and their later results are dropped. Any exception (a
worker's, or one raised in the parent, a ``KeyboardInterrupt`` from Ctrl+C or
from ``on_outcome`` included) aborts the run with the prefix recorded so far
and the exception in the result's ``error``.

While games play, the idle monitor (``throughput.IdleMonitor``, Task 5) is
ticked before waiting on each future and again after every 5-second wait, with
the games recorded so far as ``completed``. Each warning goes to ``on_warning``
at once (the runner's sink writes and flushes it, so a long run reports idle
capacity while it happens, R3-6) and is collected in the result's ``warnings``.

On an abort the worker processes are terminated and the pool is shut down
without waiting, so Ctrl+C never waits minutes for running games (R3-31).
One that arrives inside the pool's own code is raised right after that call
(``_undisturbed``), so no single call waits for a game.
Workers are spawned, so a caller using ``workers > 1`` must run under
``if __name__ == "__main__":``.

Games of different core costs (per-bot resources, spec 11.4) pass ``costs``,
one per context, and a ``budget`` of cores: games start in schedule order,
each once its cost fits beside the running games' (a game costing more than
the whole budget starts alone), and a game never overtakes an earlier one.
Only when games start depends on the costs; outcomes are still recorded in
schedule order, so the ledger is the same whatever the costs or timing.
"""

from __future__ import annotations

import multiprocessing
from collections import deque
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from dataclasses import dataclass, field
from itertools import islice
from typing import Any, Callable, Collection, Sequence, TypeVar

from .ledger import LedgerRow
from .throughput import IdleMonitor

# The per-game context a runner hands to ``play_one`` (one scheduled game).
C = TypeVar("C")
T = TypeVar("T")

# The games are waited for at most this long before the monitor is ticked again.
WAIT_SLICE_S = 5.0
# A single wait is no longer than this, because a Ctrl+C that arrives during it is raised after it.
INTERRUPT_SLICE_S = 0.25


@dataclass(frozen=True)
class GameOutcome:
    """One played game.

    ``violation`` is ``{"game_index", "game_id", "rule", "detail"}`` when live
    validation halted the game (spec 11.3), else None; ``engine`` is the
    identity the game's engine process reported. ``remaining_bank_ms`` is each seat's bank when
    the game ended (``host.game.GameResult``) for a game started with a per-seat bank, else None;
    it never enters the ledger row.
    """

    row: LedgerRow
    diagnostics: tuple[str, ...]
    violation: dict | None
    engine: dict
    remaining_bank_ms: dict | None = field(default=None, kw_only=True)


@dataclass(frozen=True)
class ExecutionResult:
    """The games recorded, always a contiguous prefix of the schedule.

    ``stopped`` is None when every game played out, ``"violation"`` when a
    game's violation ended the run there, or ``"aborted"`` when an exception
    did, with that exception in ``error``.
    """

    outcomes: tuple[GameOutcome, ...]
    stopped: str | None
    error: BaseException | None
    warnings: tuple[str, ...]


def _undisturbed(call: Callable[..., T], *args: Any, **keywords: Any) -> T:
    """``call`` into the pool or a future that it still works on. A Ctrl+C that arrives meanwhile is raised after it.

    A ``KeyboardInterrupt`` raised inside that code can leave a future's lock held, or a started worker unknown to the
    pool. The pool's thread then waits for ever, and so does Python, which waits for that thread when it exits.
    """
    from .runner import deferred_interrupts  # here, because the runner imports this module

    with deferred_interrupts():
        return call(*args, **keywords)


def _ended(futures: Collection[Future]) -> set[Future]:
    """The games among ``futures`` that have ended, as soon as there is one, or none after ``WAIT_SLICE_S``."""
    left = WAIT_SLICE_S
    while True:
        ended = _undisturbed(wait, futures, timeout=min(left, INTERRUPT_SLICE_S), return_when=FIRST_COMPLETED).done
        left -= INTERRUPT_SLICE_S
        if ended or left <= 0:
            return ended


def _abort(pool: ProcessPoolExecutor) -> None:
    """End the pool now, without waiting for its running games (R3-31)."""
    _terminate_workers(pool)
    pool.shutdown(wait=False, cancel_futures=True)


def _finish(pool: ProcessPoolExecutor) -> None:
    """Cancel the queued games and wait for the running ones, whose results are dropped. That can take minutes, so a
    Ctrl+C ends them."""
    manager = getattr(pool, "_executor_manager_thread", None)  # as private as _processes, but needed to wait in slices
    if manager is None:
        pool.shutdown(wait=True, cancel_futures=True)
        return
    processes = list((pool._processes or {}).values())
    try:
        _undisturbed(pool.shutdown, wait=False, cancel_futures=True)
        while manager.is_alive():
            _undisturbed(manager.join, INTERRUPT_SLICE_S)
    except BaseException:
        _undisturbed(_terminate, processes)
        raise


def _terminate_workers(pool: ProcessPoolExecutor) -> None:
    """Kill the pool's worker processes at once, without their atexit handlers.

    This runs before shutdown, which drops the pool's reference to the
    processes. ``terminate_workers`` exists on Python 3.14 and later; before
    that, terminate each process of the pool's ``_processes`` ourselves. A
    failure here never hides the abort it serves.
    """
    terminate = getattr(pool, "terminate_workers", None)
    if terminate is not None:
        try:
            terminate()
        except Exception:
            pass
        return
    _terminate(list((pool._processes or {}).values()))


def _terminate(processes: Sequence[Any]) -> None:
    for process in processes:
        try:
            process.terminate()
        except Exception:
            pass


def execute(
    contexts: Sequence[C],
    play_one: Callable[[C], GameOutcome],
    *,
    workers: int,
    stop_on_violation: bool = True,
    on_outcome: Callable[[GameOutcome], None] | None = None,
    on_first_dispatch: Callable[[], None] | None = None,
    monitor: IdleMonitor | None = None,
    on_warning: Callable[[str], None] | None = None,
    guard: Callable[[], None] | None = None,
    submission_window: int | None = None,
    costs: Sequence[int] | None = None,
    budget: int | None = None,
) -> ExecutionResult:
    """Play each context through ``play_one``, recording outcomes in schedule order.

    ``workers == 1`` plays serially; more plays in a spawn-context pool. With
    ``submission_window``, at most that many tasks remain submitted but not
    collected. Replenishment waits for ``on_outcome`` and ``guard`` to return,
    so a collection acknowledgment can bound retained worker artifacts.
    ``None`` keeps the existing eager submission. ``costs`` (one positive
    integer per context) with ``budget`` (cores) starts games only while their
    costs fit the budget, in schedule order. See the module docstring for the
    prefix, violation and abort rules.
    """
    if submission_window is not None and (
        type(submission_window) is not int or not 1 <= submission_window <= workers
    ):
        raise ValueError("submission_window must be an integer from 1 through workers")
    if (costs is None) != (budget is None):
        raise ValueError("costs and budget go together")
    if costs is not None and (
        len(costs) != len(contexts) or any(type(cost) is not int or cost < 1 for cost in costs)
        or type(budget) is not int or budget < 1
    ):
        raise ValueError("costs must be one positive integer per context, and budget a positive integer")
    outcomes: list[GameOutcome] = []
    warnings: list[str] = []
    stopped: str | None = None
    error: BaseException | None = None

    def record(outcome: GameOutcome) -> bool:
        """Record one outcome, then report it; True when its violation stops the run.

        The outcome is recorded before ``on_outcome`` runs, so an interrupt
        raised inside the callback still keeps the game.
        """
        outcomes.append(outcome)
        if on_outcome is not None:
            on_outcome(outcome)
        if guard is not None:
            guard()
        return stop_on_violation and outcome.violation is not None

    def tick(running: int | None = None, queued: int | None = None) -> None:
        """One monitor observation; a warning goes to ``on_warning`` at once (R3-6). The budgeted loop passes its
        running share of the workers and its unstarted games."""
        if guard is not None:
            guard()
        if monitor is None:
            return
        remaining = len(contexts) - len(outcomes)
        if running is None or queued is None:
            running, queued = min(workers, remaining), max(remaining - workers, 0)
        warning = monitor.tick(running=running, queued=queued, completed=len(outcomes))
        if warning:
            warnings.append(warning)
            if on_warning is not None:
                on_warning(warning)

    def dispatch(start: Callable[[C], T], context: C) -> T:
        nonlocal on_first_dispatch
        if on_first_dispatch is not None:
            on_first_dispatch()
            on_first_dispatch = None
        return start(context)

    if workers == 1 and guard is None:
        try:
            for context in contexts:
                if record(dispatch(play_one, context)):
                    stopped = "violation"
                    break
        except BaseException as exc:
            stopped, error = "aborted", exc
        return ExecutionResult(tuple(outcomes), stopped, error, tuple(warnings))

    pool: ProcessPoolExecutor | None = None
    try:
        if guard is not None:
            guard()
        pool = ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn"))
        submit_game = pool.submit

        def submit(context: C) -> Future:
            return dispatch(lambda game: _undisturbed(submit_game, play_one, game), context)

        if costs is not None:
            assert budget is not None
            stopped = _budgeted(submit, contexts, costs, budget, workers, submission_window, record, tick)
            return ExecutionResult(tuple(outcomes), stopped, error, tuple(warnings))
        pending = iter(contexts)
        window = len(contexts) if submission_window is None else submission_window
        futures = deque(submit(context) for context in islice(pending, window))
        while futures:  # schedule order, whatever the completion order
            future = futures.popleft()
            tick()
            while not _ended([future]):  # waiting with result() would mix up a game's own TimeoutError
                tick()
            if record(future.result()):
                stopped = "violation"
                break
            if submission_window is not None:
                try:
                    context = next(pending)
                except StopIteration:
                    pass
                else:
                    futures.append(submit(context))
    except BaseException as exc:
        stopped, error = "aborted", exc
    finally:
        if pool is not None:
            if stopped == "aborted":
                _undisturbed(_abort, pool)
            else:
                _finish(pool)
    return ExecutionResult(tuple(outcomes), stopped, error, tuple(warnings))


def _budgeted(
    submit: Callable[[C], Future],
    contexts: Sequence[C],
    costs: Sequence[int],
    budget: int,
    workers: int,
    submission_window: int | None,
    record: Callable[[GameOutcome], bool],
    tick: Callable[..., None],
) -> str | None:
    """Play ``contexts`` in ``pool`` while their ``costs`` fit ``budget``; returns ``"violation"`` or None.

    Games start in schedule order: the next game starts once its cost fits beside the running games' (or alone,
    when nothing runs), and with ``submission_window`` once fewer than that many games await collection.
    Outcomes are recorded in schedule order, each as soon as it and every earlier game have finished, so a
    later game's failure surfaces only after every earlier game is recorded, as in the eager loop.
    """
    started: deque[Future] = deque()  # submitted, not yet recorded, in schedule order
    running: dict[Future, int] = {}  # submitted and not yet finished: cost
    used = 0
    following = 0
    window = len(contexts) if submission_window is None else submission_window
    while following < len(contexts) or started:
        while following < len(contexts) and len(started) < window and (
            not running or used + costs[following] <= budget
        ):
            future = submit(contexts[following])
            started.append(future)
            running[future] = costs[following]
            used += costs[following]
            following += 1
        tick(min(workers, used * workers // budget), len(contexts) - following)
        for future in _ended(running):
            used -= running.pop(future)
        while started and started[0] not in running:
            if record(started.popleft().result()):
                return "violation"
    return None
