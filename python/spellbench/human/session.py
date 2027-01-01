"""One human play session: a person against a benchmark bot, as an ordinary arena run (``python -m spellbench.human``).

The session builds an arena config from a benchmark definition (default ``pauper-kernel-v2``): the benchmark's
engine, deck pool, rules, extensions and limits; the bots ``human`` (``relay.py``) and the opponent entry (a kernel
bot gets ``--decision-log``); one explicit matchup with whole deck rotations of seat-swapped pairs (at least ``games``
games), so pair ``p`` plays deck ``p % len(pool)`` in both seats; one worker; and a clock sized for a person (``--bank-minutes``). It then starts the play
server on 127.0.0.1, prints the page URL, and runs the tournament into ``<out>/runs/<name>/`` (ledger, manifest).

The launch guard's throughput measurement is not run: a person plays one game at a time, and its qualification
games would be games the person plays outside the ledger. The run publishes as ``unmeasured`` and unrated.
Ctrl+C publishes the games played so far (status ``aborted``).

Unless ``--no-record`` is given, the operator engine recording is on (``spellbench.arena.engine_records``): each
game's complete engine transcript lands in ``<out>/engine-records/hot``, and a local collector thread keeps the
pinned two-copy custody (gzip copies on the cold and recovery roots) that the runner waits for after each game.
"""

from __future__ import annotations

import argparse
import copy
import dataclasses
import hashlib
import json
import math
import os
import sys
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from ..arena import engine_records, runner
from ..arena.allocation import Allocation
from ..bench import definition
from ..run_secret import RunSecret
from . import graveyard_order, relay
from .advisor import Advisor, AdvisorError, scorer_argv
from .match_clock import AUTOPASS_LIMIT_MS, BANK_MINUTES, BRANCH_MINUTES, MatchClock, match_minutes
from .server import Hub, make_server

REPO = Path(__file__).resolve().parents[3]
HUMAN = "human"


def every_bot(board: definition.Benchmark) -> definition.Benchmark:
    """``board`` without the targets and matchups of its next rated evaluation, which would leave out its other bots."""
    return dataclasses.replace(board, evaluation_targets=None, evaluation_matchups=None)


def build_config(*, benchmark_dir: Path | definition.Benchmark, local: dict[str, str], opponent: str, games: int, run_dir: Path,
                 python: str, decision_log: Path, bank_minutes: int, decks: list[str] | None = None) -> dict[str, Any]:
    board = benchmark_dir if isinstance(benchmark_dir, definition.Benchmark) else definition.load_benchmark(benchmark_dir)
    benchmark = every_bot(board)
    doc = benchmark.tournament_config(str(run_dir))
    # A ladder board's rungs and their panel are rated-run structure. The session plays its own matchup, so any bot of
    # the board, a ladder entrant included, can be the opponent.
    for key in ("ladder", "opponent_panel", "evaluation_version", "evaluation_engine_identity",
                "evaluation_engine_inputs", "export_blocks", "bootstrap_unit"):
        doc.pop(key, None)
    names = {bot["name"] for bot in doc["bots"]}
    if opponent not in names:
        raise SystemExit(f"opponent {opponent!r} is not a bot of {benchmark.id}: {sorted(names)}")
    bots = []
    for bot in doc["bots"]:
        if bot["name"] == opponent:
            bot = copy.deepcopy(bot)
            if "--scorer" in bot.get("command", ()):  # the kernel's own bots keep a log; the others refuse the option
                bot["command"] = list(bot["command"]) + ["--decision-log", str(decision_log)]
                bot.pop("evaluation_identity", None)  # the command changed: it logs
            bots.append(bot)
        elif bot["name"] == doc["rating_anchor"]:
            bots.append(bot)
    bots.insert(0, {"name": HUMAN, "version": relay.VERSION, "type": "subprocess", "owner": "spellbench",
                    "training_style_tags": ["human"],
                    "command": [python, str(Path(relay.__file__).resolve())]})
    doc["bots"] = bots
    doc["matchups"] = [[HUMAN, opponent]]
    if decks:
        pool = {deck.get("catalog_id"): deck for deck in doc["deck_pool"]}
        missing = [deck for deck in decks if deck not in pool]
        if missing:
            raise SystemExit(f"decks {missing} are not in the pool {sorted(pool)}")
        doc["deck_pool"] = [pool[deck] for deck in decks]
    # A human session plays pool mirrors, even on an all_pairs board: its 64-pair rotation would turn a short
    # session into 128 games. Every deck plays equally often (the arena requires it): whole rotations of
    # seat-swapped pairs.
    doc.pop("deck_pairing", None)
    rotations = max(1, math.ceil(games / (2 * len(doc["deck_pool"]))))
    doc["pairs_per_matchup"] = rotations * len(doc["deck_pool"])
    doc["workers"] = 1
    bank = bank_minutes * 60_000
    # startup_ms also bounds the human seat's hello, which waits for "next game" between games.
    doc["time_control"] = {**doc["time_control"], "startup_ms": 4 * 3_600_000, "bank_ms": bank,
                           "max_decision_ms": bank}
    return resolve_local(doc, local)


