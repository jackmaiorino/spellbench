"""Static HTML for the benchmark site, rendered from plain view-model dicts.

The renderer is pure: each ``render_*`` function reads only its view and
returns the page text, so an unchanged view renders byte for byte. The view
shapes and the markup hooks the build relies on (``data-bot``,
``data-panel``, ``data-deck``, ``data-tag``, ``data-row`` then ``data-col``,
``id="hero"``, ``id="benchmarks"``) are the Task 6 and Task 8 contract in
``docs/design/2026-09-26-benchmark-site-plan.md``, extended since: leaderboard
rows carry ``bound`` and ``version``, Hero rows and their chips ``bound``,
deck tables ``fit_error``, and grid cells ``complete_pairs``. The protocol v2
contract adds the benchmark page's run facts (``protocol``, ``legacy``,
``fairness``, ``setup_rules``, ``attribution``, ``newer_runs`` and the run's
``status``, ``rated``, ``commitment`` and ``run_secret``) and a ``legacy``
flag on each Hero chip and Models rating row. A benchmark view must carry
every one of the page's protocol keys, a protocol v1 run's too, and they must
agree (``_protocol_gate``); a chip or rating row must carry its ``legacy``
flag. A missing key raises KeyError, so a half-built view fails loudly.

- Every data string goes through ``html.escape(value, quote=True)``,
  attribute values included. A bot ``url`` becomes a link only when it
  starts with ``http://`` or ``https://``; otherwise the text is plain text.
- Links are relative and explicit, never a bare directory. Benchmark pages
  sit two directories down (``b/<id>/index.html``), so their cross-page
  links start with ``../../``.
- Every bot name links to its section of the models page
  (``models.html#model-<name>``): the Hero rows, the leaderboard labels, the
  matchup grid headers and the attribution table. The link's ``title`` is
  the bot's description, so hovering names what the bot is.
- Pages load nothing external: one inline stylesheet with light and dark
  color tokens, inline SVG charts, and on benchmark pages a few lines of tab
  script. Without script every tab panel shows under its own heading.
- Charts read on their own: the Hero chart and every leaderboard draw an
  Elo axis with faint gridlines, each chart mark carries its label as hover
  text, and the matchup grid has a color legend. A benchmark page opens with
  tiles for the board at a glance, then its leaderboards and matchups, then
  the run's files, fairness verdict and setup. On a reference-panel board
  the grid's columns are the panel's bots (``_panel_opponents``).
- SVG x positions are percentages of the chart width with one decimal, so
  marks keep their shape at any width and the output stays stable.
- A rating that is only a bound (a row whose ``bound`` is ``"lower"`` or
  ``"upper"``) reads "at least" or "at most" (a sign before its number) and
  draws an open-ended arrow instead of an interval. A zero-width interval
  that is not a bound reads "interval not estimable".
"""

from __future__ import annotations

import html
import math
from typing import Any, Iterable, Mapping, Sequence

from ..practice_client import SERVER as PRACTICE_SERVER, SERVER_UNTIL as PRACTICE_UNTIL

SOCIAL_IMAGE_NAME = "og-image.png"  # at the site root; 1200x630 for summary_large_image cards

_SEP = " \N{MIDDLE DOT} "
_ARROW = "\N{RIGHTWARDS ARROW}"
_CHECK = "\N{CHECK MARK}"
_MINUS = "\N{MINUS SIGN}"
_NBSP = "\N{NO-BREAK SPACE}"
_ANCHOR_ELO_MILLI = 1_000_000  # the random bot's fixed Elo, 1000
_TINT_MAX = 55  # percent of the accent (or warning) color in a 100% (or 0%) grid cell
# A rating from a record of wins alone (or losses alone) is only a bound (hero.rating_bound).
_BOUND_SIGNS = {"lower": "\N{GREATER-THAN OR EQUAL TO}", "upper": "\N{LESS-THAN OR EQUAL TO}"}
_BOUND_RECORDS = {"lower": "unbeaten", "upper": "winless"}

# The benchmark page's protocol keys, every one required (_protocol_gate), and the protocol name of a
# legacy run. A v1 run's margins carry _LEGACY_LABEL in the Hero and on the Models page.
_V1_PROTOCOL = "spellbench/v1"
_V2_VIEW_KEYS = ("protocol", "legacy", "fairness", "setup_rules", "attribution", "newer_runs")
_V2_RUN_KEYS = ("status", "rated", "commitment", "run_secret")
_LEGACY_LABEL = f"(protocol{_NBSP}v1)"

_NAV = (
    ("Leaderboard", "index.html#hero"),
    ("Models", "models.html"),
    ("Benchmarks", "index.html#benchmarks"),
    ("Play", "play/index.html"),
    ("Join", "join.html"),
    ("Method", "method.html"),
)

_MODELS_SUBTITLE = (
    "What each bot on the benchmarks is, and its Elo above the random bot on each benchmark it entered. "
    "Bot names everywhere on the site link here."
)

# The home page's opening line: what Spellbench is, in the words people search for.
_INTRO = (
    "Spellbench rates Magic: The Gathering AI bots against each other across independently built rules "
    "engines, with one open wire protocol and Elo ratings re-derived from committed match ledgers."
)
_HERO_SUBTITLE = (
    "Each bot's Elo minus the random bot's, averaged over the benchmarks it entered. "
    "Whiskers show 95% intervals, which are approximate when combining benchmarks. "
    "The score compares skill above random across formats, not head-to-head results."
)

# The top table when the home view names one benchmark (``hero["headline"]``): {board} is its linked title.
_HEADLINE_SUBTITLE = "Each bot's Elo minus the random bot's on {board}, the current rated board."

# How a benchmark pairs the decks of its pool, as the Hero note says it.
_PAIRING_NOTES = {"mirror": "Mirror-only (both seats play the same deck)", "all_pairs": "Every ordered deck pairing"}

_JOIN_INTRO = (
    "Spellbench is a small protocol. The arena sends your bot one decision at a time as a line of JSON "
    "listing the legal choices, and your bot answers with the one it picks. Any language works: your bot "
    "is its own process reading standard input and writing standard output."
)

_METHOD_SECTIONS = (
    (
        "Games",
        "A benchmark uses a round robin or a fixed panel of local reference opponents. Each pair has two games. "
        "The bots swap seats and the decks stay in place. With a fixed starting seat, each bot goes first once. "
        "On mirror boards both seats use the same deck. A run can also use one fixed deck pairing or cover "
        "every ordered deck pairing in a pool. For example, if Burn goes first against Elves in both games, "
        "each bot gets one game going first with Burn and one going second with Elves.",
    ),
    (
        "Shuffles",
        "Protocol v2 gives each game its own secret. The two games shuffle independently so a bot cannot use "
        "cards it saw in one game to predict hidden cards in the other. The run publishes a commitment to its "
        "secret before play and reveals the secret afterwards, so anyone can recompute the shuffles. "
        "Older protocol v1 pairs shared one seed.",
    ),
    (
        "Reference panels and reused results",
        "A reference-panel benchmark evaluates entrants against the same versioned local opponents and reuses "
        "compatible earlier evaluations. A published snapshot cites the original validated runs. Entrants need "
        "not play one another: these ratings compare them through shared opponents, and unplayed head-to-head "
        "matchups remain unmeasured. Matchup-specific strengths can differ from the ranking. Model measurements "
        "retain their evaluation dates; Elo and its interval can change on refit without replaying old games.",
    ),
    (
        "Fairness",
        "Engines must never show a bot the other player's hand or either library, beyond what the rules let "
        "it know. The host checks what it can see in every decision before forwarding it, and publishes the "
        "verdict with the run; it cannot see hidden state. What the protocol does not close (spec 13): "
        "timing, since a bot can measure how long its opponent takes; adapter faithfulness, since a leak "
        "through an engine's text or extensions goes unnoticed until an audit; rules errors in an engine; "
        "trust in the operator, who holds the run secret during the run; and self-reported runs, whose bots "
        "ran without a verified sandbox.",
    ),
    (
        "What counts",
        "Wins, losses, and draws count. A bot that times out, crashes, or answers with an illegal choice "
        "forfeits that game, and a forfeit counts as a loss, so a bot cannot escape a lost game by crashing. "
        "Elo, ranks, intervals and the rated score count every forfeit as a loss. Forfeits are also shown apart "
        "from finished-game results: each bot's record over finished games and each matchup's score over "
        "finished games sit next to the rated numbers, with the denominators and the forfeit counts. Games the "
        "engine halts or stops at its step limit are recorded and left out.",
    ),
    (
        "Ratings",
        "Ratings come from a Bradley-Terry fit over complete seat-swapped pairs. A draw counts as half a "
        "win, and every matchup with a complete pair gets one extra virtual draw so a perfect record still has a "
        "finite rating. "
        "The random bot anchors the scale at 1000 Elo. The fit leaves out a pair if either game is unrated.",
    ),
    (
        "95% intervals",
        "The bootstrap refits the ratings on repeated samples of the results. Pair-resampled intervals draw "
        "whole pairs within each matchup, keeping the two games together. They describe results on the decks "
        "played. Deck-resampled intervals draw whole decks from the pool, using the same draw across matchups "
        "to show how sensitive the ratings are to the mix of decks. Individual deck tables always resample pairs.",
    ),
    (
        "Bots that won or lost every game",
        "A bot that won (or lost) every rated game has no finite best-fit rating. The virtual draw keeps it "
        "finite, so the site shows it as a bound, at least or at most, and that bound grows with the number of games "
        "played.",
    ),
    (
        "By deck",
        "Each deck's table is the same fit run on that deck's games alone, still anchored on the random bot.",
    ),
    (
        "Hero score",
        "A bot's Hero score is its Elo above the random bot. When the home page's table names one "
        "benchmark, the current rated board, the score and its interval are that benchmark's alone, and "
        "every other benchmark is on its own page with its own scale. A table over several benchmarks "
        "averages the score over the benchmarks a bot entered and combines the per-benchmark errors as if "
        "independent, so its interval is approximate. The Hero score is not a head-to-head result.",
    ),
)

# The bootstrap unit in the published fit. Per-deck tables always resample pairs.
_INTERVAL_KINDS = {
    "pair": (
        "pair-resampled",
        "Lines show 95% pair-resampled intervals. The bootstrap draws whole pairs within each matchup, "
        "pooling this board's decks, so the intervals describe only these decks.",
    ),
    "deck": (
        "deck-resampled",
        "Lines show 95% deck-resampled intervals. The bootstrap draws whole decks across matchups to show "
        "how much the ratings depend on the deck mix.",
    ),
}

_FORFEIT_NOTE = (
    "Elo counts each forfeit as a loss, so a bot cannot escape a lost game by crashing."
)
_GRID_SPLIT_NOTE = (
    " The smaller figure is the share over finished games. The table below each affected grid shows both records, "
    "their denominators and each side's forfeits. Rated shares use complete seat-swapped pairs."
)

_TAB_SCRIPT = """<script>
document.querySelectorAll("[data-tabs]").forEach(function (root) {
  var tabs = root.querySelectorAll('[role="tab"]');
  var panels = root.querySelectorAll('[role="tabpanel"]');
  root.querySelector('[role="tablist"]').hidden = false;
  function show(index) {
    tabs.forEach(function (tab, i) { tab.setAttribute("aria-selected", String(i === index)); });
    panels.forEach(function (panel, i) { panel.hidden = i !== index; });
  }
  tabs.forEach(function (tab, i) { tab.addEventListener("click", function () { show(i); }); });
  show(0);
});
</script>"""

