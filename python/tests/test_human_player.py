"""Portable player boundaries, including live history downloads without an engine or network assets."""

from __future__ import annotations

import contextlib
import io
import json
import re
import runpy
import threading
import zipfile
from dataclasses import asdict
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from spellbench.human import basilisk, history, player
from spellbench.human.manabrew import serve_client
from spellbench.human.manabrew.host import HOST_NAME
from spellbench.human.manabrew.local_room import LocalRoom


def runtime(tmp_path):
    root = tmp_path / "runtime"
    root.mkdir()
    bundle = {"london": "a" * 40, "kernel": "b" * 40, "hand_knowledge": "hand_knowledge_by_name_v2",
              "payment_policy": "preserve_duals_v1",
              "version": "play-v1.4.0", "files": {"bin/london_bridge.exe": "c" * 64,
                                                  "bin/agent_bridge_v1.exe": "d" * 64}}
    (root / "bundle.json").write_text(json.dumps(bundle))
    return root


def save(data, root, *, mode="evaluation", outcome="game_over"):
    opts = basilisk.Options(mode=mode)
    attempt = data.start(**opts.profile(root), human_deck="Burn", opponent_deck="Burn", human_seat="p0")
    if outcome == "interrupted":
        data.interrupt(attempt)
    elif outcome != "active":
        data.finish(attempt, classification="forfeit" if outcome == "conceded" else "natural",
                    reason=outcome, winner="p1")
    return attempt


@pytest.mark.parametrize("opts", [
    {"model": "2", "policy": "fast"}, {"model": "3", "deck": "Elves"}, {"deck": "Wildfire"},
    {"human_deck": "Elves"}, {"human_deck": "random"}, {"human_deck": None},
    {"mode": "eval"}, {"deck": "custom"}, {"pace": True}, {"pace": float("nan")}, {"model": 4},
])
def test_invalid_or_incompatible_settings_are_rejected(opts):
    with pytest.raises(ValueError):
        basilisk.Options(**opts)


@pytest.mark.parametrize("model,policy,mode", [
    ("1", "sampled", "practice"), ("2", "argmax", "evaluation"), ("3", "fast", "evaluation"),
    ("4", "fast", "practice"), ("4", "sampled", "evaluation"),
])
def test_fixed_table_settings_flow_into_the_session(monkeypatch, tmp_path, model, policy, mode):
    root = runtime(tmp_path)
    opts = basilisk.Options(model, mode, policy, "random", 0.5)
    assert len(opts.choices) == (6 if opts.london else 8)
    name, prefix, _ = basilisk.MODELS[model]
    weights = root / "weights"
    weights.mkdir()
    fake = weights / "checkpoint"
    fake.write_bytes(b"fixture")
    sha = basilisk.digest(fake)
    fake.rename(weights / f"{sha}.json")
    monkeypatch.setitem(basilisk.MODELS, model, (name, prefix, sha))
    (weights / "play-import-b.json").write_text('{"initialization":{},"parameters":{}}')
    (weights / f"{name}.scorer.json").write_text(json.dumps({"source": {"checkpoint": {"sha256": sha}}}))
    for key in ("BASILISK_FAST_V1", "MTG_V4_SEARCH_FAILURE_STATE", "MANABREW_DISCONNECT_GRACE_S",
                prefix + "_CHECKPOINT", "PYTHON"):
        monkeypatch.setenv(key, "must-not-override")
    folder = tmp_path / "session"
    folder.mkdir()
    args, env = basilisk.command(root, tmp_path, folder, LocalRoom("Basilisk " + model),
                                  "ws://127.0.0.1:9182", opts, 2)
    assert "must-not-override" not in env.values()
    assert "--no-record" in args and "--player-history" in args and "--planned-line" not in args
    assert ("--advisor" in args) == (mode == "practice")
    assert ("--basilisk-fast" in args) == ("--bot-native" in args) == (policy == "fast")
    assert ("--full-priority" in args) == ("--bot-windows" in args) == opts.london
    profile = json.loads((folder / "player.json").read_bytes())
    assert profile["settings"]["advisor"] == (mode == "practice")
    assert profile["settings"]["bridge_sha256"] == ("c" if opts.london else "d") * 64
    assert profile["search_mode"] == ("fast" if policy == "fast" else "none")
    assert profile["settings"]["display_pace"] == 0.5
    assert profile["settings"]["payment_policy"] == "preserve_duals_v1"
    scorer = json.loads((folder / "scorer.json").read_bytes())
    assert scorer["selection"] == ("argmax-first-v1" if policy == "argmax" else "sampled-wide-v1")


