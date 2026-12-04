"""Plan, qualify and record the unrated fdn-panel-v1 reference screen.

Run plan with a JSON roster object containing a "bots" array on the
run host. It must contain the nine kit candidates and the pinned DraftZero
GNN; heuristic is supplied by the tool. --deck-pool accepts the source
benchmark JSON. Keep the output directory outside Git. Freeze the printed
plan SHA-256 and pass it to all subsequent commands.

Qualify and run use the normal arena launch guard. The operator must reserve
computehost exclusively for the screen, with its runtime inputs and local
placeholder values available. Qualification games use independent secrets
and are outside the 320-game measurement. Stage 2 takes finalists in the
order emitted by fdn_combat_probe score. Run its batches against the new
plan SHA, then use stage2 --report with that plan to evaluate both GNN halves.

Use --batch with a name from the frozen plan's batches object. The host_hour
gate uses one 32-game run per candidate. With a predeclared gnn_relative gate,
run each candidate's even batch first, then its odd batch. The selector gets
the measured even time and the sum of the two batch times for ordering.
For kit telemetry, set --runner-evidence-dir in each kit command or set
KIT_LOG_DIR on the run host.
"""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from functools import partial
import hmac
import json
from pathlib import Path
import os
import platform
import re
import sys

from spellbench.arena import machine, runner, store
from spellbench.arena.allocation import ThroughputError
from spellbench.arena.config import CONFIG_SCHEMA, TournamentConfig, TournamentError
from spellbench.arena.ledger import parse_ledger
from spellbench.arena.manifest import revealed_secret
from spellbench.bench import definition
from spellbench.bench.run import EVIDENCE_NAME, _placeholders, plan_for, run_files
from spellbench.errors import SpellbenchError
from spellbench.file_pins import PinningError
from spellbench.run_secret import RunSecret
from spellbench.wire import strict_json_loads

from fdn_combat_probe import (
    BASELINE, CARD_DATABASE, ENGINE_MANIFEST, HEURISTIC, MCTS, OVERLAY_MANIFEST, ROOT, SOURCE_BOARD,
    VERSIONS, artifact_directory, option_values,
)
from xmage_gnn_entrant import JAVA_SHA256


GNN = "draftzero-fdn-gnn-100-fair"
GNN_VERSION = "draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696"
GNN_IMAGE = "sha256:4c480570ea09ce62c14a76f272f47bd90c0b98f67c1eb9444c5e321083547463"
WORKERS, CORES, MEMORY_MB = 4, 3, 4096
EVEN = range(0, 16, 2)
ODD = range(1, 16, 2)
PLAN = "stage1-plan.json"
STAGE2_PLAN = "stage2-plan.json"
PLAN_SCHEMA = "fdn-panel-screen-plan/v1"
SECRET = "screen-secret.json"
RECEIPT = "screen-receipt.json"
KIT_TELEMETRY = "kit-front-telemetry.json"


def digest(path):
    return store.sha256_hex(path.read_bytes())


def read_hashed(path, sha256=None):
    data = path.read_bytes()
    actual = store.sha256_hex(data)
    if sha256 is not None and actual != sha256:
        raise ValueError(f"SHA-256 mismatch for {path}: expected {sha256}, got {actual}")
    return strict_json_loads(data), actual


def batch_config(root, name, board, bots, first, second, indices):
    return {
        "schema": CONFIG_SCHEMA,
        "tournament_dir": str(root / "runs" / name),
        "format": board["format"],
        "deck_pool": [{"catalog_id": board["deck_pool"][index]} for index in indices],
        "engine": {"command": board["engine"]["command"]},
        "bots": [bots[first], bots[second]],
        "include_self_play": False,
        "matchups": [[first, second]],
        "pairs_per_matchup": len(indices),
        "stats_seed": board["stats_seed"],
        "time_control": board["time_control"],
        "workers": WORKERS,
        "resources": {"cpus": 1, "engine_cpus": 1, "memory_mb": MEMORY_MB, "gpu": False},
        "rating_anchor": second,
    }


def write_batch(root, name, board, bots, first, second, indices):
    path = artifact_directory(root / f"{name}.json")
    config = batch_config(root, name, board, bots, first, second, indices)
    parsed = TournamentConfig.from_json(config)
    if parsed.per_bot_resources or parsed.per_game_cores() != CORES:
        raise ValueError(f"{name}: the screen uses the shared {CORES}-core, {MEMORY_MB} MB/seat allocation")
    raw = store.write_json_atomic(path, parsed.to_json())
    return {"config_sha256": store.sha256_hex(raw), "decks": list(indices), "bots": [first, second]}


