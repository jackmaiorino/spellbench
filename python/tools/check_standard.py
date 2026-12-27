"""Check the December 2026 Standard pool offline, optionally asking a v2 engine about every deck.

This sends only hello and validate_deck. It cannot qualify an engine or establish a rating.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import lzma
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from spellbench import digests, wire
from spellbench.bench import definition
from spellbench.errors import EngineError, SpellbenchError
from spellbench.host.engine_process import EngineProcess

BOARD = Path(__file__).resolve().parents[2] / "benchmarks/standard-metagame-v1"
BASICS = {"Plains", "Island", "Swamp", "Mountain", "Forest"}


def check_pool(board, source):
    """Keep source records, Oracle identities and the exact main decks in lockstep."""
    originals = source["archetypes"]
    if len(board.deck_pool) != 65 or len(originals) != len(board.deck_pool):
        raise ValueError("expected 65 archetypes and 65 source records")
    names = set()
    ids = set()
    for deck, entry in zip(board.deck_pool, originals, strict=True):
        rows = deck.to_json()["decklist"]
        identity = digests.deck_id(rows)
        if (deck.name != entry["name"] or identity != entry["deck_id"] or identity in ids
                or sum(row["count"] for row in rows) != 60):
            raise ValueError(f"{deck.name}: wrong name, identity, size or duplicate deck")
        ids.add(identity)
        spellings = entry.get("source_names", {})
        original = [{"name": spellings.get(row["name"], row["name"]), "count": row["count"]} for row in rows]
        if (not spellings.keys() <= {row["name"] for row in rows}
                or digests.deck_id(original) != entry.get("source_deck_id", identity)):
            raise ValueError(f"{deck.name}: source list mismatch")
        for row in rows:
            name = row["name"]
            if (row["count"] > 4 and name not in BASICS) or name in source["tournament_bans"]:
                raise ValueError(f"{deck.name}: unexpected count or banned card {name!r}")
            names.add(name)
    cards = source["oracle_ids"]
    if names != set(cards) or len(set(cards.values())) != len(names):
        raise ValueError("expected one Oracle identity per distinct pool card")


def check_oracle(path, source):
    """Replay the legality and name check against the archived MTGJSON snapshot."""
    packed = path.read_bytes()
    if hashlib.sha256(packed).hexdigest() != source["oracle"]["xz_sha256"]:
        raise ValueError("expected the pinned StandardAtomic.json.xz snapshot")
    raw = lzma.decompress(packed)
    if hashlib.sha256(raw).hexdigest() != source["oracle"]["json_sha256"]:
        raise ValueError("uncompressed StandardAtomic.json checksum mismatch")
    data = json.loads(raw)["data"]
    legal = {(face["name"], face["identifiers"].get("scryfallOracleId"))
             for faces in data.values() for face in faces
             if face["legalities"].get("standard") == "Legal"}
    for name, oracle_id in source["oracle_ids"].items():
        if (name, oracle_id) not in legal:
            raise ValueError(f"{name!r}: no matching Standard-legal Oracle identity")


def check_engine(board, engine):
    hello = engine.hello()
    rules = hello.profile.rules_supported
    report = {
        "identity": hello.engine.to_json(),
        "formats": list(hello.formats),
        "deck_sources": list(hello.deck_sources),
        "mulligan": "london" if "london" in rules["mulligan"] else "none",
        "accepted": 0,
        "rejected": [],
        "unchecked": len(board.deck_pool),
    }
    if board.format not in hello.formats:
        return {**report, "status": "unsupported_format"}
    if "decklist" not in hello.deck_sources:
        return {**report, "status": "no_inline_decklists"}
    if "host_assigned" not in rules["starting_player"]:
        return {**report, "status": "unsupported_starting_player"}
    engine.set_timeout(board.time_control.engine_step_ms / 1000)
    for deck in board.deck_pool:
        try:
            engine.validate_deck(format=board.format, decklist=deck.to_json()["decklist"])
        except EngineError as exc:
            if exc.code in {"unsupported_request", "unsupported_format"}:
                return {**report, "status": exc.code, "message": exc.message}
            if exc.code != "unsupported_deck":
                raise
            report["rejected"].append({"name": deck.name, "message": exc.message})
        else:
            report["accepted"] += 1
        report["unchecked"] -= 1
    return {**report, "status": "rejected" if report["rejected"] else "accepted"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--oracle", type=Path, help="verify against the pinned StandardAtomic.json.xz")
    parser.add_argument("--engine", nargs=argparse.REMAINDER, help="v2 executable and arguments, last")
    args = parser.parse_args(argv)
    if args.engine == []:
        parser.error("--engine needs a command")
    try:
        board = definition.load_benchmark(BOARD)
        source = wire.strict_json_loads((BOARD / "sources.json").read_bytes())
        check_pool(board, source)
        names = list(source["oracle_ids"])
        report = {
            "benchmark": board.id,
            "format": board.format,
            "decks": len(board.deck_pool),
            "distinct_cards": len(names),
            "card_name_domain_id": digests.domain_id(names),
            "oracle_checked": False,
        }
        if args.oracle is not None:
            check_oracle(args.oracle, source)
            report["oracle_checked"] = True
        if args.engine:
            with EngineProcess(args.engine, timeout_s=board.time_control.startup_ms / 1000) as engine:
                report["engine"] = check_engine(board, engine)
    except (OSError, SpellbenchError, ValueError, KeyError, lzma.LZMAError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return int(bool(args.engine) and report["engine"]["status"] != "accepted")


if __name__ == "__main__":
    raise SystemExit(main())
