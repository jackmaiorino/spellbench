"""Run the sealed MageZero image as a Spellbench agent on stdin and stdout.

    python integrations/magezero/magezero_agent.py --image sha256:ID

The container has no network, no files of this machine and no writable disk except a temporary one in memory, and it
runs as an ordinary user. `--image` takes the ID `docker image inspect --format '{{.Id}}'` prints, never a tag. When
this process ends, or is killed, the container sees its input close and ends too.
"""

from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path


def container(image: str, log_dir: Path | None = None) -> list[str]:
    """The Docker command. ``log_dir`` is for checks: the agent then writes one decision log per game there."""
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        raise ValueError("--image must be an image ID (sha256:...), not a tag")
    argv = ["docker", "run", "--rm", "--interactive", "--pull", "never", "--network", "none", "--read-only",
            "--user", "65534:65534", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "256",
            "--cpus", "2", "--memory", "5g", "--memory-swap", "5g",
            "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=1g,mode=1777"]
    if log_dir is None:
        return [*argv, image]
    path = log_dir.resolve(strict=True)
    if "," in str(path):
        raise ValueError("--log-dir must have no comma in its path")
    return [*argv, "--mount", f"type=bind,src={path},dst=/logs", image, "--log-dir", "/logs"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--image", required=True, help="the image ID, sha256:...")
    parser.add_argument("--log-dir", type=Path, help="write the agent's decision logs here (checks only)")
    args = parser.parse_args()
    return subprocess.call(container(args.image, args.log_dir))


if __name__ == "__main__":
    raise SystemExit(main())