@pytest.mark.parametrize("timed", [False, True])
def test_framed_table_only_relaxes_the_document_policy(monkeypatch, tmp_path, timed):
    monkeypatch.setattr(serve_client.SymbolCache, "prewarm", lambda self: None)
    (tmp_path / "index.html").write_text("client")
    origin = "http://127.0.0.1:9009"
    opts = basilisk.Options()
    room = LocalRoom("Basilisk 4", choices=opts.choices, human_deck="Burn",
                     match_snapshot=(lambda: None) if timed else None)
    with basilisk.table(tmp_path, tmp_path / "cache", room, parent=origin) as (url, relay):
        conn = HTTPConnection("127.0.0.1", int(url.split(":")[-1].split("/")[0]), timeout=3)
        for path in ("/lobby", "/config.js", "/preset_decks/index.json"):
            conn.request("GET", path)
            res = conn.getresponse()
            assert res.status == 200
            assert f"frame-ancestors {origin};" in res.headers["Content-Security-Policy"]
            assert res.headers["Cross-Origin-Resource-Policy"] == ("cross-origin" if path == "/lobby" else "same-origin")
            body = res.read()
            if path.endswith("config.js"):
                assert origin.encode() in body and b"show-hand" in body and b"event.source !== parent" in body
                assert b"hand-names" in body and b"button[aria-label]" in body
                assert b"localStorage.getItem(key) === null" in body and b'promptCardStyle: "printed"' in body
                assert b"inGameCardPreviewStyle" not in body and b"handCardStyle" not in body
                assert (b"manabrew.promptPreferences" in body) is timed
                assert (b"BasiliskAutopass" in body) is timed
                assert not timed or relay.encode() in body
                assert b"__RELAY__" not in body
            if path.endswith("index.json"):
                assert len(json.loads(body)) == 6 and b"elves" not in body and b"wildfire" not in body
        conn.close()


