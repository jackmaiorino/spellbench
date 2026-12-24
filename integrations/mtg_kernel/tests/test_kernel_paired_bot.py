"""The paired-search entrant: the policy draws first, and only a confirmed search replaces the draw."""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import kernel_flat_bot as flat
import kernel_paired_bot as paired
import kernel_search_bot as search
from spellbench.bot import GameOver
from test_kernel_search_bot import (
    PAYLOAD, FakePool, RecordedScorer, block_composition, decision, group_decision, payload_ext, start,
    trigger_completions,
)

STATE = "0" * 64
RULE = {"cap": 1000, "width": 3, "worlds": 4, "probe": 8, "margin": 6, "pairs": 24, "verify": 16, "reject_at": 8,
        "net": 120, "ratio": 1, "extra": 60}
ENTRANT = {"schema": paired.ENTRANT_SCHEMA, "seed_model": paired.SEED_MODEL, "model_state_sha256": STATE, "rule": RULE}
READY = {"schema": paired.READY_SCHEMA, "rule": RULE, "seed_model": paired.SEED_MODEL,
         "model": {"model_state_sha256": STATE, "checkpoint_sha256": "c" * 64, "adam_step": 1}}


class PairedPool(FakePool):
    """Plays the search process: a pick and a cost per path, the drawn move and 100 transitions by default."""

    def __init__(self, picks=None, points=None, costs=None, changes=None, cap=RULE["cap"]):
        super().__init__(picks, points)
        self.ready = copy.deepcopy(READY)
        self.costs, self.changes, self.cap = costs or {}, changes or {}, cap

    def request_line(self, line):
        request = json.loads(line)
        if request["op"] == "point":
            return super().request_line(line)
        self.lines.append(line)
        path, raw = tuple(request["path"]), request["raw"]
        pick = self.picks.get(path, raw)
        spent = min(request["spent"] + self.costs.get(path, 100), self.cap)
        answer = {"root_id": request["root_id"], "payload_sha256": request["payload"]["sha256"], "menu_sha256": "m",
                  "raw": raw, "pick": pick, "kind": "priority", "stage": "accepted" if pick != raw else "no_lead",
                  "candidates": [raw] + [row for row in range(6) if row != raw], "totals": [], "pairs": 0, "gain": 0,
                  "loss": 0, "spent": spent, "worlds": 4, "rollouts": 16, "leaves": 16, "inference": 20,
                  "rejections": 0, "nonnatural": 0}
        answer.update(self.changes)
        return {"ok": True, "paired": answer, "wall_seconds": 0.0}

    @property
    def searches(self):
        return [json.loads(line) for line in self.lines if json.loads(line)["op"] == "paired"]


class Fixed(RecordedScorer):
    """A policy that always draws one row."""

    def __init__(self, row):
        super().__init__()
        self.row = row

    def score(self, request):
        line, choice = super().score(request)
        rows = request["row_candidate_ids"]
        row = min(self.row, len(rows) - 1)
        return line, {**choice, "selected_row": row, "selected_candidate_id": rows[row]}


def make_bot(pool, scorer=None, log=None, rule=RULE):
    pool.ready["rule"] = rule
    bot = paired.KernelPairedBot(scorer or RecordedScorer(), pool, {**ENTRANT, "rule": rule}, seed=11,
                                 decision_log=log, name="entrant", version="0", expect_model_state=STATE)
    start(bot)
    return bot


def records(folder):
    return [json.loads(line) for line in (folder / "g-test.p0.jsonl").read_text().splitlines()]


def make_plain(scorer):
    bot = flat.KernelFlatBot(scorer, seed=11, decision_log=None, name="b", version="0", expect_model_state=STATE)
    start(bot)
    return bot


def test_without_a_changed_move_it_is_the_plain_bot():
    plain = make_plain(RecordedScorer())
    offered = [decision(0, payload_ext(live_candidate_ids=[2, 0, 1])),
               decision(1, {"schema": search.INFOSET_SCHEMA, "refusal": "R2"}),
               decision(2),
               decision(3, payload_ext(live_candidate_ids=None)),
               decision(4, payload_ext(live_candidate_ids=[1, 2, 0]))]
    pool = PairedPool()
    bot = make_bot(pool)
    assert [bot.choose(d) for d in offered] == [plain.choose(d) for d in offered]
    assert len(pool.searches) == 2 and bot._tally["searched"] == 2 and bot._tally["changed"] == 0
    assert bot._tally["policy:R2"] == bot._tally["policy:order_map_missing"] == bot._tally["policy:ineligible"] == 1


