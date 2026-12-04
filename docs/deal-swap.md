# Unrated deal-swap replay

In a rated Spellbench run, the two games of a seat-swapped pair always get independent game secrets (`spec/SPELLBENCH_PROTOCOL_V2.md`, section 11.6). Sharing a secret across a rated pair would let a stateful bot that played one game infer hidden cards in the other. Rated pairs keep independent secrets.

After a protocol v2 run finishes, its `manifest.json` reveals `secrets.run_secret`. Anyone can then run an unrated deal-swap replay on selected games from that published run:

```bash
uv run spellbench deal-swap <published-run-dir> --out <out-dir> [--matchup BOT_A,BOT_B] [--games i,j,...] [--workers N] [--same-seats] [--placement TEXT]
```

## What it does

For each selected original game (by default, every game in the ledger, or every game of `--matchup BOT_A,BOT_B`), `spellbench deal-swap`:

1. Verifies that `<published-run-dir>` is a published protocol v2 run with a readable `COMMITMENT.json`, matching manifest file digests (`store.verify_file_digests`), and a revealed `run_secret` that hashes to its commitment. Runs whose secret is unrevealed, withheld, or mismatched, or whose published files fail digest verification, are refused.
2. Refuses runs whose selected games include hosted-model (paid inference) entrants outright, so an unrated replay never spends against hosted inference budgets. Detection checks bot tags containing `llm`, `spellbench.llm*` modules or `spellbench/llm` path segments, `llm_*.py` scripts, `SPELLBENCH_LLM_*` placeholders, and hosted flags (`--run-budget`, `--base-url`, `--api-key-env`, `--provider`, `--credentials`, `--broker-stdio`). An opaque wrapper script that carries none of those markers cannot be detected automatically.
3. Enforces original engine and bot identities before play: the engine's `hello` identity is checked against `manifest.json` (and each replayed row's engine provenance against the original row's), every participating bot's current `bot_id` (including checkpoint SHA-256) is checked against `registry.json` and `matches.jsonl`, and configured `evaluation_engine_identity` and bot `evaluation_identity` file hashes are verified. All launch files are pinned and verified before and after play.
4. Plans the launch through the arena launch guard (`plan_for`: disk reserve check, qualification, and `--placement` for substantial runs) inside an exclusively created `plan/` subdirectory under `--out`, with operator engine-recording environment variables stripped, so planning never writes outside `--out`. Each run plays throwaway qualification probe games before the replay (for example, `--games 0` plays one qualification game plus the replay) and leaves `plan/` in place (nothing is ever deleted). Then starts fresh engine and bot processes per game, reusing the arena runner, worker pool, validation, and clock handling with the run's recorded decks, rules, limits, and `time_control`.
5. Replays each selected game with its original `game_index` and `game_id` (and therefore the same derived `game_secret`, initial shuffles, and seat decks), swapping the two bots between `p0` and `p1`. Under `host_assigned`, the starting seat comes from `rules.starting_seat` rather than from the game secret; under `toss_winner_chooses`, the starting-player toss is derived from the game secret.
6. With `--same-seats`, replays without swapping seats as a determinism self-check and reports how many replays reproduced the original `game_digest`.

### Agent seeds

Agent seeds follow the seat (`agent_seed_policy: "seat_seed"`): each bot receives `run_secret.agent_seed(game_index, seat)` for the seat it sits in during the replay. Everything derived from `(run_secret, game_index, seat)` stays attached to the seat while only the pilots swap. Under `--same-seats`, each bot sits in its original seat and gets its original seed.

## Outputs and counts

Output handling guarantees:

