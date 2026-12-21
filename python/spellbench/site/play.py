"""First-game guide for the public, unrated player."""

from __future__ import annotations

from html import escape

RELEASE = "play-v1.4.0"
ARCHIVE = "Basilisk-Windows-x64.zip"

STYLE = """
.duel { position: relative; isolation: isolate; overflow: hidden; padding: clamp(24px, 5vw, 48px);
  border-radius: 18px; color: #f7fbff; background: radial-gradient(ellipse at 85% 0, #1d5063, transparent 64%), #10243d; }
.duel .kicker { color: #92e6d4; font-size: 13px; letter-spacing: .12em; font-weight: 650; text-transform: uppercase; }
.duel h1 { font-size: clamp(32px, 4.75vw, 46px); line-height: 1.08; letter-spacing: -.035em; margin: 14px 0; }
.duel .pitch { max-width: 46ch; font-size: 17px; color: #deebfb; }
.duel .download { display: inline-flex; align-items: center; justify-content: center; gap: 10px; background: #98efda;
  color: #092838; font-weight: 700; padding: 12px 18px; border-radius: 9px; margin: 25px 0 10px; text-decoration: none; }
.duel .download:hover { background: #c1fff0; }
.duel .download:focus-visible { outline-color: white; }
.duel .small { font-size: 14px; color: #bad1e6; }
.duel .small a { color: inherit; text-underline-offset: 3px; }
.duel .deck { position: absolute; z-index: -1; width: 34%; right: 3%; top: 50%; transform: translateY(-50%); }
.play-guide { display: grid; grid-template-columns: 1.65fr 1fr; gap: 50px; margin-top: 38px; }
.play-guide h2 { font-size: 23px; letter-spacing: -.025em; }
.play-guide ol { padding: 0; margin: 22px 0 0; list-style: none; counter-reset: steps; }
.play-guide li { position: relative; padding-left: 45px; margin-bottom: 22px; counter-increment: steps; }
.play-guide li::before { content: counter(steps); position: absolute; left: 0; top: -2px; width: 31px; height: 31px;
  text-align: center; line-height: 31px; font-weight: 650; background: var(--accent-soft); color: var(--accent-ink); border-radius: 50%; }
.play-guide h3 { font-size: 17px; margin-bottom: 6px; }
.play-guide p, .play-help p { color: var(--muted); line-height: 1.55; }
.play-guide strong, .play-guide code, .play-help strong { color: var(--text); font-weight: 600; }
.play-guide details { margin: 8px 0 12px; }
.play-guide details p { margin-top: 8px; }
.play-guide details code { display: block; margin-top: 8px; white-space: normal; overflow-wrap: anywhere; }
.play-guide aside { padding-left: 28px; border-left: 1px solid var(--border); align-self: start; }
.play-guide aside h3 { margin-top: 26px; }
.play-guide aside p { margin-top: 12px; }
.play-help { border-top: 1px solid var(--border); margin: 15px 0 0; padding-top: 26px; }
.play-help h2 { margin-bottom: 12px; }
.play-help details { border-bottom: 1px solid var(--border); padding: 14px 0; }
.play-guide summary, .play-help summary { font-weight: 600; cursor: pointer; }
.play-help details p { max-width: 76ch; margin-top: 9px; }
.play-help .credit { margin-top: 22px; font-size: 14px; }
@media(max-width: 820px) {
  .duel .deck { width: 28%; right: 1%; }
  .duel .pitch { max-width: 72%; }
  .play-guide { gap: 25px; }
}
@media(max-width: 680px) {
  .duel .deck { display: none; }
  .duel .pitch { max-width: none; }
  .play-guide { grid-template-columns: 1fr; gap: 6px; }
  .play-guide aside { padding: 22px 0 10px; border: 0; border-top: 1px solid var(--border); }
  .duel .download { font-size: 15px; padding: 12px; }
}
"""

