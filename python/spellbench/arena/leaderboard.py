"""Leaderboard artifacts: ``leaderboard.json`` + ``LEADERBOARD.md`` per format.

Inputs are the parsed match ledger, the bot registry, and the run parameters
(anchor, base seed, bootstrap replicate count). The build is a pure,
deterministic function of those inputs, so ``validate`` can recompute it
byte-identically from a tournament directory.

Conventions (declared in the artifact's ``notes``):

- ``natural`` rows (spec section 7.5) and ``forfeit`` rows are rated; a
  forfeit is a loss for the seat that forfeited. Truncated and halted rows
  are recorded in the ledger and excluded.
- Games/W/D/L count seat-games: a non-mirror game is one seat-game per bot;
  a mirror game is two seat-games for the same bot (one per seat), so a
  decisive mirror adds one win AND one loss.
- The Bradley-Terry fit excludes mirror matchups: a bot cannot inform its
  own rating. Mirror matchups carry no score CI or sign test either.
- Prior: every rated matchup gets ``VIRTUAL_DRAWS_PER_MATCHUP`` virtual
  drawn games in the fit (and in every bootstrap refit). Without it an
  unbeaten or winless record has no finite maximum-likelihood rating and a
  single lopsided bot would blank the whole leaderboard. W/D/L columns and
  matchup counts report real games only.
- Ratings, matchup scores, intervals, and sign tests all use one sample:
  complete seat-swapped pairs (both games rated), the CRN unit. W/D/L
  columns count every rated game.
- The paired bootstrap resamples those pairs within each matchup; the sign
  test runs over per-pair half-point totals. With ``bootstrap_unit`` "deck"
  (opt-in, rotating-pool mirror ledgers) the overall rating and matchup
  score intervals instead resample the pool's decks: each replicate draws
  as many decks as the ledger holds, with replacement, from the
  ``rating_bootstrap_seed`` stream, and every matchup takes all its
  complete pairs on each drawn deck. Deck slices keep the paired bootstrap.
- Subratings per training-style tag are a filtered recomputation over the
  same ledger: only rated games where BOTH seats carry the tag.
- Deck slices (when the ledger holds two or more deck pairings) rebuild the
  leaderboard from each pairing's games alone, with the same anchor and
  prior, through the same code path as the overall table. A ledger with more
  than one pairing and an off-mirror game (an ``all_pairs`` board) slices its
  mirror pairings only and
  adds ``deck_grid`` (``deck_grid.py``): deck-vs-deck scores, deck ratings
  and per-bot robustness. Mirror-only ledgers get neither change.

Two schemas: ``spellbench-leaderboard/v1`` reproduces the v1 artifacts byte
for byte; ``spellbench-leaderboard/v2`` adds per-bot attribution to every row
(overall and deck slices): games played (rated or not), the games halted or
truncated right after the bot's own selection with their rates, and forfeits
by cause (spec 11.5); the markdown gains a "Halts and truncations" section.

Statistics seeds (``spellbench-arena-stats-seed-v1``) derive from the
tournament base seed via one SplitMix64 draw (SplitMix64 as ported in
``ratings.py`` from mtg-kernel ``evaluation_stats.py``), masked into the
protocol integer range (|x| <= 2^53)::

    rating_bootstrap_seed = SM64(base_seed ^ 0x5350_5f42_4f54_5354) & (2**53 - 1)
    matchup_stat_seed(k)  = SM64(base_seed ^ 0x5350_5f4d_4154_4348 ^ k * 0x9e3779b97f4a7c15) & (2**53 - 1)
    deck_slice_seed(k)    = SM64(base_seed ^ 0x5350_5f44_4543_4b53 ^ k * 0x9e3779b97f4a7c15) & (2**53 - 1)

where ``k`` is the matchup's ordinal in sorted ``(a_bot_id, b_bot_id)`` order
for ``matchup_stat_seed``, and the slice's ordinal in ``slices.deck`` for
``deck_slice_seed``. A slice's own stats seeds derive from its
``deck_slice_seed`` exactly as the overall ones derive from ``base_seed``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Sequence

from . import deck_grid, ratings, registry, store

if TYPE_CHECKING:  # annotations only; legacy_v1 imports this module
    from .ledger import LedgerRow
    from .legacy_v1 import LegacyLedgerRow

    _Row = LedgerRow | LegacyLedgerRow  # a v2 ledger row, or a frozen v1 one

_MASK64 = 0xFFFF_FFFF_FFFF_FFFF
_GOLDEN_RATIO_64 = 0x9E37_79B9_7F4A_7C15  # SplitMix64 increment (see ratings.py)
_RATING_BOOTSTRAP_DOMAIN = 0x5350_5F42_4F54_5354
_MATCHUP_STAT_DOMAIN = 0x5350_5F4D_4154_4348
_DECK_SLICE_DOMAIN = 0x5350_5F44_4543_4B53  # "SP_DECKS"
_STATS_SEED_VERSION = "spellbench-arena-stats-seed-v1"
_BT_ALGORITHM = (
    "anchored Bradley-Terry MM (draws count half; anchor fixed at 0.0 log units); "
    "ported from mtg-kernel scripts/experiments/population_v2_cycle4_v1/bt_rating_v1.py"
)
VIRTUAL_DRAWS_PER_MATCHUP = 1

LEADERBOARD_SCHEMA_V1 = "spellbench-leaderboard/v1"
LEADERBOARD_SCHEMA_V2 = "spellbench-leaderboard/v2"

NOTES_V1 = [
    "natural results and forfeits are rated (a forfeit is a loss for the forfeiting bot); truncated and halted games are excluded",
    "games/W/D/L count seat-games: a mirror game is two seat-games for the same bot",
    "the Bradley-Terry fit excludes mirror matchups",
    "prior: each rated matchup adds one virtual drawn game to the fit and every bootstrap refit",
    "ratings, matchup scores, intervals, and sign tests use complete seat-swapped pairs; W/D/L counts every rated game",
    "the paired bootstrap resamples seat-swapped pairs (the CRN unit) within each matchup",
    "subratings per training-style tag are a filtered recomputation over the same ledger",
    "Elo display = rating * 400 / ln(10) + 1000; the anchor displays at exactly 1000",
    "fixed-point integers: rating_log_units_e6 = rating * 1e6, elo_milli = Elo * 1e3",
    "deck slices (when games use more than one deck pairing): each pairing's ratings recomputed from its games alone, with the same anchor and prior and stats seeds derived per slice",
]

# NOTES_V1 with the CRN line replaced (v2 game secrets are independent within a
# pair) and the attribution line appended (spec 11.5).
NOTES_V2 = [
    "natural results and forfeits are rated (a forfeit is a loss for the forfeiting bot); truncated and halted games are excluded",
    "games/W/D/L count seat-games: a mirror game is two seat-games for the same bot",
    "the Bradley-Terry fit excludes mirror matchups",
    "prior: each rated matchup adds one virtual drawn game to the fit and every bootstrap refit",
    "ratings, matchup scores, intervals, and sign tests use complete seat-swapped pairs; W/D/L counts every rated game",
    "the paired bootstrap resamples seat-swapped pairs within each matchup; the two games of a pair have independent game secrets",
    "subratings per training-style tag are a filtered recomputation over the same ledger",
    "Elo display = rating * 400 / ln(10) + 1000; the anchor displays at exactly 1000",
    "fixed-point integers: rating_log_units_e6 = rating * 1e6, elo_milli = Elo * 1e3",
    "deck slices (when games use more than one deck pairing): each pairing's ratings recomputed from its games alone, with the same anchor and prior and stats seeds derived per slice",
    "halt and truncation rates count the games halted or truncated right after the bot's own selection, over every game it played",
]

# Replaces the deck-slices note on a board that publishes none (``deck_slices`` false).
NO_DECK_SLICES_NOTE = (
    "no per-deck ratings are published on this board: each matchup plays too few pairs of one deck pairing to "
    "rate a deck's games on their own; scores by deck are in the deck grid"
)
SCOPED_NO_DECK_SLICES_NOTE = (
    "This board publishes no per-deck bot ratings. Each matchup has too few pairs to rate bots separately by deck."
)

BOOTSTRAP_UNITS = ("pair", "deck")  # the unit the rating and score intervals resample; "pair" is the default

# With ``bootstrap_unit`` "deck", replaces the paired-bootstrap note, and the deck-slices note gains a clause.
DECK_BOOTSTRAP_NOTE = (
    "intervals are deck-resampled: each replicate draws as many decks as the pool holds, with replacement, one "
    "draw shared by all matchups, and takes every complete pair played on each drawn deck (a deck drawn twice "
    "counts twice; the prior's virtual draw is added once per matchup); they measure sensitivity to the deck "
    "mix, not play beyond the pool"
)
DECK_SLICES_PAIR_CLAUSE = "; a slice's intervals resample its seat-swapped pairs (the paired bootstrap)"

_MAX_JSON_INT = (1 << 53) - 1  # artifact integers stay inside the protocol range


def rating_bootstrap_seed(base_seed: int) -> int:
    return ratings.splitmix64_next((base_seed ^ _RATING_BOOTSTRAP_DOMAIN) & _MASK64) & _MAX_JSON_INT


def matchup_stat_seed(base_seed: int, matchup_ordinal: int) -> int:
    mixed = (base_seed ^ _MATCHUP_STAT_DOMAIN ^ (matchup_ordinal * _GOLDEN_RATIO_64)) & _MASK64
    return ratings.splitmix64_next(mixed) & _MAX_JSON_INT


def deck_slice_seed(base_seed: int, ordinal: int) -> int:
    mixed = (base_seed ^ _DECK_SLICE_DOMAIN ^ (ordinal * _GOLDEN_RATIO_64)) & _MASK64
    return ratings.splitmix64_next(mixed) & _MAX_JSON_INT


@dataclass
class _Wdl:
    games: int = 0
    wins: int = 0
    draws: int = 0
    losses: int = 0


@dataclass
class _Matchup:
    a_id: str
    b_id: str
    games: int = 0
    a_wins: int = 0
    draws: int = 0
    b_wins: int = 0
    # pair_index -> {game_index: row}; rated rows only
    pairs: dict[int, dict[int, _Row]] = field(default_factory=dict)

    @property
    def mirror(self) -> bool:
        return self.a_id == self.b_id

    def complete_pair_totals(self) -> tuple[int, ...]:
        """Per-pair half-point totals for `a`, over pairs with both games rated.

        A mirror pair is a wash by construction (the bot holds both seats and
        earns one of the two half-points of every game), so its total is
        always 2 of the pair's 4 half-points.
        """
        totals: list[int] = []
        for pair_index in sorted(self.pairs):
            games = self.pairs[pair_index]
            if set(games) != {0, 1}:
                continue
            if self.mirror:
                totals.append(2)
                continue
            total = 0
            for game_index in (0, 1):
                row = games[game_index]
                if row.winner_bot_id is None:
                    total += 1  # draw: one half-point per game per side
                elif row.winner_bot_id == self.a_id:
                    total += 2
            totals.append(total)
        return tuple(totals)

    def complete_pair_decks(self) -> tuple[bytes, ...]:
        """The pool deck of each complete pair, in ``complete_pair_totals`` order (mirror deck pairings only)."""
        keys: list[bytes] = []
        for pair_index in sorted(self.pairs):
            games = self.pairs[pair_index]
            if set(games) != {0, 1}:
                continue
            first, second = (_mirror_deck_key(games[game_index]) for game_index in (0, 1))
            if first != second:
                raise ValueError(f"pair {pair_index} of {self.a_id} vs {self.b_id} spans two decks")
            keys.append(first)
        return tuple(keys)

    def incomplete_pairs(self) -> int:
        return sum(1 for games in self.pairs.values() if set(games) != {0, 1})

    def complete_pair_record(self) -> tuple[int, int, int]:
        """(a_wins, b_wins, draws) over the games of complete pairs only."""
        a_wins = b_wins = draws = 0
        for games in self.pairs.values():
            if set(games) != {0, 1}:
                continue
            for row in games.values():
                if row.winner_bot_id is None:
                    draws += 1
                elif row.winner_bot_id == self.a_id:
                    a_wins += 1
                else:
                    b_wins += 1
        return a_wins, b_wins, draws


def _mirror_deck_key(row: _Row) -> bytes:
    """The canonical bytes of the one deck both seats of ``row`` played (the deck-block unit)."""
    decks = deck_grid.row_decks(row)
    if decks[0] != decks[1]:
        raise ValueError("the deck-block bootstrap needs mirror deck pairings (a rotating_pool board)")
    return store.canonical_bytes(decks[0])


def _accumulate(
    rows: Sequence[_Row],
) -> tuple[dict[str, _Wdl], dict[str, int], dict[tuple[str, str], _Matchup]]:
    """Per-bot seat-game W/D/L, per-bot forfeit losses, and the matchup panel."""
    wdl: dict[str, _Wdl] = {}
    forfeit_losses: dict[str, int] = {}
    matchups: dict[tuple[str, str], _Matchup] = {}
    for row in rows:
        p0_id = row.bot_id_at("p0")
        p1_id = row.bot_id_at("p1")
        if row.classification == "forfeit":
            assert row.adjudication is not None and row.adjudication.loser_seat is not None
            loser = row.bot_id_at(row.adjudication.loser_seat)
            forfeit_losses[loser] = forfeit_losses.get(loser, 0) + 1
        if not row.rated:
            continue
        mirror = p0_id == p1_id
        for bot_id in {p0_id, p1_id}:
            wdl.setdefault(bot_id, _Wdl())
        if mirror:
            wdl[p0_id].games += 2
            if row.winner_bot_id is None:
                wdl[p0_id].draws += 2
            else:
                wdl[p0_id].wins += 1
                wdl[p0_id].losses += 1
        else:
            wdl[p0_id].games += 1
            wdl[p1_id].games += 1
            if row.winner_bot_id is None:
                wdl[p0_id].draws += 1
                wdl[p1_id].draws += 1
            else:
                loser_id = p1_id if row.winner_bot_id == p0_id else p0_id
                wdl[row.winner_bot_id].wins += 1
                wdl[loser_id].losses += 1
        a_id, b_id = (p0_id, p1_id) if p0_id <= p1_id else (p1_id, p0_id)
        matchup = matchups.setdefault((a_id, b_id), _Matchup(a_id=a_id, b_id=b_id))
        matchup.games += 1
        if mirror:
            if row.winner_bot_id is None:
                matchup.draws += 1
            else:
                matchup.a_wins += 1
                matchup.b_wins += 1
        elif row.winner_bot_id is None:
            matchup.draws += 1
        elif row.winner_bot_id == a_id:
            matchup.a_wins += 1
        else:
            matchup.b_wins += 1
        matchup.pairs.setdefault(row.pair_index, {})[row.pair_slot] = row
    return wdl, forfeit_losses, matchups


@dataclass
class _Attribution:
    """A bot's v2 attribution counts (spec 11.5), over every row, rated or not."""

    games_played: int = 0  # seat-games
    halts: int = 0
    truncations: int = 0
    forfeits_by_cause: dict[str, int] = field(default_factory=dict)