def test_the_policy_is_asked_the_same_questions_whatever_the_search_does():
    offered = [decision(step, payload_ext(live_candidate_ids=[2, 0, 1])) for step in range(4)]

    class Mixed(PairedPool):
        """Changes a move, fails with a count, changes one again, then dies."""

        def request_line(self, line):
            made = len(self.lines)
            if made == 3:
                self.lines.append(line)
                raise flat.BotError("search pool exited (code 1)")
            answer = super().request_line(line)
            return {"ok": False, "error": "search panicked", "spent": 300} if made == 1 else answer

    asked = []
    for bot_of in (make_plain, lambda scorer: make_bot(Mixed(picks={(): 1}), scorer)):
        scorer = Fixed(2)
        bot = bot_of(scorer)
        asked.append(([bot.choose(offer) for offer in offered], scorer.requests))
    assert asked[0][1] == asked[1][1] and len({request["sample_seed"] for request in asked[0][1]}) == 4
    assert asked[0][0] == [2, 2, 2, 2] and asked[1][0] == [0, 2, 0, 2]


def test_the_draw_goes_out_and_the_pick_comes_back_through_the_order_map():
    pool = PairedPool(picks={(): 0})
    bot = make_bot(pool, Fixed(1))
    assert bot.choose(decision(0, payload_ext(live_candidate_ids=[2, 0, 1]))) == 2
    (request,) = pool.searches
    assert request["raw"] == 2  # candidate 1, the draw, is live row 2
    assert request["root_id"] == "g-test/p0/7/0" and request["path"] == [] and request["spent"] == 0
    assert bot._tally["changed"] == 1


def test_the_request_embeds_the_payload_bytes_verbatim():
    text = json.dumps(PAYLOAD)
    line = paired.paired_line("g/p0/7/1", 3, 250, text, [4])
    assert text.encode() in line
    assert json.loads(line) == {"op": "paired", "path": [4], "raw": 3, "root_id": "g/p0/7/1", "spent": 250,
                                "payload": PAYLOAD}


def test_the_games_searches_share_one_cap():
    pool = PairedPool(picks={(): 0}, costs={(): 600})
    bot = make_bot(pool, Fixed(1))
    answers = [bot.choose(decision(step, payload_ext(live_candidate_ids=[0, 1, 2]))) for step in range(3)]
    assert answers == [0, 0, 1]  # the third decision has nothing left to search with
    assert [request["spent"] for request in pool.searches] == [0, 600]
    assert bot._game_remaining == 0 and bot._tally["policy:allowance"] == 1 and bot._tally["c5_units"] == 0
    start(bot)
    assert bot.choose(decision(0, payload_ext(live_candidate_ids=[0, 1, 2]))) == 0
    assert pool.searches[-1]["spent"] == 0


@pytest.mark.parametrize("failure, used", [
    ({"ok": False, "error": "search panicked", "spent": 340}, 340),
    ({"ok": False, "error": "request: bad", "spent": None}, RULE["cap"]),
    ({"ok": True}, RULE["cap"]),
    (flat.BotError("search pool exited (code 1)"), RULE["cap"]),
])
def test_a_failed_search_plays_the_draw_and_counts_a_fault(failure, used):
    class Failing(PairedPool):
        def request_line(self, line):
            if isinstance(failure, Exception):
                raise failure
            return failure

    bot = make_bot(Failing(), Fixed(2))
    assert bot.choose(decision(0, payload_ext(live_candidate_ids=[0, 1, 2]))) == 2
    assert bot._tally["fault:pool_error"] == 1 and bot._tally["c5_units"] == 1
    assert bot._game_remaining == RULE["cap"] - used


@pytest.mark.parametrize("changes", [
    {"root_id": "g-test/p0/7/9"}, {"payload_sha256": "q" * 64}, {"raw": 0},
    {"pick": 5, "candidates": [1, 0, 2]}, {"pick": 5}, {"pick": True}, {"pick": 0, "stage": "rejected"},
    {"spent": RULE["cap"] + 1}, {"spent": -1},
])
def test_an_answer_that_does_not_fit_the_request_is_refused(changes):
    bot = make_bot(PairedPool(changes=changes), Fixed(1))
    with pytest.raises(flat.BotError):
        bot.choose(decision(0, payload_ext(live_candidate_ids=[0, 1, 2])))


