# mtg-kernel Phase 1 bots

`kernel_flat_bot.py` plays a Phase 1 V4 checkpoint (g115, A48, c12) on the
mtg-kernel engine. The engine must run with `--x-kernel-flat-v4`; the bot
forwards each decision's `x_kernel_flat_v4` tensor to the native scorer
`spellbench_scorer_v1` and answers with the mapped candidate id.

    python kernel_flat_bot.py --scorer spellbench_scorer_v1 \
        --config g115.scorer.json --name g115 --version 1.0.0 \
        --expect-model-state 8139016ca561961714f25e22a9d6f7fc888548fc332e45b6bce402dfc43159f2

A bare `--scorer` name is looked up on `PATH` (with `PATHEXT` on Windows).
The bot exits before `hello`, so arena preflight stops the run, unless the
scorer reports the V4 feature digests, the training sampler and binary32
floats. `--expect-model-state` adds the model state hash to that check;
benchmark entries pass it, so a moved or swapped checkpoint cannot play
under the bot's name.

Selection is the training sampler with one draw per own decision from a
per-seat stream seeded by the game id and seat, so reruns are identical.
`--decision-log DIR` writes one JSONL file per game and seat for the
kernel's `spellbench_qualify_v1` replay check.

## The same policy with a paired search

`kernel_paired_bot.py` draws every move as `kernel_flat_bot.py` does. Before
it answers, it lets a search process compare the drawn move with the
policy's next choices in simulated games, and it plays an alternative only
when that move won twice: in 4 sampled worlds, then again in up to 24 fresh ones.

    python kernel_paired_bot.py --scorer spellbench_scorer_v1 \
        --config NETWORK.scorer.json --pool regret_census_v1 \
        --entrant entrants/NETWORK-paired-64k.json \
        --name NETWORK-paired-64k --version pauper-v2.0.0 \
        --expect-model-state SHA256

- **What it may see.** The search reads only `x_kernel_infoset_v1`, this
  seat's information set, so the engine must be `kernel_engine_infoset_v2.py`.
  Hidden cards are dealt from the opponent's public deck list, and both seats
  of a simulated game play the bot's own network. That set names no card in the
  opponent's hand, so the search does not know hand cards the opponent has
  revealed: it picks the policy's next choices and deals the hand without them.
  The policy that draws the move does know them.
- **What it may spend.** The entrant file freezes the rule and one cap on
  simulated transitions for the whole game. A transition is one decision of
  either seat in a simulated game. No clock decides a move: replayed, all 384
  games of the first entrant's dry run gave the same moves again. It needs one
  CPU: the scorer and the search process never work at the same time.
- **When it does nothing.** Without a position to load, on a fault or with the
  cap used up, the drawn move is played, as the plain bot would have played it.
  The engine sends no position while this seat searches its own library, and
  where it cannot say what the seat knows without giving something away, such as
  the order of two cards that became known together. Where the only moves are to
  play a land or to pass, nothing is searched. A fault that leaves the simulated
  transitions unknown uses up the cap.
- **The search process** is mtg-kernel's `regret_census_v1` in the mode
  `s4a-paired-serve`. The bot starts only if that process reports the entrant
  file's rule and the scorer's network.

## What a bot sees, by engine version

`engine.version` in `game_start` names the adapter's view of the game. Since
`pauper-v2.1.0` it follows protocol v2, sections 6.2 and 6.5. `pauper-v2.0.0`
departs from it in four places:

| Field | `pauper-v2.0.0` | Protocol v2 and `pauper-v2.1.0` |
|---|---|---|
| `stack` | top first | bottom first, the last entry resolves next |
| `turn` | counts rounds, so both players' turns share a number | counts every player's turn |
| `priority_seat` | names a seat even while nobody has priority, for example as a spell resolves | null then |
| `modes`, `x_value` | `[0]` and 0 for an object without modes or X, and `[0]` for a modal spell until its targets are chosen | null without modes or X, and the mode as soon as it is picked |