_STYLE = """:root {
  --bg: #ffffff;
  --surface: #f6f7f9;
  --text: #1d2026;
  --muted: #5d6470;
  --border: #d9dde3;
  --accent: #2a78d6;
  --accent-soft: #e3eefb;
  --warn: #eb6834;
  --good: #1f8a4c;
  /* text in the accent and good hues, nudged toward the text color for contrast */
  --accent-ink: color-mix(in srgb, var(--accent) 80%, var(--text));
  --good-ink: color-mix(in srgb, var(--good) 80%, var(--text));
  color-scheme: light;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #111418;
    --surface: #1a1e24;
    --text: #e7eaee;
    --muted: #9aa3ad;
    --border: #2c323a;
    --accent: #5b9df0;
    --accent-soft: #1d2a3b;
    --warn: #f08a5d;
    --good: #4cc27f;
    color-scheme: dark;
  }
}
:root[data-theme="dark"] {
  --bg: #111418;
  --surface: #1a1e24;
  --text: #e7eaee;
  --muted: #9aa3ad;
  --border: #2c323a;
  --accent: #5b9df0;
  --accent-soft: #1d2a3b;
  --warn: #f08a5d;
  --good: #4cc27f;
  color-scheme: dark;
}
*, *::before, *::after { box-sizing: border-box; }
[hidden] { display: none !important; }
html { -webkit-text-size-adjust: 100%; text-size-adjust: 100%; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--text);
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  font-size: 16px;
  line-height: 1.55;
  /* a long unbroken title, label, or version breaks instead of widening the page (tables opt out below) */
  overflow-wrap: anywhere;
}
a { color: var(--accent-ink); text-underline-offset: 0.2em; }
a:hover { color: var(--accent); }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
h1, h2, h3 { margin: 0; font-weight: 600; line-height: 1.25; text-wrap: balance; }
h1 { font-size: clamp(26px, 3vw + 16px, 34px); letter-spacing: -0.015em; }
h2 { font-size: 21px; letter-spacing: -0.01em; }
h3 { font-size: 16px; }
p { margin: 0; }
code, pre { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace; font-size: 0.875em; }
code { padding: 0.1em 0.35em; border-radius: 4px; background: var(--surface); }
pre { margin: 0; padding: 10px 12px; border: 1px solid var(--border); border-radius: 8px; background: var(--bg); white-space: pre-wrap; }
pre code { padding: 0; background: none; font-size: inherit; }
.sr-only, .tabs:not([hidden]) ~ .panel .panel-title {
  position: absolute; width: 1px; height: 1px; margin: -1px; padding: 0;
  overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0;
}
.wrap { max-width: 960px; margin: 0 auto; padding-left: 16px; padding-right: 16px; }
.site-header { border-bottom: 1px solid var(--border); }
.site-header .wrap { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 6px 24px; padding-top: 16px; padding-bottom: 16px; }
.brand a { margin-right: 10px; color: var(--text); font-size: 20px; font-weight: 700; letter-spacing: -0.02em; text-decoration: none; }
.brand span { display: inline-block; color: var(--muted); font-size: 14px; }
.site-header ul { display: flex; flex-wrap: wrap; gap: 4px 20px; margin: 0; padding: 0; list-style: none; }
.site-header nav a { color: var(--muted); font-size: 15px; text-decoration: none; }
.site-header nav a:hover, .site-header nav a[aria-current="page"] { color: var(--text); }
main { padding-top: 40px; padding-bottom: 64px; }
.site-footer { border-top: 1px solid var(--border); color: var(--muted); font-size: 14px; }
.site-footer .wrap { padding-top: 20px; padding-bottom: 40px; }
.site-footer p + p { margin-top: 4px; }
.site-footer a { color: inherit; }
.site-footer a:hover { color: var(--text); }
.lead { max-width: 46rem; margin-top: 10px; color: var(--muted); font-size: 17px; }
.lead + .meta { margin-top: 8px; }
.meta, .note, .muted { color: var(--muted); }
.meta, .note { font-size: 14px; }
.empty { padding: 16px 0; color: var(--muted); }
.chip {
  display: inline-block; padding: 0 8px; border-radius: 999px;
  background: var(--accent-soft); color: var(--accent-ink);
  font-size: 12.5px; font-weight: 500; line-height: 20px; font-variant-numeric: tabular-nums;
  white-space: nowrap; vertical-align: 1px;
}
.chip.quiet { background: none; box-shadow: inset 0 0 0 1px var(--border); color: var(--muted); }
.chips .chip { max-width: 100%; white-space: normal; }
ol.hero { margin: 24px 0 0; padding: 0; list-style: none; border-top: 1px solid var(--border); }
ol.hero > li {
  display: grid; grid-template-columns: minmax(0, 1fr) auto; grid-template-areas: "who value" "bar bar" "chips chips";
  align-items: center; gap: 4px 16px; padding: 10px 0; border-bottom: 1px solid var(--border);
}
/* the axis row stays in view while the list scrolls under it */
ol.hero > li.axis { position: sticky; top: 0; z-index: 1; padding: 8px 0 4px; background: var(--bg); }
.axis .ticks { grid-area: bar; }
.axis-title { grid-area: who; color: var(--muted); font-size: 12.5px; font-weight: 500; }
.who { grid-area: who; min-width: 0; }
.name, .label { font-weight: 600; }
.by { display: block; color: var(--muted); font-size: 13px; font-weight: 400; }
.value { grid-area: value; font-size: 17px; font-weight: 600; font-variant-numeric: tabular-nums; text-align: right; white-space: nowrap; }
.reference .value { color: var(--muted); }
.chips { grid-area: chips; display: flex; flex-wrap: wrap; gap: 4px; }
ol.hero .chips .chip { background: none; box-shadow: inset 0 0 0 1px var(--border); color: var(--muted); font-size: 12px; line-height: 18px; }
.intro { margin-bottom: 32px; }
#hero .note, .tiles + .note { margin-top: 12px; }
svg { display: block; overflow: visible; }
svg.bar { grid-area: bar; width: 100%; height: 24px; }
svg.ci { width: 100%; min-width: 96px; height: 16px; }
svg.ticks { width: 100%; height: 16px; font-size: 11.5px; font-variant-numeric: tabular-nums; }
svg.ticks text { fill: var(--muted); }
.gridline { stroke: var(--border); stroke-width: 1; opacity: 0.7; }
.zero { stroke: var(--muted); stroke-dasharray: 3 3; }
.whisker { stroke: var(--text); stroke-width: 1.5; }
/* a bound's open-ended arrow: the tone's color in a table, the whisker's in the Hero chart */
svg.bar .arrow { color: var(--text); }
.track { stroke: var(--border); }
.chart { margin: 1.5rem 0; }
.chart img { display: block; max-width: 100%; height: auto; }
.up { color: var(--accent); }
.down { color: var(--warn); }
.flat { color: var(--muted); }
@media (min-width: 720px) {
  ol.hero > li { grid-template-columns: 12rem minmax(0, 1fr) 4.5rem; grid-template-areas: "who bar value" "who chips chips"; gap: 2px 16px; }
  ol.hero > li.axis { grid-template-areas: "who bar value"; }
}
.cta { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 14px 24px; margin-top: 40px; padding: 20px 24px; border-radius: 12px; background: var(--surface); }
.cta h2 { font-size: 18px; }
.cta p { margin-top: 4px; color: var(--muted); }
.button { display: inline-block; padding: 8px 16px; border: 1px solid var(--border); border-radius: 8px; background: var(--bg); color: var(--text); font-weight: 500; text-decoration: none; white-space: nowrap; }
.button:hover { border-color: var(--accent); color: var(--accent-ink); }
#benchmarks { margin-top: 56px; }
#benchmarks h3.group { margin-top: 28px; color: var(--muted); font-size: 13px; font-weight: 600; letter-spacing: 0.04em; text-transform: uppercase; }
#benchmarks h3.group + .cards { margin-top: 10px; }
.cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 260px), 1fr)); gap: 12px; margin-top: 16px; }
.card { position: relative; padding: 16px 18px; border: 1px solid var(--border); border-radius: 12px; }
.card.linked:hover { border-color: var(--accent); }
.card.proposed { border-style: dashed; }
.card h3 a { color: var(--text); text-decoration: none; }
.card h3 a::after { content: ""; position: absolute; inset: 0; border-radius: 12px; }
.card h3 a:focus-visible { outline: none; }
.card h3 a:focus-visible::after { outline: 2px solid var(--accent); outline-offset: 2px; }
.card p { margin-top: 6px; font-size: 15px; }
/* a live board's full description is on its page; the card keeps the first lines */
.card.linked .summary { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 4; line-clamp: 4; overflow: hidden; color: var(--muted); }
.leaders-mini { margin: 10px 0 0; padding: 0; list-style: none; counter-reset: leader; font-size: 14px; }
.leaders-mini li { display: flex; gap: 8px; align-items: baseline; padding: 3px 0; border-top: 1px solid var(--border); counter-increment: leader; }
.leaders-mini li::before { content: counter(leader); width: 1em; color: var(--muted); font-variant-numeric: tabular-nums; }
.leaders-mini .label { flex: 1; min-width: 0; }
.leaders-mini .num { font-weight: 600; font-variant-numeric: tabular-nums; }
.card .meta, .card .status { font-size: 14px; }
.status { color: var(--muted); }
.status.live { color: var(--text); }
.status.live::before { content: ""; display: inline-block; width: 8px; height: 8px; margin-right: 8px; border-radius: 50%; background: var(--good); vertical-align: 1px; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 150px), 1fr)); gap: 12px; margin: 24px 0 0; }
.tile { padding: 12px 16px; border: 1px solid var(--border); border-radius: 12px; }
.tile dt { color: var(--muted); font-size: 13px; }
.tile dd { margin: 0; }
.tile-value { margin-top: 2px; font-size: 24px; font-weight: 600; line-height: 1.2; font-variant-numeric: tabular-nums; }
.tile-value a { color: var(--text); text-decoration-thickness: 1px; }
.tile-value a:hover { color: var(--accent-ink); }
.tile-sub { color: var(--muted); font-size: 13px; font-variant-numeric: tabular-nums; }
.about { margin-top: 56px; }
.about > h2 { margin-bottom: 4px; }
.run { margin-top: 24px; padding: 14px 18px; border-radius: 12px; background: var(--surface); }
.files { display: flex; flex-wrap: wrap; gap: 4px 20px; margin: 6px 0 0; padding: 0; list-style: none; font-size: 14px; }
.validated { color: var(--good-ink); font-weight: 600; }
.fairness { margin-top: 16px; padding: 14px 18px; border: 1px solid var(--border); border-radius: 12px; background: var(--surface); }
.legacy { margin-top: 16px; padding: 14px 18px; border: 1px dashed var(--border); border-radius: 12px; color: var(--muted); }
.newer-runs { margin-top: 16px; }
.attribution-section { margin-top: 56px; }
table.attribution { width: auto; }
table.attribution caption { padding-bottom: 8px; color: var(--muted); font-size: 14px; text-align: left; }
table.attribution tbody tr { border-bottom: 1px solid var(--border); }
.leaderboards { margin-top: 40px; }
.tabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 20px; }
.tabs button { padding: 6px 12px; border: 0; border-radius: 8px; background: none; color: var(--muted); font: inherit; font-size: 14px; font-weight: 500; cursor: pointer; }
.tabs button:hover { color: var(--text); }
.tabs button[aria-selected="true"] { background: var(--accent-soft); color: var(--accent-ink); }
.tabs[hidden] ~ .panel + .panel { margin-top: 48px; }
.panel-title { margin-bottom: 8px; }
.panel .note { margin-bottom: 12px; }
.panel h3 { margin-bottom: 8px; }
.panel .empty { padding: 0; }
.panel section + section { margin-top: 32px; }
/* tables keep whole words (their usual min-content widths) and scroll inside the wrapper instead;
   position: relative makes the wrapper the containing block of absolutely positioned text inside it
   (the grid's screen-reader corner label), so its overflow clips that text as well */
.table-wrap { position: relative; overflow-x: auto; overflow-wrap: normal; }
table { width: 100%; border-collapse: collapse; font-size: 15px; }
th, td { padding: 10px 12px; text-align: left; vertical-align: middle; }
thead th { padding-top: 6px; padding-bottom: 6px; border-bottom: 1px solid var(--border); color: var(--muted); font-size: 13px; font-weight: 500; white-space: nowrap; }
table.leaders tbody tr { border-bottom: 1px solid var(--border); }
.num { font-variant-numeric: tabular-nums; text-align: right; white-space: nowrap; }
.rank { color: var(--muted); }
.elo { font-weight: 600; }
.elo .record { display: table; margin: 2px 0 0 auto; font-size: 11.5px; line-height: 18px; }
.ci-cell { width: 34%; }
thead th.ci-cell svg.ticks { margin-top: 2px; }
table.leaders .by .ident { display: inline-block; max-width: 15rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; vertical-align: bottom; }
.ci-text { color: var(--muted); font-size: 13px; }
.sub { color: var(--muted); font-size: 11.5px; font-weight: 400; }
thead th .sub { display: block; line-height: 1.2; }
table.grid td .fin { display: block; color: var(--muted); font-size: 11.5px; line-height: 1.2; }
.matchups { margin-top: 56px; }
.matchups .note { margin: 4px 0 16px; }
table.grid { width: auto; border-collapse: separate; border-spacing: 3px; }
table.grid th { padding: 4px 8px; color: var(--muted); font-size: 13px; font-weight: 500; }
table.grid thead th { border: 0; text-align: center; vertical-align: bottom; white-space: normal; }
table.grid tbody th { color: var(--text); text-align: right; }
table.grid td { width: 4.5rem; padding: 10px 8px; border-radius: 6px; text-align: center; font-variant-numeric: tabular-nums; }
table.grid td.none { background: var(--surface); }
table.grid td.self { background: repeating-linear-gradient(135deg, var(--surface) 0 4px, transparent 4px 8px); }
table.grid thead th { min-width: 4.5rem; max-width: 7rem; }
table.grid.panel td { width: 6rem; }
table.grid td[title] { cursor: default; }
.legend { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; margin-bottom: 12px; color: var(--muted); font-size: 12.5px; }
.legend .ramp { width: 120px; height: 10px; border-radius: 3px;
  background: linear-gradient(90deg, color-mix(in srgb, var(--warn) 55%, transparent), transparent, color-mix(in srgb, var(--accent) 55%, transparent));
  box-shadow: inset 0 0 0 1px var(--border); }
.legend .key { width: 14px; height: 10px; margin-left: 12px; border-radius: 3px; background: var(--surface); box-shadow: inset 0 0 0 1px var(--border); }
@media (max-width: 599px) {
  th, td { padding: 8px 6px; }
  table.leaders .by .ident { max-width: 9rem; }
  /* the interval column is narrow on a phone: every other axis label */
  table.leaders svg.ticks text:nth-child(even) { display: none; }
  table { font-size: 14px; }
}
.details { display: grid; gap: 32px 40px; margin-top: 56px; }
/* the term column fits its terms up to 40% of the list; a longer term wraps (or breaks, as body lets it)
   instead of squeezing the values or widening the page */
.details dl { display: grid; grid-template-columns: fit-content(40%) minmax(0, 1fr); gap: 8px 20px; margin: 14px 0 0; font-size: 15px; }
.details dt { color: var(--muted); }
.details dd { margin: 0; }
.recheck { padding: 18px 20px; border: 1px solid var(--border); border-radius: 12px; background: var(--surface); }
.recheck p, .recheck pre { margin-top: 10px; }
.recheck code { background: var(--bg); }
.hash { word-break: break-all; }
@media (min-width: 760px) {
  .details { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); align-items: start; }
}
.jump ul { display: flex; flex-wrap: wrap; gap: 6px; margin: 20px 0 0; padding: 0; list-style: none; }
.jump a.chip { text-decoration: none; }
.jump a.chip:hover { color: var(--text); box-shadow: inset 0 0 0 1px var(--accent); }
.models { margin-top: 32px; }
.models section { scroll-margin-top: 16px; }
.models section + section { margin-top: 40px; }
.models h2 .ident { color: var(--muted); font-size: 15px; font-weight: 400; }
.models p { margin-top: 6px; }
.ratings { margin: 8px 0 0; padding-left: 1.4em; }
.ratings li + li { margin-top: 2px; }
.prose { max-width: 44rem; }
.prose h2 { margin-top: 32px; font-size: 19px; }
.prose p, .prose ol { margin-top: 10px; }
.prose ol { padding-left: 1.4em; }
.prose li + li { margin-top: 6px; }
"""


