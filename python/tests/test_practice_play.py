"""Unrated games through the same protocol drivers and validator as an arena game."""

from __future__ import annotations

import io
import json
import os
import pickle
import subprocess
import sys
import threading
import time
from dataclasses import asdict, replace
from types import SimpleNamespace

import pytest

from arena_helpers import BOT_HOSTILE, MINIMAL_BOT, TEST_RUN_SECRET, TESTS_DIR, builtin, hostile_bot, make_config
from spellbench import wire
from spellbench.arena.config import TournamentConfig
from spellbench.arena.schedule import schedule
from spellbench.errors import LineTooLongError, MalformedJsonError, PeerTimeoutError, TransportError
from spellbench.host import game as host_game
from spellbench.practice import board as practice_board, play as practice_play, worker as practice_worker
from spellbench.practice.board import DEFAULT_OPPONENT, OPPONENTS, practice_config, prepare
from spellbench.practice.play import StdioPeer, play
from spellbench.practice.session import Ended, Limits, Plan, Session
from spellbench.practice.worker import Worker

BENCHMARK = TESTS_DIR.parents[1] / "benchmarks" / "pauper-ladder-v3"
ONE_LAND = [sys.executable, str(TESTS_DIR / "bot_one_land.py")]


@pytest.mark.parametrize("opponent", OPPONENTS)
def test_practice_board(opponent):
    config = practice_config(BENCHMARK, opponent)
    assert [deck.catalog_id for deck in config.deck_pool] == [
        "Wildfire", "Rally", "Affinity", "Elves", "Burn", "CawGates", "Faeries",
    ]
    assert [bot.name for bot in config.bots] == ["author", OPPONENTS[opponent][0]]
    games = schedule(config, TEST_RUN_SECRET)
    assert len(games) == 14 and all(game.decks[0] == game.decks[1] for game in games)
    assert config.time_control.startup_ms == 120_000
    assert config.time_control.game_start_ms == 60_000
    assert config.time_control.max_decision_ms == 180_000
    assert config.extensions == ("x_kernel_flat_v4", "x_public_history_v1")
    assert config.ladder is None and config.export_blocks is None
    assert DEFAULT_OPPONENT == "heuristic"


def test_only_the_selected_commands_need_local_paths(tmp_path, monkeypatch):
    with pytest.raises(ValueError):
        practice_config(BENCHMARK, "shell")
    local = tmp_path / "practice.json"
    paths = {"PYTHON": "local-python", "MTG_KERNEL_V2_ENGINE": "engine", "MTG_KERNEL_V2_BRIDGE": "bridge",
             "MTG_KERNEL_PUBLIC_CATALOG": "catalog"}
    local.write_text(json.dumps(paths), encoding="utf-8")
    monkeypatch.setenv("PYTHON", "other-python")
    config = practice_config(BENCHMARK, "heuristic", local=local)
    assert config.engine_command[:4] == ("local-python", "engine", "--bridge", "bridge")
    with pytest.raises(ValueError, match="MTG_KERNEL_SCORER"):
        practice_config(BENCHMARK, "basilisk-1", local=local)
    paths.update(MTG_KERNEL_V2_BOT="bot", MTG_KERNEL_SCORER="scorer", OH2R2S1B512_SCORER_CONFIG="config")
    local.write_text(json.dumps(paths), encoding="utf-8")
    config = practice_config(BENCHMARK, "basilisk-1", local=local)
    assert config.bots[1].command[:6] == ("local-python", "bot", "--scorer", "scorer", "--config", "config")
    assert "--expect-model-state" in config.bots[1].command


def test_preflight_checks_reference_bots_once_and_never_launches_the_guest(monkeypatch):
    calls = []
    setup = object()

    def checked(config, secret):
        calls.append([bot.name for bot in config.bots])
        return setup

    monkeypatch.setattr(practice_board, "preflight", checked)
    configs = {slug: practice_config(BENCHMARK, slug) for slug in OPPONENTS}
    ready = practice_board.prepare_boards(configs)
    assert calls == [["first"] + [entry[0] for entry in OPPONENTS.values()]]
    assert all(board.setup is setup and board.config is configs[slug] for slug, board in ready.items())
    configs["random"] = replace(configs["random"], engine_command=("a-different-engine",))
    with pytest.raises(ValueError, match="identical game settings"):
        practice_board.prepare_boards(configs)
    assert len(calls) == 1


