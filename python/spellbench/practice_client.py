"""Unrated Spellbench practice for a local v2 bot. Requires only Python 3.11+."""

import argparse
import errno
import gzip
import http.client
import io
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import Future
from contextlib import closing, suppress
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

SERVER = "https://35.211.86.61"
SERVER_UNTIL = "2027-04-28T02:49:19Z"  # UTC cutoff before the host can release its ephemeral address.
OFFICIAL_URL = "https://github.com/jackmaiorino/spellbench/issues/new?template=official-entry.yml"
PROG = "spellbench practice" if __package__ else "python practice_client.py"
ANSWER_LIMIT = 256 * 1024
REQUEST_LIMIT = 512 * 1024  # The server refuses a longer request.
RECEIPT_LIMIT = 64 * 1024
RESPONSE_LIMIT = 20 * 1024 * 1024  # Includes an escaped 8 MiB protocol frame.
TIMEOUTS = {"hello": 120, "game_start": 60, "choose": 180, "game_over": 60}
HELLO = '{"protocol":"spellbench/v2","protocol_minor":0,"request_id":"local","request_type":"hello"}'


def _body(data):
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()


class Server:
    def __init__(self, origin):
        if not origin:
            raise ValueError("Set --server to the origin on the Spellbench Join page.")
        url = urlsplit(origin)
        if (not re.fullmatch(r"https?://(?:[\w.-]+|\[[\da-fA-F:]+\])(?::\d+)?/?", origin, re.ASCII)
                or url.port == 0 or (url.scheme == "http" and url.hostname not in ("127.0.0.1", "::1"))):
            raise ValueError("Set --server to a trusted HTTPS origin. HTTP is only for 127.0.0.1 or [::1].")
        self.origin = origin.removesuffix("/")
        connection = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        self.check_origin()
        self.conn = connection(url.netloc, timeout=25)

    def check_origin(self):
        if self.origin == SERVER and (not SERVER_UNTIL or
                                      time.time() >= datetime.fromisoformat(SERVER_UNTIL).timestamp()):
            raise ValueError("This practice address has expired. Download the latest client from Join Spellbench.")

    def close(self):
        self.conn.close()

    def request(self, endpoint, data=None, token=None):
        headers = {"Content-Type": "application/json", "Accept-Encoding": "gzip"}
        if token:
            headers["Authorization"] = "Bearer " + token
        body = None if data is None else _body(data)
        # Replay the identical start or exchange after a lost reply. Never rerun the bot.
        attempts = {"start": 3, "exchange": 32}.get(endpoint, 1)
        # Leave room for the last 25-second request inside the server's four-minute grace period.
        deadline = time.monotonic() + 210
        for attempt in range(attempts):
            self.check_origin()
            try:
                self.conn.request("GET" if body is None else "POST", "/api/v1/" + endpoint, body, headers)
                with self.conn.getresponse() as response:
                    raw = response.read(RESPONSE_LIMIT + 1)
                    if len(raw) > RESPONSE_LIMIT:
                        raise ValueError("Practice response too large.")
                    if response.length:
                        raise http.client.IncompleteRead(raw, response.length)
                    if response.getheader("Content-Encoding") == "gzip":
                        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
                            raw = stream.read(RESPONSE_LIMIT + 1)
                        if len(raw) > RESPONSE_LIMIT:
                            raise ValueError("Practice response too large.")
                break
            except (OSError, http.client.IncompleteRead) as exc:
                self.close()
                transient = (isinstance(exc, (ConnectionError, TimeoutError, socket.gaierror, http.client.IncompleteRead))
                             or getattr(exc, "errno", None) in (errno.ENETDOWN, errno.ENETUNREACH, errno.EHOSTUNREACH))
                if not transient or attempt + 1 == attempts:
                    raise
                delay = min(8, 0.25 * 2 ** attempt)
                if time.monotonic() + delay >= deadline:
                    raise ValueError("Lost connection to practice. The session may have expired.") from exc
                if endpoint == "exchange" and attempt == 2:
                    print("Reconnecting to practice. The game clock is still running.", file=sys.stderr, flush=True)
                time.sleep(delay)

        if 300 <= response.status < 400:
            raise ValueError("Redirect refused. Check --server.")
        if response.headers.get_content_type() != "application/json":
            raise ValueError(f"Expected JSON from the practice server (HTTP {response.status}). Check --server.")
        reply = json.loads(raw.decode())
        if not isinstance(reply, dict):
            raise ValueError("Invalid practice response.")
        if response.status != 200:
            raise ValueError(f"HTTP {response.status} {reply.get('error', 'Practice request failed')!r}")
        return reply


