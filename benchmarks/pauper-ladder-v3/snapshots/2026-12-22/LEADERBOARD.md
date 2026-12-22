# Spellbench leaderboard: pauper-bo1

- Games: 3456 played, 3456 rated (forfeits rated as losses: 0; unrated: truncated 0, halted 0)
- Anchor: uniform 2.0.0, fixed at 0.000000 log units (Elo display 1000.0)
- Status: ok
- Rating: anchored Bradley-Terry MM, draws count half, 1 virtual draw(s) per matchup; CI95: paired bootstrap over seat-swapped pairs (2000 replicates, 0 failed, status ok)

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | fmw120b-q3c-u0165248 pauper-v2.0.0 | 3.557232 | 1618.0 | [1556.9, 1680.0] | 384 | 292 | 0 | 92 | 0 |
| 2 | chains-a-c4-u1048576 pauper-v2.0.0 | 3.143648 | 1546.1 | [1486.9, 1607.4] | 384 | 260 | 0 | 124 | 0 |
| 3 | oh2-r2s1-b512-argmax pauper-v2.0.0 | 2.563788 | 1445.4 | [1394.3, 1497.0] | 768 | 388 | 0 | 380 | 0 |
| 4 | oh2-r2s1-b512 pauper-v2.0.0 | 2.551553 | 1443.2 | [1394.9, 1494.6] | 896 | 483 | 0 | 413 | 0 |
| 5 | oh2-r2s1-b512-s4a-16k-k4 pauper-v2.0.0 | 2.285846 | 1397.1 | [1341.1, 1456.8] | 384 | 181 | 0 | 203 | 0 |
| 6 | g115 pauper-v2.0.0 | 2.085947 | 1362.4 | [1315.3, 1411.0] | 1152 | 548 | 0 | 604 | 0 |
| 7 | magezero-policy 0.3.0+4c72e7258582 | 1.723615 | 1299.4 | [1248.2, 1350.6] | 384 | 193 | 0 | 191 | 0 |
| 8 | gorge-ar8 gorge-26257e0eda17/adapter-0.2.0/neutral-0.1.0 | 1.656364 | 1287.7 | [1245.8, 1332.9] | 896 | 452 | 0 | 444 | 0 |
| 9 | c12 pauper-v2.0.0 | 1.398580 | 1243.0 | [1197.4, 1287.2] | 768 | 364 | 0 | 404 | 0 |
| 10 | heuristic 2.0.0 | 0.938305 | 1163.0 | [1121.9, 1208.2] | 512 | 214 | 0 | 298 | 0 |
| 11 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 384 | 81 | 0 | 303 | 0 |

## Matchups (W/D/L from bot A's perspective, rated games)

