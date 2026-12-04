# FDN reference panel v1: behavioral probe and frozen screen parameters (2026-12-04)

Status: proposed for independent review before any screen game runs. Issue #345; companion to
`docs/design/2026-12-03-fdn-panel-v1.md`.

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
| Probe source games | Unrated builtin-only mirrors on the panel engine (`3b54f3f6` + overlay `28be0895`) and 16 FDN decks under a dedicated `probe_secret`: 8 games/deck initially (3 seat-swapped pairs `heuristic` vs `uniform` + 1 pair `heuristic` vs `heuristic`; 128 games), with deterministic `heuristic` vs `uniform` overflow pairs if any deck falls short of quota |
| Probe unit and eligibility | Whole combat declaration group (`declare_attack` or `declare_block`) from a natural, violation-free recorded game, with `max(len(candidates)) >= 2` across substeps (at least two legal complete assignments) |
| Deduplication and clustering cap | Exact canonical board-state deduplication per deck (ignoring transient ids/clocks) plus a cap of at most 1 probe group per `(recorded_game, seat)` (at most 2 per recorded game: one `p0`, one `p1`) |
| Probe set size | `N = 256` combat groups: exactly 16 per deck (8 `declare_attack` + 8 `declare_block` per deck) |
| Query protocol | Isolated per-probe live-engine prefix replay: replay recorded engine selections up to probe group `G`; feed the candidate its own earlier seat decisions as 1-candidate forced steps (preserving `VisibleNames` and activation history with zero prefix search); live-step all substeps of `G` under identical `agent_seed` and fixed probe clock (`bank_ms = 3,600,000`, `max_decision_ms = 600,000`) |
| Combat answer equality | Canonical set equality of non-null `(attacker_id, defender_target)` pairs (attack) or `(blocker_id, attacker_id)` pairs (block) |
| Behavioral metric `d(x, y)` | Equal-weight 16-deck mean of group disagreement `I(x, y; G) in {0, 1}`, identically `m(x, y) / 256` using exact integer count `m` |
| Minimum behavioral difference `delta_min` | `0.15` (exact integer check `m >= 39` of `256` groups; `39 / 256 = 0.1523`) |
| Candidate tie-break (strict total order) | (1) Higher measured throughput `R_wall` (equivalently smaller 32-game Stage-1 batch `wall_ms`), (2) higher `d(c, heuristic)` (when not already primary), (3) lexicographically smaller canonical bot `name` (ASCII code-point order) |
| Pair tie-break (strict total order) | (1) Lower combined marginal cost per entrant `128/R_wall(a) + 128/R_wall(b)` (smaller `wall_ms(a) + wall_ms(b)`), (2) higher `min(d(a, heuristic), d(b, heuristic))` then higher `max(d(a, heuristic), d(b, heuristic))`, (3) lexicographically smaller canonical pair `(min_ascii(a, b), max_ascii(a, b))` |
| Throughput gate (primary) | Explicit host-hour ceiling `H_max = 8.0` host-hours per 128-game block, stated as `R_wall >= 16.0` completed games per host-hour (32 Stage-1 games in `<= 7,200 s` wall time) on `computehost` (16 CPUs, 32 GiB RAM, idle of other reservations, `per_game_cores = 3`, concurrency `W = 4`) |
| Near-tie rule (only if GNN supplies ceiling) | Measured on the identical predeclared Stage-1 8-deck subset (16 games) at the same host, allocation and `W = 4`: pass if `H_c^(8) <= 1.10 * H_GNN^(8)` (`R_wall,c^(8) >= R_wall,GNN^(8) / 1.10`), fail if `> 1.10 * H_GNN^(8)` (tolerance band of +/- 10% around `H_GNN^(8)`) |
| Stage-1 / Stage-2 8-deck split | Fixed by `deck_pool` index (`0..15`): Stage 1 = even indices `{0, 2, 4, 6, 8, 10, 12, 14}`; Stage 2 = odd indices `{1, 3, 5, 7, 9, 11, 13, 15}` |
| Stage-2 4-deck sub-split (`k = 2`) | Fixed by `deck_pool` index mod 4: Slot-1 finalist = `{1, 5, 9, 13}`; Slot-2 finalist = `{3, 7, 11, 15}` |

## 1. Probe positions

### Source without involving any candidate

Probe positions are extracted from unrated mirror games played on the exact panel engine (`3b54f3f6` with overlay
`28be0895`), the 16 FDN decks of `fdn-panel-v1`, and the panel rules and clock, using **builtin bots only**
(`heuristic` and `uniform`, version `2.0.0`, `uniform` seed `11`) under a dedicated `probe_secret` independent of both
the screen secret and the later rated secret. The `probe_secret` is recorded in the unrated probe manifest so any
reviewer can reproduce every probe position from the pinned engine.

Using a fixed mix of **3 seat-swapped pairs of `heuristic` vs `uniform` (6 games) plus 1 seat-swapped pair of
`heuristic` vs `heuristic` (2 games) per deck** (128 builtin games total) serves two complementary purposes:

