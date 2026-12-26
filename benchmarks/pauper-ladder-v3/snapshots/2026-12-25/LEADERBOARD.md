# Spellbench leaderboard: pauper-bo1

- Games: 4608 played, 4608 rated (forfeits rated as losses: 0; unrated: truncated 0, halted 0)
- Anchor: uniform 2.0.0, fixed at 0.000000 log units (Elo display 1000.0)
- Status: ok
- Rating: anchored Bradley-Terry MM, draws count half, 1 virtual draw(s) per matchup; CI95: paired bootstrap over seat-swapped pairs (2000 replicates, 0 failed, status ok)

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | fmw120b-q3c-d1-l1-u1347680-paired-64k pauper-v2.0.0 | 4.086299 | 1709.9 | [1644.8, 1779.2] | 384 | 324 | 0 | 60 | 0 |
| 2 | fmw120b-q3c-d1-l1-u1347680 pauper-v2.0.0 | 3.786627 | 1657.8 | [1596.2, 1724.5] | 384 | 307 | 0 | 77 | 0 |
| 3 | gorge-td92-400p-gen2 0.6.0 | 3.723409 | 1646.8 | [1585.6, 1711.0] | 384 | 303 | 0 | 81 | 0 |
| 4 | fmw120b-q3c-u0165248 pauper-v2.0.0 | 3.560156 | 1618.5 | [1558.8, 1681.9] | 384 | 292 | 0 | 92 | 0 |
| 5 | chains-a-c4-u1048576 pauper-v2.0.0 | 3.146521 | 1546.6 | [1491.7, 1610.4] | 384 | 260 | 0 | 124 | 0 |
| 6 | oh2-r2s1-b512-argmax pauper-v2.0.0 | 2.584994 | 1449.1 | [1399.4, 1502.8] | 1152 | 475 | 0 | 677 | 0 |
| 7 | oh2-r2s1-b512 pauper-v2.0.0 | 2.536566 | 1440.6 | [1392.4, 1491.3] | 1280 | 559 | 0 | 721 | 0 |
| 8 | oh2-r2s1-b512-s4a-16k-k4 pauper-v2.0.0 | 2.288598 | 1397.6 | [1341.5, 1457.7] | 384 | 181 | 0 | 203 | 0 |
| 9 | g115 pauper-v2.0.0 | 2.088063 | 1362.7 | [1315.6, 1411.0] | 1536 | 603 | 0 | 933 | 0 |
| 10 | magezero-policy 0.3.0+4c72e7258582 | 1.724225 | 1299.5 | [1249.9, 1355.6] | 384 | 193 | 0 | 191 | 0 |
| 11 | gorge-ar8 gorge-26257e0eda17/adapter-0.2.0/neutral-0.1.0 | 1.657450 | 1287.9 | [1244.9, 1332.9] | 896 | 452 | 0 | 444 | 0 |
| 12 | c12 pauper-v2.0.0 | 1.397208 | 1242.7 | [1199.6, 1289.4] | 768 | 364 | 0 | 404 | 0 |
| 13 | heuristic 2.0.0 | 0.938662 | 1163.1 | [1122.0, 1208.2] | 512 | 214 | 0 | 298 | 0 |
| 14 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 384 | 81 | 0 | 303 | 0 |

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
| oh2-r2s1-b512 | gorge-td92-400p-gen2 | 128 | 28 | 0 | 100 | 0.2188 | [0.1484, 0.2969] | 0.0000 |
| oh2-r2s1-b512 | oh2-r2s1-b512-s4a-16k-k4 | 128 | 74 | 0 | 54 | 0.5781 | [0.5078, 0.6484] | 0.0755 |
| oh2-r2s1-b512 | chains-a-c4-u1048576 | 128 | 44 | 0 | 84 | 0.3438 | [0.2734, 0.4219] | 0.0003 |
| oh2-r2s1-b512 | c12 | 128 | 102 | 0 | 26 | 0.7969 | [0.7344, 0.8594] | 0.0000 |
| oh2-r2s1-b512 | fmw120b-q3c-u0165248 | 128 | 35 | 0 | 93 | 0.2734 | [0.2109, 0.3438] | 0.0000 |
| heuristic | gorge-ar8 | 128 | 37 | 0 | 91 | 0.2891 | [0.2266, 0.3516] | 0.0000 |
| heuristic | g115 | 128 | 38 | 0 | 90 | 0.2969 | [0.2266, 0.3672] | 0.0000 |
| heuristic | uniform | 128 | 91 | 0 | 37 | 0.7109 | [0.6328, 0.7812] | 0.0000 |
| heuristic | c12 | 128 | 48 | 0 | 80 | 0.3750 | [0.3125, 0.4375] | 0.0009 |
| oh2-r2s1-b512-argmax | fmw120b-q3c-d1-l1-u1347680 | 128 | 29 | 0 | 99 | 0.2266 | [0.1562, 0.3047] | 0.0000 |
| oh2-r2s1-b512-argmax | gorge-ar8 | 128 | 103 | 0 | 25 | 0.8047 | [0.7422, 0.8672] | 0.0000 |
| oh2-r2s1-b512-argmax | g115 | 128 | 79 | 0 | 49 | 0.6172 | [0.5469, 0.6875] | 0.0041 |
| oh2-r2s1-b512-argmax | fmw120b-q3c-d1-l1-u1347680-paired-64k | 128 | 27 | 0 | 101 | 0.2109 | [0.1406, 0.2812] | 0.0000 |
| oh2-r2s1-b512-argmax | gorge-td92-400p-gen2 | 128 | 31 | 0 | 97 | 0.2422 | [0.1719, 0.3125] | 0.0000 |
| oh2-r2s1-b512-argmax | oh2-r2s1-b512-s4a-16k-k4 | 128 | 69 | 0 | 59 | 0.5391 | [0.4531, 0.6250] | 0.4583 |
| oh2-r2s1-b512-argmax | chains-a-c4-u1048576 | 128 | 46 | 0 | 82 | 0.3594 | [0.2891, 0.4297] | 0.0009 |
| oh2-r2s1-b512-argmax | fmw120b-q3c-u0165248 | 128 | 28 | 0 | 100 | 0.2188 | [0.1484, 0.2969] | 0.0000 |
| fmw120b-q3c-d1-l1-u1347680 | g115 | 128 | 111 | 0 | 17 | 0.8672 | [0.8125, 0.9219] | 0.0000 |
| gorge-ar8 | g115 | 128 | 48 | 0 | 80 | 0.3750 | [0.2969, 0.4609] | 0.0090 |
| gorge-ar8 | uniform | 128 | 112 | 0 | 16 | 0.8750 | [0.8203, 0.9219] | 0.0000 |
| gorge-ar8 | c12 | 128 | 68 | 0 | 60 | 0.5312 | [0.4531, 0.6094] | 0.5572 |
| g115 | fmw120b-q3c-d1-l1-u1347680-paired-64k | 128 | 16 | 0 | 112 | 0.1250 | [0.0703, 0.1875] | 0.0000 |
| g115 | gorge-td92-400p-gen2 | 128 | 22 | 0 | 106 | 0.1719 | [0.1094, 0.2422] | 0.0000 |
| g115 | oh2-r2s1-b512-s4a-16k-k4 | 128 | 60 | 0 | 68 | 0.4688 | [0.3906, 0.5469] | 0.5716 |
| g115 | chains-a-c4-u1048576 | 128 | 34 | 0 | 94 | 0.2656 | [0.1953, 0.3359] | 0.0000 |
| g115 | c12 | 128 | 82 | 0 | 46 | 0.6406 | [0.5703, 0.7031] | 0.0003 |
| g115 | fmw120b-q3c-u0165248 | 128 | 29 | 0 | 99 | 0.2266 | [0.1641, 0.3047] | 0.0000 |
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
| fmw120b-q3c-d1-l1-u1347680-paired-64k pauper-v2.0.0 | 2.271743 | 1394.6 | 384 | 324 | 0 | 60 |
| fmw120b-q3c-d1-l1-u1347680 pauper-v2.0.0 | 1.972415 | 1342.6 | 384 | 307 | 0 | 77 |
| gorge-td92-400p-gen2 0.6.0 | 1.909278 | 1331.7 | 384 | 303 | 0 | 81 |
| fmw120b-q3c-u0165248 pauper-v2.0.0 | 1.746253 | 1303.4 | 384 | 292 | 0 | 92 |
| chains-a-c4-u1048576 pauper-v2.0.0 | 1.333297 | 1231.6 | 384 | 260 | 0 | 124 |
| oh2-r2s1-b512 pauper-v2.0.0 | 0.742205 | 1128.9 | 1152 | 473 | 0 | 679 |
| oh2-r2s1-b512-argmax pauper-v2.0.0 | 0.727296 | 1126.3 | 1024 | 372 | 0 | 652 |
| oh2-r2s1-b512-s4a-16k-k4 pauper-v2.0.0 | 0.477167 | 1082.9 | 384 | 181 | 0 | 203 |
| g115 pauper-v2.0.0 | 0.305502 | 1053.1 | 1280 | 433 | 0 | 847 |
| magezero-policy 0.3.0+4c72e7258582 | 0.000000 | 1000.0 | 256 | 131 | 0 | 125 |
| c12 pauper-v2.0.0 | -0.401479 | 930.3 | 384 | 124 | 0 | 260 |

