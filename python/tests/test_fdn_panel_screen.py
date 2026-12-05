"""FDN screen scheduling, guarded fake runs and probe-compatible receipts."""

from pathlib import Path
from dataclasses import replace
import signal
import subprocess
import sys

import pytest

from arena_helpers import (
    FAKE_ENGINE, HOSTILE_ENGINE, builtin, cli_bot, hostile_bot, ledger_rows, roomy_machine, small_allocation,
)
from spellbench.arena import executor, qualification, runner, store
from spellbench.arena.allocation import Allocation, PlayedGame
from spellbench.arena.schedule import schedule
from spellbench.arena.throughput import plan_allocation
from spellbench.arena.validate import validate_tournament_dir

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import fdn_panel_screen as screen
import fdn_combat_probe as probe
from spellbench.wire import canonical_json_line


PINS = ("1" * 64, "2" * 64)
HOST = {"cpu_model": "AMD Ryzen 9 5900XT", "physical_cores": 16, "logical_cpus": 32, "ram_bytes": 32 * 2**30}
CPU = {"host": "computehost", "usable_cpus": 32, **HOST}
SLOTS = {"claims": [], "queue": [], "timed": {"held": False}}
OBSERVED_SLOTS = {"start": SLOTS, "end": SLOTS, "first_conflict": None, "error": None}
PLACEMENT = "main-pc=unavailable: test; computehost=used: test; runpod=not_authorized: test"


@pytest.fixture(autouse=True)
def screen_cpu_capacity(monkeypatch, gnn_checkout):
    # Tests declare the 32-CPU screen host even on CI runners with fewer than 12 CPUs.
    monkeypatch.setattr(runner, "usable_cpus", lambda: CPU["usable_cpus"])
    monkeypatch.setattr(qualification, "usable_cpus", lambda value=None: CPU["usable_cpus"] if value is None else value)
    monkeypatch.setattr(screen, "GNN_SOURCE_REVISION", gnn_checkout[1])


@pytest.fixture(scope="module")
def gnn_checkout(tmp_path_factory):
    root = tmp_path_factory.mktemp("external-gnn")
    source = root / "python" / "tools"
    source.mkdir(parents=True)
    (root / ".gitignore").write_text("__pycache__/\n*.py[cod]\n", encoding="utf-8")
    (source / "xmage_verified_entry.py").write_text("# Tracked dependency outside the identity source list.\n",
                                                  encoding="utf-8")
    manifest = root / "engines" / "xmage" / "releases.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_bytes((screen.ROOT / "engines" / "xmage" / "releases.json").read_bytes())
    (source / screen.GNN_RUNTIME).write_text(
        f"""import hashlib
import os
from pathlib import Path

def identity(*, simulations, build_sha256, image, manifest_bytes):
    assert simulations == 100 and build_sha256 == {screen.OVERLAY_MANIFEST!r} and image == {screen.GNN_IMAGE!r}
    checksum = hashlib.sha256(manifest_bytes).hexdigest()
    assert checksum == {screen.GNN_RELEASE_SHA256!r}
    name = {screen.GNN!r}
    version = {screen.GNN_VERSION!r}
    if os.environ.get("FDN_TEST_GNN_WRONG_IDENTITY"):
        version = "wrong-identity"
    source_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    if os.environ.get("FDN_TEST_GNN_WRONG_SOURCE_HASH"):
        source_hash = "0" * 64
    return {{"name": name, "version": version, "identity": {{
        "source_sha256": {{Path(__file__).name: source_hash}},
        "model_build_sha256": build_sha256, "image": image, "manifest_sha256": checksum,
    }}}}

if __name__ == "__main__":
    from spellbench.bot import serve
    raise SystemExit(serve(choose=lambda _: 999 if os.environ.get("FDN_TEST_GNN_FORFEIT") else 0,
                           name={screen.GNN!r}, version={screen.GNN_VERSION!r}))
""", encoding="utf-8",
    )
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Screen Test", "-c", "user.email=screen@test.invalid",
                    "-c", "commit.gpgsign=false", "commit", "-qm", "Fixture GNN source"], check=True)
    revision = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    return source, revision


def make_plan(tmp_path, gnn_checkout, gate="host_hour", entries=None):
    roster = tmp_path / "roster.json"
    store.write_json_atomic(roster, {"bots": entries or [
        {"name": name, "version": version, "type": "subprocess", "owner": "spellbench",
         "command": (["${PYTHON}", "${XMAGE_GNN_RUNTIME}",
                      *(arg for pair in screen.GNN_PINS.items() for arg in pair)]
                     if name == screen.GNN else ["${PYTHON}", "${RUN_HOST_BOT}"])}
        for name, version in {**screen.VERSIONS, screen.GNN: screen.GNN_VERSION}.items()
    ]})
    path = screen.plan_stage1(tmp_path / "screen", roster, screen.SOURCE_BOARD, gate, *PINS, HOST,
                              gnn_source=gnn_checkout[0])
    plan_sha = screen.digest(path)
    root, plan = screen.load_plan(path, plan_sha)
    return root, plan, plan_sha


def test_stage1_batch_order_and_seat_order(tmp_path, gnn_checkout):
    root, plan, _ = make_plan(tmp_path, gnn_checkout)
    assert plan["gnn_source"]["directory"] == str(gnn_checkout[0])
    assert plan["gnn_source"]["git_head"] == gnn_checkout[1]
    assert plan["gnn_source"]["identity"]["version"] == screen.GNN_VERSION
    dependency = gnn_checkout[0] / "xmage_verified_entry.py"
    assert plan["gnn_source"]["tracked_python_sha256"][dependency.name] == screen.digest(dependency)
    assert len(plan["batches"]) == 10
    for name, spec in plan["batches"].items():
        indices = screen.EVEN if name == screen.GNN else range(16)
        assert spec["decks"] == list(indices)
        config = screen.load_batch(root, plan, name)
        games = schedule(config, screen.batch_secret(root, plan, name))
        assert config.per_game_cores() == 3 and config.workers == 4 and config.resources.memory_mb == 4096
        assert len(games) == 2 * len(indices)
        for game in games:
            pair, slot = divmod(game.game_index, 2)
            assert game.pair_slot == slot
            assert [bot.name for _, bot in game.seat_specs] == (
                [name, screen.BASELINE] if slot == 0 else [screen.BASELINE, name])
            assert [deck.catalog_id for deck in game.decks] == [plan["deck_pool"][indices[pair]]] * 2
    secrets = {screen.batch_secret(root, plan, name).game_id(0) for name in plan["batches"]}
    assert len(secrets) == 10