- **Which boards:** every rated result up to `pauper-ladder-v3` used 2.0.0, and
  v3 keeps it for later entries. `pauper-ladder-v4` pins the current adapter. A
  practice server runs the adapter of the revision it was installed from.
- **Which bots:** `gorge-ar8` and `magezero-policy` read these fields, so their
  v3 ratings include any effect of the old view. Its size is unknown.
  `gorge-td92-400p-gen2` plays from the same view; how it reads the stack is not
  known here. The kernel's own networks read `x_kernel_flat_v4`, and `uniform`
  and `heuristic` use none of the four.
- **For both:** a bot that enters v3 can reverse `stack` when the version is
  `pauper-v2.0.0`.

The London engine for human play has the same change at
`pauper-london-human-v1.1`, and the two opt-in reveal engines at
`pauper-reveal-v3.1.0` and `pauper-reveal-search-v4.1.0`. `turn_began` events
of `x_public_history_v1` still count rounds, because trained networks read
them.

## Engine pins

`pauper-kernel-v2` and `pauper-ladder-v1` run the bridge, scorer and catalog
built from the mtg-kernel 92ec2393 line. `pauper-ladder-v2` runs them built
from mtg-kernel main at the commit named by its `--source-revision`, which
carries the same bridge (mtg-kernel PRs #462 and #476). The pin moved from
63a019dc9 to 89fb69a95 (mtg-kernel #505's merge), then to 4fccd3ebc, the
frozen W1 engine, then to d11d986d9: 4fccd3ebc plus the three commits of
mtg-kernel #614 (PR #705 into `release/ladder-v2-4fccd3ebc`), which keep a
paid ninjutsu source pristine in hand so the opponent infoset export no
longer halts on it (mtg-kernel #612). Only `agent_bridge_v1` and
`spellbench_qualify_v1` are rebuilt for that pin; the scorer (b7deed4d) and the
catalog are the pinned ones. Since 4fccd3ebc the board enables `x_kernel_infoset_v1`
for the W1 search entrant, so its engine is `kernel_engine_infoset_v2.py`,
named by its own placeholder `${MTG_KERNEL_V2_INFOSET_ENGINE}` (the other
boards keep `${MTG_KERNEL_V2_ENGINE}` for `kernel_engine_v2.py`). The
adapter imports `kernel_engine_v2.py` and `kernel_g6_digest.py`, so both
are in `evaluation_engine_inputs` and their bytes join the evaluation
engine identity. Build at the pinned commit with the W1 soak profile (for d11d986d9 leave out
`--bin spellbench_scorer_v1`):

    CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=64 \
    CARGO_PROFILE_RELEASE_INCREMENTAL=false \
    CARGO_TARGET_X86_64_PC_WINDOWS_MSVC_LINKER=rust-lld \
    cargo build --release --locked -p mtg-kernel --bin agent_bridge_v1 \
        --bin spellbench_scorer_v1 --bin spellbench_qualify_v1

The catalog stays the 89fb69a95 one (sha256 `af8e1b91...`, byte-identical to
`pauper-v2-omen-92ec2393.json`).

The board runs the python engine inputs by sha256 from a spellbench
checkout at 0c486ed. Main's `kernel_history_v2.py` and
`kernel_observation_v2.py` differ from those bytes (spellbench d4dcb42), so
resolve the engine placeholders to a 0c486ed checkout, not to main. The
adapter pytest and goldens run on main's bytes; the other audits run on the
pinned ones (`engine_bytes` in `ENGINE-AUDITS.json`). The engine and builtin bot identities also depend on the launch environment: drive
`bench commit` and `bench run` with the pinned `python.exe` and with
`MTG_KERNEL_V2_BRIDGE`, `MTG_KERNEL_PUBLIC_CATALOG` and `MTG_KERNEL_V2_SOURCE`
removed from the launch process environment (including any user-level value it inherits), and check the printed engine
identity from `bench prepare` in a clean checkout before committing.

`pauper-ladder-v3` keeps that bridge, scorer, catalog and interpreter and
runs the adapter bytes of main at bb20077 (`kernel_history_v2.py` b41e376a
and `kernel_observation_v2.py` 3bfc00de from spellbench d4dcb42; the other
files are unchanged since 0c486ed), so resolve its engine placeholders to an
export of that commit. Its engine command is the plain adapter
`kernel_engine_v2.py` (placeholder `MTG_KERNEL_V2_ENGINE`), without
`x_kernel_infoset_v1`: on this bridge the information-set exporter halts
when a token sits in a hand (I1, mtg-kernel#713), which off-mirror Faeries
games reach. Those blocks are evaluation 3.0.0. A bot that needs the export
plays its blocks under the board's `export_blocks`, evaluation 3.1.0: the
information-set adapter `kernel_engine_infoset_v2.py` (placeholder
`MTG_KERNEL_V2_INFOSET_ENGINE`) with `x_kernel_infoset_v1`, on the bridge
built from mtg-kernel e8fcb804, the exporter fix (placeholder
`MTG_KERNEL_V2_EXPORT_BRIDGE`, sha256 6589101c...). The scorer, catalog and
interpreter are the same, and the adapter files come from the same export;
the plain adapter and `kernel_g6_digest.py` join the export form's engine
inputs. A run is one of the two forms, and a snapshot records which blocks
were played under which.
Its rule for a committed definition: `spellbench
bench prepare benchmarks/pauper-ladder-v3 --check`, run from a clean
checkout of the default branch with the pinned `python.exe` and with every
placeholder resolved from `benchmarks/local.json`, must print OK before
`bench commit`. The check prepares the definition again and compares the
bytes, so the engine identity, every bot identity and the schedule are the
committed ones. It refuses any placeholder of the definition that is also
set in the process environment (`MTG_KERNEL_V2_BRIDGE` and
`MTG_KERNEL_PUBLIC_CATALOG` are the usual ones; also remove
`MTG_KERNEL_V2_SOURCE`, which earlier definitions read), because a set
variable wins over the local values. The builtin bot identities hash the
interpreter and the checkout's own builtin bot sources, so the check
reports them as different under another interpreter or a changed checkout.
The search entrant is listed in `deferred_entrants`, so the prepared file
needs no hand edit. CI has no pinned binaries: with them, set
`SPELLBENCH_PINNED_LOCAL` to the local values file and
`SPELLBENCH_PINNED_PYTHON` to the pinned interpreter, and
`pytest python/tests/test_ladder_v3.py -k pinned` makes the same check as
a test.

Every engine change behind a board needs fresh audits on the pinned binary
before that board rates games: the history two-world audit, the
`check_engine_v2` and `check_private_preview_v2` checks here, the gorge-ar8
smoke, and the kernel's V4 visibility audit at the same commit
(`cargo test --release -p mtg-kernel --lib -- --ignored
spellbench_v4_visibility_audit --nocapture`). The board's `ENGINE-AUDITS.json`
records the commit, the binary hashes, each result and the reveal sites the
V4 audit printed.

## Native identity stays in the adapter

The native bridge's own `spellbench/v1` wire is for `kernel_engine_v2.py`
only; never connect a bot to it. Its `obj-<arena_id>-z<zcc>` ids and raw
`x_kernel_v5` observations carry native identity: the arena id follows the
initial library order and survives hidden zones, so a bot could re-identify
a card after an unseen shuffle, tell identical copies apart and, while draws
follow the original order, infer when a card was drawn (mtg-kernel
`docs/contracts/AGENT_BRIDGE_V1.md`). The adapter mints
per-viewer ids instead and never forwards `x_kernel_v5`. `check_engine_v2`
fails if `obj-`, `arena_id` or `x_kernel_v5` appears in any bot-facing
message; `--extension x_kernel_flat_v4 --extension x_public_history_v1`
also exercises the extensions board bots can request. It also holds every
view to what the messages alone can show of protocol v2, sections 6.2 and 6.5:
turn numbers, stack order, who can have priority, and that both seats see the
modes and the X that were picked. `ViewCheck` lists the rules and the one
question they leave open.
