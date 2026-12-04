"""Plan, qualify and record the unrated fdn-panel-v1 reference screen.

Run plan with a JSON roster object containing a "bots" array on the
run host. It must contain the nine kit candidates and the pinned DraftZero
GNN; heuristic is supplied by the tool. --deck-pool accepts the source
benchmark JSON. Keep the output directory outside Git. Freeze the printed
plan SHA-256 and pass it to all subsequent commands.
Pass the pinned GNN checkout's python/tools directory as --gnn-source.
The frozen directory supplies XMAGE_GNN_SOURCE and XMAGE_GNN_RUNTIME.

Qualify and run use the normal arena launch guard. The operator must reserve
computehost exclusively for the screen, with its runtime inputs and local
placeholder values available. Qualification games use independent secrets
and are outside the 320-game measurement. Qualify each batch containing GNN
or kit-mcts, including Stage 2, to measure one four-worker wave before play. Freeze the
OS-reported CPU model, physical and logical core counts, and physical RAM
bytes at planning. Stage 2 takes finalists in the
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
import re
import subprocess
import sys
from threading import Event, Thread
from time import monotonic

import host_slots_v1
from spellbench.arena import machine, runner, store
from spellbench.arena.allocation import ThroughputError
from spellbench.arena.config import CONFIG_SCHEMA, TournamentConfig, TournamentError
from spellbench.arena.engine_records import plain_path
from spellbench.arena.ledger import parse_ledger
from spellbench.arena.manifest import EngineFile, revealed_secret
from spellbench.arena.validate import validate_tournament_dir
from spellbench.bench import definition
from spellbench.bench.run import EVIDENCE_NAME, _placeholders, plan_for, qualification_play, run_files
from spellbench.errors import SpellbenchError
from spellbench.file_pins import PinningError, sha256_file, verify_files
from spellbench.paths import is_link
from spellbench.run_secret import RunSecret
from spellbench.wire import strict_json_loads

from fdn_combat_probe import (
    BASELINE, CARD_DATABASE, ENGINE_MANIFEST, ENGINE_OPTIONS, HEURISTIC, MCTS, OVERLAY_MANIFEST, REFUSAL,
    ROOT, SOURCE_BOARD,
    VERSIONS, artifact_directory, option_values,
)
from xmage_gnn_entrant import JAVA_SHA256


GNN = "draftzero-fdn-gnn-100-fair"
GNN_VERSION = "draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696"
GNN_IMAGE = "sha256:4c480570ea09ce62c14a76f272f47bd90c0b98f67c1eb9444c5e321083547463"
GNN_SOURCE_REVISION = "6d753a173c86401b167d71d424a9936ac3c4e4d0"
GNN_RELEASE_SHA256 = "9fe4337080dfd3cda38fddabddff825bc5b05fba8d83aa3eeb6f3179dbbd5404"
GNN_RUNTIME = "xmage_gnn_runtime.py"
GNN_EVIDENCE = "gnn-identity.json"
GNN_PINS = {"--model-build-sha256": OVERLAY_MANIFEST, "--image": GNN_IMAGE, "--simulations": "100"}

# Import the declared checkout's runtime in a separate Python process so the
# screen checkout's already imported modules cannot influence its identity.
GNN_IDENTITY_SCRIPT = """
import hashlib
import json
import sys
from pathlib import Path

source, manifest, checksum, build, image = sys.argv[1:]
raw = Path(manifest).read_bytes()
if hashlib.sha256(raw).hexdigest() != checksum:
    raise ValueError("GNN release manifest differs from its frozen pin")
sys.path.insert(0, source)
from xmage_gnn_runtime import identity

