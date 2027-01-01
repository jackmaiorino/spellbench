"""Own a single trusted game's lifetime, with a hard memory ceiling on the public host."""

from __future__ import annotations

import pickle
import sys
import tempfile
import time
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Iterator

from .. import wire
from ..errors import PeerTimeoutError, TransportError
from ..run_secret import RunSecret
from .board import Board
from .play import PracticeResult
from .session import Ended, Session


def _memory_events(directory: Path) -> int:
    return int(dict(line.split() for line in (directory / "memory.events").read_text().splitlines())["oom_kill"])


class Worker:
    """A fresh process for every game. The HTTP client can never supply a job file or command."""

    def __init__(self, group: Path | None = None) -> None:
        self.group = group

    @contextmanager
    def _child(self, job: Path, result: Path) -> Iterator[wire.SubprocessPeer]:
        args = [sys.executable, "-m", "spellbench.practice.play", str(job), str(result)]
        if self.group:
            args.append(str(self.group))
        try:
            with wire.SubprocessPeer(args) as child:
                yield child
        finally:
            # The engine and opponent can start new process groups. The delegated cgroup
            # includes those descendants even if the supervisor died mid-game.
            if self.group:
                (self.group / "cgroup.kill").write_text("1")

    @staticmethod
    def _adjudicate(child: wire.SubprocessPeer, session: Session, board: Board) -> bool:
        """The guest gave no answer. Tell the child by closing its input, and let it finish judging the game: the
        guest's loss counts only once our own bot has started too. The limit keeps one game from blocking the worker.
        False once it has passed: stopping the child stops our bot as well, and the child may report that as the
        guest's loss."""
        with suppress(OSError):
            child._proc.stdin.close()
        clocks = board.config.time_control
        deadline = time.monotonic() + (clocks.startup_ms + clocks.game_start_ms) / 1000 + 10
        while child._proc.poll() is None:
            if time.monotonic() >= deadline:
                return False
            if session.stopped():
                raise Ended
            time.sleep(0.05)
        return True

    def __call__(self, session: Session, board: Board, game: int, deck: str, secret: RunSecret) -> PracticeResult:
        kwargs = dict(board=board, game=game, deck=deck, name=session.plan.name,
                      version=session.plan.version, secret=secret)
        failure = PracticeResult(game, deck, "not played", "a problem on our side", "")
        with tempfile.TemporaryDirectory(prefix="practice-") as directory:
            job, result = Path(directory) / "job", Path(directory) / "result"
            job.write_bytes(pickle.dumps(kwargs))
            kills = _memory_events(self.group) if self.group else 0
            in_time = True
            with self._child(job, result) as child:
                try:
                    while not session.stopped():
                        child.set_timeout(0.25)
                        try:
                            line = child.read_line()
                        except PeerTimeoutError:
                            continue
                        answer = session.send("turn", game, line=line.decode("utf-8"),
                                              child_done=lambda: child._proc.poll() is not None)
                        if answer is None:
                            in_time = self._adjudicate(child, session, board)
                            break
                        child.set_timeout(5)
                        child.write_line(answer.encode("utf-8"))
                    else:
                        raise Ended
                except TransportError:
                    pass  # Normal EOF and failure are distinguished by the result file.
            if self.group and _memory_events(self.group) > kills:
                return PracticeResult(game, deck, "not played", "the game needed too much memory", "")
            if not in_time or child._proc.returncode != 0 or not result.is_file():
                return failure
            return PracticeResult(**wire.strict_json_loads(result.read_bytes()))


def game_group_path() -> Path:
    """Resolve the worker cgroup only under this unit's private delegated subtree."""
    membership = Path("/proc/self/cgroup").read_text().strip().removeprefix("0::")
    if not membership.startswith("/") or not membership.endswith("/spellbench-practice.service/manager"):
        raise RuntimeError("practice requires the dedicated delegated service")
    unit = Path("/sys/fs/cgroup") / membership.lstrip("/")
    return unit.parent / "games"


def game_group() -> Path:
    group = game_group_path()
    (group.parent / "cgroup.subtree_control").write_text("+memory +pids")
    group.mkdir(exist_ok=True)
    (group / "memory.max").write_text(str(700 * 1024 ** 2))
    (group / "memory.swap.max").write_text("0")
    (group / "pids.max").write_text("80")
    (group / "memory.oom.group").write_text("1")
    (group / "cgroup.kill").write_text("1")
    _memory_events(group)
    return group