def advisor_scorer(*, benchmark_dir: Path, local: dict[str, str], name: str, run_dir: Path) -> tuple[list[str], dict]:
    """The scorer command line of the board's bot NAME and the bot's entry; stops the session when NAME is not a
    kernel flat policy of the board. A bot with search is none: its scorer alone would advise other moves than it plays.
    """
    doc = every_bot(definition.load_benchmark(benchmark_dir)).tournament_config(str(run_dir))
    bot = next((bot for bot in doc["bots"] if bot["name"] == name), None)
    if bot is None:
        raise SystemExit(f"advisor {name!r} is not a bot of {benchmark_dir.name}: "
                         f"{sorted(bot['name'] for bot in doc['bots'])}")
    command = bot.get("command", [])  # a built-in bot has none
    if any(word.partition("=")[0] == "--pool" for word in command):
        raise SystemExit(f"advisor {name!r} plays with search; name the bot that plays its network without search")
    try:
        return scorer_argv(resolve_local({"command": command}, local)["command"]), bot
    except ValueError as exc:
        raise SystemExit(f"advisor {name!r}: {exc}; only a kernel flat policy can advise") from exc


def start_advisor(*, benchmark_dir: Path, local: dict[str, str], name: str, run_dir: Path,
                  label: str | None = None) -> Advisor:
    """The advisor of ``--advisor NAME``: a scorer process of the session's own, loaded with the checkpoint of the
    board's bot NAME (its command names the scorer and its config). It stops the session when NAME is not a kernel
    flat policy of the board or its scorer does not come up: a session asked to advise never plays unadvised
    without saying so."""
    argv, bot = advisor_scorer(benchmark_dir=benchmark_dir, local=local, name=name, run_dir=run_dir)
    label = label or (bot.get("display") or {}).get("label") or name
    try:
        return Advisor(argv, name=name, label=str(label))
    except AdvisorError as exc:
        raise SystemExit(f"advisor {name!r}: {exc}") from exc


def resolve_local(doc: dict[str, Any], local: dict[str, str]) -> dict[str, Any]:
    """``doc`` with every ``${NAME}`` placeholder replaced from the local values file (an environment variable of a
    name the file lists wins); a placeholder left without a value stops the session."""
    values = {**local, **{k: v for k, v in os.environ.items() if k in local}}

    def resolve(node: Any) -> Any:
        if isinstance(node, str):
            return definition.substitute(node, values)
        if isinstance(node, list):
            return [resolve(x) for x in node]
        if isinstance(node, dict):
            return {k: resolve(v) for k, v in node.items()}
        return node

    resolved = resolve(doc)
    text = json.dumps(resolved)
    if "${" in text:
        raise SystemExit("an engine or bot placeholder has no value in the local values file")
    return resolved


def recording_settings(out: Path, cold: Path) -> tuple[Path, str]:
    """Write the bounded recording config the runner reads from the environment; returns its path and hash.

    ``on_cap: truncate``: a game whose transcript reaches the per-game cap keeps the complete lines written so far and
    plays on unrecorded (one line on stderr, ``truncated_at_bytes`` in its receipt). Without it the arena aborts the
    run, which would end a person's session and lose the game in progress: a bot that mills itself with Balustrade Spy
    writes 100 MiB or more of ordering decisions in one turn."""
    path = out / "engine-records" / "recording.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"schema": "spellbench-engine-recording/v1", "root": str(out / "engine-records" / "hot"),
            "per_game_cap_bytes": 128 * 2**20, "on_cap": "truncate", "collection_timeout_seconds": 600,
            "cold_source": str(cold), "recovery": str(out / "engine-records" / "recovery"),
            "transport": {"ssh_target": "local", "poll_seconds": 1, "command_timeout_seconds": 60,
                          "copy_timeout_seconds": 120, "compression": "gzip"},
            "remote_config_path": str(path), "cold_cap_bytes": 64 * 2**30, "recovery_cap_bytes": 64 * 2**30,
            "reserve_bytes": 60 * 2**30}
    data["source_sha256"] = engine_records.identity(data)["source_sha256"]
    raw = (json.dumps(data, indent=1) + "\n").encode("utf-8")
    if not path.exists() or path.read_bytes() != raw:
        path.write_bytes(raw)
    return path, hashlib.sha256(raw).hexdigest()


def collect_locally(stop: threading.Event) -> None:
    """The collector the runner waits for, on this machine: copy each READY record, then acknowledge it."""
    sys.path.insert(0, str(REPO / "python" / "tools"))
    from xmage_engine_record_collect import preserve  # noqa: E402 - the pinned custody steps

    data = engine_records.settings()
    root = Path(data["root"])
    while not stop.is_set():
        if root.is_dir():
            for bundle in sorted(root.iterdir()):
                if (bundle / "READY.json").exists() and not (bundle / "COLLECTED.json").exists():
                    try:
                        ack = preserve(bundle, data)
                        partial = bundle / "COLLECTED.json.partial"
                        partial.write_bytes(json.dumps(ack, sort_keys=True).encode() + b"\n")
                        os.replace(partial, bundle / "COLLECTED.json")
                    except Exception as exc:  # the runner times out and keeps the hot copy
                        print(f"recording collection failed for {bundle.name}: {exc}", file=sys.stderr, flush=True)
        stop.wait(data["transport"]["poll_seconds"])


def page_closer(hub: Hub) -> Any:
    """The runner's ``on_game`` hook: ends each recorded game on the page. A game the host ends (a spent bank, a
    halt) closes the relay before its ``game_over`` reaches the page; without this the page keeps the withdrawn
    decision and never offers the next game. A game the page already ended is left as it is."""
    def after_game(row: Any) -> None:
        record = row.to_json()
        hub.close_game(record["game_id"], {key: record[key] for key in ("outcome", "classification", "winner",
                                                                          "reason")})
    return after_game


