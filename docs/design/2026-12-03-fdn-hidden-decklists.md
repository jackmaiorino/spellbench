# FDN on XMage: hidden opponent decklists and all_pairs

Issue: spellbench#349. Date: 2026-12-03. Status: audit done, self-contained fixes landed, rebuild-dependent parts listed as follow-ups. No benchmark definition is added.

## Goal

Every FDN board today is a mirror (`rotating_pool`) with `opponent_decklist: visible`. A Limited-like board needs off-mirror pairings (`all_pairs`) and hidden lists. Fairness requirement: a bot's sampled worlds draw the opponent's unknown cards and list from the benchmark's public deck pool, consistent with what that seat has seen, never from the true list; the card-name domain must not leak the list either.

## Findings per component

| Component | Hidden lists and all_pairs today | Verdict |
|---|---|---|
| Arena config and schedule (`arena/config.py`, `arena/schedule.py`) | `rules.opponent_decklist` accepts `hidden`; `all_pairs` plays every ordered pool pairing, mirrors included. `card_name_domain` is built over every pool deck (`deck_specs()`), so it names the pool, not the game's lists. | Correct, no leak. |
| Host `game_start` (`host/game.py`, `agent_messages.py`) | `opponent_deck` is `null` when hidden (existing test). New test: with the engine's answers fixed, changing the true opposing list leaves everything the seat receives (`game_start`, every `choose`, `game_over`) byte-identical; the visible control differs. | Correct. |
| Benchmark definitions (`bench/definition.py`) | The rules were fixed to `visible`; a board could not declare `hidden`. | Fixed: optional `opponent_decklist`. |
| XMage engine adapter (`engines/xmage/overlay`) | `Requests` parses `opponent_decklist` but nothing reads it, which is right: the engine never sends lists to agents (the host builds `game_start`). Name choices are restricted to the pool-wide domain. `probe_resample` is not implemented (X5b), so no engine-side redraw exists. | No change needed. |
| Builtins (uniform, heuristic, first) | Read no deck fields. Their inputs are covered by the host counterfactual test. | Correct. |
| Kit sampler (`kit/core/.../Sampler.java`, shared by the MAD/MCTS kit entries and the DraftZero GNN fair variant through `MaintainerPermittedWorlds`) | With a hidden list it filled every unknown slot with names uniform over the card-name domain (flag `hidden_list_domain_uniform`). Fair (no true-list input) but not a deck: worlds held impossible lists and ignored deck structure. | Fixed (below). |
| Kit front and entries (`Front.java`, `Entries.java`) | No way to give a bot the pool. | Fixed: `--deck-pool FILE`. |
| Kit runner (`Runner.java`) | At `game_start` with a hidden list it warms the whole domain's card classes instead of the opponent list. Correct; boot cost grows with the pool. | Measure at qualification. |
| Kit world builder (`WorldBuilder.decklistNames`) | Token copies of a card (embalm and similar) resolve only names on `own_deck`/`opponent_deck`, so with a hidden list such a token of the opponent's is unresolved. Not an information leak; a coverage gap. | Follow-up (kit-xmage, needs the engine jars to compile). |
| GNN runtime and search (`python/tools/xmage_gnn_*.py`, `xmage_neural_agent.py`) | The agent refuses a `game_start` that carries a hidden list. Worlds come from the shared Java sampler, so they get the domain-uniform fill. The runtime has no way to pass a pool. | Follow-up: needs `--deck-pool` plumbing and a rebuilt model build (both change the bot identity). |
| MAD/MCTS fair entries (`xmage-mad7-fair-s*`, `kit-mad-k`, `kit-mcts`) | Use the sampler through the runner; MCTS redeals (`KitRedeal`) draw from the world, so they inherit the sampler's list. | Fixed in source; deploying needs a rebuilt kit. |

## What changed