class Bot:
    def __init__(self, command):
        self.worker = None
        self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL)

    def close(self):
        self.proc.kill()
        self.proc.wait()
        # A descendant could still hold a pipe. Never wait on a blocked stream lock.
        if self.worker:
            self.worker.join(timeout=0.5)
        if not self.worker or not self.worker.is_alive():
            self.proc.stdin.close()
            self.proc.stdout.close()

    def answer(self, line):
        # Bound the write and read together, including on Windows. Discard this
        # process permanently on a timeout so a late reply cannot reach another game.
        timeout = TIMEOUTS[json.loads(line)["request_type"]]
        answer = Future()

        def exchange():
            try:
                self.proc.stdin.write(line.encode() + b"\n")
                self.proc.stdin.flush()
                answer.set_result(self.proc.stdout.readline(ANSWER_LIMIT + 1))
            except (OSError, UnicodeError) as exc:
                answer.set_exception(exc)

        self.worker = threading.Thread(target=exchange, daemon=True)
        self.worker.start()
        try:
            raw = answer.result(timeout=timeout)
        except TimeoutError:
            raise ValueError("Bot timed out. Flush stdout after each reply.") from None
        if len(raw) > ANSWER_LIMIT:
            raise ValueError("Bot reply exceeds 256 KiB.")
        if not raw.endswith(b"\n"):
            raise ValueError("Bot stopped before writing a complete reply.")
        text = raw[:-1].rstrip(b"\r").decode()  # A bot that prints "\r\n" in text mode on Windows sends "\r\r\n".
        if "\r" in text:
            raise ValueError("Bot reply contains a carriage return.")
        if len(_body(dict(seq=2 ** 31, answer=text))) > REQUEST_LIMIT:  # Quotes and backslashes are sent as two bytes.
            raise ValueError("Bot reply is too long to send.")
        return text


def identity(command):
    with closing(Bot(command)) as bot:
        line = bot.answer(HELLO)
    try:
        reply = json.loads(line)
        name, version = reply["bot"]["name"], reply["bot"]["version"]
        if (reply["protocol"] == "spellbench/v2" and reply["request_id"] == "local"
                and reply["response_type"] == "hello_ok" and all(_text(v) for v in (name, version))):
            return name, version
    except (KeyError, TypeError, ValueError, RecursionError):
        pass
    raise ValueError("Expected a Spellbench v2 hello_ok with a bot name and version. Keep logs off stdout.")


def _text(value):
    return isinstance(value, str) and value.isprintable() and bool(value.strip())


def valid_game(game):
    return (isinstance(game, dict) and game.keys() == {"game", "deck", "opponent", "seat", "result", "reason"}
            and type(game["game"]) is int and 1 <= game["game"] <= 14
            and _text(game["deck"]) and _text(game["opponent"]) and game["seat"] in ("p0", "p1")
            and game["result"] in ("won", "lost", "draw", "not played")
            and (game["reason"] == "" or _text(game["reason"])))


def validate(receipt):
    if (isinstance(receipt, dict) and receipt.keys() == {"report", "proof"}
            and _text(receipt["proof"]) and re.fullmatch("[0-9a-f]{64}", receipt["proof"])):
        report = receipt["report"]
        if (isinstance(report, dict) and report.keys() == {"id", "name", "version", "finished", "board", "games"}
                and isinstance(report["id"], str) and re.fullmatch("[0-9a-f]{32}", report["id"])
                and _text(report["name"]) and _text(report["version"]) and report["board"] == "pauper-ladder-v3"
                and _text(report["finished"]) and report["finished"].endswith("Z")
                and isinstance(report["games"], list) and len(report["games"]) in range(2, 15, 2)
                and all(map(valid_game, report["games"]))
                and all(g["game"] == i + 1 and g["seat"] == f"p{i % 2}" for i, g in enumerate(report["games"]))):
            return report
    raise ValueError("Invalid practice receipt. Choose the original JSON file saved by this client.")


def read_receipt(path):
    with path.open("rb") as stream:
        raw = stream.read(RECEIPT_LIMIT + 1)
    if len(raw) > RECEIPT_LIMIT:
        raise ValueError("Receipt too large.")
    receipt = json.loads(raw.decode())
    validate(receipt)
    return receipt


