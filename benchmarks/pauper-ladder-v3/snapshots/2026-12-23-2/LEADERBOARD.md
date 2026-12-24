# Spellbench leaderboard: pauper-bo1

- Games: 4224 played, 4224 rated (forfeits rated as losses: 0; unrated: truncated 0, halted 0)
- Anchor: uniform 2.0.0, fixed at 0.000000 log units (Elo display 1000.0)
- Status: ok
- Rating: anchored Bradley-Terry MM, draws count half, 1 virtual draw(s) per matchup; CI95: paired bootstrap over seat-swapped pairs (2000 replicates, 0 failed, status ok)

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | fmw120b-q3c-d1-l1-u1347680-paired-64k pauper-v2.0.0 | 4.088565 | 1710.3 | [1645.3, 1782.5] | 384 | 324 | 0 | 60 | 0 |
| 2 | fmw120b-q3c-d1-l1-u1347680 pauper-v2.0.0 | 3.788838 | 1658.2 | [1597.5, 1724.6] | 384 | 307 | 0 | 77 | 0 |
| 3 | fmw120b-q3c-u0165248 pauper-v2.0.0 | 3.562316 | 1618.8 | [1558.3, 1683.6] | 384 | 292 | 0 | 92 | 0 |
| 4 | chains-a-c4-u1048576 pauper-v2.0.0 | 3.148567 | 1547.0 | [1489.7, 1608.6] | 384 | 260 | 0 | 124 | 0 |
| 5 | oh2-r2s1-b512-argmax pauper-v2.0.0 | 2.585995 | 1449.2 | [1399.1, 1503.1] | 1024 | 444 | 0 | 580 | 0 |
| 6 | oh2-r2s1-b512 pauper-v2.0.0 | 2.544335 | 1442.0 | [1390.6, 1494.4] | 1152 | 531 | 0 | 621 | 0 |
| 7 | oh2-r2s1-b512-s4a-16k-k4 pauper-v2.0.0 | 2.290337 | 1397.9 | [1338.8, 1457.4] | 384 | 181 | 0 | 203 | 0 |
| 8 | g115 pauper-v2.0.0 | 2.084537 | 1362.1 | [1311.8, 1411.6] | 1408 | 581 | 0 | 827 | 0 |
| 9 | magezero-policy 0.3.0+4c72e7258582 | 1.723326 | 1299.4 | [1248.6, 1353.2] | 384 | 193 | 0 | 191 | 0 |
| 10 | gorge-ar8 gorge-26257e0eda17/adapter-0.2.0/neutral-0.1.0 | 1.657916 | 1288.0 | [1243.7, 1333.7] | 896 | 452 | 0 | 444 | 0 |
| 11 | c12 pauper-v2.0.0 | 1.397520 | 1242.8 | [1200.4, 1291.3] | 768 | 364 | 0 | 404 | 0 |
| 12 | heuristic 2.0.0 | 0.938106 | 1163.0 | [1121.9, 1207.4] | 512 | 214 | 0 | 298 | 0 |
| 13 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 384 | 81 | 0 | 303 | 0 |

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
| oh2-r2s1-b512 | fmw120b-q3c-d1-l1-u1347680-paired-64k | 128 | 17 | 0 | 111 | 0.1328 | [0.0781, 0.1875] | 0.0000 |
| oh2-r2s1-b512 | oh2-r2s1-b512-s4a-16k-k4 | 128 | 74 | 0 | 54 | 0.5781 | [0.5000, 0.6562] | 0.0755 |
| oh2-r2s1-b512 | chains-a-c4-u1048576 | 128 | 44 | 0 | 84 | 0.3438 | [0.2734, 0.4219] | 0.0003 |
| oh2-r2s1-b512 | c12 | 128 | 102 | 0 | 26 | 0.7969 | [0.7344, 0.8594] | 0.0000 |
| oh2-r2s1-b512 | fmw120b-q3c-u0165248 | 128 | 35 | 0 | 93 | 0.2734 | [0.2109, 0.3438] | 0.0000 |
| heuristic | gorge-ar8 | 128 | 37 | 0 | 91 | 0.2891 | [0.2266, 0.3516] | 0.0000 |
| heuristic | g115 | 128 | 38 | 0 | 90 | 0.2969 | [0.2266, 0.3594] | 0.0000 |
| heuristic | uniform | 128 | 91 | 0 | 37 | 0.7109 | [0.6406, 0.7812] | 0.0000 |
| heuristic | c12 | 128 | 48 | 0 | 80 | 0.3750 | [0.3047, 0.4375] | 0.0009 |
| oh2-r2s1-b512-argmax | fmw120b-q3c-d1-l1-u1347680 | 128 | 29 | 0 | 99 | 0.2266 | [0.1562, 0.3047] | 0.0000 |
| oh2-r2s1-b512-argmax | gorge-ar8 | 128 | 103 | 0 | 25 | 0.8047 | [0.7500, 0.8672] | 0.0000 |
| oh2-r2s1-b512-argmax | g115 | 128 | 79 | 0 | 49 | 0.6172 | [0.5469, 0.6875] | 0.0041 |
| oh2-r2s1-b512-argmax | fmw120b-q3c-d1-l1-u1347680-paired-64k | 128 | 27 | 0 | 101 | 0.2109 | [0.1406, 0.2812] | 0.0000 |
| oh2-r2s1-b512-argmax | oh2-r2s1-b512-s4a-16k-k4 | 128 | 69 | 0 | 59 | 0.5391 | [0.4609, 0.6250] | 0.4583 |
| oh2-r2s1-b512-argmax | chains-a-c4-u1048576 | 128 | 46 | 0 | 82 | 0.3594 | [0.2891, 0.4375] | 0.0009 |
| oh2-r2s1-b512-argmax | fmw120b-q3c-u0165248 | 128 | 28 | 0 | 100 | 0.2188 | [0.1484, 0.2891] | 0.0000 |
| fmw120b-q3c-d1-l1-u1347680 | g115 | 128 | 111 | 0 | 17 | 0.8672 | [0.8125, 0.9219] | 0.0000 |
| gorge-ar8 | g115 | 128 | 48 | 0 | 80 | 0.3750 | [0.2891, 0.4609] | 0.0090 |
| gorge-ar8 | uniform | 128 | 112 | 0 | 16 | 0.8750 | [0.8203, 0.9219] | 0.0000 |
| gorge-ar8 | c12 | 128 | 68 | 0 | 60 | 0.5312 | [0.4531, 0.6094] | 0.5572 |
| g115 | fmw120b-q3c-d1-l1-u1347680-paired-64k | 128 | 16 | 0 | 112 | 0.1250 | [0.0703, 0.1953] | 0.0000 |
| g115 | oh2-r2s1-b512-s4a-16k-k4 | 128 | 60 | 0 | 68 | 0.4688 | [0.3906, 0.5547] | 0.5716 |
| g115 | chains-a-c4-u1048576 | 128 | 34 | 0 | 94 | 0.2656 | [0.1953, 0.3438] | 0.0000 |
| g115 | c12 | 128 | 82 | 0 | 46 | 0.6406 | [0.5703, 0.7031] | 0.0003 |
| g115 | fmw120b-q3c-u0165248 | 128 | 29 | 0 | 99 | 0.2266 | [0.1562, 0.2969] | 0.0000 |
| uniform | c12 | 128 | 28 | 0 | 100 | 0.2188 | [0.1484, 0.2891] | 0.0000 |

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
| fmw120b-q3c-d1-l1-u1347680-paired-64k pauper-v2.0.0 | 2.273440 | 1394.9 | 384 | 324 | 0 | 60 |
| fmw120b-q3c-d1-l1-u1347680 pauper-v2.0.0 | 1.974069 | 1342.9 | 384 | 307 | 0 | 77 |
| fmw120b-q3c-u0165248 pauper-v2.0.0 | 1.747868 | 1303.6 | 384 | 292 | 0 | 92 |
| chains-a-c4-u1048576 pauper-v2.0.0 | 1.334829 | 1231.9 | 384 | 260 | 0 | 124 |
| oh2-r2s1-b512 pauper-v2.0.0 | 0.752336 | 1130.7 | 1024 | 445 | 0 | 579 |
| oh2-r2s1-b512-argmax pauper-v2.0.0 | 0.723270 | 1125.6 | 896 | 341 | 0 | 555 |
| oh2-r2s1-b512-s4a-16k-k4 pauper-v2.0.0 | 0.478481 | 1083.1 | 384 | 181 | 0 | 203 |
| g115 pauper-v2.0.0 | 0.303389 | 1052.7 | 1152 | 411 | 0 | 741 |
| magezero-policy 0.3.0+4c72e7258582 | 0.000000 | 1000.0 | 256 | 131 | 0 | 125 |
| c12 pauper-v2.0.0 | -0.399329 | 930.6 | 384 | 124 | 0 | 260 |

