"""Local launcher and evaluation history. The unmodified game client has a separate origin."""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import shutil
import tempfile
import threading
import webbrowser
from dataclasses import asdict, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .basilisk import LOOPBACK, Options
from .history import History
from .manabrew import decks, view
from .match_clock import BANK_MINUTES, BRANCH_MINUTES


@contextlib.contextmanager
def exclusive(data: Path):
    """One writer per player folder, including while recovering a crashed session."""
    with (data / ".open").open("a+b") as lock:
        if not lock.tell():
            lock.write(b"1")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Basilisk is already open. Use the address in its launcher window.") from exc
        yield


class Controller:
    """A table's settings are fixed until its process has exited."""

    def __init__(self, data: Path, history: History, session):
        self.data, self.history, self.session = data, history, session
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread = None
        self.room = None
        self.page = self.error = None
        self.last_result = None
        self.last_match = None
        self.options = Options()
        self.progress = ""

    def start(self, options: Options, origin: str) -> None:
        with self.lock:
            if self.thread is not None:
                raise ValueError("Close the current table before changing settings.")
            self.options = options
            self.last_result = self.last_match = None
            self.stop.clear()
            self.error = None
            self.progress = "Opening Manabrew…"
            self.thread = threading.Thread(target=self._run, args=(origin,), daemon=True)
            self.thread.start()

    def _run(self, origin: str) -> None:
        def progress(message: str) -> None:
            with self.lock:
                self.progress = message

        try:
            with self.session(self.data, self.options, parent=origin, progress=progress) as (page, room, child):
                with self.lock:
                    self.page, self.room = page, room
                while not self.stop.wait(0.25) and child.poll() is None:
                    pass
        except Exception as exc:
            # Show the failure on the launcher page, including where to find the local log.
            self.error = str(exc) or type(exc).__name__
        finally:
            with self.lock:
                # The session exits on its last game. Keep that receipt and
                # the export button available until the user returns to setup.
                room = self.room
                self.page = self.room = self.thread = None
                self.history.recover_interrupted()
                if room and not self.stop.is_set() and not self.error:
                    with room.lock:
                        self.last_result = room.finished_id
                        if room.match_snapshot:
                            # The host can exit after writing the result but before
                            # its final EndGame has reached the local relay.
                            self.last_result = self.last_result or (room.game or {}).get("game_id")
                            self.last_match = room.match_snapshot()
                            if self.last_match is None and self.last_result:
                                receipt = self.history.overview(self.last_result)["receipt"]
                                if receipt and "match" in receipt:
                                    self.last_match = {k: v for k, v in receipt["match"].items() if k != "match_id"}

    def close(self, *, exiting: bool = False) -> None:
        with self.lock:
            if self.room is not None and not exiting:
                with self.room.lock:
                    if self.room.game:
                        raise ValueError("Finish or concede the current game in Manabrew first.")
                    if self.room.saving():
                        raise ValueError("Wait for the game result to save.")
                    self.room.closing = True
            self.last_result = self.last_match = None
            self.stop.set()
            thread = self.thread
        if thread is not None:
            thread.join(timeout=3)

    def concede(self, game_id: str) -> None:
        with self.lock:
            if self.room is None:
                raise ValueError("There is no open table.")
            self.room.concede(game_id)

    def rematch(self, game_id: str, human_deck: str, *, play_first: bool | None = None) -> None:
        with self.lock:
            if self.room is None:
                raise ValueError("The table closed. Start a new game from setup.")
            options = replace(self.options, human_deck=human_deck)
            self.room.rematch(game_id, human_deck, play_first=play_first)
            self.options = options

    def status(self) -> dict:
        with self.lock:
            in_game = False
            saving = False
            game_id = None
            finished_id = self.last_result
            can_rematch = False
            match = self.last_match
            number = match["game"] if match else 1
            matchup = None
            human_first = None
            suggestion = None
            hand_hint = False
            library = None
            prompt = {}
            if self.room is not None:
                with self.room.lock:
                    in_game = self.room.game is not None
                    saving = self.room.saving()
                    number = self.room.round
                    human_first = self.room.human_first
                    if self.room.match_snapshot:
                        match = self.room.match_snapshot()
                    if not saving:
                        finished_id = self.room.finished_id
                        can_rematch = self.room.can_rematch(match)
                    if in_game and self.room.game.get("player_decks"):
                        matchup = [decks.catalog_id(d["deck_name"]) for d in self.room.game["player_decks"]]
                    if in_game and "state" in self.room.replay:
                        game_id = self.room.game["game_id"]
                        library = decks.remaining_cards(self.options.human_deck, self.room.replay["state"])
                    if in_game:
                        prompt = self.room.replay.get("prompt", {}).get("prompt", {})
                    if in_game and self.options.mode == "practice":
                        advice = self.room.advice
                        if (advice and prompt.get("promptId") is not None and advice.get("seq") == prompt["promptId"]
                                and advice.get("chosen") is None and advice.get("rows")):
                            top = advice["rows"][0]
                            suggestion = view.printed_action(top["text"])
                            # LocalRoom shortens only simple, visible hand actions.
                            # Other casts (e.g. flashback) need no hand button.
                            ids = {str(cid) for cid in top.get("ids", ())}
                            hand_hint = any(a.get("id") in ids and a.get("label") in ("Play", "Cast")
                                            for a in prompt.get("input", {}).get("actions", ()))
            choice = prompt.get("input", {})
            payment = (choice.get("presentation", {}).get("title") if choice.get("type") == "chooseBoardTargets"
                       and choice.get("cancellable") else None)
            page = f"{self.page}?round={number}" if self.page else None
            return {"running": self.thread is not None, "page": page, "in_game": in_game or saving,
                    "finished_id": finished_id, "can_rematch": can_rematch, "round": number, "matchup": matchup,
                    "match": match, "human_first": human_first, "saving": saving, "error": self.error, "progress": self.progress,
                    "prompt_type": prompt.get("input", {}).get("type"), "prompt_id": prompt.get("promptId"),
                    "game_id": game_id, "options": asdict(self.options), "suggestion": suggestion,
                    "hand_hint": hand_hint, "library": library, "payment": payment}


