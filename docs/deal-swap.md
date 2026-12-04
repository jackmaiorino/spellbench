# Unrated deal-swap replay

In a rated Spellbench run, the two games of a seat-swapped pair always get independent game secrets (`spec/SPELLBENCH_PROTOCOL_V2.md`, section 11.6). Sharing a secret across a rated pair would let a stateful bot that played one game infer hidden cards in the other. Rated pairs keep independent secrets.

After a protocol v2 run finishes, its `manifest.json` reveals `secrets.run_secret`. Anyone can then run an unrated deal-swap replay on selected games from that published run:

```bash
uv run spellbench deal-swap <published-run-dir> --out <out-dir> [--matchup BOT_A,BOT_B] [--games i,j,...] [--workers N] [--same-seats]
```

## What it does

For each selected original game (by default, every game in the ledger, or every game of `--matchup BOT_A,BOT_B`), `spellbench deal-swap`:

1. Verifies that `<published-run-dir>` is a published protocol v2 run whose `run_secret` is revealed and matches its commitment. Runs whose secret is unrevealed, withheld, or mismatched are refused.
2. Starts the run's original engine and bot builds in fresh processes per game, reusing the arena runner, worker pool, validation, and clock handling with the run's recorded decks, rules, limits, and `time_control`.
3. Replays each selected game with its original `game_index` and `game_id` (and therefore the same derived `game_secret`, initial shuffles, seat decks, and starting seat), swapping the two bots between `p0` and `p1`.
4. With `--same-seats`, replays without swapping seats as a determinism self-check and reports how many replays reproduced the original `game_digest`.

### Agent seeds

Agent seeds follow the seat (`agent_seed_policy: "seat_seed"`): each bot receives `run_secret.agent_seed(game_index, seat)` for the seat it sits in during the replay. Everything derived from `(run_secret, game_index, seat)` stays attached to the seat while only the pilots swap. Under `--same-seats`, each bot sits in its original seat and gets its original seed.

## Outputs and counts

All output is written strictly under `--out`, which must not be inside `benchmarks/` and must not overlap the source run directory. Published files are never modified, and no ratings are computed or written.

`--out` receives:

- `replays.jsonl`: one canonical JSON row per selected game, marked as an unrated diagnostic (`schema: "spellbench-deal-swap-row/v1"`, `rated: false`), carrying the original ledger row, the replay ledger row, and their comparison.
- `summary.json`: plain counts overall, per comparison, and per deck (`schema: "spellbench-deal-swap-summary/v1"`, `rated: false`).
- `SUMMARY.md`: a short Markdown table of those counts (totals and per deck).
- `diagnostics.jsonl`: written only if a replayed game emits diagnostics.

For each comparison (named by its two bots), the summary reports plain counts across all selected original games:

- `both_p0`: both games ended naturally and `p0` won both.
- `both_p1`: both games ended naturally and `p1` won both.
- `both_by_bot[<bot>]`: both games ended naturally and that bot won both (once from each seat in swapped mode).
- `split`: both games ended naturally with a winner, without the same seat or the same distinct bot winning both (for example, a non-deterministic flip under `--same-seats` or in self-play).
- `draws`, `forfeits`, `halts`, `truncations`, and `failed_replays`: counted apart from natural decisive comparisons.

## Limits

The shared game secret fixes only the initial randomness (opening hands, initial library order, and starting seat):

- Either pilot can mulligan differently, which reshuffles its library and changes subsequent cards.
- Different lines of play can change later draws through shuffles, scrys, tutors, extra card draw, or game length.
- Pilots can use the starting-seat advantage differently.

The counts are an unrated diagnostic for that specific pair of pilots on those deals. They do not establish playing strength, do not separate luck from skill in general, and never enter Spellbench ratings or published benchmark artifacts.
