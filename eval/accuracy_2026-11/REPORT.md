# Accuracy evaluation, November 2026: report

**Answer.** The Standard profile on the built-in packs is the most accurate set-up tested, and Economy ×3 comes
close for a sixth of the cost. Against a checked model standard, Standard finds 0.84–0.88 of the values in P1 and
E1 and writes 0.83–0.91 of its values correctly. Packs drafted from a few papers lose about a third of the values,
mostly by having no column for them. Papers outside the prebiotic pack's field (P3) are where every arm does worst.

Run 20–21 November 2026 on 0.6.0 (branch levels-and-facets). API cost $38.09 of the agreed $75 (drafting $0.53 included; the standard and the local arm cost nothing). Plan and
running notes: the "Accuracy Evaluation Plan" doc on claude.ai; dated record: `docs/history/2026-11.md`, Phases 0–6.

## What was run

| Batch | Papers | What they are | Scored against |
|---|---|---|---|
| P1 | 60 | prebiotic peptide synthesis, all with hand data | hand dataset (50 papers) and model standard (12) |
| P2 | 16 | prebiotic nucleotide and RNA chemistry, reviews | model standard (16) |
| P3 | 10 | impact, ablation and meteorite organics | model standard (10) |
| E1 | 32 | exoplanet discoveries, sampled by detection method | NASA Exoplanet Archive (32) and model standard (10) |

| Arm | Profile | Pack |
|---|---|---|
| A | Standard (Sonnet; paper details on Haiku) | built-in |
| B | Economy, 3 passes with a vote | built-in |
| C | Standard | drafted from 5 papers of the batch (P1: 10) |
| D | Economy ×3 | drafted pack |
| F | A, resumed with plots read automatically | built-in (P1 only) |
| L | qwen3.8:27b on the local server | built-in (12 P1 and 4 E1 papers) |

**Model standard (MS):** each paper's requests exported as a package and answered by Claude Opus 5.5 in Claude
Code, reading the text, the table images and, where the text layer was garbled, page renders. Then checked
against the hand data (P1: 0.858 of printed hand values found; every miss traced) and against the arms'
disagreements (Phase 5). No non-Claude assistant was available, so every arm and the standard are Claude's: a
shared blind spot would not show.

**Measures.** *Recall*: share of the reference's values the arm wrote (numbers within a tolerance, text by
matching words). *MS precision*: share of the arm's values the standard also has. *Cells right*: on rows paired
one-to-one with the standard, cells holding the standard's value. *Pack's own quantities*: recall counting only
quantities the arm's pack has a column for. Values the hand data lacks are not misses; figure-only values are
counted (figure rows waiting), not scored. 'Written' = what the app writes without review; the reviewed numbers
(new variables accepted) differ by at most a few points and change no ranking.

## Results ('written')

| Batch | Arm | Cost | Hand recall | Archive recall (pack's own) | MS recall (pack's own) | MS precision | Cells right |
|---|---|---|---|---|---|---|---|
| P1 | A | $6.09 | 0.717 | – | 0.884 (0.884) | 0.911 | 0.958 |
| P1 | B | $0.97 | 0.752 | – | 0.908 (0.908) | 0.849 | 0.897 |
| P1 | C | $6.41 | 0.716 | – | 0.713 (0.872) | 0.808 | 0.921 |
| P1 | D | $0.99 | 0.702 | – | 0.687 (0.828) | 0.738 | 0.911 |
| P1 | F | $10.68 | 0.736 | – | 0.884 (0.884) | 0.827 | 0.913 |
| P1 | L (12 papers) | $0 | 0.799 | – | 0.772 (0.783) | 0.829 | 0.781 |
| P2 | A | $2.29 | – | – | 0.727 (0.745) | 0.804 | 0.906 |
| P2 | B | $0.57 | – | – | 0.807 (0.809) | 0.754 | 0.843 |
| P2 | C | $2.64 | – | – | 0.350 (0.537) | 0.599 | 0.805 |
| P2 | D | $0.62 | – | – | 0.346 (0.594) | 0.516 | 0.744 |
| P3 | A | $0.85 | – | – | 0.476 (0.505) | 0.590 | 0.612 |
| P3 | B | $0.11 | – | – | 0.569 (0.627) | 0.362 | 0.605 |
| P3 | C | $1.12 | – | – | 0.220 (0.595) | 0.278 | 0.827 |
| P3 | D | $0.15 | – | – | 0.218 (0.618) | 0.255 | 0.828 |
| E1 | A | $4.55 | – | 0.756 (0.756) | 0.844 (0.869) | 0.834 | 0.958 |
| E1 | B | $0.73 | – | 0.679 (0.680) | 0.799 (0.825) | 0.766 | 0.962 |
| E1 | C | $3.87 | – | 0.527 (0.685) | 0.370 (0.785) | 0.917 | 0.909 |
| E1 | D | $0.67 | – | 0.514 (0.667) | 0.363 (0.746) | 0.879 | 0.935 |
| E1 | L (4 papers) | $0 | – | 0.543 (0.561) | 0.814 (0.872) | 0.749 | 0.953 |

