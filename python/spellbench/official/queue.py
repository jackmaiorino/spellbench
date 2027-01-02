"""One durable queue per installation. No commands, private keys or game traffic in SQLite."""
from __future__ import annotations

import hmac
import json
import sqlite3
import time
from pathlib import Path

from ..practice.session import address_group
from .common import DAILY_LIMIT, DIFFERENT_ENTRY, FULL, NAME_TAKEN, UNKNOWN, Entry, Refused, key

NEXT = {"qualifying": {"qualified", "declined", "held"},
        "qualified": {"unrated"}, "held": {"unrated"},
        "playing": {"awaiting_publication", "unrated", "held"},
        "awaiting_publication": {"published"}}


class Entries:
    """A single broker event loop owns this connection. No await within a transaction."""

    def __init__(self, path: Path, salt: bytes, *, capacity: int = 32, daily: int = 3):
        if min(capacity, daily) < 1:
            raise ValueError("Queue limits must be positive.")
        self.capacity, self.daily = capacity, daily
        self.salt = salt
        self.db = sqlite3.connect(path)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS entries (
                ticket TEXT PRIMARY KEY, entry TEXT NOT NULL, state TEXT NOT NULL,
                created INTEGER NOT NULL, address TEXT, result TEXT);
            CREATE INDEX IF NOT EXISTS by_state ON entries(state);
            CREATE INDEX IF NOT EXISTS by_address ON entries(address);
        """)

    def register(self, identity: str, entry: Entry, address: str, *, online=()) -> None:
        key(identity)
        raw = json.dumps(entry.public(), sort_keys=True, ensure_ascii=False)
        now = int(time.time())
        day = now // 86400
        group = hmac.digest(self.salt, f"{day}/{address_group(address)}".encode(), "sha256").hex()
        with self.db as db:
            db.execute("UPDATE entries SET address=NULL WHERE created < ? AND address IS NOT NULL", (day * 86400,))
            # Do not expire connected authors or any attempt already taken.
            expired = [row for row in db.execute(
                "SELECT ticket FROM entries WHERE state='queued' AND created < ?", (now - 86400,))
                if row[0] not in online]
            db.executemany("UPDATE entries SET state='declined' WHERE ticket=?", expired)
            row = db.execute("SELECT entry FROM entries WHERE ticket=?", (identity,)).fetchone()
            if row:
                if row[0] != raw:
                    raise Refused(DIFFERENT_ENTRY)
                return
            if db.execute("SELECT 1 FROM entries WHERE state != 'declined' AND "
                          "lower(json_extract(entry, '$.name')) = lower(?)", (entry.name,)).fetchone():
                raise Refused(NAME_TAKEN)
            if db.execute("SELECT count(*) FROM entries WHERE address=?", (group,)).fetchone()[0] >= self.daily:
                raise Refused(DAILY_LIMIT)
            if db.execute("SELECT count(*) FROM entries WHERE state='queued'").fetchone()[0] >= self.capacity:
                raise Refused(FULL)
            db.execute("INSERT INTO entries VALUES (?, ?, 'queued', ?, ?, NULL)", (identity, raw, now, group))

    def read(self, identity: str) -> dict:
        row = self.db.execute("SELECT state, entry, result FROM entries WHERE ticket=?", (key(identity),)).fetchone()
        if row is None:
            raise Refused(UNKNOWN)
        return {"ticket": identity, "status": row[0], "entry": json.loads(row[1]),
                "result": json.loads(row[2]) if row[2] else None}

    def queued(self, online) -> list[str]:
        return [row[0] for row in self.db.execute("SELECT ticket FROM entries WHERE state='queued' ORDER BY rowid")
                if row[0] in online]

    def current(self) -> dict:
        row = self.db.execute("SELECT ticket, state FROM entries WHERE state IN ('qualifying','playing')").fetchone()
        return {"ticket": row[0], "status": row[1]} if row else {}

    def take(self, online, *, rated: str | None = None) -> dict:
        with self.db as db:
            db.execute("BEGIN IMMEDIATE")
            if self.current():
                return {}
            if rated is None:
                waiting = self.queued(online)
                if not waiting:
                    return {}
                identity, state = waiting[0], "qualifying"
            else:
                if self.read(rated)["status"] != "qualified":
                    raise Refused("A rated start requires an unused qualified entry.")
                if rated not in online:
                    return {}
                identity, state = rated, "playing"
            db.execute("UPDATE entries SET state=? WHERE ticket=?", (state, identity))
            return self.read(identity)

    def finish(self, identity: str, previous: str, state: str, result: dict | None) -> dict:
        if state not in NEXT.get(previous, ()):
            raise Refused("Invalid entry transition.")
        with self.db as db:
            changed = db.execute("UPDATE entries SET state=?,result=? WHERE ticket=? AND state=?",
                                 (state, json.dumps(result) if result else None, key(identity), previous))
            row = self.read(identity)
            if not changed.rowcount and (row["status"], row["result"]) != (state, result):
                raise Refused("Entry already changed.")
            return row