def test_plan_and_config_hash_mismatch_are_refused(tmp_path, gnn_checkout):
    root, plan, plan_sha = make_plan(tmp_path, gnn_checkout)
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        screen.load_plan(root / screen.PLAN, "0" * 64)
    with pytest.raises(ValueError, match="missing batch receipt"):
        screen.assemble_stage1(root, plan, plan_sha)
    name = next(iter(screen.VERSIONS))
    path = root / f"{name}.json"
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        screen.load_batch(root, plan, name)
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        screen.assemble_stage1(root, plan, plan_sha)


@pytest.mark.parametrize(("finalists", "assignments"), [
    ([], [(screen.BASELINE, list(screen.ODD))]),
    (["kit-mcts"], [("kit-mcts", list(screen.ODD))]),
    (["kit-mad-k", "kit-mcts"], [("kit-mcts", [1, 5, 9, 13]), ("kit-mad-k", [3, 7, 11, 15])]),
    (["xmage-mad7-fair-s8", "kit-mad-k"],
     [("xmage-mad7-fair-s8", [1, 5, 9, 13]), ("kit-mad-k", [3, 7, 11, 15])]),
])
def test_stage2_deck_assignment(tmp_path, gnn_checkout, finalists, assignments):
    root, plan, plan_sha = make_plan(tmp_path, gnn_checkout)
    stage2 = screen.plan_stage2(root, plan, plan_sha, finalists)
    _, second = screen.load_plan(stage2, screen.digest(stage2))
    assert second["gnn_source"] == plan["gnn_source"]
    assert [(batch["bots"][1], batch["decks"]) for batch in second["batches"].values()] == assignments
    for name, batch in second["batches"].items():
        config = screen.load_batch(root, second, name)
        games = schedule(config, screen.batch_secret(root, second, name))
        assert games[0].game_id != screen.batch_secret(root, plan, screen.GNN).game_id(0)
        assert len(games) == 2 * len(batch["decks"])
        assert all(game.seat_specs[0][1].name == (screen.GNN if game.pair_slot == 0 else batch["bots"][1])
                   for game in games)


def fake_plan(root, bot, engine=FAKE_ENGINE, args=(), decks=("Burn", "P0Wins")):
    board = {"format": "pauper-bo1", "deck_pool": list(decks),
             "engine": {"command": [sys.executable, str(engine), *args]},
             "stats_seed": 0, "time_control": {
                 "startup_ms": 30000, "game_start_ms": 30000, "bank_ms": 60000, "increment_ms": 0,
                 "max_decision_ms": 30000, "engine_step_ms": 30000,
             }}
    bots = {bot["name"]: bot, screen.BASELINE: builtin(screen.BASELINE)}
    secret = screen.RunSecret.generate()
    store.write_json_atomic(root / screen.SECRET, {"screen_secret": secret.hex()})
    name = "fake"
    batch = screen.write_batch(root, name, board, bots, bot["name"], screen.BASELINE, range(2))
    return {"stage": 1, "batches": {name: batch}, "deck_pool": board["deck_pool"],
            "screen_secret_sha256": secret.commitment(), "roster_sha256": PINS[0], "deck_pool_sha256": PINS[1],
            "host": HOST}


@pytest.fixture
def fake_runtime(tmp_path, monkeypatch):
    roomy_machine(monkeypatch)
    monkeypatch.setattr(screen, "cpu_facts", lambda: CPU)
    monkeypatch.setattr(screen, "host_slots_status", lambda: SLOTS)
    monkeypatch.setattr(screen, "memory_bytes", lambda: (HOST["ram_bytes"], 24 * 2**30))
    monkeypatch.setenv("SPELLBENCH_HOST_ALIAS", "computehost")
    monkeypatch.setattr(screen, "ROOT", tmp_path)
    tools = tmp_path / "python" / "tools"
    tools.mkdir(parents=True)
    java = tmp_path / "java"
    java.write_bytes(b"fake java pin")
    monkeypatch.setattr(screen, "JAVA_SHA256", screen.digest(java))
    decks = screen.read_hashed(screen.SOURCE_BOARD)[0]["deck_pool"]
    engine = tools / "xmage_verified_entry.py"
    engine.write_text(
        f"import sys\nsys.path.insert(0, {str(FAKE_ENGINE.parent)!r})\nimport fake_v2_engine as fake\n"
        f"fake.SCORING_DECKS += {tuple(decks)!r}\nfake.FORMATS += ('fdn-limited-bo1',)\n"
        "import os\nfrom hostile_v2_engine import MUTATIONS\n"
        "def mutate(step, message):\n"
        "    target = os.environ.get('SCREEN_FAKE_VIOLATION_ID')\n"
        "    if target and message.get('game_id') == target:\n"
        "        return MUTATIONS['stale-reference'](step, message)\n"
        "    return message\nraise SystemExit(fake.serve([], mutate=mutate))\n", encoding="utf-8",
    )
    paths = tmp_path / "runtime"
    paths.mkdir()
    for key, value in {
        "PYTHON": sys.executable, "XMAGE_VERIFIED_ENTRY": engine, "JAVA": java, "XMAGE_BUILD": paths,
        "XMAGE_DB": paths, "XMAGE_ENGINE_WORK": paths, "XMAGE_BUILD_MANIFEST": paths / "MANIFEST.json",
        "XMAGE_MODEL_BUILD": paths,
    }.items():
        monkeypatch.setenv(key, str(value))
    common = ["--java", str(java), "--java-sha256", screen.JAVA_SHA256, "--work", str(paths)]
    db = ["--db-file", str(paths / "cards.h2.mv.db")]
    entries = []
    for name, version in {**screen.VERSIONS, screen.GNN: screen.GNN_VERSION}.items():
        gnn = name == screen.GNN
        launcher = "${XMAGE_GNN_RUNTIME}" if gnn else str(tools / "xmage_kit_entry.py")
        if not gnn and not Path(launcher).exists():
            script = """import json, os, sys, tempfile
from pathlib import Path
from spellbench.bot import serve
"""
            script += f"""versions = {screen.VERSIONS!r}
name = sys.argv[sys.argv.index('--entry') + 1]
logs = Path(sys.argv[sys.argv.index('--runner-evidence-dir') + 1])
def start(game):
    mode = os.environ.get('SCREEN_FAKE_KIT_SETUP')
    if mode == 'missing':
        return
    logs.mkdir(parents=True, exist_ok=True)
    session = Path(tempfile.mkdtemp(dir=logs))
    (session / 'front.jsonl').write_text(json.dumps({{'event': 'game_start', 'game_id': game.game_id, 'seat': game.seat}}) + '\\n')
    if mode != 'missing-stderr':
        (session / 'runner-stderr.log').write_bytes(b'')
    if mode == 'refused':
        (session / 'runner-refusal-fake.json').write_bytes(b'bad json')
def choose(_):
    return 999 if os.environ.get('SCREEN_FAKE_KIT_FORFEIT') == name else 0
raise SystemExit(serve(choose=choose, on_game_start=start, name=name, version=versions[name]))
"""
            Path(launcher).write_text(script, encoding="utf-8")
        if gnn:
            args = [*db, "--db-sha256", screen.CARD_DATABASE, "--model-build", str(paths),
                    "--model-build-sha256", screen.OVERLAY_MANIFEST, "--simulations", "100",
                    "--engine", str(paths), "--root", str(paths), "--image", screen.GNN_IMAGE]
        else:
            args = ["--db", str(paths), *db, screen.CARD_DATABASE, "--entry", name,
                    "--build-manifest", str(paths / "BUILD.json"), "--build-sha256", screen.OVERLAY_MANIFEST,
                    "--engine-build", str(paths), "--engine-sha256", screen.ENGINE_MANIFEST,
                    "--runner-evidence-dir", str(paths / "logs")]
        entries.append({"name": name, "type": "subprocess", "version": version, "owner": "spellbench",
                        "command": [sys.executable, launcher, *common, *args]})
    return entries