print(json.dumps(identity(simulations=100, build_sha256=build, image=image, manifest_bytes=raw)))
"""

WORKERS, CORES, MEMORY_MB = 4, 3, 4096
EVEN = range(0, 16, 2)
ODD = range(1, 16, 2)
PLAN = "stage1-plan.json"
STAGE2_PLAN = "stage2-plan.json"
PLAN_SCHEMA = "fdn-panel-screen-plan/v1"
SECRET = "screen-secret.json"
RECEIPT = "screen-receipt.json"
KIT_TELEMETRY = "kit-front-telemetry.json"
INVALID_SCREEN = "SCREEN-INVALID.json"
SLOTS_EVIDENCE = "host-slots.json"
WAVE_EVIDENCE = "qualification-wave.json"
KIT_OPTIONS = frozenset({
    "--java", "--java-sha256", "--build-manifest", "--build-sha256", "--engine-build", "--engine-sha256",
    "--xmx", "--runner-evidence-dir", "--db", "--db-file", "--work", "--entry",
})
GNN_OPTIONS = frozenset({
    "--java", "--java-sha256", "--engine", "--model-build", "--model-build-sha256", "--search-math",
    "--manifest", "--root", "--image", "--simulations", "--db-file", "--db-sha256", "--work",
})
HOST_FIELDS = ("cpu_model", "physical_cores", "logical_cpus", "ram_bytes")


def digest(path):
    return store.sha256_hex(path.read_bytes())


def read_hashed(path, sha256=None):
    data = path.read_bytes()
    actual = store.sha256_hex(data)
    if sha256 is not None and actual != sha256:
        raise ValueError(f"SHA-256 mismatch for {path}: expected {sha256}, got {actual}")
    return strict_json_loads(data), actual


def gnn_placeholders(source):
    return {"XMAGE_GNN_SOURCE": str(source), "XMAGE_GNN_RUNTIME": str(source / GNN_RUNTIME)}


def placeholder_resolver(names, overrides=None):
    local = definition.load_local_values(ROOT / "benchmarks")
    values = definition.placeholder_values(names, local, {**os.environ, **(overrides or {})})
    return partial(definition.substitute, values=values)


def gnn_runtime_path(command, source):
    runtime = source / GNN_RUNTIME
    if len(command) < 2 or plain_path(Path(command[1]).absolute()) != runtime or not runtime.is_file():
        raise ValueError(f"screen requires {GNN_RUNTIME} inside its declared GNN source directory {source}")


def gnn_manifest(command, source):
    if "--manifest" in command:
        manifest = option_values(command, "--manifest")
        if not manifest:
            raise ValueError("GNN launcher requires standalone --manifest PATH")
        return Path(manifest[0])
    return source.parents[1] / "engines" / "xmage" / "releases.json"


def compute_gnn_identity(source, manifest, version):
    try:
        git_root = Path(subprocess.check_output(
            ["git", "-C", str(source), "rev-parse", "--show-toplevel"], text=True, stderr=subprocess.PIPE
        ).strip()).resolve()
        revision = subprocess.check_output(
            ["git", "-C", str(git_root), "rev-parse", "HEAD"], text=True, stderr=subprocess.PIPE
        ).strip()
    except subprocess.CalledProcessError as exc:
        raise ValueError("GNN source must be in a Git checkout") from exc
    if git_root == ROOT.resolve() or source != git_root / "python" / "tools" or revision != GNN_SOURCE_REVISION:
        raise ValueError(f"GNN source must be the python/tools directory in a separate {GNN_SOURCE_REVISION} checkout")
    git = ["git", "-C", str(git_root)]
    status = subprocess.check_output([*git, "status", "--porcelain", "--untracked-files=all", "--", "python/tools"])
    if status:
        raise ValueError("GNN checkout has modified or untracked files under python/tools")
    tracked = subprocess.check_output(
        [*git, "ls-files", "-z", "--", "python/tools"], encoding="utf-8"
    ).split("\0")
    gnn_runtime_path((sys.executable, str(source / GNN_RUNTIME)), source)
    try:
        result = subprocess.run(
            [sys.executable, "-B", "-I", "-c", GNN_IDENTITY_SCRIPT, str(source), str(manifest),
             GNN_RELEASE_SHA256, OVERLAY_MANIFEST, GNN_IMAGE], check=True, capture_output=True,
        )
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode("utf-8", errors="replace").strip().splitlines()
        raise ValueError(f"cannot compute pinned GNN identity: {detail[-1] if detail else exc}") from exc
    identity = strict_json_loads(result.stdout)
    if (identity["name"], identity["version"]) != (GNN, version):
        raise ValueError(f"GNN identity {identity['name']} {identity['version']} differs from frozen {GNN} {version}")
    source_hashes = identity["identity"]["source_sha256"]
    if GNN_RUNTIME not in source_hashes or any(
        not re.fullmatch(r"[a-zA-Z0-9_]+\.py", name) or not re.fullmatch(r"[0-9a-f]{64}", sha)
        for name, sha in source_hashes.items()
    ):
        raise ValueError("invalid source hashes in the GNN identity")
    tracked_python = {}
    for name in tracked:
        if name.endswith(".py"):
            path = plain_path(git_root / name)
            tracked_python[path.relative_to(source).as_posix()] = sha256_file(path)[0]
    for name, sha in source_hashes.items():
        if tracked_python.get(name) != sha:
            raise ValueError(f"GNN identity source hash differs from the tracked file on disk: {name}")
    return {
        "directory": str(source), "git_head": revision,
        "source_digest": store.sha256_hex(store.canonical_bytes(source_hashes)), "identity": identity,
        "tracked_python_sha256": tracked_python,
    }


def freeze_gnn_source(bot, source):
    if source is None:
        raise ValueError("a roster with the GNN requires --gnn-source")
    source = plain_path(Path(source).absolute()).resolve(strict=True)
    command = bot["command"]
    if len(command) < 2:
        raise ValueError("GNN roster entry requires a runtime command")
    # Other work-path placeholders can remain unresolved until launch.
    pins = {flag: option_values(command, flag) for flag in GNN_PINS}
    launch = [command[1], *option_values(command, "--manifest"), *(arg for args in pins.values() for arg in args)]
    names = {name for part in launch for name in definition.PLACEHOLDER_PATTERN.findall(part)}
    resolve = placeholder_resolver(names, gnn_placeholders(source))
    gnn_runtime_path((command[0], resolve(command[1])), source)
    for flag, expected in GNN_PINS.items():
        if tuple(resolve(arg) for arg in pins[flag]) != (expected,):
            raise ValueError(f"GNN roster entry requires frozen {flag} {expected}")
    manifest = resolve(str(gnn_manifest(command, source)))
    return compute_gnn_identity(source, Path(manifest), bot["version"])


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
    if gate not in ("host_hour", "gnn_relative"):
        raise ValueError("unknown predeclared throughput gate")
    for name in sorted(VERSIONS):
        if gate == "host_hour":
            yield name, name, range(16)
        else:
            yield f"{name}-even", name, EVEN
            yield f"{name}-odd", name, ODD
    yield GNN, GNN, EVEN


def plan_stage1(root, roster_path, deck_path, gate, probe_sha256, query_plan_sha256, host, *, gnn_source=None):
    validate_host_declaration(host)
    schedule = list(stage1_batches(gate))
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
    gnn = freeze_gnn_source(by_name[GNN], gnn_source)
    by_name[BASELINE] = HEURISTIC.to_json()
    command = board["engine"]["command"]
    command[command.index("--overlay-build-sha256") + 1] = OVERLAY_MANIFEST
    root = artifact_directory(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    secret = RunSecret.generate()
    store.write_json_atomic(root / SECRET, {"screen_secret": secret.hex()})
    batches = {
        name: write_batch(root, name, board, by_name, first, BASELINE, decks)
        for name, first, decks in schedule
    }
    path = root / PLAN
    store.write_json_atomic(path, {
        "schema": PLAN_SCHEMA, "stage": 1, "gate": gate, "batches": batches,
        "deck_pool": board["deck_pool"], "deck_pool_sha256": pool_sha, "roster_sha256": roster_sha,
        "probe_sha256": probe_sha256, "query_plan_sha256": query_plan_sha256,
        "screen_secret_sha256": secret.commitment(), "host": host, "gnn_source": gnn,
    })
    return path


def load_plan(path, sha256):
    path = artifact_directory(path)
    plan, _ = read_hashed(path, sha256)
    if plan["schema"] != PLAN_SCHEMA or plan["stage"] not in (1, 2):
        raise ValueError(f"{path}: expected a screen plan")
    if not plan.get("gnn_source"):
        raise ValueError(f"{path}: screen plan has no frozen GNN source; plan with --gnn-source")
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
    if ([bot.name for bot in parsed.bots] != spec["bots"]
            or parsed.matchups != (tuple(spec["bots"]),) or parsed.include_self_play
            or parsed.pairs_per_matchup != len(spec["decks"])
            or [deck.catalog_id for deck in parsed.deck_pool or ()]
            != [plan["deck_pool"][index] for index in spec["decks"]]
            or parsed.per_bot_resources or parsed.per_game_cores() != CORES
            or parsed.workers != WORKERS or parsed.resources.memory_mb != MEMORY_MB):
        raise ValueError(f"{name}: config differs from the frozen batch schedule or allocation")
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
    check_schedule(plan, 1, stage1_batches(plan["gate"]), opponent=BASELINE)
    schedule = stage2_batches(finalists)
    path = root / STAGE2_PLAN
    gnn = load_batch(root, plan, GNN)
    bots = {bot.name: bot.to_json() for bot in gnn.bots}
    for name in finalists:
        config = load_batch(root, plan, name if plan["gate"] == "host_hour" else f"{name}-even")
        bots[name] = config.bots[0].to_json()
    board = {**gnn.to_json(), "deck_pool": plan["deck_pool"]}
    with screen_lock(root):
        if (root / INVALID_SCREEN).exists():
            raise ValueError("screen setup failed; declare and confirm a fresh screen plan")
        if path.exists():
            raise ValueError(f"Stage 2 is already planned in {path}")
        batches = {name: write_batch(root, name, board, bots, GNN, other, decks) for name, other, decks in schedule}
        store.write_json_atomic(path, {**plan, "stage": 2, "stage1_plan_sha256": stage1_sha,
                                      "finalists": [bot for _, bot, _ in schedule if bot != BASELINE],
                                      "batches": batches})
    return path


def validate_launch(config, gnn_source=None):
    def flags(command, script, allowed, pins, *, engine=False, gnn=False):
        if gnn:
            if gnn_source is None:
                raise ValueError("screen plan has no declared GNN source")
            gnn_runtime_path(command, gnn_source)
        elif len(command) < 2 or Path(command[1]).resolve() != ROOT / "python/tools" / script:
            raise ValueError(f"screen requires {script}")
        options = {}
        index = 2
        while index < len(command):
            flag = command[index]
            if flag not in allowed or flag in options:
                raise ValueError(f"{script} requires unique reviewed launcher options in standalone form: {flag}")
            operands = 0 if flag == "--stack-text" else 2 if flag == "--db-file" and not gnn else 1
            values = command[index + 1:index + 1 + operands]
            if len(values) != operands or any(value.startswith("-") for value in values):
                raise ValueError(f"{script} has the wrong operands for {flag}")
            options[flag] = values
            index += 1 + operands
        for flag, value in pins.items():
            if options.get(flag) != (value,):
                raise ValueError(f"{script} requires the frozen {flag} {value}")
        database = options.get("--db-file", ())
        database_sha = options.get("--db-sha256") if gnn else database[1:]
        if not database or database_sha != (CARD_DATABASE,):
            raise ValueError(f"{script} requires the frozen card database")
        work = options.get("--work")
        if not work:
            raise ValueError(f"{script} requires standalone --work PATH")
        artifact_directory(Path(work[0]))
        if engine:
            if "--stack-text" not in options:
                raise ValueError(f"{script} requires --stack-text")
            java = options.get("--java")
            if not java or sha256_file(Path(java[0]))[0] != JAVA_SHA256:
                raise ValueError(f"{script} requires the frozen Java executable")

    flags(config.engine_command, "xmage_verified_entry.py", ENGINE_OPTIONS, {
        "--manifest-sha256": ENGINE_MANIFEST, "--overlay-build-sha256": OVERLAY_MANIFEST,
    }, engine=True)
    for bot in config.bots:
        if bot.name == BASELINE:
            continue
        if bot.name == GNN:
            flags(bot.command, GNN_RUNTIME, GNN_OPTIONS, {
                **GNN_PINS, "--java-sha256": JAVA_SHA256,
            }, gnn=True)
        else:
            flags(bot.command, "xmage_kit_entry.py", KIT_OPTIONS, {
                "--engine-sha256": ENGINE_MANIFEST, "--build-sha256": OVERLAY_MANIFEST,
                "--java-sha256": JAVA_SHA256,
            })
    kit_evidence_roots(config)


def check_gnn_launch(bot, source_pin):
    if bot.version != GNN_VERSION:
        raise ValueError(f"{bot.name} must declare the frozen GNN version {GNN_VERSION}")
    source = Path(source_pin["directory"])
    manifest = gnn_manifest(bot.command, source)
    observed = compute_gnn_identity(source, manifest, GNN_VERSION)
    if observed != source_pin:
        raise ValueError("GNN identity, source digest or git HEAD differs from the frozen plan")
    return observed


def pin_gnn_files(files, bot, source_pin):
    """Carry the identity's exact source bytes through guard, preflight and worker checks."""
    source = Path(source_pin["directory"])
    expected = {source / name: sha for name, sha in source_pin["tracked_python_sha256"].items()}
    expected[gnn_manifest(bot.command, source).resolve()] = GNN_RELEASE_SHA256
    already_pinned = {file.path: file.sha256 for file in files}
    extra = tuple(EngineFile(index, path.name, sha, path.stat().st_size, path)
                  for index, (path, sha) in enumerate(expected.items(), len(files))
                  if already_pinned.get(path) != sha)
    verify_files(extra)
    return (*files, *extra)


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
        decisions, refusals, refusal_markers, refusal_stderr_lines, incomplete_stderr = 0, 0, 0, 0, 0
        for path in sorted(root.glob("*/front.jsonl")):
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
            markers = len(list(path.parent.glob("runner-refusal-*.json")))
            stderr_path = path.parent / "runner-stderr.log"
            try:
                if not stderr_path.is_file() or is_link(stderr_path):
                    raise ValueError("runner stderr is missing or is not a regular file")
                stderr = stderr_path.read_text(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                incomplete_stderr += 1
                stderr = ""
            lines = sum(REFUSAL in line for line in stderr.splitlines())
            refusal_markers += markers
            refusal_stderr_lines += lines
            refusals += bool(markers or lines)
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
                          "runner_refusal_sessions": refusals, "runner_refusal_markers": refusal_markers,
                          "runner_refusal_stderr_lines": refusal_stderr_lines,
                          "incomplete_runner_stderr": incomplete_stderr,
                          "duplicate_sessions": len(duplicates), "logged_decisions": decisions,
                          "wire_tags": dict(tags), "front_cap_reasons": dict(caps)}
    return telemetry


