#!/usr/bin/env bash
# Sets up the fdn-draftzero-v1 board on your own x64 Linux or Windows machine, from public files only. Runs in bash on
# Linux and in Git Bash on Windows. benchmarks/fdn-draftzero-v1/LOCAL.md says what to do next.
#
#   scripts/home.sh --out DIR [--gnn]
#
# --out  a new directory outside this repository; finished steps are kept, so a rerun continues where it stopped
# --gnn  also download DraftZero's graph network and build its container image (needs Docker)
#
# Needs git, curl, tar and uv. JDK 23.0.1 and Maven 3.9.8 are downloaded into DIR/tools: the engine's build manifest
# records both versions, and the board accepts only the reviewed manifest.
set -euo pipefail

HERE=$(cd "$(dirname "$0")/.." && pwd)
REPO=$(cd "$HERE/../.." && pwd)
# The Spellbench commit the reviewed engine was built from, and the SHA-256 of the manifest that build writes.
ENGINE_COMMIT=004913a4fd8e2455f8dfcbcd73a15c568a56bcc2
ENGINE_MANIFEST=3b54f3f66cbb135b55dcc19cac5d310447ca78017d1309db05a4d530030c9d93
ENGINE_SOURCE=https://github.com/jackmaiorino/spellbench.git
JDK_BASE=https://download.java.net/java/GA/jdk23.0.1/c28985cbf10d4e648e4004050f8781aa/11/GPL
MAVEN=apache-maven-3.9.8
MAVEN_URL=https://archive.apache.org/dist/maven/maven-3/3.9.8/binaries/$MAVEN-bin.tar.gz
MAVEN_SHA256=067672629075b740e3d0a928e21021dd615a53287af36d4ccca44e87e081d102
case "$(uname -s)-$(uname -m)" in
  Linux-x86_64)
    JDK=openjdk-23.0.1_linux-x64_bin.tar.gz EXE=
    JDK_SHA256=dc9b6adc1550afd95e30e131c1c38044925cb656923f92f6dbf0fbd8c1405629 ;;
  MINGW*-x86_64 | MSYS*-x86_64)
    JDK=openjdk-23.0.1_windows-x64_bin.zip EXE=.exe
    JDK_SHA256=aef21ac9784cd3cdedae1126fba91c496633e47bd251f8550fa8e2fc79288732 ;;
  *) echo "this script supports x64 Linux and x64 Windows (Git Bash)" >&2; exit 2 ;;
esac

OUT=""
GNN=0
while [ $# -gt 0 ]; do
  case "$1" in
    --out) [ $# -ge 2 ] || { echo "--out needs a directory" >&2; exit 2; }; OUT="$2"; shift 2 ;;
    --gnn) GNN=1; shift ;;
    *) echo "unknown argument $1" >&2; exit 2 ;;
  esac
done
[ -n "$OUT" ] || { echo "--out is required" >&2; exit 2; }
for needed in git curl tar uv; do
  command -v "$needed" >/dev/null || { echo "$needed is not on the PATH" >&2; exit 2; }
done
if [ "$GNN" = 1 ]; then
  docker info >/dev/null 2>&1 || { echo "--gnn needs a running Docker that this user can reach" >&2; exit 2; }
