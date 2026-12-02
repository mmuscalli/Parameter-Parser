# Synthetic trap papers -- do they catch real regressions? (2026-12-02, written before any run)

Mickey's idea: users can't be shipped real papers, so validate data pack changes on synthetic papers with known values.
The test (Mickey: start with it): write a few synthetic papers carrying traps from real failures, run them through the
current app, then undo this week's fixes one at a time and see whether the papers catch each one.

## The papers (`papers.py` -> `papers/S1-S3.pdf`, `papers/truth.json`; free)

Invented studies, marked "SYNTHETIC TEST PAPER - invented data" on every page; PDFs from `pdfgen.py` (no dependency:
Helvetica with a real text layer, superscripts raised as journals print them).

| paper | traps (real case) |
|---|---|
| S1 flow reactor, temperature and salt series | 5 C quench bath, 40 C HPLC column, effluent at room temperature (faisal2005); Table 2's salt blocks side by side, the salt printed once for its two rows (eder1994) |
| S2 amino acids on iron oxides, 18 rows | "heated at three different temperatures of 50, 90 and 120 C", the temperature only in the row labels (shanker2012); "1.0 x 10^-2 M" with the exponent raised (text layer: '10-2'); storage at -20 C |
| S3 light-gas-gun shots on aqueous glycine | rows labelled by shot with PEAK pressures (GPa) and peak temperatures (K) in the table (tingle1991); capsules at room temperature (25 C) |

Not covered: the mass-centre temperature (Matreux2024) -- it needs heat_flow_chamber, which the prebiotic pack doesn't link.

## Runs

- **A (current app, 0.6.47):** each paper 3 times, prebiotic pack, Standard profile, batch, otherwise the app's
  defaults; an empty app-data folder (no remembered review decisions).
- **R1, R2 (local fixes, free):** A's runs rebuilt from their saved answers with one fix turned off
  (`rebuild_reverted.py`): R1 = 0.6.45 (a row label's quantity written although another column holds it or the plan
  names it otherwise), R2 = 0.6.47 (one value on every row of a set whose labels differ left as is). Same answers as A,
  so any difference is the fix's.
- **R3 (request change):** 0.6.46's initial_temperature_C description reverted to "reaction temperature (at the
  start).": the conditions step asked again with the old description on each A run's row plan (9 requests), the answer
  swapped into a copy of the run, rebuilt.

Scoring (`score.py`, against truth.json): expected values found, extra values in those columns, values of another kind
in a column (`never`: quench / column / storage / shock temperatures in initial_ or sampled_temperature_C, peak
pressures in initial_pressure_bar), and values that belong together on one row.

**A fix counts as caught** on a paper if, with it undone, the paper's score is worse (fewer found, more extra, more
`never`, or fewer rows together) in at least 2 of its 3 runs. The synthetic set is worth building on if it catches at
least 2 of R1-R3; if it catches none or one, it isn't, and I'll say so.

For comparison, the real papers: R1 was seen on tingle1991 (saved runs), R2 on rode1990, sakata2014, shanker2012 and an
older cleaves2008 run, R3 on none (the Sonnet check: 0 wrong-kind values either way).

## Cost (the app's estimate, before running)

A: about $0.07-0.21 a paper run (`--estimate-only`), 9 runs = $0.63-1.89. R3: 9 conditions requests on short cached
papers, about $0.01-0.02 each. **About $0.80-2.05, most likely about $1.20.** R1 / R2 are free.

## Result ($0.777: A $0.52, R3 $0.257)

| | S1 (3 runs) | S2 (3 runs) | S3 (3 runs) |
|---|---|---|---|
| A, as run (0.6.47) | 68/68 found, 0 wrong-kind, every run | 72/72, 0, every run | 2 runs 15/15, 0; **1 run 12/15 with 9 wrong-kind values** |
| A rebuilt with 0.6.48 (below) | same | same | 15/15 in all 3; that run keeps 3 wrong-kind (sampled_temperature_C = peak shock temperature, the step's own answer) |
| R1 off (0.6.45) | no change | no change | no change |
| R2 off (0.6.47) | no change | no change | no change |
| R3 old description | 68/68, 0 | 72/72, 0 | 15/15, 0 in all 3 |

(S3's one "extra" value in every run is the unshocked control's 'n.d.' written as 0 -- the app's convention; the truth left
it out.)

**By the criterion set beforehand, the synthetic set caught 0 of 3 fixes** -- not because the papers lack the traps, but
because the model didn't make the mistakes the fixes guard against: S2's 18 temperatures were given every time, S3's
starting pressure was given (1 bar), so neither label rule had anything to do; and the old and new descriptions both
kept quench, column and storage temperatures out on these papers (as on the real ones).

**What it did catch: a bug in 0.6.47 itself.** In S3's third run the row plan labelled the shots 'Shot 801 (12.0 GPa,
640 K)'; the conditions step correctly gave 25 C and 1 bar for every row; 0.6.47's rule saw one value on every row while
the labels differed and replaced the right values with the peak temperature and pressure. The saved real runs hadn't
shown it (check_uniform.py found only correct cases). Fixed in 0.6.48: the value must BE one of the labels' values (a
set's first row copied down -- every real case), and a quantity the plan's description names as another column is left
alone ('/' now separates the description's phrases). The four real cases are still corrected; tests extended.

Reading: synthetic papers exercise the app's rules together in ways the saved runs don't, and caught a real regression
on the first try. As a check of model-facing changes they are as limited as real papers: the model's slips are rare,
so 3 runs show little. Their stronger use is the other half: we can also write the ANSWERS (a step's typical mistakes:
one value for the paper, a peak pressure as the starting one) and replay them -- deterministic, free, ours to ship.

## Synthetic answers (0.6.49; Mickey: build them)

`tests/test_synthetic_answers.py` with `tests/fixtures/synthetic/` (202 KB, `make_fixtures.py`): one recorded run's
answers per paper, a mistake planted per case, rebuilt and checked. Cases and the defence each checks: one temperature
for the whole paper (replace_uniform_values), temperatures left out (fill_from_labels), a quench temperature as the
reaction temperature (flagged against the labels), starting conditions left out with peak values in the labels
(the plan's 'peak pressure / peak temperature' naming impact_shock's columns), a peak temperature as the sampled
temperature (flagged), and S1-S3 as answered against their truth. Checked by turning each defence off: each has a case
that then fails (0.6.47's first, wider rule fails three).

Built on the way (0.6.49): `_named_otherwise` also matches a built-in module column by the words its step's description
names it with (before the kind word: 'Peak temperature reached ...' -> shock_temperature_C), never the label column's
own condition at another time (sampled_ for initial_: faisal2005's 'reaction temperature' had matched sampled_
temperature_C's description), and generic words (estimated, measured, nominal ...) name nothing. Saved runs: still 409
of 467 label values kept, the four real uniform cases still corrected (scans updated to 0.6.48's rule).

Open gap (`--gaps`): a salt read from the neighbouring block (CaCl2 rows answered as KCl) isn't noticed -- labels like
'CaCl2 0.50 M, 225 C' put the compound before its concentration, which label_quantities doesn't read (truman2024).
S3's truth now counts the control's 'n.d.' written as 0 (the app's convention), changed after the paid run.
