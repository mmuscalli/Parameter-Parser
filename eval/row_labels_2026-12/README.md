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