Hand recall is over all P1 papers with hand data (a paper without rows counts 0). On the same 12 P1 papers, hand
recall is A 0.779, B 0.786, L 0.799. F's cost is its runs' summaries (the reused A answers included); the new spend for F was $4.93. Full tables, reviewed mode and per-paper rows: `results/`.

## Findings

1. **Standard vs Economy ×3.** On the prebiotic batches Economy ×3 finds as much or more (P1 0.908 vs 0.884, P2
   0.807 vs 0.727) but writes more that the standard doesn't support (P1 precision 0.849 vs 0.911; wrong cells
   9.2 % vs 3.7 %). On E1 Standard is ahead on every measure. Economy ×3 costs about a sixth. Standard stays the
   default; Economy ×3 is a sound choice for a first pass that a person reviews.
2. **Drafted packs** score close to the built-in pack on the quantities they have columns for (P1 0.872 vs 0.884,
   E1 0.785 vs 0.869) and far below it overall (P1 0.713, P2 0.350, E1 0.370): five sample papers don't anticipate
   what the rest of a batch reports. The papers a pack was drafted from score no better than held-out ones (P1 C
   0.667 vs 0.728). A drafted pack needs widening after its first runs before its numbers compare.
3. **Field fit matters most.** P3 (impact and space-sample papers in the prebiotic pack) is the lowest batch for
   every arm: A covers 6 of 10 papers and 0.48 of the values. Several P3 papers have no results table at all.
4. **Reading plots (F)** read 15 figures and added 275 rows to P1 (1,169 vs 894) for $4.93 more. Recall holds,
   MS precision drops (0.827 vs 0.911): digitized points are rows the standard doesn't have, and 131 figure
   rows carry no outcome value yet. Useful for coverage; the rows still need review.
5. **The local model (L)** finds the hand values (0.799) but splits tables into far more rows (347 vs 231 on the
   same 12 papers), so 0.781 of its cells land right against Standard's 0.958. Usable for a free first pass; not
   yet for unreviewed rows.
6. **Row structure** is the largest remaining disagreement between good arms and the standard: one row per
   nucleotide or per literature entry vs one per table row (Caimi2024 13 vs 32), whether field samples are rows
   (Parnell2007 0 vs 27), whether a no-table paper gets a summary row. The row-plan rules leave these open.

## App findings

