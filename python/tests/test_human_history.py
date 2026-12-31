"""Portable Eval history keeps review context within the human seat's view."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from zipfile import ZipFile

import pytest

from spellbench.human import history as history_module
from spellbench.human.history import SCHEMA, History
from spellbench.human.server import Hub


def start(history, **changes):
    values = {"mode": "evaluation", "model": "Basilisk 2", "model_sha256": "c" * 64, "play_policy": "sampled",
              "search_mode": "none", "human_deck": "Burn", "opponent_deck": "Burn", "human_seat": "p0",
              "settings": {"board_id": "pauper-ladder-v3", "engine_revision": "a" * 40, "bundle_sha256": "b" * 64,
                           "bundle_version": "v1.0", "priority": "benchmark", "engine_autopay": True,
                           "opponent_deck_rule": "mirror", "bank_minutes": 30}}
    return history.start(**{**values, **changes})


def card(card_name, object_id, owner="p0", zone="hand", **changes):
    return {"card_name": card_name, "object_id": object_id, "owner_seat": owner,
            "controller_seat": owner, "zone": zone, **changes}


def decision(hidden="Chain Lightning"):
    bolt = card("Lightning Bolt", "human-bolt")
    secret = card(hidden, "opponent-unrevealed", owner="p1")
    return {
        "acting_seat": "p0", "seat_step": 0, "username": "WINDOWS-ACCOUNT",
        "context": {"kind": "priority", "text": "C:/Users/PRIVATE/PATH", "source": None},
        "group": {"group_id": 0, "substep_index": 0, "substep_count": 1},
        "observation": {
            "viewer": "p0", "active_seat": "p0", "priority_seat": "p0", "turn": 1, "phase_step": "precombat_main",
            "players": [
                {"seat": "p0", "name": "WINDOWS-ACCOUNT", "life": 20, "hand_count": 1, "library_count": 51,
                 "hand": [bolt], "battlefield": [card("Mountain", "mountain", zone="battlefield",
                                                     permanent={"tapped": True}, characteristics={"types": ["land"]})]},
                {"seat": "p1", "hand_count": 2, "hand": [secret], "library_count": 52,
                 "library": [card("Fireblast", "opponent-library", owner="p1", zone="library")]},
            ],
            "known": [card("Lava Dart", "revealed-lava-dart", owner="p1")],
            "stack": [card("Lava Dart", "stack-lava-dart", owner="p1", zone="stack", stack_kind="spell",
                           targets=[{"player": "p0"}], text="SECRET PLAN AND TOKEN")],
        },
        "candidates": [
            {"candidate_id": 0, "semantic": {"kind": "pass"}, "display_text": "SECRET PLAN AND TOKEN"},
            {"candidate_id": 2, "semantic": {"kind": "cast_spell", "source": bolt, "method": "normal"}},
        ],
        "extensions": {"x_kernel_flat_v4": "SECRET PLAN AND TOKEN", "x_public_history_v1": {
            "schema": "x_public_history_v1",
            "events": [
                {"kind": "draw", "seat": "p0", "card": bolt},
                {"kind": "draw", "seat": "p1", "card": secret},
                {"kind": "zone_move", "owner_seat": "p1", "card": secret, "from": {"zone": "hand"},
                 "to": {"zone": "library", "position_from_top": 13}},
                {"kind": "zone_move", "owner_seat": "p1", "card": card("Lava Dart", "stack-lava-dart", "p1", "stack"),
                 "from": {"zone": "hand"}, "to": {"zone": "stack"}},
            ],
        }},
    }


def lines(archive, path):
    return [json.loads(line) for line in archive.read(path).splitlines()]


def test_unrecognized_payment_policy_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="Invalid payment_policy"):
        start(History(tmp_path), settings={"payment_policy": "unknown"})


def test_exports_eval_outcomes_and_closed_attempts_without_live_or_practice_games(tmp_path):
    history = History(tmp_path)
    won = start(history)
    draw = start(history)
    quit_game = start(history)
    disconnect = start(history)
    timeout = start(history)
    dropped = start(history)
    live = start(history)
    practice = start(history, mode="practice")
    history.record(won, decision(), candidate_id=2, how="human", elapsed_ms=210, presented=True)
    history.record(won, decision(), candidate_id=2, how="human", elapsed_ms=210, presented=True)
    history.finish(won, classification="natural", reason="game_over", winner="p0")
    history.finish(draw, classification="natural", reason="mandatory_loop", winner=None)
    history.record(quit_game, decision(), candidate_id=2, how="human", elapsed_ms=32, presented=True)
    history.finish(quit_game, classification="forfeit", reason="conceded", winner="p1")
    history.finish(disconnect, classification="forfeit", reason="connection_lost", winner="p1")
    history.finish(timeout, classification="forfeit", reason="forfeit:timeout", winner="p1")
    history.finish(practice, classification="natural", reason="game_over", winner="p1")
    history.interrupt(dropped, reason="launcher_closed")

    assert history.summary() == {
        "evaluation": {"completed": 2, "wins": 1, "losses": 0, "draws": 1, "attempts": 7, "in_progress": 1},
        "practice": {"completed": 1, "wins": 0, "losses": 1, "draws": 0, "attempts": 1, "in_progress": 0},
    }
    assert history.recent(1)[0]["id"] == practice
    path = history.export(tmp_path / "Share.zip")
    with ZipFile(path) as archive:
        manifest, = lines(archive, "manifest.json")
        assert manifest["schema"] == SCHEMA
        assert set(manifest["completed_games"]) == {won, draw}
        assert manifest["closed_attempts"] == 4
        assert manifest["conceded_games"] == [quit_game]
        quit_row, prior = lines(archive, f"concessions/{quit_game}.jsonl")
        assert quit_row["reason"] == "conceded" and prior["candidate_id"] == 2
        for member in archive.infolist():
            assert member.date_time == (1980, 1, 1, 0, 0, 0)
            contents = archive.read(member)
            assert all(value.encode() not in contents for value in (live, practice, "started_at"))
        games = {row["id"]: row for row in lines(archive, "attempts.jsonl")}
        assert all(row["result"] is None and row["status"] == "closed" for row in games.values())
        assert games[quit_game]["reason"] == "conceded"
        assert games[quit_game]["winner"] == "p1"
        assert games[disconnect]["reason"] == "connection_lost"
        assert games[timeout]["reason"] == "forfeit:timeout"
        assert games[dropped]["reason"] == "launcher_closed"
        game, frame = lines(archive, f"games/{won}.jsonl")
        assert "payment_policy" not in game["settings"]  # Historical games retain their original settings.
        assert game["analysis"]["answered_decisions"]["human"] == 1
        assert game["analysis"]["snapshot_status"] == "complete"
        assert game["settings"]["advisor"] is False
        assert game["model_sha256"] == "c" * 64
        assert game["result"] == "win"
        assert frame["candidate_id"] == 2 and frame["how"] == "human" and frame["elapsed_ms"] == 210
        assert frame["presented"] is True
        assert [action["label"] for action in frame["candidates"]] == ["Pass", "Cast Lightning Bolt"]
        assert frame["board"]["players"][0]["hand"][0]["card_name"] == "Lightning Bolt"
        assert "hand" not in frame["board"]["players"][1] and frame["board"]["players"][1]["hand_count"] == 2
        assert frame["board"]["known"][0]["card_name"] == "Lava Dart"
    with ZipFile(History(tmp_path).export(tmp_path / "ShareAgain.zip")) as archive:
        assert lines(archive, "manifest.json")[0]["player_id"] == manifest["player_id"]


def test_the_export_tells_games_in_the_protocols_terms_from_older_ones(tmp_path):
    history = History(tmp_path)
    games = []
    for _ in range(2):
        attempt = start(history)
        history.record(attempt, decision(), candidate_id=2, how="human", elapsed_ms=1)
        history.finish(attempt, classification="natural", reason="game_over", winner="p0")
        games.append(attempt)
    path = history.games / f"{games[1]}.json"  # a game saved before boards had a format number
    row = json.loads(path.read_bytes())
    del row["board_format"]
    path.write_text(json.dumps(row), encoding="utf-8")
    with ZipFile(history.export(tmp_path / "Share.zip")) as archive:
        new, older = (lines(archive, f"games/{attempt}.jsonl")[0] for attempt in games)
    assert new["board_format"] == 2 and "board_format" not in older


def test_exported_frames_only_depend_on_visible_knowledge(tmp_path):
    history = History(tmp_path)
    attempts = []
    for hidden in ("Chain Lightning", "Fireblast"):
        attempt = start(history)
        history.record(attempt, decision(hidden), candidate_id=0, how="auto_pass", elapsed_ms=0)
        history.finish(attempt, classification="natural", reason="game_over", winner="p0")
        attempts.append(attempt)
    with ZipFile(history.export(tmp_path / "Share.zip")) as archive:
        game_files = [archive.read(f"games/{attempt}.jsonl").splitlines() for attempt in attempts]
    assert game_files[0][1:] == game_files[1][1:]
    frame, = game_files[0][1:]
    assert all(secret not in frame for secret in (
        b"Chain Lightning", b"Fireblast", b"opponent-unrevealed", b"opponent-library", b"username",
        b"WINDOWS-ACCOUNT", b"PRIVATE/PATH", b"SECRET PLAN AND TOKEN", b"x_kernel_flat_v4", b"human-bolt",
    ))
    projected = json.loads(frame)
    assert projected["how"] == "auto_pass"
    own_draw, other_draw, private_move, visible_move = projected["events"]
    assert own_draw["card"]["card_name"] == "Lightning Bolt"
    assert other_draw["card"] is None
    assert private_move["card"] is None and private_move["to"] == {"zone": "library"}
    assert visible_move["card"]["card_name"] == "Lava Dart"


def test_idle_process_recovers_interrupted_attempt_without_reading_its_frames(tmp_path):
    child = History(tmp_path)
    attempt = start(child)
    child.record(attempt, decision(), candidate_id=2, how="human", elapsed_ms=210)
    assert child.recover_interrupted() == 0
    restarted = History(tmp_path)
    assert restarted.recover_interrupted() == 1
    assert restarted.recover_interrupted() == 0
    with ZipFile(restarted.export(tmp_path / "Share.zip")) as archive:
        record, = lines(archive, "attempts.jsonl")
        assert record["id"] == attempt and record["reason"] == "interrupted"
        assert set(archive.namelist()) == {"manifest.json", "attempts.jsonl"}


def test_initial_concurrent_exports_share_one_anonymous_player_id(tmp_path, monkeypatch):
    wait = Barrier(2)
    write = history_module._write_json

    def racing_write(path, value, **kwargs):
        if path.name == ".player-id":
            wait.wait(timeout=5)
        write(path, value, **kwargs)

    def export(number):
        path = History(tmp_path).export(tmp_path / f"{number}.zip")
        with ZipFile(path) as archive:
            return lines(archive, "manifest.json")[0]["player_id"]

    monkeypatch.setattr(history_module, "_write_json", racing_write)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(export, range(2))
    assert first == second


def test_history_rejects_private_settings_and_invalid_endings(tmp_path):
    history = History(tmp_path)
    with pytest.raises(ValueError, match="Unknown history setting"):
        start(history, settings={"note": "private"})
    with pytest.raises(ValueError, match="without the advisor"):
        start(history, settings={"advisor": True})
    with pytest.raises(ValueError, match="model metadata"):
        start(history, play_policy="argmax", search_mode="fast")
    attempt = start(history, model="Basilisk 4", search_mode="fast")
    with pytest.raises(ValueError, match="adjudicated winner"):
        history.finish(attempt, classification="forfeit", reason="conceded", winner=None)
    history.finish(attempt, classification="halted", reason="error on C:/Users/PRIVATE/PATH", winner=None)
    with ZipFile(history.export(tmp_path / "Share.zip")) as archive:
        contents = archive.read("attempts.jsonl")
    assert b"PRIVATE/PATH" not in contents and json.loads(contents)["reason"] == "halted"


def test_capture_refuses_opposing_seat_and_limits_partial_history(tmp_path, monkeypatch):
    history = History(tmp_path)
    wrong_view = start(history)
    first = decision()
    history.record(wrong_view, {**first, "acting_seat": "p1"}, candidate_id=2, how="human", elapsed_ms=0)
    history.finish(wrong_view, classification="natural", reason="game_over", winner="p0")

    long_game = start(history)
    history.record(long_game, first, candidate_id=2, how="human", elapsed_ms=0)
    monkeypatch.setattr(history_module, "CAPTURE_LIMIT", 1)
    history.record(long_game, {**first, "seat_step": 1}, candidate_id=2, how="human", elapsed_ms=0)
    history.finish(long_game, classification="natural", reason="game_over", winner="p0")
    with ZipFile(history.export(tmp_path / "Share.zip")) as archive:
        game, = lines(archive, f"games/{wrong_view}.jsonl")
        assert game["analysis"]["snapshot_status"] == "unavailable"
        game, frame = lines(archive, f"games/{long_game}.jsonl")
        assert game["analysis"]["snapshot_status"] == "partial" and frame["seat_step"] == 0


def test_mana_countdown_pass_cannot_be_attributed_to_a_human_click(tmp_path):
    history = History(tmp_path)
    attempt = start(history, settings={"priority": "full", "client_autopass": True})
    raw = decision()
    raw["candidates"][1]["semantic"] = {
        "kind": "activate_mana_ability", "source": card("Mountain", "mountain", zone="battlefield"),
        "ability_index": 0, "mana_choice": "R", "cost_target": None,
    }
    history.record(attempt, raw, candidate_id=0, how="human", elapsed_ms=3100, presented=True)
    history.finish(attempt, classification="natural", reason="game_over", winner="p0")
    with ZipFile(history.export(tmp_path / "Share.zip")) as archive:
        _, frame = lines(archive, f"games/{attempt}.jsonl")
    assert frame["how"] == "human" and frame["client_autopass_possible"] is True


def test_hub_captures_only_when_attached_to_current_evaluation_game(tmp_path):
    history = History(tmp_path)
    attempt = start(history)
    with pytest.raises(ValueError, match="history is disabled"):
        Hub().start_evaluation_history(history, attempt)
    hub = Hub(evaluation_history=True)
    hub.start_evaluation_history(history, attempt)
    hub.game_start({"game_id": "g-1", "seat": "p0", "own_deck": {"name": "Burn"}})
    raw = decision()
    raw["candidates"] = raw["candidates"][:1]
    assert hub.choose({"game_id": "g-1", "decision": raw}) == 0
    hub.game_end({"game_id": "g-1", "terminal": {"winner": "p0", "classification": "natural", "reason": "game_over"}})
    history.finish(attempt, classification="natural", reason="game_over", winner="p0")
    with ZipFile(history.export(tmp_path / "Share.zip")) as archive:
        _, frame = lines(archive, f"games/{attempt}.jsonl")
    assert frame["how"] == "single" and frame["presented"] is False