def test_only_practice_can_present_an_advisor_read_and_only_for_the_open_prompt(tmp_path):
    room = LocalRoom("Basilisk 4")
    room.game = {"game_id": "one"}
    room.player = "Test"
    room.seats["Test"] = {}
    messages = []
    room.connections[HOST_NAME] = SimpleNamespace(send=lambda data: messages.append(json.loads(data)))
    controller = player.Controller(tmp_path, history.History(tmp_path), None)
    controller.room = room
    room.replay.update(prompt={"prompt": {"promptId": 12, "input": {"type": "chooseAttackers"}}}, state={})
    advice = {"seq": 12, "rows": [{"text": "Play Mountain"}]}
    envelope = {"type": "BroadcastState", "target_player": "Test", "state": {"kind": "log", "entry": {"advisor": advice}}}
    room._message(HOST_NAME, envelope)
    assert room.advice is None
    room.advice = advice
    assert controller.status()["suggestion"] is None
    assert controller.status()["prompt_type"] == "chooseAttackers"
    assert "Play Mountain" not in json.dumps(controller.status())
    with pytest.raises(ValueError, match="Finish or concede"):
        controller.close()
    with pytest.raises(ValueError, match="already ended"):
        controller.concede("stale")
    assert not messages
    controller.concede("one")
    assert messages[0]["state"]["directive"] == {"type": "concede"}
    controller.options = basilisk.Options(mode="practice")
    room.practice = True
    room._message(HOST_NAME, envelope)
    assert controller.status()["suggestion"] == "Play Mountain"
    assert not controller.status()["hand_hint"]
    room.replay["prompt"]["prompt"]["input"] = {"type": "chooseAction", "actions": [
        {"id": "7", "type": "cast", "label": "Play"}, {"id": "9", "type": "cast", "label": "Cast from exile"}]}
    advice["rows"][0]["ids"] = [9]
    assert not controller.status()["hand_hint"]
    advice["rows"][0]["ids"] = [4, 7]
    assert controller.status()["hand_hint"]
    room._message("Test", {"type": "BroadcastState", "state": {"kind": "response", "promptId": 12}})
    assert controller.status()["suggestion"] is None and not controller.status()["hand_hint"]
    assert "prompt" not in room.replay
    for seq in (11, 12):
        room._message(HOST_NAME, {"type": "BroadcastState", "target_player": "Test",
                                  "state": {"kind": "error", "error": {"promptId": seq}}})
        assert ("prompt" in room.replay) == (seq == 12)
    assert room.replay["prompt"]["prompt"]["promptId"] == 12


def test_duplicate_redraw_response_does_not_reopen_a_closed_prompt(monkeypatch):
    room = LocalRoom("Basilisk 4", human_deck="Burn")
    room.player = "Test"
    room.seats["Test"] = {}
    room.game = {"game_id": "one"}
    room.replay["prompt"] = {"kind": "prompt", "prompt": {"promptId": 3, "input": {"type": "mulligan"}}}
    messages = []
    monkeypatch.setattr(room, "_send", lambda name, kind, **fields: messages.append((name, kind, fields)))
    response = {"type": "BroadcastState", "state": {"kind": "response", "promptId": 3}}
    room._message("Test", response)
    room._message("Test", response)
    assert len(messages) == 1 and messages[0][0] == HOST_NAME
    room._message(HOST_NAME, {"type": "BroadcastState", "target_player": "Test",
                              "state": {"kind": "error", "error": {"promptId": 3, "code": "stalePrompt"}}})
    messages.clear()
    room._message("Test", {"type": "RequestResync"})
    assert "prompt" not in room.replay and not messages


def test_concession_stays_busy_until_result_saved(tmp_path, monkeypatch):
    writer = history.History(tmp_path)
    game = save(writer, runtime(tmp_path), outcome="active")
    controller = player.Controller(tmp_path, history.History(tmp_path), None)
    room = controller.room = LocalRoom("Basilisk 4", human_deck="Burn", pending_save=controller.history.has_pending)
    room.game = {"game_id": "busy"}
    room._message(HOST_NAME, {"type": "EndGame", "game_id": "busy"})
    assert controller.status()["in_game"] and controller.status()["saving"]
    assert controller.status()["game_id"] is None
    with pytest.raises(ValueError, match="save"):
        controller.close()
    assert not controller.stop.is_set()
    with local_player(controller) as request:
        auth = {"X-Basilisk": re.search(rb'<script nonce="([a-f0-9]+)"', request("/")[2]).group(1).decode()}
        assert request("/export", auth, {})[0] == 400
        assert not controller.status()["finished_id"]
        assert request("/rematch", auth, {"game_id": "busy", "human_deck": "Burn"})[0] == 400
        # Simulate a Windows reader briefly holding the summary open.
        replace, retries = Path.replace, []

        def busy_once(path, destination):
            if not retries:
                retries.append(destination)
                raise PermissionError("sharing violation")
            return replace(path, destination)

        monkeypatch.setattr(Path, "replace", busy_once)
        writer.finish(game, classification="forfeit", reason="conceded", winner="p1")
        assert retries and not controller.status()["in_game"]
        assert controller.status()["finished_id"] == "busy"
        assert json.loads(request("/history", auth)[2])["eval_concessions"] == 1
        with zipfile.ZipFile(io.BytesIO(request("/export", auth, {})[2])) as archive:
            assert json.loads(archive.read("manifest.json"))["conceded_games"] == [game]
    controller.close()
    assert controller.stop.is_set()


