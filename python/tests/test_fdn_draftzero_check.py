"""Home replay checks use published inputs without executing their launch commands."""

import hashlib
from pathlib import Path
import subprocess
import sys

import pytest

from spellbench import wire
from spellbench.arena.manifest import EngineFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import fdn_draftzero_check as check


def test_published_anchors_do_not_need_gnn_or_docker(monkeypatch, tmp_path, capsys):
    # Real selection and placeholder resolution, in isolation from users' local.json files.
    from spellbench.bench import definition

    monkeypatch.setattr(definition, "load_local_values", lambda root: {})
    monkeypatch.setattr(check.os, "environ", {})
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("unexpected subprocess"))
    assert check.main(["--anchors-only"]) == 2
    err = capsys.readouterr().err
    assert "XMAGE_BUILD" in err and "XMAGE_MODEL_BUILD" in err
    assert "XMAGE_GNN" not in err and "XMAGE_AGENT_WORK" not in err
    assert check.main(["--files-only"]) == 2
    assert "XMAGE_GNN_ROOT" in capsys.readouterr().err


def test_engine_requires_exact_published_inputs_even_before_evaluation_identity():
    engine = EngineFile(1, "xmage_verified_entry.py", "a" * 64, 12)
    expected = [engine.to_json()]
    check.check_engine_files([engine], expected)
    replacement = EngineFile(1, engine.file_name, "b" * 64, engine.bytes)
    for wrong, manifest in (([replacement], expected), ([], expected), ([engine], [])):
        with pytest.raises(ValueError, match="xmage_verified_entry.py"):
            check.check_engine_files(wrong, manifest)


def test_source_directory_and_exact_bytes(monkeypatch, tmp_path):
    runtime, helper = tmp_path / "runtime.py", tmp_path / "helper.py"
    for path in (runtime, helper):
        path.write_bytes(b"raise AssertionError()\n")
    hashes = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in (runtime, helper)}
    monkeypatch.setattr(check, "SOURCE_DIGEST", hashlib.sha256(wire.canonical_json_dumps(hashes)).hexdigest())
    check.check_sources(runtime, [helper])
    elsewhere = tmp_path / "other" / helper.name
    elsewhere.parent.mkdir()
    elsewhere.write_bytes(helper.read_bytes())
    with pytest.raises(ValueError, match="XMAGE_GNN_SOURCE"):
        check.check_sources(runtime, [elsewhere])
    helper.write_bytes(b"raise AssertionError()\r\n")
    with pytest.raises(ValueError, match="9d3269b6"):
        check.check_sources(runtime, [helper])


def test_docker_inspection_is_optional_local_and_exact(monkeypatch, capsys):
    image = "sha256:" + "1" * 64
    monkeypatch.setattr(check, "check_files", lambda **kw: (452, image))
    calls = []

    def inspect(args, **kw):
        calls.append(args)
        assert kw["timeout"] == 30
        return subprocess.CompletedProcess(args, 0, stdout=image + "\n")

    monkeypatch.setattr(subprocess, "run", inspect)
    assert check.main(["--files-only"]) == 0
    assert "not checked" in capsys.readouterr().out
    assert calls == []
    assert check.main([]) == 0
    assert calls == [["docker", "image", "inspect", "--format", "{{.Id}}", image]]
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, 0, stdout=image + "0"))
    assert check.main([]) == 2
    assert "cannot verify" in capsys.readouterr().err


@pytest.mark.parametrize("error", [FileNotFoundError(), subprocess.TimeoutExpired("docker", 30)])
def test_unavailable_docker_is_a_setup_failure(monkeypatch, error, capsys):
    monkeypatch.setattr(check, "check_files", lambda **kw: (452, "sha256:" + "0" * 64))

    def unavailable(*args, **kwargs):
        raise error

    monkeypatch.setattr(subprocess, "run", unavailable)
    assert check.main([]) == 2
    assert "cannot inspect" in capsys.readouterr().err