def _attribute(rows: Sequence[_Row]) -> dict[str, _Attribution]:
    """Per-bot games played, halts and truncations after its own selection, forfeits by cause."""
    attributed: dict[str, _Attribution] = {}
    for row in rows:
        p0_id = row.bot_id_at("p0")
        p1_id = row.bot_id_at("p1")
        for bot_id in {p0_id, p1_id}:
            attributed.setdefault(bot_id, _Attribution())
        if p0_id == p1_id:
            attributed[p0_id].games_played += 2
        else:
            attributed[p0_id].games_played += 1
            attributed[p1_id].games_played += 1
        if row.classification in ("halted", "truncated") and row.last_selection is not None:
            entry = attributed.setdefault(row.last_selection.bot_id, _Attribution())
            if row.classification == "halted":
                entry.halts += 1
            else:
                entry.truncations += 1
        if row.classification == "forfeit":
            assert row.adjudication is not None and row.adjudication.loser_seat is not None
            entry = attributed.setdefault(row.bot_id_at(row.adjudication.loser_seat), _Attribution())
            cause = row.adjudication.cause
            entry.forfeits_by_cause[cause] = entry.forfeits_by_cause.get(cause, 0) + 1
    return attributed


def _rational(num: int, den: int) -> dict[str, int]:
    return {"num": num, "den": den}


