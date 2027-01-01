"""The local play page: its own script, run by Node with stand-ins for the few browser parts it uses."""

from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from spellbench.human.server import PAGE

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="needs Node")

# The page asks the server for its state and draws it. Here the first answer is the state, and the next never comes.
BROWSER = '''
const [script, state] = JSON.parse(require("fs").readFileSync(0, "utf8"));
const elements = {};
const document = {addEventListener() {}, getElementById: (id) => elements[id] ??= {style: {}, dataset: {}, innerHTML: "", textContent: ""}};
const answers = [{ok: true, json: async () => state}];
const fetch = () => answers.length ? Promise.resolve(answers.shift()) : new Promise(() => {});
new Function("document", "fetch", "location", "localStorage", "window", script)(
  document, fetch, {search: "?t=x"}, {getItem: () => null, setItem() {}}, {});
setTimeout(() => {
  console.log(JSON.stringify(Object.fromEntries(Object.entries(elements).map(([id, e]) => [id, e.innerHTML]))));
  process.exit();  // the page's clock would go on ticking
}, 50);
'''


def drawn(state: dict) -> dict[str, str]:
    """The HTML of every part of the page once it has drawn ``state``."""
    script = re.search(r"<script>\n(.*)</script>", PAGE.read_text(encoding="utf-8"), re.DOTALL).group(1)
    done = subprocess.run([NODE, "-e", BROWSER], input=json.dumps([script, {"version": 1, **state}]), capture_output=True,
                          text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def game(**observation) -> dict:
    sides = [{"seat": seat, "life": 20, "hand": [], "battlefield": [], "graveyard": []} for seat in ("p0", "p1")]
    return {"game": {"number": 1, "seat": "p0", "own_deck": "Burn", "opp_deck": "Elves"}, "opponent": "a bot", "label": "test",
            "wins": 0, "losses": 0, "results": [], "log": [], "stops": {}, "phases": [],
            "observation": {"active_seat": "p0", "turn": 3, "players": sides, "stack": [], **observation}}


@pytest.mark.parametrize(("step", "name"), [("draw", "Draw"), ("precombat_main", "Main1"), ("postcombat_main", "Main2"), ("end_step", "End")])
def test_the_page_lights_the_current_phase_alone_and_in_its_place(step: str, name: str) -> None:
    row = re.findall(r'<span class="pill (\w*)">(\w+)</span>', drawn(game(phase_step=step))["banner"])
    assert [label for lit, label in row if lit] == [name]
    assert [label for _, label in row] == ["Upk", "Draw", "Main1", "BegC", "Atk", "Blk", "Dmg", "Main2", "End"]
