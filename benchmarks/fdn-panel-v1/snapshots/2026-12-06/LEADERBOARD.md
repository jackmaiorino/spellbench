# Spellbench leaderboard: fdn-limited-bo1

- Games: 768 played, 768 rated (forfeits rated as losses: 1; unrated: truncated 0, halted 0)
- Anchor: uniform 2.0.0, fixed at 0.000000 log units (Elo display 1000.0)
- Status: ok
- Rating: anchored Bradley-Terry MM, draws count half, 1 virtual draw(s) per matchup; CI95: deck-resampled bootstrap (pool decks drawn with replacement, one draw shared by all matchups) (2000 replicates, 0 failed, status ok)

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 2.352004 | 1408.6 | [1350.5, 1486.4] | 384 | 294 | 0 | 90 | 0 |
| 2 | draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 2.161963 | 1375.6 | [1301.7, 1472.8] | 384 | 276 | 0 | 108 | 1 |
| 3 | heuristic 2.0.0 | 0.764700 | 1132.8 | [1083.4, 1187.2] | 384 | 134 | 0 | 250 | 0 |
| 4 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 384 | 64 | 0 | 320 | 0 |

## Matchups (W/D/L from bot A's perspective, rated games)

| Bot A | Bot B | Games | A wins | Draws | B wins | A score | A score CI95 | Sign test p |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| draftzero-fdn-gnn-100-fair | uniform | 128 | 112 | 0 | 16 | 0.8750 | [0.7969, 0.9453] | 0.0000 |
| draftzero-fdn-gnn-100-fair | heuristic | 128 | 105 | 0 | 23 | 0.8203 | [0.7500, 0.8906] | 0.0000 |
| draftzero-fdn-gnn-100-fair | xmage-mad7-fair-s5 | 128 | 59 | 0 | 69 | 0.4609 | [0.3516, 0.5703] | 0.4996 |
| uniform | heuristic | 128 | 43 | 0 | 85 | 0.3359 | [0.2656, 0.4141] | 0.0011 |
| uniform | xmage-mad7-fair-s5 | 128 | 5 | 0 | 123 | 0.0391 | [0.0156, 0.0703] | 0.0000 |
| heuristic | xmage-mad7-fair-s5 | 128 | 26 | 0 | 102 | 0.2031 | [0.1328, 0.2734] | 0.0000 |

## Subratings by training-style tag

### tag: baseline

skipped: fewer_than_two_bots

### tag: fair-variant

skipped: fewer_than_two_bots

### tag: heuristic

skipped: fewer_than_two_bots

### tag: imitation

skipped: fewer_than_two_bots

### tag: learned

skipped: fewer_than_two_bots

### tag: native-fair-variant

skipped: fewer_than_two_bots

### tag: pretrained

skipped: fewer_than_two_bots

### tag: search

| Bot | Rating | Elo | Games | W | D | L |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 0.155350 | 1027.0 | 128 | 69 | 0 | 59 |
| draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 0.000000 | 1000.0 | 128 | 59 | 0 | 69 |

## By deck

### FDN_top_02581_UR

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 2.420748 | 1420.5 | [1285.0, 1660.6] | 24 | 20 | 0 | 4 | 0 |
| 2 | xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 2.099431 | 1364.7 | [1245.5, 1560.1] | 24 | 18 | 0 | 6 | 0 |
| 3 | heuristic 2.0.0 | 0.321317 | 1055.8 | [866.3, 1257.4] | 24 | 6 | 0 | 18 | 0 |
| 4 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 24 | 4 | 0 | 20 | 0 |

### FDN_top_02810_UR

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 2.522214 | 1438.2 | [1291.5, 1685.0] | 24 | 21 | 0 | 3 | 0 |
| 2 | draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 1.735214 | 1301.4 | [1147.5, 1548.1] | 24 | 16 | 0 | 8 | 0 |
| 3 | heuristic 2.0.0 | 0.460473 | 1080.0 | [876.4, 1319.0] | 24 | 7 | 0 | 17 | 0 |
| 4 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 24 | 4 | 0 | 20 | 0 |

### FDN_top_04752_WG

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 1.371199 | 1238.2 | [1121.9, 1380.8] | 24 | 16 | 0 | 8 | 0 |
| 2 | xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 1.371199 | 1238.2 | [1113.3, 1400.0] | 24 | 16 | 0 | 8 | 0 |
| 3 | heuristic 2.0.0 | 0.765886 | 1133.0 | [1021.0, 1280.1] | 24 | 11 | 0 | 13 | 0 |
| 4 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 24 | 5 | 0 | 19 | 0 |

