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
