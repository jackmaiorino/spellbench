"""The MageZero container's limits. The container checks need the image: SPELLBENCH_MAGEZERO_IMAGE=sha256:ID."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from spellbench.host.agent_process import AgentProcess

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import magezero_agent
import start
from magezero_check import answers, identity

IMAGE = os.environ.get("SPELLBENCH_MAGEZERO_IMAGE", "")
needs_image = pytest.mark.skipif(not IMAGE, reason="needs a built image in SPELLBENCH_MAGEZERO_IMAGE")
COMMAND = [sys.executable, str(HERE / "magezero_agent.py"), "--image", IMAGE]
HELLO = b'{"protocol":"spellbench/v2","protocol_minor":0,"request_id":"r-0","request_type":"hello"}\n'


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


@pytest.mark.parametrize("log, reason", [
    (["[REQ 1] nodes=9", "[REQ 1] done: 3.0ms", "ERROR in app: Exception on /evaluate [POST]",
      "Traceback (most recent call last):", '  File "server.py"', "ValueError: bad graph"],
     "the model server failed: ValueError: bad graph"),
    (["[REQ 1] nodes=9", "[BATCH] size=1Traceback (most recent call last):", "", '  File "server.py"', "ValueError: bad graph"],
     "the model server failed: ValueError: bad graph"),
    (["[REQ 1] nodes=9", "[REQ 1] done: 3.0ms", ""], "the model server ended with code 3: [REQ 1] done: 3.0ms"),
])
def test_a_failing_model_server_ends_the_game(log: list[str], reason: str, monkeypatch) -> None:
    stops = []

    def stop(code: int, message: str = "") -> None:
        stops.append((code, message))
        raise SystemExit

    monkeypatch.setattr(start, "stop", stop)
    with pytest.raises(SystemExit):
        start.watch_server(SimpleNamespace(stdout=[line.encode() + b"\n" for line in log], wait=lambda: 3))
    assert stops == [(70, reason)]


def test_a_late_model_server_ends_the_game(monkeypatch) -> None:
    stopped, reasons = threading.Event(), []
    monkeypatch.setattr(start, "ANSWER_S", 0.2)
    monkeypatch.setattr(start, "stop", lambda code, message="": (reasons.append(message), stopped.set()))

    def log():
        yield from (b"[REQ 1] nodes=9\n", b"[REQ 1] done: 1.0ms\n", b"[REQ 2] nodes=9\n")
        assert stopped.wait(30)

    start.watch_server(SimpleNamespace(stdout=log(), wait=lambda: 0))
    assert reasons[0] == "the model server took over 0.2 seconds: [REQ 2] nodes=9"


def test_an_answer_counts_wherever_its_line_puts_it(monkeypatch) -> None:
    """The server's threads can put their messages on one line. A missed answer would end a game that is going well."""
    reasons = []
    monkeypatch.setattr(start, "ANSWER_S", 0.2)
    monkeypatch.setattr(start, "stop", lambda code, message="": reasons.append(message))

    def log():
        yield from (b"[REQ 1] nodes=9\n", b"[BATCH] size=1[REQ 1] done: 1.0ms\n", b"\n",
                    b"[REQ 2] nodes=9\n", b"[REQ 2] done: 1.0ms[REQ 3] nodes=9\n", b"[REQ 3] done: 1.0ms[BATCH] size=1\n")
        time.sleep(0.6)

    start.watch_server(SimpleNamespace(stdout=log(), wait=lambda: 0))
    assert reasons == ["the model server ended with code 0: [REQ 3] done: 1.0ms[BATCH] size=1"]


def test_the_check_counts_answers_and_failed_calls(tmp_path: Path) -> None:
    decision = {"event": "decision", "kind": "cast_spell", "tag": "bot", "path": "priority_anchor", "ms": 40}
    failed = {**decision, "tag": "wrapper", "path": "fallback_declining:priority_failed", "runner_error": "HTTP 500", "ms": 90}
    for name, rows in (("g-1-p0", [decision, decision, failed, {"event": "game_over"}]), ("g-2-p1", [decision])):
        (tmp_path / f"{name}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    assert answers(tmp_path, ["g-1"]) == {
        "decisions": 3, "ways": {"bot: priority_anchor": 2, "wrapper: fallback_declining:priority_failed (cast_spell)": 1},
        "failed_calls": {"runner_error: HTTP 500": 1}, "slowest_ms": 90}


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


def greeted() -> subprocess.Popen:
    client = subprocess.Popen(magezero_agent.container(IMAGE), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
    client.stdin.write(HELLO)
    client.stdin.flush()
    assert json.loads(client.stdout.readline())["response_type"] == "hello_ok"
    return client


@needs_image
@pytest.mark.parametrize("starting", [False, True])
def test_a_killed_client_leaves_no_container(starting: bool) -> None:
    if starting:
        client = subprocess.Popen(magezero_agent.container(IMAGE), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
        while not running():
            assert client.poll() is None
            time.sleep(0.1)
    else:
        client = greeted()
        assert running()
    client.kill()
    client.wait()
    wait_until_gone(30)


KILL_SERVER = """
import os, pathlib, signal
for p in pathlib.Path("/proc").glob("[0-9]*"):
    if b"/opt/magezero/server/server.py" in (p / "cmdline").read_bytes().split(b"\\0"):
        os.kill(int(p.name), signal.SIGKILL)
"""
BAD_REQUEST = "import urllib.request; urllib.request.urlopen('http://127.0.0.1:50052/evaluate', b'not msgpack')"


@needs_image
@pytest.mark.parametrize("action, reason", [(KILL_SERVER, b"the model server ended"), (BAD_REQUEST, b"the model server failed")])
def test_it_ends_when_the_model_server_fails(action: str, reason: bytes) -> None:
    """The agent alone would play on with default answers."""
    client = greeted()
    [container] = running()
    subprocess.run(["docker", "exec", container, "python", "-c", action])  # ends with the container, so its own code says nothing
    assert client.wait(timeout=30) == 70
    assert reason in client.stderr.read()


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