- **Sampler.** When the other seat's list is hidden and the agent's `game_start` copy carries the pool (kit-private key `kit_deck_pool`, never on the wire), each world first draws that seat's list uniformly from the pool decks that can hold every card the viewer has seen of that seat (its nontoken, noncopy public cards, matched by `listName`, and its `known` pins), then fills hidden slots from the drawn list exactly as for a visible list (surplus, deficit and pins as before). Flags: `approximate:hidden_list_pool:<seat>:<fitting>/<pool>`, or `approximate:hidden_list_pool_none_fit:<seat>` with the old domain fill. Visible lists and pool-less agents are byte-identical to main (checked on 30 seeds of a visible and a hidden fixture against main's sampler) and consume the random stream identically.
- **Front and entries.** `--deck-pool FILE` (schema `spellbench-kit-deck-pool/v1`) loads the pool; the front adds it to the runner's `game_start` only when `opponent_deck` is null. The entry configuration gains `hidden_list {prior, deck_pool_sha256, decks}`, so the version digest changes but the name does not (it is a declared prior, not an override). Entry identities without `--deck-pool` are unchanged (tested).
- **Pool file tool.** `python/tools/xmage_kit_deck_pool.py --benchmark .../benchmark.json --out POOL.json` resolves a board's pool through the XMage catalog (format checked) and writes the file with spec 12.1 rows and `deck_id`s.
- **Benchmark definitions.** Optional `opponent_decklist` (`visible` default; `hidden` only with `pairing: "all_pairs"`), written into the arena config's `rules` and so into the run contract. Existing definitions produce byte-identical configs.
- **Spec 12.2.** Clarified: the "rotating pools use `visible`" rationale is for mirror-only rotation; an `all_pairs` pool may hide lists, with the public pool as the prior.
- **Tests.** `HiddenListCheck` (kit-core, XMage-free): fitting decks only, pins narrow the draw, none-fit fallback, counterfactual invariance with a visible control, pool-less and visible behaviour unchanged, front adds the pool only when hidden, pool in identity, malformed pool refused. `python/tests/test_xmage_kit_hidden_list.py` compiles kit-core with the local JDK and runs it with `SliceCore` (skipped without a JDK). Host counterfactual and definition tests as above.

## What remains

1. **Rebuild and pin the kit** (`kit/build.sh`) so `XMAGE_KIT` carries the new sampler; MAD/MCTS entries on a hidden board run with `--deck-pool` and get new versions.
2. **GNN fair variant:** add `--deck-pool` to `xmage_gnn_runtime.py`, attach `kit_deck_pool` to the recorded `game_start` when hidden, rebuild the model build (it compiles kit-core) and pin the new `--model-build-sha256`. Both change the GNN identity, so they belong to one change with the rebuild. Its `MaintainerPermittedWorlds` needs no change.
3. **WorldBuilder token names:** include the sampled list (or the domain) in `decklistNames` for a hidden list.
4. **Pool check at `game_start`:** refuse or flag a pool that does not contain the seat's own `deck_id` (wrong board's pool file).
5. **Prior quality, optional:** the draw is uniform over fitting decks. A likelihood weight (how probable the seen cards are under each list) would be sharper; uniform-over-consistent is fair and simple.
6. **Seen-card memory:** consistency uses the current observation and `known` only; a card seen earlier that went back to a hidden zone no longer narrows the pool. Same limitation as visible lists today.
7. **Engine probe:** spec 9.7's `probe_resample` (X5b) would redraw the hidden list engine-side; not needed for agents.

## Sketch: a later off-mirror FDN board

Not a definition, and launch stays a later decision.

- `pairing: "all_pairs"`, `opponent_decklist: "hidden"`, the same 16-deck FDN pool and engine pin as `fdn-draftzero-v1`.
- Every ordered pairing including mirrors: 16 x 16 = 256 ordered pairings per cycle, 240 off-mirror and 16 mirrors. A seat-swapped pair gives each bot both decks of a pairing.
- `pairs_per_deck` must be a multiple of 16 (the definition checks it), so the smallest full cycle is 256 pairs (512 games) per matchup, four times the current boards' 64 pairs. A reference panel or ladder keeps the matchup count down.
- Roster: uniform anchor, heuristic, and the sampled-world bots rebuilt with `--deck-pool` (new versions). Pool file from `xmage_kit_deck_pool.py`, its digest in each bot's identity.
- Ratings on their own scale, not merged with the mirror boards. Deck slices by own and opponent deck come from the existing all_pairs grid.
- Before launch: the follow-ups above, throughput qualification (runner boot warms the whole pool), and a short off-mirror smoke with the validator.
