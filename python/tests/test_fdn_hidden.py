"""The hidden FDN board has a separate contract, complete ordered pairings and a reproducible public prior."""
import hashlib
import json
import sys
from collections import Counter
from itertools import product
from pathlib import Path

from arena_helpers import TEST_RUN_SECRET
from spellbench.arena import snapshot
from spellbench.arena.schedule import schedule
from spellbench.bench import definition, panel

REPO = Path(__file__).resolve().parents[2]
BOARD = REPO / "benchmarks/fdn-hidden-v1"
sys.path.insert(0, str(REPO / "python/tools"))
import xmage_kit_deck_pool as pools


def test_first_hidden_schedule_covers_both_seats_and_every_ordered_pairing():
    board = definition.load_benchmark(BOARD)
    mirrors = definition.load_benchmark(BOARD.parent / "fdn-panel-v1")
    assert len(board.deck_pool) == 16 and board.deck_pool == mirrors.deck_pool
    assert board.opponent_panel == mirrors.opponent_panel and board.validity == mirrors.validity
    assert board.evaluation_version == "fdn-hidden-v1.0.0"
    config = panel.full_config(board)
    assert snapshot.contract(config) != snapshot.contract(panel.full_config(mirrors))
    assert config.to_json()["rules"]["opponent_decklist"] == "hidden"
    assert config.deck_pairing == "all_pairs" and not config.deck_slices and config.bootstrap_unit == "pair"
    assert config.scoped_deck_notes
    assert not board.qualification_sample
    assert len(config.matchups) == 6 and config.pairs_per_matchup == 256
    # Use the full panel for coverage so a future incremental run can have fewer targets.
    games = schedule(config, TEST_RUN_SECRET)
    assert len(games) == 3072
    pool = [deck.catalog_id for deck in config.deck_pool]
    expected = Counter(product(pool, pool, (0, 1)))
    for index, (a, b) in enumerate(config.matchups):
        block = [g for g in games if g.matchup_index == index]
        assert Counter((g.decks[0].catalog_id, g.decks[1].catalog_id, g.pair_slot) for g in block) == expected
        assert {tuple(spec.name for _, spec in g.seat_specs) for g in block} == {(a, b), (b, a)}


def test_board_uses_one_reproducible_pool_and_the_combined_runtime_build(tmp_path):
    path = tmp_path / "pool.json"
    pools.main(["--benchmark", str(BOARD / "benchmark.json"), "--out", str(path)])
    assert path.read_bytes() == (BOARD / "deck-pool.json").read_bytes()
    assert hashlib.sha256(path.read_bytes()).hexdigest() == "fd7e0372ccf65934c11a92f5df8a5a73f9389b5290e6a8705620cac0ab150576"
    raw = json.loads((BOARD / "benchmark.json").read_bytes())
    assert [d["name"] for d in pools.load_pool(path)] == raw["deck_pool"]
    build = "e8a5000e6ca82720e14f17e8c6cec2b9d1329ff9dce41f182022ecc73908bb5d"
    engine = raw["engine"]["command"]
    assert engine[engine.index("--overlay-build-sha256") + 1] == build
    bots = {bot["name"]: bot for bot in raw["bots"]}
    for name, flag, version in (("xmage-mad7-fair-s5", "--build-sha256", "0.3.0+cff5b52f0dbd"),
                                ("draftzero-fdn-gnn-100-fair", "--model-build-sha256",
                                 "draftzero-gnn-pimc-v1-1e44392a336f90edd2599e95")):
        bot = bots[name]
        command = bot["command"]
        assert command[command.index("--deck-pool") + 1] == "${XMAGE_DECK_POOL}"
        assert "${XMAGE_DECK_POOL}" in bot["evaluation_inputs"]
        assert command[command.index(flag) + 1] == build and bot["version"] == version
        assert bot["evaluation_identity"]
