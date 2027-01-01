"""Run one unrated game. Only a trusted parent may supply the local JOB pickle."""

from __future__ import annotations

import json
import os
import pickle
import queue
import sys
import threading
import time
from concurrent.futures import Future
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, BinaryIO, Iterator, Mapping

from .. import wire
from ..arena.config import BotSpec
from ..arena.drivers import SubprocessDriver, make_driver
from ..arena.runner import _reset_request
from ..arena.schedule import GameContext, game_setup
from ..digests import GameDigest
from ..errors import LineTooLongError, MalformedJsonError, PeerTimeoutError, ProtocolError, RemoteError, TransportError
from ..host.agent_process import AgentProcess
from ..host.engine_process import EngineProcess
from ..host.game import GameResult, play_game
from ..host.seat import SeatDriver
from ..run_secret import RunSecret
from .board import Board, server_config

BOT_LINE_BYTES = 256 * 1024
_FORFEITS = {
    "timeout": "no answer in time",
    "stalling": "too many moves without progress",
    "malformed_response": "an answer that isn't valid protocol",
    "invalid_selection": "an illegal move",
    "agent_error": "your bot reported an error",
    "transport_error": "your bot stopped",
}
_OUR_FAILURE = ("not played", "a problem on our side")


@dataclass(frozen=True)
class PracticeResult:
    game: int
    deck: str
    result: str
    reason: str
    game_digest: str


class _OurBot:
    """The driver of our own bot, which remembers that the bot is missing: its start failed, or the host closed it. The
    host does that with a bot that it judged too late, and a start that still succeeds then changes nothing."""

    def __init__(self, driver: SeatDriver) -> None:
        self._driver = driver
        self.missing = False

    def start(self, game_start: Mapping[str, Any], *, timeout_s: float) -> None:
        try:
            self._driver.start(game_start, timeout_s=timeout_s)
        except BaseException:
            self.missing = True
            raise

    def close(self) -> None:
        self.missing = True
        self._driver.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._driver, name)


def _report(result: GameResult, seat: str, *, ours_missing: bool) -> tuple[str, str]:
    if result.classification == "natural":
        if result.winner is None:
            return "draw", ""
        return ("won" if result.winner == seat else "lost"), ""
    # When neither bot starts, the host names p0. That may be the guest, but there was nobody to play against.
    if result.classification == "forfeit" and result.winner != seat and not ours_missing:
        return "lost", _FORFEITS[result.adjudication["cause"]]
    return _OUR_FAILURE


def play(board: Board, *, name: str, version: str, game: int, deck: str, secret: RunSecret,
         peer: wire.Peer) -> PracticeResult:
    """Bind seeds to the session index even when the requested deck repeats."""
    if type(game) is not int or not 1 <= game <= 14:
        raise ValueError("practice game must be between 1 and 14")
    config = server_config(board.config)
    selected = next((d for d in config.deck_specs() if d.catalog_id == deck), None)
    if not isinstance(deck, str) or selected is None:
        raise ValueError("unknown practice deck")
    _, opponent = config.bots
    guest = BotSpec(name, version, "subprocess")
    index = game - 1
    pair, slot = divmod(index, 2)
    p0, p1 = (guest, opponent) if slot == 0 else (opponent, guest)
    context = GameContext(index, secret.game_id(index), 0, pair, slot,
                          (("p0", p0), ("p1", p1)), (selected, selected))
    setup = game_setup(config, board.setup, context, secret)
    startup = config.time_control.startup_ms
    with ExitStack() as stack:
        try:
            engine = stack.enter_context(EngineProcess(config.engine_command, timeout_s=startup / 1000))
            if engine.hello().engine != board.setup.engine:
                raise ProtocolError("engine identity changed since preflight")
        except (ProtocolError, RemoteError, TransportError) as exc:
            peer.close()
            # The same halted digest as arena.runner for a game that could not start.
            digest = GameDigest(_reset_request(setup).to_json())
            fault = "timeout" if isinstance(exc, PeerTimeoutError) else "transport"
            digest.add_adjudication(classification="halted", outcome="halted",
                                    reason=f"host_engine_fault:{fault}", winner=None)
            return PracticeResult(game, deck, *_OUR_FAILURE, digest.value())

        author = SubprocessDriver(guest, startup_ms=startup, agent_factory=lambda: AgentProcess(
            peer=peer, startup_timeout_s=startup / 1000))
        stack.callback(author.close)
        other = _OurBot(make_driver(opponent, config.time_control))
        stack.callback(other.close)
        seat = f"p{slot}"
        result = play_game(setup, engine=engine, seats={seat: author, f"p{1 - slot}": other})
        report = _report(result, seat, ours_missing=other.missing)  # before the stack closes both bots
    return PracticeResult(game, deck, *report, result.game_digest)


