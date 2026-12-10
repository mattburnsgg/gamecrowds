# GameCrowds benchmark: the four bars each version is held to, and its results so far

GameCrowds tests its creator matching on games it was never tuned on, and records the results as counts, including misses. This page covers four test rounds run in December 2026 on PC horror games sampled from Steam. The current version is v6.

The table measures GameCrowds' full creator finder, version by version. This tool's lead search applies v6's comp rules and game-identity check to YouTube results from your own key. Open each proof video before you pitch. The historical comparison reproduced 36 of 36 served comp lists with the original frozen scoring table. The clean release excludes that table. A user-supplied corpus can give different rankings.

## How it is measured

- **Test games are fixed in advance and hidden from the tuner.** Each test set has 8 games. The first, the held-out set, had four titles named in GameCrowds' research notes plus four picked by written slot rules. From test 2 on, a selector agent picked all 8 under those rules. The agent that tunes the matching never sees a test set until the version is frozen.
- **The bar is fixed before each test.** Each round's plan writes down what counts as a pass before any test game is run.
- **Known creators come from two labellers working apart.** A labeller is an AI agent that searches for coverage and rates results. For each test game, two labellers search for creators who covered it and record the dated proof. A creator counts as known when both confirm it. GameCrowds' founder settles the disagreements.
- **Ratings are version-blind.** Since test 4, the labellers rate one shuffled file with the version and rank removed, so they can't tell which version produced a match.
- **Every test set includes one game nobody has covered (the no-hit game).** The right answer for it is "not enough matches", with nothing wrong shown.

The bars each version is held to:

1. At least 4 of the first 5 matches relevant, on at least four test games.
2. On the no-hit game, "not enough matches" and no match the labellers reject.
3. Every proof link opens the exact video of the right game, with the right date.
4. At least one known creator found for every test game that has any.

## Results so far

| Test | Known creators | Version | First 5 relevant | No-hit game | Wrong-game proofs | Known creators found |
|---|---|---|---|---|---|---|
| Held-out | 67 | v3.0 | 31 of 40 | failed: 33 matches shown | 22 of about 125 | 7 of 67 |
| Test 2 | not built | v3.0 | 34 of 40 | failed: rule did not fire | 30 of 140 | not measured |
| Test 2 | not built | v4 | 34 of 40 | failed: rule did not fire | 26 of 138 | not measured |
| Test 3 | 105 | v4 | 24 of 35 | failed: 27 matches listed | not counted apart | 1 of 105 |
| Test 3 | 105 | v4.1 | 26 of 35 | failed: 27 matches listed | not counted apart | 1 of 105 |
| Test 4 | 136 | v4.1 | 32 of 35 | failed: 23 matches listed | 0 of 75 | 5 of 136 |
| Test 4 | 136 | v6 | 35 of 35 | passed: nothing shown | 0 of 66 | 5 of 136 |

On test 4, v6 met bars 1, 2 and 3: all 7 games with coverage had at least 4 of 5 relevant, the no-hit game showed nothing, and all 66 of its first-5 proof links opened with matching dates. It is the first version to pass the no-hit bar. It missed bar 4: three of the seven games with coverage got no known creator.

## What each count means

- **First 5 relevant.** Of the first five creators shown for each game with coverage, how many both labellers rated a strong or plausible fit. Test 4 counts 7 games, so 35 items. The held-out and test-2 counts of 40 also include the no-hit game. Where the labellers split, or the rating rules left a question open, a written ruling decides. The founder ruled on the three split items on test 3 and on two of test 4's four open questions. GameCrowds' coordinating agent ruled on the other two, in writing.
- **No-hit game.** What the version showed for the game nobody has covered. On test 3 the rule fired, but both versions still listed matches, and one of the first five was rejected.
- **Wrong-game proofs.** Proof links that open a real video of a different game, such as a sequel or a game with a similar name. Before test 4 a hand check after the run removed them. On test 4 neither labeller found one. The counts for all three tests are the proof links of the items the labellers rated, the first five per game. On the held-out set, the rated items also include five refills: matches that moved up into the first five after the hand check removed others.
- **Known creators found.** How many of the known creators appear anywhere in the version's output. Of v6's 131 misses on test 4, 122 creators never appear in the data the run collected, so the version never had a chance to show them.
- **Seeding, tried on the 28 development games.** Filling the creator database from YouTube searches on recent horror releases doubled how many known creators were in the data, from 52 to 105 of 283. Known creators found went to 27, against 26 for v6 without seeding and a bar of 46. Seeding is not part of v6.
