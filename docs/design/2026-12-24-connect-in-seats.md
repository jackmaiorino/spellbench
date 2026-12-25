# Connect-in seats: rate a bot that stays on its author's PC

Status: proposal of 2026-12-24, revised the same day to add practice at any time. Waiting for the maintainer's approval.
Nothing here is built.

## In short

An author runs one command on their own PC. It connects out to a small server we rent, and the bot plays through that
connection. The author opens no port and sends us no code.

- **Practice works at any time, without asking us.** The server itself plays the bot against ours, one game at a time. It
  needs no account, and nothing is published.
- **Rated runs are by request.** The author asks once in a GitHub issue and leaves the command running, and we start the
  run when our PC is free. The engine, the shuffles, the opponents and the rating stay on our PC.

The server is a small machine at Google for about $4 a month, nearly all of it for the public address.

## Why

No private bot has been rated yet. Every outside bot on our boards was run by us from public files. The
[remote seat](../remote-seats.md) we have needs a reachable port, a home-made certificate and a connection that never
drops.

Public bots keep the route MageZero took, a sealed container on our own machine. This route is for bots whose authors
want to keep them private, or that need their author's hardware. We never take results from an author's PC, because
whoever runs a game can see both hands.

Goals:

- Anyone with a protocol v2 bot can try it at any time of day. They need Python 3.11 or later, one file from this
  repository and one command.
- It works from Windows, macOS and Linux behind an ordinary home router.
- A short network cut normally costs only time on the bot's clock.
- Our PC accepts no connection from the internet. It only dials out.
- The board says which bots ran on their author's PC.

It would be a failure if authors could retry until they like their score, if published runs or other bots changed in any
way, or if a stranger could reach our PC.

## What an author does

**To try a bot, at any time:**

```
python remote_seat.py practice -- python my_bot.py
my-bot 1.0.0: 14 games against Basilisk 1
 1/14  Elves  lost
 ...
5 won, 9 lost. Every move was legal. Slowest answer: 1.4 s.
```

**To get a rating:**

1. Makes a seat. The secret stays in a file on their PC, and the command prints a public code:

   ```
   python remote_seat.py new my-bot
   Keep my-bot.seat.json private. Post this code: my-bot 5f3a...c1
   ```

2. Opens an issue with the code, the bot's version and how many games their PC can play at once.
3. Leaves one command running. It keeps trying until the seat is open, and it says when the run is finished:

   ```
   python remote_seat.py connect my-bot.seat.json -- python my_bot.py
   my-bot 1.0.0: connected, waiting for games (up to 8 at once)
   ```

On our side the maintainer okays each new author once, and we open the seat. When our PC is free we play a warm-up of 32
unrated games, as many at once as the rated run may play, and then the rated run. It is made like any other: a reviewed
roster entry, the public commitment, the run on the PC that plays today's rated runs, and the published result. Its 384
games and the timing trials before them take up to about an hour. A 100 ms round trip adds 10 to 20 minutes.

## How it connects

```
            author's PC                     small server                our PC
rated:      bot <-> connector --dials-->    joins the two  <--dials--   relay <-> arena, engine, opponents
                              <========= one encrypted channel =========>
practice:   bot <-> connector --dials-->    arena, engine, opponents
```

