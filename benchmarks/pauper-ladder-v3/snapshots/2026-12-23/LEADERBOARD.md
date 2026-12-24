# Spellbench leaderboard: pauper-bo1

- Games: 3840 played, 3840 rated (forfeits rated as losses: 0; unrated: truncated 0, halted 0)
- Anchor: uniform 2.0.0, fixed at 0.000000 log units (Elo display 1000.0)
- Status: ok
- Rating: anchored Bradley-Terry MM, draws count half, 1 virtual draw(s) per matchup; CI95: paired bootstrap over seat-swapped pairs (2000 replicates, 0 failed, status ok)

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | fmw120b-q3c-d1-l1-u1347680 pauper-v2.0.0 | 3.787993 | 1658.0 | [1597.7, 1724.7] | 384 | 307 | 0 | 77 | 0 |
| 2 | fmw120b-q3c-u0165248 pauper-v2.0.0 | 3.561447 | 1618.7 | [1560.1, 1678.9] | 384 | 292 | 0 | 92 | 0 |
| 3 | chains-a-c4-u1048576 pauper-v2.0.0 | 3.147643 | 1546.8 | [1491.5, 1605.7] | 384 | 260 | 0 | 124 | 0 |
| 4 | oh2-r2s1-b512-argmax pauper-v2.0.0 | 2.567655 | 1446.0 | [1395.0, 1498.8] | 896 | 417 | 0 | 479 | 0 |
| 5 | oh2-r2s1-b512 pauper-v2.0.0 | 2.564057 | 1445.4 | [1395.8, 1497.8] | 1024 | 514 | 0 | 510 | 0 |
| 6 | oh2-r2s1-b512-s4a-16k-k4 pauper-v2.0.0 | 2.289249 | 1397.7 | [1340.2, 1454.2] | 384 | 181 | 0 | 203 | 0 |
| 7 | g115 pauper-v2.0.0 | 2.079859 | 1361.3 | [1316.3, 1409.0] | 1280 | 565 | 0 | 715 | 0 |
| 8 | magezero-policy 0.3.0+4c72e7258582 | 1.722070 | 1299.2 | [1247.6, 1353.1] | 384 | 193 | 0 | 191 | 0 |
| 9 | gorge-ar8 gorge-26257e0eda17/adapter-0.2.0/neutral-0.1.0 | 1.657306 | 1287.9 | [1245.8, 1332.4] | 896 | 452 | 0 | 444 | 0 |
| 10 | c12 pauper-v2.0.0 | 1.399002 | 1243.0 | [1201.6, 1289.0] | 768 | 364 | 0 | 404 | 0 |
| 11 | heuristic 2.0.0 | 0.937348 | 1162.8 | [1122.0, 1207.4] | 512 | 214 | 0 | 298 | 0 |
| 12 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 384 | 81 | 0 | 303 | 0 |

## Matchups (W/D/L from bot A's perspective, rated games)

