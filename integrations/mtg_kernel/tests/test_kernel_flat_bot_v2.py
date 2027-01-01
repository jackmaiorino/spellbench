"""The flat bot: the model input it forwards, the answers it accepts, and its command as a host starts it.

``fake_scorer.py`` stands in for the native scorer, so no checkpoint is needed.
"""
from __future__ import annotations

import copy
import base64
import hashlib
import json
import os
import random
import sys
import zlib
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kernel_flat_bot as integration
from kernel_engine_v2 import pack_proposal_tensor, intern_proposal_vectors
from spellbench.bot import BotSession, Decision, GameStart
from spellbench.builtins.uniform import SplitMix64
from spellbench.host.agent_process import AgentProcess
from spellbench.host.seat import SeatFailure

FAKE_SCORER = Path(__file__).with_name("fake_scorer.py")
# The reasons the bot gives when it refuses a decision or an answer.
NO_EXTENSION = "decision lacks x_kernel_flat_v4; run the bridge with --x-kernel-flat-v4"
IDENTITY = "x_kernel_flat_v4 identity does not match the model"
SEAT = "x_kernel_flat_v4 is not for this seat"
STEP = "x_kernel_flat_v4 is not for this step"
NOT_A_MAP = "row_candidate_ids is not an injective map into the candidates"
TENSOR = "tensor fields differ from the V4 wire"
ROW_MAP = "scorer choice does not match the row map"


class RecordedScorer:
    ready = {
        "feature_contract_digest": integration.FEATURE_CONTRACT_DIGEST,
        "feature_encoding_digest": integration.FEATURE_ENCODING_DIGEST,
        "sampler_identity": integration.SAMPLER_IDENTITY,
        "float_encoding": integration.FLOAT_ENCODING,
        "selection": integration.SAMPLED,
        "card_db_hash": "064a7c989255ab3c",
        "model_state_sha256": "0" * 64,
    }

    def __init__(self):
        self.requests = []

    def score(self, request):
        self.requests.append(copy.deepcopy(request))
        wire = integration._dumps(request).encode()
        row = request["sample_seed"] % len(request["row_candidate_ids"])
        return wire, {
            "schema": integration.CHOICE_SCHEMA, "request_id": request["request_id"],
            "request_sha256": hashlib.sha256(wire).hexdigest(), "selected_row": row,
            "selected_candidate_id": request["row_candidate_ids"][row],
            "logits_bits": [0, 0], "value_bits": 0,
            **({"mapping": integration.PROPOSAL_MAPPING} if request["schema"] == integration.PROPOSAL_SCHEMA else {}),
        }

    def close(self):
        pass


def start_payload():
    return {"game_id": "g-test", "seat": "p0", "engine": {
        "name": "mtg-kernel", "card_pool_identity": "mtg-kernel-pauper-pool-v1/carddb-064a7c989255ab3c",
    }}


def decision(seat_step=0, seat="p0", **changes):
    tensor = {key: [] for key in integration.TENSOR_KEYS}
    tensor["state"] = [0, 1065353216, 2147483648]
    extension = {
        "schema": integration.EXTENSION_SCHEMA,
        "feature_contract_digest": integration.FEATURE_CONTRACT_DIGEST,
        "feature_encoding_digest": integration.FEATURE_ENCODING_DIGEST,
        "card_db_hash": "064a7c989255ab3c", "acting_seat": seat, "step": seat_step,
        "row_candidate_ids": [2, 0], "tensor": tensor,
        **changes,
    }
    return Decision.from_request({"game_id": "g-test", "decision": {
        "acting_seat": seat, "seat_step": seat_step,
        "candidates": [{"candidate_id": n} for n in range(3)],
        "extensions": {integration.EXTENSION: extension},
    }})


def make_bot(scorer):
    return integration.KernelFlatBot(scorer, seed=11, decision_log=None,
                                    name="g115", version="2.0.0", expect_model_state="0" * 64)


def test_v2_preserves_tensor_row_map_and_legacy_sample_stream():
    scorer = RecordedScorer()
    bot = make_bot(scorer)
    bot.on_game_start(GameStart.from_request(start_payload()))
    # The established v1 stream definition, independent of the v2 envelope.
    digest = hashlib.sha256(b"spellbench-kernel-flat-bot/v1\0g-test\0p0").digest()
    rng = SplitMix64(11 ^ int.from_bytes(digest[:8], "big"))
    for step in (0, 1, 2):
        incoming = decision(step)
        expected_seed = rng.next()
        assert bot.choose(incoming) == [2, 0][expected_seed % 2]
        request = scorer.requests[-1]
        assert request["sample_seed"] == expected_seed
        assert request["tensor"] == incoming.extensions[integration.EXTENSION]["tensor"]
        assert request["row_candidate_ids"] == [2, 0]
        assert request["step"] == step
    bot.close()


