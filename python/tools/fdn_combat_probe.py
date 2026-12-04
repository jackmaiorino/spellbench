"""Record, query and score the unrated FDN v1 combat probe.

Run record and query on the authorized run host under its compute guard.
Use a fresh output directory for each corpus and each declared query run.
All outputs go outside the benchmark and snapshot stores.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import ExitStack, suppress
from dataclasses import dataclass, replace
from functools import partial
import gzip
import hashlib
from io import BytesIO
from itertools import combinations
import json
import os
import shutil
import signal
import sys
from pathlib import Path
from threading import Event
from time import monotonic_ns, sleep

from spellbench import wire
from spellbench.agent_messages import AgentTerminal, Clock, choose_payload, game_over_payload
from spellbench.arena import engine_records
from spellbench.arena.config import CONFIG_SCHEMA, BotSpec, TournamentConfig, TournamentError, _bot_spec_from_json
from spellbench.arena.drivers import BuiltinDriver, SubprocessDriver, bot_environment
from spellbench.arena.executor import execute
from spellbench.arena.ratings import _SplitMix64, _unbiased_index
from spellbench.arena.recorded_replay import _checked
from spellbench.arena.schedule import EnginePin, GameContext, game_setup, preflight
from spellbench.conformance import _engine_exchanges
from spellbench.errors import EngineError, SpellbenchError
from spellbench.host.agent_process import AgentProcess
from spellbench.host.engine_process import EngineProcess
from spellbench.host.game import GameResult, _invalid_answer, play_game
from spellbench.host.seat import SeatFailure
from spellbench.host.validator import LiveValidator
from spellbench.messages import Decision, ResetRequest, Selection, Terminal
from spellbench.run_secret import RunSecret
from xmage_neural_game_check import CapturePeer
from xmage_release_assets import is_link


ROOT = Path(__file__).resolve().parents[2]
SOURCE_BOARD = ROOT / "benchmarks/fdn-draftzero-v1/benchmark.json"
ENGINE_MANIFEST = "3b54f3f66cbb135b55dcc19cac5d310447ca78017d1309db05a4d530030c9d93"
OVERLAY_MANIFEST = "28be0895824cb39ef4da844229565ff8a9eab193dfcd7fd9e1ddece44469ad68"
CARD_DATABASE = "fcdba7e7e5a0875d70380d8d99a5e776fe1eead630ef2a4d6c3340f9378919e3"
ENGINE_OPTIONS = frozenset({
    "--java", "--build", "--db", "--db-file", "--work", "--manifest", "--manifest-sha256",
    "--stack-text", "--overlay-manifest", "--overlay-build-sha256",
})
ATTACK, BLOCK = KINDS = ("declare_attack", "declare_block")
SEATS = ("p0", "p1")
QUOTA, OVERFLOW_PAIRS, WORKERS = 8, 8, 4
HEURISTIC = BotSpec(name="heuristic", version="2.0.0", type="builtin")
UNIFORM = BotSpec(name="uniform", version="2.0.0", type="builtin", seed=11)
MCTS = "kit-mcts"
BASELINE = HEURISTIC.name
VERSIONS = {
    "kit-mad-k": "0.3.0+a49c05ddab71",
    MCTS: "0.3.0+068718d79078",
    **{f"xmage-mad7-fair-s{i}": f"0.3.0+{suffix}" for i, suffix in enumerate((
        "f1d46b1befaf", "bd1013c8bc4c", "022b50927f6d", "5ec0ec9dcef4",
        "f19e6ba99616", "72bfa97a5715", "781a9dd6f9b7",
    ), 4)},
}
ROSTER = (BASELINE, *sorted(VERSIONS))
PROBE_CLOCK = Clock(remaining_ms=3_600_000, max_decision_ms=600_000)
MIN_DISTANCE = 39
REFUSAL = "XMage kit launch refused"


class ReplayMismatch(ValueError):
    """The fresh engine failed to reproduce the recorded original prefix."""


class RunnerRefusal(ValueError):
    """The launcher refused runtime setup for a matched probe session."""


class QueryCancelled(Exception):
    """A parallel probe session stopped after another session failed."""


def read_json(path):
    return wire.strict_json_loads(Path(path).read_bytes())


def canonical_sha(message):
    return hashlib.sha256(wire.canonical_json_dumps(message)).hexdigest()


def artifact_directory(path):
    path = engine_records.plain_path(path.absolute()).resolve()
    if {part.casefold() for part in path.parts} & {"benchmarks", "snapshots"}:
        raise ValueError("probe outputs must be outside benchmarks/ and snapshots/")
    return path


def option_values(command, option, count=1):
    """Read exactly one option followed by the required non-option operands."""
    if command.count(option) != 1:
        return ()
    start = command.index(option) + 1
    values = tuple(command[start:start + count])
    return values if len(values) == count and all(v and not v.startswith("-") for v in values) else ()


def record_config(command, out):
    """Use the panel's declared mirrors and clock with the reviewed verified-entry pins."""
    if (not isinstance(command, list) or len(command) < 2 or not all(isinstance(v, str) for v in command)
            or Path(command[1]).resolve() != ROOT / "python/tools/xmage_verified_entry.py"
            or any(v.startswith("--") and v not in ENGINE_OPTIONS for v in command[2:])
            or "--stack-text" not in command
            or not option_values(command, "--work")
            or option_values(command, "--db-file", 2)[1:] != (CARD_DATABASE,)
            or any(option_values(command, flag) != (pin,)
                   for flag, pin in (("--manifest-sha256", ENGINE_MANIFEST),
                                     ("--overlay-build-sha256", OVERLAY_MANIFEST)))):
        raise ValueError("record requires the verified XMage entry and the frozen panel build pins")
    board = read_json(SOURCE_BOARD)
    return TournamentConfig.from_json({
        "schema": CONFIG_SCHEMA,
        "tournament_dir": str(out),
        "format": board["format"],
        "deck_pool": [{"catalog_id": deck} for deck in board["deck_pool"]],
        "engine": {"command": command},
        "bots": [bot.to_json() for bot in (HEURISTIC, UNIFORM)],
        "pairs_per_matchup": len(board["deck_pool"]) * 4,
        "stats_seed": 0,
        "rules": {"opponent_decklist": "visible"},
        "time_control": board["time_control"],
        "resources": {"cpus": 1, "memory_mb": 4096, "gpu": False, "engine_cpus": 1},
        "rating_anchor": "uniform",
        "workers": WORKERS,
    })