| Bot A | Bot B | Games | A wins | Draws | B wins | A score | A score CI95 | Sign test p |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| magezero-policy | gorge-ar8 | 128 | 62 | 0 | 66 | 0.4844 | [0.4141, 0.5625] | 0.8388 |
| magezero-policy | g115 | 128 | 55 | 0 | 73 | 0.4297 | [0.3516, 0.5078] | 0.1221 |
| magezero-policy | c12 | 128 | 76 | 0 | 52 | 0.5938 | [0.5156, 0.6641] | 0.0227 |
| oh2-r2s1-b512 | oh2-r2s1-b512-argmax | 128 | 65 | 0 | 63 | 0.5078 | [0.4375, 0.5859] | 1.0000 |
| oh2-r2s1-b512 | fmw120b-q3c-d1-l1-u1347680 | 128 | 31 | 0 | 97 | 0.2422 | [0.1719, 0.3125] | 0.0000 |
| oh2-r2s1-b512 | gorge-ar8 | 128 | 86 | 0 | 42 | 0.6719 | [0.6016, 0.7422] | 0.0001 |
| oh2-r2s1-b512 | g115 | 128 | 77 | 0 | 51 | 0.6016 | [0.5234, 0.6797] | 0.0241 |
| oh2-r2s1-b512 | oh2-r2s1-b512-s4a-16k-k4 | 128 | 74 | 0 | 54 | 0.5781 | [0.5000, 0.6562] | 0.0755 |
| oh2-r2s1-b512 | chains-a-c4-u1048576 | 128 | 44 | 0 | 84 | 0.3438 | [0.2734, 0.4219] | 0.0003 |
| oh2-r2s1-b512 | c12 | 128 | 102 | 0 | 26 | 0.7969 | [0.7266, 0.8594] | 0.0000 |
| oh2-r2s1-b512 | fmw120b-q3c-u0165248 | 128 | 35 | 0 | 93 | 0.2734 | [0.2031, 0.3438] | 0.0000 |
| heuristic | gorge-ar8 | 128 | 37 | 0 | 91 | 0.2891 | [0.2266, 0.3516] | 0.0000 |
| heuristic | g115 | 128 | 38 | 0 | 90 | 0.2969 | [0.2266, 0.3672] | 0.0000 |
| heuristic | uniform | 128 | 91 | 0 | 37 | 0.7109 | [0.6406, 0.7812] | 0.0000 |
| heuristic | c12 | 128 | 48 | 0 | 80 | 0.3750 | [0.3047, 0.4375] | 0.0009 |
| oh2-r2s1-b512-argmax | fmw120b-q3c-d1-l1-u1347680 | 128 | 29 | 0 | 99 | 0.2266 | [0.1484, 0.3047] | 0.0000 |
| oh2-r2s1-b512-argmax | gorge-ar8 | 128 | 103 | 0 | 25 | 0.8047 | [0.7422, 0.8672] | 0.0000 |
| oh2-r2s1-b512-argmax | g115 | 128 | 79 | 0 | 49 | 0.6172 | [0.5469, 0.6875] | 0.0041 |
| oh2-r2s1-b512-argmax | oh2-r2s1-b512-s4a-16k-k4 | 128 | 69 | 0 | 59 | 0.5391 | [0.4531, 0.6172] | 0.4583 |
| oh2-r2s1-b512-argmax | chains-a-c4-u1048576 | 128 | 46 | 0 | 82 | 0.3594 | [0.2891, 0.4297] | 0.0009 |
| oh2-r2s1-b512-argmax | fmw120b-q3c-u0165248 | 128 | 28 | 0 | 100 | 0.2188 | [0.1484, 0.2891] | 0.0000 |
| fmw120b-q3c-d1-l1-u1347680 | g115 | 128 | 111 | 0 | 17 | 0.8672 | [0.8125, 0.9141] | 0.0000 |
| gorge-ar8 | g115 | 128 | 48 | 0 | 80 | 0.3750 | [0.2969, 0.4609] | 0.0090 |
| gorge-ar8 | uniform | 128 | 112 | 0 | 16 | 0.8750 | [0.8203, 0.9219] | 0.0000 |
| gorge-ar8 | c12 | 128 | 68 | 0 | 60 | 0.5312 | [0.4531, 0.6094] | 0.5572 |
| g115 | oh2-r2s1-b512-s4a-16k-k4 | 128 | 60 | 0 | 68 | 0.4688 | [0.3906, 0.5469] | 0.5716 |
| g115 | chains-a-c4-u1048576 | 128 | 34 | 0 | 94 | 0.2656 | [0.1953, 0.3438] | 0.0000 |
| g115 | c12 | 128 | 82 | 0 | 46 | 0.6406 | [0.5703, 0.7109] | 0.0003 |
| g115 | fmw120b-q3c-u0165248 | 128 | 29 | 0 | 99 | 0.2266 | [0.1562, 0.2969] | 0.0000 |
| uniform | c12 | 128 | 28 | 0 | 100 | 0.2188 | [0.1484, 0.2969] | 0.0000 |

## Subratings by training-style tag

### tag: baseline

skipped: fewer_than_two_bots

### tag: heuristic

| Bot | Rating | Elo | Games | W | D | L |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| gorge-ar8 gorge-26257e0eda17/adapter-0.2.0/neutral-0.1.0 | 0.891998 | 1155.0 | 128 | 91 | 0 | 37 |
| heuristic 2.0.0 | 0.000000 | 1000.0 | 128 | 37 | 0 | 91 |

### tag: reinforcement-learning

| Bot | Rating | Elo | Games | W | D | L |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| fmw120b-q3c-d1-l1-u1347680 pauper-v2.0.0 | 1.971359 | 1342.5 | 384 | 307 | 0 | 77 |
| fmw120b-q3c-u0165248 pauper-v2.0.0 | 1.745100 | 1303.2 | 384 | 292 | 0 | 92 |
| chains-a-c4-u1048576 pauper-v2.0.0 | 1.331940 | 1231.4 | 384 | 260 | 0 | 124 |
| oh2-r2s1-b512 pauper-v2.0.0 | 0.774809 | 1134.6 | 896 | 428 | 0 | 468 |
| oh2-r2s1-b512-argmax pauper-v2.0.0 | 0.696129 | 1120.9 | 768 | 314 | 0 | 454 |
| oh2-r2s1-b512-s4a-16k-k4 pauper-v2.0.0 | 0.475310 | 1082.6 | 384 | 181 | 0 | 203 |
| g115 pauper-v2.0.0 | 0.298732 | 1051.9 | 1024 | 395 | 0 | 629 |
| magezero-policy 0.3.0+4c72e7258582 | 0.000000 | 1000.0 | 256 | 131 | 0 | 125 |
| c12 pauper-v2.0.0 | -0.394595 | 931.5 | 384 | 124 | 0 | 260 |

