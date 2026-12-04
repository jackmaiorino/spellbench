"""The combined-build kit entry point checks its bytes before launching Java."""

import json
import os
import shutil
import subprocess
import sys
from contextlib import redirect_stderr
from pathlib import Path

import pytest

from test_llm_xmage_entry import REVIEWED_MODEL_ENGINE, inputs, overlay_inputs, overlay_pin

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import xmage_kit_entry as entry
from xmage_neural_runtime import sha


@pytest.fixture
def pinned(tmp_path, monkeypatch):
    engine, _, manifest, engine_digest = inputs(tmp_path)
    manifest.rename(engine / "BUILD-MANIFEST.json")
    verify_build = entry.verify_build

    def verify_test_engine(build, manifest_path, digest):
        assert digest == REVIEWED_MODEL_ENGINE
        return verify_build(build, manifest_path, engine_digest)

    monkeypatch.setattr(entry, "verify_build", verify_test_engine)
    combined, metadata = overlay_inputs(tmp_path)
    for name in ("core/spellbench/kit/core/Front.class", "kit/spellbench/kit/xmage/Runner.class",
                 "model/staged/Unused.class", "kit/spellbench/kit/xmage/register.json"):
        path = combined / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)
        if name.endswith(".class"):
            metadata["class_files_sha256"][name.replace("/", "\\")] = sha(path)
        else:
            metadata["resource_files_sha256"][name.removeprefix("kit/")] = sha(path)
    digest = overlay_pin(combined, metadata)
    db = tmp_path / "db" / "cards.h2.mv.db"
    db.parent.mkdir()
    db.write_bytes(b"database")
    java = tmp_path / "Java with spaces" / "java"
    java.parent.mkdir()
    java.write_bytes(b"pinned java")
    common = ["--build-manifest", str(combined / "BUILD.json"), "--build-sha256", digest,
              "--engine-build", str(engine), "--engine-sha256", REVIEWED_MODEL_ENGINE,
              "--java", str(java), "--java-sha256", sha(java)]
    front = [*common, "--db", str(db.parent), "--db-file", str(db), sha(db),
             "--work", str(tmp_path / "work"), "--runner-evidence-dir", str(tmp_path / "evidence"),
             "--entry", "mad7-s4"]
    return combined, engine, java, front


@pytest.fixture
def java_calls(monkeypatch):
    calls = []

    def record(command, *, env, check):
        calls.append((command, env))
        return subprocess.CompletedProcess(command, 0)

    def record_exec(program, command, env):
        assert str(program) == command[0]
        record(command, env=env, check=False)
        raise SystemExit(0)

    monkeypatch.setattr(entry.subprocess, "run", record)
    monkeypatch.setattr(entry.os, "execve", record_exec)
    monkeypatch.setattr(entry, "contain_windows_runner", lambda: None)
    return calls


@pytest.mark.parametrize(("relative", "mutation", "diagnostic"), [
    ("BUILD.json", "alter", "manifest differs"),
    ("core/spellbench/kit/core/Front.class", "remove", "regular file"),
    ("model/staged/Unused.class", "alter", "runtime file differs"),
    ("kit/spellbench/kit/xmage/register.json", "alter", "overlay runtime file changed"),
    ("kit/mage/player/spellbench/catalog.json", "remove", "missing or undeclared files"),
    ("core/extra.jar", "alter", "undeclared runtime file"),
])
def test_refuses_missing_altered_or_undeclared_build_files(
        pinned, java_calls, capsys, relative, mutation, diagnostic):
    combined, _, _, front = pinned
    path = combined / relative
    if mutation == "remove":
        path.unlink()
    else:
        path.write_bytes(b"changed")
    assert entry.main(front) == 2
    assert diagnostic in capsys.readouterr().err
    assert java_calls == []


def test_missing_build_pin_has_no_legacy_fallback(pinned, java_calls, capsys):
    _, _, _, front = pinned
    index = front.index("--build-sha256")
    with pytest.raises(SystemExit, match="2"):
        entry.main(front[:index] + front[index + 2:])
    assert "--build-sha256" in capsys.readouterr().err
    assert java_calls == []