class StdioPeer:
    """One exchange at a time on the child's pipes, with a shared write/read budget.

    A thread of its own reads the guest's lines, so an answer that came in counts from then on, however late the host
    gets to it (``arrived_ns``, see AgentProcess).
    """

    def __init__(self, stdin: BinaryIO, stdout: BinaryIO):
        self._stdout = stdout
        self._closed = False
        self._deadline: float | None = None
        self.arrived_ns: int | None = None
        # One line may wait here. The thread reads no further until it is taken, so a guest that never stops writing
        # fills its own pipe and not the host's memory.
        self._lines: queue.Queue[tuple[int, bytes | BaseException]] = queue.Queue(maxsize=1)
        threading.Thread(target=self._receive, args=(stdin,), daemon=True).start()

    def _receive(self, stdin: BinaryIO) -> None:
        line: bytes | BaseException = b"\n"
        while isinstance(line, bytes) and line.endswith(b"\n"):  # until the end, a failure or a line that is too long
            try:
                line = stdin.readline(BOT_LINE_BYTES + 1)
            except BaseException as exc:  # reported to the game, whatever it is
                line = exc
            self._lines.put((time.monotonic_ns(), line))

    def set_timeout(self, timeout_s: float | None) -> None:
        self._deadline = None if timeout_s is None else time.monotonic() + timeout_s

    def close(self) -> None:
        # These pipes belong to the process. Never close a locked stream on timeout.
        self._closed = True

    def _left(self) -> float | None:
        if self._closed:
            raise TransportError("practice peer closed")
        return None if self._deadline is None else max(0.0, self._deadline - time.monotonic())

    @contextmanager
    def _permanent(self) -> Iterator[None]:
        """A timeout or a failure ends this peer for good."""
        try:
            yield
        except (TimeoutError, queue.Empty) as exc:
            self.close()
            raise PeerTimeoutError("practice pipe timeout") from exc
        except (OSError, ValueError) as exc:
            self.close()
            raise TransportError("practice pipe failed") from exc

    def write_line(self, payload: bytes) -> None:
        if len(payload) + 1 > wire.MAX_LINE_BYTES:
            raise LineTooLongError("practice request too long")
        remaining = self._left()
        sent: Future[None] = Future()

        def send() -> None:
            try:
                frame = payload + b"\n"
                if self._stdout.write(frame) != len(frame):
                    raise OSError("short practice write")
                self._stdout.flush()
                sent.set_result(None)
            except BaseException as exc:
                sent.set_exception(exc)

        with self._permanent():
            if remaining == 0:
                raise TimeoutError
            threading.Thread(target=send, daemon=True).start()  # portable to Windows pipes too
            sent.result(timeout=remaining)

    def read_line(self) -> bytes:
        remaining = self._left()
        with self._permanent():
            self.arrived_ns, line = self._lines.get(timeout=remaining)
            if isinstance(line, BaseException):
                raise line
        if not line or len(line) > BOT_LINE_BYTES or not line.endswith(b"\n"):
            self.close()
            if not line:
                raise TransportError("practice pipe EOF")
            if len(line) > BOT_LINE_BYTES:
                raise LineTooLongError("practice answer too long")
            raise MalformedJsonError("incomplete practice answer")
        return wire.strip_line_terminator(line)


def _main(job: Path, result: Path, group: Path | None = None) -> None:
    # Move before loading the job or creating descendants, including any new sessions.
    if group is not None:
        (group / "cgroup.procs").write_text(str(os.getpid()))
    # Only the parent creates this private file. No protocol data is ever unpickled.
    kwargs = pickle.loads(job.read_bytes())
    # Separate wrappers keep blocked daemon threads off Python's standard stream
    # locks, which the interpreter needs when shutting down after a timeout.
    peer = StdioPeer(open(sys.stdin.fileno(), "rb", closefd=False),
                     open(sys.stdout.fileno(), "wb", closefd=False))
    outcome = play(**kwargs, peer=peer)
    result.write_text(json.dumps(asdict(outcome)), encoding="utf-8")


if __name__ == "__main__":
    _main(*map(Path, sys.argv[1:]))
