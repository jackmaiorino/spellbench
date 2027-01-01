"""Exercise the real scheduler, receipt database and HTTP boundaries with private fixtures."""

from __future__ import annotations

import copy
import io
import json
import secrets
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from spellbench.practice.play import PracticeResult
from spellbench.practice.reports import Reports
from spellbench.practice.service import API, MAX_BODY, Application
from spellbench.practice.session import Limits, Plan, Practice, Refusal, address_group

KEY = "b" * 64
OTHER = "c" * 64
ADDRESS = "192.0.2.1"
START = dict(name="Quick Bot", version="v1", decks=[], opponents=["heuristic"], repeat=1, suite=False)
HELLO = '{"request_type":"hello"}'


def simulated(session, board, number, deck, secret):
    answer = session.send("turn", number, line=HELLO)
    return PracticeResult(number, deck, "won" if answer == "yes" else "lost", "", "private-game-digest")


def boards():
    decks = [SimpleNamespace(catalog_id=d) for d in ("Burn", "Elves", "Faeries")]
    config = SimpleNamespace(deck_pool=decks)
    return {name: SimpleNamespace(config=config, label=name) for name in ("heuristic", "random")}


@contextmanager
def running(tmp_path, *, reserved=lambda: False, play=simulated, **limits):
    reports = Reports(tmp_path / "posts.db", secrets.token_bytes(32))
    service = Practice(boards(), reports, play, limits=Limits(poll_s=0.25, **limits), reserved=reserved)
    try:
        yield Application(service, reports)
    finally:
        service.close()
        assert not service._worker.is_alive()


def step(service, seq=0, answer=None, *, key=KEY):
    deadline = time.monotonic() + 5
    while True:
        event = service.step(key, {"seq": seq, "answer": answer})
        if event["kind"] != "wait":
            return event
        assert time.monotonic() < deadline
        if event["ahead"]:
            time.sleep(0.02)


def test_start_retry_late_answer_and_whole_session(tmp_path):
    with running(tmp_path, pairs_per_day=1) as app:
        service = app.practice
        assert service.start(KEY, ADDRESS, START) == {"games": 2}
        assert service.start(KEY, ADDRESS, START) == {"games": 2}
        with pytest.raises(Refusal, match="cannot change"):
            service.start(KEY, ADDRESS, dict(START, version="new"))
        assert step(service) == {"kind": "turn", "line": HELLO, "game": 1, "seq": 1}
        with pytest.raises(Refusal, match="sequence"):
            step(service, 2, "jump")
        first = step(service, 1, "yes")
        assert first["kind"] == "result" and first["game"]["result"] == "won"
        assert step(service, 1, "no") == first
        with pytest.raises(Refusal, match="no answer"):
            step(service, 2, "yes")
        second = step(service, 2)
        assert second == {"kind": "turn", "line": HELLO, "game": 2, "seq": 3}
        assert step(service, 1, "yes") == second
        last = step(service, 3, "no")
        assert last["game"]["result"] == "lost"
        done = step(service, 4)
        assert step(service, 4) == done
        assert done["reason"] == "finished"
        report = done["receipt"]["report"]
        assert report["games"] == [first["game"], last["game"]]
        assert [g["seat"] for g in report["games"]] == ["p0", "p1"]
        assert "private-game-digest" not in json.dumps(done)
        assert ADDRESS not in json.dumps(done) and KEY not in json.dumps(done)
        assert app.reports.find(report["id"]) is None
        assert app.reports.recent() == []
        with pytest.raises(Refusal, match="daily"):
            service.start(OTHER, ADDRESS, START)


def test_select_every_matchup_then_repeat_without_partial_pairs(tmp_path):
    with running(tmp_path) as app:
        catalog = app.practice.catalog
        actions = dict(START, opponents=["random", "heuristic"], suite=True)
        plan = Plan.parse(actions, catalog)
        assert plan.pairs == (("random", "Burn"), ("random", "Elves"), ("random", "Faeries"),
                              ("heuristic", "Burn"), ("heuristic", "Elves"), ("heuristic", "Faeries"))
        plan = Plan.parse(dict(START, repeat=7), catalog)
        assert plan.pairs == (("heuristic", "Burn"),) * 7
        assert app.practice.start(KEY, ADDRESS, actions) == {"games": 12}