def _exact_probability(num: int, den: int) -> dict[str, int | str]:
    """Retain exact tails larger than canonical JSON's safe integer range."""
    if max(abs(num), den) > (1 << 53) - 1:
        return {"num": str(num), "den": str(den)}
    return _rational(num, den)


def _rate(num: int, den: int) -> dict[str, int] | None:
    """An attribution rate; null when the bot played no games."""
    return None if den == 0 else _rational(num, den)


def _prior_pair_records(matchups: Sequence[_Matchup]) -> list[ratings.PairRecord]:
    """Fit inputs for the rated (non-mirror) matchups, prior draws included.

    The sample is complete seat-swapped pairs, the same one the bootstrap
    resamples, so every published estimate and interval shares one sample.
    """
    records = []
    for matchup in matchups:
        if matchup.mirror or not matchup.complete_pair_totals():
            continue
        a_wins, b_wins, draws = matchup.complete_pair_record()
        records.append(
            ratings.PairRecord(
                a_id=matchup.a_id,
                b_id=matchup.b_id,
                a_wins=a_wins,
                b_wins=b_wins,
                draws=draws + VIRTUAL_DRAWS_PER_MATCHUP,
            )
        )
    return records


def _fit_or_none(
    pair_records: list[ratings.PairRecord], anchor_bot_id: str
) -> tuple[ratings.BtFit | None, str | None]:
    try:
        return ratings.fit_bt_ratings(pair_records, anchor_bot_id), None
    except ratings.BtRatingError as exc:
        return None, str(exc)