### tag: search

skipped: no_rated_games


## Deck grid

### Deck vs deck: all games

Row deck's score in percent over complete pairs (games in parentheses).

| Deck | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Wildfire | - | 15 (132) | 42 (132) | 33 (132) | 64 (132) | 36 (132) | 45 (132) | 35 (132) |
| Rally | 85 (132) | - | 71 (132) | 71 (132) | 85 (132) | 77 (132) | 82 (132) | 82 (132) |
| Affinity | 58 (132) | 29 (132) | - | 43 (132) | 67 (132) | 48 (132) | 64 (132) | 46 (132) |
| Elves | 67 (132) | 29 (132) | 57 (132) | - | 85 (132) | 53 (132) | 75 (132) | 61 (132) |
| Spy | 36 (132) | 15 (132) | 33 (132) | 15 (132) | - | 29 (132) | 36 (132) | 23 (132) |
| Burn | 64 (132) | 23 (132) | 52 (132) | 47 (132) | 71 (132) | - | 54 (132) | 42 (132) |
| CawGates | 55 (132) | 18 (132) | 36 (132) | 25 (132) | 64 (132) | 46 (132) | - | 36 (132) |
| Faeries | 65 (132) | 18 (132) | 54 (132) | 39 (132) | 77 (132) | 58 (132) | 64 (132) | - |

