"""The opt-in deck-block bootstrap (``bootstrap_unit: "deck"``) for rotating-pool mirror boards (issue #347)."""

from __future__ import annotations

import json
import math
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from arena_helpers import builtin, leaderboard as read_leaderboard, make_config, roomy_machine, run, subprocess_bot
from spellbench.arena import leaderboard, ratings, registry, store
from spellbench.arena.config import TournamentConfig, TournamentError
from spellbench.arena.ledger import LEDGER_SCHEMA, parse_ledger
from spellbench.arena.validate import validate_tournament_dir
from spellbench.bench import definition, panel
from spellbench.bench.definition import BenchmarkError
from spellbench.human import session
from test_bench_definition import _value
from test_ladder import ladder_value
from test_ledger import A, B, row
from test_panel import play, write_definition

REPO = Path(__file__).resolve().parents[2]
ENTRIES = [registry.RegistryEntry(bot_id=A, name="a", version="1", engine="any"),
           registry.RegistryEntry(bot_id=B, name="b", version="1", engine="any")]
SWAPPED = [{"seat": "p0", "bot_id": B, "name": "b", "version": "1"}, {"seat": "p1", "bot_id": A, "name": "a", "version": "1"}]


def _deck(index: int) -> dict[str, str]:
    return {"deck_id": "sha256:" + f"{index:064x}", "name": f"Deck{index}", "catalog_id": f"Deck{index}"}


def _lumpy_rows(decks: int = 8, pairs_per_deck: int = 4) -> list[dict[str, Any]]:
    """``a`` wins every game on the first half of the decks and splits every pair on the rest."""
    rows = []
    for deck in range(decks):
        for slot in range(pairs_per_deck):
            pair = deck * pairs_per_deck + slot
            sweep = deck < decks // 2
            rows.append(row(game_index=2 * pair, pair_index=pair, decks=[_deck(deck), _deck(deck)]))
            rows.append(row(game_index=2 * pair + 1, pair_index=pair, pair_slot=1, seats=SWAPPED,
                            decks=[_deck(deck), _deck(deck)], outcome="p1_win" if sweep else "p0_win",
                            winner="p1" if sweep else "p0", winner_bot_id=A if sweep else B))
    return rows


def _build(rows: list[dict[str, Any]], unit: str | None) -> tuple[dict[str, Any], str]:
    extra = {} if unit is None else {"bootstrap_unit": unit}
    return leaderboard.build_leaderboard(parse_ledger(rows), ENTRIES, anchor_bot_id=A, base_seed=7,
                                         bootstrap_replicates=1000, format="pauper-bo1",
                                         schema=leaderboard.LEADERBOARD_SCHEMA_V2, **extra)


def _width(interval: dict[str, Any]) -> Fraction:
    return Fraction(interval["upper"]["num"], interval["upper"]["den"]) - Fraction(
        interval["lower"]["num"], interval["lower"]["den"])


# ---------------- the statistics ----------------


def test_deck_draws_are_deterministic_and_use_the_whole_pool() -> None:
    draws = ratings.deck_block_draws(16, 99, 1000)
    assert draws == ratings.deck_block_draws(16, 99, 1000)
    assert draws != ratings.deck_block_draws(16, 100, 1000)
    assert len(draws) == 1000 and all(len(draw) == 16 for draw in draws)
    assert {deck for draw in draws for deck in draw} == set(range(16))


def test_a_deck_drawn_twice_counts_its_pairs_twice_and_the_prior_once() -> None:
    # Deck 0 holds two pairs (totals 4 and 4), deck 1 one pair (total 0).
    pairs = ratings.MatchupPairs(a_id="x", b_id="y", pair_totals=(4, 4, 0), pair_blocks=(0, 0, 1))
    interval = ratings.deck_block_score_interval(pairs, [(0, 0, 1)] * 1000, 3)
    assert interval.lower == interval.upper == Fraction(4, 5)
    boot = ratings.deck_block_rating_bootstrap([pairs], "y", draws=[(0, 0)] * 1000, deck_count=2, virtual_draws=1)
    ((bot_id, lower, upper), _) = boot.intervals
    assert bot_id == "x"
    assert (lower, upper) == pytest.approx((math.log(17), math.log(17)))


