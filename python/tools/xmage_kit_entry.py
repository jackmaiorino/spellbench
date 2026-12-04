"""Launch an XMage kit agent from a caller-pinned combined model build."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from xmage_release_assets import is_link
from xmage_verified_entry import database_inputs, verify_build, verify_database, verify_overlay


FRONT = "spellbench.kit.core.Front"
RUNNER = "spellbench.kit.xmage.Runner"
JAVA_ENV = {"CLASSPATH", "JDK_JAVA_OPTIONS", "JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS"}


def sha256_pin(value: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise argparse.ArgumentTypeError("expected a lowercase SHA-256 pin")
    return value


def classpath(paths: list[Path]) -> str:
    if any(os.pathsep in str(path) or "*" in str(path) for path in paths):
        raise ValueError("invalid path in kit classpath")
    return os.pathsep.join(map(str, paths))


def verify_kit_classes(build: Path, digest: str, engine_digest: str, *, include_model: bool) -> Path:
    from xmage_neural_runtime import checked_tree, relative_files

    raw = (build / "BUILD.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("combined build manifest differs from its SHA-256 pin")
    kit = verify_overlay(build, digest, engine_digest)
    metadata = json.loads(raw)
    classes = relative_files(metadata["class_files_sha256"])
    required = {f"core/{FRONT.replace('.', '/')}.class", f"kit/{RUNNER.replace('.', '/')}.class",
                "kit/spellbench/kit/xmage/register.json"}
    resources = {"kit/" + name for name in relative_files(metadata["resource_files_sha256"])}
    if not required.issubset(set(classes) | resources):
        raise ValueError("combined build lacks the kit front, runner or register")

    # verify_overlay checks the exact kit tree, including its resources. The staged
    # model classes are verified on the source build and never copied or loaded.
    folders = ("core", "model") if include_model else ("core",)
    prefixes = tuple(folder + "/" for folder in folders)
    checked_tree(build, {name: pin for name, pin in classes.items() if name.startswith(prefixes)})
    for name in folders:
        folder = build / name
        for path in (folder, *folder.rglob("*")):
            if is_link(path) or (path.is_file() and path.relative_to(build).as_posix() not in classes):
                raise ValueError(f"combined build has a linked or undeclared runtime file: {path}")
    return kit


def run_java(java: Path, digest: str, arguments: list[str], *, runner: bool = False) -> int:
    from xmage_neural_runtime import sha

    java = java.resolve(strict=True)
    if sha(java) != digest:
        raise ValueError("Java executable differs from its SHA-256 pin")
    env = {name: value for name, value in os.environ.items() if name.upper() not in JAVA_ENV}
    command = [str(java), *arguments]
    if runner:
        if os.name != "nt":
            os.execve(java, command, env)
        contain_windows_runner()
    return subprocess.run(command, env=env, check=False).returncode


def contain_windows_runner() -> None:
    # Front kills the process it spawned directly. Windows has no exec to replace the
    # verifier with Java. Front confirms the wrapper exited, and the OS ends the JVM
    # through the job object as the wrapper's handle closes. JVM exit can lag briefly.
    import host_slots_v1 as win

    job = win._CreateJobObjectW(None, None)
    if not job:
        raise win.ctypes.WinError(win.ctypes.get_last_error())
    info = win.JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    info.BasicLimitInformation.LimitFlags = win.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if (not win._SetInformationJobObject(job, win.JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                                        win.ctypes.byref(info), win.ctypes.sizeof(info))
            or not win._AssignProcessToJobObject(job, win._GetCurrentProcess())):
        error = win.ctypes.WinError(win.ctypes.get_last_error())
        win._CloseHandle(job)
        raise error
    # Keep the non-inheritable handle open until this process exits.


def record_runner_refusal(directory: Path, message: str) -> None:
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory,
                                     prefix="runner-refusal-", suffix=".json", delete=False) as stream:
        json.dump({"event": "runner_start_refused", "error": message}, stream)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def parse_args(argv: list[str], *, runner: bool) -> tuple[argparse.Namespace, list[str]]:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--java", type=Path, required=True)
    parser.add_argument("--java-sha256", type=sha256_pin, required=True)
    parser.add_argument("--build-manifest", type=Path, required=True)
    parser.add_argument("--build-sha256", type=sha256_pin, required=True)
    parser.add_argument("--engine-build", type=Path, required=True)
    parser.add_argument("--engine-sha256", type=sha256_pin, required=True)
    parser.add_argument("--xmx", default="1536m")
    log_default = os.environ.get("KIT_LOG_DIR") if not runner else None
    parser.add_argument("--runner-evidence-dir", type=Path, default=log_default, required=not log_default,
                        help="durable evidence directory (front defaults to KIT_LOG_DIR)")
    if runner:
        return parser.parse_args(argv), []
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--db-file", nargs=2, action="append", required=True, metavar=("PATH", "SHA256"))
    parser.add_argument("--work", type=Path, required=True)
    args, front = parser.parse_known_args(argv)
    if (len(front) % 2 or "--" in front
            or any(not key.startswith("--") or key in {"--work-root", "--cleanup-work", "--log",
                                                       "--log-dir", "--runner-log"}
                   for key in front[::2])):
        parser.error("front options must be --option VALUE pairs and cannot override work or evidence paths")
    return args, front


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    runner = argv[:1] == ["runner"]
    args, front = parse_args(argv[1:] if runner else argv, runner=runner)
    try:
        if args.build_manifest.name != "BUILD.json":
            raise ValueError("--build-manifest must name the combined build's BUILD.json")
        build = args.build_manifest.absolute().parent
        kit = verify_kit_classes(build, args.build_sha256, args.engine_sha256, include_model=not runner)
        engine = args.engine_build.resolve(strict=True)
        jars = verify_build(engine, engine / "BUILD-MANIFEST.json", args.engine_sha256)
        if runner:
            return run_java(args.java, args.java_sha256, [
                f"-Xmx{args.xmx}", "-XX:+UseSerialGC", "-cp", classpath([build / "core", kit, *jars]), RUNNER,
            ], runner=True)

        source = args.db.resolve(strict=True)
        database = database_inputs(source, args.db_file)
        args.work.mkdir(parents=True, exist_ok=True)
        work = args.work.resolve()
        directory = Path(tempfile.mkdtemp(prefix="kit-agent-", dir=work))
        try:
            shutil.copy2(build / "BUILD.json", directory / "BUILD.json")
            shutil.copytree(build / "core", directory / "core", symlinks=True)
            shutil.copytree(kit, directory / "kit", symlinks=True)
            verify_kit_classes(directory, args.build_sha256, args.engine_sha256, include_model=False)
            shutil.copytree(source, directory / "db")
            verify_database(directory / "db", database)
            evidence = args.runner_evidence_dir.resolve() / directory.name
            evidence.mkdir(parents=True)
            # RunnerLink starts this command inside the private DB work directory.
            runner_command = [
                sys._base_executable if os.name == "nt" else sys.executable,
                "-E", "-s", str(Path(__file__).resolve()), "runner",
                "--java", str(args.java.resolve(strict=True)), "--java-sha256", args.java_sha256,
                "--build-manifest", str(directory / "BUILD.json"), "--build-sha256", args.build_sha256,
                "--engine-build", str(engine), "--engine-sha256", args.engine_sha256, "--xmx", args.xmx,
                "--runner-evidence-dir", str(evidence),
            ]
            return run_java(args.java, args.java_sha256, [
                "-Xmx128m", "-cp", classpath([directory / "core"]), FRONT, *front,
                "--work", str(directory), "--work-root", str(work), "--cleanup-work", "1",
                "--log", str(evidence / "front.jsonl"), "--runner-log", str(evidence / "runner-stderr.log"),
                "--", *runner_command,
            ])
        except (OSError, ValueError, TypeError, KeyError):
            # Normal cleanup belongs to Front after it confirms runner exit.
            shutil.rmtree(directory)
            raise
    except (OSError, ValueError, TypeError, KeyError) as error:
        message = f"XMage kit launch refused: {error}"
        print(message, file=sys.stderr)
        if runner:
            try:
                record_runner_refusal(args.runner_evidence_dir, message)
            except OSError as log_error:
                print(f"XMage kit could not write runner refusal marker: {log_error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    # Base Python launches the Windows runner verifier directly, without a venv redirector.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    raise SystemExit(main())