def test_a_group_draws_at_each_native_point_then_searches_it():
    keys, composition = trigger_completions()
    # The policy draws ABC (row 0); the search plays BCA (row 3) instead.
    pool = PairedPool(picks={(): 3}, points={(): (keys, True)})
    scorer = Fixed(0)
    bot = make_bot(pool, scorer)
    assert bot.choose(group_decision(0, 0, 2, 3, payload_ext(composition=composition))) == 1  # B first
    assert bot.choose(group_decision(1, 1, 2, 2)) == 1  # then C among (A, C)
    assert [request["raw"] for request in pool.searches] == [0]
    assert [request["request_id"] for request in scorer.requests] == ["g-test:0:p0"]
    assert bot._tally["searched_points"] == bot._tally["searched_groups"] == bot._tally["changed"] == 1
    assert bot._group is None


def test_a_groups_later_points_follow_the_moves_already_chosen():
    keys, composition = block_composition()
    point = lambda attacker, blocker: ([f"{attacker}{blocker}:ex", f"{attacker}{blocker}:in"], True)
    pool = PairedPool(
        picks={(0,): 1},
        points={(): point("a1", "b1"), (0,): point("a1", "b2"), (0, 1): point("a2", "b1")},
        costs={(): 400, (0,): 600})
    scorer = Fixed(0)
    bot = make_bot(pool, scorer)
    # Every draw is "exclude"; the search blocks a1 with b2 and then has nothing left for the third point.
    assert bot.choose(group_decision(0, 0, 2, 3, payload_ext(composition=composition))) == 0
    assert [(request["path"], request["spent"], request["root_id"]) for request in pool.searches] == [
        ([], 0, "g-test/p0/7/0"), ([0], 400, "g-test/p0/7/1")]
    assert bot._group["plan"] == ["a1b1:ex", "a1b2:in", "a2b1:ex"]
    assert bot.choose(group_decision(1, 1, 2, 3)) == 1
    assert bot._tally["allowance_points"] == bot._tally["allowance_groups"] == 1


def test_a_failed_search_in_a_group_leaves_that_points_draw():
    keys, composition = trigger_completions()

    class Failing(PairedPool):
        def request_line(self, line):
            if json.loads(line)["op"] == "paired":
                return {"ok": False, "error": "search panicked", "spent": 340}
            return super().request_line(line)

    bot = make_bot(Failing(points={(): (keys, True)}), Fixed(3))
    assert bot.choose(group_decision(0, 0, 2, 3, payload_ext(composition=composition))) == 1  # BCA, the draw
    assert bot.choose(group_decision(1, 1, 2, 2)) == 1
    assert bot._tally["fault:pool_error"] == bot._tally["c5_units"] == 1 and bot._tally["walk"] == 2
    assert bot._game_remaining == RULE["cap"] - 340


def test_a_group_whose_points_cannot_be_read_goes_to_the_plain_bot():
    _, composition = trigger_completions()

    class Failing(PairedPool):
        def request_line(self, line):
            self.lines.append(line)
            return {"ok": False, "error": "encode", "spent": None}

    pool, scorer = Failing(), Fixed(2)
    bot = make_bot(pool, scorer)
    assert bot.choose(group_decision(0, 0, 2, 3, payload_ext(composition=composition))) == 2
    assert bot.choose(group_decision(1, 1, 2, 2)) == 1
    assert len(pool.lines) == 1 and not pool.searches and bot._game_remaining == RULE["cap"]
    assert [request["schema"] for request in scorer.requests] == [flat.PROPOSAL_SCHEMA] * 2
    assert bot._tally["fault:pool_error"] == bot._tally["c5_units"] == 1


def test_a_used_up_cap_leaves_the_group_to_the_plain_bot():
    _, composition = trigger_completions()
    pool = PairedPool(costs={(): 1000})
    scorer = Fixed(2)
    bot = make_bot(pool, scorer)
    bot.choose(decision(0, payload_ext(live_candidate_ids=[0, 1, 2])))
    sent = len(pool.lines)
    assert bot.choose(group_decision(1, 0, 2, 3, payload_ext(composition=composition))) == 2
    assert bot.choose(group_decision(2, 1, 2, 2)) == 1
    assert len(pool.lines) == sent
    assert scorer.requests[-1]["schema"] == flat.PROPOSAL_SCHEMA
    assert bot._tally["policy:allowance"] == bot._tally["policy:group_allowance"] == 1
    assert bot._tally["c5_units"] == 0


