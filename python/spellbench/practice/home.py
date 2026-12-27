"""The planner builds a local command and never receives the visitor's bot or file paths."""

from __future__ import annotations

import re
from html import escape

from ..practice_client import OFFICIAL_URL
from .board import DEFAULT_OPPONENT

SITE = "https://jackmaiorino.github.io/spellbench/"
REPO = "https://github.com/jackmaiorino/spellbench"
CLIENT = "/practice_client.py"


def _choices(name: str, choices: dict[str, str], default: str) -> str:
    items = []
    for key, label in choices.items():
        if not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_-]*", key):
            raise ValueError("practice identifiers must be single command arguments")
        checked = " checked" if key == default else ""
        items.append(f'<label><input type="checkbox" name="{name}" value="{key}"{checked}>'
                     f'<span>{escape(label)}</span></label>')
    return "\n".join(items)


def home_page(catalog: dict) -> str:
    opponents = catalog["opponents"]
    opponent = DEFAULT_OPPONENT if DEFAULT_OPPONENT in opponents else next(iter(opponents))
    decks = catalog["decks"]
    deck = "Burn" if "Burn" in decks else decks[0]
    limit = catalog["max_pairs"]
    opponents_html = _choices("opponent", opponents, opponent)
    decks_html = _choices("deck", {d: d for d in decks}, deck)
    options = "".join(f"<option>{i}</option>" for i in range(1, limit + 1))
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Practice your bot · Spellbench</title>
<style>{_STYLE}</style>
<script defer src="/planner.js"></script>
</head>
<body>
<header><nav aria-label="Main"><a class="wordmark" href="{SITE}">Spellbench</a>
<a aria-current="page" href="/">Practice</a><a href="/community">Community</a>
<a href="{SITE}">Leaderboard</a></nav></header>
<main>
<div class="intro">
<p class="tag">Pauper · Unrated</p>
<h1>Try your bot in both seats</h1>
<p>Run your model locally. Spellbench hosts the game and sends your bot the choices.
Only you get the results unless you decide to share them.</p>
</div>
<div class="workspace">
<section aria-labelledby="plan">
<h2 id="plan">Choose your games</h2>
<div class="presets" hidden><button id="quick" type="button">Quick pair</button>
<button id="suite" type="button">All decks</button></div>
<div id="options" hidden data-limit="{limit}">
<fieldset><legend>Opponents</legend><div class="choices">{opponents_html}</div></fieldset>
<fieldset><legend>Mirror decks</legend><div class="choices">{decks_html}</div></fieldset>
<label class="repeat">Pairs per matchup <select id="repeat">{options}</select></label>
</div>
<p class="hint">One pair plays the same matchup twice, once in each seat.
Choose up to {limit} pairs per session. One session plays at a time.
The 30-minute limit starts when your turn begins.</p>
</section>
<section class="launch" aria-labelledby="run">
<div class="number"><h2 id="run">Run locally</h2><output id="count" aria-live="polite">2 games</output></div>
<p>Save the <a href="{CLIENT}" download>Python client</a> next to your protocol v2 bot.
Use Python 3.11 or newer.</p>
<pre><code id="command">python practice_client.py --opponent {opponent} --deck {deck} -- python my_bot.py</code></pre>
<button class="primary" id="copy" type="button" hidden>Copy command</button>
<p class="hint" id="note" role="status">Replace <code>python my_bot.py</code> with your bot command.
Keep the client open until it saves the result.</p>
<noscript>The command above runs one pair. See the
<a href="{REPO}/blob/main/docs/practice.md">command guide</a> to change the matchup.</noscript>
<p class="tip">New to Spellbench? Try the <a href="{REPO}/blob/main/examples/minimal_bot.py">example bot</a>
or read the <a href="{REPO}/blob/main/spec/SPELLBENCH_PROTOCOL_V2.md">protocol</a>.</p>
</section>
</div>
<div class="next">
<section><h2>Share a result</h2>
<p>Replace <code>FILE</code> with the receipt path the client prints. Use <code>show</code> to review it
offline. Use <code>post</code> and confirm to share the whole session.</p>
<pre><code>python practice_client.py show FILE
python practice_client.py post FILE</code></pre>
<p><a href="/community">View community results</a></p></section>
<section><h2>Enter the official ladder</h2>
<p>Only a new run can count toward Elo. Request a slot and commit to publishing every
attempt before play. A maintainer reviews the entry and schedules the run with you.</p>
<p><a href="{OFFICIAL_URL}">Request an official run</a></p></section>
</div>
</main>
<footer><a href="{REPO}/blob/main/docs/practice.md">Privacy and limits</a>
<a href="{REPO}/blob/main/python/spellbench/practice_client.py">Client source</a></footer>
</body>
</html>
"""


_STYLE = """
:root { color-scheme:light dark; --bg:#f5f7fb; --panel:#fff; --text:#162339; --sub:#47576b;
  --line:#ced8e4; --accent:#165ca9; --soft:#e8f2ff; --mark:#a4342a }
@media(prefers-color-scheme:dark) {
  :root { --bg:#111418; --panel:#1a2028; --text:#e5edf8; --sub:#b6c5d6;
    --line:#3c4b60; --accent:#8ac1fc; --soft:#1d3550; --mark:#ffb4a9 }
}
* { box-sizing:border-box }
body { margin:0; color:var(--text); background:var(--bg); font:16px/1.55 system-ui,sans-serif }
nav,main,footer { width:min(67rem,92%); margin:auto }
header { background:var(--panel); border-bottom:1px solid var(--line) }
nav,footer,.number,.repeat { display:flex; align-items:center; gap:1.3rem; flex-wrap:wrap }
nav,footer { padding:1.1rem 0; font-size:.94rem }
nav a { text-decoration:none; color:var(--sub); font-weight:550 }
.wordmark { color:var(--text); font-size:1.27rem; letter-spacing:-.035em; margin-right:auto; font-weight:750 }
a,nav a[aria-current],.tag { color:var(--accent) }
a { text-underline-offset:.18em }
a:hover { text-decoration:underline }
.intro { padding:clamp(1.6rem,5vw,3.2rem) 0 2rem; max-width:44rem; font-size:1.1rem }
.tag { font-size:.79rem; text-transform:uppercase; letter-spacing:.11em; font-weight:750 }
h1,h2,p { margin:0 }
h1 { font-size:clamp(1.85rem,4.2vw,3rem); line-height:1.13; letter-spacing:-.045em; margin:.45rem 0 .9rem }
h2 { font-size:1.29rem; line-height:1.3; letter-spacing:-.02em }
.workspace,.next { display:grid; grid-template-columns:1.06fr 1fr; gap:1.35rem }
section { min-width:0; padding:clamp(1rem,3vw,1.8rem) }
.workspace section { background:var(--panel); border:1px solid var(--line); border-radius:.95rem }
.next section { padding-left:.1rem }
.next { padding:1rem 0 }
section > p,.presets,fieldset,.repeat { margin-top:1.1rem }
p { color:var(--sub) }
button,select,.choices span { background:var(--panel); color:var(--text); border-radius:.45rem;
  border:1px solid var(--line); padding:.48rem .74rem; font:inherit; cursor:pointer }
button:hover,select:hover,.choices span:hover { border-color:var(--accent) }
button,legend,.repeat,.choices span { font-size:.93rem; font-weight:600 }
.primary { color:white; background:#165ca9; font-size:1rem; border:0; padding:.7rem 1.1rem }
.primary:disabled { opacity:.6; cursor:default }
fieldset { padding:0; border:0; min-width:0; margin-inline:0 }
legend { margin-bottom:.5rem; padding:0 }
.choices { display:flex; flex-wrap:wrap; gap:.42rem }
.choices input { position:absolute; width:1px; height:1px; opacity:0 }
.choices span { display:block; font-weight:500 }
.choices input:checked + span { color:var(--accent); border-color:var(--accent); background:var(--soft) }
.choices input:checked + span:before { content:"✓ " }
.choices input:focus-visible + span,:focus-visible { outline:3px solid var(--accent); outline-offset:3px }
.repeat { gap:.65rem }
.number { justify-content:space-between }
output { font-weight:650; color:var(--accent); background:var(--soft); padding:.27rem .7rem; border-radius:2rem }
[data-error] { color:var(--mark) }
code { font:.94rem/1.6 ui-monospace,Consolas,monospace }
pre { padding:1rem 1.1rem; background:var(--bg); border:1px solid var(--line); border-radius:.58rem;
  white-space:pre-wrap; overflow-wrap:anywhere; user-select:all }
.hint,.tip { font-size:.93rem }
.tip,footer { border-top:1px solid var(--line); padding-top:1rem }
footer { padding-bottom:2.4rem }
@media(max-width:48rem){
  .workspace,.next { grid-template-columns:1fr }
  .next { gap:0 }
  nav { gap:.6rem .9rem; font-size:.88rem }
  .wordmark { width:100% }
}
"""
