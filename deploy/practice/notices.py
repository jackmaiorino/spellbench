"""Collect notices for the Linux build, following the public player packaging procedure."""

import os
import shutil
import subprocess
from pathlib import Path


def output(*args):
    return subprocess.check_output(args, text=True, encoding="utf-8").strip()


def collect(dest: Path) -> None:
    rust = Path(output("rustc", "--print", "sysroot"))
    shutil.copytree(rust / "share/doc/rust/licenses", dest / "rust")
    registry = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo")) / "registry/src"
    tree = output("cargo", "tree", "--locked", "--offline", "-p", "mtg-kernel", "--edges", "normal",
                  "--prefix", "none", "--format", "{p}")
    for line in sorted(set(tree.splitlines())):
        name, version, *_ = line.split()
        if name == "mtg-kernel":
            continue
        package = f"{name}-{version.removeprefix('v')}"
        source, = registry.glob(f"index.crates.io-*/{package}")
        notices = [file for file in source.rglob("*") if file.is_file()
                   and file.name.startswith(("LICENSE", "NOTICE", "COPYING"))]
        if not notices:
            raise RuntimeError(f"Missing notices for {package}")
        for file in notices:
            target = dest / "crates" / package / file.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)


if __name__ == "__main__":
    collect(Path("../bin/licenses"))
