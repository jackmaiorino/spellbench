"""Stage the exact patch series for the December candidate outside the source tree."""

import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# These classes no longer use UUID.randomUUID at the December pin.
OBSOLETE = {
    "Mage.Sets/src/mage/cards/f/Flickerform.java",
    "Mage.Sets/src/mage/cards/i/IllithidHarvester.java",
    "Mage.Sets/src/mage/cards/s/SalvationSwan.java",
}


def entries(patch):
    header, *sections = re.split(rb"(?=^diff --git a/)", patch.read_bytes(), flags=re.MULTILINE)
    return header, [(s.split(b" ", 3)[2][2:].decode("utf-8"), s) for s in sections]


def stage(destination):
    """Keep unmodified upstream hunks byte-for-byte, including LF on Windows."""
    shutil.copytree(HERE.parent / "patches", destination)
    _, revisions = entries(HERE / "patches/xmage/0006-streams-and-ids.patch")
    omit = OBSOLETE | {path for path, _ in revisions}
    found = set()
    for patch in (destination / "xmage").glob("*.patch"):
        header, sections = entries(patch)
        kept = []
        for path, section in sections:
            if path in omit:
                found.add(path)
            else:
                kept.append(section)
        patch.write_bytes(header + b"".join(kept))
    if omit != found:
        raise ValueError(f"missing inherited patch targets: {sorted(omit - found)}")
    shutil.copytree(HERE / "patches", destination, dirs_exist_ok=True)


if __name__ == "__main__":
    stage(Path(sys.argv[1]))