- `heuristic` plays lands and casts creatures on curve, so `heuristic` vs `heuristic` reliably produces populated
  creature boards on both sides (each freshly cast creature is summoning-sick on its controller's turn and stays
  untapped to block on the opponent's turn, yielding genuine `declare_block` groups even though `heuristic` declines
  every block).
- `heuristic` vs `uniform` adds boards where the defending side leaves older creatures untapped (since `uniform`
  declines roughly half of available attacks) and occasionally blocks and trades, creating board-state diversity that
  pure no-block races miss. On `fdn-draftzero-v1` run `2026-10-29-2`, all 128 `heuristic` vs `uniform` games ended
  naturally with zero forfeits, halts or truncations (mean 476.2 decisions per game).

Builtin XMage games complete in roughly 15 to 30 s serially, so 128 games take under 15 minutes at 4 workers.

### Non-forced combat choices (unit = combat declaration group)

In Spellbench v2 (`engines/xmage/overlay/src/main/java/mage/player/spellbench/decide/SeatPlayer.java`, `declare()`),
every combat declaration is posed as a single fixed decision group (`group.group_id`, `substep_index = 0..n-1`,
`substep_count = n`): one substep per eligible attacking creature (`declare_attack`), or one substep per blocking slot
(`declare_block`, with multiple slots when a creature can block additional attackers). Both the kit bots
(`Front.combat`) and neural bots (`CombatPlan`) plan the entire combat group at `substep_index = 0` as a coupled
multi-creature assignment. The unit of the behavioral probe is therefore the **complete combat declaration group**, not
an individual substep.

A combat group `G` from a natural, violation-free recorded game is eligible if and only if it is **non-forced**, defined
as having at least two distinct legal complete assignments. Because `CombatOracle.completable` (`CombatOracle.java`)
offers a candidate at substep `i` if and only if it admits at least one legal completion across slots `i+1..n-1`:

- A combat group has at least two legal complete assignments **if and only if** at least one substep in the recorded
  group has `len(candidates) >= 2`.
- Conversely, if every substep has `len(candidates) == 1`, induction over slots `0..n-1` proves there is exactly one
  legal complete assignment (forced), and the group is excluded.

No subjective board-complexity filter (such as "must have blockers present") is added, avoiding any bias toward or
against particular strategies (for example, `heuristic` attacks with 0-power creatures and into unfavorable blocks,
whereas MAD checks power and blocker trades). Equal representation of attacking and blocking is enforced structurally
by splitting each deck's quota 50/50 between `declare_attack` and `declare_block` groups.

### Deduplication and clustering control

Two deterministic, candidate-free rules control redundancy and within-game correlation:

1. **Exact state deduplication**: At `substep_index = 0`, build a canonical state key for `G` stripping transient
   identifiers (`game_id`, `object_id`, `seat_step`, `group_id`, `request_id`, `clock`) and keeping `(deck_id,
   combat_kind, acting_seat == active_seat, viewer_life, opponent_life, sorted_viewer_battlefield,
   sorted_opponent_battlefield, sorted_viewer_hand_names, opponent_hand_count)`, where each permanent keeps
   `(card_name, tapped, summoning_sick, attacking, power, toughness, sorted_keywords, sorted_counters, damage, token)`.
   Any group whose key already entered that deck's probe set is skipped.
2. **Per-seat game cap**: Take **at most one probe group per `(recorded_game, seat)`** (at most two per recorded game:
   one from `p0`, one from `p1`). Within each `(game, seat)`, collect all eligible non-forced groups of the needed kind
   (`declare_attack` or `declare_block`) in turn order whose canonical state key is not yet in that deck's probe set;
   to balance early- and mid/late-game combat without cherry-picking, select the **median-indexed** group (index
   `floor((L - 1) / 2)` among the `L` eligible unseen groups of that kind for that seat in that game).
3. **Deterministic quota fill and overflow**: Process the 8 initial recorded games of each deck in `game_index` order
   (16 `(game, seat)` slots per deck), alternating target kind (`declare_attack` on even slot index, `declare_block` on
   odd slot index, falling back to the other still-unfilled kind if that `(game, seat)` has none of the preferred kind).
   If any deck finishes the 8 initial games with fewer than 8 `declare_attack` or 8 `declare_block` groups, play
   additional deterministic `heuristic` vs `uniform` seat-swapped pairs on that deck under the same `probe_secret` at
   incrementing `game_index` until both quotas reach 8.

### Sample size and precision

Proposed total size: **`N = 256` combat groups** (16 per deck: 8 `declare_attack` + 8 `declare_block` per deck).

Because each `(recorded_game, seat)` contributes at most one probe group, same-seat within-game clustering is
eliminated; residual correlation comes only from sharing a recorded game between `p0` and `p1` (cluster size 2) and
from deck-level effects across the 16 decks. The table below gives the sampling standard error (SE) and 95% confidence
interval half-width (`1.96 * SE`) for a pairwise disagreement rate `p` under independence (`DEFF = 1.0`) and under
conservative clustering design effects (`DEFF = 1.5` and `DEFF = 2.0`):