| Bot A | Bot B | Games | A wins | Draws | B wins | A score | A score CI95 | Sign test p |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| magezero-policy | gorge-ar8 | 128 | 62 | 0 | 66 | 0.4844 | [0.4141, 0.5625] | 0.8388 |
| magezero-policy | g115 | 128 | 55 | 0 | 73 | 0.4297 | [0.3516, 0.5078] | 0.1221 |
| magezero-policy | c12 | 128 | 76 | 0 | 52 | 0.5938 | [0.5156, 0.6641] | 0.0227 |
| oh2-r2s1-b512 | oh2-r2s1-b512-argmax | 128 | 65 | 0 | 63 | 0.5078 | [0.4375, 0.5859] | 1.0000 |
| oh2-r2s1-b512 | gorge-ar8 | 128 | 86 | 0 | 42 | 0.6719 | [0.6016, 0.7422] | 0.0001 |
| oh2-r2s1-b512 | g115 | 128 | 77 | 0 | 51 | 0.6016 | [0.5234, 0.6797] | 0.0241 |
| oh2-r2s1-b512 | oh2-r2s1-b512-s4a-16k-k4 | 128 | 74 | 0 | 54 | 0.5781 | [0.5000, 0.6562] | 0.0755 |
| oh2-r2s1-b512 | chains-a-c4-u1048576 | 128 | 44 | 0 | 84 | 0.3438 | [0.2656, 0.4219] | 0.0003 |
| oh2-r2s1-b512 | c12 | 128 | 102 | 0 | 26 | 0.7969 | [0.7266, 0.8594] | 0.0000 |
| oh2-r2s1-b512 | fmw120b-q3c-u0165248 | 128 | 35 | 0 | 93 | 0.2734 | [0.2031, 0.3438] | 0.0000 |
| heuristic | gorge-ar8 | 128 | 37 | 0 | 91 | 0.2891 | [0.2344, 0.3516] | 0.0000 |
| heuristic | g115 | 128 | 38 | 0 | 90 | 0.2969 | [0.2266, 0.3594] | 0.0000 |
| heuristic | uniform | 128 | 91 | 0 | 37 | 0.7109 | [0.6406, 0.7812] | 0.0000 |
| heuristic | c12 | 128 | 48 | 0 | 80 | 0.3750 | [0.3125, 0.4375] | 0.0009 |
| oh2-r2s1-b512-argmax | gorge-ar8 | 128 | 103 | 0 | 25 | 0.8047 | [0.7500, 0.8672] | 0.0000 |
| oh2-r2s1-b512-argmax | g115 | 128 | 79 | 0 | 49 | 0.6172 | [0.5469, 0.6875] | 0.0041 |
| oh2-r2s1-b512-argmax | oh2-r2s1-b512-s4a-16k-k4 | 128 | 69 | 0 | 59 | 0.5391 | [0.4531, 0.6172] | 0.4583 |
| oh2-r2s1-b512-argmax | chains-a-c4-u1048576 | 128 | 46 | 0 | 82 | 0.3594 | [0.2812, 0.4297] | 0.0009 |
| oh2-r2s1-b512-argmax | fmw120b-q3c-u0165248 | 128 | 28 | 0 | 100 | 0.2188 | [0.1484, 0.2969] | 0.0000 |
| gorge-ar8 | g115 | 128 | 48 | 0 | 80 | 0.3750 | [0.2891, 0.4609] | 0.0090 |
| gorge-ar8 | uniform | 128 | 112 | 0 | 16 | 0.8750 | [0.8281, 0.9297] | 0.0000 |
| gorge-ar8 | c12 | 128 | 68 | 0 | 60 | 0.5312 | [0.4531, 0.6094] | 0.5572 |
| g115 | oh2-r2s1-b512-s4a-16k-k4 | 128 | 60 | 0 | 68 | 0.4688 | [0.3906, 0.5547] | 0.5716 |
| g115 | chains-a-c4-u1048576 | 128 | 34 | 0 | 94 | 0.2656 | [0.1875, 0.3438] | 0.0000 |
| g115 | c12 | 128 | 82 | 0 | 46 | 0.6406 | [0.5781, 0.7031] | 0.0003 |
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
| fmw120b-q3c-u0165248 pauper-v2.0.0 | 1.732940 | 1301.0 | 384 | 292 | 0 | 92 |
| chains-a-c4-u1048576 pauper-v2.0.0 | 1.320092 | 1229.3 | 384 | 260 | 0 | 124 |
| oh2-r2s1-b512 pauper-v2.0.0 | 0.756611 | 1131.4 | 768 | 397 | 0 | 371 |
| oh2-r2s1-b512-argmax pauper-v2.0.0 | 0.677360 | 1117.7 | 640 | 285 | 0 | 355 |
| oh2-r2s1-b512-s4a-16k-k4 pauper-v2.0.0 | 0.464290 | 1080.7 | 384 | 181 | 0 | 203 |
| g115 pauper-v2.0.0 | 0.302500 | 1052.5 | 896 | 378 | 0 | 518 |
| magezero-policy 0.3.0+4c72e7258582 | 0.000000 | 1000.0 | 256 | 131 | 0 | 125 |
| c12 pauper-v2.0.0 | -0.398425 | 930.8 | 384 | 124 | 0 | 260 |

### tag: search

skipped: fewer_than_two_bots


## Deck grid

