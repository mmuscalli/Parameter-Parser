# Values taken from row labels across the saved runs (2026-12-02)

Mickey asked how often a step leaves a row's condition out and the app fills it from the row's label in the row plan
(`calculators/label_values.fill_from_labels`, origin "row label"; seen in Cleaves2008). `scan.py` reads every saved
`*_observations.csv` (runs/ and ~/Documents/Parameter Extractor: 2,044 runs; queue `combined` files left out below).
Label filling exists since 2026-11-14 (first file with one); 1,387 runs since then hold one of its columns.

| column (prebiotic pack's label_columns) | values from labels | runs with any |
|---|---|---|
| initial_temperature_C | 680 / 46,823 (1.5%) | 37 / 1,322 |
| initial_pH | 234 / 20,285 (1.2%) | 18 / 777 |
| initial_pressure_bar | 12 / 11,550 (0.1%) | 4 / 484 |

(Counts include rebuilds and replays of the same answers, so a paper run often counts several times.)

By paper (runs with a label value / runs): faisal2005 6/29, mitsuzawa2004 6/26, sakata2014 4/32 (pH), ming2007 3/14 (pH),
eder1992 2/23, shanker2012 2/21, tingle1991 2/7 (pressure), cleaves2008 1/12, rode1990, chang1969, chung1971, matreux2024
1 each. The same paper's other runs got the value from a step: the steps leave a row's condition out now and then, not
for particular papers.

Up to six distinct label values a paper were read (68 of 151): the reaction's temperature, pH or pressure as the label
states it, except
- **tingle1991**: 'Shot 40-818, 20.0 GPa' wrote 200,000 bar into initial_pressure_bar. It is the shot's PEAK pressure,
  already in peak_shock_pressure_bar (a new variable the comparison columns don't include). Wrong.
- **matreux2024** (drafted pack): '2AO (51 °C)' -> initial_temperature_C 51 beside temperature_gradient_C 15 (a heat-flow
  chamber); whether 51 °C is the chamber's warm side or a mean wasn't checked against the paper.

## The fix (0.6.45) and matreux2024

`fill_from_labels` no longer writes a label's quantity into the label column when (1) another column of its kind in the
row already holds it (in that column's unit), or (2) the row plan's description of the set names it as another column
of that kind in the row or the app's built-in modules (`_named_otherwise`: 'shock pressure' -> peak_shock_pressure_bar).
`check_rules.py` on the saved runs: of 467 label values in initial_ columns, only tingle1991's 6 change; 461 kept.
tingle1991 rebuilt from its answers with an empty registry: no initial_pressure_bar from the labels.

Not built: a stricter rule (skip any quantity the description qualifies) would drop correct values -- faisal2005's
'reaction temperature' (125), sakata2014's 'acidic / basic' pH (57), chung1971's 'counter cation' pH (6).

matreux2024: wrong column. Extended Data Table 1 gives Soret coefficients and "Temperature of the mass centre ... for
each group of molecules" (51, 40, 34, 31 °C): the mean temperature of each species' distribution in the chamber's
gradient, at which its Soret coefficient applies -- not a starting temperature (the chamber: 25 °C cold, 40 °C warm
side). The row plan says so ('mass-centre temperature 51 °C'); no column of the app's names it, so rule (2) doesn't
apply. A column for it in the heat_flow_chamber module would route it there.

## 0.6.46: heat_flow_chamber's mass_centre_temperature_C; initial_temperature_C described more tightly

`mass_centre_temperature_C` added to heat_flow_chamber (its step and its columns). `check_rules.py` again: matreux2024's
52 label temperatures now go there instead of initial_temperature_C (the rule ignored single letters first: the 'C' of
'°C' had matched initial_temperature_C's '_C'); tingle1991's 6 as before; the other 409 unchanged.