- `--out` must not already exist, must not contain parent-directory (`..`) path components, must not be inside `benchmarks/` (matched case-insensitively, so unrated output stays separate from published benchmark trees), and must not overlap the source run directory. Its parent must already exist as a plain directory with no symbolic link or junction anywhere in its ancestry (unreadable ancestor metadata is refused rather than assumed safe); missing parent directories are not created.
- `spellbench deal-swap` creates `--out` with a single `os.mkdir` call and writes only inside that directory. If `--out` already exists (including from a concurrent invocation), the losing invocation refuses without touching anything and never writes into the winner's directory.
- Deal-swap's own outputs at the top level of `--out` are created exclusively (`"x"`/`"xb"`) and never replaced: streaming writers (`replays.jsonl` and optional `diagnostics.jsonl`) keep their handles open for the run and never reopen an output by name, and summary files (`summary.json`, `SUMMARY.md`) are written directly under their final names with exclusive creation (no temporary file and no `os.replace`). Files under `plan/` are written by the shared bench planner's normal file handling (including appends and temp-file replacement) inside the directory this invocation created and owns, which matters only under the out-of-scope case of another local process writing there.
- Nothing is ever deleted, on success, failure, or interrupt. Published files are never modified, and no ratings are computed or written. Once this invocation owns `--out`, failure or interrupt makes a best-effort attempt to write `INCOMPLETE.json` (exclusive creation) recording the reason and leaves all files in place for the operator. An interrupt after `os.mkdir` succeeds but before ownership enters the guarded block can leave an empty `--out` without `INCOMPLETE.json`, and if creating `INCOMPLETE.json` itself fails, the failure is reported as a warning; a losing invocation never writes a marker into the winner's directory.
- Threat model: concurrent invocations targeting the same `--out` and pre-existing symbolic links or junctions in the output path or its parent ancestry are handled; an active local process that swaps paths or writes into the output tree during the run is out of scope.

`--out` receives:

- `plan/`: launch-guard planning and qualification artifacts written by the shared bench planner inside `--out` and retained after the run.
- `replays.jsonl`: one canonical JSON row per selected game, marked as an unrated diagnostic (`schema: "spellbench-deal-swap-row/v1"`, `rated: false`), carrying the original ledger row, the replay ledger row, and their comparison.
- `summary.json`: plain counts overall, per comparison, and per deck (`schema: "spellbench-deal-swap-summary/v1"`, `rated: false`).
- `SUMMARY.md`: a short Markdown table of those counts (totals and per deck).
- `diagnostics.jsonl`: written only if a replayed game emits diagnostics.
- `INCOMPLETE.json`: best-effort marker written on failure or interrupt once this invocation owns `--out` (`schema: "spellbench-deal-swap-incomplete/v1"`, `rated: false`, `status: "incomplete"`, `reason`).

For each comparison (named by its two bots), the summary reports plain counts across all selected original games:

- `both_p0`: both games ended naturally and `p0` won both.
- `both_p1`: both games ended naturally and `p1` won both.
- `both_by_bot[<bot>]`: both games ended naturally and that bot won both (once from each seat in swapped mode).
- `split`: both games ended naturally with a winner, without the same seat or the same distinct bot winning both (for example, a non-deterministic flip under `--same-seats` or in self-play).
- `draws`, `forfeits`, `halts`, `truncations`, and `failed_replays`: counted apart from natural decisive comparisons.

Under `--same-seats`, seats are not swapped, so one decisive natural game where the same side wins both counts in both a seat column (`both_p0` or `both_p1`) and a bot column (`both_by_bot[<bot>]`); those columns overlap and do not sum to the game count.

## Limits

The shared game secret fixes only the initial randomness (opening hands, initial library order, and the starting-player toss when `starting_player` is `toss_winner_chooses`; under `host_assigned` the starting seat is fixed by `rules.starting_seat`):

- Either pilot can mulligan differently, which reshuffles its library and changes subsequent cards.
- Different lines of play can change later draws through shuffles, scrys, tutors, extra card draw, or game length.
- Pilots can use the starting-seat advantage differently.

The counts are an unrated diagnostic for that specific pair of pilots on those deals. They do not establish playing strength, do not separate luck from skill in general, and never enter Spellbench ratings or published benchmark artifacts.
