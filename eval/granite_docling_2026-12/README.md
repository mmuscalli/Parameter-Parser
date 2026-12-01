# Granite Docling V2 as a second reading of tables (2026-12-01)

Question: read tables our PDF text layer can't (scans, landscape, drawn as shapes), as a check on the model's values?
Local test on an Apple M2 (24 GB), no API cost. transformers 5.23.0, torch 2.15.0 (MPS, bf16), models pinned (2B 1a542535,
500M 54ee2770); mlx-vlm 0.8.1 was 7 days old, not used. Prompt `<doclang> [<table>]`, pages at 144 dpi, greedy.
`truth.py` was written before any output: teng2023 Table 3 from arXiv LaTeX, faisal2005 from its exact text layer, ten pages
read by eye by Claude. (teng.txt / faisal.txt, paper text, aren't kept here; Teng2023_p5 was added after the first scores.)

Numbers found in the right row and order, 12 pages, 1,976 numbers:

| | 2B | 500M |
|---|---|---|
| scorer as fixed beforehand (`score.py`) | 1807 (91.5%) | 1745 (88.3%) |
| parsing fixes made after seeing the output (`score_fixed.py`: CDATA, footnote letters, flat exponents) | 1929 (97.6%) | 1781 (90.1%; 1784 signs ignored) |
| fresh page, teng2023 Table 1 from LaTeX (659 numbers) | 652 (98.9%) | 526 (79.8%; 622 = 94.4% signs ignored) |
| seconds a page (12 pages) | 16-196, three over 60 | 4-52 |
| memory allocated | 5-6 GB | 1-3 GB |

Bar set beforehand: >= 98% exact, <= ~2% of right values wrongly flagged, about a minute a page. The 2B misses it narrowly on
all three (2.4% of right numbers not found in their row; teng 196 s, faisal 100 s, Huber 73 s).

- Real 2B errors: Eder1994 p4 (two-part table, rows merged: 17 / 49), teng2023 Table 3 (15 subscripts, '0.004' -> '0.04').
  Table superscripts come out flat ('3x10-4'; '10^0.55' -> '1060.55'). Huber1998 has pH and product in one cell.
- Sharper crops are no general fix: teng 99.7% (220 dpi crop), Eder p4 98% (300) / 43% (220), Huber 100% -> 83% / 80%.
  Chosen on failing pages: not an accuracy estimate. Full-page prompt: no better, up to 2.4x slower.
- **Nothing to catch**: in the saved runs' (Sonnet, Haiku; 121 distinct answers) chemistry values named from those ten
  papers' table cells (no captions, conditions, footnotes, initial values), 9,496 of 9,496 are numbers of the table. Limits:
  compared with the table's numbers, not the row (a wrong-row value isn't seen; checked since: ../table_rows_2026-12); the reference for nine papers was read by
  Claude too; teng2023 isn't in it (its reference run had 0 real differences from the archive).

Verdict: not built. For Claude it checks readings that are already right, with as many false flags as finds possible. It could
still help local models on dense tables (docs/local_model_notes.md issue 12: 58 known errors on teng2023), untested.
The 3090 wouldn't change accuracy. Not tested: text of scans on Windows, positions of figures / tables on scanned pages.

Documentation read: model cards (2B, 500M), report arXiv 2611.37727, Docling docs, part of the DocLang spec (0.10).

## For local models (2026-12-01, `local_check.py`)

Second reading for the four saved qwen3.8:27b runs of teng2023 that have archive truth (2,411 table values, 67 known wrong):

| second reading | row found | known wrong flagged | right values flagged |
|---|---|---|---|
| PDF text layer (free, already used) | 2411 | 56 / 67 | 28 / 1004 (2.8%) |
| arXiv text (already used) | 2117 | 54 / 58 | 15 / 770 (1.9%) |
| Granite 2B, whole page | 2411 | 56 / 67 | 76 / 1004 (7.6%) |
| Granite 2B, Table 3 cropped (220 dpi) | 2411 | 56 / 67 | 28 / 1004 (2.8%) |
| text layer and Granite page both disagree | 2411 | 56 / 67 | 20 / 1004 (2.0%) |

Cells with uncertainties read wrong, against the LaTeX: Granite page 3.3% (Table 1) and 6.4% (Table 3), cropped Table 3 1.0%; PDF
text layer 1.6% and 1.4%. qwen's own answers: 96 of 1,644 located values disagree with the LaTeX's uncertainties (5.8%).
(Rows matched differ a little between sources. The crop was chosen on this page; not an accuracy estimate.)
The PDF text layer now reads teng2023 (an older note said it was unusable), so Granite adds nothing there. qwen read all
66 placed values of eder1994 right in each of five runs (a scan), so a simple scanned table isn't where it needs help.
Left to test, if wanted: a dense table on a scan, and a model without vision.
