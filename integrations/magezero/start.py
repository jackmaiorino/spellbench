"""The container's entry: MageZero's model server, and the agent behind this process's stdin and stdout.

When the model does not score a decision, the agent logs that and goes on with a default choice, so a broken model server
would only look like weak play. Here such an answer is never sent: the container ends, and the game is lost by forfeit where
everyone can see it.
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
from pathlib import Path

HOME = "/opt/magezero"
JAVA = "/opt/java/bin/java"
JAR = f"{HOME}/agent/mage-spellbench.jar"
MODEL = "MZ-Pauper-P1"  # bound into the version the agent reports
# Linux takes the source ports of outgoing connections from 32768 up. On the server's usual port, 50052, a poll that comes
# before the server listens can be given that same port. It then reaches itself and reads its own request as the answer.
PORT = 5052
URL = f"http://127.0.0.1:{PORT}"
WORK = "/tmp/agent"
RUNNER_LOG = Path(WORK, "runner-stderr.log")
# What the agent's XMage process logs there when the model did not score a decision, before it goes on.
NO_MODEL = re.compile("CompletionException: .+|model server unreachable")
SERVER_START_S = 90
AGENT_STOP_S = 15
# H2 opens the card database by this machine's name, which nothing resolves without a network. Bound to the loopback address
# it opens. If it does not, the agent still finds simple card names and passes whenever another card is in play.
RUNNER = [JAVA, "-Xmx2g", "-XX:+UseSerialGC", "-Dh2.bindAddress=127.0.0.1", f"-Dspellbench.model.url={URL}",
          "-cp", f"{JAR}:{HOME}/agent/lib/*", "spellbench.kit.xmage.Runner"]


def stop(code: int, message: str = "") -> None:
    """End this process and, as it is the container's first, every other one."""
    try:
        if message:
            os.set_blocking(2, False)  # there may be nobody left to read it
            os.write(2, f"magezero: {message}\n".encode())
    finally:
        os._exit(code)


def pass_on(agent: subprocess.Popen) -> None:
    """Send the agent's answers to the arena. End the container at the first one given without the model."""
    for answer in agent.stdout:
        if failed := NO_MODEL.search(RUNNER_LOG.read_text(encoding="utf-8", errors="replace")):
            stop(70, f"the agent went on without the model: {failed[0]}")
        sys.stdout.buffer.write(answer)
        sys.stdout.buffer.flush()
    stop(agent.wait())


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
    """Start the agent once the model server answers, and send it the arena's messages up to the end mark, None."""
    shutil.copytree(f"{HOME}/agent/cards/db", f"{WORK}/db")
    RUNNER_LOG.touch()
    wait_for_server()
    agent = subprocess.Popen(
        [JAVA, "-Xmx128m", "-cp", JAR, "spellbench.kit.core.Front", "--entry", "mz", "--model", MODEL, "--work", WORK,
         *sys.argv[1:], "--", *RUNNER], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    threading.Thread(target=pass_on, args=(agent,), daemon=True).start()
    for message in iter(messages.get, None):
        agent.stdin.write(message)
        agent.stdin.flush()
    agent.stdin.close()


def main() -> None:
    threading.excepthook = lambda failure: stop(70, f"{failure.exc_type.__name__}: {failure.exc_value}")
    server = subprocess.Popen([sys.executable, f"{HOME}/server/server.py", "--model", f"{HOME}/model", "--port", str(PORT)],
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)  # some lines per call; errors go to stderr
    threading.Thread(target=lambda: stop(70, f"the model server ended with code {server.wait()}"), daemon=True).start()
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