@contextlib.contextmanager
def local_player(controller):
    with ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler) as server:
        origin = f"http://127.0.0.1:{server.server_port}"
        server.RequestHandlerClass = player.handler(controller, origin)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def request(path, headers=None, body=None):
            with contextlib.closing(HTTPConnection("127.0.0.1", server.server_port, timeout=3)) as conn:
                conn.request("GET" if body is None else "POST", path, json.dumps(body) if body is not None else None,
                             headers or {})
                response = conn.getresponse()
                return response.status, response.headers, response.read()

        try:
            yield request
        finally:
            server.shutdown()
            thread.join(timeout=3)


def test_history_download_is_local_excludes_active_and_practice_and_survives_restart(tmp_path):
    root = runtime(tmp_path)
    data = history.History(tmp_path)
    done = save(data, root)
    practice = save(data, root, mode="practice")
    live = save(data, root, outcome="active")
    controller = player.Controller(tmp_path, history.History(tmp_path), None)
    with local_player(controller) as request:
        status, headers, page = request("/")
        assert status == 200 and b"Export game history" in page and b"Eval" in page
        assert b"Start game" in page and b"Hand list" in page and b"Play again" in page
        assert b"45 minutes each" in page and b"Autopass" in page and b"__BANK_MINUTES__" not in page
        assert b'value="branching"' in page and b"25 min" in page and b"__BRANCH_MINUTES__" not in page
        assert b"__LISTS__" not in page and b"Lightning Bolt" in page and b"Join table" not in page
        assert b"__CARDS__" not in page and b"handNames" in page and b"cardReader" in page
        assert b"Roost Seek" in page and b"Swampcycling" in page
        assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
        token = re.search(rb'<script nonce="([a-f0-9]+)"', page).group(1).decode()
        auth = {"X-Basilisk": token}
        assert request("/history")[0] == request("/export", body={})[0] == 403
        assert request("/export", {**auth, "Origin": "http://127.0.0.1:9182"}, {})[0] == 403
        assert request("/status", {**auth, "Host": "elsewhere.example"})[0] == 403
        assert request("/start", auth, asdict(basilisk.Options()) | {"advisor": True})[0] == 400
        assert request("/start", auth, asdict(basilisk.Options()) | {"model": "2"})[0] == 400
        assert request("/concede", auth, {"game_id": "ended"})[0] == 400
        local = json.loads(request("/history", auth)[2])
        assert len(local["recent"]) == 3 and local["summary"]["evaluation"]["in_progress"] == 1
        assert local["eval_concessions"] == 0
        status, headers, blob = request("/export", auth, {})
        assert status == 200 and headers["Content-Type"] == "application/zip"
        assert 'filename="Basilisk-Eval.zip"' in headers["Content-Disposition"]
        with zipfile.ZipFile(io.BytesIO(blob)) as saved:
            assert json.loads(saved.read("manifest.json"))["completed_games"] == [done]
            game = json.loads(saved.read(f"games/{done}.jsonl").splitlines()[0])
            assert game["settings"]["payment_policy"] == "preserve_duals_v1"
            assert not saved.read("attempts.jsonl")
            assert all(i.encode() not in saved.read(n) for i in (live, practice) for n in saved.namelist())
        assert request("/export", auth, {})[2] == blob
    assert controller.history.recover_interrupted() == 1
    assert history.History(tmp_path).summary()["evaluation"]["completed"] == 1


