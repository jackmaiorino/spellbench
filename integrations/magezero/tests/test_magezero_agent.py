"""The MageZero container's limits. The container checks need the image: SPELLBENCH_MAGEZERO_IMAGE=sha256:ID."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from spellbench.host.agent_process import AgentProcess

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import magezero_agent
from magezero_check import identity

IMAGE = os.environ.get("SPELLBENCH_MAGEZERO_IMAGE", "")
needs_image = pytest.mark.skipif(not IMAGE, reason="needs a built image in SPELLBENCH_MAGEZERO_IMAGE")
COMMAND = [sys.executable, str(HERE / "magezero_agent.py"), "--image", IMAGE]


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


@needs_image
def test_a_killed_client_leaves_no_container() -> None:
    client = subprocess.Popen(magezero_agent.container(IMAGE), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    client.stdin.write(b'{"protocol":"spellbench/v2","protocol_minor":0,"request_id":"r-0","request_type":"hello"}\n')
    client.stdin.flush()
    assert json.loads(client.stdout.readline())["response_type"] == "hello_ok"
    assert running()
    client.kill()
    client.wait()
    wait_until_gone(30)


@needs_image
def test_it_ends_when_the_model_server_dies() -> None:
    """The agent alone would play on with default answers."""
    client = subprocess.Popen(magezero_agent.container(IMAGE), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    client.stdin.write(b'{"protocol":"spellbench/v2","protocol_minor":0,"request_id":"r-0","request_type":"hello"}\n')
    client.stdin.flush()
    assert json.loads(client.stdout.readline())["response_type"] == "hello_ok"
    [container] = running()
    kill = ("import os, pathlib, signal\n"
            "for p in pathlib.Path('/proc').glob('[0-9]*'):\n"
            "    if b'/opt/magezero/server/server.py' in (p / 'cmdline').read_bytes().split(b'\\0'):\n"
            "        os.kill(int(p.name), signal.SIGKILL)\n")
    subprocess.run(["docker", "exec", container, "python", "-c", kill])  # ends with the container, so its own code says nothing
    assert client.wait(timeout=30) == 70
    assert b"the model server ended" in client.stderr.read()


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
