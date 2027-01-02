"""Open submission exercises the real broker, outbound client and host on loopback only."""
import asyncio
import json
import sys
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from spellbench import wire
from spellbench.arena import runner
from spellbench.arena.config import TournamentConfig
from spellbench.arena.manifest import isolation_record
from spellbench.bench import commit, definition, panel, run
from spellbench.official import client, qualification, worker
from spellbench.official.broker import Broker
from spellbench.official.common import BOARD, Entry, Refused, connect, control, line, request, server_url, ticket
from spellbench.official.queue import Entries

from arena_helpers import TESTS_DIR, builtin, make_config, roomy_machine
from test_bench_commit import PLACEMENT, PROOF, env, git, git_guard, repo  # noqa: F401
from test_bench_run import REPO, _bot, _write_benchmark

WORKER = "a" * 64
RELAY = "b" * 64
SECRET = "c" * 64
ID = ticket(SECRET)
ENTRY = Entry("one-land", "1.0.0", "Test team", "Fixed fixture")
BOT = [sys.executable, str(TESTS_DIR / "bot_one_land.py")]


@pytest.mark.parametrize("changes", [
    {"publish": False}, {"publish": 1}, {"board": "other"}, {"name": "Uniform"}, {"name": "../x"},
    {"name": "@reviewer"}, {"settings": "a\nb"}, {"author": "team\u202E"}, {"version": "${KEY}"},
    {"command": ["python"]}, {"url": "https://example.org"}, {"settings": "a" * 601},
])
def test_only_fixed_public_fields(changes):
    with pytest.raises(Refused):
        Entry.parse({**ENTRY.public(), **changes})


def test_strict_transport():
    assert Entry.parse(ENTRY.public()) == ENTRY
    assert server_url("wss://example.org/join")
    for url in ("http://127.0.0.1", "ws://example.org", "ws://127.0.0.1@example.org",
                "wss://user@host", "wss://example.org?private", "wss://example.org\n", "file:///tmp/foo"):
        with pytest.raises(Refused):
            server_url(url)
    for bad in (b"two\nlines", b"\r", b"", "text", b"1" * wire.MAX_LINE_BYTES):
        with pytest.raises(Refused):
            line(bad)
    for bad in ('{"name":1,"name":2}', "[]", "invalid", b"binary", "0" * 9000):
        with pytest.raises(Refused):
            control(bad)


def test_queue_restart_preserves_dispatch_and_skips_offline(tmp_path):
    path = tmp_path / "private.sqlite3"
    entries = Entries(path, b"private", capacity=2, daily=1)
    second = ticket("d" * 64)
    entries.register(ID, ENTRY, "127.0.0.1")
    entries.register(ID, ENTRY, "127.0.0.1")
    with pytest.raises(Refused, match="different"):
        entries.register(ID, replace(ENTRY, version="2"), "127.0.0.1")
    with pytest.raises(Refused, match="Daily"):
        entries.register(second, replace(ENTRY, name="bot-2"), "::ffff:127.0.0.1")
    with pytest.raises(Refused, match="same key"):
        entries.register(second, replace(ENTRY, name=ENTRY.name.upper()), "127.0.0.2")
    entries.register(second, replace(ENTRY, name="bot-2"), "127.0.0.2")
    with pytest.raises(Refused, match="full"):
        entries.register(ticket("e" * 64), replace(ENTRY, name="bot-3"), "127.0.0.3")
    assert entries.take({second})["ticket"] == second
    entries.db.close()
    entries = Entries(path, b"private")
    assert entries.take({ID, second}) == {}
    assert entries.read(second)["status"] == "qualifying"
    entries.finish(second, "qualifying", "qualified", None)
    assert entries.take({ID}, rated=second) == {}
    assert entries.take({ID, second}, rated=second)["status"] == "playing"
    assert entries.take({second}, rated=second) == {}
    entries.finish(second, "playing", "unrated", None)
    with pytest.raises(Refused):
        entries.take({second}, rated=second)
    assert entries.take({ID})["ticket"] == ID
    entries.db.close()
    assert b"127.0.0." not in path.read_bytes()


def test_stale_offline_entries_release_slots_without_aging_out_connected_authors(tmp_path, monkeypatch):
    monkeypatch.setattr("spellbench.official.queue.time", type("Clock", (), {"time": lambda: 100_000}))
    entries = Entries(tmp_path / "queue", b"test", capacity=2)
    second = ticket("d" * 64)
    entries.register(ID, ENTRY, "127.0.0.1")
    entries.register(second, replace(ENTRY, name="other"), "127.0.0.1")
    monkeypatch.setattr("spellbench.official.queue.time", type("Clock", (), {"time": lambda: 200_000}))
    entries.register(ticket("e" * 64), ENTRY, "127.0.0.1", online={second})
    assert entries.read(ID)["status"] == "declined"
    assert entries.take({ID, second})["ticket"] == second
    entries.db.close()