@pytest.mark.parametrize("path,authorized,missing,status", [
    ("/rematch", False, 0, 403), ("/export", True, 0, 200), ("/stop", True, 0, 200),
    ("/stop", True, 1, 400),
])
def test_launcher_reads_the_post_body_before_responding(tmp_path, path, authorized, missing, status):
    # Closing with unread bytes can reset the connection on Windows.
    data = history.History(tmp_path)
    save(data, runtime(tmp_path))
    controller = player.Controller(tmp_path, data, None)
    body = b'{"game_id":"first","human_deck":"Burn"}' if path == "/rematch" else b"{}"
    request = f"POST {path} HTTP/1.1\r\nContent-Length: {len(body) + missing}\r\n\r\n".encode() + body
    replies = []

    class Page(player.handler(controller, "http://127.0.0.1:9009")):
        def setup(self):
            self.rfile = io.BytesIO(request)
            self.wfile = io.BytesIO()

        def _api(self):
            return authorized

        def send_response(self, code, message=None):
            replies.append((code, self.rfile.tell()))
            super().send_response(code, message)

    Page(None, ("127.0.0.1", 0), None)
    assert replies == [(status, len(request))]
    assert controller.stop.is_set() == (path == "/stop" and status == 200)


def test_play_again_is_bound_to_the_saved_game_and_rechecks_the_deck(tmp_path):
    controller = player.Controller(tmp_path, history.History(tmp_path), None)
    controller.page = "http://127.0.0.1:1234/lobby"
    room = controller.room = LocalRoom("Basilisk 4", choices=controller.options.choices, human_deck="Burn")
    room.finished_id = "first"
    with local_player(controller) as request:
        auth = {"X-Basilisk": re.search(rb'<script nonce="([a-f0-9]+)"', request("/")[2]).group(1).decode()}
        rematch = {"game_id": "first", "human_deck": "Faeries"}
        assert controller.status()["page"].endswith("?round=1") and controller.status()["can_rematch"]
        assert request("/rematch", body=rematch)[0] == 403
        for invalid in ({"game_id": "old"}, {"human_deck": "Elves"}, {"human_deck": None}, {"play_first": True}):
            assert request("/rematch", auth, rematch | invalid)[0] == 400
        assert room.human_deck == "Burn" and room.round == 1
        assert request("/rematch", auth, rematch)[0] == 200
        assert controller.options == basilisk.Options(human_deck="Faeries")
        assert room.human_deck == "Faeries" and room.finished_id is None
        assert controller.status()["page"].endswith("?round=2")
        assert controller.status()["human_first"] is False
        assert request("/rematch", auth, rematch)[0] == 400 and room.round == 2


@pytest.mark.parametrize("play_first", [True, False])
def test_last_game_loser_chooses_the_next_starting_player_before_the_deal(tmp_path, play_first):
    controller = player.Controller(tmp_path, history.History(tmp_path), None)
    controller.options = basilisk.Options(best_of_three=True)
    match = {"game": 1, "active": None, "over": False, "chooser": "human"}
    room = controller.room = LocalRoom("Basilisk 4", human_deck="Burn", match_snapshot=lambda: match)
    room.finished_id = "first"
    with local_player(controller) as request:
        auth = {"X-Basilisk": re.search(rb'<script nonce="([a-f0-9]+)"', request("/")[2]).group(1).decode()}
        rematch = {"game_id": "first", "human_deck": "Burn"}
        for invalid in ({}, {"play_first": 0}, {"play_first": "false"}, {"game_id": "old", "play_first": True}):
            assert request("/rematch", auth, rematch | invalid)[0] == 400
        assert request("/rematch", auth, rematch | {"play_first": play_first})[0] == 200
        assert controller.status()["human_first"] is play_first and room.round == 2
        assert request("/rematch", auth, rematch | {"play_first": not play_first})[0] == 400