| `N` (per deck) | `SE` at `p = 0.50` (`DEFF = 1.0 / 1.5 / 2.0`) | 95% half-width at `p = 0.50` (`DEFF = 1.0 / 1.5`) | `SE` at `p = 0.15` (`DEFF = 1.0 / 1.5 / 2.0`) |
|---:|---|---|---|
| 128 (8) | `0.0442 / 0.0541 / 0.0625` | `+/- 0.087 / +/- 0.106` | `0.0316 / 0.0387 / 0.0446` |
| 192 (12) | `0.0361 / 0.0442 / 0.0510` | `+/- 0.071 / +/- 0.087` | `0.0258 / 0.0316 / 0.0364` |
| **256 (16)** | **`0.0312 / 0.0383 / 0.0442`** | **`+/- 0.061 / +/- 0.075`** | **`0.0223 / 0.0273 / 0.0316`** |
| 384 (24) | `0.0255 / 0.0312 / 0.0361` | `+/- 0.050 / +/- 0.061` | `0.0182 / 0.0223 / 0.0258` |

At `N = 256`, worst-case SE is 3.1 to 3.8 percentage points (`DEFF = 1.0` to `1.5`), and SE near the minimum-difference
boundary (`p = 0.15`) is 2.2 to 2.7 percentage points. Going from 256 to 384 increases probe runtime by 50% for only
0.6 to 0.7 percentage points of SE reduction at `p = 0.50`.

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
   unsupported and forcing a declining `wrapper` fallback (`FrontCheck.skippedCombat`).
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
  back to declining. The same coupling occurs for multi-block slots (`blocks[i] >= 2`) and attack/block requirements.

### Exact querying protocol (zero kit modifications required)

Exact black-box querying of all nine MAD/MCTS candidates (and `heuristic`) is feasible with **zero modifications to the
kit or the bots**, by combining recorded-prefix replay in the live XMage engine with single-candidate prefix feeding:

For each probe point `(game_index, seat, group_id)` and each candidate `c`:

1. **Parallel start**: Spawn one fresh panel `EngineServer` and one fresh candidate process (through the reviewed kit
   launcher, or `BuiltinDriver` for `heuristic`) concurrently, so the ~12 s engine boot overlaps the ~15 to 18 s kit
   runner boot.
2. **Identical initialization**: Send the recorded game's exact `reset` (from `probe_secret`) to `EngineServer`, and the
   exact `game_start` payload (same `game_id`, `seat`, decks, rules, engine profile, time control, and fixed
   `agent_seed` derived from `probe_secret`) to candidate `c`.
3. **Single-candidate prefix replay (steps before `group_id`)**:
   - Step `EngineServer` through the recorded game's exact selections up to `substep_index = 0` of `group_id`,
     verifying every engine response matches the recorded transcript hash.
   - For each decision of the probed `seat` before `group_id`, forward the exact validated `decision` to candidate `c`
     with `candidates` reduced to the single recorded chosen candidate (`candidate_id = 0`, preserving its exact
     `semantic` and `display_text`) and the fixed probe clock. Candidate `c` updates `VisibleNames` (`cardOrigins`) and
     `ownActivations` identically to a real game, hits `Front`'s `cands.size() == 1` fast path (< 0.1 ms per step, zero
     runner calls, zero search), and cannot diverge the trajectory.
4. **Live combat group query (substeps `0..n-1` of `group_id`)**:
   - At `group_id`, switch to live interaction between `EngineServer` (checked by `LiveValidator`) and candidate `c`,
     presenting full offered candidates and a fixed probe clock (`remaining_ms = 3,600,000`, `max_decision_ms =
     600,000`, so clock-paced `kit-mcts` sees identical bank headroom on every probe point).
   - Step `EngineServer` with candidate `c`'s own answers across all substeps `0..n-1` so `CombatOracle.completable`
     enforces Menace, multi-block capacity, and combat requirements accurately for `c`'s choices.
   - Record `c`'s validated combat assignment and close both processes cleanly (`game_over` / process termination and
     work-directory cleanup).

**Feasibility caveat for neural frontends (not needed by this screen)**: In `python/tools/xmage_neural_agent.py`
(lines 458-506), `NeuralAgent` dispatches `arrange_card`, `declare_attack`, `declare_block` and `mulligan` before its
`len(candidates) == 1` fast path, so feeding earlier single-candidate combat steps to the GNN would still trigger
100-simulation combat searches. The FDN panel screen does not need to probe the GNN (the GNN is already fixed in
`opponent_panel` and is not selected by the probe). If a future diagnostic wants to probe the GNN on the same corpus,
either a small `len == 1` guard in `NeuralAgent` (outside rated identity) or a dedicated diagnostic harness is needed.

