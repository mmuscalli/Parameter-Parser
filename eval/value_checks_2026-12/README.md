# Value checks against labels, tables and figures (2026-12-03)

Mickey: safeguards for the mistakes the data pack check planted unnoticed (Cleaves2008, synthetic S1-S3), written for
any chemistry data pack. `calculators/value_checks.py`, flags only; declared as module calculations: solution_chemistry's
`label_compounds`, `repeated_results`, `table_compounds`, the core Rows module's `figure_checks`.

## Planted mistakes caught (data pack check, Cleaves2008, 12 planted)

Before: 0 of 12 flagged. After: 7 -- (Gly)4 and (Gly)6 left out / given once (table_compounds: Table 1 prints 'Gly4',
'Gly6'), both panels' y axis read wrong (figure_checks: calibration against the tick labels read on the figure), the
two series swapped (figure_checks: 'gly2' stored as cyclo_Gly-Gly). Still silent: a product named as another product
in one set (both names still have values), and (Gly)5 (text recognition doesn't read 'Gly5' in this scanned table).
Synthetic: S1's salt read as another salt (label_compounds; the open gap closed), S1's Gly-Gly-Gly left out
(table_compounds), S2's one yield for every row (repeated_results) -- tests/test_synthetic_answers.py.

## False alarms (`scan.py`: the latest prebiotic run of each of 89 papers rebuilt, free)

| pass | flags | papers | fixed after reading them |
|---|---|---|---|
| 1 | 52 | 28 | (the label reader missed names with digits: 'CaCl2') |
| 2 | 55 | 29 | 'mM' read as Met-Met (my capitalised-name fallback), letter codes 'AA' / 'GG' / 'AAAA...' read as peptides, an ion in a label or table with its salt in the rows ('NH4+' / NH4Cl), log-axis tick labels a few % off their ticks, results compared after rounding to 9 decimals (5e-31 and 3e-51 equal) |
| 3 | 33 | 22 | ion/salt rule applied to tables too (eder1994) |

The remaining table_compound flags read as real (three checked against their tables): rishpon1982 Table 2 (ATP / ADP /
AMP percentages, the rows only have temperatures), watanabe1963 Table 3 (the glycine amount), chung1971 Table 2 (the
starting glycine and diglycine) -- columns the extraction left out. One label_compound (takaoka1991: a label names
5'-GMP 0.24 M, the rows have no GMP) not checked. gregoire2018 couldn't be rebuilt (a step's saved answer missing).
Tolerances: figure ticks 5% of the span (linear), 15% of the value (log); repeated results from 3 rows, zeros not counted.

## The test run that stalled (2026-12-03)

check_test_robustness's first pass hung for 46 min: tests/test_exoplanets.py waiting inside macOS Vision text recognition
(VNRecognizeTextRequest), called by table_compounds for a table without a text layer. Now the text layer first, and text
recognition only in a thread limited to 30 s (`RECOGNITION_SECONDS`; a hang skips that table). Stopping the run mid-way
had left the prebiotic pack.json with a robustness variant's modules: restored from git.
The robustness rounds also showed the new tests assumed the pack's exact steps (a probe module's step, impact_shock
linked): `RunConfig.rebuild_missing_empty` -- a rebuild answers a step the earlier run has no saved answer for with
nothing, as replays do (never saved or copied; on for pack_check and these tests; the report lists such steps as new,
not checked). Normal rebuilds still stop and point to Resume. All four rounds: 110 passed.
