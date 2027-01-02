"""Run one Foundations entry broker on loopback, behind the operator's HTTPS proxy."""
from __future__ import annotations

import argparse
import asyncio
import hmac
import json
import logging
import secrets
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path

from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from .. import wire
from ..bench.definition import run_sort_key
from .common import ALREADY_ONLINE, TERMINAL, WORKERS, Entry, Refused, control, key, line, ticket
from .queue import Entries


@dataclass
class Online:
    client: ServerConnection
    pending: dict[str, asyncio.Future] = field(default_factory=dict)
    active: set[ServerConnection] = field(default_factory=set)


class Broker:
    """No public request names a program, file, opponent or network destination."""

    def __init__(self, entries: Entries, worker: str, relay: str, *, proxy: bool = False):
        if key(worker) == key(relay):
            raise ValueError("Use distinct keys for workers and game relays.")
        self.entries, self.worker, self.relay = entries, worker, relay
        self.proxy = proxy
        self.online: dict[str, Online] = {}

    def status(self, identity: str) -> dict:
        doc = self.entries.read(identity)
        del doc["entry"]
        queue = self.entries.queued(self.online)
        doc["position"] = queue.index(identity) + 1 if identity in queue else None
        return doc

    async def notify(self, identity: str) -> None:
        active = self.online.get(identity)
        if active:
            with suppress(ConnectionClosed, TimeoutError):
                await asyncio.wait_for(active.client.send(json.dumps(self.status(identity))), 3)

    async def join(self, ws: ServerConnection, identity: str, entry: Entry) -> None:
        if identity in self.online:
            raise Refused(ALREADY_ONLINE)
        if self.proxy:
            ips = ws.request.headers.get_all("X-Real-IP")
            if len(ips) != 1:
                raise Refused("Expected the proxy's client address.")
            address = ips[0]
        else:
            address = ws.remote_address[0]
        self.entries.register(identity, entry, address, online=self.online)
        active = self.online[identity] = Online(ws)
        try:
            await self.notify(identity)
            if self.entries.read(identity)["status"] not in TERMINAL:
                # This socket carries only notifications. Each game gets a new socket.
                async for _ in ws:
                    raise Refused("Unexpected message on the notification connection.")
        finally:
            del self.online[identity]
            for waiting in active.pending.values():
                if not waiting.done():
                    waiting.set_exception(Refused("Author disconnected."))
            await asyncio.gather(*(conn.close() for conn in active.active))

    async def attach(self, ws: ServerConnection, identity: str, challenge: str) -> None:
        author = self.online.get(identity)
        waiting = author.pending.get(challenge) if author else None
        if waiting is None or waiting.done():
            raise Refused("Seat is no longer waiting.")
        waiting.set_result(ws)
        await ws.wait_closed()

    async def play(self, ws: ServerConnection, identity: str) -> None:
        author = self.online.get(identity)
        if (not author or self.entries.read(identity)["status"] not in ("qualifying", "playing")
                or len(author.active) >= WORKERS * 2):
            raise Refused("No available seat.")
        challenge = secrets.token_hex(32)
        waiting = author.pending[challenge] = asyncio.get_running_loop().create_future()
        author.active.add(ws)
        try:
            await asyncio.wait_for(author.client.send(json.dumps({"open": challenge})), 5)
            seat = await asyncio.wait_for(waiting, 25)
            # The host owns the game clock. Release the author connection
            # immediately if the host leaves while waiting on a slow bot.
            async with asyncio.TaskGroup() as tasks:
                pump = tasks.create_task(self.exchange(ws, seat))
                ended = tasks.create_task(ws.wait_closed())
                await asyncio.wait((pump, ended), return_when=asyncio.FIRST_COMPLETED)
                pump.cancel()
                ended.cancel()
        finally:
            author.active.discard(ws)
            author.pending.pop(challenge, None)
            if waiting.done() and not waiting.cancelled() and not waiting.exception():
                await waiting.result().close()

    @staticmethod
    async def exchange(host: ServerConnection, seat: ServerConnection) -> None:
        # One NDJSON request, then exactly one reply. A dropped game is
        # never reattached, replayed or substituted for a later game.
        with suppress(ConnectionClosed, Refused, TimeoutError):
            async for message in host:
                await seat.send(line(message))
                await host.send(line(await asyncio.wait_for(seat.recv(), 660)))

    async def host(self, msg: dict) -> dict:
        role = msg["role"]
        if role == "current":
            return self.entries.current()
        if role == "lookup":
            return self.entries.read(key(msg["ticket"]))
        if role == "take":
            rated = key(msg["ticket"]) if "ticket" in msg else None
            result = self.entries.take(self.online, rated=rated)
        elif role == "finish":
            public = msg.get("result")
            if public is not None:
                if (not isinstance(public, dict) or public.keys() != {"run", "elo_milli"}
                        or not isinstance(public["run"], str)
                        or public["elo_milli"] is not None and type(public["elo_milli"]) is not int):
                    raise Refused("Invalid result.")
                run_sort_key(public["run"])
            if (msg["state"] in ("published", "awaiting_publication")) != (public is not None):
                raise Refused("Expected a result only for a completed run.")
            result = self.entries.finish(key(msg["ticket"]), msg["previous"], msg["state"], public)
        else:
            raise Refused("Unknown host request.")
        if result:
            await self.notify(result["ticket"])
        return result

    async def handle(self, ws: ServerConnection) -> None:
        try:
            msg = control(await asyncio.wait_for(ws.recv(), 10))
            role, credential = msg["role"], key(msg["key"])
            if role == "join" and msg.keys() == {"role", "key", "entry"}:
                return await self.join(ws, ticket(credential), Entry.parse(msg["entry"]))
            if role == "seat":
                return await self.attach(ws, ticket(credential), key(msg["open"]))
            if role == "status":
                return await ws.send(json.dumps(self.status(ticket(credential))))
            if role == "relay" and hmac.compare_digest(credential, self.relay):
                return await self.play(ws, key(msg["ticket"]))
            if hmac.compare_digest(credential, self.worker):
                return await ws.send(json.dumps(await self.host(msg), ensure_ascii=False))
            raise Refused("Request refused.")
        except (ConnectionClosed, TimeoutError):
            return
        except Refused as exc:
            error = str(exc)
        except (KeyError, TypeError, ValueError):
            error = "Invalid request."
        except Exception as exc:
            logging.error("Entry service error (%s)", type(exc).__name__)
            error = "Entry service unavailable."
        with suppress(ConnectionClosed):
            await ws.send(json.dumps({"error": error}))


