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
