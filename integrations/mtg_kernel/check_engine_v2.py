"""Offline complete-game v2 validation and deterministic replay; no agents."""
from __future__ import annotations
import argparse
import hashlib
import json
import random
from pathlib import Path

from kernel_engine_v2 import FLAT, HISTORY, KernelEngine, NativePeer
from spellbench import wire
from spellbench.digests import deck_id, card_name_domain
from spellbench.host.validator import LiveValidator
from spellbench.messages import EnvHelloOk, Rules, Decision, Terminal

# The raw bridge wire carries native identity: `obj-<arena_id>-z<zcc>` ids whose
# arena number persists across hidden zones and follows the initial library
# order, plus the raw `x_kernel_v5` observation. None of it may reach a bot.
# Its opaque strings (hex ids, standard base64) cannot contain these markers, so
# a substring test on the canonical bytes has no accidental matches.
NATIVE_IDENTITY_MARKERS = ("obj-", "arena_id", "x_kernel_v5")


def assert_no_native_identity(message):
    """Fail if one outbound bot-facing message (bytes or str) carries native identity."""
    text = message.decode("utf-8") if isinstance(message, bytes) else message
    found = [marker for marker in NATIVE_IDENTITY_MARKERS if marker in text]
    if found:
        raise AssertionError(f"bot-facing message carries native identity: {', '.join(found)}")


# Choices for which nobody has priority, whoever makes them: turn-based actions, the opening hand, the order of
# triggers, and what only happens while something resolves, in part told by the purpose or the cost.
NO_PRIORITY = {"mulligan", "declare_attack", "declare_block", "arrange_card", "order_pick", "optional_cast"}
RESOLVING = {("choose_boolean", "may_ability"), ("choose_boolean", "change_copy_targets"), ("select_object", "search"),
             ("finish_selection", "search"), ("optional_cost", "copy"), ("optional_cost", "unless_payment")}
# Choices that announce a spell or an ability. A cost can belong to an announcement or to an effect.
ANNOUNCEMENT = {"choose_cast_method", "choose_spell_mode", "choose_number", "choose_target", "finish_target_selection"}
COSTS = {"choose_cost_target", "choose_cost_option", "optional_cost"}