### Deck vs deck: all games

Row deck's score in percent over complete pairs (games in parentheses).

| Deck | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Wildfire | - | 12 (108) | 39 (108) | 31 (108) | 68 (108) | 35 (108) | 44 (108) | 32 (108) |
| Rally | 88 (108) | - | 73 (108) | 72 (108) | 85 (108) | 80 (108) | 83 (108) | 86 (108) |
| Affinity | 61 (108) | 27 (108) | - | 44 (108) | 71 (108) | 52 (108) | 66 (108) | 45 (108) |
| Elves | 69 (108) | 28 (108) | 56 (108) | - | 85 (108) | 56 (108) | 77 (108) | 65 (108) |
| Spy | 32 (108) | 15 (108) | 29 (108) | 15 (108) | - | 27 (108) | 31 (108) | 19 (108) |
| Burn | 65 (108) | 20 (108) | 48 (108) | 44 (108) | 73 (108) | - | 55 (108) | 44 (108) |
| CawGates | 56 (108) | 17 (108) | 34 (108) | 23 (108) | 69 (108) | 45 (108) | - | 36 (108) |
| Faeries | 68 (108) | 14 (108) | 55 (108) | 35 (108) | 81 (108) | 56 (108) | 64 (108) | - |

| Deck | Elo | CI95 (Elo) |
| --- | ---: | --- |
| Rally | 1728.2 | [1702.7, 1755.5] |
| Elves | 1579.4 | [1559.5, 1600.9] |
| Faeries | 1519.5 | [1499.7, 1539.1] |
| Affinity | 1514.2 | [1492.8, 1534.9] |
| Burn | 1497.6 | [1478.4, 1519.0] |
| CawGates | 1431.4 | [1410.6, 1451.9] |
| Wildfire | 1414.2 | [1393.1, 1434.4] |
| Spy | 1315.4 | [1290.5, 1337.9] |

Transitivity: observed scores differ from the deck ratings' predictions by 4.1 points RMS.

### Deck vs deck: strong pilots (top half of the table)

Row deck's score in percent over complete pairs (games in parentheses).

| Deck | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Wildfire | - | 12 (48) | 52 (48) | 27 (48) | 65 (48) | 33 (48) | 44 (48) | 40 (48) |
| Rally | 88 (48) | - | 77 (48) | 67 (48) | 75 (48) | 79 (48) | 85 (48) | 88 (48) |
| Affinity | 48 (48) | 23 (48) | - | 42 (48) | 62 (48) | 52 (48) | 71 (48) | 44 (48) |
| Elves | 73 (48) | 33 (48) | 58 (48) | - | 85 (48) | 54 (48) | 77 (48) | 75 (48) |
| Spy | 35 (48) | 25 (48) | 38 (48) | 15 (48) | - | 27 (48) | 31 (48) | 29 (48) |
| Burn | 67 (48) | 21 (48) | 48 (48) | 46 (48) | 73 (48) | - | 52 (48) | 50 (48) |
| CawGates | 56 (48) | 15 (48) | 29 (48) | 23 (48) | 69 (48) | 48 (48) | - | 50 (48) |
| Faeries | 60 (48) | 12 (48) | 56 (48) | 25 (48) | 71 (48) | 50 (48) | 50 (48) | - |

| Deck | Elo | CI95 (Elo) |
| --- | ---: | --- |
| Rally | 1709.8 | [1675.8, 1748.6] |
| Elves | 1598.3 | [1566.2, 1631.5] |
| Burn | 1503.7 | [1472.5, 1536.4] |
| Affinity | 1490.3 | [1458.8, 1521.0] |
| Faeries | 1474.9 | [1444.0, 1505.8] |
| CawGates | 1442.1 | [1409.7, 1469.4] |
| Wildfire | 1426.5 | [1396.1, 1455.2] |
| Spy | 1354.4 | [1322.6, 1384.7] |

Transitivity: observed scores differ from the deck ratings' predictions by 6.6 points RMS.

### Robustness: score by own deck