# An original card back. No remote fonts, card images, client scripts or tracking on the guide.
_DECK = """
<svg class="deck" viewBox="0 0 320 330" aria-hidden="true" xmlns="http://www.w3.org/2000/svg">
 <defs>
  <linearGradient id="back" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#286175"/><stop offset="1" stop-color="#11223e"/></linearGradient>
  <linearGradient id="eye" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#fdde99"/><stop offset="1" stop-color="#efa34b"/></linearGradient>
  <g id="card">
   <rect x="74" y="44" width="172" height="242" rx="15" fill="#0a1a30" stroke="#8acbbc" stroke-width="1.5"/>
   <rect x="82" y="52" width="156" height="226" rx="10" fill="url(#back)" stroke="#65bbae"/>
   <path d="M160 65 228 165 160 265 92 165Z M160 84 217 165 160 246 103 165Z" fill="none" stroke="#478e92"/>
   <path d="M96 64v19m-6-10h12m122 174v19m-6-10h12" stroke="#abedde" stroke-width="2"/>
  </g>
 </defs>
 <use href="#card" transform="rotate(-21 160 270)" opacity=".75"/>
 <use href="#card" transform="rotate(-3 160 270)"/>
 <g transform="rotate(15 160 270)">
  <use href="#card"/>
  <circle cx="160" cy="165" r="51" fill="#102842" stroke="#95d4bf"/>
  <path d="M98 165Q160 89 222 165Q160 241 98 165Z" fill="#0b1e32" stroke="#9aefda" stroke-width="2.5"/>
  <circle cx="160" cy="165" r="30" fill="url(#eye)"/>
  <path d="M160 135Q144 165 160 195Q176 165 160 135Z" fill="#10243d"/>
  <circle cx="149" cy="153" r="4" fill="white"/>
  <path d="m160 87 3 10 9 3-9 3-3 10-3-10-9-3 9-3zM160 217l3 10 9 3-9 3-3 10-3-10-9-3 9-3z" fill="#9aefda"/>
 </g>
</svg>"""