def test_completion_trajectories_use_the_declared_mapping_and_one_sampler_draw():
    scorer = RecordedScorer()
    bot = make_bot(scorer)
    bot.on_game_start(GameStart.from_request(start_payload()))
    incoming = decision(schema=integration.PROPOSAL_SCHEMA, mapping=integration.PROPOSAL_MAPPING,
        proposals=[[{"tensor": {key: [] for key in integration.TENSOR_KEYS}, "selected_row": 0}],
                   [{"tensor": {key: [] for key in integration.TENSOR_KEYS}, "selected_row": 1}]])
    incoming.extensions[integration.EXTENSION].pop("tensor")
    rng = SplitMix64(integration.seat_stream_seed(11, "g-test", "p0"))
    seed = rng.next()
    assert bot.choose(incoming) == [2, 0][seed % 2]
    request = scorer.requests[-1]
    assert request["schema"] == integration.PROPOSAL_SCHEMA
    assert request["sample_seed"] == seed
    assert "tensor" not in request
    assert request["proposals"] == incoming.extensions[integration.EXTENSION]["proposals"]
    assert bot.choose(decision(1)) == [2, 0][rng.next() % 2]
    bot.close()


def test_completion_transport_compresses_losslessly_and_preserves_encoding_identity():
    tensor = {key: [0] * 128 + [0x80000000, 0x7FC00001, 0xFFFFFFFF] for key in integration.TENSOR_KEYS}
    packed = pack_proposal_tensor(tensor)
    decoded = {key: [word for word, count in value["rle"] for _ in range(count)]
               if isinstance(value, dict) else value for key, value in packed.items()}
    assert decoded == tensor
    assert len(integration._dumps(packed)) < len(integration._dumps(tensor))
    scorer = RecordedScorer()
    bot = make_bot(scorer)
    bot.on_game_start(GameStart.from_request(start_payload()))
    incoming = decision(schema=integration.PROPOSAL_SCHEMA, mapping=integration.PROPOSAL_MAPPING,
        tensor_encoding=integration.PROPOSAL_ENCODING,
        proposals=[[{"tensor": packed, "selected_row": 0}], [{"tensor": packed, "selected_row": 1}]])
    incoming.extensions[integration.EXTENSION].pop("tensor")
    assert bot.choose(incoming) in (0, 2)
    assert scorer.requests[-1]["tensor_encoding"] == integration.PROPOSAL_ENCODING
    assert scorer.requests[-1]["proposals"] == incoming.extensions[integration.EXTENSION]["proposals"]
    incoming.extensions[integration.EXTENSION]["tensor_encoding"] = "unknown"
    with pytest.raises(integration.BotError, match="tensor encoding"):
        bot.choose(incoming)
    bot.close()


def test_compressed_completion_payload_is_forwarded_and_dual_representation_is_refused():
    scorer = RecordedScorer()
    bot = make_bot(scorer)
    bot.on_game_start(GameStart.from_request(start_payload()))
    steps = [[{"tensor": {key: [] for key in integration.TENSOR_KEYS}, "selected_row": index}] for index in (0, 1)]
    encoded = base64.b64encode(zlib.compress(integration._dumps(steps).encode(), level=1)).decode("ascii")
    incoming = decision(schema=integration.PROPOSAL_SCHEMA, mapping=integration.PROPOSAL_MAPPING,
        tensor_encoding=integration.PROPOSAL_ENCODING, proposals_zlib=encoded)
    incoming.extensions[integration.EXTENSION].pop("tensor")
    assert bot.choose(incoming) in (0, 2)
    assert scorer.requests[-1]["proposals_zlib"] == encoded
    assert "proposals" not in scorer.requests[-1]
    assert json.loads(zlib.decompress(base64.b64decode(encoded))) == steps
    incoming.extensions[integration.EXTENSION]["proposals"] = []
    with pytest.raises(integration.BotError, match="compressed completion"):
        bot.choose(incoming)
    bot.close()


