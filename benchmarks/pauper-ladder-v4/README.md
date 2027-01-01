# Pauper ladder v4

This definition has no results yet. It keeps v3's eight decks, its first ten
bots, validity thresholds, clocks and one seat-swapped pair per ordered deck
pairing. The four bots that joined v3 later are not in it. The new engine
identities include the graveyard-order optimization from
[#344](https://github.com/jackmaiorino/spellbench/pull/344) and the
[corrected view of the game](../../integrations/mtg_kernel/README.md#what-a-bot-sees-by-engine-version),
which `gorge-ar8` reads. No v3 results carry over. Each matchup has too few
pairs for per-deck bot ratings.
The deck against deck tables use off-mirror games. Overall bot ratings and
the robustness tables include mirrors.

For the adapter and bot files use `integrations/mtg_kernel` at Spellbench
commit `01ae685d11a1867cee2a16ba5b9df4bd925ef9d9`. Keep the v3 interpreter,
native bridges, catalog, scorers and checkpoints. The base and export
manifests from v3 runs `2026-11-15` and `2026-11-17` identify those engine
inputs. Only `kernel_engine_v2.py`, `kernel_observation_v2.py`,
`kernel_history_v2.py` (a comment) and `kernel_arrangement_v2.py` change in
the engine file lists. Use the pinned interpreter and local values to run
`spellbench bench prepare benchmarks/pauper-ladder-v4 --check`.

Point every adapter path to that one export, `MTG_KERNEL_V2_INFOSET_ENGINE`
included. That script is the same file in v3's folder, but it imports the
adapter that lies beside it. Left there, it passes every identity check and
the old adapter plays. Only the manifest of the finished run shows it, as
`pauper-v2.0.0`. Until
[#444](https://github.com/jackmaiorino/spellbench/issues/444) adds a check,
compare the paths yourself: the script must lie in the folder of
`MTG_KERNEL_V2_ENGINE`.

Keep v3's Gorge program too. One built from today's `main` calls itself
`neutral-0.1.1` and is refused.

The initial schedule has 21 base blocks under `pauper-ladder-v4.0.0`.
The search entrant needs a separate export run under `pauper-ladder-v4.1.0`.
Remove it from `deferred_entrants` and prepare again only after the base
blocks are available. This schedules its three blocks separately.

Before rating games, complete the [engine audits](../../integrations/mtg_kernel/README.md)
on the pinned builds, record fresh receipts and qualify the new board.
Preparation alone does not establish performance or admit a rated run.
