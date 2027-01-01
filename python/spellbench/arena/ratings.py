"""Tournament ratings: anchored Bradley-Terry MM fit, paired bootstrap, sign test.

The Bradley-Terry MM iteration is ported from mtg-kernel
``scripts/experiments/population_v2_cycle4_v1/bt_rating_v1.py``
(``fit_bt_ratings``), with the maintainer's attribution: draws count half (the standard
Davidson-free reduction), one declared anchor identity is fixed at 0.0 log
units, and the fit fails closed on schema violations, a disconnected
comparison graph, degenerate records, or non-convergence.

The paired bootstrap (percentile 95% CI over resampled pair totals) and the
exact two-sided sign test are ported from mtg-kernel
``python/mtg_kernel_rl/evaluation_stats.py`` (``bootstrap_pair_half_points``,
``exact_two_sided_sign_test`` and their private helpers, including the
private ``_SplitMix64``), with the maintainer's attribution.

Elo-scale display conversion: ``rating * 400 / ln(10) + 1000``; the anchor
displays at exactly 1000.0. Artifacts store fixed-point integers: log-unit
ratings times 1e6 (``*_e6``) and Elo displays times 1e3 (``*_milli``).

The deck-block bootstrap (``deck_block_*``) is spellbench's own: on a
rotating-pool mirror board it resamples the pool's decks, each with all its
pairs, through the same SplitMix64 stream and unbiased index.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Callable, Iterable, Iterator, Mapping, Sequence, Set

# ---------------------------------------------------------------------------
# Anchored Bradley-Terry MM fit (ported from bt_rating_v1.py)
# ---------------------------------------------------------------------------

# Convergence is judged in LOG space (max |log(updated) - log(old)|), exactly
# as in the mtg-kernel source; see the attribution note above.
MAX_ITERATIONS = 200_000
LOG_CONVERGENCE_EPSILON = 1e-10

ELO_DISPLAY_BASE = 1000.0
ELO_DISPLAY_SCALE = 400.0 / math.log(10.0)


class BtRatingError(ValueError):
    pass


@dataclass(frozen=True)
class PairRecord:
    """Aggregated terminal W/D/L for one ordered pair of distinct identities."""

    a_id: str
    b_id: str
    a_wins: int
    b_wins: int
    draws: int

    def __post_init__(self) -> None:
        if type(self.a_id) is not str or not self.a_id or type(self.b_id) is not str or not self.b_id:
            raise BtRatingError("invalid pair ids")
        if self.a_id == self.b_id:
            raise BtRatingError("pair ids must differ (mirror matchups cannot be rated)")
        for count in (self.a_wins, self.b_wins, self.draws):
            if type(count) is not int or count < 0:
                raise BtRatingError("invalid pair counts")
        if self.a_wins + self.b_wins + self.draws == 0:
            raise BtRatingError(f"empty pair {self.a_id} vs {self.b_id}")


@dataclass(frozen=True)
class _ScorePair:
    a_id: str
    b_id: str
    a_score: float
    b_score: float


@dataclass(frozen=True)
class BtFit:
    reference_id: str
    iterations: int
    ratings_log_units: tuple[tuple[str, float], ...]  # sorted by id
    strengths: tuple[tuple[str, float], ...]  # sorted by id

    def rating(self, bot_id: str) -> float:
        return dict(self.ratings_log_units)[bot_id]


def _connected(ids: list[str], pairs: Sequence[_ScorePair]) -> bool:
    adjacency: dict[str, set[str]] = {model_id: set() for model_id in ids}
    for pair in pairs:
        adjacency[pair.a_id].add(pair.b_id)
        adjacency[pair.b_id].add(pair.a_id)
    seen = {ids[0]}
    frontier = [ids[0]]
    while frontier:
        for neighbor in adjacency[frontier.pop()]:
            if neighbor not in seen:
                seen.add(neighbor)
                frontier.append(neighbor)
    return len(seen) == len(ids)


def _fit_score_pairs(pairs: Sequence[_ScorePair], reference_id: str) -> BtFit:
    """The MM iteration proper; shared by the public fit and bootstrap refits."""
    if not pairs:
        raise BtRatingError("missing pairs")
    if type(reference_id) is not str or not reference_id:
        raise BtRatingError("missing reference_id")
    ids = sorted({pair.a_id for pair in pairs} | {pair.b_id for pair in pairs})
    if reference_id not in ids:
        raise BtRatingError("reference_id has no games")
    if not _connected(ids, pairs):
        raise BtRatingError("comparison graph is disconnected")
    score: dict[str, float] = {model_id: 0.0 for model_id in ids}
    counter: dict[str, float] = {model_id: 0.0 for model_id in ids}
    for pair in pairs:
        score[pair.a_id] += pair.a_score
        counter[pair.a_id] += pair.b_score
        score[pair.b_id] += pair.b_score
        counter[pair.b_id] += pair.a_score
    for model_id in ids:
        if score[model_id] == 0.0 or counter[model_id] == 0.0:
            raise BtRatingError(f"degenerate record for {model_id}")

    # Bootstraps run this loop thousands of times, so bots are numbered (in the order of ``ids``) and each bot's
    # opponents and game counts are listed once. Published boards are checked byte for byte, so the terms are added
    # one by one in the order of ``pairs``: another order rounds differently, and so does ``sum`` since Python 3.12.
    place = {model_id: i for i, model_id in enumerate(ids)}
    played: list[list[tuple[int, float]]] = [[] for _ in ids]
    for pair in pairs:
        a, b, games = place[pair.a_id], place[pair.b_id], pair.a_score + pair.b_score
        played[a].append((b, games))
        played[b].append((a, games))
    rows = [(score[model_id], opponents) for model_id, opponents in zip(ids, played)]
    reference = place[reference_id]
    log = math.log

    strengths = [1.0] * len(ids)
    logs = [0.0] * len(ids)
    iterations = 0
    for iteration in range(1, MAX_ITERATIONS + 1):
        iterations = iteration
        updated = []
        for own, (points, opponents) in zip(strengths, rows):
            denominator = 0.0
            for other, games in opponents:
                denominator += games / (own + strengths[other])
            updated.append(points / denominator)
        normalizer = updated[reference]
        strengths = [value / normalizer for value in updated]
        before, logs = logs, [log(value) for value in strengths]
        if max([abs(new - old) for new, old in zip(logs, before)]) < LOG_CONVERGENCE_EPSILON:
            break
    else:
        raise BtRatingError("MM iteration did not converge")

    return BtFit(
        reference_id=reference_id,
        iterations=iterations,
        ratings_log_units=tuple(zip(ids, logs)),
        strengths=tuple(zip(ids, strengths)),
    )


def fit_bt_ratings(pairs: Sequence[PairRecord], reference_id: str) -> BtFit:
    """Fit anchored Bradley-Terry ratings; draws count half a win per side.

    Fails closed on: invalid records, a reference id absent from the pairs, a
    disconnected comparison graph, any model with zero total score or zero
    total counter-score (its rating would diverge to +/- infinity), or
    non-convergence within MAX_ITERATIONS.
    """
    score_pairs = [
        _ScorePair(
            a_id=pair.a_id,
            b_id=pair.b_id,
            a_score=pair.a_wins + pair.draws / 2.0,
            b_score=pair.b_wins + pair.draws / 2.0,
        )
        for pair in pairs
    ]
    return _fit_score_pairs(score_pairs, reference_id)


def elo_display(rating_log_units: float) -> float:
    """Elo-scale display: the anchor (0.0 log units) shows exactly 1000."""
    return rating_log_units * ELO_DISPLAY_SCALE + ELO_DISPLAY_BASE


def rating_e6(rating_log_units: float) -> int:
    """Fixed-point log-unit rating for canonical artifacts (round-half-even)."""
    return int(round(rating_log_units * 1_000_000))


def elo_milli(rating_log_units: float) -> int:
    """Fixed-point Elo display for canonical artifacts (round-half-even)."""
    return int(round(elo_display(rating_log_units) * 1000))


# ---------------------------------------------------------------------------
# Paired bootstrap and exact sign test (ported from evaluation_stats.py)
# ---------------------------------------------------------------------------

_MASK64 = 0xFFFF_FFFF_FFFF_FFFF
_UINT64_CARDINALITY = 1 << 64
_GOLDEN_RATIO_64 = 0x9E37_79B9_7F4A_7C15
_MAX_PAIR_COUNT = 50_000
_MIN_BOOTSTRAP_REPLICATES = 1_000
_MAX_BOOTSTRAP_REPLICATES = 100_000
_MAX_BOOTSTRAP_DRAWS = 50_000_000

# Public limits, so configs can be checked before any game is played.
MAX_PAIR_COUNT = _MAX_PAIR_COUNT
MAX_BOOTSTRAP_DRAWS = _MAX_BOOTSTRAP_DRAWS


class _SplitMix64:
    """Ported from mtg-kernel evaluation_stats.py (private _SplitMix64)."""

    def __init__(self, seed: int) -> None:
        self._state = _validate_uint64(seed, "seed")

    def next_u64(self) -> int:
        self._state = (self._state + _GOLDEN_RATIO_64) & _MASK64
        value = self._state
        value = ((value ^ (value >> 30)) * 0xBF58_476D_1CE4_E5B9) & _MASK64
        value = ((value ^ (value >> 27)) * 0x94D0_49BB_1331_11EB) & _MASK64
        return (value ^ (value >> 31)) & _MASK64


def _validate_uint64(value: Any, name: str) -> int:
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer and not bool")
    if value < 0 or value > _MASK64:
        raise ValueError(f"{name} must be in [0, 2**64 - 1]")
    return value


def _validate_pair_half_points(pair_half_points: Iterable[int]) -> tuple[int, ...]:
    """Materialize one ordered observation stream exactly once."""
    if isinstance(pair_half_points, (Set, Mapping)):
        raise TypeError("pair_half_points must be ordered; sets and mappings are not supported")
    values: list[int] = []
    for index, value in enumerate(iter(pair_half_points)):
        if index >= _MAX_PAIR_COUNT:
            raise ValueError(f"pair_half_points must contain at most {_MAX_PAIR_COUNT} pairs")
        if type(value) is not int:
            raise TypeError(f"pair_half_points[{index}] must be an integer and not bool")
        if value < 0 or value > 4:
            raise ValueError(f"pair_half_points[{index}] must be in [0, 4]")
        values.append(value)
    if not values:
        raise ValueError("pair_half_points must contain at least one pair")
    return tuple(values)


def _validate_bootstrap_replicates(bootstrap_replicates: Any, pair_count: int) -> int:
    if type(bootstrap_replicates) is not int:
        raise TypeError("bootstrap_replicates must be an integer and not bool")
    if bootstrap_replicates < _MIN_BOOTSTRAP_REPLICATES or bootstrap_replicates > _MAX_BOOTSTRAP_REPLICATES:
        raise ValueError(
            f"bootstrap_replicates must be in [{_MIN_BOOTSTRAP_REPLICATES}, {_MAX_BOOTSTRAP_REPLICATES}]"
        )
    if pair_count * bootstrap_replicates > _MAX_BOOTSTRAP_DRAWS:
        raise ValueError(f"pair_count * bootstrap_replicates must be at most {_MAX_BOOTSTRAP_DRAWS}")
    return bootstrap_replicates


def _unbiased_index(population_size: int, next_u64: Callable[[], int]) -> int:
    """Draw an unbiased index, rejecting the incomplete upper modulo bucket."""
    if type(population_size) is not int or population_size <= 0 or population_size > _MAX_PAIR_COUNT:
        raise ValueError("population_size out of range")
    limit = (_UINT64_CARDINALITY // population_size) * population_size
    while True:
        value = next_u64()
        if type(value) is not int or value < 0 or value > _MASK64:
            raise ValueError("next_u64 must return an integer in [0, 2**64 - 1]")
        if value < limit:
            return value % population_size


def _resampled_sum(values: Sequence[int], rng: _SplitMix64) -> int:
    """The sum of ``len(values)`` draws from ``values`` with replacement.

    The draws of ``values[_unbiased_index(len(values), rng.next_u64)]``, with both functions written out: a board's
    intervals take tens of millions of them.
    """
    count = len(values)
    limit = (_UINT64_CARDINALITY // count) * count
    state = rng._state
    total = 0
    for _ in range(count):
        while True:
            state = (state + 0x9E37_79B9_7F4A_7C15) & 0xFFFF_FFFF_FFFF_FFFF
            value = ((state ^ (state >> 30)) * 0xBF58_476D_1CE4_E5B9) & 0xFFFF_FFFF_FFFF_FFFF
            value = ((value ^ (value >> 27)) * 0x94D0_49BB_1331_11EB) & 0xFFFF_FFFF_FFFF_FFFF
            value ^= value >> 31
            if value < limit:
                break
        total += values[value % count]
    rng._state = state
    return total


def splitmix64_next(seed: int) -> int:
    """One SplitMix64 draw from a raw seed; used for deterministic subseed derivation."""
    return _SplitMix64(seed).next_u64()


@dataclass(frozen=True)
class BootstrapSummary:
    """Observed paired score and its deterministic percentile bootstrap."""

    pair_count: int
    total_half_points: int
    bootstrap_seed: int
    bootstrap_replicates: int
    lower_sum: int
    upper_sum: int

    @property
    def denominator(self) -> int:
        return 4 * self.pair_count

    @property
    def estimate(self) -> float:
        return self.total_half_points / self.denominator

    @property
    def lower(self) -> float:
        return self.lower_sum / self.denominator

    @property
    def upper(self) -> float:
        return self.upper_sum / self.denominator


def bootstrap_pair_half_points(
    pair_half_points: Iterable[int],
    bootstrap_seed: int,
    bootstrap_replicates: int,
) -> BootstrapSummary:
    """Bootstrap complete pair totals and return a fixed 95% interval.

    Ported from mtg-kernel evaluation_stats.py (``bootstrap_pair_half_points``
    and helpers). The resample order of the input is part of the determinism
    contract; sets and mappings are rejected. Percentile indexes follow the
    source: ``(R-1)//40`` and ``(39*(R-1)+39)//40`` over the sorted replicate
    sums.
    """
    values = _validate_pair_half_points(pair_half_points)
    pair_count = len(values)
    bootstrap_seed = _validate_uint64(bootstrap_seed, "bootstrap_seed")
    bootstrap_replicates = _validate_bootstrap_replicates(bootstrap_replicates, pair_count)
    rng = _SplitMix64(bootstrap_seed)
    ordered_sums = sorted(_resampled_sum(values, rng) for _ in range(bootstrap_replicates))
    lower_index = (bootstrap_replicates - 1) // 40
    upper_index = (39 * (bootstrap_replicates - 1) + 39) // 40
    return BootstrapSummary(
        pair_count=pair_count,
        total_half_points=sum(values),
        bootstrap_seed=bootstrap_seed,
        bootstrap_replicates=bootstrap_replicates,
        lower_sum=ordered_sums[lower_index],
        upper_sum=ordered_sums[upper_index],
    )


def _sum_binomial_range(trials: int, start: int, end: int) -> int:
    if start > end:
        return 0
    term = math.comb(trials, start)
    total = term
    for successes in range(start + 1, end + 1):
        term = term * (trials - successes + 1) // successes
        total += term
    return total


@dataclass(frozen=True)
class SignTestResult:
    """Exact two-sided sign test over better, worse, and tied pairs.

    ``p_value_numerator / p_value_denominator`` is authoritative.
    """

    wins: int
    losses: int
    ties: int
    non_ties: int
    p_value_numerator: int
    p_value_denominator: int

    @property
    def p_value(self) -> float:
        return self.p_value_numerator / self.p_value_denominator


def exact_two_sided_sign_test(pair_half_points: Iterable[int]) -> SignTestResult:
    """Test pair totals around two half-points, excluding exact pair ties.

    Ported from mtg-kernel evaluation_stats.py (``exact_two_sided_sign_test``
    and helpers).
    """
    values = _validate_pair_half_points(pair_half_points)
    wins = sum(value > 2 for value in values)
    losses = sum(value < 2 for value in values)
    ties = len(values) - wins - losses
    non_ties = wins + losses
    if non_ties == 0 or abs(wins - losses) <= 1:
        exact_p_value = Fraction(1, 1)
    else:
        smaller_count = min(wins, losses)
        denominator = 1 << non_ties
        central_start = smaller_count + 1
        central_end = non_ties - smaller_count - 1
        lower_tail_terms = smaller_count + 1
        central_terms = central_end - central_start + 1
        if lower_tail_terms <= central_terms:
            numerator = 2 * _sum_binomial_range(non_ties, 0, smaller_count)
        else:
            numerator = denominator - _sum_binomial_range(non_ties, central_start, central_end)
        exact_p_value = Fraction(numerator, denominator)
    return SignTestResult(
        wins=wins,
        losses=losses,
        ties=ties,
        non_ties=non_ties,
        p_value_numerator=exact_p_value.numerator,
        p_value_denominator=exact_p_value.denominator,
    )


# ---------------------------------------------------------------------------
# Tournament-level paired rating bootstrap
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MatchupPairs:
    """Per-pair half-point totals (0..4) for one non-mirror matchup.

    ``pair_totals[i]`` is ``a_id``'s half-point sum over the two seat-swapped
    games of pair ``i``; only pairs whose two games both terminated naturally
    enter (the CRN unit is the pair). ``pair_blocks[i]``, when given, is the
    index of the pool deck pair ``i`` was played on (the deck-block
    bootstrap's unit); the pair bootstrap ignores it.
    """

    a_id: str
    b_id: str
    pair_totals: tuple[int, ...]
    pair_blocks: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        if self.a_id == self.b_id:
            raise BtRatingError("MatchupPairs must join distinct identities")
        _validate_pair_half_points(self.pair_totals)
        if self.pair_blocks and (
            len(self.pair_blocks) != len(self.pair_totals)
            or any(type(block) is not int or block < 0 for block in self.pair_blocks)
        ):
            raise BtRatingError("pair_blocks must give one nonnegative deck index per pair")


@dataclass(frozen=True)
class RatingBootstrap:
    """Per-bot bootstrap 95% CI over refitted anchored BT ratings."""

    replicates: int
    failed_replicates: int
    intervals: tuple[tuple[str, float, float], ...]  # (bot_id, lower, upper), sorted


def _refit_intervals(
    replicate_pairs: Iterable[list[_ScorePair]],
    reference_id: str,
    bootstrap_replicates: int,
    center: bool,
    label: str,
    *,
    expected_ids: set[str] | None = None,
) -> RatingBootstrap:
    """Refit every replicate, skip and count failed fits, and take percentile CIs."""
    samples: dict[str, list[float]] = {}
    failed = 0
    for score_pairs in replicate_pairs:
        try:
            fit = _fit_score_pairs(score_pairs, reference_id)
        except BtRatingError:
            failed += 1
            continue
        if expected_ids is not None and {bot_id for bot_id, _ in fit.ratings_log_units} != expected_ids:
            failed += 1
            continue
        shift = math.fsum(rating for _, rating in fit.ratings_log_units) / len(fit.ratings_log_units) if center else 0.0
        for model_id, rating in fit.ratings_log_units:
            samples.setdefault(model_id, []).append(rating - shift)
    if failed * 2 > bootstrap_replicates:
        raise BtRatingError(f"{label} degenerate: {failed}/{bootstrap_replicates} replicate fits failed")
    successful = bootstrap_replicates - failed
    lower_index = (successful - 1) // 40
    upper_index = (39 * (successful - 1) + 39) // 40
    intervals = []
    for model_id in sorted(samples):
        ordered = sorted(samples[model_id])
        if len(ordered) != successful:
            raise BtRatingError(f"bootstrap produced no fit covering {model_id!r}")
        intervals.append((model_id, ordered[lower_index], ordered[upper_index]))
    return RatingBootstrap(
        replicates=bootstrap_replicates,
        failed_replicates=failed,
        intervals=tuple(intervals),
    )


def paired_rating_bootstrap(
    matchups: Sequence[MatchupPairs],
    reference_id: str,
    *,
    bootstrap_seed: int,
    bootstrap_replicates: int,
    virtual_draws: int = 0,
    center: bool = False,
) -> RatingBootstrap:
    """Resample pair units per matchup, refit BT, and take percentile CIs.

    The resampling unit is the seat-swapped pair, preserving the CRN design.
    Draw order is fixed (matchup order, then pair slot), so an identical
    ledger and seed reproduce identical intervals. ``virtual_draws`` adds
    that many drawn games to every matchup of every refit, the same prior
    the point fit uses. Replicate fits that fail closed (a degenerate or
    disconnected resample) are skipped and counted; if more than half fail,
    the whole bootstrap fails closed. ``center`` measures every replicate's
    ratings from that replicate's mean rating instead of from the reference
    (deck ratings are centered on the average deck).
    """
    if type(virtual_draws) is not int or virtual_draws < 0:
        raise ValueError("virtual_draws must be a nonnegative integer")
    _validate_uint64(bootstrap_seed, "bootstrap_seed")
    total_pairs = sum(len(matchup.pair_totals) for matchup in matchups)
    _validate_bootstrap_replicates(bootstrap_replicates, max(total_pairs, 1))
    rng = _SplitMix64(bootstrap_seed)

    def replicates() -> Iterator[list[_ScorePair]]:
        for _ in range(bootstrap_replicates):
            score_pairs: list[_ScorePair] = []
            for matchup in matchups:
                totals = matchup.pair_totals
                a_score = float(_resampled_sum(totals, rng))
                # Half-point units: a drawn game is one half-point per side.
                score_pairs.append(
                    _ScorePair(
                        a_id=matchup.a_id,
                        b_id=matchup.b_id,
                        a_score=a_score + virtual_draws,
                        b_score=4.0 * len(totals) - a_score + virtual_draws,
                    )
                )
            yield score_pairs

    return _refit_intervals(replicates(), reference_id, bootstrap_replicates, center, "paired rating bootstrap")


# ---------------------------------------------------------------------------
# Deck-block bootstrap (rotating-pool mirror boards)
# ---------------------------------------------------------------------------


def deck_block_draws(deck_count: int, bootstrap_seed: int, bootstrap_replicates: int) -> tuple[tuple[int, ...], ...]:
    """Each replicate's deck draw: ``deck_count`` pool decks, with replacement.

    One SplitMix64 stream from ``bootstrap_seed``, replicate by replicate,
    each index from :func:`_unbiased_index`. A board uses one draw per
    replicate for every matchup's refit and every matchup score interval, so
    decks resample as whole blocks across the board.
    """
    if type(deck_count) is not int or deck_count <= 0 or deck_count > _MAX_PAIR_COUNT:
        raise ValueError("deck_count out of range")
    rng = _SplitMix64(_validate_uint64(bootstrap_seed, "bootstrap_seed"))
    _validate_bootstrap_replicates(bootstrap_replicates, deck_count)
    return tuple(
        tuple(_unbiased_index(deck_count, rng.next_u64) for _ in range(deck_count))
        for _ in range(bootstrap_replicates)
    )


def _validate_deck_draws(draws: Sequence[Sequence[int]], deck_count: int) -> None:
    if type(deck_count) is not int or not 0 < deck_count <= _MAX_PAIR_COUNT:
        raise ValueError("deck_count out of range")
    if not draws:
        raise ValueError("draws must contain at least one replicate")
    for draw in draws:
        if not draw:
            raise ValueError("a replicate must draw at least one deck")
        for deck in draw:
            if type(deck) is not int or not 0 <= deck < deck_count:
                raise ValueError(f"drawn deck index {deck!r} is outside the {deck_count} decks")


def _block_sums(matchup: MatchupPairs, deck_count: int) -> tuple[list[int], list[int]]:
    """A matchup's half-point sum and complete-pair count on each pool deck."""
    if len(matchup.pair_blocks) != len(matchup.pair_totals):
        raise BtRatingError(f"{matchup.a_id} vs {matchup.b_id}: the deck-block bootstrap needs pair_blocks")
    sums = [0] * deck_count
    counts = [0] * deck_count
    for total, block in zip(matchup.pair_totals, matchup.pair_blocks):
        if block >= deck_count:
            raise BtRatingError(f"pair deck index {block} is outside the {deck_count} decks")
        sums[block] += total
        counts[block] += 1
    return sums, counts


@dataclass(frozen=True)
class BlockScoreInterval:
    """A matchup score's deck-block 95% interval, as exact fractions of the half-points.

    A replicate that drew no deck holding a complete pair of the matchup has
    no score and counts in ``empty_replicates``; the percentiles are taken
    over the rest, and ``lower``/``upper`` are None when more than half are
    empty.
    """

    replicates: int
    empty_replicates: int
    lower: Fraction | None
    upper: Fraction | None


def deck_block_score_interval(
    matchup: MatchupPairs, draws: Sequence[Sequence[int]], deck_count: int
) -> BlockScoreInterval:
    """Percentile 95% interval of one matchup's score over the board's deck draws."""
    _validate_deck_draws(draws, deck_count)
    sums, counts = _block_sums(matchup, deck_count)
    scores: list[Fraction] = []
    empty = 0
    for draw in draws:
        pairs = sum(counts[deck] for deck in draw)
        if pairs == 0:
            empty += 1
            continue
        scores.append(Fraction(sum(sums[deck] for deck in draw), 4 * pairs))
    if empty * 2 > len(draws):
        return BlockScoreInterval(replicates=len(draws), empty_replicates=empty, lower=None, upper=None)
    scores.sort()
    lower_index = (len(scores) - 1) // 40
    upper_index = (39 * (len(scores) - 1) + 39) // 40
    return BlockScoreInterval(replicates=len(draws), empty_replicates=empty,
                              lower=scores[lower_index], upper=scores[upper_index])


def deck_block_rating_bootstrap(
    matchups: Sequence[MatchupPairs],
    reference_id: str,
    *,
    draws: Sequence[Sequence[int]],
    deck_count: int,
    virtual_draws: int = 0,
    center: bool = False,
) -> RatingBootstrap:
    """Resample whole pool decks, refit BT, and take percentile CIs.

    Replicate ``r`` takes, in every matchup, all its complete pairs on each
    deck of ``draws[r]``, with multiplicity (a deck drawn twice counts its
    pairs twice). A matchup with no pair in the resample is left out of that
    refit, as a matchup with no complete pair is left out of the point fit.
    A refit must cover every bot in ``matchups`` to count as successful.
    The virtual draws and percentiles follow :func:`paired_rating_bootstrap`.
    """
    if type(virtual_draws) is not int or virtual_draws < 0:
        raise ValueError("virtual_draws must be a nonnegative integer")
    _validate_deck_draws(draws, deck_count)
    expected_ids = {bot_id for matchup in matchups for bot_id in (matchup.a_id, matchup.b_id)}
    blocks = [(matchup, *_block_sums(matchup, deck_count)) for matchup in matchups]

    def replicates() -> Iterator[list[_ScorePair]]:
        for draw in draws:
            score_pairs: list[_ScorePair] = []
            for matchup, sums, counts in blocks:
                pairs = sum(counts[deck] for deck in draw)
                if pairs == 0:
                    continue
                a_score = float(sum(sums[deck] for deck in draw))
                score_pairs.append(
                    _ScorePair(
                        a_id=matchup.a_id,
                        b_id=matchup.b_id,
                        a_score=a_score + virtual_draws,
                        b_score=4.0 * pairs - a_score + virtual_draws,
                    )
                )
            yield score_pairs

    return _refit_intervals(replicates(), reference_id, len(draws), center, "deck-block rating bootstrap",
                            expected_ids=expected_ids)
