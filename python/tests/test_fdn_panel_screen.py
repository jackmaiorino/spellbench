"""FDN screen scheduling, guarded fake runs and probe-compatible receipts."""

from pathlib import Path
import sys

import pytest

from arena_helpers import (
    FAKE_ENGINE, HOSTILE_ENGINE, builtin, cli_bot, hostile_bot, ledger_rows, roomy_machine, small_allocation,
)
from spellbench.arena import executor, runner, store
from spellbench.arena.schedule import schedule

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import fdn_panel_screen as screen
from fdn_combat_probe import select_finalists


PINS = ("1" * 64, "2" * 64)
CPU = {"host": "computehost", "cpu_model": "fake test CPU", "logical_cpus": 16}
PLACEMENT = "main-pc=unavailable: test; computehost=used: test; runpod=not_authorized: test"


def make_plan(tmp_path, gate="host_hour"):
    roster = tmp_path / "roster.json"
    store.write_json_atomic(roster, {"bots": [
        {"name": name, "version": version, "type": "subprocess", "owner": "spellbench",
         "command": ["${PYTHON}", "${RUN_HOST_BOT}"]}
        for name, version in {**screen.VERSIONS, screen.GNN: screen.GNN_VERSION}.items()
    ]})
    path = screen.plan_stage1(tmp_path / "screen", roster, screen.SOURCE_BOARD, gate, *PINS)
    plan_sha = screen.digest(path)
    root, plan = screen.load_plan(path, plan_sha)
    return root, plan, plan_sha


def test_stage1_batch_order_and_seat_order(tmp_path):
    root, plan, _ = make_plan(tmp_path)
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


def test_plan_and_config_hash_mismatch_are_refused(tmp_path):
    root, plan, plan_sha = make_plan(tmp_path)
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


@pytest.mark.parametrize("gate", ["host_hour", "gnn_relative"])
def test_stage1_receipt_round_trip(tmp_path, monkeypatch, gate):
    root, plan, plan_sha = make_plan(tmp_path, gate)
    if gate == "gnn_relative":
        for bot in screen.VERSIONS:
            assert plan["batches"][f"{bot}-even"]["decks"] == list(screen.EVEN)
            assert plan["batches"][f"{bot}-odd"]["decks"] == list(screen.ODD)
    emitted = {}
    for name, batch in plan["batches"].items():
        count = 2 * len(batch["decks"])
        emitted[name] = {"complete": True, "natural": count, "violations": 0, "wall_ms": count * 200, "cpu": CPU}
    monkeypatch.setattr(screen, "batch_receipt", lambda *args: emitted[args[-1]])
    assert screen.main(["stage1", "--plan", str(root / screen.PLAN), "--plan-sha256", plan_sha]) == 0
    doc = store.read_json(root / "stage1-receipt.json")
    assert (doc["probe_sha256"], doc["query_plan_sha256"]) == PINS
    assert doc["gnn_wall_ms_16"] == 3200
    assert doc["candidates"]["kit-mcts"]["wall_ms"] == 6400
    if gate == "gnn_relative":
        assert doc["candidates"]["kit-mcts"]["wall_ms_16"] == 3200
    distances = {name: {other: {"m": 40} for other in (*screen.VERSIONS, screen.BASELINE)}
                 for name in screen.VERSIONS}
    selected, eligible = select_finalists(distances, doc["candidates"], gate, doc["gnn_wall_ms_16"])
    assert selected == ["kit-mcts", "kit-mad-k"] and all(all(row.values()) for row in eligible.values())
    emitted[screen.GNN]["complete"] = False
    with pytest.raises(ValueError, match="incomplete Stage-1 batch"):
        screen.assemble_stage1(root, plan, plan_sha)


@pytest.mark.parametrize(("finalists", "assignments"), [
    ([], [(screen.BASELINE, list(screen.ODD))]),
    (["kit-mcts"], [("kit-mcts", list(screen.ODD))]),
    (["kit-mad-k", "kit-mcts"], [("kit-mcts", [1, 5, 9, 13]), ("kit-mad-k", [3, 7, 11, 15])]),
    (["xmage-mad7-fair-s8", "kit-mad-k"],
     [("xmage-mad7-fair-s8", [1, 5, 9, 13]), ("kit-mad-k", [3, 7, 11, 15])]),
])
def test_stage2_deck_assignment(tmp_path, finalists, assignments):
    root, plan, plan_sha = make_plan(tmp_path)
    stage2 = screen.plan_stage2(root, plan, plan_sha, finalists)
    _, second = screen.load_plan(stage2, screen.digest(stage2))
    assert [(batch["bots"][1], batch["decks"]) for batch in second["batches"].values()] == assignments
    for name, batch in second["batches"].items():
        config = screen.load_batch(root, second, name)
        games = schedule(config, screen.batch_secret(root, second, name))
        assert len(games) == 2 * len(batch["decks"])
        assert all(game.seat_specs[0][1].name == (screen.GNN if game.pair_slot == 0 else batch["bots"][1])
                   for game in games)


