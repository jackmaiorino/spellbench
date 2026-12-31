"""Local portable-player history and player-perspective evaluation exports."""

from __future__ import annotations

import contextlib
import json
import os
import re
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .. import candidates as protocol
from .._schema import SEATS, ZONES
from ..arena.ledger import ENGINE_FAULTS, FORFEIT_CAUSES
from . import text
from .manabrew.decks import ALL_DECKS
from .manabrew.view import CARDS
from .match_clock import BANK_MINUTES, BRANCH_MINUTES, match_minutes

SCHEMA = "spellbench-human-evaluation/v1"
# 2: a board lists its stack bottom first and counts both seats' turns, like the protocol. Games saved without a number
# list the top first and give both turns of a round one number.
BOARD_FORMAT = 2
MODES = ("evaluation", "practice")
MODELS = tuple(f"Basilisk {number}" for number in range(1, 5))
CLASSES = ("natural", "forfeit", "truncated", "halted")
ENDED = ("conceded", "connection_lost", "relay_lost", "host_fault")
INTERRUPTIONS = ("start_failed", "interrupted", "host_fault", "launcher_closed", "session_failed")
ANSWER_SOURCES = ("human", "plan", "single", "auto_pass", "auto_order")
PHASES = tuple(text.PHASES)
ID = re.compile(r"[0-9a-f]{32}")
DIGEST = re.compile(r"[0-9a-f]{64}")
REVISION = re.compile(r"[0-9a-f]{7,64}")
VERSION = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._+-]{0,47}")
CAPTURE_LIMIT = 32 * 1024 * 1024  # Uncompressed JSONL bytes per game.
MAX_FRAME_SIZE = 4 * 1024 * 1024
MAX_ELAPSED_MS = 24 * 60 * 60 * 1000

_PUBLIC_FIELDS = (
    "id", "mode", "model", "model_sha256", "play_policy", "search_mode", "human_deck", "opponent_deck",
    "human_seat", "starting_seat", "settings", "status", "classification", "reason", "winner", "result", "analysis",
)
_SETTINGS_CHOICES = {
    "board_id": ("pauper-ladder-v3", "pauper-london-human-v1"),
    "priority": ("benchmark", "full"),
    "opponent_deck_rule": ("mirror", "random", *ALL_DECKS),
    "mulligan": ("none", "london"),
    "hand_knowledge": ("hand_knowledge_by_name_v2",),
    "payment_policy": ("preserve_duals_v1",),
}
_SETTINGS_PATTERNS = {"engine_revision": REVISION, "bundle_version": VERSION, "bundle_sha256": DIGEST,
                      "bridge_sha256": DIGEST}
_SETTINGS_BOOLEAN = ("auto_graveyard_order", "client_autopass", "engine_autopay", "advisor", "planned_line",
                     "bot_windows", "bot_native", "real_action_stops", "best_of_three")
_SETTINGS_KEYS = {*_SETTINGS_CHOICES, *_SETTINGS_PATTERNS, *_SETTINGS_BOOLEAN, "bank_minutes", "display_pace"}


def _choice(value: Any, options: Any) -> Any:
    return value if isinstance(value, str) and value in options else None


def _matches(value: Any, pattern: re.Pattern[str]) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def match_bank_ms(settings: Mapping[str, Any]) -> int:
    """Read the original clock, including games saved by the 25-minute player."""
    minutes = settings.get("bank_minutes")
    if type(minutes) is not int or minutes not in (BRANCH_MINUTES, BANK_MINUTES):
        raise ValueError("Invalid match bank")
    return minutes * 60_000


