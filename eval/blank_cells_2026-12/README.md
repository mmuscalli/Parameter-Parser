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

## Second part: Eder1994, 30 more plans a side (2026-12-01, written before the run)

Approved: about $0.11 (Mickey, 2026-12-01). `run.py --eder30`: 30 new plans with and 30 without the rule, same set-up; stops if the
first request priced the 60 over $0.20. Judged on the 30 new a side (the first 10 a side reported beside them): the rule is worth
trying on Sonnet if the plain prompt leaves at least 6 of 30 plans wrong, the rule at most 1 of 30, and Fisher's two-sided p < 0.05.

### Result ($0.076, 60 requests)

The first try's cost guard priced every request like the first, which writes the paper to the cache ($0.0037; the others read it,
about $0.0013): it stopped after one plan (`base_10`, kept). The guard was corrected and the other 59 run.

| Eder1994 plans with a wrong set | without the rule | with the rule |
|---|---|---|
| 30 new a side | 7 of 30 | 6 of 30 |
| all 40 a side | 9 of 40 | 6 of 40 |

Fisher two-sided p = 1.0 (30 new), 0.57 (40). Every wrong plan is the same set: Ca2+ 2.50 M / 87 C read as Ba2+ (five rule plans), or
left without a cation ("cation unlabelled in right block", rule_21). All 80 plans have 42 rows. **The rule doesn't stop the mistake
on Haiku: not adopted, not tried on Sonnet.** The first 10 a side (2 vs 0) were chance. Haiku makes it in about a fifth of plans.