### FDN_top_05840_UGpR

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 1.583139 | 1275.0 | [1148.1, 1481.3] | 24 | 20 | 0 | 4 | 0 |
| 2 | draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 0.759091 | 1131.9 | [1000.0, 1311.3] | 24 | 14 | 0 | 10 | 0 |
| 3 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 24 | 8 | 0 | 16 | 0 |
| 4 | heuristic 2.0.0 | -0.267017 | 953.6 | [741.9, 1138.5] | 24 | 6 | 0 | 18 | 0 |

### FDN_top_13096_WU

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 3.246514 | 1564.0 | [1427.5, 1779.4] | 24 | 21 | 0 | 3 | 0 |
| 2 | draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 2.312971 | 1401.8 | [1264.1, 1585.5] | 24 | 15 | 0 | 9 | 0 |
| 3 | heuristic 2.0.0 | 1.732477 | 1301.0 | [1137.2, 1479.3] | 24 | 11 | 0 | 13 | 0 |
| 4 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 24 | 1 | 0 | 23 | 0 |

### FDN_top_13950_BR

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 2.332119 | 1405.1 | [1305.7, 1556.7] | 24 | 18 | 0 | 6 | 1 |
| 2 | xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 2.191870 | 1380.8 | [1297.3, 1525.6] | 24 | 17 | 0 | 7 | 0 |
| 3 | heuristic 2.0.0 | 1.386867 | 1240.9 | [1114.3, 1425.6] | 24 | 11 | 0 | 13 | 0 |
| 4 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 24 | 2 | 0 | 22 | 0 |

### FDN_top_15834_WBpU

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 3.071056 | 1533.5 | [1382.0, 1805.0] | 24 | 22 | 0 | 2 | 0 |
| 2 | draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 2.035712 | 1353.6 | [1224.4, 1565.9] | 24 | 16 | 0 | 8 | 0 |
| 3 | heuristic 2.0.0 | 0.662497 | 1115.1 | [909.1, 1368.6] | 24 | 7 | 0 | 17 | 0 |
| 4 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 24 | 3 | 0 | 21 | 0 |

### FDN_top_16798_UB

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 2.237687 | 1388.7 | [1245.5, 1608.8] | 24 | 21 | 0 | 3 | 0 |
| 2 | xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 1.211248 | 1210.4 | [1096.0, 1375.7] | 24 | 14 | 0 | 10 | 0 |
| 3 | heuristic 2.0.0 | 0.420801 | 1073.1 | [906.9, 1267.2] | 24 | 8 | 0 | 16 | 0 |
| 4 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 24 | 5 | 0 | 19 | 0 |

### FDN_top_17463_BG

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 1.516351 | 1263.4 | [1122.8, 1459.0] | 24 | 17 | 0 | 7 | 0 |
| 2 | draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 1.388175 | 1241.2 | [1121.2, 1417.6] | 24 | 16 | 0 | 8 | 0 |
| 3 | heuristic 2.0.0 | 0.652068 | 1113.3 | [977.9, 1277.8] | 24 | 10 | 0 | 14 | 0 |
| 4 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 24 | 5 | 0 | 19 | 0 |

### FDN_top_20196_GpUR

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 1.534078 | 1266.5 | [1107.7, 1499.4] | 24 | 16 | 0 | 8 | 0 |
| 2 | draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 1.409981 | 1244.9 | [1087.5, 1484.6] | 24 | 15 | 0 | 9 | 0 |
| 3 | heuristic 2.0.0 | 1.166566 | 1202.7 | [1066.8, 1396.2] | 24 | 13 | 0 | 11 | 0 |
| 4 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 24 | 4 | 0 | 20 | 0 |

### FDN_top_20626_WG

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 3.023074 | 1525.2 | [1375.2, 1793.0] | 24 | 22 | 0 | 2 | 0 |
| 2 | xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 2.117526 | 1367.9 | [1195.9, 1612.3] | 24 | 17 | 0 | 7 | 0 |
| 3 | heuristic 2.0.0 | 0.171169 | 1029.7 | [785.2, 1239.1] | 24 | 5 | 0 | 19 | 0 |
| 4 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 24 | 4 | 0 | 20 | 0 |