def test_the_log_has_every_search_and_the_games_totals(tmp_path):
    pool = PairedPool(picks={(): 0}, costs={(): 250})
    bot = make_bot(pool, Fixed(1), log=tmp_path)
    bot.choose(decision(0, payload_ext(live_candidate_ids=[0, 1, 2])))
    bot.choose(decision(1, {"schema": search.INFOSET_SCHEMA, "refusal": "R8b"}))
    bot.on_game_over(GameOver.from_request({"game_id": "g-test", "terminal": {}}))
    log = records(tmp_path)
    (made,) = [record for record in log if record["kind"] == "search"]
    assert made["charge"] == 250 and made["allowance_remaining"] == 750 and made["paired"]["stage"] == "accepted"
    (answer,) = [record for record in log if record["kind"] == "answer"]
    assert (answer["candidate_id"], answer["drawn_candidate_id"]) == (0, 1)
    last = log[-1]
    assert last["kind"] == "availability" and last["allowance"] == 1000 and last["allowance_remaining"] == 750
    assert last["eligible"] == 2 and last["searched_decisions"] == 1 and last["c5_faults"] == 1
    assert last["tally"]["changed"] == last["tally"]["stage:accepted"] == 1


@pytest.mark.parametrize("change", [
    {"schema": "mtg-kernel-paired-search-ready/v2"}, {"seed_model": "w1-entrant-v1"},
    {"rule": {**RULE, "cap": 999}}, {"model": {"model_state_sha256": "1" * 64}}, {"model": None},
])
def test_a_search_process_with_another_rule_or_network_is_refused(change):
    pool = PairedPool()
    pool.ready.update(change)
    with pytest.raises(flat.BotError):
        paired.KernelPairedBot(RecordedScorer(), pool, copy.deepcopy(ENTRANT), seed=11, decision_log=None,
                               name="entrant", version="0", expect_model_state=STATE)


def test_an_entrant_for_another_network_is_refused():
    with pytest.raises(flat.BotError, match="network"):
        paired.KernelPairedBot(RecordedScorer(), PairedPool(), {**ENTRANT, "model_state_sha256": "1" * 64}, seed=11,
                               decision_log=None, name="entrant", version="0", expect_model_state=STATE)


@pytest.mark.parametrize("change, match", [
    ({"schema": search.ENTRANT_SCHEMA}, "not a"), ({"seed_model": "w1-entrant-v1"}, "seed_model"),
    ({"model_state_sha256": "0" * 8}, "model_state_sha256"), ({"rule": {**RULE, "more": 1}}, "rule"),
    ({"rule": {key: value for key, value in RULE.items() if key != "cap"}}, "rule"),
    ({"rule": {**RULE, "cap": 0}}, "cap"), ({"rule": {**RULE, "net": 1.5}}, "rule"),
])
def test_load_entrant_refuses_a_malformed_file(tmp_path, change, match):
    path = tmp_path / "entrant.json"
    path.write_text(json.dumps(ENTRANT))
    assert paired.load_entrant(path)["rule"] == RULE
    path.write_text(json.dumps({**ENTRANT, **change}))
    with pytest.raises(flat.BotError, match=match):
        paired.load_entrant(path)


def test_the_committed_entrants_load():
    folder = Path(paired.__file__).parent / "entrants"
    names = [path for path in folder.glob("*.json") if paired.ENTRANT_SCHEMA in path.read_text(encoding="utf-8")]
    assert names
    for path in names:
        assert paired.load_entrant(path)["rule"]["cap"] > 0


PROCESS = """
import json, os, sys
rule = json.loads(os.environ["PAIRED_RULE"])
print(json.dumps({"schema": "mtg-kernel-paired-search-ready/v1", "rule": rule, "argv": sys.argv[1:]}), flush=True)
for line in sys.stdin:
    print(json.dumps({"ok": True, "echo": json.loads(line)}), flush=True)
"""


def test_the_search_process_gets_its_rule_and_answers_line_by_line(tmp_path):
    script = tmp_path / "pool.py"
    script.write_text(PROCESS)
    pool = paired.PairedProcess([sys.executable, str(script)], "scorer.json", RULE)
    try:
        assert pool.ready["rule"] == RULE
        assert pool.ready["argv"] == ["source=scorer.json", "mode=s4a-paired-serve", "out=-"]
        assert pool.request_line(b'{"op":"paired"}') == {"ok": True, "echo": {"op": "paired"}}
    finally:
        pool.close()
    assert pool._proc.returncode == 0


def test_a_search_process_that_dies_at_the_start_is_named():
    with pytest.raises(flat.BotError, match="exited"):
        paired.PairedProcess([sys.executable, "-c", "raise SystemExit(3)"], "scorer.json", RULE)