def test_guarded_fake_run_times_dispatch_to_final_fsync(tmp_path, monkeypatch, fake_runtime, gnn_checkout):
    root, plan, plan_sha = make_plan(tmp_path, gnn_checkout, entries=fake_runtime)
    monkeypatch.setenv("XMAGE_GNN_SOURCE", str(tmp_path / "wrong"))
    monkeypatch.setenv("XMAGE_GNN_RUNTIME", str(tmp_path / "wrong.py"))
    name = screen.GNN
    evidence = screen.guarded_batch(root, plan, plan_sha, name, PLACEMENT, qualify_only=True)
    assert evidence.is_file()
    wave = store.read_json(evidence)
    assert wave["accepted"] and wave["natural"] == 4 and wave["workers"] == 4 and wave["peak_memory_bytes"] == 8 * 2**30
    assert wave["gnn_identity"] == plan["gnn_source"]
    assert not (root / "runs").exists()
    with monkeypatch.context() as patch:
        def no_guard(*args, **kwargs):
            pytest.fail("invalid qualification reached the launch guard")
        patch.setattr(screen, "plan_for", no_guard)
        for field, value in (("accepted", False), ("cpu", {}), ("host_slots", {}),
                             ("plan_sha256", "0" * 64), ("config_sha256", "0" * 64), ("gnn_identity", {})):
            store.write_json_atomic(evidence, {**wave, field: value})
            with pytest.raises(ValueError, match="qualification differs from the batch or host"):
                screen.guarded_batch(root, plan, plan_sha, name, PLACEMENT, qualify_only=False)
    store.write_json_atomic(evidence, {**wave, "workload": "sha256:" + "0" * 64})
    with pytest.raises(ValueError, match="qualification differs from the current workload"):
        screen.guarded_batch(root, plan, plan_sha, name, PLACEMENT, qualify_only=False)
    store.write_json_atomic(evidence, wave)

    events = []
    preflight = runner.preflight
    pool_class = executor.ProcessPoolExecutor
    append = store.append_ledger_row
    fsync = store.os.fsync

    def preflight_then_mark(*args, **kwargs):
        result = preflight(*args, **kwargs)
        events.append("preflight")
        return result

    class Pool(pool_class):
        def submit(self, *args, **kwargs):
            events.append("submit")
            return super().submit(*args, **kwargs)

    def write_row(path, row):
        start = len(events)
        timestamp = append(path, row)
        assert events[start:] == ["fsync", "flush timestamp"]
        events.append(("recorded", timestamp))
        return timestamp

    def sync_then_mark(fd):
        fsync(fd)
        events.append("fsync")

    def flush_timestamp():
        events.append("flush timestamp")
        return 100_000_000_000 + len(events) * 1_000_000

    def dispatch_timestamp():
        events.append("dispatch timestamp")
        return 100_000_000_000

    monkeypatch.setattr(runner, "preflight", preflight_then_mark)
    monkeypatch.setattr(executor, "ProcessPoolExecutor", Pool)
    monkeypatch.setattr(store, "append_ledger_row", write_row)
    monkeypatch.setattr(store.os, "fsync", sync_then_mark)
    monkeypatch.setattr(store, "monotonic_ns", flush_timestamp)
    monkeypatch.setattr(runner.time, "monotonic_ns", dispatch_timestamp)
    path = screen.guarded_batch(root, plan, plan_sha, name, PLACEMENT, qualify_only=False)
    receipt = screen.batch_receipt(root, plan, plan_sha, name)
    assert receipt == store.read_json(path)
    assert receipt["gnn_identity"] == plan["gnn_source"]
    dispatch = events.index("dispatch timestamp")
    assert events.index("preflight") < dispatch < events.index("submit")
    assert events.count("dispatch timestamp") == 1
    final = [event[1] for event in events if isinstance(event, tuple)][-1]
    assert receipt["wall_ms"] == (final - 100_000_000_000) // 1_000_000
    assert receipt["complete"] and receipt["natural"] == 16 and receipt["violations"] == 0
    assert receipt["seat_failures"] == {} and len(receipt["decisions_per_game"]) == 16
    directory = root / "runs" / name
    manifest_path = directory / store.MANIFEST_NAME
    manifest = store.read_json(manifest_path)
    assert manifest["allocation"]["reused"]
    assert set(wave["game_ids"]).isdisjoint({row.game_id for row in screen.read_ledger(directory)})
    assert not validate_tournament_dir(directory)
    for field, value in (("host", "main-pc"), ("cpu_count", 16), ("games_total", 32)):
        store.write_json_atomic(manifest_path, {**manifest, "allocation": {**manifest["allocation"], field: value}})
        with pytest.raises(ValueError, match="allocation host, usable CPU count or game count"):
            screen.summarize_batch(directory, plan, plan_sha, name, CPU)
    store.write_json_atomic(manifest_path, manifest)

    rows = screen.read_ledger(directory)
    game_id = rows[0].game_id
    log = tmp_path / "evidence" / "kit-agent-fake" / "front.jsonl"
    log.parent.mkdir(parents=True)
    log.write_bytes(
        store.canonical_bytes({"event": "game_start", "game_id": game_id, "seat": "p0"}) + b"\n"
        + store.canonical_bytes({"event": "decision", "game_id": game_id, "tag": "cap",
                                 "cap": "deadline_interrupt"}) + b"\n"
        + b'{"event":"decision","game_id":"unmatched","tag":"wrapper","diagnostic":1.5}\n'
    )
    (log.parent / "runner-refusal-fake.json").write_bytes(b"unreadable JSON")
    (log.parent / "runner-stderr.log").write_text(screen.REFUSAL, encoding="utf-8")
    telemetry = screen.kit_telemetry(rows, {name: log.parent.parent})[name]
    assert telemetry == {"sessions_expected": 16, "sessions_found": 1, "duplicate_sessions": 0,
                         "logged_decisions": 1, "wire_tags": {"cap": 1},
                         "runner_refusal_sessions": 1, "runner_refusal_markers": 1, "runner_refusal_stderr_lines": 1,
                         "incomplete_runner_stderr": 0,
                         "front_cap_reasons": {"deadline_interrupt": 1}}
    store.write_json_atomic(path, {**receipt, "config_sha256": "0" * 64})
    with pytest.raises(ValueError, match="receipt differs"):
        screen.batch_receipt(root, plan, plan_sha, name)


