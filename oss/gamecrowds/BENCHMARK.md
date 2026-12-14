# GameCrowds benchmark: the four checks each version has to pass, and the results so far

GameCrowds tests its creator matching on games it was never tuned on, and records every result as a count, misses included. This page covers four test rounds run in December 2026 on PC horror games sampled from Steam. The current version is v6.

The table below measures GameCrowds' full creator finder, version by version. The lead search in this package uses v6's rules for picking comps and its check that each video is about the right game, applied to YouTube results from your own key. Open each video before you pitch. In a side-by-side comparison, this package reproduced all 36 comp lists from the benchmark runs when it was given the original Steam tag weights used in those runs. Those weights don't ship with the package, so if you build a tag weight table from your own Steam tag data, your rankings can differ.

## How it's measured

- **Test games are picked in advance, and the matching is never tuned on them.** Each test set has 8 games. The first set, called the held-out set, had four titles named in GameCrowds' research notes plus four picked by rules written down before the test. From test 2 on, an AI agent picked all 8 games using those same rules. The agent that tunes the matching never sees a test set until that version is locked.
- **The targets are set before each test.** Each round's plan writes down what counts as a pass before any test game runs.
- **Known creators come from two labelers working separately.** A labeler is an AI agent that searches for coverage and rates results. For each test game, two labelers look for creators who covered it and record each video link with its date. A creator counts as known when both labelers confirm them. Matt Burns, who runs GameCrowds, settles any disagreements.
- **Ratings are version-blind.** Since test 4, the labelers rate one shuffled file with the version and rank removed, so they can't tell which version produced a match.
- **Every test set includes one game nobody has covered (the no-hit game).** The right answer for it is "not enough matches", with no wrong matches shown.

The four checks each version has to pass:

1. At least 4 of the first 5 matches are relevant, on at least four test games.
2. On the no-hit game, it says "not enough matches" and shows no match the labelers reject.
3. Every video link opens the exact video, of the right game, with the right date.
4. It finds at least one known creator for every test game that has any.

## Results so far

| Test | Known creators | Version | First 5 relevant | No-hit game | Links to the wrong game | Known creators found |
|---|---|---|---|---|---|---|
| Held-out | 67 | v3.0 | 31 of 40 | failed: 33 matches shown | 22 of about 125 | 7 of 67 |
| Test 2 | not built | v3.0 | 34 of 40 | failed: the rule didn't trigger | 30 of 140 | not measured |
| Test 2 | not built | v4 | 34 of 40 | failed: the rule didn't trigger | 26 of 138 | not measured |
| Test 3 | 105 | v4 | 24 of 35 | failed: 27 matches listed | not counted separately | 1 of 105 |
| Test 3 | 105 | v4.1 | 26 of 35 | failed: 27 matches listed | not counted separately | 1 of 105 |
| Test 4 | 136 | v4.1 | 32 of 35 | failed: 23 matches listed | 0 of 75 | 5 of 136 |
| Test 4 | 136 | v6 | 35 of 35 | passed: nothing shown | 0 of 66 | 5 of 136 |

On test 4, v6 passed checks 1, 2 and 3. All 7 games with coverage had at least 4 of 5 relevant matches, the no-hit game showed nothing, and all 66 video links in its first five matches opened with the right dates. It's the first version to pass the no-hit check. It missed check 4, because three of the seven games with coverage got no known creator.

## What each count means

- **First 5 relevant.** Of the first five creators shown for each game with coverage, how many both labelers rated a strong or plausible fit. Test 4 counts 7 games, so 35 items. The held-out and test 2 counts of 40 also include the no-hit game. Where the labelers split, or the rating rules left a question open, a written ruling decides. Matt ruled on the three split items on test 3 and on two of test 4's four open questions. The AI agent coordinating the test ruled on the other two, in writing.
- **No-hit game.** What the version showed for the game nobody has covered. On test 3 the rule triggered, but both versions still listed matches, and one of the first five was rejected.
- **Links to the wrong game.** Video links that open a real video of a different game, such as a sequel or a game with a similar name. Before test 4, a hand check after each run removed them. On test 4 neither labeler found one. The counts for all three tests cover the video links of the items the labelers rated, the first five per game. On the held-out set, the rated items also include five refills: matches that moved up into the first five after the hand check removed others.
- **Known creators found.** How many of the known creators appear anywhere in the version's results. Of v6's 131 misses on test 4, 122 creators never appear in the data the run collected, so the version never had a chance to show them.
- **Seeding, tried on the 28 development games.** Filling the creator database from YouTube searches on recent horror releases doubled how many known creators were in the data, from 52 to 105 of 283. Known creators found went to 27, against 26 for v6 without seeding and a target of 46. Seeding isn't part of v6.
