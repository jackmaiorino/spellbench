"""A home board names the user's own files and keeps the published engine pin, decks and clocks."""

import json
import re
import sys
from pathlib import Path

import pytest

from arena_helpers import TEST_RUN_SECRET
from spellbench.arena.config import TournamentConfig
from spellbench.arena.schedule import schedule
from spellbench.bench import definition

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import fdn_home
from fdn_draftzero_check import flag
from xmage_neural_runtime import REVIEWED_ENGINE

DB, BUILD, JAVA = "d" * 64, "b" * 64, "a" * 64


def published():
    return json.loads(fdn_home.BOARD.read_bytes())


@pytest.fixture
def network(tmp_path):
    build, engine = tmp_path / "build", tmp_path / "engine"
    build.mkdir()
    (engine / "lib").mkdir(parents=True)
    (build / "BUILD.json").write_text(json.dumps(
        {"draftzero_gnn_stage": True, "class_files_sha256": {}, "resource_files_sha256": {}}), encoding="utf-8")
    return fdn_home.entrant(build=build, image="sha256:" + "1" * 64, simulations=100, manifest_path=fdn_home.RELEASES,
                            engine=engine, java_sha256=JAVA, db_sha256=DB)


def test_only_the_files_a_user_cannot_reproduce_are_renamed(network):
    board = fdn_home.home_board(published(), name="full-gnn", db_sha256=DB, build_sha256=BUILD, gnn=network)
    old, new = published()["engine"]["command"], board["engine"]["command"]
    assert [part for part, before in zip(new, old, strict=True) if part != before] == [DB, BUILD]
    assert flag(new, "--manifest-sha256") == REVIEWED_ENGINE
    for field in ("format", "deck_pool", "pairs_per_deck", "time_control", "stats_seed"):
        assert board[field] == published()[field]
    assert [bot["name"] for bot in board["bots"]] == [bot["name"] for bot in published()["bots"]]
    command = board["bots"][-1]["command"]
    assert (flag(command, "--java-sha256"), flag(command, "--db-sha256")) == (JAVA, DB)
    # The archived run's identity never appears on a home build.
    assert board["bots"][-1]["version"] != published()["bots"][-1]["version"]


@pytest.mark.parametrize("graph, limits, games", [(False, {"decks": 1, "pairs": 1}, 2), (True, {"decks": 1, "pairs": 1}, 6),
                                                  (False, {}, 128), (True, {}, 384)])
def test_a_written_board_loads_with_every_placeholder_set(tmp_path, network, graph, limits, games):
    board = fdn_home.home_board(published(), name="home", db_sha256=DB, build_sha256=BUILD,
                                gnn=network if graph else None, **limits)
    directory = fdn_home.write_board(tmp_path, board, fdn_home.local_values(tmp_path))
    loaded = definition.load_benchmark(directory)
    local = definition.load_local_values(directory.parent)
    definition.placeholder_values(definition.placeholder_names(loaded), local, {})
    assert ("XMAGE_GNN_ROOT" in definition.placeholder_names(loaded)) is graph
    config = TournamentConfig.from_json(loaded.tournament_config("runs/check"))
    assert len(schedule(config, TEST_RUN_SECRET)) == games


def test_a_rerun_keeps_existing_boards_and_values_you_added(tmp_path):
    def write(name):
        board = fdn_home.home_board(published(), name=name, db_sha256=DB, build_sha256=BUILD)
        return fdn_home.write_board(tmp_path, board, fdn_home.local_values(tmp_path))

    local = write("one").parent / definition.LOCAL_VALUES_FILE
    local.write_text(json.dumps(definition.load_local_values(local.parent) | {"MY_BOT": "/bots/mine"}), encoding="utf-8")
    (local.parent / "two").mkdir()  # what an interrupted earlier try leaves
    write("two")
    assert definition.load_local_values(local.parent)["MY_BOT"] == "/bots/mine"
    with pytest.raises(FileExistsError):
        write("one")


def test_an_engine_other_than_the_reviewed_build_is_refused(tmp_path, capsys):
    values = fdn_home.local_values(tmp_path)
    for path in (values["JAVA"], values["XMAGE_DB"] + "/cards.h2.mv.db", values["XMAGE_MODEL_BUILD"] + "/BUILD.json",
                 values["XMAGE_BUILD_MANIFEST"]):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(b"{}")
    assert fdn_home.main(["board", "--home", str(tmp_path), "--name", "try"]) == 2
    assert "build manifest changed" in capsys.readouterr().err
    assert not (tmp_path / "boards").exists()


def test_the_setup_script_builds_the_engine_the_board_pins():
    script = (fdn_home.REPO / "engines/xmage/scripts/home.sh").read_text(encoding="utf-8")
    pins = dict(re.findall(r"^([A-Z0-9_]+)=([0-9a-f]{40,64})$", script, re.MULTILINE))
    assert pins["ENGINE_MANIFEST"] == REVIEWED_ENGINE == flag(published()["engine"]["command"], "--manifest-sha256")
    assets = {asset["id"]: asset for asset in json.loads(fdn_home.RELEASES.read_bytes())["assets"]}
    assert set(fdn_home.WEIGHTS) <= set(assets)
    assert sum(assets[name]["bytes"] for name in fdn_home.WEIGHTS) < fdn_home.STORAGE["cap_bytes"]
    assert Path(fdn_home.local_values(Path("/home"))["XMAGE_SEARCH_MATH"]).name == (
        assets["draftzero-exp1-search-commonsmath3"]["filename"])
