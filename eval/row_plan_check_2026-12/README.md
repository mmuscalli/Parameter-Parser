# Row-plan check on the saved runs (2026-12-10)

Mickey: start with the row-plan check on the saved runs (the local model's weak point in the 0.6.0 accuracy
evaluation, Phase 4: qwen3.8:27b found the values but planned far more rows). Free: saved runs only, no requests.

## Where the local model's rows went wrong (P1, 12 papers, against the model standard)

`plans.py` prints each arm's plan per source table. Rows: model standard 231, local 347 (+116).

| Paper | Reference | Local | What happened |
|---|---|---|---|
| iqubal2017 | 36 | 90 | a row per product: 'DKP(Gly) @ 50 °C', '(Gly)2 @ 50 °C', '(Gly)3 @ 50 °C' -- the products are the table's column groups |
| kumar2012 | 48 | 105 | the same: 'Cyc(Gly)2 @ 60 C', '(Gly)2 @ 60 C', ... |
| Islam2003 | 5 | 18 | the reactor's calibration tables (fluid temperature vs pressure / flow) planned as experiments |
| mitsuzawa2004 | 5 | 10 | rate and equilibrium constants split per constant |
| Rode1990 | 41 | 32 | Table II's 11- and 23-day samples merged into one (fewer rows) |
| other 7 | | | the same as the reference |

Splitting by product is 111 of the 116 extra rows. It also emptied the results: the local iqubal2017 run recorded no
product value at all (90 rows of conditions only), so the whole paper was lost, not just its row layout.

A check on the table's row count wouldn't have caught it: Tables 2 and 3 have no usable grid from the text layer, and
a table's printed rows (6 catalysts) are not its experiments (6 x 3 temperatures) anyway. Nor does a check on the
finished dataset (rows with the same conditions whose results share no column) -- there were no results to compare.
So the check reads the plan, before any extraction step runs.

## The check (`check.py`)

`split_sets(plan)`: in a set, sample labels are cut into parts ('(Gly)2 @ 50 °C' -> '(Gly)2', '50 °C'); a part the
app's name rules (`names.match_species`) read as a species is taken out, and the rest compared. A set is split by
product when

1. two or more species share the rest of the label (and the duration),
2. none of them is named in the set's label or its `varies` (inputs the set varies are rows: Rabinowitz1978's
   additives, FerrisErtem1993's reactants), and
3. at least two different conditions each come with two species or more (the products cross the conditions;
   FrenkelPinter2020's review table lists amino acids under one condition, and that stays).

`merged(plan)`: a plan caught by the check has every set merged back whose labels have the same layout (the product in
the same place, crossing the conditions) -- also where the name rules don't read the product ('DKP(Ala)',
'Cyc(Gly)2') -- one sample per condition, the product left out of the label.

## Results over every saved plan

| | Plans | Caught |
|---|---|---|
| All saved plans (`runs/`, `~/Documents/Parameter Extractor/`) | 2,416 | 2 |
| -- local (qwen3.8:27b) | | iqubal2017, kumar2012 |
| -- Claude (Standard, Economy, drafted packs, model standards) | | 0 |

Merged: iqubal2017 90 -> 36 rows, kumar2012 105 -> 48: both the model standard's count, set for set. No other saved
plan changes. Left as they were: kumar2012's two alanine sets with a single product keep labels like
'Cyc(Ala)2 @ 60 C' (right rows, product named in the label).

Before the rule's last two conditions, Claude's plans for Matreux2024 (a comma inside "2',3'-cyclic"), FrenkelPinter2020,
FerrisErtem1993 and Rabinowitz1978 were caught too; those conditions were added for them. The rule was written on the
same runs it is scored on: two cases of one kind from one model. It needs papers it hasn't seen.

## Not done

- Wired in on 2026-12-10 (0.7.11: `calculators/plan_checks.merge_product_rows`, between the row plan and the steps).
  What a local run gains can only be measured by running the steps again (Mickey's PC, or the laptop with a smaller
  model).
- The other local mistakes (calibration tables as experiments, time points merged, constants split) have no check.

## A second layout: product names alone (2026-12-10, 0.7.12)

gpt-oss:20b on eder1994 (laptop, `--no-vision`, context 40,960; the run stopped when chemistry ran past the context
twice) planned 29 sets of 'Gly-Gly', 'Gly-Gly-Gly', 'Gly-Gly-Gly-Gly': the condition in the set's label, a row per
product named alone. 0.7.11 didn't catch it (no condition in the row labels). Added: a set whose rows are an oligomer
series alone (`names.homopolymer`: one unit, two lengths or more), at one time point, with a value in `varies`, none
named in the set's label, merged into one row labelled with the set's label, when two sets or more list the same
products. Over the 2,417 saved plans it also catches Haiku's (Economy) Cleaves2008 / Cleaves2009 plans, 24 rows -> 4:
the Standard plans' 4. Tried and dropped on the way: any compound names (caught Caimi2024's nucleotides and
Flores1973's phosphates, inputs the sets vary).

A rebuild of a run from before the merge reuses step answers that name the per-product rows: they are moved to the
merged rows (`plan_checks.relabel_answers`, in `finish`). A copy of the Haiku Cleaves2009 run rebuilt: 24 rows -> 4,
the same 24 product values, and the 300 C rows now say 300 C (the split rows all said 25).