@pytest.mark.parametrize("options", [
    {"name": " "}, {"version": "\t"}, {"version": "a" * 65}, {"name": []}, {"repeat": True},
    {"repeat": 0}, {"repeat": 8}, {"suite": 1}, {"suite": True, "decks": ["Elves"]},
    {"decks": ["Spy"]}, {"decks": [None]}, {"opponents": []}, {"opponents": ["unknown"]},
    {"opponents": ["random", "random"]}, {"decks": ["Burn", "Burn"]}, {"suite": True, "repeat": 3},
    {"command": ["python"]}, {"seed": 1234}, {"games": [{"result": "won"}]}, {"official": True},
])
def test_plan_must_be_bounded_and_server_controlled(tmp_path, options):
    with running(tmp_path) as app, pytest.raises(Refusal):
        app.practice.start(KEY, ADDRESS, dict(START, **options))


def test_queue_cancellation_and_access_limits(tmp_path):
    with running(tmp_path, waiting=1, pairs_per_day=1) as app:
        service = app.practice
        service.start(KEY, ADDRESS, START)
        with pytest.raises(Refusal, match="already"):
            service.start(OTHER, "::ffff:" + ADDRESS, START)
        assert step(service)["game"] == 1
        service.start(OTHER, "192.0.2.2", START)
        assert service.step(OTHER, {"seq": 0, "answer": None}) == {"kind": "wait", "ahead": 1}
        with pytest.raises(Refusal, match="full"):
            service.start("d" * 64, "192.0.2.3", START)
        assert service.step(KEY, {}, cancel=True) == {"ok": True}
        assert step(service) == {"kind": "done", "reason": "closing", "receipt": None}
        assert step(service, key=OTHER)["game"] == 1
        assert app.reports.recent() == []
        with pytest.raises(Refusal, match="unknown"):
            service.step("e" * 64, {})
    assert address_group("2001:db8::100") == address_group("2001:db8::1")
    assert address_group("2001:db8::1") != address_group("2001:db8:1::1")


def test_lost_start_does_not_block_ready_players_or_consume_allowance(tmp_path):
    with running(tmp_path, pairs_per_day=1) as app:
        service = app.practice
        service.start(KEY, ADDRESS, START)
        service.start(OTHER, "192.0.2.2", START)
        assert step(service, key=OTHER)["game"] == 1
        service.step(KEY, {}, cancel=True)
        assert service.start("d" * 64, ADDRESS, START) == {"games": 2}


def test_a_start_repeated_after_it_expired_is_refused_at_once(tmp_path):
    with running(tmp_path) as app:
        service = app.practice
        assert service.start(KEY, ADDRESS, START) == service.start(KEY, ADDRESS, START) == {"games": 2}
        service._sessions[KEY].seen -= service._limits.connect_s + 1
        with pytest.raises(Refusal, match="expired") as refused:
            service.start(KEY, ADDRESS, START)
        assert refused.value.status == 410


@pytest.mark.parametrize("expired", ["time", "lost"])
def test_interruption_cannot_issue_a_receipt(tmp_path, expired):
    with running(tmp_path) as app:
        service = app.practice
        service.start(KEY, ADDRESS, START)
        assert step(service)["kind"] == "turn"
        session = service._sessions[KEY]
        with session._changed:
            if expired == "time":
                session.deadline = time.monotonic() - 1
            else:
                session.seen -= session.limits.gone_s + 1
        assert step(service, 1, "yes") == {"kind": "done", "reason": expired, "receipt": None}
        assert app.reports.recent() == []


def test_failed_game_worker_stops_session_without_logging_private_details(tmp_path, caplog):
    def fail(*args):
        raise RuntimeError("private-details")

    with running(tmp_path, play=fail) as app:
        app.practice.start(KEY, ADDRESS, START)
        assert step(app.practice) == {"kind": "done", "reason": "closing", "receipt": None}
        assert "private-details" not in caplog.text
        assert app.reports.recent() == []


