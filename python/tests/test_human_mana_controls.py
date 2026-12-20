"""Real Manabrew prompts for mana choices, including Saruli Caretaker and Sagu Wildling."""

from __future__ import annotations

from zipfile import ZipFile

import pytest

from spellbench.human import match_clock
from spellbench.human.history import History
from spellbench.human.manabrew import prompts
from spellbench.human.server import Hub
from test_human_flow import SEATS
from test_human_history import lines, start
from test_human_pass_to_end import bridge_for, full_hub
from test_human_stops import ME, PASS, decision, ref


def permanent(key, name, *types):
    return {**ref(key, name), "characteristics": {"types": list(types)}}


def mana(card, color="G", partner=None):
    return {"kind": "activate_mana_ability", "source": card, "ability_index": 0, "mana_choice": color,
            "cost_target": {"object": partner} if partner else None}


def priority(cards, actions):
    raw = decision([PASS, *actions])
    raw["observation"]["players"][0]["battlefield"] = cards
    return raw


def spy():
    saruli = permanent("saruli", "Saruli Caretaker", "creature")
    a = permanent("wall-a", "Wall of Roots", "creature")
    b = {**permanent("wall-b", "Wall of Roots", "creature"), "permanent": {"summoning_sick": True}}
    tapped = {**permanent("wall-c", "Wall of Roots", "creature"), "permanent": {"tapped": True}}
    forest = permanent("forest", "Forest", "land")
    # Two identically named creatures. The engine permits both, including the summoning-sick one.
    raw = priority([saruli, a, b, tapped, forest],
                   [mana(forest), *(mana(saruli, color, target) for target in (a, b) for color in "WUBRG")])
    raw["candidates"].reverse()
    return raw


def push(hub, raw):
    bridge, sent = bridge_for(hub)
    with hub.cond:
        hub._begin(raw, {})
    assert hub.pending
    bridge._push(hub.state())
    return bridge, sent


def prompt(sent):
    return next(m["state"]["prompt"] for m in reversed(sent) if m.get("state", {}).get("kind") == "prompt")


def respond(bridge, p, **output):
    bridge._on_response("human", {"kind": "response", "fromPlayer": "player-0", "promptId": p["promptId"],
                                  "action": {"type": p["input"]["type"], "output": output}})


@pytest.mark.parametrize("name,types", [("Saruli Caretaker", ["creature"]), ("Wall of Roots", ["creature"]),
                                        ("Lotus Petal", ["artifact"]), ("Tinder Wall", ["creature"]),
                                        ("Forest", ["creature", "land"]), ("Unknown", [])])
@pytest.mark.parametrize("full_priority", [False, True])
def test_nonland_mana_stops_but_lands_keep_the_stock_countdown(name, types, full_priority):
    hub = Hub(real_action_stops=True, full_priority=full_priority, client_autopass=full_priority,
              stop_nonland_mana=True)
    hub.game_start({"game_id": "g-1", "seat": ME})
    land, other = permanent("f", "Forest", "land"), permanent("source", name, *types)
    raw = priority([land, other], [mana(land), mana(other)])
    bridge, sent = push(hub, raw)
    p = prompt(sent)
    assert p["input"]["type"] == "chooseAction"
    first, second = p["input"]["actions"]
    assert first["isManaAbility"] and first["producedMana"] == [{"color": "G", "amount": 1}]
    assert second["type"] == "activateAbility" and not second["isManaAbility"] and second["cardId"] == "source"
    respond(bridge, p, type="act", actionId=second["id"])
    assert hub.answer == 2 and raw["candidates"][2]["semantic"]["kind"] == "activate_mana_ability"