# Reasons the session itself gives a game it ended: the person conceded or left the table, their connection did not
# come back, the relay connection was lost, or the host failed. The arena can only file each as the human seat's
# forfeit, so the ends file says why.
PERSON_ENDED = ("conceded", "connection_lost", "relay_lost", "host_fault")


def person_end(final: dict[str, Any] | None, ledger: Mapping[str, Any] | None) -> str | None:
    """Why the person's side ended game ``final`` (the page's result row), or None. The arena's ledger row is the
    truth: a concession or lost connection counts only when the person forfeited. If the engine had already ended
    the game or the bot forfeited first, correct the page's row so the ledger and the ends file agree."""
    if not final or final.get("reason") not in PERSON_ENDED:
        return None
    if ledger is None or (ledger.get("classification") == "forfeit" and ledger.get("winner") != final.get("seat")):
        return final["reason"]
    winner = ledger.get("winner")
    final["reason"] = ledger.get("reason")
    final["result"] = "draw" if winner is None else ("win" if winner == final.get("seat") else "loss")
    return None


class DeckPlan:
    """The decks of the game that comes next, decided when the person picks at the table (not when the game starts),
    so the bot's deck in the lobby is the deck it will play. The person is dealt their pick when it is a training deck,
    else the next deck of ``rotation``; the bot plays the same deck (``mirror``), a fixed deck, or ``random``: one draw
    per game, made the first time it is asked for and kept, so the lobby and the game agree."""

    def __init__(self, rotation: list[str], opponent_deck: str, order: list[str], rng: Any) -> None:
        self.rotation, self.opponent_deck, self.order, self.rng = rotation, opponent_deck, order, rng
        self.drawn: list[str] = []

    def human(self, pick: str | None, played: int) -> str:
        return pick if pick is not None else self.rotation[played % len(self.rotation)]

    def bot(self, human: str, played: int) -> str:
        if self.opponent_deck == "mirror":
            return human
        if self.opponent_deck == "random":
            while len(self.drawn) <= played:
                self.drawn.append(self.rng.choice(self.order))
            return self.drawn[played]
        return self.opponent_deck


def pick_note(start: Mapping[str, Any], human: str) -> str:
    """What the log, the console and the name row say when the person is not dealt the deck they picked at the table
    (empty when they are)."""
    if start.get("human_pick") is not None:
        return ""
    picked = start.get("picked_name")
    what = f"you picked {picked} at the table, which is not a training deck" if picked else "you picked no training deck"
    return f"Deck note: {what}, so you are dealt {human} instead."


def engine_catalog(doc: dict[str, Any]) -> dict[str, list[str]]:
    """The deck lists of the catalog file the board's engine is started with (its ``--catalog`` argument): the
    file the London human engine decides graveyard-order relevance from, read here so the session decides alike."""
    command = [str(part) for part in (doc.get("engine") or {}).get("command") or []]
    # Every argument the engine's parser could read as its catalog: "--catalog", "--catalog=...", and the
    # abbreviations argparse accepts ("--cat"). Exactly one plain "--catalog PATH" is accepted, so the file read
    # here is the one the engine reads.
    named = [i for i, part in enumerate(command)
             if part.startswith("--") and len(part.split("=", 1)[0]) > 2 and "--catalog".startswith(part.split("=", 1)[0])]
    if len(named) != 1 or command[named[0]] != "--catalog" or named[0] + 1 >= len(command):
        raise SystemExit("--auto-graveyard-order needs an engine started with exactly one '--catalog PATH' "
                         "(the London human engine), so the session reads the catalog the engine reads")
    path = Path(command[named[0] + 1])
    return graveyard_order.catalog_decks(json.loads(path.read_text(encoding="utf-8")))


class OneGame(Exception):
    """Raised by the per-game hook: a picked game is the first game of a one-pair run."""


def picked_game_config(base: dict[str, Any], *, human_deck: str, bot_deck: str, human_first: bool,
                       run_dir: Path, opponent: str, full_priority: bool = False,
                       auto_graveyard_order: bool = False, line_scorer: list[str] | None = None,
                       bot_windows: bool = False, bot_native: bool = False) -> dict[str, Any]:
    """One game with the decks the person picked: a one-pair run whose first game puts the person in seat p0
    (``human_first``) or p1, with the person's deck in that seat; the hook stops the run after that game.
    ``full_priority``: the engine of this game is told the person's seat (``--engine-windows-seat``), which it gives
    every priority window; ``auto_graveyard_order``: the engine gets ``--auto-graveyard-order`` (graveyard order
    settled for both seats in a game in which no card reads it); ``line_scorer``: the advisor's scorer command line,
    and the engine attaches the advisor's planned line to the person's decisions (``--line-seat``, ``--line-scorer``,
    the extension ``x_advisor_line_v1`` enabled for this game); ``bot_windows``: the engine is told the bot's seat
    (``--action-windows-seat``), which it offers the priority windows its model trained with (action-windows-v1);
    ``bot_native``: the engine answers the bot's block declarations, card arrangements, selection orders and trigger
    orders natively, each of the engine's questions sampled once by the bot's model (``--native-seat`` with the bot's
    own scorer, seed and model state, read from its command), as the trainer's session answers them.
    The engine must be one that takes the arguments (the London human engine)."""
    doc = copy.deepcopy(base)
    seat = "p0" if human_first else "p1"
    extra = (["--engine-windows-seat", seat] if full_priority else []) + (
        ["--auto-graveyard-order"] if auto_graveyard_order else []) + (
        ["--line-seat", seat, "--line-scorer", json.dumps(line_scorer)] if line_scorer else []) + (
        ["--action-windows-seat", "p1" if human_first else "p0"] if bot_windows else []) + (
        native_arguments(doc, opponent, "p1" if human_first else "p0", run_dir) if bot_native else [])
    if extra:
        doc["engine"] = {**doc["engine"], "command": [*doc["engine"]["command"], *extra]}
    if line_scorer:
        doc["extensions"] = [*doc.get("extensions", []), "x_advisor_line_v1"]
    doc["tournament_dir"] = str(run_dir)
    doc.pop("deck_pool", None)
    doc.pop("deck_pairing", None)
    doc.pop("bootstrap_unit", None)
    if human_first:
        doc["matchups"] = [[HUMAN, opponent]]
        doc["decks"] = [{"catalog_id": human_deck}, {"catalog_id": bot_deck}]
    else:
        doc["matchups"] = [[opponent, HUMAN]]
        doc["decks"] = [{"catalog_id": bot_deck}, {"catalog_id": human_deck}]
    doc["pairs_per_matchup"] = 1
    return doc