def test_completion_vector_table_roundtrips_repeated_bits_and_signed_metadata():
    tensor = {key: [0] * 128 + [0x80000000, 0xFFFFFFFF] for key in integration.TENSOR_KEYS}
    tensor["object_card_ids"] = [-1, -(1 << 53) + 1, 17]
    packed = pack_proposal_tensor(tensor)
    proposals = [[{"tensor": packed, "selected_row": row}] for row in (0, 1, 2)]
    table = intern_proposal_vectors(proposals)
    restored = [[{"tensor": {key: table["vectors"][ref["vector"]] for key, ref in step["tensor"].items()},
                  "selected_row": step["selected_row"]} for step in steps] for steps in table["proposals"]]
    assert restored == proposals
    assert len(table["vectors"]) == 2
    assert len(integration._dumps(table)) < len(integration._dumps(proposals))
    scorer = RecordedScorer()
    bot = make_bot(scorer)
    bot.on_game_start(GameStart.from_request(start_payload()))
    encoded = base64.b64encode(zlib.compress(integration._dumps(table).encode())).decode("ascii")
    incoming = decision(schema=integration.PROPOSAL_SCHEMA, mapping=integration.PROPOSAL_MAPPING,
        tensor_encoding=integration.PROPOSAL_TABLE_ENCODING, proposals_zlib=encoded)
    incoming.extensions[integration.EXTENSION].pop("tensor")
    bot.choose(incoming)
    assert scorer.requests[-1]["tensor_encoding"] == integration.PROPOSAL_TABLE_ENCODING
    assert scorer.requests[-1]["proposals_zlib"] == encoded
    incoming.extensions[integration.EXTENSION].pop("proposals_zlib")
    incoming.extensions[integration.EXTENSION]["proposals"] = proposals
    with pytest.raises(integration.BotError, match="requires a compressed"):
        bot.choose(incoming)
    bot.close()


def test_grouped_vector_table_restores_the_same_steps_and_compresses_long_orders():
    rng = random.Random(5)
    rows = [[rng.getrandbits(32) for _ in range(40)] for _ in range(48)]
    proposals = []
    for first in range(12):
        remaining = rows[:first] + rows[first + 1:]
        steps = []
        while remaining:
            tensor = {key: [len(remaining), first] for key in integration.TENSOR_KEYS}
            tensor["action_features"] = [word for row in remaining for word in row]
            tensor["object_features"] = [word for row in reversed(remaining) for word in row]
            steps.append({"tensor": tensor, "selected_row": 0})
            remaining = remaining[1:]
        proposals.append(steps)
    plain, grouped = intern_proposal_vectors(proposals), intern_proposal_vectors(proposals, grouped=True)
    restore = lambda table: [[{"tensor": {key: table["vectors"][ref["vector"]] for key, ref in step["tensor"].items()},
                               "selected_row": step["selected_row"]} for step in steps] for steps in table["proposals"]]
    assert restore(plain) == restore(grouped) == proposals
    assert sorted(map(integration._dumps, plain["vectors"])) == sorted(map(integration._dumps, grouped["vectors"]))
    size = lambda table: len(zlib.compress(integration._dumps(table).encode(), 9))
    assert size(grouped) * 2 < size(plain)


@pytest.mark.parametrize("incoming, reason", [
    (replace(decision(), extensions={}), NO_EXTENSION),
    (decision(schema="mtg-kernel-spellbench-flat-v4/v2"), IDENTITY),
    (decision(card_db_hash="other"), IDENTITY),
    (decision(feature_contract_digest="0" * 64), IDENTITY),
    (decision(feature_encoding_digest="0" * 64), IDENTITY),
    (decision(acting_seat="p1"), SEAT),
    (decision(seat="p1"), SEAT),  # the decision and its extension agree, but this bot plays p0
    (decision(step=9), STEP),
    (replace(decision(step=None), seat_step=None), STEP),
    (decision(row_candidate_ids=1), NOT_A_MAP),
    (decision(row_candidate_ids=[]), NOT_A_MAP),
    (decision(row_candidate_ids=[0, 0]), NOT_A_MAP),
    (decision(row_candidate_ids=[True, 2]), NOT_A_MAP),
    (decision(row_candidate_ids=[-1, 0]), NOT_A_MAP),
    (decision(row_candidate_ids=[0, 3]), NOT_A_MAP),
    (decision(tensor=sorted(integration.TENSOR_KEYS)), TENSOR),
    (decision(tensor=dict.fromkeys(integration.TENSOR_KEYS - {"state"}, [])), TENSOR),
    (decision(tensor=dict.fromkeys(integration.TENSOR_KEYS | {"opponent_hand"}, [])), TENSOR),
])
def test_mismatched_input_never_reaches_scorer(incoming, reason):
    scorer = RecordedScorer()
    bot = make_bot(scorer)
    bot.on_game_start(GameStart.from_request(start_payload()))
    with pytest.raises(integration.BotError) as caught:
        bot.choose(incoming)
    assert str(caught.value) == reason
    assert scorer.requests == []


