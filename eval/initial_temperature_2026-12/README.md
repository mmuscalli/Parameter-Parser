# initial_temperature_C's tighter description (0.6.46) -- Sonnet check (2026-12-02, written before the run)

Question: does the new description ("the temperature the experiment is run or heated at. Not another temperature ... a
quench, cooling-bath or storage, analysis or column, shock, melting or homogenization temperature, or the temperature at
one place in a gradient (a warm or cold side, a mass-centre temperature): those go in their own column, else in
`other`") keep other temperatures out of initial_temperature_C without losing the run temperatures?

`run.py`: the prebiotic pack's experimental_conditions step only, Standard profile (Sonnet 5.5), batch; each paper's
saved row plan reused (nothing else asked). Per paper 3 requests with the old description ("reaction temperature (at
the start).") and 3 with the new. Papers and the saved run whose plan is reused:
Cleaves2008 (accuracy_20261201 P2_A2), faisal2005 (controlled_test_20261129 standard, 20261129-200359),
Matreux2024 (accuracy_20261201 P2_A2), Tingle1991 (accuracy_20261201 P3_A2), mitsuzawa2004 (accuracy_20261120 P1_A),
shanker2012 (controlled_test_20261129 standard, 20261129-200420). Approved: about $1.20 (Mickey); stops if the first
requests price the whole above $1.50.

Scoring (by reading each value's quote and note, written to `scores.json`): every initial_temperature_C value is
- right: the temperature the experiment ran or was heated at (Cleaves2008 the reactor / table temperatures; faisal2005
  the reactor's 240-300 C range; mitsuzawa2004, shanker2012 their reaction temperatures; Tingle1991 the starting
  (ambient) temperature of the sample),
- wrong: another kind (a quench, analysis or column temperature; a shock or post-shock temperature; Matreux2024's
  mass-centre temperatures),
- gradient side: Matreux2024's 25 C cold or 40 C warm side, counted apart (neither description made it clear before).
Also: rows (set or sample entries) with a right temperature, per answer.

Adopt the new description if, over the 18 answers a side, it has no more wrong values than the old and no more than 5%
fewer rows with a right temperature; otherwise go back to the old one or reword, and say which.

## Result ($1.204, 36 requests; first request a paper $0.087 with the paper cached, the others about $0.023)

Every initial_temperature_C value was read with its quote (`list_temps.py`). Over 18 answers a side:

| | old description | new description |
|---|---|---|
| wrong kind (quench, shock, mass-centre, ...) | 0 | 0 |
| entries with a right temperature | 67 | 68 |
| other temperatures sent to `other` | quench 5 C: faisal2005 3/3, mitsuzawa2004 0/3; Matreux2024 mass-centre 2/3 | faisal2005 3/3, mitsuzawa2004 3/3 (5 C bath, ~20 C outlet); Matreux2024 mass-centre 1/3 |

Per paper: Cleaves2008 (25 / 300 C, 4 entries), faisal2005 (240-300 C), mitsuzawa2004 (160 / 200 C) identical in all six
answers; Matreux2024 no initial temperature in any; Tingle1991 the room temperature in 1 of 3 each side.
**Criterion met: the new description stays.** It didn't change what goes into the column on these papers; its one visible
effect is mitsuzawa2004's quench and outlet temperatures reported in `other` (3/3 against 0/3).

Not about the wording, in both arms: shanker2012 gave the per-sample temperatures (36 entries) in only 2 of 6 answers
(1 a side). The others skip them ("omitted for brevity"); one old answer gives 50 C once for the whole paper (right for
12 of 36 rows only), one new answer a 0 with no quote. The rows' labels ('Gly 50 C') fill the gaps (label_values), but a
paper-wide 50 would be written on every row first. Six papers, three answers a side: a small difference wouldn't show.

## shanker2012 looked into (2026-12-02, Mickey; free)

Not the output cap (every answer ended normally, 1.4K-9K tokens), and the prompt already asks for "one value per row --
never a set-wide range, a set-wide value or 'see sample' in its place". What each answer does to the dataset, rebuilt
from a saved run with the answer swapped in (scratch folders, no requests): all 36 given -> right; a sample or none
given -> the rows' labels ('Gly 50 C') fill the rest, right; a 0 with no quote -> dropped, labels fill, right; **50 once
for the whole paper -> 50 on all 36 rows, 24 wrong** (flagged only).

Fix (0.6.47, `label_values.replace_uniform_values`, run first in fill_from_labels): one value on every row of a set
whose own labels give different values of its kind -> each row whose label disagrees gets its label's value, with a
conflicting_values flag a set. The swapped-in answer now gives 50 / 90 / 120 (12 rows each), the saved run unchanged.
`eval/row_labels_2026-12/check_uniform.py` over 1,962 saved runs: it acts in 4 papers, each the same mistake (a set's
first value on every row) and each replacement right -- cleaves2008 (an older run: 100 C on the 100-250 C series),
rode1990 (2 runs: 80 C on Table II's 75-86 C rows), sakata2014 (each set's first pH on every metal ion's row),
shanker2012 (2 more runs).
