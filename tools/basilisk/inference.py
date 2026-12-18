"""Prepare Basilisk inference weights using the scorer's legacy input format.

The scorer validates the legacy checkpoint's Adam fields even for inference.
These artifacts contain a synthetic step-zero optimizer, the unchanged model
parameters, and only the already public Basilisk initialization provenance.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
from dataclasses import dataclass
from pathlib import Path


MODELS = {1: "oh2-r2s1-b512", 2: "chains-a-c4-u1048576", 3: "basilisk-3", 4: "basilisk-4"}
CHECKPOINT_SCHEMA = "mtg-kernel-expanded-deck-fresh-checkpoint/v1"
SCORER_SCHEMA = "mtg-kernel-spellbench-scorer-config/v1"
STATE_DOMAIN = b"mtg-kernel-native-policy-value-train-state-sha256-v1"
FEATURE_CONTRACT = "1f894f0dcaaeb4e5ac0233e3f39d866c0dddca494f1afc8152107bded0551a4d"
FEATURE_ENCODING = "4c592d136a74240f40b12c638203ab1758ed3cd63748ab7cd2788a60a78850a3"
FLAT_V4 = ("c4af415a3b0cf1e9c9960dbe2bc2d134c63e9f08206a9a364e113121fea5538b",
           "271c0e5a0fdce75663c897e89a9d7280ab1a3bbb6679bd10ecb5f524991952de")
CARD_DB = "064a7c989255ab3c"
# All four use the source_import identity published with Basilisk 1. The release
# replaces the original machine's paths with placeholders in the shared manifest.
PUBLIC_ORIGIN_SHA256 = "768f7957d5f082bf4986d73869d466512ddf61ca2e87f45e8cffe805c5178257"
PUBLIC_INIT_SHA256 = "f19013d89cc2699b5f118111a5770f194f3189a3af172c672ce4a577bb44b4af"
PUBLIC_IMPORT_SHA256 = "a970556e6b5fc7a179dee97cd9f916a641ecc1dbe0d55cea38950b277b9e416d"
PARAMETER_LAYOUT_SHA256 = "efa024be1527b8528dd0ca798bb37ee3d763326d8346dfbf3f7536e0394eda8b"
SECTIONS = ("parameters", "first_moments", "second_moments")


@dataclass(frozen=True)
class InferenceRelease:
    checkpoint_sha256: str
    model_state_sha256: str
    parameters_sha256: str


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _u64(value: int) -> bytes:
    return struct.pack(">Q", value)


def _parameter_bytes(values: list[int]) -> bytes:
    try:
        return struct.pack(f"<{len(values)}I", *values)
    except struct.error as exc:
        raise ValueError("Expected unsigned float32 words in the checkpoint") from exc


def _state_sha256(checkpoint: dict) -> str:
    """Hash the same framed byte stream as native_policy_train_step_v1.rs."""
    digest = hashlib.sha256()

    def atom(tag: bytes, payload: bytes) -> None:
        digest.update(struct.pack(">I", len(tag)))
        digest.update(tag)
        digest.update(_u64(len(payload)))
        digest.update(payload)

    atom(b"domain", STATE_DOMAIN)
    atom(b"adam_step_u64be", _u64(checkpoint["adam_step"]))
    atom(b"scorer_bias_anchor_f32le", struct.pack("<I", checkpoint["scorer_bias_anchor_bits"]))
    for section in SECTIONS:
        rows = checkpoint[section]
        atom(b"section", section.encode("ascii"))
        atom(b"tensor_count", _u64(len(rows)))
        for ordinal, row in enumerate(rows):
            shape = row["shape"]
            values = row["values"]
            atom(b"tensor_ordinal", _u64(ordinal))
            atom(b"tensor_name", row["name"].encode("ascii"))
            atom(b"tensor_rank", _u64(len(shape)))
            atom(b"tensor_shape_u64be", b"".join(map(_u64, shape)))
            atom(b"tensor_element_count", _u64(len(values)))
            atom(b"tensor_f32le", _parameter_bytes(values))
    return digest.hexdigest()


def features(model: int) -> tuple[str, str]:
    return FLAT_V4 if model in (1, 2) else (FEATURE_CONTRACT, FEATURE_ENCODING)


def _sanitize(checkpoint: dict, model: int) -> tuple[dict, str]:
    contract, encoding = features(model)
    if (
        checkpoint["schema"], checkpoint["feature_contract_digest"],
        checkpoint["feature_encoding_digest"], checkpoint["card_db_hash"],
    ) != (CHECKPOINT_SCHEMA, contract, encoding, CARD_DB):
        raise ValueError(f"Expected the Basilisk FlatV{4 if model < 3 else 7} checkpoint contract")
    if "training_math" in checkpoint or "input_contract" in checkpoint:
        raise ValueError("Expected the original input contract and inference math")
    origin = checkpoint["source_import"]
    if _sha256(_canonical(origin)) != PUBLIC_ORIGIN_SHA256:
        raise ValueError("Checkpoint origin is not the public Basilisk initialization")

    parameters = []
    zero_moments = []
    parameter_digest = hashlib.sha256()
    for row in checkpoint["parameters"]:
        name, shape, values = row["name"], row["shape"], row["values"]
        if len(values) != math.prod(shape):
            raise ValueError("Checkpoint tensor shape does not match its value count")
        parameter_digest.update(_parameter_bytes(values))
        parameters.append({"name": name, "shape": shape, "values": values})
        zero_moments.append({"name": name, "shape": shape, "values": [0] * len(values)})
    layout = [[row["name"], row["shape"]] for row in parameters]
    if _sha256(_canonical(layout)) != PARAMETER_LAYOUT_SHA256:
        raise ValueError("Expected the public Basilisk parameter layout")
    if _state_sha256(checkpoint) != checkpoint["state_sha256"]:
        raise ValueError("Original checkpoint state SHA-256 differs")

    release = {
        "schema": CHECKPOINT_SCHEMA,
        "feature_contract_digest": contract,
        "feature_encoding_digest": encoding,
        "card_db_hash": CARD_DB,
        "source_import": {**origin, "initialization_manifest_sha256": PUBLIC_INIT_SHA256},
        "adam_step": 0,
        "scorer_bias_anchor_bits": checkpoint["scorer_bias_anchor_bits"],
        "parameters": parameters,
        "first_moments": zero_moments,
        "second_moments": zero_moments,
        "trajectories": [],
        # Required by the checkpoint schema. These fields are ignored by inference.
        "loss_identity": "terminal_reinforce_value/v3",
        "learning_rate_bits": 0,
        "value_coefficient_bits": 0,
    }
    release["state_sha256"] = _state_sha256(release)
    return release, parameter_digest.hexdigest()


def _write(path: Path, data: bytes) -> None:
    try:
        with path.open("xb") as output:
            output.write(data)
    except FileExistsError:
        if path.read_bytes() != data:
            raise ValueError(f"Existing release artifact differs: {path.name}") from None


def scorer_templates(weights: Path, model: int, checkpoint_sha256: str) -> None:
    bot = MODELS[model]
    contract, encoding = features(model)
    filename = f"{checkpoint_sha256}.json"
    for suffix, selection in (("", "sampled-wide-v1"), ("-argmax", "argmax-first-v1")):
        config = {
            "schema": SCORER_SCHEMA,
            "selection": selection,
            "source": {
                "play_import": {"path": "weights/play-import-b.json", "sha256": PUBLIC_IMPORT_SHA256},
                "feature_transfer": {
                    "expected_feature_contract_digest": contract,
                    "expected_feature_encoding_digest": encoding,
                },
                "checkpoint": {"path": f"weights/{filename}", "sha256": checkpoint_sha256},
            },
        }
        _write(weights / f"{bot}{suffix}.scorer.json", _canonical(config) + b"\n")


def prepare_inference(checkpoint: Path, expected_sha256: str, weights: Path, *, model: int) -> InferenceRelease:
    """Write a content-addressed checkpoint and two scorer templates to weights."""
    source = checkpoint.read_bytes()
    if _sha256(source) != expected_sha256:
        raise ValueError("Source checkpoint SHA-256 differs")
    release, parameters_sha256 = _sanitize(json.loads(source), model)
    encoded = _canonical(release) + b"\n"
    checkpoint_sha256 = _sha256(encoded)
    weights.mkdir(parents=True, exist_ok=True)
    _write(weights / f"{checkpoint_sha256}.json", encoded)
    scorer_templates(weights, model, checkpoint_sha256)
    return InferenceRelease(checkpoint_sha256, release["state_sha256"], parameters_sha256)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=int, choices=MODELS, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--weights", type=Path, required=True)
    args = parser.parse_args()
    release = prepare_inference(args.checkpoint, args.source_sha256, args.weights, model=args.model)
    print(json.dumps(release.__dict__, sort_keys=True))


if __name__ == "__main__":
    main()