def source_pair(deck_index, pair, deck, secret):
    """Both seat slots, with independently domain-separated game and agent seeds."""
    contexts = []
    for slot in range(2):
        index = (deck_index * 8 + pair * 2 + slot if pair < 4
                 else 128 + (pair - 4) * 32 + deck_index * 2 + slot)
        bots = ((HEURISTIC, HEURISTIC) if pair == 3 else
                (HEURISTIC, UNIFORM) if slot == 0 else (UNIFORM, HEURISTIC))
        contexts.append(GameContext(index, secret.game_id(index), 0, pair, slot,
                                    tuple(zip(SEATS, bots)), (deck, deck)))
    return contexts


def combat_pair(semantic):
    """The pair contributed by a validated declaration semantic, or None on a decline."""
    if semantic["kind"] == ATTACK:
        defender = semantic["defender"]
        if defender is None:
            return None
        target = ("player", defender["player"]) if "player" in defender else (
            "object", defender["object"]["object_id"])
        return semantic["attacker"]["object_id"], target
    attacker = semantic["attacker"]
    if attacker is None:
        return None
    return semantic["blocker"]["object_id"], attacker["object_id"]


def combat_kind(sd):
    return sd["candidates"][0]["semantic"]["kind"]


def projection(deck_id, sd):
    """Only the frozen board features enter the diversity key."""
    def ordered(values):
        return sorted(values, key=wire.canonical_json_dumps)

    def board(player):
        rows = []
        for obj in player["battlefield"]:
            permanent = obj["permanent"]
            stats = obj["characteristics"]
            rows.append([obj["card_name"], permanent["tapped"], permanent["summoning_sick"],
                         permanent["attacking"], stats["power"], stats["toughness"],
                         ordered(stats["keywords"] or []),
                         [[name, count] for name, count in sorted(permanent["counters"].items())],
                         permanent["damage"], obj["token"]])
        return ordered(rows)

    obs = sd["observation"]
    seat = sd["acting_seat"]
    players = {player["seat"]: player for player in obs["players"]}
    own, other = players[seat], players[SEATS[1 - SEATS.index(seat)]]
    return canonical_sha([deck_id, combat_kind(sd), seat == obs["active_seat"],
                          own["life"], other["life"], board(own), board(other),
                          ordered([card["card_name"] for card in own["hand"]]), other["hand_count"]])


@dataclass(frozen=True)
class CombatGroup:
    first_step: int
    decisions: tuple[dict, ...]
    selections: tuple[Selection, ...]

    @property
    def entry(self):
        return self.decisions[0]["seat_decision"]

    @property
    def pairs(self):
        return frozenset(pair for pick in self.selections if (pair := combat_pair(pick.semantic_echo)) is not None)

    def witness_slot(self):
        """None means there is no fork; -1 means the single-slot proof suffices."""
        source = "attacker" if combat_kind(self.entry) == ATTACK else "blocker"
        creatures = [pick.semantic_echo[source]["object_id"] for pick in self.selections]
        counts = Counter(creatures)
        branching = [i for i, decision in enumerate(self.decisions)
                     if len(decision["seat_decision"]["candidates"]) >= 2]
        if any(counts[creatures[i]] == 1 for i in branching):
            return -1
        return branching[0] if branching else None


def original_groups(exchanges):
    """Yield the natural game's complete combat groups in engine step order."""
    step = 0
    while step + 2 < len(exchanges) and (response := exchanges[1 + step][3])["response_type"] == "decision":
        sd = response["seat_decision"]
        if combat_kind(sd) not in KINDS:
            step += 1
            continue
        count = sd["group"]["substep_count"]
        if step + count + 1 >= len(exchanges):
            break
        yield CombatGroup(
            step,
            tuple(exchanges[1 + i][3] for i in range(step, step + count)),
            tuple(Selection.from_json(exchanges[2 + i][1]["selection"]) for i in range(step, step + count)),
        )
        step += count


class PrefixReplay:
    """Replay the recorded exchanges, validating originals before any fork."""

    def __init__(self, engine, exchanges, clock):
        self.engine, self.exchanges = engine, exchanges
        hello = engine.hello()
        if canonical_sha(engine.last_response) != canonical_sha(exchanges[0][3]):
            raise ReplayMismatch("engine hello differs from the original transcript")
        reset = ResetRequest.from_json(exchanges[1][1])
        if engine.next_request_id() != reset.request_id:
            raise ReplayMismatch("recorded reset request is out of sequence")
        self.validator = LiveValidator(hello, reset.rules, max_decisions=reset.max_decisions,
                                       max_steps=reset.max_steps)
        engine.set_timeout(clock.engine_step_ms / 1000)
        self.response = engine.reset(reset)

    def original(self, step):
        if (not isinstance(self.response, Decision)
                or canonical_sha(self.engine.last_response) != canonical_sha(self.exchanges[1 + step][3])):
            raise ReplayMismatch(f"original engine decision changed at step {step}")
        return self.validator.check(self.response)

    def take_recorded(self, step, sd):
        selection = Selection.from_json(self.exchanges[step + 2][1]["selection"])
        candidate = sd["candidates"][selection.candidate_id]
        if canonical_sha(selection.semantic_echo) != canonical_sha(candidate["semantic"]):
            raise ReplayMismatch(f"recorded semantic echo differs at step {step}")
        self.take(sd, selection.candidate_id)

    def take(self, sd, candidate_id):
        self.validator.answered(sd, candidate_id)
        self.response = self.engine.step(candidate_id=candidate_id,
                                         semantic=sd["candidates"][candidate_id]["semantic"])