def fake_allocation(games, workers=4):
    hashed = "sha256:" + "0" * 64
    return plan_allocation(games_total=games, cap=workers, per_game_cores=3, placement=PLACEMENT,
                           play=lambda _w, indices: (0.1, tuple(PlayedGame(i, 0.1, hashed, 100) for i in indices)),
                           host="computehost", cpu_count=32, machine=small_allocation(4).machine)


@pytest.mark.parametrize("mode", ["forfeit", "Halt", "Truncate", "violation", "mid-interrupt", "final-interrupt"])
def test_failure_counts_and_completion(tmp_path, mode):
    bot = builtin("first", type="subprocess", command=cli_bot("first"), owner="spellbench")
    decks = ("Burn", mode) if mode in ("Halt", "Truncate") else ("Burn", "P0Wins")
    engine = FAKE_ENGINE
    if mode == "forfeit":
        bot = hostile_bot("out-of-range")
    elif mode == "violation":
        engine = tmp_path / "violate_last.py"
        engine.touch()
    plan = fake_plan(tmp_path, bot, engine, decks=decks)
    config = screen.load_batch(tmp_path, plan, "fake")
    secret = screen.batch_secret(tmp_path, plan, "fake")
    if mode == "violation":
        engine.write_text(
            f"import sys\nsys.path.insert(0, {str(HOSTILE_ENGINE.parent)!r})\n"
            "import fake_v2_engine as fake\nfrom hostile_v2_engine import MUTATIONS\n"
            "def mutate(step, message):\n"
            f"    if message.get('game_id') == {secret.game_id(3)!r}:\n"
            "        return MUTATIONS['stale-reference'](step, message)\n"
            "    return message\nraise SystemExit(fake.serve([], mutate=mutate))\n", encoding="utf-8",
        )

    def interrupt(row):
        if row.game_index == (1 if mode == "mid-interrupt" else 3):
            signal.raise_signal(signal.SIGINT)

    def run():
        runner.run_tournament(config, run_secret=secret, allocation=fake_allocation(4),
                              record_timing=True, required_workers=4,
                              on_game=interrupt if mode.endswith("-interrupt") else None)

    if mode.endswith("-interrupt"):
        with pytest.raises(KeyboardInterrupt):
            run()
    else:
        run()
    directory = Path(config.tournament_dir)
    store.write_json_atomic(screen.receipt_dir(tmp_path, "fake") / screen.SLOTS_EVIDENCE, OBSERVED_SLOTS)
    batch = screen.summarize_batch(directory, plan, PINS[0], "fake", CPU)
    assert not validate_tournament_dir(directory)
    assert batch["violations"] == int(mode in ("violation", "Truncate"))
    complete = mode in ("forfeit", "Halt")
    assert batch["complete"] is complete
    assert (batch["wall_ms"] is not None) is complete
    timing = store.read_json(directory / runner.TIMING_NAME)
    assert (timing["final_ledger_flush_ns"] is not None) is complete
    count = {"mid-interrupt": 2, "Truncate": 3}.get(mode, 4)
    assert batch["recorded"] == len(ledger_rows(directory)) == count
    assert batch["seat_failures"] == ({"hostile": 4} if mode == "forfeit" else {})
    if mode in ("Halt", "Truncate"):
        assert batch["natural"] == 2 and len(batch["non_natural_endings"]) == count - 2


def test_guard_refusals(tmp_path, monkeypatch, fake_runtime, gnn_checkout):
    root, plan, plan_sha = make_plan(tmp_path, gnn_checkout, "gnn_relative", fake_runtime)

    def attempt(name=screen.GNN, qualify_only=False):
        return screen.guarded_batch(root, plan, plan_sha, name, PLACEMENT, qualify_only=qualify_only)

    with monkeypatch.context() as patch:
        patch.setattr(screen, "cpu_facts", lambda: {**CPU, "host": "main-pc"})
        with pytest.raises(ValueError, match="requires SPELLBENCH_HOST_ALIAS"):
            attempt()
        patch.setattr(screen, "cpu_facts", lambda: {**CPU, "logical_cpus": 16})
        with pytest.raises(ValueError, match="facts differ"):
            attempt()
    (root / ".active").mkdir()
    with pytest.raises(FileExistsError):
        attempt()
    (root / ".active").rmdir()
    with pytest.raises(ValueError, match="missing batch receipt"):
        attempt("kit-mcts-odd")
    with monkeypatch.context() as patch:
        patch.setattr(screen, "host_slots_status", lambda: {**SLOTS, "queue": ["other"]})
        with pytest.raises(ValueError, match="other claims"):
            attempt(qualify_only=True)
    monkeypatch.setattr(screen, "plan_for", lambda *args, **kwargs: fake_allocation(16, workers=3))
    with pytest.raises(ValueError, match="guard selected 3 workers"):
        attempt(qualify_only=True)
    (root / "runs" / screen.GNN).mkdir(parents=True)
    with pytest.raises(ValueError, match="already started"):
        attempt()


