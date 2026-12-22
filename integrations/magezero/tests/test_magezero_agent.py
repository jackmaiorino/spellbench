"""The MageZero container's limits. The container checks need the image: SPELLBENCH_MAGEZERO_IMAGE=sha256:ID."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from spellbench.host.agent_process import AgentProcess

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import magezero_agent
import start
from magezero_check import ITS_OWN, answers, failures, identity

IMAGE = os.environ.get("SPELLBENCH_MAGEZERO_IMAGE", "")
needs_image = pytest.mark.skipif(not IMAGE, reason="needs a built image in SPELLBENCH_MAGEZERO_IMAGE")
COMMAND = [sys.executable, str(HERE / "magezero_agent.py"), "--image", IMAGE]
# The first messages of a recorded game on mtg-kernel, without the engine's extensions.
HELLO, GAME_START, *DECISIONS = (HERE / "tests/game.jsonl").read_bytes().splitlines(keepends=True)


def test_only_an_image_id_is_accepted() -> None:
    with pytest.raises(ValueError, match="not a tag"):
        magezero_agent.container("spellbench-magezero:latest")


def test_the_container_sees_nothing_of_the_host_unless_a_check_asks_for_logs(tmp_path: Path) -> None:
    image = "sha256:" + "a" * 64
    played = magezero_agent.container(image)
    assert played[-1] == image and "--mount" not in played and "--volume" not in played and "--env" not in played
    assert played[played.index("--network") + 1] == "none" and "--read-only" in played
    checked = magezero_agent.container(image, tmp_path)
    assert checked[checked.index("--mount") + 1] == f"type=bind,src={tmp_path.resolve()},dst=/logs"
    assert checked[-2:] == ["--log-dir", "/logs"]


@pytest.fixture
def stops(monkeypatch) -> list[tuple[int, str]]:
    """What the start script stopped for. A stop here ends only the function that asked for it."""
    asked = []

    def stop(code: int, message: str = "") -> None:
        asked.append((code, message))
        raise SystemExit

    monkeypatch.setattr(start, "stop", stop)
    return asked


def agent_that_logs(text: str, tmp_path: Path, monkeypatch) -> SimpleNamespace:
    """An agent with two answers, whose XMage process writes this to its log before the second."""
    log = tmp_path / "runner-stderr.log"
    log.touch()
    monkeypatch.setattr(start, "RUNNER_LOG", log)

    def answers():
        yield b"first\n"
        log.write_text(text, encoding="utf-8")
        yield b"second\n"

    return SimpleNamespace(stdout=answers(), wait=lambda: 0)


@pytest.mark.parametrize("log, reason", [
    ("java.util.concurrent.CompletionException: java.lang.RuntimeException: HTTP 500 from model server\n\tat java.base/java\n",
     "CompletionException: java.lang.RuntimeException: HTTP 500 from model server"),
    ("kit-runner: request failed\njava.io.UncheckedIOException: model server unreachable\n\tat spellbench.kit.xmage\n",
     "model server unreachable"),
])
def test_an_answer_without_the_model_ends_the_game_instead(log, reason, stops, tmp_path, monkeypatch, capsysbinary) -> None:
    with pytest.raises(SystemExit):
        start.pass_on(agent_that_logs(log, tmp_path, monkeypatch))
    assert stops == [(70, f"the agent went on without the model: {reason}")]
    assert capsysbinary.readouterr().out == b"first\n"


def test_other_lines_in_the_log_do_not_end_a_game(stops, tmp_path, monkeypatch, capsysbinary) -> None:
    with pytest.raises(SystemExit):
        start.pass_on(agent_that_logs("WARN  Card not implemented\n", tmp_path, monkeypatch))
    assert stops == [(0, "")]  # with the agent, by its own code
    assert capsysbinary.readouterr().out == b"first\nsecond\n"


@pytest.mark.parametrize("ending", ["sys.stderr.close(); start.stop(70, 'closed')", "start.stop(70, 'more than a pipe holds' * 9999)"])
def test_it_stops_even_when_nobody_reads_its_reason(ending: str) -> None:
    code = f"import sys; sys.path.insert(0, sys.argv[1]); import start; {ending}"
    with subprocess.Popen([sys.executable, "-c", code, str(HERE)], stderr=subprocess.PIPE) as process:
        assert process.wait(timeout=30) == 70


def test_the_check_counts_answers_and_failed_calls(tmp_path: Path) -> None:
    decision = {"event": "decision", "kind": "cast_spell", "tag": "bot", "path": "priority_anchor", "ms": 40}
    failed = {**decision, "tag": "wrapper", "path": "fallback_declining:priority_failed", "runner_error": "HTTP 500", "ms": 90}
    within = {**decision, "continuation_failed": {"cap": "runner_killed"}}
    refused, unread = ({**failed, "runner_error": error} for error in ITS_OWN)
    mixed = [{**failed, "runner_error": f"HTTP 500: {ITS_OWN[1]}"}, {**within, "continuation_failed": {"cap": ITS_OWN[0]}}]
    broken = {**decision, "tag": "wrapper", "path": "fallback_declining:error:NullPointerException"}
    nothing_to_play = [{**decision, "kind": "select_object", "path": "dialog"},
                       {**decision, "kind": "activate_mana_ability", "path": "mana_only_pass"}]
    plotted = {**decision, "kind": "special_action"}
    unanswered = {**decision, "tag": "wrapper", "path": "fallback_declining:priority_unmapped"}
    for name, rows in (("g-1-p0", [decision, within, failed, {"event": "game_over"}]), ("g-12-p1", [failed, refused, unread, *mixed]),
                       ("g-3-p1", [{"event": "game_start"}]), ("g-5-p0", [broken, {**failed, "runner_error": None}]),
                       ("g-6-p1", nothing_to_play), ("g-7-p0", [{**unanswered, "kind": "special_action"}]),
                       ("g-8-p1", [plotted, unanswered])):
        (tmp_path / f"{name}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    assert answers(tmp_path, ["g-1", "g-3", "g-4"]) == {
        "decisions": 3, "ways": {"bot: priority_anchor": 2, "wrapper: fallback_declining:priority_failed (cast_spell)": 1},
        "slowest_ms": 90, "games_without_its_own_play": ["g-3", "g-4"]}
    asked = answers(tmp_path, ["g-5", "g-6", "g-7", "g-8"])  # g-6 offered it no play; in g-8 it plotted a card
    assert asked["games_without_its_own_play"] == ["g-5", "g-7"]
    assert failures(tmp_path) == {
        "own_errors": {error: 1 for error in ITS_OWN},  # only as the whole text of a runner error
        "failed_calls": {"runner_error: HTTP 500": 2, "cap: runner_killed": 1, "runner_error: None": 1,
                         f"runner_error: HTTP 500: {ITS_OWN[1]}": 1, f"cap: {ITS_OWN[0]}": 1,
                         "path: fallback_declining:error:NullPointerException": 1}}


def running() -> list[str]:
    return subprocess.run(["docker", "ps", "--quiet", "--no-trunc", "--filter", f"ancestor={IMAGE}"], check=True,
                          capture_output=True, text=True).stdout.split()


def wait_until_gone(seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while running():
        assert time.monotonic() < deadline, "the container outlived its agent"
        time.sleep(0.5)


@needs_image
def test_it_reports_the_recorded_identity_and_ends_with_its_input() -> None:
    process = AgentProcess(COMMAND, startup_timeout_s=120)
    try:
        bot = process.hello().bot
        assert (bot.name, bot.version) == identity(IMAGE)
    finally:
        process.close()
    wait_until_gone(30)


def ask(client: subprocess.Popen, message: bytes) -> bytes:
    client.stdin.write(message)
    client.stdin.flush()
    return client.stdout.readline()


@pytest.fixture
def client():
    """The client of a container that has answered the arena's hello. The container never outlives the test."""
    with subprocess.Popen(magezero_agent.container(IMAGE), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as client:
        assert json.loads(ask(client, HELLO))["response_type"] == "hello_ok"
        yield client
        client.kill()
    wait_until_gone(30)


@needs_image
def test_a_killed_client_leaves_no_container(client) -> None:
    assert running()
    client.kill()
    wait_until_gone(30)


@needs_image
def test_a_client_killed_at_the_start_leaves_no_container() -> None:
    client = subprocess.Popen(magezero_agent.container(IMAGE), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
    while not running():
        assert client.poll() is None
        time.sleep(0.1)
    client.kill()
    client.wait()
    wait_until_gone(30)


def signal_server(name: str) -> None:
    [container] = running()
    subprocess.run(["docker", "exec", container, "python", "-c", """
import os, pathlib, signal, sys
for p in pathlib.Path("/proc").glob("[0-9]*"):
    if b"/opt/magezero/server/server.py" in (p / "cmdline").read_bytes().split(b"\\0"):
        os.kill(int(p.name), signal.Signals[sys.argv[1]])
""", name])  # ends with the container, so its own code says nothing


@needs_image
def test_it_ends_with_the_model_server(client) -> None:
    signal_server("SIGKILL")
    assert client.wait(timeout=30) == 70
    assert b"the model server ended" in client.stderr.read()


@needs_image
@pytest.mark.parametrize("answered", [0, 1])
def test_it_sends_no_answer_without_the_model(answered: int, client) -> None:
    """The model stops before the first decision, or before the second. The agent alone would play on with a default."""
    for message in (GAME_START, *DECISIONS[:answered]):
        assert json.loads(ask(client, message))["response_type"] != "error"
    signal_server("SIGSTOP")
    assert ask(client, DECISIONS[answered]) == b""
    assert client.wait(timeout=30) == 70
    errors = client.stderr.read()
    assert b"the agent went on without the model" in errors
    assert b"[REQ" not in errors  # a line for each model call would fill a pipe that nobody reads


@needs_image
def test_it_finds_every_kind_of_card_name() -> None:
    names = ["Lightning Bolt", "Eviscerator's Insight", "The Modern Age // Vector Glider", "Black Mage's Rod"]
    game = {"own_deck": {"decklist": [{"name": name} for name in [*names, "No Such Card"]]}}
    asks = [{"op": "boot"}, {"op": "game", "game_start": game, "id_seed": "00"}]
    probe = f"""
import json, shutil, subprocess, sys
sys.path.insert(0, "/opt/magezero")
import start
shutil.copytree(start.HOME + "/agent/cards/db", start.WORK + "/db")
runner = subprocess.Popen(start.RUNNER, cwd=start.WORK, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
for ask in {asks!r}:
    print(json.dumps(ask), file=runner.stdin, flush=True)
    answer = runner.stdout.readline()
print(answer)
runner.kill()
"""
    argv = magezero_agent.container(IMAGE)
    done = subprocess.run([*argv[:-1], "--entrypoint", "python", IMAGE, "-c", probe], check=True, capture_output=True,
                          text=True, stdin=subprocess.DEVNULL)
    assert json.loads(done.stdout)["unresolved"] == ["No Such Card"]


@needs_image
def test_a_poll_for_the_model_server_cannot_reach_itself() -> None:
    probe = """
import sys
sys.path.insert(0, "/opt/magezero")
import start
print(start.PORT, open("/proc/sys/net/ipv4/ip_local_port_range").read())
"""
    argv = magezero_agent.container(IMAGE)
    argv = [*argv[:-1], "--entrypoint", "python", IMAGE, "-c", probe]
    ports = subprocess.run(argv, check=True, capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout
    port, low, high = map(int, ports.split())
    assert not low <= port <= high  # Linux takes the source port of a connection from these


@needs_image
def test_it_is_confined() -> None:
    probe = """
import json, os, socket
def fails(action):
    try: action()
    except OSError: return True
status = dict(line.split(":", 1) for line in open("/proc/self/status"))
print(json.dumps({
    "user": os.getuid(), "capabilities": int(status["CapEff"], 16), "no_new_privileges": status["NoNewPrivs"].strip(),
    "no_network": fails(lambda: socket.create_connection(("1.1.1.1", 443), 3)),
    "interfaces": [name for _, name in socket.if_nameindex()],
    "read_only": fails(lambda: open("/opt/magezero/x", "w")),
}))
"""
    argv = magezero_agent.container(IMAGE)
    argv = [*argv[:-1], "--entrypoint", "python", IMAGE, "-c", probe]
    result = json.loads(subprocess.run(argv, check=True, capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout)
    assert result == {"user": 65534, "capabilities": 0, "no_new_privileges": "1", "no_network": True, "interfaces": ["lo"],
                      "read_only": True}