def test_pause_refuses_new_sessions(tmp_path):
    with running(tmp_path, reserved=lambda: True) as app, pytest.raises(Refusal, match="paused") as error:
        app.practice.start(KEY, ADDRESS, START)
    assert error.value.status == 503


def request(app, path, data=None, *, method=None, key=KEY, **overrides):
    body = b"" if data is None else data if isinstance(data, bytes) else json.dumps(data).encode()
    env = {"PATH_INFO": path, "REQUEST_METHOD": method or ("GET" if data is None else "POST"),
           "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(body)), "wsgi.input": io.BytesIO(body),
           "REMOTE_ADDR": ADDRESS, "HTTP_AUTHORIZATION": "Bearer " + key, **overrides}
    result = []
    payload = b"".join(app(env, lambda status, headers: result.extend([int(status[:3]), dict(headers)])))
    status, headers = result
    assert headers["Cache-Control"] == "no-store"
    assert headers["X-Content-Type-Options"] == "nosniff"
    if env["REQUEST_METHOD"] != "HEAD":
        assert int(headers["Content-Length"]) == len(payload)
    return status, payload


def test_private_until_post_and_idempotent_public_url(tmp_path):
    with running(tmp_path) as app:
        practice = app.practice
        practice.start(KEY, ADDRESS, START)
        event = step(practice)
        while event["kind"] != "done":
            event = step(practice, event["seq"], "yes" if event["kind"] == "turn" else None)
        receipt = event["receipt"]
        report = receipt["report"]
        path = "/community/" + report["id"]
        assert request(app, path)[0] == 404
        assert report["name"].encode() not in request(app, "/community")[1]
        for change in ("rename", "trim", "edit"):
            altered = copy.deepcopy(receipt)
            if change == "rename":
                altered["report"]["name"] = "A different bot"
            elif change == "trim":
                altered["report"]["games"].pop()
            else:
                altered["report"]["games"][1]["result"] = "lost"
            assert request(app, API + "publish", altered)[0] == 400
        assert app.reports.recent() == []
        assert request(app, API + "publish", receipt, key="") == (200, json.dumps(
            {"path": path}, separators=(",", ":")).encode())
        assert request(app, API + "publish", receipt)[0] == 200
        for page in ("/community", path):
            status, body = request(app, page)
            assert status == 200 and b"Quick Bot" in body
            for value in [receipt["proof"], KEY, ADDRESS, "private-game-digest"]:
                assert value.encode() not in body
        reopened = Reports(tmp_path / "posts.db", secrets.token_bytes(32))
        assert reopened.find(report["id"]) == report
        assert reopened.recent() == [report]
        with pytest.raises(ValueError):
            reopened.publish(receipt)


def test_api_entry_points_and_proxy_boundary(tmp_path):
    with running(tmp_path) as app:
        status, page = request(app, "/")
        assert status == 200 and b"Quick pair" in page and b"official-entry.yml" in page
        assert request(app, "/planner.js")[0] == 200
        assert request(app, "/practice_client.py")[0] == 200
        assert request(app, "/community", method="HEAD") == (200, b"")
        assert json.loads(request(app, API + "catalog")[1]) == app.practice.catalog
        start = API + "start"
        assert request(app, start, START, key="")[0] == 401
        assert request(app, start, START, CONTENT_TYPE="text/plain")[0] == 415
        assert request(app, start, b'{"repeat":1,"repeat":2}')[0] == 400
        assert request(app, start, b"[]")[0] == 400
        assert request(app, start, b"x" * (MAX_BODY + 1))[0] == 413
        assert request(app, start, START)[0] == 200
        assert request(app, start, START, key=OTHER, HTTP_X_REAL_IP="192.0.2.9")[0] == 409
        app.behind_proxy = True
        assert request(app, start, START, key=OTHER)[0] == 400
        assert request(app, start, START, key=OTHER, HTTP_X_REAL_IP="192.0.2.9")[0] == 200
        assert request(app, API + "exchange", {"seq": 0, "answer": "bogus"})[0] == 400
        for answer in ("\n", "x" * 262144, 42):
            assert request(app, API + "exchange", {"seq": 0, "answer": answer})[0] == 400
        assert request(app, API + "cancel", {})[0] == 200
        assert request(app, API + "official", START)[0] == 404