def build_leaderboard(
    rows: Sequence[_Row],
    entries: Sequence[registry.RegistryEntry],
    *,
    anchor_bot_id: str,
    base_seed: int,
    bootstrap_replicates: int,
    format: str,
    schema: str,
    withheld: str | None = None,
    deck_slices: bool = True,
    bootstrap_unit: str = "pair",
    scoped_deck_notes: bool = False,
) -> tuple[dict[str, Any], str]:
    """Build the leaderboard JSON document and the markdown rendering.

    ``schema`` is required. ``LEADERBOARD_SCHEMA_V1`` reproduces the v1
    artifacts byte for byte; ``LEADERBOARD_SCHEMA_V2`` adds per-bot halt and
    truncation attribution (spec 11.5) and the v2 notes.

    ``withheld`` is the reason a run publishes no rating (it failed its
    board's validity unit, ``validity.py``): the document then has status
    ``withheld`` and keeps the game counts, each bot's W/D/L and attribution
    and the matchup records (their observed scores and score intervals,
    which are not ratings), with no rating, rating interval, rank,
    subrating, deck slice or deck grid.

    ``deck_slices`` false publishes no per-deck bot ratings (``slices.deck`` is
    empty, and the notes say so): a board that plays one pair per deck
    pairing and matchup has too few games per deck to rate them alone. The
    deck grid, which reports scores by deck, is unchanged. ``scoped_deck_notes``
    selects the revised wording for both sections. Older configs reproduce
    the original JSON and Markdown.

    ``bootstrap_unit`` "deck" (a rotating-pool mirror ledger only) makes the
    overall rating and matchup score intervals resample whole decks
    (``ratings.deck_block_*``) and records the unit in ``bt.bootstrap_unit``;
    deck slices keep the paired bootstrap. The default "pair" leaves every
    byte as before.
    """
    if schema not in (LEADERBOARD_SCHEMA_V1, LEADERBOARD_SCHEMA_V2):
        raise ValueError(f"unknown leaderboard schema: {schema!r}")
    if bootstrap_unit not in BOOTSTRAP_UNITS:
        raise ValueError(f"unknown bootstrap unit: {bootstrap_unit!r}")
    if withheld is not None:
        document = _withheld_document(rows, entries, anchor_bot_id=anchor_bot_id, base_seed=base_seed,
                                      bootstrap_replicates=bootstrap_replicates, format=format, schema=schema,
                                      reason=withheld, bootstrap_unit=bootstrap_unit)
        return document, render_markdown(document)
    document = _build_document(
        rows,
        entries,
        anchor_bot_id=anchor_bot_id,
        base_seed=base_seed,
        bootstrap_replicates=bootstrap_replicates,
        format=format,
        schema=schema,
        bootstrap_unit=bootstrap_unit,
    )
    grid = deck_grid.build_deck_grid(
        rows, document["rows"], base_seed=base_seed, bootstrap_replicates=bootstrap_replicates,
        scoped_deck_notes=scoped_deck_notes)
    if grid is not None:  # absent for mirror-only ledgers, so their artifacts keep their bytes
        document["deck_grid"] = grid
    if not deck_slices:
        document["slices"] = {"deck": []}
        no_slices = SCOPED_NO_DECK_SLICES_NOTE if scoped_deck_notes else NO_DECK_SLICES_NOTE
        document["notes"] = [no_slices if note.startswith("deck slices ") else note
                             for note in document["notes"]]
        return document, render_markdown(document)
    document["slices"] = {
        "deck": _deck_slices(
            rows,
            entries,
            anchor_bot_id=anchor_bot_id,
            base_seed=base_seed,
            bootstrap_replicates=bootstrap_replicates,
            format=format,
            schema=schema,
        )
    }
    return document, render_markdown(document)