def test_slots_refuse_preflight_conflicts_and_keep_later_evidence(monkeypatch):
    busy = {**SLOTS, "claims": ["other"]}
    statuses = iter([SLOTS, busy])
    monkeypatch.setattr(screen, "host_slots_status", lambda: next(statuses))
    slots = screen.SlotObservation()
    with pytest.raises(ValueError, match="during preflight"):
        slots.guard()

    statuses = iter([SLOTS, SLOTS, busy, SLOTS])
    slots = screen.SlotObservation()
    slots.guard()
    slots.next_check = 0
    slots.guard()
    assert slots.finish() == {**OBSERVED_SLOTS, "first_conflict": busy}


def test_slots_require_valid_snapshots_and_nonempty_own_claim(monkeypatch):
    monkeypatch.setattr(screen.host_slots_v1, "status", lambda: None)
    with pytest.raises(ValueError, match="incomplete status"):
        screen.SlotObservation()
    monkeypatch.delenv(screen.host_slots_v1.CLAIM_ENV, raising=False)
    monkeypatch.setattr(screen.host_slots_v1, "status", lambda: {**SLOTS, "claims": [{"id": None}]})
    with pytest.raises(ValueError, match="other claims"):
        screen.SlotObservation()
    statuses = iter([SLOTS, SLOTS, {"claims": [], "queue": []}])
    monkeypatch.setattr(screen.host_slots_v1, "status", lambda: next(statuses))
    slots = screen.SlotObservation()
    slots.guard()
    observed = slots.finish()
    assert observed["end"] is None and "incomplete status" in observed["error"]
    assert screen.slots_conflicted(observed)
    assert screen.slots_conflicted({**OBSERVED_SLOTS, "start": None})


def test_host_declaration_rechecked_at_launch():
    for host in ({**HOST, "cpu_model": False}, {**HOST, "physical_cores": 33}, {**HOST, "ram_bytes": 0}):
        with pytest.raises(ValueError, match="declare the computehost"):
            screen.check_host({**CPU, **host}, {"host": host})
    with pytest.raises(ValueError, match="12 to 32 usable CPUs"):
        screen.check_host({**CPU, "usable_cpus": 33}, {"host": HOST})
    with pytest.raises(ValueError, match="physical and logical CPU counts"):
        screen.check_host({**CPU, "physical_cores": True}, {"host": {**HOST, "physical_cores": 1}})


def test_stage2_planning_refuses_invalidated_screen(tmp_path, gnn_checkout):
    root, plan, plan_sha = make_plan(tmp_path, gnn_checkout)
    store.write_json_atomic(root / screen.INVALID_SCREEN, {"reason": "invalid kit setup"})
    with pytest.raises(ValueError, match="declare and confirm a fresh screen plan"):
        screen.plan_stage2(root, plan, plan_sha, [])
    assert not (root / screen.STAGE2_PLAN).exists()


def test_qualification_wave_rejects_memory_over_ceiling(tmp_path, monkeypatch, fake_runtime, gnn_checkout):
    root, plan, plan_sha = make_plan(tmp_path, gnn_checkout, entries=fake_runtime)
    monkeypatch.setattr(screen, "memory_bytes", lambda: (HOST["ram_bytes"], 4 * 2**30))
    monkeypatch.setattr(screen, "plan_for", lambda config, **_: fake_allocation(2 * config.pairs_per_matchup))
    statuses = []
    clock = iter(range(0, 1000, 6))

    def slots():
        statuses.append(SLOTS)
        return SLOTS

    monkeypatch.setattr(screen, "monotonic", lambda: next(clock))
    monkeypatch.setattr(screen, "host_slots_status", slots)
    with pytest.raises(ValueError, match="four-worker qualification failed"):
        screen.guarded_batch(root, plan, plan_sha, screen.MCTS, PLACEMENT, qualify_only=True)
    receipt = store.read_json(screen.receipt_dir(root, screen.MCTS) / screen.WAVE_EVIDENCE)
    assert not receipt["accepted"] and receipt["natural"] == 4 and receipt["peak_memory_bytes"] == 28 * 2**30
    assert len(statuses) > 4  # admission, wave start, dispatch and end alone would make four observations
    assert not (root / "runs").exists()


@pytest.mark.parametrize("mode", ["refused", "missing", "missing-stderr"])
def test_kit_setup_evidence_invalidates_screen(tmp_path, monkeypatch, fake_runtime, gnn_checkout, mode):
    planned, plan, _ = make_plan(tmp_path, gnn_checkout, entries=fake_runtime)
    source = screen.load_batch(planned, plan, "kit-mad-k")
    values = screen.definition.placeholder_values(screen._placeholders(source), {}, screen.os.environ)
    command = runner.executed_config(source, lambda x: screen.definition.substitute(x, values)).engine_command
    mini = tmp_path / "mini"
    plan = fake_plan(mini, source.bots[0].to_json(), command[1], command[2:])
    monkeypatch.setenv("SCREEN_FAKE_KIT_SETUP", mode)
    monkeypatch.setattr(screen, "plan_for", lambda *args, **kwargs: fake_allocation(4))
    config = screen.load_batch(mini, plan, "fake")
    path = screen.guarded_batch(mini, plan, PINS[0], "fake", PLACEMENT, qualify_only=False)
    receipt = store.read_json(path)
    assert receipt["natural"] == 4 and receipt["violations"] == 0 and receipt["seat_failures"] == {}
    assert receipt["setup_invalid"] and receipt["wall_ms"] is None and not receipt["complete"]
    assert (mini / screen.INVALID_SCREEN).is_file()
    telemetry = receipt["kit_front"][config.bots[0].name]
    assert telemetry["runner_refusal_sessions"] == (4 if mode == "refused" else 0)
    assert telemetry["incomplete_runner_stderr"] == (4 if mode == "missing-stderr" else 0)


