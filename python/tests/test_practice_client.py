"""End-to-end client checks use only ephemeral loopback, the test engine and local bots."""

from __future__ import annotations

import gzip
import http.client
import json
import os
import secrets
import subprocess
import sys
import threading
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import Mock

import pytest

from arena_helpers import MINIMAL_BOT, TESTS_DIR, builtin, make_config
from spellbench import practice_client as client
from spellbench.arena import cli
from spellbench.arena.config import TournamentConfig
from spellbench.practice.board import prepare
from spellbench.practice.reports import Reports
from spellbench.practice.service import MAX_BODY, Application, local_server
from spellbench.practice.session import Practice
from spellbench.practice.worker import Worker


@contextmanager
def serving(tmp_path, *, completions=None):
    cfg = make_config(tmp_path / "unused", [builtin("first"), builtin("heuristic")],
                      deck_pool=("Burn", "Elves"), pairs=2, include_self_play=False)
    board = prepare(TournamentConfig.from_json(cfg), "heuristic")
    reports = Reports(tmp_path / "reports.db", secrets.token_bytes(32))
    practice = Practice({"heuristic": board}, reports, Worker())
    app = Application(practice, reports)

    def respond(environ, start_response):
        body = app(environ, start_response)
        if completions is not None and environ["PATH_INFO"] == "/api/v1/exchange":
            event = json.loads(body[0])
            if event.get("kind") == "done":
                completions.append(event)
                if len(completions) == 1:
                    return [body[0][:-5]]  # Drop the last bytes after sending the real Content-Length.
        return body

    try:
        with local_server(respond, 0) as httpd:
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                yield f"http://127.0.0.1:{httpd.server_port}", reports
            finally:
                httpd.shutdown()
                thread.join(timeout=5)
    finally:
        practice.close()
        assert not (tmp_path / "unused").exists()


def test_download_and_play_then_decide_to_post(tmp_path):
    completions = []
    with serving(tmp_path, completions=completions) as (origin, reports):
        program = tmp_path / "practice_client.py"
        with closing(client.Server(origin)) as server:
            server.conn.request("GET", "/practice_client.py")
            with server.conn.getresponse() as response:
                assert response.status == 200
                program.write_bytes(response.read())
        assert program.read_bytes() == Path(client.__file__).read_bytes()

        def run(*args, confirm=""):
            proc = subprocess.run([sys.executable, "-I", str(program), *args], input=confirm,
                                  cwd=tmp_path, capture_output=True, timeout=90, text=True)
            assert proc.returncode == 0, (proc.stdout, proc.stderr)
            return proc.stdout

        assert "--opponent heuristic" in run("list", "--server", origin)
        private = tmp_path / "my results.json"
        trace = run("--server", origin, "--out", str(private), "--deck", "Burn", "--deck", "Elves",
                    "--", sys.executable, str(TESTS_DIR / "bot_one_land.py"))
        assert "4 lost (including 0 forfeits)" in trace and "Nothing posted" in trace
        assert reports.recent() == []
        if os.name != "nt":
            assert private.stat().st_mode & 0o077 == 0
        receipt = json.loads(private.read_bytes())
        assert len(completions) == 2 and completions[0] == completions[1]
        assert completions[0]["receipt"] == receipt
        assert receipt["proof"] not in trace
        report = receipt["report"]
        assert (report["name"], report["version"]) == ("one-land", "1.0.0")
        assert [(row["deck"], row["seat"]) for row in report["games"]] == [
            ("Burn", "p0"), ("Burn", "p1"), ("Elves", "p0"), ("Elves", "p1"),
        ]
        assert all(g["result"] == "lost" and not g["reason"] for g in report["games"])
        preview = run("show", str(private))
        assert "Burn vs heuristic  0 won, 2 lost" in preview and "Elves vs heuristic  0 won, 2 lost" in preview
        assert receipt["proof"] not in preview and "Read locally" in preview
        args = ("post", str(private), "--server", origin)
        preview = run(*args, confirm="no\n")
        assert "Nothing posted" in preview and "one-land" in preview and receipt["proof"] not in preview
        assert reports.find(report["id"]) is None
        address = origin + "/community/" + report["id"]
        assert address in run(*args, confirm="yes\n")
        assert address in run(*args, "--yes")
        assert reports.recent() == [report]


def test_two_game_default_and_no_overwrite(tmp_path, monkeypatch, capsys):
    with serving(tmp_path) as (origin, reports):
        monkeypatch.setenv("SPELLBENCH_PRACTICE_SERVER", origin)
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        assert cli.main(["practice", "--", sys.executable, str(MINIMAL_BOT)]) == 0
        path, = list((tmp_path / ".spellbench" / "practice").glob("*.json"))
        before = path.read_bytes()
        report = json.loads(before)["report"]
        assert report["name"] == "minimal"
        assert [(g["deck"], g["opponent"], g["seat"]) for g in report["games"]] == [
            ("Burn", "heuristic", "p0"), ("Burn", "heuristic", "p1"),
        ]
        assert "Scheduled 2 games" in capsys.readouterr().out
        assert cli.main(["practice", "--out", str(path), "--", "do-not-start"]) != 0
        assert "already exists" in capsys.readouterr().err
        assert path.read_bytes() == before and reports.recent() == []