**Runtime check**: 256 isolated probe queries x 9 kit candidates = 2,304 runs at ~20 s each (overlapped engine + runner
boot plus ~30 ms MAD combat or ~5 to 15 s MCTS combat) = ~13 host-hours serial, or **~2.5 to 3.2 hours wall time at 4
to 5 workers** on one host (one-time cost). Because `Front`'s state after a completed combat group leaves no residual
effect on later combat groups (verified above), an optional engineering optimization can batch 2 probe groups sharing
the same `(game, seat)` into one `Front` process if desired, halving `Front` boots, while keeping 1 isolated session
per probe group as the reference specification.

## 3. Behavioral metric and minimum difference

### Equality of multi-part combat answers

For a probe combat group `G`, every candidate receives identical `object_id`s from the deterministic engine prefix.
Canonicalize candidate `x`'s validated answers across substeps `0..n-1` into a set of non-null assignments (matching
both `SeatPlayer.java:2565-2573` and `Front.sortPairs` at `Front.java:1129-1140`):

- **`declare_attack` group**:
  `A(x, G) = { (attacker.object_id, target_key(defender)) | defender is not null }`, where `target_key` is
  `("player", defender["player"])` or `("object", defender["object"]["object_id"])`.
- **`declare_block` group**:
  `B(x, G) = { (blocker.object_id, attacker.object_id) | attacker is not null }`.

Using set equality ensures that permuting slot order for a creature with `maxBlocks >= 2` (blocking `A1` then `A2` vs
`A2` then `A1`) is treated as the same Magic block assignment.