def bot_script_index(command: list[str]) -> int | None:
    """The index of the bot script in a bot command: the command itself when it starts with a .py file, else the first
    word after the interpreter and its options, read as CPython reads them: each option word is read letter by letter;
    X and W take a value (the rest of the word, else the next word); c and m end the options with no script;
    --check-hash-based-pycs takes the next word; -- ends the options. None when there is no .py script."""
    if command and command[0].endswith(".py"):
        return 0
    index = 1
    while index < len(command):
        word = command[index]
        if word == "--":
            index += 1
            break
        if word == "--check-hash-based-pycs":
            index += 2
            continue
        if word.startswith("--") or not word.startswith("-") or word == "-":
            break
        index += 1
        for position, letter in enumerate(word[1:], start=1):
            if letter in "cm":
                return None  # python -c CODE or -m MODULE: no script
            if letter in "XW":
                if position == len(word) - 1:
                    index += 1  # the value is the next word
                break  # the rest of this word is the value
    if index < len(command) and command[index].endswith(".py"):
        return index
    return None


def native_arguments(doc: dict[str, Any], opponent: str, seat: str, run_dir: Path) -> list[str]:
    """The London human engine's arguments for the bot's native groups: its seat, the bot's own scorer command line
    (``scorer_argv`` of its command), its seed and expected model state as its command gives them, and a log of the
    native questions in the game's run folder."""
    import contextlib
    import importlib.util
    import io

    bot = next((b for b in doc.get("bots") or [] if b.get("name") == opponent), None)
    command = list((bot or {}).get("command") or [])
    index = bot_script_index(command)
    script = None if index is None else Path(command[index])
    refused = f"--bot-native needs a kernel flat bot as the opponent ({opponent})"
    if script is None or not script.exists():
        raise SystemExit(f"{refused}: its command names no bot script")
    # The bot's own parser (the script the session launches), so the engine gets exactly the scorer, seed and model
    # state the bot itself uses, with the bot's syntax and precedence (--seed=17, a repeated flag, --scorer-arg).
    spec = importlib.util.spec_from_file_location(f"bot_native_{abs(hash(str(script)))}", script)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
        parser = module.build_parser()
    except (AttributeError, ImportError, OSError, SyntaxError) as exc:
        raise SystemExit(f"{refused}: its script has no build_parser ({exc})") from None
    rest = command[index + 1:]
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            args = parser.parse_args(rest)
    except SystemExit:
        raise SystemExit(f"{refused}: its command does not parse") from None
    argv = [args.scorer, *args.scorer_arg, "--config", args.config]
    extra = ["--native-seat", seat, "--native-scorer", json.dumps(argv), "--native-log", str(run_dir / "native.jsonl"),
             "--native-seed", str(args.seed)]
    if args.expect_model_state is not None:
        extra += ["--native-expect-model-state", args.expect_model_state]
    return extra


def match_result(clock: MatchClock, record: dict, result: dict | None, human_seat: str) -> dict:
    """Local adjudication. The arena retains its raw ledger, including relay and engine shutdowns."""
    game_id = record["game_id"]
    bot_seat = "p1" if human_seat == "p0" else "p0"
    flag_winner = clock.end_game(game_id)
    reason = (result or {}).get("reason")
    if flag_winner:
        classification, reason = "forfeit", "forfeit:timeout"
        winner = human_seat if flag_winner == "human" else bot_seat
    elif record["classification"] == "natural":
        # A concession or disconnect may arrive while the arena is already
        # notifying seats of the result. Reconcile the hub and the ends log.
        person_end(result, record)
        classification, reason, winner = "natural", record["reason"], record["winner"]
    elif reason in ("conceded", "connection_lost"):
        classification, winner = "forfeit", bot_seat
    else:
        # A transport failure, an engine halt or a safety cap is not a player's flag.
        classification, reason, winner = "halted", "host_fault", None
    side = None if winner is None else "human" if winner == human_seat else "bot"
    match = clock.finish(game_id, side, interrupted=classification == "halted")
    return dict(classification=classification, reason=reason, winner=winner, match=match)


