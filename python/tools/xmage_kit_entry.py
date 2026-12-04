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


def verify_kit_classes(build: Path, digest: str, engine_digest: str) -> Path:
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

    # verify_overlay checks the exact kit tree, including all its resources. The model
    # verifier's tree check covers the remaining declared classes without build-host paths.
    checked_tree(build, {name: pin for name, pin in classes.items() if not name.startswith("kit/")})
    for folder in (build / "core", build / "model"):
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
    # verifier with Java, so put both in a job that kills the JVM if Front kills us.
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


def parse_args(argv: list[str], *, runner: bool) -> tuple[argparse.Namespace, list[str]]:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--java", type=Path, required=True)
    parser.add_argument("--java-sha256", type=sha256_pin, required=True)
    parser.add_argument("--build-manifest", type=Path, required=True)
    parser.add_argument("--build-sha256", type=sha256_pin, required=True)
    parser.add_argument("--engine-build", type=Path, required=True)
    parser.add_argument("--engine-sha256", type=sha256_pin, required=True)
    parser.add_argument("--xmx", default="1536m")
    if runner:
        return parser.parse_args(argv), []
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--db-file", nargs=2, action="append", required=True, metavar=("PATH", "SHA256"))
    parser.add_argument("--work", type=Path, required=True)
    args, front = parser.parse_known_args(argv)
    if (len(front) % 2 or "--" in front
            or any(not key.startswith("--") or key in {"--work-root", "--cleanup-work"}
                   for key in front[::2])):
        parser.error("front options must be --option VALUE pairs and cannot override work ownership")
    return args, front


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    runner = argv[:1] == ["runner"]
    args, front = parse_args(argv[1:] if runner else argv, runner=runner)
    try:
        if args.build_manifest.name != "BUILD.json":
            raise ValueError("--build-manifest must name the combined build's BUILD.json")
        build = args.build_manifest.absolute().parent
        kit = verify_kit_classes(build, args.build_sha256, args.engine_sha256)
        core = build / "core"
        engine = args.engine_build.resolve(strict=True)
        jars = verify_build(engine, engine / "BUILD-MANIFEST.json", args.engine_sha256)
        if runner:
            return run_java(args.java, args.java_sha256, [
                f"-Xmx{args.xmx}", "-XX:+UseSerialGC", "-cp", classpath([core, kit, *jars]), RUNNER,
            ], runner=True)

        # Use absolute paths because RunnerLink starts its command inside the private DB work directory.
        runner_command = [
            sys._base_executable if os.name == "nt" else sys.executable,
            "-E", "-s", str(Path(__file__).resolve()), "runner",
            "--java", str(args.java.resolve(strict=True)), "--java-sha256", args.java_sha256,
            "--build-manifest", str(args.build_manifest.absolute()), "--build-sha256", args.build_sha256,
            "--engine-build", str(engine), "--engine-sha256", args.engine_sha256, "--xmx", args.xmx,
        ]
        source = args.db.resolve(strict=True)
        database = database_inputs(source, args.db_file)
        args.work.mkdir(parents=True, exist_ok=True)
        work = args.work.resolve()
        directory = Path(tempfile.mkdtemp(prefix="kit-agent-", dir=work))
        if os.environ.get("KIT_LOG_DIR"):
            front += ["--log-dir", os.environ["KIT_LOG_DIR"]]
        try:
            shutil.copytree(source, directory / "db")
            verify_database(directory / "db", database)
            return run_java(args.java, args.java_sha256, [
                "-Xmx128m", "-cp", classpath([core]), FRONT, *front,
                "--work", str(directory), "--work-root", str(work), "--cleanup-work", "1",
                "--", *runner_command,
            ])
        except (OSError, ValueError):
            # Normal cleanup belongs to Front after it confirms runner exit.
            shutil.rmtree(directory)
            raise
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"XMage kit launch refused: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    # Base Python launches the Windows runner verifier directly, without a venv redirector.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    raise SystemExit(main())
