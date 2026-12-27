"""Server-rendered public pages for Spellbench practice reports."""

from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from html import escape
from urllib.parse import quote


_SITE = "https://jackmaiorino.github.io/spellbench/"
_PROVENANCE = (
    "Spellbench records the games and authors choose which complete sessions to publish. "
    "Authors supply the bot name and version. Community reports are unrated."
)
_OPPONENTS = {
    "random": "Random",
    "heuristic": "Heuristic",
    "basilisk-1": "Basilisk 1",
    "basilisk-2": "Basilisk 2",
    "basilisk-3": "Basilisk 3",
}
_RESULTS = {"won": "Won", "lost": "Lost", "draw": "Draw", "not played": "Not played"}
_STYLE = """
:root {
  color-scheme: light;
  --bg: #fff; --surface: #f6f7f9; --text: #1d2026; --muted: #5d6470;
  --border: #d9dde3; --link: #1c5da5; --accent-soft: #e3eefb;
}
@media (prefers-color-scheme: dark) {
  :root {
    color-scheme: dark;
    --bg: #111418; --surface: #1a1e24; --text: #e7eaee; --muted: #a9b2bc;
    --border: #38404a; --link: #8cbbfa; --accent-soft: #1d2a3b;
  }
}
* { box-sizing: border-box; }
body {
  margin: 0; background: var(--bg); color: var(--text); font: 1rem/1.55 system-ui, sans-serif;
  overflow-wrap: anywhere;
}
a { color: var(--link); text-underline-offset: .2em; }
:focus-visible { outline: 2px solid var(--link); outline-offset: 3px; }
h1, h2, h3, p { margin: 0; }
h1, h2, h3 { line-height: 1.25; }
h1 { font-size: clamp(1.75rem, 4vw, 2.5rem); letter-spacing: -.025em; }
h2 { font-size: 1.25rem; }
h3 { font-size: 1.125rem; }
.wrap { width: min(100% - 2rem, 58rem); margin-inline: auto; }
.site-header { border-bottom: 1px solid var(--border); }
.site-header .wrap, nav, .actions { display: flex; align-items: center; flex-wrap: wrap; gap: .5rem 1.25rem; }
.site-header .wrap { justify-content: space-between; padding-block: .9rem; }
.brand { color: var(--text); text-decoration: none; font-size: 1.25rem; font-weight: 700; }
[aria-current="page"] { color: var(--text); font-weight: 600; }
main { padding-block: clamp(1.5rem, 5vw, 3.5rem); }
.intro { max-width: 46rem; }
.intro p { margin-top: .65rem; }
.muted, .meta { color: var(--muted); }
.meta { font-size: .9rem; }
.actions { margin-top: 1rem; }
.button {
  display: inline-block; background: var(--accent-soft); border-radius: .5rem;
  padding: .55rem .85rem; font-weight: 600;
}
section { margin-top: 2rem; }
.reports, .games { list-style: none; padding: 0; margin: .8rem 0 0; }
.reports { display: grid; gap: .7rem; }
.reports li, .empty { padding: .85rem 1rem; border: 1px solid var(--border); border-radius: .65rem; }
.reports li:hover, .reports li:focus-within { border-color: var(--link); }
.reports p + p { margin-top: .25rem; }
.reports h3 + p { margin-top: .35rem; }
.empty, .summary { background: var(--surface); }
.empty { margin-top: .8rem; }
.summary { margin-top: 1.2rem; padding: .85rem 1rem; border-radius: .65rem; }
.record, .game-number, time { font-variant-numeric: tabular-nums; }
.games { border-top: 1px solid var(--border); }
.games li { padding: .7rem .2rem; border-bottom: 1px solid var(--border); }
.game-number, .outcome { font-weight: 600; }
.game-result .meta { margin-top: .15rem; }
.site-footer { border-top: 1px solid var(--border); padding-block: 1rem 2rem; }
@media (min-width: 38rem) {
  .games li { display: grid; grid-template-columns: 5.5rem minmax(0, 1.2fr) minmax(0, 1fr); gap: 1rem; }
}
"""


def _page(title: str, body: str, *, community: bool = False) -> str:
    current = ' aria-current="page"' if community else ""
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title} · Spellbench</title>
  <style>{_STYLE}</style>