| Finding | State |
|---|---|
| Drafted packs used lab units for astronomy (log g read as grams) | fixed in Phase 1 (`conventions.unit_system`) |
| arXiv lookup cache: parallel saves renamed each other's temp file, failing papers | fixed in Phase 3 (`LookupCache.save`) |
| One paper's finishing error stopped a whole queue; a text estimate broke `_estimate` | fixed in Phase 3 |
| An estimate by another method given as a range raised KeyError | fixed in Phase 4 |
| Resume could not turn plot reading on (arm F) | added in Phase 0 (`--resume --auto-figures`) |
| A unit printed '×10⁻⁶ g' stays unknown instead of µg (Mukhin1989) | fixed 2026-11-22 (`units.scaled_unit`) |
| Some table pages not cropped as images (iqubal2017; Islam2003's Table 1 crop shows Table 2) | fixed 2026-11-22 (`table_finder`) |
| A set label's salt and pH not carried to the rows when the chemistry answer omits them (Eder1994, arm A) | flagged since 2026-11-22 (`label_values.label_gaps`), not filled |
| Row structure left open (comparison tables, field samples, papers without tables) | decided and implemented 2026-11-22 (one row per entry; `result_type`; a summary row) |
| Local models over-split table rows | open (local_model_notes) |

## Follow-up: drafting closer to the built-in packs (2026-11-22)

The drafted packs were written again from their saved designs with two changes: every lab pack links the new
`lab_experiment` module (the general experiment conditions and their settings), and an astronomy design that mostly
records the archive's quantities is drafted on the exoplanet pack. Same papers (the model-standard ones), old drafted
pack (C) against new; `arms_redraft.json`, `results_redraft/`:

| Batch | Measure | C | New |
|---|---|---|---|
| E1 (10) | MS recall | 0.374 | 0.817 |
| E1 | MS precision (numbers only) | 0.919 (0.971) | 0.824 (0.959) |
| E1 | uncertainties, star values found | 0.57, 0.71 | 0.89, 0.88 |
| P1 (12), reviewed | MS recall (pack's own quantities) | 0.777 (0.933) | 0.891 (0.955) |
| P1, reviewed | MS precision; hand recall | 0.830; 0.817 | 0.817; 0.801 |
| P1, written | MS recall; hand recall | 0.782; 0.804 | 0.903; 0.790 |
| cost | E1; P1 | $0.92; $1.41 | $1.27; $1.81 |

E1's lower precision is composition, not error: its numbers are as well supported as before (0.959 vs 0.971, twice
as many), but it now writes the fit models' free-text descriptions (priors, assumptions, software), which the text
matcher rarely counts as the same, and 105 values in columns the standard has no counterpart for (microlensing,
imaged companions). P1's conditions gain experiment type, solution type and vessel, and volume 3 -> 6 of 8; solid
materials recorded as the drafted `catalyst` lose `solid_material_name` (14 -> 7 of 14) since the conditions are a
request of their own.

A second round (2026-11-24, arm C4): the lab module's conditions join the pack's first step (one request fewer a
paper), the remaining prebiotic conditions moved into their modules, peptides_oligomers and solution_chemistry carry
the prebiotic pack's compounds, and µmol/mL reads as mM (the standard's Alargov2002 rebuilt with that fix, $0). P1,
same 12 papers, reviewed (C = the first drafted pack, C3 = the round before):

| Measure | C | C3 | C4 |
|---|---|---|---|
| MS recall (pack's own quantities) | 0.776 (0.902) | 0.890 (0.927) | 0.846 (0.898) |
| MS precision | 0.830 | 0.817 | 0.826 |
| hand recall | 0.817 | 0.801 | 0.824 |
| solid material; pH | 14/14; 13/21 | 7/14; 14/21 | 14/14; 19/21 |
| cost | $1.41 | $1.81 | $1.54 |

C4 fixes what it targeted (solid materials back, the extra request gone) and has the best hand recall and precision;
its lower MS recall comes from values the changed steps don't touch, varying from run to run: run labels the row plan
gave once and not again (Rode1990, 12), particle sizes the mineral step gave once (iqubal2017, 5), and volumes
(Rode1990, Chen2007) with the starting concentrations that depend on them. One run per arm can't separate the two.

Why the drafted pack still misses values (C4, `column_gaps.py`, `miss_causes.py`): of 135 missed, 81 are in
quantities it has no column for -- a paper's own constants accepted as new variables in the standard (Sakata2014,
mitsuzawa2004: 29), run labels (12), Alargov2002's amino acids, whose unit the model wrote as 'µmol mL-1/sample' (26),
and single values. The 59 in columns it has: 27 other rows (about half are wordings the text match doesn't accept:
'ZnOCMo (Zn2[Mo(CN)8]·2H2O)' vs the formula alone), 13 not recorded (suppliers, controls), 11 recorded under another
column (volumes), 5 not printed in the paper (the standard's derived values), 3 near. In Rode1990 the conditions
step gave one temperature per table row without the row's sample, so every row of the set got the first (flagged,
twice: a conflict and a label mismatch) while the rows' own labels state each temperature.