@pytest.fixture
def service(tmp_path):
    folder = tmp_path / "private"
    folder.mkdir()
    for role, secret in (("worker", WORKER), ("relay", RELAY)):
        (folder / (role + ".key")).write_text(secret, encoding="ascii")
    ready = Future()

    async def start():
        entries = Entries(tmp_path / "entries.db", b"test")
        broker = Broker(entries, WORKER, RELAY)
        try:
            async with serve(broker.handle, "127.0.0.1", 0, compression=None, origins=[None],
                             max_size=wire.MAX_LINE_BYTES, close_timeout=1) as server:
                stop = asyncio.Event()
                ready.set_result((server.sockets[0].getsockname()[1], asyncio.get_running_loop(), stop))
                await stop.wait()
        finally:
            entries.db.close()

    server = threading.Thread(target=asyncio.run, args=(start(),), daemon=True)
    server.start()
    port, loop, stop = ready.result(timeout=10)
    url = f"ws://127.0.0.1:{port}/"
    (folder / "server").write_text(url, encoding="ascii")
    try:
        yield folder, url
    finally:
        loop.call_soon_threadsafe(stop.set)
        server.join(timeout=10)
        assert not server.is_alive()


def rpc(url, **kwargs):
    with connect(url) as ws:
        ws.send(json.dumps(kwargs))
        return control(ws.recv(timeout=5))


def test_concurrent_claims_and_private_status(service):
    folder, url = service
    data = dict(role="join", key=SECRET, entry=ENTRY.public())
    with connect(url) as ws:
        ws.send(json.dumps(data))
        assert control(ws.recv(timeout=5)) == dict(ticket=ID, status="queued", position=1, result=None)
        for bad in (data, dict(role="take", key=SECRET), dict(role="take", key=RELAY),
                    dict(role="status", key=ID), dict(role="seat", key=SECRET, open=ID),
                    dict(role="relay", key=RELAY, ticket=ID)):
            assert "error" in rpc(url, **bad)
        with ThreadPoolExecutor(2) as pool:
            claims = list(pool.map(lambda _: request(folder, "take"), range(2)))
        assert [x["ticket"] for x in claims if x] == [ID]
        assert control(ws.recv(timeout=5))["status"] == "qualifying"
        assert "error" in rpc(url, role="finish", key=SECRET, previous="qualifying", state="qualified", ticket=ID)
        request(folder, "finish", previous="qualifying", state="declined", ticket=ID)
        assert control(ws.recv(timeout=5))["status"] == "declined"
    assert rpc(url, role="status", key=SECRET)["status"] == "declined"
    assert request(folder, "take") == {}


def test_simultaneous_submissions_reconnect_and_recover_once(service, tmp_path, monkeypatch):
    folder, url = service
    join = {"role": "join", "entry": ENTRY.public()}
    secrets = [SECRET, "d" * 64]
    barrier = threading.Barrier(2)

    def enter(secret):
        barrier.wait(timeout=5)
        return rpc(url, key=secret, **join)

    with ThreadPoolExecutor(2) as pool:
        attempts = list(pool.map(enter, secrets))
    assert sum(msg.get("status") == "queued" for msg in attempts) == 1
    assert sum("error" in msg for msg in attempts) == 1
    winner, = [secret for secret, msg in zip(secrets, attempts) if msg.get("status") == "queued"]
    identity = ticket(winner)
    assert rpc(url, role="status", key=winner)["status"] == "queued"
    assert request(folder, "take") == {}
    with connect(url) as author:
        author.send(json.dumps(dict(join, key=winner)))
        assert control(author.recv(timeout=5))["ticket"] == identity
        assert request(folder, "take")["ticket"] == identity
        assert control(author.recv(timeout=5))["status"] == "qualifying"

    evidence = tmp_path / "evidence"
    work = evidence / identity
    work.mkdir(parents=True)

    def lost_ack(*args, **kwargs):
        request(*args, **kwargs)
        raise TimeoutError

    with monkeypatch.context() as context:
        context.setattr(worker, "request", lost_ack)
        with pytest.raises(TimeoutError):
            worker.transition(folder, work, identity, "qualifying", "qualified")
    args = ["--board", str(tmp_path), "--service-dir", str(folder), "--evidence", str(evidence),
            "--stop-file", str(tmp_path / "STOP"), "resend", identity, "qualifying"]
    assert worker.main(args) == 0
    assert request(folder, "lookup", ticket=identity)["status"] == "qualified"
    assert request(folder, "take", ticket=identity) == {}
    assert request(folder, "take") == {}


