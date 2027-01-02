"""Enter a local bot in Foundations. Keep this command running to play."""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from websockets.exceptions import WebSocketException

from .. import wire
from ..agent_messages import AgentHelloOk
from ..errors import SpellbenchError
from .common import BOARD, PUBLIC_ERRORS, TERMINAL, WORKERS, Entry, Refused, connect, control, key, line, server_url, ticket

HELLO = b'{"protocol":"spellbench/v2","protocol_minor":0,"request_id":"local","request_type":"hello"}'
MESSAGES = {
    "queued": "Waiting for the Foundations host.",
    "qualifying": "Checking compatibility and playing unrated qualification games.",
    "qualified": "Qualified. Stay connected for the public commitment and run.",
    "playing": "The host has taken this entry for official play.",
    "held": "The host needs to reconcile the attempt. Keep your key and check status later.",
    "declined": "The entry expired or did not pass qualification. No rated games were started.",
    "unrated": "The attempt did not earn a rating.",
    "awaiting_publication": "Games complete. Stay for the result or disconnect and check --status later.",
    "published": "Result published.",
}


def private_key(path: Path, url: str, *, create: bool) -> str:
    if create and not path.exists():
        # Never send a key until it is recoverable after a lost response.
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"server": url, "key": secrets.token_hex(32)}, stream)
            stream.flush()
            os.fsync(stream.fileno())
    saved = control(path.read_text(encoding="utf-8"))
    if saved.get("server") != url:
        raise Refused("That key belongs to another server.")
    return key(saved.get("key"))


def identity(command: list[str]) -> tuple[str, str]:
    with wire.SubprocessPeer(command, timeout_s=300) as bot:
        bot.write_line(HELLO)
        reply = AgentHelloOk.from_json(wire.strict_json_loads(bot.read_line()), request_id="local")
    return reply.bot.name, reply.bot.version


class SeatProcess(wire.SubprocessPeer):
    """Allow a socket close to interrupt a write to a bot that stopped reading."""

    def __init__(self, command):
        super().__init__(command, timeout_s=660)
        self._writing = threading.Lock()
        self._ending = threading.Event()

    def write_line(self, payload: bytes) -> None:
        with self._writing:
            if self._ending.is_set():
                raise Refused("The seat has closed.")
            super().write_line(payload)

    def close(self) -> None:
        self._ending.set()
        # A buffered stdin.close() waits on the writer's lock. Follow
        # SubprocessPeer's timeout path and release a blocked writer first.
        if self._writing.locked() and self._proc.poll() is None:
            wire._kill_process_tree(self._proc)
        super().close()


class Seats:
    """Start only the local command. A new channel always gets a fresh process."""

    def __init__(self, url: str, secret: str, entry: Entry, command: list[str]):
        self.url, self.secret, self.entry, self.command = url, secret, entry, command
        self.lock = threading.Lock()
        self.live: dict[threading.Thread, ExitStack] = {}
        self.stopped = False

    def open(self, nonce: str) -> None:
        thread = threading.Thread(target=self._play, args=(key(nonce),), daemon=True)
        with self.lock:
            if self.stopped or len(self.live) >= WORKERS * 2:
                raise Refused("Too many simultaneous games.")
            self.live[thread] = ExitStack()
        thread.start()

    def _answer(self, ws, bot, data: bytes, hello_id: str | None) -> None:
        try:
            bot.write_line(data)
            answer = line(bot.read_line())
            if hello_id is not None:
                reply = AgentHelloOk.from_json(wire.strict_json_loads(answer), request_id=hello_id)
                if (reply.bot.name, reply.bot.version) != (self.entry.name, self.entry.version):
                    raise Refused("The bot changed its identity.")
            ws.send(answer)
        except (OSError, ValueError, SpellbenchError, WebSocketException):
            ws.close()

    def _play(self, nonce: str) -> None:
        thread = threading.current_thread()
        with self.lock:
            resources = self.live[thread]
        try:
            ws = connect(self.url)
            with self.lock:
                if self.stopped:
                    ws.close()
                    return
                resources.callback(ws.close)
            ws.send(json.dumps({"role": "seat", "open": nonce, "key": self.secret}))
            # Keep receiving while the bot thinks. On a host timeout this
            # thread closes the subprocess before joining its answer thread.
            pending = None
            for msg in ws:
                data = line(msg)
                hello_id = None
                if pending is None:
                    request = wire.strict_json_loads(data)
                    hello_id = request.get("request_id")
                    if (request.get("protocol") != "spellbench/v2" or request.get("request_type") != "hello"
                            or not isinstance(hello_id, str)):
                        raise Refused("The first request must be a v2 greeting.")
                    with self.lock:
                        if self.stopped:
                            return
                        answers = resources.enter_context(ThreadPoolExecutor(max_workers=1))
                        bot = resources.enter_context(SeatProcess(self.command))
                else:
                    # The broker sends a new request only after our reply.
                    pending.result(timeout=2)
                with self.lock:
                    if self.stopped:
                        return
                    pending = answers.submit(self._answer, ws, bot, data, hello_id)
        except (OSError, ValueError, KeyError, SpellbenchError, WebSocketException):
            if not self.stopped:
                print("A seat closed early. The host decides the outcome.", file=sys.stderr)
        finally:
            with self.lock:
                close = self.live.pop(thread).pop_all()
            close.close()

    def close(self) -> None:
        with self.lock:
            self.stopped = True
            closing = [stack.pop_all() for stack in self.live.values()]
        for resources in closing:
            resources.close()


