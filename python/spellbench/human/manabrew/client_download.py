"""Fetch Manabrew's stock web client on the player's machine, independently of Spellbench.

The upstream 3.80.0 web image has exactly one layer for /srv/manabrew. No Docker daemon,
base image, client build, package manager, registry account or executable installer is needed.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tarfile
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable
from http.client import HTTPException
from pathlib import Path, PurePosixPath

REPOSITORY = "witchesofthehill/manabrew-web"
# ghcr.io/witchesofthehill/manabrew-web:3.80.0, Linux amd64 manifest
# sha256:504bba4cf761c9a34a5f03e65543373419e2b234a99c223aee129915b16f418b
LAYER = "80b62ee84b397a88563067104043ec3269d53c35180c46c6ea881c5fb3f64a74"
SIZE = 62_815_979
CONTENTS = "4eb497cba56894d37c19ecdd36c59a550b1836e78fa572a2dab815112b1a3667"
PREFIX = PurePosixPath("srv/manabrew")


def _verified(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size != SIZE:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == LAYER


def _contents(root: Path) -> str:
    """SHA-256 of the sorted sha256sum lines, relative to the web root."""
    checksum = hashlib.sha256()
    for name in sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()):
        with (root / name).open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        checksum.update(f"{digest}  {name}\n".encode())
    return checksum.hexdigest()


def _download(path: Path, progress: Callable[[str], None]) -> None:
    print("First launch: getting Manabrew 3.80.0 from GitHub (60 MiB)...", flush=True)
    progress("Connecting to GitHub for the first download (60 MiB)…")
    url = f"https://ghcr.io/token?scope=repository:{REPOSITORY}:pull&service=ghcr.io"
    with urllib.request.urlopen(url, timeout=30) as response:
        token = json.loads(response.read(32768))["token"]
    request = urllib.request.Request(f"https://ghcr.io/v2/{REPOSITORY}/blobs/sha256:{LAYER}")
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=60) as response, path.open("xb") as dest:
        while chunk := response.read(1024 * 1024):
            if dest.tell() + len(chunk) > SIZE:
                raise ValueError("Manabrew download exceeded the expected size")
            dest.write(chunk)
            progress(f"Downloading Manabrew from GitHub · {dest.tell() / 2**20:.0f} of {SIZE / 2**20:.0f} MiB")
            if dest.tell() % (10 * 1024 * 1024) == 0:
                print(f"  {dest.tell() // (1024 * 1024)} MiB", flush=True)
    if not _verified(path):
        raise ValueError("Manabrew download failed its size or SHA-256 check")


def _unpack(archive: Path, root: Path) -> None:
    """Only regular files under the web root. Never extract tar links, permissions or device nodes."""
    with tarfile.open(archive, "r:gz") as tar:
        for item in tar:
            if item.isdir():
                continue
            rel = PurePosixPath(item.name).relative_to(PREFIX)
            if not item.isfile() or ".." in rel.parts or "\\" in item.name or ":" in item.name:
                raise ValueError("Unexpected path or type in the Manabrew client")
            dest = root.joinpath(*rel.parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(item) as src, dest.open("xb") as out:
                shutil.copyfileobj(src, out)
    if not (root / "index.html").is_file():
        raise ValueError("No index.html in the Manabrew client")


def install(cache: Path, *, progress: Callable[[str], None] = lambda _: None) -> Path:
    """Publish a verified client atomically. Keep only the web files between games."""
    cache.mkdir(parents=True, exist_ok=True)
    dist = cache / LAYER[:16]
    if not dist.exists():
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            download, stage = Path(tmp) / "download", Path(tmp) / "web"
            try:
                _download(download, progress)
            except (urllib.error.URLError, HTTPException, TimeoutError, ConnectionError) as exc:
                raise RuntimeError("Could not download Manabrew. Check your internet connection and access "
                                   "to GitHub (ghcr.io), then click Start game to retry.") from exc
            progress("Unpacking and checking Manabrew…")
            _unpack(download, stage)
            if _contents(stage) != CONTENTS:
                raise ValueError("Manabrew web files failed verification")
            try:
                stage.rename(dist)
            except FileExistsError:
                pass  # Another launcher finished first. Verify that copy below.
            else:
                return dist
    progress("Checking the saved Manabrew files…")
    if _contents(dist) != CONTENTS:
        raise ValueError(f"Damaged Manabrew cache. Close Play, remove {dist} and try again.")
    return dist
