"""Forfeit splits for the site, derived from a run's ledger at build time.

``leaderboard.json`` counts a forfeit as a loss for the bot that forfeited,
and nothing in it says which wins came from an opponent's forfeit or which
matchup a forfeit belongs to. The site shows results over finished games next
to the rated ones, so it reads the forfeit rows of the ledger (rows classified
``forfeit``, whose adjudication names the loser's seat) and tallies them per
bot, per deck pairing, per matchup and per deck matchup. Nothing published
changes and nothing here feeds a rating: Elo, intervals, ranks and rated
scores all keep counting a forfeit as a loss.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

from ..arena import deck_grid, store


class ForfeitError(ValueError):
    """The ledger's forfeit rows do not agree with the leaderboard they were rated into."""


@dataclass(frozen=True)
class Forfeit:
    """One forfeited game: the bots and decks at (p0, p1), and which seat forfeited."""

    bots: tuple[str, str]
    pairing: bytes  # canonical JSON of the (p0, p1) decks, as a deck slice keys its rows
    labels: tuple[str, str]  # each seat's deck label
    loser: int  # 0 for p0, 1 for p1

    @property
    def winner(self) -> int:
        return 1 - self.loser


@dataclass(frozen=True)
class Forfeits:
    """Every forfeited game of a board's ledger rows."""

    events: tuple[Forfeit, ...] = ()

    def by_bot(self, pairing: bytes | None = None) -> dict[str, tuple[int, int]]:
        """Each bot's (forfeits lost, games won by an opponent's forfeit); one deck pairing's when ``pairing`` is given."""
        counts: dict[str, list[int]] = {}
        for event in self.events:
            if pairing is not None and event.pairing != pairing:
                continue
            counts.setdefault(event.bots[event.loser], [0, 0])[0] += 1
            counts.setdefault(event.bots[event.winner], [0, 0])[1] += 1
        return {bot: (lost, won) for bot, (lost, won) in counts.items()}

    def by_matchup(self) -> dict[tuple[str, str], tuple[int, int]]:
        """Each matchup's forfeits lost by its two bots, keyed by their ids in sorted order, as the board's
        matchups are; a bot's games against itself have no matchup."""
        counts: dict[tuple[str, str], list[int]] = {}
        for event in self.events:
            loser, winner = event.bots[event.loser], event.bots[event.winner]
            if loser == winner:
                continue
            first, second = sorted((loser, winner))
            counts.setdefault((first, second), [0, 0])[0 if loser == first else 1] += 1
        return {key: (first, second) for key, (first, second) in counts.items()}

    def by_decks(
        self, decks: Sequence[str], members: Iterable[str] | None = None
    ) -> dict[tuple[int, int], tuple[int, int]]:
        """Forfeits lost by the earlier and the later deck of each pair of the pool's ``decks`` (indices, earlier
        first), over games between two bots of ``members`` (all games when None). Same-deck games have no cell."""
        position = {deck: index for index, deck in enumerate(decks)}
        allowed = None if members is None else set(members)
        counts: dict[tuple[int, int], list[int]] = {}
        for event in self.events:
            if allowed is not None and not set(event.bots) <= allowed:
                continue
            loser, winner = position.get(event.labels[event.loser]), position.get(event.labels[event.winner])
            if loser is None or winner is None or loser == winner:
                continue
            first, second = sorted((loser, winner))
            counts.setdefault((first, second), [0, 0])[0 if loser == first else 1] += 1
        return {key: (first, second) for key, (first, second) in counts.items()}


def collect(rows: Iterable[Any]) -> Forfeits:
    """The forfeited games among ledger ``rows`` (v2 rows, or the frozen v1 reader's)."""
    events = []
    for row in rows:
        if row.classification != "forfeit":
            continue
        assert row.adjudication is not None and row.adjudication.loser_seat is not None
        decks = deck_grid.row_decks(row)
        events.append(Forfeit(
            bots=(row.bot_id_at("p0"), row.bot_id_at("p1")),
            pairing=store.canonical_bytes(decks),
            labels=(deck_grid.deck_label(decks[0]), deck_grid.deck_label(decks[1])),
            loser=0 if row.adjudication.loser_seat == "p0" else 1,
        ))
    return Forfeits(tuple(events))


def pairing_key(decks: Sequence[Mapping[str, Any]]) -> bytes:
    """The key of a deck slice's ``decks`` (the two seats' decks, p0 first)."""
    return store.canonical_bytes(list(decks))


def finished_record(wins: int, draws: int, losses: int, games: int, lost: int, won: int) -> dict[str, int]:
    """A record over finished games: ``lost`` forfeited losses and ``won`` games won by forfeit come out."""
    return {"wins": wins - won, "draws": draws, "losses": losses - lost, "games": games - lost - won}


def finished_score(record: Mapping[str, int]) -> float | None:
    """The share of the points over a finished record (a draw is half a point); None without games."""
    if record["games"] <= 0:
        return None
    return (record["wins"] + record["draws"] / 2) / record["games"]