def test_refuses_wrong_front_java(pinned, java_calls, capsys):
    _, _, java, front = pinned
    java.write_bytes(b"wrong")
    assert entry.main(front) == 2
    assert "Java executable differs" in capsys.readouterr().err
    assert java_calls == []


def test_runner_rechecks_java_after_front_start(pinned, java_calls, capsys):
    _, _, java, front = pinned
    assert entry.main(front) == 0
    runner = java_calls[0][0]
    java.write_bytes(b"changed after front launch")
    assert entry.main(runner[runner.index("runner"):]) == 2
    assert "Java executable differs" in capsys.readouterr().err
    assert len(java_calls) == 1


@pytest.mark.parametrize(("filename", "diagnostic"), [
    ("engine.jar", "XMage jar changed"),
    ("extra.jar", "XMage classpath has undeclared jars"),
])
@pytest.mark.parametrize("after_front", [False, True])
def test_refuses_altered_or_undeclared_engine_jars(pinned, java_calls, capsys, filename, diagnostic, after_front):
    _, engine, _, front = pinned
    if after_front:
        assert entry.main(front) == 0
        command = java_calls[0][0]
        launch = command[command.index("runner"):]
    else:
        launch = front
    (engine / "lib" / filename).write_bytes(b"unverified jar")
    assert entry.main(launch) == 2
    assert diagnostic in capsys.readouterr().err
    assert len(java_calls) == int(after_front)


@pytest.mark.parametrize("relative", [
    "core/spellbench/kit/core/Front.class",
    "kit/spellbench/kit/xmage/Runner.class",
])
def test_runner_refuses_mutated_private_classes_and_leaves_durable_evidence(pinned, java_calls, relative):
    _, _, _, front = pinned
    assert entry.main(front) == 0
    command = java_calls[0][0]
    work = Path(command[command.index("--work") + 1])
    runner_args = command[command.index("runner"):]
    stderr_log = Path(command[command.index("--runner-log") + 1])
    evidence = Path(runner_args[runner_args.index("--runner-evidence-dir") + 1])
    assert stderr_log.parent == evidence
    assert Path(command[command.index("--log") + 1]).parent == evidence
    (work / relative).write_bytes(b"mutated private class")
    for _ in range(2):
        with stderr_log.open("a", encoding="utf-8") as log, redirect_stderr(log):
            assert entry.main(runner_args) == 2
    assert len(java_calls) == 1
    shutil.rmtree(work)  # Front cleans this directory when the game ends.
    markers = [json.loads(path.read_bytes()) for path in evidence.glob("runner-refusal-*.json")]
    assert len(markers) == 2
    for marker in markers:
        assert marker["event"] == "runner_start_refused"
        assert "file" in marker["error"] and ("changed" in marker["error"] or "differs" in marker["error"])
    assert stderr_log.read_text().count("XMage kit launch refused") == 2


def test_refuses_bad_copy_before_front_starts(pinned, java_calls, capsys, monkeypatch):
    _, _, _, front = pinned
    copytree = shutil.copytree

    def damaged_copy(source, target, *args, **kwargs):
        result = copytree(source, target, *args, **kwargs)
        if isinstance(target, Path) and target.name == "core":
            (target / "spellbench/kit/core/Front.class").write_bytes(b"changed during copy")
        return result

    monkeypatch.setattr(entry.shutil, "copytree", damaged_copy)
    assert entry.main(front) == 2
    assert "runtime file differs from its build pin" in capsys.readouterr().err
    assert not java_calls
    assert not any(Path(front[front.index("--work") + 1]).iterdir())