@pytest.mark.parametrize("changes, reason", [
    ({"engine": {**start_payload()["engine"], "name": "xmage"}}, "engine identity lacks the required card registry"),
    ({"engine": {"name": "mtg-kernel", "card_pool_identity": "mtg-kernel-pauper-pool-v1/carddb-64c82a261e078f1a"}},
     "engine identity lacks the required card registry"),
    ({"seat": "p2"}, "game_start has no valid seat"),
])
def test_another_engine_card_registry_or_seat_is_refused_at_game_start(changes, reason):
    with pytest.raises(integration.BotError) as caught:
        make_bot(RecordedScorer()).on_game_start(GameStart.from_request({**start_payload(), **changes}))
    assert str(caught.value) == reason


def test_the_random_stream_of_a_seed_game_and_seat_is_pinned():
    assert integration.seat_stream_seed(0, "m0000p0000g0", "p0") == 6130830677676653025
    assert integration.seat_stream_seed(0, "m0000p0000g0", "p1") == 14732225731661844387
    rng = SplitMix64(6130830677676653025)
    assert [rng.next(), rng.next()] == [14661015056425920609, 10495553203978975665]


def test_v2_wire_requires_native_extension_and_returns_legal_candidate():
    scorer = RecordedScorer()
    bot = make_bot(scorer)
    session = BotSession(choose=bot.choose, on_game_start=bot.on_game_start,
                         name="g115", version="2.0.0",
                         requires_extensions=(integration.EXTENSION,),
                         extensions_accepted=(integration.EXTENSION,))
    def send(kind, payload):
        return json.loads(session.handle_line(json.dumps({
            "protocol": "spellbench/v2", "request_type": kind, "request_id": kind, **payload,
        }).encode()))
    hello = send("hello", {})
    assert hello["requires"]["extensions"] == [integration.EXTENSION]
    assert send("game_start", start_payload())["response_type"] == "ack"
    reply = send("choose", decision().raw)
    assert reply["response_type"] == "choice"
    assert reply["selection"]["candidate_id"] in (0, 2)


@pytest.fixture
def bot_on(tmp_path):
    """Starts the bot on a stand-in scorer process in the given mode, with a game begun and its log in tmp_path."""
    bots = []

    def start(mode):
        scorer = integration.ScorerProcess([sys.executable, str(FAKE_SCORER), "--mode", mode])
        bots.append(integration.KernelFlatBot(scorer, seed=11, decision_log=tmp_path, name="g115", version="2.0.0"))
        bots[-1].on_game_start(GameStart.from_request(start_payload()))
        return bots[-1]

    yield start
    for bot in bots:
        bot.close()


def read_log(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_a_scorer_process_keeps_binary32_bits_both_ways(bot_on, tmp_path):
    assert bot_on("echo-state").choose(decision()) in (0, 2)
    _, entry = read_log(tmp_path / "g-test.p0.jsonl")
    assert entry["logits_bits"] == [0x3F800000, 0x80000000]  # the state's last numbers, 1.0 and negative zero


def test_an_argmax_scorer_gets_no_seed_and_its_row_is_played(bot_on, tmp_path):
    bot = bot_on("argmax")  # its best row is the last one, and it refuses a request that carries a seed
    assert [bot.choose(decision(step)) for step in (0, 1)] == [0, 0]
    header, *entries = read_log(tmp_path / "g-test.p0.jsonl")
    assert header["selection"] == integration.ARGMAX
    assert [(e["sample_seed"], e["selected_row"], e["candidate_id"]) for e in entries] == [(None, 1, 0)] * 2


@pytest.mark.parametrize("mode, reason", [
    ("error-record", "scorer answered 'mtg-kernel-spellbench-scorer-error/v1' code 'native_inference'"),
    ("wrong-schema", "scorer answered 'mtg-kernel-spellbench-scorer-choice/v2' code None"),
    ("wrong-request-id", "scorer answered 'mtg-kernel-spellbench-scorer-choice/v1' code None"),
    ("wrong-hash", "scorer hashed a different request"),
    ("row-past-end", ROW_MAP), ("row-negative", ROW_MAP), ("row-bool", ROW_MAP), ("wrong-candidate", ROW_MAP),
])
def test_a_scorer_answer_that_does_not_fit_the_request_is_refused(bot_on, mode, reason):
    bot = bot_on(mode)
    with pytest.raises(integration.BotError) as caught:
        bot.choose(decision())
    assert str(caught.value) == reason


def test_a_scorer_that_dies_in_mid_game_is_named(bot_on):
    bot = bot_on("die-after-1")
    assert bot.choose(decision()) in (0, 2)
    with pytest.raises(integration.BotError, match="scorer exited"):
        bot.choose(decision(1))


def test_a_bare_scorer_name_is_found_on_path(tmp_path, monkeypatch):
    if os.name == "nt":  # a .cmd is found only through PATHEXT, which CreateProcess does not apply
        (tmp_path / "stand-in-scorer.cmd").write_text(f'@"{sys.executable}" "{FAKE_SCORER}" %*\n', encoding="utf-8")
    else:
        launcher = tmp_path / "stand-in-scorer"
        launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_SCORER}" "$@"\n', encoding="utf-8")
        launcher.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    scorer = integration.ScorerProcess(["stand-in-scorer", "--mode", "argmax"])
    scorer.close()
    assert scorer.ready["selection"] == integration.ARGMAX


