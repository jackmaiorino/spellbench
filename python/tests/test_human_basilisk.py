"""Portable-play contracts. No upstream downloads, installed client or checkpoints required."""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
import tarfile
import threading
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from urllib.request import urlopen

import pytest
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

from spellbench.arena import runner
from spellbench.bench import definition
from spellbench.human import basilisk, session
from spellbench.human.manabrew import client_download as client, decks, serve_client
from spellbench.human.manabrew.host import Bridge, HOST_NAME, PROTOCOL_VERSION, pool_deck
from spellbench.human.manabrew.local_room import LocalRoom
from spellbench.human.server import Hub


def archive(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as bundle:
        for name, data in files.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            bundle.addfile(entry, io.BytesIO(data))
    return buf.getvalue()


def test_client_checks_the_complete_download_and_reuses_it(monkeypatch, tmp_path):
    content = archive({"srv/manabrew/index.html": b"ok", "srv/manabrew/app.js": b"script"})
    monkeypatch.setattr(client, "SIZE", len(content))
    monkeypatch.setattr(client, "LAYER", hashlib.sha256(content).hexdigest())
    sums = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n"
                   for name, data in [("app.js", b"script"), ("index.html", b"ok")])
    monkeypatch.setattr(client, "CONTENTS", hashlib.sha256(sums.encode()).hexdigest())
    responses = iter((b'{"token":"public"}', b"X" * len(content), b'{"token":"public"}', content))
    monkeypatch.setattr(client.urllib.request, "urlopen", lambda *args, **kwargs: io.BytesIO(next(responses)))
    with pytest.raises(ValueError, match="SHA-256"):
        client.install(tmp_path)
    assert list(tmp_path.iterdir()) == []
    progress = []
    dist = client.install(tmp_path, progress=progress.append)
    assert "Connecting" in progress[0] and "Downloading" in progress[1] and "checking" in progress[-1]
    assert (dist / "app.js").read_bytes() == b"script"
    assert client.install(tmp_path, progress=progress.append) == dist
    assert "saved Manabrew" in progress[-1]
    (dist / "app.js").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="Damaged Manabrew cache"):
        client.install(tmp_path)