def record(games):
    results = [game["result"] for game in games]
    forfeits = sum(1 for game in games if game["result"] == "lost" and game["reason"])
    return (f"{results.count('won')} won, {results.count('lost')} lost (including {forfeits} forfeits), "
            f"{results.count('draw')} drawn, {results.count('not played')} dropped")


def summary(games):
    groups = {}
    for game in games:
        groups.setdefault((game["deck"], game["opponent"]), []).append(game)
    if len(groups) > 1:
        for (deck, opponent), rows in groups.items():
            print(f"  {deck} vs {opponent}  {record(rows)}")
    print(record(games))


def show(path):
    report = read_receipt(path)["report"]
    print(f"{report['name']} {report['version']}  {report['board']}  {report['finished']}")
    for game in report["games"]:
        print(f"Game {game['game']}  {game['deck']} vs {game['opponent']} "
              f"({game['seat']})  {game['result']} {game['reason']}".rstrip())
    summary(report["games"])
    print("Read locally. Only the issuing server can verify the receipt.")


def post(server, path, yes):
    receipt = read_receipt(path)
    report = receipt["report"]
    print(f"Share this entire session publicly on {server.origin}/community? It will not affect Elo.")
    print(json.dumps(report, indent=2))
    if not yes and input("Publish this report? Type yes to confirm. ").strip().lower() != "yes":
        print("Nothing posted.")
        return
    reply = server.request("publish", receipt)
    if reply["path"] != "/community/" + report["id"]:
        raise ValueError("Unexpected publication URL.")
    print(server.origin + reply["path"])