def test_dropped_game_cannot_be_attached_again_and_stopped_claim_is_held(service, tmp_path):
    folder, url = service
    with connect(url) as author, connect(url) as host, connect(url) as seat:
        author.send(json.dumps(dict(role="join", key=SECRET, entry=ENTRY.public())))
        assert control(author.recv(timeout=5))["ticket"] == ID
        assert request(folder, "take")["ticket"] == ID
        assert control(author.recv(timeout=5))["status"] == "qualifying"
        host.send(json.dumps(dict(role="relay", key=RELAY, ticket=ID)))
        challenge = control(author.recv(timeout=5))["open"]
        attach = dict(role="seat", key=SECRET, open=challenge)
        seat.send(json.dumps(attach))
        host.send(client.HELLO)
        assert seat.recv(timeout=5) == client.HELLO
        assert "error" in rpc(url, **attach)
        seat.close()
        with pytest.raises(ConnectionClosed):
            host.recv(timeout=5)
        assert "error" in rpc(url, **attach)
    assert request(folder, "take") == {}
    worker.hold_interrupted(folder, tmp_path, ID)
    assert rpc(url, role="status", key=SECRET)["status"] == "held"
    with pytest.raises(Refused):
        request(folder, "take", ticket=ID)
    with pytest.raises(ValueError, match="No running claim"):
        worker.hold_interrupted(folder, tmp_path, ID)


def test_client_requires_consent_and_keeps_original_server(tmp_path):
    path = tmp_path / "key"
    with pytest.raises(SystemExit):
        client.main(["--server", "wss://example.org", "--key-file", str(path), "--", *BOT])
    assert not path.exists()
    url = "wss://example.org"
    saved = client.private_key(path, url, create=True)
    assert client.private_key(path, url, create=True) == saved
    with pytest.raises(Refused):
        client.private_key(path, "wss://other.example", create=True)
    with pytest.raises(Refused, match="entry queue is full"):
        client.show({"error": "The entry queue is full."}, SECRET)
    with pytest.raises(Refused) as exc:
        client.show({"error": "untrusted text"}, SECRET)
    assert "untrusted" not in str(exc.value)


def test_pinned_inputs_exclude_credentials(service, tmp_path):
    folder, _ = service
    bot = ENTRY.bot(ID)
    del bot["display"]
    config = TournamentConfig.from_json(make_config(tmp_path / "out", [builtin("heuristic"), bot], pairs=1))
    assert isolation_record(config)["entries"][1]["isolation"] == "remote-self-reported"
    values = {"${SPELLBENCH_REMOTE_SEAT}": sys.executable, "${FDN_ENTRIES}": str(folder)}
    executed = runner.executed_config(config, lambda part: values.get(part, part))
    files = panel.bot_files(executed.bots[1])
    assert [f.index for f in files] == [0]
    (folder / "relay.key").write_text("0" * 64, encoding="ascii")
    assert panel.bot_files(executed.bots[1]) == files
    for private in (str(folder), SECRET, RELAY, WORKER, *BOT):
        assert private not in str(bot)


def test_foundations_plays_exactly_the_three_frozen_references():
    directory = REPO / "benchmarks" / BOARD
    original = (directory / "benchmark.json").read_bytes()
    raw = qualification.candidate(directory, ENTRY, ID)
    parsed = definition.parse_benchmark(raw)
    config = run._config(parsed, "qualification")
    assert config.workers == 4
    assert len(config.scheduled_pairs()) * 2 * config.pairs_per_matchup == 384
    assert {a.name for a, b in config.scheduled_pairs() if b.name == ENTRY.name} == set(parsed.opponent_panel)
    assert raw["bots"][:-1] == json.loads(original)["bots"]
    assert (directory / "benchmark.json").read_bytes() == original
    with pytest.raises(Refused):
        qualification.candidate(directory, replace(ENTRY, name="Uniform"), ID)


def test_no_clean_qualification_on_forfeit_or_missing_opponent(tmp_path):
    records = tmp_path / ".qualification-records" / "qualification-123"
    records.mkdir(parents=True)
    path = records / "trial-1-summary.json"
    def record(end):
        path.write_text(json.dumps({"requested_games": 1,
                                   "game_timings": [{"classification": end, "bots": [ENTRY.name, "first"]}]}))
    record("forfeit")
    with pytest.raises(Refused):
        qualification.check_trials(tmp_path, ENTRY, {"first"})
    record("natural")
    with pytest.raises(ValueError, match="cover"):
        qualification.check_trials(tmp_path, ENTRY, {"first", "second"})
    qualification.check_trials(tmp_path, ENTRY, {"first"})