### tag: search

skipped: fewer_than_two_bots


## Deck grid

### Deck vs deck: all games

Row deck's score in percent over complete pairs (games in parentheses).

| Deck | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Wildfire | - | 14 (120) | 41 (120) | 32 (120) | 67 (120) | 35 (120) | 44 (120) | 34 (120) |
| Rally | 86 (120) | - | 72 (120) | 72 (120) | 87 (120) | 78 (120) | 83 (120) | 84 (120) |
| Affinity | 59 (120) | 28 (120) | - | 44 (120) | 69 (120) | 49 (120) | 66 (120) | 45 (120) |
| Elves | 68 (120) | 28 (120) | 56 (120) | - | 85 (120) | 55 (120) | 77 (120) | 62 (120) |
| Spy | 33 (120) | 13 (120) | 31 (120) | 15 (120) | - | 28 (120) | 33 (120) | 22 (120) |
| Burn | 65 (120) | 22 (120) | 51 (120) | 45 (120) | 72 (120) | - | 54 (120) | 42 (120) |
| CawGates | 56 (120) | 17 (120) | 34 (120) | 23 (120) | 67 (120) | 46 (120) | - | 35 (120) |
| Faeries | 66 (120) | 16 (120) | 55 (120) | 38 (120) | 78 (120) | 58 (120) | 65 (120) | - |

| Deck | Elo | CI95 (Elo) |
| --- | ---: | --- |
| Rally | 1719.4 | [1696.9, 1743.3] |
| Elves | 1575.7 | [1555.9, 1596.2] |
| Faeries | 1522.1 | [1502.9, 1540.9] |
| Affinity | 1508.0 | [1488.3, 1527.9] |
| Burn | 1500.9 | [1481.5, 1521.4] |
| CawGates | 1429.8 | [1409.8, 1448.7] |
| Wildfire | 1420.1 | [1401.3, 1438.8] |
| Spy | 1323.8 | [1301.0, 1343.9] |

Transitivity: observed scores differ from the deck ratings' predictions by 4.0 points RMS.

### Deck vs deck: strong pilots (top half of the table)

Row deck's score in percent over complete pairs (games in parentheses).

| Deck | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Wildfire | - | 17 (36) | 50 (36) | 28 (36) | 67 (36) | 31 (36) | 33 (36) | 36 (36) |
| Rally | 83 (36) | - | 81 (36) | 67 (36) | 78 (36) | 72 (36) | 81 (36) | 78 (36) |
| Affinity | 50 (36) | 19 (36) | - | 44 (36) | 44 (36) | 58 (36) | 67 (36) | 44 (36) |
| Elves | 72 (36) | 33 (36) | 56 (36) | - | 86 (36) | 53 (36) | 75 (36) | 78 (36) |
| Spy | 33 (36) | 22 (36) | 56 (36) | 14 (36) | - | 28 (36) | 28 (36) | 33 (36) |
| Burn | 69 (36) | 28 (36) | 42 (36) | 47 (36) | 72 (36) | - | 47 (36) | 42 (36) |
| CawGates | 67 (36) | 19 (36) | 33 (36) | 25 (36) | 72 (36) | 53 (36) | - | 53 (36) |
| Faeries | 64 (36) | 22 (36) | 56 (36) | 22 (36) | 67 (36) | 58 (36) | 47 (36) | - |

| Deck | Elo | CI95 (Elo) |
| --- | ---: | --- |
| Rally | 1682.6 | [1645.1, 1724.6] |
| Elves | 1593.3 | [1559.1, 1627.6] |
| Burn | 1496.1 | [1462.7, 1529.3] |
| Faeries | 1486.1 | [1450.9, 1521.6] |
| Affinity | 1478.6 | [1446.7, 1509.2] |
| CawGates | 1473.6 | [1441.0, 1506.3] |
| Wildfire | 1417.6 | [1386.3, 1449.5] |
| Spy | 1372.0 | [1337.5, 1403.0] |

Transitivity: observed scores differ from the deck ratings' predictions by 8.5 points RMS.

### Robustness: score by own deck