def test_filename_taken_during_play_keeps_both_files(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    reports = Reports(tmp_path / "posts.db", secrets.token_bytes(32))
    games = [dict(game=i + 1, deck="Burn", seat=f"p{i}", opponent="heuristic", result="won", reason="")
             for i in range(2)]
    receipt = reports.issue("test", "1", games)
    occupied = tmp_path / "trial.json"
    occupied.write_bytes(b"prior result")
    client.finish(Mock(origin="https://practice.example.org"), occupied, 2,
                  {"reason": "finished", "receipt": receipt})
    saved, = list((tmp_path / ".spellbench" / "practice").glob("*.json"))
    assert client.read_receipt(saved) == receipt and occupied.read_bytes() == b"prior result"
    output = capsys.readouterr()
    assert "Could not save to --out" in output.err and str(saved) in output.out
    assert receipt["proof"] not in output.err + output.out and reports.recent() == []


def test_offline_commands_do_not_contact_practice(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(client, "Server", Mock(side_effect=AssertionError("practice connection")))
    assert cli.main(["practice", "show", str(tmp_path / "missing")]) == 1
    assert cli.main(["practice", "official"]) == 0
    offer = capsys.readouterr().out
    assert "before play" in offer and "Every committed attempt" in offer
    assert "issues/new?template=official-entry.yml" in offer


@pytest.mark.parametrize("origin", ["", "http://example.org", "https://me@example.org", "https://host/path",
                                    "https://host/?q=1", "https://host:0", "http://127.0.0.1.example.org",
                                    "https://host#fragment", "file:///local"])
def test_client_requires_a_trusted_origin(origin):
    with pytest.raises(ValueError):
        client.Server(origin)


@pytest.mark.parametrize("args", [
    [], ["--repeat", "0"], ["--repeat", "8"], ["--opponent", "heuristic", "--opponent", "random",
                                               "--repeat", "4"], ["--deck", "Burn", "--suite"],
])
def test_invalid_arguments_do_not_launch_a_bot_or_connect(args, monkeypatch):
    monkeypatch.setattr(client, "Server", Mock(side_effect=AssertionError("made a connection")))
    with pytest.raises(SystemExit) as error:
        client.main(args + (["--", "do-not-start"] if args else []))
    assert error.value.code == 2


def test_released_address_cannot_receive_a_receipt(monkeypatch):
    origin = "https://192.0.2.2"
    monkeypatch.setattr(client, "SERVER", origin)
    monkeypatch.setattr(client, "SERVER_UNTIL", "2028-01-01T00:00:00Z")
    monkeypatch.setattr(client.time, "time", lambda: 1830297599)
    with closing(client.Server(origin)) as server:
        server.conn = Mock()
        monkeypatch.setattr(client.time, "time", lambda: 1830297600)
        with pytest.raises(ValueError, match="expired"):
            server.request("publish", {"report": {}})
        server.conn.request.assert_not_called()
    with pytest.raises(ValueError, match="expired"):
        client.Server(origin + "/")
    with closing(client.Server("http://127.0.0.1:8765")) as local:
        assert local.origin.endswith(":8765")


def test_client_retries_identical_answer_and_bounds_decompression(monkeypatch):
    monkeypatch.setattr(client.time, "sleep", lambda _: None)
    conn = Mock()
    response = Mock(status=200, length=0)
    response.__enter__ = lambda self: self
    response.__exit__ = lambda *args: None
    response.headers.get_content_type.return_value = "application/json"
    response.getheader.return_value = "gzip"
    response.read.return_value = gzip.compress(b'{"kind":"wait","ahead":0}')
    conn.getresponse.side_effect = [http.client.IncompleteRead(b""), response, response, response]
    with closing(client.Server("https://practice.example.org")) as server:
        server.conn = conn
        assert server.request("exchange", {"seq": 7, "answer": "yes"}, "f" * 64) == {"kind": "wait", "ahead": 0}
        first, retry = conn.request.call_args_list
        assert first == retry and first.args[3]["Accept-Encoding"] == "gzip"
        monkeypatch.setattr(client, "RESPONSE_LIMIT", 256)
        response.read.return_value = gzip.compress(b" " * 257)
        with pytest.raises(ValueError, match="too large"):
            server.request("catalog")
        response.read.return_value = gzip.compress(b"{}")
        response.status = 302
        with pytest.raises(ValueError, match="Redirect refused"):
            server.request("start", {})


ONE_LONG_ANSWER = """
import json, pathlib, sys
from spellbench.bot import BotSession
mark, session = pathlib.Path(sys.argv[1]), BotSession(choose=lambda decision: 0, name="long", version="1")
for line in sys.stdin.buffer:
    if json.loads(line)["request_type"] == "game_start" and not mark.exists():
        mark.touch()
        answer = bytes([1]) * 100_000 + bytes([10])  # within 256 KiB, but JSON needs six bytes for each of them
    else:
        answer = session.handle_line(line)
    sys.stdout.buffer.write(answer)
    sys.stdout.buffer.flush()
"""


def test_a_long_answer_outside_ascii_fits_into_a_request():
    """Written as six-character escapes, it would be three times as long as the server's limit allows for."""
    answer = '{"note":"' + "é" * (client.ANSWER_LIMIT // 2 - 100) + '"}'
    with closing(client.Server("https://practice.example.org")) as server:
        server.conn = Mock()
        server.conn.request.side_effect = OSError("sent")
        with pytest.raises(OSError, match="sent"):
            server.request("exchange", {"seq": 1, "answer": answer}, "f" * 64)
        body = server.conn.request.call_args.args[2]
    assert len(body) <= MAX_BODY and json.loads(body)["answer"] == answer


def test_an_answer_too_long_to_send_costs_that_game_and_not_the_session(tmp_path, capsys):
    program, out = tmp_path / "bot.py", tmp_path / "trial.json"
    program.write_text(ONE_LONG_ANSWER, encoding="utf-8")
    with serving(tmp_path) as (origin, _):
        assert cli.main(["practice", "--server", origin, "--out", str(out), "--", sys.executable, str(program),
                         str(tmp_path / "mark")]) == 0
    first, second = json.loads(out.read_bytes())["report"]["games"]
    assert (first["result"], first["reason"]) == ("lost", "your bot stopped")
    assert second["result"] in ("won", "lost") and not second["reason"]
    assert "too long to send" in capsys.readouterr().err


def test_the_client_knows_the_servers_request_limit():
    assert client.REQUEST_LIMIT == MAX_BODY


def _answering(line):
    """A bot that answers every request with these bytes."""
    return [sys.executable, "-c", "import sys\nfor _ in sys.stdin.buffer: "
                                  f"sys.stdout.buffer.write({line!r}); sys.stdout.buffer.flush()"]


@pytest.mark.parametrize("ending", [b"\n", b"\r\n", b"\r\r\n"])
def test_a_windows_line_ending_is_not_sent(ending):
    """A bot that prints ``\\r\\n`` itself, in text mode on Windows, ends its lines with ``\\r\\r\\n``."""
    with closing(client.Bot(_answering(b"{}" + ending))) as bot:
        assert bot.answer(client.HELLO) == "{}"


def test_a_carriage_return_within_an_answer_is_the_bots_failure():
    """The server refuses it, and that would end the whole session."""
    with closing(client.Bot(_answering(b"{\r}\n"))) as bot, pytest.raises(ValueError, match="carriage return"):
        bot.answer(client.HELLO)


def test_cancellation_reports_completed_games_without_issuing_a_receipt(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(client, "identity", lambda cmd: ("test", "1"))
    server = Mock(origin="https://practice.example.org")
    first = dict(game=1, deck="Burn", seat="p0", opponent="heuristic", result="lost", reason="")
    server.request.side_effect = [{"games": 2}, {"kind": "result", "seq": 1, "game": first},
                                  KeyboardInterrupt(), {"ok": True}]
    path = tmp_path / "private.json"
    args = Mock(out=path, opponent=[], deck=[], repeat=1, suite=False)
    with pytest.raises(KeyboardInterrupt):
        client.play(server, args, ["unused"])
    assert [c.args[0] for c in server.request.call_args_list] == ["start", "exchange", "exchange", "cancel"]
    assert not path.exists()
    out = capsys.readouterr().out
    assert "1 of 2 game results" in out and "0 won, 1 lost" in out


def test_disconnect_retries_the_same_turn_within_the_grace_period(monkeypatch, capsys):
    clock = [0.0]
    monkeypatch.setattr(client.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(client.time, "sleep", lambda delay: clock.__setitem__(0, clock[0] + delay))
    with closing(client.Server("https://practice.example.org")) as server:
        server.conn = Mock()
        server.conn.request.side_effect = ConnectionResetError()
        with pytest.raises(ValueError, match="Lost connection"):
            server.request("exchange", {"seq": 2, "answer": "ok"}, "e" * 64)
        assert 200 < clock[0] <= 210
        calls = server.conn.request.call_args_list
        assert len(calls) > 3 and all(c == calls[0] for c in calls)
        assert capsys.readouterr().err.count("Reconnecting") == 1
        server.conn.request.reset_mock()
        server.conn.request.side_effect = OSError("not a temporary connection failure")
        with pytest.raises(OSError):
            server.request("exchange", {"seq": 2, "answer": None}, "e" * 64)
        server.conn.request.assert_called_once()


def test_wrong_or_partial_publication_never_sends_a_request(tmp_path):
    server = Mock(origin="https://practice.example.org")
    path = tmp_path / "partial.json"
    row = dict(game=1, deck="Burn", seat="p0", opponent="heuristic", result="won", reason="")
    reports = Reports(tmp_path / "posts.db", secrets.token_bytes(32))
    path.write_text(json.dumps(reports.issue("test", "1", [row])))
    with pytest.raises(ValueError, match="Invalid practice receipt"):
        client.post(server, path, True)
    server.request.assert_not_called()
