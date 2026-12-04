"""Build the unrated FDN v1 combat corpus under a frozen probe secret.

Run the record stage on the authorized run host under its compute guard.
The output directory must be new and outside the benchmark and snapshot stores.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
from dataclasses import dataclass, replace
from functools import partial
import gzip
import hashlib
import os
import shutil
import sys
from pathlib import Path

from spellbench import wire
from spellbench.arena import engine_records
from spellbench.arena.config import CONFIG_SCHEMA, BotSpec, TournamentConfig, TournamentError
from spellbench.arena.drivers import BuiltinDriver
from spellbench.arena.executor import execute
from spellbench.arena.schedule import EnginePin, GameContext, game_setup, preflight
from spellbench.conformance import _engine_exchanges
from spellbench.errors import EngineError
from spellbench.host.engine_process import EngineProcess
from spellbench.host.game import GameResult, play_game
from spellbench.host.validator import LiveValidator
from spellbench.messages import Decision, ResetRequest, Selection, Terminal
from spellbench.run_secret import RunSecret
from xmage_neural_game_check import CapturePeer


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


class ReplayMismatch(ValueError):
    """The fresh engine failed to reproduce the recorded original prefix."""


def read_json(path):
    return wire.strict_json_loads(Path(path).read_bytes())


def canonical_sha(message):
    return hashlib.sha256(wire.canonical_json_dumps(message)).hexdigest()


def artifact_directory(path):
    path = engine_records.plain_path(path.absolute()).resolve()
    if {part.casefold() for part in path.parts} & {"benchmarks", "snapshots"}:
        raise ValueError("probe outputs must be outside benchmarks/ and snapshots/")
    return path


def record_config(command, out):
    """Use the panel's declared mirrors and clock with the reviewed verified-entry pins."""
    if (not isinstance(command, list) or len(command) < 2 or not all(isinstance(v, str) for v in command)
            or Path(command[1]).resolve() != ROOT / "python/tools/xmage_verified_entry.py"
            or any(v.startswith("--") and v not in ENGINE_OPTIONS for v in command[2:])
            or "--stack-text" not in command
            or command.count("--work") != 1
            or command.count("--db-file") != 1
            or command[command.index("--db-file") + 2:][:1] != [CARD_DATABASE]
            or any(command.count(flag) != 1 or command[command.index(flag) + 1:][:1] != [pin]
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
    while (response := exchanges[1 + step][3])["response_type"] == "decision":
        sd = response["seat_decision"]
        if combat_kind(sd) not in KINDS:
            step += 1
            continue
        count = sd["group"]["substep_count"]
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    stage = parser.add_subparsers(dest="stage", required=True)
    record = stage.add_parser("record")
    record.add_argument("--plan", type=Path, required=True, help="JSON with probe_secret and engine_command")
    record.add_argument("--plan-sha256", required=True)
    record.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        raw = args.plan.read_bytes()
        if hashlib.sha256(raw).hexdigest() != args.plan_sha256:
            raise ValueError("probe plan differs from its SHA-256 pin")
        plan = wire.strict_json_loads(raw)
        digest = record_corpus(record_config(plan["engine_command"], args.out),
                               RunSecret.from_hex(plan["probe_secret"]), args.out, plan_sha256=args.plan_sha256)
    except (OSError, ValueError, TournamentError) as error:
        print(f"FDN combat probe: {error}", file=sys.stderr)
        return 2
    print(digest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
