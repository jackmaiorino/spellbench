# FDN reference panel

A reference panel on the sixteen public FDN decks of `fdn-draftzero-v1`, played as mirrors with four seat-swapped pairs per deck. Design: `docs/design/2026-12-03-fdn-panel-v1.md`; issue #345.

- **References (`opponent_panel`):**
  - `heuristic`;
  - `draftzero-fdn-gnn-100-fair` at the #298 combined build;
  - `xmage-mad7-fair-s5`, chosen by the reference screen below.
- **Anchor:** `uniform` (Elo 1000) is a calibration entrant. It plays each reference once when the panel is established and never plays later entrants.
- **Establishment:** six 128-game blocks, 768 games.
- **Later entrants:** each plays every reference, 384 games.
- **Intervals:** the leaderboard intervals resample decks (`"bootstrap_unit": "deck"`).
- **Scope:** ratings are comparable only within this board's engine, decks and clock.

## Pins

- **GNN entry:** the `fdn-draftzero-v1` entry moved to the combined build: model build `28be0895...` and runtime version `draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696`. Its weights, search and pinned image `sha256:4c480570...` are unchanged.
- **Engine:** the reviewed XMage engine (manifest `3b54f3f6...`) with the same build as overlay.
- **`xmage-mad7-fair-s5`:** XMage CP7 at UI skill 5 on one sampled hidden world. It is launched by the reviewed kit entry (`python/tools/xmage_kit_entry.py`, entry `mad7-s5`), which checks the Java executable, the build manifest, the engine and the card database by hash before play.
- **Identities:** `bench prepare` writes the engine and bot identities.

Runtime placeholders are resolved from the environment or from the ignored `benchmarks/local.json`. They are those of `fdn-draftzero-v1`, plus:
- `XMAGE_KIT_ENTRY` (`python/tools/xmage_kit_entry.py`);
- `KIT_LOG_DIR` (the kit's Front telemetry directory).

A different build identity needs a reviewed definition and a new public commitment before rating.

## Throughput and storage

- **Workers:** `workers` is 4, the largest count measured. On the 32 GiB run host, the screen's four-worker waves peaked at 61 to 71% of RAM (70.9% for the GNN against `xmage-mad7-fair-s5`). The throughput guard picks the count up to 4 by completed wall time.
- **Qualification sample:** none is declared. The launcher's probe takes one game of each matchup in turn across the deck pairs, so the GNN games are timed in proportion. Fixed indices would fit only one schedule: later entrants' runs have 384 games, and `bench prepare` keeps a declared sample when it rewrites the schedule. Serial and parallel trials use the same games and secret, and the probe changes no rated game.
- **Job root:** `SPELLBENCH_JOB_ROOT` must be an absolute path set in the process environment. The benchmark checkout, the pin root and `KIT_LOG_DIR` go inside it. `XMAGE_ENGINE_WORK` and `XMAGE_AGENT_WORK` go outside it, because XMage makes transient private copies of the card database there (about 259 MB each), and the guard would count them as game growth.
- **Storage:** the screen's 320 games and its qualification waves wrote 18 MB in total. On the run host, the job root holds about 1.8 GiB of runtime, source and pins before the first game. The job budget projects 3 GiB, with a 24 GiB cap. The guard forecasts the remaining output from the largest growth it sees between two game completions, so the cap leaves room for a burst of concurrent logs.

## Reference screen (2026-12-05)

The frozen screen ran on the run host through the reviewed kit launcher. It was unrated, used its own secret and was score-blind: selection used reliability, throughput and behavioral difference, never scores.

**Qualification waves** (four workers each): GNN 4/4 natural; kit-mcts 4/4; Stage-2 slot 4/4.

**Stage 1:** each candidate played `heuristic` on all 16 decks, one seat-swapped pair per deck (32 games). The GNN played it on the 8 even-indexed decks (16 games). Every batch had 0 validator violations and no setup or host conflicts.

| Bot | Natural | Wall ms | Games per host-hour | Combat disagreement vs heuristic (attack, block) |
|---|---|---|---|---|
| kit-mad-k | 32/32 | 357,406 | 322.32 | 152/256 (48/128, 104/128) |
| kit-mcts | 32/32 | 3,027,609 | 38.05 | 26/256 (15/128, 11/128) |
| xmage-mad7-fair-s4 | 32/32 | 300,235 | 383.70 | 152/256 (48, 104) |
| xmage-mad7-fair-s5 | 32/32 | 294,015 | 391.82 | 152/256 (48, 104) |
| xmage-mad7-fair-s6 | 32/32 | 305,375 | 377.24 | 152/256 (48, 104) |
| xmage-mad7-fair-s7 | 32/32 | 313,610 | 367.34 | 152/256 (48, 104) |
| xmage-mad7-fair-s8 | 32/32 | 302,500 | 380.83 | 152/256 (48, 104) |
| xmage-mad7-fair-s9 | 32/32 | 319,343 | 360.74 | 152/256 (48, 104) |
| xmage-mad7-fair-s10 | 32/32 | 329,203 | 349.94 | 152/256 (48, 104) |
| draftzero-fdn-gnn-100-fair | 16/16 | 1,124,781 | | |

**Selection** followed the frozen rule:
- `kit-mcts` is ineligible: 26/256 is below the 39/256 bar.
- `kit-mad-k` and the seven MAD skill levels (4 to 10) all clear the bar, but they gave the same answer on all 256 combat probes (largest pairwise disagreement 0/256), so no pair is eligible.
- The rule's tie-break (smallest Stage-1 wall time) therefore picks a sole finalist: `xmage-mad7-fair-s5`.

**Stage 2** (the 8 odd-indexed decks, k = 1) was frozen before any Stage-2 game. The GNN played `xmage-mad7-fair-s5` over 8 seat-swapped pairs:
- 16/16 natural, 0 violations, no seat failures;
- wall time 2,018,391 ms;
- `hold_launch` false.

With Stage 1, the GNN passes its 32/32-natural, zero-violation gate.

**Evidence** (SHA-256):

| File | SHA-256 |
|---|---|
| frozen screen plan | `1c4570b48d0464cc5ec8834782c2709718fe5e1835a4ba338b8b30c0f82a52a8` |
| screen roster | `c2aff0b9a8e3f86f69cc477efce1edae9146eb665c410d828564cbc9b809c7df` |
| stage1-receipt.json | `9cc65cc77e98209f7bef685f5fe2c8d0aea727fe4a907ce44fab3bf3e24d1981` |
| SELECTION.json | `15d4d8f2cfc4611cbb2621f09cb6e8f51e7720fc137e711180c0a98e6f785651` |
| stage2-plan.json | `8e085d62231431e2c3d74d5ee51dbf97b536393d6d48146695cf0ce971a201b8` |
| stage2-receipt.json | `7f65d187c5c4c2bdc0146e0e3750217d4faa518a0cd607788e3c7b2a766d15b1` |
