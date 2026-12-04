"""Link guards must work with the minimum supported Python APIs."""

import os
from pathlib import Path
import runpy
import stat
import subprocess
from types import SimpleNamespace

import pytest

from spellbench.arena.engine_records import plain_path
from spellbench.paths import is_link


@pytest.fixture
def without_junction_apis(monkeypatch):
    # Python 3.13 also defines is_junction on a pathlib base class.
    for cls in Path.__mro__:
        if "is_junction" in vars(cls):
            monkeypatch.delattr(cls, "is_junction")
    monkeypatch.delattr(os.path, "isjunction", raising=False)


@pytest.fixture(params=[
    None,
    "python/tools/xmage_native_qualified_job.py",
    "python/tools/xmage_release_assets.py",
    "python/tools/xmage_verified_entry.py",
    "tools/gorge_ci_exchange.py",
], ids=["package", "native-launcher", "release-assets", "verified-entry", "gorge"])
def check_link(request, without_junction_apis):
    if request.param is None:
        return is_link
    script = Path(__file__).resolve().parents[2] / request.param
    return runpy.run_path(str(script))["is_link"]


def test_plain_and_missing_paths(tmp_path, check_link):
    assert not check_link(tmp_path)
    assert not check_link(tmp_path / "missing")


def test_plain_path_without_junction_apis(tmp_path, without_junction_apis):
    assert plain_path(tmp_path) == tmp_path


@pytest.mark.skipif(os.name != "nt", reason="Windows reparse tags require Windows")
@pytest.mark.parametrize(("tag", "reparse", "expected"), [
    pytest.param(0x8000001B, True, False, id="app-exec-link"),
    pytest.param(0x9000001A, True, False, id="cloud"),
    pytest.param(0x80000013, True, False, id="dedup"),
    pytest.param(0x80000017, True, False, id="wof"),
    pytest.param(0xA0000003, True, True, id="mount-point"),
    pytest.param(0xA0000003, False, False, id="without-reparse-flag"),
])
def test_windows_reparse_tag(tmp_path, check_link, monkeypatch, tag, reparse, expected):
    info = SimpleNamespace(
        st_mode=stat.S_IFDIR,
        st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT if reparse else 0,
        st_reparse_tag=tag,
    )
    with monkeypatch.context() as patch:
        patch.setattr(os, "lstat", lambda path: info)
        actual = check_link(tmp_path)
    assert actual is expected


@pytest.mark.skipif(os.name != "nt", reason="Windows lookup errors require Windows")
@pytest.mark.parametrize("winerror", [21, 123, 1921])
def test_ignored_windows_lookup_errors(tmp_path, check_link, monkeypatch, winerror):
    def fail(path):
        raise OSError(0, "lookup failed", str(path), winerror)

    with monkeypatch.context() as patch:
        patch.setattr(os, "lstat", fail)
        actual = check_link(tmp_path)
    assert actual is False


@pytest.mark.skipif(os.name != "nt", reason="Windows lstat fallback requires Windows")
def test_windows_fallback_handles_nul(tmp_path, check_link):
    assert check_link(tmp_path / "invalid\0name") is False


@pytest.mark.skipif(os.name != "nt", reason="Windows lstat fallback requires Windows")
def test_windows_fallback_propagates_permission_error(tmp_path, check_link, monkeypatch):
    failure = PermissionError("access denied")

    def fail(path):
        raise failure

    with monkeypatch.context() as patch:
        patch.setattr(os, "lstat", fail)
        with pytest.raises(PermissionError) as exc:
            check_link(tmp_path)
    assert exc.value is failure


def test_symlink(tmp_path, check_link):
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "link"
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"Cannot create symlink: {exc}")
    assert check_link(link)
    target.rmdir()
    assert check_link(link)


@pytest.mark.skipif(os.name != "nt", reason="Windows junctions require Windows")
def test_junction(tmp_path, check_link):
    target = tmp_path / "target"
    target.mkdir()
    junction = tmp_path / "junction"
    try:
        result = subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(junction), str(target)],
            capture_output=True, text=True,
        )
    except FileNotFoundError as exc:
        pytest.skip(f"Cannot invoke mklink: {exc}")
    if result.returncode:
        pytest.skip(f"Cannot create junction: {result.stderr.strip() or result.stdout.strip()}")
    try:
        assert not junction.is_symlink()
        assert check_link(junction)
        target.rmdir()
        assert not junction.exists()
        assert check_link(junction)
    finally:
        junction.rmdir()
