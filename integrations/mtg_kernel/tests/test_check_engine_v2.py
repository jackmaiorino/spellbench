"""check_engine_v2 rejects any bot-facing message that carries native identity, and any view that departs from protocol
v2 in its turn number, stack order, priority seat, modes or X."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import check_engine_v2
from check_engine_v2 import ViewCheck, assert_no_native_identity
from spellbench import wire
from test_kernel_observation_v2 import adapter, project, raw


def test_projected_observation_passes():
    assert_no_native_identity(wire.canonical_json_dumps(project(adapter(), raw())))


@pytest.mark.parametrize("leak, marker", [
    ({"object_id": "obj-000067-z0001"}, "obj-"),
    ({"stable": {"arena_id": 67}}, "arena_id"),
    ({"extensions": {"x_kernel_v5": {"observation_json": "{}"}}}, "x_kernel_v5"),
])
def test_each_marker_trips(leak, marker):
    message = wire.canonical_json_dumps({"seat_decision": {"observation": project(adapter(), raw()), **leak}})
    with pytest.raises(AssertionError, match=marker):
        assert_no_native_identity(message)
    with pytest.raises(AssertionError, match=marker):
        assert_no_native_identity(message.decode())


def test_raw_bridge_observation_trips():
    with pytest.raises(AssertionError, match="arena_id"):
        assert_no_native_identity(wire.canonical_json_dumps(raw()))


class LeakyPeer:
    closed = 0

    def __init__(self, executable):
        pass

    def close(self):
        LeakyPeer.closed += 1


class LeakyEngine:
    """Answers every request with a message that forwards the raw extension."""

    def __init__(self, peer, catalog):
        pass

    def handle(self, payload):
        return wire.canonical_json_line({"protocol": "spellbench/v2", "response_type": "hello_ok",
                                         "extensions": {"x_kernel_v5": {"observation_json": "{}"}}})


def test_check_fails_on_a_leaking_engine(monkeypatch):
    monkeypatch.setattr(check_engine_v2, "NativePeer", LeakyPeer)
    monkeypatch.setattr(check_engine_v2, "KernelEngine", LeakyEngine)
    LeakyPeer.closed = 0
    with pytest.raises(AssertionError, match="native identity: x_kernel_v5"):
        check_engine_v2.check("bridge", {"catalog": []}, "Burn", "p0", [])
    assert LeakyPeer.closed == 2


CARDS = {name: {"x_count": x, "spell_forms": {}} for name, x in (("Charm", 0), ("Bolt", 0), ("Fireball", 1))}


def on_stack(object_id, name="Bolt", *, modes=None, x_value=None, types=("instant",), stack_kind="spell", copy=False):
    return {"object_id": object_id, "card_name": name, "stack_kind": stack_kind, "copy": copy,
            "characteristics": {"types": list(types)}, "modes": modes, "x_value": x_value}


def seen(*stack, turn=1, active="p0", viewer="p0", holder="p0", passed=(), picks="pass", of=None, **semantic):
    """One decision, cut down to what the check reads. `picks` is the kind of its only candidate, for the object `of`."""
    priority = picks in ("pass", "cast_spell", "activate_ability")
    source = {"object_id": of or "card", "card_name": "Bolt"}
    return {"observation": {"turn": turn, "active_seat": active, "viewer": viewer, "priority_seat": holder,
                            "passed_seats": list(passed), "stack": list(stack)},
            "context": {"kind": "priority" if priority else "choice"},
            "candidates": [{"semantic": {"kind": picks, "source": source, **semantic}}]}


MODE = {"picks": "choose_spell_mode", "mode_index": 2}
NUMBER = {"picks": "choose_number", "purpose": "x_value", "value": 3}
CAST = seen(picks="cast_spell")
OTHER = {"viewer": "p1", "holder": "p1"}


def watch(*decisions, starter="p0"):
    check = ViewCheck(starter, {"cards": CARDS})
    for decision in decisions:
        check.check(decision)
        check.answered(decision, 0)


def test_views_that_follow_the_protocol_pass():
    watch(seen(turn=2, active="p1"), seen(turn=3), seen(turn=5), starter="p0")  # a turn may pass without a decision
    watch(seen(turn=0, active=None, holder=None, picks="mulligan"), seen(active="p1", **OTHER), starter="p1")
    watch(seen(on_stack("a")), seen(on_stack("a"), on_stack("b")), seen(on_stack("a"), on_stack("b"), on_stack("c")), seen())
    watch(seen(on_stack("a"), on_stack("b"), on_stack("c")), seen(on_stack("b")))  # c counters a
    watch(seen(on_stack("a", "Charm", modes=[]), of="a", **MODE), seen(on_stack("a", "Charm", modes=[2])),
          seen(on_stack("z", "Charm", modes=[2]), **OTHER), seen(on_stack("z", "Charm", modes=[2]), **OTHER))
    watch(seen(on_stack("a", "Fireball"), of="a", **NUMBER), seen(on_stack("a", "Fireball", x_value=3)),
          seen(on_stack("z", "Fireball", x_value=3), **OTHER))
    watch(CAST, seen(on_stack("a", "Fireball"), picks="choose_cost_target", of="a"),  # its X is still to come
          seen(on_stack("a", "Fireball"), of="a", **NUMBER), seen(on_stack("a", "Fireball", x_value=3)))
    watch(CAST, seen(on_stack("a", "Fireball", x_value=0), picks="choose_target", of="a"))  # its only possible X
    watch(seen(on_stack("a", "Fireball"), of="a", **NUMBER), seen(), seen(on_stack("z", "Fireball", x_value=0), **OTHER))
    watch(seen(on_stack("a", types=("creature",)), of="a", **MODE), seen(on_stack("a")))  # two forms, no modes


def test_who_has_priority_during_a_choice():
    bolt, copied = on_stack("a"), on_stack("a", copy=True)
    trigger = on_stack("t", stack_kind="triggered_ability")
    target = {"picks": "choose_target", "of": "a"}
    watch(CAST, seen(bolt, **target), seen(bolt, picks="choose_cost_target", of="a"), seen(bolt, **target))
    for nobody in ([seen(picks="declare_attack", holder=None)], [seen(picks="declare_block", holder=None, **{"viewer": "p1"})],
                   [seen(picks="arrange_card", holder=None)], [seen(trigger, picks="choose_target", of="t", holder=None)],
                   [CAST, seen(copied, **target, holder=None)],
                   [seen(picks="optional_cast", cast_it=True, holder=None), seen(bolt, **target, holder=None)],
                   [seen(picks="order_pick", purpose="triggers", holder=None)],
                   [seen(picks="order_pick", purpose="mulligan_bottom", holder=None)],
                   [CAST, seen(bolt, picks="optional_cost", cost="copy", of="a", holder=None)],
                   [CAST, seen(bolt, picks="optional_cost", cost="unless_payment", of="a", holder=None)],
                   [CAST, seen(bolt, picks="choose_boolean", purpose="may_ability", of="a", holder=None)],
                   [CAST, seen(bolt, picks="select_object", purpose="search", of="a", holder=None)],
                   [seen(picks="select_object", viewer="p1", holder=None)]):
        watch(*nobody)
        *before, last = nobody
        for seat in ("p0", "p1"):
            if last["observation"]["viewer"] == seat == "p1" and "purpose" not in last["candidates"][0]["semantic"] \
                    and last["candidates"][0]["semantic"]["kind"] == "select_object":
                continue  # the messages alone do not say whether a cost or an effect asks for it
            wrong = {**last, "observation": {**last["observation"], "priority_seat": seat}}
            with pytest.raises(AssertionError, match="priority"):
                watch(*before, wrong)
    with pytest.raises(AssertionError, match="priority"):
        watch(CAST, seen(bolt, **target, holder=None))  # the seat keeps priority while it announces its spell


@pytest.mark.parametrize("decisions, fault", [
    ([seen(turn=1), seen(turn=1, active="p1")], "turn 1 of p1"),  # rounds
    ([seen(turn=3), seen(turn=2, active="p1")], "turn 2 of p1 after turn 3"),
    ([seen(on_stack("a")), seen(on_stack("b"), on_stack("a"))], "stack"),  # the new object first
    ([seen(on_stack("a"), on_stack("b")), seen(on_stack("b"), on_stack("a"))], "stack"),
    ([seen(holder="p1")], "priority"),
    ([seen(holder=None)], "priority"),
    ([seen(holder="p0", passed=("p0", "p1"), picks="select_object")], "priority"),
    ([seen(on_stack("a", modes=[0]))], "modes"),
    ([seen(on_stack("a", "Charm", modes=[]), of="a", **MODE), seen(on_stack("a", "Charm", modes=[0]))], "modes"),
    ([seen(on_stack("a", "Charm", modes=[0]), of="a", **MODE)], "modes"),  # shown before it is picked
    ([seen(on_stack("a", "Charm", modes=[]), of="a", **MODE), seen(on_stack("z", "Charm", modes=[0]), **OTHER)], "modes"),
    ([seen(on_stack("a", "Charm", modes=[]), of="a", **MODE), seen(on_stack("z", "Charm", modes=[2]), **OTHER),
      seen(on_stack("z", "Charm", modes=[0]), **OTHER)], "modes"),
    ([seen(on_stack("a", x_value=0))], "x_value"),
    ([seen(on_stack("a", "Fireball", x_value=0), of="a", **NUMBER)], "x_value"),  # shown before it is announced
    ([seen(on_stack("a", "Fireball"), of="a", **NUMBER), seen(on_stack("a", "Fireball"))], "x_value"),
    ([seen(on_stack("a", "Fireball"), of="a", **NUMBER), seen(on_stack("z", "Fireball", x_value=2), **OTHER)], "x_value"),
    ([seen(on_stack("a", "Fireball"))], "x_value"),
])
def test_each_departure_from_the_protocol_trips(decisions, fault):
    with pytest.raises(AssertionError, match=fault):
        watch(*decisions)
