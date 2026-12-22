"""The container's entry: MageZero's model server, and the agent on this process's stdin and stdout.

When the model cannot score a decision, the agent answers with a default choice, so a broken model server would only
look like weak play. Here it ends the container, and the game is lost by forfeit where everyone can see it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

HOME = "/opt/magezero"
JAVA = "/opt/java/bin/java"
JAR = f"{HOME}/agent/mage-spellbench.jar"
MODEL = "MZ-Pauper-P1"  # bound into the version the agent reports
URL = "http://127.0.0.1:50052"
WORK = "/tmp/agent"
SERVER_START_S = 90
AGENT_STOP_S = 15


def stop(code: int, message: str = "") -> None:
    """End this process and, as it is the container's first, every other one."""
    if message:
        print(f"magezero: {message}", file=sys.stderr, flush=True)
    os._exit(code)


def watch_server(server: subprocess.Popen) -> None:
    """Keep the server's log off the protocol's stdout, and stop at the first request it could not answer."""
    last = b""
    for line in server.stdout:
        if line.startswith(b"[REQ") and b"] failed" in line:
            stop(70, "the model server failed: " + line.decode("utf-8", "replace").strip())
        last = line
    stop(70, f"the model server ended with code {server.wait()}: " + last.decode("utf-8", "replace").strip())


def wait_for_server() -> None:
    deadline = time.monotonic() + SERVER_START_S
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{URL}/healthz", timeout=5):
                return
        except (urllib.error.URLError, OSError):
            time.sleep(0.1)
    stop(70, f"the model server did not start within {SERVER_START_S} seconds")


def main() -> None:
    server = subprocess.Popen([sys.executable, f"{HOME}/server/server.py", "--model", f"{HOME}/model"],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    threading.Thread(target=watch_server, args=(server,), daemon=True).start()
    shutil.copytree(f"{HOME}/agent/cards/db", f"{WORK}/db")
    wait_for_server()
    agent = subprocess.Popen(
        [JAVA, "-Xmx128m", "-cp", JAR, "spellbench.kit.core.Front", "--entry", "mz", "--model", MODEL, "--work", WORK,
         *sys.argv[1:], "--", JAVA, "-Xmx2g", "-XX:+UseSerialGC", f"-Dspellbench.model.url={URL}",
         "-cp", f"{JAR}:{HOME}/agent/lib/*", "spellbench.kit.xmage.Runner"], stdin=subprocess.PIPE)
    threading.Thread(target=lambda: stop(agent.wait()), daemon=True).start()
    for line in sys.stdin.buffer:
        agent.stdin.write(line)
        agent.stdin.flush()
    # The arena closed the connection, or its Docker client was killed: nothing may keep running.
    agent.stdin.close()
    time.sleep(AGENT_STOP_S)
    stop(1, f"the agent was still running {AGENT_STOP_S} seconds after the last message")


if __name__ == "__main__":
    main()