fi
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd -P)
refuse() { rmdir "$OUT" 2>/dev/null || true; echo "$1" >&2; exit 2; }
case "$OUT/" in "$(cd "$REPO" && pwd -P)"/*) refuse "--out must be outside the repository" ;; esac
case "$OUT" in *[[:space:]]*) refuse "--out must have no spaces in its full path: the engine build cannot use them" ;; esac
# This script deletes unfinished steps in there, so it takes no directory that holds anything else.
if [ ! -f "$OUT/.spellbench-fdn-home" ]; then
  [ -z "$(ls -A "$OUT")" ] || refuse "--out must be new or empty: $OUT holds other files"
  : > "$OUT/.spellbench-fdn-home"
fi

# native paths for Java, Maven, Docker and Python on Windows
native() { if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else printf '%s' "$1"; fi; }
py() { uv run --locked --project "$(native "$REPO")" python "$@"; }
tool() { local name="$1"; shift; py "$(native "$REPO/python/tools/$name")" "$@"; }
step() { echo "== $*"; }
download() { # URL FILE SHA256
  if [ ! -f "$2" ]; then
    curl --fail --location --retry 3 --silent --show-error "$1" -o "$2.part"
    mv "$2.part" "$2"
  fi
  printf '%s *%s\n' "$3" "$2" | sha256sum --check --quiet || { echo "$2 does not match its checksum: delete it and rerun" >&2; exit 1; }
}

step "Python environment, JDK 23.0.1 and Maven 3.9.8"
py -c 'import spellbench'
mkdir -p "$OUT/tools"
tool_archive() { # DIRECTORY ARCHIVE URL SHA256: the .done file says that unpacking finished
  if [ -f "$OUT/tools/$1.done" ]; then return; fi
  rm -rf "$OUT/tools/$1"
  download "$3" "$OUT/tools/$2" "$4"
  case "$2" in
    *.zip) py -m zipfile -e "$(native "$OUT/tools/$2")" "$(native "$OUT/tools")" ;;
    *) tar -xzf "$OUT/tools/$2" -C "$OUT/tools" ;;
  esac
  : > "$OUT/tools/$1.done"
  rm "$OUT/tools/$2"
}
tool_archive jdk-23.0.1 "$JDK" "$JDK_BASE/$JDK" "$JDK_SHA256"
tool_archive "$MAVEN" "$MAVEN.tar.gz" "$MAVEN_URL" "$MAVEN_SHA256"
export JAVA_HOME="$OUT/tools/jdk-23.0.1"
# Java prints extra lines when these are set, and the build manifest records what it prints.
unset JAVA_TOOL_OPTIONS _JAVA_OPTIONS JDK_JAVA_OPTIONS
PYTHON_DIR=$(py -c 'import os, sys; print(os.path.dirname(sys.executable))')
if command -v cygpath >/dev/null 2>&1; then PYTHON_DIR=$(cygpath -u "$PYTHON_DIR"); fi
export PATH="$JAVA_HOME/bin:$OUT/tools/$MAVEN/bin:$PYTHON_DIR:$PATH"

step "engine, from Spellbench $ENGINE_COMMIT"
engine_manifest() { if [ -f "$OUT/engine/BUILD-MANIFEST.json" ]; then sha256sum < "$OUT/engine/BUILD-MANIFEST.json" | cut -c1-64; fi; }
if [ "$(engine_manifest)" != "$ENGINE_MANIFEST" ]; then
  rm -rf "$OUT/engine" "$OUT/engine-source"
  git clone --quiet --no-checkout "$(native "$REPO")" "$(native "$OUT/engine-source")"
  git -C "$OUT/engine-source" cat-file -e "$ENGINE_COMMIT^{commit}" 2>/dev/null ||
    git -C "$OUT/engine-source" fetch --quiet --depth 1 "$ENGINE_SOURCE" "$ENGINE_COMMIT"
  git -C "$OUT/engine-source" checkout --quiet --detach "$ENGINE_COMMIT"
  if [ -n "$EXE" ]; then
    # The reviewed engine was built on Linux. On Windows, Maven and Python end the lines of the pom files inside the jars
    # with CRLF. Make both write LF, and the build gives the reviewed manifest here too.
    printf '"-Dline.separator=\\n"\n' > "$OUT/tools/lf.args"
    export MAVEN_OPTS="${MAVEN_OPTS:--Xmx6g} @$(native "$OUT/tools/lf.args")"
    sed -i 's/tree\.write(path, /tree.write(path.open("wb"), /' \
      "$OUT/engine-source/engines/xmage/vendor/cabt/services/engine/prepare_reference.py"
  fi
  bash "$OUT/engine-source/engines/xmage/scripts/build.sh" --out "$OUT/engine" --xmage-repo "$OUT/xmage-src" \
    --m2 "$OUT/m2" > "$OUT/engine-build.log" 2>&1 || { tail -40 "$OUT/engine-build.log" >&2; exit 1; }
fi
got=$(engine_manifest)
if [ "$got" != "$ENGINE_MANIFEST" ]; then
  echo "this engine build differs from the reviewed one: $OUT/engine/BUILD-MANIFEST.json has SHA-256" >&2
  echo "$got, not $ENGINE_MANIFEST" >&2
  exit 1
fi
echo "matches the board's pinned manifest $got"
rm -rf "$OUT/engine/src" "$OUT/engine-source" "$OUT/xmage-src" "$OUT/m2"

step "card database"
if [ ! -f "$OUT/db/cards.h2.mv.db" ]; then
  rm -rf "$OUT/db-scan"
  mkdir -p "$OUT/db-scan" "$OUT/db"
  (cd "$OUT/db-scan" && java -Xmx2g -cp "$(native "$OUT/engine/lib")/*" mage.player.spellbench.x1.DeterminismCheck \
    --scan-only > scan.log 2>&1) || { tail -40 "$OUT/db-scan/scan.log" >&2; exit 1; }
  mv "$OUT/db-scan/db/cards.h2.mv.db" "$OUT/db/"
  rm -rf "$OUT/db-scan"
fi

step "model build: the board's engine overlay, the bot kit and the network's search"
INPUTS=$(native "$OUT/model-inputs")
# An interrupted download leaves a .part file, which would count against the download limit.
rm -f "$OUT/model-inputs"/*.part "$OUT/gnn-inputs"/*.part
if [ ! -f "$OUT/model-inputs/CI-INPUTS.json" ]; then
  tool xmage_model_ci_inputs.py --root "$INPUTS" || {
    echo "GitHub allows 60 anonymous calls an hour: wait and rerun, or set SPELLBENCH_CI_GITHUB_TOKEN" >&2; exit 1; }
fi
if [ ! -f "$OUT/model-build/BUILD.json" ]; then
  rm -rf "$OUT/model-build"
  tool xmage_model_build.py --engine "$(native "$OUT/engine")" --out "$(native "$OUT/model-build")" \
    --inputs "$INPUTS" --search-inputs "$INPUTS" --magezero-inputs "$INPUTS" --magezero-search-inputs "$INPUTS" \
    --draftzero-gnn-inputs "$INPUTS" --current-overlay --portable-manifest
fi

BOARD=(tool fdn_home.py board --home "$(native "$OUT")")
SUFFIX=
if [ "$GNN" = 1 ]; then
  step "graph network: weights, container image and the release's own test positions"
  tool fdn_home.py weights --root "$(native "$OUT/gnn-inputs")"
  docker build --quiet --target gnn --tag spellbench-xmage-models:gnn "$(native "$HERE/../../integrations/xmage-models")"
  IMAGE=$(docker image inspect --format '{{.Id}}' spellbench-xmage-models:gnn)
  rm -f "$OUT/gnn-check.json"
  tool xmage_gnn_backend.py check --manifest "$(native "$HERE/releases.json")" --root "$(native "$OUT/gnn-inputs")" \
    --image "$IMAGE" --report "$(native "$OUT/gnn-check.json")"
  BOARD+=(--image "$IMAGE")
  SUFFIX=-gnn
fi

step "boards"
for name in "try$SUFFIX" "full$SUFFIX"; do
  if [ ! -f "$OUT/boards/$name/benchmark.json" ]; then
    case "$name" in try*) "${BOARD[@]}" --name "$name" --decks 1 --pairs 1 ;; *) "${BOARD[@]}" --name "$name" ;; esac
  fi
done
echo "ready. From $REPO, try one deck first:"
echo "  uv run --locked spellbench bench run \"$(native "$OUT/boards/try$SUFFIX")\" --unrated"