- **Connector** (author's PC): new actions of `remote_seat.py`, which stays a single standard-library file. It starts a
  fresh bot process for each game, as `serve` does now.
- **Server**: a small standard-library program that joins two connections for the same seat and then copies bytes. It
  can't read rated games and stores none. A second, separate program on the server plays the practice games.
- **Relay** (our PC): one fresh process per game, started by the arena as the seat's bot, as today. The new form is
  `${SPELLBENCH_REMOTE_SEAT} -m spellbench.remote_seat relay --seat my-bot`.

**Signing in for rated games.** `remote_seat.py` holds the fingerprints of the server's certificate and of our relay's,
and the connector checks both. The seat's secret is 32 random bytes, and the public code is the hash of its hash. The
server is shown the value in between, inside an encrypted connection of its own. Our relay is shown the secret itself,
inside the channel the server can't read, and checks it against the code of the seat it plays. So the posted code opens
nothing, and the server can't pose as the bot. Our relay signs in at the server with a key that stays on our PC.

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
  many places as the author offered, which leaves room for the games lost in one cut. For those few minutes up to twice
  as many bot processes may run.

Our clock keeps running, so a cut gives no extra thinking time. On `pauper-ladder-v3` a decision may take 180 seconds. A
game start is stricter: 120 seconds until the bot's greeting, connecting included, and then 60 for its answer to
`game_start`. A cut of up to a minute is therefore normally harmless, and two minutes is about the limit. Games that
start while the author is away are lost as well.

**Why cuts matter.** With today's remote seat, stopping the author's side for two seconds forfeited two games (checked on
2026-12-24). In run 2026-12-22, losing any three games in a row would have failed the board's
[validity unit](2026-11-15-validity-unit.md), and a failed matchup isn't played again under the same evaluation. The last
three rated runs played 4 to 8 games at once, so one short cut can end an entry.

## Practice

- One session runs at a time: 14 games (seven decks from both seats) or 30 minutes, whichever ends first. Others wait in
  line and see their place. Each address gets one place in the line and three sessions a day.
- The author picks an opponent: the random bot, the heuristic bot, or Basilisk 1 to 3. All of them are public already.
- The arena's own code plays the games, each in its own process, with the rated clocks and the reconnect rules above. The
  result appears only in the author's window. There is no sign-in, because nothing depends on who plays.
- The practice program runs as its own user, with a memory limit, the lowest priority, no way out to the internet and no
  access to the other program's files. A game that hits the limit is dropped, whoever was ahead, and the session goes on.

Measured on 2026-12-24 on a fast desktop: a game takes about 5 seconds of processor time, and all its programs together
use up to about 415 MB of memory. The server has 1 GB and a quarter of a slower processor core, so a game there should
take roughly a minute. One deck, Spy, can need over 900 MB, so practice leaves it out for now.

## Running the server

One command on our PC, signed in with the relay's key, controls the server:

- **It opens and closes seats.** An approved author's code goes to the server and to the folder on our PC. We close the
  seat after the result is published, which drops its connections.
- **It reserves the server for a run**, before the warm-up. From then on no new practice session starts, and the command
  returns when the one in progress has ended. Restarts of the server wait as well. The reservation ends with the run, or
  by itself after four hours.
- **It tells the connector** when the run is finished.

Both programs on the server run as users without rights, and memory is set aside for the one that joins connections. The
server has its own cloud project without a service account, and holds no key to anything else of ours. System updates
install by themselves.

## Rules for rated runs

- **One rated run per author in 30 days**, whatever the bot's name or version. A run counts from its first rated game on,
  also if it fails or the author leaves, and every run is published. So dropping out of a losing run doesn't bring the
  next try any closer.
- **Before the first rated game nothing counts.** A run that stops in its checks or timing trials is committed again. If
  it already left a failed record, the entry gets a new evaluation version first, in a reviewed change.
- **Faults on our side.** If our PC spoils a run, the entry gets a new evaluation version in a reviewed change that names
  the failed run. If the server fails, the run counts as the author's, because anyone can attack a public server, a losing
  author included.
- **One remote bot per run.** A failed run bars every matchup in it, so two authors never share one.
- **Warm-up first.** We commit only after a warm-up on the same day in which every game ended naturally. Right before the
  start the seat must answer a greeting. Until it does, the run waits, and nothing is used up.
- **No stopping.** The operator never stops a run because of its score or because the author's side is quiet. A killed run
  must be revealed, but the code wouldn't refuse a second try, so this is a rule for people.
- **This route only.** Rated entries don't use `serve` with an open port. `serve` stays for trying a bot at home.
- **A visible note.** On the board and the models page a remote bot carries: "Ran on its author's PC. We ran the games but
  can't check what chose its moves."

## Safety

| If this happens | Then |
|---|---|
| Strangers find the server | Rated seats must sign in within 10 seconds. Each address and the server as a whole have limits on connections, speed and daily traffic, which never slow a rated run. Others wait longer for practice. A very large flood can still cut a rated run |
| A practice bot attacks the server | Its answers are data that the arena checks. If it broke out, it would hold the practice program's rights only |
| The server is taken over | The attacker sees addresses, timing and practice games, and can cut rated games, which can fail a run. They can't read or change rated moves, pose as a rated bot or reach our PC |
| A seat file leaks or gets lost | The author posts a new code from the same GitHub account. It replaces the old one under the same seat name, so it isn't a new entry |
| An author cheats | They can choose moves by any means, hence the note. They never receive hidden cards |
| A bot floods us | The relay or the practice program ends the game after an oversized line, or more than 16 lines nobody asked for |

## What changes in Spellbench

| Part | Change |
|---|---|
| `remote_seat.py` | The actions `practice`, `new` and `connect`, the second form of `relay`, and reconnecting |
| New programs | On the server, one that joins connections and one that plays practice games, with the rated engine's source and our bots built for Linux. On our PC, the command that controls the server |
| Launch guard | A run with a remote bot plays at most as many games at once as the author's PC offers. The timing trials (which use their own shuffles) refuse a run if the number of games at once changes a game. A time-limited bot on a busy PC can cause that, so for a remote bot it is recorded, not refused. The same goes for the one-game replay that checks a short run |
| Protocol text (spec 11.7), `docs/remote-seats.md`, Join page | A lost connection is a forfeit only if it isn't restored in time, and how to practice and connect |
| Site | The note above, taken from the bot's command (a board's own record has one flag for all its bots), and the bot's failed runs |

