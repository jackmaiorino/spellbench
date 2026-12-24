# Spellbench leaderboard: pauper-bo1

- Games: 384 played, 384 rated (forfeits rated as losses: 0; unrated: truncated 0, halted 0)
- Anchor: uniform 2.0.0, fixed at 0.000000 log units (Elo display 1000.0)
- Status: fit_failed (reference_id has no games)
- Rating: anchored Bradley-Terry MM, draws count half, 1 virtual draw(s) per matchup; CI95: paired bootstrap over seat-swapped pairs (2000 replicates, 0 failed, status not_applicable)

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| - | oh2-r2s1-b512 pauper-v2.0.0 | - | - | - | 128 | 17 | 0 | 111 | 0 |
| - | heuristic 2.0.0 | - | - | - | 0 | 0 | 0 | 0 | 0 |
| - | oh2-r2s1-b512-argmax pauper-v2.0.0 | - | - | - | 128 | 27 | 0 | 101 | 0 |
| - | gorge-ar8 gorge-26257e0eda17/adapter-0.2.0/neutral-0.1.0 | - | - | - | 0 | 0 | 0 | 0 | 0 |
| - | g115 pauper-v2.0.0 | - | - | - | 128 | 16 | 0 | 112 | 0 |
| - | fmw120b-q3c-d1-l1-u1347680-paired-64k pauper-v2.0.0 | - | - | - | 384 | 324 | 0 | 60 | 0 |
| - | uniform 2.0.0 | - | - | - | 0 | 0 | 0 | 0 | 0 |
| - | c12 pauper-v2.0.0 | - | - | - | 0 | 0 | 0 | 0 | 0 |

## Matchups (W/D/L from bot A's perspective, rated games)

| Bot A | Bot B | Games | A wins | Draws | B wins | A score | A score CI95 | Sign test p |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| oh2-r2s1-b512 | fmw120b-q3c-d1-l1-u1347680-paired-64k | 128 | 17 | 0 | 111 | 0.1328 | [0.0859, 0.1875] | 0.0000 |
| oh2-r2s1-b512-argmax | fmw120b-q3c-d1-l1-u1347680-paired-64k | 128 | 27 | 0 | 101 | 0.2109 | [0.1406, 0.2812] | 0.0000 |
| g115 | fmw120b-q3c-d1-l1-u1347680-paired-64k | 128 | 16 | 0 | 112 | 0.1250 | [0.0703, 0.1875] | 0.0000 |

## Subratings by training-style tag

### tag: baseline

skipped: fewer_than_two_bots

### tag: heuristic

skipped: no_rated_games

### tag: reinforcement-learning

| Bot | Rating | Elo | Games | W | D | L |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| fmw120b-q3c-d1-l1-u1347680-paired-64k pauper-v2.0.0 | 1.851824 | 1321.7 | 384 | 324 | 0 | 60 |
| oh2-r2s1-b512-argmax pauper-v2.0.0 | 0.545951 | 1094.8 | 128 | 27 | 0 | 101 |
| oh2-r2s1-b512 pauper-v2.0.0 | 0.000000 | 1000.0 | 128 | 17 | 0 | 111 |
| g115 pauper-v2.0.0 | -0.067769 | 988.2 | 128 | 16 | 0 | 112 |

### tag: search

skipped: fewer_than_two_bots


## Deck grid

### Deck vs deck: all games

Row deck's score in percent over complete pairs (games in parentheses).

| Deck | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Wildfire | - | 25 (12) | 50 (12) | 42 (12) | 42 (12) | 42 (12) | 50 (12) | 42 (12) |
| Rally | 75 (12) | - | 58 (12) | 67 (12) | 67 (12) | 67 (12) | 67 (12) | 58 (12) |
| Affinity | 50 (12) | 42 (12) | - | 33 (12) | 50 (12) | 42 (12) | 42 (12) | 58 (12) |
| Elves | 58 (12) | 33 (12) | 67 (12) | - | 83 (12) | 33 (12) | 58 (12) | 50 (12) |
| Spy | 58 (12) | 33 (12) | 50 (12) | 17 (12) | - | 42 (12) | 58 (12) | 42 (12) |
| Burn | 58 (12) | 33 (12) | 58 (12) | 67 (12) | 58 (12) | - | 50 (12) | 42 (12) |
| CawGates | 50 (12) | 33 (12) | 58 (12) | 42 (12) | 42 (12) | 50 (12) | - | 50 (12) |
| Faeries | 58 (12) | 42 (12) | 42 (12) | 50 (12) | 58 (12) | 58 (12) | 50 (12) | - |

| Deck | Elo | CI95 (Elo) |
| --- | ---: | --- |
| Rally | 1589.8 | [1540.6, 1644.7] |
| Elves | 1527.0 | [1479.3, 1576.0] |
| Burn | 1513.4 | [1478.7, 1548.1] |
| Faeries | 1506.6 | [1465.4, 1548.0] |
| CawGates | 1479.5 | [1445.0, 1513.3] |
| Affinity | 1472.7 | [1437.4, 1506.8] |
| Spy | 1459.0 | [1422.7, 1499.5] |
| Wildfire | 1452.1 | [1422.1, 1479.6] |

Transitivity: observed scores differ from the deck ratings' predictions by 8.0 points RMS.

### Deck vs deck: strong pilots (top half of the table)

- Status: skipped (fewer than four rated bots)

### Robustness: score by own deck

| Bot | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| oh2-r2s1-b512 | 0 | 38 | 12 | 19 | 6 | 12 | 0 | 19 |
| oh2-r2s1-b512-argmax | 19 | 56 | 0 | 19 | 12 | 25 | 19 | 19 |
| g115 | 0 | 19 | 12 | 44 | 6 | 12 | 0 | 6 |
| fmw120b-q3c-d1-l1-u1347680-paired-64k | 79 | 90 | 83 | 81 | 79 | 88 | 88 | 88 |

### Robustness: score by opponent's deck

| Bot | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| oh2-r2s1-b512 | 25 | 6 | 25 | 12 | 12 | 6 | 12 | 6 |
| oh2-r2s1-b512-argmax | 25 | 19 | 12 | 12 | 31 | 31 | 25 | 12 |
| g115 | 12 | 6 | 12 | 31 | 19 | 0 | 0 | 19 |
| fmw120b-q3c-d1-l1-u1347680-paired-64k | 94 | 62 | 92 | 73 | 92 | 83 | 94 | 85 |

## Halts and truncations after each bot's selection

| Bot | Games | Halts | Halt rate | Truncations | Truncation rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| oh2-r2s1-b512 pauper-v2.0.0 | 128 | 0 | 0.000 | 0 | 0.000 |
| heuristic 2.0.0 | 0 | 0 | - | 0 | - |
| oh2-r2s1-b512-argmax pauper-v2.0.0 | 128 | 0 | 0.000 | 0 | 0.000 |
| gorge-ar8 gorge-26257e0eda17/adapter-0.2.0/neutral-0.1.0 | 0 | 0 | - | 0 | - |
| g115 pauper-v2.0.0 | 128 | 0 | 0.000 | 0 | 0.000 |
| fmw120b-q3c-d1-l1-u1347680-paired-64k pauper-v2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| uniform 2.0.0 | 0 | 0 | - | 0 | - |
| c12 pauper-v2.0.0 | 0 | 0 | - | 0 | - |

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