def format_elo(elo_milli: int) -> str:
    """Elo display from fixed-point milli-Elo: ``1_101_499`` gives ``"1101"``."""
    return f"{elo_milli / 1000:.0f}"


def format_margin(value: float) -> str:
    """Signed whole Elo: ``"+101"``, ``"0"`` when it rounds to zero, and negatives with U+2212 (not a hyphen)."""
    rounded = round(value)
    if rounded > 0:
        return f"+{rounded}"
    if rounded < 0:
        return f"{_MINUS}{-rounded}"
    return "0"


def format_share(score: float) -> str:
    """A share of the points as a whole percentage: ``0.6`` gives ``"60%"``."""
    return f"{score * 100:.0f}%"


def render_home(view: Mapping[str, Any]) -> str:
    """``index.html``: the Hero chart, the call to action, and the benchmark cards."""
    site = view["site"]
    live = [card for card in view["benchmarks"] if card["href"] is not None]
    waiting = [card for card in view["benchmarks"] if card["href"] is None]
    groups = [
        ("Live boards", [_benchmark_card(card) for card in live]),
        ("Awaiting a published run", [_benchmark_card(card) for card in waiting]),
        ("Proposed", [_proposed_card(card) for card in view["proposed"]]),
    ]
    listing = []
    for heading, cards in groups:
        if cards:
            listing += [f'<h3 class="group">{heading}</h3>', '<div class="cards">', *cards, "</div>"]
    if not listing:
        listing = ['<p class="empty">No benchmarks yet.</p>']
    main = [
        '<div class="intro">',
        f"<h1>{_e(site['title'])}: a cross-engine Magic: The Gathering bot benchmark</h1>",
        f'<p class="lead">{_INTRO}</p>',
        "</div>",
        _hero(view["hero"]),
        '<section class="cta">',
        "<div>",
        "<h2>Put your model on the benchmark</h2>",
        "<p>Speak the Spellbench protocol, send us your bot, get rated.</p>",
        "</div>",
        f'<a class="button" href="join.html">How to join {_ARROW}</a>',
        "</section>",
        '<section id="benchmarks">',
        "<h2>Benchmarks</h2>",
        *listing,
        "</section>",
    ]
    if view.get("tracks"):
        main += ['<section id="tracks">', "<h2>Tracks</h2>"]
        main += [f'<figure class="chart"><img src="{_e(track["chart"])}" alt="{_e(track["title"])}: Elo above random '
                 f'with 95% intervals from the contributing boards"></figure>' for track in view["tracks"]]
        main.append("</section>")
    return _page(
        site,
        title=f"{site['title']}{_SEP}{site['tagline']}",
        description=(
            f"{site['title']}, a {site['tagline']}: Elo above the random bot, "
            "re-derived from committed match ledgers."
        ),
        main="\n".join(main),
        path="",
    )


def render_benchmark(view: Mapping[str, Any]) -> str:
    """``b/<id>/index.html``: one benchmark's board run, its leaderboards, and its matchups.

    Raises KeyError for a view without every protocol key, and ValueError
    for one whose legacy flag, protocol and fairness disagree.
    """
    view = _protocol_gate(view)
    site, engine = view["site"], view["engine"]
    decks = _deck_count(len(view["decks"]))
    if len(view["decks"]) > 1:
        decks += _SEP + ("every deck pairing" if view.get("deck_pairing") == "all_pairs" else "same deck in both seats")
    meta = _SEP.join(
        [
            f"engine {_e(engine['name'])} {_e(engine['version'])}",
            decks,
            _protocol_label(view["protocol"]),
        ]
    )
    main = [
        f"<h1>{_e(view['title'])}</h1>",
        f'<p class="lead">{_e(view["summary"])}</p>',
        f'<p class="meta">{meta}</p>',
        _tiles(view),
        _pairing_note(view, "../../"),
        *([f'<figure class="chart"><img src="{_e(view["chart"])}" '
           f'alt="Elo with 95% {_interval_label(view)} intervals for every rated bot">'
           "</figure>"] if view.get("chart") else []),
        _leaderboards(view),
        _grid(view["grid"], _panel_opponents(view)),
        *([_deck_grid(view["deck_grid"])] if view.get("deck_grid") else []),
        '<section class="about">',
        "<h2>About this run</h2>",
        _run_box(view["run"]),
        _fairness_block(view),
    ]
    if view.get("evaluation"):
        evaluation = view["evaluation"]
        opponents = ", ".join(_e(name) for name in evaluation["opponents"])
        sources = ", ".join(_e(name) for name in evaluation["sources"])
        main.append('<aside class="fairness reference-panel"><span class="chip">reference panel</span>'
                    f'<p>Local opponents: {opponents}. Evaluation runs: {sources}.</p>'
                    f'<p>{_e(evaluation["caveat"])}</p>'
                    + _export_blocks_line(evaluation)
                    + (f'<p>Pending, no panel results yet: {", ".join(_e(name) for name in evaluation["pending"])}.</p>'
                       if evaluation.get("pending") else "") + '</aside>')
    if view["newer_runs"]:
        main.append(_newer_runs_note(view["newer_runs"]))
    if view.get("withheld_runs"):
        listed = ", ".join(_e(run["name"]) + " (withheld)" for run in view["withheld_runs"])
        main.append(f'<p class="note withheld-runs">Withheld runs: {listed}. Their secrets were lost; '
                    'no games can be verified.</p>')
    if view["attribution"]:
        main.append(_attribution(view["attribution"], view["overall"]))
    main += ["</section>", _details(view)]
    return _page(
        site,
        title=f"{view['title']}{_SEP}{site['title']}",
        description=view["summary"],
        main="\n".join(main),
        path=f"b/{view['id']}/",
        depth=2,
        script=True,
    )


def render_play(view: Mapping[str, Any]) -> str:
    """The player download and first game, separate from the rated leaderboard."""
    from . import play

    return _page(
        view["site"], title="Play against Basilisk | Spellbench",
        description="Play Pauper against Basilisk 1–4 in Manabrew. Download the Windows player, choose a starter "
                    "deck and practice with hints or export an Eval game with suggestions off.",
        main=play.body(view["site"]["repo_url"]), path="play/", depth=1, current="Play", extra_style=play.STYLE,
    )


def render_join(view: Mapping[str, Any]) -> str:
    """``join.html``: private practice, optional posting and advance registration for rated play."""
    site = view["site"]
    repo = site["repo_url"]
    spec = _link(repo + "/blob/main/spec/SPELLBENCH_PROTOCOL_V2.md", "protocol spec")
    readme = _link(repo + "#write-a-bot", '"Write a bot" section')
    minimal = _link(repo + "/blob/main/examples/minimal_bot.py", "examples/minimal_bot.py")
    guide = _link(repo + "/blob/main/docs/practice.md", "practice guide")
    official = _link(repo + "/issues/new?template=official-entry.yml", "Request an official run")
    if PRACTICE_SERVER and PRACTICE_UNTIL:
        practice = _link(PRACTICE_SERVER + "/", "Choose your games") + " and download the Python client"
        posts = _link(PRACTICE_SERVER + "/community", "Community")
    else:
        practice, posts = "Practice is temporarily unavailable", "Community"
    main = [
        '<div class="prose">',
        "<h1>Try your bot on Spellbench</h1>",
        "<p>Start with two private games of Burn against the heuristic bot, one in each seat. "
        "Your model stays on your machine. Play anytime without contacting a maintainer.</p>",
        f'<p><span id="practice-link">{practice}</span>. Read the {guide} for setup and limits.</p>',
        "<pre><code>python practice_client.py -- python my_bot.py</code></pre>",
        "<h2>Share a practice result</h2>",
        "<p>After play, the client saves a private receipt. To post, use the file path it prints "
        "in place of <code>FILE</code> and confirm the preview.</p>",
        "<pre><code>python practice_client.py post FILE</code></pre>",
        f'<p><span id="community-link">{posts}</span> shows the complete session. Authors choose what to share. '
        "Practice games never affect Elo.</p>",
        "<h2>Compete for an official rating</h2>",
        f"<p>{official} before play. A maintainer will review your entry, check its connection and "
        "agree on a schedule with you. Every committed attempt becomes public, including forfeits "
        "and interrupted attempts. Only qualifying rated games count toward Elo.</p>",
        "<h2>Write your first bot</h2>",
        f"<p>{_JOIN_INTRO}</p>",
        "<ol>",
        f"<li>Read the {spec}.</li>",
        f"<li>Start from the README's {readme}.</li>",
        f"<li>The smallest bot is about 15 lines: {minimal}.</li>",
        "<li>Play your bot against the builtin bots with <code>spellbench run</code>.</li>",
        "</ol>",
        "</div>",
    ]
    if PRACTICE_SERVER and PRACTICE_UNTIL:
        main.append(f"""<noscript>Use the practice address only before {_e(PRACTICE_UNTIL)}.</noscript>
<script data-until="{_e(PRACTICE_UNTIL)}">
if (!(Date.now() < Date.parse(document.currentScript.dataset.until))) {{
  document.getElementById("practice-link").textContent = "Practice is temporarily unavailable";
  document.getElementById("community-link").textContent = "Community";
}}
</script>""")
    return _page(
        site,
        title=f"Join{_SEP}{site['title']}",
        description="Practice privately, share a complete session or request an official rated run.",
        main="\n".join(main),
        path="join.html",
        current="Join",
    )


