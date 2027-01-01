"""Hidden opponent decklists on the XMage kit (spellbench#349).

Compiles kit-core (no XMage imports) with the local JDK and runs its
XMage-free checks: ``HiddenListCheck`` (the sampler draws the hidden list
from the public deck pool among the decks that fit what the seat has seen;
the true list changes nothing the seat samples; visible lists and pool-less
agents are unchanged; the pool enters the entry identity) and ``SliceCore``.
The kit and the DraftZero GNN fair variant share this sampler. Skipped
without ``javac``.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "python/tools"))

import xmage_kit_deck_pool  # noqa: E402
from test_host_game import counterfactual_inputs  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("javac") is None or shutil.which("java") is None,
                                reason="needs a local JDK")


@pytest.fixture(scope="module")
def kit_core(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("kit-core")
    sources = sorted(str(p) for p in (REPO / "engines/xmage/kit/core/src").rglob("*.java"))
    subprocess.run(["javac", "--release", "8", "-nowarn", "-Xlint:-options", "-encoding", "UTF-8", "-d", str(out),
                    *sources], check=True, capture_output=True)
    return out


def _java(kit_core: Path, *args: str) -> str:
    return subprocess.run(["java", "-cp", str(kit_core), *args], check=True, capture_output=True, text=True,
                          encoding="utf-8", cwd=kit_core).stdout


def _assert_checks(kit_core: Path, check: str, *args: str) -> None:
    lines = [json.loads(line) for line in _java(kit_core, f"spellbench.kit.core.{check}", *args).splitlines()]
    failed = [line for line in lines if line.get("pass") is False]
    assert not failed, failed
    assert lines[-1]["verdict"] == "PASS"


@pytest.mark.parametrize("check", ["HiddenListCheck", "SliceCore", "FrontCheck"])
def test_kit_core_checks_pass(kit_core: Path, check: str) -> None:
    _assert_checks(kit_core, check)


def test_hidden_sampler_gets_counterfactual_host_payloads(kit_core: Path, tmp_path: Path) -> None:
    fixture = tmp_path / "pairings.json"
    fixture.write_text(json.dumps(counterfactual_inputs(tmp_path)), encoding="utf-8")
    _assert_checks(kit_core, "HiddenListCheck", "counterfactual", str(fixture))


def test_entry_identities_without_a_pool_are_unchanged(kit_core: Path) -> None:
    # The configuration digests kit-core printed before hidden lists (main 6d753a1): no --deck-pool, no change.
    assert _java(kit_core, "spellbench.kit.core.Entries", "mad7-s7").split() == ["xmage-mad7-fair-s7", "0.4.0+5ec0ec9dcef4"]
    assert _java(kit_core, "spellbench.kit.core.Entries", "h3").split() == ["kit-mcts", "0.4.0+068718d79078"]


def test_the_fdn_pool_file_loads_into_the_kit(kit_core: Path, tmp_path: Path) -> None:
    out = tmp_path / "pool.json"
    assert xmage_kit_deck_pool.main(["--benchmark", str(REPO / "benchmarks/fdn-draftzero-v1/benchmark.json"),
                                     "--out", str(out)]) == 0
    pool = json.loads(out.read_text(encoding="utf-8"))
    benchmark = json.loads((REPO / "benchmarks/fdn-draftzero-v1/benchmark.json").read_text(encoding="utf-8"))
    assert pool["schema"] == "spellbench-kit-deck-pool/v1"
    assert [deck["name"] for deck in pool["decks"]] == benchmark["deck_pool"]
    assert all(deck["deck_id"].startswith("sha256:") and deck["decklist"] for deck in pool["decks"])
    name, version = _java(kit_core, "spellbench.kit.core.Entries", "mad7-s7", "--deck-pool", str(out)).split()
    assert name == "xmage-mad7-fair-s7" and version != "0.4.0+5ec0ec9dcef4"
    _assert_checks(kit_core, "HiddenListCheck", "opening", str(out))


def test_the_pool_tool_refuses_a_deck_outside_the_catalog_or_format() -> None:
    catalog = [{"catalog_id": "A", "formats": ["fdn-limited-bo1"], "decklist": [{"name": "Island", "count": 40}]}]
    with pytest.raises(ValueError, match="not in the catalog"):
        xmage_kit_deck_pool.deck_pool({"format": "fdn-limited-bo1", "deck_pool": ["B"]}, catalog)
    with pytest.raises(ValueError, match="not a pauper-bo1 deck"):
        xmage_kit_deck_pool.deck_pool({"format": "pauper-bo1", "deck_pool": ["A"]}, catalog)


def test_pool_ids_use_spec_order_and_refuse_malformed_rows_in_both_runtimes(kit_core: Path, tmp_path: Path) -> None:
    from spellbench import digests

    rows = [{"name": "\U00010000", "count": 1}, {"name": "\ue000", "count": 39}]
    deck = {"name": "ordering", "decklist": rows, "deck_id": digests.deck_id(rows)}
    path = tmp_path / "order.json"

    def write_pool():
        path.write_text(json.dumps({"schema": xmage_kit_deck_pool.SCHEMA, "decks": [deck]}), encoding="utf-8")

    write_pool()
    args = ("spellbench.kit.core.Entries", "mad7-s5", "--deck-pool", str(path))
    assert _java(kit_core, *args).startswith("xmage-mad7-fair-s5")
    assert xmage_kit_deck_pool.load_pool(path)[0]["decklist"] == list(reversed(rows))
    for bad in ({**rows[0], "extra": True}, {**rows[0], "count": 2}, rows[1]):
        deck["decklist"] = [bad, rows[1]]
        write_pool()
        with pytest.raises((ValueError, digests.ValidationError)):
            xmage_kit_deck_pool.load_pool(path)
        with pytest.raises(subprocess.CalledProcessError):
            _java(kit_core, *args)
