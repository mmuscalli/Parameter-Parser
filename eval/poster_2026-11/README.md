# Poster figures, November 2026

For one column of a 44 x 44 in poster with 3-4 columns: every figure is about 9-10.7 in wide at 300 dpi, text 14-34 pt
at that size. Each chart and diagram is in `figures/` as PNG (300 dpi) and PDF (vector: scales cleanly, text kept as
text). Colours follow the RUMMAGED logo's blocks on white.

| File | Print size | What it shows | Suggested caption |
|---|---|---|---|
| `1_hand_dataset_recall` | 10.1 x 5.2 in | Share of the values printed in 39 papers that the app found, version by version | Against a hand-built dataset of 39 prebiotic peptide-synthesis papers (991 printed values), RUMMAGED found 92 % of the values, at about $0.12 a paper. |
| `2_four_fields` | 9.1 x 7.7 in | Recall and precision in four fields, Standard vs Economy | Accuracy in four research fields against an expert-checked reference: the most capable profile finds and writes correctly 80-90 % of the values in its fields, for $0.08-0.14 a paper. |
| `3_drafted_packs` | 9.2 x 7.1 in | Data packs drafted from papers vs the hand-built pack | A data pack drafted automatically from five papers now finds as much as the hand-built pack in its field, and more outside it. |
| `4_by_the_numbers` | 10.3 x 6.5 in | Six key numbers as tiles | -- |
| `5_workflow` | 10.7 x 14.8 in | How a paper becomes dataset rows; who does each step | Each paper is read locally, its rows planned and its values extracted by an AI model step by step, then calculated, checked and reviewed; every value keeps the quote it came from. |
| `6_data_pack` | 10.7 x 9.8 in | What a data pack is made of; how one is made and improved | A data pack is a field's setup: its own columns and steps, shared modules, and the core every pack has. |
| `map_prebiotic_chemistry_2_per_lane.png` | 13.2 x 11.5 in (print it at 10.5 in: 9.1 in tall, text ~9 pt) | The app's own Data Pack Map of the prebiotic pack | The prebiotic data pack as the app draws it: the steps that read a paper (coloured by where they come from) and the levels their values fill. |
| `map_prebiotic_chemistry_1_per_lane.png` | 10.7 x 17.2 in (text ~11 pt) | The same, one card a lane: narrower and taller | (as above) |

## Where the numbers come from

- **1**: `eval/controlled_test_2026-11/README.md`, Run 2 and Run 3 -- the same 39 PDFs, the Nov 29 hand dataset, the
  final scorer (a value counts when it matches the printed value at the paper's precision). Standard profile, batch
  mode; $4.22-4.69 for the 39 papers.
- **2**: `eval/accuracy_2026-11/REPORT.md`, "Results ('written')": recall and precision against the model standard
  (each paper extracted by Claude Opus in a developer session from the text, table images and page renders, then
  checked against the PDF and, for P1, the hand data). Cost per paper = the arm's cost / its papers.
- **3**: `eval/accuracy_2026-11/REPORT.md`, "Scoring the same fact under any column" -- recall counting a value the
  standard has under any column (a drafted pack names its own columns), written mode.
- **4**: 92 % (1), 91 % precision (2, P1 Standard), $0.12 ($4.69 / 39), 73/73 plot values (controlled test Run 3:
  Alargov2002 45/45 within 5 %, Eder1994 28/28), 118 papers (P1 60, P2 16, P3 10, E1 32), 72 % vs 70 % (3, P2).

## Worth saying next to them

- Every arm and the reference are Claude models; a blind spot they share wouldn't show. The hand dataset (1) is the
  independent check.
- One run per arm: single runs of a dozen papers vary by about +-3 points.
- P3 (impact organics) is outside the built-in prebiotic pack's field, which is why its built-in scores are lowest
  -- and where drafted packs do better (3).

## Making them again

    python3 -m venv /tmp/figvenv && /tmp/figvenv/bin/pip install matplotlib
    /tmp/figvenv/bin/python eval/poster_2026-11/make_figures.py
    PARAMETER_EXTRACTOR_NO_KEYCHAIN=1 ../.venv/bin/python eval/poster_2026-11/render_map.py prebiotic_chemistry 2

`render_map.py [pack_id] [cards per lane]` draws any data pack's map (e.g. `exoplanets`, or one of your own).