def validate_match(match: Mapping[str, Any], settings: Mapping[str, Any]) -> dict[str, Any]:
    """A frozen game receipt. Never include the relay ID, local path or live timer state."""
    bank = match_bank_ms(settings)
    fields = ("match_id", "game", "human_wins", "bot_wins", "human_ms", "bot_ms",
              "active", "over", "winner", "reason")
    if (not isinstance(match, Mapping) or set(match) != set(fields)
            or not _matches(match["match_id"], ID) or match["active"] is not None
            or type(match["over"]) is not bool or match["over"] != (match["reason"] is not None)
            or any(type(match[key]) is not int or not 0 <= match[key] <= limit
                   for key, limit in (("game", 3), ("human_wins", 2), ("bot_wins", 2),
                                      ("human_ms", bank), ("bot_ms", bank)))):
        raise ValueError("Invalid match receipt")
    game, human, bot = match["game"], match["human_wins"], match["bot_wins"]
    reason, winner = match["reason"], match["winner"]
    if game < 1 or human + bot > game:
        raise ValueError("Invalid match score")
    if reason == "timeout":
        valid = (human + bot < game and max(human, bot) < 2
                 and ((winner == "bot" and match["human_ms"] == 0 < match["bot_ms"])
                      or (winner == "human" and match["bot_ms"] == 0 < match["human_ms"])))
    elif reason == "interrupted":
        valid = winner is None and human + bot < game and max(human, bot) < 2
    elif max(human, bot) == 2 or game == 3:
        valid = (reason == ("wins" if max(human, bot) == 2 else "games")
                 and winner == ("draw" if human == bot else "human" if human > bot else "bot"))
    else:
        valid = reason is None and winner is None
    if not valid or (reason != "timeout" and min(match["human_ms"], match["bot_ms"]) == 0):
        raise ValueError("Invalid match ending")
    return {key: match[key] for key in fields}


def _public(row: dict[str, Any]) -> dict[str, Any]:
    public = {key: row[key] for key in _PUBLIC_FIELDS}
    if "board_format" in row:
        public["board_format"] = row["board_format"]
    if "match" in row:
        public["match"] = validate_match(row["match"], row["settings"])
    return public


def _settings(raw: Mapping[str, Any], mode: str) -> dict[str, Any]:
    for key, value in raw.items():
        if key not in _SETTINGS_KEYS:
            raise ValueError("Unknown history setting")
        if key in _SETTINGS_CHOICES and _choice(value, _SETTINGS_CHOICES[key]) is None:
            raise ValueError(f"Invalid {key} history setting")
        if key in _SETTINGS_PATTERNS and not _matches(value, _SETTINGS_PATTERNS[key]):
            raise ValueError(f"Invalid {key} history setting")
        if key in _SETTINGS_BOOLEAN and type(value) is not bool:
            raise ValueError(f"Invalid {key} history setting")
        if key == "bank_minutes" and (type(value) is not int or not 1 <= value <= 1440):
            raise ValueError("Invalid bank_minutes history setting")
        if key == "display_pace" and (type(value) not in (int, float) or value not in (0, 0.5, 1, 1.5)):
            raise ValueError("Invalid display_pace history setting")
    if mode == "evaluation" and (raw.get("advisor") or raw.get("planned_line")):
        raise ValueError("Evaluation history requires play without the advisor or planned line")
    return {"advisor": False, "planned_line": False, **raw}


def _reason(classification: str, reason: str) -> str:
    if classification == "natural":
        return reason if reason in ("game_over", "mandatory_loop") else "engine_terminal"
    if classification == "forfeit":
        return reason if reason in (*ENDED, *(f"forfeit:{cause}" for cause in FORFEIT_CAUSES)) else "forfeit"
    if classification == "truncated":
        return reason if reason in ("max_steps", "max_decisions") else "truncated"
    if reason in ENDED or reason in (f"host_engine_fault:{fault}" for fault in ENGINE_FAULTS):
        return reason
    if re.fullmatch(r"host_validator:V(?:[1-9]|10)", reason):
        return reason
    return "halted"