def test_real_launcher_shapes_and_bypass_refusals(tmp_path, fake_runtime, gnn_checkout):
    root, plan, plan_sha = make_plan(tmp_path, gnn_checkout, entries=fake_runtime)
    stage2 = screen.plan_stage2(root, plan, plan_sha, [screen.MCTS])
    _, second = screen.load_plan(stage2, screen.digest(stage2))
    config = screen.load_batch(root, second, "stage2-slot1")
    source = gnn_checkout[0]
    config = runner.executed_config(config, screen.placeholder_resolver(
        screen._placeholders(config), screen.gnn_placeholders(source)))
    screen.validate_launch(config, source)

    def no_option(command, flag, count=1):
        index = command.index(flag)
        return command[:index] + command[index + count + 1:]

    for command in (
        (*config.engine_command, "--work=benchmarks/x"), (*config.engine_command, "--sta"),
        (*config.engine_command, "--"), no_option(config.engine_command, "--stack-text", 0),
        no_option(config.engine_command, "--work"),
    ):
        with pytest.raises(ValueError):
            screen.validate_launch(replace(config, engine_command=command), source)
    gnn, kit = config.bots
    bad_gnn = no_option(gnn.command, "--db-sha256")
    index = bad_gnn.index("--db-file")
    bad_gnn = bad_gnn[:index + 2] + (screen.CARD_DATABASE,) + bad_gnn[index + 2:]
    for bot, command in ((gnn, bad_gnn), (gnn, no_option(gnn.command, "--work")),
                         (kit, (*kit.command[:2], "runner", *kit.command[2:])),
                         (kit, no_option(kit.command, "--work"))):
        with pytest.raises(ValueError):
            screen.validate_launch(replace(config, bots=(replace(bot, command=command),)), source)
    outside = (gnn.command[0], str(tmp_path / screen.GNN_RUNTIME), *gnn.command[2:])
    with pytest.raises(ValueError, match="inside its declared GNN source"):
        screen.validate_launch(replace(config, bots=(replace(gnn, command=outside), kit)), source)
    with pytest.raises(ValueError, match="no declared GNN source"):
        screen.validate_launch(config)
    java = Path(config.engine_command[config.engine_command.index("--java") + 1])
    java.write_bytes(b"wrong Java")
    with pytest.raises(ValueError, match="frozen Java"):
        screen.validate_launch(config, source)


def test_round_trip_through_probe_score_and_stage2_report(tmp_path, monkeypatch, fake_runtime, gnn_checkout):
    root, plan, plan_sha = make_plan(tmp_path, gnn_checkout, gate="gnn_relative", entries=fake_runtime)
    # Test the full screen with fake peers; the separate GNN test exercises plan_for with real guard evidence.
    monkeypatch.setattr(screen, "plan_for", lambda config, **_: fake_allocation(2 * config.pairs_per_matchup))
    # Patch measured boundaries so the relative threshold is stable across CI hosts.
    monkeypatch.setattr(runner.time, "monotonic_ns", lambda: 10_000_000_000)
    monkeypatch.setattr(store, "monotonic_ns", lambda: 10_000_000_000 + wall_ns)
    for name, first, _ in screen.stage1_batches(plan["gate"]):
        wall_ns = 4_000_000_000 if first == screen.GNN else 2_000_000_000
        if first in (screen.GNN, screen.MCTS):
            screen.guarded_batch(root, plan, plan_sha, name, PLACEMENT, qualify_only=True)
        screen.guarded_batch(root, plan, plan_sha, name, PLACEMENT, qualify_only=False)

    assert screen.main(["stage1", "--plan", str(root / screen.PLAN), "--plan-sha256", plan_sha]) == 0
    receipt = root / "stage1-receipt.json"
    doc = store.read_json(receipt)
    assert (doc["probe_sha256"], doc["query_plan_sha256"]) == PINS
    assert doc["gnn_wall_ms_16"] == 4000
    assert all(row["natural"] == 32 and row["wall_ms"] == 4000 and row["wall_ms_16"] == 2000
               for row in doc["candidates"].values())

    pins = {"probe_sha256": PINS[0], "query_plan_sha256": PINS[1]}
    groups = [{"deck_index": deck, "kind": kind}
              for deck in range(16) for kind in probe.KINDS for _ in range(8)]
    answers = tmp_path / "answers"
    answers.mkdir()
    mad = "kit-mad-k"
    for bot in probe.ROSTER:
        path = answers / f"{bot}.jsonl"
        rows = [{**pins, "bot": bot, "group_index": i, "status": "ok",
                 "pairs": [["a", "b"]] if (bot == screen.MCTS and i < 39 or bot == mad and 39 <= i < 78) else [],
                 "wire_tags": {}, "watchdog": {}}
                for i in range(len(groups))]
        path.write_bytes(b"".join(canonical_json_line(row) for row in rows))
        store.write_json_atomic(path.with_suffix(".json"), {**pins, "bot": bot, "sha256": screen.digest(path)})
    finalists = probe.score({"groups": groups}, tmp_path, pins=pins, stage1=doc,
                            stage1_sha256=screen.digest(receipt), gate="gnn_relative")
    assert finalists == [screen.MCTS, mad]

    stage2 = screen.plan_stage2(root, plan, plan_sha, finalists)
    stage2_sha = screen.digest(stage2)
    _, second = screen.load_plan(stage2, stage2_sha)
    name = "stage2-slot1"
    with monkeypatch.context() as patch:
        def no_guard(*args, **kwargs):
            pytest.fail("unqualified Stage-2 batch reached the launch guard")
        patch.setattr(screen, "plan_for", no_guard)
        with pytest.raises(ValueError, match="run qualify"):
            screen.guarded_batch(root, second, stage2_sha, name, PLACEMENT, qualify_only=False)
    screen.guarded_batch(root, second, stage2_sha, name, PLACEMENT, qualify_only=True)
    target = screen.batch_secret(root, second, name).game_id(7)
    monkeypatch.setenv("SCREEN_FAKE_VIOLATION_ID", target)
    screen.guarded_batch(root, second, stage2_sha, name, PLACEMENT, qualify_only=False)
    report = screen.stage2_report(root, second, stage2_sha)
    assert report["hold_launch"] and report["attribution_pending"]
    assert report["batches"][name]["gnn_identity"] == plan["gnn_source"]
    assert report["missing_batches"] == ["stage2-slot2"] and report["disqualified_finalists"] == []

    name = "stage2-slot2"
    screen.guarded_batch(root, second, stage2_sha, name, PLACEMENT, qualify_only=True)
    monkeypatch.setenv("SCREEN_FAKE_KIT_FORFEIT", mad)
    screen.guarded_batch(root, second, stage2_sha, name, PLACEMENT, qualify_only=False)
    report = screen.stage2_report(root, second, stage2_sha)
    assert report["hold_launch"] and report["disqualified_finalists"] == [mad]
    assert report["missing_batches"] == []
    evidence = screen.receipt_dir(root, name)
    kit = store.read_json(evidence / screen.KIT_TELEMETRY)
    kit[mad]["sessions_expected"] -= 1
    store.write_json_atomic(evidence / screen.KIT_TELEMETRY, kit)
    with pytest.raises(ValueError, match="expected sessions differ from the recorded games"):
        screen.summarize_batch(root / "runs" / name, second, stage2_sha, name, CPU)
    kit[mad]["sessions_expected"] += 1
    kit[mad]["incomplete_runner_stderr"] = 1
    store.write_json_atomic(evidence / screen.KIT_TELEMETRY, kit)
    invalid = screen.summarize_batch(root / "runs" / name, second, stage2_sha, name, CPU)
    assert invalid["setup_invalid"] and invalid["seat_failures"][mad] > 0
    store.write_json_atomic(evidence / screen.RECEIPT, invalid)
    report = screen.stage2_report(root, second, stage2_sha)
    assert report["hold_launch"] and report["setup_invalid"] and report["disqualified_finalists"] == []
    for key in ("roster_sha256", "deck_pool_sha256", "probe_sha256", "query_plan_sha256"):
        with pytest.raises(ValueError, match=key):
            screen.stage2_report(root, {**second, key: "f" * 64}, stage2_sha)

    # Exercise the relative gate against a real fake-engine ledger with GNN forfeits.
    (root / "runs" / screen.GNN).rename(tmp_path / "original-gnn-run")
    monkeypatch.setenv("FDN_TEST_GNN_FORFEIT", "1")
    screen.guarded_batch(root, plan, plan_sha, screen.GNN, PLACEMENT, qualify_only=False)
    gnn = screen.batch_receipt(root, plan, plan_sha, screen.GNN)
    assert gnn["complete"] and gnn["natural"] < 16
    with pytest.raises(ValueError, match="GNN-relative gate requires 16 natural games"):
        screen.assemble_stage1(root, plan, plan_sha)

    candidate_batch = f"{screen.MCTS}-even"
    current = root / "runs" / candidate_batch
    evidence = screen.receipt_dir(root, candidate_batch)
    receipt = evidence / screen.RECEIPT
    secret_path = root / screen.SECRET
    secret = secret_path.read_bytes()
    store.write_json_atomic(secret_path, {"screen_secret": screen.RunSecret.generate().hex()})
    with pytest.raises(ValueError, match="screen secret differs"):
        screen.batch_receipt(root, plan, plan_sha, candidate_batch)
    secret_path.write_bytes(secret)
    for path in (current / store.LEDGER_NAME, current / runner.TIMING_NAME,
                 current / store.CONFIG_NAME, evidence / screen.KIT_TELEMETRY):
        raw = path.read_bytes()
        path.write_bytes(raw.replace(b"\n", b" \n", 1))
        with pytest.raises((ValueError, store.StoreError)):
            screen.batch_receipt(root, plan, plan_sha, candidate_batch)
        path.write_bytes(raw)
    intact = store.read_json(receipt)
    store.write_json_atomic(receipt, {**intact, "cpu": {**CPU, "ram_bytes": 16 * 2**30}})
    with pytest.raises(ValueError, match="facts differ"):
        screen.batch_receipt(root, plan, plan_sha, candidate_batch)
    store.write_json_atomic(receipt, intact)
    kit = store.read_json(evidence / screen.KIT_TELEMETRY)
    kit[screen.MCTS]["runner_refusal_sessions"] = 1
    store.write_json_atomic(evidence / screen.KIT_TELEMETRY, kit)
    invalid = screen.summarize_batch(current, plan, plan_sha, candidate_batch, CPU)
    assert invalid["setup_invalid"] and not invalid["complete"] and invalid["wall_ms"] is None
    store.write_json_atomic(receipt, invalid)
    with pytest.raises(ValueError, match="incomplete Stage-1 batch"):
        screen.assemble_stage1(root, plan, plan_sha)


