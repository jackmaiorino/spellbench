# FDN on XMage: hidden opponent decklists and all_pairs

The original 2026-12-03 design for spellbench#349 led to the kit sampler in PR #351. The component inventory below records that starting point. The [prepared hidden panel](../../benchmarks/fdn-hidden-v1/README.md) now pins the rebuilt kit and GNN. Launch remains a separate decision.

## Goal

Every FDN board today is a mirror (`rotating_pool`) with `opponent_decklist: visible`. A Limited-like board needs off-mirror pairings (`all_pairs`) and hidden lists. Fairness requirement: a bot's sampled worlds draw the opponent's unknown cards and list from the benchmark's public deck pool, consistent with what that seat has seen, never from the true list; the card-name domain must not leak the list either.

## Findings per component

| Component | Hidden lists and all_pairs today | Verdict |
|---|---|---|
| Arena config and schedule (`arena/config.py`, `arena/schedule.py`) | `rules.opponent_decklist` accepts `hidden`; `all_pairs` plays every ordered pool pairing, mirrors included. `card_name_domain` is built over every pool deck (`deck_specs()`), so it names the pool, not the game's lists. | Correct, no leak. |
| Host `game_start` (`host/game.py`, `agent_messages.py`) | `opponent_deck` is `null` when hidden. Tests resolve and schedule two pairings in the same pool, hold the pilot's observation and seed fixed, and compare both the host payloads and sampled worlds. The visible control differs. | Correct. |
| Recorded arena games (`arena/runner.py`, `arena/engine_records.py`) | The former seat `--work` path embedded the game index, which identifies the pairing in the public schedule. Each seat gets an opaque directory under its configured work root, outside the transcript tree. After driver shutdown, the recorder removes empty work directories and preserves nonempty remnants with the operator transcript. Transcript sealing validates database and container cleanup. | Fixed. |
| Benchmark definitions (`bench/definition.py`) | The rules were fixed to `visible`; a board could not declare `hidden`. | Fixed: optional `opponent_decklist`. |
| XMage engine adapter (`engines/xmage/overlay`) | `Requests` parses `opponent_decklist` but nothing reads it, which is right: the engine never sends lists to agents (the host builds `game_start`). Name choices are restricted to the pool-wide domain. `probe_resample` is not implemented (X5b), so no engine-side redraw exists. | No change needed. |
| Builtins (uniform, heuristic, first) | Read no deck fields. Their inputs are covered by the host counterfactual test. | Correct. |
| Kit sampler (`kit/core/.../Sampler.java`, used by the MAD/MCTS kit entries and the DraftZero GNN search classes) | With a hidden list it filled every unknown slot with names uniform over the card-name domain (flag `hidden_list_domain_uniform`). The kit now uses the supplied pool and carries evidence across decisions. | Fixed for the kit. |
| Kit front and entries (`Front.java`, `Entries.java`) | No way to give a bot the pool. | Fixed: `--deck-pool FILE`. |
| Kit runner (`Runner.java`) | At `game_start` with a hidden list it warms the whole domain's card classes instead of the opponent list. Correct; boot cost grows with the pool. | Measure at qualification. |
| Kit world builder (`WorldBuilder.decklistNames`) | Token copies of a card (embalm and similar) resolve only names on `own_deck`/`opponent_deck`, so with a hidden list such a token of the opponent's is unresolved. Not an information leak; a coverage gap. | Follow-up (kit-xmage, needs the engine jars to compile). |
| GNN runtime and search (`python/tools/xmage_gnn_*.py`, `xmage_neural_agent.py`) | The runtime launches `GnnBridgeMain`. Its `MageZeroSearchMain`, `MageZeroSearchCombatMain` and `MageZeroSearchReplay` use the shared sampler through the three-argument entry point, which conditions on the current snapshot. | Follow-up: pool and game-scoped evidence plumbing, followed by a rebuild. |
| MAD/MCTS fair entries (`xmage-mad7-fair-s*`, `kit-mad-k`, `kit-mcts`) | Use the sampler through the runner; MCTS redeals (`KitRedeal`) draw from the world, so they inherit the sampler's list. | Fixed in source; deploying needs a rebuilt kit. |

## What changed

