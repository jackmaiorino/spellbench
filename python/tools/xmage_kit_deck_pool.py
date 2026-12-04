"""Write a benchmark's public deck pool as an XMage agent's ``--deck-pool`` file (spellbench#349).

With ``opponent_decklist: "hidden"`` (spec 12.2) a seat's ``game_start`` has
no opposing list, so a sampled-world bot needs the benchmark's deck pool as
the prior it draws that list from. The pool is public (the board's
``benchmark.json`` and the engine's catalog); this tool resolves it and
writes ``{"schema": "spellbench-kit-deck-pool/v1", "decks": [{deck_id,
name, decklist}, ...]}`` in pool order, rows checked and sorted as spec 12.1
orders them. The kit front (``--deck-pool FILE``) reads it; the file's
digest enters the entry's identity.

    python python/tools/xmage_kit_deck_pool.py --benchmark benchmarks/ID/benchmark.json --out POOL.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from spellbench import digests  # noqa: E402

SCHEMA = "spellbench-kit-deck-pool/v1"
REPO = Path(__file__).resolve().parents[2]
CATALOG = REPO / "engines/xmage/overlay/src/main/resources/mage/player/spellbench/catalog.json"


def deck_pool(benchmark: dict[str, Any], catalog: list[dict[str, Any]]) -> dict[str, Any]:
    """The pool file for ``benchmark``: each ``deck_pool`` entry resolved through ``catalog`` (or inline)."""
    by_id = {entry["catalog_id"]: entry for entry in catalog}
    decks = []
    for index, spec in enumerate(benchmark["deck_pool"]):
        spec = {"catalog_id": spec} if isinstance(spec, str) else spec
        if "catalog_id" in spec:
            entry = by_id.get(spec["catalog_id"])
            if entry is None:
                raise ValueError(f"deck_pool[{index}]: {spec['catalog_id']!r} is not in the catalog")
            if benchmark["format"] not in entry.get("formats", ()):
                raise ValueError(f"deck_pool[{index}]: {spec['catalog_id']!r} is not a {benchmark['format']} deck")
            name, rows = spec["catalog_id"], entry["decklist"]
        else:
            name, rows = spec["name"], spec["decklist"]
        rows = digests.deck_rows(rows, f"deck_pool[{index}] ({name}).decklist")
        decks.append({"deck_id": digests.deck_id(rows), "name": name,
                      "decklist": [{"name": row["name"], "count": row["count"]} for row in rows]})
    return {"schema": SCHEMA, "decks": decks}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--benchmark", type=Path, required=True, help="the board's benchmark.json")
    parser.add_argument("--catalog", type=Path, default=CATALOG, help="the engine catalog (default: the overlay's)")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    pool = deck_pool(json.loads(args.benchmark.read_text(encoding="utf-8")),
                     json.loads(args.catalog.read_text(encoding="utf-8")))
    args.out.write_text(json.dumps(pool, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n",
                        encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
