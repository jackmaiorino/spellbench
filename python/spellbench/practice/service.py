"""Practice API and opt-in Community pages. Only the HTTPS proxy faces the internet."""

from __future__ import annotations

import argparse
import logging
import re
from http import HTTPStatus
from pathlib import Path

from .. import wire
from ..errors import ProtocolError
from .board import OPPONENTS, practice_config, prepare_boards
from .home import CLIENT, home_page
from .pages import community_page, result_page
from .reports import Reports
from .session import Practice, Refusal
from .worker import Worker, game_group

MAX_BODY = 512 * 1024
JSON = "application/json"
HTML = "text/html; charset=utf-8"
AUTH = re.compile(r"Bearer ([0-9a-f]{64})")
DETAIL = re.compile(r"/community/([0-9a-f]{32})")
API = "/api/v1/"
CSP = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"


def _read(environ: dict) -> dict:
    if environ.get("CONTENT_TYPE", "").partition(";")[0].strip().lower() != JSON:
        raise Refusal("Expected application/json.", 415)
    try:
        size = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        raise Refusal("Invalid content length.") from None
    if not 1 <= size <= MAX_BODY:
        raise Refusal("Expected a bounded JSON object.", 413)
    raw = environ["wsgi.input"].read(size)
    if len(raw) != size:
        raise Refusal("Incomplete request.")
    try:
        return wire.strict_json_loads(raw)
    except ProtocolError:
        raise Refusal("Expected one valid JSON object.") from None


class Application:
    """A single process owns the queue. The public deployment uses a Unix socket behind HTTPS."""

    def __init__(self, practice: Practice, reports: Reports, *, behind_proxy: bool = False) -> None:
        self.practice = practice
        self.reports = reports
        self.behind_proxy = behind_proxy

    def _request(self, environ: dict) -> tuple[str, bytes]:
        method = environ["REQUEST_METHOD"]
        path = environ["PATH_INFO"]
        if method in ("GET", "HEAD"):
            if path == API + "catalog":
                return JSON, wire.canonical_json_dumps(self.practice.catalog)
            if path == "/":
                return HTML, home_page(self.practice.catalog).encode("utf-8")
            if path == "/planner.js":
                return "text/javascript; charset=utf-8", Path(__file__).with_name("planner.js").read_bytes()
            if path == CLIENT:
                return "application/octet-stream", (Path(__file__).parents[1] / "practice_client.py").read_bytes()
            if path in ("/community", "/community/"):
                return HTML, community_page(self.reports.recent()).encode("utf-8")
            match = DETAIL.fullmatch(path)
            if match:
                report = self.reports.find(match.group(1))
                if report is not None:
                    return HTML, result_page(report).encode("utf-8")
            raise Refusal("Page not found.", 404)

        if method != "POST" or path not in (API + "start", API + "exchange", API + "cancel", API + "publish"):
            raise Refusal("Unknown request.", 404)
        data = _read(environ)
        if path == API + "publish":
            try:
                result = {"path": self.reports.publish(data)}
            except ValueError as exc:
                raise Refusal(str(exc)) from None
        else:
            token = AUTH.fullmatch(environ.get("HTTP_AUTHORIZATION", ""))
            if not token:
                raise Refusal("Practice session key required.", 401)
            key = token.group(1)
            if path == API + "start":
                address = environ.get("HTTP_X_REAL_IP" if self.behind_proxy else "REMOTE_ADDR")
                if not address:
                    raise Refusal("Cannot identify the connection.")
                result = self.practice.start(key, address, data)
            else:
                result = self.practice.step(key, data, cancel=path == API + "cancel")
        return JSON, wire.canonical_json_dumps(result)

    def __call__(self, environ, start_response):
        try:
            content_type, body = self._request(environ)
            status = 200
        except Refusal as exc:
            status, content_type = exc.status, JSON
            body = wire.canonical_json_dumps({"error": str(exc)})
        except Exception as exc:
            # No raw protocol, local paths, tokens or operator diagnostics in responses or logs.
            logging.error("Practice request failed (%s)", type(exc).__name__)
            status, content_type = 500, JSON
            body = b'{"error":"The practice service could not finish that request."}'
        policy = CSP + ("; script-src 'self'" if environ["PATH_INFO"] == "/" else "")
        start_response(f"{status} {HTTPStatus(status).phrase}", [
            ("Content-Type", content_type), ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
            ("Referrer-Policy", "no-referrer"), ("Content-Security-Policy", policy),
        ])
        return [] if environ["REQUEST_METHOD"] == "HEAD" else [body]


def application(benchmark: Path, local: Path, state: Path, opponents: list[str] | None = None,
                *, production: bool = False) -> Application:
    """Load only operator-supplied executables. Fail startup if a selected seat cannot play."""
    boards = prepare_boards({name: practice_config(benchmark, name, local=local)
                             for name in opponents or OPPONENTS})
    reports = Reports(state / "posts.sqlite3", (state / "signing.key").read_bytes())
    worker = Worker(game_group() if production else None)
    practice = Practice(boards, reports, worker, reserved=lambda: (state / "paused").exists())
    return Application(practice, reports, behind_proxy=production)


def local_server(app: Application, port: int):
    from socketserver import ThreadingMixIn
    from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

    class LocalServer(ThreadingMixIn, WSGIServer):
        daemon_threads = True

    class Quiet(WSGIRequestHandler):
        def log_message(self, format, *args):
            pass

    return make_server("127.0.0.1", port, app, server_class=LocalServer, handler_class=Quiet)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--local", type=Path, required=True, help="operator's engine and scorer paths")
    parser.add_argument("--state", type=Path, required=True, help="private service directory")
    parser.add_argument("--opponent", action="append", choices=list(OPPONENTS))
    listen = parser.add_mutually_exclusive_group(required=True)
    listen.add_argument("--socket", type=Path, help="production systemd unit behind the HTTPS proxy")
    listen.add_argument("--local-port", type=int, help="loopback development server only")
    args = parser.parse_args()
    app = application(args.benchmark, args.local, args.state, args.opponent, production=bool(args.socket))
    try:
        if args.socket:
            from waitress import serve

            serve(app, unix_socket=str(args.socket), unix_socket_perms="660", threads=6,
                  connection_limit=64, channel_timeout=30, max_request_body_size=MAX_BODY,
                  max_request_header_size=8192, expose_tracebacks=False)
        else:
            with local_server(app, args.local_port) as server:
                print(f"Practice on http://127.0.0.1:{server.server_port}", flush=True)
                server.serve_forever()
    finally:
        app.practice.close()


if __name__ == "__main__":
    main()
