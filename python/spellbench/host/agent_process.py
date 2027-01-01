"""The host's client of one agent process (spec 10).

Performs the ``hello`` handshake and drives ``game_start``/``choose``/``game_over``. Every
failure, on either the write or the read side, is mapped to a :class:`~spellbench.host.seat.SeatFailure`
whose ``cause`` is one of the forfeit causes of spec 11.5; nothing the peer said or wrote
(its stderr, a raw line, an error's message) ever reaches the failure's ``detail`` (R2-15).

One budget covers an exchange's write and its read together (R2-5): a pipe to a bot that
stopped reading blocks the writer once its OS buffer fills (about 4 KiB on Windows, 64 KiB on Linux), and a
``choose`` request carries the whole board, so it is exactly the request most likely to fill
one. The bound itself lives in :class:`~spellbench.wire.SubprocessPeer.write_line`, which
every role's peer shares (R2-5); on expiry it raises the same :class:`~spellbench.errors.PeerTimeoutError`
a stalled read would, so ``_exchange`` maps a write timeout and a read timeout to
:class:`~spellbench.host.seat.SeatFailure` in exactly the same place, with no separate code path.
"""

from __future__ import annotations

import queue
import time
from typing import Any, Callable, Mapping, Sequence, TypeVar

from .. import wire
from ..agent_messages import AGENT_ERROR_CODES, AgentHelloOk, Choice, read_ack, read_error, request
from ..errors import MalformedJsonError, PeerTimeoutError, TransportError, ValidationError
from ..messages import PROTOCOL_MINOR
from ..wire import Peer
from .seat import SeatFailure

_T = TypeVar("_T")


def _ms(seconds: float | None) -> int | None:
    return None if seconds is None else round(seconds * 1000)


class _Arrivals(queue.Queue):
    """A peer's queue of lines that notes when each came in. ``taken_ns`` is that time for the one taken last.

    One line can wait here. The thread that reads the process's output goes no further until it is taken, so a bot
    that never stops writing fills its own pipe and not the host's memory.
    """

    def __init__(self, clock_ns: Callable[[], int]) -> None:
        super().__init__(maxsize=1)
        self._clock_ns = clock_ns
        self.taken_ns: int | None = None

    def release(self) -> None:
        """No more lines are wanted. A new one now replaces the one that waits, so the reading thread need not wait and
        gets to the end of the output."""
        with self.mutex:
            self.maxsize = 2            # there is never more than one line, so there is always room
            self.not_full.notify()

    def _put(self, item: Any) -> None:  # called on the thread that reads the process's output
        self.queue.clear()              # empty anyway, except after release()
        super()._put((self._clock_ns(), item))

    def _get(self) -> Any:
        self.taken_ns, item = super()._get()
        return item


class _BotPeer(wire.SubprocessPeer):
    """A bot's process whose lines have the time at which the thread that reads its output got them. How late the
    game gets to a line then makes no difference.

    ``wire.py`` belongs to the pinned files of the rated builtin bots, so it stays as it is, and the queue that its
    constructor makes and hands to the reading thread is swapped here.
    """

    def __init__(self, argv: Sequence[str], *, clock_ns: Callable[[], int], **options: Any) -> None:
        self._clock_ns = clock_ns
        super().__init__(argv, **options)

    @property
    def _stdout(self) -> _Arrivals:
        return self._lines

    @_stdout.setter
    def _stdout(self, plain: "queue.Queue[bytes | BaseException]") -> None:
        self._lines = _Arrivals(self._clock_ns)

    @property
    def arrived_ns(self) -> int | None:
        return self._lines.taken_ns

    def _finish_close(self) -> None:  # close() and a write that took too long both come here
        self._lines.release()
        super()._finish_close()


