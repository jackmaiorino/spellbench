"""Schedule-order execution: the same prefix whatever the worker count (Decision 6)."""

from __future__ import annotations

import multiprocessing
import signal
import threading
import time

import pytest

from spellbench.arena.executor import GameOutcome, execute
from spellbench.arena import executor
from spellbench.arena.ledger import parse_ledger

from test_ledger import VALID, row


def play_one(index: int) -> GameOutcome:
    """Top-level so spawned workers can import it: game 3 breaks a validator rule, game 9 raises."""
    if index == 9:
        raise RuntimeError("the engine binary vanished")
    value = row(game_index=index) if index != 3 else {**VALID["validator halt"], "game_index": 3}
    violation = {"game_index": 3, "game_id": value["game_id"], "rule": "V4", "detail": "stale"} if index == 3 else None
    (parsed,) = parse_ledger([value])
    return GameOutcome(row=parsed, diagnostics=(), violation=violation, engine={"name": "fake"})


def slow_or_failing(index: int) -> GameOutcome:
    """Game 0 fails at once; every other game would run for 30 s."""
    if index == 0:
        raise RuntimeError("the engine binary vanished")
    time.sleep(30)
    return play_one(index)


def slow_or_violating(index: int) -> GameOutcome:
    """Game 3 breaks a rule at once; every other game runs for 30 s."""
    if index != 3:
        time.sleep(30)
    return play_one(index)


@pytest.mark.parametrize("workers", [1, 3])
def test_a_violation_ends_the_prefix_at_that_game(workers: int) -> None:
    result = execute(list(range(8)), play_one, workers=workers)
    assert result.stopped == "violation" and [o.row.game_index for o in result.outcomes] == [0, 1, 2, 3]


@pytest.mark.parametrize("workers", [1, 2])
def test_all_games_in_schedule_order(workers: int) -> None:
    seen = []
    result = execute([0, 1, 2, 4, 5], play_one, workers=workers, on_outcome=lambda outcome: seen.append(outcome.row.game_index))
    assert result.stopped is None and seen == [0, 1, 2, 4, 5]


@pytest.mark.parametrize("workers", [1, 2])
@pytest.mark.parametrize("bounded", [False, True])
def test_an_error_aborts_with_the_prefix(workers: int, bounded: bool) -> None:
    result = execute([0, 1, 9, 2], play_one, workers=workers,
                     submission_window=workers if bounded else None)
    assert result.stopped == "aborted" and [o.row.game_index for o in result.outcomes] == [0, 1]
    assert "vanished" in str(result.error)


def timing_out(index: int) -> GameOutcome:
    """Game 1 fails with the exception that waiting for an unfinished game raises too."""
    if index == 1:
        raise TimeoutError("the disk did not answer")
    return play_one(index)


@pytest.mark.parametrize("window", [None, 2])
def test_a_games_own_timeout_error_ends_the_run(window: int | None) -> None:
    checks: list[None] = []

    def guard() -> None:
        checks.append(None)
        if len(checks) > 100:
            raise AssertionError("still waiting for a game that is over")

    result = execute([0, 1, 2], timing_out, workers=2, submission_window=window, guard=guard)
    assert result.stopped == "aborted" and [o.row.game_index for o in result.outcomes] == [0]
    assert isinstance(result.error, TimeoutError) and "disk" in str(result.error)


def test_an_interrupt_in_the_parent_aborts_and_keeps_what_was_recorded() -> None:
    def interrupt(outcome):
        if outcome.row.game_index == 1:
            raise KeyboardInterrupt

    result = execute([0, 1, 2], play_one, workers=1, on_outcome=interrupt)
    assert result.stopped == "aborted" and isinstance(result.error, KeyboardInterrupt)
    assert [o.row.game_index for o in result.outcomes] == [0, 1]


@pytest.fixture
def ctrl_c():
    """Python's own Ctrl+C handler, whatever the shell passed on, and a function that presses it later. Both end with
    the test."""
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    timers: list[threading.Timer] = []

    def press(after: float) -> list[float]:
        pressed: list[float] = []

        def now() -> None:
            pressed.append(time.monotonic())
            signal.raise_signal(signal.SIGINT)

        timers.append(threading.Timer(after, now))
        timers[-1].start()
        return pressed

    yield press
    for timer in timers:
        timer.cancel()
        timer.join()
    signal.signal(signal.SIGINT, previous)


@pytest.mark.parametrize("costs", [None, [1, 1, 1]], ids=["one cost", "budgeted"])
@pytest.mark.parametrize("call", ["submit", "wait"])
def test_a_ctrl_c_inside_a_call_into_the_pool_is_raised_after_it(ctrl_c, monkeypatch, call: str, costs) -> None:
    """Raised inside, it can leave a future's lock held. The pool's thread then waits for that lock for ever, and Python
    waits for that thread when it exits: a run that has published everything would never end."""
    seen: list[str] = []
    owner = executor if call == "wait" else executor.ProcessPoolExecutor
    real = getattr(owner, call)

    def interrupted(*args, **keywords):
        if not seen:
            seen.append("arrived")
            signal.raise_signal(signal.SIGINT)
            seen.append("the call went on")
        return real(*args, **keywords)

    monkeypatch.setattr(owner, call, interrupted)
    result = execute([0, 1, 2], play_one, workers=2, costs=costs, budget=None if costs is None else 2)
    assert seen == ["arrived", "the call went on"]
    assert result.stopped == "aborted" and isinstance(result.error, KeyboardInterrupt)