def handler(player: Controller, origin: str):
    token = secrets.token_hex(24)
    template = Path(__file__).with_name("player.html").read_text(encoding="utf-8")
    presets = {n: Options(model=n, policy="sampled").choices for n in ("1", "2", "3", "4")}
    lists = {name: [[entry["count"], view.printed_name(entry["name"])] for entry in cards]
             for name, cards in decks.DECKS.items()}
    rules = {view.printed_name(name): info for name, info in view.CARDS.items()}
    page = (template.replace("__TOKEN__", token).replace("__DECKS__", json.dumps(presets))
            .replace("__BANK_MINUTES__", str(BANK_MINUTES))
            .replace("__BRANCH_MINUTES__", str(BRANCH_MINUTES))
            .replace("__CARDS__", json.dumps(rules).replace("<", r"\u003c"))
            .replace("__LISTS__", json.dumps(lists).replace("<", r"\u003c")).encode())

    class PlayerPage(BaseHTTPRequestHandler):
        timeout = 10

        def log_message(self, *args):
            pass

        def _send(self, status: int, body: bytes, kind: str = "application/json") -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def end_headers(self) -> None:
            self.send_header("Cache-Control", "no-store")
            self.send_header("Cross-Origin-Opener-Policy", "same-origin")
            self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             f"default-src 'none'; script-src 'nonce-{token}'; style-src 'unsafe-inline'; "
                             "img-src data:; connect-src 'self'; frame-src http://127.0.0.1:*; "
                             "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            super().end_headers()

        def _local(self) -> bool:
            return (f"http://{self.headers.get('Host')}" == origin
                    and self.headers.get("Origin", origin) == origin)

        def _api(self) -> bool:
            return self._local() and self.headers.get("X-Basilisk") == token

        def do_GET(self) -> None:
            if self.path == "/" and self._local():
                self._send(200, page, "text/html; charset=utf-8")
            elif not self._api():
                self._send(403, b"{}")
            elif self.path == "/status":
                self._send(200, json.dumps(player.status()).encode())
            elif self.path == "/history":
                body = player.history.overview(player.status()["finished_id"])
                self._send(200, json.dumps(body).encode())
            else:
                self._send(404, b"{}")

        def do_POST(self) -> None:
            authorized = self._api()
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = -1
            try:
                # Windows can reset the connection if we reply and close with
                # unread bytes, even for a rejection or the {} on export/stop.
                body = self.rfile.read(length) if 0 < length < 1024 else b""
                if not authorized:
                    self._send(403, b"{}")
                    return
                if len(body) != length:
                    raise ValueError("Invalid request length.")
                if self.path in ("/start", "/concede", "/rematch"):
                    if not body:
                        raise ValueError("Select game settings and try again.")
                    opts = json.loads(body)
                    if self.path in ("/concede", "/rematch"):
                        if not isinstance(opts, dict) or not isinstance(opts.get("game_id"), str):
                            raise ValueError("Missing game ID.")
                        if self.path == "/rematch":
                            player.rematch(opts["game_id"], opts.get("human_deck"), play_first=opts.get("play_first"))
                        else:
                            player.concede(opts["game_id"])
                    elif not isinstance(opts, dict) or (set(opts) | {"best_of_three"}) != set(asdict(Options())):
                        raise ValueError("Choose all game settings.")
                    else:
                        player.start(Options(**opts), origin)
                elif self.path == "/stop":
                    player.close()
                elif self.path == "/export":
                    if player.status()["saving"]:
                        raise ValueError("Wait for the game result to save, then export again.")
                    with tempfile.TemporaryDirectory(dir=player.data) as tmp:
                        path = player.history.export(Path(tmp) / "Basilisk-Eval.zip")
                        with path.open("rb") as archive:
                            self.send_response(200)
                            self.send_header("Content-Type", "application/zip")
                            self.send_header("Content-Disposition", 'attachment; filename="Basilisk-Eval.zip"')
                            self.send_header("Content-Length", str(path.stat().st_size))
                            self.end_headers()
                            shutil.copyfileobj(archive, self.wfile)
                    return
                else:
                    self._send(404, b"{}")
                    return
            except (BrokenPipeError, ConnectionResetError):
                return
            except (OSError, ValueError, RuntimeError) as exc:
                self._send(400, json.dumps({"error": str(exc)}).encode())
                return
            self._send(200, b"{}")

    return PlayerPage


def serve_player(data: Path, history: History, session, *, browser: bool) -> None:
    player = Controller(data, history, session)
    with ThreadingHTTPServer((LOOPBACK, 0), BaseHTTPRequestHandler) as server:
        origin = f"http://{LOOPBACK}:{server.server_port}"
        server.RequestHandlerClass = handler(player, origin)
        print(f"\nOpen {origin}/\nKeep this window open. Press Ctrl+C here to close Basilisk.\n"
              "Use Export game history to share Eval games. Keep Play data private.", flush=True)
        if browser:
            threading.Thread(target=webbrowser.open, args=(origin + "/",), daemon=True).start()
        try:
            server.serve_forever()
        finally:
            player.close(exiting=True)