def test_receipt_survives_clock_changes_without_sharing_local_relay_ids(tmp_path):
    root = runtime(tmp_path)
    data = history.History(tmp_path)
    old = save(data, root, mode="practice")
    path = data.games / f"{old}.json"
    row = json.loads(path.read_bytes())
    row["started_at"] = "2099-12-01T12:00:00+00:00"
    path.write_text(json.dumps(row))
    relay_id = "acab" * 6
    new = data.start(**basilisk.Options().profile(root), human_deck="Spy", opponent_deck="Burn",
                     human_seat="p1", local_game_id=relay_id)
    assert data.overview(relay_id)["receipt"] is None
    data.finish(new, classification="forfeit", reason="conceded", winner="p0")
    controller = player.Controller(tmp_path, history.History(tmp_path), None)
    controller.last_result = relay_id
    with local_player(controller) as request:
        auth = {"X-Basilisk": re.search(rb'<script nonce="([a-f0-9]+)"', request("/")[2]).group(1).decode()}
        local = json.loads(request("/history", auth)[2])
        assert local["recent"][0]["id"] == old
        assert local["receipt"]["id"] == new and local["receipt"]["reason"] == "conceded"
        assert local["receipt"]["local_game_id"] == relay_id
        with zipfile.ZipFile(io.BytesIO(request("/export", auth, {})[2])) as saved:
            assert all(relay_id.encode() not in saved.read(n) for n in saved.namelist())
        controller.close()
        assert json.loads(request("/history", auth)[2])["receipt"] is None


def test_last_game_keeps_its_receipt_after_the_table_exits(tmp_path):
    room = LocalRoom("Basilisk 4", human_deck="Burn", max_games=1)
    room.finished_id = "last"

    @contextlib.contextmanager
    def session(data, options, *, parent, progress):
        progress("Started")
        yield "http://127.0.0.1:1234/lobby", room, SimpleNamespace(poll=lambda: 0)

    controller = player.Controller(tmp_path, history.History(tmp_path), session)
    controller._run("http://127.0.0.1:9009")
    status = controller.status()
    assert not status["running"] and not status["can_rematch"] and status["progress"] == "Started"
    assert status["finished_id"] == "last" and not status["page"]
    with pytest.raises(ValueError, match="complete"):
        room.rematch("last", "Burn")
    controller.close()
    assert not controller.status()["finished_id"]


def test_receiving_repeated_or_conflicting_exports(tmp_path, monkeypatch):
    summarize = runpy.run_path(str(Path(__file__).resolve().parents[2] / "tools/basilisk/summarize.py"))["summarize"]
    root = runtime(tmp_path)
    data = history.History(tmp_path)
    full = save(data, root)
    save(data, root, outcome="conceded")
    save(data, root, mode="practice")
    first = data.export(tmp_path / "first.zip")
    save(data, root, outcome="interrupted")
    second = data.export(tmp_path / "second.zip")
    totals, duplicates = summarize([first, second])
    assert duplicates == 2
    assert list(totals.values()) == [{"loss": 1, "conceded": 1, "other_closed": 1}]
    with monkeypatch.context() as patch:
        patch.setitem(summarize.__globals__, "MAX_BYTES", 128)
        patch.setitem(summarize.__globals__, "MAX_FILES", 2)
        with pytest.raises(ValueError, match="large-export"):
            summarize([second])
        assert summarize([second], large_export=True) == (totals, 0)
    row = json.loads((data.games / f"{full}.json").read_bytes())
    row.update(result="win", winner="p0")
    (data.games / f"{full}.json").write_text(json.dumps(row))
    third = data.export(tmp_path / "third.zip")
    with pytest.raises(ValueError, match="conflicting"):
        summarize([first, third])
    with zipfile.ZipFile(third, "a") as archive:
        archive.writestr("../unexpected", b"do not extract")
    with pytest.raises(ValueError, match="unexpected"):
        summarize([third])
    assert not (tmp_path / "unexpected").exists()