def _config(directory, opponent):
    # Neither preflight nor gameplay may run a guest command.
    author = {"name": "author", "type": "subprocess", "version": "1.0.0", "command": ["no-such-guest"]}
    return TournamentConfig.from_json(make_config(
        directory, [author, opponent], deck_pool=("Burn", "P0Wins", "Halt", "Truncate"),
        pairs=4, include_self_play=False,
    ))


@pytest.fixture(scope="module")
def board(tmp_path_factory):
    directory = tmp_path_factory.mktemp("practice") / "never-created"
    board = prepare(_config(directory, builtin("heuristic")), "heuristic")
    yield board
    assert not directory.exists()


def _job(board, game=1, deck="Burn", name="one-land"):
    return dict(board=board, name=name, version="1.0.0", game=game, deck=deck, secret=TEST_RUN_SECRET)


@pytest.mark.parametrize("game", [1, 14])
@pytest.mark.parametrize("mode,reason", [
    (None, ""),
    ("crash", "your bot stopped"),
    ("out-of-range", "an illegal move"),
    ("garbage", "an answer that isn't valid protocol"),
    ("wrong-name", "an answer that isn't valid protocol"),
    ("error-response", "your bot reported an error"),
])
def test_author_result(board, game, mode, reason):
    command = ONE_LAND if mode is None else [sys.executable, str(BOT_HOSTILE), mode]
    with wire.SubprocessPeer(command) as peer:
        result = play(**_job(board, game, name="one-land" if mode is None else "hostile"), peer=peer)
    assert (result.game, result.deck, result.result, result.reason) == (game, "Burn", "lost", reason)
    assert result.game_digest.startswith("sha256:")


def test_repeat_one_deck_in_both_seats(board):
    results = []
    for game in (1, 2, 3):
        with wire.SubprocessPeer(ONE_LAND) as peer:
            results.append(play(**_job(board, game, "P0Wins"), peer=peer))
    assert [r.result for r in results] == ["won", "lost", "won"]
    assert len({r.game_digest for r in results}) == 3


@pytest.mark.parametrize("game,deck", [(0, "Burn"), (15, "Burn"), (True, "Burn"), (1, "Spy"), (1, "Elves")])
def test_refuse_bad_game_or_deck_before_greeting(board, game, deck, scripted_peer):
    with pytest.raises(ValueError):
        play(**_job(board, game, deck), peer=scripted_peer)
    assert not scripted_peer.sent


@pytest.mark.parametrize("deck", ["Halt", "Truncate"])
def test_our_engine_stopping_is_not_a_loss(board, deck):
    with wire.SubprocessPeer(ONE_LAND) as peer:
        result = play(**_job(board, deck=deck), peer=peer)
    assert (result.result, result.reason) == ("not played", "a problem on our side")


def test_our_bot_crashing_is_not_a_win(tmp_path):
    board = prepare(_config(tmp_path, hostile_bot("crash")), "crash")
    with wire.SubprocessPeer(ONE_LAND) as peer:
        result = play(**_job(board), peer=peer)
    assert (result.result, result.reason) == ("not played", "a problem on our side")


@pytest.mark.parametrize("game", [1, 2])
def test_a_game_that_neither_bot_starts_is_not_a_loss(board, game):
    """The host names p0 when both starts fail. That is the guest in odd games, and our own bot is missing as well."""
    gone = (sys.executable, "-c", "pass")
    ours = replace(board.config.bots[1], name="minimal", version="1.0.0", type="subprocess", owner="spellbench",
                   command=gone)
    broken = replace(board, config=replace(board.config, bots=(board.config.bots[0], ours)))
    with wire.SubprocessPeer(list(gone)) as peer:
        result = play(**_job(broken, game), peer=peer)
    assert (result.result, result.reason) == ("not played", "a problem on our side")


def test_our_bot_whose_start_succeeds_too_late_did_not_start(board, monkeypatch):
    """The host judges both starts once and closes each seat that was too late. A start that succeeds after that counts
    for nothing: neither bot was there, so the guest has lost nothing."""
    begun, judged = threading.Event(), threading.Event()

    class Late:
        def start(self, game_start, *, timeout_s):
            self.thread = threading.current_thread()
            begun.set()
            judged.wait(10)

        def close(self):
            begun.wait(10)
            judged.set()
            self.thread.join(10)

    monkeypatch.setattr(practice_play, "make_driver", lambda *_: Late())
    clock = iter([0.0])  # the starts begin at 0, and their time is up when the host looks again
    monkeypatch.setattr(host_game, "time", SimpleNamespace(monotonic=lambda: next(clock, 3600.0)))
    with wire.SubprocessPeer([sys.executable, "-c", "pass"]) as peer:
        result = play(**_job(board), peer=peer)
    assert (result.result, result.reason) == ("not played", "a problem on our side")


