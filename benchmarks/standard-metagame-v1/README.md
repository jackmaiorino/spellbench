# Standard metagame v1

This is Spellbench’s December 27, 2026 benchmark for **game one of tournament Standard**.
It includes all 65 named archetypes in the snapshot, from 4c Control with 154 results to
18 archetypes with one result each. It measures how well a bot pilots the whole field.
An individual deck gets the same weight whether it appeared once or a hundred times.

**The pool is ready to use. Ratings await a compatible engine.** The [historical
XMage mirror](../standard-mirror-xmage/) keeps its original lists and results.

## Get the decks

[benchmark.json](benchmark.json) contains the exact 60-card main decks under
`deck_pool`. Each entry has a `name` and a `decklist` of Oracle names and counts.
[sources.json](sources.json) records the dated tournament lists, result counts,
[deck IDs](../../spec/SPELLBENCH_PROTOCOL_V2.md#43-canonical-json-and-digests), spelling changes and
Scryfall Oracle IDs. Nothing is fetched when a bot plays.

The [Spellbench home page](https://jackmaiorino.github.io/spellbench/) offers
the decklists in the kit’s public pool format while the board awaits a run.
This board opts in with `publish_deck_pool: true`. That site setting defaults
to false, requires every list inline and leaves game rules unchanged.
From the repository root, check the pool offline and export the same file.
The check reports the card-name domain ID used by the arena.

```sh
python python/tools/check_standard.py
python python/tools/xmage_kit_deck_pool.py --benchmark benchmarks/standard-metagame-v1/benchmark.json --out standard-pool.json
```

## Evaluation

- Every two bots play one seat-swapped pair on each of 65 × 65 ordered deck
  assignments, including mirrors. That gives 4,225 pairs and **8,450 scheduled
  games per matchup**. Each bot pilots each deck 65 times on the play and
  65 times on the draw. The initial reference bots are uniform and heuristic.
  The board uses 1,000 paired bootstrap replicates so a round robin with two
  additional bots fits the arena’s draw limit. With all four bots the six
  matchups total 50,700 scheduled games.
- The host puts seat zero on the play. Both games of a pair use the same decks
  in the same seats and swap the bots. The reverse assignment puts the other
  deck on the play. The arena uses London mulligans when the engine supports
  them and records the rule used.
- Each bot sees its own list. It knows the public pool and can use observations
  from the game to infer the opposing list. The host withholds that list.
- Spellbench uses the [hidden Foundations board’s](../fdn-hidden-v1/) validity
  thresholds. Each matchup needs 97% natural games and 97% complete pairs.
  The per-bot threshold is 97% natural. Each ordered deck pairing uses the
  [90% rule with its one-game allowance](../../python/spellbench/arena/validity.py).
  No engine may remove a deck it cannot handle.

## Check an engine without playing games

```sh
python python/tools/check_standard.py --engine /path/to/engine
```

Pass the executable and any arguments after `--engine`. The tool sends a v2
`hello` and, when supported, one [`validate_deck`](../../spec/SPELLBENCH_PROTOCOL_V2.md#96-validate_deck-optional)
request per main deck. The engine must advertise `standard-2026-12-bo1`, inline
`decklist` support and host-assigned starting players. The JSON report names
rejected decks, gives the engine’s reasons and counts unchecked lists.
This checks 65 lists in a single process. Full arena preflight separately
starts an engine for each of the 2,145 unordered pairings, including mirrors.

Exit 0 means the requested checks passed. Exit 1 means the engine declined a
deck or could not verify the pool, including when it lacks the optional request.
Exit 2 indicates invalid input or a client, transport or protocol error.
A successful check says only that the adapter accepted the lists. Gameplay still needs separate testing.
The arena placeholder `${STANDARD_V1_ENGINE}` takes a single executable path.

The bundled [XMage profile](../../engines/xmage/overlay/src/main/java/mage/player/spellbench/server/EngineProfile.java)
uses the earlier Standard format. The [kernel](../../integrations/mtg_kernel/kernel_engine_v2.py)
and [Gorge](../../engines/gorge/internal/server/server.go) bridges offer Pauper.
A rated run needs a compatible pinned engine, qualification and a committed run.

## How the snapshot was made

1. Take every named group on [MTGGoldfish Standard](https://www.mtggoldfish.com/metagame/standard/full)
   and [page two](https://www.mtggoldfish.com/metagame/standard/full?page=2).
   The two pages reported 1,250 results. The table preserves their order. The
   distinct labels are MTGGoldfish’s, including closely related variants.
2. Use the featured event list on each archetype page at capture. Pin the deck
   URL because the featured list changes. Keep the tabletop main deck, combine
   printings of the same card and exclude sideboards. The lists range from
   October 30 through December 26, 2026.
3. Apply [tournament Standard](https://magic.wizards.com/en/formats/standard) and
   [Wizards’ bans](https://magic.wizards.com/en/banned-restricted-list) at capture.
   Leyline of Resonance is banned only in Arena best-of-one. Gruul Leyline Aggro,
   Gruul Aggro and Mono-Red Leyline Aggro therefore keep all four copies.
4. Resolve source spellings to NFC Oracle names using the 2026-12-27
   [MTGJSON StandardAtomic](https://mtgjson.com/downloads/all-files/#standardatomic)
   snapshot. The 3,900 main-deck slots use 479 distinct cards.
   Each name and Oracle ID matched a Standard-legal record. Use the full
   `A // B` name for multi-face cards. The tabletop export identifies Kavaero,
   Mind-Bitten as Superior Spider-Man.
5. For a changed name, `source_names` maps the canonical name back to the
   tabletop spelling. `source_deck_id` hashes the original main deck under
   the same rules. Where neither field appears, the two lists are identical.
   With the archived file matching the checksum in `sources.json`, rerun
   `python python/tools/check_standard.py --oracle /path/to/StandardAtomic.json.xz`.
   MTGJSON updates its download in place. The ordinary offline check uses the
   committed identities and requires no archive.

Refresh the metagame under a new benchmark ID so old comparisons remain reproducible.
Broader Standard coverage in an engine can progress independently of this pool.

Card data comes from [MTGJSON](https://mtgjson.com/license/) (MIT, © 2018 to
present Zachary Halpern) and [Scryfall](https://scryfall.com/). Magic and its
card names belong to Wizards of the Coast. Spellbench is an independent project.

## Source lists

Open an archetype for the current group, or a date for the exact event list.

| Archetype | Results | Event list |
| --- | ---: | --- |
| [4c Control](https://www.mtggoldfish.com/archetype/standard-4c-control-woe) | 154 | [2026-12-24](https://www.mtggoldfish.com/deck/8081953) |
| [Azorius Momo](https://www.mtggoldfish.com/archetype/standard-azorius-momo-woe) | 150 | [2026-12-18](https://www.mtggoldfish.com/deck/8077172) |
| [Mono-Green Landfall](https://www.mtggoldfish.com/archetype/standard-mono-green-landfall-woe) | 90 | [2026-12-14](https://www.mtggoldfish.com/deck/8073738) |
| [4c Sacrifice](https://www.mtggoldfish.com/archetype/standard-4c-sacrifice-woe-b91d050e-1cae-4fc2-b1ed-b075bdf8a208) | 66 | [2026-12-20](https://www.mtggoldfish.com/deck/8079362) |
| [Mono-Red Aggro](https://www.mtggoldfish.com/archetype/standard-mono-red-aggro-woe) | 66 | [2026-12-16](https://www.mtggoldfish.com/deck/8074980) |
| [Izzet Spellementals](https://www.mtggoldfish.com/archetype/standard-izzet-spellementals-woe) | 65 | [2026-12-25](https://www.mtggoldfish.com/deck/8082612) |
| [Jund Sacrifice](https://www.mtggoldfish.com/archetype/standard-jund-sacrifice-woe) | 61 | [2026-12-18](https://www.mtggoldfish.com/deck/8076441) |
| [Dimir Reanimator](https://www.mtggoldfish.com/archetype/standard-dimir-reanimator-woe) | 60 | [2026-12-21](https://www.mtggoldfish.com/deck/8080227) |
| [Dimir Control](https://www.mtggoldfish.com/archetype/standard-dimir-control-woe) | 56 | [2026-12-20](https://www.mtggoldfish.com/deck/8079343) |
| [Lifegain](https://www.mtggoldfish.com/archetype/standard-lifegain-woe) | 54 | [2026-12-17](https://www.mtggoldfish.com/deck/8075839) |
| [Dimir Midrange](https://www.mtggoldfish.com/archetype/standard-dimir-midrange-woe) | 49 | [2026-12-13](https://www.mtggoldfish.com/deck/8072943) |
| [Azorius Control](https://www.mtggoldfish.com/archetype/standard-azorius-control-woe) | 41 | [2026-12-21](https://www.mtggoldfish.com/deck/8080244) |
| [Selesnya Aggro](https://www.mtggoldfish.com/archetype/standard-selesnya-aggro-woe) | 35 | [2026-12-24](https://www.mtggoldfish.com/deck/8082148) |
| [Gruul Leyline Aggro](https://www.mtggoldfish.com/archetype/standard-gruul-leyline-aggro-woe) | 22 | [2026-12-13](https://www.mtggoldfish.com/deck/8072956) |
| [Izzet Aggro](https://www.mtggoldfish.com/archetype/standard-izzet-aggro-woe) | 21 | [2026-12-15](https://www.mtggoldfish.com/deck/8074677) |
| [Izzet Prowess](https://www.mtggoldfish.com/archetype/standard-izzet-prowess-woe) | 20 | [2026-12-20](https://www.mtggoldfish.com/deck/8079353) |
| [4c Reanimator](https://www.mtggoldfish.com/archetype/standard-4c-reanimator-woe) | 17 | [2026-12-17](https://www.mtggoldfish.com/deck/8075831) |
| [Selesnya Landfall](https://www.mtggoldfish.com/archetype/standard-selesnya-landfall-woe) | 17 | [2026-12-17](https://www.mtggoldfish.com/deck/8075819) |
| [Jeskai Control](https://www.mtggoldfish.com/archetype/standard-jeskai-control-woe) | 16 | [2026-12-15](https://www.mtggoldfish.com/deck/8074466) |
| [Boros Dwarves](https://www.mtggoldfish.com/archetype/standard-boros-dwarves-woe) | 15 | [2026-12-15](https://www.mtggoldfish.com/deck/8074654) |
| [Izzet Mission](https://www.mtggoldfish.com/archetype/standard-izzet-mission-woe) | 14 | [2026-12-18](https://www.mtggoldfish.com/deck/8077180) |
| [Izzet Maestro](https://www.mtggoldfish.com/archetype/standard-izzet-maestro-woe) | 13 | [2026-12-20](https://www.mtggoldfish.com/deck/8079350) |
| [Jeskai Momo](https://www.mtggoldfish.com/archetype/standard-jeskai-momo-woe) | 12 | [2026-12-16](https://www.mtggoldfish.com/deck/8074984) |
| [Gruul Aggro](https://www.mtggoldfish.com/archetype/standard-gruul-aggro-woe) | 10 | [2026-12-17](https://www.mtggoldfish.com/deck/8075840) |
| [Jeskai Artifacts](https://www.mtggoldfish.com/archetype/standard-jeskai-artifacts-woe) | 10 | [2026-10-31](https://www.mtggoldfish.com/deck/8029009) |
| [Boros Tokens](https://www.mtggoldfish.com/archetype/standard-boros-tokens-woe) | 9 | [2026-10-30](https://www.mtggoldfish.com/deck/8022744) |
| [Grixis Control](https://www.mtggoldfish.com/archetype/standard-grixis-control-woe) | 8 | [2026-12-08](https://www.mtggoldfish.com/deck/8068066) |
| [Boros Momo](https://www.mtggoldfish.com/archetype/standard-boros-momo-woe) | 7 | [2026-11-13](https://www.mtggoldfish.com/deck/8041784) |
| [Temur Prowess](https://www.mtggoldfish.com/archetype/standard-temur-prowess-woe) | 6 | [2026-12-22](https://www.mtggoldfish.com/deck/8081011) |
| [Mardu Discard](https://www.mtggoldfish.com/archetype/standard-mardu-discard-woe) | 6 | [2026-11-13](https://www.mtggoldfish.com/deck/8041756) |
| [4c Kona](https://www.mtggoldfish.com/archetype/standard-4c-kona-woe) | 6 | [2026-12-17](https://www.mtggoldfish.com/deck/8075600) |
| [Izzet Looting](https://www.mtggoldfish.com/archetype/standard-izzet-looting-woe) | 6 | [2026-12-14](https://www.mtggoldfish.com/deck/8073745) |
| [Rakdos Discard](https://www.mtggoldfish.com/archetype/standard-rakdos-discard-woe) | 6 | [2026-11-13](https://www.mtggoldfish.com/deck/8041813) |
| [Sultai Reanimator](https://www.mtggoldfish.com/archetype/standard-sultai-reanimator-woe) | 5 | [2026-12-25](https://www.mtggoldfish.com/deck/8082604) |
| [Jeskai Mission](https://www.mtggoldfish.com/archetype/standard-jeskai-mission-woe) | 5 | [2026-12-25](https://www.mtggoldfish.com/deck/8082608) |
| [Golgari Midrange](https://www.mtggoldfish.com/archetype/standard-golgari-midrange-woe) | 5 | [2026-10-31](https://www.mtggoldfish.com/deck/8029042) |
| [Temur Battlecrier Combo](https://www.mtggoldfish.com/archetype/standard-temur-battlecrier-combo-woe) | 4 | [2026-12-25](https://www.mtggoldfish.com/deck/8082620) |
| [Grixis Mission](https://www.mtggoldfish.com/archetype/standard-grixis-mission-woe) | 4 | [2026-12-10](https://www.mtggoldfish.com/deck/8069163) |
| [5c Kona](https://www.mtggoldfish.com/archetype/standard-5c-kona-woe) | 3 | [2026-12-25](https://www.mtggoldfish.com/deck/8083070) |
| [Temur Harmonizer Combo](https://www.mtggoldfish.com/archetype/standard-temur-harmonizer-combo-woe) | 3 | [2026-12-17](https://www.mtggoldfish.com/deck/8075606) |
| [Boros Dragons](https://www.mtggoldfish.com/archetype/standard-boros-dragons-woe) | 3 | [2026-12-24](https://www.mtggoldfish.com/deck/8081940) |
| [Izzet Control](https://www.mtggoldfish.com/archetype/standard-izzet-control-woe) | 2 | [2026-12-17](https://www.mtggoldfish.com/deck/8075582) |
| [Bant Airbending Combo](https://www.mtggoldfish.com/archetype/standard-bant-airbending-combo-woe) | 2 | [2026-11-13](https://www.mtggoldfish.com/deck/8041724) |
| [Selesnya Gearhulk](https://www.mtggoldfish.com/archetype/standard-selesnya-gearhulk-woe) | 2 | [2026-12-16](https://www.mtggoldfish.com/deck/8074858) |
| [Boros Aggro](https://www.mtggoldfish.com/archetype/standard-boros-aggro-woe) | 2 | [2026-12-19](https://www.mtggoldfish.com/deck/8077845) |
| [Temur Kona](https://www.mtggoldfish.com/archetype/standard-temur-kona-woe) | 2 | [2026-12-21](https://www.mtggoldfish.com/deck/8080043) |
| [Selesnya Ouroboroid](https://www.mtggoldfish.com/archetype/standard-selesnya-ouroboroid-woe) | 2 | [2026-12-16](https://www.mtggoldfish.com/deck/8074967) |
| [Grixis Reanimator](https://www.mtggoldfish.com/archetype/standard-grixis-reanimator-woe) | 1 | [2026-12-08](https://www.mtggoldfish.com/deck/8067244) |
| [Mono-Red Control](https://www.mtggoldfish.com/archetype/standard-mono-red-control-woe) | 1 | [2026-12-10](https://www.mtggoldfish.com/deck/8072339) |
| [Rakdos Lizards](https://www.mtggoldfish.com/archetype/standard-rakdos-lizards-woe) | 1 | [2026-10-31](https://www.mtggoldfish.com/deck/8025729) |
| [Dimir Graveyard](https://www.mtggoldfish.com/archetype/standard-dimir-graveyard-woe) | 1 | [2026-12-26](https://www.mtggoldfish.com/deck/8083279) |
| [4c Mission](https://www.mtggoldfish.com/archetype/standard-4c-mission-woe) | 1 | [2026-12-13](https://www.mtggoldfish.com/deck/8072957) |
| [Esper Control](https://www.mtggoldfish.com/archetype/standard-esper-control-woe) | 1 | [2026-12-09](https://www.mtggoldfish.com/deck/8068458) |
| [Temur Spellementals](https://www.mtggoldfish.com/archetype/standard-temur-spellementals-woe) | 1 | [2026-12-12](https://www.mtggoldfish.com/deck/8071501) |
| [Mono-Black Aggro](https://www.mtggoldfish.com/archetype/standard-mono-black-aggro-woe) | 1 | [2026-10-31](https://www.mtggoldfish.com/deck/8029012) |
| [5c Legends](https://www.mtggoldfish.com/archetype/standard-5c-legends-woe) | 1 | [2026-12-12](https://www.mtggoldfish.com/deck/8071506) |
| [Mono-Blue Control](https://www.mtggoldfish.com/archetype/standard-mono-blue-control-woe) | 1 | [2026-11-29](https://www.mtggoldfish.com/deck/8060111) |
| [Mono-White Enchantments](https://www.mtggoldfish.com/archetype/standard-mono-white-enchantments-woe) | 1 | [2026-12-19](https://www.mtggoldfish.com/deck/8077865) |
| [Orzhov Aristocrats](https://www.mtggoldfish.com/archetype/standard-orzhov-aristocrats-woe) | 1 | [2026-12-05](https://www.mtggoldfish.com/deck/8065045) |
| [5c Reanimator](https://www.mtggoldfish.com/archetype/standard-5c-reanimator-woe) | 1 | [2026-12-20](https://www.mtggoldfish.com/deck/8079367) |
| [Selesnya Control](https://www.mtggoldfish.com/archetype/standard-selesnya-control-woe) | 1 | [2026-12-14](https://www.mtggoldfish.com/deck/8073731) |
| [Naya Aggro](https://www.mtggoldfish.com/archetype/standard-naya-aggro-woe) | 1 | [2026-12-17](https://www.mtggoldfish.com/deck/8075604) |
| [Mono-Red Leyline Aggro](https://www.mtggoldfish.com/archetype/standard-mono-red-leyline-aggro-woe) | 1 | [2026-12-24](https://www.mtggoldfish.com/deck/8081945) |
| [Dimir Excruciator](https://www.mtggoldfish.com/archetype/standard-dimir-excruciator-woe) | 1 | [2026-10-30](https://www.mtggoldfish.com/deck/8022755) |
| [Azorius Tempo](https://www.mtggoldfish.com/archetype/standard-azorius-tempo-woe) | 1 | [2026-12-25](https://www.mtggoldfish.com/deck/8083076) |
