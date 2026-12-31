# Play against Basilisk

**[Download the Windows player and start a game](https://jackmaiorino.github.io/spellbench/play/)**.

Choose **Extract All** and open the folder containing `Play Basilisk.cmd` and
`runtime`. Windows may put it inside a second folder with the same name.
Double-click `Play Basilisk.cmd`. Windows may show **Unknown Publisher**
because the launcher is an unsigned command script. If you're unsure, cancel.
The [guide](https://jackmaiorino.github.io/spellbench/play/) explains how to
compare the ZIP with the release checksum. Keep the console open.
Pick a model, mode and both decks, then click **Start game**. Try Burn with
**Same as mine**. **View deck lists** shows the cards. The first use downloads
the stock web client from GitHub (60 MiB) and opens your hand directly.

The numbered names above the board follow your hand from left to right.
Click a name to read its cost and rules even if the artwork fails to load.
To play a card, click it on the board or use **Hand list**.
New boards show printed images in card choices, including library searches.
To switch to generated cards, open **Board settings** and choose **Cards and
previews**, then **Prompt and dialog default view** and **Manabrew**.
The orange button passes priority or advances the turn. **Controls** explains
targets, combat and mulligans. The browser and engines run on this computer.
Use one browser tab. If you lose it, reopen the address from the launcher
within 90 seconds to return to your game.

- **Eval** is the default. The session starts without a human advisor or planned line.
  The launcher keeps the settings fixed for the table and never displays suggestions.
  Normal rules assistance, such as paying mana and passing forced decisions, still runs.
- **Practice** shows the model's suggestion when it can score the current human choice.
  It uses the policy itself even when the opponent uses search. Practice results appear
  in local history only.
- **Basilisk 4** is the newest model included. **Fast search** is the default.
  It tries a second move in
  matching simulations of possible hidden cards and future plays. Some positions
  use the model directly. **Deep search** is an experimental Basilisk 4 option
  that doubles the lookahead. **Branching** compares several moves and explores
  further choices in simulated games. It requires a timed Basilisk 4 match.
  Some decisions can take about a minute. The release checks verify operation
  without establishing a ranking.
- **Sample moves** samples from the model and **Top choice** plays its best-scored
  move. Both run without search. The display speed setting changes pauses between
  plays. It does not change search effort.
- **Basilisk 3 and 4** use London mulligans and full human priority with Affinity,
  Burn, CawGates, Faeries, Rally and Spy. They cannot represent the X cost of
  Nyxborn Hydra in Elves and Wildfire. **Basilisk 1 and 2** use all eight lists
  with seven-card starts, no mulligans and fewer priority stops.

On each new seven, choose **Keep** or **Mulligan**. Once you keep, put one
card on the bottom of your library per mulligan. For example, after two
mulligans, keep your seven and select two cards to start with five.

Games are unrated. Choose **Your next deck** and click **Play again** to alternate
who plays first. Each table allows up to 16 games. Choose **Change setup** between
games to open another table and play first. Press Ctrl+C in the launcher to quit.

## Timed matches

Choose **Basilisk 4** in Eval or Practice. With **Fast search** or **Deep search**,
check **Best of three** for 45 minutes each. **Branching** automatically selects
best of three with 25 minutes each. Click **Start match**. Each clock covers the
whole match with no increment. The arrow marks the active clock. At zero you lose the match
regardless of score. You can concede just the current game.

You start game one. If you lose, select **Play first** or **Draw first** to
begin the next game. Drawing first means you play second. After you win,
click **Play next game** and Basilisk will play first. After a draw, the same
player chooses again. Both decks stay fixed without sideboarding. A random
opponent deck is drawn once.
Two wins end the match. After three games the higher score wins, with equal
scores a draw. Closing the launcher ends the session.

Open **Library** next to **Hand list** in Eval or Practice to see how many
copies remain. It subtracts visible cards you own from your starting list,
including spells on the stack. The list is alphabetical. If some cards are
unaccounted for, it labels the counts as upper bounds or shows just the
total. Checking the list does not pause play.

Your clock runs from the displayed prompt until an accepted answer.
Autopass stops for creatures and other nonland mana sources. Some spells
only appear after you make the mana. For Saruli Caretaker, click the card,
pick a color and click the other creature to tap. If only one is eligible,
confirm it by name. The crossed circle at bottom right or Cancel on the
confirmation returns to the same decision with the same clock.

To choose your own lands, tap them before casting. The game uses floating
mana first when it fits. With Island and an untapped Azorius Guildgate,
Brainstorm taps Island and leaves the Gate available for white. The same
automatic payment rule applies to Basilisk. The bot can also choose to tap
individual sources before casting.

When you can only activate ordinary land mana abilities or pass, the
Autopass countdown is free. You can still tap lands during the countdown.
The countdown and the ordinary pass button during it pass just once, so
you can respond at the next decision. End turn, passing through the stack
and explicit fast-forward controls still apply.
With Basilisk 3 or 4, click the board and press Tab to toggle Full control.
Switching to Full control or disconnecting starts the clock again. A
stalled countdown can pause the clock for up to 90 seconds total per
prompt, even across reloads. Basilisk’s clock covers
its native decisions, including choices within a larger action. Startup,
display pauses and breaks between games are off the clock.

Fast compares two moves to a minimum of 8 simulated steps and, if the
alternative looks promising, checks it in up to four more pairs to a minimum
of 16 steps. Deep uses 16 and 32. A simulation can end sooner if the game
ends, or run longer to reach the bot’s next real choice. Fast allows 16,000
simulated steps per game and Deep allows 32,000. In a timed match with either option the bot
divides its remaining time by the number of games it might still play,
including the current game. It allows up to one fortieth of that share per
decision. It keeps the original move if a comparison runs out of time.
The bot plays as soon as its choice is ready.

[Branching](fast/branching.rs) starts with the model's sampled move and up to
three alternatives. It compares them in eight sampled worlds. It then tests
the most promising alternative against the original move on fresh paired
worlds while continuing to explore the bot's later choices. An incomplete
comparison cannot change the decision. The model handles forced choices,
mulligans and simple mana-only windows without this search.

The bot budgets its own time across the match. It can spend up to 10 minutes
40 seconds through game one, 22 minutes 10 seconds through game two and
24 minutes 50 seconds through game three on its clock before switching to
direct model decisions. Unused time carries forward. Search can stop early
and allows up to 65 seconds for a tactical decision or 6.5 seconds for a
lower-priority one. A turn can include several decisions. Time actually used
includes the bridge call and depends on your computer. Your clock pauses
while Basilisk thinks. History and Eval exports identify this option with
`search_mode` set to `branching` and `bank_minutes` set to 25.

Each extracted folder keeps its own local history. Use a fresh folder for a
separate player. To upgrade, close the launcher and extract the new ZIP in a
new folder. Before first launch, copy the old `Play data` folder next to the new
`Play Basilisk.cmd`. Keep the original until you've checked your history.

## Sharing Eval games

Click **Export game history** after playing or find it in **Game history**. Send the downloaded
`Basilisk-Eval.zip` to your reviewer. It includes all finished and conceded Eval
games in this installation plus a list of interrupted or otherwise closed attempts.
It skips active games and Practice. Sharing is manual.

**Keep `Play data` private.** This folder holds the installation ID, caches, private
session files, paths and engine logs that can include hidden cards. It also holds
`History/games`, where summaries and human decisions are saved as you play.
If you close the launcher during a game, reopening it marks that game interrupted.
The arena stops each unrated run after one result, so a local run manifest can say
`aborted` even after a completed game.

## Reviewing submissions

With Python 3.11 or later, run this from a Spellbench checkout.

```console
python tools/basilisk/summarize.py first.zip later.zip
python tools/basilisk/summarize.py first.zip later.zip --by-deck --by-seat
```

The tool reads each ZIP in place, checks identities, result consistency and
decision counts, and skips identical resubmissions. It rejects conflicting copies
of a game. The report groups by model, policy, bundle and weights. Wins, losses
and draws are from the human perspective and count natural endings only.
Timed games appear in **Bo3 45m** or the older **Bo3 25m** group according
to the original clock. The report counts games.
**Human timeout** and **Bot timeout** identify whose match clock expired.
**Conceded** and **Other closed** help you account for games that ended early.
Submissions are self-reported. The files cannot prove who played or rule out
outside assistance.

For a known large history, add `--large-export` to read more than 512 MiB
uncompressed or 10,000 ZIP entries. The tool still limits each game and
reads one game at a time.

The `spellbench-human-evaluation/v1` format uses UTF-8 JSON and JSON Lines.

| File | Contents |
| --- | --- |
| `manifest.json` | Schema, a random installation ID, completed and conceded game IDs, and count of closed attempts |
| `games/<id>.jsonl` | A game summary, then human-seat decisions in order |
| `attempts.jsonl` | One summary per closed attempt, including concessions, disconnects, errors and interruptions |
| `concessions/<id>.jsonl` | The conceded game's summary and decisions before the concession. The same ID appears in `attempts.jsonl` |

Each summary includes deck names, seats, model and engine identities, settings,
status, end reason, result and capture counts. Timed receipts include a random
match ID, game number, score, remaining times and match result when known.
Check `analysis.snapshot_status`
before analyzing decisions. A trace can be partial or unavailable if capture
fails or reaches the per-game size limit. The game result remains available.

Each decision records the board visible to the player, their hand, public events,
legal candidates, answer, elapsed milliseconds and whether it was presented.
Use `how` to separate direct answers (`human`) from parts of a submitted choice
(`plan`), forced choices (`single`), automatic passes (`auto_pass`) and
automatic ordering (`auto_order`). The latter includes the intermediate
bottom picks the engine needs for a hand the player chose to redraw.
Saruli Caretaker’s choices resolve to a single recorded activation with
the chosen color and cost. The stock client can send the same pass for a click
and a countdown. Such frames can carry `client_autopass_possible`. Timing
includes client and display delays. Use the match receipt for clock balances.
This is a player-perspective record with
no wall-clock timestamps, secret seeds, raw engine states or hidden bot hand.

A game whose summary has `"board_format": 2` lists each board's `stack` bottom
first and counts both players' turns in `turn`, as protocol v2 does. Older
games have no such field. They list the top object first and give both turns of
a round the same number.

## Components and pins

- The packager checks the public [Basilisk 1](https://huggingface.co/mtg-kernel/basilisk-1-pauper)
  and [Basilisk 2](https://huggingface.co/mtg-kernel/basilisk-2-pauper) downloads.
  All four inference files preserve the model parameters. The legacy scorer
  requires optimizer fields, so the player uses synthetic zero-filled slots,
  step zero and empty trajectory lists. The play-only boards pin those new
  state hashes. The rated boards and results in the repository stay unchanged.
- The engine builds use the pinned public [mtg-kernel](https://github.com/mtg-kernel/mtg-kernel)
  release histories. Both apply the public name-level hand knowledge rules
  from [#548](https://github.com/mtg-kernel/mtg-kernel/pull/548) and
  [#570](https://github.com/mtg-kernel/mtg-kernel/pull/570) as needed. If a
  previously revealed Island might have been the one played, the opponent
  cannot tell which copy left the hand. Both live and lockstep states opt in.
- The [player payment rule](fast/payment.rs) applies in the live game,
  the synchronized engine and all search simulations. After finding a legal
  payment, the player may substitute an unused single-color land for an
  ordinary dual that can produce that color. Only generic costs can change
  the color paid. The rule checks the whole payment so two single-color
  lands can replace two overlapping duals. A land selected for sacrifice
  can supply mana before it leaves. The rule preserves required colors,
  reserved sources and floating mana spent. It leaves Convoke alone.
  New game exports record `payment_policy` as `preserve_duals_v1`. Earlier
  games keep their original settings. Use the matching version of the ZIP
  for replay. The benchmark engines are unchanged.
- The [London overlay](fast/fast.rs) applies search only to the bot seat. The
  bridge uses fresh randomness and a fixed nine-deck prior, then pairs each
  comparison in the same sampled world. Response windows in a simulation
  are independent of the human's live stops. If a hand ability such as
  ninjutsu could distinguish interchangeable cards during sampling, the
  bot uses its policy for either copy. The player build differs from a
  benchmark or research run. `runtime/bundle.json` records the base commits,
  hand and payment rules, Spellbench revision, model identities and hashes of the shipped files.
- [Manabrew 3.80.0](https://github.com/witchesofthehill/manabrew/tree/2c5829c8da3c857b083347584c14bc92d78241cf)
  runs as a separate application. The launcher verifies the image layer and
  web files on the player's machine, serves the client on loopback, and supplies
  a local table and runtime configuration. See the [interoperability notice](../../python/spellbench/human/manabrew/NOTICE.md)
  for licensing and asset requests.

## Rebuilding the Windows ZIP

Use a clean Spellbench checkout of the release tag, Windows x64, Git, Python
3.11+, rustup, the toolchains pinned in mtg-kernel and the Visual Studio C++
build tools. Start in the Spellbench root. Supply the extracted release's
`runtime\weights` directory for Basilisk 3 and 4. Only the two exact, pinned
inference files are read from that directory. No training checkpoint is needed.

Use an empty directory with room for two release builds. On a shared machine
use the host's normal build reservations. Run the following in PowerShell,
stopping if a command fails.

```powershell
$repo = (Get-Location).Path
$weights = (Resolve-Path 'Basilisk-Windows-x64\runtime\weights').Path
$build = Join-Path $env:TEMP 'spellbench-player-build'
$kernel = Join-Path $build 'classic'
$london = Join-Path $build 'london'
git clone --filter=blob:none --no-checkout https://github.com/mtg-kernel/mtg-kernel.git $kernel
git -C $kernel checkout --detach d11d986d9db790425584512de1757d240a8553ff
git -C $kernel worktree add --detach $london 279c17bd1f78f063e6a27f2c34fc31bbfb9f8fc9
python tools/basilisk/fast/check_fast.py --source $london
python tools/basilisk/fast/install.py $kernel
python tools/basilisk/fast/install.py $london
$env:CARGO_INCREMENTAL = '0'
$env:CARGO_PROFILE_RELEASE_LTO = 'off'
$env:CARGO_PROFILE_RELEASE_CODEGEN_UNITS = '32'
$cargoHome = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $HOME '.cargo' }
$env:CARGO_TARGET_DIR = Join-Path $build 'classic-target'
$env:CARGO_ENCODED_RUSTFLAGS = "--remap-path-prefix=$kernel=mtg-kernel", "--remap-path-prefix=$cargoHome=cargo", "--remap-path-prefix=$build=build" -join [char]31
Set-Location -LiteralPath $kernel
cargo build --release --locked -p mtg-kernel --bin agent_bridge_v1 --bin spellbench_scorer_v1 --bin spellbench_kernel_catalog
$env:CARGO_TARGET_DIR = Join-Path $build 'london-target'
$env:CARGO_ENCODED_RUSTFLAGS = "--remap-path-prefix=$london=mtg-kernel", "--remap-path-prefix=$cargoHome=cargo", "--remap-path-prefix=$build=build" -join [char]31
Set-Location -LiteralPath $london
cargo build --release --locked -p mtg-kernel --bin agent_bridge_v1
Set-Location -LiteralPath $repo
python tools/basilisk/package.py --kernel $kernel --binaries "$build\classic-target\release" --london $london --london-binaries "$build\london-target\release" --inference $weights --cache "$build\downloads" --out "$build\dist"
```

The packager verifies the installed source overlays and public downloads,
including embedded Python and websockets. It copies dependency notices and
generates the catalog. Use the binaries from the builds above. A source
revision alone cannot establish which binaries were supplied.

## Release checks

1. Run the human-session, inference, London adapter and site tests. Build the
   full site with `uv run spellbench site benchmarks site`.
2. In each engine tree, with its own target directory, run
   `cargo test --locked -p mtg-kernel --lib -- mana::tests mana::player_payment issue567 a_named_same_name_departure stage4a::fast:: fast_skips_either_hidden_copy`.
   The Fast and Branching tests are London only.
3. Verify `Basilisk-Windows-x64.zip.sha256`. Extract a fresh copy in a disposable
   folder. Run `python tools/basilisk/smoke.py "path\to\Basilisk-Windows-x64"`
   against that copy. It creates test records using a scripted human seat.
   Check both native seats with the Basilisk 4 bridge, including expired budgets.
   Try Branching during a match. Check both clocks, a concession during a
   search, the next game and the 25-minute receipt in an Eval export.
4. Try the actual launcher in a clean folder at 1100 × 620 and on a larger
   desktop. Start directly from setup. With card images unavailable, check
   the numbered names against **Hand list** and read a card without playing it.
   Play a card using **Hand list** and confirm an attack. Check Practice hints against visible choices and play
   an Eval game without hints. Reload mid-decision, then close and reopen the
   tab within 90 seconds. Verify the same game resumes and accepts a move.
   Rematch with a different deck and check who plays first. Confirm that the
   result and history exports match, Practice stays out and a launcher restart
   preserves the record. Mulligan twice and confirm that you see seven cards
   each time and choose two to bottom only after keeping. In timed matches,
   check both play/draw choices after losing and verify who starts on the
   board and in the receipt. Check the ZIP for machine paths, unrelated files and
   session data. Ship only the untouched player ZIP and checksum.
5. Use the tag and asset names from [the guide](../../python/spellbench/site/play.py).
   Verify the deployed guide and release assets without signing in. Download
   the ZIP in a browser, verify its SHA-256 and use File Explorer’s **Extract
   All**. Check the launcher name and any Windows prompt against the guide
   with the original internet zone marking and Windows protections intact.