def test_real_outbound_seats_and_one_committed_attempt(service, repo, tmp_path, monkeypatch, capsys):
    """A local bare origin, fixture engine and two references. No public APIs or production inputs."""
    folder, url = service
    roomy_machine(monkeypatch)
    # Exercise the exact admission and publication functions with a tiny engine.
    # The separate schedule test checks the production board shape.
    for module in (worker, qualification):
        monkeypatch.setattr(module, "check_board", definition.load_benchmark)
    for name, value in env(tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("SPELLBENCH_REMOTE_SEAT", sys.executable)
    monkeypatch.setenv("FDN_ENTRIES", str(folder))
    initial = _write_benchmark(tmp_path / "basic", deck_pool=["Burn"], workers=4,
                               bots=[_bot("uniform", "random", "baseline", seed=11),
                                     _bot("heuristic", "heuristic", "baseline")],
                               opponent_panel=["uniform", "heuristic"], evaluation_version="fixture-v1")
    board = repo / "benchmarks" / BOARD
    board.mkdir()
    base = json.loads((initial / "benchmark.json").read_bytes())
    base["id"] = BOARD
    path = board / "benchmark.json"
    path.write_text(json.dumps(base))
    panel.prepare_benchmark(board)

    def push(message):
        git(repo, "add", "--", "benchmarks")
        git(repo, "commit", "-qm", message)
        git(repo, "push", "-q", "origin", "HEAD:main")

    push("freeze two fixture references")
    baseline = commit.commit_run(board, date="2026-10-01", placement=PLACEMENT)
    initial_run = run.run_benchmark(board, run=baseline.run_dir.name, proof=PROOF)
    assert initial_run.summary.rated and not initial_run.failures
    push("publish fixture baseline")
    key_path = tmp_path / "author-key"
    key_path.write_text(json.dumps({"key": SECRET, "server": url}))
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    stop = tmp_path / "STOP"
    command = ["--server", url, "--key-file", str(key_path)]
    args = [*command, "--author", ENTRY.author, "--settings", ENTRY.settings, "--publish-attempt", "--", *BOT]
    joined = threading.Event()
    show = client.show

    def seen(event, secret):
        done = show(event, secret)
        joined.set()
        return done

    monkeypatch.setattr(client, "show", seen)
    outcome = Future()

    def submit():
        try:
            outcome.set_result(client.main(args))
        except BaseException as exc:
            outcome.set_exception(exc)

    author = threading.Thread(target=submit, daemon=True)
    author.start()
    assert joined.wait(timeout=10)
    before = path.read_bytes()
    stop.touch()
    with pytest.raises(RuntimeError, match="stopped"):
        worker.qualify_next(board, folder, evidence, stop, PLACEMENT, 0)
    stop.unlink()
    assert worker.qualify_next(board, folder, evidence, stop, PLACEMENT, 0)
    assert request(folder, "lookup", ticket=ID)["status"] == "qualified"
    assert not worker.qualify_next(board, folder, evidence, stop, PLACEMENT, 0)
    assert path.read_bytes() == before
    path.write_bytes((evidence / ID / "benchmark.json").read_bytes())
    assert panel.prepare_benchmark(board) == (ENTRY.name,)
    assert path.read_bytes() == (evidence / ID / "benchmark.json").read_bytes()
    push("reviewed remote seat definition")
    attempt = commit.commit_run(board, date="2026-10-02", placement=PLACEMENT)
    name = attempt.run_dir.name
    with pytest.raises(ValueError, match="timestamp"):
        worker.play(board, folder, evidence, stop, 0, name, " ")
    worker.play(board, folder, evidence, stop, 0, name, PROOF)
    assert request(folder, "lookup", ticket=ID)["status"] == "awaiting_publication"
    with pytest.raises(ValueError, match="unused ticket"):
        worker.play(board, folder, evidence, stop, 0, name, PROOF)
    with pytest.raises(ValueError, match="public default branch"):
        worker.confirm(board, folder, evidence, ID)
    push("publish local fixture results")
    worker.confirm(board, folder, evidence, ID)
    assert outcome.result(timeout=10) == 0
    final = request(folder, "lookup", ticket=ID)
    assert final["status"] == "published" and final["result"]["run"] == name
    assert isinstance(final["result"]["elo_milli"], int)
    assert client.main([*command, "--status"]) == 0
    captured = capsys.readouterr()
    assert "Elo " in captured.out
    artifacts = [f.read_bytes() for f in board.rglob("*") if f.is_file() and ".qualification-records" not in f.parts]
    for private in (SECRET, WORKER, RELAY, str(key_path)):
        assert private not in captured.out + captured.err
        assert all(private.encode() not in data for data in artifacts)
    assert all(f.name not in {"server", "relay.key", "worker.key"} for f in (tmp_path / "pins").rglob("*"))
