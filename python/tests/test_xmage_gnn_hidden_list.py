"""The graph frontend binds its public deck prior and forwards only this seat's observations."""
import copy
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from spellbench import digests, wire
from spellbench.bot import GameStart

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "python/tools"))
import xmage_gnn_entrant as entrant
import xmage_gnn_runtime as runtime
import xmage_gnn_search as search
from xmage_kit_deck_pool import SCHEMA, load_pool
from test_xmage_neural_agent import decision, game, view
from test_xmage_neural_combat import fixture as combat_fixture

POOL = [{"name": name, "decklist": [{"name": name, "count": 40}]} for name in ("Forest", "Swamp")]
GRAPH_CLASS = "model/spellbench/kit/xmage/GnnDeckEvidence.class"
MANIFEST = REPO / "engines/xmage/releases.json"


class Capture:
    def __init__(self):
        self.model = SimpleNamespace(architecture="draftzero-gnn", checkpoint="draftzero-gnn-model")
        self.requests = []

    def choose(self, record, *, settings, timeout_s):
        self.requests.append(copy.deepcopy(search.search_request(record, settings)))
        candidate = record["decision"]["candidates"][0]
        return {"checkpoint": self.model.checkpoint, "neural_calls": 1,
                "selection": {"candidate_id": candidate["candidate_id"], "semantic_echo": candidate["semantic"]}}

    def close(self):
        pass


def test_true_hidden_opponent_swaps_leave_private_graph_requests_identical(tmp_path):
    from spellbench.bot import Decision
    from test_host_game import counterfactual_inputs

    arms = counterfactual_inputs(tmp_path)
    requests = []
    for start, step, _ in arms["hidden"]:
        # The scripted host has a single pass. Expose the same extra action to both seats
        # so the frontend actually asks the private bridge for a search.
        begin = copy.deepcopy(start[1])
        begin["engine_profile"]["observation"]["passed_seats"] = True
        choice = copy.deepcopy(step[1])
        choice["decision"]["candidates"].append({"candidate_id": 99, "semantic": {"kind": "play_land"}})
        session = Capture()
        bot = search.GraphAgent(lambda: session, checkpoint=session.model.checkpoint,
                                settings=search.played_settings(2), deck_pool=arms["pool"])
        bot.on_game_start(GameStart.from_request(begin))
        bot.choose(Decision.from_request(choice))
        request, = session.requests
        assert request["game_start"]["opponent_deck"] is None
        requests.append(wire.canonical_json_dumps(request))
    assert requests[0] == requests[1]


def test_local_reveals_survive_replaced_anchors_and_never_cross_a_game_boundary():
    session = Capture()
    agent = search.GraphAgent(lambda: session, checkpoint=session.model.checkpoint,
                              settings=search.played_settings(2), deck_pool=POOL)
    start = game()
    start["kit_deck_candidates"] = [1]
    start["kit_deck_pool"] = [POOL[1]]
    agent.on_game_start(GameStart.from_request(start))
    local = decision({"kind": "pass"})
    local["observation"]["known"] = [{"owner_seat": "p1", "zone": "hand", "card_name": "Forest"}]
    agent.choose(view(local))
    agent.choose(view(decision({"kind": "pass"}, step=1)))
    assert session.requests == []
    agent.choose(view(decision({"kind": "cast_spell", "source": {"object_id": "spell"}}, {"kind": "pass"}, step=2)))
    first, = session.requests
    assert first["game_start"]["kit_deck_pool"] == POOL and "kit_deck_candidates" not in first["game_start"]
    assert len(first["prior_observations"]) == 2 and first["prior_observations"][0] == local["observation"]
    assert "prior_observations" not in first["decision"] and "kit_deck_pool" not in first["decision"]
    assert "known" not in first["decision"]["observation"]
    agent.choose(view(decision({"kind": "choose_number", "value": 1}, step=3)))
    agent.choose(view(decision({"kind": "choose_target", "target": {"player": "p0"}},
                               {"kind": "choose_target", "target": {"player": "p1"}}, step=4)))
    callback = session.requests[-1]
    assert callback["anchor"]["decision"]["seat_step"] == 2 and len(callback["prior_observations"]) == 1
    assert callback["prior_observations"] == [callback["replay"]["earlier"][0]["decision"]["observation"]]
    agent.choose(view(decision({"kind": "pass"}, step=5)))
    agent.on_game_over(SimpleNamespace(game_id="opaque"))
    agent.on_game_start(GameStart.from_request(game()))
    agent.choose(view(decision({"kind": "pass"}, {"kind": "play_land"})))
    assert session.requests[-1]["prior_observations"] == []