def test_every_matchup_refits_on_the_same_draw() -> None:
    matchups = [ratings.MatchupPairs("a", "b", (4, 0), (0, 1)),
                ratings.MatchupPairs("b", "c", (0, 4), (0, 1))]
    draws = [(0, 0), (1, 1)] * 500
    boot = ratings.deck_block_rating_bootstrap(matchups, "a", draws=draws, deck_count=2, virtual_draws=1)
    intervals = {bot_id: (lower, upper) for bot_id, lower, upper in boot.intervals}
    assert boot.failed_replicates == 0
    assert intervals["b"] == pytest.approx((-math.log(9), math.log(9)))
    assert intervals["c"] == pytest.approx((0, 0), abs=1e-8)


@pytest.mark.parametrize("empty", [7, 1000, 1001])
def test_draws_that_isolate_a_bot_count_as_failed_refits(empty: int) -> None:
    ab = ratings.MatchupPairs("a", "b", (2, 2, 2, 2), (0, 1, 2, 3))
    bc = ratings.MatchupPairs("b", "c", (2, 2, 2), (0, 1, 2))
    draws = [(0, 1, 2, 3)] * (2000 - empty) + [(3, 3, 3, 3)] * empty
    interval = ratings.deck_block_score_interval(bc, draws, 4)
    assert interval.replicates == 2000 and interval.empty_replicates == empty
    if empty > 1000:
        assert interval.lower is None and interval.upper is None
        with pytest.raises(ratings.BtRatingError, match="1001/2000 replicate fits failed"):
            ratings.deck_block_rating_bootstrap([ab, bc], "a", draws=draws, deck_count=4, virtual_draws=1)
    else:
        assert interval.lower == interval.upper == Fraction(1, 2)
        boot = ratings.deck_block_rating_bootstrap([ab, bc], "a", draws=draws, deck_count=4, virtual_draws=1)
        assert boot.replicates == 2000 and boot.failed_replicates == empty
        assert boot.intervals == (("a", 0, 0), ("b", 0, 0), ("c", 0, 0))


@pytest.mark.parametrize(("draws", "deck_count", "message"), [
    ([], 2, "at least one replicate"),
    ([()], 2, "at least one deck"),
    ([(0, 0)], 0, "deck_count out of range"),
    ([(0, 0)], -1, "deck_count out of range"),
    ([(0, -1)], 2, "drawn deck index -1 is outside"),
    ([(0, 2)], 2, "drawn deck index 2 is outside"),
])
def test_deck_bootstraps_reject_invalid_draws(draws: list[tuple[int, ...]], deck_count: int, message: str) -> None:
    pairs = ratings.MatchupPairs("a", "b", (2,), (0,))
    with pytest.raises(ValueError, match=message):
        ratings.deck_block_score_interval(pairs, draws, deck_count)
    with pytest.raises(ValueError, match=message):
        ratings.deck_block_rating_bootstrap([pairs], "a", draws=draws, deck_count=deck_count)


def test_the_pair_bootstrap_ignores_deck_labels() -> None:
    plain = ratings.MatchupPairs(a_id="x", b_id="y", pair_totals=(4, 2, 0, 3))
    labelled = ratings.MatchupPairs(a_id="x", b_id="y", pair_totals=(4, 2, 0, 3), pair_blocks=(0, 0, 1, 1))
    assert (ratings.paired_rating_bootstrap([plain], "y", bootstrap_seed=5, bootstrap_replicates=1000, virtual_draws=1)
            == ratings.paired_rating_bootstrap([labelled], "y", bootstrap_seed=5, bootstrap_replicates=1000,
                                               virtual_draws=1))


# ---------------- the leaderboard ----------------


def test_the_default_unit_keeps_every_byte() -> None:
    rows = _lumpy_rows()
    assert _build(rows, None) == _build(rows, "pair")
    document, markdown = _build(rows, None)
    assert "bootstrap_unit" not in document["bt"] and document["notes"] == leaderboard.NOTES_V2
    assert "CI95: paired bootstrap over seat-swapped pairs" in markdown