def setup_failed(telemetry):
    return any(row["runner_refusal_sessions"] or row["duplicate_sessions"]
               or row["incomplete_runner_stderr"]
               or row["sessions_expected"] != row["sessions_found"] for row in telemetry.values())


def memory_bytes():
    """Return physical total and available bytes using the host's memory accounting."""
    if sys.platform == "linux":
        fields = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
        return tuple(int(fields[key].split()[0]) * 1024 for key in ("MemTotal", "MemAvailable"))
    if os.name == "nt":
        import ctypes

        class MemoryStatus(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (name, ctypes.c_ulonglong) for name in ("total", "available", "total_page", "available_page",
                                                       "total_virtual", "available_virtual", "available_extended")
            ]

        status = MemoryStatus()
        status.length = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return status.total, status.available
    raise ValueError("physical memory accounting is unavailable")


def cpu_facts():
    if sys.platform == "linux":
        cpus = [dict((key.strip(), value.strip()) for key, _, value in
                     (line.partition(":") for line in block.splitlines()) if key.strip())
                for block in Path("/proc/cpuinfo").read_text().strip().split("\n\n")]
        model = cpus[0]["model name"]
        physical = len({(cpu["physical id"], cpu["core id"]) for cpu in cpus})
    elif os.name == "nt":
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            model, _ = winreg.QueryValueEx(key, "ProcessorNameString")
        physical = len(host_slots_v1.topology())
    else:
        raise ValueError("physical CPU topology is unavailable")
    if type(model) is not str:
        raise ValueError("physical CPU model is unavailable")
    return {"host": machine.host_name(), "cpu_model": model.strip(), "logical_cpus": os.cpu_count(),
            "physical_cores": physical, "ram_bytes": memory_bytes()[0], "usable_cpus": machine.usable_cpus()}


