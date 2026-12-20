"""Remaining copies are derived solely from the board already visible to the local player."""

from __future__ import annotations

from copy import deepcopy

import pytest

from spellbench.human import basilisk, history, player
from spellbench.human.manabrew import decks, view
from spellbench.human.manabrew.local_room import LocalRoom
from test_human_manabrew_view import ME, OPP, SEATS, ability, board, creature, spell


def envelope(obs, seats=SEATS):
    return {"kind": "state", "forPlayer": seats.pid(seats.human_seat),
            "state": {"gameView": view.game_view(obs, seats, "game")}}


def counts(report):
    return {name: n for n, name in report["cards"]}


def test_visible_zones_only_and_spells_not_pictures_of_abilities():
    source = creature("epic", "Voldaren Epicure", ME)
    cast = spell("spell", "Lightning Bolt", ME, types=("instant",))
    obs = board([cast, {**cast, "object_id": "copy", "copy": True},
                 ability("trigger", "triggered_ability", source, ME), spell("opponent", "Mountain", OPP)])
    own, other = obs["players"]
    own.update(library_count=53, hand_count=2,
               hand=[creature("m1", "Mountain", ME, "hand"), creature("m2", "Mountain", ME, "hand")],
               battlefield=[source, {**source, "object_id": "token", "token": True},
                            {**creature("borrowed", "Guttersnipe", OPP), "controller_seat": ME}],
               graveyard=[creature("burned", "Lightning Bolt", ME, "graveyard")],
               exile=[creature("gone", "Fireblast", ME, "exile")])
    other["battlefield"] = [{**creature("stolen", "Masked Meower", ME), "controller_seat": OPP}]
    state = envelope(obs)
    report = decks.remaining_cards("Burn", state)
    assert report["count"] == 53 and report["exact"]
    left = counts(report)
    assert list(left) == sorted(left) and sum(left.values()) == 53
    assert (left["Voldaren Epicure"], left["Mountain"], left["Lightning Bolt"]) == (3, 16, 2)
    assert (left["Guttersnipe"], left["Fireblast"], left["Masked Meower"]) == (4, 3, 3)
    # Even if an unrelated future view fills these zones, no name or order may come from them.
    changed = deepcopy(state)
    for zone in changed["state"]["gameView"]["zones"]:
        if zone["zone"] == "library" or (zone["zone"] == "hand" and zone["ownerId"] != state["forPlayer"]):
            zone["cards"] = [{"visibility": "visible", "identity": {"name": "Mountain"}, "ownerId": state["forPlayer"]}]
        else:
            zone["cards"].reverse()
    assert decks.remaining_cards("Burn", changed) == report
    assert decks.remaining_cards("Burn", {**state, "forPlayer": SEATS.pid(OPP)}) is None


def test_unknown_cards_are_upper_bounds_and_do_not_reveal_face_down_identity():
    obs = board()
    own = obs["players"][0]
    own.update(library_count=59, exile=[{**creature("x", "Mountain", ME, "exile"), "face_down": True}])
    state = envelope(obs)
    report = decks.remaining_cards("Burn", state)
    assert report["count"] == 59 and not report["exact"] and counts(report)["Mountain"] == 18
    own["exile"][0]["card_name"] = "Fireblast"
    assert decks.remaining_cards("Burn", envelope(obs)) == report
    own["exile"][0].update(card_name="Unknown", face_down=False)
    assert decks.remaining_cards("Burn", envelope(obs)) == {"count": 59, "cards": None, "exact": False}
    own.update(library_count=0, exile=[])
    assert decks.remaining_cards("Burn", envelope(obs)) == {"count": 0, "cards": [], "exact": True}
    assert decks.remaining_cards("Burn", {}) is None


@pytest.mark.parametrize("deck,face,name", [("CawGates", "Vector Glider", "The Modern Age // Vector Glider"),
                                            ("Spy", "Roost Seek", "Sagu Wildling")])