def test_combat_carries_the_same_private_evidence_as_priority():
    record, _ = combat_fixture()
    record["game_start"].update(seat="p0", kit_deck_pool=POOL)
    record["decision"]["observation"].update(active_seat="p0", phase_step="declare_attackers")
    record["prior_observations"] = [decision({"kind": "pass"})["observation"]]
    request = search.combat_request(record, search.played_settings(2))
    assert request["prior_observations"] == record["prior_observations"]
    assert request["game_start"]["kit_deck_pool"] == POOL
    assert "prior_observations" not in request["decision"]


def test_visible_opponent_ignores_the_pool_and_hidden_refuses_wrong_or_missing_pools():
    session = Capture()
    def bot(pool):
        return search.GraphAgent(lambda: session, checkpoint=session.model.checkpoint,
                                 settings=search.played_settings(2), deck_pool=pool)

    for pool in (None, [POOL[0]]):
        with pytest.raises(ValueError, match="--deck-pool"):
            bot(pool).on_game_start(GameStart.from_request(game()))
    wrong_id = game()
    wrong_id["own_deck"]["deck_id"] = digests.deck_id(POOL[0]["decklist"])
    with pytest.raises(ValueError, match="deck_id"):
        bot(POOL).on_game_start(GameStart.from_request(wrong_id))
    visible = {**game(), "opponent_deck": POOL[0], "rules": {"opponent_decklist": "visible"}}
    agent = bot(POOL)
    agent.on_game_start(GameStart.from_request(visible))
    agent.choose(view(decision({"kind": "pass"}, {"kind": "play_land"})))
    request, = session.requests
    assert "kit_deck_pool" not in request["game_start"] and "prior_observations" not in request


def test_pool_content_binds_the_entrant_and_runtime_and_refuses_a_stale_bridge(tmp_path):
    path = tmp_path / "pool.json"
    decks = [{**deck, "deck_id": digests.deck_id(deck["decklist"])} for deck in POOL]
    path.write_text(json.dumps({"schema": SCHEMA, "decks": decks}), encoding="utf-8")
    assert load_pool(path) == POOL
    build = tmp_path / "BUILD.json"
    meta = {"draftzero_gnn_stage": True, "class_files_sha256": {}, "resource_files_sha256": {}}
    build.write_text(json.dumps(meta), encoding="utf-8")
    args = dict(build=tmp_path, image="sha256:" + "f" * 64, simulations=100, manifest_path=MANIFEST, engine=tmp_path)
    with pytest.raises(ValueError, match="game-scoped"):
        entrant.entrant(**args, deck_pool=path)
    meta["class_files_sha256"][GRAPH_CLASS.replace("/", "\\")] = "a" * 64
    build.write_text(json.dumps(meta), encoding="utf-8")
    declared = entrant.entrant(**args, deck_pool=path)
    assert declared["command"][-2:] == ["--deck-pool", "${XMAGE_DECK_POOL}"]
    assert "${XMAGE_DECK_POOL}" in declared["evaluation_inputs"]
    assert "${XMAGE_GNN_SOURCE}/xmage_kit_deck_pool.py" in declared["evaluation_inputs"]
    identity_args = dict(simulations=100, build_sha256=runtime.sha(build), image=args["image"],
                         manifest_bytes=MANIFEST.read_bytes())
    observed = runtime.identity(**identity_args, deck_pool=load_pool(path))
    assert declared["version"] == observed["version"] != entrant.entrant(**args)["version"]
    assert observed["identity"]["hidden_list"]["deck_pool_sha256"] == hashlib.sha256(wire.canonical_json_dumps(POOL)).hexdigest()
    assert runtime.identity(**identity_args, deck_pool=POOL[::-1])["version"] != declared["version"]
    decks[0]["deck_id"] = decks[1]["deck_id"]
    path.write_text(json.dumps({"schema": SCHEMA, "decks": decks}), encoding="utf-8")
    with pytest.raises(ValueError, match="incorrect deck_id"):
        load_pool(path)