def _build_document(
    rows: Sequence[_Row],
    entries: Sequence[registry.RegistryEntry],
    *,
    anchor_bot_id: str,
    base_seed: int,
    bootstrap_replicates: int,
    format: str,
    schema: str,
    bootstrap_unit: str = "pair",
) -> dict[str, Any]:
    """The leaderboard document for ``rows``, without deck slices."""
    by_id = {entry.bot_id: entry for entry in entries}
    if anchor_bot_id not in by_id:
        raise ValueError(f"anchor bot_id is not in the registry: {anchor_bot_id!r}")
    counts = {"total": len(rows), "rated": 0, "truncated": 0, "halted": 0, "forfeit": 0}
    for row in rows:
        if row.rated:
            counts["rated"] += 1
        if row.classification != "natural":
            counts[row.classification] += 1

    wdl, forfeit_losses, matchups = _accumulate(rows)
    attribution = _attribute(rows) if schema == LEADERBOARD_SCHEMA_V2 else {}
    ordered_matchups = [matchups[key] for key in sorted(matchups)]

    # ---------------- deck-block draws (bootstrap_unit "deck" only) ----------------
    deck_blocks = bootstrap_unit == "deck"
    deck_index: dict[bytes, int] = {}
    deck_draws: tuple[tuple[int, ...], ...] = ()
    if deck_blocks:
        # Every row counts toward the pool, rated or not, so a deck whose games all failed still draws as empty.
        deck_index = {key: index for index, key in enumerate(sorted({_mirror_deck_key(row) for row in rows}))}
        if deck_index:
            deck_draws = ratings.deck_block_draws(len(deck_index), rating_bootstrap_seed(base_seed),
                                                  bootstrap_replicates)

    # ---------------- matchup panel (paired stats) ----------------
    matchup_entries: list[dict[str, Any]] = []
    matchup_pairs_for_bootstrap: list[ratings.MatchupPairs] = []
    for ordinal, matchup in enumerate(ordered_matchups):
        totals = matchup.complete_pair_totals()
        if matchup.mirror:
            a_score = _rational(1, 2) if matchup.games else None  # always a wash
        elif totals:
            a_score = _rational(sum(totals), 4 * len(totals))  # complete pairs
        else:
            a_score = None
        entry: dict[str, Any] = {
            "a_bot_id": matchup.a_id,
            "b_bot_id": matchup.b_id,
            "a_name": by_id[matchup.a_id].name if matchup.a_id in by_id else matchup.a_id,
            "b_name": by_id[matchup.b_id].name if matchup.b_id in by_id else matchup.b_id,
            "games": matchup.games,
            "a_wins": matchup.a_wins,
            "draws": matchup.draws,
            "b_wins": matchup.b_wins,
            "complete_pairs": len(totals),
            "incomplete_pairs": matchup.incomplete_pairs(),
            "a_score": a_score,
            "a_score_ci95": None,
            "sign_test": None,
        }
        if totals and not matchup.mirror:
            blocks = tuple(deck_index[key] for key in matchup.complete_pair_decks()) if deck_blocks else ()
            pairs = ratings.MatchupPairs(a_id=matchup.a_id, b_id=matchup.b_id, pair_totals=totals,
                                         pair_blocks=blocks)
            if deck_blocks:
                interval = ratings.deck_block_score_interval(pairs, deck_draws, len(deck_index))
                if interval.lower is not None and interval.upper is not None:
                    entry["a_score_ci95"] = {
                        "lower": _rational(interval.lower.numerator, interval.lower.denominator),
                        "upper": _rational(interval.upper.numerator, interval.upper.denominator),
                        "seed": rating_bootstrap_seed(base_seed),
                        "replicates": interval.replicates,
                        "empty_replicates": interval.empty_replicates,
                    }
            else:
                seed = matchup_stat_seed(base_seed, ordinal)
                summary = ratings.bootstrap_pair_half_points(totals, seed, bootstrap_replicates)
                entry["a_score_ci95"] = {
                    "lower": _rational(summary.lower_sum, summary.denominator),
                    "upper": _rational(summary.upper_sum, summary.denominator),
                    "seed": summary.bootstrap_seed,
                    "replicates": summary.bootstrap_replicates,
                }
            sign = ratings.exact_two_sided_sign_test(totals)
            entry["sign_test"] = {
                "wins": sign.wins,
                "losses": sign.losses,
                "ties": sign.ties,
                "p_value": _exact_probability(sign.p_value_numerator, sign.p_value_denominator),
            }
            matchup_pairs_for_bootstrap.append(pairs)
        matchup_entries.append(entry)

    # ---------------- anchored BT fit over the whole panel ----------------
    pair_records = _prior_pair_records(ordered_matchups)
    if not pair_records:
        status, fit, fit_error = "no_rated_games", None, None
    else:
        fit, fit_error = _fit_or_none(pair_records, anchor_bot_id)
        status = "ok" if fit is not None else "fit_failed"

    # ---------------- paired bootstrap over refits ----------------
    bootstrap_doc: dict[str, Any]
    intervals: dict[str, tuple[float, float]] = {}
    if fit is None:
        bootstrap_doc = {"status": "not_applicable", "replicates": bootstrap_replicates, "failed_replicates": 0, "seed": None}
    elif not matchup_pairs_for_bootstrap:
        bootstrap_doc = {"status": "no_complete_pairs", "replicates": bootstrap_replicates, "failed_replicates": 0, "seed": None}
    else:
        seed = rating_bootstrap_seed(base_seed)
        try:
            if deck_blocks:
                boot = ratings.deck_block_rating_bootstrap(
                    matchup_pairs_for_bootstrap,
                    anchor_bot_id,
                    draws=deck_draws,
                    deck_count=len(deck_index),
                    virtual_draws=VIRTUAL_DRAWS_PER_MATCHUP,
                )
            else:
                boot = ratings.paired_rating_bootstrap(
                    matchup_pairs_for_bootstrap,
                    anchor_bot_id,
                    bootstrap_seed=seed,
                    bootstrap_replicates=bootstrap_replicates,
                    virtual_draws=VIRTUAL_DRAWS_PER_MATCHUP,
                )
        except ratings.BtRatingError:
            bootstrap_doc = {"status": "bootstrap_failed", "replicates": bootstrap_replicates, "failed_replicates": bootstrap_replicates, "seed": seed}
        else:
            intervals = {bot_id: (lo, hi) for bot_id, lo, hi in boot.intervals}
            bootstrap_doc = {
                "status": "ok",
                "replicates": boot.replicates,
                "failed_replicates": boot.failed_replicates,
                "seed": seed,
            }

    # ---------------- leaderboard rows ----------------
    ratings_map: dict[str, float] = {}
    if fit is not None:
        ratings_map = dict(fit.ratings_log_units)
    table_rows: list[dict[str, Any]] = []
    for entry in sorted(entries, key=lambda item: item.bot_id):
        bot_wdl = wdl.get(entry.bot_id, _Wdl())
        rating = ratings_map.get(entry.bot_id)
        ci = intervals.get(entry.bot_id)
        table_row: dict[str, Any] = {
            "rank": None,  # assigned after sorting
            "bot_id": entry.bot_id,
            "name": entry.name,
            "version": entry.version,
            "training_style_tags": list(entry.training_style_tags),
            "rated": rating is not None,
            "rating_log_units_e6": None if rating is None else ratings.rating_e6(rating),
            "elo_milli": None if rating is None else ratings.elo_milli(rating),
            "ci95_log_units_e6": (
                None if ci is None else [ratings.rating_e6(ci[0]), ratings.rating_e6(ci[1])]
            ),
            "ci95_elo_milli": (
                None if ci is None else [ratings.elo_milli(ci[0]), ratings.elo_milli(ci[1])]
            ),
            "games": bot_wdl.games,
            "wins": bot_wdl.wins,
            "draws": bot_wdl.draws,
            "losses": bot_wdl.losses,
            "forfeit_losses": forfeit_losses.get(entry.bot_id, 0),
        }
        if schema == LEADERBOARD_SCHEMA_V2:
            stats = attribution.get(entry.bot_id, _Attribution())
            table_row.update(
                {
                    "games_played": stats.games_played,
                    "halts_attributed": stats.halts,
                    "truncations_attributed": stats.truncations,
                    "halt_rate": _rate(stats.halts, stats.games_played),
                    "truncation_rate": _rate(stats.truncations, stats.games_played),
                    "forfeits_by_cause": dict(sorted(stats.forfeits_by_cause.items())),
                }
            )
        table_rows.append(table_row)
    rated_rows = sorted(
        (row for row in table_rows if row["rated"]),
        key=lambda row: (-row["rating_log_units_e6"], row["bot_id"]),
    )
    for rank, row in enumerate(rated_rows, start=1):
        row["rank"] = rank
    unrated_rows = sorted((row for row in table_rows if not row["rated"]), key=lambda row: row["bot_id"])
    table_rows = rated_rows + unrated_rows

    # ---------------- subratings per training-style tag ----------------
    tags = sorted({tag for entry in entries for tag in entry.training_style_tags})
    subratings: list[dict[str, Any]] = []
    for tag in tags:
        subratings.append(_build_subrating(tag, rows, entries, anchor_bot_id))

    anchor = by_id[anchor_bot_id]
    document: dict[str, Any] = {
        "schema": schema,
        "format": format,
        "status": status,
        "fit_error": fit_error,
        "anchor": {"bot_id": anchor.bot_id, "name": anchor.name, "version": anchor.version},
        "games": counts,
        "bt": {
            "algorithm": _BT_ALGORITHM,
            "anchor_bot_id": anchor_bot_id,
            "virtual_draws_per_matchup": VIRTUAL_DRAWS_PER_MATCHUP,
            "iterations": None if fit is None else fit.iterations,
            "rating_bootstrap": bootstrap_doc,
            "stats_seed_version": _STATS_SEED_VERSION,
        },
        "rows": table_rows,
        "matchups": matchup_entries,
        "subratings": subratings,
        "notes": NOTES_V2 if schema == LEADERBOARD_SCHEMA_V2 else NOTES_V1,
    }
    if deck_blocks:  # written only for the deck unit, so pair-unit documents keep their bytes
        document["bt"]["bootstrap_unit"] = "deck"
        document["notes"] = [
            DECK_BOOTSTRAP_NOTE if note.startswith("the paired bootstrap resamples")
            else note + DECK_SLICES_PAIR_CLAUSE if note.startswith("deck slices ")
            else note
            for note in document["notes"]
        ]
    return document