Define the per-group disagreement indicator `I(x, y; G) = 0` if `C(x, G) == C(y, G)` else `1` (where `C` is `A` or
`B`). If a candidate produces a transport error, timeout, malformed response, or invalid selection on any probe group
`G`, it fails probe validity and is ineligible (never silently dropped or substituted). A legal protocol answer tagged
`x_kit.tag == "wrapper"` (such as `Front`'s declining fallback on an unsupported reconstructed world) is the bot's real
behavior and counts as its assignment `C(x, G)` (empty set), while its `wrapper` rate is reported alongside the probe
table.

### Aggregation across decks

With equal per-deck quotas (`n_k = 16` groups per deck: 8 `declare_attack` + 8 `declare_block` for each deck
`k = 1..16`), define the deck-level disagreement rate `d_k(x, y) = (1 / 16) * sum_{G in P_k} I(x, y; G)` and the
aggregate behavioral metric as the equal-weight 16-deck mean:

`d(x, y) = (1 / 16) * sum_{k=1}^{16} d_k(x, y) = m(x, y) / 256`

where `m(x, y) in {0, ..., 256}` is the exact integer count of groups where `x` and `y` disagree. All threshold checks
and objective comparisons use the exact integer `m(x, y)`, eliminating floating-point rounding in tie detection. The
evidence table also reports `d_attack(x, y)`, `d_block(x, y)` and a 16-deck block-bootstrap 95% CI as diagnostics.

### Minimum behavioral difference `delta_min`

Proposed frozen value: **`delta_min = 0.15`**, evaluated by the exact integer inequality **`m(x, y) >= 39`**
(`39 / 256 = 0.1523`).

Justification from sampling error alone (declared before any probe or screen data):

- **Multiplicity-adjusted noise floor**: Screening 9 candidates against `heuristic` and each other involves
  `9 + C(9, 2) = 45` pairwise comparisons. A two-sided Bonferroni 95% critical value for 45 comparisons is `z = 3.26`.
  At `N = 256`, even at worst-case `p = 0.50` and conservative clustering `DEFF = 2.0`, `3.26 * SE = 3.26 * 0.0442 =
  0.144 < 0.15`.
- **False-positive control for near-identical policies**: If two policies genuinely agree on 95% of combat decisions
  (`p = 0.05`, differing only on rare tie-breaks or edge cases), `P(m >= 39 | p = 0.05) < 10^-5` under independence
  (and `0.15` sits more than `5.1 SE` above `0.05` even at `DEFF = 2.0`). Even at `p = 0.10`, `P(m >= 39) = 0.0054`.
- **High power for genuinely distinct policies**: If two policies truly disagree on `p = 0.25` of combat groups,
  `P(m >= 39 | p = 0.25) = 0.99995` under independence (and `> 0.99` under `DEFF = 2.0`, since `(0.25 - 0.1523) /
  0.0383 = 2.55` SE above the cutoff). Against `heuristic` (which never blocks and attacks with everything), any
  blocking policy faces 128 `declare_block` groups plus 128 `declare_attack` groups and is expected to clear `0.15`
  by a wide margin.

### Critical structural finding from code inspection: MAD-family combat equivalence

Inspecting `engines/xmage/kit/xmage/src/mage/player/ai/ComputerPlayer6.java` (lines 1021-1288),
`CombatUtil.java` (lines 165-399), and `Runner.java` (lines 405-414) shows that:

- All seven MAD skill variants (`xmage-mad7-fair-s4` through `xmage-mad7-fair-s10`) execute the exact same
  `ComputerPlayer6.declareAttackers` and `ComputerPlayer6.declareBlockers` routines on world 0. Neither routine reads
  `skill` (`maxDepth`) or runs game-tree search; both are static board-and-life heuristics (`CombatUtil.canKillOpponent`,
  `CombatEvaluator`, `CombatUtil.blockWithGoodTrade2`, `CombatUtil.willItSurviveSimple`).
- `kit-mad-k` runs the same `ComputerPlayer6` combat routines on 4 sampled worlds (`k = 0..3`). Because FDN has no
  face-down permanents and `willItSurviveSimple` evaluates `endScore - startScore` on the visible battlefield without
  resolving stack triggers or reading hidden hands, all 4 worlds are expected to vote identically as well.
- By contrast, `kit-mcts` runs 30-iteration MCTS (`ComputerPlayerMCTS.selectAttackers` / `selectBlockers`) with
  knowledge-consistent rollouts and a 128-engagement prefix cap.

**Consequence under the declared combat-only probe**:

1. All 8 MAD-family candidates are structurally expected to form **one combat equivalence class** (`d(m_i, m_j) = 0`,
   or near zero on any rare edge case), while disagreeing substantially with both `heuristic` and `kit-mcts`.
2. If `kit-mcts` is eligible, `kit-mcts` takes slot 1, all eligible MAD variants tie on `d(kit-mcts, m)`, and slot 2
   is decided by the **deterministic candidate tie-break** (Section 4).
3. If `kit-mcts` is ineligible, no pair of MAD variants clears `delta_min = 0.15`, so the selection rule admits **at
   most one MAD reference (`k = 1`)** rather than charging every future entrant +128 games for two MAD depths with
   identical combat policies.

This behavior is arguably aligned with the panel's cost discipline, but it is a major structural consequence that the
independent reviewer must explicitly confirm (see Open Questions).

## 4. Deterministic tie-breaks and throughput near-tie rule

All tie-breaks are strictly outcome-independent (scores against `heuristic` never enter) and define a **strict total
order** with zero unresolved ties. Let `wall_ms(c)` be candidate `c`'s integer wall-clock duration in milliseconds for
its complete 32-game Stage-1 batch at the fixed host, allocation and concurrency (so `R_wall(c) = 32 * 3,600,000 /
wall_ms(c)` completed games per host-hour, and `H(c) = 128 / R_wall(c) = 4 * wall_ms(c) / 3,600,000` host-hours per
128-game block).

### Tied single candidates

Applies when selecting slot 2 after an eligible `kit-mcts` (primary objective: maximize integer `m(kit-mcts, c)`), or
when selecting a sole finalist if `kit-mcts` is ineligible and no eligible pair meets `delta_min` (primary objective:
maximize integer `m(c, heuristic)`). Break ties in this exact order:

1. **Higher throughput / lower block cost**: smaller integer `wall_ms(c)` (equivalently higher `R_wall(c)`).
2. **Higher behavioral distance from `heuristic`**: larger integer `m(c, heuristic)` (effective on slot 2 after
   `kit-mcts`; no-op when `m(c, heuristic)` was already primary).
3. **Canonical bot name**: lexicographically smaller `name` in ASCII code-point order (e.g., `kit-mad-k` < `kit-mcts`
   < `xmage-mad7-fair-s10` < `xmage-mad7-fair-s4` < ... < `xmage-mad7-fair-s9`).

Because bot `name`s are unique, no two candidates can remain tied after step 3. Note that under MAD combat equivalence
(Section 3), step 1 systematically prefers the fastest eligible MAD variant (expected to be `xmage-mad7-fair-s4`,
depth 4, 1 world), minimizing recurring per-entrant compute cost.

### Tied unordered pairs `{a, b}`

Applies when `kit-mcts` is ineligible and two or more eligible pairs `{a, b}` achieve the same maximum integer
`m(a, b) >= 39`. Each selected pair imposes `H(a) + H(b)` host-hours on every future entrant. Break ties in this exact
order:

1. **Lower combined marginal host-hour cost per future entrant**: smaller integer `wall_ms(a) + wall_ms(b)`
   (equivalently smaller `128 / R_wall(a) + 128 / R_wall(b)`, or higher harmonic-mean throughput).
2. **Higher individual behavioral distance from `heuristic`**: larger `min(m(a, heuristic), m(b, heuristic))`, then
   larger `max(m(a, heuristic), m(b, heuristic))`.
3. **Canonical name pair**: lexicographically smaller tuple `(min_ascii(a, b), max_ascii(a, b))` in ASCII code-point
   order.

Because pairs are distinct 2-element sets of unique strings, step 3 guarantees a strict total order.

### Near-tie rule if the GNN supplies the throughput ceiling

Section 5 recommends an **explicit host-hour ceiling** (`H_max = 8.0` host-hours per 128-game block) so candidate
throughput eligibility does not fluctuate with a small GNN timing sample. If the reviewer instead elects to have the
GNN supply the throughput ceiling, freeze the following comparable-batch and near-tie rule before play:

- **Comparable batch**: Time the GNN and each candidate over the exact same **Stage-1 8-deck half** (Section 6: even
  `deck_pool` indices, 8 seat-swapped pairs = 16 games against `heuristic`), run as a contiguous 16-game batch on the
  identical host, allocation and worker concurrency (`computehost`, `per_game_cores = 3`, `W = 4`). Let `T_GNN^(16)`
  and `T_c^(16)` be the measured batch wall times in milliseconds (`H^(8) = 8 * T^(16) / 3,600,000` host-hours per
  128-game block).
- **Near-tie tolerance (+/- 10%)**: On 16 games at 4 workers (4 waves), a single long game or JVM GC pause can shift
  batch wall time by 5 to 10%. Define three zones:
  - Clear pass: `T_c^(16) <= 0.90 * T_GNN^(16)`.
  - Near-tie pass: `0.90 * T_GNN^(16) < T_c^(16) <= 1.10 * T_GNN^(16)` (passes without exceeding the 320-game screen
    budget; exact integer check `10 * T_c^(16) <= 11 * T_GNN^(16)`).
  - Clear fail: `T_c^(16) > 1.10 * T_GNN^(16)` (more than 10% slower than the GNN on the matched 8-deck batch).
- **Alternative if strict `<= 1.00 * T_GNN` is required**: If the reviewer prefers not to grant a 10% pass margin, a
  candidate landing in `(0.90, 1.10] * T_GNN^(16)` triggers one unrated back-to-back confirmatory replay of the same
  16-game batch for both `c` and the GNN on the quiet host (32 additional diagnostic games), passing iff combined
  `T_c^(32) <= T_GNN^(32)`. This note recommends the explicit ceiling (Section 5) first, and the zero-extra-game
  `<= 1.10 * T_GNN^(16)` rule second if GNN-referenced.

## 5. Host-hour cost ceiling per 128-game block

### Measured baseline costs

All measurements below come directly from checked-in repository evidence:

| Evidence source | Workload and host | Measured rate | Implied host-hours per 128-game block |
|---|---|---|---|
| `fdn-draftzero-v1` run `2026-10-29-2` (`manifest.json`) | 10-game probe (6 GNN + 4 builtin) on `computehost` (16 CPUs, 32 GiB RAM, `per_game_cores = 3`) | `W = 1`: `2,589.0 s` (`13.91 g/h` mix; ~`408-422 s/game` serial per GNN game). `W = 5`: `1,655.9 s` wall (`1.563x` serial, `21.74 g/h` mix); `busy = 3,285.7 s` (~`528 s` busy per GNN game) | Pure GNN block at `W = 5`: **~3.8 host-hours** steady-state busy (`~34.1 g/h`), **~9.4 host-hours** conservative at `1.56x` small-batch wall (`~13.6 g/h`); serial **~14.5-15.0 host-hours** |
| 2026-12-04 FDN smoke (`2026-12-03-fdn-panel-v1.md`) | Panel engine (`28be0895`), `FDN_top_13950_BR`, build workstation | Serial probe (`mad7-s4`, `mad7-s5` vs `heuristic`): `67 s` for 2 games (`33.5 s/game`, `107.5 g/h`). All 18 games (9 variants x 2) at `W = 6`: ~`600 s` (`~108 g/h`) | ~`1.2 host-hours` serial for `mad7-s4/s5`; ~`1.2 host-hours` across 9-variant mix at `W = 6` |
| 2026-10-05 native qualification (`engines/xmage/BOTS.md`) | 10 games across all 9 MAD/MCTS variants + anchors (`fdn-native-v1`) | `W = 1`: `838.1 s` (`43.0 g/h`). `W = 5`: `671.4 s` (`53.6 g/h`, `1.248x` serial) | `2.39 host-hours` at `W = 5` across the mix |
| 2026-10-02 kit qualification (`QUALIFICATION-computehost.json`) | 8 games (`kit-mad-1` + `kit-mad-k`) on `computehost` (16 CPUs, 32 GiB RAM, memory-capped at `W = 4`) | `W = 1`: `209.9 s` (`137.2 g/h`). `W = 4`: `114.1 s` (`252.4 g/h`) | `0.51 host-hours` at `W = 4` (`kit-mad-1` / `kit-mad-k` mix) |
| Buildout serial smokes (`smoke-h1`, `smoke-h2`, `smoke*-h3`) | Serial games against builtin on buildout decks | `kit-mad-1`: `54.1 s/game`; `kit-mad-k`: `94.8-161.4 s/game`; `kit-mcts`: `759-964 s/game` | Serial: `kit-mad-1` `1.9 h`, `kit-mad-k` `3.4-5.7 h`, `kit-mcts` `27-34 h` (~`11-18 h` at `W = 4`) |

### Fixed measurement environment and proposed ceiling

- **Fixed host**: `computehost` (16 logical CPUs, 32 GiB RAM), idle of other compute reservations under `host_slots`.
- **Fixed allocation and concurrency**: `per_game_cores = 3`, `memory_mb = 4096` per seat, **`W = 4` concurrent
  workers** (`QUALIFICATION-computehost.json` specifically recorded that 32 GiB RAM caps `computehost` at 4
  concurrent kit games safely, while 4 x 3 = 12 cores <= 16 cores also fits GNN blocks without memory pressure; every
  32-game Stage-1 candidate batch runs as 8 full waves of 4 workers, minimizing tail-straggler bias).
- **Proposed ceiling**: **`H_max = 8.0` host-hours per 128-game block**, equivalently:
  - **`R_min = 16.0` completed games per host-hour** (`R_wall(c) = 32 * 3,600,000 / wall_ms(c) >= 16.0`),
  - Exact integer Stage-1 batch criterion: **`wall_ms(c) <= 7,200,000 ms` (2.00 hours)** for candidate `c`'s complete
    32-game Stage-1 batch against `heuristic` at `W = 4`.

Why `8.0` host-hours (`16.0 games/host-hour`):

1. **Anchored to the GNN's real cost**: On `computehost` at `W = 4`, a 128-game GNN block costs roughly 4.5 to 6.5
   host-hours steady-state (and 9.4 host-hours under the conservative 1.56x probe ratio). Capping each added reference
   at `8.0` host-hours ensures no selected reference is dramatically slower than the GNN itself.
2. **Acceptable recurring entrant and establishment budgets**: With `k = 2` selected references, a future entrant plays
   `heuristic` (~0.3 h) + GNN (~5 h) + up to two kit references: at most ~21 h worst case (and ~10 to 14 h when one
   reference is a ~1 h MAD variant and the other is near the ceiling), fitting comfortably inside one single-host run
   day.
3. **Clean discrimination on `kit-mcts`**: All MAD variants (`mad7-s4..s10` and `kit-mad-k`) are expected to finish
   well inside 0.5 to 3.0 host-hours per block (40 to 250 games/host-hour). For clock-paced `kit-mcts`, `H_max = 8.0 h`
   admits it if FDN games average <= ~900 s busy / 4 workers (~225 s/game wall), and cleanly rejects it if FDN games
   run at Pauper's ~12 to 18 host-hours per block.

Each candidate's screen table will report `R_wall` (gating), steady-state `R_busy = 4 * 32 * 3,600,000 / busy_ms`
(diagnostic), per-game wall-time percentiles (`p50`, `p90`, `p99`, `max`), decisions per game, and kit `cap_rate` /
`deadline_interrupt` counts (critical for verifying that clock-paced `kit-mcts` is not degrading under `W = 4`).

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

When two provisional finalists emerge (`k = 2`), freeze the **4-deck / 4-deck Stage-2 sub-split** by `i % 4`:

- **Stage-2 Half A (4 pairs = 8 games, Slot-1 provisional finalist): `i % 4 == 1`** (`1: FDN_top_02810_UR`,
  `5: FDN_top_13950_BR`, `9: FDN_top_20196_GpUR`, `13: FDN_top_24789_BGpW`). Slot 1 is `kit-mcts` when eligible, else
  the higher-ranked member of the selected pair under the Section 4 candidate tie-break.
- **Stage-2 Half B (4 pairs = 8 games, Slot-2 provisional finalist): `i % 4 == 3`** (`3: FDN_top_05840_UGpR`,
  `7: FDN_top_16798_UB`, `11: FDN_top_21511_WUR`, `15: FDN_top_28740_RG`).

When one provisional finalist emerges (`k = 1`), it plays all 8 Stage-2 pairs. When zero candidates qualify (`k = 0`),
the GNN plays all 8 Stage-2 pairs against `heuristic` so the GNN's reliability screen still covers all 16 decks
(32 games).

Even/odd parity is purely mechanical (zero outcome leakage), avoids placing the two `UR` decks (`0` and `1`) in the
same half (unlike a `0..7` / `8..15` block split), and happens to represent all five Magic colors in Stage 1, Stage 2,
Stage-2 Half A, and Stage-2 Half B.

## 7. Engineering needed for the probe (scope and rough size)

No changes are needed to the rated arena (`spellbench.arena`), live validator, XMage engine overlay, or kit search
policies. The reviewed kit launcher from the combined build (`2026-12-03-fdn-panel-v1.md`) is already a screen
prerequisite and is reused directly.

### Tool: `python/tools/fdn_combat_probe.py` (~450 to 600 LOC)

Three subcommands reusing existing Spellbench primitives (`EngineProcess`, `LiveValidator`, `SubprocessDriver`,
`BuiltinDriver`, `RunSecret`, `CapturePeer`, `spellbench.arena.executor.execute`):

1. **`record`**: Plays the predeclared builtin mirror schedule (plus deterministic overflow pairs if needed) on the
   panel engine under `probe_secret`, validates every decision with `LiveValidator`, extracts non-forced combat groups
   (`max(len(candidates)) >= 2`), applies canonical state deduplication and the 1-group-per-`(game, seat)` median-index
   rule, and writes a hash-bound `PROBE-SET.json` plus compressed engine transcripts (SHA-256 pinned, exactly 256
   groups).
2. **`query`**: Given `PROBE-SET.json` (verified by SHA-256) and a bot spec (builtin or subprocess command), runs each
   of the 256 isolated live-engine prefix replays (bounded worker pool), feeds single-candidate prefix decisions to the
   bot, live-steps the probe combat group `G` under the fixed probe clock, validates every substep through
   `LiveValidator`, canonicalizes `A(x, G)` / `B(x, G)`, enforces process/work-dir cleanup, and writes
   `answers/<bot>.jsonl` with per-probe timings, `x_kit` tags, and failure status.
3. **`score`**: Verifies probe-manifest hashes across all candidate answer files and `heuristic`, computes exact
   integer `m(x, y) / 256` matrices (overall, per-deck, attack-only, block-only) and diagnostic 16-deck block-bootstrap
   95% CIs, merges Stage-1 reliability and throughput JSON receipts, evaluates eligibility and selection with the
   Section 4 tie-breaks, and writes `SELECTION.json` plus a Markdown table for the board README.

### Tests: `python/tests/test_fdn_combat_probe.py` (~350 to 450 LOC) + optional `FrontCheck.java` check (~35 LOC)

Using `python/tests/fake_v2_engine.py` (which already implements multi-substep `declare_attack` and `declare_block`
groups in `fake_v2_scenario_kinds.py`) plus a small scripted coupled-combat/rename fake scenario:

1. **Non-forced filtering and deduplication**: forced 1-candidate combat groups excluded; multi-substep groups with
   `>= 2` candidates on any substep included; exact canonical state duplicates dropped; 1-per-`(game, seat)` cap and
   deterministic overflow tested.
2. **Single-candidate prefix replay**: a stateful test bot mirroring `Front` (`VisibleNames` + `len == 1` fast path)
   records zero searches during the prefix, recovers a renamed permanent's original name identically to live play, and
   receives the exact `seat_step` and `agent_seed`.
3. **Coupled multi-substep live engine**: a Menace / multi-block scenario where the candidate diverges from the
   recorded bot at substep 0 succeeds under live engine replay (and would fail under static substep replay); slot-order
   permutations for multi-block produce identical canonical sets (`I = 0`).
4. **Metric, threshold, tie-breaks and failure handling**: exact integer threshold boundaries (`38/256` fails, `39/256`
   passes), `kit-mcts` priority only when eligible, candidate tie-break total order, pair tie-break total order,
   zero-qualifier (`k = 0`) outcome, near-tie ceiling rule, probe-failure disqualification, and hash-pin tamper refusal.
5. **Optional JVM front check (`FrontCheck.java`, ~35 LOC)**: with the XMage-free scripted runner, confirm `Front`
   updates `cardOrigins` across single-candidate prefix `choose` messages with zero `decide` calls to the runner and
   forwards `x_history.card_origins` on the subsequent combat anchor request.

Total engineering size: **~850 to 1,100 LOC** across two Python files (plus one optional Java check), deliverable in
one focused engineering PR with no XMage games required to test.

## Open questions for independent review

1. **MAD-family combat equivalence (Section 3)**: Code inspection shows `mad7-s4..s10` and `kit-mad-k` share the same
   static `ComputerPlayer6` combat code (independent of `skill` and hidden hands), so a strictly combat-only probe is
   expected to produce `d(m_i, m_j) = 0` across all 8 MAD variants. Confirm whether this collapse is desired (at most
   one MAD reference enters, chosen by tie-break, avoiding +128 games/entrant for combat-identical MAD depths), or
   whether `docs/design/2026-12-03-fdn-panel-v1.md` should be amended to add non-forced priority decisions if
   distinguishing MAD depths or 4-world voting is wanted.
2. **Candidate tie-break direction when MAD variants tie (Section 4)**: Under MAD combat equivalence, breaking ties by
   higher throughput (`R_wall`) will select the fastest eligible MAD variant (expected to be `xmage-mad7-fair-s4`,
   depth 4, 1 world). Confirm whether fastest-first is preferred (minimizing recurring entrant cost) or whether an
   outcome-independent search preference (such as higher `skill` or `kit-mad-k` within the throughput ceiling) should
   take precedence over throughput on exact behavioral ties.
3. **Explicit ceiling vs GNN-referenced ceiling, and concurrency on `computehost` (Section 5)**: Confirm `H_max = 8.0`
   host-hours per 128-game block (`R_min = 16.0` completed games/host-hour) as the primary gate (rather than the
   GNN-referenced `<= 1.10 * H_GNN` rule), and confirm `W = 4` workers on `computehost` (matching the 32 GiB RAM kit
   cap in `QUALIFICATION-computehost.json`).
4. **Probe execution isolation vs `Front` reuse (Section 2)**: Confirm 1 isolated `(EngineServer, candidate)` run per
   probe group (~2.5 to 3.2 h wall time once across 9 candidates at 4 to 5 workers) as the canonical protocol, or
   approve batching 2 probe groups per `(game, seat)` inside one `Front` process (~1.3 to 1.6 h) if faster execution is
   preferred.
