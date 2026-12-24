# Spellbench leaderboard: pauper-bo1

- Games: 384 played, 384 rated (forfeits rated as losses: 0; unrated: truncated 0, halted 0)
- Anchor: uniform 2.0.0, fixed at 0.000000 log units (Elo display 1000.0)
- Status: fit_failed (reference_id has no games)
- Rating: anchored Bradley-Terry MM, draws count half, 1 virtual draw(s) per matchup; CI95: paired bootstrap over seat-swapped pairs (2000 replicates, 0 failed, status not_applicable)

| Rank | Bot | Rating | Elo | CI95 (Elo) | Games | W | D | L | Forfeit L |
| ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| - | oh2-r2s1-b512 pauper-v2.0.0 | - | - | - | 128 | 31 | 0 | 97 | 0 |
| - | heuristic 2.0.0 | - | - | - | 0 | 0 | 0 | 0 | 0 |
| - | oh2-r2s1-b512-argmax pauper-v2.0.0 | - | - | - | 128 | 29 | 0 | 99 | 0 |
| - | fmw120b-q3c-d1-l1-u1347680 pauper-v2.0.0 | - | - | - | 384 | 307 | 0 | 77 | 0 |
| - | gorge-ar8 gorge-26257e0eda17/adapter-0.2.0/neutral-0.1.0 | - | - | - | 0 | 0 | 0 | 0 | 0 |
| - | g115 pauper-v2.0.0 | - | - | - | 128 | 17 | 0 | 111 | 0 |
| - | uniform 2.0.0 | - | - | - | 0 | 0 | 0 | 0 | 0 |
| - | c12 pauper-v2.0.0 | - | - | - | 0 | 0 | 0 | 0 | 0 |

## Matchups (W/D/L from bot A's perspective, rated games)

| Bot A | Bot B | Games | A wins | Draws | B wins | A score | A score CI95 | Sign test p |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| oh2-r2s1-b512 | fmw120b-q3c-d1-l1-u1347680 | 128 | 31 | 0 | 97 | 0.2422 | [0.1719, 0.3203] | 0.0000 |
| oh2-r2s1-b512-argmax | fmw120b-q3c-d1-l1-u1347680 | 128 | 29 | 0 | 99 | 0.2266 | [0.1562, 0.3047] | 0.0000 |
| fmw120b-q3c-d1-l1-u1347680 | g115 | 128 | 111 | 0 | 17 | 0.8672 | [0.8125, 0.9219] | 0.0000 |

## Subratings by training-style tag

### tag: baseline

skipped: fewer_than_two_bots

### tag: heuristic

skipped: no_rated_games

### tag: reinforcement-learning

| Bot | Rating | Elo | Games | W | D | L |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| fmw120b-q3c-d1-l1-u1347680 pauper-v2.0.0 | 1.129865 | 1196.3 | 384 | 307 | 0 | 77 |
| oh2-r2s1-b512 pauper-v2.0.0 | 0.000000 | 1000.0 | 128 | 31 | 0 | 97 |
| oh2-r2s1-b512-argmax pauper-v2.0.0 | -0.085903 | 985.1 | 128 | 29 | 0 | 99 |
| g115 pauper-v2.0.0 | -0.721959 | 874.6 | 128 | 17 | 0 | 111 |


## Deck grid

### Deck vs deck: all games

Row deck's score in percent over complete pairs (games in parentheses).

| Deck | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Wildfire | - | 33 (12) | 58 (12) | 42 (12) | 58 (12) | 33 (12) | 42 (12) | 50 (12) |
| Rally | 67 (12) | - | 67 (12) | 67 (12) | 100 (12) | 58 (12) | 83 (12) | 67 (12) |
| Affinity | 42 (12) | 33 (12) | - | 42 (12) | 50 (12) | 25 (12) | 67 (12) | 42 (12) |
| Elves | 58 (12) | 33 (12) | 58 (12) | - | 83 (12) | 50 (12) | 75 (12) | 42 (12) |
| Spy | 42 (12) | 0 (12) | 50 (12) | 17 (12) | - | 33 (12) | 50 (12) | 42 (12) |
| Burn | 67 (12) | 42 (12) | 75 (12) | 50 (12) | 67 (12) | - | 50 (12) | 33 (12) |
| CawGates | 58 (12) | 17 (12) | 33 (12) | 25 (12) | 50 (12) | 50 (12) | - | 25 (12) |
| Faeries | 50 (12) | 33 (12) | 58 (12) | 58 (12) | 58 (12) | 67 (12) | 75 (12) | - |

| Deck | Elo | CI95 (Elo) |
| --- | ---: | --- |
| Rally | 1638.3 | [1590.6, 1699.6] |
| Elves | 1541.6 | [1499.7, 1585.7] |
| Faeries | 1541.6 | [1499.1, 1586.4] |
| Burn | 1527.5 | [1485.7, 1564.7] |
| Wildfire | 1471.7 | [1436.0, 1506.6] |
| Affinity | 1457.6 | [1406.2, 1506.8] |
| CawGates | 1421.9 | [1383.5, 1457.8] |
| Spy | 1399.8 | [1359.6, 1435.8] |

Transitivity: observed scores differ from the deck ratings' predictions by 9.4 points RMS.

### Deck vs deck: strong pilots (top half of the table)

- Status: skipped (fewer than four rated bots)

### Robustness: score by own deck

| Bot | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| oh2-r2s1-b512 | 12 | 56 | 19 | 25 | 19 | 19 | 6 | 38 |
| oh2-r2s1-b512-argmax | 12 | 50 | 12 | 31 | 12 | 31 | 12 | 19 |
| fmw120b-q3c-d1-l1-u1347680 | 83 | 92 | 71 | 88 | 60 | 85 | 71 | 90 |
| g115 | 0 | 38 | 19 | 19 | 0 | 19 | 0 | 12 |

### Robustness: score by opponent's deck

| Bot | Wildfire | Rally | Affinity | Elves | Spy | Burn | CawGates | Faeries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| oh2-r2s1-b512 | 19 | 6 | 38 | 19 | 38 | 6 | 44 | 25 |
| oh2-r2s1-b512-argmax | 25 | 19 | 19 | 6 | 56 | 31 | 25 | 0 |
| fmw120b-q3c-d1-l1-u1347680 | 92 | 52 | 83 | 75 | 90 | 77 | 94 | 77 |
| g115 | 6 | 0 | 31 | 12 | 25 | 6 | 19 | 6 |

## Halts and truncations after each bot's selection

| Bot | Games | Halts | Halt rate | Truncations | Truncation rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| oh2-r2s1-b512 pauper-v2.0.0 | 128 | 0 | 0.000 | 0 | 0.000 |
| heuristic 2.0.0 | 0 | 0 | - | 0 | - |
| oh2-r2s1-b512-argmax pauper-v2.0.0 | 128 | 0 | 0.000 | 0 | 0.000 |
| fmw120b-q3c-d1-l1-u1347680 pauper-v2.0.0 | 384 | 0 | 0.000 | 0 | 0.000 |
| gorge-ar8 gorge-26257e0eda17/adapter-0.2.0/neutral-0.1.0 | 0 | 0 | - | 0 | - |
| g115 pauper-v2.0.0 | 128 | 0 | 0.000 | 0 | 0.000 |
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