class ViewCheck:
    """The views of one game against protocol v2, sections 6.2 and 6.5, from what the seats are sent and nothing else.

    - Turn: odd exactly on the starting seat's turns (the catalog has no extra turns), and it never falls.
    - Stack: from one view of a seat to its next, what stays keeps its order and what is new comes after it.
    - Priority: no holder has passed. A seat has it at its priority decisions and while it announces what it chose
      there. Nobody has it for a choice in NO_PRIORITY or RESOLVING, a choice of a triggered ability or a copy, or
      while a madness cast is announced. What is left, for example a sacrifice, can belong to an announcement or to an
      effect. The messages do not say which, so there both the seat that chooses and nobody pass.
    - Modes and X: nothing until they are picked, then what was picked, for both seats. No other object shows any.
    """

    def __init__(self, starting_seat, catalog):
        self.starting_seat, self.cards = starting_seat, catalog["cards"]
        self.count, self.turn, self.stacks, self.modal = 0, 0, {}, set()
        self.announcing = None              # (seat, who has priority while that seat announces what it chose)
        self.picked = {}                    # (seat, object, field) -> what this seat must see there
        self.unseen = {"p0": [], "p1": []}  # what the other seat picked since this seat's last view, by its object id

    def check(self, decision):
        view, item = decision["observation"], self.item(decision)
        turn, active, viewer = view["turn"], view["active_seat"], view["viewer"]
        assert turn >= self.turn and (turn % 2 == 1) == (active == self.starting_seat), (
            f"turn {turn} of {active} after turn {self.turn}, and {self.starting_seat} started")
        self.turn = turn
        stack = [entry["object_id"] for entry in view["stack"]]
        stayed = [key for key in self.stacks.get(viewer, ()) if key in stack]
        assert stack[:len(stayed)] == stayed, f"the stack {self.stacks[viewer]} became {stack}"
        self.stacks[viewer] = stack
        other = "p1" if viewer == "p0" else "p0"  # it never saw what has left the stack by now
        self.unseen[other] = [pick for pick in self.unseen[other] if pick[0] in stack]
        self.check_priority(decision, item)
        for entry in view["stack"]:
            self.check_picks(decision, item, entry)
        self.unseen[viewer] = []
        self.count += 1

    def check_priority(self, decision, item):
        view = decision["observation"]
        viewer, holder = view["viewer"], view["priority_seat"]
        asked = [candidate["semantic"] for candidate in decision["candidates"]]
        kinds = {semantic["kind"] for semantic in asked}
        resolving = {(semantic["kind"], semantic.get("cost", semantic.get("purpose"))) for semantic in asked} & RESOLVING
        if decision["context"]["kind"] == "priority":
            allowed = [viewer]
        elif kinds & NO_PRIORITY or resolving or item and (item["copy"] or item["stack_kind"] == "triggered_ability"):
            allowed = [None]
        elif item and kinds <= ANNOUNCEMENT and self.announcing and self.announcing[0] == viewer:
            allowed = [self.announcing[1]]
        else:
            allowed = [None, viewer]
        assert holder in allowed and holder not in view["passed_seats"], (
            f"{holder} has priority while {viewer} answers {sorted(kinds)}, and {view['passed_seats']} passed")

    def check_picks(self, decision, item, entry):
        viewer, name, spell = decision["observation"]["viewer"], entry["card_name"], entry["stack_kind"] == "spell"
        asks = decision["candidates"][0]["semantic"]["kind"] if entry is item else None
        if asks == "choose_spell_mode" and {"instant", "sorcery"} & set(entry["characteristics"]["types"]):
            self.modal.add(name)  # the two forms of a permanent card are asked for in the same way, but are not modes
        announces = decision["context"]["kind"] == "choice" and self.announcing and self.announcing[0] == viewer
        for field, has, question in (("modes", spell and name in self.modal, "choose_spell_mode"),
                                     ("x_value", spell and self.cards[name]["x_count"], "choose_number")):
            shown, key = entry[field], (viewer, entry["object_id"], field)
            unpicked = [] if has and field == "modes" else None
            if not has or asks == question:
                good = shown == unpicked
            elif key in self.picked:
                good = shown == self.picked[key]
            elif announces and shown == unpicked:
                continue  # its question is still to come
            else:  # this seat's first view of the other's spell, or an X that had only one possible value
                options = [value for _, what, value in self.unseen[viewer] if what == (name, field)]
                good = shown in options if options or field == "modes" else type(shown) is int
                self.picked[key] = shown
            assert good, f"{name} shows {field} {shown}"

    def answered(self, decision, candidate):
        semantic, item, viewer = decision["candidates"][candidate]["semantic"], self.item(decision), decision["observation"]["viewer"]
        kind = semantic["kind"]
        if decision["context"]["kind"] == "priority":
            self.announcing = (viewer, viewer) if kind in ("cast_spell", "activate_ability") else None
        elif kind == "optional_cast":
            self.announcing = (viewer, None) if semantic["cast_it"] else None
        elif self.announcing and (self.announcing[0] != viewer or kind not in ANNOUNCEMENT | COSTS):
            self.announcing = None
        field = {"choose_spell_mode": "modes", "choose_number": "x_value"}.get(kind)
        if item and field and (field == "x_value" or item["card_name"] in self.modal):
            value = [semantic["mode_index"]] if field == "modes" else semantic["value"]
            self.picked[viewer, item["object_id"], field] = value
            self.unseen["p1" if viewer == "p0" else "p0"].append((item["object_id"], (item["card_name"], field), value))

    @staticmethod
    def item(decision):
        """The stack object this decision is about, if there is one."""
        source = decision["candidates"][0]["semantic"].get("source") or {}
        return next((entry for entry in decision["observation"]["stack"] if entry["object_id"] == source.get("object_id")), None)