def test_unmeasured_and_invalid_worker_argument(tmp_path):
    bot = builtin("first", type="subprocess", command=cli_bot("first"), owner="spellbench")
    plan = fake_plan(tmp_path, bot)
    config = screen.load_batch(tmp_path, plan, "fake")
    secret = screen.batch_secret(tmp_path, plan, "fake")
    allocation = Allocation.unmeasured(4, per_game_cores=3)
    for bad in (False, True, -1, 0):
        with pytest.raises(runner.TournamentError, match="positive integer"):
            runner.run_tournament(config, run_secret=secret, allocation=allocation, required_workers=bad)
    runner.run_tournament(config, run_secret=secret, allocation=allocation, record_timing=True)
    with pytest.raises(ValueError, match="expected an unrated, qualified"):
        screen.summarize_batch(Path(config.tournament_dir), plan, PINS[0], "fake", CPU)


def test_bad_plan_inputs(tmp_path, gnn_checkout):
    _, frozen, _ = make_plan(tmp_path, gnn_checkout)
    roster = tmp_path / "roster.json"
    good = store.read_json(roster)
    deck = tmp_path / "bad-decks.json"
    store.write_json_atomic(deck, {"deck_pool": frozen["deck_pool"][::-1]})
    for path, pool, gate, match in (
        (tmp_path / "benchmarks" / "screen", screen.SOURCE_BOARD, "host_hour", "outside benchmarks"),
        (tmp_path / "snapshots" / "screen", screen.SOURCE_BOARD, "host_hour", "outside benchmarks"),
        (tmp_path / "wrong-decks", deck, "host_hour", "original 16-deck order"),
        (tmp_path / "wrong-gate", screen.SOURCE_BOARD, "other", "unknown predeclared"),
    ):
        with pytest.raises(ValueError, match=match):
            screen.plan_stage1(path, roster, pool, gate, *PINS, HOST, gnn_source=gnn_checkout[0])
    bots = good["bots"]
    version = bots[0]["version"]
    bots[0]["version"] = "fake"
    store.write_json_atomic(roster, good)
    with pytest.raises(ValueError, match="frozen subprocess version"):
        screen.plan_stage1(tmp_path / "bad-version", roster, screen.SOURCE_BOARD, "host_hour", *PINS, HOST)
    bots[0]["version"] = version
    bots[0]["resources"] = {"cpus": 1, "engine_cpus": 1, "memory_mb": 4096, "gpu": False}
    store.write_json_atomic(roster, good)
    with pytest.raises(ValueError, match="shared 3-core"):
        screen.plan_stage1(tmp_path / "bad-resources", roster, screen.SOURCE_BOARD, "host_hour", *PINS, HOST,
                           gnn_source=gnn_checkout[0])