def test_refuse_unvetted_opponent_before_preflight_and_play(tmp_path, board, scripted_peer):
    config = _config(tmp_path, {**hostile_bot("crash"), "owner": "unknown"})
    with pytest.raises(ValueError, match="unapproved"):
        prepare(config, "untrusted")
    with pytest.raises(ValueError, match="unapproved"):
        play(**_job(replace(board, config=config)), peer=scripted_peer)


def test_stalling_cap_and_mandatory_draw(board):
    limits = replace(board.config.limits, max_seat_decisions_per_game=1)
    capped = replace(board, config=replace(board.config, limits=limits))
    with wire.SubprocessPeer(ONE_LAND) as peer:
        result = play(**_job(capped), peer=peer)
    assert (result.result, result.reason) == ("lost", "too many moves without progress")
    with wire.SubprocessPeer([sys.executable, str(BOT_HOSTILE), "crlf"]) as peer:
        result = play(**_job(capped, name="hostile"), peer=peer)
    assert (result.result, result.reason) == ("draw", "")


def test_unstarted_engine(board, scripted_peer):
    broken = replace(board, config=replace(board.config, engine_command=("no-such-test-engine",)))
    result = play(**_job(broken), peer=scripted_peer)
    assert (result.result, result.reason) == ("not played", "a problem on our side")
    assert not scripted_peer.sent


