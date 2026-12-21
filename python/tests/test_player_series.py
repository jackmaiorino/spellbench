"""Portable best-of-three boundaries without an engine, model or browser."""

import contextlib
import io
import json
import runpy
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from spellbench.human import basilisk, history, match_clock, player
from spellbench.human.manabrew.host import HOST_NAME
from spellbench.human.manabrew.local_room import LocalRoom

SUMMARY = Path(__file__).resolve().parents[2] / "tools/basilisk/summarize.py"


class PlayerSeries(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.data = Path(temporary.name)
        bundle = {"london": "a" * 40, "hand_knowledge": "hand_knowledge_by_name_v2",
                  "payment_policy": "preserve_duals_v1", "version": "play-test", "files": {"bin/london_bridge.exe": "b" * 64}}
        (self.data / "bundle.json").write_text(json.dumps(bundle))
        self.options = basilisk.Options(policy="deep", best_of_three=True, deck="random")
        self.writer = history.History(self.data)
        self.controller = player.Controller(self.data, history.History(self.data), None)
        self.controller.options = self.options
        self.path = self.data / "match.sqlite"
        self.clock = match_clock.MatchClock.create(self.path)
        self.addCleanup(self.clock.close)
        self.room = self.controller.room = LocalRoom(
            "Basilisk 4", human_deck="Burn", opponent_deck="random", pending_save=self.controller.history.has_pending,
            match_snapshot=lambda: match_clock.snapshot(self.path))

    def test_compatible_options_and_command(self):
        self.assertEqual(basilisk.Options().policy, "fast")
        self.assertFalse(basilisk.Options().best_of_three)
        for changes in ({"model": "3", "policy": "deep"}, {"model": "3", "best_of_three": True},
                        {"policy": "argmax", "best_of_three": True}, {"policy": "sampled", "best_of_three": True},
                        {"policy": "branching"}, {"policy": "branching", "model": "3", "best_of_three": True},
                        {"best_of_three": 1}, {"best_of_three": "false"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                basilisk.Options(**changes)
        for timed in (True, False):
            for policy in (("fast", "deep", "branching") if timed else ("fast", "deep")):
                options = basilisk.Options(policy=policy, best_of_three=timed, mode="practice", deck="random")
                with patch.object(basilisk, "configure", return_value={}):
                    args, _ = basilisk.command(self.data, self.data, self.data, self.room, "ws://local", options, 16)
                self.assertTrue({"--advisor", "--bot-native", "--basilisk-fast"} <= set(args))
                self.assertEqual("--basilisk-deep" in args, policy == "deep")
                self.assertEqual("--basilisk-branching" in args, policy == "branching")
                self.assertEqual("--best-of-three" in args, timed)
                self.assertEqual(args[args.index("--games") + 1], "3" if timed else "16")
                self.assertEqual(args[args.index("--opponent-deck") + 1], "random")
                profile = json.loads((self.data / "player.json").read_bytes())
                self.assertEqual(profile["search_mode"], policy)
                self.assertIs(profile["settings"]["best_of_three"], timed)
                self.assertEqual(profile["settings"]["bank_minutes"], 25 if policy == "branching" else 45 if timed else 30)

    def deal(self, bot="Spy"):
        self.room.room = {"room_id": "room"}
        self.room.player = "Guest"
        self.room.seats = {"Guest": {"ready": True, "selected_deck_name": "Burn"},
                           self.room.bot: {"ready": True, "selected_deck_name": bot}}
        self.room._deal_if_ready()

    def begin(self):
        self.deal()
        game = self.room.game["game_id"]
        self.clock.start_game(game)
        attempt = self.writer.start(**self.options.profile(self.data), human_deck="Burn", opponent_deck="Spy",
                                    human_seat="p0" if self.room.human_first else "p1", local_game_id=game)
        return game, attempt

    def finish_round(self, winner):
        game, attempt = self.begin()
        human = "p0" if self.room.human_first else "p1"
        bot = "p1" if self.room.human_first else "p0"
        self.clock.end_game(game)
        self.room._message(HOST_NAME, {"type": "EndGame", "game_id": game})
        receipt = self.clock.finish(game, winner)
        self.assertNotIn("chooser", receipt)
        self.writer.finish(attempt, classification="natural", reason="game_over",
                           winner={"human": human, "bot": bot, None: None}[winner], match=receipt)
        return game

    def test_after_a_loss_choose_before_dealing_and_never_change_the_fixed_lobby_order(self):
        game = self.finish_round("bot")
        self.assertEqual(self.controller.status()["match"]["chooser"], "human")
        for invalid in (None, 0, 1, "false", []):
            with self.assertRaisesRegex(ValueError, "play first or draw first"):
                self.controller.rematch(game, "Burn", play_first=invalid)
        self.assertEqual(self.room.round, 1)
        self.controller.rematch(game, "Burn", play_first=True)
        with self.assertRaises(ValueError):
            self.controller.rematch(game, "Burn", play_first=False)
        with patch.object(self.room, "_send") as sent:
            game = self.finish_round("human")
        starts = {c.args[0]: c.kwargs for c in sent.call_args_list if c.args[1] == "GameStarted"}
        self.assertTrue(starts[HOST_NAME]["human_first"])
        self.assertNotIn("human_first", starts["Guest"])
        self.assertEqual(starts["Guest"]["player_order"], ["Guest", self.room.bot])
        self.assertEqual(self.controller.history.overview(game)["receipt"]["human_seat"], "p0")
        self.assertEqual(self.controller.status()["match"]["chooser"], "bot")
        with self.assertRaisesRegex(ValueError, "cannot choose"):
            self.controller.rematch(game, "Burn", play_first=True)
        self.controller.rematch(game, "Burn")
        self.assertFalse(self.controller.status()["human_first"])
        self.assertEqual(self.room.round, 3)

    def test_draw_keeps_the_chooser_even_when_they_played_second(self):
        game = self.finish_round("bot")
        self.controller.rematch(game, "Burn", play_first=False)
        self.assertFalse(self.controller.status()["human_first"])
        game = self.finish_round(None)
        self.assertEqual(self.controller.status()["match"]["chooser"], "human")
        self.controller.rematch(game, "Burn", play_first=True)
        self.assertTrue(self.controller.status()["human_first"])
        self.finish_round("human")
        self.assertFalse(self.controller.status()["can_rematch"])

    def test_bot_keeps_the_choice_after_a_draw(self):
        game = self.finish_round("human")
        self.controller.rematch(game, "Burn")
        game = self.finish_round(None)
        self.assertEqual(self.controller.status()["match"]["chooser"], "bot")
        self.controller.rematch(game, "Burn")
        self.assertFalse(self.controller.status()["human_first"])

    def test_human_can_take_the_draw_in_game_three_after_winning_then_losing(self):
        game = self.finish_round("human")
        self.controller.rematch(game, "Burn")
        game = self.finish_round("bot")
        self.assertEqual(self.controller.status()["match"]["chooser"], "human")
        self.controller.rematch(game, "Burn", play_first=False)
        self.assertFalse(self.controller.status()["human_first"])

    def test_locked_decks_rematch_save_race_and_early_clinch(self):
        for number in (1, 2):
            game, attempt = self.begin()
            self.assertEqual(self.controller.status()["matchup"], ["Burn", "Spy"])
            self.clock.end_game(game)
            self.room._message(HOST_NAME, {"type": "EndGame", "game_id": game})
            self.assertTrue(self.controller.status()["saving"])
            with self.assertRaises(ValueError):
                self.controller.rematch(game, "Burn")
            receipt = self.clock.finish(game, "bot")
            self.writer.finish(attempt, classification="forfeit", reason="conceded",
                               winner="p1" if number == 1 else "p0", match=receipt)
            self.assertEqual(self.controller.status()["can_rematch"], number == 1)
            self.assertEqual(self.controller.status()["match"]["bot_wins"], number)
            if number == 1:
                with patch.object(self.room, "match_snapshot", return_value=None):
                    self.assertFalse(self.controller.status()["can_rematch"])
                    with self.assertRaises(ValueError):
                        self.controller.rematch(game, "Burn")
                with self.assertRaises(ValueError):
                    self.controller.rematch(game, "Affinity")
                self.controller.rematch(game, "Burn", play_first=False)
                self.deal("Affinity")
                self.assertIsNone(self.room.game)
            with self.assertRaises(ValueError):
                self.controller.rematch(game, "Burn")
        self.assertEqual(self.controller.status()["match"]["reason"], "wins")
        overview = self.controller.history.overview(game)
        self.assertEqual(overview["eval_concessions"], 2)
        self.assertEqual(overview["summary"]["evaluation"]["completed"], 0)
        self.assertEqual(overview["receipt"]["match"], receipt)

    def test_only_seated_player_can_report_autopass_in_singles_and_matches(self):
        self.deal()
        msg = {"type": "BasiliskAutopass", "enabled": True, "username": "Other", "extra": "ignored"}
        with patch.object(self.room, "_send") as sent:
            self.room._message(HOST_NAME, msg)
            self.room._message(self.room.bot, msg)
            self.room._message("Other", msg)
            sent.assert_not_called()
            with patch.object(self.room, "match_snapshot", None):
                self.room._message("Guest", msg)
            sent.assert_called_once_with(HOST_NAME, "BasiliskAutopass", username="Guest", enabled=True)
            sent.reset_mock()
            self.room._message("Guest", msg)
            sent.assert_called_once_with(HOST_NAME, "BasiliskAutopass", username="Guest", enabled=True)
            self.room._message("Guest", msg | {"enabled": "true"})
            sent.assert_called_with(HOST_NAME, "BasiliskAutopass", username="Guest", enabled=False)

    def test_flag_keeps_score_and_private_receipt_after_exit(self):
        game, attempt = self.begin()
        self.clock.end_game(game)
        self.room._message(HOST_NAME, {"type": "EndGame", "game_id": game})
        first = self.clock.finish(game, "human")
        self.writer.finish(attempt, classification="natural", reason="game_over", winner="p0", match=first)
        self.controller.rematch(game, "Burn")
        game, attempt = self.begin()
        deadline = self.clock.present(game)
        self.assertEqual(self.controller.status()["match"]["active"], "human")
        with patch.object(match_clock.time, "monotonic_ns", return_value=deadline + 1):
            self.assertEqual(self.clock.end_game(game), "bot")
        final = self.clock.finish(game, None)
        self.writer.finish(attempt, classification="forfeit", reason="forfeit:timeout", winner="p0", match=final)

        @contextlib.contextmanager
        def session(data, options, **kwargs):
            yield "http://local", self.room, SimpleNamespace(poll=lambda: 0)

        # Simulate a host exiting before the final EndGame reaches the room.
        self.controller.session = session
        self.controller._run("http://launcher")
        status = self.controller.status()
        self.assertEqual(status["finished_id"], game)
        self.assertFalse(status["can_rematch"])
        self.assertEqual(status["round"], 2)
        self.assertEqual(status["match"]["winner"], "bot")
        self.assertEqual(status["match"]["human_wins"], 1)
        self.assertNotIn("match_id", status["match"])
        overview = self.controller.history.overview(game)
        self.assertEqual(overview["receipt"]["match"], final)
        self.assertEqual(overview["summary"]["evaluation"]["completed"], 1)
        practice = self.writer.start(**basilisk.Options(mode="practice", best_of_three=True).profile(self.data),
                                     human_deck="Burn", opponent_deck="Burn", human_seat="p0")
        self.writer.interrupt(practice)
        with ZipFile(self.writer.export(self.data / "Eval.zip")) as archive:
            for name in archive.namelist():
                self.assertNotIn(game.encode(), archive.read(name))
                self.assertNotIn(practice.encode(), archive.read(name))
            row = json.loads(archive.read("attempts.jsonl"))
            self.assertEqual(row["match"], final)
            self.assertEqual(row["match"]["match_id"], first["match_id"])
            self.assertEqual(row["reason"], "forfeit:timeout")
            self.assertIsNone(row["result"])
        self.controller.close()
        self.assertIsNone(self.controller.status()["match"])

    def test_interrupted_match_is_neither_draw_nor_timeout(self):
        game, attempt = self.begin()
        self.clock.end_game(game)
        self.room._message(HOST_NAME, {"type": "EndGame", "game_id": game})
        receipt = self.clock.finish(game, None, interrupted=True)
        with self.assertRaises(ValueError):
            self.writer.finish(attempt, classification="natural", reason="game_over", winner=None, match=receipt)
        self.writer.finish(attempt, classification="halted", reason="host_fault", winner=None, match=receipt)
        self.assertFalse(self.controller.status()["can_rematch"])
        overview = self.controller.history.overview(game)
        self.assertEqual(overview["summary"]["evaluation"]["draws"], 0)
        self.assertEqual(overview["receipt"]["match"]["reason"], "interrupted")

    def test_receipt_validation_and_legacy_export(self):
        game, attempt = self.begin()
        self.clock.end_game(game)
        receipt = self.clock.finish(game, None)
        for change in ({"match_id": "private"}, {"game": False}, {"human_ms": 2_700_001}, {"active": "human"},
                       {"reason": "secret"}, {"bot_wins": 2}, {"local_game_id": "private"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.writer.finish(attempt, classification="natural", reason="mandatory_loop", winner=None,
                                   match=receipt | change)
        with self.assertRaises(ValueError):
            self.writer.finish(attempt, classification="natural", reason="game_over", winner=None)
        self.writer.finish(attempt, classification="natural", reason="mandatory_loop", winner=None, match=receipt)
        profile = basilisk.Options().profile(self.data)
        del profile["settings"]["best_of_three"]
        old = self.writer.start(**profile, human_deck="Burn", opponent_deck="Burn", human_seat="p0")
        with self.assertRaises(ValueError):
            self.writer.finish(old, classification="natural", reason="game_over", winner=None, match=receipt)
        self.writer.finish(old, classification="natural", reason="game_over", winner=None)
        with ZipFile(self.writer.export(self.data / "Eval.zip")) as archive:
            self.assertNotIn("match", json.loads(archive.read(f"games/{old}.jsonl")))
            self.assertEqual(json.loads(archive.read(f"games/{attempt}.jsonl"))["match"], receipt)

    def test_summary_groups_legacy_deep_and_match_outcomes(self):
        def start(options, legacy=False):
            profile = options.profile(self.data)
            if legacy:
                del profile["settings"]["best_of_three"]
            return self.writer.start(**profile, human_deck="Burn", opponent_deck="Spy", human_seat="p0")

        self.writer.finish(start(basilisk.Options(), legacy=True), classification="forfeit",
                           reason="forfeit:timeout", winner="p1")
        self.writer.finish(start(basilisk.Options(policy="deep")), classification="natural",
                           reason="game_over", winner="p0")
        self.writer.interrupt(start(self.options))
        self.clock.start_game("first")
        self.clock.end_game("first")
        first = self.clock.finish("first", "bot")
        self.writer.finish(start(self.options), classification="forfeit", reason="conceded", winner="p1", match=first)
        self.writer.finish(start(basilisk.Options(best_of_three=True)), classification="natural",
                           reason="game_over", winner="p1", match=first | {"match_id": "a" * 32})
        for index, side in enumerate(("human", "bot")):
            flag = dict(match_id=str(index) * 32, game=1, human_wins=0, bot_wins=0, active=None, reason="timeout",
                        human_ms=0 if side == "human" else 3000, bot_ms=0 if side == "bot" else 3000,
                        over=True, winner="bot" if side == "human" else "human")
            self.writer.finish(start(self.options), classification="forfeit", reason="forfeit:timeout",
                               winner="p1" if side == "human" else "p0", match=flag)
        path = self.writer.export(self.data / "summary.zip")
        reader = runpy.run_path(str(SUMMARY))
        totals, duplicates = reader["summarize"]([path, path])
        self.assertEqual(duplicates, 7)
        self.assertEqual({(key[1], *key[4:]): dict(values) for key, values in totals.items()}, {
            ("fast",): {"other_closed": 1}, ("fast", "Bo3 45m"): {"loss": 1}, ("deep",): {"win": 1},
            ("deep", "Bo3 45m"): {"other_closed": 1, "conceded": 1, "human_timeout": 1, "bot_timeout": 1}})
        out = io.StringIO()
        with patch("sys.argv", ["summarize.py", str(path), "--by-seat"]), contextlib.redirect_stdout(out):
            reader["main"]()
        self.assertIn("Human timeout\tBot timeout", out.getvalue())
        self.assertIn("Bo3 45m, play\t0\t0\t0\t1\t1\t1\t1", out.getvalue())
        self.assertNotIn(flag["match_id"], out.getvalue())

    def test_branching_export_and_reader_require_a_25_minute_basilisk_4_match(self):
        profile = basilisk.Options(policy="branching", best_of_three=True).profile(self.data)
        profile.update(human_deck="Burn", opponent_deck="Spy", human_seat="p1")
        settings = profile["settings"]
        for bad in ({"model": "Basilisk 3"}, {"settings": settings | {"bank_minutes": 45}},
                    {"settings": settings | {"best_of_three": False}}, {"play_policy": "argmax"}):
            with self.assertRaises(ValueError):
                self.writer.start(**(profile | bad))
        attempt = self.writer.start(**profile)
        branch = match_clock.MatchClock.create(self.data / "branch.sqlite", 1_500_000)
        self.addCleanup(branch.close)
        branch.start_game("b")
        branch.end_game("b")
        self.writer.finish(attempt, classification="natural", reason="game_over", winner="p1",
                           match=branch.finish("b", "human"))
        archive = self.writer.export(self.data / "branch.zip")
        summary = runpy.run_path(str(SUMMARY))
        totals, _ = summary["summarize"]([archive])
        self.assertEqual([(k[1], k[-1]) for k in totals], [("branching", "Bo3 25m")])
        with ZipFile(archive) as z:
            row = json.loads(z.read(f"games/{attempt}.jsonl"))
        self.assertEqual(summary["read_game"](row, closed=False), "win")
        for bad in ({"bank_minutes": 45}, {"best_of_three": False}):
            with self.assertRaisesRegex(ValueError, "Branching requires a 25-minute match"):
                summary["read_game"](row | {"settings": row["settings"] | bad}, closed=False)

    def test_upgrade_keeps_25_minute_receipts_separate_and_enforces_each_limit(self):
        game, old_id = self.begin()
        self.clock.end_game(game)
        receipt = self.clock.finish(game, "human")
        self.writer.finish(old_id, classification="natural", reason="game_over", winner="p0", match=receipt)
        # A prior installation wrote the same schema with a different bank.
        old_path = self.writer.games / f"{old_id}.json"
        old = json.loads(old_path.read_bytes())
        old["settings"].update(bundle_version="play-v1.2.0", bank_minutes=25)
        old["settings"].pop("payment_policy")
        old["match"].update(human_ms=1_495_000, bot_ms=1_500_000)
        old_path.write_text(json.dumps(old), encoding="utf-8")
        current = self.writer.start(**self.options.profile(self.data), human_deck="Burn", opponent_deck="Spy",
                                    human_seat="p0")
        self.writer.finish(current, classification="natural", reason="game_over", winner="p0",
                           match=receipt | {"match_id": "c" * 32})
        reopened = history.History(self.data)
        rows = {row["id"]: row for row in reopened.recent()}
        self.assertEqual(rows[old_id]["match"], old["match"])
        self.assertEqual(rows[current]["match"]["human_ms"], 2_700_000)
        archive = reopened.export(self.data / "mixed.zip")
        summary = runpy.run_path(str(SUMMARY))
        totals, _ = summary["summarize"]([archive])
        self.assertEqual({key[-1] for key in totals}, {"Bo3 25m", "Bo3 45m"})
        with ZipFile(archive) as z:
            saved = json.loads(z.read(f"games/{old_id}.jsonl"))
            self.assertNotIn("payment_policy", saved["settings"])
            new_settings = json.loads(z.read(f"games/{current}.jsonl"))["settings"]
            self.assertEqual(new_settings["payment_policy"], "preserve_duals_v1")
        for side in ("human_ms", "bot_ms"):
            saved["match"] = old["match"] | {side: 1_500_001}
            with self.assertRaisesRegex(ValueError, "Invalid match receipt"):
                summary["read_game"](saved, closed=False)
        self.assertEqual(json.loads(old_path.read_bytes()), old)

    def test_summary_rejects_inconsistent_flags(self):
        game, attempt = self.begin()
        deadline = self.clock.present(game)
        with patch.object(match_clock.time, "monotonic_ns", return_value=deadline + 1):
            self.clock.end_game(game)
        flag = self.clock.finish(game, None)
        self.writer.finish(attempt, classification="forfeit", reason="forfeit:timeout", winner="p1", match=flag)
        with ZipFile(self.writer.export(self.data / "summary.zip")) as archive:
            row = json.loads(archive.read("attempts.jsonl"))
        read = runpy.run_path(str(SUMMARY))["read_game"]
        self.assertEqual(read(row, closed=True), "human_timeout")
        for change in ({"match": None}, {"match": flag | {"human_ms": 1}}, {"match": flag | {"path": "private"}},
                       {"winner": "p0"}, {"reason": "conceded"}, {"model": "Basilisk 3"}, {"local_game_id": game},
                       {"settings": row["settings"] | {"bank_minutes": 30}},
                       {"settings": row["settings"] | {"best_of_three": False}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                read(row | change, closed=True)
