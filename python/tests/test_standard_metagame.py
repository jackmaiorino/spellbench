"""The dated Standard pool, balanced game-one schedule and optional v2 deck check."""

import hashlib
import json
import lzma
import sys
from collections import Counter
from datetime import date
from itertools import product
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID

import pytest

from arena_helpers import FAKE_ENGINE, TEST_RUN_SECRET, cli_bot, subprocess_bot
from spellbench import digests, wire
from spellbench.arena.config import TournamentConfig
from spellbench.arena.schedule import schedule
from spellbench.bench.definition import BenchmarkError, load_benchmark, parse_benchmark
from spellbench.errors import EngineError
from spellbench.host.engine_process import EngineProcess
from spellbench.messages import DeckOk, ErrorResponse, ValidateDeckRequest
from spellbench.site import build
from test_messages import HELLO_OK

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import check_standard as standard
import xmage_kit_deck_pool as kit


def test_source_lists_and_oracle_names():
    board = load_benchmark(standard.BOARD)
    source = wire.strict_json_loads((standard.BOARD / "sources.json").read_bytes())
    standard.check_pool(board, source)
    assert board.format == "standard-2026-12-bo1"
    assert source["snapshot"] == "2026-12-27"
    entries = source["archetypes"]
    assert len({e["deck_url"] for e in entries}) == len({e["archetype_url"] for e in entries}) == 65
    assert sum(e["results"] for e in entries) == source["results"] == 1250
    assert sum(e["results"] == 1 for e in entries) == 18
    for spec, entry in zip(board.deck_pool, entries, strict=True):
        assert entry["results"] >= 1 and entry["event"]
        assert date.fromisoformat(entry["date"]) <= date.fromisoformat(source["snapshot"])
        assert entry["deck_url"].startswith("https://www.mtggoldfish.com/deck/")
        assert entry["archetype_url"].startswith("https://www.mtggoldfish.com/archetype/")
        assert entry["name"] == spec.name
    cards = source["oracle_ids"]
    assert len(cards) == 479
    assert all(str(UUID(value)) == value for value in cards.values())
    assert "Unholy Annex // Ritual Chamber" in cards and "Unholy Annex/Ritual Chamber" not in cards
    assert "Superior Spider-Man" in cards and "Kavaero, Mind-Bitten" not in cards
    assert "Leyline of Resonance" in cards
    assert "Marang River Regent // Coil and Catch" in cards
    assert "Dáin's Company" in cards and "Emeritus of Ideation // Ancestral Recall" in cards
    # Freeze the ordered names, counts, source references and Oracle identities independently of whitespace.
    assert hashlib.sha256(wire.canonical_json_dumps(source)).hexdigest() == (
        "357967a9e627c993d1a100af3500de109b080d8db9c26a3e1724d99cccee07c3"
    )


def test_offline_check_rejects_drift_in_source_spellings_and_deck_ids():
    board = load_benchmark(standard.BOARD)
    source = wire.strict_json_loads((standard.BOARD / "sources.json").read_bytes())
    entry = next(item for item in source["archetypes"] if "source_names" in item)
    spellings = entry["source_names"]
    spellings[next(iter(spellings))] = "Incorrect name"
    with pytest.raises(ValueError, match="source list mismatch"):
        standard.check_pool(board, source)
    source["archetypes"][0]["deck_id"] = "incorrect"
    with pytest.raises(ValueError, match="identity"):
        standard.check_pool(board, source)