def test_first_download_failure_gives_a_retry_and_leaves_no_partial_cache(monkeypatch, tmp_path):
    def offline(*args, **kwargs):
        raise client.urllib.error.URLError("offline")

    monkeypatch.setattr(client.urllib.request, "urlopen", offline)
    with pytest.raises(RuntimeError, match=r"ghcr\.io.*Start game"):
        client.install(tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("name", ["other/index.html", "srv/manabrew/../escaped", "srv/manabrew/C:/escaped",
                                  "srv/manabrew/..\\escaped"])
def test_client_only_extracts_regular_files_below_the_web_root(tmp_path, name):
    bundle = tmp_path / "layer"
    bundle.write_bytes(archive({name: b"no"}))
    with pytest.raises(ValueError):
        client._unpack(bundle, tmp_path / "web")
    assert not (tmp_path / "escaped").exists()


def test_corrupt_runtime_is_refused_before_opening_a_table(tmp_path):
    (tmp_path / "bundle.json").write_text(json.dumps({"files": {"bin/scorer": "0" * 64}}))
    with pytest.raises(ValueError, match="Extract the entire ZIP"):
        basilisk.verify(tmp_path)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows launcher job object")
def test_closing_the_session_stops_the_game_process_tree():
    import _winapi

    program = ("import subprocess,sys,time; input(); "
               "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(15)']); "
               "print(p.pid, flush=True); time.sleep(15)")
    with basilisk.session_process([sys.executable, "-c", program],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        child.stdin.write(b"start\n")
        child.stdin.flush()
        pid = int(child.stdout.readline())
        handle = _winapi.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    try:
        assert _winapi.WaitForSingleObject(handle, 3000) == _winapi.WAIT_OBJECT_0
    finally:
        _winapi.CloseHandle(handle)


@pytest.mark.parametrize("number", ["1", "2"])
def test_relocated_configs_still_select_the_board_entrant(monkeypatch, tmp_path, number):
    root = tmp_path / "Zoë and friends"
    folder = root / "Play data"
    weights = root / "weights"
    for directory in (folder, weights, root / "bin", root / "integrations/mtg_kernel"):
        directory.mkdir(parents=True)
    name, prefix, _ = basilisk.MODELS[number]
    sha = hashlib.sha256(b"model").hexdigest()
    monkeypatch.setitem(basilisk.MODELS, number, (name, prefix, sha))
    (weights / f"{sha}.json").write_bytes(b"model")
    (weights / "play-import-b.json").write_text('{"initialization":{},"parameters":{}}')
    template = json.dumps({"source": {"checkpoint": {"sha256": sha}}})
    original = weights / f"{name}.scorer.json"
    original.write_text(template)
    values = basilisk.configure(root, folder, number)
    assert original.read_text() == template
    source = json.loads((folder / "scorer.json").read_bytes())["source"]
    imported = Path(source["play_import"]["path"])
    assert source["play_import"]["sha256"] == basilisk.digest(imported)
    assert Path(json.loads(imported.read_bytes())["parameters"]["path"]).is_absolute()
    assert source["checkpoint"]["path"] == (weights / f"{sha}.json").as_posix()
    for key, value in values.items():
        if key != "PYTHON":
            Path(value).touch(exist_ok=True)
        monkeypatch.delenv(key, raising=False)
    board = definition.load_benchmark(basilisk.ROOT / "benchmarks/pauper-ladder-v3")
    doc = session.build_config(benchmark_dir=board, local=values,
                               opponent=name, games=1, run_dir=folder / "run", python=values["PYTHON"],
                               decision_log=folder / "logs", bank_minutes=30)
    runner.TournamentConfig.from_json(doc)
    assert doc["matchups"] == [["human", name]]
    bot = next(item for item in doc["bots"] if item["name"] == name)
    assert board.bot(name).display.label == "Basilisk " + number
    assert "--expect-model-state" in bot["command"]
    assert values[prefix + "_SCORER_CONFIG"] in bot["command"]
    (weights / f"{sha}.json").write_bytes(b"wrong")
    with pytest.raises(ValueError, match="Wrong checkpoint"):
        basilisk.configure(root, folder, number)


def send(ws, kind, **fields):
    ws.send(json.dumps({"type": kind, **fields}))


def receive(ws, kind, *, when=None):
    for _ in range(20):
        msg = json.loads(ws.recv(timeout=5))
        if msg["type"] == kind and (when is None or when(msg)):
            return msg
        if msg["type"] == "Error":
            pytest.fail(f"unexpected {msg['code']} while waiting for {kind}")
    pytest.fail(f"no {kind} received")


def test_local_table_real_bridge_and_browser_contract(monkeypatch, tmp_path):
    monkeypatch.setattr(serve_client.SymbolCache, "prewarm", lambda self: None)
    (tmp_path / "index.html").write_bytes(b"local client")
    room = LocalRoom("Basilisk 2")
    disconnected = threading.Event()
    leave = room._leave

    def left(name, **kwargs):
        leave(name, **kwargs)
        disconnected.set()

    monkeypatch.setattr(room, "_leave", left)
    with basilisk.table(tmp_path, tmp_path / "cache", room) as (page, url):
        origin = page.removesuffix("/lobby")
        assert urlsplit(page).hostname == urlsplit(url).hostname == "127.0.0.1"
        with urlopen(page, timeout=3) as response:
            assert response.read() == b"local client"
            assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
        with urlopen(origin + "/config.js", timeout=3) as response:
            config = response.read().decode()
            assert room.player_key in config and room.host_key not in config
            assert "show-hand" not in config
        with urlopen(origin + "/preset_decks/index.json", timeout=3) as response:
            assert json.load(response) == decks.preset_index()
        for catalog in decks.ORDER:
            with urlopen(f"{origin}/preset_decks/{decks.preset_id(catalog)}.json", timeout=3) as response:
                preset = json.load(response)
                assert decks.catalog_id(preset["label"]) == catalog and preset["format"] == "pauper"
                assert sum(card["count"] for card in preset["cards"]) == 60
                assert any(card["uris"].get("art_crop", "").startswith("data:image/") for card in preset["cards"])
        with pytest.raises(InvalidStatus):
            connect(url, origin="https://example.org", proxy=None)
        with connect(url, origin=origin, proxy=None) as rejected:
            send(rejected, "Authenticate", username=HOST_NAME, password=room.player_key, service=True)
            assert not receive(rejected, "AuthResult")["success"]
        bridge = Bridge(Hub(), relay_url=url, relay_key=room.host_key, room_name=room.bot, bot_name=room.bot,
                        bot_deck=pool_deck(), bot_deck_for=lambda pick: pick or "Burn")
        try:
            bridge.start()
            assert room.ready.wait(5)
            with connect(url, origin=origin, proxy=None) as browser:
                send(browser, "Authenticate", username="Guest", password=room.player_key)
                assert receive(browser, "AuthResult")["success"]
                send(browser, "ListRooms")
                info, = receive(browser, "RoomList")["rooms"]
                assert info["protocol_version"] == PROTOCOL_VERSION
                assert info["players"][0]["ready"] and info["players"][0]["is_bot"]
                send(browser, "JoinRoom", room_id=info["room_id"])
                assert len(receive(browser, "RoomUpdate")["room"]["players"]) == 2
                send(browser, "SetDeckSelection", deck_name="unsupported")
                assert receive(browser, "Error")["code"] == "invalid_deck"
                send(browser, "StartGame")
                assert receive(browser, "Error")["code"] == "players_not_ready"
                send(browser, "SetDeckSelection", deck_name="Burn")
                send(browser, "SetReady", ready=True)
                # The bot replaces its ready placeholder on a separate socket.
                # Its real deck selection clears readiness until its next frame.
                def both_ready(update):
                    players = update["room"]["players"]
                    return len(players) == 2 and all(
                        p["ready"] and decks.catalog_id(p.get("selected_deck_name")) == "Burn" for p in players
                    )

                receive(browser, "RoomUpdate", when=both_ready)
                send(browser, "StartGame", format=None)
                game = receive(browser, "GameStarted")
                assert game["player_order"] == ["Guest", room.bot]
                assert [d["username"] for d in game["player_decks"]] == game["player_order"]
                assert [d["deck_name"] for d in game["player_decks"]] == ["Burn", "Burn"]
                assert game["starting_life"] == 20
                assert bridge.starts.get(timeout=5)["human_pick"] == "Burn"
                bridge.host.send({"type": "BroadcastState", "target_player": "Guest",
                                  "state": {"kind": "state", "state": {"gameView": {"turn": 1}}}})
                view = receive(browser, "StateUpdate")
                send(browser, "RequestResync")
                assert receive(browser, "StateUpdate") == view
                with connect(url, origin=origin, proxy=None) as second:
                    send(second, "Authenticate", username="Someone else", password=room.player_key)
                    assert not receive(second, "AuthResult")["success"]
            assert disconnected.wait(3)
            with connect(url, origin=origin, proxy=None) as returned:
                send(returned, "Authenticate", username="Guest", password=room.player_key)
                assert receive(returned, "AuthResult")["reconnected"]
                assert receive(returned, "GameStarted") == game
                send(returned, "RequestResync")
                assert receive(returned, "StateUpdate") == view
        finally:
            bridge.close()


def test_auto_deal_waits_for_real_deck_and_reload_restores_the_same_decision(monkeypatch, tmp_path):
    monkeypatch.setattr(serve_client.SymbolCache, "prewarm", lambda self: None)
    (tmp_path / "index.html").write_bytes(b"local client")
    room = LocalRoom("Basilisk 4", human_deck="Faeries", opponent_deck="random")
    disconnected = threading.Event()
    leave = room._leave

    def left(name, **kwargs):
        leave(name, **kwargs)
        disconnected.set()

    monkeypatch.setattr(room, "_leave", left)
    with basilisk.table(tmp_path, tmp_path / "cache", room, parent="http://127.0.0.1:9009") as (page, url):
        origin = page.removesuffix("/lobby")
        bridge = Bridge(Hub(), relay_url=url, relay_key=room.host_key, room_name=room.bot, bot_name=room.bot,
                        bot_deck=pool_deck(), bot_deck_for=lambda pick: "Spy")
        try:
            bridge.start()
            assert room.ready.wait(5)
            assert room.seats[room.bot]["selected_deck_name"] == pool_deck()[0]
            # Model a just-seated bot, with the old retry throttle still active.
            bridge._bot_join_at = float("inf")
            with connect(url, origin=origin, proxy=None) as browser:
                send(browser, "Authenticate", username="Guest", password=room.player_key)
                assert receive(browser, "AuthResult")["success"]
                assert receive(browser, "RoomCreated")["room_id"] == room.room["room_id"]
                game = receive(browser, "GameStarted")
                assert [decks.catalog_id(d["deck_name"]) for d in game["player_decks"]] == ["Faeries", "Spy"]
                started = bridge.starts.get(timeout=5)
                assert started["human_pick"] == "Faeries" and started["game_id"] == game["game_id"]
                view = {"kind": "state", "forPlayer": "player-0", "state": {"gameView": {"turn": 2}}}
                prompt = {"kind": "prompt", "prompt": {"promptId": 41, "input": {"type": "chooseCards"}}}
                for state in (view, prompt):
                    bridge.host.send({"type": "BroadcastState", "target_player": "Guest", "state": state})
                    assert receive(browser, "StateUpdate")["state"] == state
            for guest in ("Refreshed", "Reopened"):
                assert disconnected.wait(3)
                disconnected.clear()
                with connect(url, origin=origin, proxy=None) as bad:
                    send(bad, "Authenticate", username=guest, password="wrong")
                    assert not receive(bad, "AuthResult")["success"]
                with connect(url, origin=origin, proxy=None) as returned:
                    send(returned, "Authenticate", username=guest, password=room.player_key)
                    assert receive(returned, "AuthResult")["reconnected"]
                    info = receive(returned, "RoomCreated")["room"]
                    assert [p["username"] for p in info["players"] if not p["is_bot"]] == [guest]
                    restored = receive(returned, "GameStarted")
                    assert restored["game_id"] == game["game_id"]
                    assert restored["player_order"] == [guest, room.bot]
                    assert restored["player_decks"][0]["username"] == guest
                    assert room.player == "Guest" and room.game["player_order"] == ["Guest", room.bot]
                    send(returned, "RequestResync")
                    assert [receive(returned, "StateUpdate")["state"] for _ in range(2)] == [view, prompt]
                    with connect(url, origin=origin, proxy=None) as duplicate:
                        send(duplicate, "Authenticate", username="Other", password=room.player_key)
                        assert not receive(duplicate, "AuthResult")["success"]
            assert bridge.starts.empty()
            room.ready.clear()
            bridge.host.send({"type": "EndGame", "game_id": game["game_id"]})
            assert room.ready.wait(5), "previous join cooldown left the bot unseated after a quick game"
        finally:
            bridge.close()


def test_hand_list_only_shortens_simple_actions_for_a_visible_card_in_your_hand():
    room = LocalRoom("Basilisk 4", human_deck="Burn")
    room.player = "Guest"
    room.game = {"game_id": "game"}
    cards = [{"id": "a", "visibility": "visible", "identity": {"name": "Mountain"}},
             {"id": "b", "visibility": "visible", "identity": {"name": "Lightning Bolt"}},
             {"id": "c", "visibility": "hidden"}]
    zones = [{"zone": "hand", "ownerId": "player-0", "cards": cards},
             {"zone": "hand", "ownerId": "player-1", "cards": [{**cards[0], "id": "d"}]}]
    room.replay["state"] = {"forPlayer": "player-0", "state": {"gameView": {"zones": zones}}}
    actions = [{"cardId": key, "type": "cast", "label": label} for key, label in
               [("a", "Play Mountain"), ("b", "Cast Lightning Bolt"), ("b", "Cast Lightning Bolt for an alternate cost"),
                ("c", "Cast Unknown"), ("d", "Play Mountain")]]
    prompt = {"input": {"type": "chooseAction", "actions": actions}}
    room._message(HOST_NAME, {"type": "BroadcastState", "target_player": "Guest",
                               "state": {"kind": "prompt", "prompt": prompt}})
    sent = room.replay["prompt"]["prompt"]["input"]["actions"]
    assert [a["label"] for a in sent] == ["Play", "Cast", "Cast Lightning Bolt for an alternate cost",
                                         "Cast Unknown", "Play Mountain"]


def test_immediate_rematch_uses_the_next_random_deck_during_publication(tmp_path, monkeypatch):
    from spellbench.human.manabrew import host

    # The player sees the result before the arena has finished publishing the
    # old run. Ask for the next deck in that exact interval.
    hub = Hub(opponent="bot")
    engine_decks = []
    lobby_decks = []
    bridge = SimpleNamespace(start=lambda: None, announce=lambda line: None, close=lambda: None,
                             next_start=lambda: {"human_pick": "Burn", "picked_name": "Burn"})

    def open_bridge(hub, *, bot_deck_for, **kwargs):
        bridge.pick = bot_deck_for
        lobby_decks.append(bridge.pick("Burn"))
        return bridge

    def run(doc, *, on_game, **kwargs):
        i = len(engine_decks)
        engine_decks.append(doc["decks"][1 - i]["catalog_id"])
        game_id = f"g-{i}"
        hub.game_start({"game_id": game_id, "seat": f"p{i}", "own_deck": {"name": "Burn"},
                        "opponent_deck": {"name": engine_decks[-1]}})
        try:
            on_game(SimpleNamespace(to_json=lambda: {"game_id": game_id, "classification": "natural",
                                                     "reason": "game_over", "outcome": "win", "winner": "p0"}))
        finally:
            if not i:
                lobby_decks.append(bridge.pick("Burn"))

    monkeypatch.setattr(host, "Bridge", open_bridge)
    monkeypatch.setattr(runner.TournamentConfig, "from_json", staticmethod(lambda doc: doc))
    monkeypatch.setattr(runner, "run_tournament", run)
    args = SimpleNamespace(decks="Burn", opponent_deck="random", games=2, relay_url="", relay_key="",
                           room_name="Game", allow_remote_relay=False, pace=0, opponent="bot",
                           full_priority=False, auto_graveyard_order=False)
    (tmp_path / "runs").mkdir()
    server = SimpleNamespace(shutdown=lambda: None)
    assert session.play_picked_games(args, {}, hub, server, threading.Event(), out=tmp_path,
                                     name="immediate", shown="bot") == 0
    assert len(set(engine_decks)) == 2 and lobby_decks == engine_decks
