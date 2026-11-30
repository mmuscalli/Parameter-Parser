# Controlled test (2026-11-25, Mickey)

39 papers (`Paper Files/Paper Lists/Initial Easy Papers/Controlled Test Papers/`, all in batch P1 of the accuracy
evaluation) and the 45 'Must answer' columns of Mickey's data pack *Controlled Test Prebio Dupe* (a copy of the
prebiotic pack). Runs are scored on those columns only: a row needn't represent its whole experiment.

`score_columns.py config.json`: per arm, paper and column, the distinct values each side has, against the hand dataset
(printed values only; zeros left out) and the checked model standard where there is one (11 of the 39). Writes
per_paper_column.csv, per_column.csv and summary.md to the config's `out`.

## Baseline: the November runs (0.6.0, built-in pack, no Must answer), `baseline_0.6.0.json` -> `baseline_0.6.0/`

| Arm | Cost (39 papers) | Hand recall (1,291 printed values, 35 papers) | Agreement | MS recall (527 values, 11 papers) |
|---|---|---|---|---|
| A Standard | $4.22 | 0.722 (close 0.749) | 0.858 | 0.941 |
| B Economy x3 | $0.70 | 0.738 (close 0.763) | 0.855 | 0.934 |

Weak columns (Standard hand recall): `initial_pressure_bar` 0.18 (the hand values are mostly converted or assumed:
1 atm = 0.9993 bar, saturation pressures), `solid_material_name` 0.25 (Economy 0.79; the solid-material fix came after
0.6.0), `initial_pH` 0.43, `duration_hr` 0.70. `initial_total_monomers_aq_mM` (50 hand values) is calculated in the
hand dataset and nothing in the app fills it. The 'printed' check is loose (a number anywhere in the text, x/÷ 1000 or
100), so a few calculated hand values (1 bar from 1 atm) still count as printed.

## Run 1 (2026-11-25, 0.6.11; Mickey's 43 columns after unticking initial_total_monomers_aq_mM and initial_pressure_bar), `run_20261125.json` -> `run_20261125/`

Same 39 PDFs (the P1 copies), batch mode, the data pack *Controlled Test Prebio Dupe* with its Must answer columns.
The baseline arms (A0, B0) are rescored on the same 43 columns. Queues: `~/Documents/Parameter Extractor/controlled_test_20261125/`.

| Arm | Cost | Hand recall (1,208 printed values, 35 papers) | Agreement | MS recall (525 values, 11 papers) |
|---|---|---|---|---|
| A0 Standard, 0.6.0 | $4.22 | 0.768 | 0.864 | 0.943 |
| **A1 Standard, 0.6.11, Must answer** | $4.67 | **0.803** | 0.870 | **0.970** |
| B0 Economy x3, 0.6.0 | $0.70 | 0.785 | 0.861 | 0.958 |
| B1 Economy x3, 0.6.11, Must answer | $0.93 | 0.783 | 0.876 | 0.960 |

- A0 -> A1 is 0.6.0 -> 0.6.11 as well as Must answer (the solid-material fix among them), so the gain isn't Must
  answer's alone. Gains: initial_pH 0.43 -> 0.60, solid_material_name 0.29 -> 0.71, initial_NaCl 0.67 -> 0.89.
  Economy is unchanged overall.
- Still low on both: duration_hr 0.70 (161 values), initial_pH (B1 0.43), sampled_(Gly)4 0.67, flow_rate 0.33;
  Standard alone: cycle_number 0.56 and sampled_Asp-Asp 0 (Economy has both).
- The B1 queue first failed on every paper: a step voted over 3 passes lost its `checked` answers (fixed in 0.6.12,
  voting.vote_stage); resumed from the saved answers for $0.03.
- parameter_checks.csv: Standard 490 'reported', 1,168 'not reported', 18 'unclear'; 32 answers disagree with the
  values written (parameter_check flags), Economy 36.
- Text columns: names match either way round ('goethite' / 'goethite (alpha-FeOOH)'); the baseline numbers above the
  run moved slightly with that change.

## Why duration_hr and initial_pH were missed (2026-11-25)

Every hand value the runs missed was traced to the paper (scratch scripts: misses per paper, pH mentions).