def test_oracle_replay_checks_name_identity_and_standard_legality(tmp_path):
    path = tmp_path / "StandardAtomic.json.xz"
    face = {"name": "Island", "identifiers": {"scryfallOracleId": "id"}, "legalities": {"standard": "Legal"}}
    banned = {**face, "name": "Banned", "legalities": {"standard": "Banned"}}
    raw = json.dumps({"data": {"Island": [face], "Banned": [banned]}}).encode()
    packed = lzma.compress(raw)
    path.write_bytes(packed)
    pin = {"xz_sha256": hashlib.sha256(packed).hexdigest(), "json_sha256": hashlib.sha256(raw).hexdigest()}
    standard.check_oracle(path, {"oracle": pin, "oracle_ids": {"Island": "id"}})
    for cards in ({"Forest": "id"}, {"Island": "other"}, {"Banned": "id"}):
        with pytest.raises(ValueError, match="Standard-legal"):
            standard.check_oracle(path, {"oracle": pin, "oracle_ids": cards})
    with pytest.raises(ValueError, match="checksum"):
        standard.check_oracle(path, {"oracle": {**pin, "json_sha256": "0" * 64}})


def _reference_config():
    doc = load_benchmark(standard.BOARD).tournament_config("runs/check")
    doc["bots"] = [bot for bot in doc["bots"] if bot["name"] in {"uniform", "heuristic"}]
    return doc


def test_two_challengers_and_the_reference_bots_fit_the_bootstrap_budget():
    doc = _reference_config()
    doc["bots"].extend(subprocess_bot(name, cli_bot("uniform")) for name in ("candidate-a", "candidate-b"))
    config = TournamentConfig.from_json(doc)
    assert len(config.bots) == 4 and config.pairs_per_matchup == 4225


def test_all_ordered_pairs_in_both_seats(monkeypatch):
    config = TournamentConfig.from_json(_reference_config())
    assert config.rules.opponent_decklist == "hidden"
    assert config.rules.starting_seat == "p0" and config.rules.starting_player == "host_assigned"
    assert config.deck_pairing == "all_pairs" and config.pairs_per_matchup == 65**2
    assert config.validity is not None
    assert len(config.preflight_deck_pairs()) == 2145
    cycle = config.deck_cycle()
    # The schedule must not reconstruct a 4,225-entry cycle for each pair.
    build = Mock(return_value=cycle)
    monkeypatch.setattr(TournamentConfig, "deck_cycle", build)
    games = schedule(config, TEST_RUN_SECRET)
    build.assert_called_once()
    names = [spec.name for spec in config.deck_pool]
    assert len(games) == 8450
    assert Counter((g.decks[0].name, g.decks[1].name, g.pair_slot) for g in games) == Counter(
        product(names, names, (0, 1))
    )
    for index, game in enumerate(games):
        pair, slot = divmod(index, 2)
        assert (game.pair_index, game.pair_slot, game.decks) == (pair, slot, cycle[pair])
        bots = tuple(spec.name for _, spec in game.seat_specs)
        assert bots == (("uniform", "heuristic") if not slot else ("heuristic", "uniform"))


def test_waiting_board_publishes_only_the_complete_local_kit_pool(tmp_path):
    source = tmp_path / "benchmarks"
    out = tmp_path / "site"
    board = json.loads((standard.BOARD / "benchmark.json").read_bytes())
    private = {**board, "id": "custom", "opponent_decklist": "visible"}
    del private["publish_deck_pool"]
    mixed = {**private, "id": "mixed", "deck_pool": ["FromCatalog", *board["deck_pool"][1:]]}
    for entry in (board, private, mixed):
        directory = source / entry["id"]
        directory.mkdir(parents=True)
        (directory / "benchmark.json").write_bytes(wire.canonical_json_dumps(entry))
    build.build_site(source, out)
    html = (out / "index.html").read_text(encoding="utf-8")
    path = f'pools/{board["id"]}.json'
    assert f'href="{path}"' in html and "No published run yet" in html
    for name in ("custom", "mixed"):
        assert f"pools/{name}.json" not in html and not (out / f"pools/{name}.json").exists()
    with pytest.raises(BenchmarkError, match="every deck must be inline"):
        parse_benchmark({**mixed, "publish_deck_pool": True})
    for invalid in ("false", 1, None):
        with pytest.raises(BenchmarkError, match="must be true or false"):
            parse_benchmark({**private, "publish_deck_pool": invalid})
    config = parse_benchmark(board).tournament_config("runs/check")
    assert config == parse_benchmark({**board, "publish_deck_pool": False}).tournament_config("runs/check")
    assert not (out / "b" / board["id"]).exists()
    assert (out / path).read_bytes() == wire.canonical_json_dumps(kit.deck_pool(board, [])) + b"\n"