class AgentProcess:
    """A client of one agent-role process: the hello handshake, then any number of games in turn.

    ``waited_ns`` is the agent's time for the latest request (spec 11.4): from sending it until the complete answer
    line came in or the request failed, and the whole budget if that ran out. Serializing the request and reading the
    answer are the host's own work. A peer may tell when its latest line came in (``arrived_ns``, on the same clock).
    Without that, the line counts from when the host has it.
    """

    def __init__(
        self,
        argv: Sequence[str] | None = None,
        *,
        peer: Peer | None = None,
        startup_timeout_s: float | None = None,
        env: Mapping[str, str] | None = None,
        clock_ns: Callable[[], int] = time.monotonic_ns,
    ) -> None:
        self._started_ns = clock_ns()        # startup_ms counts from the launch (spec 11.4)
        if peer is None:
            if argv is None:
                raise ValueError("either argv or peer is required")
            peer = _BotPeer(argv, clock_ns=clock_ns, timeout_s=startup_timeout_s, env=env)
        self._peer = peer
        self._startup_timeout_s = startup_timeout_s
        self._clock_ns = clock_ns
        self._count = 0
        self.waited_ns: int | None = None

    def stderr_text(self) -> str:
        """The spawned peer's captured stderr, or "" for an injected peer."""
        reader = getattr(self._peer, "stderr_text", None)
        return reader() if reader is not None else ""

    def hello(self) -> AgentHelloOk:
        request_id, response = self._exchange(
            "hello", {"protocol_minor": PROTOCOL_MINOR}, timeout_s=self._startup_timeout_s, phase="hello",
            since_ns=self._started_ns,
        )
        return self._read(response, phase="hello", reader=lambda value: AgentHelloOk.from_json(value, request_id=request_id))

    def game_start(self, payload: Mapping[str, Any], *, timeout_s: float) -> None:
        request_id, response = self._exchange("game_start", payload, timeout_s=timeout_s, phase="game_start")
        self._read(response, phase="game_start", reader=lambda value: read_ack(value, request_id=request_id))

    def choose(self, payload: Mapping[str, Any], *, timeout_s: float) -> Choice:
        request_id, response = self._exchange("choose", payload, timeout_s=timeout_s, phase="choose")
        return self._read(response, phase="choose", reader=lambda value: Choice.from_json(value, request_id=request_id))

    def game_over(self, payload: Mapping[str, Any], *, timeout_s: float) -> None:
        request_id, response = self._exchange("game_over", payload, timeout_s=timeout_s, phase="game_over")
        self._read(response, phase="game_over", reader=lambda value: read_ack(value, request_id=request_id))

    def close(self) -> None:
        self._peer.close()

    def __enter__(self) -> "AgentProcess":
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    # ------------------------------------------------------------------

    def _exchange(
        self, request_type: str, payload: Mapping[str, Any], *, timeout_s: float | None, phase: str,
        since_ns: int | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """Send one request and return ``(request_id, response)``; an error envelope raises directly.

        The write and the read share one budget (R2-5), which runs from the start of the write, or
        from ``since_ns``. The peer bounds each of them by its timeout, so the read gets what is left.
        A line can still come in too late, because a read with nothing left returns one that is there.
        That is a timeout here, except for ``choose``: the game judges a decision's time itself.
        """
        request_id = f"r-{self._count}"
        self._count += 1
        line = wire.canonical_json_dumps(request(request_type, request_id, payload))
        setter = getattr(self._peer, "set_timeout", None)
        self.waited_ns = None
        sent_ns = self._clock_ns()
        from_ns = sent_ns if since_ns is None else since_ns

        def allow_what_is_left() -> None:
            if setter is not None:
                setter(None if timeout_s is None else max(0.0, timeout_s - (self._clock_ns() - from_ns) / 1e9))

        try:
            try:
                allow_what_is_left()
                self._peer.write_line(line)
                allow_what_is_left()
                raw = self._peer.read_line()
            finally:
                arrived_ns = getattr(self._peer, "arrived_ns", None)
                if arrived_ns is None or arrived_ns < sent_ns:  # an earlier line's time: this request got none
                    arrived_ns = self._clock_ns()
                self.waited_ns = arrived_ns - sent_ns
            if phase != "choose" and timeout_s is not None and arrived_ns - from_ns > round(timeout_s * 1e9):
                raise PeerTimeoutError(f"the answer to {phase} came too late")
            response = wire.strict_json_loads(raw)
        except PeerTimeoutError as exc:
            if timeout_s is not None:
                self.waited_ns = round(timeout_s * 1000) * 1_000_000
            raise SeatFailure(
                "timeout", f"no answer to {phase} within {_ms(timeout_s)} ms", diagnostic=f"{exc}\n{self.stderr_text()}"
            ) from exc
        except TransportError as exc:
            raise SeatFailure(
                "transport_error", f"the bot process failed during {phase}", diagnostic=f"{exc}\n{self.stderr_text()}"
            ) from exc
        except MalformedJsonError as exc:
            raise SeatFailure(
                "malformed_response",
                f"the answer to {phase} was not a valid protocol message",
                diagnostic=f"{exc}\n{self.stderr_text()}",
            ) from exc
        try:
            error = read_error(response, request_id=request_id)
        except ValidationError as exc:
            raise SeatFailure(
                "malformed_response",
                f"the answer to {phase} was not a valid protocol message",
                diagnostic=f"{exc}\n{self.stderr_text()}",
            ) from exc
        if error is not None:
            code, message = error
            quoted = f" ({code})" if code in AGENT_ERROR_CODES else ""
            raise SeatFailure(
                "agent_error", f"{phase} was answered with an error{quoted}", diagnostic=f"{message}\n{self.stderr_text()}"
            )
        return request_id, response

    def _read(self, response: dict[str, Any], *, phase: str, reader: Callable[[dict[str, Any]], _T]) -> _T:
        """Apply ``reader`` to ``response``, mapping a binding or field failure to ``malformed_response``."""
        try:
            return reader(response)
        except ValidationError as exc:
            raise SeatFailure(
                "malformed_response",
                f"the answer to {phase} was not a valid protocol message",
                diagnostic=f"{exc}\n{self.stderr_text()}",
            ) from exc
