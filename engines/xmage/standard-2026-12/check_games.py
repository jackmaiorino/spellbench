"""Unrated host regression for the pinned December board. Full preflight is opt-in."""

import argparse
import hashlib
import json
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "python"))

from spellbench import wire
from spellbench.arena import schedule
from spellbench.arena.config import TournamentConfig
from spellbench.arena.drivers import BuiltinDriver
from spellbench.bench.definition import load_benchmark
from spellbench.host.game import play_game
from spellbench.run_secret import RunSecret

# Public, repeatable fixture inputs. Never use these for tournament games.
FIXTURE = RunSecret.from_hex("12" * 32)
PAIR = ("4c Control", "Dimir Midrange")


class CheckedSeat(BuiltinDriver):
    def __init__(self, bot, seat, own):
        super().__init__(bot)
        self.seat = seat
        self.own = own
        self.choices = 0
        self.kinds = Counter()

    def start(self, game_start, *, timeout_s):
        assert game_start["seat"] == self.seat
        assert game_start["own_deck"] == self.own.to_json()
        assert game_start["opponent_deck"] is None
        assert game_start["rules"]["opponent_decklist"] == "hidden"
        super().start(game_start, timeout_s=timeout_s)

    def choose(self, choose, *, timeout_s):
        # play_game's live validator checks hidden zones, object references,
        # candidate order and the action echo on the real engine stream.
        decision = choose["decision"]
        assert decision["acting_seat"] == self.seat
        answer = super().choose(choose, timeout_s=timeout_s)
        chosen, = (c["semantic"] for c in decision["candidates"] if c["candidate_id"] == answer.candidate_id)
        self.choices += 1
        self.kinds[chosen["kind"]] += 1
        if chosen["kind"] == "order_pick" and chosen["purpose"] == "triggers":
            self.kinds["order_pick: trigger with objects" if chosen["item"]["trigger"]["event_objects"]
                       else "order_pick: trigger without objects"] += 1
        return answer


def check_pair(config, pin, pairs, index):
    # Keep the original ordinal, secret, reset binding and full public domain.
    # Each process gets its own DB directory. An engine that fails to exit and
    # clean up cannot silently accumulate copies during a long preflight.
    with tempfile.TemporaryDirectory(prefix="standard-reset-") as work:
        launch = replace(config, engine_command=(*config.engine_command, "--work", work))
        with schedule._engine(launch) as engine:
            hello = schedule._hello(engine, pin, config)
            decks = schedule._resolve_decks(config, hello)
            rules = schedule._resolve_rules(config, hello, decks)
            schedule._reset_pairing(engine, config, FIXTURE, index, pairs[index], decks, rules, hello)
            packet = wire.canonical_json_dumps([engine.last_request, engine.last_response])
            digest = hashlib.sha256(packet).digest()
        # The host protocol deliberately abstracts exit codes. Here we also check
        # the launcher's cleanup after the host has closed this real subprocess.
        if engine._peer._proc.returncode != 0 or any(Path(work).iterdir()):
            raise RuntimeError(f"reset {index}: engine did not exit cleanly and remove its private database")
    setup = schedule.RunSetup(hello, decks, rules, schedule._native_id_extensions(config, hello))
    return setup, digest


def reset_batch(config, pin, pairs, indices, workers):
    started = time.monotonic()
    digest = hashlib.sha256()
    if not indices:
        raise ValueError("empty preflight batch")
    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        # map returns results in ordinal order even when processes finish out of order.
        results = pool.map(lambda i: check_pair(config, pin, pairs, i), indices)
        for completed, (setup, value) in enumerate(results, 1):
            digest.update(value)
            if completed % 100 == 0:
                print(f"Verified {completed} of {len(indices)} resets", file=sys.stderr, flush=True)
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    assert completed == len(indices)
    print(json.dumps({"preflight_resets": completed, "total_pairings": len(pairs),
                      "workers": workers, "seconds": round(time.monotonic() - started, 3),
                      "exchange_digest": digest.hexdigest(), "engine": setup.engine.to_json()}), flush=True)
    return setup, digest.digest()