def test_saruli_color_then_creature_pays_only_once_and_cancel_preserves_the_clock(tmp_path, monkeypatch):
    now = 0
    monkeypatch.setattr(match_clock.time, "monotonic_ns", lambda: now)
    hub = full_hub()
    path = tmp_path / "match.sqlite"
    hub.match_clock = match_clock.MatchClock.create(path, 25_000)
    hub.match_clock.start_game("g-1")
    hub.set_autopass(True)
    raw = spy()
    try:
        bridge, sent = push(hub, raw)
        original = prompt(sent)
        assert match_clock.snapshot(path)["active"] == "human"
        actions = [a for a in original["input"]["actions"] if a["cardId"] == "saruli"]
        [caretaker] = actions
        assert not caretaker["isManaAbility"]
        # Quit the payment, then choose another color. Neither click settles the priority.
        now += 2_000 * match_clock.MS
        respond(bridge, original, type="act", actionId=caretaker["id"])
        colors = prompt(sent)
        assert colors["input"]["type"] == "chooseColor" and colors["input"]["validColors"] == list("WUBRG")
        assert colors["input"]["amount"] == 1 and not colors["input"]["repeatAllowed"]
        for invalid in ({}, {"G": True}, {"G": 2}, {"C": 1}, {"G": 1, "B": 1}):
            respond(bridge, colors, type="colorDecision", chosenColors=invalid)
            assert sent[-1]["state"]["kind"] == "error" and hub.answer is None
        respond(bridge, colors, type="colorDecision", chosenColors={"G": 1})
        picking = prompt(sent)
        assert hub.answer is None and picking["promptId"] != original["promptId"]
        assert picking["input"]["cancellable"] and "green mana" in picking["input"]["presentation"]["title"]
        assert {card["id"] for card in picking["input"]["candidates"]} == {"wall-a", "wall-b"}
        now += 1_000 * match_clock.MS
        respond(bridge, picking, type="cancel")
        reopened = prompt(sent)
        assert hub.answer is None and reopened["input"] == original["input"]
        assert len({p["promptId"] for p in (original, picking, reopened)}) == 3
        respond(bridge, picking, type="boardTargets", chosen=[{"kind": "card", "id": "wall-a"}])
        assert sent[-1]["state"]["error"]["code"] == "stalePrompt" and hub.answer is None
        respond(bridge, reopened, type="act", actionId=caretaker["id"])
        fresh = prompt(sent)
        respond(bridge, colors, type="colorDecision", chosenColors={"G": 1})
        assert sent[-1]["state"]["error"]["code"] == "stalePrompt" and hub.answer is None
        respond(bridge, fresh, type="colorDecision", chosenColors={"U": 1})
        current = prompt(sent)
        assert "blue mana" in current["input"]["presentation"]["title"]
        for ids in [[], ["wall-c"], ["saruli"], ["wall-a", "wall-b"]]:
            respond(bridge, current, type="boardTargets", chosen=[{"kind": "card", "id": i} for i in ids])
            assert sent[-1]["state"]["error"]["code"] == "unknownActionId" and hub.answer is None
        now += 2_000 * match_clock.MS
        hub.set_autopass(False)
        hub.set_autopass(True)
        respond(bridge, current, type="boardTargets", chosen=[{"kind": "card", "id": "wall-a"}])
        final = next(c["semantic"] for c in raw["candidates"] if c["candidate_id"] == hub.answer)
        assert final["mana_choice"] == "U" and final["cost_target"]["object"]["object_id"] == "wall-a"
        assert match_clock.snapshot(path)["human_ms"] == 20_000
        assert match_clock.snapshot(path)["active"] is None
        respond(bridge, current, type="boardTargets", chosen=[{"kind": "card", "id": "wall-b"}])
        assert sent[-1]["state"]["error"]["code"] == "stalePrompt"
        assert hub.answer == next(c["candidate_id"] for c in raw["candidates"] if c["semantic"] == final)
    finally:
        hub.match_clock.close()


@pytest.mark.parametrize("timed", [False, True])
@pytest.mark.parametrize("autopass,through,held", [(True, False, False), (False, False, True), (True, True, True)])
def test_stock_land_countdown_cannot_carry_a_pass_into_a_later_mana_window(tmp_path, timed, autopass, through, held):
    hub = full_hub()
    if timed:
        hub.match_clock = match_clock.MatchClock.create(tmp_path / "match.sqlite", 25_000)
        hub.match_clock.start_game("g-1")
    try:
        hub.set_autopass(autopass)
        land = permanent("f", "Forest", "land")
        menu = priority([land], [mana(land)])
        menu["observation"]["phase_step"] = "postcombat_main"
        bridge, sent = push(hub, menu)
        target = {"playerId": "player-1", "phase": "endOfTurn", "throughCombat": through}
        respond(bridge, prompt(sent), type="pass", until=target, exhaustStack=False)
        assert hub.answer == 0 and bool(hub.hold) == held
        assert hub._automatic(menu) == ("auto_pass", 0)  # redundant priority is still suppressed
        later = spy()
        later["observation"]["phase_step"] = "end_step"
        assert hub._automatic(later) == (("auto_pass", 0) if held else ("human", None))
    finally:
        if timed:
            hub.match_clock.close()