</head>
<body>
  <header class="site-header">
    <div class="wrap">
      <a class="brand" href="{_SITE}">Spellbench</a>
      <nav aria-label="Main navigation">
        <a href="/">Practice</a>
        <a href="/community"{current}>Community</a>
      </nav>
    </div>
  </header>
  <main class="wrap">{body}</main>
  <footer class="site-footer">
    <p class="wrap meta">For official Elo, <a href="{_SITE}join.html">join the rated benchmark</a> and commit before play.</p>
  </footer>
</body>
</html>
"""


def _finished(value: str) -> str:
    machine = escape(value)
    try:
        label = escape(datetime.fromisoformat(value).strftime("%Y-%m-%d at %H:%M UTC"))
    except ValueError:
        label = machine
    return f'<time datetime="{machine}">{label}</time>'


def _count(count: int, singular: str, plural: str) -> str:
    return f"{count} {singular if count == 1 else plural}"


def _forfeit(game: dict) -> bool:
    return game["result"] == "lost" and bool(game["reason"])


def _record(games: Sequence[dict]) -> str:
    totals = Counter(game["result"] for game in games)
    forfeits = sum(_forfeit(game) for game in games)
    return " · ".join((
        _count(totals["won"], "win", "wins"),
        f'{_count(totals["lost"], "loss", "losses")} ({forfeits} by forfeit)',
        _count(totals["draw"], "draw", "draws"),
        _count(totals["not played"], "game", "games") + " not played",
    ))


def _report_card(report: dict) -> str:
    url_id = escape(quote(report["id"], safe=""))
    scheduled = _count(len(report["games"]), "game", "games")
    return f"""
      <li>
        <h3><a href="/community/{url_id}">{escape(report["name"])}</a></h3>
        <p class="meta">Version {escape(report["version"])} · {_finished(report["finished"])}</p>
        <p class="record">{scheduled} scheduled · {_record(report["games"])}</p>
      </li>"""


def community_page(reports: Sequence[dict]) -> str:
    """Render the public report list in the order provided by the caller."""
    if reports:
        listing = '<ul class="reports">' + "".join(_report_card(report) for report in reports) + "</ul>"
    else:
        listing = '<p class="empty muted">No practice reports have been posted yet.</p>'
    body = f"""
    <div class="intro">
      <h1>Community results</h1>
      <p>Try a two-game check or run a larger test. When the session ends, you can choose to post the complete report.</p>
      <p class="muted">{_PROVENANCE}</p>
      <div class="actions"><a class="button" href="/">Run a practice test</a></div>
    </div>
    <section>
      <h2>Posted reports</h2>
      {listing}
    </section>"""
    return _page("Community results", body, community=True)


def _game_row(game: dict) -> str:
    result = "Lost by forfeit" if _forfeit(game) else _RESULTS.get(game["result"], game["result"])
    opponent = _OPPONENTS.get(game["opponent"], game["opponent"])
    reason = f'<p class="meta">{escape(game["reason"])}</p>' if game["reason"] else ""
    return f"""
      <li>
        <p class="game-number">Game {escape(str(game["game"]))}</p>
        <p>{escape(game["deck"])} mirror vs {escape(opponent)} · Bot seat {escape(game["seat"])}</p>
        <div class="game-result"><p class="outcome">{escape(result)}</p>{reason}</div>
      </li>"""


def result_page(report: dict) -> str:
    """Render the published summary and game-by-game outcomes for one session."""
    name = escape(report["name"])
    scheduled = _count(len(report["games"]), "game", "games")
    rows = "".join(_game_row(game) for game in report["games"])
    body = f"""
    <div class="intro">
      <p class="meta"><a href="/community">All Community reports</a></p>
      <h1>{name}</h1>
      <p class="meta">Version {escape(report["version"])} · Finished {_finished(report["finished"])}</p>
      <p class="muted">{_PROVENANCE}</p>
      <div class="summary">
        <p><strong>{scheduled} scheduled</strong> · Board <code>{escape(report["board"])}</code></p>
        <p class="record">{_record(report["games"])}</p>
      </div>
    </div>
    <section>
      <h2>Game results</h2>
      <p class="muted">Both bots use the same deck and swap seats for the second game of each pair.</p>
      <ul class="games">{rows}</ul>
    </section>"""
    return _page(f"{name} · Community result", body)
