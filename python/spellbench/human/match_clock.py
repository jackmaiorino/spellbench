"""One local Basilisk match. The session and its London engine take turns running the clock.

Only the owner of a decision starts and stops its clock. The launcher reads a projection
of the same row and never adjudicates. Monotonic time is shared across processes on this
host. A session is not resumed after a process crash or reboot.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

MS = 1_000_000
BANK_MINUTES = 45
BRANCH_MINUTES = 25
BANK_MS = BANK_MINUTES * 60_000
# Countdowns normally last about one second, but browser frames can stall.
# Limit the exemption once per prompt, even across mode changes and reconnects.
AUTOPASS_LIMIT_MS = 90_000


def match_minutes(search: str) -> int:
    return BRANCH_MINUTES if search == "branching" else BANK_MINUTES


def _public(state: dict) -> dict:
    result = {key: state[key] for key in ("active", "human_wins", "bot_wins", "game", "over", "winner", "reason")}
    for side in ("human", "bot"):
        left = state[side] if state["active"] != side else max(0, state["deadline"] - time.monotonic_ns())
        if left > state[side]:  # The decision is open, but charging hasn't started.
            left = state[side]
            result["active"] = None
        result[side + "_ms"] = (left + MS - 1) // MS
    return result


def snapshot(path: Path) -> dict | None:
    """One consistent read, including while the launcher is waiting for the table to open."""
    if not path.is_file():
        return None
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.1)) as db:
            row = db.execute("SELECT state FROM match_clock").fetchone()
            if not row:
                return None
            state = json.loads(row[0])
            view = _public(state)
            # This is a control for the next game. Keep the saved receipt format unchanged.
            if state.get("finished") and not state["over"]:
                view["chooser"] = state["chooser"]
            return view
    except sqlite3.OperationalError:  # first transaction in progress or a busy file
        return None


def _stop(state: dict, now: int) -> None:
    side = state["active"]
    if side:
        # A concession can sample its timestamp just before a concurrent
        # engine question acquires the database lock and starts this clock.
        state[side] = min(state[side], max(0, state["deadline"] - now))
        state["active"] = None
        if not state[side]:
            state.update(over=True, reason="timeout", winner="bot" if side == "human" else "human")


class GameStopped(Exception):
    """Discard a late native choice, including after a concession."""


class MatchClock:
    def __init__(self, path: Path):
        self.path = path
        # One connection per process. Keep the WAL open across the many short
        # native questions and serialize the relay and session threads locally.
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("PRAGMA synchronous=NORMAL")

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @classmethod
    def create(cls, path: Path, bank_ms: int = BANK_MS) -> MatchClock:
        state = dict(human=bank_ms * MS, bot=bank_ms * MS, active=None, human_wins=0, bot_wins=0,
                     game=1, game_id=None, over=False, winner=None, reason=None, match_id=uuid4().hex,
                     chooser="human", bank_ms=bank_ms)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE match_clock (state TEXT NOT NULL)")
            db.execute("INSERT INTO match_clock VALUES (?)", (json.dumps(state),))
        return cls(path)

    @contextmanager
    def _edit(self, game_id: str | None = None):
        with self._lock, self._db as db:
            db.execute("BEGIN IMMEDIATE")
            state = json.loads(db.execute("SELECT state FROM match_clock").fetchone()[0])
            if game_id is not None and state["game_id"] != game_id:
                raise ValueError("Stale match game")
            yield state
            db.execute("UPDATE match_clock SET state = ?", (json.dumps(state),))

    def start_game(self, game_id: str) -> None:
        with self._edit() as state:
            if state["over"] or (state["game_id"] is not None and not state["finished"]):
                raise ValueError("The match is over or the previous game is still open")
            if state["game_id"] is not None:
                state["game"] += 1
            state.update(game_id=game_id, ended=False, finished=False)

    def _start(self, game_id: str, side: str, *, mana_only: bool = False, autopass: bool = False,
               branching: bool = False) -> tuple[int, int]:
        with self._edit(game_id) as state:
            if state["ended"] or state["over"]:
                raise GameStopped()
            if state["active"]:
                raise ValueError("Another decision is on the clock")
            now = time.monotonic_ns()
            # Time on this prompt is either charged or exempt. Its latest
            # possible deadline stays fixed across toggles and reconnects.
            deadline = now + state[side]
            state["latest_deadline"] = deadline + (AUTOPASS_LIMIT_MS * MS if mana_only else 0)
            state.update(active=side, deadline=state["latest_deadline"] if autopass else deadline)
            if branching:
                if side != "bot" or state["bank_ms"] != BRANCH_MINUTES * 60_000:
                    raise ValueError("Branching requires the bot's 25-minute match clock")
                # The native player apportions this allowance between decisions.
                # Cumulative ceilings carry unused time forward and leave ten
                # seconds at the end of game three. The hard deadline is unchanged.
                ceiling = (640_000, 1_330_000, 1_490_000)[state["game"] - 1]
                spent = state["bank_ms"] - state[side] // MS
                return state["deadline"], max(0, ceiling - spent)
            return state["deadline"], max(1, state[side] // MS // (40 * max(1, 4 - state["game"])))

    def present(self, game_id: str, *, mana_only: bool = False, autopass: bool = False) -> int:
        return self._start(game_id, "human", mana_only=mana_only, autopass=autopass)[0]

    def set_autopass(self, game_id: str, enabled: bool) -> int:
        """Settle any time already spent in Full control before changing the open prompt's deadline."""
        with self._edit(game_id) as state:
            if state["active"] != "human":
                raise ValueError("No human question is on the clock")
            now = time.monotonic_ns()
            if now < state["deadline"]:
                state["human"] = min(state["human"], state["deadline"] - now)
                state["deadline"] = state["latest_deadline"] if enabled else now + state["human"]
            return state["deadline"]

    def answer(self, game_id: str) -> bool:
        now = time.monotonic_ns()
        with self._edit(game_id) as state:
            if state["active"] != "human":
                raise ValueError("No human question is on the clock")
            _stop(state, now)
            return not state["over"]

    @contextmanager
    def search(self, game_id: str, kill, *, branching: bool = False):
        """The soft search budget is advisory. A hung native call cannot outlast the bank."""
        deadline, budget = self._start(game_id, "bot", branching=branching)
        done = threading.Event()

        def watch():
            # A human may concede while the native peer is blocked. Check only
            # on longer calls so the table never waits out a whole bank to close.
            while not done.is_set():
                left = (deadline - time.monotonic_ns()) / 1e9
                if left <= 0:
                    kill()
                    return
                if done.wait(min(0.25, left)):
                    return
                if left > 0.25:
                    view = snapshot(self.path)
                    if view and view["active"] != "bot" and not done.is_set():
                        kill()
                        return

        watchdog = threading.Thread(target=watch, daemon=True)
        watchdog.start()
        try:
            yield budget
        finally:
            now = time.monotonic_ns()
            done.set()
            watchdog.join()  # the watchdog must never affect another question
            with self._edit(game_id) as state:
                _stop(state, now)
                stopped = state["ended"] or state["over"]
            if stopped:
                raise GameStopped()

    def end_game(self, game_id: str) -> str | None:
        """Freeze as soon as the game ends, even when the arena is still processing a concession."""
        now = time.monotonic_ns()
        with self._edit(game_id) as state:
            _stop(state, now)
            state["ended"] = True
            return state["winner"] if state["reason"] == "timeout" else None

    def finish(self, game_id: str, winner: str | None, *, interrupted: bool = False) -> dict:
        """Commit the score before releasing this game's receipt. Only the session calls this."""
        with self._edit(game_id) as state:
            if not state["ended"] or state["finished"]:
                raise ValueError("The game is still running or already counted")
            state["finished"] = True
            # A flag has already decided the match, regardless of previous game wins.
            if not state["over"] and interrupted:
                state.update(over=True, reason="interrupted")
            elif not state["over"]:
                if winner:
                    state[winner + "_wins"] += 1
                    # The loser chooses next. A draw leaves the same player in charge.
                    state["chooser"] = "human" if winner == "bot" else "bot"
                human, bot = state["human_wins"], state["bot_wins"]
                if max(human, bot) == 2 or state["game"] == 3:
                    state.update(over=True, reason="wins" if max(human, bot) == 2 else "games",
                                 winner="draw" if human == bot else "human" if human > bot else "bot")
            return {**_public(state), "match_id": state["match_id"]}