def check(executable, catalog, deck, first, extensions, *, diagnostics=None):
    peers = [NativePeer(executable), NativePeer(executable)]
    engines = [KernelEngine(peer, catalog) for peer in peers]
    serial = 0
    digest = hashlib.sha256()
    def exchange(value):
        nonlocal serial
        serial += 1
        request = {"protocol": "spellbench/v2", "request_id": f"q{serial}", **value}
        payload = wire.canonical_json_dumps(request)
        answers = [engine.handle(payload) for engine in engines]
        assert answers[0] == answers[1], "v2 deterministic replay diverged"
        assert engines[0].handle(payload) == answers[0], "exact retry changed its answer"
        assert_no_native_identity(answers[0])
        digest.update(answers[0])
        return wire.strict_json_loads(answers[0])
    try:
        hello = EnvHelloOk.from_json(exchange({"request_type": "hello", "protocol_minor": 0}))
        rows = next(entry["decklist"] for entry in catalog["catalog"] if entry["catalog_id"] == deck)
        rules = {"opponent_decklist": "visible", "mulligan": "none", "starting_player": "host_assigned",
            "starting_seat": first, "card_name_domain": card_name_domain(row["name"] for row in rows),
            "extensions": extensions, "probe": False}
        validator = LiveValidator(hello, Rules.from_json(rules), max_decisions=2048, max_steps=4096)
        current = exchange({"request_type": "reset", "game_id": f"v2-check-{deck}-{first}", "format": "pauper-bo1",
            "seats": [{"seat": seat, "deck": {"catalog_id": deck, "deck_id": deck_id(rows)}} for seat in ("p0", "p1")],
            "rules": rules, "game_secret": hashlib.sha256(b"offline-kernel-v2-fixture-5151").hexdigest(),
            "max_decisions": 2048, "max_steps": 4096})
        rng = random.Random(101)
        kinds = set()
        views = ViewCheck(first, catalog)
        last_native = None
        while current["response_type"] == "decision":
            sd = validator.check(Decision.from_json(current))
            views.check(sd)
            kinds.update(candidate["semantic"]["kind"] for candidate in sd["candidates"])
            candidate = rng.randrange(len(sd["candidates"]))
            validator.answered(sd, candidate)
            views.answered(sd, candidate)
            last_native = engines[0].current
            current = exchange({"request_type": "step", "game_id": current["game_id"], "expected_step": current["step"],
                "selection": {"candidate_id": candidate, "semantic_echo": sd["candidates"][candidate]["semantic"]}})
        if current["response_type"] != "terminal":
            raise AssertionError(current)
        validator.check_terminal(Terminal.from_json(current))
        if current["classification"] != "natural":
            if diagnostics is not None:
                diagnostics.mkdir(parents=True, exist_ok=True)
                failure = diagnostics / f"v2-failure-{deck}.json"
                failure.write_text(json.dumps(engines[0].current), encoding="utf-8")
                (diagnostics / f"v2-before-failure-{deck}.json").write_text(json.dumps(last_native), encoding="utf-8")
                print(f"Native failure saved at {failure}", flush=True)
            raise AssertionError(current)
        return {"deck": deck, "first_seat": first, "extensions": extensions,
            "steps": current["step_count"], "groups": current["decision_count"], "outcome": current["outcome"],
            "decision_kinds": sorted(kinds), "replay_equal": True, "exact_retry_equal": True,
            "views_checked": views.count, "trace_sha256": digest.hexdigest(), "model_requests": 0}
    finally:
        for peer in peers:
            peer.close()