def play_picked_games(args: Any, base: dict[str, Any], hub: Hub, server: Any, stop: threading.Event, *, out: Path,
                      name: str, shown: str) -> int:
    """The Manabrew table: each game plays the deck the person picks there (one of the training decks), against
    the bot's deck for that pick (``--opponent-deck``). Each game is its own run ``<name>-gNN``, stopped after its
    first game (so it publishes as aborted with that one game). Single games alternate seats. In a timed match
    the local room sends the play/draw decision before each new deal.
    A pick that is not a training deck is replaced by the next deck of ``--decks`` (or the pool), and the play log,
    the player's name row and the console say so. The bot's deck is chosen when the person picks (``DeckPlan``), so
    its lobby deck is the one it plays."""
    import random
    from .manabrew import decks as pool, host as manabrew_host

    rotation = [d.strip() for d in args.decks.split(",")] if args.decks else list(pool.ORDER)
    catalog = engine_catalog(base) if args.auto_graveyard_order else {}
    plan = DeckPlan(rotation, args.opponent_deck, list(pool.ORDER), random.Random(f"{name}:opponent-deck"))
    played = 0
    history = None
    timed = getattr(args, "best_of_three", False)
    deep = getattr(args, "basilisk_deep", False)
    branching = getattr(args, "basilisk_branching", False)
    search = ("branching" if branching else "deep" if deep else
              "fast" if getattr(args, "basilisk_fast", False) else "none")
    locked_decks = None
    match_over = False
    if getattr(args, "player_history", None):
        from .history import History

        history = History(args.player_history)
        profile = json.loads((out / "player.json").read_bytes())
        mode = "practice" if args.advisor else "evaluation"
        if (profile["mode"] != mode or profile["model"] != shown
                or profile["search_mode"] != search
                or profile["settings"].get("best_of_three", False) != timed
                or timed and profile["settings"].get("bank_minutes") != match_minutes(search)
                or profile["settings"]["advisor"] != bool(args.advisor)):
            raise SystemExit("The player history settings disagree with this session")
    if timed:
        hub.match_clock = MatchClock.create(out / "match.sqlite", bank_ms=match_minutes(search) * 60_000)

    def bot_deck_for(pick: str | None) -> str:
        if locked_decks:
            return locked_decks[1]
        return plan.bot(plan.human(pick, played), 0 if timed else played)

    bridge = manabrew_host.Bridge(hub, relay_url=args.relay_url, relay_key=args.relay_key, room_name=args.room_name,
                                  bot_name=shown, bot_deck=manabrew_host.pool_deck(), bot_deck_for=bot_deck_for,
                                  allow_remote_relay=args.allow_remote_relay, pace=args.pace)
    bridge.start()
    print(f"  Manabrew: join table '{args.room_name}', pick a training deck, press Start game\n", flush=True)
    picks = out / "runs" / f"{name}.picks.jsonl"
    try:
        while played < args.games and not match_over:
            try:
                start = bridge.next_start()
            except manabrew_host.RelayLost as exc:
                print(f"\n  Session ended: {exc}. Games recorded so far stay in {out / 'runs'}.", flush=True)
                return 2
            pick = start.get("human_pick")
            human, bot = locked_decks or (plan.human(pick, played), bot_deck_for(pick))
            if timed:
                locked_decks = (human, bot)
            note = pick_note(start, human)
            human_first = start["human_first"] if timed and played else played % 2 == 0
            bridge.dealt = {"human": human, "bot": bot, "differs": bool(note)}
            line = (f"Game {played + 1}: you play {human}, {shown} plays {bot}; "
                    f"you are seat {'p0' if human_first else 'p1'}")
            print(f"\n  ==== {line} ====\n" + (f"  {note}\n" if note else ""), flush=True)
            bridge.announce(line)
            if note:
                bridge.announce(note)
            run_name = f"{name}-g{played + 1:02d}"
            run_dir = out / "runs" / run_name
            doc = picked_game_config(base, human_deck=human, bot_deck=bot, human_first=human_first, run_dir=run_dir,
                                     opponent=args.opponent, full_priority=args.full_priority,
                                     auto_graveyard_order=args.auto_graveyard_order,
                                     line_scorer=getattr(args, "line_scorer", None),
                                     bot_windows=getattr(args, "bot_windows", False),
                                     bot_native=getattr(args, "bot_native", False))
            secret = RunSecret.generate()
            if getattr(args, "basilisk_fast", False):
                doc["engine"]["command"].append("--basilisk-fast")
                next(b for b in doc["bots"] if b["name"] == args.opponent)["command"].append("--basilisk-fast")
                if deep:
                    doc["engine"]["command"].append("--basilisk-deep")
                if branching:
                    doc["engine"]["command"].append("--basilisk-branching")
                if timed:
                    hub.match_clock.start_game(secret.game_id(0))
                    doc["engine"]["command"].extend(["--match-clock", str(hub.match_clock.path), secret.game_id(0)])
            if args.auto_graveyard_order:
                hub.set_graveyard_readers(graveyard_order.game_readers(catalog, [human, bot]))
            (out / "runs" / f"{run_name}.config.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
            with picks.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({"game": played + 1, "run": run_name, "human_deck": human, "bot_deck": bot,
                                         "picked": start.get("picked_name"),
                                         "human_seat": "p0" if human_first else "p1",
                                         "opponent_deck_rule": args.opponent_deck}) + "\n")
            closer = page_closer(hub)
            ledger: list[dict[str, Any]] = []

            def after_game(row: Any, closer: Any = closer, ledger: list[dict[str, Any]] = ledger) -> None:
                nonlocal played, match_over
                record = row.to_json()
                ledger.append(record)
                # A rematch may request its random deck as soon as the result
                # appears, while the previous tournament is still publishing.
                played += 1
                closer(row)
                if history is not None:
                    result = next((r for r in reversed(hub.results) if r.get("game_id") == record["game_id"]), None)
                    if timed:
                        summary = match_result(hub.match_clock, record, result, "p0" if human_first else "p1")
                        match_over = summary["match"]["over"]
                        history.finish(attempt, **summary)
                    else:
                        reason = person_end(result, record) or record["reason"]
                        history.finish(attempt, classification=record["classification"], reason=reason,
                                       winner=record["winner"])
                raise OneGame()

            before = (hub.game or {}).get("game_id")  # the last game the play server began (None: none yet)
            if history is not None:
                attempt = history.start(**profile, human_deck=human, opponent_deck=bot, local_game_id=start.get("game_id"),
                                        human_seat="p0" if human_first else "p1")
                if mode == "evaluation":
                    hub.start_evaluation_history(history, attempt)
            try:
                runner.run_tournament(runner.TournamentConfig.from_json(doc), run_secret=secret,
                                      allocation=Allocation.unmeasured(1), on_game=after_game)
            except OneGame:
                pass
            except runner.TournamentError as exc:
                if ledger or (hub.game or {}).get("game_id") != before:
                    raise  # this game began (a later failure, such as a record check): the usual cleanup path
                # The arena refused the game before it began (the engine refused it at reset, such as a card that
                # reads graveyard order and is missing from the card data): the person's game at the table is ended
                # with the reason, nothing is recorded, and the session ends (the same refusal would come again).
                message = (f"This game could not be started and nothing was recorded: {exc}. The session is "
                           f"ending; it needs fixing before it is started again.")
                print(f"\n  {message}", flush=True)
                bridge.refuse_start(message)
                return 2
            finally:
                if history is not None and not ledger:
                    if timed:
                        failed = {"game_id": secret.game_id(0), "classification": "halted"}
                        history.finish(attempt, **match_result(hub.match_clock, failed, None,
                                                               "p0" if human_first else "p1"))
                    else:
                        began = (hub.game or {}).get("game_id") != before
                        history.interrupt(attempt, reason="session_failed" if began else "start_failed")
            if not ledger or (hub.game or {}).get("game_id") != ledger[0]["game_id"]:
                # Failure to launch the engine can produce a ledger row before
                # the human relay even starts. There is no Hub game to close.
                message = "The engine stopped before this game could start. The table is closing."
                print(f"\n  {message}", flush=True)
                bridge.refuse_start(message)
                return 2
            final = next((r for r in reversed(hub.results) if r.get("game_id") == (hub.game or {}).get("game_id")), None)
            ended = person_end(final, None if timed else ledger[0])
            if ended:  # the arena's ledger can only say forfeit:agent_error for this; the session says why
                with (out / "runs" / f"{name}.ends.jsonl").open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps({"game": played, "run": run_name, "game_id": final["game_id"],
                                             "result": final["result"], "reason": ended}) + "\n")
            print(f"  game {played} recorded in {run_dir}"
                  + (f" (ended by {ended.replace('_', ' ')}, a loss for you; the ledger shows forfeit:agent_error for "
                     f"the human seat, {out / 'runs' / (name + '.ends.jsonl')} says why)" if ended else ""), flush=True)
    finally:
        bridge.close()
        hub.close_advisor()
        stop.set()
        server.shutdown()
        if timed:
            hub.match_clock.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m spellbench.human", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--games", type=int, default=16,
                        help="games to schedule, rounded up to whole rotations of the deck pool (2 games per deck)")
    parser.add_argument("--decks", default=None, help="comma-separated deck subset, in play order (default: the pool)")
    parser.add_argument("--opponent", default="oh2-r2s1-b512")
    parser.add_argument("--benchmark", type=Path, default=REPO / "benchmarks" / "pauper-kernel-v2")
    parser.add_argument("--local", type=Path, required=True, help="local values file (benchmarks/local.json shape)")
    parser.add_argument("--out", type=Path, required=True, help="session root: runs, logs, records")
    parser.add_argument("--name", default=None, help="run name (default: a timestamp)")
    parser.add_argument("--bank-minutes", type=int, default=30)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--cold", type=Path, default=None, help="cold copy root for engine records")
    parser.add_argument("--no-record", action="store_true", help="skip the operator engine recording")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--client", choices=("page", "manabrew"), default="page",
                        help="page: the built-in play page; manabrew: host a room on a local Manabrew relay")
    parser.add_argument("--relay-url", default="ws://127.0.0.1:9443", help="Manabrew relay (a ws:// URL on this machine)")
    parser.add_argument("--allow-remote-relay", action="store_true",
                        help="accept a --relay-url that is not on this machine (the connection is not encrypted)")
    parser.add_argument("--relay-key", default="forge", help="the relay's shared key (MANABREW_SERVER_KEY)")
    parser.add_argument("--room-name", default="Spellbench", help="the Manabrew room the session opens")
    parser.add_argument("--opponent-deck", default="mirror",
                        help="manabrew: the bot's deck against the person's pick: mirror (default), random (drawn "
                             "from the pool for each game, recorded), or a pool deck name")
    parser.add_argument("--exclude-decks", default="",
                        help="manabrew: comma-separated board decks this session leaves out (the table does not offer "
                             "them, none is dealt to either seat)")
    parser.add_argument("--game-banner", default="",
                        help="a line shown first in every game's log and written in each game's record header (for "
                             "a session whose conditions the person should always see)")
    parser.add_argument("--advisor", default="",
                        help="a kernel flat bot of the board (the opponent or another) whose model reads the person's "
                             "own decisions in a scorer of the session's own: the Manabrew client's local panel shows "
                             "the probability it gives each choice and its value estimate. Advised play: every game's "
                             "log and record say so")
    parser.add_argument("--advisor-label", default="",
                        help="the advisor's name on screen and in the records (default: its board label)")
    parser.add_argument("--pace", type=float, default=1.0,
                        help="manabrew: display pacing, so a person can follow the opponent's turn: each position the "
                             "session passed through stays on the board 0.2 to 0.9 s by what changed (times this "
                             "factor), at most about 4 s of drawing per state. 0: only stack changes, 0.2 s apart. "
                             "The engine and the bot never wait for it; the prompt of your next decision comes after "
                             "the drawing, and your decision clock runs from when the engine asks, so that drawing "
                             "counts against your bank; nothing is waited for while your bank is under two minutes. "
                             "With --best-of-three the clock starts when the prompt is sent, after drawing")
    parser.add_argument("--full-priority", action="store_true",
                        help="manabrew, London human engine: you get priority in every step the rules give it (upkeep, "
                             "draw, beginning of combat, combat damage, end of combat, the end step) and while your own "
                             "spell is on the stack; stops are taken in the step they name. The bot keeps the windows "
                             "it trained on: it does not respond to what you do in those six steps. Windows with only "
                             "mana abilities go to the client (its AUTOPASS countdown or Full control answers them)")
    parser.add_argument("--auto-graveyard-order", action="store_true",
                        help="manabrew, London human engine: in a game in which no card of either deck reads "
                             "graveyard order (every game of the eight training decks), neither you nor the bot is "
                             "asked to order cards put into a graveyard together (Balustrade Spy milling a library): "
                             "they keep the order the effect put them there, the rule the bots trained with. In a game "
                             "with such a card both players are asked, you in one step. Any other card ordering you are "
                             "asked (a library order, a put-back) is one step too. Leave the option out to be asked "
                             "card by card")
    parser.add_argument("--planned-line", action="store_true",
                        help="manabrew, London human engine, with --advisor: the advisor panel also shows the model's "
                             "own line from your decision, played forward on a copy of the game: its top choice at "
                             "each of your steps, the opponent's priority passed for them, until the opponent has "
                             "another choice, a hidden card or a random outcome would be seen, or the turn ends (at "
                             "most 8 of your choices); and whether that line wins this turn. It assumes the opponent "
                             "does not respond; it is not a search")
    parser.add_argument("--bot-windows", action="store_true",
                        help="manabrew, London human engine: the bot plays on the priority windows its model trained "
                             "with (action-windows-v1): it is offered a window wherever it has a real action, in every "
                             "step and while holding priority, so it can respond in upkeep, draw, combat and the end "
                             "step. Only for a bot trained on those windows (a pilot chain on action-windows-v1); "
                             "every earlier bot trained on the HarnessV2 windows")
    parser.add_argument("--bot-native", action="store_true",
                        help="manabrew, London human engine: the bot answers its block declarations, card "
                             "arrangements, selection orders and trigger orders as it trained: each of the "
                             "engine's own questions is put to its model and sampled once. Without it those "
                             "come to the bot as one grouped decision scored by completion proposals, as on the "
                             "rated board")
    parser.add_argument("--keep-mana-autopass", action="store_true",
                        help="with --full-priority: the session keeps passing windows with only mana abilities itself "
                             "(no client countdown; the client's Full control then has nothing to act on)")
    parser.add_argument("--player-history", type=Path, help="record games with the portable player's session profile")
    parser.add_argument("--basilisk-fast", action="store_true", help="use Fast search for the London bot seat")
    parser.add_argument("--basilisk-deep", action="store_true", help="use deeper Basilisk 4 search")
    parser.add_argument("--basilisk-branching", action="store_true",
                        help=f"enable Branching with {BRANCH_MINUTES} minutes each across a Basilisk 4 match")
    parser.add_argument("--best-of-three", action="store_true",
                        help=f"portable Basilisk 4 match, {BANK_MINUTES} minutes each with Fast or Deep")
    args = parser.parse_args(argv)
    if (args.basilisk_deep or args.best_of_three) and not (args.basilisk_fast and args.opponent == "basilisk-4"):
        parser.error("--basilisk-deep and --best-of-three require --opponent basilisk-4 and --basilisk-fast")
    if args.basilisk_branching and (not args.best_of_three or args.basilisk_deep):
        parser.error("--basilisk-branching requires --best-of-three and cannot be combined with --basilisk-deep")
    if args.best_of_three:
        if not args.player_history:
            parser.error("--best-of-three requires --player-history")
        args.games = 3
    if args.player_history and args.client != "manabrew":
        parser.error("--player-history needs --client manabrew")
    if args.basilisk_fast and not (args.bot_native and args.bot_windows and args.full_priority
                                  and args.auto_graveyard_order):
        parser.error("--basilisk-fast needs native bot choices, bot windows, full priority and graveyard ordering")
    if args.pace < 0:
        parser.error("--pace must be 0 or more")
    if (args.full_priority or args.auto_graveyard_order) and args.client != "manabrew":
        parser.error("--full-priority and --auto-graveyard-order need --client manabrew (the engine is told the "
                     "person's seat for each game)")
    if args.bot_windows and args.client != "manabrew":
        parser.error("--bot-windows needs --client manabrew (the engine is told the bot's seat for each game)")
    if args.bot_native and args.client != "manabrew":
        parser.error("--bot-native needs --client manabrew (the engine is told the bot's seat for each game)")
    if args.planned_line and not (args.advisor and args.client == "manabrew"):
        parser.error("--planned-line needs --advisor and --client manabrew (the London human engine plays the line)")
    if args.keep_mana_autopass and not args.full_priority:
        parser.error("--keep-mana-autopass only goes with --full-priority")
    if args.exclude_decks:
        from .manabrew import decks as board_decks
        left_out = [d.strip() for d in args.exclude_decks.split(",") if d.strip()]
        try:
            board_decks.exclude(left_out)
        except ValueError as exc:
            parser.error(f"--exclude-decks: {exc}")
        named = {d.strip() for d in (args.decks or "").split(",") if d.strip()} | {args.opponent_deck}
        if named & set(left_out):
            parser.error(f"--decks and --opponent-deck name an excluded deck: {', '.join(sorted(named & set(left_out)))}")
    if args.client == "manabrew":
        from .manabrew import ws as manabrew_ws
        try:
            manabrew_ws.require_loopback(args.relay_url, args.allow_remote_relay)
        except ValueError as exc:
            parser.error(str(exc))

    name = args.name or datetime.now().strftime("session-%Y%m%d-%H%M%S")
    out = args.out.resolve()
    run_dir = out / "runs" / name
    if run_dir.exists():
        raise SystemExit(f"{run_dir} exists; choose another --name")
    local = json.loads(args.local.read_text(encoding="utf-8"))
    python = local.get("PYTHON") or sys.executable
    board = definition.load_benchmark(args.benchmark)
    config_doc = build_config(benchmark_dir=board, local=local, opponent=args.opponent, games=args.games,
                              run_dir=run_dir, python=python, decision_log=out / "decision-logs",
                              bank_minutes=args.bank_minutes,
                              decks=[d.strip() for d in args.decks.split(",")] if args.decks else None)
    if args.best_of_three:
        # The arena measures entire relay calls, including pacing and Autopass.
        # Replenish its safety budget so repeated countdowns can't outrun the
        # real match clock. Neither player's actual bank gets an increment.
        config_doc["time_control"].update(bank_ms=3_600_000, max_decision_ms=3_600_000,
                                          engine_step_ms=3_600_000, increment_ms=AUTOPASS_LIMIT_MS)
    config_path = out / "runs" / f"{name}.config.json"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config_doc, indent=1) + "\n", encoding="utf-8")
    config = runner.TournamentConfig.from_json(config_doc)

    stop = threading.Event()
    if not args.no_record:
        cold = args.cold or out / "engine-records" / "cold"
        path, digest = recording_settings(out, cold)
        os.environ[engine_records.CONFIG_ENV], os.environ[engine_records.HASH_ENV] = str(path), digest
        threading.Thread(target=collect_locally, args=(stop,), daemon=True).start()
    else:
        os.environ.pop(engine_records.CONFIG_ENV, None)
        os.environ.pop(engine_records.HASH_ENV, None)

    advisor = None
    args.line_scorer = None
    if args.planned_line:
        args.line_scorer, _ = advisor_scorer(benchmark_dir=args.benchmark, local=local, name=args.advisor,
                                             run_dir=run_dir)
    if args.advisor:
        advisor = start_advisor(benchmark_dir=args.benchmark, local=local, name=args.advisor, run_dir=run_dir,
                                label=args.advisor_label or None)
        print(f"  advisor: {advisor.label} ({args.advisor}) reads your decisions; advised play\n", flush=True)
    games_total = 2 * config_doc["pairs_per_matchup"]
    # Both seats log to one directory as <game_id>.<seat>.jsonl, the layout the misplay review converter reads.
    # The arena config deliberately omits display metadata. Use the board for the table's seat label.
    shown = board.bot(args.opponent).display.label
    hub = Hub(log_dir=out / "decision-logs", games_total=games_total, opponent=shown, banner=args.game_banner or None,
              evaluation_history=bool(args.player_history and not args.advisor),
              label=(f"Best of three, {BRANCH_MINUTES if args.basilisk_branching else BANK_MINUTES} minutes each"
                     if args.best_of_three else
                     f"{games_total} games vs {args.opponent}, {args.bank_minutes}-minute bank"),
              record_root=None if args.no_record else out / "engine-records" / "hot",
              real_action_stops=args.client == "manabrew", advisor=advisor, full_priority=args.full_priority,
              bot_windows=args.bot_windows,
              auto_graveyard_order=args.auto_graveyard_order,
              client_autopass=args.full_priority and not args.keep_mana_autopass,
              stop_nonland_mana=bool(args.player_history) and not args.keep_mana_autopass)
    server = make_server(hub, port=args.port)
    host, port = server.server_address[:2]
    os.environ[relay.URL_ENV] = f"http://{host}:{port}"
    os.environ[relay.TOKEN_ENV] = server.token
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://{host}:{port}/?t={server.token}"
    print(f"\n  Play here: {url}\n", flush=True)
    print(f"  run: {run_dir}\n  config: {config_path}\n", flush=True)
    if args.client == "manabrew":
        return play_picked_games(args, config_doc, hub, server, stop, out=out, name=name, shown=str(shown))
    if not args.no_browser:
        webbrowser.open(url)
    started = time.monotonic()
    try:
        summary = runner.run_tournament(config, run_secret=RunSecret.generate(), allocation=Allocation.unmeasured(1),
                                        on_game=page_closer(hub))
        print(f"tournament published: {summary.tournament_dir} status {summary.status}, "
              f"{summary.games_total} games, {round((time.monotonic() - started) / 60)} minutes", flush=True)
    finally:
        hub.close_advisor()
        stop.set()
        server.shutdown()
    return 0
