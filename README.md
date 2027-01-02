# spellbench

A cross-engine Magic: The Gathering agent protocol and tournament arena.

**Leaderboard:** [jackmaiorino.github.io/spellbench](https://jackmaiorino.github.io/spellbench/) rates
Magic: The Gathering AI bots, with every Elo re-derived from committed match ledgers. The
[mtg-kernel](https://github.com/mtg-kernel/mtg-kernel) rules engine and its reinforcement-learning stack are
developed alongside Spellbench.

**[Software releases and compatibility](docs/releases.md)** · [Weekly changelog and drafts](https://github.com/jackmaiorino/spellbench/actions/workflows/release-notes.yml)

We review stable `spellbench-v` releases on the first Tuesday of each month.
The Windows player, protocol and rated benchmarks have their own versions.

**[Test your own bot](https://jackmaiorino.github.io/spellbench/join.html)** from your machine.
Start with two private games, choose your matchups and decide after play whether to post the
whole session. [Practice instructions](docs/practice.md) include the separate official entry route.
The [Foundations entry guide](docs/official-foundations.md) covers the new outbound client
and how to check whether self-service qualification is available.

**[Play against Basilisk](https://jackmaiorino.github.io/spellbench/play/)** in Manabrew.
The Windows x64 player includes Basilisk 1–4 and Fast search for 3 and 4.
Practice with hints or play unrated Eval games without suggestions and export your history for review.

Independently built rules engines (mtg-kernel, gorge, XMage, Manafold) and
independently built bots meet here: one wire protocol
(`spec/SPELLBENCH_PROTOCOL_V2.md`) and one arena that pairs bots, adjudicates
games, and publishes ratings per format.

The v1 spec stays for reference; committed v1 runs still validate through
the frozen legacy reader.

- `spec/`: the protocol authority. Engine-neutral; intended to become
  community-governed.
- `goldens/`: protocol conformance transcripts.
- `python/spellbench/`: reference implementation of both protocol roles,
  plus the arena (runner, bot registry, ratings, leaderboard).

## Quickstart

Needs Python 3.11+ and uv 0.11.29 or newer.

```
uv sync --extra test
uv run spellbench run examples/quickstart.json
uv run spellbench validate out/quickstart
uv run spellbench leaderboard out/quickstart
```

This plays the builtin bots (`uniform`, `heuristic`, `first`) on a fake
engine from the test suite. `validate` rechecks every digest and re-derives
every rating from the match ledger. A local try reports
`status: complete (unrated)`; a published rating needs the benchmark flow below.

A run refuses to start unless 60 GiB of disk would stay free. For unrated runs
set `SPELLBENCH_DISK_RESERVE_GIB` to a smaller whole number.

## Real engines

Any executable that serves the environment role works. Check it first:
`uv run spellbench conformance engine --format pauper-bo1 --deck Burn -- path/to/engine`.
To play real Foundations decks on XMage at home, against a neural bot if you
have Docker, follow [these steps](benchmarks/fdn-draftzero-v1/LOCAL.md).
For [mtg-kernel](docs/releases.md#check-a-pair), use Spellbench's v2 adapter with
the kernel's `agent_bridge_v1` binary and the catalog built from the same commit.
The XMage bridge and hosted Luna integration have their own build and
verification instructions under `engines/xmage/` and `docs/llm-rated-entry.md`.

## Write a bot

A bot is any program that serves the agent role on stdin/stdout:

```python
from spellbench.bot import serve

def choose(decision):
    for candidate in decision.candidates:
        if candidate.semantic["kind"] == "play_land":
            return candidate.candidate_id
    return decision.candidates[0].candidate_id

raise SystemExit(serve(choose=choose, name="my-bot", version="0.1.0"))
```

For a private check on the hosted Pauper engine, run the example or replace the
command after `--` with your bot. Your program runs on your machine.

```
uv run spellbench practice -- python examples/minimal_bot.py
```

See the [practice guide](docs/practice.md) to choose opponents, share results
or request an official attempt. For an operator-run tournament, the arena starts
only trusted projects' bots directly. Your bot can use a
[remote seat](docs/remote-seats.md#try-it-on-one-machine).

No dependencies are needed: `examples/minimal_bot.py` is a complete bot in
15 lines of standard-library Python. Answers are strict JSON: integers only,
no duplicate keys and at most 64 nesting levels. A float, even in an extra
field, forfeits as `malformed_response`.

## Ratings

Matchups are seat-swapped game pairs. Each game has its own derived secret;
the run commits to its secret before play and reveals it afterwards.
Natural results and
forfeits (timeouts, illegal answers, crashes) are rated; engine halts and
capped games are recorded and excluded. Ratings come from an anchored
Bradley-Terry fit over complete pairs (draws count half, plus one virtual
draw per matchup) with paired-bootstrap 95% intervals, on an Elo scale with
the anchor at 1000.

Those intervals describe the decks played. A `rotating_pool` board with at
least two decks may set `"bootstrap_unit": "deck"` for deck-resampled intervals.
Each replicate draws whole decks with replacement and shares the draw across
matchups. These intervals measure sensitivity to the deck mix within the pool.
Deck slices keep the paired bootstrap.

Exact sign-test p-values use rational num and den fields. When either
component exceeds JSON's safe integer range, both are decimal strings so the
published value remains exact. Smaller values retain integer fields.

## Running tournaments

- Before any game the arena starts the engine and every bot once; a config
  error stops it there.
- `time_control` bounds startup and each decision, and sets a per-game
  clock bank and increment. These are wall-clock limits, so leave CPU headroom.
- `workers` caps parallel games. The launch guard qualifies the engine and
  bots on fixed scheduled inputs; live hosted models can change choices on replay.
  A script that calls `run_tournament` with `workers` above 1 needs an
  `if __name__ == "__main__":` guard.

## Match mode

`python -m spellbench.human.match` plays best-of-three matches between two
players, a bot entry or `human` (the play page). Each player has one bank
(default 1,500,000 ms, no increment) for the whole match, and a decision may
use all of what is left. A bank that reaches 0 is a flag and loses the match.
A match ends at 2 game wins, a flag, or after 3 games (draws and halts use a
game; equal wins then draw the match). Seats alternate every game; match `m`
is a mirror on deck `m` of `--decks` (default: the source's pool), and each
repeat of the decks swaps who starts. Time
between games is off the clock. Results go to `games.jsonl` (each game's row
and both banks) and `matches.json` (per match and totals, including
`flags_total`). Games are unrated and play one at a time.

Bots come verbatim from an arena config (`--config`) or from a benchmark
(`--benchmark` with `--local`); `--decision-log DIR` adds that flag to the
seated subprocess bots. For example, eight matches of a search
entrant against its base policy, from a soak config, with no browser:

```bash
python -m spellbench.human.match --config soak-config.json \
  --players w1-16k-k4,oh2-r2s1-b512 --matches 8 --out runs/ac5b-match
```

## Benchmarks

[Standard metagame v1](benchmarks/standard-metagame-v1/) covers all 65
archetypes in the December 27, 2026 MTGGoldfish snapshot. It uses tournament
Standard main decks, equal archetype weights and hidden opponent lists. The
pool is available for engine checks. Ratings await a compatible engine. The
[historical XMage mirror](benchmarks/standard-mirror-xmage/) keeps its own
decks, games and ratings.

For LLM entries, [reference panels](docs/reference-panels.md) support adding
entrants without replaying compatible earlier evaluations. `bench prepare`
selects missing targets; normal committed, guarded runs play them; `bench compose`
refits saved results into a validated snapshot. The leaderboard labels comparisons
through shared opponents and leaves unplayed head-to-head matchups empty.

A board may name a validity unit (`validity` in `benchmark.json`,
[design note](docs/design/2026-11-15-validity-unit.md)): the share of each
block's scheduled games that must end naturally and sit in complete
seat-swapped pairs, and the share per bot and per ordered deck pairing.
`bench run` writes the verdict and its tables into the run's manifest. A run
that fails stays published in full, is not rated, shows no rating in its own
leaderboard, and is left out of `bench compose` and the site by its own
record. It is never topped up or replaced: its matchups are not prepared,
committed, run or composed again under the same evaluation, and a snapshot
is published only when the results it combines pass the unit together.

A benchmark is a folder under `benchmarks/` with a `benchmark.json`: an
engine, a deck pool, and a roster anchored on the builtin `uniform` bot
(Elo 1000, shown as "random"). Every matchup plays each pool deck in both
seats, and bots never play themselves.

Each bot keeps a fixed `name` (its id in runs and links) and a
`display.label` for the site. mtg-kernel labels are a fantasy creature
family plus a version: a big change to the training recipe starts the next
family alphabetically (Archon, Basilisk, Cockatrice, ...), and each newer
version within a family takes the next number, whatever its rating. Skip
words that clash with pool decks. Codenames stay in `name` and training
details in `description`. Relabelling never changes a rating.

```bash
uv run spellbench bench run benchmarks/<id> --unrated
```

The run plays the whole round robin into
`benchmarks/<id>/runs/<date>[-N]/` and validates it. Machine paths stay out
of the repo: `${NAME}` placeholders in engine
and bot commands resolve from the environment or from the git-ignored
`benchmarks/local.json`, for example
`{"MTG_KERNEL_BRIDGE": "C:/path/to/agent_bridge_v1.exe"}`.
Placeholders have no escape, so a literal `${` in a command or checkpoint
path is an error.

For a rated run, review and merge the definition first. Set
`SPELLBENCH_SECRETS_DIR` outside all worktrees, and set `SPELLBENCH_PIN_ROOT`
and `SPELLBENCH_ARTIFACT_REGISTER` in local values. The guard pins engine and
bot inputs, registers them and preserves a 60 GiB disk reserve. A benchmark
with a `job_storage_budget` also needs an absolute `SPELLBENCH_JOB_ROOT` in
the environment, holding the run worktree and the pin root; `bench commit`
checks it before publishing.

Authors publish commitments through a PR, from their own branch at the
reviewed default branch's tip:

```text
uv run spellbench bench commit benchmarks/<id> --review-branch <your-branch> --placement "main-pc=used: measured fastest; computehost=slower: measured comparison; runpod=not_authorized: no lease authority"
```

The command commits and pushes only `COMMITMENT.json` to that branch, then
keeps the secret privately. Open a PR and wait for its review and merge.
Play is refused while the commitment is only on a side branch. In your own
run worktree at the reviewed commit, record a third-party timestamp link
for the commitment now on the default branch, then run:

```text
uv run spellbench bench run benchmarks/<id> --run <run-name> --proof <timestamp-link>
```

A substantial run compares serial and parallel completed games and needs a
placement note covering both PCs and RunPod. Compatible qualification
evidence is reused; actual timings and rules stay in the manifest. Preserve
qualification rows and private usage records with the run evidence.
Publish the compact validated results through a reviewed PR. `bench reveal`
publishes an aborted commitment, and `bench rerun` compares replayed ledger
rows. Hosted-model replays can differ; an engine replay with recorded
choices verifies a different property.

```bash
uv run spellbench site benchmarks site
```

This validates each benchmark's board run and newer publications, refuses
to build if one fails, and writes the static site: the Hero chart (Elo above random on
the current rated board, which `benchmarks/headline.json` names), a page per benchmark, and the
method. Pending, aborted and withheld commitments stay visible. A complete
unrated v2 run does not replace a rated board run. CI checks that published
runs stay available and that each rated config matches its commitment's
definition. Pages validates and deploys on pushes to the public default branch.

## Trust

Bots run as your user. The protocol never shows them hidden state, but a
hostile bot process could read other processes or files. Run untrusted bots
under a separate low-privilege account or in a container.
The host validates every decision and sees only public observations;
fairness is validator-only. See section 13 of the v2 spec. The Luna child
uses separate confinement while its maintainer-owned host broker performs inference.

## Status

v2: 2-player best-of-one, stdio NDJSON, one decision at a time with
authoritative legal candidates, a neutral board view and live validation.
Read the spec's non-claims before building against it.

Benchmarks: `pauper-kernel` (eight Pauper decks on mtg-kernel) with the
builtin and submitted bots. Its existing board runs remain labelled
protocol v1. `pauper-ladder-v1` is a rated strength ladder on the same
engine and decks: seven reference rungs from uniform to oh2-r2s1-b512, each
playing the rungs nearest it, so a new entrant gets a rating from games
against 3 rungs near its strength. Its b512-argmax rung is within noise of
b512 (+22 Elo, 95% CI [-21, +67], in the unrated pass that sized the
ladder; +10, [-36, +54], in the rated run). `pauper-ladder-v2` plays the same ladder on the infoset adapter, mirrors only; `pauper-ladder-v3` below is the current rated board, and the v2 results stay published as mirror-only records. Evaluation 2.1.0 is v2's latest: engine pin d11d986d9 (mtg-kernel 4fccd3ebc plus mtg-kernel#614, which repairs the paid ninjutsu fault), rated run 2026-11-15, snapshot 2026-11-15. The board's pairing is mirror-only: both seats play the same deck, and every deck is played in both seats (the leaderboard notes' "mirror matchups" means a bot against itself, of which there are none, and is a different thing). The run played 2,304 games (the 15 rung blocks and Basilisk 2 against g115, oh2-r2s1-b512 and its argmax version, 18 blocks of 128), and every game ended naturally. Evaluation 2.0.0 (rated run 2026-11-08, snapshot 2026-11-09, on mtg-kernel 4fccd3ebc) and 2.1.0 ratings are not comparable, and neither are the ratings of `pauper-ladder-v1`. The 2.0.0 runs and snapshots stay published as records; the 5 games of the 2.0.0 run that halted were all the repaired fault (mtg-kernel#612).
The `oh2-r2s1-b512-s4a-16k-k4` placement on 2.0.0 finished at 1473.7 Elo
(95% CI [1411.2, 1543.8]). On 2.1.0 it is pending until its own re-rate, and
that number is not a 2.1.0 rating. On 2.0.0, rung admission
required 1594.3 Elo because no adjacent rung gap exceeded 200 Elo.
[Rated snapshot, evaluation 2.1.0, engine d11d986d9](benchmarks/pauper-ladder-v2/snapshots/2026-11-15/LEADERBOARD.md)
[Rated snapshot, evaluation 2.0.0, engine 4fccd3ebc (record)](benchmarks/pauper-ladder-v2/snapshots/2026-11-09-2/LEADERBOARD.md)

`pauper-ladder-v3` plays the v2 rungs and decks, on the v2 bridge, on every
ordered pairing of the eight decks, where v2 plays mirrors only: each matchup plays
one seat-swapped pair per ordered pairing (64 pairs, 128 games). A v3 rating
is Elo against the reference bots over that fixed set of deck pairings, the
kind of matchup the current models train on. Unequal decks pull scores
toward even, so off-mirror pairings compress the Elo scale (on the earlier
engine the same two models sat 508 and 387 Elo above the anchor on the
mirror ladder and 445 and 343 on the grid, about 0.88 of the gap). The scale is v3's own: never
compare a v3 number with a v2 or grid number. The v2 numbers stay published
as mirror-only records. A v3 run is rated only if it passes the board's
validity unit, and v3 publishes no per-deck bot ratings, since one pair per
deck pairing and matchup is too few to rate a bot's games with one deck; the
snapshot shows win rates by deck and a rating of the decks as description. Its first rated run is 2026-11-15 (snapshot 2026-11-15): 2,304
games (the 15 rung blocks and Basilisk 2 against g115, oh2-r2s1-b512 and its
argmax version, 18 blocks of 128), every game ended naturally, and the run
passed the validity unit on every block, bot and deck pairing. The search
entrant `oh2-r2s1-b512-s4a-16k-k4` was rated by run 2026-11-17: its three
blocks against g115, oh2-r2s1-b512 and its argmax version under evaluation
3.1.0, 384 games, every game ended naturally, validity passed. Snapshot
2026-11-18 fits all 21 blocks together. Not in v3: the
Terror deck and mulligans (a later version). Rated play still asks
graveyard order one card at a time, which training does not ask. Blocks
without the information-set export (`x_kernel_infoset_v1`) are evaluation
3.0.0: before its fix the exporter halted when a token was returned to its
owner's hand (mtg-kernel#713; 18 of 336 Faeries games against the token
decks in an unrated sweep, none without the export), and no bot in those
blocks reads it. The blocks of a bot that needs it, the search entrant, are
evaluation 3.1.0 (the board's `export_blocks`): the same decks, pairings,
clock and validity unit with the export on, on a bridge built with the
exporter fix. A snapshot says which blocks were played under which version.

Run 2026-11-26 rated Basilisk 3 (`fmw120b-q3c-u0165248`) under evaluation
3.0.0 in three blocks against g115, oh2-r2s1-b512 and its argmax version.
All 384 games ended naturally, and the run passed the board's validity unit.
Snapshot 2026-11-26 fits all 24 blocks. Basilisk 3 earned 1619.5 Elo
(95% interval [1561.1, 1681.0]) against the reference bots over every ordered
pairing of the eight decks. MW line, trained with London mulligans and action
windows; this board plays without mulligans or action windows.

Run 2026-12-22 rated [MageZero P1](integrations/magezero) (`magezero-policy`), Will
Wroble's public Pauper network, under evaluation 3.0.0 in three blocks against
c12, gorge-ar8 and g115. All 384 games ended naturally, and the run passed
the board's validity unit. Snapshot 2026-12-22 fits all 27 blocks. MageZero P1
earned 1299.4 Elo (95% interval [1248.2, 1350.6]) against the reference
bots over every ordered pairing of the eight decks. The number is of the
author's whole agent, without search: in 5% of its decisions in an unrated
dry run it had no choice of its own and took a default.

Run 2026-12-23 rated Basilisk 5 (`fmw120b-q3c-d1-l1-u1347680`), Basilisk 3's
line trained further by self-play, under evaluation 3.0.0 in three blocks
against g115, oh2-r2s1-b512 and its argmax version. All 384 games ended
naturally, and the run passed the board's validity unit. Snapshot 2026-12-23
fits all 30 blocks. Basilisk 5 earned 1658.0 Elo (95% interval [1597.7,
1724.7]) against the reference bots over every ordered pairing of the eight
decks. It was entered instead of Basilisk 4, which is not on this board,
because it scored 53.1% in their unrated match of 6,144 games, declared in
advance.

Run 2026-12-23-2 rated Basilisk 5 with search
(`fmw120b-q3c-d1-l1-u1347680-paired-64k`) under evaluation 3.1.0 in three
blocks against g115, oh2-r2s1-b512 and its argmax version. All 384 games
ended naturally, and the run passed the board's validity unit. Snapshot
2026-12-23-2 fits all 33 blocks. Basilisk 5 with search earned 1710.3 Elo
(95% interval [1645.3, 1782.5]) against the reference bots over every
ordered pairing of the eight decks. It is the same network with a short
search of its own, which may replace the move the network drew ([how it
works](integrations/mtg_kernel)). The search starts from the engine's view
of a position, and that view has two limits: some positions have none, and
it names no hand cards that the opponent has revealed.

In [run 2026-12-25](benchmarks/pauper-ladder-v3/runs/2026-12-25/LEADERBOARD.md),
Dama's GORGE-TD92-400P-GEN2 won 106 of 128 games against Archon 3,
100 of 128 against Basilisk 1 and 97 of 128 against Basilisk 1 (argmax).
All 384 games ended naturally and the run passed the board's validity
checks. The rating anchor played no games in this run, so the rating
comes from the combined 36-block snapshot. GORGE earned 1646.8 Elo
(95% interval [1585.6, 1711.0]) under evaluation 3.0.0 with the released
BF16 network and a search budget of 1,024 simulations across eight
worlds. Spellbench records the run as self-reported. Comparisons with
the two Basilisk 5 entries on this board use their shared opponents.

[Latest rated snapshot, evaluations 3.0.0 and 3.1.0](benchmarks/pauper-ladder-v3/snapshots/2026-12-25/LEADERBOARD.md)
[Rated snapshot, evaluations 3.0.0 and 3.1.0](benchmarks/pauper-ladder-v3/snapshots/2026-12-23-2/LEADERBOARD.md)
[Rated snapshot, evaluations 3.0.0 and 3.1.0](benchmarks/pauper-ladder-v3/snapshots/2026-12-23/LEADERBOARD.md)
[Rated snapshot, evaluations 3.0.0 and 3.1.0](benchmarks/pauper-ladder-v3/snapshots/2026-12-22/LEADERBOARD.md)
[Rated snapshot, evaluations 3.0.0 and 3.1.0](benchmarks/pauper-ladder-v3/snapshots/2026-11-26/LEADERBOARD.md)
[Rated snapshot, evaluations 3.0.0 and 3.1.0](benchmarks/pauper-ladder-v3/snapshots/2026-11-18/LEADERBOARD.md)
[Rated snapshot, evaluation 3.0.0, engine d11d986d9](benchmarks/pauper-ladder-v3/snapshots/2026-11-15/LEADERBOARD.md)

`pauper-grid-v1` plays the ladder's rungs on every pairing of the eight
decks, not only mirrors, and adds a deck matchup matrix, deck Elo and each
bot's score by deck; its first rated run is 2026-11-08. It runs the earlier
engine; `pauper-ladder-v3` replaces it for ratings, and its results stay
published as records of that engine. Luna's proposed two-deck XMage benchmark has no rated result
yet; `docs/llm-rated-entry.md` tracks its remaining live checks and publication.