### tag: search

skipped: no_rated_games


## Deck grid

### Deck vs deck: all games

Row deck's score in percent over complete pairs (games in parentheses).

| Deck | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Wildfire | - | 16 (144) | 42 (144) | 33 (144) | 65 (144) | 35 (144) | 44 (144) | 38 (144) |
| Rally | 84 (144) | - | 71 (144) | 70 (144) | 84 (144) | 75 (144) | 81 (144) | 80 (144) |
| Affinity | 58 (144) | 29 (144) | - | 41 (144) | 68 (144) | 48 (144) | 62 (144) | 46 (144) |
| Elves | 67 (144) | 30 (144) | 59 (144) | - | 84 (144) | 52 (144) | 73 (144) | 62 (144) |
| Spy | 35 (144) | 16 (144) | 32 (144) | 16 (144) | - | 29 (144) | 35 (144) | 24 (144) |
| Burn | 65 (144) | 25 (144) | 52 (144) | 48 (144) | 71 (144) | - | 53 (144) | 44 (144) |
| CawGates | 56 (144) | 19 (144) | 38 (144) | 27 (144) | 65 (144) | 47 (144) | - | 38 (144) |
| Faeries | 62 (144) | 20 (144) | 54 (144) | 38 (144) | 76 (144) | 56 (144) | 62 (144) | - |

