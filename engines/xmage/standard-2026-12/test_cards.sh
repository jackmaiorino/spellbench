#!/usr/bin/env bash
# Run only the candidate card fixtures against the same patched sources as the build.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/pins.env"
BUILD=$(cd "${1:?pass the December build directory}" && pwd)
XMAGE_REPO=$(cd "${2:?pass the XMage source clone used to build it}" && pwd)
python3 - "$BUILD/BUILD-MANIFEST.json" "$XMAGE_COMMIT" <<'PY'
import json
import sys
from pathlib import Path

manifest = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
if manifest["xmage_commit"] != sys.argv[2] or manifest["patch_series"] != "applied":
    sys.exit("expected the December candidate build")
PY
SRC="$BUILD/src"
# The regular engine build exports only the four runtime modules. Keep the
# patched player, engine and set files when adding XMage's test dependencies.
git -C "$XMAGE_REPO" -c core.autocrlf=false archive --format=tar "$XMAGE_COMMIT" -- \
    Mage.Server Mage.Tests Mage.Server.Plugins ':(exclude)Mage.Server.Plugins/Mage.Player.AI' | tar -x -C "$SRC"
for test in "$HERE"/tests/Spellbench*Test.java; do
    folder="$SRC/Mage.Tests/src/test/java/$(sed -n 's/^package \(.*\);.*/\1/p' "$test" | tr . /)"
    mkdir -p "$folder"
    cp "$test" "$folder/"
done
rm -rf "$SRC/Mage.Tests/target/surefire-reports" # only this run's results count
export MAVEN_OPTS=${MAVEN_OPTS:--Xmx5g}
mvn -B -q -f "$SRC/pom.xml" -pl Mage.Tests -am test \
    -Djacoco.skip=true -Dtest='Spellbench*Test' -Dsurefire.failIfNoSpecifiedTests=false
# The reactor also includes modules without our tests. Check results explicitly.
python3 - "$HERE/tests" "$SRC/Mage.Tests/target/surefire-reports" <<'PY'
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sources, reports = map(Path, sys.argv[1:])
for source in sorted(sources.glob("Spellbench*Test.java")):
    package = re.search(r"^package (.+);", source.read_text(encoding="utf-8"), re.MULTILINE)[1]
    root = ET.parse(reports / f"TEST-{package}.{source.stem}.xml").getroot()
    cases = root.findall("testcase")
    if not cases or any(case.find(tag) is not None for case in cases for tag in ("skipped", "failure", "error")):
        sys.exit(f"{source.stem} did not pass completely")
    print(f"{source.stem} passed {len(cases)} tests")
PY