def test_child_uses_only_protocol_lines_on_its_pipes(tmp_path, board):
    job, result = tmp_path / "job", tmp_path / "result"
    kwargs = _job(board, 2)
    job.write_bytes(pickle.dumps(kwargs))
    with wire.SubprocessPeer(ONE_LAND) as peer:
        expected = play(**kwargs, peer=peer)
    with subprocess.Popen(ONE_LAND, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as bot:
        try:
            subprocess.run([sys.executable, "-m", "spellbench.practice.play", str(job), str(result)],
                           stdin=bot.stdout, stdout=bot.stdin, check=True, timeout=15)
        finally:
            bot.stdin.close()
            bot.wait(timeout=5)
    assert json.loads(result.read_bytes()) == asdict(expected)


@pytest.fixture
def absent_guest(board):
    """A game whose guest never answers while our own bot takes ``seconds`` to start: its session, and the game."""
    session = Session(Plan("one-land", "1.0.0", (("minimal", "Burn"),)), "192.0.2.1", Limits(poll_s=5))

    def guest():
        turn = {"kind": "wait"}
        while turn["kind"] == "wait":  # the child is still starting
            turn = session.exchange({"seq": 0, "answer": None}, 0)
        session.exchange({"seq": turn["seq"], "answer": None}, 0)

    def play_against(seconds):
        slow = ("import runpy, sys, time; time.sleep({1}); sys.argv[0] = r'{0}'; "
                "runpy.run_path(r'{0}', run_name='__main__')").format(MINIMAL_BOT, seconds)
        ours = replace(board.config.bots[1], name="minimal", version="1.0.0", type="subprocess", owner="spellbench",
                       command=(sys.executable, "-c", slow))
        slowly = replace(board, config=replace(board.config, bots=(board.config.bots[0], ours)))
        threading.Thread(target=guest, daemon=True).start()
        return Worker()(session, slowly, 1, "Burn", TEST_RUN_SECRET)

    return session, play_against


def test_a_guest_that_does_not_start_has_lost_although_our_bot_still_starts(absent_guest):
    """The guest is gone at once. Its loss counts, however long the other seat's start takes."""
    _, play_against = absent_guest
    result = play_against(3)
    assert (result.result, result.reason) == ("lost", "your bot stopped")


def test_a_session_that_ends_is_not_kept_until_its_game_is_judged(absent_guest, monkeypatch):
    session, play_against = absent_guest
    monkeypatch.setattr(practice_worker, "time", SimpleNamespace(
        monotonic=time.monotonic, sleep=lambda seconds: session.finish("cancelled")))
    with pytest.raises(Ended):
        play_against(60)


@pytest.mark.parametrize("seconds", [1, 60], ids=["judged while it is stopped", "never judged"])
def test_a_game_that_is_not_judged_in_time_is_our_problem(absent_guest, monkeypatch, seconds):
    """The worker waits no longer then. What the game still writes while it is being stopped counts for nothing."""
    _, play_against = absent_guest
    now = [0.0]
    monkeypatch.setattr(practice_worker, "time", SimpleNamespace(
        monotonic=lambda: now[0], sleep=lambda _: now.append(now.pop() + 3600)))
    result = play_against(seconds)
    assert (result.result, result.reason) == ("not played", "a problem on our side")


def test_child_exits_when_the_pipe_stays_open_without_an_answer(tmp_path, board):
    job, result = tmp_path / "job", tmp_path / "result"
    clocks = replace(board.config.time_control, game_start_ms=250)
    job.write_bytes(pickle.dumps(_job(replace(board, config=replace(board.config, time_control=clocks)))))
    with subprocess.Popen([sys.executable, "-m", "spellbench.practice.play", str(job), str(result)],
                          stdin=subprocess.PIPE, stdout=subprocess.DEVNULL) as child:
        child.stdin.write(wire.canonical_json_line({
            "response_type": "hello_ok", "protocol": "spellbench/v2", "request_id": "r-0",
            "bot": {"name": "one-land", "version": "1.0.0"},
        }))
        child.stdin.flush()
        try:
            assert child.wait(timeout=10) == 0
        finally:
            if child.poll() is None:
                child.kill()
    outcome = json.loads(result.read_bytes())
    assert (outcome["result"], outcome["reason"]) == ("lost", "no answer in time")


def test_stdio_framing_and_size_limit():
    output = io.BytesIO()
    peer = StdioPeer(io.BytesIO(b"ok\r\n" + b"x" * (256 * 1024 + 1)), output)
    peer.write_line(b"hello")
    assert output.getvalue() == b"hello\n"
    assert peer.read_line() == b"ok"
    with pytest.raises(LineTooLongError):
        peer.read_line()
    with pytest.raises(TransportError):
        peer.write_line(b"later")
    with pytest.raises(MalformedJsonError):
        StdioPeer(io.BytesIO(b"partial"), output).read_line()
    with pytest.raises(TransportError):
        StdioPeer(io.BytesIO(), output).read_line()


def test_stdio_notes_when_the_guests_line_came_in():
    before = time.monotonic_ns()
    peer = StdioPeer(io.BytesIO(b"ok\n"), io.BytesIO())
    assert peer.arrived_ns is None
    peer.read_line()
    assert before <= peer.arrived_ns <= time.monotonic_ns()


def test_stdio_reads_an_answer_that_came_in_while_the_host_stalled():
    """The guest answered in time. That the host looks only once the time is up is not the guest's fault."""
    here, guest = os.pipe()
    with open(here, "rb") as stdin, open(guest, "wb") as pipe:
        peer = StdioPeer(stdin, io.BytesIO())
        peer.set_timeout(60)
        peer.write_line(b"question")
        pipe.write(b"answer\n")
        pipe.flush()
        time.sleep(0.5)
        asked = time.monotonic_ns()
        peer.set_timeout(0)
        assert peer.read_line() == b"answer" and peer.arrived_ns < asked


def test_stdio_reports_any_failure_of_its_reading_thread():
    """A failure on our side must not look like a guest that gave no answer."""
    class Broken(io.BytesIO):
        def readline(self, limit=-1):
            raise MemoryError("no room for the line")

    peer = StdioPeer(Broken(), io.BytesIO())
    peer.set_timeout(5)
    with pytest.raises(MemoryError):
        peer.read_line()


def test_stdio_does_not_collect_the_lines_of_a_guest_that_never_stops_writing():
    """Otherwise the host reads them all as fast as it can, until it has no memory left."""
    class Endless(io.BytesIO):
        lines = 0

        def readline(self, size):
            self.lines += 1
            return b"more\n" if self.lines < 100_000 else b""

    guest = Endless()
    peer = StdioPeer(guest, io.BytesIO())
    peer.set_timeout(5)
    assert peer.read_line() == b"more"
    time.sleep(0.5)
    assert guest.lines <= 3                                   # one was read, one waits, and the thread holds one
    assert peer.read_line() == b"more"


@pytest.mark.parametrize("read", [True, False])
def test_stdio_timeout_abandons_a_blocked_pipe(read):
    release = threading.Event()

    class Blocked(io.BytesIO):
        late = [b"late\n"]

        def readline(self, size):
            release.wait(5)
            return self.late.pop() if self.late else b""

        def write(self, data):
            release.wait(5)
            return len(data)

    peer = StdioPeer(Blocked(), Blocked())
    peer.set_timeout(0.05)
    try:
        with pytest.raises(PeerTimeoutError):
            if read:
                peer.read_line()
            else:
                peer.write_line(b"hello")
        with pytest.raises(TransportError):
            peer.read_line()
    finally:
        release.set()