| Deck | Elo | CI95 (Elo) |
| --- | ---: | --- |
| Rally | 1696.3 | [1675.8, 1718.8] |
| Elves | 1571.4 | [1553.7, 1589.0] |
| Faeries | 1516.4 | [1498.8, 1533.7] |
| Burn | 1505.4 | [1488.3, 1522.9] |
| Affinity | 1500.3 | [1483.4, 1518.1] |
| CawGates | 1442.6 | [1426.4, 1460.3] |
| Wildfire | 1428.1 | [1411.3, 1445.5] |
| Spy | 1339.4 | [1319.3, 1358.1] |

Transitivity: observed scores differ from the deck ratings' predictions by 3.6 points RMS.

### Deck vs deck: strong pilots (top half of the table)

Row deck's score in percent over complete pairs (games in parentheses).

| Deck | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Wildfire | - | 20 (44) | 50 (44) | 34 (44) | 64 (44) | 34 (44) | 36 (44) | 41 (44) |
| Rally | 80 (44) | - | 75 (44) | 64 (44) | 82 (44) | 70 (44) | 77 (44) | 70 (44) |
| Affinity | 50 (44) | 25 (44) | - | 34 (44) | 50 (44) | 55 (44) | 55 (44) | 45 (44) |
| Elves | 66 (44) | 36 (44) | 66 (44) | - | 80 (44) | 43 (44) | 66 (44) | 64 (44) |
| Spy | 36 (44) | 18 (44) | 50 (44) | 20 (44) | - | 32 (44) | 32 (44) | 34 (44) |
| Burn | 66 (44) | 30 (44) | 45 (44) | 57 (44) | 68 (44) | - | 45 (44) | 45 (44) |
| CawGates | 64 (44) | 23 (44) | 45 (44) | 34 (44) | 68 (44) | 55 (44) | - | 48 (44) |
| Faeries | 59 (44) | 30 (44) | 55 (44) | 36 (44) | 66 (44) | 55 (44) | 52 (44) | - |