def test_lumpy_decks_widen_the_deck_resampled_intervals() -> None:
    rows = _lumpy_rows()
    pair_doc, _ = _build(rows, "pair")
    deck_doc, markdown = _build(rows, "deck")
    assert deck_doc == _build(rows, "deck")[0]  # same inputs, same bits
    (pair_matchup,), (deck_matchup,) = pair_doc["matchups"], deck_doc["matchups"]
    assert deck_matchup["a_score"] == pair_matchup["a_score"]  # only the intervals change
    assert _width(deck_matchup["a_score_ci95"]) > _width(pair_matchup["a_score_ci95"])
    assert deck_matchup["a_score_ci95"]["empty_replicates"] == 0
    assert deck_matchup["a_score_ci95"]["seed"] == leaderboard.rating_bootstrap_seed(7)
    pair_rows = {item["name"]: item for item in pair_doc["rows"]}
    deck_rows = {item["name"]: item for item in deck_doc["rows"]}
    assert deck_rows["b"]["elo_milli"] == pair_rows["b"]["elo_milli"]
    deck_ci, pair_ci = deck_rows["b"]["ci95_elo_milli"], pair_rows["b"]["ci95_elo_milli"]
    assert deck_ci[1] - deck_ci[0] > pair_ci[1] - pair_ci[0]
    assert deck_doc["bt"]["bootstrap_unit"] == "deck"
    assert leaderboard.DECK_BOOTSTRAP_NOTE in deck_doc["notes"]
    assert not any(note.startswith("the paired bootstrap") for note in deck_doc["notes"])
    assert "CI95: deck-resampled bootstrap" in markdown
    # Deck slices keep the paired bootstrap and say so.
    (slice_note,) = [note for note in deck_doc["notes"] if note.startswith("deck slices ")]
    assert slice_note.endswith(leaderboard.DECK_SLICES_PAIR_CLAUSE)
    assert deck_doc["slices"] == pair_doc["slices"]


def test_two_bot_board_rating_and_score_endpoints_agree() -> None:
    document, _ = _build(_lumpy_rows(decks=4, pairs_per_deck=2), "deck")
    (matchup,) = document["matchups"]
    # With a anchored, b's rating increases as a's score decreases. Every draw takes eight pairs.
    total = 4 * matchup["complete_pairs"]
    expected = []
    for endpoint in ("upper", "lower"):
        bound = matchup["a_score_ci95"][endpoint]
        score = 1 - Fraction(bound["num"], bound["den"])
        expected.append(ratings.rating_e6(math.log((total * score + 1) / (total * (1 - score) + 1))))
    b = next(item for item in document["rows"] if item["name"] == "b")
    assert expected[0] < expected[1]
    assert b["ci95_log_units_e6"] == expected


def test_ratings_readme_describes_the_deck_interval_scope() -> None:
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    section = readme.split("## Ratings\n", 1)[1].split("\n## ", 1)[0]
    assert "deck-resampled intervals" in section
    assert "sensitivity to the deck mix within the pool" in section


def test_the_deck_unit_refuses_off_mirror_games() -> None:
    rows = _lumpy_rows(decks=2, pairs_per_deck=1)
    rows[0] = {**rows[0], "decks": [_deck(0), _deck(1)]}
    with pytest.raises(ValueError, match="mirror deck pairings"):
        _build(rows, "deck")
    with pytest.raises(ValueError, match="bootstrap unit"):
        _build(_lumpy_rows(), "game")


