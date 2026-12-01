# Row-plan rule for blank cells (Eder1994's Ba2+) -- Haiku test (2026-12-01)

Written before the run. Question: does a rule in the row-plan prompt stop Haiku from filling a blank condition cell from the
other half of a side-by-side table (3 of 5 saved Haiku plans call Eder1994's Ca2+ 2.50 M / 87 C set Ba2+)? `run.py` (the rule
is inserted in a test copy of the prompt; the app's prompts aren't changed), batch, no caching, rows from tables only.

- Eder1994, 10 plans with and 10 without: wrong = any of the 13 sets has another cation, concentration or temperature.
- 15 other papers, one plan each way: number of sets, rows and labels that change; each change looked at.
- Go on to Sonnet only if the rule leaves at most 1 of 10 Eder plans wrong, the plain prompt leaves at least 3, and no other
  paper's plan gets worse. Approved: about $0.25 (Mickey, 2026-12-01).

## Result ($0.095, 50 requests, economy models in batch; first request $0.0040)

Eder1994: plain prompt 2 of 10 plans wrong (both the Ba2+ 2.50 M / 87 C set), with the rule 0 of 10; 42 rows in all 20 plans. Too few to
tell apart (Fisher two-sided p = 0.47), and the plain prompt didn't reach the 3 of 10 set beforehand. **Stopped: not tried on Sonnet,
the app's prompts unchanged.** (With the five saved Haiku plans, 3 wrong, the plain prompt is 5 of 15 -- older app versions, so only
an indication.)

Other papers, one plan each way: 8 of 15 have the same sets and rows; 7 differ. The plans vary that much anyway. Sets, rows:

| Paper | plain | rule | saved Haiku (plain, earlier) | saved Sonnet |
|---|---|---|---|---|
| Chung1971 | 2, 9 | 4, 10 | 2, 9 / 9, 15 | 7, 15 |
| Huber1998 | 34, 46 | 8, 46 | 4, 46 | 4, 46 |
| Nooner1977 | 6, 6 | 1, 6 | 1, 6 | 1, 6 |
| Rabinowitz1978 | 18, 25 | 17, 24 | 12, 24 | 5, 25 / 6, 25 |
| Rishpon1982 | 16, 16 | 3, 16 | 3, 16 | 3, 16 |
| Rode1990 | 6, 32 | 6, 41 | 17, 41 | 7, 41 |
| Watanabe1963 | 9, 39 | 10, 44 | 8, 30 | 6, 22 |

The plan differences weren't each read through, because one plan a side can't separate the rule from Haiku's variation; none of them is
evidence for or against it. A larger test of Eder1994 (30 plans a side, about $0.11) would settle that part.