def arguments(mode="ok"):
    return ["--scorer", sys.executable, "--scorer-arg", str(FAKE_SCORER), "--scorer-arg=--mode", f"--scorer-arg={mode}",
            "--config", "unused.json", "--name", "g115-test", "--version", "1.0.0"]


@pytest.mark.parametrize("mode, options, reason", [
    ("no-ready", [], "scorer exited"),
    ("load-error", [], "'code': 'checkpoint_load'"),
    ("wrong-digest", [], "scorer serves a different feature contract"),
    ("wrong-encoding", [], "scorer serves a different feature contract"),
    ("wrong-sampler", [], "scorer sampler 'f32-q8-expq63-hamilton-splitmix64-wide-v2'"),
    ("wrong-float-encoding", [], "scorer float encoding 'ieee754-binary16-u16-bits'"),
    ("unknown-selection", [], "unknown scorer selection 'greedy-v1'"),
    ("ok", ["--expect-model-state", "1" * 64], f"scorer loaded model state {'0' * 64}, expected {'1' * 64}"),
])
def test_the_command_exits_before_hello_unless_the_scorer_serves_the_pinned_model(mode, options, reason):
    with AgentProcess([sys.executable, integration.__file__, *arguments(mode), *options], startup_timeout_s=60) as agent:
        with pytest.raises(SeatFailure) as caught:
            agent.hello()
    assert str(caught.value) == "transport_error: the bot process failed during hello"
    assert reason in agent.stderr_text()


def test_the_command_plays_a_game_as_a_host_starts_it(tmp_path):
    options = ["--seed", "11", "--decision-log", str(tmp_path / "log"), "--expect-model-state", "0" * 64]
    game = {"game_id": "m0000p0000g0"}
    with AgentProcess([sys.executable, integration.__file__, *arguments(), *options], startup_timeout_s=60) as agent:
        hello = agent.hello()
        agent.game_start({**start_payload(), **game, "seat": "p1"}, timeout_s=60)
        picks = [agent.choose({**decision(step, "p1", row_candidate_ids=[1, 2, 0]).raw, **game}, timeout_s=60)
                 for step in range(3)]
        agent.game_over(game, timeout_s=60)
    assert (hello.bot.name, hello.bot.version) == ("g115-test", "1.0.0")
    assert hello.requires_extensions == hello.extensions_accepted == (integration.EXTENSION,)
    assert [pick.candidate_id for pick in picks] == [1, 2, 1]
    header, *entries = read_log(tmp_path / "log" / "m0000p0000g0.p1.jsonl")
    assert header == {
        "schema": "spellbench-kernel-bot-log/v1", "kind": "header", **game, "seat": "p1", "bot_name": "g115-test",
        "bot_version": "1.0.0", "selection": "sampled-wide-v1", "stream_seed": 14732225731661844387 ^ 11,
        "model_state_sha256": "0" * 64,
    }
    # The stand-in takes each draw of that stream modulo the three rows.
    assert [(e["step"], e["sample_seed"], e["selected_row"], e["candidate_id"]) for e in entries] == [
        (0, 17599182024165933261, 0, 1), (1, 1262243684840376469, 1, 2), (2, 15874231348643771421, 0, 1)]


def test_a_refused_decision_is_an_internal_error_with_its_reason_on_stderr():
    bare = {**decision().raw["decision"], "extensions": {}}
    with AgentProcess([sys.executable, integration.__file__, *arguments()], startup_timeout_s=60) as agent:
        agent.hello()
        agent.game_start(start_payload(), timeout_s=60)
        with pytest.raises(SeatFailure) as caught:
            agent.choose({"game_id": "g-test", "decision": bare}, timeout_s=60)
    assert str(caught.value) == "agent_error: choose was answered with an error (internal_error)"
    assert NO_EXTENSION in agent.stderr_text()