def preflight(config, pin, full, workers):
    pairs = config.preflight_deck_pairs()
    assert len(pairs) == len({frozenset(pair) for pair in pairs}) == 2145
    assert all(bot.type == "builtin" for bot in config.bots)
    pair = next(i for i, decks in enumerate(pairs) if {d.name for d in decks} == set(PAIR))
    if workers == 1:
        if full:
            return schedule.preflight(config, FIXTURE, pin=pin)
        return reset_batch(config, pin, pairs, [pair], 1)[0]

    # Use identical inputs for the timing screen. Include a mirror with a new card.
    mirror = next(i for i, decks in enumerate(pairs) if all(d.name == "Grixis Control" for d in decks))
    sample = list(dict.fromkeys([pair, mirror, *range(workers)]))[:workers]
    setup, baseline = reset_batch(config, pin, pairs, sample, 1)
    _, trial = reset_batch(config, pin, pairs, sample, workers)
    if trial != baseline:
        raise AssertionError("concurrency changed a preflight exchange")
    if full:
        return reset_batch(config, pin, pairs, range(len(pairs)), workers)[0]
    return setup


def play(config, pin, setup, context, kinds=None):
    game = schedule.game_setup(config, setup, context, FIXTURE)
    seats = {seat: CheckedSeat(bot, seat, game.own_decks[i])
             for i, (seat, bot) in enumerate(context.seat_specs)}
    started = time.monotonic()
    try:
        with schedule._engine(config) as engine:
            schedule._hello(engine, pin, config)
            result = play_game(game, engine=engine, seats=seats)
            assert result.classification == "natural" and result.adjudication is None, result
    finally:
        for driver in seats.values():
            driver.close()
    counts = [driver.choices for driver in seats.values()]
    assert min(counts) > 0 and sum(counts) == result.step_count == result.decisions_checked
    print(json.dumps({"decks": [deck.name for deck in game.own_decks], "steps_by_seat": counts,
                      "seconds": round(time.monotonic() - started, 3), "digest": result.game_digest,
                      "classification": result.classification}), flush=True)
    if kinds is not None:
        kinds.extend(driver.kinds for driver in seats.values())
    return result.game_digest


def every_list(config, pin, setup, contexts, workers):
    """One game per two neighbors in the pool, so that every list is played. Names every game that fails."""
    names = [deck.name for deck in config.deck_pool]
    pairs = list(zip(names[::2], [*names[1::2], names[-1]], strict=True))  # an odd pool ends in a mirror
    games = [c for c in contexts if c.pair_slot == 0 and tuple(d.name for d in c.decks) in pairs]
    assert len(games) == len(pairs) and {name for pair in pairs for name in pair} == set(names)
    kinds = []

    def attempt(context):
        try:
            play(config, pin, setup, context, kinds)
        except Exception as error:  # the others still tell something
            return f"{' against '.join(d.name for d in context.decks)}: {error!r}"

    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        failed = [line for line in pool.map(attempt, games) if line]
    print(json.dumps({"lists": len(names), "games": len(games), "workers": workers,
                      "seconds": round(time.monotonic() - started, 3),
                      "choices": dict(sorted(sum(kinds, Counter()).items()))}), flush=True)
    assert not failed, "\n".join(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--full-preflight", action="store_true", help="run all 2,145 arena resets")
    parser.add_argument("--preflight-workers", type=int, default=1,
                        help="compare this many independent workers against serial on the same resets")
    parser.add_argument("--every-list", type=int, default=0, metavar="WORKERS",
                        help="also play one game with every list, this many at a time")
    args = parser.parse_args()
    if not 1 <= args.preflight_workers <= 8:
        parser.error("use 1 to 8 preflight workers")
    if not 0 <= args.every_list <= 8:
        parser.error("play at most 8 games at a time")
    if not __debug__:
        parser.error("assertions must be enabled")
    board = load_benchmark(ROOT / "benchmarks/standard-metagame-v1")
    raw = board.tournament_config("unrated-fixture")
    raw["engine"]["command"] = ["bash", str(HERE.parent / "scripts/engine.sh"),
                                "--build", str(args.build.resolve()), "--db", str(args.db.resolve())]
    config = TournamentConfig.from_json(raw)
    pin = schedule.EnginePin()
    setup = preflight(config, pin, args.full_preflight, args.preflight_workers)
    assert setup.engine.name == "xmage-spellbench-standard-2026-12"
    scheduled = schedule.schedule(config, FIXTURE)
    contexts = [c for c in scheduled if c.pair_slot == 0 and {d.name for d in c.decks} == set(PAIR)]
    assert {tuple(d.name for d in c.decks) for c in contexts} == {PAIR, PAIR[::-1]} and len(contexts) == 2
    for context in contexts:
        digest = play(config, pin, setup, context)
        if play(config, pin, setup, context) != digest:
            raise AssertionError("fresh engine replay diverged")
    if args.every_list:
        every_list(config, pin, setup, scheduled, args.every_list)


if __name__ == "__main__":
    main()
