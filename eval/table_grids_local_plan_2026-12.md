# Plan: tables read by the app ("table grids") for local models (2026-12-01; not run)

Question: does qwen3.8:27b misread fewer table values when the app gives it the cells read from the PDF's text layer (it
maps rows and columns to variables and samples) than when it reads the table images? For Claude grids cost 6% more with no
gain (`table_grids_2026-11-07.md`): Claude reads these cells right already. qwen doesn't on dense tables: 96 of 1,644 located
teng2023 values disagree with the LaTeX's uncertainties (5.8%); the text layer's own reading of those tables is wrong on
1.4-1.6% of cells with uncertainties.

Checked already (free): with the reliability gate on, the app now grids teng2023's Tables 1, 3 and 4, faisal2005's Table 1,
truman2024's Tables 1-2 and nielsen2019's Tables 1-3. Scans (eder1994) get none, so nothing changes for them.
Nothing new to build for arms A and B (`RunConfig.table_grids`); Claude's requests stay as they are.

| Arm | What | Papers (runs each) |
|---|---|---|
| A | as now: table images | teng2023 x2, faisal2005 x2, truman2024 x2 |
| B | grids and images | the same |
| C, only if B helps | grids instead of images for gridded tables (a small local-only change) | teng2023 x2 |

The saved qwen runs are from 2026-11-11 (older app), so A is run again. Order: B teng2023 once, then A once, and stop if B isn't
better (about 70 min for the two). Same server, qwen3.8:27b, context 131072, requests at once 1.

Measured, all with scripts that exist: teng2023 against the Exoplanet Archive snapshot and the arXiv LaTeX
(`table_crosscheck_proto.py`: values right, uncertainties wrong, values missing); faisal2005 and truman2024 per cell
(`eval/table_rows_2026-12`, 385 trusted cells for faisal2005); run time, output tokens, values mapped through a grid.

Success: the wrong share on teng2023 at least halves (5.8% -> under 3%) in both B runs, no fewer values extracted, no run more than
10% slower. Stop: the model ignores the grids (as Claude often did), or the larger answer format is refused by the server.

Time on the RTX 3090: teng2023 about 34 min a run (measured 2026-11-11); faisal2005 and truman2024 perhaps 5-10 min (eder1994 took
6.7; not measured). First check ~70 min; A and B complete ~3.0-3.4 h; C ~1.1 h more. No API cost; needs Mickey's PC.
Open before starting: the server's address and model still as in the notes; nothing else using the GPU.