def test_the_published_fdn_run_under_the_deck_unit() -> None:
    """Sanity check (#347): fdn-draftzero-v1 run 2026-10-29-2, GNN vs heuristic. The pair bootstrap gives the
    published 0.625 to 0.797; deck resampling widens it to 0.609 to 0.8125 (exact percentiles 0.609 to 0.820)."""
    run_dir = REPO / "benchmarks" / "fdn-draftzero-v1" / "runs" / "2026-10-29-2"
    config = TournamentConfig.from_json(json.loads((run_dir / "config.json").read_text(encoding="utf-8")))
    rows = parse_ledger(store.read_jsonl(run_dir / "matches.jsonl", schema=LEDGER_SCHEMA))
    by_name = {entry.name: entry for entry in registry.read_registry(run_dir / "registry.json")}
    entries = [by_name[spec.name] for spec in config.bots]
    options = dict(anchor_bot_id=by_name[config.rating_anchor].bot_id,
        base_seed=config.stats_seed, bootstrap_replicates=config.bootstrap_replicates, format=config.format,
        schema=leaderboard.LEADERBOARD_SCHEMA_V2, deck_slices=config.deck_slices)
    pair_document, _ = leaderboard.build_leaderboard(rows, entries, **options)
    pair_matchup = next(item for item in pair_document["matchups"] if item["b_name"] == "heuristic")
    published = next(item for item in read_leaderboard(run_dir)["matchups"] if item["b_name"] == "heuristic")
    assert pair_matchup["a_score_ci95"] == published["a_score_ci95"]

    document, _ = leaderboard.build_leaderboard(rows, entries, bootstrap_unit="deck", **options)
    matchup = next(item for item in document["matchups"] if item["b_name"] == "heuristic")
    assert matchup["a_name"] == "draftzero-fdn-gnn-100-fair"
    assert matchup["a_score_ci95"]["lower"] == {"num": 39, "den": 64}
    assert matchup["a_score_ci95"]["upper"] == {"num": 13, "den": 16}
    assert document["bt"]["rating_bootstrap"]["failed_replicates"] == 0


# ---------------- configs and definitions ----------------


def test_configs_accept_the_deck_unit_only_on_a_mirror_pool() -> None:
    bots = [builtin("uniform", seed=3), builtin("first")]
    pool = make_config(Path("pool"), bots, deck_pool=("Burn", "Elves"), pairs=2)
    assert "bootstrap_unit" not in TournamentConfig.from_json(pool).to_json()
    assert TournamentConfig.from_json({**pool, "bootstrap_unit": "pair"}).to_json() == TournamentConfig.from_json(pool).to_json()
    assert TournamentConfig.from_json({**pool, "bootstrap_unit": "deck"}).to_json()["bootstrap_unit"] == "deck"
    with pytest.raises(TournamentError, match=r"config\.bootstrap_unit: must be one of pair, deck"):
        TournamentConfig.from_json({**pool, "bootstrap_unit": "game"})
    with pytest.raises(TournamentError, match=r"config\.bootstrap_unit: deck .* all_pairs deck pairings"):
        TournamentConfig.from_json({**pool, "deck_pairing": "all_pairs", "pairs_per_matchup": 4, "bootstrap_unit": "deck"})
    with pytest.raises(TournamentError, match=r"config\.bootstrap_unit: deck .* one fixed deck pair"):
        TournamentConfig.from_json({**make_config(Path("fixed"), bots), "bootstrap_unit": "deck"})


def test_definitions_carry_the_unit_and_refuse_it_off_rotating_pool() -> None:
    assert "bootstrap_unit" not in definition.parse_benchmark(_value()).tournament_config("runs/x")
    benchmark = definition.parse_benchmark(_value(bootstrap_unit="deck"))
    assert benchmark.bootstrap_unit == "deck"
    assert TournamentConfig.from_json(benchmark.tournament_config("runs/x")).bootstrap_unit == "deck"
    with pytest.raises(BenchmarkError, match=r'benchmark\.bootstrap_unit: "deck" resamples .* all_pairs'):
        definition.parse_benchmark(_value(pairing="all_pairs", bootstrap_unit="deck"))
    with pytest.raises(BenchmarkError, match=r"benchmark\.bootstrap_unit"):
        definition.parse_benchmark(_value(bootstrap_unit="decks"))