def _withheld_document(
    rows: Sequence[_Row],
    entries: Sequence[registry.RegistryEntry],
    *,
    anchor_bot_id: str,
    base_seed: int,
    bootstrap_replicates: int,
    format: str,
    schema: str,
    reason: str,
    bootstrap_unit: str = "pair",
) -> dict[str, Any]:
    """The document of a run that publishes no rating: what was played, and nothing fitted from it."""
    document = _build_document(rows, entries, anchor_bot_id=anchor_bot_id, base_seed=base_seed,
                               bootstrap_replicates=bootstrap_replicates, format=format, schema=schema,
                               bootstrap_unit=bootstrap_unit)
    document["status"] = "withheld"
    document["fit_error"] = None
    document["bt"]["iterations"] = None
    document["bt"]["rating_bootstrap"] = {"status": "not_applicable", "replicates": bootstrap_replicates,
                                          "failed_replicates": 0, "seed": None}
    for row in document["rows"]:
        row.update(rank=None, rated=False, rating_log_units_e6=None, elo_milli=None, ci95_log_units_e6=None,
                   ci95_elo_milli=None)
    document["rows"].sort(key=lambda row: row["bot_id"])
    document["subratings"] = []
    document["slices"] = {"deck": []}
    document["withheld"] = {"reason": reason}
    document["notes"] = [*document["notes"], f"no rating is published from this run: it {reason}"]
    return document


