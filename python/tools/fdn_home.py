"""Prepare fdn-draftzero-v1 for play on your own machine. engines/xmage/scripts/home.sh runs these steps.

``weights`` downloads the graph network's public files. ``board`` writes a copy of the board that names your card
database, Java, model build and container image in place of the published run's: those four cannot be rebuilt byte
for byte. The engine can, so it must match the reviewed build. The copy plays with this checkout's tools, and its
games are unrated.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fdn_draftzero_check import check_image, flag  # noqa: E402
from spellbench.bench import definition  # noqa: E402
from spellbench.file_pins import sha256_file  # noqa: E402
from xmage_gnn_backend import pinned_command  # noqa: E402
from xmage_gnn_entrant import entrant  # noqa: E402
from xmage_neural_runtime import REVIEWED_ENGINE, verify_model_build  # noqa: E402
from xmage_release_assets import fetch, prepare_root  # noqa: E402
from xmage_verified_entry import database_inputs, verify_build, verify_overlay  # noqa: E402

TOOLS = Path(__file__).resolve().parent
REPO = TOOLS.parents[1]
RELEASES = REPO / "engines/xmage/releases.json"
BOARD = REPO / "benchmarks/fdn-draftzero-v1/benchmark.json"
WEIGHTS = ("draftzero-gnn-model", "draftzero-gnn-vocab", "draftzero-gnn-config", "draftzero-gnn-graph-net",
           "draftzero-gnn-goldens")
# These files total 54 MB. The release manifest's own budget covers every checkpoint on the rating host.
STORAGE = {"cap_bytes": 128 * 2**20, "reserve_bytes": 2**30}
SIMULATIONS = 100


def local_values(home: Path) -> dict[str, str]:
    """Every placeholder of the board and of a remote seat, as home.sh lays the files out."""
    java = home / "tools/jdk-23.0.1/bin" / ("java.exe" if os.name == "nt" else "java")
    paths = {
        "PYTHON": Path(sys.executable), "JAVA": java, "XMAGE_VERIFIED_ENTRY": TOOLS / "xmage_verified_entry.py",
        "XMAGE_BUILD": home / "engine", "XMAGE_BUILD_MANIFEST": home / "engine/BUILD-MANIFEST.json",
        "XMAGE_DB": home / "db", "XMAGE_ENGINE_WORK": home / "work/engine", "XMAGE_MODEL_BUILD": home / "model-build",
        "XMAGE_GNN_MODEL_BUILD": home / "model-build", "XMAGE_SEARCH_MATH": home / "model-inputs/commons-math3-3.6.1.jar",
        "XMAGE_GNN_RUNTIME": TOOLS / "xmage_gnn_runtime.py", "XMAGE_GNN_SOURCE": TOOLS, "XMAGE_GNN_MANIFEST": RELEASES,
        "XMAGE_GNN_ROOT": home / "gnn-inputs", "XMAGE_AGENT_WORK": home / "work/agent",
        "SPELLBENCH_REMOTE_SEAT": Path(sys.executable),  # for a bot of your own (docs/remote-seats.md)
    }
    return {name: path.as_posix() for name, path in paths.items()}


def home_board(published: dict, *, name: str, db_sha256: str, build_sha256: str, gnn: dict | None = None,
               decks: int | None = None, pairs: int | None = None, workers: int = 1) -> dict:
    """The published definition with your own pins, without the graph network unless ``gnn`` is its entry."""
    board = copy.deepcopy(published)
    command = board["engine"]["command"]
    command[command.index("--db-file") + 2] = db_sha256
    command[command.index("--overlay-build-sha256") + 1] = build_sha256
    board["bots"] = [bot for bot in board["bots"] if bot["type"] == "builtin"] + ([gnn] if gnn else [])
    board.update(id=name, title="Foundations draft mirrors at home (unrated)", workers=workers,
                 summary=f"The decks, clocks and engine of {published['id']} with a home build of everything else. "
                         "Its results are not comparable with the published ratings.",
                 deck_pool=board["deck_pool"][:decks], pairs_per_deck=pairs or board["pairs_per_deck"])
    # The published sample names games of the full three-bot schedule.
    board.pop("qualification_sample", None)
    return board


def write_board(home: Path, board: dict, values: dict[str, str]) -> Path:
    """Write the board last: once its benchmark.json is there, a rerun of home.sh leaves the board alone."""
    boards = home / "boards"
    directory = boards / board["id"]
    path = directory / definition.BENCHMARK_FILE
    if path.exists():
        raise FileExistsError(f"{path} exists, and its folder may hold your runs or edits")
    missing = set(definition.placeholder_names(definition.parse_benchmark(board))) - set(values)
    if missing:
        raise ValueError(f"no local value for {', '.join(sorted(missing))}")
    directory.mkdir(parents=True, exist_ok=True)
    # Values you added for a bot of your own are kept.
    merged = {**definition.load_local_values(boards), **values}
    for target, document in ((boards / definition.LOCAL_VALUES_FILE, merged), (path, board)):
        partial = target.with_name(target.name + ".partial")
        partial.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8", newline="\n")
        partial.replace(target)
    return directory


def prepare(home: Path, *, name: str, image: str | None, decks: int | None, pairs: int | None, workers: int) -> Path:
    values = local_values(home)
    engine, build = Path(values["XMAGE_BUILD"]), Path(values["XMAGE_MODEL_BUILD"])
    math = Path(values["XMAGE_SEARCH_MATH"])
    database = Path(values["XMAGE_DB"]) / "cards.h2.mv.db"
    java_sha256, db_sha256, build_sha256 = (sha256_file(path)[0] for path in
                                            (Path(values["JAVA"]), database, build / "BUILD.json"))
    # The launchers make these checks before every game. Failing here names the problem before one starts.
    verify_build(engine, Path(values["XMAGE_BUILD_MANIFEST"]), REVIEWED_ENGINE)
    verify_overlay(build, build_sha256, REVIEWED_ENGINE)
    database_inputs(database.parent.resolve(), [[str(database), db_sha256]])
    gnn = None
    if image is not None:
        verify_model_build(build, build_sha256, engine, RELEASES, architecture="draftzero-gnn", search_math=math)
        pinned_command(json.loads(RELEASES.read_bytes()), Path(values["XMAGE_GNN_ROOT"]), image, "serve")
        check_image(image)
        gnn = entrant(build=build, image=image, simulations=SIMULATIONS, manifest_path=RELEASES, engine=engine,
                      java_sha256=java_sha256, db_sha256=db_sha256)
    published = json.loads(BOARD.read_bytes())
    assert flag(tuple(published["engine"]["command"]), "--manifest-sha256") == REVIEWED_ENGINE
    board = home_board(published, name=name, db_sha256=db_sha256, build_sha256=build_sha256, gnn=gnn, decks=decks,
                       pairs=pairs, workers=workers)
    return write_board(home, board, values)


def positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    weights = commands.add_parser("weights", help="download the graph network's public files")
    weights.add_argument("--root", type=Path, required=True)
    board = commands.add_parser("board", help="write a board that names your own build")
    board.add_argument("--home", type=Path, required=True, help="the directory home.sh prepared")
    board.add_argument("--name", required=True, help="the new board's folder under HOME/boards")
    board.add_argument("--image", help="add the graph network, served by this image ID")
    board.add_argument("--decks", type=positive, help="use the pool's first decks only (default: all sixteen)")
    board.add_argument("--pairs", type=positive, help="seat-swapped pairs per deck and matchup (default: four)")
    board.add_argument("--workers", type=positive, default=1, help="games at once (default: 1)")
    args = parser.parse_args(argv)
    try:
        if args.command == "weights":
            root = prepare_root(args.root)
            assets = {asset["id"]: asset for asset in json.loads(RELEASES.read_bytes())["assets"]}
            for name in WEIGHTS:
                print(f"verified {fetch(root, assets[name], STORAGE)['filename']}", flush=True)
        else:
            print(prepare(args.home.resolve(), name=args.name, image=args.image, decks=args.decks, pairs=args.pairs,
                          workers=args.workers))
        return 0
    except (ValueError, OSError) as exc:
        print(f"FDN home setup failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