def body(repo: str) -> str:
    source = escape(repo, quote=True)
    url = f"{source}/releases/download/{RELEASE}/{ARCHIVE}"
    return f"""
<div class="duel">
  {_DECK}
  <p class="kicker">Pauper &nbsp; / &nbsp; One player</p>
  <h1>Play against Basilisk</h1>
  <p class="pitch">Play Pauper in Manabrew on your PC. Practice with hints or play without suggestions and share your game history.</p>
  <a class="download" href="{url}"><svg width="19" height="19" viewBox="0 0 20 20" aria-hidden="true">
    <path d="M10 2v11m-5-5 5 5 5-5M3 13v4h14v-4" fill="none" stroke="currentColor" stroke-width="2"
      stroke-linecap="round" stroke-linejoin="round"/></svg>Download for Windows</a>
  <p class="small">x64 ZIP &nbsp; · &nbsp; v{RELEASE.removeprefix("play-v")} &nbsp; · &nbsp; Basilisk 1–4 &nbsp; · &nbsp; <a href="{url}.sha256">SHA-256</a></p>
</div>
<div class="play-guide">
  <section>
    <h2>Your first game</h2>
    <p>You need Windows x64 and a desktop browser. No account, Python install or dedicated GPU is required.</p>
    <ol>
      <li><h3>Extract the ZIP</h3>
        <p>Right-click the download and choose <strong>Extract All</strong>. Open <strong>Basilisk-Windows-x64</strong>.
        If you see another folder with the same name, open that one too. Look for <strong>Play Basilisk</strong>
        next to the <strong>runtime</strong> folder. Windows may hide the <strong>.cmd</strong> extension.</p></li>
      <li><h3>Double-click <code>Play Basilisk.cmd</code></h3>
        <p>The launcher is an unsigned Windows command script, so Windows may show <strong>Unknown Publisher</strong>.
        If you’re unsure about the download, choose <strong>Cancel</strong>.</p>
        <details><summary>How can I check the ZIP?</summary>
          <p>Open PowerShell in the folder containing the original ZIP. This command reads the file and prints its SHA-256 hash.</p>
          <code>(Get-FileHash -LiteralPath {ARCHIVE}).Hash</code>
          <p>Compare all 64 characters with the SHA-256 on the
          <a href="{source}/releases/tag/{RELEASE}">GitHub release</a>. Uppercase and lowercase are equivalent.
          A match confirms the files are identical. It doesn’t verify the publisher. If the values differ,
          don’t run the download. Leave Windows security protections on.</p></details>
        <p>Keep the launcher window open.
        In your browser, choose <strong>Eval</strong> for no suggestions or <strong>Practice</strong> for hints.</p></li>
      <li><h3>Choose your decks and click Start game</h3>
        <p>Try <strong>Burn</strong> against <strong>Basilisk 4</strong>. The bot uses the same deck unless
        you change <strong>Basilisk’s deck</strong>. First use downloads Manabrew from GitHub (60 MiB).
        You go straight to your opening hand.</p></li>
      <li><h3>Keep or mulligan</h3>
        <p>Each <strong>Mulligan</strong> gives you a fresh seven. Once you choose <strong>Keep</strong>,
        put one card on the bottom of your library for each mulligan. For example, after two mulligans,
        choose two cards to put back and confirm. You start with five.</p></li>
      <li><h3>Play your first turn</h3>
        <p>The numbered names above the board match your hand from left to right.
        Click a name to read a card even if the picture is missing. To play it, click the card on the
        board or use <strong>Hand list</strong>. Try a Mountain, then a spell. To target a player,
        click their portrait. The orange button can say <strong>Pass</strong>, <strong>Go to attackers</strong>
        or <strong>End turn</strong>. Click <strong>Controls</strong> for help during a game.</p></li>
    </ol>
  </section>
  <aside>
    <h2>Sharing Eval games</h2>
    <p>Choose <strong>Eval</strong> before opening the table. It turns off the model’s suggestions for the whole game. Games are unrated and save in this copy of the player.</p>
    <p>Click <strong>Export game history</strong> after an Eval game or find it in <strong>Game history</strong>.
    Send the downloaded <strong>Basilisk-Eval.zip</strong> to the person reviewing your games.</p>
    <p>Each ZIP includes <strong>all finished Eval games</strong> from this folder. It saves conceded games separately and lists interruptions.
    Practice and in-progress games stay out. Nothing is submitted automatically.</p>
    <h3>Which bot should I pick?</h3>
    <p>Start with <strong>Basilisk 4</strong> and <strong>Fast search</strong>. The bot plays ahead to compare
    two possible moves. On Basilisk 4 you can also try <strong>Deep search</strong>, an experimental option
    that doubles the lookahead. It can take longer.</p>
    <p>For a longer challenge, choose <strong>Branching</strong>. Basilisk 4 explores several moves and
    possible replies. Some decisions take about a minute. Your clock pauses while Basilisk thinks.</p>
    <p>For quicker turns, <strong>Sample moves</strong> lets the model vary its play.
    <strong>Top choice</strong> takes its highest-scoring move. Both skip search.</p>
  </aside>
</div>
<section class="play-help">
  <h2>Help and privacy</h2>
  <details><summary>How do I play a timed match?</summary>
    <p>Choose <strong>Basilisk 4</strong> in Eval or Practice. For <strong>Fast search</strong> or
    <strong>Deep search</strong>, check <strong>Best of three</strong> for <strong>45 minutes</strong> each.
    <strong>Branching</strong> selects best of three automatically with <strong>25 minutes</strong> each.</p>
    <p>Click <strong>Start match</strong>. Your time carries across all games with no increment.
    The arrow marks the running clock.
    Running out of time loses the match, even if you’re ahead.</p>
    <p>You start game one. If you lose, choose <strong>Play first</strong> or <strong>Draw first</strong>
    to start the next game. Drawing first means you play second. If you win, click <strong>Play next game</strong>
    and Basilisk will play first. After a draw, the same player chooses again.</p>
    <p>Decks stay fixed without sideboarding. The first player to two wins takes the match. After three games, the higher
    score wins and a tie is a draw. Setup, display pauses and breaks between games use no time.</p>
    <p>Your clock pauses during <strong>Autopass</strong> countdowns when you can only tap ordinary lands for mana
    or pass. <strong>Full control</strong> puts you back on the clock. If you close the tab during a decision,
    your clock runs while you’re away.</p></details>
  <details><summary>How do I attack, block or pass?</summary>
    <p>Click an attacker and its target, then confirm with the single sword button. To block, pick your blocker
    and the attacker it will block, then confirm. Hover over an icon for its label.</p>
    <p>With the board focused, <strong>Space</strong> confirms the current action. Read the prompt first.
    A Practice hint that says “Pass” refers to the orange button, even when it names the next step.</p>
    <p>Autopass stops for creatures and other nonland mana sources. A land countdown passes once. End turn and explicit fast-forward controls still apply.
    With Basilisk 3 or 4, click the board and press <strong>Tab</strong> for <strong>Full control</strong> to stop for lands too.
    Press <strong>Tab</strong> again to restore Autopass.</p>
    <p>When searching for a card, type in the search box to filter the choices.
    New boards use printed images in these windows. To change that, open <strong>Board settings</strong>,
    then <strong>Cards and previews</strong> and <strong>Prompt and dialog default view</strong>.</p>
    <p>To choose which lands to use, tap them before casting. Automatic payment tries to save dual lands for both players.
    With an Island and an untapped white-blue dual, Brainstorm uses the Island so you can still make white.</p>
    <p>Some spells appear only after you make mana. For <strong>Saruli Caretaker</strong>, choose the color,
    then click the creature to tap with it. Use the crossed circle at bottom right to cancel.
    If there’s only one choice, confirm its name or click <strong>Cancel</strong>.</p></details>
  <details><summary>What’s left in my library?</summary>
    <p>Click <strong>Library</strong> next to Hand list in Eval or Practice. It shows remaining copies alphabetically,
    using your starting deck and visible cards. Cards on the bottom still count. The list flags uncertain counts.
    Play and any running clock continue while the list is open.</p></details>
  <details><summary>What’s in my export?</summary>
    <p>Each finished or conceded game includes decks, seats, bot settings, result and a record of your decisions.
    That can include your hand, the board you saw, legal moves, answers and timing.
    A random player ID links exports from the same folder. Timed games include the score, remaining times and
    a random match ID. The ZIP omits your name, computer paths and the bot’s hidden cards.</p>
    <p>Share only <strong>Basilisk-Eval.zip</strong>. Keep the <strong>Play data</strong> folder private.
    It contains local logs and game files that can include hidden cards. Eval is for voluntary feedback.</p></details>
  <details><summary>Which decks and rules can I use?</summary>
    <p>Basilisk 3 and 4 play with London mulligans and full priority. Choose Affinity, Burn, CawGates,
    Faeries, Rally or Spy. Elves and Wildfire use an X cost these models can’t handle.</p>
    <p>Basilisk 1 and 2 have all eight starter decks, keep seven cards without mulligans and offer fewer chances to respond.
    This table supports the built-in decks only. To pick a different opponent deck, change <strong>Basilisk’s deck</strong>
    before you start. <strong>View deck lists</strong> shows the cards in each deck.</p></details>
  <details><summary>How do I play again, change bots or quit?</summary>
    <p>For single games, finish or concede a game. On the result screen, choose <strong>Your next deck</strong> and click
    <strong>Play again</strong> to alternate who plays first. <strong>Change setup</strong> opens a new matchup
    with you on the play. Each table supports up to 16 games. <strong>Display speed</strong>
    changes pauses between plays. The bot’s search effort stays the same.</p>
    <p>Press <strong>Ctrl+C</strong> in the launcher to quit. This ends any active game.
    Reopen the same launcher to see your saved history.</p></details>
  <details><summary>Where are my earlier games? How do I update?</summary>
    <p>Each extracted folder has its own history. If it looks empty, open the copy you used before.
    To update, close the launcher, extract the new ZIP to a fresh folder and copy your old
    <strong>Play data</strong> folder next to the new <strong>Play Basilisk.cmd</strong> before the first launch.
    Keep the original until you’ve checked your history. Don’t overwrite a folder that already contains games.</p></details>
  <details><summary>What if I closed the tab or the browser doesn’t open?</summary>
    <p>Leave the launcher running. If you lose your tab mid-game, return within 90 seconds.
    Copy the <strong>http://127.0.0.1:…/</strong> address from the open launcher into Chrome or Edge.
    Use one tab. If the first download failed, check your connection to GitHub and click <strong>Start game</strong> again.
    For a missing or damaged file, extract the full ZIP to a fresh folder.</p></details>
  <details><summary>What needs internet access?</summary>
    <p>The ZIP includes the engine, the four models and a private copy of Python. The launcher checks and
    caches the Manabrew client. The browser can request card pictures, symbols and other assets from external
    services including Scryfall and Manabrew’s asset servers.</p>
    <p><a href="{source}/tree/main/tools/basilisk">Build instructions and source</a> ·
    <a href="{source}/releases/tag/{RELEASE}">Release files</a></p></details>
  <p class="credit">Spellbench is an unofficial fan project, independent of Wizards of the Coast,
    <a href="https://github.com/witchesofthehill/manabrew">Manabrew</a> and Scryfall.</p>
</section>"""