def render_method(view: Mapping[str, Any]) -> str:
    """``method.html``: how ratings work, in plain language."""
    site = view["site"]
    clone = _link(site["repo_url"], "Clone the repository")
    sections = [f"<section>\n<h2>{heading}</h2>\n<p>{text}</p>\n</section>" for heading, text in _METHOD_SECTIONS]
    sections.append(
        "<section>\n<h2>Check it yourself</h2>\n"
        f"<p>Every number on this site is re-derived from a committed match ledger. {clone} and run "
        "<code>uv run spellbench validate benchmarks/&lt;id&gt;/runs/&lt;name&gt;</code>: it checks every file's "
        "hash and recomputes every rating from the ledger.</p>\n</section>"
    )
    main = ['<div class="prose">', "<h1>How ratings work</h1>", *sections, "</div>"]
    return _page(
        site,
        title=f"How ratings work{_SEP}{site['title']}",
        description="How Spellbench rates bots: seat-swapped pairs, an anchored Bradley-Terry fit, and ledgers anyone can re-check.",
        main="\n".join(main),
        path="method.html",
        current="Method",
    )


def render_models(view: Mapping[str, Any]) -> str:
    """``models.html``: one section per bot, linked from every bot name on the site."""
    site = view["site"]
    sections = [_model_section(model) for model in view["models"]]
    if not sections:
        sections = ['<p class="empty">No bots yet.</p>']
    jump = "".join(
        f'<li><a class="chip quiet" href="#model-{_e(model["name"])}">{_e(model["label"])}</a></li>'
        for model in view["models"]
    )
    main = [
        "<h1>Models</h1>",
        f'<p class="lead">{_MODELS_SUBTITLE}</p>',
        f'<nav class="jump" aria-label="Models on this page"><ul>{jump}</ul></nav>' if jump else "",
        '<div class="models">',
        *sections,
        "</div>",
    ]
    return _page(
        site,
        title=f"Models{_SEP}{site['title']}",
        description="The bots on the Spellbench benchmarks: what each one is, and its rating on each benchmark it entered.",
        main="\n".join(main),
        path="models.html",
        current="Models",
    )


# ---------------- models page ----------------


def _model_section(model: Mapping[str, Any]) -> str:
    """One bot: its display text, a facts line, and its rating on each benchmark it entered."""
    heading = _e(model["label"])
    if model["name"] != model["label"]:
        heading += f' <span class="ident">({_e(model["name"])})</span>'
    facts = [_e(model["kind"])]
    if model["engine"]:
        facts.append(f"engine {_e(model['engine'])}")
    facts.extend(_e(tag) for tag in model["tags"])
    multiple = len({row.get("bot_id") for row in model["benchmarks"]}) > 1
    if multiple:
        facts.append(f"profile from {_e(model['benchmarks'][0]['id'])}")
    else:
        facts.append(f"version {_e(model['version'])}")
    lines = [
        f'<section id="model-{_e(model["name"])}">',
        f"<h2>{heading}</h2>",
        f'<p class="by">{_e(model["author"])}</p>',
    ]
    if model["description"]:
        lines.append(f"<p>{_e(model['description'])}</p>")
    lines.append(f'<p class="meta">{_SEP.join(facts)}</p>')
    if model["url"] is not None:
        lines.append(f"<p>{_link(model['url'], model['url'])}</p>")
    if model["benchmarks"]:
        lines.append('<ul class="ratings">')
        lines.extend(_model_rating(row, identify=multiple) for row in model["benchmarks"])
        lines.append("</ul>")
    else:
        lines.append('<p class="empty">No rated benchmark yet.</p>')
    lines.append("</section>")
    return "\n".join(lines)


def _model_rating(row: Mapping[str, Any], *, identify: bool = False) -> str:
    """One benchmark line of a models section: the bot's rating there, linked to the benchmark's page.

    The margin and interval use the benchmark pages' conventions: a bound's
    sign before the number (no interval), and a zero-width interval that is
    not a bound reads "interval not estimable". A rating from a protocol v1
    run says so after the benchmark's name, as its Hero chip does (Decision 1).
    """
    link = f'<a href="{_e(row["href"])}">{_e(row["id"])}</a>'
    if _legacy(row):
        link += f" {_LEGACY_LABEL}"
    if row.get("reference_panel"):
        link += ' <span class="chip quiet">reference panel</span>'
    if identify:
        link += (f' <span class="ident" title="Bot ID {_e(row["bot_id"])}">'
                 f'version {_e(row["version"])} ({_e(row["bot_id"][:12])})</span>')
    if row["reference"]:
        return f"<li>{link}: reference</li>"
    if row["margin"] is None:
        return f'<li>{link}: <span class="muted">unrated</span></li>'
    rating = _bounded(format_margin(row["margin"]), row["bound"])
    if row["bound"] is not None:
        return f"<li>{link}: {rating}</li>"
    lower, upper = row["lower"], row["upper"]
    if lower is None or upper is None:
        detail = "no interval"
    elif lower == upper:
        detail = "interval not estimable"
    else:
        detail = f"95% {_interval_label(row)} interval {format_margin(lower)} to {format_margin(upper)}"
    return f"<li>{link}: {rating} ({detail})</li>"


# ---------------- page shell and small helpers ----------------


def _page(
    site: Mapping[str, Any],
    *,
    title: str,
    description: str,
    main: str,
    path: str,
    depth: int = 0,
    current: str | None = None,
    script: bool = False,
    extra_style: str = "",
) -> str:
    """A complete document: head with the inline style, header, ``main``, footer.

    ``path`` is the page's URL path under the site root, for its social card.
    ``depth`` counts the directories between the page and the site root; every
    cross-page link gets that many ``../``. ``current`` names the nav entry to
    mark as the current page, and ``script`` adds the tab script.
    """
    root = "../" * depth
    base = site["site_url"]
    nav = []
    for name, href in _NAV:
        mark = ' aria-current="page"' if name == current else ""
        nav.append(f'<li><a href="{root}{href}"{mark}>{name}</a></li>')
    repo = site["repo_url"]
    parts = [
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta name="color-scheme" content="light dark">',
        f'<meta name="description" content="{_e(description)}">',
        f"<title>{_e(title)}</title>",
        # The canonical URL is the only <link>: it loads nothing, and only a build-made https URL becomes one.
        *([f'<link rel="canonical" href="{_e(base + path)}">'] if base.startswith("https://") else []),
        *([f'<meta name="google-site-verification" content="{_e(verification)}">']
          if (verification := site.get("google_site_verification")) and path == "" else []),
        '<meta property="og:type" content="website">',
        f'<meta property="og:site_name" content="{_e(site["title"])}">',
        f'<meta property="og:title" content="{_e(title)}">',
        f'<meta property="og:description" content="{_e(description)}">',
        f'<meta property="og:url" content="{_e(base + path)}">',
        f'<meta property="og:image" content="{_e(base + SOCIAL_IMAGE_NAME)}">',
        '<meta property="og:image:width" content="1200">',
        '<meta property="og:image:height" content="630">',
        '<meta name="twitter:card" content="summary_large_image">',
        f"<style>\n{_STYLE}{extra_style}</style>",
        "</head>",
        "<body>",
        '<header class="site-header">',
        '<div class="wrap">',
        f'<p class="brand"><a href="{root}index.html">{_e(site["title"])}</a> <span>{_e(site["tagline"])}</span></p>',
        '<nav aria-label="Site">',
        f"<ul>{''.join(nav)}</ul>",
        "</nav>",
        "</div>",
        "</header>",
        '<main class="wrap">',
        main,
        "</main>",
        '<footer class="site-footer">',
        '<div class="wrap">',
        "<p>Every rating is re-derived from a committed match ledger with <code>spellbench validate</code>.</p>",
        f"<p>Source and ledgers: {_link(repo, repo.split('://', 1)[-1])}</p>",
        "</div>",
        "</footer>",
    ]
    if script:
        parts.append(_TAB_SCRIPT)
    parts += ["</body>", "</html>"]
    return "\n".join(parts) + "\n"


def _e(value: object) -> str:
    """Escape a data value for HTML text or a double-quoted attribute."""
    return html.escape(str(value), quote=True)


def _link(url: str | None, text: str) -> str:
    """``text`` linked to ``url`` when it is an http(s) URL; otherwise plain text."""
    if url is not None and url.startswith(("http://", "https://")):
        return f'<a href="{_e(url)}">{_e(text)}</a>'
    return _e(text)


def _model_link(root: str, name: str, label: str, description: str) -> str:
    """A bot's label linked to its models page section, with its description on hover."""
    hint = f' title="{_e(description)}"' if description else ""
    return f'<a href="{root}models.html#model-{_e(name)}"{hint}>{_e(label)}</a>'


def _legacy(item: Mapping[str, Any]) -> bool:
    """Whether a Hero chip or a Models rating row shows a protocol v1 run; KeyError without the flag."""
    return item["legacy"]


def _count(number: int, noun: str) -> str:
    """``"1 deck"``, ``"8 decks"``."""
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def _deck_count(count: int) -> str:
    """A single recorded label can stand for a fixed pairing of two different decks."""
    return "1 deck pairing" if count == 1 else _count(count, "deck")


def _note(text: str) -> str:
    return f'<p class="note">{text}</p>'


def _interval_label(view: Mapping[str, Any]) -> str:
    return _INTERVAL_KINDS[view.get("interval_kind", "pair")][0]


def _pairing_note(board: Mapping[str, Any] | None, root: str) -> str:
    """Put the two-game design next to the chart, including the actual sample for a single board."""
    if board is None:
        label = "Paired games"
        text = "Bots swap seats for the second game of each pair. Protocol v2 shuffles each game independently."
    else:
        count = board["complete_pairs"]
        label = f"{count:,} complete pair" + ("" if count == 1 else "s")
        if board["legacy"]:
            text = "Bots swapped seats for the second game. Both games in a pair shared one seed."
        elif board.get("starting_player") == "toss_winner_chooses":
            text = "Bots swap seats. The toss winner chooses who goes first. The two games use independent shuffles."
        else:
            text = "Bots swap seats so each goes first once per pair. The two games use independent shuffles."
    return _note(f'<strong><a href="{root}method.html">{label}</a></strong>{_SEP}{text}')


def _file_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _scale(values: Iterable[float]) -> tuple[float, float]:
    """A shared axis over ``values``: their range padded 8% on each side, never a zero span."""
    points = list(values)
    if not points:
        return -1.0, 1.0
    low, high = min(points), max(points)
    pad = (high - low) * 0.08 if high > low else 1.0
    return low - pad, high + pad


def _position(value: float, scale: tuple[float, float]) -> float:
    """Where ``value`` falls on ``scale``, in percent of the chart width, rounded to one decimal."""
    low, high = scale
    return round((value - low) / (high - low) * 100, 1)