_deck_label = deck_grid.deck_label


def _pairing_label(decks: Sequence[dict[str, Any]]) -> str:
    first, second = (_deck_label(deck) for deck in decks)
    return first if decks[0] == decks[1] else f"{first} vs {second}"


def _deck_slices(
    rows: Sequence[_Row],
    entries: Sequence[registry.RegistryEntry],
    *,
    anchor_bot_id: str,
    base_seed: int,
    bootstrap_replicates: int,
    format: str,
    schema: str,
) -> list[dict[str, Any]]:
    """Per-deck-pairing ratings; empty unless the ledger holds two or more pairings."""
    groups: dict[bytes, list[_Row]] = {}
    decks_by_key: dict[bytes, list[dict[str, Any]]] = {}
    mirrors_only = deck_grid.is_grid(rows)  # a full grid slices its mirrors; deck_grid covers the rest
    for row in rows:
        # v2 rows carry LedgerDeck dataclasses, which canonical_bytes rejects:
        # normalize each row's decks once and use them everywhere (R2-8).
        decks = deck_grid.row_decks(row)
        if mirrors_only and decks[0] != decks[1]:
            continue
        key = store.canonical_bytes(decks)
        groups.setdefault(key, []).append(row)
        decks_by_key.setdefault(key, decks)
    if len(groups) < 2:
        return []
    slices = []
    for ordinal, key in enumerate(sorted(groups)):
        pairing_rows = groups[key]
        decks = decks_by_key[key]
        document = _build_document(
            pairing_rows,
            entries,
            anchor_bot_id=anchor_bot_id,
            base_seed=deck_slice_seed(base_seed, ordinal),
            bootstrap_replicates=bootstrap_replicates,
            format=format,
            schema=schema,
        )
        slices.append(
            {
                "label": _pairing_label(decks),
                "decks": decks,
                "status": document["status"],
                "fit_error": document["fit_error"],
                "games": document["games"],
                "rating_bootstrap": document["bt"]["rating_bootstrap"],
                "rows": document["rows"],
            }
        )
    return slices


def _build_subrating(
    tag: str,
    rows: Sequence[_Row],
    entries: Sequence[registry.RegistryEntry],
    anchor_bot_id: str,
) -> dict[str, Any]:
    """One training-style subrating: a filtered recomputation over the ledger."""
    participants = {entry.bot_id for entry in entries if tag in entry.training_style_tags}
    name_of = {entry.bot_id: entry.name for entry in entries}
    version_of = {entry.bot_id: entry.version for entry in entries}
    doc: dict[str, Any] = {
        "tag": tag,
        "status": "skipped",
        "reason": None,
        "anchor_bot_id": None,
        "rows": [],
    }
    if len(participants) < 2:
        doc["reason"] = "fewer_than_two_bots"
        return doc
    slice_rows = [
        row
        for row in rows
        if row.rated and row.bot_id_at("p0") in participants and row.bot_id_at("p1") in participants
    ]
    if not slice_rows:
        doc["reason"] = "no_rated_games"
        return doc
    slice_wdl, _, slice_matchups = _accumulate(slice_rows)
    pair_records = _prior_pair_records([slice_matchups[key] for key in sorted(slice_matchups)])
    if not pair_records:
        doc["reason"] = "no_rated_games"
        return doc
    slice_ids = sorted({record.a_id for record in pair_records} | {record.b_id for record in pair_records})
    slice_anchor = anchor_bot_id if anchor_bot_id in slice_ids else slice_ids[0]
    fit, fit_error = _fit_or_none(pair_records, slice_anchor)
    if fit is None:
        doc["reason"] = f"fit_failed: {fit_error}"
        return doc
    slice_ratings = dict(fit.ratings_log_units)
    sub_rows = []
    for bot_id in slice_ids:
        bot_wdl = slice_wdl.get(bot_id, _Wdl())
        sub_rows.append(
            {
                "bot_id": bot_id,
                "name": name_of.get(bot_id, bot_id),
                "version": version_of.get(bot_id, ""),
                "rating_log_units_e6": ratings.rating_e6(slice_ratings[bot_id]),
                "elo_milli": ratings.elo_milli(slice_ratings[bot_id]),
                "games": bot_wdl.games,
                "wins": bot_wdl.wins,
                "draws": bot_wdl.draws,
                "losses": bot_wdl.losses,
            }
        )
    sub_rows.sort(key=lambda row: (-row["rating_log_units_e6"], row["bot_id"]))
    doc.update(
        {
            "status": "ok",
            "anchor_bot_id": slice_anchor,
            "rows": sub_rows,
        }
    )
    return doc


# ---------------------------------------------------------------------------
# Markdown rendering (deterministic; derived from the JSON document)
# ---------------------------------------------------------------------------


def _fmt_e6(value: int | None) -> str:
    return "-" if value is None else f"{value / 1_000_000:.6f}"


def _fmt_milli(value: int | None) -> str:
    return "-" if value is None else f"{value / 1000:.1f}"


def _fmt_ci(ci: list[int] | None) -> str:
    if ci is None:
        return "-"
    return f"[{_fmt_milli(ci[0])}, {_fmt_milli(ci[1])}]"


def _fmt_rational(value: dict[str, int | str] | None, digits: int = 4) -> str:
    if value is None:
        return "-"
    return f"{int(value['num']) / int(value['den']):.{digits}f}"