A repeat (2026-11-24, arm C5: C4's pack and settings run again, $1.01) measures how much one run varies: reviewed
MS recall 0.846 and 0.870 (written 0.865 and 0.898), against C3's 0.890; per paper up to 11 values apart (Chen2007's
volumes and the concentrations that depend on them, Rode1990's run labels, iqubal2017's particle sizes, Bujdak1996's
cycles in one run and yields in the other). The step change of C4 is within that spread: no quantity was lost in
both runs except one solid-material type. kumar2012's solid materials came back in one run (14/14) and not the other
(7/14), so that miss is also variable. Comparisons of single runs of 12 papers should allow about +-0.03.

## Limits

- One model family throughout, the standard included. The standard covers 48 of 118 papers; P2, P3 and E1 have no
  hand data, so their recall rests on the standard alone.
- One run per arm: no repeat runs, so paper-to-paper variation (Eder1994's lost salts) is not separated from arm
  differences. Batch sizes for P2, P3 and the local arm are small.
- The scorer was corrected during the work (equivalent names, two-letter names, archive-filled columns, Jupiter
  vs Earth units); every arm was rescored with the final rules.

## Reproduce

From the repository root: `PARAMETER_EXTRACTOR_NO_KEYCHAIN=1 ../.venv/bin/python
eval/accuracy_2026-11/score.py eval/accuracy_2026-11/arms.json`. Runs live in `~/Documents/Parameter
Extractor/accuracy_20261120/` (local, not in the repository; papers in `Paper Files/Accuracy Test 2026-11/`).

## Follow-up: drafting from the whole batch; growing the pack from its run (2026-11-30)

P2 (16 papers) and P3 (10), Standard, batch mode, figures off, scored against the model standards
(`arms_batchdraft.json`, `results_batchdraft/`; $8.87: drafts $0.71, runs $8.16). C6: drafted from the same 5 papers
as C, with 0.6.32. G: drafted from the whole batch (the design reads the surveys merged above 8 papers). "g": the
quantities the run left out in 2+ papers remembered (Grow the data pack's default), then rebuilt ($0).

| Batch | Measure (written) | A built-in | C (0.6.0) | C6 | C6g | G | Gg |
|---|---|---|---|---|---|---|---|
| P2 | MS recall (pack's own) | 0.727 (0.745) | 0.350 (0.537) | **0.746** (0.770) | 0.753 (0.778) | 0.675 (0.700) | 0.675 (0.700) |
| P2 | MS precision; cells right | 0.804; 0.906 | 0.599; 0.805 | 0.732; 0.831 | 0.731; 0.831 | 0.602; 0.860 | 0.593; 0.860 |
| P3 | MS recall (pack's own) | 0.476 (0.505) | 0.220 (0.595) | **0.499** (0.570) | = C6 | 0.437 (0.694) | = G |
| P3 | MS precision; cells right | 0.590; 0.612 | 0.278; 0.827 | 0.316; 0.782 | | 0.250; 0.771 | |

- **Drafting from 5 papers is no longer far behind**: since 0.6.0 (C) the drafted pack's MS recall went from 0.35 to
  0.75 on P2 -- level with the built-in prebiotic pack -- and from 0.22 to 0.50 on P3 (the built-in: 0.48). The
  modules (lab_experiment, the conditions in the first step, the module vocabularies) did that.
- **The whole batch, merged, did worse** (P2 0.675, P3 0.437, lower precision). The surveys found far more (distinct
  variables P2 261 vs 100, P3 207 vs 115), but the pack didn't grow with them: the design, seeing each variable's
  paper count, kept the variables several papers report and dropped the single papers' (P2: 1 single-paper parameter
  of 19, against 15 of 19 from 5 papers; P3 9 of 27 vs 34 of 39) -- the synthesis prompt says to leave out a variable
  only one paper has. Its recall on the quantities it does have is higher (P3 0.694 vs 0.570).
- **Growing from the run adds little on these batches**: quantities left out in 2+ papers -- P2 4 (G) and 6 (C6), P3
  none. Mixed batches leave out mostly single papers' quantities. Accepting everything held back ("reviewed") doesn't
  raise MS recall either (P2 C6 0.714): what's missing is mostly not what was left out.
- One run per arm; single runs of 12 papers vary by about +-0.03 (C5).

### The fix: the whole batch's design keeps every variable (2026-11-30, arm G2)

Above 8 papers the design request now says these are the papers the dataset is built from and to give every variable
a column, also one only one paper reports (`pack_drafting.SINGLE_PAPER_RULE_BATCH`; up to 8 papers the request is
unchanged). Drafted again from G's own surveys (only the design differs; $0.37), run as before ($4.22):

| Batch | Parameters (one paper) | MS recall written (pack's own) | MS precision | reviewed recall |
|---|---|---|---|---|
| P2 G -> G2 | 19 (1) -> 31 (18) | 0.675 -> **0.768** (0.795) | 0.602 -> 0.684 | 0.663 -> 0.756 |
| P3 G -> G2 | 27 (9) -> 111 (102) | 0.437 -> 0.301 (0.548) | 0.250 -> 0.151 | 0.512 -> 0.312 |

- P2: the best of every arm (C6 0.746, the built-in 0.727) -- within a run's spread of C6, clearly above G.
- P3 fell, for two reasons. Muchowska2019 (11 -> 2 values found): its row plan had no sets, and the conditions step
  put every condition under `other` instead of on the paper's row (G and C6 wrote them on the summary row) -- a
  model choice on a set-less plan, not the pack. McKay1997 (10 -> 4): the results step filled 16 rows into the pack's
  own new columns ('molecules per joule of plasma energy'), which the scorer can't credit -- MS values are matched
  by column family, and the standard has none for them; the same columns lower precision. A pack of 111 columns is
  scored worst where it records most.
- Taken together: the 5-paper draft is as good as the whole batch's on these batches; the window's advice is now 5-10
  typical papers, with the batch's papers as an option for a larger pack.

## Scoring the same fact under any column (2026-11-30)

A paper's values have no single right breakdown into columns: a suggested column, a drafted pack's own name, a general
column with the product in another one ('production efficiency' + product vs one column per product) all hold the
same facts as the standard's columns. The column-family scores (above) count those as misses and, in precision, as
unsupported. `score.py` now also scores **facts** from the runs' observations (one value per line, with its unit,
place in the paper and quote):

- **recall, any column**: an MS value is found when the arm has it in the same column family, or -- under another
  column -- the same number (the family's tolerance) of the same dimension (units.dimension_of) whose column names
  share a word and come from the same table / figure or have the same known dimension; or a distinctive number of the
  same known dimension that appears once among the paper's MS values; texts overlapping both ways.
- **precision, any column**: arm values the MS has under any column; **supported by the MS or the paper**: plus the
  values the MS lacks whose quote was found in the paper and holds the number (or the text's words).
- Every cross-column match is listed (`any_column_matches.csv`). Checked by hand on two samples of 40: the first
  rules (number + place) matched unrelated quantities of one table (cycle 6 / pH 6; one rate shared by several
  products) and short texts inside long ones; with the name words, the uniqueness rule and the overlap both ways,
  about 2-3 of 40 are wrong (a reaction temperature matched an NMR temperature of 24.85; H2O as the reaction solvent
  and as the NMR solvent). Values are matched as facts of the paper, not of a row: whether the arm put the value on
  the right row isn't checked across columns (the cell scores do that for shared columns).

| Batch (written) | A built-in | C6 5 papers | G batch | G2 batch, every variable |
|---|---|---|---|---|
| P2 recall by family / any column | 0.727 / 0.701 | 0.746 / 0.725 | 0.675 / 0.669 | 0.768 / 0.704 |
| P2 precision by family / any column / MS or paper | 0.804 / 0.681 / 0.860 | 0.732 / 0.588 / 0.808 | 0.602 / 0.556 / 0.803 | 0.684 / 0.569 / 0.802 |
| P3 recall by family / any column | 0.476 / 0.433 | 0.499 / 0.550 | 0.437 / 0.541 | 0.301 / **0.571** |
| P3 precision by family / any column / MS or paper | 0.590 / 0.483 / 0.740 | 0.316 / 0.308 / 0.670 | 0.250 / 0.284 / 0.666 | 0.151 / 0.200 / 0.621 |

(The any-column measure counts distinct (column, value) observations, so its scale differs from the family measure's;
compare arms within one measure.) On P2 the arms are within a run's spread of each other. On P3 -- outside the
prebiotic pack's field -- every drafted pack finds more than the built-in, and G2, last by column family, is first: its
loss there was its column names. Precision against the MS stays lower for drafted packs; against the paper, 62-86 %
of every arm's values are supported (the rest: calculated values, values without a quote, steps whose quotes aren't
checked).

### Corrections (2026-12-01)

- "Every drafted pack finds more than the built-in" on P3 is wrong: C (0.415) is below A (0.433).
- A and C were run with 0.6.0, C6 / G / G2 with 0.6.32. The built-in pack was never re-run with the later version
  (which, e.g., gives a paper without rows a summary row; A has rows for 6 of 10 P3 papers), so "drafted packs match /
  beat the built-in" isn't established. It needs A re-run with the current version ($3.14 for P2 and P3 last time).
- G2 vs C6 on P3 (0.571 / 0.550) is within a run's spread. McKay1997's lower score was not checked value by value
  against the paper; "the scorer can't credit it" is an explanation, not a measurement.
- The any-column rules were tightened on one sample of 40 and read once on a second; "2-3 of 40 wrong" is Claude's
  own quick reading (a stricter one gives about 5), and the rules were tuned on these same runs.
- The "MS" was checked by Claude, not by a person.

### The built-in pack re-run on the current version (2026-12-01, arm A2, 0.6.36, $3.37)

Same papers and settings as A (Standard, batch, figures off). Written mode; mean per paper; "held out" leaves out the
5 papers C6 was drafted from (P3: 5 left, 10 papers in all have a standard). Recall / precision:

| | A (0.6.0) | A2 built-in | C6 drafted, 5 papers | G2 drafted, batch |
|---|---|---|---|---|
| P2, column family | 0.727 / 0.804 | 0.777 / 0.822 | 0.746 / 0.732 | 0.768 / 0.684 |
| P2, any column | 0.701 / 0.681 | 0.747 / 0.666 | 0.725 / 0.588 | 0.704 / 0.569 |
| P2 held out (11), family | 0.735 / 0.841 | 0.783 / 0.850 | 0.743 / 0.781 | 0.775 / 0.714 * |
| P2 held out (11), any column | 0.687 / 0.686 | 0.734 / 0.657 | 0.711 / 0.615 | 0.713 / 0.599 * |
| P3, column family | 0.476 / 0.590 | 0.456 / 0.424 | 0.499 / 0.316 | 0.301 / 0.151 |
| P3, any column | 0.433 / 0.483 | 0.435 / 0.365 | 0.550 / 0.308 | 0.571 / 0.200 |
| P3 held out (5), family | 0.632 / 0.706 | 0.566 / 0.563 | 0.464 / 0.451 | 0.189 / 0.142 * |
| P3 held out (5), any column | 0.552 / 0.565 | 0.487 / 0.473 | 0.542 / 0.431 | 0.526 / 0.222 * |

\* G2 was drafted from every paper of the batch: none is held out for it.

- P2: the built-in pack is ahead on recall and precision. C6 - A2 recall on the held-out papers: family -0.040 (s.e.
  0.015), any column -0.023 (0.030). "Drafted packs match the hand-built one" doesn't hold up; recall is close, precision lower.
- P3: no conclusion. C6 - A2 any column +0.115 (s.e. 0.108) over all, +0.055 (0.135) held out; by family the held-out
  sign is the other way (-0.102, 0.165). Paired over the 8 of the 10 papers with reference values in both arms.
- One run an arm. The growth test of 2026-11-30 had left a Standard column in the registry
  (analysis_enzymatic-digestion_measured); A2 wrote it for one paper (Costanzo2012).

### The model standard's FerrisErtem1993 corrected (2026-12-01)

Table I's p3A row was labelled '9:1 ImpA, p2A (second)' (the PDF's text layer prints p2A twice; the page shows p3A), its ImpA
at 14.5 mM instead of 13.05 and its ATP missing. Corrected in a copy (`correct_ms_ferris.py`; ms_P2/runs_corrected), P2
re-scored; the unpatched reference reproduces the published numbers first. No recall or precision changes at three decimals;
only cell / row-pairing figures move: by 0.001-0.006, D reviewed cells_right 0.698 -> 0.690 and cells_missing 0.170 -> 0.181.
`results/` now also has the any-column figures (score.py computed them since 2026-11-30; they weren't in `results/`).