def validate_host_declaration(host):
    if (not isinstance(host, dict) or set(host) != set(HOST_FIELDS)
            or type(host["cpu_model"]) is not str or not host["cpu_model"].strip()
            or any(type(host[key]) is not int or host[key] <= 0 for key in HOST_FIELDS[1:])
            or host["physical_cores"] > host["logical_cpus"] or host["logical_cpus"] < WORKERS * CORES):
        raise ValueError("declare the computehost CPU model, physical and logical CPU counts, and physical RAM bytes")


def check_host(cpu, plan):
    validate_host_declaration(plan["host"])
    if cpu["host"] != "computehost":
        raise ValueError("screen requires SPELLBENCH_HOST_ALIAS=computehost")
    measured = {key: cpu[key] for key in HOST_FIELDS}
    validate_host_declaration(measured)
    if measured != plan["host"]:
        raise ValueError(f"measured CPU/RAM facts differ from the frozen plan: {cpu}")
    if type(cpu["usable_cpus"]) is not int or not WORKERS * CORES <= cpu["usable_cpus"] <= cpu["logical_cpus"]:
        raise ValueError(f"screen requires {WORKERS * CORES} to {cpu['logical_cpus']} usable CPUs")


def valid_slots(status):
    return (isinstance(status, dict) and isinstance(status.get("claims"), list)
            and isinstance(status.get("queue"), list) and isinstance(status.get("timed"), dict)
            and type(status["timed"].get("held")) is bool)