def check_buffer_cap_reset(executable, catalog):
    """Exercise an actual reset cap inside a group, then reuse the environment."""
    fixture_deck = "Elves"
    rows = next(entry["decklist"] for entry in catalog["catalog"] if entry["catalog_id"] == fixture_deck)
    rules = {"opponent_decklist": "visible", "mulligan": "none", "starting_player": "host_assigned",
        "starting_seat": "p0", "card_name_domain": card_name_domain(row["name"] for row in rows),
        "extensions": [], "probe": False}
    reset = {"request_type": "reset", "format": "pauper-bo1",
        "seats": [{"seat": seat, "deck": {"catalog_id": fixture_deck, "deck_id": deck_id(rows)}} for seat in ("p0", "p1")],
        "rules": rules, "game_secret": hashlib.sha256(b"offline-kernel-v2-fixture-5151").hexdigest(),
        "max_decisions": 2048, "max_steps": 4096}
    cap = None
    for attempt in ("find", "cap"):
        peer = NativePeer(executable)
        engine = KernelEngine(peer, catalog)
        serial = 0
        def exchange(value):
            nonlocal serial
            serial += 1
            payload = wire.canonical_json_dumps({"protocol": "spellbench/v2", "request_id": f"cap-{serial}", **value})
            answer = engine.handle(payload)
            assert engine.handle(payload) == answer, "cap/reset retry diverged"
            assert_no_native_identity(answer)
            return wire.strict_json_loads(answer)
        try:
            current = exchange({**reset, "game_id": "buffer-cap-fixture", "max_steps": cap or 4096})
            first_decision = current["seat_decision"]
            rng = random.Random(101)
            while current["response_type"] == "decision":
                sd = current["seat_decision"]
                group = sd["group"]
                if attempt == "find" and engine.buffer is not None and group["substep_count"] > 1:
                    cap = current["step"] + 1
                    break
                candidate = rng.randrange(len(sd["candidates"]))
                current = exchange({"request_type": "step", "game_id": current["game_id"], "expected_step": current["step"],
                    "selection": {"candidate_id": candidate, "semantic_echo": sd["candidates"][candidate]["semantic"]}})
            if attempt == "find":
                assert cap is not None, "fixture did not reach a buffered group"
                continue
            assert current["classification"] == "truncated" and current["reason"] == "max_steps", current
            assert engine.buffer is not None and engine.current["response_type"] == "decision"
            old_pid = peer.child.pid
            next_game = exchange({**reset, "game_id": "buffer-cap-next-game"})
            assert next_game["response_type"] == "decision", next_game
            assert peer.child.pid != old_pid, "unfinished native child was reused"
            assert next_game["seat_decision"] == first_decision, "reset retained prior game state"
            return {"deck": fixture_deck, "max_steps": cap, "classification": "truncated",
                "native_child_restarted": True, "next_reset_equals_fresh": True, "exact_retry_equal": True,
                "model_requests": 0}
        finally:
            peer.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True)
    parser.add_argument("--catalog", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--deck", action="append")
    parser.add_argument("--diagnostics", type=Path)
    parser.add_argument("--extension", action="append", choices=(FLAT, HISTORY), default=[],
                        help="bot-facing extensions to enable in every game (default: none)")
    args = parser.parse_args()
    catalog = json.loads(args.catalog.read_bytes())
    records = []
    for deck in args.deck or [entry["catalog_id"] for entry in catalog["catalog"]]:
        record = check(args.bridge, catalog, deck, "p0", args.extension, diagnostics=args.diagnostics)
        records.append(record)
        print(json.dumps(record), flush=True)
    result = {"schema": "spellbench-kernel-v2-offline-replay/v1", "records": records,
        "buffer_cap_reset": check_buffer_cap_reset(args.bridge, catalog), "model_requests": 0,
        "bridge_sha256": hashlib.sha256(Path(args.bridge).read_bytes()).hexdigest(),
        "catalog_sha256": hashlib.sha256(args.catalog.read_bytes()).hexdigest()}
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