def test_ordinary_land_only_menu_still_counts_down_and_explicit_pass_is_respected():
    hub = full_hub()
    land = permanent("f", "Forest", "land")
    bridge, sent = push(hub, priority([land], [mana(land)]))
    first = prompt(sent)
    assert all(a["type"] == "activateAbility" and a["isManaAbility"] for a in first["input"]["actions"])
    respond(bridge, first, type="pass", until={"playerId": "player-0", "phase": "main2", "throughCombat": False})
    assert hub.answer == 0 and hub.hold
    assert hub._automatic(spy()) == ("auto_pass", 0)


def test_eval_does_not_call_a_manual_mana_stop_an_autopass(tmp_path):
    history = History(tmp_path)
    attempt = start(history, human_deck="Spy", settings={"priority": "full", "client_autopass": True})
    history.record(attempt, spy(), candidate_id=0, how="human", presented=True, elapsed_ms=1_000)
    history.finish(attempt, classification="natural", reason="game_over", winner="p0")
    with ZipFile(history.export(tmp_path / "export.zip")) as archive:
        _, frame = lines(archive, f"games/{attempt}.jsonl")
    assert frame["how"] == "human" and "client_autopass_possible" not in frame
    assert len([c for c in frame["candidates"] if c["semantic"].get("cost_target")]) == 10


@pytest.mark.parametrize("name", ["Sagu Wildling", "Sagu Wildling // Roost Seek", "Roost Seek"])
def test_sagu_options_describe_the_printed_form_even_in_reverse_order(name):
    raw = decision([{"kind": "choose_spell_mode", "mode_count": 2, "mode_index": index,
                     "source": ref("sagu", name, zone="hand")} for index in (1, 0)])
    raw["context"]["kind"] = "choice"
    data, answer = prompts.build(full_hub()._view(raw), raw["observation"], SEATS)
    assert data["type"] == "chooseFromSelection"
    omen, dragon = (row["label"] for row in data["options"])
    assert "Roost Seek {G}" in omen and "basic land" in omen and "Shuffle" in omen
    assert "Sagu Wildling {4}{G}" in dragon and "3/3 flying" in dragon and "3 life" in dragon
    assert answer({"chosenIndices": [0]}) == ("answer", 0)
    assert answer({"chosenIndices": [1]}) == ("answer", 1)


def test_single_eligible_partner_needs_confirmation_and_cancel_restores_practice_read():
    saruli = permanent("s", "Saruli Caretaker", "creature")
    wall = permanent("w", "Wall of Roots", "creature")
    hub = full_hub()
    bridge, sent = push(hub, priority([saruli, wall], [mana(saruli, partner=wall)]))
    original = prompt(sent)
    seq = original["promptId"]
    hub.advice = {"seq": seq, "rows": [{"text": "Pass"}], "scores": [1, 0]}
    bridge._log_hold_until = 0
    bridge._send_advice(hub.state(), False)
    respond(bridge, original, type="act", actionId="1")
    confirm = prompt(sent)
    options = confirm["input"]
    assert options["type"] == "chooseFromSelection" and options["maxTotal"] == 1
    assert [row["label"] for row in options["options"]] == ["Tap Wall of Roots", "Cancel"]
    assert hub.answer is None
    respond(bridge, confirm, type="selectionDecision", chosenIndices=[0, 1])
    assert hub.answer is None and sent[-1]["state"]["kind"] == "error"
    respond(bridge, confirm, type="selectionDecision", chosenIndices=[1])
    reopened = prompt(sent)
    assert reopened["promptId"] != seq and reopened["input"] == original["input"]
    advice = sent[-1]["state"]["entry"]["advisor"]
    assert advice["seq"] == reopened["promptId"] and "scores" not in advice
    assert advice["rows"] == hub.advice["rows"] and hub.advice["seq"] == seq
    respond(bridge, reopened, type="act", actionId="1")
    respond(bridge, prompt(sent), type="selectionDecision", chosenIndices=[0])
    assert hub.answer == 1