def slots_conflicted(observed):
    return (not isinstance(observed, dict) or bool(observed.get("first_conflict") or observed.get("error"))
            or any(not valid_slots(observed.get(boundary)) for boundary in ("start", "end")))


def host_slots_status():
    status = host_slots_v1.status()
    if not valid_slots(status):
        raise ValueError("host_slots returned incomplete status")
    timed = dict(status["timed"])
    token = os.environ.get(host_slots_v1.TOKEN_ENV)
    if timed["held"] and token:
        timed["ours"] = host_slots_v1.timed_state().get("token_sha256") == host_slots_v1.token_hash(token)
    return {"claims": [claim["id"] for claim in status["claims"]],
            "queue": [ticket["id"] for ticket in status["queue"]], "timed": timed}


def other_work(status):
    own_claim = os.environ.get(host_slots_v1.CLAIM_ENV)
    return (
        any(not own_claim or claim != own_claim for claim in status["claims"])
        or bool(status["queue"]) or (status["timed"]["held"] and not status["timed"].get("ours")))


class SlotObservation:
    """Check admission at both boundaries and sample while the arena waits for results."""

    def __init__(self):
        self.start = host_slots_status()
        if not valid_slots(self.start):
            raise ValueError("host_slots returned incomplete start status")
        if other_work(self.start):
            raise ValueError(f"computehost has other claims, queued work or a timed hold: {self.start}")
        self.next_check = monotonic() + 5
        self.conflict = None
        self.error = None
        self.dispatched = False

    def poll(self, *, final=False):
        if not final and monotonic() < self.next_check:
            return None
        self.next_check = monotonic() + 5
        try:
            status = host_slots_status()
            if not valid_slots(status):
                raise ValueError("host_slots returned incomplete status")
            if other_work(status) and self.conflict is None:
                self.conflict = status
            return status
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            return None

    def finish(self):
        end = self.poll(final=True)
        return {"start": self.start, "end": end, "first_conflict": self.conflict, "error": self.error}

    def guard(self):
        if self.dispatched:
            self.poll()
            return
        self.poll(final=True)
        if self.conflict or self.error:
            raise ValueError("computehost availability changed during preflight")
        self.dispatched = True


@contextmanager
def memory_peak():
    stop = Event()
    evidence = {"peak_memory_bytes": 0, "memory_samples": 0, "memory_error": None}

    def observe():
        try:
            total, available = memory_bytes()
            evidence["peak_memory_bytes"] = max(evidence["peak_memory_bytes"], total - available)
            evidence["memory_samples"] += 1
        except (OSError, ValueError, KeyError) as exc:
            evidence["memory_error"] = str(exc)

    def sample():
        while not stop.wait(0.2):
            observe()

    observe()
    thread = Thread(target=sample, daemon=True)
    thread.start()
    try:
        yield evidence
    finally:
        stop.set()
        thread.join()
        observe()


