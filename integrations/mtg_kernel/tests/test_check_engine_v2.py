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


def on_stack(object_id, name="Bolt", *, modes=None, x_value=None, types=("instant",)):
    return {"object_id": object_id, "card_name": name, "stack_kind": "spell", "characteristics": {"types": list(types)},
            "modes": modes, "x_value": x_value}


def seen(*stack, turn=1, active="p0", viewer="p0", holder="p0", passed=(), kind="priority", asks=None):
    """One decision, cut down to what the check reads. `asks` is the object whose mode is being chosen."""
    semantic = ({"kind": "choose_spell_mode", "source": {"object_id": asks, "card_name": "Charm"}, "mode_index": 2}
                if asks else {"kind": "pass"})
    return {"observation": {"turn": turn, "active_seat": active, "viewer": viewer, "priority_seat": holder,
                            "passed_seats": list(passed), "stack": list(stack)},
            "context": {"kind": kind}, "candidates": [{"semantic": semantic}]}


def watch(*decisions, starter="p0"):
    check = ViewCheck(starter, {"cards": CARDS})
    for decision in decisions:
        check.check(decision)
        check.answered(decision, 0)


def test_views_that_follow_the_protocol_pass():
    watch(seen(turn=2, active="p1"), seen(turn=3), seen(turn=5), starter="p0")  # a turn may pass without a decision
    watch(seen(turn=0, active=None, holder=None, kind="choice"), seen(active="p1", viewer="p1", holder="p1"), starter="p1")
    watch(seen(on_stack("a")), seen(on_stack("a"), on_stack("b")), seen(on_stack("a"), on_stack("b"), on_stack("c")), seen())
    watch(seen(on_stack("a"), on_stack("b"), on_stack("c")), seen(on_stack("b")))  # c counters a
    watch(seen(on_stack("a", "Charm", modes=[]), kind="choice", asks="a"),
          seen(on_stack("a", "Charm", modes=[2])), seen(on_stack("z", "Charm", modes=[2]), viewer="p1", holder="p1"))
    watch(seen(on_stack("a", "Fireball", x_value=3)))
    watch(seen(on_stack("a", modes=None, types=("creature",)), kind="choice", asks="a"), seen(on_stack("a")))


@pytest.mark.parametrize("decisions, fault", [
    ([seen(turn=1), seen(turn=1, active="p1")], "turn 1 of p1"),  # rounds
    ([seen(turn=3), seen(turn=2, active="p1")], "turn 2 of p1 after turn 3"),
    ([seen(on_stack("a")), seen(on_stack("b"), on_stack("a"))], "stack"),  # the new object first
    ([seen(on_stack("a"), on_stack("b")), seen(on_stack("b"), on_stack("a"))], "stack"),
    ([seen(holder="p1")], "priority"),
    ([seen(holder=None)], "priority"),
    ([seen(holder="p1", passed=("p0", "p1"), kind="choice")], "priority"),
    ([seen(on_stack("a", modes=[0]))], "modes"),
    ([seen(on_stack("a", "Charm", modes=[]), kind="choice", asks="a"), seen(on_stack("a", "Charm", modes=[0]))], "modes"),
    ([seen(on_stack("a", x_value=0))], "X"),
])
def test_each_departure_from_the_protocol_trips(decisions, fault):
    with pytest.raises(AssertionError, match=fault):
        watch(*decisions)