def show(message: dict, secret: str) -> bool:
    if "error" in message:
        # Do not print arbitrary text from a network peer to the terminal.
        if message["error"] in PUBLIC_ERRORS:
            raise Refused(message["error"])
        raise Refused("Entry request refused. Check the details, key, capacity and daily limits.")
    state = message.get("status")
    if message.get("ticket") != ticket(secret) or type(state) is not str or state not in MESSAGES:
        raise Refused("Unexpected entry status.")
    position = message.get("position")
    text = MESSAGES[state]
    if type(position) is int:
        text += f" Queue position {position}."
    result = message.get("result")
    if state == "published" and isinstance(result, dict) and type(result.get("elo_milli")) is int:
        text += f" Elo {result['elo_milli'] / 1000:.1f}."
    print(text, flush=True)
    return state in TERMINAL


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", required=True)
    parser.add_argument("--key-file", required=True, type=Path, help="private file for reconnecting and checking status")
    parser.add_argument("--author", help="public author or team name")
    parser.add_argument("--settings", help="public fixed model and play settings")
    parser.add_argument("--publish-attempt", action="store_true",
                        help="I can enter this bot, will keep it fixed and agree to publish all committed attempts, "
                             "including losses, forfeits and incomplete runs")
    parser.add_argument("--status", action="store_true", help="check a previous entry without starting the bot")
    parser.add_argument("bot", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.bot[1:] if args.bot[:1] == ["--"] else args.bot
    if args.status and command:
        parser.error("--status takes no bot command")
    if not args.status and not (args.publish_attempt and args.author and args.settings and command):
        parser.error("supply --author, --settings and --publish-attempt followed by -- and your bot command")
    try:
        url = server_url(args.server)
        if args.status:
            secret = private_key(args.key_file, url, create=False)
            with connect(url) as ws:
                ws.send(json.dumps({"role": "status", "key": secret}))
                show(control(ws.recv(timeout=15)), secret)
            return 0
        name, version = identity(command)
        entry = Entry.parse(dict(board=BOARD, name=name, version=version, author=args.author,
                                 settings=args.settings, publish=True))
        secret = private_key(args.key_file, url, create=True)
        print(f"{name} {version} on {BOARD}. Up to {WORKERS} games at once. "
              "All committed attempts will be public. Keep your key private.", flush=True)
        seats = Seats(url, secret, entry, command)
        try:
            with connect(url) as ws:
                ws.send(json.dumps({"role": "join", "key": secret, "entry": entry.public()}, ensure_ascii=False))
                for message in ws:
                    event = control(message)
                    if "open" in event:
                        seats.open(event["open"])
                    elif show(event, secret):
                        return 0 if event["status"] == "published" else 1
        finally:
            seats.close()
        raise Refused("Disconnected. Reconnect with the same command and key file.")
    except Refused as exc:
        print(str(exc), file=sys.stderr)
    except (OSError, ValueError, SpellbenchError, WebSocketException):
        print("Check the bot's v2 greeting, key file and connection. Reuse your original key.", file=sys.stderr)
    except KeyboardInterrupt:
        print("Disconnected. A game in progress can be forfeited. Your entry is still recorded.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
