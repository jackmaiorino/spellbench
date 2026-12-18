"""Portable clock contract, with tiny local clocks and no model, browser or native binary."""

import contextlib
import io
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))
sys.path.insert(0, str(ROOT / "integrations/mtg_kernel/london_human"))

import kernel_engine_london_human_v1 as engine  # noqa: E402
from spellbench.human import match_clock as clock, session  # noqa: E402
from spellbench.human.history import History  # noqa: E402
from spellbench.human.manabrew import host  # noqa: E402
from spellbench.human.server import Conceded, Hub  # noqa: E402


class MatchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "match.sqlite"

    def hub(self, bank=1000):
        hub = Hub()
        hub.match_clock = clock.MatchClock.create(self.path, bank)
        self.addCleanup(hub.match_clock.close)
        hub.match_clock.start_game("g")
        hub.game_start({"game_id": "g", "seat": "p1"})
        hub.pending = {"seq": 13, "candidates": [{"id": 3, "kind": "play_land"}]}
        return hub

    def test_pacing_reconnect_invalid_answer_and_exact_deadline(self):
        self.assertIsNone(clock.snapshot(self.path))
        hub = self.hub()
        bridge = Mock(hub=hub, fallback_seq=None)
        with patch.object(clock.time, "monotonic_ns") as now, patch.object(host.prompts, "build",
                                                                          return_value=({"type": "menu"}, None)):
            now.return_value = 7_000 * clock.MS
            self.assertIsNone(clock.snapshot(self.path)["active"])
            host.Bridge._send_prompt(bridge, hub.pending, {})
            now.return_value += 800 * clock.MS
            self.assertTrue(hub.answer_with(13, 1))
            hub.presented(13)
            self.assertEqual(clock.snapshot(self.path)["human_ms"], 200)
            now.return_value += 200 * clock.MS
            self.assertTrue(hub.answer_with(13, 3))
        self.assertIsNone(hub.pending)
        self.assertEqual(hub.game_over["reason"], "forfeit:timeout")
        self.assertEqual(hub.game_over["winner"], "p0")
        self.assertEqual(clock.snapshot(self.path)["winner"], "bot")

    def test_first_answer_stops_clock_and_cannot_be_replaced(self):
        hub = self.hub()
        hub.pending["context"] = {"kind": "priority"}
        hub.pending["candidates"].append({"id": 4, "kind": "pass"})
        with hub.cond, patch.object(clock.time, "monotonic_ns", return_value=0) as now:
            hub.presented(13)
            now.return_value = 999 * clock.MS
            self.assertIsNone(hub.answer_with(13, 3))
            now.return_value = 1001 * clock.MS
            self.assertEqual(hub.answer_with(13, 4), "stale decision")
            self.assertEqual(hub.pass_turn(13), "stale decision")
            self.assertEqual(hub.pass_with(13), "stale decision")
            self.assertEqual(hub.plan_with(13, {"kind": "attack"}), "stale decision")
            self.assertEqual(hub.control("skip_turn", {}), "stale decision")
            self.assertEqual(hub.answer, 3)
            self.assertIsNone(hub.plan)
            self.assertIsNone(hub.skip)
            self.assertEqual(clock.snapshot(self.path)["human_ms"], 1)

    def test_natural_result_survives_late_disconnect_or_concession(self):
        hub = self.hub()
        for game, late in (("g", "connection_lost"), ("g2", "conceded")):
            if game == "g2":
                hub.match_clock.start_game(game)
            row = dict(game_id=game, classification="natural", winner="p1", reason="game_over")
            final = dict(game_id=game, reason=late, seat="p1", result="loss")
            result = session.match_result(hub.match_clock, row, final, "p1")
            self.assertEqual((result["classification"], result["winner"]), ("natural", "p1"))
            self.assertEqual((final["result"], final["reason"]), ("win", "game_over"))
            self.assertIsNone(session.person_end(final, None))
        self.assertEqual(result["match"]["winner"], "human")

    def test_concurrent_concession_cannot_add_time_to_the_bank(self):
        hub = self.hub(clock.BANK_MS)
        with patch.object(clock.time, "monotonic_ns", return_value=10) as now:
            with self.assertRaises(clock.GameStopped):
                with hub.match_clock.search("g", Mock()):
                    now.return_value = 9  # end_game sampled first, then waited for the lock
                    hub.match_clock.end_game("g")
        self.assertEqual(clock.snapshot(self.path)["bot_ms"], clock.BANK_MS)

    def test_no_click_required(self):
        hub = self.hub(35)
        ended = threading.Event()

        def choose():
            try:
                hub.choose({"game_id": "g"})
            except Conceded:
                ended.set()

        with patch.object(hub, "_begin", return_value=("human", None)):
            thread = threading.Thread(target=choose, daemon=True)
            thread.start()
            hub.presented(13)
            self.assertTrue(ended.wait(3))
            thread.join(1)
        self.assertEqual(clock.snapshot(self.path)["human_ms"], 0)
        self.assertEqual(hub.results[-1]["reason"], "forfeit:timeout")

    def test_seat_swap_dead_time_and_game_three(self):
        hub = self.hub()
        match = hub.match_clock
        with patch.object(clock.time, "monotonic_ns") as now:
            now.return_value = 0
            hub.presented(13)
            now.return_value = 200 * clock.MS
            self.assertIsNone(hub.answer_with(13, 3))
            match.end_game("g")
            one = match.finish("g", "human")
            now.return_value = 3_600_000 * clock.MS
            match.start_game("g2")
            with self.assertRaises(ValueError):
                match.present("g")
            other = clock.MatchClock(self.path)
            self.addCleanup(other.close)
            with other.search("g2", Mock()) as budget:
                self.assertEqual(budget, 12)
                now.return_value += 300 * clock.MS
                self.assertEqual(clock.snapshot(self.path)["active"], "bot")
            match.end_game("g2")
            two = match.finish("g2", "bot")
            self.assertEqual((two["human_ms"], two["bot_ms"]), (800, 700))
            self.assertEqual(two["match_id"], one["match_id"])
            match.start_game("g3")
            match.end_game("g3")
            three = match.finish("g3", None)
            self.assertEqual((three["winner"], three["reason"]), ("draw", "games"))
            with self.assertRaises(ValueError):
                match.start_game("g4")

    def test_watchdog_interrupts_blocked_native_read_and_overrides_ledger(self):
        hub = self.hub(40)
        killed = threading.Event()
        with self.assertRaises(clock.GameStopped):
            with hub.match_clock.search("g", killed.set):
                self.assertTrue(killed.wait(3))
                raise OSError("native bridge closed")
        outcome = session.match_result(hub.match_clock, {"game_id": "g", "classification": "halted"}, None, "p1")
        self.assertEqual((outcome["winner"], outcome["reason"]), ("p1", "forfeit:timeout"))
        self.assertEqual(outcome["match"]["winner"], "human")
        self.assertEqual(outcome["match"]["bot_ms"], 0)

    def test_grouped_and_reset_questions_exclude_preflight(self):
        match = clock.MatchClock.create(self.path)
        self.addCleanup(match.close)
        match.start_game("g")
        e = object.__new__(engine.KernelEngine)
        e.fast = engine.FastPolicy(self.root, "identity", True, match, "g")
        e.fast_seat = "p0"
        e.current = {"step": 1, "extensions": {engine.FLAT: {"card_db_hash": "db"}}}
        e.provenance = {"card_pool_identity": "pool/carddb-db"}
        e.fast_counters = dict.fromkeys(engine.FAST_COUNTERS, 0)
        e.peer = Mock()
        e.write_native = Mock()

        def answer(question):
            counters = {**e.fast_counters, "questions": e.fast_counters["questions"] + 1}
            if question["game_id"] == "g":
                self.assertEqual(clock.snapshot(self.path)["active"], "bot")
                self.assertGreater(question["search_budget_ms"], 0)
            else:
                self.assertIsNone(clock.snapshot(self.path)["active"])
                self.assertNotIn("search_budget_ms", question)
            return dict(response_type="private_fast", game_id=e.game, step=1, seat="p0",
                        model_state_sha256="identity", candidate_id=3, counters=counters)

        e.peer.request.side_effect = answer
        with patch.object(engine, "acting_player", return_value="p0"):
            e.game = "preflight"
            e.fast_pick("ordinary", [3])
            e.game = "g"
            for kind in ("ordinary", "block", "trigger_order", "sacrifice"):
                e.fast_pick(kind, [3])
                self.assertIsNone(clock.snapshot(self.path)["active"])
        e.peer.child.kill.assert_not_called()

    def test_concession_stops_search_and_fault_does_not_award_a_win(self):
        hub = self.hub(60_000)
        killed = threading.Event()
        with self.assertRaises(clock.GameStopped):
            with hub.match_clock.search("g", killed.set):
                hub.concede("connection_lost")
                self.assertTrue(killed.wait(3))
        self.assertTrue(killed.is_set())
        row = {"game_id": "g", "classification": "halted"}
        first = session.match_result(hub.match_clock, row, hub.results[-1], "p1")
        self.assertEqual((first["reason"], first["winner"]), ("connection_lost", "p0"))
        self.assertFalse(first["match"]["over"])
        hub.match_clock.start_game("g2")
        second = session.match_result(hub.match_clock, {**row, "game_id": "g2"}, None, "p0")
        self.assertEqual(second["match"]["reason"], "interrupted")
        self.assertEqual(second["match"]["bot_wins"], 1)
        self.assertIsNone(second["match"]["winner"])

    def test_cli_rejects_incompatible_settings(self):
        for extra in (["--best-of-three"], ["--basilisk-deep"], ["--basilisk-fast", "--opponent",
                      "basilisk-3", "--best-of-three"]):
            with self.assertRaises(SystemExit) as error, contextlib.redirect_stderr(io.StringIO()):
                session.main(["--out", str(self.root), "--local", "unused", *extra])
            self.assertEqual(error.exception.code, 2)

    def test_session_locks_decks_and_persists_early_clinch(self):
        (self.root / "runs").mkdir()
        profile = dict(model="Basilisk 4", model_sha256="a" * 64, mode="evaluation",
                       search_mode="deep", play_policy="sampled",
                       settings=dict(advisor=False, best_of_three=True, bank_minutes=25))
        (self.root / "player.json").write_text(json.dumps(profile), encoding="utf-8")
        args = SimpleNamespace(decks="Burn", opponent_deck="random", games=3, relay_url="", relay_key="",
                               room_name="Game", allow_remote_relay=False, pace=0, opponent="basilisk-4",
                               full_priority=True, auto_graveyard_order=False, best_of_three=True, advisor="",
                               basilisk_deep=True, basilisk_fast=True, player_history=self.root)
        hub, bridge = Hub(evaluation_history=True), Mock()
        bridge.next_start.side_effect = [dict(human_pick="Burn", picked_name="Burn", game_id="local1"),
                                         dict(human_pick="Spy", picked_name="Spy", game_id="local2")]
        decks = []

        def run(doc, run_secret, on_game, **kwargs):
            i = len(decks)
            seat = f"p{i}"
            decks.append((doc["decks"][i]["catalog_id"], doc["decks"][1 - i]["catalog_id"]))
            game_id = run_secret.game_id(0)
            self.assertEqual(doc["engine"]["command"][-4:], ["--basilisk-deep", "--match-clock",
                                                              str(self.path), game_id])
            hub.game_start({"game_id": game_id, "seat": seat})
            on_game(Mock(to_json=lambda: dict(game_id=game_id, classification="natural", outcome="win",
                                              reason="game_over", winner=seat)))

        base = dict(engine={"command": []}, bots=[dict(name="basilisk-4", command=[])])
        with patch.object(host, "Bridge", return_value=bridge), patch.object(session.runner, "run_tournament", run), \
                patch.object(session.runner.TournamentConfig, "from_json", side_effect=lambda d: d):
            code = session.play_picked_games(args, base, hub, Mock(), threading.Event(), out=self.root,
                                             name="match", shown="Basilisk 4")
        self.assertEqual(code, 0)
        self.assertEqual(decks[0], decks[1])
        receipt = History(self.root).overview("local2")["receipt"]["match"]
        self.assertEqual((receipt["reason"], receipt["winner"], receipt["human_wins"]), ("wins", "human", 2))
        self.assertEqual({k: v for k, v in receipt.items() if k != "match_id"}, clock.snapshot(self.path))
