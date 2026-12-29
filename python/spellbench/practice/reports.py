"""Private receipts and opt-in publication. Practice never writes a tournament ledger."""

from __future__ import annotations

import hmac
import json
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from ..wire import canonical_json_dumps


class Reports:
    """Authenticate a full session without retaining a private report in the database."""

    def __init__(self, database: Path, key: bytes) -> None:
        if len(key) < 32:
            raise ValueError("practice needs a private signing key of at least 32 bytes")
        self._database = database
        self._key = key
        with closing(sqlite3.connect(database)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS posts (id TEXT PRIMARY KEY, report BLOB NOT NULL)")

    def _proof(self, body: bytes) -> str:
        return hmac.digest(self._key, b"spellbench-practice/v1\0" + body, "sha256").hex()

    def issue(self, name: str, version: str, games: list[dict]) -> dict:
        """Only the scheduler calls this, after the last scheduled game."""
        report = {
            "id": secrets.token_hex(16),
            "name": name,
            "version": version,
            "finished": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "board": "pauper-ladder-v3",
            "games": games,
        }
        return {"report": report, "proof": self._proof(canonical_json_dumps(report))}

    def publish(self, receipt: dict) -> str:
        report, proof = receipt.get("report"), receipt.get("proof")
        if (set(receipt) != {"proof", "report"} or not isinstance(report, dict)
                or not isinstance(proof, str) or not proof.isascii()):
            raise ValueError("Expected a private practice receipt.")
        body = canonical_json_dumps(report)
        if not hmac.compare_digest(self._proof(body), proof):
            raise ValueError("This receipt was changed or came from a different practice server.")
        # A retry after a lost response returns the same URL without creating a second post.
        with closing(sqlite3.connect(self._database)) as db, db:
            db.execute("INSERT INTO posts VALUES (?, ?) ON CONFLICT(id) DO NOTHING", (report["id"], body))
        return "/community/" + report["id"]

    def find(self, public_id: str) -> dict | None:
        with closing(sqlite3.connect(self._database)) as db:
            row = db.execute("SELECT report FROM posts WHERE id = ?", (public_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def recent(self, limit: int = 50) -> list[dict]:
        with closing(sqlite3.connect(self._database)) as db:
            return [json.loads(body) for (body,) in db.execute(
                "SELECT report FROM posts ORDER BY rowid DESC LIMIT ?", (limit,)
            )]