def finish(server, out, planned, done):
    reason = done["reason"]
    receipt = done["receipt"]
    if reason != "finished" or receipt is None:
        print(f"Practice ended early ({reason!r}).")
        raise ValueError("No receipt is available. Start a new practice session.")
    report = validate(receipt)
    games = report["games"]
    if len(games) != planned:
        raise ValueError("The receipt is missing part of your session.")
    raw = (json.dumps(receipt, indent=2) + "\n").encode()
    if len(raw) > RECEIPT_LIMIT:
        raise ValueError("Receipt too large.")

    def save(target):
        with open(target, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as stream:
            stream.write(raw)

    if out is not None:
        try:
            save(out)
        except OSError as exc:
            # A long queue or game can outlive a writable directory or a vacant filename.
            print(f"Could not save to --out ({exc}). Using the private results folder.", file=sys.stderr)
            out = None
    if out is None:
        out = Path.home() / ".spellbench" / "practice" / (report["id"] + ".json")
        out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        save(out)
    summary(games)
    print(f"Saved {out}. Nothing posted. Review it before sharing publicly.")
    print(f'{PROG} show "{out}"')
    option = "" if server.origin == SERVER else " --server " + server.origin
    print(f'{PROG} post "{out}"{option}')


def play(server, args, command):
    if args.out is not None:
        if os.path.lexists(args.out):
            raise ValueError("Choose a new --out file. The current path already exists.")
        if not args.out.parent.is_dir():
            raise ValueError("Choose an existing directory for --out.")
    name, version = identity(command)
    print(f"Practicing with {name} {version} at {server.origin}. Press Ctrl+C to cancel.", flush=True)
    token = secrets.token_hex(32)
    bot = None
    current = 0
    completed = []
    try:
        start = server.request("start", dict(name=name, version=version, decks=args.deck,
                                            opponents=args.opponent or ["heuristic"],
                                            repeat=args.repeat, suite=args.suite), token)
        planned = start["games"]
        if type(planned) is not int or not 1 <= planned <= 14:
            raise ValueError("Invalid practice game count.")
        print(f"Scheduled {planned} games.", flush=True)
        seq, answer, ahead = 0, None, None
        while True:
            reply = server.request("exchange", dict(seq=seq, answer=answer), token)
            kind = reply["kind"]
            if kind == "wait":
                if reply["ahead"] != ahead:
                    ahead = reply["ahead"]
                    if ahead:
                        print(f"{ahead} ahead in the queue.", flush=True)
                time.sleep(1 if ahead else 0.1)
                continue
            if kind == "done":
                finish(server, args.out, planned, reply)
                return
            if type(reply["seq"]) is not int or reply["seq"] <= seq:
                raise ValueError("Out-of-order practice response.")
            seq, answer = reply["seq"], None
            if kind == "result":
                if bot:
                    bot.close()
                    bot = None
                game = reply["game"]
                if not valid_game(game):
                    raise ValueError("Invalid game result.")
                completed.append(game)
                print(f"Game {game['game']}/{planned}  {game['deck']} vs {game['opponent']} "
                      f"({game['seat']})  {game['result']} {game['reason']}".rstrip(), flush=True)
                continue
            if kind != "turn" or type(reply["game"]) is not int or not 1 <= reply["game"] <= planned:
                raise ValueError("Unexpected practice event.")
            line = reply["line"]
            if not isinstance(line, str) or "\n" in line or "\r" in line:
                raise ValueError("Invalid bot request.")
            try:
                if reply["game"] != current:
                    if bot:
                        bot.close()
                        bot = None
                    current = reply["game"]
                    bot = Bot(command)
                if bot:
                    answer = bot.answer(line)
            except (OSError, ValueError) as exc:
                print(f"Game {current} bot failure. {exc}", file=sys.stderr)
                if bot:
                    bot.close()
                    bot = None
    except KeyboardInterrupt:
        server.close()
        server.conn.timeout = 3
        with suppress(Exception):
            server.request("cancel", {}, token)
        if completed:
            print(f"Received {len(completed)} of {planned} game results before cancellation.")
            summary(completed)
        raise
    finally:
        if bot:
            bot.close()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    mode = argv.pop(0) if argv and argv[0] in ("list", "post", "show", "official") else ""
    parser = argparse.ArgumentParser(prog=(PROG + " " + mode).strip(), allow_abbrev=False, description=__doc__)
    if mode == "official":
        parser.parse_args(argv)
        print("Request a new official run before play. A maintainer will qualify and schedule the entry.")
        print("Every committed attempt will be public, including losses, forfeits and interruptions.")
        print("Practice cannot be converted to Elo. Keep private details and receipts out of the public form.")
        print(OFFICIAL_URL)
        return 0
    if mode != "show":
        parser.add_argument("--server", metavar="ORIGIN", default=os.getenv("SPELLBENCH_PRACTICE_SERVER", SERVER),
                            help="trusted HTTPS origin (or set SPELLBENCH_PRACTICE_SERVER)")
    if mode in ("post", "show"):
        parser.add_argument("file", type=Path)
        if mode == "post":
            parser.add_argument("--yes", action="store_true", help="publish publicly without prompting")
    elif not mode:
        parser.usage = ("%(prog)s [options] -- BOT [ARG ...]\n       %(prog)s list\n       %(prog)s show FILE"
                        "\n       %(prog)s post FILE [--yes]\n       %(prog)s official")
        parser.epilog = ("Default is two games of Burn against heuristic. Play both seats for every deck and "
                         "opponent combination, up to seven pairs. Use list to see available choices.")
        parser.add_argument("--opponent", action="append", metavar="NAME", help="repeat for multiple opponents")
        group = parser.add_mutually_exclusive_group()
        group.add_argument("--deck", action="append", default=[], metavar="NAME", help="repeat for multiple decks")
        group.add_argument("--suite", action="store_true", help="use every enabled deck")
        parser.add_argument("--repeat", type=int, default=1, metavar="N", help="play each pair N times")
        parser.add_argument("--out", type=Path, metavar="FILE",
                            help="new receipt file in a private folder (Windows inherits folder permissions)")
        split = argv.index("--") if "--" in argv else len(argv)
        argv, command = argv[:split], argv[split + 1:]
    args = parser.parse_args(argv)
    if not mode:
        if not command:
            parser.error("supply your bot command after --")
        count = len(args.opponent or [None]) * (len(args.deck) or 1) * args.repeat
        if not 1 <= count <= 7:
            parser.error("request one to seven seat-swapped pairs")
    try:
        if mode == "show":
            show(args.file)
            return 0
        with closing(Server(args.server)) as server:
            if mode == "list":
                catalog = server.request("catalog")
                print("Decks  " + ", ".join(catalog["decks"]))
                for slug, label in catalog["opponents"].items():
                    print(f"  --opponent {slug}  {label}")
                print(f"Up to {catalog['max_pairs']} pairs.")
            elif mode == "post":
                post(server, args.file, args.yes)
            else:
                play(server, args, command)
        return 0
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except (OSError, ValueError, http.client.HTTPException, EOFError, KeyError, TypeError, RecursionError) as exc:
        print(f"Practice failed. {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