| Bot | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fmw120b-q3c-d1-l1-u1347680 | 83 | 92 | 71 | 88 | 60 | 85 | 71 | 90 |
| fmw120b-q3c-u0165248 | 69 | 90 | 71 | 88 | 65 | 71 | 77 | 79 |
| chains-a-c4-u1048576 | 54 | 90 | 73 | 77 | 46 | 73 | 67 | 62 |
| oh2-r2s1-b512-argmax | 38 | 74 | 37 | 56 | 28 | 53 | 42 | 46 |
| oh2-r2s1-b512 | 42 | 77 | 48 | 59 | 31 | 52 | 49 | 45 |
| oh2-r2s1-b512-s4a-16k-k4 | 38 | 62 | 46 | 67 | 46 | 31 | 46 | 42 |
| g115 | 39 | 76 | 53 | 59 | 17 | 57 | 11 | 42 |
| magezero-policy | 25 | 73 | 54 | 52 | 8 | 58 | 52 | 79 |
| gorge-ar8 | 38 | 87 | 55 | 57 | 24 | 42 | 46 | 54 |
| c12 | 35 | 82 | 53 | 54 | 22 | 49 | 31 | 52 |
| heuristic | 22 | 64 | 52 | 56 | 20 | 20 | 42 | 58 |
| uniform | 6 | 42 | 17 | 31 | 6 | 15 | 17 | 35 |

### Robustness: score by opponent's deck

| Bot | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fmw120b-q3c-d1-l1-u1347680 | 92 | 52 | 83 | 75 | 90 | 77 | 94 | 77 |
| fmw120b-q3c-u0165248 | 92 | 52 | 77 | 67 | 92 | 77 | 88 | 65 |
| chains-a-c4-u1048576 | 75 | 38 | 67 | 54 | 88 | 69 | 75 | 77 |
| oh2-r2s1-b512-argmax | 58 | 20 | 44 | 32 | 70 | 50 | 51 | 48 |
| oh2-r2s1-b512 | 61 | 20 | 50 | 40 | 66 | 50 | 63 | 52 |
| oh2-r2s1-b512-s4a-16k-k4 | 52 | 17 | 50 | 19 | 81 | 40 | 60 | 58 |
| g115 | 53 | 18 | 46 | 40 | 62 | 42 | 51 | 41 |
| magezero-policy | 65 | 12 | 40 | 38 | 77 | 40 | 77 | 54 |
| gorge-ar8 | 62 | 30 | 54 | 41 | 73 | 44 | 56 | 43 |
| c12 | 59 | 24 | 38 | 40 | 79 | 51 | 56 | 32 |
| heuristic | 48 | 12 | 42 | 34 | 70 | 44 | 48 | 34 |
| uniform | 27 | 4 | 15 | 10 | 42 | 38 | 23 | 10 |

## Halts and truncations after each bot's selection

| Bot | Games | Halts | Halt rate | Truncations | Truncation rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| fmw120b-q3c-d1-l1-u1347680 pauper-v2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| fmw120b-q3c-u0165248 pauper-v2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| chains-a-c4-u1048576 pauper-v2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| oh2-r2s1-b512-argmax pauper-v2.0.0 | 896 | 0 | 0.000 | 0 | 0.000 |
| oh2-r2s1-b512 pauper-v2.0.0 | 1024 | 0 | 0.000 | 0 | 0.000 |
| oh2-r2s1-b512-s4a-16k-k4 pauper-v2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| g115 pauper-v2.0.0 | 1280 | 0 | 0.000 | 0 | 0.000 |
| magezero-policy 0.3.0+4c72e7258582 | 384 | 0 | 0.000 | 0 | 0.000 |
| gorge-ar8 gorge-26257e0eda17/adapter-0.2.0/neutral-0.1.0 | 896 | 0 | 0.000 | 0 | 0.000 |
| c12 pauper-v2.0.0 | 768 | 0 | 0.000 | 0 | 0.000 |
| heuristic 2.0.0 | 512 | 0 | 0.000 | 0 | 0.000 |
| uniform 2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |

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
- Ladder rating: the references (rungs) play the rungs nearest them in rating and each entrant plays the rungs named for it, so ratings connect through overlapping matchups. Unplayed head-to-head matchups are not measured; matchup-specific strengths can differ from the ranking. Compatible earlier evaluations are reused, so this is a dated model measurement. Elo and its interval can change when the combined results are refitted without replaying earlier games.
- Evaluation versions by block: pauper-ladder-v3.1.0 (extensions: x_kernel_flat_v4, x_public_history_v1, x_kernel_infoset_v1) for the 3 blocks of oh2-r2s1-b512-s4a-16k-k4; pauper-ladder-v3.0.0 (extensions: x_kernel_flat_v4, x_public_history_v1) for the other 27 blocks.
- off-mirror games only; the unit is the seat-swapped pair, which gives each bot both decks
- scores are the earlier deck's, over complete pairs; W/D/L counts every rated game
- strong pilots: games where both bots rank in the top half of the overall table
- deck ratings: anchored Bradley-Terry over decks, one virtual draw per pairing, centered so the average deck is Elo 1500
- predicted scores come from the deck ratings; residual_rms_e6 measures how far the matrix is from transitive
- robustness: rated games by own deck and by opponent deck, self-play excluded, mirrors included