- **Sampler.** A hidden opponent list is sampled uniformly from the supplied public pool, conditioned on the first observable deck size and the cards seen across decisions. Size uses the opponent's hand and library counts and its owned physical cards in public zones, including face-down objects and spells on the stack. London mulligan bottoms are already included in the library count. For each canonical deck row, the evidence keeps the maximum number of distinct copies simultaneously seen in one observation. Taking a maximum lets a card change zones and receive a new object ID without increasing the bound. The kit front records every decision, including decisions it answers locally, and sends the eligible pool indexes to its runner. When a seen permanent is renamed, its earlier observed name supplies deck evidence while its object ID persists. Face-only names in reveals and on the stack match canonical rows such as `Questing Druid // Seek the Beast`. The sampler uses those same rows when subtracting the current public cards and pins. Flags are `approximate:hidden_list_pool:<seat>:<fitting>/<pool>` or `approximate:hidden_list_pool_none_fit:<seat>` with the domain fill.
- **Front and entries.** `--deck-pool FILE` (schema `spellbench-kit-deck-pool/v1`) requires nonempty string names, decklist arrays, and positive integer row counts. The front parses the file once and uses that snapshot for both its advertised digest and the runner's private copy of `game_start` when the list is hidden. The entry configuration gains `hidden_list {prior, deck_pool_sha256, decks}`, which changes the version digest while keeping the entry name. Entry identities without `--deck-pool` are unchanged.
- **Pool file tool.** `python/tools/xmage_kit_deck_pool.py --benchmark .../benchmark.json --out POOL.json` resolves a board's pool through the XMage catalog (format checked) and writes the file with spec 12.1 rows and `deck_id`s.
- **Benchmark definitions.** Optional `opponent_decklist` (`visible` default; `hidden` only with `pairing: "all_pairs"`), written into the arena config's `rules` and so into the run contract. Existing definitions produce byte-identical configs.
- **Spec 12.2.** Clarified: the "rotating pools use `visible`" rationale is for mirror-only rotation; an `all_pairs` pool may hide lists, with the public pool as the prior.
- **Tests.** The kit-core checks cover the 40-, 41- and 49-card FDN openings, revealed multiplicities across decisions, face-only reveals and stack spells, an empty candidate set, and pool validation and identity. The host regressions exercise scheduled pairings and the arguments received by subprocess bots with engine recording enabled. Against main, sampler JSON matches across 30 seeds each for a visible list, a hidden list without a pool, and a visible list with a pool. All existing benchmark configs also match byte for byte.

## Implementation follow-up

1. The standalone kit can include the current observation overlay when compiling against the historical FDN jars. The panel's verified kit launcher uses the combined runtime build. MAD and the GNN both bind `--deck-pool` to their versions.
2. The graph agent sends each observation from locally answered decisions to the next private search or combat request. The bridge observes those in order, then the current decision. One `Sampler.Evidence` and card-origin map live for the game. Priority, combat and replay sample with the resulting candidate indexes. Replay conditions the earlier anchor on evidence through the callback. The decision digest and inference input contain no private bridge fields.
3. For token copies with a hidden list, the world builder can resolve the public card-name domain.
4. Both agents check own-deck membership at game start. A rejected start does not open a kit game or log.
5. **Prior quality, optional:** the draw is uniform over fitting decks. A likelihood weight (how probable the seen cards are under each list) would be sharper; uniform-over-consistent is fair and simple.
6. **Engine probe:** spec 9.7's `probe_resample` (X5b) would redraw the hidden list engine-side; not needed for agents.

## Original board sketch

The resulting definition is `fdn-hidden-v1`. The roster and build checks are recorded with the board.

- `pairing: "all_pairs"`, `opponent_decklist: "hidden"`, the same 16-deck FDN pool and engine pin as `fdn-draftzero-v1`.
- Every ordered pairing including mirrors: 16 x 16 = 256 ordered pairings per cycle, 240 off-mirror and 16 mirrors. A seat-swapped pair gives each bot both decks of a pairing.
- `pairs_per_deck` must be a multiple of 16 (the definition checks it), so the smallest full cycle is 256 pairs (512 games) per matchup, four times the current boards' 64 pairs. A reference panel or ladder keeps the matchup count down.
- Roster: uniform anchor, heuristic, and the sampled-world bots rebuilt with `--deck-pool` (new versions). Pool file from `xmage_kit_deck_pool.py`, its digest in each bot's identity.
- Ratings on their own scale, not merged with the mirror boards. Deck slices by own and opponent deck come from the existing all_pairs grid.
- Before launch: the follow-ups above, throughput qualification (runner boot warms the whole pool), and a short off-mirror smoke with the validator.
