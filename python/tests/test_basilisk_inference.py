import hashlib
import importlib.util
import json
import struct
import sys
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "tools/basilisk/inference.py"
spec = importlib.util.spec_from_file_location("basilisk_inference", SCRIPT)
inference = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = inference
spec.loader.exec_module(inference)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def source(monkeypatch):
    parameters = [{"name": "scorer.2.bias", "shape": [1], "values": [0x80000000]}]
    origin = {"schema": "public-origin-fixture"}
    monkeypatch.setattr(inference, "PUBLIC_ORIGIN_SHA256", sha256(b'{"schema":"public-origin-fixture"}'))
    monkeypatch.setattr(inference, "PARAMETER_LAYOUT_SHA256", sha256(b'[["scorer.2.bias",[1]]]'))
    doc = {
        "schema": inference.CHECKPOINT_SCHEMA,
        "feature_contract_digest": inference.FEATURE_CONTRACT,
        "feature_encoding_digest": inference.FEATURE_ENCODING,
        "card_db_hash": inference.CARD_DB,
        "source_import": origin,
        "adam_step": 151,
        "scorer_bias_anchor_bits": 0x80000000,
        "parameters": parameters,
        "first_moments": [dict(parameters[0], values=[0x3e800000])],
        "second_moments": [dict(parameters[0], values=[0x3f800000])],
        "trajectories": [{"path": "/private/hidden-trajectory", "sha256": "f" * 64}],
        "arbitrary_metadata": {"path": "/private/hidden-path"},
        "entropy_coefficient_bits": 0x3f800000,
        "loss_identity": "gae_advantage_value/v1",
        "learning_rate_bits": 0x3e800000,
        "value_coefficient_bits": 0x3f800000,
    }
    doc["state_sha256"] = inference._state_sha256(doc)
    return doc


def test_releases_only_parameters_and_public_compatibility_fields(source, tmp_path):
    original = tmp_path / "private.json"
    raw = json.dumps(source).encode("ascii")
    original.write_bytes(raw)
    weights = tmp_path / "weights"
    release = inference.prepare_inference(original, sha256(raw), weights, model=4)

    model_path = weights / f"{release.checkpoint_sha256}.json"
    encoded = model_path.read_bytes()
    saved = json.loads(encoded)
    assert sha256(encoded) == release.checkpoint_sha256
    assert saved["parameters"] == source["parameters"]
    assert saved["source_import"] == {**source["source_import"],
                                       "initialization_manifest_sha256": inference.PUBLIC_INIT_SHA256}
    assert saved["adam_step"] == saved["learning_rate_bits"] == saved["value_coefficient_bits"] == 0
    assert saved["first_moments"] == saved["second_moments"] == [dict(source["parameters"][0], values=[0])]
    assert saved["scorer_bias_anchor_bits"] == 0x80000000
    assert saved["trajectories"] == []
    assert "entropy_coefficient_bits" not in saved
    assert b"/private/" not in encoded and b"arbitrary_metadata" not in encoded
    assert b"f" * 64 not in encoded
    assert release.parameters_sha256 == sha256(struct.pack("<I", 0x80000000))
    assert release.model_state_sha256 == saved["state_sha256"] == inference._state_sha256(saved)
    assert release.model_state_sha256 != source["state_sha256"]

    bot = inference.MODELS[4]
    for suffix, selection in (("", "sampled-wide-v1"), ("-argmax", "argmax-first-v1")):
        config = json.loads((weights / f"{bot}{suffix}.scorer.json").read_bytes())
        assert config["selection"] == selection
        assert config["source"]["checkpoint"] == {"path": f"weights/{model_path.name}", "sha256": sha256(encoded)}
        assert config["source"]["play_import"]["path"] == "weights/play-import-b.json"
    assert original.read_bytes() == raw
    assert inference.prepare_inference(original, sha256(raw), weights, model=4) == release


@pytest.mark.parametrize(
    ("alter", "expected"),
    [
        ({"source_import": {"extra": "/private/data"}}, "public Basilisk initialization"),
        ({"card_db_hash": "other"}, "FlatV7 checkpoint contract"),
        ({"training_math": "other"}, "inference math"),
        ({"adam_step": 5}, "state SHA-256 differs"),
    ],
)
def test_refuses_unsupported_sources_without_writing(source, tmp_path, alter, expected):
    original = tmp_path / "private.json"
    raw = json.dumps(source | alter).encode("ascii")
    original.write_bytes(raw)
    weights = tmp_path / "weights"
    with pytest.raises(ValueError, match="Source checkpoint SHA-256 differs"):
        inference.prepare_inference(original, "0" * 64, weights, model=3)
    with pytest.raises(ValueError, match=expected):
        inference.prepare_inference(original, sha256(raw), weights, model=3)
    assert not weights.exists()