def stage1_batches(gate):
    for name in sorted(VERSIONS):
        if gate == "host_hour":
            yield name, name, range(16)
        else:
            yield f"{name}-even", name, EVEN
            yield f"{name}-odd", name, ODD
    yield GNN, GNN, EVEN


def plan_stage1(root, roster_path, deck_path, gate, probe_sha256, query_plan_sha256):
    roster, roster_sha = read_hashed(roster_path)
    pool, pool_sha = read_hashed(deck_path)
    board, _ = read_hashed(SOURCE_BOARD)
    if pool["deck_pool"] != board["deck_pool"] or len(board["deck_pool"]) != 16:
        raise ValueError("deck_pool must equal fdn-draftzero-v1 in its original 16-deck order")
    bots = roster["bots"]
    by_name = {bot["name"]: bot for bot in bots}
    if len(by_name) != len(bots) or set(by_name) - {BASELINE} != set(VERSIONS) | {GNN}:
        raise ValueError("roster must name each of the nine candidates and the FDN GNN once")
    for name, version in {**VERSIONS, GNN: GNN_VERSION}.items():
        if (by_name[name]["type"], by_name[name]["version"]) != ("subprocess", version):
            raise ValueError(f"{name}: expected the frozen subprocess version {version}")
        # xmage_gnn_entrant also emits board display metadata.
        by_name[name] = {key: value for key, value in by_name[name].items() if key != "display"}
    by_name[BASELINE] = HEURISTIC.to_json()
    command = board["engine"]["command"]
    command[command.index("--overlay-build-sha256") + 1] = OVERLAY_MANIFEST
    root = artifact_directory(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    secret = RunSecret.generate()
    store.write_json_atomic(root / SECRET, {"screen_secret": secret.hex()})
    batches = {
        name: write_batch(root, name, board, by_name, first, BASELINE, decks)
        for name, first, decks in stage1_batches(gate)
    }
    path = root / PLAN
    store.write_json_atomic(path, {
        "schema": PLAN_SCHEMA, "stage": 1, "gate": gate, "batches": batches,
        "deck_pool": board["deck_pool"], "deck_pool_sha256": pool_sha, "roster_sha256": roster_sha,
        "probe_sha256": probe_sha256, "query_plan_sha256": query_plan_sha256,
        "screen_secret_sha256": secret.commitment(),
    })
    return path


def load_plan(path, sha256):
    path = artifact_directory(path)
    plan, _ = read_hashed(path, sha256)
    if plan["schema"] != PLAN_SCHEMA or plan["stage"] not in (1, 2):
        raise ValueError(f"{path}: expected a screen plan")
    return path.parent, plan


def load_batch(root, plan, name):
    if not name or Path(name).name != name or name not in plan["batches"]:
        raise ValueError(f"unknown screen batch {name!r}")
    spec = plan["batches"][name]
    config, _ = read_hashed(artifact_directory(root / f"{name}.json"), spec["config_sha256"])
    parsed = TournamentConfig.from_json(config)
    expected = artifact_directory(root / "runs" / name)
    if Path(parsed.tournament_dir) != expected or expected != root / "runs" / name:
        raise ValueError(f"{name}: the run directory must be {root / 'runs' / name}")
    return parsed


def batch_secret(root, plan, name):
    secret = RunSecret.from_hex(store.read_json(root / SECRET)["screen_secret"])
    if secret.commitment() != plan["screen_secret_sha256"]:
        raise ValueError("screen secret differs from the frozen plan")
    # Each arena run starts game_index at zero and reveals its own run secret.
    return RunSecret(hmac.digest(secret.value, f"spellbench/fdn-panel-v1/screen:{name}".encode(), "sha256"))


def stage2_batches(finalists):
    if len(finalists) > 2 or len(set(finalists)) != len(finalists) or set(finalists) - set(VERSIONS):
        raise ValueError("supply zero, one or two distinct screen candidates in finalist slot order")
    if len(finalists) == 2:
        finalists = sorted(finalists, key=lambda name: name != MCTS)
        return [("stage2-slot1", finalists[0], range(1, 16, 4)), ("stage2-slot2", finalists[1], range(3, 16, 4))]
    return [("stage2-slot1", finalists[0] if finalists else BASELINE, ODD)]


def plan_stage2(root, plan, stage1_sha, finalists):
    if plan["stage"] != 1:
        raise ValueError("stage2 planning requires the Stage-1 plan")
    schedule = stage2_batches(finalists)
    path = root / STAGE2_PLAN
    gnn = load_batch(root, plan, GNN)
    bots = {bot.name: bot.to_json() for bot in gnn.bots}
    for name in finalists:
        config = load_batch(root, plan, name if plan["gate"] == "host_hour" else f"{name}-even")
        bots[name] = config.bots[0].to_json()
    board = {**gnn.to_json(), "deck_pool": plan["deck_pool"]}
    with screen_lock(root):
        if path.exists():
            raise ValueError(f"Stage 2 is already planned in {path}")
        batches = {name: write_batch(root, name, board, bots, GNN, other, decks) for name, other, decks in schedule}
        store.write_json_atomic(path, {**plan, "stage": 2, "stage1_plan_sha256": stage1_sha,
                                      "finalists": [bot for _, bot, _ in schedule if bot != BASELINE],
                                      "batches": batches})
    return path


def validate_launch(config):
    def flags(command, script, pins):
        if len(command) < 2 or Path(command[1]).resolve() != ROOT / "python/tools" / script:
            raise ValueError(f"screen requires {script}")
        for flag, value in pins.items():
            if option_values(command, flag) != (value,):
                raise ValueError(f"{script} requires the frozen {flag} {value}")
        if option_values(command, "--db-file", 2)[1:] != (CARD_DATABASE,):
            raise ValueError(f"{script} requires the frozen card database")
        for option in ("--work", "--runner-evidence-dir"):
            for path in option_values(command, option):
                artifact_directory(Path(path))

    flags(config.engine_command, "xmage_verified_entry.py", {
        "--manifest-sha256": ENGINE_MANIFEST, "--overlay-build-sha256": OVERLAY_MANIFEST,
    })
    for bot in config.bots:
        if bot.name == BASELINE:
            continue
        if bot.name == GNN:
            flags(bot.command, "xmage_gnn_runtime.py", {
                "--model-build-sha256": OVERLAY_MANIFEST, "--java-sha256": JAVA_SHA256,
                "--image": GNN_IMAGE, "--simulations": "100",
            })
        else:
            flags(bot.command, "xmage_kit_entry.py", {
                "--engine-sha256": ENGINE_MANIFEST, "--build-sha256": OVERLAY_MANIFEST,
                "--java-sha256": JAVA_SHA256,
            })
    kit_evidence_roots(config)


def kit_evidence_roots(config):
    roots = {}
    for bot in config.bots:
        if bot.name not in VERSIONS:
            continue
        option = option_values(bot.command, "--runner-evidence-dir")
        path = option[0] if option else os.environ.get("KIT_LOG_DIR")
        if not path:
            raise ValueError(f"{bot.name}: set --runner-evidence-dir or KIT_LOG_DIR for Front telemetry")
        roots[bot.name] = artifact_directory(Path(path))
    return roots


def kit_telemetry(rows, roots):
    """Join Front logs by game and seat. Front logs the same tag it sends in x_kit."""
    telemetry = {}
    for bot, root in roots.items():
        sessions = {(row.game_id, seat.seat) for row in rows for seat in row.seats if seat.name == bot}
        seen, duplicates = set(), set()
        tags, caps = Counter(), Counter()
        decisions = 0
        for path in root.glob("*/front.jsonl"):
            try:
                log = [json.loads(line) for line in path.read_bytes().splitlines() if line.strip()]
            except (OSError, ValueError):
                continue
            if any(not isinstance(event, dict) for event in log):
                continue
            starts = [event for event in log if event.get("event") == "game_start"]
            if len(starts) != 1:
                continue
            key = (starts[0].get("game_id"), starts[0].get("seat"))
            if key not in sessions:
                continue
            if key in seen:
                duplicates.add(key)
                continue
            seen.add(key)
            for event in log:
                if event.get("event") == "decision" and event.get("game_id") == key[0]:
                    decisions += 1
                    if event.get("tag") in ("cap", "wrapper"):
                        tags[event["tag"]] += 1
                    if isinstance(event.get("cap"), str) and event["cap"]:
                        caps[event["cap"]] += 1
        telemetry[bot] = {"sessions_expected": len(sessions), "sessions_found": len(seen),
                          "duplicate_sessions": len(duplicates), "logged_decisions": decisions,
                          "wire_tags": dict(tags), "front_cap_reasons": dict(caps)}
    return telemetry


def cpu_facts():
    model = platform.processor()
    if sys.platform == "linux":
        model = next((line.partition(":")[2].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                      if line.partition(":")[0].strip() == "model name"), model)
    return {"host": machine.host_name(), "cpu_model": model, "logical_cpus": os.cpu_count()}


@contextmanager
def screen_lock(root):
    path = root / ".active"
    path.mkdir()
    try:
        yield
    finally:
        path.rmdir()


def guarded_batch(root, plan, plan_sha, name, placement, *, qualify_only):
    config = load_batch(root, plan, name)
    directory = Path(config.tournament_dir)
    if directory.exists():
        raise ValueError(f"{name} already started; use its ledger and receipt")
    cpu = cpu_facts()
    if cpu["host"] != "computehost" or cpu["logical_cpus"] != 16 or not cpu["cpu_model"]:
        raise ValueError("screen requires SPELLBENCH_HOST_ALIAS=computehost on the 16-logical-CPU host")
    secret = batch_secret(root, plan, name)
    values = definition.placeholder_values(_placeholders(config), definition.load_local_values(ROOT / "benchmarks"),
                                           os.environ)
    resolve = partial(definition.substitute, values=values)
    executed = runner.executed_config(config, resolve)
    validate_launch(executed)
    files = run_files(executed)
    with screen_lock(root):
        if directory.exists():
            raise ValueError(f"{name} already started")
        if not qualify_only and plan["stage"] == 1 and name.endswith("-odd"):
            even = batch_receipt(root, plan, plan_sha, name.removesuffix("-odd") + "-even")
            if not even["complete"]:
                raise ValueError(f"{name}: the matched even half must finish first")
        evidence = artifact_directory(root / EVIDENCE_NAME)
        allocation = plan_for(executed, placement=placement, evidence=evidence, volumes={"run_dir": root}, files=files)
        if allocation.workers != WORKERS:
            raise ValueError(f"guard selected {allocation.workers} workers; frozen screen requires {WORKERS}")
        if qualify_only:
            return evidence
        try:
            runner.run_tournament(config, run_secret=secret, allocation=allocation, resolve=resolve,
                                  launch_files=files, record_timing=True, required_workers=WORKERS)
        finally:
            if (directory / store.MANIFEST_NAME).is_file():
                roots = kit_evidence_roots(executed)
                if roots:
                    store.write_json_atomic(directory / KIT_TELEMETRY, kit_telemetry(read_ledger(directory), roots))
                receipt = summarize_batch(directory, plan, plan_sha, name, cpu)
                store.write_json_atomic(directory / RECEIPT, receipt)
        return directory / RECEIPT


def read_ledger(directory):
    return parse_ledger(store.read_jsonl(directory / store.LEDGER_NAME))


def summarize_batch(directory, plan, plan_sha, name, cpu):
    manifest = store.read_json(directory / store.MANIFEST_NAME)
    if manifest["run"]["rated"] or manifest["allocation"]["workers"] != WORKERS:
        raise ValueError(f"{name}: expected an unrated {WORKERS}-worker batch")
    entry = next(file for file in manifest["files"] if file["path"] == store.LEDGER_NAME)
    ledger = directory / store.LEDGER_NAME
    if store.file_entry(ledger, ledger.name) != entry:
        raise ValueError(f"{name}: ledger differs from the manifest")
    rows = read_ledger(directory)
    timing_path = directory / runner.TIMING_NAME
    timing, timing_sha = read_hashed(timing_path)
    elapsed = None
    if timing["final_ledger_flush_ns"] is not None:
        elapsed = int(timing["final_ledger_flush_ns"]) - int(timing["first_dispatch_ns"])
        if elapsed <= 0:
            raise ValueError(f"{name}: invalid dispatch and flush timing")
    times = sorted(timing["game_wall_ms"])
    if len(times) != len(rows):
        raise ValueError(f"{name}: game timings differ from the ledger length")
    spec = plan["batches"][name]
    scheduled = 2 * len(spec["decks"])
    if len(rows) > scheduled or manifest["games"]["scheduled"] != scheduled or manifest["games"]["total"] != len(rows):
        raise ValueError(f"{name}: manifest game counts differ from the plan or ledger")
    failures, seat_failures, outcomes = [], Counter(), Counter()
    for index, row in enumerate(rows):
        expected_bots = spec["bots"] if index % 2 == 0 else spec["bots"][::-1]
        deck = plan["deck_pool"][spec["decks"][index // 2]]
        if (row.game_index != index or row.pair_index != index // 2 or row.pair_slot != index % 2
                or [seat.name for seat in row.seats] != expected_bots
                or any(slot.catalog_id != deck for slot in row.decks)):
            raise ValueError(f"{name}: game {index} differs from the frozen deck and seat order")
        if row.winner is not None:
            outcomes[row.seats[int(row.winner[1])].name] += 1
        elif row.outcome == "draw":
            outcomes["draw"] += 1
        if row.classification == "natural":
            continue
        fault = {"game_index": row.game_index, "game_id": row.game_id, "classification": row.classification,
                 "reason": row.reason}
        if row.classification == "forfeit":
            seat = row.adjudication.loser_seat
            bot = row.seats[int(seat[1])].name
            fault.update(seat=seat, bot=bot, cause=row.adjudication.cause)
            seat_failures[bot] += 1
        failures.append(fault)
    violations = manifest["validator"]["violations"]
    complete = len(rows) == scheduled and elapsed is not None and timing["completed_without_error"]
    receipt = {
        "batch": name, "plan_sha256": plan_sha, "config_sha256": spec["config_sha256"],
        "roster_sha256": plan["roster_sha256"], "deck_pool_sha256": plan["deck_pool_sha256"],
        "manifest_sha256": digest(directory / store.MANIFEST_NAME), "ledger_sha256": entry["sha256"],
        "timing_sha256": timing_sha, "cpu": cpu, "scheduled": scheduled, "recorded": len(rows),
        "complete": complete, "natural": len(rows) - len(failures), "violations": len(violations),
        "outcomes": dict(outcomes),
        "validator_violations": violations, "non_natural_endings": failures,
        "seat_failures": dict(seat_failures), "decisions_per_game": [row.decision_count for row in rows],
        "wall_ms": None if elapsed is None else (elapsed + 999_999) // 1_000_000,
        "busy_ms": sum(times), "game_wall_ms": {
            f"p{p}": times[(len(times) * p + 99) // 100 - 1] for p in (50, 90, 99)
        } | {"max": times[-1]} if times else {},
    }
    telemetry = directory / KIT_TELEMETRY
    if telemetry.is_file():
        receipt["kit_front"], receipt["kit_front_sha256"] = read_hashed(telemetry)
    return receipt


def batch_receipt(root, plan, plan_sha, name):
    config = load_batch(root, plan, name)
    directory = Path(config.tournament_dir)
    if not (directory / RECEIPT).is_file():
        raise ValueError(f"{name}: missing batch receipt")
    receipt = store.read_json(directory / RECEIPT)
    manifest = store.read_json(directory / store.MANIFEST_NAME)
    if revealed_secret(directory, manifest) != batch_secret(root, plan, name):
        raise ValueError(f"{name}: run secret differs from the screen")
    if store.read_json(directory / store.CONFIG_NAME) != config.to_json():
        raise ValueError(f"{name}: published config differs from the plan")
    if receipt != summarize_batch(directory, plan, plan_sha, name, receipt["cpu"]):
        raise ValueError(f"{name}: receipt differs from the frozen plan or run artifacts")
    return receipt


def assemble_stage1(root, plan, plan_sha):
    schedule = list(stage1_batches(plan["gate"]))
    if plan["stage"] != 1 or set(plan["batches"]) != {name for name, _, _ in schedule}:
        raise ValueError("expected all frozen Stage-1 batches")
    candidates = {name: {"natural": 0, "violations": 0, "wall_ms": 0} for name in VERSIONS}
    receipts = {}
    gnn_wall_ms = None
    for name, first, _ in schedule:
        receipt = receipts[name] = batch_receipt(root, plan, plan_sha, name)
        if not receipt["complete"]:
            raise ValueError(f"{name}: incomplete Stage-1 batch")
        if first == GNN:
            gnn_wall_ms = receipt["wall_ms"]
            continue
        candidate = candidates[first]
        for key in ("natural", "violations", "wall_ms"):
            candidate[key] += receipt[key]
        if name.endswith("-even"):
            candidate["wall_ms_16"] = receipt["wall_ms"]
    if any(receipt["cpu"] != receipts[GNN]["cpu"] for receipt in receipts.values()):
        raise ValueError("Stage-1 batches were measured on different CPU configurations")
    return {"probe_sha256": plan["probe_sha256"], "query_plan_sha256": plan["query_plan_sha256"],
            "plan_sha256": plan_sha, "throughput_gate": plan["gate"], "candidates": candidates,
            "gnn_wall_ms_16": gnn_wall_ms, "batches": receipts}


def stage2_report(root, plan, plan_sha):
    if plan["stage"] != 2:
        raise ValueError("stage2 reporting requires the Stage-2 plan")
    _, earlier = load_plan(root / PLAN, plan["stage1_plan_sha256"])
    receipts = {}
    missing = []
    for name in plan["batches"]:
        config = load_batch(root, plan, name)
        if (Path(config.tournament_dir) / RECEIPT).is_file():
            receipts[name] = batch_receipt(root, plan, plan_sha, name)
        else:
            missing.append(name)
    gnn = batch_receipt(root, earlier, plan["stage1_plan_sha256"], GNN)
    if any(receipt["cpu"] != gnn["cpu"] for receipt in receipts.values()):
        raise ValueError("GNN screen batches were measured on different CPU configurations")
    return {
        "plan_sha256": plan_sha, "stage1_gnn": gnn, "batches": receipts, "missing_batches": missing,
        "hold_launch": bool(missing) or any(not row["complete"] or row["non_natural_endings"] or row["violations"]
                                           for row in [gnn, *receipts.values()]),
        "disqualified_finalists": sorted({bot for row in receipts.values() for bot in row["seat_failures"]
                                          if bot in plan["finalists"]}),
    }


def sha_arg(value):
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise argparse.ArgumentTypeError("expected 64 lowercase hexadecimal digits")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    planning = commands.add_parser("plan")
    planning.add_argument("--roster", type=Path, required=True)
    planning.add_argument("--deck-pool", type=Path, default=SOURCE_BOARD)
    planning.add_argument("--out", type=Path, required=True)
    planning.add_argument("--gate", choices=("host_hour", "gnn_relative"), default="host_hour")
    planning.add_argument("--probe-sha256", type=sha_arg, required=True)
    planning.add_argument("--query-plan-sha256", type=sha_arg, required=True)
    for command in ("qualify", "run", "stage1", "stage2"):
        sub = commands.add_parser(command)
        sub.add_argument("--plan", type=Path, required=True)
        sub.add_argument("--plan-sha256", type=sha_arg, required=True)
        if command in ("run", "qualify"):
            sub.add_argument("--batch", required=True)
            sub.add_argument("--placement", required=True)
        if command == "stage2":
            sub.add_argument("--finalist", action="append", default=[])
            sub.add_argument("--report", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            path = plan_stage1(args.out, args.roster, args.deck_pool, args.gate, args.probe_sha256,
                               args.query_plan_sha256)
        else:
            root, plan = load_plan(args.plan, args.plan_sha256)
            if args.command in ("run", "qualify"):
                path = guarded_batch(root, plan, args.plan_sha256, args.batch, args.placement,
                                     qualify_only=args.command == "qualify")
                if args.command == "run":
                    receipt = store.read_json(path)
                    stage2_fault = plan["stage"] == 2 and (receipt["non_natural_endings"] or receipt["violations"])
                    if stage2_fault or not receipt["complete"]:
                        status = "Stage 2 holds launch" if plan["stage"] == 2 else "Incomplete Stage-1 batch"
                        print(f"{status}. See {path}", file=sys.stderr)
                        return 1
            elif args.command == "stage1":
                path = artifact_directory(root / "stage1-receipt.json")
                store.write_json_atomic(path, assemble_stage1(root, plan, args.plan_sha256))
            elif args.report:
                if args.finalist:
                    raise ValueError("--report uses the frozen finalists from the Stage-2 plan")
                path = artifact_directory(root / "stage2-receipt.json")
                report = stage2_report(root, plan, args.plan_sha256)
                store.write_json_atomic(path, report)
                if report["hold_launch"]:
                    print(f"Stage 2 holds launch. See {path}", file=sys.stderr)
                    return 1
            else:
                path = plan_stage2(root, plan, args.plan_sha256, args.finalist)
        print(f"{digest(path)}  {path}")
        return 0
    except (OSError, ValueError, TypeError, KeyError, PinningError, SpellbenchError, TournamentError, ThroughputError,
            store.StoreError) as error:
        print(f"screen: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
