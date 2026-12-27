"""Unrated host regression for the pinned December board. Full preflight is opt-in."""

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "python"))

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
        assert any(c["candidate_id"] == answer.candidate_id for c in decision["candidates"])
        self.choices += 1
        return answer


def one_reset(config, pin, pairs):
    # Resolve the full public domain, even when running just one of the resets.
    index, pair = next((i, pair) for i, pair in enumerate(pairs) if {d.name for d in pair} == set(PAIR))
    with schedule._engine(config) as engine:
        hello = schedule._hello(engine, pin, config)
        decks = schedule._resolve_decks(config, hello)
        rules = schedule._resolve_rules(config, hello, decks)
        schedule._reset_pairing(engine, config, FIXTURE, index, pair, decks, rules, hello)
        return schedule.RunSetup(hello, decks, rules, schedule._native_id_extensions(config, hello))


def play(config, pin, setup, context):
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
    return result.game_digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--full-preflight", action="store_true", help="run all 2,145 arena resets")
    args = parser.parse_args()
    if not __debug__:
        parser.error("assertions must be enabled")
    board = load_benchmark(ROOT / "benchmarks/standard-metagame-v1")
    raw = board.tournament_config("unrated-fixture")
    raw["engine"]["command"] = ["bash", str(HERE.parent / "scripts/engine.sh"),
                                "--build", str(args.build.resolve()), "--db", str(args.db.resolve())]
    config = TournamentConfig.from_json(raw)
    pin = schedule.EnginePin()
    pairs = config.preflight_deck_pairs()
    assert len(pairs) == 2145
    started = time.monotonic()
    if args.full_preflight:
        setup = schedule.preflight(config, FIXTURE, pin=pin)
    else:
        setup = one_reset(config, pin, pairs)
    assert setup.engine.name == "xmage-spellbench-standard-2026-12"
    print(json.dumps({"preflight_resets": len(pairs) if args.full_preflight else 1,
                      "total_pairings": len(pairs), "seconds": round(time.monotonic() - started, 3),
                      "engine": setup.engine.to_json()}), flush=True)
    contexts = [c for c in schedule.schedule(config, FIXTURE)
                if c.pair_slot == 0 and {d.name for d in c.decks} == set(PAIR)]
    assert {tuple(d.name for d in c.decks) for c in contexts} == {PAIR, PAIR[::-1]} and len(contexts) == 2
    for context in contexts:
        digest = play(config, pin, setup, context)
        if play(config, pin, setup, context) != digest:
            raise AssertionError("fresh engine replay diverged")


if __name__ == "__main__":
    main()