def _fmt_rate(value: dict[str, int] | None) -> str:
    """A v2 attribution rate to three places, or ``-`` with no games."""
    return "-" if value is None else f"{value['num'] / value['den']:.3f}"


_TABLE_HEADER = "| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |"
_TABLE_RULE = "| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |"


def _table_row(row: dict[str, Any]) -> str:
    rank = "-" if row["rank"] is None else str(row["rank"])
    return (
        f"| {rank} | {row['name']} {row['version']} | {_fmt_e6(row['rating_log_units_e6'])} "
        f"| {_fmt_milli(row['elo_milli'])} | {_fmt_ci(row['ci95_elo_milli'])} "
        f"| {row['games']} | {row['wins']} | {row['draws']} | {row['losses']} "
        f"| {row['forfeit_losses']} |"
    )


def render_markdown(document: dict[str, Any]) -> str:
    anchor = document["anchor"]
    counts = document["games"]
    boot = document["bt"]["rating_bootstrap"]
    lines = [
        f"# Spellbench leaderboard: {document['format']}",
        "",
        f"- Games: {counts['total']} played, {counts['rated']} rated "
        f"(forfeits rated as losses: {counts['forfeit']}; unrated: truncated {counts['truncated']}, "
        f"halted {counts['halted']})",
        f"- Anchor: {anchor['name']} {anchor['version']}, fixed at 0.000000 log units (Elo display 1000.0)",
        f"- Status: {document['status']}"
        + (f" ({document['fit_error']})" if document["fit_error"] else "")
        + (f" (no rating is published from this run: it {document['withheld']['reason']})"
           if "withheld" in document else ""),
        f"- Rating: anchored Bradley-Terry MM, draws count half, "
        f"{document['bt']['virtual_draws_per_matchup']} virtual draw(s) per matchup; "
        + ("CI95: deck-resampled bootstrap (pool decks drawn with replacement, one draw shared by all matchups) "
           if document["bt"].get("bootstrap_unit") == "deck" else "CI95: paired bootstrap over seat-swapped pairs ")
        + f"({boot['replicates']} replicates, {boot['failed_replicates']} failed, status {boot['status']})",
        "",
        _TABLE_HEADER,
        _TABLE_RULE,
    ]
    lines += [_table_row(row) for row in document["rows"]]
    lines += [
        "",
        "## Matchups (W/D/L from bot A's perspective, rated games)",
        "",
        "| Bot A | Bot B | Games | A wins | Draws | B wins | A score | A score CI95 | Sign test p |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |",
    ]
    for matchup in document["matchups"]:
        ci = matchup["a_score_ci95"]
        ci_text = "-"
        if ci is not None:
            ci_text = f"[{_fmt_rational(ci['lower'])}, {_fmt_rational(ci['upper'])}]"
        sign = matchup["sign_test"]
        p_text = "-" if sign is None else _fmt_rational(sign["p_value"])
        lines.append(
            f"| {matchup['a_name']} | {matchup['b_name']} | {matchup['games']} "
            f"| {matchup['a_wins']} | {matchup['draws']} | {matchup['b_wins']} "
            f"| {_fmt_rational(matchup['a_score'])} | {ci_text} | {p_text} |"
        )
    if document["subratings"]:
        lines += ["", "## Subratings by training-style tag", ""]
        for sub in document["subratings"]:
            lines.append(f"### tag: {sub['tag']}")
            lines.append("")
            if sub["status"] != "ok":
                lines.append(f"skipped: {sub['reason']}")
                lines.append("")
                continue
            lines += [
                "| Bot | Rating | Elo | Games | W | D | L |",
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
            for row in sub["rows"]:
                lines.append(
                    f"| {row['name']} {row['version']} | {_fmt_e6(row['rating_log_units_e6'])} "
                    f"| {_fmt_milli(row['elo_milli'])} | {row['games']} | {row['wins']} "
                    f"| {row['draws']} | {row['losses']} |"
                )
            lines.append("")
    deck_slices = document["slices"]["deck"]
    if deck_slices:
        if lines[-1]:  # the subratings end with a blank line; the matchup table does not
            lines.append("")
        lines += ["## By deck", ""]
        for deck_slice in deck_slices:
            lines += [f"### {deck_slice['label']}", ""]
            if deck_slice["status"] != "ok":
                reason = deck_slice["status"]
                if deck_slice["fit_error"]:
                    reason += f" ({deck_slice['fit_error']})"
                lines += [f"skipped: {reason}", ""]
                continue
            lines += [_TABLE_HEADER, _TABLE_RULE]
            lines += [_table_row(row) for row in deck_slice["rows"]]
            lines.append("")
    if "deck_grid" in document:
        lines += deck_grid.render_markdown(document["deck_grid"])
        while lines[-1] == "":
            lines.pop()
        if document["schema"] != LEADERBOARD_SCHEMA_V2:
            lines.append("")
    if document["schema"] == LEADERBOARD_SCHEMA_V2:
        if lines[-1]:  # the deck slices and subratings end with a blank line; the matchup table does not
            lines.append("")
        lines += [
            "## Halts and truncations after each bot's selection",
            "",
            "| Bot | Games | Halts | Halt rate | Truncations | Truncation rate |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
        for row in document["rows"]:
            lines.append(
                f"| {row['name']} {row['version']} | {row['games_played']} | {row['halts_attributed']} "
                f"| {_fmt_rate(row['halt_rate'])} | {row['truncations_attributed']} "
                f"| {_fmt_rate(row['truncation_rate'])} |"
            )
        lines.append("")
    lines += ["## Notes", ""]
    lines += [f"- {note}" for note in document["notes"] + document.get("deck_grid", {}).get("notes", [])]
    lines.append("")
    return "\n".join(lines)