def test_front_and_runner_classpaths(pinned, java_calls, monkeypatch):
    combined, engine, java, front = pinned
    monkeypatch.setenv("CLASSPATH", "unverified")
    monkeypatch.setenv("JDK_JAVA_OPTIONS", "-Xbootclasspath/a:unverified")
    assert entry.main(front) == 0
    front_command, front_env = java_calls[0]
    work = Path(front_command[front_command.index("--work") + 1])
    assert front_command[:5] == [str(java), "-Xmx128m", "-cp", str(work / "core"), entry.FRONT]
    assert front_command[5:7] == ["--entry", "mad7-s4"]
    assert (work / "db/cards.h2.mv.db").is_file()
    assert not (work / "model").exists()
    (combined / "kit/spellbench/kit/xmage/Runner.class").write_bytes(b"changed shared class after copy")
    runner_args = front_command[front_command.index("runner"):]
    assert Path(runner_args[runner_args.index("--build-manifest") + 1]) == work / "BUILD.json"
    if os.name == "nt":
        assert entry.main(runner_args) == 0
    else:
        with pytest.raises(SystemExit, match="0"):
            entry.main(runner_args)
    runner, runner_env = java_calls[1]
    assert runner[0] == str(java)
    assert runner[-1] == entry.RUNNER
    assert runner[runner.index("-cp") + 1].split(os.pathsep) == [
        str(work / "core"), str(work / "kit"), str(engine / "lib/engine.jar"),
    ]
    for env in (front_env, runner_env):
        assert not (env.keys() & entry.JAVA_ENV)


def test_legacy_agent_still_launches_from_kit_jars(tmp_path, monkeypatch):
    bash = (Path(os.environ["ProgramFiles"]) / "Git/bin/bash.exe"
            if os.name == "nt" else shutil.which("bash"))
    if not bash or not Path(bash).is_file():
        pytest.skip("native Bash is unavailable")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    java = fake_bin / "java"
    java.write_bytes(b'#!/usr/bin/env bash\nprintf "%s\\n" "$@"\n')
    java.chmod(0o755)
    monkeypatch.setenv("PATH", str(fake_bin) + os.pathsep + os.environ["PATH"])
    monkeypatch.delenv("KIT_LOG_DIR", raising=False)
    script = TOOLS.parents[1] / "engines/xmage/kit/scripts/agent.sh"
    db = tmp_path / "db"
    db.mkdir()
    (db / "cards.h2.mv.db").write_bytes(b"database")
    result = subprocess.run([str(bash), script.as_posix(), "--kit", (tmp_path / "kit").as_posix(),
                             "--engine-build", (tmp_path / "engine").as_posix(),
                             "--db", db.as_posix(), "--work", (tmp_path / "work").as_posix(),
                             "--entry", "mad7-s4"], check=True, capture_output=True, text=True)
    args = result.stdout.splitlines()
    assert args[:5] == ["-Xmx128m", "-cp", (tmp_path / "kit/lib/kit-core.jar").as_posix(), entry.FRONT, "--work"]
    assert args[-6:] == ["java", "-Xmx1536m", "-XX:+UseSerialGC", "-cp", os.pathsep.join(
        (tmp_path / relative).as_posix() for relative in ("kit/lib/kit-xmage.jar", "kit/lib/kit-core.jar",
                                                         "engine/lib/*")), entry.RUNNER]


@pytest.mark.skipif(os.name != "nt", reason="Windows has a runner wrapper instead of exec")
def test_killing_windows_runner_wrapper_ends_its_child():
    import host_slots_v1 as win

    wrapper = subprocess.Popen([sys._base_executable, "-c",
                                "import subprocess, sys; from xmage_kit_entry import contain_windows_runner; "
                                "contain_windows_runner(); "
                                "sys.exit(subprocess.call([sys.executable, '-c', "
                                "'import os, time; print(os.getpid(), flush=True); time.sleep(20)']))"],
                               cwd=TOOLS, stdout=subprocess.PIPE, text=True)
    with wrapper:
        handle = None
        try:
            pid = int(wrapper.stdout.readline())
            handle = win._OpenProcess(win.SYNCHRONIZE, False, pid)
            assert handle
            wrapper.kill()
            assert win._WaitForSingleObject(handle, 3000) == win.WAIT_OBJECT_0
        finally:
            if handle:
                win._CloseHandle(handle)
            if wrapper.poll() is None:
                wrapper.kill()
