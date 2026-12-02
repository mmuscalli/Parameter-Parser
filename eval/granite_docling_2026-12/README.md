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

## Claude and the app's text recognition on the same pages (2026-12-01, written before the run)

Asked by Mickey for comparison numbers. `claude_read.py`: each of the 13 page images Granite read (same files) sent alone to Sonnet
5.5 and Haiku 5.5 in batch, with a short request to write out the page's tables (one line a row, cells split by ' | ', numbers as
printed, uncertainties as v^{+a}_{-b}); no paper text, no app prompt. Approved about $0.08-0.16. `ocr_read.py`: the app's text
recognition (`ingestion/table_ocr.words`, macOS Vision, free) on the same images, its words grouped into rows by height.
Scored with `score_fixed.py` unchanged. **Claude is scored only on the three pages whose trusted values don't come from Claude**
(teng2023 Tables 1 and 3 from the arXiv LaTeX, faisal2005 from its text layer); its other ten pages are written but not scored.
Granite and the text recognition are reported on those three and on all 13. No fixes to the scorer after seeing Claude's output;
any parsing problem is reported as found.

### Result ($0.234 -- over the $0.08-0.16 approved; 26 requests, 170 s)

Over because the four teng2023 requests (two a model) stopped at the 8,000-token output cap I set: a number with its uncertainties
written as `^{+a}_{-b}` costs about as many tokens as characters, and a 37-row table needs about 20K. So **Claude's teng2023 scores
measure the cap, not the reading**. Haiku also repeated rows on Table 3 before the cap. The other 22 requests ended normally.

Numbers in the right row and order (`score_fixed.py`, unchanged):

| page (trusted values) | numbers | Sonnet 5.5 | Haiku 5.5 | Granite 2B | Granite 500M | text recognition |
|---|---|---|---|---|---|---|
| faisal2005 (text layer) | 385 | 100% | 100% | 100% | 99.5% | 99.0% |
| teng2023 Table 1 (LaTeX) | 659 | 64.8% (cut off) | 62.1% (cut off) | 98.9% | 79.8% | 69.2% |
| teng2023 Table 3 (LaTeX) | 791 | 37.3% (cut off) | 14.8% (cut off) | 98.1% | 84.1% | 30.8% |
| all 13 pages (10 read by Claude) | 2,635 | not scored | not scored | 97.6% of 12 + Table 1 | 90.1% of 12 + Table 1 | 65.9% |

Of the teng2023 rows Claude wrote before the cap (`score_written.py`, written after seeing the cut; the last, cut-off row included):
Sonnet 427/442 (96.6%, 21 of 32 rows) and 295/297 (99.3%, 14 of 37); Haiku 409/420 (97.4%, 20 rows) and 117/129 (90.7%, 6 rows).

Text recognition: words grouped into rows by height on the whole page. It reads the digits well but loses rows where uncertainties
are stacked above and below a value (teng2023 Table 3) or where two blocks sit side by side (Eder1994): a limit of the grouping, as
the app uses it only to box single values. Seconds a page: 0.2-0.8 (Granite 2B 16-196, 500M 4-52; Claude in batch).
Outputs in `../granite_docling_pilot/out/claude_sonnet`, `claude_haiku`, `vision_ocr`.

### teng2023 again, cap 32,000 (Mickey approved, about $0.20, at most $0.40)

`claude_read.py --teng`: the same four requests, only the output cap raised; the cut outputs kept in `claude_*_cut8000`. Scored the
same way; the table above updated with the new numbers.

Result ($0.117, 164 s; all four ended normally, 5,151-11,956 output tokens). Numbers in the right row and order, the three pages
whose trusted values don't come from Claude (1,835 numbers):

| page | numbers | Sonnet 5.5 | Haiku 5.5 | Granite 2B | Granite 500M | text recognition |
|---|---|---|---|---|---|---|
| faisal2005 | 385 | 385 | 385 | 385 | 383 | 381 |
| teng2023 Table 1 | 659 | 657 | 656 | 652 | 526 | 456 |
| teng2023 Table 3 | 791 | 790 | 784 | 776 | 665 | 244 |
| **total** | 1,835 | **1,832 (99.8%)** | **1,825 (99.5%)** | **1,813 (98.8%)** | 1,574 (85.8%) | 1,081 (58.9%) |
| seconds a page | | batch | batch | 99-196 | 27-52 | 0.4 |
| cost a page | | about $0.03 | about $0.01 | free (local) | free | free |

Sonnet's three misses are single digits of an uncertainty (0.25 -> 0.35, 0.10 -> 0.09, 0.018 -> 0.010); Haiku's ten likewise, one
a value (1.57 -> 1.7). Every reader here got the whole page and nothing else -- not how the app reads tables (paper text plus
table images, then checked against the text layer / arXiv). Three pages, one run each. Claude's whole cost for this comparison
$0.351 ($0.234 + $0.117).