| Bot | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fmw120b-q3c-u0165248 | 69 | 90 | 71 | 88 | 65 | 71 | 77 | 79 |
| chains-a-c4-u1048576 | 54 | 90 | 73 | 77 | 46 | 73 | 67 | 62 |
| oh2-r2s1-b512-argmax | 42 | 78 | 41 | 60 | 30 | 56 | 47 | 50 |
| oh2-r2s1-b512 | 46 | 79 | 52 | 63 | 33 | 56 | 55 | 46 |
| oh2-r2s1-b512-s4a-16k-k4 | 38 | 62 | 46 | 67 | 46 | 31 | 46 | 42 |
| g115 | 43 | 80 | 57 | 63 | 19 | 61 | 12 | 46 |
| magezero-policy | 25 | 73 | 54 | 52 | 8 | 58 | 52 | 79 |
| gorge-ar8 | 38 | 87 | 55 | 57 | 24 | 42 | 46 | 54 |
| c12 | 35 | 82 | 53 | 54 | 22 | 49 | 31 | 52 |
| heuristic | 22 | 64 | 52 | 56 | 20 | 20 | 42 | 58 |
| uniform | 6 | 42 | 17 | 31 | 6 | 15 | 17 | 35 |

### Robustness: score by opponent's deck

| Bot | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fmw120b-q3c-u0165248 | 92 | 52 | 77 | 67 | 92 | 77 | 88 | 65 |
| chains-a-c4-u1048576 | 75 | 38 | 67 | 54 | 88 | 69 | 75 | 77 |
| oh2-r2s1-b512-argmax | 64 | 20 | 48 | 36 | 72 | 53 | 55 | 56 |
| oh2-r2s1-b512 | 67 | 22 | 52 | 43 | 70 | 56 | 66 | 55 |
| oh2-r2s1-b512-s4a-16k-k4 | 52 | 17 | 50 | 19 | 81 | 40 | 60 | 58 |
| g115 | 58 | 20 | 47 | 43 | 67 | 47 | 54 | 44 |
| magezero-policy | 65 | 12 | 40 | 38 | 77 | 40 | 77 | 54 |
| gorge-ar8 | 62 | 30 | 54 | 41 | 73 | 44 | 56 | 43 |
| c12 | 59 | 24 | 38 | 40 | 79 | 51 | 56 | 32 |
| heuristic | 48 | 12 | 42 | 34 | 70 | 44 | 48 | 34 |
| uniform | 27 | 4 | 15 | 10 | 42 | 38 | 23 | 10 |

## Halts and truncations after each bot's selection

| Bot | Games | Halts | Halt rate | Truncations | Truncation rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| fmw120b-q3c-u0165248 pauper-v2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| chains-a-c4-u1048576 pauper-v2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| oh2-r2s1-b512-argmax pauper-v2.0.0 | 768 | 0 | 0.000 | 0 | 0.000 |
| oh2-r2s1-b512 pauper-v2.0.0 | 896 | 0 | 0.000 | 0 | 0.000 |
| oh2-r2s1-b512-s4a-16k-k4 pauper-v2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| g115 pauper-v2.0.0 | 1152 | 0 | 0.000 | 0 | 0.000 |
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
- Evaluation versions by block: pauper-ladder-v3.1.0 (extensions: x_kernel_flat_v4, x_public_history_v1, x_kernel_infoset_v1) for the 3 blocks of oh2-r2s1-b512-s4a-16k-k4; pauper-ladder-v3.0.0 (extensions: x_kernel_flat_v4, x_public_history_v1) for the other 24 blocks.
- off-mirror games only; the unit is the seat-swapped pair, which gives each bot both decks
- scores are the earlier deck's, over complete pairs; W/D/L counts every rated game
- strong pilots: games where both bots rank in the top half of the overall table
- deck ratings: anchored Bradley-Terry over decks, one virtual draw per pairing, centered so the average deck is Elo 1500
- predicted scores come from the deck ratings; residual_rms_e6 measures how far the matrix is from transitive
- robustness: rated games by own deck and by opponent deck, self-play excluded, mirrors included
