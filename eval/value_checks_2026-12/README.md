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

## The 30 other flags, read one by one (2026-12-03, Mickey: go through them)

Each flagged table's words (text layer, else recognition) beside the compound columns its rows hold (`dossier` in the
session; same scan). Of the 33 flags: 3 checked before (real), and of the other 30:

| verdict | flags |
|---|---|
| real miss (20) | chang1969 T2 (diglycine yields), chen2007 T2 / T3 (reagents; starting amino acids), eder1992 T2 (AspGly / GlyAsp %), leman2004 T2 and leman2015 T2 (L-Leu / L-Tyr / L-Gln reactants, COS), nooner1977 T2 (phenylalanine's own %), pulletikurti2022 S2 / S3 (ZnCl2, imidazole; D-proline), rabinowitz1978 T2 (trimetaphosphate yields), rabinowitz1985 T1 (the base used), rishpon1982 T1 / T3 (AMP / ADP / ATP %, glycine), truman2024 T1 (Gly7, Gly9-13), watanabe1963 T4 / T7 / T8 and its '_unlocked' copy T3 / T4 / T7 / T8 (the starting glycine amount; one paper run twice) |
| plausible, not confirmed (3) | iqubal2017 T2 (alanine), takaoka1991 (a label's 5'-GMP 0.24 M, no GMP in the rows), dacosta2022 T2 (valine film; a model-parameter table) |
| false alarm (4) | frenkelpinter2020 T1 ('Gly (10 mM)', 'Gly 40' joined into oligomers), chen2007 T1 ('Na CO' of Na2CO3 read as CO), mckay1997 T2 ('CO' of CO2, subscript lost -- not fixable from the text), eder1994 (NH4+ with NH4Cl; fixed in 0.6.53) |
| no experimental data in the table (3) | caimi2024 T1 (a literature comparison), song2024 T2 (sequencing reads), frenkelpinter2020 T1 (a literature summary) |

Fixed (0.6.54): a name joined with the number after it counts only in a ladder (3+ such names each within 2 of the
next: Cleaves2008's recognised 'Gly 3', 'Gly 4', 'Gly 6'); a formula fragment after an element symbol ('Na' 'CO') is
skipped. Rescan: 31 flags in 21 papers; chen2007 T1, frenkelpinter2020's oligomers and eder1994 gone, nothing new
(frenkelpinter2020 still lists COS and the amino acids its summary names). Cleaves2008: 7 of 12 planted still caught.
