"""Public entry records and the transport shared by authors and operators."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .. import wire
from ..errors import ProtocolError

BOARD = "fdn-panel-v1"
WORKERS = 4
CONTROL = 8192
TERMINAL = {"declined", "held", "unrated", "published"}
HEX = re.compile("[0-9a-f]{64}")
RESERVED = {"uniform", "heuristic", "draftzero-fdn-gnn-100-fair", "xmage-mad7-fair-s5"}
ALREADY_ONLINE = "Already connected. Close the previous client first."
DIFFERENT_ENTRY = "This key already names a different entry."
NAME_TAKEN = "That name already has an entry. Reconnect with the same key."
DAILY_LIMIT = "Daily entry limit reached. Try again after 00:00 UTC."
FULL = "The entry queue is full."
UNKNOWN = "Unknown entry."
PUBLIC_ERRORS = (ALREADY_ONLINE, DIFFERENT_ENTRY, NAME_TAKEN, DAILY_LIMIT, FULL, UNKNOWN)


class Refused(ValueError):
    """Only fixed public messages. Never reflect an input or a program diagnostic."""


def key(value: object) -> str:
    if not isinstance(value, str) or not HEX.fullmatch(value):
        raise Refused("Invalid entry key or ticket.")
    return value


def ticket(secret: str) -> str:
    return hashlib.sha256(bytes.fromhex(key(secret))).hexdigest()


def relay_command(identity: str) -> list[str]:
    from ..arena.manifest import REMOTE_SEAT_COMMAND

    return [*REMOTE_SEAT_COMMAND, "--submission", key(identity), "--service-dir", "${FDN_ENTRIES}"]


def submission(bot: dict) -> str | None:
    command = bot.get("command", [])
    if (bot.get("owner") == "remote-entrant" and len(command) == 8 and HEX.fullmatch(command[5])
            and command == relay_command(command[5])):
        return command[5]
    return None


def control(frame: str | bytes) -> dict:
    if not isinstance(frame, str) or len(frame) > CONTROL:
        raise Refused("Expected a short JSON message.")
    try:
        return wire.strict_json_loads(frame.encode())
    except (ValueError, RecursionError, UnicodeError, ProtocolError):
        raise Refused("Invalid JSON message.") from None


def line(frame: str | bytes) -> bytes:
    if (not isinstance(frame, bytes) or not 0 < len(frame) < wire.MAX_LINE_BYTES
            or b"\n" in frame or b"\r" in frame):
        raise Refused("Expected one protocol line.")
    return frame


@dataclass(frozen=True)
class Entry:
    name: str
    version: str
    author: str
    settings: str

    @classmethod
    def parse(cls, data: object) -> Entry:
        if (not isinstance(data, dict) or data.keys() != {"board", "name", "version", "author", "settings", "publish"}
                or data["board"] != BOARD or data["publish"] is not True):
            raise Refused("Agree to publish every committed attempt on fdn-panel-v1.")
        for field, limit in (("name", 64), ("version", 64), ("author", 64), ("settings", 600)):
            value = data[field]
            if (not isinstance(value, str) or not 1 <= len(value) <= limit or not value.isprintable()
                    or value != value.strip() or unicodedata.normalize("NFC", value) != value
                    or any(ch in value for ch in ("<", ">", "${"))):
                raise Refused("Check the public name, version, author and fixed settings.")
        if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}", data["name"])
                or data["name"].lower() in RESERVED):
            raise Refused("Choose a distinct bot name with letters, numbers, dots, underscores, + or -.")
        return cls(*(data[k] for k in ("name", "version", "author", "settings")))

    def public(self) -> dict:
        return {"board": BOARD, **asdict(self), "publish": True}

    def bot(self, identity: str) -> dict:
        # Only the operator resolves placeholders. No submitted command, path or URL.
        return {"name": self.name, "version": self.version, "type": "subprocess",
                "owner": "remote-entrant", "engine": "xmage",
                "command": relay_command(identity),
                "display": {"label": self.name, "author": self.author, "url": None,
                            "description": "Self-reported. Ran on the author's computer. " + self.settings}}


def server_url(url: str) -> str:
    parts = urlsplit(url)
    if (not parts.hostname or parts.username is not None or parts.password is not None
            or parts.query or parts.fragment or not url.isascii() or any(c.isspace() for c in url)
            or "\\" in url or not url.isprintable()
            or not (parts.scheme == "wss" or parts.scheme == "ws" and parts.hostname in {"127.0.0.1", "::1"})):
        raise Refused("Use a wss:// address, or ws:// on loopback for development.")
    return url


def connect(url: str):
    from websockets.sync.client import connect as dial

    return dial(server_url(url), proxy=None, compression=None, open_timeout=10, close_timeout=2,
                max_size=wire.MAX_LINE_BYTES, max_queue=2)


def host_config(directory: Path, *, relay: bool = False) -> tuple[str, str]:
    """The credential stays outside Git and outside the file list for pinning."""
    if not directory.is_absolute() or not directory.is_dir():
        raise Refused("FDN_ENTRIES must point to an absolute private directory.")
    url = (directory / "server").read_text(encoding="ascii").strip()
    secret = (directory / ("relay.key" if relay else "worker.key")).read_text(encoding="ascii").strip()
    return server_url(url), key(secret)


def request(directory: Path, role: str, **fields) -> dict:
    url, secret = host_config(directory)
    with connect(url) as ws:
        ws.send(json.dumps({"role": role, "key": secret, **fields}))
        reply = control(ws.recv(timeout=30))
    if "error" in reply:
        raise Refused("The entry service refused the host request.")
    return reply
