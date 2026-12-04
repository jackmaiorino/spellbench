# FDN reference panel v1: behavioral probe and frozen screen parameters (2026-12-04)

Status: revised after independent research review (GPT-6.2 Astra, PR #358) before any screen game runs. Issue #345;
companion to `docs/design/2026-12-03-fdn-panel-v1.md`.

`docs/design/2026-12-03-fdn-panel-v1.md` requires six concrete screen parameters to be frozen before any screen game:
the host-hour cost ceiling per 128-game block, the non-forced combat probe set, the behavioral metric and its minimum
difference, a deterministic tie-break ordering both tied candidates and tied pairs, the near-tie rule if the GNN
supplies the throughput ceiling, and the Stage-1/Stage-2 8-deck split of the GNN's pairs. Selection must not depend on
scores against `heuristic`.

This note proposes each parameter with its code and statistical justification so an independent reviewer can confirm or
revise it.

## Summary of proposed frozen values

| Parameter | Proposed frozen value |
|---|---|
| Probe source games (separate from 320-game screen) | Unrated builtin-only mirrors on the panel engine (`3b54f3f6` + overlay `28be0895`) and 16 FDN decks under a frozen, independent `probe_secret` (`uniform` seed `11`): 8 games/deck initially (3 pairs `heuristic` vs `uniform` + 1 pair `heuristic` vs `heuristic`; 128 games, `game_index = d * 8 + p * 2 + s`), plus up to `Q_max = 8` overflow `heuristic` vs `uniform` pairs/deck (`game_index = 128 + q * 32 + d * 2 + s`); exhaust `Q_max` -> stop with incomplete corpus; freeze corpus SHA-256 before any candidate query or screen game |
| Probe unit and eligibility | Whole combat declaration group (`declare_attack` or `declare_block`) from a natural, violation-free recorded game, with **two distinct witnessed legal final pair sets** (`S_0 != S_1`) |
| Deduplication and clustering cap | Board-feature projection deduplication per deck plus a cap of at most 1 probe group per `(recorded_game, seat)` (at most 2 per recorded game), picking the lower-median eligible unseen group (`floor((L - 1) / 2)`), alternating preferred attacking seat by seat-swapped pair (`pair_index % 2`) |
| Probe set size | `N = 256` combat groups: exactly 16 per deck (8 `declare_attack` + 8 `declare_block` per deck) |
| Query protocol | One isolated fresh `EngineServer` and fresh candidate per `(candidate, probe_group)`; validate and hash every original engine decision through group entry (halt/invalidate on the first prefix or group-entry hash mismatch); feed the candidate a separate singleton copy of earlier own-seat decisions while advancing the engine only with original recorded selections; live-step all substeps of `G` under identical `agent_seed` and fixed probe clock (`bank_ms = 3,600,000`, `max_decision_ms = 600,000`); capture `Front`'s per-session decision log before cleanup |
| Combat answer equality & scoring | Canonical unordered set equality of non-null `(attacker_id, tagged_defender)` pairs (attack) or `(blocker_id, attacker_id)` pairs (block); score every validated substep's actual `semantic`; report wire `wrapper`/`cap` tag counts and Front-log watchdog counts (`deadline_interrupt`, `runner_killed`, etc.) separately |
| Behavioral metric `d(x, y)` | Equal-weight 16-deck mean of group disagreement `I(x, y; G) in {0, 1}`, identically `m(x, y) / 256` using exact integer count `m` |
| Minimum behavioral difference `delta_min` | Practical threshold `0.15`, evaluated by exact integer `m >= 39` of `256` groups (`39 / 256 = 0.1523`) |
| Candidate tie-break (score-blind strict total order) | (1) Higher measured throughput `R_wall` (smaller 32-game Stage-1 batch `wall_ms`), (2) larger `m(c, heuristic)` (when not already primary), (3) lexicographically smaller canonical bot `name` (ASCII code-point order) |
| Pair tie-break (score-blind strict total order) | (1) Lower combined marginal cost `128/R_wall(a) + 128/R_wall(b)` (smaller `wall_ms(a) + wall_ms(b)`), (2) larger `min(m(a, heuristic), m(b, heuristic))` then larger `max(...)`, (3) lexicographically smaller canonical pair `(min_ascii(a, b), max_ascii(a, b))` |
| Throughput gate (primary) | Explicit host-hour ceiling `H_max = 8.0` host-hours per 128-game block, stated as `R_wall >= 16.0` completed games/host-hour (`wall_ms <= 7,200,000 ms` for the contiguous 32-game Stage-1 batch in fixed deck/slot order, timed post-preflight through durable ledger flush) on `computehost` (16 CPUs, 32 GiB RAM, idle of other reservations, `per_game_cores = 3`, `W = 4` workers) |
| Near-tie rule (only if GNN-relative gate chosen before play) | On matched contiguous 16-game Stage-1 8-deck halves at the same host, allocation and `W = 4`: pass iff `10 * T_candidate^(16) <= 11 * T_GNN^(16)` (no extra retest games) |
| Stage-1 / Stage-2 8-deck split | Fixed by `deck_pool` index (`0..15`): Stage 1 = even indices `{0, 2, 4, 6, 8, 10, 12, 14}`; Stage 2 = odd indices `{1, 3, 5, 7, 9, 11, 13, 15}` (all 8 odd pairs for a sole finalist at `k = 1`, or against `heuristic` at `k = 0`; any Stage-2 non-natural ending or violation holds launch) |
| Stage-2 4-deck sub-split (`k = 2`) | Fixed by `deck_pool` index mod 4: Slot-1 finalist = `{1, 5, 9, 13}`; Slot-2 finalist = `{3, 7, 11, 15}` |

## 1. Probe positions

### Source games, frozen indexing and overflow limit

Probe positions are extracted from unrated mirror games played on the exact panel engine (`3b54f3f6` with overlay
`28be0895`), the 16 FDN decks of `fdn-panel-v1`, and the panel rules and clock, using **builtin bots only**
(`heuristic` and `uniform`, version `2.0.0`, `uniform` seed `11`) under a frozen `probe_secret` independent of both
the screen secret and the later rated secret. The `probe_secret` is frozen in the probe plan before any source game
runs and published in the unrated probe manifest so any reviewer can reproduce every probe position from the pinned
engine.

**Accounting separation**: The builtin probe-corpus games (128 initial games plus any overflow games below) are
pre-screen corpus construction games accounted separately from the 320-game screen budget of
`docs/design/2026-12-03-fdn-panel-v1.md`. The completed probe corpus (`PROBE-SET.json`, all pinned transcripts, and its
SHA-256 manifest digest) is frozen before any candidate probe query or screen game runs.

**Initial schedule (3+1 pair mix, 128 games)**: Each deck `d in {0, ..., 15}` (in `deck_pool` order) plays 4 initial
seat-swapped pairs (`p in {0, 1, 2, 3}`, `s in {0, 1}`):

- Pairs `p = 0, 1, 2`: `heuristic` vs `uniform` (`s = 0`: `p0 = heuristic, p1 = uniform`; `s = 1`: `p0 = uniform,
  p1 = heuristic`).
- Pair `p = 3`: `heuristic` vs `heuristic` (`s = 0, 1`: `p0 = heuristic, p1 = heuristic`, independent shuffles from
  distinct `game_index` values).

Why this 3+1 mix: `heuristic` vs `heuristic` reliably builds populated creature boards on curve (freshly cast creatures
are summoning-sick on their controller's turn and stay untapped to block on the opponent's turn), while `heuristic` vs
`uniform` adds boards where the defending side leaves older creatures untapped and occasionally blocks and trades. On
`fdn-draftzero-v1` run `2026-10-29-2`, all 128 `heuristic` vs `uniform` games ended naturally with zero forfeits, halts
or truncations (mean 476.2 decisions per game). Builtin XMage games complete in roughly 15 to 30 s serially, so 128
games take under 15 minutes at 4 workers.

**Frozen mapping to globally unique `game_index` values and overflow stop rule**:

- Initial 128 games (`d in 0..15`, `p in 0..3`, `s in 0..1`):
  `game_index = d * 8 + p * 2 + s` (bijection onto `0..127`).
- Overflow `heuristic` vs `uniform` pairs (`q in 0..Q_max - 1`, `d in 0..15`, `s in 0..1`, with `s = 0`: `p0 =
  heuristic, p1 = uniform`, `s = 1`: `p0 = uniform, p1 = heuristic`):
  `game_index = 128 + q * 32 + d * 2 + s` (strictly injective across `(d, q, s)` and disjoint from `0..127`, with
  effective pair index `4 + q` for seat-preference alternation below).
- **Overflow limit**: freeze `Q_max = 8` overflow pairs (16 extra games) per deck (at most 256 overflow games across
  all 16 decks, or 384 source games total). Only decks that still have fewer than 8 `declare_attack` or fewer than 8
  `declare_block` groups play overflow pairs, incrementing `q = 0, 1, ...` up to `Q_max - 1`. If any deck exhausts
  `Q_max = 8` without filling both quotas, **stop and report an incomplete probe corpus**; do not relax quotas, reuse
  games, or proceed to candidate queries or screen games.

### Eligibility: two distinct witnessed legal final pair sets

In Spellbench v2 (`engines/xmage/overlay/src/main/java/mage/player/spellbench/decide/SeatPlayer.java`, `declare()`),
every combat declaration is posed as a fixed decision group (`group.group_id`, `substep_index = 0..n-1`,
`substep_count = n`): one substep per eligible attacking creature (`declare_attack`), or one substep per blocking slot
(`declare_block`, with `blocks[i] >= 2` slots when a creature can block additional attackers). Both kit bots
(`Front.combat`) and neural bots (`CombatPlan`) plan the entire combat group at `substep_index = 0` as a coupled
assignment. The unit of the behavioral probe is therefore the **complete combat declaration group**, not an individual
substep.

A combat group `G` from a natural, violation-free recorded game is eligible only if there is **concrete evidence of at
least two distinct legal final pair sets `S_0 != S_1`** (defined in Section 3):

- **Why `max(len(candidates)) >= 2` alone is insufficient**:
  1. On a multi-block creature (`blocks[i] >= 2`), two offered choices at substep `i` can encode two orders of the
     same unordered multi-block assignment (for example, `(B -> A1, B -> A2)` and `(B -> A2, B -> A1)` both produce
     the same final set `{(B, A1), (B, A2)}`, so a requirement forcing `B` to block both `A1` and `A2` would offer two
     candidates at slot 0 yet admit only one final pair set).
  2. `CombatOracle.completable` (`engines/xmage/overlay/src/main/java/mage/player/spellbench/decide/CombatOracle.java:149`)
     caps its search at `LEAF_BUDGET = 3000` leaves and can omit a legal completion once that budget is exhausted. A
     singleton offer therefore does not prove mathematical uniqueness of the legal declaration; it only means the
     oracle did not witness a second completion within its budget.
- **Sufficient witness rule**: Two distinct engine-accepted final pair sets `S_0 != S_1` suffice for eligibility, where
  `S_0` is the recorded game's validated final pair set for `G`, and `S_1 != S_0` is witnessed in either of two ways:
  1. **Single-slot witness**: some substep `i` of `G` has `len(candidates) >= 2` AND the creature `u` of substep `i`
     appears in **only one** substep of `G` (always true for `declare_attack`, and true for every standard 1-block
     creature in `declare_block`). Because `CombatOracle.completable` only offers candidates with an engine-accepted
     completion, any alternative offered choice for single-slot creature `u` necessarily completes to an engine-accepted
     final pair set differing on `u`'s assignment, witnessing `S_1 != S_0`.
  2. **Explicit completion witness (multi-slot blockers)**: if every substep with `len(candidates) >= 2` belongs to a
     creature appearing in two or more substeps of `G`, let `i` be the smallest substep index of `G` with
     `len(candidates) >= 2`. During `record`, replay the engine prefix through substep `i - 1` using the recorded
     selections, choose at substep `i` the **lowest `candidate_id`** among offered candidates that differs from the
     recorded choice at substep `i`, and for each remaining substep `j > i` prefer offered candidates that do not add a
     pair in `S_0` (that is, a non-null pair not in `S_0` or a declining `null` candidate), breaking ties by **lowest
     `candidate_id`** (or, if every offered candidate adds a pair in `S_0`, choose the **lowest `candidate_id`**
     offered at substep `j`). Check that this single prescribed completion is engine-accepted and yields a final pair
     set `S_1 != S_0`; if not, **exclude the group** as unwitnessed/ineligible (no further backtracking or search).

No subjective board-complexity filter (such as "must have blockers present") is added, avoiding bias toward or against
particular strategies. Equal representation of attacking and blocking is enforced structurally by splitting each deck's
quota 50/50 between `declare_attack` and `declare_block` groups.

### Deduplication, board-feature projection and balanced seat traversal

Three deterministic, candidate-free rules govern position selection per deck `d`:

1. **Board-feature projection key**: At `substep_index = 0`, compute a coarse **board-feature projection** key
   stripping transient identifiers (`game_id`, `object_id`, `seat_step`, `group_id`, `request_id`, `clock`) and
   retaining `(deck_id, combat_kind, acting_seat == active_seat, viewer_life, opponent_life,
   sorted_viewer_battlefield, sorted_opponent_battlefield, sorted_viewer_hand_names, opponent_hand_count)`, where each
   permanent retains `(card_name, tapped, summoning_sick, attacking, power, toughness, sorted_keywords,
   sorted_counters, damage, token)`. Because this projection intentionally omits attachment targets, graveyards, exile,
   and mana/library details, distinct game positions can share a projection key; it serves as a coarse diversity filter
   rather than exact state equality. Any group whose projection key already entered deck `d`'s probe set is skipped.
2. **Per-seat game cap and lower-median selection**: Take **at most one probe group per `(recorded_game, seat)`** (at
   most two per recorded game: one from `p0`, one from `p1`). Within a given `(game, seat)` and target kind `K`,
   collect all eligible unseen groups of kind `K` in turn order (`L` groups); if `L >= 1`, select the **lower-median**
   group at index `floor((L - 1) / 2)`, balancing early- and mid/late-game combat without cherry-picking.
3. **Frozen seat traversal, alternating attacking seat and quota fallback**:
   - Process deck `d`'s recorded games in increasing `game_index` order (`p = 0, 1, 2, 3`, then overflow `q = 0..Q_max
     - 1`, with `pair_slot = 0` before `pair_slot = 1` in each pair). Let `pair_ord = p` for initial pairs (`0..3`) and
     `pair_ord = 4 + q` for overflow pairs.
   - **Alternate the preferred attacking seat by seat-swapped pair** so both seat (`p0` vs `p1`) and source bot
     (`heuristic` vs `uniform`) are balanced (always traversing `p0`-then-`p1` with `p0` attacking would systematically
     favor `p0` for attacks):
     - On **even `pair_ord`** (`0, 2, 4, ...`): visit `p0` first with preferred kind `declare_attack`, then `p1` with
       preferred kind `declare_block` (across `pair_slot = 0` and `1` of a `heuristic` vs `uniform` pair, each bot gets
       1 preferred attack and 1 preferred block).
     - On **odd `pair_ord`** (`1, 3, 5, ...`): visit `p1` first with preferred kind `declare_attack`, then `p0` with
       preferred kind `declare_block` (again 1 preferred attack and 1 preferred block per bot across the pair, while
       balancing `p0` vs `p1` across even and odd pairs).
   - **Quota fallback**: For each visited `(game, seat)` with preferred kind `K_pref` and alternate kind `K_alt`:
     1. If `quota[K_pref] < 8` and `(game, seat)` has at least one eligible unseen group of kind `K_pref`, take its
        lower-median group, record its projection key in `seen[d]`, and increment `quota[K_pref]`.
     2. Otherwise, if `quota[K_alt] < 8` and `(game, seat)` has at least one eligible unseen group of kind `K_alt`, take
        its lower-median group, record its projection key in `seen[d]`, and increment `quota[K_alt]`.
     3. Otherwise take no group from `(game, seat)`.
   - Stop for deck `d` as soon as `quota[declare_attack] == 8` and `quota[declare_block] == 8`.

### Sample size and precision

Proposed total size: **`N = 256` combat groups** (16 per deck: 8 `declare_attack` + 8 `declare_block` per deck).

The 1-per-`(game, seat)` cap removes same-seat within-game repeats, but **does not establish `DEFF <= 2`** (shared-game
correlation between `p0` and `p1` and deck-level effects across the 16 decks can produce a larger or smaller design
effect depending on the pair of policies). The table below gives exact binomial standard errors under independence
(`DEFF = 1.0`) alongside **illustrative** sensitivity values under assumed design effects `DEFF = 1.5` and `DEFF = 2.0`:

| `N` (per deck) | `SE` at `p = 0.50` (`DEFF = 1.0` / illus. `1.5` / `2.0`) | 95% half-width at `p = 0.50` (`DEFF = 1.0` / illus. `1.5`) | `SE` at `p = 0.15` (`DEFF = 1.0` / illus. `1.5` / `2.0`) |
|---:|---|---|---|
| 128 (8) | `0.0442 / 0.0541 / 0.0625` | `+/- 0.087 / +/- 0.106` | `0.0316 / 0.0387 / 0.0446` |
| 192 (12) | `0.0361 / 0.0442 / 0.0510` | `+/- 0.071 / +/- 0.087` | `0.0258 / 0.0316 / 0.0364` |
| **256 (16)** | **`0.0312 / 0.0383 / 0.0442`** | **`+/- 0.061 / +/- 0.075`** | **`0.0223 / 0.0273 / 0.0316`** |
| 384 (24) | `0.0255 / 0.0312 / 0.0361` | `+/- 0.050 / +/- 0.061` | `0.0182 / 0.0223 / 0.0258` |

At `N = 256`, independent worst-case SE is 3.1 percentage points (illustrative 3.8 to 4.4 pp at `DEFF = 1.5` to `2.0`),
and empirical deck-clustered uncertainty will be reported via a 16-deck block-bootstrap 95% CI in the screen evidence
table. Going from 256 to 384 increases probe runtime by 50% for only 0.6 pp of iid SE reduction at `p = 0.50`.

## 2. Querying candidates under identical observations, history and fixed seeds

### Code audit of kit per-game state and existing replay support

Existing recorded-replay infrastructure covers engine determinism, not policy probing:

- `python/spellbench/arena/recorded_replay.py` (`check_exchanges`, `materialize`, `replay_record`) proves that the
  engine replays every recorded response identically given recorded selections (`model_requests: 0`), without querying
  any policy.
- `python/tools/xmage_neural_game_check.py` and `python/tests/test_xmage_neural_recorded_replay.py` provide
  `CapturePeer` (canonical NDJSON engine transcripts) and `RecordedDriver` (replays saved selections while checking all
  public fields except `clock.remaining_ms`).

Inspecting the kit implementation (`Front.java`, `Runner.java`, `Sampler.java`, `Seeds.java`, `VisibleNames.java`,
`PlanBook.java`, `FrontCheck.java`, `RecoveryCheck.java`) shows every piece of per-game state the nine MAD/MCTS
candidates keep:

1. **Identity and seeds (`Front.java:250-254`, `Seeds.java:34-45`)**: `gameKey` is derived once from `game_start.agent_seed`.
   Every world seed is a pure function `HMAC-SHA256(gameKey, "world:" + seat_step + ":" + k)` with no cumulative RNG
   consumption across earlier decisions. `Runner` keeps only `gameStart` and `idSeed`, with zero mutable state between
   `decide` calls (`Runner.java:39-42, 261-315`).
2. **Hidden-zone sampling (`Sampler.java:141-350`)**: `Sampler.sample(gameStart, obs, rng)` reads only `gameStart` and
   the current observation (`obs.players`, `obs.stack`, `obs.known`). There is no cross-decision hidden-list belief
   state in the kit (and `fdn-panel-v1` uses `opponent_decklist: "visible"`).
3. **Visible-name history (`Front.java:388`, `VisibleNames.java`, `RecoveryCheck.java`)**: `Front.choose` calls
   `VisibleNames.observe(obs, cardOrigins)` on every `choose` request before any dispatch, remembering the first
   observed name of each `object_id` and sending changed names in `x_history.card_origins` (`Front.java:806-809`). This
   matters on the FDN pool: `FDN_top_05840_UGpR` contains `Witness Protection`, which renames a creature to
   `"Legitimate Businessperson"`. As `RecoveryCheck.java` verifies, skipping earlier observations leaves `cardOrigins`
   empty and prevents `WorldBuilder.restoreVisibleNames` from restoring the original card, turning the world
   unsupported and forcing a fallback (`FrontCheck.skippedCombat`).
4. **Plans, anchors, dialogs, activations and combat-damage step (`Front.java:73-101, 509-526, 626-748`)**:
   - `plans` (`PlanBook`) is closed on every priority decision (`Front.java:683`), and combat declarations only occur
     after both players pass priority with an empty stack, so `plans.active` is always `null` at combat.
   - `anchors` and `dialogs` are used only by `continuation` on stack resolutions and are never read by `Front.combat`
     (`Front.java:1046-1127`).
   - `groupPlan` is keyed by `group_id` (`Front.java:1048`) and recomputed whenever a new `group_id` arrives.
   - `lastCombatDamageTurn` / `combatDamageSeen` are used only in `phase_step == "combat_damage"`.
   - `ownActivations` tracks planeswalker loyalty activations via `recordAnswer` and `confirmActivations` (and the 16
     FDN decks contain zero planeswalkers).
5. **The single-candidate fast path (`Front.java:699-701`)**: In `Front.decide`, `if (cands.size() == 1) return new
   Answer(0, "bot", "single");` runs **after** `VisibleNames.observe`, `dropStaleAnchors`, `trackCombatDamage`,
   `confirmActivations`, and priority `plans.close()/closeDialog()/saveAnchor()`, and **before** any `Runner` IPC or
   search; `Front.choose` then calls `recordAnswer(d, a)` with that single candidate.

### Why static message replay fails on coupled combat groups

Inspecting `SeatPlayer.java:2481-2564, 2594-2623` and `CombatOracle.java:105-175` reveals a subtle protocol constraint:

- During `declare(...)`, XMage holds `UUID[] decl` in memory and applies `declareAttacker` / `declareBlocker` only
  after all `n` substeps complete, so `observation` itself is unchanged across substeps `0..n-1`.
- **However**, `CombatOracle.completable(decl, i)` dynamically filters the **offered candidates** at substep `i > 0`
  based on earlier picks `decl[0..i-1]`. For example, against an attacker with Menace (present in the FDN pool, e.g.
  `Sire of Seven Deaths`) and two blockers `B0, B1`, if the recorded `heuristic` chose `B0 -> null`, the recorded
  substep 1 omits that attacker from `B1`'s offered candidates. If a candidate bot wants to double-block (`B0 -> A`,
  `B1 -> A`), feeding it the static recorded substep 1 causes `Front.combat` to hit `combat_pair_not_offered` and fall
  back. The same coupling occurs for multi-block slots (`blocks[i] >= 2`) and attack/block requirements.

### Exact querying protocol (one isolated run per candidate and group; zero kit edits)

Exact querying of all nine MAD/MCTS candidates (and `heuristic`) is feasible with **zero modifications to the kit or
bots**, by running **one isolated fresh `(EngineServer, candidate)` pair per `(candidate, probe_group)`**:

1. **Parallel start**: Spawn one fresh panel `EngineServer` and one fresh candidate process (through the reviewed kit
   launcher, or `BuiltinDriver` for `heuristic`) concurrently, so the ~12 s engine boot overlaps the ~15 to 18 s kit
   runner boot.
2. **Identical initialization**: Send the recorded game's exact `reset` (from `probe_secret`) to `EngineServer`, and the
   exact `game_start` payload (same `game_id`, `seat`, decks, rules, engine profile, time control, and that seat's
   fixed `agent_seed` derived from `probe_secret`) to candidate `c`.
3. **Validated engine prefix replay with synthetic singleton history for the candidate (steps before `group_id`)**:
   - Step `EngineServer` from `reset` up to and including the **group entry** (`substep_index = 0` of `group_id`).
   - Validate **every original engine decision** (including the group entry decision) through `LiveValidator` and check
     its canonical SHA-256 hash against the pinned recorded transcript.
   - Advance `EngineServer` **only with the recorded original selection** (`candidate_id` and `semantic_echo` from the
     recorded full decision).
   - For each earlier decision of the probed `seat` before `group_id`, construct a **separate synthetic singleton copy**
     of that decision (`candidates` reduced to the single recorded chosen candidate renumbered to `candidate_id = 0`,
     preserving `semantic` and `display_text`) and send that singleton copy to candidate `c` with the fixed probe clock.
     Do **not** pass the singleton copy through `LiveValidator` or back to `EngineServer` (a singleton non-pass
     priority decision omits the mandatory `pass` candidate and would violate `LiveValidator`, whereas the pinned
     `Front` consumes this synthetic history without any policy edit, updating `VisibleNames` and `ownActivations`
     identically to live play while hitting its `cands.size() == 1` fast path in < 0.1 ms with zero runner calls).
4. **Live combat group query (substeps `0..n-1` of `group_id`)**:
   - At group entry (`substep_index = 0`), every candidate receives the **identical seat-visible observation,
     `object_id`s, and offered candidates** verified against the pinned transcript hash, under the fixed probe clock
     (`remaining_ms = 3,600,000`, `max_decision_ms = 600,000`).
   - Step `EngineServer` live with candidate `c`'s own answers across substeps `0..n-1`, validating every decision and
     answer with `LiveValidator`. Later substep offers (`1..n-1`) correctly depend on candidate `c`'s own earlier picks
     via `CombatOracle.completable`.
   - Record candidate `c`'s validated combat answers, close both processes cleanly (`game_over` / confirmed exit),
     capture and join `Front`'s per-session decision log by `seat_step` before owned work-directory cleanup, and discard
     the isolated session.

**Wall-clock watchdog caveat and Front decision-log capture**: Even under identical `agent_seed`, fixed world seeds and
identical `clock` payload values, **elapsed-time watchdogs** (`Front.Clock` and `Runner.Watchdog`, especially under
clock-paced `kit-mcts` where `pace_moves = 20`) can still interrupt a slow search if host load varies. Inspecting
`Front.java` (`414-421`, `820-833`, `1046-1127`) shows that the wire `choice` message carries only
`"x_kit": {"tag": a.tag, "path": a.path}` and omits `a.detail`: when a runner search is interrupted yet still returns a
usable combat plan (`ok: true`, `interrupted: true`), `Front.call` records `"cap": "deadline_interrupt"` in `detail`,
while `Front.combat` still tags the wire response `"bot"` / `"combat_anchor"`. Therefore, wire `x_kit` alone cannot
detect `deadline_interrupt`. Probe queries run under bounded concurrency (`W = 4` on idle `computehost`). Each isolated
session gets a fresh, launcher-owned evidence root, one per `(candidate, probe_group)`: `KIT_LOG_DIR` with the kit
launcher of #357, or `--runner-evidence-dir` (or `KIT_LOG_DIR`) with the hardened launcher of #359; the `--log-dir`
front option is not used, because #359 rejects it. The Front decision log is then read from the launcher's layout:
`<root>/<game_id>-<seat>.jsonl` with #357, and `<root>/<agent subdirectory>/front.jsonl` with #359, which survives the
private work-directory cleanup. Match the session's `game_start` row, join the `"event": "decision"` rows to the target
probe group `G` by `seat_step`, and read the top-level `cap` of each target decision row; count watchdog events
(`deadline_interrupt`, `runner_killed` and the like) **separately** from wire `x_kit` `wrapper` and `cap` answer tags.
Every measured kit substep must have a matching Front decision row: a missing log, game_start or decision row marks
that candidate's watchdog evidence for the group as incomplete (reported as such, never counted as zero
interrupts).

**Feasibility caveat for neural frontends (not needed by this screen)**: In `python/tools/xmage_neural_agent.py`
(lines 458-506), `NeuralAgent` dispatches `arrange_card`, `declare_attack`, `declare_block` and `mulligan` before its
`len(candidates) == 1` fast path, so feeding earlier single-candidate combat steps to the GNN would still trigger
100-simulation combat searches. The FDN panel screen does not probe the GNN (the GNN is already fixed in
`opponent_panel`).

**One-time probe runtime**: Because Section 1 caps the corpus at one probe group per `(recorded_game, seat)`, every
probe group belongs to a distinct `(game, seat)` and runs in its own isolated `(EngineServer, candidate)` session (256
runs per candidate x 9 kit candidates = 2,304 runs at ~20 s each with overlapped engine/runner boots = ~13 host-hours
serial, or **~3.2 hours wall time at `W = 4` workers** on `computehost`).

## 3. Behavioral metric and minimum difference

### Equality of multi-part combat answers and fallback scoring

At group entry (`substep_index = 0`), every candidate sees identical `object_id`s from the deterministic engine prefix.
Canonicalize candidate `x`'s validated answers across all substeps `0..n-1` by scoring **every validated substep's
actual `semantic`** into an unordered set of non-null pairs (matching `SeatPlayer.java:2565-2573` and `Front.sortPairs`
at `Front.java:1129-1140`):

- **`declare_attack` group**:
  `A(x, G) = { (attacker.object_id, tagged_defender(defender)) | defender is not null }`, where `tagged_defender` is
  `("player", defender["player"])` or `("object", defender["object"]["object_id"])`.
- **`declare_block` group**:
  `B(x, G) = { (blocker.object_id, attacker.object_id) | attacker is not null }`.

Using unordered sets ensures that permuting slot order for a multi-block creature (`blocks[i] >= 2`) is treated as the
same Magic block assignment.

Define the per-group disagreement indicator `I(x, y; G) = 0` if `C(x, G) == C(y, G)` else `1` (where `C` is `A` or
`B`).

**Fallback and fault handling**:

- **Score actual validated semantics (never assume `wrapper` is empty)**: A `wrapper` or `cap` fallback in
  `Front.fallback` (`Front.java:1349-1365`) picks the declining candidate when offered, else `candidate_id = 0` (which
  is a non-empty attack or block on a forced-attack or must-block substep where `null` is not offered). Every validated
  substep is therefore scored by its actual `semantic`, and per-candidate wire `wrapper`/`cap` tag counts and
  Front-log watchdog counts (`deadline_interrupt`, `runner_killed`, etc., joined by `seat_step`) are reported separately
  in the probe evidence table.
- **Individual candidate fault vs replay-hash mismatch (harness/engine integrity)**: Candidates never control engine
  selections before group entry, so any original-prefix or group-entry hash mismatch (or original engine decision
  validation failure) in **even a single isolated session** indicates harness or engine non-determinism rather than a
  candidate fault. **`query` and `score` therefore halt and invalidate the probe run on the first original-prefix or
  group-entry hash mismatch (or engine prefix validation failure), however many candidates reproduce it**, rather than
  attributing it to any candidate. Individual candidate disqualification is reserved strictly for a `SeatFailure`
  (transport error, timeout, malformed response, or invalid selection) occurring on a **verified** original prefix and
  group-entry state (never silently dropped or substituted).

### Aggregation across decks

With equal per-deck quotas (`n_k = 16` groups per deck: 8 `declare_attack` + 8 `declare_block` for each deck
`k = 1..16`), define the deck-level disagreement rate `d_k(x, y) = (1 / 16) * sum_{G in P_k} I(x, y; G)` and the
aggregate behavioral metric as the equal-weight 16-deck mean:

`d(x, y) = (1 / 16) * sum_{k=1}^{16} d_k(x, y) = m(x, y) / 256`

where `m(x, y) in {0, ..., 256}` is the exact integer count of groups where `x` and `y` disagree. All threshold checks
and objective comparisons use the exact integer `m(x, y)`, eliminating floating-point rounding in tie detection. The
evidence table also reports `d_attack(x, y)`, `d_block(x, y)` and a 16-deck block-bootstrap 95% CI as diagnostics.

### Minimum behavioral difference `delta_min`

Proposed frozen practical threshold: **`delta_min = 0.15`**, evaluated by the exact integer inequality **`m(x, y) >=
39`** (`39 / 256 = 0.1523`).

Operating characteristics under **independent binomial sampling** (`N = 256`, declared before any probe or screen
data):

| True disagreement rate `p` | Exact `P(m >= 39 \| N = 256, p)` | 45-comparison Bonferroni union bound `45 * P(m >= 39)` | Interpretation |
|---:|---:|---:|---|
| `0.05` | `7.18e-10` | `3.23e-8` | Near-identical policies (`<= 5%` edge differences) essentially never pass |
| `0.10` | `0.005437` | `0.245` | Small differences (`10%`) rarely pass individually (~0.54%), though family-wise error across 45 pairs is not bounded below 0.05 |
| `0.15` | `0.48485` | (boundary) | Practical cutoff boundary (`39 / 256 = 0.1523`) |
| `0.25` | `0.999946` | (high power) | Distinct policies (`>= 25%` disagreement) pass with near certainty under iid sampling |

Notes on simultaneous intervals and clustering:

- For `9 + C(9, 2) = 45` comparisons, the two-sided Bonferroni normal critical value `3.26077` times an assumed SE
  gives an approximate simultaneous confidence-interval half-width around an observed rate (e.g., `+/- 0.102` iid at
  `p = 0.50`), not a formal test that true disagreement exceeds `0.15`.
- Because probe groups are clustered by deck (16 decks) and by shared game across seats, effective sample size may be
  smaller than 256. As an **illustrative** sensitivity check only (not a bound on `DEFF`), under an assumed `DEFF = 2.0`
  the normal-approximation SE at `p = 0.25` is `0.0383`, placing `p = 0.25` roughly `2.55` SE above `39 / 256`
  (illustrative power `> 0.99`), while empirical deck-level uncertainty is reported via the 16-deck block bootstrap.

### Expected MAD-family combat behavior (must be measured, not assumed)

Inspecting `engines/xmage/kit/xmage/src/mage/player/ai/ComputerPlayer6.java` (lines 1021-1288),
`CombatUtil.java` (lines 165-399), and `Runner.java` (lines 405-414) shows that:

- All seven single-world MAD skill variants (`xmage-mad7-fair-s4` through `xmage-mad7-fair-s10`) dispatch combat to
  `ComputerPlayer6.declareAttackers` and `ComputerPlayer6.declareBlockers`, which do not branch on `skill` (`maxDepth`)
  directly. However, `CombatUtil.willItSurviveSimple` simulates combat damage and calls `sim.checkStateAndTriggered()`
  and `sim.processAction()`, and `GameStateEvaluator2.evaluate` reads both players' hand sizes and board state.
- `kit-mad-k` samples and votes over **four** reconstructed worlds (`k = 0..3`); differences across sampled worlds
  (including a skipped/unsupported world on any of the four reconstructions, which triggers a `wrapper` fallback at
  `Front.java:1059-1064`) can cause `kit-mad-k` to differ from single-world MAD variants.
- `kit-mcts` runs 30-iteration MCTS (`ComputerPlayerMCTS.selectAttackers` / `selectBlockers`) with knowledge-consistent
  rollouts and a 128-engagement prefix cap.

**Operational policy for v1 (combat-only probe)**:

1. **Measure every variant**: All 9 candidates are queried on all 256 probe groups; no equivalence is assumed ahead of
   measurement.
2. **Selection follows measured distances strictly**:
   - If `kit-mcts` is eligible, it takes slot 1, and an eligible MAD-family candidate `m` earns slot 2 **only if its
     measured distance from `kit-mcts` also reaches `m(kit-mcts, m) >= 39`** (`d >= 0.15`); if none does, `kit-mcts` is
     the sole finalist.
   - If `kit-mcts` is ineligible and no pair of eligible MAD variants reaches `m(a, b) >= 39`, accept a single MAD
     reference (`k = 1`) rather than charging every future entrant +128 games for two MAD variants whose measured
     combat disagreement is below threshold.

## 4. Score-blind deterministic tie-breaks and throughput near-tie rule

All tie-breaks are **score-blind** (scores against `heuristic` never enter) and define a **strict total order** with
zero unresolved ties. Note that throughput tie-breaks are score-blind rather than strictly outcome-independent, because
game length affects wall time and a rerun can reorder close millisecond measurements. Let `wall_ms(c)` be candidate
`c`'s integer wall-clock duration in milliseconds for its complete 32-game Stage-1 batch at the fixed host, allocation
and concurrency (so `R_wall(c) = 32 * 3,600,000 / wall_ms(c)` completed games per host-hour, and
`H(c) = 128 / R_wall(c) = 4 * wall_ms(c) / 3,600,000` host-hours per 128-game block).

### Tied single candidates

Applies when selecting slot 2 after an eligible `kit-mcts` (primary objective: maximize integer `m(kit-mcts, c)`,
subject to `m(kit-mcts, c) >= 39`), or when selecting a sole finalist if `kit-mcts` is ineligible and no eligible pair
meets `m >= 39` (primary objective: maximize integer `m(c, heuristic)`). Break ties in this exact order:

1. **Higher throughput / lower block cost**: smaller integer `wall_ms(c)` (equivalently higher `R_wall(c)`).
2. **Higher behavioral distance from `heuristic`**: larger integer `m(c, heuristic)` (effective on slot 2 after
   `kit-mcts`; no-op when `m(c, heuristic)` was already primary).
3. **Canonical bot name**: lexicographically smaller `name` in ASCII code-point order (e.g., `kit-mad-k` < `kit-mcts`
   < `xmage-mad7-fair-s10` < `xmage-mad7-fair-s4` < ... < `xmage-mad7-fair-s9`).

Because bot `name`s are unique, no two candidates can remain tied after step 3. If single-world MAD depths measure
identically on the combat probe, step 1 systematically prefers the fastest eligible MAD variant (minimizing recurring
compute cost on the panel).

### Tied unordered pairs `{a, b}`

Applies when `kit-mcts` is ineligible and two or more eligible pairs `{a, b}` achieve the same maximum integer
`m(a, b) >= 39`. Each selected pair adds `H(a) + H(b)` reference host-hours for a baseline-paced opponent. Break ties
in this exact order:

1. **Lower combined marginal block cost**: smaller integer `wall_ms(a) + wall_ms(b)` (equivalently smaller
   `128 / R_wall(a) + 128 / R_wall(b)`, or higher harmonic-mean throughput).
2. **Higher individual behavioral distance from `heuristic`**: larger `min(m(a, heuristic), m(b, heuristic))`, then
   larger `max(m(a, heuristic), m(b, heuristic))`.
3. **Canonical name pair**: lexicographically smaller tuple `(min_ascii(a, b), max_ascii(a, b))` in ASCII code-point
   order.

Because pairs are distinct 2-element sets of unique strings, step 3 guarantees a strict total order.

### Near-tie rule if a GNN-relative throughput gate is chosen before play

Section 5 recommends the **explicit host-hour ceiling** (`H_max = 8.0` host-hours per 128-game block) as the primary
throughput gate so candidate eligibility does not depend on a small GNN timing sample. If a GNN-relative gate is
instead chosen before play, freeze this single deterministic rule (zero extra games):

- **Comparable contiguous batches**: Time the GNN and each candidate over the identical **Stage-1 8-deck half**
  (Section 6: even `deck_pool` indices `{0, 2, 4, 6, 8, 10, 12, 14}`, 8 seat-swapped pairs = 16 games against
  `heuristic`, in fixed deck/slot order `d = 0, 2, ..., 14`, `pair_slot = 0` then `1`), run as a dedicated contiguous
  16-game batch at the same host, allocation and concurrency (`computehost`, `per_game_cores = 3`, `W = 4`), timed from
  first game dispatch (post-preflight) through last durable ledger flush. Let `T_GNN^(16)` and `T_candidate^(16)` be
  those integer batch wall times in milliseconds.
- **Frozen near-tie rule**: Candidate `c` passes the throughput gate if and only if
  **`10 * T_candidate^(16) <= 11 * T_GNN^(16)`** (allowing up to +10% wall-time tolerance around `T_GNN^(16)` on the
  16-game batch, with no optional retest games).

## 5. Host-hour cost ceiling per 128-game block

### Measured baseline costs

All measurements below come directly from checked-in repository evidence:

| Evidence source | Workload and host | Measured rate | Implied host-hours per 128-game block |
|---|---|---|---|
| `fdn-draftzero-v1` run `2026-10-29-2` (`manifest.json`) | 10-game probe (6 GNN + 4 builtin) on `computehost` (16 CPUs, 32 GiB RAM, `per_game_cores = 3`) | `W = 1`: `2,589.0 s` (`13.91 g/h` mix; ~`408-422 s/game` serial per GNN game). `W = 5`: `1,655.9 s` wall (`1.563x` serial, `21.74 g/h` mix); `busy = 3,285.7 s` (~`528 s` busy per GNN game) | Pure GNN block at `W = 5`: **~3.8 host-hours** steady-state busy (`~34.1 g/h`), **~9.4 host-hours** conservative at `1.56x` small-batch wall (`~13.6 g/h`); serial **~14.5-15.0 host-hours** |
| 2026-12-04 FDN smoke (`2026-12-03-fdn-panel-v1.md`) | Panel engine (`28be0895`), `FDN_top_13950_BR`, build workstation | Serial probe (`mad7-s4`, `mad7-s5` vs `heuristic`): `67 s` for 2 games (`33.5 s/game`, `107.5 g/h`). All 18 games (9 variants x 2) at `W = 6`: ~`600 s` (`~108 g/h`) | ~`1.2 host-hours` serial for `mad7-s4/s5`; ~`1.2 host-hours` across 9-variant mix at `W = 6` |
| 2026-10-05 native qualification (`engines/xmage/BOTS.md`) | 10 games across all 9 MAD/MCTS variants + anchors (`fdn-native-v1`) | `W = 1`: `838.1 s` (`43.0 g/h`). `W = 5`: `671.4 s` (`53.6 g/h`, `1.248x` serial) | `2.39 host-hours` at `W = 5` across the mix |
| 2026-10-02 kit qualification (`QUALIFICATION-computehost.json`) | 8 games (`kit-mad-1` + `kit-mad-k`) on `computehost` (16 CPUs, 32 GiB RAM, `per_game_cores = 2`, kit `0.2.0`, memory-capped at `W = 4`) | `W = 1`: `209.9 s` (`137.2 g/h`). `W = 4`: `114.1 s` (`252.4 g/h`) | `0.51 host-hours` at `W = 4` (`kit-mad-1` / `kit-mad-k` mix, older kit) |
| Buildout serial smokes (`smoke-h1`, `smoke-h2`, `smoke*-h3`) | Serial games against builtin on buildout decks | `kit-mad-1`: `54.1 s/game`; `kit-mad-k`: `94.8-161.4 s/game`; `kit-mcts`: `759-964 s/game` | Serial: `kit-mad-1` `1.9 h`, `kit-mad-k` `3.4-5.7 h`, `kit-mcts` `27-34 h` (~`11-18 h` at `W = 4`) |

### Fixed measurement environment, batch rules and proposed ceiling

- **Fixed host**: `computehost` (16 logical CPUs, 32 GiB RAM), idle of other compute reservations under `host_slots`.
- **Fixed allocation and concurrency**: `per_game_cores = 3`, `memory_mb = 4096` per seat, **`W = 4` concurrent
  workers**. Note that the historical 2026-10-02 `QUALIFICATION-computehost.json` receipt used `per_game_cores = 2` and
  an older kit (`0.2.0`); it supports `W = 4` as a memory-safe measurement choice on `computehost`'s 32 GiB RAM (and
  `4 x 3 = 12 <= 16` cores also accommodates GNN blocks), while **current guarded throughput qualification under the
  panel build still applies** before running the screen and before rated launch.
- **Frozen batch order and timing boundaries**:
  - **Batch order**: Each candidate plays its 32-game Stage-1 batch against `heuristic` as one dedicated contiguous run
    in exact `deck_pool` order: `d = 0, 1, ..., 15`, `pair_slot = 0` (`p0 = candidate, p1 = heuristic`) then
    `pair_slot = 1` (`p0 = heuristic, p1 = candidate`) for each deck (8 full waves of 4 workers). If a GNN-relative
    gate is used instead, the 16-game Stage-1 half runs first as a dedicated contiguous sub-batch in even `deck_pool`
    order (`d = 0, 2, ..., 14`, `pair_slot = 0` then `1`).
  - **Timing boundaries**: `wall_ms(c)` is measured directly by the screen runner: it starts when the first scheduled
    game of candidate `c`'s batch is dispatched to the worker pool (strictly **after** preflight and qualification
    complete) and stops when the final game's ledger row is durably written and flushed. No unrelated workload shares
    the host during the timed batch.
- **Proposed ceiling**: **`H_max = 8.0` host-hours per 128-game block**, equivalently:
  - **`R_min = 16.0` completed games per host-hour** (`R_wall(c) = 32 * 3,600,000 / wall_ms(c) >= 16.0`),
  - Exact integer Stage-1 batch criterion: **`wall_ms(c) <= 7,200,000 ms` (2.00 hours)** for candidate `c`'s complete
    32-game Stage-1 batch against `heuristic` at `W = 4`.

Why `8.0` host-hours (`16.0 games/host-hour`):

1. **Anchored to the GNN's real cost**: On `computehost` at `W = 4`, a 128-game GNN-vs-builtin block costs roughly 4.5
   to 6.5 host-hours steady-state (and ~9.4 host-hours under the conservative 1.56x probe ratio). Capping each added
   reference's Stage-1 block cost at `8.0` host-hours ensures no selected reference is dramatically slower than the GNN
   itself.
2. **Scope of the cost estimate**: This ceiling bounds the reference's own block cost against fast baseline play
   (`heuristic`), keeping establishment and fast-entrant runs within roughly a single host day at `k = 2`. It **cannot
   bound an arbitrary future entrant's cost**, since a future entrant (such as a deep search or LLM bot) contributes
   its own per-decision latency on top of the reference's.
3. **Clean discrimination on `kit-mcts`**: All MAD variants (`mad7-s4..s10` and `kit-mad-k`) are expected to finish
   well inside 0.5 to 3.0 host-hours per block (40 to 250 games/host-hour). For clock-paced `kit-mcts`, `H_max = 8.0 h`
   admits it if FDN games average `<= 225 s/game` wall at `W = 4`, and cleanly rejects it if FDN games run at Pauper's
   ~11 to 18 host-hours per block.

Each candidate's screen table will report `R_wall` (gating), steady-state `R_busy = 4 * 32 * 3,600,000 / busy_ms`
(diagnostic), per-game wall-time percentiles (`p50`, `p90`, `p99`, `max`), decisions per game, and kit wire `cap_rate`
plus Front-log `deadline_interrupt` / watchdog counts (critical for verifying that clock-paced `kit-mcts` is not
degrading under `W = 4`).

## 6. Stage-1 and Stage-2 8-deck split of the GNN's pairs

The 16 decks of `fdn-panel-v1` inherit their exact `deck_pool` order (`0..15`, sorted by `catalog_id`) from
`benchmarks/fdn-draftzero-v1/benchmark.json`. Freeze the split by **deck-pool index parity**, strictly independent of
any historical game outcome or forfeit rate:

- **Stage 1 (GNN vs `heuristic`, 8 seat-swapped pairs = 16 games): even indices `i % 2 == 0`**
  - `0: FDN_top_02581_UR`
  - `2: FDN_top_04752_WG`
  - `4: FDN_top_13096_WU`
  - `6: FDN_top_15834_WBpU`
  - `8: FDN_top_17463_BG`
  - `10: FDN_top_20626_WG`
  - `12: FDN_top_23736_U`
  - `14: FDN_top_26941_WB`
- **Stage 2 (GNN vs provisional finalists, 8 seat-swapped pairs = 16 games): odd indices `i % 2 == 1`**
  - `1: FDN_top_02810_UR`
  - `3: FDN_top_05840_UGpR`
  - `5: FDN_top_13950_BR`
  - `7: FDN_top_16798_UB`
  - `9: FDN_top_20196_GpUR`
  - `11: FDN_top_21511_WUR`
  - `13: FDN_top_24789_BGpW`
  - `15: FDN_top_28740_RG`

Stage-2 assignment by finalist count (preserving the launch-hold rule of `docs/design/2026-12-03-fdn-panel-v1.md`):

- **`k = 2` (two provisional finalists)**: freeze the 4-deck / 4-deck Stage-2 sub-split by `i % 4`:
  - **Stage-2 Half A (4 pairs = 8 games, Slot-1 provisional finalist): `i % 4 == 1`** (`1: FDN_top_02810_UR`,
    `5: FDN_top_13950_BR`, `9: FDN_top_20196_GpUR`, `13: FDN_top_24789_BGpW`). Slot 1 is `kit-mcts` when eligible,
    else the higher-ranked member of the selected pair under the Section 4 candidate tie-break.
  - **Stage-2 Half B (4 pairs = 8 games, Slot-2 provisional finalist): `i % 4 == 3`** (`3: FDN_top_05840_UGpR`,
    `7: FDN_top_16798_UB`, `11: FDN_top_21511_WUR`, `15: FDN_top_28740_RG`).
- **`k = 1` (sole provisional finalist)**: the sole finalist plays all 8 odd pairs (16 games) against the GNN.
- **`k = 0` (zero provisional finalists)**: the GNN plays all 8 odd pairs (16 games) against `heuristic`, keeping its
  reliability screen at 32 games across all 16 decks.
- **Stage-2 failure rule (unchanged from declaration)**: Any non-natural ending or validator violation in a Stage-2
  game **holds the launch**, whichever seat caused it, because it breaks the GNN's 32/32 gate; a provisional finalist
  that caused it is disqualified as well.

Even/odd parity is purely mechanical (zero outcome leakage), avoids placing the two `UR` decks (`0` and `1`) in the
same half (unlike a `0..7` / `8..15` block split), and represents all five Magic colors in Stage 1, Stage 2, Stage-2
Half A, and Stage-2 Half B.

## 7. Engineering needed for the probe (scope and rough size)

No changes are needed to the rated arena (`spellbench.arena`), live validator, XMage engine overlay, or kit search
policies. The reviewed kit launcher from the combined build (`2026-12-03-fdn-panel-v1.md`) is already a screen
prerequisite and is reused directly.

### Tool: `python/tools/fdn_combat_probe.py` (~450 to 600 LOC)

Three subcommands reusing existing Spellbench primitives (`EngineProcess`, `LiveValidator`, `SubprocessDriver`,
`BuiltinDriver`, `RunSecret`, `CapturePeer`, `spellbench.arena.executor.execute`):

1. **`record`**: Plays the frozen builtin mirror schedule (`game_index = d * 8 + p * 2 + s`) plus bounded overflow
   pairs (`game_index = 128 + q * 32 + d * 2 + s`, `q < Q_max = 8`) on the panel engine under frozen `probe_secret`,
   validates every decision with `LiveValidator`, witnesses two distinct legal final pair sets `S_0 != S_1` (single-slot
   proof or explicit engine completion for multi-slot blockers), applies board-feature projection deduplication and the
   1-per-`(game, seat)` alternating-pair lower-median selection rule, stops with an incomplete-corpus error if `Q_max`
   is exhausted, and writes a hash-bound `PROBE-SET.json` plus compressed engine transcripts (SHA-256 pinned, exactly
   256 groups).
2. **`query`**: Given `PROBE-SET.json` (verified by SHA-256) and a bot spec (builtin or subprocess command), runs each
   of the 256 isolated live-engine prefix replays (bounded worker pool), validates and hashes every original engine
   decision through group entry, feeds a separate synthetic singleton copy of earlier own-seat decisions to the bot
   while stepping the engine only with original recorded selections, live-steps the probe combat group `G` under the
   fixed probe clock, validates every substep through `LiveValidator`, canonicalizes `A(x, G)` / `B(x, G)` from actual
   validated semantics, halts and invalidates the probe run on the first original-prefix or group-entry hash mismatch
   (however many candidates reproduce it) while recording per-candidate `SeatFailure`s only on verified prefixes,
   captures `Front`'s per-session decision JSONL log (from the launcher-owned evidence root above) and joins it to `G` by
   `seat_step`, enforces process/work-dir cleanup, and writes `answers/<bot>.jsonl` with per-probe timings, wire
   `wrapper`/`cap` tag counts, Front-log watchdog counts (`deadline_interrupt`, `runner_killed`, etc.), and status.
3. **`score`**: Verifies probe-manifest hashes across all candidate answer files and `heuristic`, refuses to score if
   any session recorded a prefix or group-entry hash mismatch, computes exact integer `m(x, y) / 256` matrices
   (overall, per-deck, attack-only, block-only), per-candidate wire `wrapper`/`cap` tag summaries, Front-log watchdog
   summaries, and diagnostic 16-deck block-bootstrap 95% CIs, merges Stage-1 reliability and throughput JSON receipts,
   evaluates eligibility (`m(c, heuristic) >= 39`, and `m(kit-mcts, m) >= 39` for slot 2 when `kit-mcts` qualifies) and
   selection with the Section 4 score-blind tie-breaks, and writes `SELECTION.json` plus a Markdown table for the board
   README.

### Tests: `python/tests/test_fdn_combat_probe.py` (~350 to 450 LOC) + optional `FrontCheck.java` check (~35 LOC)

Using `python/tests/fake_v2_engine.py` (which already implements multi-substep `declare_attack` and `declare_block`
groups in `fake_v2_scenario_kinds.py`) plus a small scripted coupled-combat/rename fake scenario:

1. **Witnessed-distinct eligibility, projection dedup and overflow**: forced 1-candidate combat groups and multi-block
   order-only duplicates (two candidates encoding one unordered set) are excluded; genuine two-set groups pass; the
   deterministic multi-slot witness rule selects the lowest differing `candidate_id` at the first multi-candidate
   substep `i`, breaks suffix ties by lowest `candidate_id`, and excludes a group if that single prescribed attempt
   fails to witness `S_1 != S_0`; board-feature projection duplicates are skipped; alternating-pair seat traversal
   balances `p0`/`p1` and `heuristic`/`uniform`; deterministic `game_index` formula has no collisions; exhausting
   `Q_max` fails cleanly as an incomplete corpus.
2. **Validated prefix replay with separate synthetic singleton history**: a stateful test bot mirroring `Front`
   (`VisibleNames` + `len == 1` fast path) records zero searches during the prefix, recovers a renamed permanent's
   original name identically to live play, and receives the exact `seat_step` and `agent_seed`, while `LiveValidator`
   validates every original engine decision including non-pass priority steps and group entry.
3. **Coupled multi-substep live engine, watchdog capture and replay integrity**: a Menace / multi-block scenario where
   the candidate diverges from the recorded bot at substep 0 succeeds under live engine replay; slot-order permutations
   produce identical unordered sets (`I = 0`); a non-declining `wrapper` fallback is scored by its actual validated
   semantic while incrementing the wire `wrapper` tag count; an interrupted `bot`/`combat_anchor` response whose local
   Front decision log records `"cap": "deadline_interrupt"` at the group's `seat_step` is captured before cleanup and
   counted separately from wire `wrapper`/`cap` tags; even a single isolated original-prefix or group-entry replay-hash
   mismatch halts and invalidates the probe run instead of disqualifying that candidate.
4. **Metric, threshold, tie-breaks and selection**: exact integer threshold boundaries (`38/256` fails, `39/256`
   passes), `kit-mcts` priority only when eligible and slot-2 MAD requires `m(kit-mcts, m) >= 39`, score-blind
   candidate and pair tie-break total orders, zero-qualifier (`k = 0`) outcome, GNN-relative `10 * T_c <= 11 * T_GNN`
   gate, probe-failure disqualification, and hash-pin tamper refusal.
5. **Optional JVM front check (`FrontCheck.java`, ~35 LOC)**: with the XMage-free scripted runner, confirm `Front`
   updates `cardOrigins` across synthetic single-candidate prefix `choose` messages with zero `decide` calls to the
   runner and forwards `x_history.card_origins` on the subsequent combat anchor request.

Total engineering size: **~850 to 1,100 LOC** across two Python files (plus one optional Java check), deliverable in
one focused engineering PR with no XMage games required to test.

## Open questions for independent review

1. **Combat-only v1 vs adding priority decisions**: This note keeps the declared combat-only probe for v1, measuring
   all 9 candidates and accepting one MAD reference if the measured combat distances among MAD variants stay below
   `39 / 256`. Confirm whether combat-only v1 is approved as declared, or whether
   `docs/design/2026-12-03-fdn-panel-v1.md` should be amended to include non-forced priority decisions if separating
   MAD depths or 4-world voting is wanted.
2. **Score-blind tie-break direction if MAD variants tie**: If single-world MAD depths tie on measured combat
   disagreement, breaking ties by higher `R_wall` selects the fastest eligible MAD variant. Confirm whether fastest-first
   is preferred (minimizing panel cost) or whether a fixed search-configuration preference (such as `kit-mad-k` or
   higher `skill` within the throughput ceiling) should precede throughput on exact ties.
3. **Explicit ceiling vs GNN-relative gate**: Confirm `H_max = 8.0` host-hours per 128-game block (`R_wall >= 16.0`
   completed games/host-hour at `W = 4` on `computehost`) as the primary gate rather than the GNN-relative
   `10 * T_candidate^(16) <= 11 * T_GNN^(16)` gate.

## Addendum (2026-12-04): runner refusals during probe queries

Ruling confirmed by the independent research check (GPT-6.2 Astra) when the probe tool's implementation reached it. The kit launcher writes a runner refusal marker only from setup failures (build-manifest validation, private `core`/`kit` verification, engine manifest or jar checks, classpath construction, Java resolution or hashing, process launch, Windows job containment); no refusal path examines a candidate's move. A refusal therefore never disqualifies a candidate. When either refusal signal (a marker or the launcher's stderr diagnostic) is matched to a probe session, `query` halts, the probe run is invalidated, and `score` rejects it; an unreadable marker counts as a refusal. Missing session evidence or an unmatched signal leaves the evidence incomplete and holds scoring. After the cause is corrected, a newly declared run starts against the frozen corpus. Ordinary `wrapper`, `cap` and watchdog fallbacks in a verified session remain scoreable by their actual semantics.