| Deck | Elo | CI95 (Elo) |
| --- | ---: | --- |
| Rally | 1705.7 | [1684.1, 1729.1] |
| Elves | 1571.0 | [1552.9, 1589.2] |
| Faeries | 1520.7 | [1502.0, 1538.7] |
| Affinity | 1504.4 | [1486.4, 1523.0] |
| Burn | 1502.3 | [1484.0, 1520.6] |
| CawGates | 1434.7 | [1417.3, 1452.7] |
| Wildfire | 1423.1 | [1405.7, 1440.0] |
| Spy | 1338.1 | [1319.0, 1357.5] |

Transitivity: observed scores differ from the deck ratings' predictions by 3.8 points RMS.

### Deck vs deck: strong pilots (top half of the table)

Row deck's score in percent over complete pairs (games in parentheses).

| Deck | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Wildfire | - | 18 (44) | 50 (44) | 32 (44) | 61 (44) | 32 (44) | 36 (44) | 36 (44) |
| Rally | 82 (44) | - | 80 (44) | 64 (44) | 77 (44) | 73 (44) | 80 (44) | 75 (44) |
| Affinity | 50 (44) | 20 (44) | - | 41 (44) | 45 (44) | 57 (44) | 61 (44) | 48 (44) |
| Elves | 68 (44) | 36 (44) | 59 (44) | - | 84 (44) | 50 (44) | 73 (44) | 68 (44) |
| Spy | 39 (44) | 23 (44) | 55 (44) | 16 (44) | - | 30 (44) | 34 (44) | 34 (44) |
| Burn | 68 (44) | 27 (44) | 43 (44) | 50 (44) | 70 (44) | - | 48 (44) | 41 (44) |
| CawGates | 64 (44) | 20 (44) | 39 (44) | 27 (44) | 66 (44) | 52 (44) | - | 52 (44) |
| Faeries | 64 (44) | 25 (44) | 52 (44) | 32 (44) | 66 (44) | 59 (44) | 48 (44) | - |

| Deck | Elo | CI95 (Elo) |
| --- | ---: | --- |
| Rally | 1671.5 | [1637.6, 1709.0] |
| Elves | 1579.6 | [1549.8, 1610.8] |
| Burn | 1496.8 | [1468.1, 1527.6] |
| Faeries | 1494.7 | [1462.7, 1527.6] |
| Affinity | 1474.4 | [1445.6, 1501.5] |
| CawGates | 1472.3 | [1443.8, 1500.9] |
| Wildfire | 1422.6 | [1393.6, 1450.3] |
| Spy | 1388.1 | [1356.7, 1417.1] |

Transitivity: observed scores differ from the deck ratings' predictions by 6.9 points RMS.

### Robustness: score by own deck