def test_offline_and_incompatible_engine(capsys, tmp_path):
    assert standard.main([]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["decks"] == 65 and not summary["oracle_checked"]
    names = {row.name for deck in load_benchmark(standard.BOARD).deck_pool for row in deck.decklist}
    assert summary["card_name_domain_id"] == digests.domain_id(sorted(names))
    bad = tmp_path / "wrong.xz"
    bad.write_bytes(b"wrong snapshot")
    assert standard.main(["--oracle", str(bad)]) == 2
    assert "pinned" in capsys.readouterr().err
    assert standard.main(["--engine", sys.executable, str(FAKE_ENGINE), "--decklists"]) == 1
    result = json.loads(capsys.readouterr().out)["engine"]
    assert result["status"] == "unsupported_format"
    assert result["unchecked"] == 65 and result["accepted"] == 0


def _hello(board, **changes):
    return wire.canonical_json_dumps({
        **HELLO_OK, "formats": [board.format], "deck_sources": ["decklist"], "catalog": [], **changes
    })


@pytest.mark.parametrize("reject_first", [True, False])
def test_real_client_checks_every_deck_even_after_a_rejection(scripted_peer, reject_first):
    board = load_benchmark(standard.BOARD)
    scripted_peer.responses.append(_hello(board))
    for n in range(2, 67):
        answer = (ErrorResponse("h-2", "unsupported_deck", "missing card")
                  if reject_first and n == 2 else DeckOk(f"h-{n}"))
        scripted_peer.responses.append(wire.canonical_json_dumps(answer.to_json()))
    with EngineProcess(peer=scripted_peer) as engine:
        report = standard.check_engine(board, engine)
    assert report["accepted"] == 65 - int(reject_first) and report["unchecked"] == 0
    assert report["status"] == ("rejected" if reject_first else "accepted")
    first = {"name": board.deck_pool[0].name, "message": "missing card"}
    assert report["rejected"] == ([first] if reject_first else [])
    assert len(scripted_peer.sent) == 66
    for line, spec in zip(scripted_peer.sent[1:], board.deck_pool, strict=True):
        request = ValidateDeckRequest.from_json(wire.strict_json_loads(line))
        assert request.format == board.format and request.decklist == spec.decklist


def test_catalog_only_engine_never_receives_inline_lists(scripted_peer):
    board = load_benchmark(standard.BOARD)
    scripted_peer.responses.append(_hello(board, deck_sources=["catalog"]))
    with EngineProcess(peer=scripted_peer) as engine:
        assert standard.check_engine(board, engine)["status"] == "no_inline_decklists"
    assert len(scripted_peer.sent) == 1


@pytest.mark.parametrize("code", ["unsupported_request", "unsupported_format", "malformed_request"])
def test_unverified_is_distinct_from_rejection_and_protocol_fault(scripted_peer, code):
    board = load_benchmark(standard.BOARD)
    scripted_peer.responses.append(_hello(board))
    scripted_peer.responses.append(wire.canonical_json_dumps(ErrorResponse("h-2", code, "error").to_json()))
    with EngineProcess(peer=scripted_peer) as engine:
        if code == "malformed_request":
            with pytest.raises(EngineError, match=code):
                standard.check_engine(board, engine)
        else:
            report = standard.check_engine(board, engine)
            assert report["status"] == code and report["unchecked"] == 65 and not report["rejected"]
    assert len(scripted_peer.sent) == 2
