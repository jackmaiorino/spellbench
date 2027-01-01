"""The local play page: its own script, run by Node with stand-ins for the few browser parts it uses."""

from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from spellbench.human.server import PAGE
from spellbench.human.text import PHASES

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="needs Node")

# The page asks the server for its state, draws it and asks again. The second question comes only after it has drawn the
# state without an error, so the parts are written out then. After an error it would wait and retry: that ends the script.
BROWSER = '''
const fs = require("fs");
const [script, state] = JSON.parse(fs.readFileSync(0, "utf8"));
const elements = {}, answers = [{ok: true, json: async () => state}];
const document = {addEventListener() {}, getElementById: (id) => elements[id] ??= {style: {}, dataset: {}, innerHTML: ""}};
const fetch = async () => {
  if (answers.length) return answers.shift();
  fs.writeSync(1, JSON.stringify(Object.fromEntries(Object.entries(elements).map(([id, e]) => [id, e.innerHTML]))));
  return new Promise(() => {});
};
const retry = () => { throw new Error("the page could not draw this state"); };
new Function("document", "fetch", "location", "localStorage", "window", "setInterval", "setTimeout", script)(
  document, fetch, {search: "?t=x"}, {getItem: () => null, setItem() {}}, {}, () => {}, retry);
'''


def drawn(state: dict) -> dict[str, str]:
    """The HTML of every part of the page once it has drawn ``state``."""
    script = re.search(r"<script>\n(.*)</script>", PAGE.read_text(encoding="utf-8"), re.DOTALL).group(1)
    done = subprocess.run([NODE, "-e", BROWSER], input=json.dumps([script, {"version": 1, **state}]),
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def game(**observation) -> dict:
    players = [{"seat": seat, "life": 20, "hand": [], "battlefield": [], "graveyard": []} for seat in ("p0", "p1")]
    return {"game": {"number": 1, "seat": "p0", "own_deck": "Burn", "opp_deck": "Elves"}, "opponent": "a bot",
            "label": "test", "wins": 0, "losses": 0, "results": [], "log": [], "stops": {}, "phases": [],
            "observation": {"active_seat": "p0", "turn": 3, "players": players, "stack": [], **observation}}


@pytest.mark.parametrize("step", PHASES)
def test_the_page_lights_the_current_step_alone_and_in_its_place(step: str) -> None:
    row = drawn(game(phase_step=step))["banner"].split('<span id="phases">')[1].split('<span id="clock">')[0]
    pills = re.findall(r'<span class="pill (\w*)">(\w+)</span>', row)
    turn = ["Pre", "Untap", "Upk", "Draw", "Main1", "BegC", "Atk", "Blk", "Dmg", "EndC", "Main2", "End", "Clean"]
    name = dict(zip(PHASES, turn, strict=True))[step]
    assert [label for lit, label in pills if lit] == [name]
    assert [label for _, label in pills] == [label for label in turn if label == name or label not in ("Pre", "Untap", "Clean")]


def test_a_state_that_cannot_be_drawn_fails_here() -> None:
    """The page keeps such an error to itself and retries, so without this check every test above could pass on a broken page."""
    state = game(phase_step="draw")
    del state["log"]                                # drawn after the phases
    with pytest.raises(AssertionError, match="could not draw"):
        drawn(state)
