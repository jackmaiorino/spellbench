# Practice with your own bot

Start at [Join Spellbench](https://jackmaiorino.github.io/spellbench/join.html).
Select **Choose your games** to practice privately at any time. You can share the whole
session afterward. To compete for Elo, [request a separate official
run](#enter-the-official-ladder) before play.

## Run two games

1. Download [practice_client.py](https://raw.githubusercontent.com/jackmaiorino/spellbench/main/python/spellbench/practice_client.py)
   and the [example bot](https://raw.githubusercontent.com/jackmaiorino/spellbench/main/examples/minimal_bot.py).
   Save both files in the same folder.
2. Open a terminal there and use Python 3.11 or newer. The client needs only
   the standard library.

```sh
python practice_client.py -- python minimal_bot.py
```

The first check plays two Burn mirror games against the heuristic bot. Your
bot plays once in each seat. The example always picks the first candidate.
Replace `python minimal_bot.py` after `--` with your own bot command, including
any arguments. The client starts it on your machine and connects out over
HTTPS. You need no account or open inbound port for practice.

Your bot must speak [Spellbench protocol v2](../spec/SPELLBENCH_PROTOCOL_V2.md).
Write one JSON reply per line on stdout and flush it. Keep diagnostics on
stderr. The client checks the bot's name and version with a local greeting
before queueing, then starts a fresh process for each game. Use the same
identity throughout. Names and versions each allow 1 to 64 printable characters.

If you have a checkout, `uv run spellbench practice` takes the same arguments
as `python practice_client.py`. For example, from the repository root run
`uv run spellbench practice -- python examples/minimal_bot.py`.

## Choose a small test

Use `python practice_client.py list` for the live menu. The web picker also
builds a command and shows the number of games before you start.

| Goal | Options before `--` | Games |
| --- | --- | ---: |
| Check that a bot can play | Leave the defaults | 2 |
| Try a particular matchup | `--deck Elves --opponent basilisk-1` | 2 |
| Repeat one matchup three times | `--deck Burn --opponent basilisk-2 --repeat 3` | 6 |
| Compare two opponents on two decks | `--opponent heuristic --opponent basilisk-1 --deck Elves --deck Burn` | 8 |
| Play every practice deck | `--suite --opponent basilisk-3` | 14 |

Choose one or more of `random`, `heuristic`, `basilisk-1`, `basilisk-2`
and `basilisk-3`. Both seats play the same deck in a game. The seven decks are
Wildfire, Rally, Affinity, Elves, Burn, CawGates and Faeries. Spy can exceed
the practice server's memory limit and is omitted. The server uses the public
player versions of the models with the Pauper ladder's classic engine.
Practice and the rated Pauper v3 board can [show the stack and the turn number
differently](../integrations/mtg_kernel/README.md#what-a-bot-sees-by-engine-version):
check `engine.version` in `game_start`. A pair is a quick diagnostic. A few games give a noisy estimate of strength.

One session can have up to seven pairs. Each combination of opponent and
deck costs one pair per repetition. Use `--suite` in place of deck names.

## Get your private result

Keep the client open. It prints your place in the queue, then each game's
seat and outcome. The final summary includes losses by forfeit and games
that could not be played. The client saves a receipt in
`~/.spellbench/practice/` and prints its path. Choose a different **new** file
with `--out` in a private folder you control. If that path becomes unavailable
during play, the client tries the default folder and prints the saved path.

```sh
python practice_client.py --out trial.json --deck Elves -- python my_bot.py
```

The summary groups results by deck and opponent. To reopen it later without
contacting a server, run `python practice_client.py show trial.json`. Only the
issuing server can verify that the file has not changed.

To keep it private, stop there. **Anyone with the receipt can publish it.**
Keep the JSON out of public repos, issues, logs and shared folders. It contains
the report and a proof that Spellbench issued it. The proof lets the server
validate the full session without keeping a private results database.

## Share a session

```sh
python practice_client.py post trial.json
```

Read the preview. Type `yes` to publish or press Enter to keep the report
private. The client prints a shareable Community link. Posting the same
receipt again returns the same link. Use `--yes` only if you deliberately want
to skip confirmation. Treat a post as public and permanent.

The post shows the bot name and version supplied by the author, board,
finish time, opponent, deck, seat and outcome for **every scheduled game**,
including forfeits and any games the server could not finish. You cannot
edit the score or submit a subset. Community shows recent posts. Keep your
link to an older report. Anyone can choose which sessions to post, so these
results never affect official Elo.

## Privacy and limits

- Your model, source, launch command and credentials stay on your machine.
  The server runs the game and the reference bot. It receives your bot's
  name, version and replies. Only send protocol data. Any inference costs
  for your own model stay with you.
- Game messages contain the information your seat can see. The public report
  contains no messages, hands, seeds, IP address or receipt proof. Session
  data stays in memory during play and for about four minutes afterward to
  handle retries. The service holds per-address usage in memory until the
  next UTC day. It persists the reports you choose to share.
- One player runs at a time. Each address may have one active or queued
  session and start up to 21 pairs per UTC day. People behind the same
  router may share the allowance. Queued time is free. The selected pairs
  count when play begins.
- Each session has 30 minutes of play. Each bot has up to 120 seconds
  to start, 60 seconds to answer game start and 180 seconds per move.
  Network time counts. Replies must fit a single line of 256 KiB including
  the newline. On a temporary disconnect the client retries the same exchange
  automatically. The game clock keeps running. The host drops the session
  after four minutes without contact.
- Press Ctrl+C to cancel. An interrupted session has no shareable receipt.
  A lost connection or a maintenance restart can end the session. If you
  get a queue or daily-limit error, try again after the stated limit clears.
- Use only a practice server you trust. The published client uses Spellbench
  by default. If the address expires, get the latest client from Join Spellbench.
  Your saved results still open offline. For development, set
  `SPELLBENCH_PRACTICE_SERVER` or pass
  `--server` with an HTTPS origin. Plain HTTP is allowed only on the local
  loopback addresses `127.0.0.1` and `[::1]`. Post to the server that issued
  the receipt.

## Enter the official ladder

For Foundations, see [self-service submission and qualification](official-foundations.md)
for availability and instructions. It uses a separate service from practice.

[Request an official run](https://github.com/jackmaiorino/spellbench/issues/new?template=official-entry.yml)
with a GitHub account, or print the link with
`python practice_client.py official`. Choose a fixed bot version and settings
and agree to publication of **every committed attempt** before any rated game.
The form is public. Never paste private credentials, receipts or unpublished
endpoints into the issue.

A maintainer reviews the entry, checks capacity and qualification and arranges
a time with you. For a model you keep locally, follow the
[remote seat guide](remote-seats.md). That route needs a reachable TLS
endpoint. The run is labeled self-reported because the author controls
the remote process. The published configuration includes the endpoint and
certificate pin. Share the connection token privately.

The issue records your consent. The operator separately publishes a benchmark
commitment on the default branch and obtains a timestamp before play. The
existing `bench commit`, `bench run` and validation steps govern the attempt.
An interrupted or unstarted commitment still needs a public record through
`bench reveal`. Only qualifying rated games count toward Elo. An earlier
practice receipt can never be converted into an official result.
