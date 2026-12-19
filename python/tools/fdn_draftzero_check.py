"""Check the local inputs for the published FDN DraftZero replay without playing a game.

Use --anchors-only for uniform versus heuristic, or --files-only to skip
the local Docker image lookup. Nothing is pulled, built or executed from
the configured launch paths.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from spellbench import wire
from spellbench.arena import deal_swap, runner
from spellbench.arena.config import TournamentError
from spellbench.bench import run as bench_run
from spellbench.file_pins import PinningError, sha256_file
from xmage_gnn_backend import pinned_command
from xmage_neural_runtime import verify_model_build
from xmage_verified_entry import database_inputs, verify_build, verify_overlay


RUN = Path(__file__).resolve().parents[2] / "benchmarks/fdn-draftzero-v1/runs/2026-10-29-2"
# The October config predates evaluation_identity. Bind the runtime and
# its 14 declared imports to the exact bytes in git archive 9d3269b6.
SOURCE_DIGEST = "08b5728bd0257c1222d0ee11edbdb38a7b888776fbb40e052af55664faa4a27d"


def check_sources(runtime: Path, imports: list[Path]) -> None:
    directory = runtime.resolve().parent
    if any(path.resolve().parent != directory for path in imports):
        raise ValueError("XMAGE_GNN_SOURCE must be the directory containing XMAGE_GNN_RUNTIME")
    hashes = {path.name: sha256_file(path)[0] for path in [runtime, *imports]}
    if hashlib.sha256(wire.canonical_json_dumps(hashes)).hexdigest() != SOURCE_DIGEST:
        raise ValueError("use the GNN runtime and tools from 9d3269b6, with Git's original line endings")


def check_image(image: str) -> None:
    try:
        result = subprocess.run(
            ["docker", "image", "inspect", "--format", "{{.Id}}", image],
            capture_output=True, text=True, timeout=30, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"cannot inspect the local Docker image ({exc})") from exc
    if result.returncode or result.stdout.strip() != image:
        raise ValueError(f"cannot verify {image}. Check the Docker daemon and load the original image archive")


def check_engine_files(files, expected) -> None:
    actual = {item.index: item.to_json() for item in files}
    wanted = {item["index"]: item for item in expected}
    differences = [(wanted.get(i) or actual[i])["file_name"] for i in sorted(actual.keys() | wanted.keys())
                   if actual.get(i) != wanted.get(i)]
    if differences:
        raise ValueError("missing or different published engine inputs: " + ", ".join(differences))


def flag(command: tuple[str, ...], name: str) -> str:
    return command[command.index(name) + 1]


def check_files(*, anchors_only: bool, environ) -> tuple[int, str | None]:
    published = deal_swap.load_published_run(RUN)
    raw = published.config
    if anchors_only:
        anchors = ("uniform", "heuristic")
        raw = deal_swap._active_subconfig(raw, set(anchors), (anchors,), resolved_mulligan=published.resolved_mulligan)
    config = deal_swap._resolve_active_config(raw, RUN, environ=environ)
    files, launch = bench_run._launch_files(config)
    check_engine_files(files, published.manifest["engine_files"])
    for entry in runner.registry_entries(raw, config):
        if entry.bot_id != published.registry[entry.name].bot_id:
            raise ValueError(f"published bot identity differs for {entry.name}")

    engine = config.engine_command
    db_index = engine.index("--db-file") + 1
    database_inputs(Path(flag(engine, "--db")).resolve(), [list(engine[db_index:db_index + 2])])
    build = Path(flag(engine, "--build"))
    digest = flag(engine, "--manifest-sha256")
    verify_build(build, Path(flag(engine, "--manifest")), digest)
    verify_overlay(Path(flag(engine, "--overlay-manifest")).parent, flag(engine, "--overlay-build-sha256"), digest)
    if anchors_only:
        return len(launch), None

    bot = next(spec for spec in config.bots if spec.type == "subprocess")
    command = bot.command
    template = next(spec for spec in raw.bots if spec.name == bot.name)
    imports = [Path(path) for original, path in zip(template.evaluation_inputs, bot.evaluation_inputs, strict=True)
               if original.startswith("${XMAGE_GNN_SOURCE}/")]
    check_sources(Path(command[1]), imports)
    manifest = Path(flag(command, "--manifest"))
    verify_model_build(Path(flag(command, "--model-build")), flag(command, "--model-build-sha256"),
                       build, manifest, architecture="draftzero-gnn", search_math=Path(flag(command, "--search-math")))
    image = flag(command, "--image")
    # Validate serving inputs and mount paths without running Docker or importing the model.
    pinned_command(json.loads(manifest.read_bytes()), Path(flag(command, "--root")), image, "serve")
    return len(launch), image


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--anchors-only", action="store_true", help="check uniform and heuristic without the GNN")
    parser.add_argument("--files-only", action="store_true", help="skip Docker image inspection")
    args = parser.parse_args(argv)
    try:
        count, image = check_files(anchors_only=args.anchors_only, environ=os.environ)
        print(f"Checked {count} launch files for {RUN.name}.", flush=True)
        if image is not None:
            if args.files_only:
                print(f"Docker image not checked. Required image {image}")
            else:
                check_image(image)
                print(f"Local Docker image verified {image}")
        return 0
    except (ValueError, OSError, PinningError, TournamentError) as exc:
        print(f"FDN setup check failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
