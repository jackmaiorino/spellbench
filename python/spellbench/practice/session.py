"""Run one seat-swapped check at a time. HTTP retries must never answer a later turn."""

from __future__ import annotations

import ipaddress
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from itertools import product
from typing import Callable, Mapping

from ..run_secret import RunSecret
from .board import Board
from .play import BOT_LINE_BYTES, PracticeResult
from .reports import Reports

MAX_PAIRS = 7


class Refusal(ValueError):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Limits:
    pairs_per_day: int = 21
    waiting: int = 20
    session_s: float = 1800
    connect_s: float = 30
    gone_s: float = 240
    poll_s: float = 10


def address_group(address: str) -> str:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)


@dataclass(frozen=True)
class Plan:
    name: str
    version: str
    pairs: tuple[tuple[str, str], ...]

    @classmethod
    def parse(cls, request: dict, catalog: dict) -> Plan:
        if set(request) != {"name", "version", "decks", "opponents", "repeat", "suite"}:
            raise Refusal("Check your options or update the practice client.")
        name, version = request["name"], request["version"]
        for value in (name, version):
            if (not isinstance(value, str) or not 1 <= len(value) <= 64
                    or not value.isprintable() or not value.strip()):
                raise Refusal("Use 1 to 64 printable characters for the bot name and version.")
        repeat, suite = request["repeat"], request["suite"]
        if type(repeat) is not int or not 1 <= repeat <= MAX_PAIRS or type(suite) is not bool:
            raise Refusal("Choose between 1 and 7 repetitions.")
        opponents, decks = request["opponents"], request["decks"]
        for values, allowed, label in ((opponents, catalog["opponents"], "opponent"),
                                       (decks, catalog["decks"], "deck")):
            if (not isinstance(values, list) or len(values) > MAX_PAIRS
                    or any(not isinstance(v, str) or v not in allowed for v in values)
                    or len(values) != len(set(values))):
                raise Refusal(f"Choose each available {label} once. Use --repeat for more pairs.")
        if suite and decks:
            raise Refusal("Choose individual decks or the suite.")
        selected = catalog["decks"] if suite else (decks or ["Burn"])
        if not opponents or not selected or any(d not in catalog["decks"] for d in selected):
            raise Refusal("Choose an available opponent and deck.")
        if len(opponents) * len(selected) * repeat > MAX_PAIRS:
            raise Refusal("A session can include at most seven pairs (14 games).")
        return cls(name, version, tuple(product(opponents, selected)) * repeat)


class Ended(Exception):
    """The session closed before the worker could finish."""


@dataclass(eq=False)
class Session:
    plan: Plan
    address: str
    limits: Limits
    seen: float = field(default_factory=time.monotonic)
    ready: bool = False
    deadline: float | None = None
    end: dict | None = None
    finished_at: float | None = None
    _changed: threading.Condition = field(default_factory=threading.Condition)
    _seq: int = 0
    _message: dict | None = None
    _answer: str | None = None

    def _finish_locked(self, reason: str, receipt: dict | None = None) -> None:
        if self.end is None:
            self.end = {"kind": "done", "reason": reason, "receipt": receipt}
            self.finished_at = time.monotonic()
            self._answer = self._message = None
            self._changed.notify_all()

    def finish(self, reason: str, receipt: dict | None = None) -> None:
        with self._changed:
            self._finish_locked(reason, receipt)

    def _expire_locked(self) -> None:
        now = time.monotonic()
        if self.deadline is not None and now >= self.deadline:
            self._finish_locked("time")
        elif now - self.seen >= (self.limits.gone_s if self.ready else self.limits.connect_s):
            self._finish_locked("lost")

    def stopped(self) -> bool:
        with self._changed:
            self._expire_locked()
            return self.end is not None

    def exchange(self, data: dict, ahead: int) -> dict:
        """Apply an answer at most once. Return the current request on a duplicate delivery."""
        seq, answer = data.get("seq"), data.get("answer")
        if set(data) != {"seq", "answer"} or type(seq) is not int or seq < 0:
            raise Refusal("Expected a sequence number and an answer.")
        if answer is not None and (not isinstance(answer, str) or "\n" in answer or "\r" in answer
                                   or len(answer.encode("utf-8")) >= BOT_LINE_BYTES):
            raise Refusal("Bot answers must fit one line of 256 KiB.")
        with self._changed:
            self._expire_locked()
            if self.end is not None:
                return self.end
            if seq > self._seq or (seq == 0 and answer is not None):
                raise Refusal("Unexpected practice sequence.")
            self.seen = time.monotonic()
            self.ready = True
            if self._message and self._seq == seq:
                if self._message["kind"] == "result" and answer is not None:
                    raise Refusal("A game result takes no answer.")
                self._answer, self._message = answer, None
                self._changed.notify_all()
            # Queued players must not occupy all the HTTP threads while a bot is thinking.
            if not ahead:
                self._changed.wait_for(lambda: self._message is not None or self.end is not None,
                                       timeout=self.limits.poll_s)
            return self.end or self._message or {"kind": "wait", "ahead": ahead}

    def send(self, kind: str, game: int | dict, *, line: str | None = None,
             child_done: Callable[[], bool] | None = None) -> str | None:
        """Block the game worker until its request is answered, abandoned or timed out."""
        with self._changed:
            self._expire_locked()
            if self.end is not None:
                raise Ended
            self._seq += 1
            self._message = {"kind": kind, "seq": self._seq, "game": game}
            if line is not None:
                self._message["line"] = line
            self._answer = None
            self._changed.notify_all()
            while self._message is not None:
                if child_done and child_done():
                    self._message = None
                    break
                self._changed.wait(0.25)
                self._expire_locked()
            if self.end is not None:
                raise Ended
            return self._answer


