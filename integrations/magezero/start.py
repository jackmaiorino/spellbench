"""The container's entry: MageZero's model server, and the agent behind this process's stdin and stdout.

When the model does not score a decision, the agent answers with a default choice, so a broken model server would only
look like weak play. Here it ends the container, and the game is lost by forfeit where everyone can see it.
"""

from __future__ import annotations

import os
import queue
import re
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
ANSWER_S = 9  # the agent waits 10 seconds for the model, then answers without it
AGENT_STOP_S = 15
REQUEST = re.compile(r"\[REQ (\d+)\] (nodes|done)")
# H2 opens the card database by this machine's name, which nothing resolves without a network. Bound to the loopback address
# it opens. If it does not, the agent still finds simple card names and passes whenever another card is in play.
RUNNER = [JAVA, "-Xmx2g", "-XX:+UseSerialGC", "-Dh2.bindAddress=127.0.0.1", f"-Dspellbench.model.url={URL}",
          "-cp", f"{JAR}:{HOME}/agent/lib/*", "spellbench.kit.xmage.Runner"]


def stop(code: int, message: str = "") -> None:
    """End this process and, as it is the container's first, every other one."""
    if message:
        print(f"magezero: {message}", file=sys.stderr, flush=True)
    os._exit(code)


def watch_server(server: subprocess.Popen) -> None:
    """Keep the server's log off the protocol's stdout. Stop when the server ends, reports an error or answers late."""
    late: dict[str, threading.Timer] = {}
    failed, last = False, ""
    for raw in server.stdout:
        line = raw.decode("utf-8", "replace").rstrip()
        if failed and line and not line.startswith(" "):
            stop(70, f"the model server failed: {line}")
        # The server's threads print a message and its line end separately, so a line can hold several messages.
        failed = failed or "Traceback" in line
        for request, event in REQUEST.findall(line):
            if event == "nodes":
                timer = threading.Timer(ANSWER_S, stop, (70, f"the model server took over {ANSWER_S} seconds: {line}"))
                timer.daemon = True
                timer.start()
                late[request] = timer
            elif request in late:
                late.pop(request).cancel()
        last = line or last
    stop(70, f"the model server ended with code {server.wait()}: {last}")


def wait_for_server() -> None:
    deadline = time.monotonic() + SERVER_START_S
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{URL}/healthz", timeout=5):
                return
        except (urllib.error.URLError, OSError):
            time.sleep(0.1)
    stop(70, f"the model server did not start within {SERVER_START_S} seconds")


def play(messages: queue.SimpleQueue[bytes | None]) -> None:
    """Start the agent once the model server answers, and pass it the arena's messages up to the end mark, None."""
    try:
        shutil.copytree(f"{HOME}/agent/cards/db", f"{WORK}/db")
        wait_for_server()
        agent = subprocess.Popen(
            [JAVA, "-Xmx128m", "-cp", JAR, "spellbench.kit.core.Front", "--entry", "mz", "--model", MODEL, "--work", WORK,
             *sys.argv[1:], "--", *RUNNER], stdin=subprocess.PIPE)
        threading.Thread(target=lambda: stop(agent.wait()), daemon=True).start()
        for message in iter(messages.get, None):
            agent.stdin.write(message)
            agent.stdin.flush()
        agent.stdin.close()
    except Exception as error:
        stop(70, f"the agent did not run: {type(error).__name__}: {error}")


def main() -> None:
    server = subprocess.Popen([sys.executable, f"{HOME}/server/server.py", "--model", f"{HOME}/model"],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    threading.Thread(target=watch_server, args=(server,), daemon=True).start()
    messages: queue.SimpleQueue[bytes | None] = queue.SimpleQueue()
    threading.Thread(target=play, args=(messages,), daemon=True).start()
    for message in sys.stdin.buffer:
        messages.put(message)
    messages.put(None)
    # The arena closed the connection, or its Docker client was killed. Nothing may keep running, whatever it is doing.
    time.sleep(AGENT_STOP_S)
    stop(1, f"the agent was still running {AGENT_STOP_S} seconds after the last message")


if __name__ == "__main__":
    main()