def receipt_dir(root, name):
    return artifact_directory(root / "receipts" / name)


def qualify_wave(config, root, path, binding, files, cpu):
    """Use the guard's qualification player for one sampled four-worker wave."""
    indices = tuple(range(WORKERS))
    rows = []
    slots = SlotObservation()
    play = qualification_play(config, games=indices, files=files, storage_dir=root, on_game=rows.append,
                              guard=slots.guard)
    error = None
    with memory_peak() as memory:
        try:
            play(WORKERS, indices)
        except (Exception, KeyboardInterrupt) as exc:
            error = exc
        finally:
            play.finish()
    observed = slots.finish()
    kit = kit_telemetry(rows, kit_evidence_roots(config))
    if setup_failed(kit):
        store.write_json_atomic(root / INVALID_SCREEN, {**binding, "reason": "kit_qualification_setup_failed"})
    natural = sum(row.classification == "natural" for row in rows)
    accepted = (error is None and natural == WORKERS and not setup_failed(kit)
                and memory["memory_error"] is None and memory["peak_memory_bytes"] * 100 <= cpu["ram_bytes"] * 85
                and not slots_conflicted(observed))
    store.write_json_atomic(path, {**binding, **memory, "cpu": cpu, "accepted": accepted, "natural": natural,
                                  "workers": WORKERS, "game_ids": [row.game_id for row in rows],
                                  "kit_front": kit, "host_slots": observed,
                                  "error": None if error is None else type(error).__name__})
    if error is not None:
        raise error
    if not accepted:
        raise ValueError(f"four-worker qualification failed; see {path}")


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
    check_host(cpu, plan)
    secret = batch_secret(root, plan, name)
    has_gnn = any(bot.name == GNN for bot in config.bots)
    source_pin = plan.get("gnn_source")
    source = Path(source_pin["directory"]) if has_gnn and source_pin else None
    resolve = placeholder_resolver(_placeholders(config), gnn_placeholders(source) if source is not None else None)
    executed = runner.executed_config(config, resolve)
    validate_launch(executed, source)
    gnn = next((bot for bot in executed.bots if bot.name == GNN), None)
    identity = check_gnn_launch(gnn, source_pin) if gnn is not None else None
    files = run_files(executed)
    if gnn is not None:
        files = pin_gnn_files(files, gnn, source_pin)
    with screen_lock(root):
        if (root / INVALID_SCREEN).exists():
            raise ValueError("screen setup failed; declare and confirm a fresh screen plan before playing again")
        if directory.exists():
            raise ValueError(f"{name} already started")
        for path in (root / "receipts").glob(f"*/{RECEIPT}"):
            if store.read_json(path)["cpu"]["usable_cpus"] != cpu["usable_cpus"]:
                raise ValueError("usable CPU count differs from an earlier screen batch")
        if not qualify_only and plan["stage"] == 1 and name.endswith("-odd"):
            even = batch_receipt(root, plan, plan_sha, name.removesuffix("-odd") + "-even")
            if not even["complete"]:
                raise ValueError(f"{name}: the matched even half must finish first")
        output = receipt_dir(root, name)
        wave = output / WAVE_EVIDENCE
        heavy = bool({GNN, MCTS} & {bot.name for bot in config.bots})
        binding = {"plan_sha256": plan_sha, "config_sha256": plan["batches"][name]["config_sha256"]}
        if identity is not None:
            binding["gnn_identity"] = identity
        if heavy and not qualify_only:
            if not wave.is_file():
                raise ValueError(f"{name}: run qualify to measure a four-worker wave first")
            prior = store.read_json(wave)
            if (prior.get("accepted") is not True or prior.get("cpu") != cpu or "workload" not in prior
                    or slots_conflicted(prior.get("host_slots"))
                    or any(prior.get(key) != value for key, value in binding.items())):
                raise ValueError(f"{name}: four-worker qualification differs from the batch or host")
        SlotObservation()  # Refuse conflicts before qualification can play.
        evidence = artifact_directory(root / EVIDENCE_NAME)
        allocation = plan_for(executed, placement=placement, evidence=evidence, volumes={"run_dir": root}, files=files)
        if allocation.workers != WORKERS:
            raise ValueError(f"guard selected {allocation.workers} workers; frozen screen requires {WORKERS}")
        if gnn is not None:
            identity = check_gnn_launch(gnn, source_pin)
        if heavy:
            if qualify_only:
                qualify_wave(executed, root, wave, {**binding, "workload": allocation.workload}, files, cpu)
                return wave
            if prior["workload"] != allocation.workload:
                raise ValueError(f"{name}: four-worker qualification differs from the current workload")
        elif qualify_only:
            return evidence
        slots = SlotObservation()
        try:
            runner.run_tournament(config, run_secret=secret, allocation=allocation, resolve=resolve,
                                  launch_files=files, record_timing=True, required_workers=WORKERS, guard=slots.guard)
        finally:
            if (directory / store.MANIFEST_NAME).is_file():
                if identity is not None:
                    store.write_json_atomic(output / GNN_EVIDENCE, identity)
                store.write_json_atomic(output / SLOTS_EVIDENCE, slots.finish())
                roots = kit_evidence_roots(executed)
                if roots:
                    telemetry = kit_telemetry(read_ledger(directory), roots)
                    store.write_json_atomic(output / KIT_TELEMETRY, telemetry)
                    if setup_failed(telemetry):
                        store.write_json_atomic(root / INVALID_SCREEN, {"batch": name, "plan_sha256": plan_sha,
                                                                        "reason": "kit_setup_evidence_failed"})
                receipt = summarize_batch(directory, plan, plan_sha, name, cpu)
                store.write_json_atomic(output / RECEIPT, receipt)
        return output / RECEIPT


