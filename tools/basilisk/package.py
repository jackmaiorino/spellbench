"""Assemble the portable, public Windows player. See README.md in this directory."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "python"))
sys.path.insert(0, str(REPO / "tools"))
import inference
import make_london_human_board
from fast import install as fast, knowledge
from spellbench.human.basilisk import MODELS, digest

KERNEL = knowledge.CLASSIC
PYTHON = ("https://www.python.org/ftp/python/3.13.14/python-3.13.14-embed-amd64.zip",
          "90b4e5b9898b72d744650524bff92377c367f44bd5fbd09e3148656c080ad907")
SOCKETS = ("https://files.pythonhosted.org/packages/fa/a8/5b41e0da817d64113292ab1f8247140aac61cbf6cfd085d6a0fa77f4984f/"
           "websockets-15.0.1-py3-none-any.whl", "f7a866fbc1e97b5c617ee4116daaa09b722101d4a3c170c787450ba409f9736f")
RELEASES = {
    "1": ("00bb9ac6cb5aa0b5114d07d44d4ce3d4a280e741", "b0719d68f8c27742a2555cda00e80057871f0e168e53f04ce99dafed1dd77488"),
    "2": ("552030d85931d145270c2fc19739c5d67649cdd7", "13ee364e81d57c66f1901a80ec8b8fb8e42b200bc8c1f7dfc406844333990403"),
}
MODEL_LICENSE = "5520321d4815ed47d0deb479601c610f04f1aef705c1249ef75f129611c16262"
NAME = "Basilisk-Windows-x64"
VERSION = "play-v1.3.0"
SOURCE_WEIGHTS = {
    "1": "8a52be51b92d9f7bbca211c5f0a20c7f291c1c78a74f1dd83fb71c1cb27c8837",
    "2": "a4d9838498dfd9e9be9a2ff166fd3efe40b16787a49d2093518764fb0d6344ab",
}


def fetch(cache: Path, url: str, expected: str) -> Path:
    path = cache / expected
    if not path.is_file() or digest(path) != expected:
        print("Getting", url, flush=True)
        with urllib.request.urlopen(url, timeout=90) as src:
            data = src.read(32 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Unexpected SHA-256 for {url}")
        path.write_bytes(data)
    return path


def copy(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)


def clean_initialization(value):
    if isinstance(value, dict):
        return {key: clean_initialization(x) for key, x in value.items()}
    if isinstance(value, list):
        return [clean_initialization(x) for x in value]
    # The legacy scorer requires an absolute path in this provenance field.
    if isinstance(value, str) and ":/" in value:
        return "/redacted/" + value.split("/")[-1]
    return value


def models(cache: Path, root: Path, inference_dir: Path) -> dict:
    originals: dict[str, Path] = {}
    for number, (revision, checksums) in RELEASES.items():
        base = f"https://huggingface.co/mtg-kernel/basilisk-{number}-pauper/resolve/{revision}/"
        metadata = root / "licenses" / f"basilisk-{number}"
        copy(fetch(cache, base + "LICENSE", MODEL_LICENSE), metadata / "LICENSE")
        manifest = fetch(cache, base + "SHA256SUMS", checksums)
        copy(manifest, metadata / "SOURCE-SHA256SUMS")
        for line in manifest.read_text(encoding="utf-8").splitlines():
            expected, path = line.split()
            if not path.startswith("weights/") or ".." in path or "\\" in path or ":" in path:
                raise ValueError(f"Unexpected model file {path}")
            if path in originals and originals[path].name != expected:
                raise ValueError(f"Model packages disagree on {path}")
            originals[path] = fetch(cache, base + path, expected)

    weights = root / "weights"
    params = "weights/init-generated-b/parameters.f32le"
    copy(originals[params], root / params)
    init = "weights/init-generated-b/initialization.json"
    cleaned = clean_initialization(json.loads(originals[init].read_bytes()))
    (root / init).write_bytes(inference._canonical(cleaned) + b"\n")
    desc = "weights/play-import-b.json"
    play = json.loads(originals[desc].read_bytes())
    play["initialization"]["sha256"] = digest(root / init)
    (root / desc).write_bytes(inference._canonical(play) + b"\n")
    if digest(root / init) != inference.PUBLIC_INIT_SHA256 or digest(root / desc) != inference.PUBLIC_IMPORT_SHA256:
        raise ValueError("Unexpected initialization data")

    releases = {}
    for number, (name, _, checkpoint) in MODELS.items():
        if number in SOURCE_WEIGHTS:
            original = SOURCE_WEIGHTS[number]
            inference.prepare_inference(originals[f"weights/{original}.json"], original, weights, model=int(number))
        else:
            # Only the two pinned release files. Never copy a private source directory or its ancillary files.
            source = inference_dir / f"{checkpoint}.json"
            if digest(source) != checkpoint:
                raise ValueError(f"Wrong inference weights for Basilisk {number}")
            copy(source, weights / source.name)
            inference.scorer_templates(weights, int(number), checkpoint)
        payload = weights / f"{checkpoint}.json"
        if digest(payload) != checkpoint or name != inference.MODELS[int(number)]:
            raise ValueError(f"Wrong release identity for Basilisk {number}")
        releases[number] = {"name": name, "checkpoint_sha256": checkpoint,
                            "model_state_sha256": json.loads(payload.read_bytes())["state_sha256"]}
    return releases


def boards(root: Path, releases: dict) -> None:
    # The play-only state hashes cover the same parameters with empty optimizer slots.
    # Keep the evaluated board and the site's rated results unchanged.
    path = "benchmarks/pauper-ladder-v3/benchmark.json"
    board = json.loads((REPO / path).read_bytes())
    for field in (*make_london_human_board.LADDER_FIELDS, "export_blocks"):
        board.pop(field, None)
    for bot in board["bots"]:
        bot.pop("evaluation_identity", None)
    for number in SOURCE_WEIGHTS:
        bot = next(b for b in board["bots"] if b["name"] == releases[number]["name"])
        cmd = bot["command"]
        cmd[cmd.index("--expect-model-state") + 1] = releases[number]["model_state_sha256"]
    (root / path).parent.mkdir(parents=True)
    (root / path).write_text(json.dumps(board, indent=2) + "\n", encoding="utf-8")
    with tempfile.TemporaryDirectory() as temp:
        local, registry = Path(temp) / "local.json", Path(temp) / "registry.json"
        local.write_text("{}", encoding="utf-8")
        entrants = [{"name": model["name"], "label": f"Basilisk {n}",
                     "model_state_sha256": model["model_state_sha256"], "scorer_config": "", "checkpoint": ""}
                    for n, model in releases.items() if n not in SOURCE_WEIGHTS]
        registry.write_text(json.dumps({"entrants": entrants}), encoding="utf-8")
        london, _ = make_london_human_board.make(REPO / "benchmarks/pauper-ladder-v2/benchmark.json",
                                                 local, registry, "london_bridge.exe", fast.BASE)
    path = root / "benchmarks" / london["id"] / "benchmark.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(london, indent=2) + "\n", encoding="utf-8")


def python_runtime(cache: Path, root: Path) -> None:
    with zipfile.ZipFile(fetch(cache, *PYTHON)) as runtime:
        runtime.extractall(root / "py")
    with zipfile.ZipFile(fetch(cache, *SOCKETS)) as wheel:
        wheel.extractall(root / "py")
    (root / "py/python313._pth").write_text(
        "python313.zip\n.\n../python\n../integrations/mtg_kernel\n../integrations/mtg_kernel/london_human\n",
        encoding="ascii")


def output(cwd: Path, *command: str) -> str:
    return subprocess.check_output(command, cwd=cwd, encoding="utf-8").strip()


def native(kernel: Path, binaries: Path, london: Path, london_binaries: Path, root: Path) -> None:
    revision = output(kernel, "git", "rev-parse", "HEAD")
    board = json.loads((REPO / "benchmarks/pauper-ladder-v3/benchmark.json").read_bytes())
    if (revision != KERNEL or revision not in board["engine"]["command"]
            or output(london, "git", "rev-parse", "HEAD") != fast.BASE):
        raise ValueError(f"Expected the two player engines at {KERNEL} and {fast.BASE}")
    fast.verify(kernel)
    fast.verify(london)
    copy(london_binaries / "agent_bridge_v1.exe", root / "bin/london_bridge.exe")
    for name in ("agent_bridge_v1.exe", "spellbench_scorer_v1.exe"):
        copy(binaries / name, root / "bin" / name)
    catalog = subprocess.check_output([binaries / "spellbench_kernel_catalog.exe"])
    (root / "bin/catalog.json").write_bytes(catalog)
    licenses = root / "licenses"
    copy(kernel / "LICENSE.txt", licenses / "mtg-kernel.txt")
    copy(london / "LICENSE.txt", licenses / "mtg-kernel-london.txt")
    # Notices for the allocator, the Rust runtime and the selected release dependency tree.
    sysroot = Path(output(kernel, "rustc", "--print", "sysroot"))
    shutil.copytree(sysroot / "share/doc/rust/licenses", licenses / "rust")
    registry = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo")) / "registry/src"
    tree = set()
    for source in (kernel, london):
        tree.update(output(source, "cargo", "tree", "--locked", "--offline", "-p", "mtg-kernel", "--edges",
                           "normal", "--prefix", "none", "--format", "{p}").splitlines())
    for crate in sorted(tree):
        name, version, *_ = crate.split()
        if name == "mtg-kernel":
            continue
        package = f"{name}-{version[1:]}"
        source = next(registry.glob(f"index.crates.io-*/{package}"))
        notices = [p for p in source.rglob("*") if p.is_file() and p.name.startswith(("LICENSE", "NOTICE", "COPYING"))]
        if not notices:
            raise ValueError(f"Missing license for {package}")
        for path in notices:
            copy(path, licenses / "crates" / package / path.relative_to(source))


def sources(root: Path) -> None:
    for name in output(REPO, "git", "ls-files", "python/spellbench", "integrations/mtg_kernel").splitlines():
        path = Path(name)
        if name.startswith("python/spellbench/"):
            if path.parts[2] in ("llm", "site") or path.suffix not in (".py", ".html", ".json", ".md"):
                continue
            if path.parts[2] == "bench" and path.name not in ("__init__.py", "definition.py"):
                continue
        elif path.parent.as_posix() == "integrations/mtg_kernel/london_human":
            if not path.name.startswith("kernel_") or not name.endswith("_london_human_v1.py"):
                continue
        elif (len(path.parts) != 3 or not path.name.startswith("kernel_")
              or not (name.endswith("_v2.py") or path.name == "kernel_flat_bot.py")):
            continue
        copy(REPO / path, root / path)
    copy(REPO / "LICENSE.txt", root / "licenses/spellbench.txt")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("kernel", "binaries", "london", "london-binaries", "inference", "cache", "out"):
        parser.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args()
    cache = args.cache.resolve()
    cache.mkdir(parents=True, exist_ok=True)
    folder = args.out.resolve() / NAME
    root = folder / "runtime"
    root.mkdir(parents=True)
    python_runtime(cache, root)
    releases = models(cache, root, args.inference.resolve())
    boards(root, releases)
    sources(root)
    native(args.kernel.resolve(), args.binaries.resolve(), args.london.resolve(), args.london_binaries.resolve(), root)
    files = {p.relative_to(root).as_posix(): digest(p) for p in sorted(root.rglob("*")) if p.is_file()}
    info = {"version": VERSION, "kernel": KERNEL, "london": fast.BASE, "hand_knowledge": knowledge.RUNTIME,
            "payment_policy": fast.PAYMENT, "backports": [knowledge.DEPARTURES, knowledge.REVEALS],
            "spellbench": output(REPO, "git", "rev-parse", "HEAD"), "models": releases, "files": files}
    (root / "bundle.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    copy(Path(__file__).with_name("START-HERE.txt"), folder / "START-HERE.txt")
    (folder / "Play Basilisk.cmd").write_text(
        '@echo off\nsetlocal\ntitle Play against Basilisk\n'
        'if not exist "%~dp0runtime\\py\\python.exe" (\n'
        '  echo Extract the entire ZIP first, then open this file in the extracted folder.\n'
        '  pause\n  exit /b 1\n)\n'
        'set "PATH=%~dp0runtime\\py;%PATH%"\n'
        '"%~dp0runtime\\py\\python.exe" -B -X utf8 -m spellbench.human.basilisk\n'
        'if errorlevel 1 (\n  pause\n  exit /b 1\n)\n', encoding="ascii", newline="\r\n")
    archive = folder.with_suffix(".zip")
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                bundle.write(path, path.relative_to(folder.parent))
    sums = archive.with_suffix(".zip.sha256")
    sums.write_text(f"{digest(archive)}  {archive.name}\n", encoding="ascii")
    print(sums.read_text(encoding="ascii"))


if __name__ == "__main__":
    main()