def _ticks(scale: tuple[float, float], target: int = 6) -> list[float]:
    """Round values inside ``scale`` for axis labels and gridlines: about ``target`` steps of 1, 2, 2.5 or 5 times
    a power of ten, never below one Elo (2.5 only from 25 up, so every tick is a whole number)."""
    low, high = scale
    raw = max((high - low) / target, 1.0)
    magnitude = 10 ** math.floor(math.log10(raw))
    factors = (1, 2, 2.5, 5, 10) if magnitude >= 10 else (1, 2, 5, 10)
    step = next(factor * magnitude for factor in factors if factor * magnitude >= raw)
    first = math.ceil(low / step) * step
    count = int((high - first) // step) + 1
    return [first + index * step for index in range(max(count, 0))]


def _gridlines(ticks: Sequence[float], scale: tuple[float, float], height: int, skip: float | None = None) -> str:
    """Faint vertical lines at ``ticks`` across a chart ``height`` tall; the value ``skip`` has its own line."""
    lines = []
    for value in ticks:
        if skip is not None and value == skip:
            continue
        x = _position(value, scale)
        lines.append(f'<line class="gridline" x1="{x:.1f}%" y1="0" x2="{x:.1f}%" y2="{height}"/>')
    return "".join(lines)


def _axis_labels(ticks: Sequence[float], scale: tuple[float, float], text: Any) -> str:
    """An axis: a label at each tick, centered on it, formatted by ``text``; hidden from screen readers,
    since every mark states its own value."""
    labels = "".join(
        f'<text x="{_position(value, scale):.1f}%" y="12" text-anchor="middle">{text(value)}</text>' for value in ticks
    )
    return f'<svg class="ticks" width="100%" height="16" aria-hidden="true">{labels}</svg>'


def _bound_kind(bound: Any) -> str | None:
    """``"lower"`` or ``"upper"``; any other value is not a bound."""
    return bound if bound in _BOUND_SIGNS else None


def _bounded(text: str, bound: Any) -> str:
    """``text`` after its bound's sign (at least or at most) and a no-break space; unchanged when not a bound."""
    kind = _bound_kind(bound)
    return text if kind is None else f"{_BOUND_SIGNS[kind]}{_NBSP}{text}"


def _arrow(start: float, bound: str, y: int) -> str:
    """An open-ended arrow from ``start`` (percent of the width) to the chart's edge, at height ``y``.

    It points right for a lower bound and left for an upper bound. The head
    is a nested SVG placed at the edge, so it keeps its size at any width.
    """
    edge, head = (100.0, "M-7 -4.5L0 0L-7 4.5Z") if bound == "lower" else (0.0, "M7 -4.5L0 0L7 4.5Z")
    return (
        f'<g class="arrow"><line x1="{start:.1f}%" y1="{y}" x2="{edge:.1f}%" y2="{y}" '
        'stroke="currentColor" stroke-width="2"/>'
        f'<svg x="{edge:.1f}%" y="{y}" overflow="visible"><path d="{head}" fill="currentColor"/></svg></g>'
    )


# ---------------- home page ----------------


def _hero(hero: Mapping[str, Any]) -> str:
    """The Hero chart: one row per bot, bars on a scale shared by every row."""
    rows = hero["rows"]
    headline = hero.get("headline")
    subtitle = _HERO_SUBTITLE
    if headline is not None:
        board = _e(headline["title"])
        if headline["href"]:
            board = f'<a href="{_e(headline["href"])}">{board}</a>'
        subtitle = _HEADLINE_SUBTITLE.format(board=board)
        if rows:
            unit = "whole decks" if headline.get("interval_kind") == "deck" else "whole game pairs"
            subtitle += f" Whiskers show 95% intervals calculated by resampling {unit}."
    parts = [
        '<section id="hero">',
        "<h2>Elo above the random bot</h2>",
        f'<p class="lead">{subtitle}</p>',
    ]
    if rows:
        parts.append(_pairing_note(headline, ""))
        values = [0.0]
        for row in rows:
            values.append(row["score"])
            if _hero_bound(row) is None:  # a bound is drawn as an arrow, not across its interval
                values.extend(end for end in (row["lower"], row["upper"]) if end is not None)
        scale = _scale(values)
        ticks = _ticks(scale)
        parts.append('<ol class="hero">')
        parts.append(
            '<li class="axis" aria-hidden="true"><span class="axis-title">Elo above random</span>'
            f"{_axis_labels(ticks, scale, format_margin)}</li>"
        )
        parts.extend(_hero_row(row, scale, ticks) for row in rows)
        parts.append("</ol>")
        if headline is not None:
            note = _headline_note(headline)
        else:
            note = f"{_count(hero['benchmark_count'], 'benchmark')} in the chart."
        if hero["approximate"]:
            note += " Intervals that combine several benchmarks are approximate."
        if hero["benchmark_count"] > 1:
            note += (
                " Each benchmark has its own engine version, deck pairings and scale:"
                " a bot's margins on different benchmarks are not comparable with each other."
            )
            pairings = hero.get("deck_pairings", {})
            for kind, text in _PAIRING_NOTES.items():
                names = [bench_id for bench_id, pairing in pairings.items() if pairing == kind]
                if names:
                    note += f" {text}: {_e(', '.join(names))}."
        if any(_hero_bound(row) for row in rows):
            note += (
                f" A score marked {_BOUND_SIGNS['lower']} or {_BOUND_SIGNS['upper']} is only a bound: "
                "the bot won every game, or lost every game, "
                + ("on this board." if headline is not None else "in a benchmark it entered.")
            )
        parts.append(_note(note))
    elif headline is not None:
        if headline["href"] is None:
            empty = f"{_e(headline['id'])} has no rated run yet."
        else:  # a board run the Hero table leaves out: another anchor, or a leaderboard status other than ok
            empty = (f"The rated results of {_e(headline['id'])} cannot be charted here; they are on "
                     f'<a href="{_e(headline["href"])}">its page</a>.')
        parts.append(f'<p class="empty">{empty}</p>')
        parts.append(_note(_headline_note(headline)))
    else:
        parts.append('<p class="empty">No rated benchmark yet.</p>')
    parts.append("</section>")
    return "\n".join(parts)


def _headline_note(headline: Mapping[str, Any]) -> str:
    """The note under a table of one benchmark: which one, where the others are, and its pending bots."""
    note = (
        f"This table shows {_e(headline['id'])} only. Other benchmarks are listed below;"
        " each published one has its own page and its own scale."
    )
    if headline["pending"]:
        note += f" Pending on this board, no results yet: {_e(', '.join(headline['pending']))}."
    return note


def _hero_bound(row: Mapping[str, Any]) -> str | None:
    """A Hero row's bound, ``"lower"`` or ``"upper"``; never the reference row's."""
    return None if row["reference"] else _bound_kind(row["bound"])


def _versus_random(value: float, bound: str | None) -> str:
    """A margin in words: "101 Elo above random", "154 Elo below random", "level with random".

    A bound reads "at least" or "at most" of that distance: a lower bound on a
    margin below random caps how far below it is, so it reads "at most".
    """
    rounded = round(value)
    if rounded > 0:
        text, above = f"{rounded} Elo above random", True
    elif rounded < 0:
        text, above = f"{-rounded} Elo below random", False
    else:
        text, above = "level with random", True
    if bound is None:
        return text
    return ("at least " if (bound == "lower") == above else "at most ") + text


def _hero_row(row: Mapping[str, Any], scale: tuple[float, float], ticks: Sequence[float]) -> str:
    bound = _hero_bound(row)
    who = f'<span class="name">{_model_link("", row["name"], row["label"], row["description"])}</span>'
    if row["reference"]:
        who += ' <span class="chip quiet">reference</span>'
    if row["author"]:
        who += f'<span class="by">{_e(row["author"])}</span>'
    # a chip from a protocol v1 run says so (Decision 1, R3-20); the no-break space keeps the label whole
    chips = " ".join(
        f'<span class="chip">{_e(chip["benchmark_id"])} {_bounded(format_margin(chip["margin"]), chip["bound"])}'
        f'{" " + _LEGACY_LABEL if _legacy(chip) else ""}'
        f'{" (reference panel)" if chip.get("reference_panel") else ""}</span>'
        for chip in row["chips"]
    )
    kind = ' class="reference"' if row["reference"] else ""
    return "\n".join(
        [
            f'<li data-bot="{_e(row["name"])}"{kind}>',
            f'<div class="who">{who}</div>',
            _hero_bar(row, scale, ticks, bound),
            f'<span class="value">{_bounded(format_margin(row["score"]), bound)}</span>',
            f'<span class="chips">{chips}</span>',
            "</li>",
        ]
    )


def _hero_bar(row: Mapping[str, Any], scale: tuple[float, float], ticks: Sequence[float], bound: str | None) -> str:
    """A bar from 0 to the score over faint gridlines and a dashed zero line, with a whisker across the interval.

    A bound gets an open-ended arrow toward the side it is open on instead of
    the whisker; a zero-width interval gets no whisker. The label is also the
    bar's hover text.
    """
    zero = _position(0.0, scale)
    marks = [_gridlines(ticks, scale, 24, skip=0.0), f'<line class="zero" x1="{zero:.1f}%" y1="0" x2="{zero:.1f}%" y2="24"/>']
    if row["reference"]:
        marks.append(f'<circle class="flat" cx="{zero:.1f}%" cy="12" r="4" fill="currentColor"/>')
        label = "0, the reference"
    else:
        score, lower, upper = row["score"], row["lower"], row["upper"]
        end = _position(score, scale)
        tone = "up" if score >= 0 else "down"
        marks.append(
            f'<rect class="{tone}" x="{min(zero, end):.1f}%" y="6" width="{abs(end - zero):.1f}%" height="12" '
            'rx="2" fill="currentColor"/>'
        )
        label = _versus_random(score, bound)
        if bound is not None:
            marks.append(_arrow(end, bound, 12))
            record = _BOUND_RECORDS[bound]
            where = [chip["benchmark_id"] for chip in row["chips"] if chip["bound"] == bound]
            if where:
                record += " in " + ", ".join(where)
            label += f", {record}: the rating is limited by the prior"
        elif lower is None or upper is None:
            label += ", no interval"
        elif lower == upper:
            label += ", interval not estimable"
        else:
            low, high = _position(lower, scale), _position(upper, scale)
            marks.append(
                f'<g class="whisker"><line x1="{low:.1f}%" y1="12" x2="{high:.1f}%" y2="12"/>'
                f'<line x1="{low:.1f}%" y1="8" x2="{low:.1f}%" y2="16"/>'
                f'<line x1="{high:.1f}%" y1="8" x2="{high:.1f}%" y2="16"/></g>'
            )
            interval = "approximate 95% interval" if row["approximate"] else f"95% {_interval_label(row)} interval"
            label += f", {interval} {format_margin(lower)} to {format_margin(upper)}"
    return (
        f'<svg class="bar" width="100%" height="24" role="img" aria-label="{_e(label)}">'
        f'<title>{_e(row["label"])}: {_e(label)}</title>{"".join(marks)}</svg>'
    )


def _benchmark_card(card: Mapping[str, Any]) -> str:
    title = _e(card["title"])
    linked = card["href"] is not None
    heading = f'<a href="{_e(card["href"])}">{title}</a>' if linked else title
    decks = _deck_count(card["deck_count"]) if linked else _count(card["deck_count"], "deck")
    facts = [_e(card["engine_name"]), decks, _count(card["bot_count"], "bot")]
    if card["games"] is not None:
        facts.append(_count(card["games"], "game"))
    if card["run_name"] is not None:
        status = f'<p class="status live">Latest run {_e(card["run_name"])}</p>'
    else:
        status = '<p class="status">No published run yet</p>'
        if card.get("pool_href"):
            status += f'<p class="note"><a href="{_e(card["pool_href"])}" download>Download decklists (JSON)</a></p>'
    if card.get("other_runs"):
        listed = ", ".join(f"{_e(run['name'])} ({_e(run['status'])})" for run in card["other_runs"])
        status += f'<p class="note">Other runs: {listed}</p>'
    lines = [
        f'<article class="{"card linked" if linked else "card"}">',
        f"<h3>{heading}</h3>",
        f'<p class="summary">{_e(card["summary"])}</p>',
    ]
    if card.get("leaders"):
        lines.append('<ol class="leaders-mini" aria-label="Top rated">')
        lines.extend(
            f'<li><span class="label">{_e(leader["label"])}</span> '
            f'<span class="num">{_bounded(format_elo(leader["elo_milli"]), leader["bound"])}</span></li>'
            for leader in card["leaders"]
        )
        lines.append("</ol>")
    lines += [f'<p class="meta">{_SEP.join(facts)}</p>', status, "</article>"]
    return "\n".join(lines)


def _proposed_card(card: Mapping[str, Any]) -> str:
    return "\n".join(
        [
            '<article class="card proposed">',
            f"<h3>{_e(card['title'])}</h3>",
            f"<p>{_e(card['summary'])}</p>",
            f'<p class="status">Proposed{_SEP}needs {_e(card["needs"])}</p>',
            "</article>",
        ]
    )


# ---------------- benchmark page ----------------


def _tiles(view: Mapping[str, Any]) -> str:
    """The board at a glance: rated games, bots, matchups measured (with a complete pair), and the top-rated bot."""
    games = view["run"]["games"]
    cells = view["grid"]["cells"]
    played = sum(1 for i, line in enumerate(cells) for j, cell in enumerate(line) if j > i and cell is not None)
    possible = len(cells) * (len(cells) - 1) // 2
    tiles = [
        ("Rated games", f"{games['rated']:,}", f"of {games['total']:,} played"),
        ("Bots", str(len(view["overall"])), _deck_count(len(view["decks"]))),
        ("Matchups measured", str(played), f"of {possible} possible"),
    ]
    top = next((row for row in view["overall"] if not row["anchor"] and row["elo_milli"] is not None), None)
    if top is not None:
        link = _model_link("../../", top["name"], top["label"], top["description"])
        elo = _bounded(format_elo(top["elo_milli"]), _row_bound(top))
        tiles.append(("Top rated", link, f"{elo} Elo"))
    items = "".join(
        f'<div class="tile"><dt>{term}</dt><dd class="tile-value">{value}</dd><dd class="tile-sub">{sub}</dd></div>'
        for term, value, sub in tiles
    )
    return f'<dl class="tiles">{items}</dl>'


def _panel_opponents(view: Mapping[str, Any]) -> list[str] | None:
    """The reference panel's bots, in grid order, when every played matchup involves one of them; else None.

    Entrants on a reference-panel board play only the panel, so the grid's
    columns other than the panel's are empty but for the panel's own games,
    which the panel's columns already show from the other side.
    """
    evaluation = view.get("evaluation")
    if not evaluation:
        return None
    names = view["grid"]["names"]
    panel = set(evaluation["opponents"])
    if not panel or not panel <= set(names):
        return None
    for i, line in enumerate(view["grid"]["cells"]):
        for j, cell in enumerate(line):
            if cell is not None and names[i] not in panel and names[j] not in panel:
                return None
    return [name for name in names if name in panel]


def _run_box(run: Mapping[str, Any]) -> str:
    """The run's name and game counts, its files for download, and the validation mark.

    The run's ``status`` and ``rated`` flag are not shown: the page's run is
    the latest rated v2 run or the latest v1 run (Decision 3), so they would
    say nothing.
    """
    games = run["games"]
    rated = f"{games['rated']} rated"
    if games["forfeit"]:
        rated += f" ({_count(games['forfeit'], 'forfeit')})"
    counts = ", ".join([rated] + [f"{games[key]} {key}" for key in ("truncated", "halted") if games[key]])
    files = []
    sources: dict[str, list[str]] = {}
    for item in run["files"]:
        link = (f'<li><a href="{_e(item["href"])}" download>{_e(item["name"])}</a> '
                f'<span class="muted">{_file_size(item["bytes"])}</span></li>')
        if item["name"].startswith("sources/"):
            sources.setdefault(item["name"].split("/", 2)[1], []).append(link)
        else:
            files.append(link)
    for source, links in sources.items():
        files.append(f'<li><details><summary>Source run {_e(source)} ({len(links)} files)</summary>'
                     '<ul class="files">' + "\n".join(links) + '</ul></details></li>')
    return "\n".join(
        [
            '<div class="run">',
            f'<p><strong>Run {_e(run["name"])}</strong> <span class="muted">{_count(games["total"], "game")}: {counts}</span></p>',
            '<ul class="files">',
            *files,
            f'<li class="validated">validated {_CHECK}</li>',
            "</ul>",
            "</div>",
        ]
    )


def _protocol_gate(view: Mapping[str, Any]) -> Mapping[str, Any]:
    """``view``, once every protocol key of the benchmark page is checked.

    The site builder sets every key for a protocol v1 run too (protocol v1,
    no fairness box, setup rules or attribution, and a complete run without a
    commitment or secret). A view lacking any key raises KeyError naming them
    all, and one whose legacy flag, protocol name and fairness box disagree
    raises ValueError; so a half-built view fails instead of rendering a page
    that is part v1 and part v2.
    """
    run = view["run"]
    missing = [key for key in _V2_VIEW_KEYS if key not in view]
    missing += [f"run.{key}" for key in _V2_RUN_KEYS if key not in run]
    if missing:
        raise KeyError(f"benchmark view {view['id']!r} lacks protocol v2 keys: {', '.join(missing)}")
    legacy, name, fairness = view["legacy"], view["protocol"]["name"], view["fairness"]
    if not legacy == (name == _V1_PROTOCOL) == (fairness is None):
        raise ValueError(
            f"benchmark view {view['id']!r}: legacy {legacy!r}, protocol {name!r} and fairness "
            f"{'None' if fairness is None else 'set'} disagree: a {_V1_PROTOCOL} run is legacy with fairness None, "
            "any other run neither"
        )
    return view


def _protocol_label(protocol: Mapping[str, Any]) -> str:
    """The meta line's protocol ("protocol v2"): the version suffix of its name."""
    return f"protocol {_e(protocol['name'].rsplit('/', 1)[-1])}"


def _protocol_id(protocol: Mapping[str, Any]) -> str:
    """The Setup list's protocol, its name and minor version ("spellbench/v2.0"); a v1 run has no minor."""
    if protocol["minor"] is None:
        return _e(protocol["name"])
    return f"{_e(protocol['name'])}.{_e(protocol['minor'])}"


def _fairness_block(view: Mapping[str, Any]) -> str:
    """The run's fairness verdict under the run box; a legacy run gets a note instead (spec 13, R3-9).

    The label comes from the manifest (spec 16: "validator only" for every v2.0
    engine) and links to the fairness contract. A self-reported run's bots ran
    without a verified sandbox (spec 11.7), which the box says next to the label.
    """
    if view["legacy"]:
        return (
            '<p class="legacy">Protocol v1: this run predates the fairness contract, and the two games of '
            "each pair shared one seed. It stays on the board until the benchmark reruns on protocol v2.</p>"
        )
    fairness = view["fairness"]
    label = _link(
        view["site"]["repo_url"] + "/blob/main/spec/SPELLBENCH_PROTOCOL_V2.md#13-fairness-contract",
        fairness["label"],
    )
    if fairness["self_reported"]:
        label += ' <span class="chip quiet">self-reported</span>'
    text = (
        f"Fairness: {label}. The host checked every decision before a bot saw it "
        f"({fairness['decisions_checked']} decisions, verdict {_e(fairness['verdict'])}). "
        "It cannot see hidden state, so an engine adapter that leaked through its text or extensions "
        "would go unnoticed."
    )
    if fairness["self_reported"]:
        text += " Its bots ran without a verified sandbox (spec 11.7), so the run cannot claim isolation."
    return f'<section class="fairness">\n<p>{text}</p>\n</section>'


def _export_blocks_line(evaluation: Mapping[str, Any]) -> str:
    """Which blocks of a board with export blocks were played under which evaluation version; empty otherwise."""
    export = evaluation.get("export_blocks")
    if not export:
        return ""
    count = export["matchups"]
    blocks = f"{count} block" if count == 1 else f"{count} blocks"
    return (f'<p class="export-blocks">Evaluation versions by block: {_e(export["version"])} (extensions: '
            f'{", ".join(_e(name) for name in export["extensions"]) or "none"}) for the {_e(blocks)} of '
            f'{", ".join(_e(name) for name in export["bots"])}; {_e(str(evaluation.get("version")))} for every '
            "other block.</p>")


def _newer_runs_note(newer_runs: Sequence[Mapping[str, Any]]) -> str:
    """Runs published after the one the page shows, named with their status."""
    listed = ", ".join(f"{_e(run['name'])} ({_e(run['status'])})" for run in newer_runs)
    return f'<p class="note newer-runs">Newer runs not shown: {listed}</p>'


def _attribution(rows: Sequence[Mapping[str, Any]], overall: Sequence[Mapping[str, Any]]) -> str:
    """Halts and truncations attributed to the bot whose move preceded them, one row per bot.

    Each label links to the bot's models section like the leaderboard's, with
    the description of the overall row of the same name on hover (none when
    no overall row has that name).
    """
    descriptions = {row["name"]: row["description"] for row in overall}
    body = []
    for row in rows:
        link = _model_link("../../", row["name"], row["label"], descriptions.get(row["name"], ""))
        body.append(
            f'<tr data-bot="{_e(row["name"])}"><td><span class="label">{link}</span></td>'
            f'<td class="num">{row["games"]}</td><td class="num">{row["halts"]}</td>'
            f'<td class="num">{row["truncations"]}</td></tr>'
        )
    return "\n".join(
        [
            '<section class="attribution-section">',
            '<div class="table-wrap">',
            '<table class="attribution">',
            "<caption>Halts and truncations after each bot's move</caption>",
            '<thead><tr><th scope="col">Bot</th><th scope="col" class="num">Games</th>'
            '<th scope="col" class="num">Halts</th><th scope="col" class="num">Truncations</th></tr></thead>',
            "<tbody>",
            *body,
            "</tbody>",
            "</table>",
            "</div>",
            "</section>",
        ]
    )


def _leaderboards(view: Mapping[str, Any]) -> str:
    """The Overall, By deck, and By training style panels behind one tab bar.

    Style tables are overall rows filtered by tag, so they reuse the overall
    table's scale and each bot keeps its position across those tabs. Each deck
    table is its own fit and gets its own scale.
    """
    kind = view.get("interval_kind", "pair")
    interval_note = _INTERVAL_KINDS[kind][1]
    overall_scale = _elo_scale(view["overall"])
    overall = [
        '<section data-panel="overall">',
        '<h2 class="panel-title">Overall</h2>',
        _note(f"The random bot is the anchor, fixed at 1000. {interval_note}"),
        _note(_forfeit_note(view["overall"])),
        _leader_table(view["overall"], overall_scale, kind),
        "</section>",
    ]
    by_deck = ['<h2 class="panel-title">By deck</h2>']
    if view["deck_tables"]:
        pairs = _count(view["pairs_per_deck"], "seat-swapped pair")
        if view.get("deck_pairing") == "all_pairs":
            by_deck.append(_note("Each deck's mirror games, rated on their own and still anchored on the random bot. "
                                 "Off-mirror games are under Deck matchups."))
        else:
            by_deck.append(_note(f"Each deck is rated on its own games ({pairs} per matchup), still anchored on the random bot."))
        by_deck.append(_note("Each pair-resampled interval resamples that deck's pairs only."))
        deck_rows = [row for table in view["deck_tables"] if table["status"] == "ok" for row in table["rows"]]
        if _has_forfeits(deck_rows):
            by_deck.append(_note(_forfeit_note(deck_rows)))
        by_deck += [_deck_section(table) for table in view["deck_tables"]]
    elif view.get("deck_slices") is False:
        by_deck.append(_note("This board publishes no per-deck bot ratings: its matchups play too few pairs of one "
                             "deck pairing to rate a deck's games on their own. Scores by deck are under Deck "
                             "matchups."))
    else:
        by_deck.append(_note("This benchmark uses one deck pairing; see Overall."))
    by_style = ['<h2 class="panel-title">By training style</h2>']
    if view["style_tables"]:
        by_style.append(_note("The overall ratings and ranks, filtered by training-style tag."))
        by_style += [_style_section(table, overall_scale, kind) for table in view["style_tables"]]
    else:
        by_style.append(_note("No training-style tags yet."))
    panels = (("overall", "Overall", overall), ("deck", "By deck", by_deck), ("style", "By training style", by_style))
    parts = ['<div class="leaderboards" data-tabs>', '<div class="tabs" role="tablist" aria-label="Leaderboards" hidden>']
    for index, (key, name, _) in enumerate(panels):
        selected = "true" if index == 0 else "false"
        parts.append(
            f'<button type="button" role="tab" id="tab-{key}" aria-controls="panel-{key}" '
            f'aria-selected="{selected}">{name}</button>'
        )
    parts.append("</div>")
    for key, _, content in panels:
        parts.append(f'<div class="panel" role="tabpanel" id="panel-{key}" aria-labelledby="tab-{key}">')
        parts.extend(content)
        parts.append("</div>")
    parts.append("</div>")
    return "\n".join(parts)


def _deck_section(table: Mapping[str, Any]) -> str:
    if table["status"] == "ok":
        content = _leader_table(table["rows"], _elo_scale(table["rows"]))
    else:
        reason = _e(table["reason"] or table["status"])
        if table["fit_error"]:  # the fit's own words, on hover
            reason = f'<span title="{_e(table["fit_error"])}">{reason}</span>'
        content = f'<p class="empty">Not rated: {reason}</p>'
    label = _e(table["label"])
    return f'<section data-panel="deck" data-deck="{label}">\n<h3>{label}</h3>\n{content}\n</section>'


def _style_section(table: Mapping[str, Any], scale: tuple[float, float], kind: str = "pair") -> str:
    tag = _e(table["tag"])
    return f'<section data-panel="style" data-tag="{tag}">\n<h3>{tag}</h3>\n{_leader_table(table["rows"], scale, kind)}\n</section>'


def _elo_scale(rows: Sequence[Mapping[str, Any]]) -> tuple[float, float]:
    """The axis for a leaderboard's interval bars: every rated row's Elo and drawn interval ends."""
    values: list[float] = []
    for row in rows:
        if row["elo_milli"] is not None:
            values.append(row["elo_milli"] / 1000)
            if row["ci_elo_milli"] is not None and _row_bound(row) is None:  # a bound is drawn as an arrow
                values.extend(end / 1000 for end in row["ci_elo_milli"])
    return _scale(values)


def _row_bound(row: Mapping[str, Any]) -> str | None:
    """A leaderboard row's bound, ``"lower"`` or ``"upper"``; never the anchor's or an unrated row's."""
    if row["anchor"] or row["elo_milli"] is None:
        return None
    return _bound_kind(row["bound"])


def _has_forfeits(rows: Sequence[Mapping[str, Any]]) -> bool:
    """Whether a leaderboard shows its forfeit split: some row has a forfeit, lost or won, and its finished record."""
    return any("finished" in row and (row["forfeits"] or row.get("forfeits_won")) for row in rows)


def _forfeit_note(rows: Sequence[Mapping[str, Any]]) -> str:
    """The note on how forfeits count; once a row has one, it says where the finished-game results are."""
    if not _has_forfeits(rows):
        return _FORFEIT_NOTE
    return (f"{_FORFEIT_NOTE} The Finished W-D-L column leaves forfeits out and shows its denominator: it takes out "
            "the games a bot forfeited and the games it won because its opponent forfeited.")


def _finished_cell(row: Mapping[str, Any]) -> str:
    """A row's record over finished games with its denominator; its title says what came out."""
    finished = row.get("finished")
    if finished is None:
        return "<td></td>"
    lost, won = row["forfeits"], row.get("forfeits_won", 0)
    title = (f"Rated {row['wins']}-{row['draws']}-{row['losses']} of {row['games']}; "
             f"{_count(lost, 'forfeit')} by this bot (rated as losses)")
    won_text = f"{_count(won, 'game')} won because an opponent forfeited" if won else ""
    if won_text:
        title += f" and {won_text}"
    accessible = f'<span class="sr-only">. {won_text}.</span>' if won_text else ""
    return (f'<td class="num finished" title="{_e(title)}">'
            f'{finished["wins"]}-{finished["draws"]}-{finished["losses"]} of {finished["games"]}{accessible}</td>')


def _leader_table(rows: Sequence[Mapping[str, Any]], scale: tuple[float, float], kind: str = "pair") -> str:
    """One leaderboard; every row's interval bar is drawn on ``scale``, under an Elo axis in the header.

    A table with a forfeit among its rows adds the Finished W-D-L column: the record over finished games, with its
    denominator, after the rated W-D-L (forfeits counted as losses) and the forfeit count.
    """
    ticks = _ticks(scale)
    finished = _has_forfeits(rows)
    interval_label = _INTERVAL_KINDS[kind][0]
    head = (
        '<thead><tr><th scope="col" class="num" aria-label="Rank">#</th><th scope="col">Bot</th>'
        '<th scope="col" class="num">Elo</th>'
        f'<th scope="col" class="ci-cell">95% interval <span class="sub">{interval_label}</span>'
        f'{_axis_labels(ticks, scale, lambda value: f"{value:.0f}")}</th>'
        '<th scope="col" class="num">W-D-L</th><th scope="col" class="num">Games</th>'
        '<th scope="col" class="num">Forfeits</th>'
        + ('<th scope="col" class="num">Finished W-D-L</th>' if finished else "")
        + "</tr></thead>"
    )
    return "\n".join(
        [
            '<div class="table-wrap">',
            '<table class="leaders">',
            head,
            "<tbody>",
            *(_leader_row(row, scale, ticks, finished, interval_label) for row in rows),
            "</tbody>",
            "</table>",
            "</div>",
        ]
    )


def _leader_row(
    row: Mapping[str, Any], scale: tuple[float, float], ticks: Sequence[float], finished: bool, interval_label: str,
) -> str:
    bound = _row_bound(row)
    rank = "-" if row["rank"] is None else str(row["rank"])
    bot = f'<span class="label">{_model_link("../../", row["name"], row["label"], row["description"])}</span>'
    marks = ['<span class="chip quiet">anchor</span>'] if row["anchor"] else []
    marks += [f'<span class="chip">{_e(tag)}</span>' for tag in row["tags"]]
    if marks:
        bot += " " + " ".join(marks)
    # Under the label: the author, then the registry name and version that were rated. Display text is
    # not recorded in runs, so this keeps a relabel in benchmark.json from hiding what the numbers belong to.
    byline = [_e(row["author"])] if row["author"] else []
    byline.append(
        f'<span class="ident" title="rated as {_e(row["name"])} {_e(row["version"])}">{_e(row["name"])} {_e(row["version"])}</span>'
    )
    bot += f'<span class="by">{_SEP.join(byline)}</span>'
    if row["elo_milli"] is None:
        elo = '<span class="muted">unrated</span>'
    else:
        elo = _bounded(format_elo(row["elo_milli"]), bound)
        if bound is not None:
            elo += f'<span class="chip quiet record">{_BOUND_RECORDS[bound]}</span>'
    return "\n".join(
        [
            f'<tr data-bot="{_e(row["name"])}">',
            f'<td class="num rank">{rank}</td>',
            f'<td class="bot">{bot}</td>',
            f'<td class="num elo">{elo}</td>',
            f'<td class="ci-cell">{_interval_bar(row, scale, ticks, bound, interval_label)}</td>',
            f'<td class="num">{row["wins"]}-{row["draws"]}-{row["losses"]}</td>',
            f'<td class="num">{row["games"]}</td>',
            f'<td class="num">{row["forfeits"]}</td>',
            *([_finished_cell(row)] if finished else []),
            "</tr>",
        ]
    )


def _interval_bar(
    row: Mapping[str, Any], scale: tuple[float, float], ticks: Sequence[float], bound: str | None, interval_label: str,
) -> str:
    """A dot at the Elo and a line across its 95% interval, over the axis's gridlines and a dashed line at the
    random bot's 1000; empty for an unrated row. The label is also the hover text.

    A bound gets an open-ended arrow from the dot toward the side it is open on
    instead of the line. A zero-width interval on a row that is neither the
    anchor nor a bound (every resampled pair came out the same) reads
    "interval not estimable" instead of a bare dot like the anchor's.
    """
    elo_milli, interval = row["elo_milli"], row["ci_elo_milli"]
    if elo_milli is None:
        return ""
    if bound is None and not row["anchor"] and interval is not None and interval[0] == interval[1]:
        return '<span class="ci-text">interval not estimable</span>'
    if row["anchor"] or elo_milli == _ANCHOR_ELO_MILLI:
        tone = "flat"
    else:
        tone = "up" if elo_milli > _ANCHOR_ELO_MILLI else "down"
    elo, x = format_elo(elo_milli), _position(elo_milli / 1000, scale)
    anchor = _ANCHOR_ELO_MILLI / 1000
    marks = [_gridlines(ticks, scale, 16, skip=anchor), '<line class="track" x1="0" y1="8" x2="100%" y2="8"/>']
    if scale[0] <= anchor <= scale[1]:
        x0 = _position(anchor, scale)
        marks.append(f'<line class="zero" x1="{x0:.1f}%" y1="0" x2="{x0:.1f}%" y2="16"/>')
    marks.append(f'<g class="{tone}">')
    if bound is not None:
        marks.append(_arrow(x, bound, 8))
        limit = "at least" if bound == "lower" else "at most"
        label = f"{limit} {elo} Elo, {_BOUND_RECORDS[bound]}: the rating is limited by the prior"
    else:
        if interval is not None:
            low, high = _position(interval[0] / 1000, scale), _position(interval[1] / 1000, scale)
            if high > low:
                marks.append(
                    f'<line x1="{low:.1f}%" y1="8" x2="{high:.1f}%" y2="8" '
                    'stroke="currentColor" stroke-width="3" stroke-linecap="round"/>'
                )
        if row["anchor"]:
            label = f"Elo {elo}, the anchor"
        elif interval is None:
            label = f"Elo {elo}, no interval"
        else:
            label = f"Elo {elo}, 95% {interval_label} interval {format_elo(interval[0])} to {format_elo(interval[1])}"
    marks.append(f'<circle cx="{x:.1f}%" cy="8" r="4" fill="currentColor"/></g>')
    return (
        f'<svg class="ci" width="100%" height="16" role="img" aria-label="{_e(label)}">'
        f'<title>{_e(row["label"])}: {_e(label)}</title>{"".join(marks)}</svg>'
    )


def _grid(grid: Mapping[str, Any], panel: Sequence[str] | None = None) -> str:
    """The matchup grid: each row bot's share of the points against each column bot.

    With ``panel`` (a reference-panel board, see ``_panel_opponents``) the
    columns are the panel's bots only, since entrants never meet one another.
    """
    names, labels, descriptions = grid["names"], grid["labels"], grid["descriptions"]
    columns = [index for index, name in enumerate(names) if panel is None or name in panel]
    head = "".join(
        f'<th scope="col">{_model_link("../../", names[j], labels[j], descriptions[j])}</th>' for j in columns
    )
    body = []
    for i, (name, label, description, cells) in enumerate(zip(names, labels, descriptions, grid["cells"], strict=True)):
        tds = "".join(_grid_cell((name, label), (names[j], labels[j]), cells[j], i == j) for j in columns)
        body.append(f'<tr><th scope="row">{_model_link("../../", name, label, description)}</th>{tds}</tr>')
    if panel is None:
        note = "Each cell is the row bot's share of the points against the column bot."
    else:
        note = (
            "Entrants play the reference panel, not one another, so the columns are the panel's bots. "
            "Each cell is the row bot's share of the points against the column bot."
        )
    forfeits_table = _matchup_forfeits(labels, grid["cells"], columns)
    if forfeits_table:
        note += " Forfeits count as losses in that share." + _GRID_SPLIT_NOTE
    legend = (
        '<div class="legend" aria-hidden="true"><span>row bot behind</span><span class="ramp"></span>'
        "<span>row bot ahead</span><span class=\"key none\"></span><span>not measured</span></div>"
    )
    return "\n".join(
        [
            '<section class="matchups">',
            "<h2>Matchups</h2>",
            _note(note),
            legend,
            '<div class="table-wrap">',
            f'<table class="grid{" panel" if panel is not None else ""}">',
            f'<thead><tr><th scope="col"><span class="sr-only">Bot</span></th>{head}</tr></thead>',
            "<tbody>",
            *body,
            "</tbody>",
            "</table>",
            "</div>",
            *([forfeits_table] if forfeits_table else []),
            "</section>",
        ]
    )


def _grid_cell(row: tuple[str, str], col: tuple[str, str], cell: Mapping[str, Any] | None, self_cell: bool) -> str:
    """One matchup cell, tinted by how far its share is from even, titled with the sample behind the share.

    ``row`` and ``col`` are (name, label) pairs. The share is computed over
    complete seat-swapped pairs only, so the title counts those pairs (and
    their games), not every rated game.
    """
    position = f'data-row="{_e(row[0])}" data-col="{_e(col[0])}"'
    if cell is None:
        kind = "self" if self_cell else "none"
        return f'<td {position} class="{kind}"></td>'
    percent = round(cell["score"] * 100)
    strength = abs(percent - 50) * _TINT_MAX // 50
    tint = ""
    if strength:
        tone = "accent" if percent > 50 else "warn"
        tint = f' style="background: color-mix(in srgb, var(--{tone}) {strength}%, transparent)"'
    pairs = cell["complete_pairs"]
    share = format_share(cell["score"])
    sample = (
        f"{_e(row[1])} vs {_e(col[1])}: {share} of the points, "
        f"over {_count(pairs, 'complete pair')} ({_count(2 * pairs, 'game')})"
    )
    return f'<td {position} title="{sample}{_finished_title(cell, row[1], col[1])}"{tint}>{share}{_finished_mark(cell)}</td>'


def _finished_mark(cell: Mapping[str, Any]) -> str:
    """The share over finished games under a cell's rated share; empty for a cell without forfeits."""
    finished = cell.get("finished")
    if finished is None:
        return ""
    share = "n/a" if finished["score"] is None else format_share(finished["score"])
    forfeits = finished["forfeits"] + finished["opponent_forfeits"]
    return (f'<span class="fin"><span class="sr-only">. Finished share </span>{share}'
            f'<span class="sr-only"> over {_count(finished["games"], "finished game")} '
            f'with {_count(forfeits, "forfeit")} excluded.</span></span>')


def _finished_title(cell: Mapping[str, Any], row: str, col: str) -> str:
    """What a cell's hover adds for a matchup with forfeits: the rated and the finished records with their
    denominators, the finished share, and each side's forfeits. The rated share, which counts each forfeit as a
    loss, stays the cell's figure."""
    finished = cell.get("finished")
    if finished is None:
        return ""
    rated = finished["rated"]
    share = "no finished games" if finished["score"] is None else f"{format_share(finished['score'])} of the points"
    forfeits = finished["forfeits"] + finished["opponent_forfeits"]
    return (
        f"; rated {rated['wins']}-{rated['draws']}-{rated['losses']} of {rated['games']}; "
        f"finished {finished['wins']}-{finished['draws']}-{finished['losses']} of {finished['games']} ({share}); "
        f"{_count(forfeits, 'forfeit')} ({finished['forfeits']} by {_e(row)}, {finished['opponent_forfeits']} by {_e(col)})"
    )


def _matchup_forfeits(
    labels: Sequence[str], cells: Sequence[Sequence[Mapping[str, Any] | None]], columns: Sequence[int],
) -> str:
    """List each visible matchup with forfeits once, from the first displayed side's perspective."""
    seen = set()
    rows = []
    for i, line in enumerate(cells):
        for j in columns:
            cell = line[j]
            if cell is None or "finished" not in cell or (j, i) in seen:
                continue
            seen.add((i, j))
            row, col = _e(labels[i]), _e(labels[j])
            finished = cell["finished"]
            rated = finished["rated"]
            finished_share = "n/a" if finished["score"] is None else format_share(finished["score"])
            forfeits = finished["forfeits"] + finished["opponent_forfeits"]
            rows.append(
                f'<tr><th scope="row">{row} vs {col}</th>'
                f'<td class="num">{rated["wins"]}-{rated["draws"]}-{rated["losses"]} of {rated["games"]} '
                f'({format_share(cell["score"])})</td>'
                f'<td class="num">{finished["wins"]}-{finished["draws"]}-{finished["losses"]} of {finished["games"]} '
                f'({finished_share})</td>'
                f'<td>{forfeits} total ({finished["forfeits"]} by {row}, {finished["opponent_forfeits"]} by {col})</td></tr>'
            )
    if not rows:
        return ""
    return "\n".join([
        '<div class="table-wrap">',
        '<table class="attribution matchup-forfeits">',
        '<caption>Matchups with forfeits (records from the first side)</caption>',
        '<thead><tr><th scope="col">Matchup</th><th scope="col" class="num">Rated W-D-L and share</th>'
        '<th scope="col" class="num">Finished W-D-L and share</th><th scope="col">Forfeits by side</th></tr></thead>',
        '<tbody>', *rows, '</tbody>', '</table>', '</div>',
    ])


def _deck_grid(grid: Mapping[str, Any]) -> str:
    """Deck matchups: each report's deck-vs-deck matrix and deck Elo, then each bot's score by deck.

    Matrix cells reuse the matchup grid's tint; their title adds the 95% interval. The robustness tables tint each
    bot's score against even, by its own deck and by its opponent's.
    """
    decks = grid["decks"]
    columns = range(len(decks))
    head = "".join(f'<th scope="col">{_e(deck)}</th>' for deck in decks)
    forfeits_tables = [_matchup_forfeits(decks, report["cells"], columns) for report in grid["reports"]]
    note = " Forfeits count as losses in that share."
    if any(forfeits_tables):
        note += _GRID_SPLIT_NOTE
    parts = ['<section class="matchups deck-grid">', "<h2>Deck matchups</h2>",
             _note("Every pairing of the pool's decks, with each bot piloting both sides of every pair, so pilot skill "
                   "cancels. Each cell is the row deck's share of the points against the column deck."
                   + note),
             _note("Cell and Deck Elo intervals are 95% pair-resampled intervals. Cells resample seat-swapped pairs "
                   "from their own deck matchup. Deck Elo resamples those pairs within each deck matchup and refits "
                   "the pool's deck ratings.")]
    for report, forfeits_table in zip(grid["reports"], forfeits_tables, strict=True):
        title = "All games" if report["pilots"] == "all" else "Strong pilots (top half of the table)"
        rows = []
        for i, deck in enumerate(decks):
            tds = "".join(_deck_cell(deck, decks[j], report["cells"][i][j], i == j) for j in columns)
            rows.append(f'<tr><th scope="row">{_e(deck)}</th>{tds}</tr>')
        parts += [f"<h3>{title}</h3>", '<div class="table-wrap">', '<table class="grid">',
                  f'<thead><tr><th scope="col"><span class="sr-only">Deck</span></th>{head}</tr></thead>',
                  "<tbody>", *rows, "</tbody>", "</table>", "</div>"]
        if forfeits_table:
            parts.append(forfeits_table)
        if report["ratings"]:
            body = []
            for row in report["ratings"]:
                ci = row["ci95_elo_milli"]
                interval = "" if ci is None else f"{format_elo(ci[0])} to {format_elo(ci[1])}"
                body.append(f'<tr><td>{_e(row["deck"])}</td><td class="num">{format_elo(row["elo_milli"])}</td>'
                            f'<td class="num">{interval}</td></tr>')
            parts += ['<div class="table-wrap">', '<table class="deck-elo">',
                      "<caption>Deck Elo (the average deck is 1500)</caption>",
                      '<thead><tr><th scope="col">Deck</th><th scope="col" class="num">Elo</th>'
                      '<th scope="col" class="num">95% pair-resampled interval</th></tr></thead>',
                      "<tbody>", *body, "</tbody>", "</table>", "</div>"]
            if report["residual"] is not None:
                parts.append(_note(f"Matchups are not fully transitive: the observed shares differ from what the "
                                   f"deck Elo predicts by {report['residual'] * 100:.1f} points (RMS)."))
    if grid["robustness"]:
        for field, caption in (("by_own_deck", "Each bot's share of the points by its own deck"),
                               ("by_opponent_deck", "Each bot's share of the points by its opponent's deck")):
            rows = []
            for bot in grid["robustness"]:
                tds = "".join(_deck_cell(bot["label"], deck, None if value is None else {"score": value}, False)
                              for deck, value in zip(decks, bot[field]))
                link = _model_link("../../", bot["name"], bot["label"], bot["description"])
                rows.append(f'<tr><th scope="row">{link}</th>{tds}</tr>')
            parts += [f"<h3>{caption}</h3>", '<div class="table-wrap">', '<table class="grid">',
                      f'<thead><tr><th scope="col"><span class="sr-only">Bot</span></th>{head}</tr></thead>',
                      "<tbody>", *rows, "</tbody>", "</table>", "</div>"]
    parts.append("</section>")
    return "\n".join(parts)


def _deck_cell(row: str, col: str, cell: Mapping[str, Any] | None, self_cell: bool) -> str:
    """One deck-grid cell, tinted like a matchup cell; titled with its sample and interval when it has them."""
    position = f'data-row="{_e(row)}" data-col="{_e(col)}"'
    if cell is None:
        return f'<td {position} class="{"self" if self_cell else "none"}"></td>'
    percent = round(cell["score"] * 100)
    strength = abs(percent - 50) * _TINT_MAX // 50
    tint = ""
    if strength:
        tone = "accent" if percent > 50 else "warn"
        tint = f' style="background: color-mix(in srgb, var(--{tone}) {strength}%, transparent)"'
    share = format_share(cell["score"])
    title = f"{_e(row)} vs {_e(col)}: {share} of the points"
    if "complete_pairs" in cell:
        title += f", over {_count(cell['complete_pairs'], 'complete pair')} ({_count(2 * cell['complete_pairs'], 'game')})"
    if cell.get("low") is not None:
        title += f", 95% pair-resampled interval {format_share(cell['low'])} to {format_share(cell['high'])}"
    title += _finished_title(cell, row, col)
    return f'<td {position} title="{title}"{tint}>{share}{_finished_mark(cell)}</td>'


def _schedule_text(view: Mapping[str, Any]) -> str:
    count = view["pairs_per_deck"]
    if len(view["decks"]) == 1:
        return f"{_count(count, 'seat-swapped pair')} per matchup"
    if view.get("deck_pairing") == "all_pairs":
        pairs = _count(count // len(view["decks"]), "seat-swapped pair")
        return f"{pairs} per ordered deck pairing in each matchup"
    return f"{_count(count, 'seat-swapped pair')} per deck in each matchup"


def _details(view: Mapping[str, Any]) -> str:
    """The run's setup with the engine identity, and how to re-check the run."""
    engine, run = view["engine"], view["run"]
    revision = engine["source_revision"]
    facts = [
        ("Protocol", _protocol_id(view["protocol"])),
        ("Format", _e(view["format"])),
        ("Decks", ", ".join(_e(deck) for deck in view["decks"])),
        ("Schedule", _schedule_text(view)),
        *[(_e(rule["term"]), _e(rule["value"])) for rule in view["setup_rules"]],
        ("Engine", _e(engine["name"])),
        ("Engine version", _e(engine["version"])),
        ("Source revision", f"<code>{_e(revision)}</code>" if revision else '<span class="muted">not recorded</span>'),
        ("Rules snapshot", f"<code>{_e(engine['rules_snapshot_id'])}</code>"),
        ("Card pool", f"<code>{_e(engine['card_pool_identity'])}</code>"),
    ]
    clone = _link(view["site"]["repo_url"], "Clone the repository")
    recheck = [
        '<section class="recheck">',
        "<h2>Re-check this run</h2>",
        f"<p>{clone}, then run:</p>",
        f"<pre><code>{_e(run['validate_command'])}</code></pre>",
        _note("It checks every file's hash and recomputes every rating from the ledger."),
        _note("Manifest sha256"),
        f'<p><code class="hash">{_e(run["manifest_sha256"])}</code></p>',
    ]
    commitment, run_secret = run["commitment"], run["run_secret"]
    if commitment is not None:
        recheck += [_note("Commitment"), f'<p><code class="hash">{_e(commitment)}</code></p>']
    if run_secret is not None:
        recheck += [
            _note("Run secret (revealed after the run)"),
            f'<p><code class="hash">{_e(run_secret)}</code></p>',
        ]
    recheck.append("</section>")
    return "\n".join(
        [
            '<div class="details">',
            '<section class="setup">',
            "<h2>Setup</h2>",
            "<dl>",
            *(f"<dt>{term}</dt><dd>{value}</dd>" for term, value in facts),
            "</dl>",
            "</section>",
            *recheck,
            "</div>",
        ]
    )
