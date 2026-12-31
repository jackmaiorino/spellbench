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


class AgentProcess:
    """A client of one agent-role process: the hello handshake, then any number of games in turn.

    ``waited_ns`` is the agent's time for the latest request (spec 11.4): from sending it to receiving the complete
    answer line, or None if no line came. Serializing the request and reading the answer are the host's own work.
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
        if peer is None:
            if argv is None:
                raise ValueError("either argv or peer is required")
            peer = wire.SubprocessPeer(argv, timeout_s=startup_timeout_s, env=env)
        self._peer = peer
        self._startup_timeout_s = startup_timeout_s
        self._clock_ns = clock_ns
        self._started_ns = clock_ns()        # the process runs from here on (spec 11.4: startup_ms)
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
        """
        request_id = f"r-{self._count}"
        self._count += 1
        line = wire.canonical_json_dumps(request(request_type, request_id, payload))
        setter = getattr(self._peer, "set_timeout", None)
        self.waited_ns = None
        sent_ns = self._clock_ns()

        def allow_what_is_left() -> None:
            if setter is not None:
                used_ns = self._clock_ns() - (sent_ns if since_ns is None else since_ns)
                setter(None if timeout_s is None else max(0.0, timeout_s - used_ns / 1e9))

        try:
            allow_what_is_left()
            self._peer.write_line(line)
            allow_what_is_left()
            raw = self._peer.read_line()
            self.waited_ns = self._clock_ns() - sent_ns
            response = wire.strict_json_loads(raw)
        except PeerTimeoutError as exc:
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