def _json_line(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


@contextlib.contextmanager
def _atomic_output(destination: Path, *, replace: bool = True):
    """Publish a complete replacement, including on Windows where open files cannot be moved."""
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        yield temporary
        if replace:
            # The launcher and the game process can read and publish a result at
            # the same time. Windows denies replacement while a reader is open.
            for delay in (0.01, 0.03, 0.1, 0.3, None):
                try:
                    temporary.replace(destination)
                    break
                except PermissionError:
                    if delay is None:
                        raise
                    time.sleep(delay)
        elif os.name == "nt":
            temporary.rename(destination)  # Windows fails if the destination exists.
        else:
            os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _write_json(path: Path, value: Any, *, replace: bool = True) -> None:
    with _atomic_output(path, replace=replace) as temporary:
        temporary.write_bytes(_json_line(value))


class History:
    """One portable installation's private history. A single controller owns recovery."""

    def __init__(self, data: Path):
        self.root = data / "History"
        self.games = self.root / "games"
        self._active: dict[str, dict[str, Any]] = {}
        self._projections: dict[str, _Projection] = {}
        self._counts: dict[str, Counter] = {}
        self._sizes: dict[str, int] = {}
        self._uncaptured: set[str] = set()
        self._last_answer: dict[str, tuple[int, int]] = {}

    def _player_id(self) -> str:
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / ".player-id"
        if not path.exists():
            with contextlib.suppress(FileExistsError):
                _write_json(path, uuid4().hex, replace=False)
        value = json.loads(path.read_bytes())
        if not _matches(value, ID):
            raise ValueError("Invalid local evaluation player ID")
        return value

    def _path(self, attempt: str, extension: str = "json") -> Path:
        if not _matches(attempt, ID):
            raise ValueError("Invalid history attempt ID")
        return self.games / f"{attempt}.{extension}"

    def start(self, *, mode: str, model: str, model_sha256: str, play_policy: str, search_mode: str,
              human_deck: str, opponent_deck: str, human_seat: str,
              starting_seat: str = "p0", local_game_id: str | None = None,
              settings: Mapping[str, Any] | None = None) -> str:
        for value, options in (
            (mode, MODES), (model, MODELS), (play_policy, ("sampled", "argmax")),
            (search_mode, ("none", "fast", "deep", "branching")), (human_deck, ALL_DECKS), (opponent_deck, ALL_DECKS),
            (human_seat, SEATS), (starting_seat, SEATS),
        ):
            if _choice(value, options) is None:
                raise ValueError("Invalid game history metadata")
        if (not _matches(model_sha256, DIGEST) or (search_mode != "none" and play_policy != "sampled")
                or search_mode in ("deep", "branching") and model != "Basilisk 4"):
            raise ValueError("Invalid game history model metadata")
        settings = _settings(settings or {}, mode)
        if search_mode == "branching" and not settings.get("best_of_three"):
            raise ValueError("Branching requires a timed match")
        if settings.get("best_of_three") and (
                model != "Basilisk 4" or search_mode not in ("fast", "deep", "branching")
                or settings.get("bank_minutes") != match_minutes(search_mode)):
            raise ValueError("Invalid best-of-three history settings")
        self._player_id()
        self.games.mkdir(exist_ok=True)
        attempt = uuid4().hex
        row = {
            "id": attempt, "mode": mode, "model": model, "model_sha256": model_sha256,
            "play_policy": play_policy, "search_mode": search_mode, "human_deck": human_deck,
            "opponent_deck": opponent_deck, "human_seat": human_seat, "starting_seat": starting_seat,
            "settings": settings, "started_at": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
            "status": "in_progress", "classification": None, "reason": None, "winner": None, "result": None,
            "analysis": None, "board_format": BOARD_FORMAT,
        }
        if local_game_id:
            # Private link between the local relay and the launcher receipt.
            # Exports use only the independent attempt ID in _PUBLIC_FIELDS.
            row["local_game_id"] = local_game_id
        _write_json(self._path(attempt), row)
        self._active[attempt] = row
        return attempt

    def evaluation_seat(self, attempt: str) -> str:
        row = self._active.get(attempt)
        if row is None or row["mode"] != "evaluation":
            raise ValueError("Only an active evaluation game can record decision snapshots")
        return row["human_seat"]

    def record(self, attempt: str, decision: Mapping[str, Any], *, candidate_id: int, how: str,
               elapsed_ms: int, presented: bool = False) -> None:
        """Append one answered decision. An unavailable capture never changes the play."""
        if attempt in self._uncaptured:
            return
        seat = self.evaluation_seat(attempt)
        projector = self._projections.get(attempt)
        if projector is None:
            self._projections[attempt] = projector = _Projection(seat)
        try:
            step = _number(decision.get("seat_step"))
            if step is None or step < 0:
                raise ValueError("Evaluation decision step is missing")
            previous = self._last_answer.get(attempt)
            if previous == (step, candidate_id):
                return
            if previous is not None and step <= previous[0]:
                raise ValueError("Evaluation decisions are out of order")
            frame = projector.frame(decision, candidate_id, how, elapsed_ms, presented)
            if presented and how == "human" and self._active[attempt]["settings"].get("client_autopass"):
                selected = next(action["semantic"]["kind"] for action in frame["candidates"]
                                if action["candidate_id"] == candidate_id)
                kinds = {action["semantic"]["kind"] for action in frame["candidates"]}
                # The stock client sends the same pass for a click and the mana-window countdown.
                if (selected == "pass" and kinds == {"pass", "activate_mana_ability"}
                        and not text.manual_mana_ids(decision)):
                    frame["client_autopass_possible"] = True
            encoded = _json_line(frame)
            size = self._sizes.get(attempt, 0) + len(encoded)
            if size > CAPTURE_LIMIT or len(encoded) > MAX_FRAME_SIZE:
                self._uncaptured.add(attempt)
                return
            with self._path(attempt, "jsonl").open("ab") as stream:
                stream.write(encoded)
        except (OSError, ValueError, KeyError, TypeError):
            self._uncaptured.add(attempt)
            return
        self._sizes[attempt] = size
        self._last_answer[attempt] = (step, candidate_id)
        self._counts.setdefault(attempt, Counter())[how] += 1

    def finish(self, attempt: str, *, classification: str, reason: str, winner: str | None,
               match: Mapping[str, Any] | None = None) -> None:
        if classification not in CLASSES or (winner is not None and winner not in SEATS):
            raise ValueError("Invalid game history result")
        if not isinstance(reason, str) or (classification != "natural" and classification != "forfeit" and winner):
            raise ValueError("Invalid game history ending")
        if classification == "forfeit" and winner is None:
            raise ValueError("A recorded forfeit requires an adjudicated winner")
        if classification == "natural" and reason == "mandatory_loop" and winner is not None:
            raise ValueError("A mandatory loop results in a draw")
        row = self._active.get(attempt)
        if row is None:
            raise ValueError("Cannot finish an inactive history attempt")
        if (match is not None) != row["settings"].get("best_of_three", False):
            raise ValueError("Only a best-of-three game requires a match receipt")
        if match is not None:
            match = validate_match(match, row["settings"])
            if (match["reason"] == "timeout") != (reason == "forfeit:timeout"):
                raise ValueError("Game and match timeout disagree")
            if (match["reason"] == "interrupted") != (classification in ("halted", "truncated")):
                raise ValueError("Game and match interruption disagree")
            side = None if winner is None else "human" if winner == row["human_seat"] else "bot"
            if match["reason"] == "timeout":
                if classification != "forfeit" or match["winner"] != side:
                    raise ValueError("Invalid match timeout result")
            elif ((match["reason"] == "wins" and match["winner"] != side)
                  or (side and not match[side + "_wins"])
                  or (not side and match["human_wins"] + match["bot_wins"] == match["game"])):
                raise ValueError("Game and match score disagree")
            row = {**row, "match": match}
        result = None
        if classification == "natural":
            result = "draw" if winner is None else "win" if winner == row["human_seat"] else "loss"
        self._close(row, classification, _reason(classification, reason), winner, result)

    def interrupt(self, attempt: str, reason: str = "interrupted") -> None:
        if reason not in INTERRUPTIONS:
            raise ValueError("Unknown history interruption")
        row = self._active.get(attempt)
        if row is None:
            raise ValueError("Cannot interrupt an inactive history attempt")
        self._close(row, "interrupted", reason, None, None)

    def _close(self, row: dict[str, Any], classification: str, reason: str, winner: str | None,
               result: str | None) -> None:
        attempt = row["id"]
        counts = self._counts.get(attempt, {})
        analysis = None
        if row["mode"] == "evaluation":
            status = "unavailable"
            if counts:
                status = "partial" if result is None or attempt in self._uncaptured else "complete"
            analysis = {"snapshot_status": status, "answered_decisions": {key: counts.get(key, 0)
                                                                          for key in ANSWER_SOURCES}}
        closed = {**row, "status": "completed" if result is not None else "closed", "classification": classification,
                  "reason": reason, "winner": winner, "result": result, "analysis": analysis}
        _write_json(self._path(attempt), closed)
        self._active.pop(attempt, None)
        self._projections.pop(attempt, None)
        self._counts.pop(attempt, None)
        self._sizes.pop(attempt, None)
        self._uncaptured.discard(attempt)
        self._last_answer.pop(attempt, None)

    def _rows(self):
        for path in self.games.glob("*.json"):
            if _matches(path.stem, ID):
                row = json.loads(path.read_bytes())
                if row.get("id") != path.stem:
                    raise ValueError("History attempt ID does not match the stored record")
                yield row

    def has_pending(self) -> bool:
        """Check disk because the game process owns the live attempt."""
        return any(row["status"] == "in_progress" for row in self._rows())

    def recover_interrupted(self) -> int:
        """Close leftovers from a stopped controller. Call only when the installation is idle."""
        recovered = 0
        for row in self._rows():
            if row["status"] == "in_progress" and row["id"] not in self._active:
                self._close(row, "interrupted", "interrupted", None, None)
                recovered += 1
        return recovered

    def summary(self) -> dict[str, dict[str, int]]:
        return self._summary(self._rows())

    @staticmethod
    def _summary(rows) -> dict[str, dict[str, int]]:
        summary = {mode: dict.fromkeys(("completed", "wins", "losses", "draws", "attempts", "in_progress"), 0)
                   for mode in MODES}
        for row in rows:
            totals = summary[row["mode"]]
            totals["attempts"] += 1
            if row["status"] == "completed":
                totals["completed"] += 1
                totals[{"win": "wins", "loss": "losses", "draw": "draws"}[row["result"]]] += 1
            elif row["status"] == "in_progress":
                totals["in_progress"] += 1
        return summary

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        return self._recent(self._rows(), limit)

    @staticmethod
    def _recent(rows, limit: int) -> list[dict[str, Any]]:
        rows = sorted(rows, key=lambda row: row["started_at"], reverse=True)
        return [{**_public(row), "started_at": row["started_at"]} for row in rows[:max(0, limit)]]

    def overview(self, finished_id: str | None = None) -> dict[str, Any]:
        """The totals, export scope and recent games must describe the same snapshot."""
        rows = list(self._rows())
        conceded = sum(row["mode"] == "evaluation" and row["reason"] == "conceded" for row in rows)
        receipt = next((row for row in rows if finished_id and row.get("local_game_id") == finished_id
                        and row["status"] != "in_progress"), None)
        return {"summary": self._summary(rows), "recent": self._recent(rows, 100), "eval_concessions": conceded,
                "receipt": {**_public(receipt), "local_game_id": finished_id} if receipt else None}

    def export(self, destination: Path) -> Path:
        """Share decisions for completed and conceded Eval games, plus other closed attempts' metadata."""
        if destination.suffix.lower() != ".zip" or destination.resolve().is_relative_to(self.root.resolve()):
            raise ValueError("Choose a ZIP path outside the private history folder")
        completed, attempts = [], []
        for row in self._rows():
            if row["mode"] != "evaluation" or row["status"] == "in_progress":
                continue
            public = _public(row)
            (completed if row["status"] == "completed" else attempts).append(public)
        completed.sort(key=lambda row: row["id"])
        attempts.sort(key=lambda row: row["id"])
        conceded = [r for r in attempts if r["classification"] == "forfeit" and r["reason"] == "conceded"]
        metadata = {"schema": SCHEMA, "player_id": self._player_id(),
                    "completed_games": [row["id"] for row in completed], "closed_attempts": len(attempts),
                    "conceded_games": [row["id"] for row in conceded]}
        with _atomic_output(destination) as temporary, ZipFile(temporary, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr(_zip_entry("manifest.json"), _json_line(metadata))
            with archive.open(_zip_entry("attempts.jsonl"), "w") as output:
                for row in attempts:
                    output.write(_json_line({"kind": "attempt", **row}))
            for row in completed:
                self._export_game(archive, "games", row)
            for row in conceded:
                self._export_game(archive, "concessions", row)
        return destination

    def _export_game(self, archive: ZipFile, folder: str, row: dict[str, Any]) -> None:
        attempt = row["id"]
        with archive.open(_zip_entry(f"{folder}/{attempt}.jsonl"), "w") as output:
            output.write(_json_line({"kind": "game", **row}))
            path = self._path(attempt, "jsonl")
            if path.is_file():
                with path.open("rb") as source:
                    for line in source:
                        if line.endswith(b"\n"):
                            output.write(line)


def _zip_entry(name: str) -> ZipInfo:
    # ZipInfo defaults to 1980-01-01, so the archive carries no local times.
    entry = ZipInfo(name)
    entry.compress_type = ZIP_DEFLATED
    return entry


_TYPES = ("artifact", "battle", "creature", "enchantment", "instant", "kindred", "land", "planeswalker", "sorcery")
_NAMED_TYPES = ("Plains", "Island", "Swamp", "Mountain", "Forest", *(name.title() for name in _TYPES))
_KEYWORDS = (
    "deathtouch", "defender", "double_strike", "first_strike", "flash", "flying", "haste", "hexproof",
    "indestructible", "lifelink", "menace", "protection", "reach", "shroud", "trample", "vigilance", "ward",
    "protection_from_monocolored",
)
_COUNTERS = ("p1p1", "m1m1", "m0m1", "+1/+1", "-1/-1", "plus_one_plus_one", "minus_one_minus_one", "charge", "lore", "poison",
             "loyalty", "stun", "time", "shield", "verse", "quest")
_PUBLIC_NAMES = set(CARDS) | {
    piece for name in CARDS for piece in name.split(" // ")
} | set(_NAMED_TYPES)


def _number(value: Any) -> int | None:
    return value if type(value) is int and -(2**31) <= value < 2**32 else None


def _boolean(value: Any) -> bool | None:
    return value if type(value) is bool else None


class _Projection:
    """Convert a trusted human-seat view into an allowlisted, portable decision frame."""

    def __init__(self, seat: str):
        self.seat = seat
        self.ids: dict[str, str] = {}
        self.known_ids: set[str] = set()

    def object_id(self, raw: Any) -> str | None:
        if not isinstance(raw, str) or not raw:
            return None
        if raw not in self.ids:
            self.ids[raw] = f"o{len(self.ids) + 1}"
        return self.ids[raw]

    def ref(self, raw: Mapping[str, Any] | None, zone: str | None = None) -> dict | None:
        if not isinstance(raw, Mapping):
            return None
        object_id = raw.get("object_id")
        owner = _choice(raw.get("owner_seat"), SEATS)
        zone = zone or _choice(raw.get("zone"), ZONES)
        if zone in ("hand", "library") and owner != self.seat and object_id not in self.known_ids:
            return None
        return {
            "object_id": self.object_id(object_id),
            "card_name": None if raw.get("face_down") else _choice(raw.get("card_name"), _PUBLIC_NAMES),
            "owner_seat": owner, "controller_seat": _choice(raw.get("controller_seat"), SEATS), "zone": zone,
        }

    def target(self, raw: Mapping[str, Any] | None) -> dict | None:
        if not isinstance(raw, Mapping):
            return None
        player = _choice(raw.get("player"), SEATS)
        if player is not None:
            return {"player": player}
        obj = self.ref(raw.get("object"))
        return {"object": obj} if obj is not None else None

    def order_item(self, raw: Mapping[str, Any]) -> dict:
        if "object" in raw:
            return {"object": self.ref(raw["object"])}
        trigger = raw.get("trigger") or {}
        source = self.ref(trigger.get("source"))
        source_name = _choice(trigger.get("source_name"), _PUBLIC_NAMES)
        if trigger.get("source") is not None and (source is None or source["card_name"] is None):
            source_name = None
        return {"trigger": {"source": source, "source_name": source_name,
                            "ability_index": _number(trigger.get("ability_index")),
                            "instance": _number(trigger.get("instance")),
                            "event_objects": [ref for item in trigger.get("event_objects") or []
                                              if (ref := self.ref(item)) is not None]}}

    def field(self, value: Any, specification: Any) -> Any:
        if value is None:
            return None
        if isinstance(specification, tuple):
            return _choice(value, specification[1])
        if specification in ("R", "R?"):
            return self.ref(value)
        if specification in ("T", "T?"):
            return self.target(value)
        if specification in ("u32", "i32"):
            return _number(value)
        if specification == "bool":
            return _boolean(value)
        if specification == "seat":
            return _choice(value, SEATS)
        if specification == "item":
            return self.order_item(value)
        if specification == "piles":
            return [[ref for item in pile if (ref := self.ref(item)) is not None] for pile in value]
        if specification == "snake":
            return _choice(value, text.COST_OPTIONS)
        return None

    def semantic(self, raw: Mapping[str, Any]) -> dict:
        kind = _choice(raw.get("kind"), protocol.V2_KINDS)
        if kind is None:
            raise ValueError("Unknown evaluation candidate kind")
        # The protocol table defines which fields belong to each action. Its prose fields are omitted.
        fields = {name: self.field(raw.get(name), specification)
                  for name, specification in protocol._FIELDS[kind].items() if specification not in ("str", "str?")}
        if kind == "choose_name":
            fields["value"] = _choice(raw.get("value"), _PUBLIC_NAMES)
        return {"kind": kind, **fields}

    def card(self, raw: Mapping[str, Any], zone: str) -> dict:
        card = self.ref(raw, zone) or {}
        characteristics = raw.get("characteristics") or {}
        card.update({"power": _number(characteristics.get("power")), "toughness": _number(characteristics.get("toughness")),
                     "mana_value": _number(characteristics.get("mana_value")),
                     "types": [name for name in _TYPES if name in (characteristics.get("types") or ())],
                     "keywords": [name for name in _KEYWORDS if name in (characteristics.get("keywords") or ())],
                     "token": bool(raw.get("token")), "face_down": bool(raw.get("face_down"))})
        permanent = raw.get("permanent") or {}
        if permanent:
            counters = permanent.get("counters") or {}
            card["permanent"] = {
                **{key: bool(permanent.get(key)) for key in ("attacking", "tapped", "summoning_sick", "phased_out")},
                "damage": _number(permanent.get("damage")),
                "counters": {key: value for key in _COUNTERS if (value := _number(counters.get(key))) is not None},
                "attack_target": self.target(permanent.get("attack_target")),
                "attached_to": self.target(permanent.get("attached_to")),
                "blocked_attackers": [ref for item in permanent.get("blocked_attackers") or []
                                      if (ref := self.ref(item)) is not None],
            }
        return card

    def board(self, observation: Mapping[str, Any]) -> dict:
        known = []
        self.known_ids = {entry["object_id"] for entry in observation.get("known") or []
                          if isinstance(entry.get("object_id"), str)}
        for entry in observation.get("known") or []:
            name = _choice(entry.get("card_name"), _PUBLIC_NAMES)
            if name is not None:
                known.append({"card_name": name, "object_id": self.object_id(entry.get("object_id")),
                              "zone": _choice(entry.get("zone"), ZONES),
                              "owner_seat": _choice(entry.get("owner_seat"), SEATS),
                              "position_from_top": _number(entry.get("position_from_top")),
                              "position_from_bottom": _number(entry.get("position_from_bottom"))})
        players = []
        for player in observation.get("players") or []:
            seat = _choice(player.get("seat"), SEATS)
            if seat is None:
                continue
            mana = player.get("mana_pool") or {}
            summary = {key: _number(player.get(key)) for key in ("life", "poison", "hand_count", "library_count",
                                                                "lands_played_this_turn", "mulligans_taken")}
            summary.update({zone: [self.card(raw, zone) for raw in player.get(zone) or []]
                            for zone in ("battlefield", "graveyard", "exile", "command")})
            if seat == self.seat:
                summary["hand"] = [self.card(raw, "hand") for raw in player.get("hand") or []]
            players.append({"seat": seat, "mana_pool": {color: _number(mana.get(color)) or 0
                                                        for color in protocol.MANA_SYMBOLS},
                            "designations": [name for name in ("initiative", "monarch", "city_blessing")
                                             if name in (player.get("designations") or ())], **summary})
        stack = []
        for item in observation.get("stack") or []:
            stack.append({**(self.ref(item, "stack") or {}), "source": self.ref(item.get("source")),
                          "kind": _choice(item.get("stack_kind"), ("spell", *text.ABILITY_KINDS)),
                          "targets": [self.target(target) for target in item.get("targets") or []],
                          "modes": [value for mode in item.get("modes") or [] if (value := _number(mode)) is not None],
                          "x_value": _number(item.get("x_value"))})
        return {"viewer": self.seat, "turn": _number(observation.get("turn")),
                "phase_step": _choice(observation.get("phase_step"), PHASES),
                "active_seat": _choice(observation.get("active_seat"), SEATS),
                "priority_seat": _choice(observation.get("priority_seat"), SEATS),
                "players": players, "stack": stack, "known": known}

    def event_card(self, raw: Mapping[str, Any] | None) -> dict | None:
        if not isinstance(raw, Mapping):
            return None
        return {"card_name": _choice(raw.get("card_name"), _PUBLIC_NAMES),
                "object_id": self.object_id(raw.get("object_id")),
                "owner_seat": _choice(raw.get("owner_seat"), SEATS)}

    def observed_events(self, extension: Mapping[str, Any]) -> list[dict]:
        """The engine's per-viewer delta since this seat's preceding decision."""
        if extension.get("schema") != "x_public_history_v1":
            return []
        events = []
        for raw in extension.get("events") or []:
            kind = raw.get("kind")
            owner = _choice(raw.get("owner_seat"), SEATS)
            if kind == "turn_began":
                event = {"turn": _number(raw.get("turn")), "active_seat": _choice(raw.get("active_seat"), SEATS)}
            elif kind == "draw":
                seat = _choice(raw.get("seat"), SEATS)
                event = {"seat": seat, "card": self.event_card(raw.get("card")) if seat == self.seat else None}
            elif kind == "zone_move":
                ends = {end: {"zone": _choice((raw.get(end) or {}).get("zone"), ZONES)}
                        for end in ("from", "to")}
                visible = owner == self.seat or any(part["zone"] in ("battlefield", "graveyard", "stack",
                                                                     "exile", "command") for part in ends.values())
                if visible:
                    for end, part in ends.items():
                        part["position_from_top"] = _number((raw.get(end) or {}).get("position_from_top"))
                event = {"owner_seat": owner, **ends, "card": self.event_card(raw.get("card")) if visible else None}
            elif kind == "token_created":
                event = {"controller_seat": _choice(raw.get("controller_seat"), SEATS),
                         "card": self.event_card(raw.get("card"))}
            elif kind == "library_shuffled":
                event = {"owner_seat": owner}
            elif kind == "library_rearranged":
                event = {"owner_seat": owner, "top_count": _number(raw.get("top_count")),
                         "bottom_count": _number(raw.get("bottom_count"))}
            elif kind == "card_revealed" and raw.get("zone") == "hand":
                event = {"owner_seat": owner, "zone": "hand", "card": self.event_card(raw.get("card"))}
            elif kind == "looked_at" and owner == self.seat:
                event = {"owner_seat": owner, "cards": [
                    {"card": self.event_card(entry.get("card")), "position_from_top": _number(entry.get("position_from_top")),
                     "position_from_bottom": _number(entry.get("position_from_bottom"))} for entry in raw.get("cards") or []
                ]}
            else:
                continue
            events.append({"kind": kind, **event})
        return events

    def frame(self, decision: Mapping[str, Any], candidate_id: int, how: str, elapsed_ms: int, presented: bool) -> dict:
        raw_board = decision.get("observation") or {}
        if decision.get("acting_seat") != self.seat or raw_board.get("viewer") != self.seat:
            raise ValueError("Evaluation capture requires the human perspective")
        if how not in ANSWER_SOURCES or type(candidate_id) is not int:
            raise ValueError("Invalid evaluation decision answer")
        board = self.board(raw_board)
        group = decision.get("group") or {}
        context = decision.get("context") or {}
        actions = [{"candidate_id": _number(action.get("candidate_id")), "semantic": self.semantic(action["semantic"])}
                   for action in decision.get("candidates") or []]
        if not any(action["candidate_id"] == candidate_id for action in actions):
            raise ValueError("Evaluation answer is not in its decision menu")
        labels = text.effect_options({"candidates": actions, "observation": board}, self.seat)
        lands = frozenset(card["object_id"] for player in board["players"] for card in player["battlefield"]
                          if "land" in card.get("types", []))
        for action in actions:
            action["label"] = labels[1].get(action["candidate_id"]) if labels else None
            if not action["label"]:
                action["label"] = text.candidate(action["semantic"], self.seat, lands)
        public_history = (decision.get("extensions") or {}).get("x_public_history_v1") or {}
        return {"kind": "decision", "seat_step": _number(decision.get("seat_step")),
                "group": {key: _number(group.get(key)) for key in ("group_id", "substep_index", "substep_count")},
                "source": self.ref(context.get("source")), "board": board, "events": self.observed_events(public_history),
                "candidates": actions,
                "candidate_id": candidate_id, "how": how, "presented": presented,
                "elapsed_ms": min(max(elapsed_ms, 0), MAX_ELAPSED_MS)}