def test_a_ctrl_c_during_a_long_game_is_raised_soon(ctrl_c, monkeypatch) -> None:
    """A wait is not woken by the signal on every system, so it has to be short, whatever the monitor's interval is."""
    monkeypatch.setattr(executor, "WAIT_SLICE_S", 25.0)
    pressed = ctrl_c(2)
    result = execute([1, 2], slow_or_failing, workers=2)
    assert result.stopped == "aborted" and isinstance(result.error, KeyboardInterrupt)
    assert time.monotonic() - pressed[0] < 10


@pytest.mark.parametrize("costs", [None, [1, 1, 1, 1]], ids=["one cost", "budgeted"])
def test_a_ctrl_c_after_a_violation_ends_the_games_that_still_run(ctrl_c, costs) -> None:
    """Their results are dropped anyway, so nobody has to wait for them."""
    before = set(multiprocessing.active_children())
    pressed = ctrl_c(4)
    with pytest.raises(KeyboardInterrupt):
        execute([3, 1, 2, 4], slow_or_violating, workers=2, costs=costs, budget=None if costs is None else 2)
    assert time.monotonic() - pressed[0] < 10
    deadline = time.monotonic() + 10
    while set(multiprocessing.active_children()) - before and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not set(multiprocessing.active_children()) - before


def test_a_ctrl_c_during_the_abort_is_raised_after_it(ctrl_c, monkeypatch) -> None:
    """The abort itself is not cut short: every worker is ended, then the interrupt is raised."""
    real, ended = executor._terminate_workers, []

    def interrupted(pool) -> None:
        signal.raise_signal(signal.SIGINT)
        real(pool)
        ended.append(pool)

    monkeypatch.setattr(executor, "_terminate_workers", interrupted)
    with pytest.raises(KeyboardInterrupt):
        execute([0, 1, 2], slow_or_failing, workers=3)
    assert len(ended) == 1


def test_an_abort_does_not_wait_for_running_games() -> None:
    started = time.monotonic()
    result = execute([0, 1, 2], slow_or_failing, workers=3)
    assert result.stopped == "aborted" and result.outcomes == ()
    assert time.monotonic() - started < 20                     # the two 30 s games were terminated (R3-31)


def test_warnings_reach_the_callback_as_they_happen() -> None:
    class Monitor:
        def tick(self, *, running: int, queued: int, completed: int) -> str:
            return f"tick after {completed} games"

    seen: list[str] = []
    result = execute([0, 1, 2], play_one, workers=2, monitor=Monitor(), on_warning=seen.append)
    assert seen and seen == list(result.warnings)                # R3-6


@pytest.fixture
def submissions(monkeypatch):
    """Observe actual spawned-pool submissions without changing worker behavior."""
    seen = []
    original = executor.ProcessPoolExecutor

    class ObservedPool(original):
        def submit(self, function, context):
            seen.append(context)
            return super().submit(function, context)

    monkeypatch.setattr(executor, "ProcessPoolExecutor", ObservedPool)
    return seen


@pytest.mark.parametrize("window", [1, 2])
def test_window_waits_for_collection_and_preserves_complete_payloads(submissions, window):
    contexts = [0, 1, 2, 4, 5]
    acknowledged = []

    def collect(outcome):
        # No next task has been submitted while this result awaits its ACK.
        assert submissions == contexts[:min(len(contexts), window + len(acknowledged))]
        acknowledged.append(outcome.row.game_index)

    result = execute(contexts, play_one, workers=2, submission_window=window, on_outcome=collect)
    serial = execute(contexts, play_one, workers=1)
    assert result == serial
    assert acknowledged == contexts
    assert submissions == contexts


def test_default_still_submits_the_complete_schedule(submissions):
    contexts = [0, 1, 2, 4]

    def collect(outcome):
        assert submissions == contexts

    result = execute(contexts, play_one, workers=2, on_outcome=collect)
    assert result.stopped is None


def test_failed_collection_stops_window_replenishment(submissions):
    def collect(outcome):
        assert submissions == [0, 1]
        raise RuntimeError("cold acknowledgment missing")

    result = execute([0, 1, 2, 4], play_one, workers=2, submission_window=2, on_outcome=collect)
    assert result.stopped == "aborted"
    assert [outcome.row.game_index for outcome in result.outcomes] == [0]
    assert str(result.error) == "cold acknowledgment missing"
    assert submissions == [0, 1]


def test_guard_refusal_after_collection_stops_window_replenishment(submissions):
    acknowledged = []

    def guard():
        if acknowledged:
            raise RuntimeError("collection exceeded storage budget")

    result = execute([0, 1, 2, 4], play_one, workers=2, submission_window=2,
                     on_outcome=lambda outcome: acknowledged.append(outcome.row.game_index), guard=guard)
    assert result.stopped == "aborted"
    assert acknowledged == [0]
    assert [outcome.row.game_index for outcome in result.outcomes] == [0]
    assert str(result.error) == "collection exceeded storage budget"
    assert submissions == [0, 1]


def test_violation_stops_window_replenishment(submissions):
    result = execute([3, 0, 1, 2], play_one, workers=2, submission_window=2)
    assert result.stopped == "violation"
    assert [outcome.row.game_index for outcome in result.outcomes] == [3]
    assert submissions == [3, 0]


@pytest.mark.parametrize("window", [0, -1, True, 3])
def test_invalid_window_is_refused_before_submission(submissions, window):
    with pytest.raises(ValueError, match="submission_window"):
        execute([0, 1], play_one, workers=2, submission_window=window)
    assert submissions == []
