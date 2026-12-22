# Spellbench leaderboard: pauper-bo1

- Games: 384 played, 384 rated (forfeits rated as losses: 0; unrated: truncated 0, halted 0)
- Anchor: uniform 2.0.0, fixed at 0.000000 log units (Elo display 1000.0)
- Status: fit_failed (reference_id has no games)
- Rating: anchored Bradley-Terry MM, draws count half, 1 virtual draw(s) per matchup; CI95: paired bootstrap over seat-swapped pairs (2000 replicates, 0 failed, status not_applicable)

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| - | magezero-policy 0.3.0+4c72e7258582 | - | - | - | 384 | 193 | 0 | 191 | 0 |
| - | oh2-r2s1-b512 pauper-v2.0.0 | - | - | - | 0 | 0 | 0 | 0 | 0 |
| - | heuristic 2.0.0 | - | - | - | 0 | 0 | 0 | 0 | 0 |
| - | oh2-r2s1-b512-argmax pauper-v2.0.0 | - | - | - | 0 | 0 | 0 | 0 | 0 |
| - | gorge-ar8 gorge-26257e0eda17/adapter-0.2.0/neutral-0.1.0 | - | - | - | 128 | 66 | 0 | 62 | 0 |
| - | g115 pauper-v2.0.0 | - | - | - | 128 | 73 | 0 | 55 | 0 |
| - | uniform 2.0.0 | - | - | - | 0 | 0 | 0 | 0 | 0 |
| - | c12 pauper-v2.0.0 | - | - | - | 128 | 52 | 0 | 76 | 0 |

## Matchups (W/D/L from bot A's perspective, rated games)

| Bot A | Bot B | Games | A wins | Draws | B wins | A score | A score CI95 | Sign test p |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| magezero-policy | gorge-ar8 | 128 | 62 | 0 | 66 | 0.4844 | [0.4141, 0.5625] | 0.8388 |
| magezero-policy | g115 | 128 | 55 | 0 | 73 | 0.4297 | [0.3516, 0.5078] | 0.1221 |
| magezero-policy | c12 | 128 | 76 | 0 | 52 | 0.5938 | [0.5156, 0.6641] | 0.0227 |

## Subratings by training-style tag

### tag: baseline

skipped: fewer_than_two_bots

### tag: heuristic

skipped: no_rated_games

### tag: reinforcement-learning

| Bot | Rating | Elo | Games | W | D | L |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| g115 pauper-v2.0.0 | 0.280902 | 1048.8 | 128 | 73 | 0 | 55 |
| magezero-policy 0.3.0+4c72e7258582 | 0.000000 | 1000.0 | 256 | 131 | 0 | 125 |
| c12 pauper-v2.0.0 | -0.376478 | 934.6 | 128 | 52 | 0 | 76 |


## Deck grid

### Deck vs deck: all games

Row deck's score in percent over complete pairs (games in parentheses).

| Deck | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Wildfire | - | 8 (12) | 25 (12) | 33 (12) | 75 (12) | 17 (12) | 33 (12) | 0 (12) |
| Rally | 92 (12) | - | 58 (12) | 92 (12) | 100 (12) | 100 (12) | 75 (12) | 75 (12) |
| Affinity | 75 (12) | 42 (12) | - | 75 (12) | 83 (12) | 25 (12) | 58 (12) | 50 (12) |
| Elves | 67 (12) | 8 (12) | 25 (12) | - | 100 (12) | 50 (12) | 100 (12) | 58 (12) |
| Spy | 25 (12) | 0 (12) | 17 (12) | 0 (12) | - | 0 (12) | 33 (12) | 0 (12) |
| Burn | 83 (12) | 0 (12) | 75 (12) | 50 (12) | 100 (12) | - | 75 (12) | 42 (12) |
| CawGates | 67 (12) | 25 (12) | 42 (12) | 0 (12) | 67 (12) | 25 (12) | - | 25 (12) |
| Faeries | 100 (12) | 25 (12) | 50 (12) | 42 (12) | 100 (12) | 58 (12) | 75 (12) | - |