def test_plan_requires_source_and_frozen_identity(tmp_path, monkeypatch, gnn_checkout):
    make_plan(tmp_path, gnn_checkout)
    roster = tmp_path / "roster.json"

    with pytest.raises(ValueError, match="requires --gnn-source"):
        screen.plan_stage1(tmp_path / "absent-source", roster, screen.SOURCE_BOARD, "host_hour", *PINS, HOST)
    assert not (tmp_path / "absent-source").exists()

    original = roster.read_bytes()
    modified = store.read_json(roster)
    gnn = next(bot for bot in modified["bots"] if bot["name"] == screen.GNN)
    gnn["command"][1] = str(tmp_path / screen.GNN_RUNTIME)
    store.write_json_atomic(roster, modified)
    with pytest.raises(ValueError, match="inside its declared GNN source"):
        screen.plan_stage1(tmp_path / "outside-source", roster, screen.SOURCE_BOARD, "host_hour", *PINS, HOST,
                           gnn_source=gnn_checkout[0])
    roster.write_bytes(original)

    monkeypatch.setenv("FDN_TEST_GNN_WRONG_IDENTITY", "1")
    with pytest.raises(ValueError, match="GNN identity .* differs from frozen"):
        screen.plan_stage1(tmp_path / "bad-identity", roster, screen.SOURCE_BOARD, "host_hour", *PINS, HOST,
                           gnn_source=gnn_checkout[0])
    assert not (tmp_path / "bad-identity").exists()


def test_gnn_identity_drift_refused_before_any_guard_games(tmp_path, monkeypatch, fake_runtime, gnn_checkout):
    root, plan, plan_sha = make_plan(tmp_path, gnn_checkout, entries=fake_runtime)
    stage2 = screen.plan_stage2(root, plan, plan_sha, [])
    stage2_sha = screen.digest(stage2)
    _, second = screen.load_plan(stage2, stage2_sha)
    monkeypatch.setenv("FDN_TEST_GNN_WRONG_IDENTITY", "1")

    def should_not_qualify(*args, **kwargs):
        pytest.fail("launch guard was reached with a mismatching GNN identity")

    monkeypatch.setattr(screen, "plan_for", should_not_qualify)
    for batch_plan, sha, name, qualify_only in (
        (plan, plan_sha, screen.GNN, True),
        (plan, plan_sha, screen.GNN, False),
        (second, stage2_sha, "stage2-slot1", False),
    ):
        with pytest.raises(ValueError, match="GNN identity .* differs from frozen"):
            screen.guarded_batch(root, batch_plan, sha, name, PLACEMENT, qualify_only=qualify_only)
    assert not (root / "runs").exists()


def test_gnn_identity_rechecked_before_four_worker_wave(tmp_path, monkeypatch, fake_runtime, gnn_checkout):
    root, plan, plan_sha = make_plan(tmp_path, gnn_checkout, entries=fake_runtime)

    def guard(*args, **kwargs):
        monkeypatch.setenv("FDN_TEST_GNN_WRONG_IDENTITY", "1")
        return fake_allocation(16)

    monkeypatch.setattr(screen, "plan_for", guard)
    with pytest.raises(ValueError, match="GNN identity .* differs from frozen"):
        screen.guarded_batch(root, plan, plan_sha, screen.GNN, PLACEMENT, qualify_only=True)
    assert not (screen.receipt_dir(root, screen.GNN) / screen.WAVE_EVIDENCE).exists()


@pytest.mark.parametrize("filename", [screen.GNN_RUNTIME, "xmage_verified_entry.py", "untracked.py"])
def test_dirty_gnn_checkout_refused_at_plan_and_launch(tmp_path, monkeypatch, fake_runtime, gnn_checkout, filename):
    root, plan, plan_sha = make_plan(tmp_path, gnn_checkout, entries=fake_runtime)
    source = gnn_checkout[0]
    changed = source / filename
    original = changed.read_bytes() if changed.is_file() else None

    def no_guard(*args, **kwargs):
        pytest.fail("dirty GNN source reached the launch guard")

    monkeypatch.setattr(screen, "plan_for", no_guard)
    changed.write_bytes((original or b"") + b"\n# local edit\n")
    try:
        with pytest.raises(ValueError, match="modified or untracked"):
            screen.plan_stage1(tmp_path / "dirty-plan", tmp_path / "roster.json", screen.SOURCE_BOARD,
                               "host_hour", *PINS, HOST, gnn_source=source)
        for qualify_only in (True, False):
            with pytest.raises(ValueError, match="modified or untracked"):
                screen.guarded_batch(root, plan, plan_sha, screen.GNN, PLACEMENT, qualify_only=qualify_only)
    finally:
        if original is None:
            changed.unlink()
        else:
            changed.write_bytes(original)


def test_gnn_source_hashes_checked_and_dependencies_pinned(tmp_path, monkeypatch, gnn_checkout):
    source = gnn_checkout[0]
    root, plan, _ = make_plan(tmp_path, gnn_checkout)
    with monkeypatch.context() as patch:
        patch.setenv("FDN_TEST_GNN_WRONG_SOURCE_HASH", "1")
        with pytest.raises(ValueError, match="source hash differs from the tracked file"):
            screen.plan_stage1(tmp_path / "bad-hash", tmp_path / "roster.json", screen.SOURCE_BOARD,
                               "host_hour", *PINS, HOST, gnn_source=source)
    bot = screen.load_batch(root, plan, screen.GNN).bots[0]
    files = screen.pin_gnn_files((), bot, plan["gnn_source"])
    dependency = source / "xmage_verified_entry.py"
    original = dependency.read_bytes()
    dependency.write_bytes(original + b"\n# edit after launch files were pinned\n")
    try:
        with pytest.raises(screen.PinningError, match="xmage_verified_entry.py changed"):
            screen.verify_files(files)
    finally:
        dependency.write_bytes(original)


def test_gnn_runtime_refuses_links(tmp_path, gnn_checkout):
    source = gnn_checkout[0]
    runtime = source / screen.GNN_RUNTIME
    alias = tmp_path / screen.GNN_RUNTIME
    parent_alias = tmp_path / "source-link"
    try:
        alias.symlink_to(runtime)
        parent_alias.symlink_to(source, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"symlinks unavailable: {exc}")
    for path in (alias, parent_alias / screen.GNN_RUNTIME):
        with pytest.raises(ValueError, match="redirects through a link"):
            screen.gnn_runtime_path((sys.executable, str(path)), source)
