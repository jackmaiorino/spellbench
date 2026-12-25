# Connect-in seats: rate a bot that stays on its author's PC

Status: proposal of 2026-12-24, waiting for the maintainer's approval. Nothing here is built.

## In short

An author runs one command on their own PC. It connects out to a small server we rent, and the bot plays through that
connection. The games run on our PC, so the engine, the shuffles, the opponents and the rating stay with us. The author
opens no port and sends us no code.

Only the small server is always on. In this first version games run when we start them: a practice session, then the
rated run. Practice at any time is the next step and reuses everything here (see [Later](#later)).

For the maintainer to decide:

1. **The server.** A small machine at Google costs about $4 a month, nearly all of it for the public address.
2. **Practice at any time.** Proposed as the next version. It could be part of this one.

## Why

No private bot has been rated yet. Every outside bot on our boards was run by us from public files. The
[remote seat](../remote-seats.md) we have needs a reachable port, a home-made certificate and a connection that never
drops.

Public bots keep the route MageZero took, a sealed container on our own machine. This route is for bots whose authors
want to keep them private, or that need their author's hardware. We never take results from an author's PC, because
whoever runs a game can see both hands.

Goals:

- An author with a protocol v2 bot needs Python 3.11 or later, one file from this repository and one command.
- It works from Windows, macOS and Linux behind an ordinary home router.
- A short network cut normally costs only time on the bot's clock.
- Our PC accepts no connection from the internet. It only dials out.
- The board says which bots ran on their author's PC.

It would be a failure if authors could retry until they like their score, if published runs or other bots changed in any
way, or if a stranger could reach our PC.

## What an author does

1. Makes a seat. The secret stays in a file on their PC, and the command prints a public code:

   ```
   python remote_seat.py new my-bot
   Keep my-bot.seat.json private. Post this code: my-bot 5f3a...c1
   ```

2. Opens an issue with the code, the bot's version and how many games their PC can play at once. We answer there when
   the seat is open.
3. Leaves one command running:

   ```
   python remote_seat.py connect my-bot.seat.json -- python my_bot.py
   my-bot 1.0.0: connected, waiting for games (up to 8 at once)
   ```

4. Plays a practice session that we start: 32 unrated games against the board's own opponents, as many at once as the
   rated run may play.
5. Keeps the command running during the rated run, at a time we agree on. Its 384 games and the timing trials before
   them take up to about an hour. A 100 ms round trip adds 10 to 20 minutes.

On our side the entry goes like any other: a reviewed roster entry, the public commitment, the run on the PC that plays
today's rated runs, and the published result. The seat closes afterwards.

## How it connects

```
author's PC                    small server                    our PC
bot <-> connector --dials-->  joins the two  <--dials-- relay <-> arena, engine, opponents
              <========== one encrypted channel ==========>
```

- **Connector** (author's PC): the new `connect` action of `remote_seat.py`, which stays a single standard-library file.
  It starts a fresh bot process for each game, as `serve` does now.
- **Server**: a small standard-library program that joins two connections for the same seat and then copies bytes. It
  can't read them and stores no games.
- **Relay** (our PC): one fresh process per game, started by the arena as the seat's bot, as today. The new form is
  `${SPELLBENCH_REMOTE_SEAT} -m spellbench.remote_seat relay --seat my-bot`.

**Signing in.** `remote_seat.py` holds the fingerprints of the server's certificate and of our relay's, and the
connector checks both. The seat's secret is 32 random bytes, and the public code is the hash of its hash. The server is
shown the value in between, inside an encrypted connection of its own. Our relay is shown the secret itself, inside the
channel the server can't read, and checks it against the code of the seat it plays. So the posted code opens nothing,
and the server can't pose as the bot. Our relay signs in at the server with a key that stays on our PC.

**One game.** The relay asks for the seat and is joined to a waiting connector. If no place is free, it waits. It then
hands the connector a public number and a random key for this game, and the connector starts the bot. The protocol lines
flow as today. At the end the relay says so, and the connector frees the place.

**After a cut.**

- Both ends send a heartbeat every 15 seconds and treat 45 seconds of silence as a cut.
- The relay and the bot process stay alive. Both ends dial the server again and ask for the game by its number. They
  check the game's key inside the channel before the new connection replaces the old one.
- Every line has a number. Each end keeps a line until the other confirms it, and drops a line it has already seen, so
  the bot never gets a request twice.
- A cut before the bot's greeting starts over with a fresh bot, because nothing about the game has been sent yet.
- After four minutes without a connection both ends give the game up, and the connector stops that bot. It holds twice as
  many places as the run plays at once, which leaves room for the games lost in one cut.

Our clock keeps running, so a cut gives no extra thinking time. On `pauper-ladder-v3` a decision may take 180 seconds. A
game start is stricter: 120 seconds until the bot's greeting, connecting included, and then 60 for its answer to
`game_start`. A cut of up to a minute is therefore normally harmless, and two minutes is about the limit. Games that
start while the author is away are lost as well.

**Why cuts matter.** With today's remote seat, stopping the author's side for two seconds forfeited two games (checked on
2026-12-24). In run 2026-12-22, losing any three games in a row would have failed the board's
[validity unit](2026-11-15-validity-unit.md), and a failed matchup isn't played again under the same evaluation. The last
three rated runs played 4 to 8 games at once, so one short cut can end an entry.

## Rules for rated runs

- **One rated run per author in 30 days**, whatever the bot's name or version. A run that fails or that the author
  leaves counts too, and every run is published. So dropping out of a losing run doesn't bring the next try any closer.
- **Our own faults don't count.** A run that stops before its first rated game may be committed again. If our server or
  PC spoils a later game and the logs show it, the entry gets a new evaluation version in a reviewed change that names
  the failed run.
- **One remote bot per run.** A failed run bars every matchup in it, so two authors never share one.
- **Practice first.** We commit only after a practice session on the same day in which every game ended naturally. Right
  before the start the seat must answer a greeting. Until it does, the run waits, and nothing is used up.
- **No stopping.** The operator never stops a run because of its score or because the author's side is quiet. A killed run
  must be revealed, but the code wouldn't refuse a second try, so this is a rule for people.
- **This route only.** Rated entries don't use `serve` with an open port. `serve` stays for trying a bot at home.
- **A visible note.** On the board and the models page a remote bot carries: "Ran on its author's PC. We ran the games but
  can't check what chose its moves."

## Safety

| If this happens | Then |
|---|---|
| Strangers find the server | They have 10 seconds to sign in, or they are dropped. Signed-in connections have reserved room, so strangers can't crowd them out |
| Someone with a seat misuses the server | Each seat has a limit on connections, speed and daily traffic |
| The server is taken over | The attacker sees addresses and timing and can cut games, which can fail a run. They can't read or change moves, pose as the bot or reach our PC |
| A seat file leaks or gets lost | The author posts a new code from the same GitHub account. It replaces the old one under the same seat name, so it isn't a new entry |
| An author cheats | They can choose moves by any means, hence the note. They never receive hidden cards |
| A bot floods us | The relay ends the game after an oversized line, or more than 16 lines nobody asked for |

The server runs only this program, as a user without rights. It has its own cloud project without a service account, and
holds no key to anything else of ours. System updates install by themselves, but restarts wait until no run is planned. A
seat closes after its rated run or after 30 days without use, and closing it drops its connections.

## What changes in Spellbench

| Part | Change |
|---|---|
| `remote_seat.py` | The actions `new` and `connect`, the second form of `relay`, and reconnecting |
| New program | The server |
| Launch guard | A run with a remote bot plays at most as many games at once as the author's PC offers. The timing trials (which use their own shuffles) refuse a run if the number of games at once changes a game. A time-limited bot on a busy PC can cause that, so for a remote bot it is recorded, not refused. The same goes for the one-game replay that checks a short run |
| Protocol text (spec 11.7), `docs/remote-seats.md`, Join page | A lost connection is a forfeit only if it isn't restored in time, and how to connect |
| Site | The note above, taken from the bot's command (a board's own record has one flag for all its bots), and the bot's failed runs |

The wire protocol, the engine, the clocks, the validity unit, published runs and all other bots stay as they are.

The relay's command names no file or folder. A ladder refuses a placeholder that isn't a file, and a named file is
hashed into the bot's identity and copied, as happens to the token file today. The relay finds its keys and the public
codes in a fixed folder on our PC.

## Ways we considered

1. **Today's remote seat through an SSH tunnel.** No new code, but more setup for each author, and a cut still loses
   games.
2. **Our own connector and server, with runs we start.** Proposed. Easy for authors, and short cuts are survivable. We
   have to write and look after a small server.
3. **The full always-on ladder**, as Lichess, the Go server CGOS and the mahjong ladder riichi.dev run it. Best for
   authors, but it needs a service that runs day and night. No outside author has applied yet, so it can grow out of 2.

A public tunnel service in place of the server would mean a listener for strangers on our PC or a second program on the
author's.

## Checks before the first outside author

- Tests cut the connection at every stage: before the greeting, at game start, while the bot thinks, in the middle of a
  large message, after an answer left but before it was confirmed, and at the end. With a bot that always plays the
  same, each game must end with the same digest as without the cut, and no line may reach the bot twice.
- Tests for a wrong secret, certificate, game key and seat name, two connectors with one seat file, two games or two
  seats swapped by the server, floods, and a cut that is too long.
- GitHub's hosted Windows, macOS and Linux machines play through the real server, as three outside authors would.
- One unrated 384-game rehearsal with a cut every few minutes passes the validity unit.
- Every published run still validates unchanged.

## Later

- **Practice at any time.** A program on one of our PCs notices a connected bot, plays a few unrated games against an
  opponent the author picks, and shows the result. It needs a fixed share of cores, a daily limit per author and a
  results page.
- **Ratings without us.** Also sign-up, automatic entries and choice of opponents, commitments and publishing without a
  person, and a queue.

## Left to the builder

File layout, message framing, retry timing within the limits above, how codes are stored, where the server's address
lives so that it can move, and how the games an author offers cap the run (hosted language models already have such a cap
in `bench/run.py`).