| Deck | Elo | CI95 (Elo) |
| --- | ---: | --- |
| Rally | 1758.6 | [1699.8, 1835.3] |
| Faeries | 1601.3 | [1550.0, 1659.2] |
| Burn | 1576.6 | [1524.9, 1630.7] |
| Affinity | 1560.4 | [1493.5, 1626.6] |
| Elves | 1560.4 | [1511.8, 1613.8] |
| CawGates | 1405.8 | [1337.4, 1472.4] |
| Wildfire | 1343.7 | [1273.1, 1410.1] |
| Spy | 1193.1 | [1101.0, 1256.7] |

Transitivity: observed scores differ from the deck ratings' predictions by 13.2 points RMS.

### Deck vs deck: strong pilots (top half of the table)

- Status: skipped (fewer than four rated bots)

### Robustness: score by own deck

| Bot | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| magezero-policy | 25 | 73 | 54 | 52 | 8 | 58 | 52 | 79 |
| gorge-ar8 | 25 | 94 | 62 | 62 | 25 | 69 | 38 | 38 |
| g115 | 62 | 94 | 75 | 69 | 25 | 75 | 12 | 44 |
| c12 | 19 | 75 | 44 | 56 | 19 | 38 | 19 | 56 |

### Robustness: score by opponent's deck

| Bot | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| magezero-policy | 65 | 12 | 40 | 38 | 77 | 40 | 77 | 54 |
| gorge-ar8 | 69 | 44 | 81 | 38 | 88 | 31 | 44 | 19 |
| g115 | 94 | 31 | 44 | 56 | 88 | 44 | 69 | 31 |
| c12 | 62 | 6 | 12 | 50 | 100 | 50 | 31 | 12 |

## Halts and truncations after each bot's selection

| Bot | Games | Halts | Halt rate | Truncations | Truncation rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| magezero-policy 0.3.0+4c72e7258582 | 384 | 0 | 0.000 | 0 | 0.000 |
| oh2-r2s1-b512 pauper-v2.0.0 | 0 | 0 | - | 0 | - |
| heuristic 2.0.0 | 0 | 0 | - | 0 | - |
| oh2-r2s1-b512-argmax pauper-v2.0.0 | 0 | 0 | - | 0 | - |
| gorge-ar8 gorge-26257e0eda17/adapter-0.2.0/neutral-0.1.0 | 128 | 0 | 0.000 | 0 | 0.000 |
| g115 pauper-v2.0.0 | 128 | 0 | 0.000 | 0 | 0.000 |
| uniform 2.0.0 | 0 | 0 | - | 0 | - |
| c12 pauper-v2.0.0 | 128 | 0 | 0.000 | 0 | 0.000 |

## Notes

- natural results and forfeits are rated (a forfeit is a loss for the forfeiting bot); truncated and halted games are excluded
- games/W/D/L count seat-games: a mirror game is two seat-games for the same bot
- the Bradley-Terry fit excludes mirror matchups
- prior: each rated matchup adds one virtual drawn game to the fit and every bootstrap refit
- ratings, matchup scores, intervals, and sign tests use complete seat-swapped pairs; W/D/L counts every rated game
- the paired bootstrap resamples seat-swapped pairs within each matchup; the two games of a pair have independent game secrets
- subratings per training-style tag are a filtered recomputation over the same ledger
- Elo display = rating * 400 / ln(10) + 1000; the anchor displays at exactly 1000
- fixed-point integers: rating_log_units_e6 = rating * 1e6, elo_milli = Elo * 1e3
- no per-deck ratings are published on this board: each matchup plays too few pairs of one deck pairing to rate a deck's games on their own; scores by deck are in the deck grid
- halt and truncation rates count the games halted or truncated right after the bot's own selection, over every game it played
- off-mirror games only; the unit is the seat-swapped pair, which gives each bot both decks
- scores are the earlier deck's, over complete pairs; W/D/L counts every rated game
- strong pilots: games where both bots rank in the top half of the overall table
- deck ratings: anchored Bradley-Terry over decks, one virtual draw per pairing, centered so the average deck is Elo 1500
- predicted scores come from the deck ratings; residual_rms_e6 measures how far the matrix is from transitive
- robustness: rated games by own deck and by opponent deck, self-play excluded, mirrors included
