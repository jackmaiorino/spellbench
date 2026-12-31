"""Run one unrated game. Only a trusted parent may supply the local JOB pickle."""

from __future__ import annotations

import json
import os
import pickle
import sys
import threading
import time
from concurrent.futures import Future
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import BinaryIO, Callable, TypeVar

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
_T = TypeVar("_T")


@dataclass(frozen=True)
class PracticeResult:
    game: int
    deck: str
    result: str
    reason: str
    game_digest: str


def _report(result: GameResult, seat: str) -> tuple[str, str]:
    if result.classification == "natural":
        if result.winner is None:
            return "draw", ""
        return ("won" if result.winner == seat else "lost"), ""
    if result.classification == "forfeit" and result.winner != seat:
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
        other = make_driver(opponent, config.time_control)
        stack.callback(other.close)
        seat = f"p{slot}"
        result = play_game(setup, engine=engine, seats={seat: author, f"p{1 - slot}": other})
    return PracticeResult(game, deck, *_report(result, seat), result.game_digest)


class StdioPeer:
    """One exchange at a time on the child's pipes, with a shared write/read budget."""

    def __init__(self, stdin: BinaryIO, stdout: BinaryIO):
        self._stdin = stdin
        self._stdout = stdout
        self._closed = False
        self._deadline: float | None = None
        self.arrived_ns: int | None = None  # when the latest line came in (AgentProcess)

    def set_timeout(self, timeout_s: float | None) -> None:
        self._deadline = None if timeout_s is None else time.monotonic() + timeout_s

    def close(self) -> None:
        # These pipes belong to the process. Never close a locked stream on timeout.
        self._closed = True

    def _bounded(self, operation: Callable[[], _T]) -> _T:
        if self._closed:
            raise TransportError("practice peer closed")
        result: Future[_T] = Future()

        def run() -> None:
            try:
                result.set_result(operation())
            except BaseException as exc:
                result.set_exception(exc)

        # Portable to Windows pipes too. A timeout ends this peer permanently.
        try:
            remaining = None if self._deadline is None else self._deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                raise TimeoutError
            threading.Thread(target=run, daemon=True).start()
            return result.result(timeout=remaining)
        except TimeoutError as exc:
            self.close()
            raise PeerTimeoutError("practice pipe timeout") from exc
        except (OSError, ValueError) as exc:
            self.close()
            raise TransportError("practice pipe failed") from exc

    def write_line(self, payload: bytes) -> None:
        if len(payload) + 1 > wire.MAX_LINE_BYTES:
            raise LineTooLongError("practice request too long")

        def send() -> None:
            frame = payload + b"\n"
            if self._stdout.write(frame) != len(frame):
                raise OSError("short practice write")
            self._stdout.flush()

        self._bounded(send)

    def read_line(self) -> bytes:
        def receive() -> bytes:
            line = self._stdin.readline(BOT_LINE_BYTES + 1)
            self.arrived_ns = time.monotonic_ns()
            return line

        line = self._bounded(receive)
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