async def run(args) -> None:
    worker, relay = ((args.state / name).read_text(encoding="ascii").strip() for name in ("worker.key", "relay.key"))
    entries = Entries(args.state / "queue.sqlite3", bytes.fromhex(key(worker)), capacity=args.capacity, daily=args.daily)
    broker = Broker(entries, worker, relay, proxy=args.behind_proxy)
    try:
        async with serve(broker.handle, "127.0.0.1", args.port, compression=None, origins=[None],
                         max_size=wire.MAX_LINE_BYTES, max_queue=2, close_timeout=2) as server:
            await server.serve_forever()
    finally:
        entries.db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--init", action="store_true", help="create a new private directory and keys, then exit")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--capacity", type=int, default=32)
    parser.add_argument("--daily", type=int, default=3)
    parser.add_argument("--behind-proxy", action="store_true", help="use X-Real-IP set by the local reverse proxy")
    args = parser.parse_args()
    if not args.state.is_absolute():
        parser.error("Use an absolute path for the private state directory.")
    if any((p / ".git").exists() for p in (args.state.resolve(), *args.state.resolve().parents)):
        parser.error("Keep private state outside the checkout.")
    if args.init:
        args.state.mkdir(mode=0o700)
        for name in ("worker.key", "relay.key"):
            with (args.state / name).open("x", encoding="ascii") as stream:
                stream.write(secrets.token_hex(32) + "\n")
        return
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