def read_ledger(directory):
    return parse_ledger(store.read_jsonl(directory / store.LEDGER_NAME))


def summarize_batch(directory, plan, plan_sha, name, cpu):
    check_host(cpu, plan)
    manifest = store.read_json(directory / store.MANIFEST_NAME)
    allocation = manifest["allocation"]
    if (manifest["run"]["rated"] or allocation["kind"] == "unmeasured"
            or allocation.get("workers") != WORKERS or allocation.get("per_game_cores") != CORES):
        raise ValueError(f"{name}: expected an unrated, qualified {WORKERS}-worker, {CORES}-core batch")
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
    if (allocation["host"] != cpu["host"] or allocation["cpu_count"] != cpu["usable_cpus"]
            or allocation["games_total"] != scheduled):
        raise ValueError(f"{name}: allocation host, usable CPU count or game count differs from the receipt")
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
    output = receipt_dir(directory.parent.parent, name)
    slots, slots_sha = read_hashed(output / SLOTS_EVIDENCE)
    telemetry = output / KIT_TELEMETRY
    expected_kit = set(spec["bots"]) & set(VERSIONS)
    kit, kit_sha = read_hashed(telemetry) if expected_kit else ({}, None)
    if expected_kit != set(kit):
        raise ValueError(f"{name}: Front telemetry bots differ from the batch")
    if any(type(row["sessions_expected"]) is not int or row["sessions_expected"] != len(rows) for row in kit.values()):
        raise ValueError(f"{name}: Front telemetry expected sessions differ from the recorded games")
    setup_invalid = setup_failed(kit)
    host_conflict = slots_conflicted(slots)
    complete = (len(rows) == scheduled and elapsed is not None and manifest["run"]["status"] == "complete"
                and timing["completed_without_error"] is True and not setup_invalid and not host_conflict)
    receipt = {
        "batch": name, "plan_sha256": plan_sha, "config_sha256": spec["config_sha256"],
        "roster_sha256": plan["roster_sha256"], "deck_pool_sha256": plan["deck_pool_sha256"],
        "manifest_sha256": digest(directory / store.MANIFEST_NAME), "ledger_sha256": entry["sha256"],
        "timing_sha256": timing_sha, "cpu": cpu, "scheduled": scheduled, "recorded": len(rows),
        "host_slots": slots, "host_slots_sha256": slots_sha, "host_conflict": host_conflict,
        "setup_invalid": setup_invalid,
        "complete": complete, "natural": len(rows) - len(failures), "violations": len(violations),
        "outcomes": dict(outcomes),
        "validator_violations": violations, "non_natural_endings": failures,
        "seat_failures": dict(seat_failures), "decisions_per_game": [row.decision_count for row in rows],
        "wall_ms": (elapsed + 999_999) // 1_000_000 if complete else None,
        "busy_ms": sum(times), "game_wall_ms": {
            f"p{p}": times[(len(times) * p + 99) // 100 - 1] for p in (50, 90, 99)
        } | {"max": times[-1]} if times else {},
    }
    if kit_sha is not None:
        receipt.update(kit_front=kit, kit_front_sha256=kit_sha)
    if GNN in spec["bots"]:
        observed, observed_sha = read_hashed(output / GNN_EVIDENCE)
        if observed != plan["gnn_source"]:
            raise ValueError(f"{name}: GNN evidence differs from the frozen plan")
        receipt.update(gnn_identity=observed, gnn_identity_sha256=observed_sha)
    return receipt


def batch_receipt(root, plan, plan_sha, name):
    config = load_batch(root, plan, name)
    directory = Path(config.tournament_dir)
    path = receipt_dir(root, name) / RECEIPT
    if not path.is_file():
        raise ValueError(f"{name}: missing batch receipt")
    receipt = store.read_json(path)
    failures = validate_tournament_dir(directory)
    if failures:
        raise ValueError(f"{name}: tournament validation failed: {'; '.join(failures)}")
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
    check_schedule(plan, 1, schedule, opponent=BASELINE)
    if (root / INVALID_SCREEN).exists():
        raise ValueError("screen setup failed; declare and confirm a fresh screen plan")
    candidates = {name: {"natural": 0, "violations": 0, "wall_ms": 0} for name in VERSIONS}
    receipts = {}
    gnn_wall_ms = None
    for name, first, _ in schedule:
        receipt = receipts[name] = batch_receipt(root, plan, plan_sha, name)
        if not receipt["complete"]:
            raise ValueError(f"{name}: incomplete Stage-1 batch")
        if first == GNN:
            if plan["gate"] == "gnn_relative" and (receipt["natural"] != 16 or receipt["violations"]):
                raise ValueError(f"{name}: the GNN-relative gate requires 16 natural games and no violations")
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
    check_schedule(plan, 2, stage2_batches(plan["finalists"]))
    _, earlier = load_plan(root / PLAN, plan["stage1_plan_sha256"])
    check_schedule(earlier, 1, stage1_batches(earlier["gate"]), opponent=BASELINE)
    if plan["screen_secret_sha256"] != earlier["screen_secret_sha256"] or plan["host"] != earlier["host"]:
        raise ValueError("Stage-2 screen secret or host differs from Stage 1")
    if plan["gnn_source"] != earlier["gnn_source"]:
        raise ValueError("Stage-2 GNN source differs from Stage 1")
    for key in ("roster_sha256", "deck_pool_sha256", "probe_sha256", "query_plan_sha256"):
        if plan[key] != earlier[key]:
            raise ValueError(f"Stage-2 {key} differs from Stage 1")
    receipts = {}
    missing = []
    for name in plan["batches"]:
        load_batch(root, plan, name)
        if (receipt_dir(root, name) / RECEIPT).is_file():
            receipts[name] = batch_receipt(root, plan, plan_sha, name)
        else:
            missing.append(name)
    gnn = batch_receipt(root, earlier, plan["stage1_plan_sha256"], GNN)
    if any(receipt["cpu"] != gnn["cpu"] for receipt in receipts.values()):
        raise ValueError("GNN screen batches were measured on different CPU configurations")
    setup_invalid = (root / INVALID_SCREEN).exists() or any(row["setup_invalid"] for row in receipts.values())
    stage2_faults = [row for row in receipts.values() if not row["setup_invalid"]]
    return {
        "plan_sha256": plan_sha, "stage1_gnn": gnn, "batches": receipts, "missing_batches": missing,
        "hold_launch": setup_invalid or bool(missing) or any(not row["complete"] or row["non_natural_endings"] or row["violations"]
                                           for row in [gnn, *receipts.values()]),
        "setup_invalid": setup_invalid,
        "attribution_pending": any(row["violations"] or any("bot" not in fault for fault in row["non_natural_endings"])
                                   for row in receipts.values()),
        "disqualified_finalists": sorted({bot for row in stage2_faults for bot in row["seat_failures"]
                                          if bot in plan["finalists"]}),
    }


def check_schedule(plan, stage, schedule, *, opponent=None):
    if plan["deck_pool"] != read_hashed(SOURCE_BOARD)[0]["deck_pool"]:
        raise ValueError(f"Stage-{stage} deck_pool differs from fdn-draftzero-v1")
    if plan["stage"] != stage or set(plan["batches"]) != {name for name, _, _ in schedule}:
        raise ValueError(f"expected all frozen Stage-{stage} batches")
    for name, bot, decks in schedule:
        batch = plan["batches"][name]
        if batch["decks"] != list(decks) or batch["bots"] != ([bot, opponent] if stage == 1 else [GNN, bot]):
            raise ValueError(f"{name}: deck or seat assignment differs from the frozen screen rules")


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
    planning.add_argument("--gnn-source", type=Path, required=True, help="pinned GNN checkout's python/tools directory")
    planning.add_argument("--cpu-model", required=True)
    planning.add_argument("--physical-cores", type=int, required=True)
    planning.add_argument("--logical-cpus", type=int, required=True)
    planning.add_argument("--ram-bytes", type=int, required=True, help="OS-reported total physical RAM in bytes")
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
                               args.query_plan_sha256, {key: getattr(args, key) for key in HOST_FIELDS},
                               gnn_source=args.gnn_source)
        else:
            root, plan = load_plan(args.plan, args.plan_sha256)
            if args.command in ("run", "qualify"):
                if plan["stage"] == 1:
                    check_schedule(plan, 1, stage1_batches(plan["gate"]), opponent=BASELINE)
                else:
                    check_schedule(plan, 2, stage2_batches(plan["finalists"]))
                path = guarded_batch(root, plan, args.plan_sha256, args.batch, args.placement,
                                     qualify_only=args.command == "qualify")
                if args.command == "run":
                    receipt = store.read_json(path)
                    stage2_fault = plan["stage"] == 2 and (receipt["non_natural_endings"] or receipt["violations"])
                    if stage2_fault or not receipt["complete"]:
                        if receipt["setup_invalid"]:
                            status = "Screen setup failed. Declare and confirm a fresh screen before resuming"
                        else:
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
            store.StoreError, subprocess.SubprocessError) as error:
        print(f"screen: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