The wire protocol, the engine, the clocks, the validity unit, published runs and all other bots stay as they are.

The relay's command names no file or folder. A ladder refuses a placeholder that isn't a file, and a named file is
hashed into the bot's identity and copied, as happens to the token file today. The relay finds its keys and the public
codes in a fixed folder on our PC.

## Ways we considered

1. **Today's remote seat through an SSH tunnel.** No new code, but more setup for each author, and a cut still loses
   games.
2. **Our own connector and server, with every game started by us.** The first draft of this design. A stranger would have
   to wait for us just to try a bot.
3. **The same, with practice at any time.** Proposed. We have to write and look after a small server.
4. **The full always-on ladder**, as Lichess, the Go server CGOS and the mahjong ladder riichi.dev run it. Best for
   authors, but ratings would have to be committed, played and published without a person. It can grow out of 3.

A public tunnel service in place of the server would mean a listener for strangers on our PC or a second program on the
author's.

## Checks before the first outside author

- First of all, before the rest of practice is built: on the real server, against the most demanding opponent, all 14 games
  finish within 30 minutes and none is dropped for memory. If not, the next machine size costs about $12 a month more, and
  the maintainer decides.
- The Linux engine and the pinned Windows engine play the same games with the built-in bots, move for move.
- Tests cut the connection at every stage: before the greeting, at game start, while the bot thinks, in the middle of a
  large message, after an answer left but before it was confirmed, and at the end. With a bot that always plays the
  same, each game must end with the same digest as without the cut, and no line may reach the bot twice.
- Tests for a wrong secret, certificate, game key and seat name, two connectors with one seat file, two games or two
  seats swapped by the server, floods, and a cut that is too long.
- GitHub's hosted Windows, macOS and Linux machines practice and play through the real server, as three outside authors
  would.
- One unrated 384-game rehearsal passes the validity unit with a 30-second cut every five minutes, on the author's side and
  ours in turn, while someone else waits for practice.
- Every published run still validates unchanged.

## Later

- **A larger server**: all eight decks and several practice games at once, for $12 to $24 a month more.
- **Ratings without us**: automatic entries and choice of opponents, commitments and publishing without a person, and a
  queue.

## Left to the builder

File layout, message framing, retry timing within the limits above, how codes are stored, where the server's address
lives so that it can move, and how the games an author offers cap the run (hosted language models already have such a cap
in `bench/run.py`).
