"""The site's forfeit split: tallies from ledger forfeit rows, and the deck matchup cells built from them."""

from __future__ import annotations

import pytest

from spellbench.arena.ledger import parse_ledger
from spellbench.site import build, forfeits

from test_ledger import A, B, DECK, VALID


@pytest.mark.parametrize("loser, winner, loser_id", [("p0", "p1", A), ("p1", "p0", B)])
def test_collect_selects_only_forfeits_from_mixed_results(loser: str, winner: str, loser_id: str) -> None:
    decks = [DECK, {**DECK, "name": "Elves", "catalog_id": "Elves", "deck_id": "sha256:" + "2" * 64}]
    forfeit = {**VALID["forfeit"], "decks": decks, "outcome": f"{winner}_win", "winner": winner,
               "winner_bot_id": B if loser_id == A else A,
               "adjudication": {**VALID["forfeit"]["adjudication"], "loser_seat": loser}}
    rows = parse_ledger([VALID["natural"], VALID["mandatory loop"], forfeit, VALID["validator halt"], VALID["truncated"]])

    (event,) = forfeits.collect(rows).events
    assert event.bots == (A, B)
    assert event.pairing == forfeits.pairing_key(decks)
    assert event.labels == ("Burn", "Elves")
    assert event.bots[event.loser] == loser_id


def _event(p0: str, p1: str, decks: tuple[str, str], loser: int) -> forfeits.Forfeit:
    return forfeits.Forfeit(bots=(p0, p1), pairing=("|".join(decks)).encode(), labels=decks, loser=loser)


EVENTS = forfeits.Forfeits((
    _event("a", "b", ("Burn", "Elves"), 0),   # a forfeits playing Burn against b's Elves
    _event("b", "a", ("Elves", "Burn"), 1),   # a forfeits again, from the other seat and deck order
    _event("a", "b", ("Burn", "Burn"), 1),    # b forfeits a Burn mirror
    _event("a", "a", ("Burn", "Elves"), 0),   # a forfeits against itself
))


def test_a_bot_counts_its_forfeits_and_the_games_an_opponents_forfeit_gave_it() -> None:
    assert EVENTS.by_bot() == {"a": (3, 2), "b": (1, 2)}
    assert EVENTS.by_bot(b"Burn|Burn") == {"b": (1, 0), "a": (0, 1)}
    assert EVENTS.by_bot(b"missing") == {}


def test_a_matchup_counts_each_sides_forfeits_under_the_sorted_bot_ids() -> None:
    assert EVENTS.by_matchup() == {("a", "b"): (2, 1)}  # the game against itself has no matchup


def test_a_deck_matchup_counts_forfeits_by_the_earlier_and_the_later_deck() -> None:
    decks = ["Burn", "Elves"]
    assert EVENTS.by_decks(decks) == {(0, 1): (3, 0)}  # Burn forfeited three times; the Burn mirror has no cell
    assert EVENTS.by_decks(decks, ["a"]) == {(0, 1): (1, 0)}  # only games between the listed pilots
    assert EVENTS.by_decks(decks, ["a", "b"]) == {(0, 1): (3, 0)}
    assert EVENTS.by_decks(["Elves", "Burn"]) == {(0, 1): (0, 3)}  # the pool's order sets which deck is earlier


def test_a_finished_record_takes_out_forfeited_losses_and_games_won_by_forfeit() -> None:
    record = forfeits.finished_record(91, 0, 37, 128, 12, 0)
    assert record == {"wins": 91, "draws": 0, "losses": 25, "games": 116}
    assert round(forfeits.finished_score(record), 3) == 0.784
    assert forfeits.finished_record(5, 2, 1, 8, 1, 3) == {"wins": 2, "draws": 2, "losses": 0, "games": 4}
    assert forfeits.finished_score({"wins": 0, "draws": 0, "losses": 0, "games": 0}) is None


def test_a_deck_grid_cell_with_forfeits_carries_both_halves_finished_scores() -> None:
    grid = {
        "status": "ok", "decks": ["Burn", "Elves"],
        "reports": [{
            "status": "ok", "pilots": "all", "bot_ids": [], "deck_ratings": None,
            "cells": [{"deck": "Burn", "opponent": "Elves", "wins": 3, "draws": 0, "losses": 2, "games": 5,
                       "complete_pairs": 2, "score": {"num": 3, "den": 5}, "score_ci95": None}]}],
        "robustness": [],
    }
    only_burn_loses = forfeits.Forfeits((_event("a", "b", ("Burn", "Elves"), 0),))
    view = build._deck_grid(grid, {}, only_burn_loses)
    first, second = view["reports"][0]["cells"][0][1], view["reports"][0]["cells"][1][0]
    assert first["finished"] == {"wins": 3, "draws": 0, "losses": 1, "games": 4, "score": 0.75, "forfeits": 1,
                                 "opponent_forfeits": 0, "rated": {"wins": 3, "draws": 0, "losses": 2, "games": 5}}
    assert second["finished"] == {"wins": 1, "draws": 0, "losses": 3, "games": 4, "score": 0.25, "forfeits": 0,
                                  "opponent_forfeits": 1, "rated": {"wins": 2, "draws": 0, "losses": 3, "games": 5}}
    assert (first["score"], second["score"]) == (0.6, 0.4)  # the rated shares stay
    assert "finished" not in build._deck_grid(grid, {}, forfeits.Forfeits())["reports"][0]["cells"][0][1]
