"""Backport the public name-level hand rules into the two standalone player engines."""

import hashlib
from pathlib import Path
import subprocess
import tempfile

CLASSIC = "d11d986d9db790425584512de1757d240a8553ff"
LONDON = "279c17bd1f78f063e6a27f2c34fc31bbfb9f8fc9"
# Public mtg-kernel merges #548 and #570. London already has the departure fix.
DEPARTURES = "28f05df54bf09f89931a8b5dbf234703cf7d321f"
REVEALS = "20540d35e8ab7dfdab02ecc64f90d06af433ec56"
PATHS = ("mtg-kernel/src", "data/flat_policy_v2", "mtg-kernel/tests/pauper/landcycling_omen.rs")
RUNTIME = "hand_knowledge_by_name_v2"
OUTPUTS = {
    CLASSIC: "6bd5d901367b1f10be927d7cb4b9ac2f54e034619dea14a72cae75bef3a832a5",
    LONDON: "1ed65a3496f0acb23005dc97b47f945eb0486430742bfecf0538133951871802",
}


def _classic_context(departures: str, reveals: str) -> str:
    """The older release predates a unit-test fixture and the unrelated shroud feature."""
    i = reveals.index("@@ -13802,7 +13877,7 @@ mod tests {")
    j = reveals.index("\n@@ ", i) + 1
    if "a Mountain tapped to cast Highway Robbery" not in reveals[i:j]:
        raise ValueError("Unexpected fixture hunk")
    reveals = reveals[:i] + reveals[j:]
    # At the two insertion points, restore the trailing context from the first patch.
    for here, earlier in (("@@ -2485,", "@@ -2478,"), ("@@ -2762,", "@@ -2746,")):
        end = reveals.index("\n@@ ", reveals.index(here))
        old_end = departures.index("\n@@ ", departures.index(earlier))
        context = "\n".join(departures[:old_end].splitlines()[-3:])
        reveals = reveals[:end].rsplit("\n", 3)[0] + "\n" + context + reveals[end:]
    return (reveals.replace("@@ -2978,6 +2984,7", "@@ -2978,5 +2984,6", 1)
            .replace("             public_shroud_v1: false,\n", "", 1))


def plan(root: Path, base: str) -> dict[Path, str]:
    """Apply to a pristine scratch copy. Pin the entire result before writing into a build checkout."""
    def git(*args):
        return subprocess.check_output(["git", "-C", str(root), *args]).decode("utf-8").replace("\r\n", "\n")

    def changes(commit):
        return git("diff", "--no-ext-diff", "--no-textconv", "--no-color", "--no-renames", "--src-prefix=a/",
                   "--dst-prefix=b/", "--diff-algorithm=myers", "--indent-heuristic", "-U3", commit + "^1", commit,
                   "--", *PATHS)

    if base not in OUTPUTS:
        raise ValueError("Unsupported player engine")
    patches = [changes(REVEALS)]
    if base == CLASSIC:
        departures = changes(DEPARTURES)
        patches = [departures, _classic_context(departures, patches[0])]
    names = sorted({line[6:] for patch in patches for line in patch.splitlines() if line.startswith("+++ b/")})
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        for name in names:
            if not (scratch / name).resolve().is_relative_to(scratch.resolve()):
                raise ValueError("Unexpected backport path")
            path = scratch / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(git("show", base + ":" + name).encode())
        for patch in patches:
            subprocess.run(["git", "apply", "--no-index", "--whitespace=error", "-"], input=patch.encode(),
                           cwd=scratch, check=True)
        files = {name: (scratch / name).read_text(encoding="utf-8") for name in names}

    # Spellbench enables neutral choices on both the live and lockstep sessions before the first action.
    session = "mtg-kernel/src/rl_session.rs"
    reset = "        self.state.engine.spellbench_neutral_v1.choices = true;"
    if files[session].count(reset) != 2:
        raise ValueError("Missing player session")
    files[session] = files[session].replace(reset, reset + "\n        self.state.enable_hand_knowledge_by_name_v2();")
    digest = hashlib.sha256()
    for name, content in files.items():
        digest.update(f"{hashlib.sha256(content.encode()).hexdigest()}  {name}\n".encode())
    if digest.hexdigest() != OUTPUTS[base]:
        raise ValueError(f"Unexpected hand knowledge backport for {base}: {digest.hexdigest()}")
    return {root / name: content for name, content in files.items()}