def explicit_witness(config, exchanges, group, fork, work):
    """Try exactly the prescribed alternate completion in a fresh engine."""
    command = engine_records.work_command(config.engine_command, work)
    with ExitStack() as stack:
        stack.callback(ensure_engine_cleanup, work)
        engine = stack.enter_context(EngineProcess(command, timeout_s=config.time_control.startup_ms / 1000))
        replay = PrefixReplay(engine, exchanges, config.time_control)
        fork_step = group.first_step + fork
        for step in range(fork_step):
            replay.take_recorded(step, replay.original(step))
        sd = replay.original(fork_step)
        original = group.pairs
        pairs = {pair for pick in group.selections[:fork]
                 if (pair := combat_pair(pick.semantic_echo)) is not None}
        for index in range(fork, len(group.decisions)):
            choices = sd["candidates"]
            if index == fork:
                chosen = min(c["candidate_id"] for c in choices
                             if c["candidate_id"] != group.selections[fork].candidate_id)
            else:
                chosen = min(choices, key=lambda c: (combat_pair(c["semantic"]) in original,
                                                     c["candidate_id"]))["candidate_id"]
            pair = combat_pair(choices[chosen]["semantic"])
            if pair is not None:
                pairs.add(pair)
            try:
                replay.take(sd, chosen)
            except EngineError as error:
                if error.code in {"candidate_id_out_of_range", "semantic_echo_mismatch"}:
                    return False
                raise
            if isinstance(replay.response, Terminal):
                replay.validator.check_terminal(replay.response)
                return (index == len(group.decisions) - 1
                        and replay.response.result.classification == "natural" and pairs != original)
            if index + 1 < len(group.decisions):
                sd = replay.validator.check(replay.response)
                if (sd["group"]["group_id"] != group.entry["group"]["group_id"]
                        or sd["acting_seat"] != group.entry["acting_seat"]
                        or combat_kind(sd) != combat_kind(group.entry)
                        or sd["group"]["substep_index"] != index + 1):
                    return False
        return pairs != original


def ensure_engine_cleanup(work):
    if work.is_dir():
        if any(work.iterdir()):
            raise ValueError(f"private engine working database remains at {work}")
        work.rmdir()


def remove_failed_agent_work(work, session):
    work = engine_records.plain_path(work)
    if not work.exists():
        return
    if work.resolve() != session.resolve() / "agent-work":
        raise ValueError("failed candidate work is outside its owned session")
    for directory, dirs, files in os.walk(work, followlinks=False):
        if any(is_link(Path(directory) / name) for name in dirs + files):
            raise ValueError("failed candidate work contains a link")
    shutil.rmtree(work)