def test_the_deck_unit_requires_at_least_two_pool_decks() -> None:
    pool = make_config(Path("pool"), [builtin("uniform", seed=3), builtin("first")], deck_pool=("Burn",))
    assert TournamentConfig.from_json(pool).bootstrap_unit == "pair"
    with pytest.raises(TournamentError, match=r"config\.bootstrap_unit: .* requires at least two pool decks"):
        TournamentConfig.from_json({**pool, "bootstrap_unit": "deck"})
    assert definition.parse_benchmark(_value(deck_pool=["Burn"])).bootstrap_unit == "pair"
    with pytest.raises(BenchmarkError, match=r"benchmark\.bootstrap_unit: .* requires at least two pool decks"):
        definition.parse_benchmark(_value(deck_pool=["Burn"], bootstrap_unit="deck"))


def test_human_pool_session_ignores_the_board_bootstrap_unit(tmp_path: Path) -> None:
    folder = tmp_path / "pauper-kernel"
    write_definition(folder, _value(bootstrap_unit="deck"))
    config = session.build_config(benchmark_dir=folder, opponent="mybot", games=1, run_dir=tmp_path / "run",
                                  local={"MTG_KERNEL_BRIDGE": "bridge", "PYTHON": "python", "CKPT_DIR": "models"},
                                  python="python", decision_log=tmp_path / "decisions.jsonl", bank_minutes=10,
                                  decks=["Burn"])
    assert "bootstrap_unit" not in config
    assert TournamentConfig.from_json(config).bootstrap_unit == "pair"


def test_human_picked_game_ignores_the_board_bootstrap_unit(tmp_path: Path) -> None:
    bots = [subprocess_bot("human", ["python", "relay.py"]), builtin("uniform", seed=3)]
    base = make_config(tmp_path / "pool", bots,
                       deck_pool=("Burn", "Elves"), bootstrap_unit="deck")
    config = session.picked_game_config(base, human_deck="Burn", bot_deck="Elves", human_first=True,
                                        run_dir=tmp_path / "picked", opponent="uniform")
    assert "bootstrap_unit" not in config
    assert TournamentConfig.from_json(config).bootstrap_unit == "pair"


# ---------------- runs and snapshots ----------------


def test_a_deck_unit_run_publishes_and_validates(tmp_path: Path, monkeypatch: Any) -> None:
    roomy_machine(monkeypatch)
    bots = [builtin("uniform", seed=3), builtin("first"), builtin("heuristic")]
    config = make_config(tmp_path / "run", bots, deck_pool=("Burn", "Elves", "Faeries"), pairs=3,
                         include_self_play=False, bootstrap_unit="deck")
    run(config, rated=True)
    document = read_leaderboard(tmp_path / "run")
    assert document["bt"]["bootstrap_unit"] == "deck" and leaderboard.DECK_BOOTSTRAP_NOTE in document["notes"]
    assert validate_tournament_dir(tmp_path / "run") == []


@pytest.mark.parametrize(("source_unit", "snapshot_unit"), [("pair", "pair"), ("deck", "deck"), ("pair", "deck")])
def test_a_composed_snapshot_uses_the_current_unit(tmp_path: Path, source_unit: str, snapshot_unit: str) -> None:
    folder = tmp_path / "fixture"
    raw = ladder_value(folder)
    raw["bots"] = [bot for bot in raw["bots"] if bot["name"] != "cached-llm"]
    raw.update(deck_pool=["Burn", "Elves"], pairs_per_deck=2, ladder={"band": 1, "entrants": {}})
    write_definition(folder, {**raw, "bootstrap_unit": source_unit})
    panel.prepare_benchmark(folder)
    source = play(folder, "2026-10-01")
    assert read_leaderboard(source.tournament_dir)["bt"].get("bootstrap_unit", "pair") == source_unit
    if source_unit != snapshot_unit:
        prepared = json.loads((folder / "benchmark.json").read_bytes())
        write_definition(folder, {**prepared, "bootstrap_unit": snapshot_unit})
    composed = panel.compose_benchmark(folder, date="2026-10-01")
    board = read_leaderboard(composed)
    assert board["evaluation"]["sources"] == ["2026-10-01"]
    assert board["bt"].get("bootstrap_unit", "pair") == snapshot_unit
    assert (leaderboard.DECK_BOOTSTRAP_NOTE in board["notes"]) is (snapshot_unit == "deck")
    assert validate_tournament_dir(composed) == []