Play = Callable[[Session, Board, int, str, RunSecret], PracticeResult]


class Practice:
    """A single worker, a bounded queue and a daily allowance in pairs per address group."""

    def __init__(self, boards: Mapping[str, Board], reports: Reports, play: Play,
                 *, limits: Limits = Limits(), reserved: Callable[[], bool] = lambda: False) -> None:
        self._boards = boards
        self._reports = reports
        self._play = play
        self._limits = limits
        self._reserved = reserved
        decks = [d.catalog_id for d in next(iter(boards.values())).config.deck_pool]
        if not decks or any([d.catalog_id for d in board.config.deck_pool] != decks for board in boards.values()):
            raise ValueError("practice opponents require the same deck pool")
        self.catalog = {"decks": decks, "opponents": {k: b.label for k, b in boards.items()},
                        "max_pairs": MAX_PAIRS}
        self._sessions: dict[str, Session] = {}
        self._line: list[Session] = []
        self._charges: dict[str, int] = {}
        self._date = None
        self._next_sweep = 0.0
        self._changed = threading.Condition()
        self._closed = False
        self._worker = threading.Thread(target=self._serve, name="practice", daemon=True)
        self._worker.start()

    def _expire(self) -> None:
        self._next_sweep = time.monotonic() + 5
        today = datetime.now(timezone.utc).date()
        if today != self._date:
            self._date = today
            self._charges.clear()
        for key, session in list(self._sessions.items()):
            if session.stopped() and time.monotonic() - session.finished_at > self._limits.gone_s:
                del self._sessions[key]
        self._line = [s for s in self._line if s.end is None]

    def start(self, key: str, address: str, data: dict) -> dict:
        plan = Plan.parse(data, self.catalog)
        group = address_group(address)
        with self._changed:
            self._expire()
            existing = self._sessions.get(key)
            if existing is not None:
                if plan != existing.plan:
                    raise Refusal("A session cannot change after it starts.")
                if existing.end is not None:
                    raise Refusal("Practice session expired or unknown.", 410)
                return {"games": len(plan.pairs) * 2}
            if self._closed or self._reserved():
                raise Refusal("Practice is paused. Please try again later.", 503)
            if len(self._line) > self._limits.waiting or len(self._sessions) >= 256:
                raise Refusal("Practice is full. Try again in a few minutes.", 429)
            if any(s.address == group for s in self._line):
                raise Refusal("You already have a practice session.", 409)
            if self._charges.get(group, 0) + len(plan.pairs) > self._limits.pairs_per_day:
                raise Refusal("This would exceed the daily pair allowance. It resets at midnight UTC.", 429)
            session = Session(plan, group, self._limits)
            self._sessions[key] = session
            self._line.append(session)
            self._changed.notify_all()
            return {"games": len(plan.pairs) * 2}

    def step(self, key: str, data: dict, *, cancel: bool = False) -> dict:
        with self._changed:
            if time.monotonic() >= self._next_sweep:
                self._expire()
            session = self._sessions.get(key)
            if session is None:
                raise Refusal("Practice session expired or unknown.", 410)
            if cancel:
                session.finish("closing")
                self._changed.notify_all()
                return {"ok": True}
            ahead = self._line.index(session) if session in self._line else 0
        return session.exchange(data, ahead)

    def close(self) -> None:
        with self._changed:
            self._closed = True
            for session in self._line:
                session.finish("closing")
            self._changed.notify_all()
        self._worker.join(timeout=10)

    def _serve(self) -> None:
        while True:
            with self._changed:
                self._expire()
                if self._closed:
                    return
                # A client that never received its start response must not hold the only worker.
                session = next((s for s in self._line if s.ready), None)
                if session is None or self._reserved():
                    self._changed.wait(0.25 if self._line else 5)
                    continue
                self._line.remove(session)
                self._line.insert(0, session)
                session.deadline = time.monotonic() + self._limits.session_s
                self._charges[session.address] = self._charges.get(session.address, 0) + len(session.plan.pairs)
            try:
                self._run(session)
            except Ended:
                pass
            except Exception as exc:
                logging.error("Practice session stopped (%s)", type(exc).__name__)
                session.finish("closing")

    def _run(self, session: Session) -> None:
        plan, secret, games = session.plan, RunSecret.generate(), []
        for opponent, deck in plan.pairs:
            for seat in ("p0", "p1"):
                number = len(games) + 1
                if session.stopped():
                    return
                result = self._play(session, self._boards[opponent], number, deck, secret)
                game = {"game": number, "deck": deck, "opponent": opponent, "seat": seat,
                        "result": result.result, "reason": result.reason}
                games.append(game)
                session.send("result", game)
        if not session.stopped():
            session.finish("finished", self._reports.issue(plan.name, plan.version, games))