def test_second_faces_count_as_their_physical_card(deck, face, name):
    obs = board([spell("s", face, ME)])
    obs["players"][0]["library_count"] = 59
    remaining = decks.remaining_cards(deck, envelope(obs))
    assert remaining["exact"] and counts(remaining)[name] == 3


@pytest.mark.parametrize("mode", ["practice", "evaluation"])
@pytest.mark.parametrize("seat", [ME, OPP])
def test_launcher_counts_after_bottom_and_resets_between_games(tmp_path, mode, seat):
    seats = view.Seats(seat, "player-0", "player-1", {})
    obs = board()
    own, other = sorted(obs["players"], key=lambda p: p["seat"] != seat)
    other["hand"] = None
    own.update(hand=[creature("f", "Forest", seat, "hand")], library_count=59)
    controller = player.Controller(tmp_path, history.History(tmp_path), None)
    controller.options = basilisk.Options(mode=mode, human_deck="Spy")
    room = LocalRoom("Basilisk 4", practice=mode == "practice", human_deck="Spy")
    controller.room = room
    room.game = {"game_id": "game"}
    assert controller.status()["library"] is None
    room.replay["state"] = envelope(obs, seats)
    assert counts(controller.status()["library"])["Forest"] == 2
    own.update(hand=[], library_count=60)
    room.replay["state"] = envelope(obs, seats)
    status = controller.status()
    assert status["library"]["count"] == 60 and counts(status["library"])["Forest"] == 3
    assert status["suggestion"] is None
    room.game = None
    assert controller.status()["library"] is None


@pytest.mark.parametrize("deck,engine,printed,total", [
    ("Spy", "Troll of Khazad-dum", "Troll of Khazad-dûm", 1),
    ("CawGates", "Lorien Revealed", "Lórien Revealed", 3),
])
def test_printed_names_match_art_lookups_and_keep_card_counts_and_actions(tmp_path, deck, engine, printed, total):
    # Manabrew matches the accented names in its image responses. The engine keys stay in ASCII.
    assert engine in decks.card_names(deck)
    assert any(card["name"] == printed for card in decks.preset(deck)["cards"])
    assert sum(card["identity"]["name"] == printed for card in decks.lobby_deck(deck)["cards"]) == total
    obs = board()
    original = creature("test", engine, ME, "hand")
    obs["players"][0].update(hand=[original], hand_count=1, library_count=59)
    state = envelope(obs)
    dto = view.card_dto(original, SEATS, "hand")
    assert original["card_name"] == engine and dto["identity"]["name"] == printed
    assert dto["text"] == view.CARDS[engine]["text"] and dto["manaCost"]
    assert view.card_dto(dict(original, face_down=True), SEATS, "hand")["identity"]["name"] == ""
    left = decks.remaining_cards(deck, state)
    assert left["exact"] and counts(left).get(printed, 0) == total - 1 and engine not in counts(left)
    prompt = {"promptId": 14, "input": {"type": "chooseAction", "actions": [
        {"type": "cast", "id": "7", "cardId": "test", "label": "Cast " + engine}]}}
    room = LocalRoom("Basilisk 4", practice=True, human_deck=deck)
    room.game = {"game_id": "art"}
    room.replay["state"] = state
    room._hand_labels(prompt)
    assert prompt["input"]["actions"][0]["label"] == "Cast"
    room.replay["prompt"] = {"prompt": prompt}
    room.advice = {"seq": 14, "rows": [{"text": "Cast " + engine, "ids": [7]}]}
    controller = player.Controller(tmp_path, history.History(tmp_path), None)
    controller.options = basilisk.Options(mode="practice", human_deck=deck)
    controller.room = room
    status = controller.status()
    assert status["hand_hint"] and status["suggestion"] == "Cast " + printed
    assert room.advice["rows"][0]["text"] == "Cast " + engine
