# December Standard XMage candidate

This build targets only [the December board](../../../benchmarks/standard-metagame-v1/).
It is unqualified for training or ratings. The historical build and stock control
continue to use [their original pin](../pins.env).

## Build and inspect imports

Use a clean Spellbench commit, Bash, Python 3.11 or later, Temurin 23.0.1 and
Maven 3.9.8. Run these commands from the repository root on Linux. Use a fresh
output directory and a database scanned from these exact jars.

```bash
root=$(mktemp -d)
build="$root/build"
bash engines/xmage/scripts/build.sh --standard-2026-12 --out "$build"
mkdir "$root/scan"
(cd "$root/scan" && java -Xmx3g -cp "$build/lib/*" mage.player.spellbench.x1.DeterminismCheck --scan-only)
db="$root/scan/db"
python python/tools/check_standard.py --engine bash engines/xmage/scripts/engine.sh --build "$build" --db "$db" > "$root/imports.json"
python engines/xmage/standard-2026-12/check.py --build "$build" --db "$db" --report "$root/imports.json"
bash engines/xmage/standard-2026-12/test_cards.sh "$build" "$root/xmage-src"
python engines/xmage/standard-2026-12/check_games.py --every-list 4 --build "$build" --db "$db"
```

The public checker and the independent import regression require 65 accepted,
zero rejected and zero unchecked. The regression pauses an unrated fixture on
the opening decision. It sends valid and invalid deck probes and compares the
random streams before and after. The card fixtures use XMage's two-player
test harness on the same sources. They also cast Ancestral Recall after
Emeritus of Ideation enters, cast Bramble Familiar from exile after Fetch
Quest, craft Braided Net into Braided Quipu and unlock the second door of
Unholy Annex // Ritual Chamber.

The final command runs one arena preflight reset with the full public domain.
It plays 4c Control and Dimir Midrange in each deck order under the board's
clocks, using the built-in agents. Each seat receives its own exact list and
a null opposing list. The host validates the decision stream, including
hidden zones. A second fresh process must reproduce the entire game digest
for each order. No tournament ledger or rating is written.

The hosted check adds `--preflight-workers 2`. It measures the same two
resets serially and concurrently, including a Grixis Control mirror.
The canonical requests and responses must match byte for byte. Each reset
requires a fresh engine, a clean exit and removal of its private database.

For a scheduled full check, `--full-preflight` uses the normal arena preflight
for all 2,145 unordered pairs including mirrors. With `--preflight-workers N`
where N is 2 through 8, it first checks a sample of N resets at one and N
workers, then uses the same arena reset and original index for each pair.
Choose the worker count from the timings and available resources on that
machine. Budget for database copies and native memory beyond the 2 GiB
heap per process. The CI sample does not cover the full grid.

## Candidate card changes

The [first import run](https://github.com/jackmaiorino/spellbench/actions/runs/52156665484/job/161279814024)
identified five missing cards across ten lists. The candidate adds one printing
of each under the rules and set patch digests.

- [Seasoned Cryomancer](https://mtg.wtf/card/fra/38/Seasoned-Cryomancer) covers the
  draw and discard order, conditional second trigger, stun counters and graveyard cost.
- [Gollum, Riddle Master](https://magic.wizards.com/en/news/feature/the-hobbit-release-notes)
  tracks the entry choice and which modes are still available.
- The [Star Trek cards](https://magic.wizards.com/en/news/feature/star-trek-release-notes)
  cover Dr. Leonard "Bones" McCoy's modes and delayed return, Tasha Yar's
  play window and temporary token, and the paid spell copies granted by
  Q, Stacking the Deck. Before offering Q's paid copy the candidate checks
  the available spell parts, targets and mana in a simulated game state.
  Exiling the card from hand is still a legal cost with no cast available.

## Public choices

The candidate declares the v2 `permanent_details` flag. It reads statuses,
Class levels and public choices from game state. For Gollum it uses the
permanent's identity and zone-change count, so leaving and returning replaces
the old choice. It also reports creature type for Cavern of Souls and Secluded
Courtyard, land type for Multiversal Passage, color for Valgavoth's Lair and
mode for Frostcliff Siege. It never reads the choice keys of a face-down
permanent. The duel tests inspect both seats' real observations, including
after Gollum leaves and returns. Public choices beyond the dated board have
not been audited.

## Ordering prompts (since version 0.2.0)

Version 0.1.0 told a bot little about these choices, as the published engine
does ([#418](https://github.com/jackmaiorino/spellbench/issues/418)). XMage now
keeps the facts (patch 0008), as
[ruling R6](../../../docs/design/2026-10-09-xmage-protocol-rulings.md) asks.

- `order_pick` for triggers: `event_objects` lists what took part in the event
  and is visible to the seat now, once each and in the observation's order. A
  creature that died is its card in the graveyard, a token that died is gone.
  When an event covers more than the ability cares about, for example several
  creatures that attack or die together, it lists only those the ability is
  about. A "When you do" ability lists what was acted on, for example the
  discarded card. `instance` counts triggers that are otherwise the same.
  A card that an opponent drew is never listed, also when it has been discarded
  or revealed since: nobody else knows which card was drawn. Version 0.2.0
  listed it once it was in view.
- `ability_index`: abilities an object gained follow its own in timestamp order
  (rule 613.7). An Aura or Equipment counts from when it was last attached.
- Replacement effects are not a prompt any more. The engine orders them and
  declares that (`engine_defaults.replacement_order` is `"engine_order"`).
  `choose_replacement` must name what the event happens to, and a token that is
  about to enter has no reference yet; R6 names this default for such a case.
  An effect that makes a card enter as a copy comes first, as rule 616.1c
  demands. The others follow in XMage's order. Where two of them can meet in a
  pairing of this board's lists, they come to the same in any order.

The triggers were checked against the events behind every trigger of the board's
cards, and `SpellbenchPromptsTest` plays the kinds that need special care.

The adapters for the maintainer's network ([models](../models) and
`python/tools/xmage_maintainer_native_agent.py`) rebuild the published engine's
prompts and refuse these.

## What the candidate checks

The build stages the existing XMage patches outside the repository. It replaces
six file diffs for random draws, object IDs and token ordering, and omits three
card diffs whose random IDs disappeared upstream. It applies the resulting
series in order, including the seven corrected spellings and five new registrations.
The manifest records the upstream and Spellbench
commits, patch-derived identities and jar hashes. The server changes are
applied only to the staged Java sources. The engine reports
`xmage-spellbench-standard-2026-12`, accepts inline lists only and requires
London mulligans, host-assigned starts, the full public card-name domain
and hidden opposing lists.

The offline pool check binds the exact lists to the dated tournament snapshot.
This scope includes Leyline of Resonance despite the Arena-only restriction.
Startup constructs one representative of every distinct name using the
repository factory and checks both parts of multi-face cards. Validation and
reset check the deck digest and cached import results. Only reset builds the
actual decks, keeping validation independent of a running game.
There is no class-name fallback. With `--every-list`, the game check also plays
33 games in which every list appears, and names each game that does not end
naturally. Broader behavior, timing, information boundaries and the full
preflight still have to qualify under
[#407](https://github.com/jackmaiorino/spellbench/issues/407).
