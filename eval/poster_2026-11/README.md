# Poster figures

`poster_set/` (2026-12-01, `make_poster_set.py`): in the poster's style, 12.3 in wide (the 13.13 in RUMMAGED column,
inside its frame), text 22-30 pt at that size, transparent. PNG, SVG and PDF. SVG: PowerPoint > Convert to Shape.

| File | in | Suggested caption | Source |
|---|---|---|---|
| A_data_pack_map | 12.3 x 9.75 | Simplified structure of the Prebiotic Chemistry data pack. Steps read the paper and fill the dataset's levels; colors mark the kind of value. Two modules and local calculations not shown. | `structure_canvas.structure_of`; each step's main kind of value only |
| B_workflow | 12.3 x 5.5 | RUMMAGED workflow, from published paper to dataset. | -- |
| C_recall_by_kind | 12.3 x 5.6 | Share of hand-curated values printed in 35 peptide papers that RUMMAGED recovered (991 values, 43 selected columns). The same papers were used during development. | `eval/controlled_test_2026-11/run_20261129`, arm A3: 913/991 |
| D_four_fields | 12.3 x 5.4 | Agreement with Claude-built reference extractions, mean per paper (version 0.6.0, Nov 20). *Outside the prebiotic data pack's field. | `eval/accuracy_2026-11/results/summary.json`, written, arm A |
| E_key_numbers | 12.3 x 2.75 | -- | 913/991; 60+16+10+32 papers run (48 scored against a reference); ($4.69 + $2.40) / 39 papers, half-price batch mode |

## Read before quoting

- C: 567 further hand values (from figures, or calculated) aren't printed and weren't scored. The misses in these papers
  were traced and fixed, so this is a development set, not a held-out one. Agreement with the hand data: 0.862.
- D: the reference was made by Claude Opus and checked against the PDFs by Claude Code, not by a person; it covers 12
  of the 60 peptide papers and 10 of the 32 exoplanet papers.
- One run an arm; repeats varied by about +-3 points.

## Errors in the first set (2026-11-30, now in `figures/superseded/`)

- 1: "39 papers" -- 35 have hand values. The last bar credited plots; most of its gain came from the wet-dry step and
  other fixes. "$0.12" left out the $2.40 for plots.
- 2, 4: "60 / 32 papers" -- the reference covers 12 / 10. "Expert-checked" -- it was checked by Claude.
- 3, 4: drafted (0.6.32) vs built-in (0.6.0) packs also compares two app versions, recall only (drafted precision is
  lower), and some or all papers were the ones drafted from. Doesn't support "match". Re-run 2026-12-01 (REPORT.md, A2): the built-in is
  ahead on nucleotides (recall 0.777 vs 0.746, precision 0.822 vs 0.732); impact organics undecided.
- 4: "73 / 73" plot values left out Yoshiaki2000 (202/246); with it and Bujdak2000 (24/24), 299 of 343 were within 5 %
  of a hand value. 5: showed plot reading as local; its suggestions are model requests.

`figures/` keeps 6_data_pack and the full Data Pack Map (`render_map.py`).
