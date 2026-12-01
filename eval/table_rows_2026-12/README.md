# Row-level check of Claude's table values (2026-12-01)

Every saved chemistry answer of ten papers (121 distinct; Sonnet, Haiku,
two Opus): is each value in the exact table cell its labels name? Then, for five papers, do the dataset rows'
conditions match the table row the values came from? Local, free. `check.py` (answers), `dataset.py` (datasets), `cells.py`
(trusted cells; faisal2005's from its exact text, the rest read by eye by Claude; Bujdak's entered twice, agreeing).

Answers, values from table cells (not captions, footnotes, text, initial values):

| | right cell | wrong row / set | not placed |
|---|---|---|---|
| Sonnet | 6,552 | 0 | 45 |
| Haiku | 2,699 | 9 | 16 |
| Opus (model standard's extraction runs) | 160 | 7 | 0 |
| no model recorded | 38 | 0 | 0 |

(Not placed: Schwendinger Table 2 and a ratio name the check has no column for. The same ten tables were read many times.)

Found:
1. **Eder1994 Table 2, Ca2+ 2.50 M at 87 C recorded as Ba2+** -- the row plan, 3 of 5 Haiku answers (none of 4 Sonnet): a
   blank cation cell carried down from the neighbouring Ba row (the two halves of the table are side by side). In two
   datasets: BaCl2 2500 mM on 3 rows each (the third answer's run wrote no salt). No flag names it in the run looked at.
2. **The model standard (ms_P2, FerrisErtem1993)** labels Table I's p3A row '9:1 ImpA, p2A (second)': 7 values under the
   wrong reactant. The standard is used as the reference in eval/accuracy_2026-11.
3. **Bujdak1994, glycine 1000 times too high in 3 of 13 datasets** (2 Sonnet, 1 Haiku; up to 1e6 mM = 1000 M): the header prints
   'c(gly)/mmol', the methods give mol/l; as an amount, 10 mmol in 1 mL is calculated as 10,000 mM. The calculation is listed
   as a flag and the value has medium confidence, but nothing says it is impossible. Table 1 and 2 sets, not all in each run.
4. Conditions missing rather than wrong: Eder salt not written (0.6.0 runs, new compounds not accepted; 71 rows), Huber pH (61).

Datasets: faisal2005 325 / 325 rows, Schwendinger 18 / 18 and Huber 135 / 135 with conditions recorded agree on time (and pH or
temperature). Bujdak 'contradictions' for sets 008 / 009 day 1 are Table 2 rows that match a Table 1 value by chance.

Limits: a value missing from an answer isn't counted; nine papers' trusted values were read by Claude; not the row of text, figure
or SI values; only tables that were read well enough to compare.