def fake_plan(root, bot, engine=FAKE_ENGINE, args=()):
    board = {"format": "pauper-bo1", "deck_pool": ["Burn", "P0Wins"],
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
            "screen_secret_sha256": secret.commitment(), "roster_sha256": PINS[0], "deck_pool_sha256": PINS[1]}


def test_guarded_fake_run_times_dispatch_to_final_fsync(tmp_path, monkeypatch):
    roomy_machine(monkeypatch)
    monkeypatch.setattr(screen, "cpu_facts", lambda: CPU)
    monkeypatch.setattr(screen, "validate_launch", lambda config: None)
    monkeypatch.setenv("SPELLBENCH_HOST_ALIAS", "computehost")
    plan = fake_plan(tmp_path, builtin("first", type="subprocess", command=cli_bot("first"), owner="spellbench"))
    evidence = screen.guarded_batch(tmp_path, plan, PINS[0], "fake", PLACEMENT, qualify_only=True)
    assert evidence.is_file()
    assert not (tmp_path / "runs").exists()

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
    path = screen.guarded_batch(tmp_path, plan, PINS[0], "fake", PLACEMENT, qualify_only=False)
    receipt = screen.batch_receipt(tmp_path, plan, PINS[0], "fake")
    assert receipt == store.read_json(path)
    dispatch = events.index("dispatch timestamp")
    assert events.index("preflight") < dispatch < events.index("submit")
    assert events.count("dispatch timestamp") == 1
    final = [event[1] for event in events if isinstance(event, tuple)][-1]
    assert receipt["wall_ms"] == (final - 100_000_000_000) // 1_000_000
    assert receipt["complete"] and receipt["natural"] == 4 and receipt["violations"] == 0
    assert receipt["seat_failures"] == {} and len(receipt["decisions_per_game"]) == 4
    assert store.read_json(path.parent / store.MANIFEST_NAME)["allocation"]["reused"]

    rows = screen.read_ledger(path.parent)
    game_id = rows[0].game_id
    log = tmp_path / "evidence" / "kit-agent-fake" / "front.jsonl"
    log.parent.mkdir(parents=True)
    log.write_bytes(
        store.canonical_bytes({"event": "game_start", "game_id": game_id, "seat": "p0"}) + b"\n"
        + store.canonical_bytes({"event": "decision", "game_id": game_id, "tag": "cap",
                                 "cap": "deadline_interrupt"}) + b"\n"
        + b'{"event":"decision","game_id":"unmatched","tag":"wrapper","diagnostic":1.5}\n'
    )
    telemetry = screen.kit_telemetry(rows, {"first": log.parent.parent})["first"]
    assert telemetry == {"sessions_expected": 4, "sessions_found": 1, "duplicate_sessions": 0,
                         "logged_decisions": 1, "wire_tags": {"cap": 1},
                         "front_cap_reasons": {"deadline_interrupt": 1}}
    store.write_json_atomic(path, {**receipt, "config_sha256": "0" * 64})
    with pytest.raises(ValueError, match="receipt differs"):
        screen.batch_receipt(tmp_path, plan, PINS[0], "fake")


@pytest.mark.parametrize("violate", [False, True])
def test_failure_counts_and_stage2_hold(tmp_path, monkeypatch, violate):
    if violate:
        bot = builtin("first", type="subprocess", command=cli_bot("first"), owner="spellbench")
        plan = fake_plan(tmp_path, bot, HOSTILE_ENGINE, ("stale-reference",))
    else:
        plan = fake_plan(tmp_path, hostile_bot("out-of-range"))
    config = screen.load_batch(tmp_path, plan, "fake")
    secret = screen.batch_secret(tmp_path, plan, "fake")
    runner.run_tournament(config, run_secret=secret, allocation=small_allocation(4),
                          record_timing=True, required_workers=4)
    directory = Path(config.tournament_dir)
    batch = screen.summarize_batch(directory, plan, PINS[0], "fake", CPU)
    assert batch["natural"] == 0 and batch["violations"] == int(violate)
    assert batch["complete"] is not violate
    assert batch["recorded"] == len(ledger_rows(directory)) == (1 if violate else 4)
    assert batch["seat_failures"] == ({} if violate else {"hostile": 4})

    stage2 = {**plan, "stage": 2, "stage1_plan_sha256": PINS[1], "finalists": ["hostile"]}
    store.write_json_atomic(directory / screen.RECEIPT, batch)
    monkeypatch.setattr(screen, "load_plan", lambda *args: (tmp_path, plan))
    monkeypatch.setattr(screen, "batch_receipt", lambda *args: batch if args[-1] == "fake" else {
        "complete": True, "non_natural_endings": [], "violations": 0, "cpu": CPU,
    })
    report = screen.stage2_report(tmp_path, stage2, PINS[0])
    assert report["hold_launch"]
    assert report["disqualified_finalists"] == ([] if violate else ["hostile"])