| Bot | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fmw120b-q3c-d1-l1-u1347680-paired-64k | 79 | 90 | 83 | 81 | 79 | 88 | 88 | 88 |
| fmw120b-q3c-d1-l1-u1347680 | 83 | 92 | 71 | 88 | 60 | 85 | 71 | 90 |
| fmw120b-q3c-u0165248 | 69 | 90 | 71 | 88 | 65 | 71 | 77 | 79 |
| chains-a-c4-u1048576 | 54 | 90 | 73 | 77 | 46 | 73 | 67 | 62 |
| oh2-r2s1-b512-argmax | 35 | 72 | 32 | 52 | 26 | 49 | 39 | 42 |
| oh2-r2s1-b512 | 38 | 72 | 44 | 54 | 28 | 47 | 44 | 42 |
| oh2-r2s1-b512-s4a-16k-k4 | 38 | 62 | 46 | 67 | 46 | 31 | 46 | 42 |
| g115 | 35 | 70 | 49 | 57 | 16 | 53 | 10 | 39 |
| magezero-policy | 25 | 73 | 54 | 52 | 8 | 58 | 52 | 79 |
| gorge-ar8 | 38 | 87 | 55 | 57 | 24 | 42 | 46 | 54 |
| c12 | 35 | 82 | 53 | 54 | 22 | 49 | 31 | 52 |
| heuristic | 22 | 64 | 52 | 56 | 20 | 20 | 42 | 58 |
| uniform | 6 | 42 | 17 | 31 | 6 | 15 | 17 | 35 |

### Robustness: score by opponent's deck

| Bot | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fmw120b-q3c-d1-l1-u1347680-paired-64k | 94 | 62 | 92 | 73 | 92 | 83 | 94 | 85 |
| fmw120b-q3c-d1-l1-u1347680 | 92 | 52 | 83 | 75 | 90 | 77 | 94 | 77 |
| fmw120b-q3c-u0165248 | 92 | 52 | 77 | 67 | 92 | 77 | 88 | 65 |
| chains-a-c4-u1048576 | 75 | 38 | 67 | 54 | 88 | 69 | 75 | 77 |
| oh2-r2s1-b512-argmax | 54 | 20 | 40 | 30 | 65 | 48 | 48 | 44 |
| oh2-r2s1-b512 | 57 | 19 | 47 | 37 | 60 | 45 | 58 | 47 |
| oh2-r2s1-b512-s4a-16k-k4 | 52 | 17 | 50 | 19 | 81 | 40 | 60 | 58 |
| g115 | 49 | 17 | 43 | 39 | 59 | 39 | 46 | 39 |
| magezero-policy | 65 | 12 | 40 | 38 | 77 | 40 | 77 | 54 |
| gorge-ar8 | 62 | 30 | 54 | 41 | 73 | 44 | 56 | 43 |
| c12 | 59 | 24 | 38 | 40 | 79 | 51 | 56 | 32 |
| heuristic | 48 | 12 | 42 | 34 | 70 | 44 | 48 | 34 |
| uniform | 27 | 4 | 15 | 10 | 42 | 38 | 23 | 10 |

## Halts and truncations after each bot's selection

| Bot | Games | Halts | Halt rate | Truncations | Truncation rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| fmw120b-q3c-d1-l1-u1347680-paired-64k pauper-v2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| fmw120b-q3c-d1-l1-u1347680 pauper-v2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| fmw120b-q3c-u0165248 pauper-v2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| chains-a-c4-u1048576 pauper-v2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| oh2-r2s1-b512-argmax pauper-v2.0.0 | 1024 | 0 | 0.000 | 0 | 0.000 |
| oh2-r2s1-b512 pauper-v2.0.0 | 1152 | 0 | 0.000 | 0 | 0.000 |
| oh2-r2s1-b512-s4a-16k-k4 pauper-v2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| g115 pauper-v2.0.0 | 1408 | 0 | 0.000 | 0 | 0.000 |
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
- Evaluation versions by block: pauper-ladder-v3.1.0 (extensions: x_kernel_flat_v4, x_public_history_v1, x_kernel_infoset_v1) for the 6 blocks of fmw120b-q3c-d1-l1-u1347680-paired-64k, oh2-r2s1-b512-s4a-16k-k4; pauper-ladder-v3.0.0 (extensions: x_kernel_flat_v4, x_public_history_v1) for the other 27 blocks.
- off-mirror games only; the unit is the seat-swapped pair, which gives each bot both decks
- scores are the earlier deck's, over complete pairs; W/D/L counts every rated game
- strong pilots: games where both bots rank in the top half of the overall table
- deck ratings: anchored Bradley-Terry over decks, one virtual draw per pairing, centered so the average deck is Elo 1500
- predicted scores come from the deck ratings; residual_rms_e6 measures how far the matrix is from transitive
- robustness: rated games by own deck and by opponent deck, self-play excluded, mirrors included