**Scoring changes** (the numbers above were rescored): a hand value counts as printed only when the paper prints it
at that precision (7.2177 read off a figure no longer counts because the text has a '7' somewhere); a run's value
matches within the hand value's own rounding (0.08 h vs 0.0833 h, 5 min); a column's range column counts as its
values (initial_pH_range 4:5). Hand recall now: A0 0.841, **A1 0.875**, B0 0.860, B1 0.860 (1,037 printed values;
569 not printed: figures, calculated). duration_hr 0.81 (A1), initial_pH 0.58 (A1) / 0.51 (B1).

**duration_hr: the app is right in nearly every remaining case.**
- Hand values in DAYS in the hours column: Halmann1968 (2-28 for 48-672 h), Rabinowitz1978 (14, 26 for 336, 624 h).
- Figure-only times: Eder1994 (Fig. 1's short runs), Fuchida2016 (Fig. 4; Table 1 is 8 days = 192 h, which the app
  has), Takaoka1991 (Table I gives rates per day; times only in figures), Chen2007 (2 h, Figure 1), Nooner1977
  (hand 24 h; Table 2's footnote says 16 h, which the app has), Zamaraev1996, fuchida2014, Rode1990, Schwendinger1991.

**initial_pH: four causes.**
1. Figures: Eder1994 (Fig. 1's caption lists pH 1.93-3.04 per curve), Rode1990 (Fig. 2, pH 2 and 3).
2. Final pH: Leman2004's table column is "Final pH" -- the app puts it in sampled_pH (right); the hand dataset has it
   in sampled_pH AND initial_pH (also faisal2005). A convention question, not an extraction error.
3. A pH column that doesn't say when it was measured went to initial_pH in one run and sampled_pH in another
   (Huber1998, faisal2005: Standard initial, Economy sampled): the step's two descriptions overlapped ("a 'pH'
   column of the conditions" / "a pH column among the results").
4. Found but held back as 'unclear', with nothing written: Schwendinger1991 (pH 2.8 for every experiment, only in
   figure captions), Zamaraev1996 (pH of the silicate suspensions, Table II, "not reaction start").
   Debatable: Matrajt2003 (pH 5-6 said for the adsorption experiments), Rabinowitz1985 (the table's measured ranges
   while the pH was readjusted daily to 8.9 or 10.5; the app gives the targets).

**Changes (0.6.13):** initial_pH / sampled_pH descriptions (prebiotic experimental_conditions, lab_experiment
lab_conditions, and Mickey's dupe pack, backed up in pack_backups/): an untimed pH column, a measured pH of the
reaction mixture or suspension, and a pH stated once for all experiments (methods or only figure captions, as a
paper-wide value) go to initial_pH; sampled_pH only when the paper says after the reaction / at sampling. A Must
answer marked 'unclear' with no value is now a parameter_check flag carrying the model's note.

## The pH wording measured (2026-11-25; option 2: Economy x3 on all 39, Standard on 13), `ph_wording_13.json`, `ph_wording_economy_39.json`

Only the conditions step was asked again (resume reuses every unchanged request): Standard $0.91 for 13 papers (the
step alone costs ~$0.06-0.21 a paper: it can't read the paper from the cache the other steps wrote), Economy $0.28.
Mickey (2026-11-25): a final pH stays in sampled_pH only; the scorer no longer counts a hand row's initial_pH that
equals its sampled_pH (the hand dataset's copy). With that, on the 43 columns:

| | old wording | new wording |
|---|---|---|
| Standard, 13 papers: hand recall / initial_pH | 0.906 / 0.694 | 0.908 / 0.722 |
| Economy x3, 13 papers | 0.895 / 0.583 | 0.897 / 0.583 |
| Economy x3, 39 papers | 0.880 / 0.674 | 0.888 / 0.674 |

Per paper: Schwendinger1991 now has pH 2.8 (Standard); faisal2005's Table 1 "pH of products" goes to sampled_pH on
both profiles (right under the convention); Rabinowitz1985 (Standard) took the pH measured BEFORE base was added
(6.0/6.1) instead of the pH it was adjusted to (8.9/10.5) -- the wording now says "when the pH was adjusted, the value
it was adjusted to" (not measured yet); Zamaraev1996 is still judged not to apply to the rows. Small and mixed: the
wording is about neutral; what remains of initial_pH is mostly figure values and debatable cases.

Found on the way: Economy (Haiku) sometimes sends an empty entry -- initial_pH 0, no quote, source or note --
written as pH 0.0 (Sakata2014, Rode1990). Such an entry is now left out and said (stage_values), as a 0 given in text
already was.

With the scorer's final rules, the main run's hand recall on the 39 papers: A0 0.864, **A1 0.893**, B0 0.884, B1 0.880.

## Run 2 (2026-11-29, 0.6.22; hand dataset PaperDataTemplate_Nov29_2026.csv), `run_20261129.json` -> `run_20261129/`

Mickey's Nov 29 hand data puts the 33 day-valued duration_hr of Halmann1968 and Rabinowitz1978 in hours. Same 39
PDFs, batch mode, the Must answer pack (43 columns); all arms scored against the Nov 29 hand data.

| Arm | Cost | Hand recall (991 printed values, 35 papers) | Agreement | MS recall (525, 11 papers) |
|---|---|---|---|---|
| A0 Standard, 0.6.0 (Nov 20) | $4.22 | 0.876 | 0.872 | 0.943 |
| A1 Standard, 0.6.11 (Nov 25) | $4.67 | 0.905 | 0.876 | 0.970 |
| A2 Standard, 0.6.22 (Nov 29) | $4.69 | 0.899 | 0.874 | 0.952 |
| A2r: A2 rebuilt with the label fix (no cost) | -- | **0.904** | 0.875 | 0.952 |

- duration_hr 0.81 -> **0.92** on every arm (the hand fix); initial_pH 0.72 / 0.76 / 0.78 (A0 / A1 / A2).
- A1 and A2 are the same within a run's variation (one repeat measured 2026-11-24 varies by about this much):
  A2 gained iqubal2017's solid materials and lost kumar2012's; Chung1971 one Gly-Gly yield.
- faisal2005: the conditions step left out the per-set temperatures (its Must answer said 'reported', so a
  parameter_check flag named it). They were in the row plan's set labels ('Gly-Gly 240 °C, 20 MPa'), which
  label_values didn't read: a compound's name before the quantity. Fixed (0.6.23): a condition after a compound's
  name is read (not a concentration: 'Gly 0.0875 M' stays unread, as before); A2r recovers the four temperatures.
- Still missed on every run: sampled_Asp-Asp (Eder1992, 8 values), cycle_number 0.56, initial_Phe 0.67.

## The misses traced (2026-11-29): sampled_Asp-Asp, cycle_number, initial_Phe

- **sampled_Asp-Asp (Eder1992, 0 of 8)**: Table 1's yields are printed '0.20 (106 h)' -- the yield and the time it
  was reached. The chemistry step found all 13 (the name rules read 'Asp₂' as Asp-Asp) but the app refused each cell
  as "not a single number". Fixed: a number with a bracketed quantity in another unit beside it is read (a bare
  bracket, '2.3 (0.4)', may be an uncertainty and stays unread); a saved answer's refused cells are read again when
  it's loaded, so a rebuild gains them. Rebuilt run: **8 of 8**.
- **cycle_number (Bujdak1996, 0 of 4)**: the paper's 24 h wetting-drying cycles (tables in days: 1, 3, 5, 7) -- its
  sets were planned as time series, and the wet-dry step's triggers ("wet-dry" in a set's name) never fired, so
  no cycle values. Fixed: set names also match 'wetting-drying' / 'drying/wetting', and two mentions in the paper's
  own text (references left out) start the step; the wet_dry module calculates cycle_number from the total time and
  the cycle length when it comes out whole (formula `whole(duration_hr / cycle_duration_hr)`, a stated number kept).
  The new trigger also starts the step on iqubal2017, shanker2012 and Huber1998, which mention such cycles only to say
  none were used (about $0.01-0.03 each; the step answers 'not reported'). Not measured yet: those four papers need
  the wet-dry step asked (a resume, about $0.5). truman2024's reference gains cycle_number 1-4 and 10 (checked).
- **initial_Phe (Chen2007, Nooner1977)**: both papers give AMOUNTS (1 mmol, 0.75 mmol); the hand dataset has the
  amounts in the mM column. Chen2007: the app's 50 mM (1 mmol in its stated volume) is the concentration.
  Nooner1977: the volume is a range (0.8-1.0 mL), so the app doesn't guess a concentration -- the amounts wait in the
  review as initial_Phe_aq_mmol. Not app errors; nothing changed.
- No amino-acid-specific logic was missing: every cause was general (table cells, trigger words, a formula).

## Run 3: the fixes measured, and figures read automatically (2026-11-29), arm A3 in `run_20261129.json`

Resume of run 2 (Standard, 39 papers) with figures read automatically: only the missing wet-dry steps and the
figure suggestions were asked, **$2.40** (estimate $2.20; $2.12 of it figure suggestions). Rules of 0.6.24 (pictures
by caption get no suggestions; only plots of results added) -- and, since the reading code loads when first used,
part of the frame fix below, made while the run went.

- Hand recall on the 43 columns: **0.921** (A2r 0.904): Bujdak1996 cycle_number 4/4 (the wet-dry step ran;
  0 before), Eder1992 Asp-Asp 8/8, a few more values in Alargov2002 and Eder1994 from figures. Agreement 0.862.
- Figures: 130 found; 45 pictures by caption got no request; 7 read and added (Alargov2002 Figs. 3, 5, 6, 7;
  Eder1994 Fig. 1; Islam2003 Fig. 7; Matrajt2003 Fig. 1): 96 rows, 63 with a product's value; 3 read but plotting no
  result, not added.
- **The values read are accurate**: against the hand dataset's (mostly figure-read, so unscored above) values in the
  same columns -- Alargov2002 Gly, Gly-Gly, cyclo(Gly-Gly): 45 of 45 hand values matched within 5%; Eder1994
  Gly-Gly %yield: all 28 values read agree with a hand value (58 of its 93 hand values, the rest in other figures).
  Coverage is what limits figure reading, not accuracy.

## Figures that couldn't be read: first round (2026-11-29)

`scripts/figure_bench.py QUEUE OUT.json [--compare EARLIER.json]` re-reads a queue's figures with its saved
suggestions (no requests). On the 236 P1 figures (138 data plots) of November's run: **15 -> 19 read, none lost**.

- Why data plots weren't read: axes not calibrated (78 y, 70 x -- per panel), line plots without markers (25), no
  points found (11), markers not matched to series.
- **Frames from the axis lines' ends** (auto_axes.number_frames, `_line_end`): a frame read from the numbers ended a
  little past the last number read, so where numbers were missed (Alargov2002 Fig. 6: 20, 25, 30 unread) the plot
  was cut and a legend box taken for it. Now the frame ends where its axis line does (walked from the last number,
  gaps up to 14 px bridged), and a box found from lines inside a number frame (a legend, a partial frame) is
  dropped. +4 figures; Yoshiaki2000 Fig. 5B, read before with its y axis cut at 0.1 of 1000, is now read whole.
- **Numbers read from the image snapped to their tick marks** when they don't fit as read (one axis).
- **Line plots with some unfindable series**: a line plot whose series have findable markers except a few drawn
  with crosses, asterisks or no marker is read without those (named in its notes); scatter plots as before.
  Of the 25 'without markers': ~17 are truly lines (speciation curves, TG/DTG, chromatograms, fits) -- not data
  points, rightly left; ~8 have markers (kumar2012 x6, Nooner1977, Okamoto1964), which now pass this gate but fail
  later on telling many coloured markers apart.
- Left for the next round: coloured multi-series plots (kumar2012), panels without their own frame (Imai1999 Fig. 2B),
  tick numbers misread or missing (count mismatches, uneven spacing).

## Figures that couldn't be read: second round (2026-11-29)

On the free bench (`scripts/figure_bench.py`, the 236 P1 figures of November): **15 -> 24 of 138 data plots read, none
lost**; uncalibrated axes 157 -> 121.

1. **Tick numbers misread or missing** (`auto_axes.match_labels`): when the numbers found along an axis don't line up
   one to one with the values it carries, they're matched by one straight line instead -- pieces of one number
   merged, every placement on consecutive values tried, each within a fifth of a step, every value inside the axis'
   span, and only when exactly one placement fits (never guessed); then snapped to tick marks. Axes no longer stopped
   by a centre pulled in at the frame's edge (spacing 67, 75, 74, 75, 67).
2. **Many coloured series** (`auto_detect._by_hue`): small markers with coloured lines through them read as circles of
   loosely named colours ('brown' for red); a kind no description fits by shape now goes to the series whose hue is
   clearly nearest -- against the colour the series is drawn in once known -- when the series' colours differ by 0.1
   or more (purple and magenta don't); markers in the colour of a series left out as unfindable (crosses) go with it;
   one or two stray marks among dozens (<= 5%) are said in the notes, not a reason to leave the figure. Also:
   legend symbols (a word just right of the marker) left out; a marker found twice (body and error-bar cap) merged;
   words drawn inside a plot image recognised and excluded (`figure_finder.recognized_words`: 'Gly', 'diketopiperazine'
   -- their 'o's were taken for open circles; real words only, so a row of circles reading 'ooo' isn't).
   kumar2012 Fig. 2 is now read; checked against the figure: right except one point given to the series of a close
   colour (a shape misread) and one point found twice -- such figures are flagged for checking like every figure read
   automatically, and coloured multi-series plots are where a check matters most.
3. **Panels without their own frame**: a figure across both columns whose caption sits in one (Imai1999 Fig. 2) had
   its area cut at the caption's column -- now grown to the whole embedded image it lies on (`_with_its_image`: a good
   share of the image inside it; a scanned page left alone); numbers in a line of prose (a caption brought inside)
   and numbers a column away aren't taken for tick numbers; frames inside another frame (legend boxes) aren't
   panels unless numbers run along their own axes (an inset). Imai1999 Fig. 2: all three panels now calibrate; its
   saved suggestions (made from the cut area) name no series, so the bench can't read it -- a new run would ask
   with the whole figure.

Not measured on the 39 papers yet: figures whose area changed need their suggestions asked again (about $1.7 for the
86 figures, or less for only the changed ones).

## Run 4: the second round on the 39 papers (2026-11-29), arm A4 in `run_20261129.json`

Resume of run 3 with figures read by 0.6.26: **$0.00** -- every figure suggestion request matched a saved one and was
reused, so this measures the new reading with run 3's suggestions (those for figures whose area grew, made from the
cut area, stay as they were).

- Figures read and added: 7 -> **8** (Steinman1966 Fig. 3 newly; +4 rows with a result: 96 -> 100 rows, 63 -> 67 with
  a result). Hand recall unchanged (0.921): the new values are figure values the printed-only score doesn't count.
- Eder1994 Fig. 3 is read now but not added: it plots rate constants, no product's yield (the results-only rule).
- Most of the bench's gains are in papers outside these 39 (kumar2012, Imai1999, Naka2006, Yoshiaki2000, Bujdak2000).
  A figure whose area grew (Imai1999 Fig. 2 type) needs its suggestion asked again with the whole figure: a resume
  reuses the saved one, so a fresh run (or a fresh figure request) is needed to see that part.

## Run 5: fresh runs of two groups with figures read automatically (2026-11-29, 0.6.26), $2.07

Standard, batch, the Must answer pack, figures read automatically -- (a) the five of the 39 whose figure areas
changed (Chung1971, Eder1992, Schwendinger1991, Truman2024, iqubal2017; $1.05) and (b) the five papers the bench gained
most on (kumar2012, Imai1999, Naka2006, Yoshiaki2000, Bujdak2000; $1.02). Compared with the November 20 run of the
same papers (0.6.0, every figure asked): figures read 6 -> 8, figure rows 166 -> 343, rows with a result 98 -> 270.

- **Yoshiaki2000**: result rows 78 -> 246 (3 figures); against the hand dataset 202 of the 246 values within 5% of a
  hand value in the same column (its Gly-Gly-Gly has no hand values).
- **Bujdak2000**: Fig. 5 newly read, 24 rows -- all 24 within 5% of the hand values.
- **Naka2006**: 4 figures read, but their values went to columns outside the pack (oligo-Phe yields): they wait in
  the review as new variables, so no result rows in the CSV (Nov 20 had 20 under sampled_Phe-Phe).
- **Imai1999 Fig. 2** was taken for a picture: its long caption's methods mention an 'HPLC apparatus'. Fixed (0.6.27):
  pictures are screened on the caption's title, its first sentence (P1: 61 of 98 non-plots skipped, no digitized
  figure lost). Not re-run.
- **kumar2012**: the fresh suggestions describe its series differently from November's; this time a few markers per
  figure stay unmatched, or two figures are judged to repeat a table -- none read. Model-to-model variation in the
  suggestions decides coloured multi-series plots.
- **The five changed papers**: none read before or after -- their figures are multi-panel plots whose axes still
  don't calibrate (Eder1992 Fig. 3, iqubal2017 Figs. 6, 10-14), bars that don't match the series (Schwendinger1991
  Fig. 3), or tables repeated.