class DeckSelection:
    """Select a lower median per seat, updating the deck's seen keys after each pick."""

    def __init__(self):
        self.counts = Counter()
        self.seen = set()

    @property
    def full(self):
        return all(self.counts[kind] == QUOTA for kind in KINDS)

    def choose(self, groups, deck_id, pair, eligible):
        by_seat = defaultdict(list)
        for group in groups:
            by_seat[group.entry["acting_seat"], combat_kind(group.entry)].append(group)
        for seat_index, kinds in ((pair % 2, KINDS), (1 - pair % 2, KINDS[::-1])):
            seat = SEATS[seat_index]
            for kind in kinds:
                if self.counts[kind] == QUOTA:
                    continue
                options = []
                for group in by_seat[seat, kind]:
                    key = projection(deck_id, group.entry)
                    if key not in self.seen and eligible(group):
                        options.append((group, key))
                if options:
                    group, key = options[(len(options) - 1) // 2]
                    self.seen.add(key)
                    self.counts[kind] += 1
                    yield group, key
                    break


class SourceDriver(BuiltinDriver):
    def start(self, game_start, *, timeout_s):
        self.game_start = game_start
        super().start(game_start, timeout_s=timeout_s)


@dataclass(frozen=True)
class SourceGame:
    result: GameResult
    starts: dict
    transcript: Path

    @property
    def violation(self):
        return self.result.violation


def record_game(context, *, config, setup, secret, out):
    work = out / str(context.game_index)
    work.mkdir()
    transcript = work / "engine.jsonl"
    command = engine_records.work_command(config.engine_command, work / "engine-work")
    seats = {seat: SourceDriver(spec) for seat, spec in context.seat_specs}
    with ExitStack() as stack:
        stack.callback(ensure_engine_cleanup, work / "engine-work")
        stream = stack.enter_context(transcript.open("xb"))
        peer = wire.SubprocessPeer(command, timeout_s=config.time_control.startup_ms / 1000)
        engine = stack.enter_context(EngineProcess(peer=CapturePeer(peer, stream)))
        for driver in seats.values():
            stack.callback(driver.close)
        hello = engine.hello()
        if hello.engine != setup.engine or hello.profile != setup.profile:
            raise ReplayMismatch("source game engine identity or profile differs from preflight")
        result = play_game(game_setup(config, setup, context, secret), engine=engine, seats=seats)
    starts = {seat: driver.game_start for seat, driver in seats.items() if hasattr(driver, "game_start")}
    compressed = transcript.with_suffix(".jsonl.gz")
    with transcript.open("rb") as source, compressed.open("xb") as target:
        with gzip.GzipFile(filename="", fileobj=target, mode="wb", mtime=0) as zipper:
            shutil.copyfileobj(source, zipper)
        target.flush()
        os.fsync(target.fileno())
    transcript.unlink()
    return SourceGame(result, starts, compressed)


def record_corpus(config, secret, out, *, plan_sha256):
    out = artifact_directory(out)
    out.mkdir(parents=True, exist_ok=False)
    # Preflight must also use work owned by the caller's output directory.
    preflight_config = replace(config, engine_command=tuple(engine_records.work_command(
        config.engine_command, out / "preflight-work")))
    try:
        setup = preflight(preflight_config, secret, pin=EnginePin())
    finally:
        ensure_engine_cleanup(out / "preflight-work")
    play = partial(record_game, config=config, setup=setup, secret=secret, out=out)
    records, groups = {}, []
    decks = config.deck_pool
    assert decks is not None and len(decks) == 16
    selections = [DeckSelection() for _ in decks]

    def collect(entries):
        results = execute([context for _, context in entries], play, workers=config.workers,
                          stop_on_violation=False, submission_window=config.workers)
        if results.error is not None:
            raise results.error
        for (deck_index, context), game in zip(entries, results.outcomes, strict=True):
            selection = selections[deck_index]
            index = context.game_index
            catalog = context.decks[0]
            if game.result.classification == "natural" and game.violation is None and not selection.full:
                raw = game.transcript.with_suffix("")
                try:
                    with gzip.open(game.transcript, "rb") as source, raw.open("xb") as target:
                        shutil.copyfileobj(source, target)
                    exchanges = _engine_exchanges(raw)
                finally:
                    raw.unlink(missing_ok=True)

                def eligible(group):
                    fork = group.witness_slot()
                    if fork is None:
                        return False
                    return fork == -1 or explicit_witness(
                        config, exchanges, group, fork,
                        game.transcript.parent / f"witness-{group.first_step}",
                    )

                for group, key in selection.choose(original_groups(exchanges), setup.decks[catalog].deck_id,
                                                   context.pair_index, eligible):
                    entry = group.entry
                    groups.append({"game_index": index, "deck_index": deck_index, "kind": combat_kind(entry),
                                   "seat": entry["acting_seat"], "group_id": entry["group"]["group_id"],
                                   "first_step": group.first_step, "group_entry_sha256": canonical_sha(group.decisions[0]),
                                   "projection_sha256": key})
            records[str(index)] = {"transcript": game.transcript.relative_to(out).as_posix(),
                                   "sha256": engine_records.sha(game.transcript), "starts": game.starts,
                                   "classification": game.result.classification, "violation": game.violation}

    collect([(d, context) for d, deck in enumerate(decks) for pair in range(4)
             for context in source_pair(d, pair, deck, secret)])
    for d, deck in enumerate(decks):
        for q in range(OVERFLOW_PAIRS):
            if selections[d].full:
                break
            collect([(d, context) for context in source_pair(d, 4 + q, deck, secret)])
        if not selections[d].full:
            detail = {kind: selections[d].counts[kind] for kind in KINDS}
            engine_records.put(out / "INCOMPLETE.json", {"deck": deck.catalog_id, "counts": detail,
                                                        "plan_sha256": plan_sha256,
                                                        "probe_secret": secret.hex(), "records": records})
            raise ValueError(f"incomplete probe corpus after {OVERFLOW_PAIRS} overflow pairs: {deck.catalog_id} {detail}")
    manifest = out / "PROBE-SET.json"
    engine_records.put(manifest, {"schema": "spellbench-fdn-combat-probe/v1", "probe_secret": secret.hex(),
                                  "plan_sha256": plan_sha256,
                                  "engine": setup.engine.to_json(), "decks": [d.catalog_id for d in decks],
                                  "records": records, "groups": groups})
    return engine_records.sha(manifest)


def read_corpus(path, checksum):
    corpus = wire.strict_json_loads(_checked(path, checksum))
    decks = read_json(SOURCE_BOARD)["deck_pool"]
    groups = corpus["groups"]
    if (corpus["schema"] != "spellbench-fdn-combat-probe/v1" or corpus["decks"] != decks
            or Counter((g["deck_index"], g["kind"]) for g in groups)
            != {(d, kind): QUOTA for d in range(len(decks)) for kind in KINDS}
            or len({(g["game_index"], g["seat"]) for g in groups}) != len(groups)
            or len({(g["deck_index"], g["projection_sha256"]) for g in groups}) != len(groups)):
        raise ValueError("probe corpus differs from the frozen deck, group or deduplication contract")
    return corpus


def read_transcript(corpus_dir, record, directory):
    compressed = corpus_dir / record["transcript"]
    if not compressed.resolve().is_relative_to(corpus_dir.resolve()):
        raise ValueError("recorded transcript is outside the corpus")
    raw = directory / "engine.jsonl"
    try:
        try:
            pinned_bytes = _checked(compressed, record["sha256"])
        except ValueError as error:
            raise ReplayMismatch("compressed transcript differs from the frozen corpus") from error
        with gzip.GzipFile(fileobj=BytesIO(pinned_bytes), mode="rb") as source, raw.open("xb") as target:
            shutil.copyfileobj(source, target)
        return _engine_exchanges(raw)
    finally:
        raw.unlink(missing_ok=True)


class ProbeAgent(AgentProcess):
    """Keep the wire extension the ordinary Choice intentionally discards."""

    def _exchange(self, *args, **kwargs):
        request_id, response = super()._exchange(*args, **kwargs)
        tag = response.get("x_kit")
        self.wire_tag = tag.get("tag") if isinstance(tag, dict) else None
        return request_id, response


def start_probe_agent(command, timeout_s, env):
    if os.name != "nt":
        return ProbeAgent(command, startup_timeout_s=timeout_s, env=env), None

    import host_slots_v1 as win

    job = win._CreateJobObjectW(None, None)
    if not job:
        raise win.ctypes.WinError(win.ctypes.get_last_error())
    try:
        info = win.JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = win.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not win._SetInformationJobObject(job, win.JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                                            win.ctypes.byref(info), win.ctypes.sizeof(info)):
            raise win.ctypes.WinError(win.ctypes.get_last_error())
        # Start a gate using the base interpreter. No launcher descendants can
        # start before the gate is assigned to the per-session job.
        gate = "import os, subprocess, sys; sys.exit(subprocess.call(sys.argv[1:]) if os.read(0, 1) else 2)"
        argv = [sys._base_executable, "-E", "-s", "-c", gate, *command]
        peer = wire.SubprocessPeer(argv, timeout_s=timeout_s, env=env)
        try:
            if not win._AssignProcessToJobObject(job, int(peer._proc._handle)):
                raise win.ctypes.WinError(win.ctypes.get_last_error())
            peer._proc.stdin.write(b" ")
            peer._proc.stdin.flush()
        except BaseException:
            peer.close()
            raise
    except BaseException:
        win._CloseHandle(job)
        raise
    return ProbeAgent(peer=peer, startup_timeout_s=timeout_s), job


def confirm_agent_tree_exit(peer, job):
    confirm_exit(peer)
    if job is not None:
        import host_slots_v1 as win

        def members():
            return bool(win._job_members(job))

        if members() and not win._TerminateJobObject(job, 1):
            raise win.ctypes.WinError(win.ctypes.get_last_error())
    else:
        def members():
            try:
                os.killpg(peer._proc.pid, 0)
            except ProcessLookupError:
                return False
            return True

        if members():
            with suppress(ProcessLookupError):
                os.killpg(peer._proc.pid, signal.SIGKILL)
    deadline = monotonic_ns() + 5_000_000_000
    while members():
        if monotonic_ns() >= deadline:
            raise ValueError("probe candidate process tree did not exit after cleanup")
        sleep(0.05)
    for reader in (peer._stdout_thread, peer._stderr_thread):
        reader.join(timeout=1)
        if reader.is_alive():
            raise ValueError("probe candidate process pipes did not close after cleanup")


def confirm_exit(peer):
    if peer._proc.poll() is None:
        raise ValueError("probe session process did not exit after cleanup")


def front_evidence(root, game_id, seat, seat_steps, process_stderr):
    """Return watchdog evidence from the one Front session matching this game and seat."""
    if REFUSAL in process_stderr:
        raise RunnerRefusal(f"kit runtime setup refused for {game_id} {seat}")
    matched = []
    legacy = root / f"{game_id}-{seat}.jsonl"
    for path in [legacy, *sorted(root.glob("*/front.jsonl"))]:
        try:
            lines = path.read_bytes().splitlines()
        except OSError:
            continue
        malformed = False
        rows = []
        for line in lines:
            try:
                row = json.loads(line)
            except ValueError:
                malformed = True
                continue
            if isinstance(row, dict):
                rows.append(row)
            else:
                malformed = True
        starts = [row for row in rows if row.get("event") == "game_start"]
        if len(starts) == 1 and (starts[0].get("game_id"), starts[0].get("seat")) == (game_id, seat):
            matched.append((path, rows, malformed))

    markers = set(root.rglob("runner-refusal-*.json"))
    stderr_paths = set(root.rglob("runner-stderr.log"))
    stderr_signals, unreadable = set(), set()
    for path in stderr_paths:
        try:
            if REFUSAL in path.read_text(encoding="utf-8", errors="replace"):
                stderr_signals.add(path)
        except OSError:
            unreadable.add(path)
    if len(matched) != 1:
        return None
    path, rows, malformed = matched[0]
    if any(path.parent == signal_path.parent for signal_path in markers | stderr_signals):
        # The marker's existence is the refusal signal, including partial/unreadable JSON.
        raise RunnerRefusal(f"kit runtime setup refused for {game_id} {seat}")
    if malformed or markers or stderr_signals or unreadable:
        return None
    if path != legacy and path.with_name("runner-stderr.log") not in stderr_paths:
        return None
    joined = [row for row in rows if row.get("event") == "decision" and row.get("game_id") == game_id
              and type(row.get("seat_step")) is int and row["seat_step"] in seat_steps]
    if Counter(row["seat_step"] for row in joined) != Counter(seat_steps):
        return None
    return dict(Counter(row["cap"] for row in joined if isinstance(row.get("cap"), str) and row["cap"]))


def probe_choice(driver, game_id, sd):
    # The original decision and any synthetic history must never alias a bot's input.
    payload = choose_payload(game_id=game_id, seat_decision=sd, clock=PROBE_CLOCK)
    started = monotonic_ns()
    choice = driver.choose(wire.strict_json_loads(wire.canonical_json_dumps(payload)),
                           timeout_s=PROBE_CLOCK.max_decision_ms / 1000)
    if monotonic_ns() - started > PROBE_CLOCK.max_decision_ms * 1_000_000:
        raise SeatFailure("timeout", "answer exceeded the fixed probe clock")
    if (detail := _invalid_answer(sd, choice)) is not None:
        raise SeatFailure("invalid_selection", detail)
    return choice.candidate_id


def query_session(config, bot, group, record, corpus_dir, session, cancelled):
    session.mkdir()
    evidence, work = session / "evidence", session / "agent-work"
    exchanges = read_transcript(corpus_dir, record, session)
    start = record["starts"][group["seat"]]
    game_id = start["game_id"]
    tc = config.time_control
    capture = None
    job = None
    searched_at = []
    tags, pairs, timings = Counter(), set(), []
    begun = monotonic_ns()

    def agent_factory():
        nonlocal capture, job
        command = engine_records.work_command(bot.command, work)
        capture, job = start_probe_agent(command, tc.startup_ms / 1000,
                                         {**bot_environment(), "KIT_LOG_DIR": str(evidence)})
        return capture

    driver = (BuiltinDriver(bot) if bot.type == "builtin" else
              SubprocessDriver(bot, startup_ms=tc.startup_ms, agent_factory=agent_factory))
    command = engine_records.work_command(config.engine_command, session / "engine-work")
    failure = None
    closed = False
    with ExitStack() as stack:
        def close_agent():
            nonlocal closed
            if closed:
                return
            closed = True
            try:
                driver.close()
                if capture is not None:
                    confirm_agent_tree_exit(capture._peer, job)
            finally:
                if job is not None:
                    import host_slots_v1 as win
                    win._CloseHandle(job)

        stack.callback(ensure_engine_cleanup, session / "engine-work")
        if bot.type == "subprocess":
            evidence.mkdir()
        stack.callback(close_agent)
        with ThreadPoolExecutor(max_workers=1) as starter:
            pending = starter.submit(driver.start, start, timeout_s=tc.game_start_ms / 1000)
            try:
                peer = wire.SubprocessPeer(command, timeout_s=tc.startup_ms / 1000)
                stack.callback(confirm_exit, peer)
                engine = stack.enter_context(EngineProcess(peer=peer))
                replay = PrefixReplay(engine, exchanges, tc)
            except SpellbenchError as error:
                raise ReplayMismatch(f"original engine reset failed for {game_id}") from error
            try:
                pending.result()
            except SeatFailure as error:
                failure = error

        final_prefix_step = group["first_step"]
        sent = 0
        # Keep verifying originals after a seat error, so an unverifiable entry
        # can never be reported as a fault of the candidate.
        for step in range(final_prefix_step + 1):
            if cancelled.is_set():
                raise QueryCancelled()
            try:
                sd = replay.original(step)
                if step == final_prefix_step:
                    if (canonical_sha(engine.last_response) != group["group_entry_sha256"]
                            or sd["acting_seat"] != group["seat"] or combat_kind(sd) != group["kind"]
                            or sd["group"]["group_id"] != group["group_id"] or sd["group"]["substep_index"] != 0):
                        raise ReplayMismatch(f"probe group entry differs for {game_id}, step {step}")
                    break
                if failure is None and sd["acting_seat"] == group["seat"]:
                    choice_id = exchanges[step + 2][1]["selection"]["candidate_id"]
                    singleton = {**sd, "candidates": [{**sd["candidates"][choice_id], "candidate_id": 0}]}
                    try:
                        probe_choice(driver, game_id, singleton)
                        sent += 1
                    except SeatFailure as error:
                        failure = error
                replay.take_recorded(step, sd)
            except SpellbenchError as error:
                raise ReplayMismatch(f"original engine decision or selection failed for {game_id}, step {step}") from error

        if failure is None:
            count = sd["group"]["substep_count"]
            for index in range(count):
                if cancelled.is_set():
                    raise QueryCancelled()
                if index:
                    if not isinstance(replay.response, Decision):
                        raise ValueError(f"engine ended during live combat group for {game_id}")
                    sd = replay.validator.check(replay.response)
                    if (combat_kind(sd) != group["kind"] or sd["acting_seat"] != group["seat"]
                            or sd["group"] != {"group_id": group["group_id"], "substep_index": index,
                                               "substep_count": count}):
                        raise ValueError(f"engine changed live combat group for {game_id}")
                started = monotonic_ns()
                try:
                    chosen = probe_choice(driver, game_id, sd)
                except SeatFailure as error:
                    failure = error
                    break
                timings.append((monotonic_ns() - started) // 1_000_000)
                searched_at.append(sd["seat_step"])
                if capture is not None and capture.wire_tag in ("wrapper", "cap"):
                    tags[capture.wire_tag] += 1
                pair = combat_pair(sd["candidates"][chosen]["semantic"])
                if pair is not None:
                    pairs.add(pair)
                replay.take(sd, chosen)
                sent += 1

        if failure is None:
            if isinstance(replay.response, Terminal):
                replay.validator.check_terminal(replay.response)
                if replay.response.result.classification != "natural":
                    raise ValueError(f"engine halted or truncated at the end of live combat for {game_id}")
            payload = game_over_payload(game_id=game_id, terminal=AgentTerminal(
                "halted", "halted", None, "fdn_probe_complete", sent))
            try:
                driver.game_over(payload, timeout_s=tc.game_start_ms / 1000)
            except SeatFailure as error:
                failure = error
        close_agent()
        watchdog = None if bot.type == "builtin" else front_evidence(
            evidence, game_id, group["seat"], searched_at, "" if capture is None else capture.stderr_text())
        if bot.type == "subprocess":
            if failure is None:
                ensure_engine_cleanup(work)
            elif capture is not None:
                remove_failed_agent_work(work, session)
    status = "seat_failure" if failure else "ok"
    if bot.type == "subprocess" and watchdog is None:
        status = "incomplete_evidence"
    return {"status": status, "failure": failure.cause if failure else None,
            "pairs": sorted(pairs) if failure is None else None,
            "wire_tags": dict(tags), "watchdog": watchdog,
            "decision_ms": timings, "wall_ms": (monotonic_ns() - begun) // 1_000_000}


def require_valid_run(out):
    if (out / "INVALID.json").exists():
        raise ValueError("probe run is invalid; start a newly declared run against the frozen corpus")


def query(config, bot, corpus, corpus_path, out, *, pins):
    """Run one candidate across the frozen corpus, with up to four sessions live."""
    out.mkdir(exist_ok=True, parents=True)
    require_valid_run(out)
    lock = out / "QUERY.lock"
    with lock.open("x"):
        pass
    try:
        return query_locked(config, bot, corpus, corpus_path, out, pins=pins)
    finally:
        lock.unlink()


def query_locked(config, bot, corpus, corpus_path, out, *, pins):
    require_valid_run(out)
    answers = engine_records.plain_path(out / "answers")
    answers.mkdir(exist_ok=True)
    directory = engine_records.plain_path(out / "sessions" / bot.name)
    directory.mkdir(parents=True, exist_ok=False)
    cancelled = Event()
    indexed = iter(enumerate(corpus["groups"]))
    rows = {}
    failed_group = None
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        pending = {}

        def submit():
            item = next(indexed, None)
            if item is not None:
                index, group = item
                record = corpus["records"][str(group["game_index"])]
                future = pool.submit(query_session, config, bot, group, record, corpus_path.parent,
                                     directory / str(index), cancelled)
                pending[future] = index

        for _ in range(WORKERS):
            submit()
        try:
            while pending:
                completed, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in completed:
                    index = pending.pop(future)
                    try:
                        row = future.result()
                    except Exception:
                        failed_group = index
                        raise
                    rows[index] = {**row, **pins, "group_index": index, "bot": bot.name}
                for _ in completed:
                    submit()
        except BaseException as error:
            cancelled.set()
            for future in pending:
                future.cancel()
            engine_records.put(out / "INVALID.json", {**pins, "bot": bot.name,
                                                      "group_index": failed_group,
                                                      "error": f"{type(error).__name__}: {error}"})
            raise

    path = answers / f"{bot.name}.jsonl"
    with path.open("xb") as handle:
        for index in range(len(rows)):
            # Pair tuples are stored as JSON arrays; read-time comparison is set-based.
            handle.write((json.dumps(rows[index], sort_keys=True) + "\n").encode("utf-8"))
        handle.flush()
        os.fsync(handle.fileno())
    engine_records.put(path.with_suffix(".json"), {**pins, "sha256": engine_records.sha(path), "bot": bot.name})
    return sum(row["status"] == "incomplete_evidence" for row in rows.values())


def read_answers(out, corpus, pins):
    require_valid_run(out)
    if (out / "QUERY.lock").exists():
        raise ValueError("probe query is still active")
    answers = {}
    for bot in ROSTER:
        path = out / "answers" / f"{bot}.jsonl"
        receipt = read_json(path.with_suffix(".json"))
        binding = {**pins, "bot": bot}
        if any(receipt.get(key) != value for key, value in binding.items()):
            raise ValueError(f"{bot} answer receipt has a different corpus or query plan pin")
        rows = [wire.strict_json_loads(line) for line in _checked(path, receipt["sha256"]).splitlines()]
        if (len(rows) != len(corpus["groups"])
                or any(row["group_index"] != i or any(row.get(key) != val for key, val in binding.items())
                       for i, row in enumerate(rows))):
            raise ValueError(f"{bot} answers do not cover the frozen corpus")
        if any(row["status"] not in ("ok", "seat_failure") for row in rows):
            raise ValueError(f"{bot} has incomplete or invalid session evidence; scoring held")
        answers[bot] = rows
    if any(row["status"] != "ok" for row in answers[BASELINE]):
        raise ValueError("heuristic has no complete verified answer set; scoring held")
    return answers


def disagreement(groups, left, right, bootstrap_seed, replicates):
    """Return exact counts and percentile bootstrap endpoints over the 16 decks."""
    deck_counts = [0] * 16
    counts = Counter()
    for group, a, b in zip(groups, left, right, strict=True):
        # Canonical bytes normalize array shape while membership ignores order
        # and duplicates, including reversed slots for one multi-block creature.
        if ({wire.canonical_json_dumps(pair) for pair in a}
                != {wire.canonical_json_dumps(pair) for pair in b}):
            counts[group["kind"]] += 1
            deck_counts[group["deck_index"]] += 1
    rng = _SplitMix64(bootstrap_seed)
    samples = sorted(sum(deck_counts[_unbiased_index(16, rng.next_u64)] for _ in range(16))
                     for _ in range(replicates))
    return {"m": sum(deck_counts), "by_deck": deck_counts, "attack": counts[ATTACK],
            "block": counts[BLOCK], "ci95": [samples[(replicates - 1) // 40],
                                             samples[(39 * (replicates - 1) + 39) // 40]]}


def select_finalists(distances, stage1, gate, gnn_wall_ms_16=None):
    def distance(a, b):
        return distances[a][b]["m"]

    def candidate_order(bot):
        return stage1[bot]["wall_ms"], -distance(bot, BASELINE), bot

    def positive_int(row, field):
        value = row.get(field)
        if type(value) is not int or value <= 0:
            raise ValueError(f"Stage-1 receipt needs positive integer {field}")
        return value

    if gate not in ("host_hour", "gnn_relative"):
        raise ValueError("unknown predeclared throughput gate")
    if gate == "gnn_relative":
        positive_int({"wall_ms_16": gnn_wall_ms_16}, "wall_ms_16")
    eligibility = {}
    for bot, receipt in stage1.items():
        wall = positive_int(receipt, "wall_ms")
        natural, violations = receipt.get("natural"), receipt.get("violations")
        if type(natural) is not int or not 0 <= natural <= 32 or type(violations) is not int or violations < 0:
            raise ValueError(f"{bot} has invalid Stage-1 reliability counts")
        reliable = natural == 32 and violations == 0
        throughput = (wall <= 7_200_000 if gate == "host_hour" else
                      10 * positive_int(receipt, "wall_ms_16") <= 11 * gnn_wall_ms_16)
        entry = distances[bot][BASELINE]
        eligibility[bot] = {"reliability": reliable, "throughput": throughput,
                            "probe_ok": entry is not None, "distinct": entry is not None and entry["m"] >= MIN_DISTANCE}

    eligible = [bot for bot in sorted(stage1) if all(eligibility[bot].values())]
    if MCTS in eligible:
        partners = [bot for bot in eligible if bot != MCTS and distance(MCTS, bot) >= MIN_DISTANCE]
        second = sorted(partners, key=lambda bot: (-distance(MCTS, bot), candidate_order(bot)))[:1]
        return [MCTS, *second], eligibility

    def pair_order(pair):
        a, b = pair
        da, db = distance(a, BASELINE), distance(b, BASELINE)
        return (-distance(a, b), stage1[a]["wall_ms"] + stage1[b]["wall_ms"], -min(da, db), -max(da, db), pair)

    pairs = [pair for pair in combinations(eligible, 2) if distance(*pair) >= MIN_DISTANCE]
    if pairs:
        return sorted(min(pairs, key=pair_order), key=candidate_order), eligibility
    return sorted(eligible, key=lambda bot: (-distance(bot, BASELINE), candidate_order(bot)))[:1], eligibility


def summarize_rows(rows):
    wire_tags, watchdog = Counter({"wrapper": 0, "cap": 0}), Counter()
    for row in rows:
        wire_tags.update(row["wire_tags"])
        watchdog.update(row["watchdog"] or {})
    return {"seat_failures": sum(row["status"] == "seat_failure" for row in rows),
            "wire_tags": dict(wire_tags), "watchdog": dict(watchdog)}


def score(corpus, out, *, pins, stage1, stage1_sha256, gate):
    answers = read_answers(out, corpus, pins)
    if (stage1.get("query_plan_sha256") != pins["query_plan_sha256"]
            or stage1.get("probe_sha256") != pins["probe_sha256"]
            or set(stage1["candidates"]) != set(VERSIONS)):
        raise ValueError("Stage-1 receipt differs from the registered probe and roster")
    board = read_json(SOURCE_BOARD)
    diagnostics = {bot: summarize_rows(rows) for bot, rows in answers.items()}
    distances = {bot: {} for bot in ROSTER}
    for a, b in (*combinations(ROSTER, 2), *((bot, bot) for bot in ROSTER)):
        measured = None
        if not diagnostics[a]["seat_failures"] and not diagnostics[b]["seat_failures"]:
            measured = disagreement(corpus["groups"], [row["pairs"] for row in answers[a]],
                                    [row["pairs"] for row in answers[b]], board["stats_seed"],
                                    board["bootstrap_replicates"])
        distances[a][b] = distances[b][a] = measured
    finalists, gates = select_finalists(distances, stage1["candidates"], gate, stage1.get("gnn_wall_ms_16"))
    summary = {**pins, "stage1_sha256": stage1_sha256, "throughput_gate": gate,
               "finalists": finalists, "eligible_checks": gates, "stage1": stage1["candidates"],
               "denominators": {"m": 256, "by_deck": 16, "attack": 128, "block": 128, "ci95": 256},
               "distances": distances, "probe_evidence": diagnostics,
               "bootstrap_seed": board["stats_seed"], "bootstrap_replicates": board["bootstrap_replicates"]}
    table = [
        "| Bot | Natural | Stage-1 wall ms | Games per host-hour | Disagreement vs heuristic | Attack | Block | 95% CI | Wrapper | Cap | Watchdog events | Seat failures | Finalist |",
        "|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---|---:|---:|",
    ]
    for bot in ROSTER:
        diag, stats, m = diagnostics[bot], stage1["candidates"].get(bot, {}), distances[bot][BASELINE]
        measured = (f"{m['m']}/256 | {m['attack']}/128 | {m['block']}/128 | "
                    f"{m['ci95'][0] / 256:.3f} to {m['ci95'][1] / 256:.3f}" if m else "n/a | n/a | n/a | n/a")
        watchdog = ", ".join(f"`{k}` {v}" for k, v in sorted(diag["watchdog"].items())) or "0"
        slot = finalists.index(bot) + 1 if bot in finalists else ""
        rate = f"{32 * 3_600_000 / stats['wall_ms']:.2f}" if stats else ""
        table.append(f"| `{bot}` | {stats.get('natural', '')} | {stats.get('wall_ms', '')} | {rate} | {measured}"
                     f" | {diag['wire_tags']['wrapper']} | {diag['wire_tags']['cap']} | {watchdog}"
                     f" | {diag['seat_failures']} | {slot} |")
    require_valid_run(out)
    with (out / "SELECTION.md").open("x", encoding="utf-8") as report:
        report.write("\n".join(table) + "\n")
    engine_records.put(out / "SELECTION.json", summary)
    return finalists


def candidate_spec(plan, name):
    if name == BASELINE:
        return HEURISTIC
    bot = _bot_spec_from_json(plan["bots"][name], f"query plan bot {name}")
    command = bot.command
    if (bot.type != "subprocess" or bot.name != name or bot.version != VERSIONS[name]
            or len(command) < 2 or Path(command[1]).resolve() != ROOT / "python/tools/xmage_kit_entry.py"
            or not option_values(command, "--work")
            or option_values(command, "--db-file", 2)[1:] != (CARD_DATABASE,)
            or any(arg == "--" or arg.startswith(("--log", "--runner-evidence"))
                   or arg in ("--runner-log", "--work-root", "--cleanup-work")
                   or (arg.startswith("--") and "=" in arg) for arg in command[2:])
            or any(option_values(command, flag) != (pin,)
                   for flag, pin in (("--build-sha256", OVERLAY_MANIFEST),
                                     ("--engine-sha256", ENGINE_MANIFEST)))):
        raise ValueError(f"{name} must use the verified kit launcher and frozen panel build")
    return bot


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    stage = parser.add_subparsers(dest="stage", required=True)
    record = stage.add_parser("record")
    record.add_argument("--plan", type=Path, required=True, help="JSON with probe_secret and engine_command")
    record.add_argument("--plan-sha256", required=True)
    record.add_argument("--out", type=Path, required=True)
    query_parser = stage.add_parser("query", help="query one bot in a freshly declared probe run directory")
    query_parser.add_argument("--bot", choices=ROSTER, required=True)
    score_parser = stage.add_parser("score", help="score a complete set of combat probe answers")
    score_parser.add_argument("--stage1", type=Path, required=True,
                              help="JSON with probe_sha256, query_plan_sha256, and candidates keyed by bot name; "
                                   "each candidate has natural, violations and wall_ms. The gnn_relative gate also "
                                   "requires gnn_wall_ms_16 and each candidate's wall_ms_16")
    score_parser.add_argument("--stage1-sha256", required=True)
    for subcommand in (query_parser, score_parser):
        subcommand.add_argument("--corpus", type=Path, required=True, help="path to frozen PROBE-SET.json")
        subcommand.add_argument("--corpus-sha256", required=True)
        subcommand.add_argument("--plan", type=Path, required=True,
                                help="query JSON with engine_command and bots keyed by candidate name; "
                                     "throughput_gate defaults to host_hour")
        subcommand.add_argument("--plan-sha256", required=True)
        subcommand.add_argument("--out", type=Path, required=True, help="shared probe run directory")
    args = parser.parse_args(argv)
    try:
        plan = wire.strict_json_loads(_checked(args.plan, args.plan_sha256))
        out = artifact_directory(args.out)
        if args.stage == "record":
            result = record_corpus(record_config(plan["engine_command"], out),
                                   RunSecret.from_hex(plan["probe_secret"]), out, plan_sha256=args.plan_sha256)
        else:
            require_valid_run(out)
            corpus = read_corpus(args.corpus, args.corpus_sha256)
            pins = {"probe_sha256": args.corpus_sha256, "query_plan_sha256": args.plan_sha256}
            if args.stage == "query":
                result = query(record_config(plan["engine_command"], out), candidate_spec(plan, args.bot),
                               corpus, args.corpus, out, pins=pins)
                if result:
                    raise ValueError(f"{result} sessions have incomplete evidence; scoring held")
            else:
                stage1 = wire.strict_json_loads(_checked(args.stage1, args.stage1_sha256))
                result = score(corpus, out, pins=pins, stage1=stage1, stage1_sha256=args.stage1_sha256,
                               gate=plan.get("throughput_gate", "host_hour"))
    except (KeyError, OSError, ValueError, TournamentError, SpellbenchError) as error:
        print(f"FDN combat probe: {error}", file=sys.stderr)
        return 2
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
