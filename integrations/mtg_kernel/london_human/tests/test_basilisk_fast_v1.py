"""A London bot's first decision, grouped question and handoff to the person's advisor."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import kernel_engine_london_human_v1 as engine  # noqa: E402
import kernel_flat_bot_london_human_v1 as bot  # noqa: E402
from spellbench.bot import Decision, GameStart  # noqa: E402
from test_bot_windows_v1 import Recorder, reset_value, send  # noqa: E402
from test_flat_bot_london_human_v1 import DB, TENSOR, make_bot  # noqa: E402
from test_planned_line_v1 import FirstNotPass  # noqa: E402

STATE = "7" * 64
CATALOG = {"schema": "spellbench-kernel-public-catalog/v1", "cards": {}, "catalog": [
    {"catalog_id": name, "name": name, "decklist": [{"name": land, "count": 60}]}
    for name, land in (("Faeries", "Island"), ("Burn", "Mountain"))]}


class Bridge(Recorder):
    def restart(self, *, fast):
        self.policy = fast

    def request(self, value):
        answer = super().request(value)
        kind = value["request_type"]
        if kind == "hello":
            answer["engine"]["card_pool_identity"] = f"pool/carddb-{DB}"
            return answer
        if kind == "reset":
            return self.view(0)
        if kind == "private_fast":
            step = value["expected_step"]
            return {"response_type": kind, "game_id": value["game_id"], "step": step,
                    "seat": self.policy["seat"], "model_state_sha256": STATE, "candidate_id": step,
                    "counters": {"questions": step + 1, "worlds": 1, "transitions": 30 + step,
                                 "switches": 0, "refusals": 0, "nonnatural": 0}}
        if kind == "step":
            return self.view(value["expected_step"] + 1)
        assert kind == "private_line"
        return {"response_type": "private_line_stop", "reason": "opponent_decision"}

    def view(self, step):
        seat = self.policy["seat"]
        if step == 0:
            semantics = [{"kind": "london_mulligan", "mulligan": mull, "mulligan_count": 0} for mull in (False, True)]
        elif step == 1:
            semantics = [{"kind": "order_triggers", "order": order, "pending_sources": [None, None]}
                         for order in ([0, 1], [1, 0])]
        else:
            seat = "p0" if seat == "p1" else "p1"
            semantics = [{"kind": "pass"}]
        raw = {"acting_player": seat, "own_hand": [{}] * 7, "projection": {"engine_context": {}}}
        return engine.alias_flat({"response_type": "decision", "step": step,
            "candidates": [{"semantic": item} for item in semantics],
            "group": {"substep_index": 0, "substep_count": 1},
            "extensions": {"x_kernel_v5": {"observation_json": json.dumps(raw)},
                "x_kernel_v2_support": {"graveyard_order": "settled",
                                        "london": {"phase": "announce", "mulligans_taken": [0, 0]}},
                engine.FLAT: {"schema": bot.EXTENSION_SCHEMA, "feature_contract_digest": bot.FEATURE_CONTRACT_DIGEST,
                              "feature_encoding_digest": bot.FEATURE_ENCODING_DIGEST, "card_db_hash": DB,
                              "tensor": TENSOR, "row_candidate_ids": list(range(len(semantics)))}}})


@pytest.fixture
def game(monkeypatch, tmp_path):
    monkeypatch.setattr(engine.LondonHumanProjection, "project",
                        lambda self, raw, *_, **__: {"viewer": self.seat(raw["acting_player"])})
    return engine.KernelEngine(Bridge(), CATALOG, engine_windows_seat="p0", auto_graveyard_order=True,
                               action_windows_seat="p1", native_seat="p1", native_log=tmp_path / "native.jsonl",
                               line_seat="p0", line_scorer=FirstNotPass(),
                               fast=engine.FastPolicy(tmp_path / "model.json", STATE))


def start(game, first="p0"):
    reset = reset_value(CATALOG, 42, first=first)
    reset["rules"]["extensions"] = [engine.FLAT, engine.LINE]
    response = send(game, reset)
    assert send(game, reset) == response  # retry never searches again
    return response


def player(game, logs=None):
    agent = bot.KernelFlatBot(None, seed=1, decision_log=logs, name="Basilisk 3", version="v",
                              basilisk_fast=True, expect_model_state=STATE)
    agent.on_game_start(GameStart.from_request({"seat": "p1", "game_id": game.game, "engine": game.hello["engine"]}))
    return agent


@pytest.mark.parametrize("first,native", [("p0", "p1"), ("p1", "p0")])
def test_live_choices_are_mapped_once_and_never_reach_the_advisor(game, first, native, tmp_path, monkeypatch):
    monkeypatch.setattr(engine.secrets, "randbits", lambda bits: (1 << bits) - 1)
    response = start(game, first)
    assert game.peer.policy == {"seat": native, "scorer_config": str(game.fast.config),
                                "model_state_sha256": STATE, "seed": (1 << 64) - 1}
    [reset] = [req for req in game.peer.requests if req["request_type"] == "reset"]
    assert reset["trainer_choice_seats"] == [native] and reset["auto_graveyard_order"]
    assert reset["priority_windows"][int(native[1])] == "action-windows-v1"
    assert reset["engine_window_seats"] == ["p0" if native == "p1" else "p1"]
    sd = response["seat_decision"]
    agent = player(game, tmp_path)
    try:
        chosen = agent.choose(Decision.from_request({"game_id": game.game, "decision": sd}))
    finally:
        agent.close()
    assert chosen == 1 and sd["candidates"][chosen]["semantic"]["keep"]
    assert engine.LINE not in sd["extensions"] and "counters" not in json.dumps(sd)

    def answer(candidate, serial):
        return send(game, {"request_type": "step", "game_id": game.game, "expected_step": 0,
                           "selection": {"candidate_id": candidate, "semantic_echo": sd["candidates"][candidate]["semantic"]}},
                    serial)

    assert answer(0, 2)["response_type"] == "error"
    human = answer(chosen, 3)["seat_decision"]
    assert human["acting_seat"] == "p0" and bot.FAST_CHOICE not in json.dumps(human) and STATE not in json.dumps(human)
    assert game.line_scorer.reads == 1 and human["extensions"][engine.LINE]["steps"] == [{"kind": "pass"}]
    assert [r["request_type"] for r in game.peer.requests][-5:] == [
        "private_fast", "step", "private_fast", "step", "private_line"]
    assert [r["selection"]["candidate_id"] for r in game.peer.requests if r["request_type"] == "step"] == [0, 1]
    _, ordinary, grouped = [json.loads(row) for row in game.native_log.read_text().splitlines()]
    assert ordinary["group"] == "ordinary" and ordinary["candidate_id"] == 0
    assert grouped["group"] == "trigger_order" and grouped["counters"]["transitions"] == 31
    header, logged = [json.loads(row) for row in (tmp_path / f"{game.game}.p1.jsonl").read_text().splitlines()]
    assert header["selection"] == bot.FAST_CHOICE and logged["candidate_id"] == chosen and logged["selected_row"] == 0


@pytest.mark.parametrize("first,native", [("p0", "p1"), ("p1", "p0")])
def test_branching_activates_on_scheduled_reset_and_charges_grouped_choices(game, first, native, tmp_path):
    clock = engine.match_clock.MatchClock.create(tmp_path / "match.sqlite", bank_ms=1_500_000)
    try:
        live = "botwin-42"
        clock.start_game(live)
        game.peer.child = Mock()
        game.fast = game.fast._replace(clock=clock, live_game=live, branching=True)
        preflight = reset_value(CATALOG, 41, first=native)
        preflight["rules"]["extensions"] = [engine.FLAT, engine.LINE]
        preflight["max_steps"] = 1
        sd = send(game, preflight, 21)["seat_decision"]
        assert "branching" not in game.peer.policy and game.peer.policy["seat"] != native
        candidate = sd["extensions"][engine.FLAT][bot.FAST_CHOICE]["candidate_id"]
        send(game, {"request_type": "step", "game_id": game.game, "expected_step": 0,
                    "selection": {"candidate_id": candidate, "semantic_echo": sd["candidates"][candidate]["semantic"]}}, 22)
        assert game.pending is None
        assert engine.match_clock.snapshot(clock.path)["bot_ms"] == 1_500_000

        sd = start(game, first)["seat_decision"]
        assert game.peer.policy["seat"] == native and game.peer.policy["branching"] is True
        assert "deep" not in game.peer.policy
        chosen = sd["extensions"][engine.FLAT][bot.FAST_CHOICE]["candidate_id"]
        step = {"request_type": "step", "game_id": live, "expected_step": 0,
                "selection": {"candidate_id": chosen, "semantic_echo": sd["candidates"][chosen]["semantic"]}}
        human = send(game, step, 2)
        assert send(game, step, 2) == human and human["seat_decision"]["acting_seat"] == "p0"
        questions = [r for r in game.peer.requests if r["request_type"] == "private_fast"]
        warmup = [r for r in questions if r["game_id"] != live]
        assert warmup and all("search_budget_ms" not in r for r in warmup)
        actual = [r for r in questions if r["game_id"] == live]
        assert [r["expected_step"] for r in actual] == [0, 1]
        assert 600_000 < actual[1]["search_budget_ms"] <= actual[0]["search_budget_ms"] == 640_000
        assert engine.match_clock.snapshot(clock.path)["active"] is None
        game.peer.child.kill.assert_not_called()
    finally:
        clock.close()


@pytest.mark.parametrize("total", [2, 3])  # Fireblast and Dread Return
def test_fast_keeps_a_forced_sacrifice_group_native(game, monkeypatch, total):
    view = game.peer.view
    convert = engine.ordinary_semantic

    def payment(step):
        if step == total - 1:  # the trainer pays the last sacrifice without asking
            response = view(2)
            response["step"] = step
            return response
        response = view(0)
        response["step"] = step
        response["candidates"] = [{"semantic": {"kind": "choose_cost_target", "cost_kind": "sacrifice",
            "candidate": i, "minimum": total, "maximum": total, "selected_count": step}}
            for i in range(total - step)]
        response["extensions"][engine.FLAT]["row_candidate_ids"] = list(range(total - step))
        return response

    monkeypatch.setattr(game.peer, "view", payment)
    monkeypatch.setattr(engine, "ordinary_semantic", lambda item, *a, **kw:
                        item if item["kind"] == "choose_cost_target" else convert(item, *a, **kw))
    human = start(game)["seat_decision"]
    assert human["acting_seat"] == "p0" and "private_fast" not in json.dumps(human)
    assert human["group"] == {"group_id": 0, "substep_index": 0, "substep_count": 1}
    log = [json.loads(line) for line in game.native_log.read_text().splitlines()]
    assert [item["rows"] for item in log if item.get("group") == "sacrifice"] == list(range(total, 1, -1))


def test_bot_requires_both_opt_in_and_a_bound_choice(game):
    sd = start(game)["seat_decision"]
    decision = Decision.from_request({"game_id": game.game, "decision": sd})
    plain, scorer = make_bot()
    with pytest.raises(bot.BotError, match="unexpected Fast"):
        plain.choose(decision)
    assert not scorer.requests
    agent = player(game)
    extension = decision.extensions[engine.FLAT]
    correct = extension.pop(bot.FAST_CHOICE)
    with pytest.raises(bot.BotError, match="Fast choice"):
        agent.choose(decision)
    for field, invalid in [("game_id", "wrong"), ("seat", "p0"), ("seat_step", False), ("seat_step", 1),
                           ("model_state_sha256", "0" * 64), ("candidate_id", True), ("candidate_id", 2)]:
        extension[bot.FAST_CHOICE] = {**correct, field: invalid}
        with pytest.raises(bot.BotError, match="Fast choice"):
            agent.choose(decision)


@pytest.mark.parametrize("field,bad", [("response_type", "error"), ("seat", "p0"), ("step", False), ("step", 1),
                                        ("game_id", "other"), ("model_state_sha256", "0" * 64),
                                        ("candidate_id", True), ("candidate_id", 2), ("counters", {})])
def test_invalid_bridge_response_halts_before_any_selection(game, field, bad):
    request = game.peer.request

    def corrupt(value):
        response = request(value)
        if value["request_type"] == "private_fast":
            response[field] = bad
        return response

    game.peer.request = corrupt
    assert start(game)["outcome"] == "halted"
    assert all(r["request_type"] != "step" for r in game.peer.requests)


def test_only_the_opted_in_child_gets_the_policy(monkeypatch):
    monkeypatch.setenv(engine.FAST_ENV, "ambient")
    monkeypatch.setenv("MTG_V4_SEARCH_FAILURE_STATE", "operator-debug")
    monkeypatch.setenv("MTG_V4_SEARCH_BOUNDARY_FAILURE_STATE", "boundary-debug")
    spawn = Mock()
    monkeypatch.setattr(engine.subprocess, "Popen", spawn)
    peer = engine.NativePeer("bridge")
    assert engine.FAST_ENV not in spawn.call_args.kwargs["env"]
    peer.restart(fast={"seat": "p0"})
    assert json.loads(spawn.call_args.kwargs["env"][engine.FAST_ENV]) == {"seat": "p0"}
    assert "MTG_V4_SEARCH_FAILURE_STATE" not in spawn.call_args.kwargs["env"]
    assert "MTG_V4_SEARCH_BOUNDARY_FAILURE_STATE" not in spawn.call_args.kwargs["env"]
    assert os.environ[engine.FAST_ENV] == "ambient"


def test_fast_cli_requires_a_pinned_model_and_never_spawns_a_second_scorer(monkeypatch, tmp_path):
    command = ["--name", "Basilisk 4", "--version", "v", "--scorer", "scorer", "--config", "model.json"]
    assert not bot.build_parser().parse_args(command).basilisk_fast
    command += ["--basilisk-fast"]
    monkeypatch.setattr(bot, "serve", Mock(return_value=0))
    monkeypatch.setattr(bot, "ScorerProcess", Mock(side_effect=AssertionError("second scorer")))
    assert bot.main(command) == 1
    assert bot.main([*command, "--expect-model-state", STATE]) == 0
    assert bot.main([*command, "--expect-model-state", STATE, "--allow-numeric-v4-fill"]) == 1

    model = tmp_path / "model.json"
    model.touch()
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps(CATALOG), encoding="utf-8")
    argv = ["engine", "--bridge", "bridge", "--catalog", str(catalog), "--basilisk-fast",
            "--native-seat", "p1", "--native-scorer", json.dumps(["scorer", "--config", str(model)]),
            "--engine-windows-seat", "p0", "--auto-graveyard-order", "--action-windows-seat", "p1"]
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit):
        engine.main()
    argv.extend(["--native-expect-model-state", STATE])
    peer = Bridge()
    peer.close = Mock()
    monkeypatch.setattr(engine, "NativePeer", lambda _: peer)
    monkeypatch.setattr(engine.wire, "read_line", lambda _: None)
    assert engine.main() == 0
    peer.close.assert_called_once()
