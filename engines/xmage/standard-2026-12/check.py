"""Exercise the pinned imports, then pause a game on its first decision to test validation."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOARD = HERE.parents[2] / "benchmarks/standard-metagame-v1"
FORMAT = "standard-2026-12-bo1"
PIN = "5591f81cbc9a95b77e77d56016656de37719b117"
GAPS = {
    "Seasoned Cryomancer",
    'Dr. Leonard "Bones" McCoy',
    "Gollum, Riddle Master",
    "Q, Stacking the Deck",
    "Tasha Yar, Out of Time",
}


def paused_game_requests():
    sys.path.insert(0, str(HERE.parents[2] / "python"))
    from spellbench import digests

    pool = json.loads((BOARD / "benchmark.json").read_text(encoding="utf-8"))["deck_pool"]
    decks = {d["name"]: d["decklist"] for d in pool}
    names = list(json.loads((BOARD / "sources.json").read_text(encoding="utf-8"))["oracle_ids"])

    def domain(values):
        return {"domain_id": digests.domain_id(values), "names": values}

    seats = [{"seat": seat, "deck": {"decklist": rows, "deck_id": digests.deck_id(rows)}}
             for seat, rows in [("p0", decks["4c Control"]), ("p1", decks["Mono-Blue Control"])]]
    rules = {"opponent_decklist": "hidden", "mulligan": "london", "starting_player": "host_assigned",
             "starting_seat": "p0", "card_name_domain": domain(names), "extensions": [], "probe": False}
    for label, override in [("visible", {"opponent_decklist": "visible"}),
                            ("domain", {"card_name_domain": domain(names[:-1])}),
                            ("mulligan", {"mulligan": "none"}), ("valid", {})]:
        yield {"request_type": "reset", "request_id": label, "game_id": label, "format": FORMAT,
               "seats": seats, "rules": {**rules, **override}, "game_secret": "12" * 32,
               "max_steps": 2000, "max_decisions": 1000}
    for name in ("Boros Dwarves", "Dimir Reanimator"):
        yield {"request_type": "validate_deck", "request_id": name, "format": FORMAT,
               "deck": {"decklist": decks[name]}}


def check_imports(build, db):
    # Exercise face checks directly, independent of the exact deck digest guard.
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copytree(db, Path(tmp) / "db")
        jars = str(build / "lib/*")
        subprocess.run(["javac", "-encoding", "UTF-8", "-cp", jars, "-d", tmp,
                        str(HERE / "StandardCardsCheck.java"),
                        str(HERE / "ValidationDuringGameCheck.java")], check=True)
        subprocess.run(["java", "-Xmx2g", "-cp", tmp + os.pathsep + jars,
                        "mage.player.cabt.StandardCardsCheck"], cwd=tmp, check=True, timeout=180)
        requests = Path(tmp) / "requests.jsonl"
        requests.write_text("".join(json.dumps({"protocol": "spellbench/v2", **r}) + "\n"
                                    for r in paused_game_requests()), encoding="utf-8")
        subprocess.run(["java", "-Xmx2g", "-cp", tmp + os.pathsep + jars,
                        "mage.player.spellbench.server.ValidationDuringGameCheck", str(requests)],
                       cwd=tmp, check=True, timeout=180)


def check_server(build, db, report):
    manifest = json.loads((build / "BUILD-MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["xmage_commit"] == PIN and manifest["patch_series"] == "applied"
    board = json.loads((BOARD / "benchmark.json").read_text(encoding="utf-8"))
    decks = {d["name"]: d["decklist"] for d in board["deck_pool"]}
    assert board["format"] == FORMAT and len(decks) == 65
    requests = [{"request_type": "hello", "protocol_minor": 0, "request_id": "profile"}]

    def validate(label, rows, fmt=FORMAT):
        deck = {"decklist": rows} if rows is not None else {"catalog_id": "legacy"}
        requests.append({"request_type": "validate_deck", "request_id": label, "format": fmt, "deck": deck})

    for name, rows in decks.items():
        validate(name, rows)
    control = decks["Mono-Blue Control"]
    validate("reordered", control[::-1])
    validate("legacy", control, "standard-2022-25-bo1")
    validate("limited", control, "fdn-limited-bo1")
    validate("catalog", None)
    validate("unknown", [{"name": "No Such Spellbench Card", "count": 1}, *control[1:]])
    validate("overflow", [{**control[0], "count": 2**32 - 1}, *control[1:]])
    validate("off-pool", [{"name": "Island", "count": 60}])
    validate("banned", [{"name": "Vivi Ornitier", "count": 2}, *control[1:]])
    validate("wrong-spell", [{**r, "name": r["name"].replace("Ancestral Recall", "Regrowth")}
                             for r in control])
    validate("unaccented", [{**r, "name": r["name"].replace("Dáin", "Dain")}
                            for r in decks["Boros Dwarves"]])

    payload = "".join(json.dumps({"protocol": "spellbench/v2", **r}) + "\n" for r in requests)
    result = subprocess.run(["bash", str(HERE.parent / "scripts/engine.sh"), "--build", str(build),
                             "--db", str(db)], input=payload, stdout=subprocess.PIPE, encoding="utf-8",
                            timeout=300, check=True)
    replies = {}
    for request, line in zip(requests, result.stdout.splitlines(), strict=True):
        response = json.loads(line)
        assert response["protocol"] == "spellbench/v2" and response["request_id"] == request["request_id"]
        replies[request["request_id"]] = response

    hello = replies["profile"]
    assert hello["response_type"] == "hello_ok"
    assert hello["engine"]["name"] == "xmage-spellbench-standard-2026-12"
    assert hello["engine"]["source_revision"] == manifest["spellbench_source_revision"]
    for key in ("rules_snapshot_id", "card_pool_identity"):
        assert hello["engine"][key] == manifest[key]
    assert hello["formats"] == [FORMAT] and hello["deck_sources"] == ["decklist"] and hello["catalog"] == []
    assert hello["rules_supported"] == {"starting_player": ["host_assigned"], "mulligan": ["london"]}
    assert replies["reordered"]["response_type"] == "deck_ok", replies["reordered"]

    def rejected(label, code):
        reply = replies[label]
        assert reply["response_type"] == "error" and reply["error"]["code"] == code, reply
        return reply["error"]["message"]

    for case in ("legacy", "limited"):
        rejected(case, "unsupported_format")
    for case in ("catalog", "unknown", "overflow", "off-pool", "banned", "wrong-spell", "unaccented"):
        rejected(case, "unsupported_deck")

    failures = {name: reply for name, reply in replies.items()
                if name in decks and reply["response_type"] != "deck_ok"}
    print(json.dumps({"accepted": len(decks) - len(failures), "rejected": failures, "unchecked": 0}, indent=2))
    seen = set()
    for name, rows in decks.items():
        missing = [row["name"] for row in rows if row["name"] in GAPS]
        if missing:
            message = rejected(name, "unsupported_deck")
            assert message == "cards this engine cannot import: " + ", ".join(missing), message
            seen.update(missing)
        else:
            assert name not in failures, failures.get(name)
    assert seen == GAPS and len(failures) == 10

    if report is not None:
        result = json.loads(report.read_text(encoding="utf-8"))["engine"]
        assert result["identity"] == hello["engine"]
        assert result["status"] == "rejected" and result["unchecked"] == 0
        assert result["accepted"] == len(decks) - len(failures)
        expected = [{"name": name, "message": reply["error"]["message"]}
                    for name, reply in failures.items()]
        assert result["rejected"] == expected, result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--report", type=Path, help="compare the independent check_standard.py JSON result")
    args = parser.parse_args()
    if not __debug__:
        parser.error("assertions must be enabled")
    check_server(args.build.resolve(), args.db.resolve(), args.report)
    check_imports(args.build.resolve(), args.db.resolve())
