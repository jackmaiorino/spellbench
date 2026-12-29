"""Prepare the unrated board from the public player. Never execute code from the ZIP."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import sys
import zipfile
from pathlib import Path

from spellbench.human.basilisk import MODELS, configure, digest
from spellbench.practice.board import OPPONENTS

REPO = Path(__file__).resolve().parents[2]
BENCH = REPO / "benchmarks" / "pauper-ladder-v3"
PLAYER = "456e867a855bc34d4399d5bb3319dba37fca2db3765849efc04f9fd2b8d1f529"
ROOT = "Basilisk-Windows-x64/runtime/"
SLUGS = ("basilisk-1", "basilisk-2", "basilisk-3")


def save(path: Path, value: dict) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as output:
        json.dump(value, output, sort_keys=True, separators=(",", ":"), allow_nan=False)
        output.write("\n")


def load(path: Path) -> dict:
    return json.loads(path.read_bytes())


def public_data(archive: Path, out: Path) -> None:
    if digest(archive) != PLAYER:
        raise ValueError("Expected the Spellbench play-v1.4.0 player ZIP")
    paths = ["bin/catalog.json", "weights/play-import-b.json",
             "weights/init-generated-b/initialization.json", "weights/init-generated-b/parameters.f32le"]
    for model in ("1", "2", "3"):
        name, _, sha = MODELS[model]
        paths.extend([f"weights/{sha}.json", f"weights/{name}.scorer.json"])
    with zipfile.ZipFile(archive) as bundle:
        for name in paths:
            dest = out / name
            dest.parent.mkdir(exist_ok=True, parents=True)
            with bundle.open(ROOT + name) as source, dest.open("xb") as target:
                shutil.copyfileobj(source, target)


def flat_v4(checkpoint: dict, scorer: Path, audit: dict) -> Path:
    """Apply the public Basilisk 3 export only to the practice copy, preserving every parameter."""
    weights = hashlib.sha256()
    for row in checkpoint["parameters"]:
        words = row["values"]
        weights.update(struct.pack(f"<{len(words)}I", *words))
    receipt = audit["export_receipt"]
    if weights.hexdigest() != receipt["parameter_bytes_sha256_before_and_after"]:
        raise ValueError("Basilisk 3 parameters differ from the published ladder export")
    fields = ["feature_contract_digest", "feature_encoding_digest"]
    if receipt["changed_members_exactly"] != fields:
        raise ValueError("Unrecognized Basilisk 3 export")
    config = load(scorer)
    for field in fields:
        checkpoint[field] = audit["pinned_scorer"][field]
        config["source"]["feature_transfer"]["expected_" + field] = checkpoint[field]
    path = scorer.parent / "flat-v4.json"
    save(path, checkpoint)
    config["source"]["checkpoint"] = {"path": path.as_posix(), "sha256": digest(path)}
    save(scorer, config)
    return path


def stage(archive: Path, binaries: Path, out: Path) -> None:
    public_data(archive, out)
    board = load(BENCH / "benchmark.json")
    command = board["engine"]["command"]
    if (binaries / "revision").read_text().strip() != command[command.index("--source-revision") + 1]:
        raise ValueError("Expected the classic engine revision pinned by the board")
    suffix = ".exe" if sys.platform == "win32" else ""
    for executable in ("agent_bridge_v1", "spellbench_scorer_v1"):
        name = executable + suffix
        shutil.copy2(binaries / name, out / "bin" / name)

    # This is a separate, unrated definition. The player's inference states have
    # zero optimizer moments and their own state hashes. Keep the rated files untouched.
    for field in ("ladder", "opponent_panel", "evaluation_version", "evaluation_targets", "evaluation_matchups",
                  "evaluation_engine_identity", "evaluation_engine_inputs", "export_blocks"):
        board.pop(field, None)
    names = {entry[0] for entry in OPPONENTS.values()}
    board["bots"] = [bot for bot in board["bots"] if bot["name"] in names]
    for bot in board["bots"]:
        bot.pop("evaluation_identity", None)
    paths = {}
    for index, slug in enumerate(SLUGS, 1):
        model = str(index)
        folder = out / slug
        folder.mkdir()
        local = configure(out, folder, model)
        _, prefix, sha = MODELS[model]
        scorer = Path(local[prefix + "_SCORER_CONFIG"])
        state = load(out / "weights" / (sha + ".json"))
        name = OPPONENTS[slug][0]
        if model == "3":
            audit = load(BENCH / "ENGINE-AUDITS.json")["entrants"][name]
            checkpoint = flat_v4(state, scorer, audit)
            local["FMW120B_Q3C_U0165248_SCORER_CONFIG"] = scorer.as_posix()
            local["FMW120B_Q3C_U0165248_CHECKPOINT"] = checkpoint.as_posix()
        command = next(bot for bot in board["bots"] if bot["name"] == name)["command"]
        command[command.index("--expect-model-state") + 1] = state["state_sha256"]
        paths.update({k: v for k, v in local.items() if "LONDON" not in k})
        del state
    for role, filename in (("ENGINE", "kernel_engine_v2.py"), ("BOT", "kernel_flat_bot.py")):
        paths["MTG_KERNEL_V2_" + role] = (REPO / "integrations/mtg_kernel" / filename).as_posix()
    directory = out / BENCH.name
    directory.mkdir()
    save(directory / "benchmark.json", board)
    save(out / "local.json", paths)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("player", type=Path)
    parser.add_argument("binaries", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    stage(args.player.resolve(), args.binaries.resolve(), args.out.resolve())