| Deck | Elo | CI95 (Elo) |
| --- | ---: | --- |
| Rally | 1658.3 | [1626.9, 1694.4] |
| Elves | 1562.6 | [1533.8, 1593.3] |
| Burn | 1505.3 | [1477.0, 1532.1] |
| Faeries | 1501.3 | [1471.3, 1530.1] |
| CawGates | 1487.1 | [1460.6, 1514.0] |
| Affinity | 1466.8 | [1440.1, 1492.9] |
| Wildfire | 1436.0 | [1408.2, 1461.7] |
| Spy | 1382.5 | [1351.1, 1411.4] |

Transitivity: observed scores differ from the deck ratings' predictions by 5.6 points RMS.

### Robustness: score by own deck

| Bot | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fmw120b-q3c-d1-l1-u1347680-paired-64k | 79 | 90 | 83 | 81 | 79 | 88 | 88 | 88 |
| fmw120b-q3c-d1-l1-u1347680 | 83 | 92 | 71 | 88 | 60 | 85 | 71 | 90 |
| gorge-td92-400p-gen2 | 79 | 92 | 71 | 83 | 50 | 90 | 88 | 79 |
| fmw120b-q3c-u0165248 | 69 | 90 | 71 | 88 | 65 | 71 | 77 | 79 |
| chains-a-c4-u1048576 | 54 | 90 | 73 | 77 | 46 | 73 | 67 | 62 |
| oh2-r2s1-b512-argmax | 33 | 69 | 31 | 52 | 24 | 45 | 38 | 38 |
| oh2-r2s1-b512 | 36 | 68 | 41 | 51 | 28 | 44 | 42 | 40 |
| oh2-r2s1-b512-s4a-16k-k4 | 38 | 62 | 46 | 67 | 46 | 31 | 46 | 42 |
| g115 | 33 | 67 | 47 | 55 | 15 | 52 | 9 | 36 |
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
| gorge-td92-400p-gen2 | 85 | 62 | 83 | 62 | 90 | 79 | 81 | 88 |
| fmw120b-q3c-u0165248 | 92 | 52 | 77 | 67 | 92 | 77 | 88 | 65 |
| chains-a-c4-u1048576 | 75 | 38 | 67 | 54 | 88 | 69 | 75 | 77 |
| oh2-r2s1-b512-argmax | 51 | 19 | 38 | 29 | 65 | 43 | 44 | 40 |
| oh2-r2s1-b512 | 53 | 17 | 46 | 34 | 59 | 42 | 52 | 46 |
| oh2-r2s1-b512-s4a-16k-k4 | 52 | 17 | 50 | 19 | 81 | 40 | 60 | 58 |
| g115 | 47 | 16 | 41 | 37 | 57 | 36 | 43 | 36 |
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
| gorge-td92-400p-gen2 0.6.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| fmw120b-q3c-u0165248 pauper-v2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| chains-a-c4-u1048576 pauper-v2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| oh2-r2s1-b512-argmax pauper-v2.0.0 | 1152 | 0 | 0.000 | 0 | 0.000 |
| oh2-r2s1-b512 pauper-v2.0.0 | 1280 | 0 | 0.000 | 0 | 0.000 |
| oh2-r2s1-b512-s4a-16k-k4 pauper-v2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| g115 pauper-v2.0.0 | 1536 | 0 | 0.000 | 0 | 0.000 |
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
- Evaluation versions by block: pauper-ladder-v3.1.0 (extensions: x_kernel_flat_v4, x_public_history_v1, x_kernel_infoset_v1) for the 6 blocks of fmw120b-q3c-d1-l1-u1347680-paired-64k, oh2-r2s1-b512-s4a-16k-k4; pauper-ladder-v3.0.0 (extensions: x_kernel_flat_v4, x_public_history_v1) for the other 30 blocks.
- off-mirror games only; the unit is the seat-swapped pair, which gives each bot both decks
- scores are the earlier deck's, over complete pairs; W/D/L counts every rated game
- strong pilots: games where both bots rank in the top half of the overall table
- deck ratings: anchored Bradley-Terry over decks, one virtual draw per pairing, centered so the average deck is Elo 1500
- predicted scores come from the deck ratings; residual_rms_e6 measures how far the matrix is from transitive
- robustness: rated games by own deck and by opponent deck, self-play excluded, mirrors included