### FDN_top_21511_WUR

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 3.235279 | 1562.0 | [1436.6, 1749.9] | 24 | 21 | 0 | 3 | 0 |
| 2 | draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 2.863719 | 1497.5 | [1383.3, 1685.0] | 24 | 19 | 0 | 5 | 0 |
| 3 | heuristic 2.0.0 | 0.371560 | 1064.5 | [866.1, 1323.5] | 24 | 5 | 0 | 19 | 0 |
| 4 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 24 | 3 | 0 | 21 | 0 |

### FDN_top_23736_U

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 4.303452 | 1747.6 | [1661.6, 1891.9] | 24 | 24 | 0 | 0 | 0 |
| 2 | xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 2.317109 | 1402.5 | [1277.8, 1544.2] | 24 | 15 | 0 | 9 | 0 |
| 3 | heuristic 2.0.0 | 0.915716 | 1159.1 | [1030.0, 1347.7] | 24 | 7 | 0 | 17 | 0 |
| 4 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 24 | 2 | 0 | 22 | 0 |

### FDN_top_24789_BGpW

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 2.186512 | 1379.8 | [1222.9, 1609.6] | 24 | 21 | 0 | 3 | 0 |
| 2 | draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 0.797190 | 1138.5 | [954.5, 1361.0] | 24 | 11 | 0 | 13 | 0 |
| 3 | heuristic 2.0.0 | 0.797190 | 1138.5 | [1000.0, 1316.8] | 24 | 11 | 0 | 13 | 0 |
| 4 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 24 | 5 | 0 | 19 | 0 |

### FDN_top_26941_WB

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 2.597651 | 1451.3 | [1331.2, 1642.4] | 24 | 19 | 0 | 5 | 0 |
| 2 | draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 2.445379 | 1424.8 | [1305.7, 1612.2] | 24 | 18 | 0 | 6 | 0 |
| 3 | heuristic 2.0.0 | 1.153656 | 1200.4 | [1064.6, 1385.2] | 24 | 9 | 0 | 15 | 0 |
| 4 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 24 | 2 | 0 | 22 | 0 |

### FDN_top_28740_RG

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 1.540373 | 1267.6 | [1147.1, 1451.3] | 24 | 19 | 0 | 5 | 0 |
| 2 | draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 1.004980 | 1174.6 | [1063.1, 1343.8] | 24 | 15 | 0 | 9 | 0 |
| 3 | uniform 2.0.0 | 0.000000 | 1000.0 | [1000.0, 1000.0] | 24 | 7 | 0 | 17 | 0 |
| 4 | heuristic 2.0.0 | 0.000000 | 1000.0 | [851.8, 1146.1] | 24 | 7 | 0 | 17 | 0 |

## Halts and truncations after each bot's selection

| Bot | Games | Halts | Halt rate | Truncations | Truncation rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| xmage-mad7-fair-s5 0.3.0+bd1013c8bc4c | 384 | 0 | 0.000 | 0 | 0.000 |
| draftzero-fdn-gnn-100-fair draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696 | 384 | 0 | 0.000 | 0 | 0.000 |
| heuristic 2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| uniform 2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |

## Notes

- natural results and forfeits are rated (a forfeit is a loss for the forfeiting bot); truncated and halted games are excluded
- games/W/D/L count seat-games: a mirror game is two seat-games for the same bot
- the Bradley-Terry fit excludes mirror matchups
- prior: each rated matchup adds one virtual drawn game to the fit and every bootstrap refit
- ratings, matchup scores, intervals, and sign tests use complete seat-swapped pairs; W/D/L counts every rated game
- intervals are deck-resampled: each replicate draws as many decks as the pool holds, with replacement, one draw shared by all matchups, and takes every complete pair played on each drawn deck (a deck drawn twice counts twice; the prior's virtual draw is added once per matchup); they measure sensitivity to the deck mix, not play beyond the pool
- subratings per training-style tag are a filtered recomputation over the same ledger
- Elo display = rating * 400 / ln(10) + 1000; the anchor displays at exactly 1000
- fixed-point integers: rating_log_units_e6 = rating * 1e6, elo_milli = Elo * 1e3
- deck slices (when games use more than one deck pairing): each pairing's ratings recomputed from its games alone, with the same anchor and prior and stats seeds derived per slice; a slice's intervals resample its seat-swapped pairs (the paired bootstrap)
- halt and truncation rates count the games halted or truncated right after the bot's own selection, over every game it played
- Reference-panel rating: entrants are compared through shared local opponents. Unplayed head-to-head matchups are not measured; matchup-specific strengths can differ from the ranking. Compatible earlier evaluations are reused, so this is a dated model measurement. Elo and its interval can change when the combined results are refitted without replaying earlier games.
