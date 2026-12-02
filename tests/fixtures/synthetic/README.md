# Synthetic answers

Three invented papers (`papers/S1-S3.pdf`, marked "SYNTHETIC TEST PAPER" on every page) and one recorded Standard run's
answers for each (S1, S2 from 2026-12-02 run A1, S3 from A3, whose row plan labels the shots with their peak values).
Nothing from a real paper; the audits keep no prompts or responses and no paths. Made by
`eval/synthetic_papers_2026-12/make_fixtures.py`; the papers and their known values (`papers/truth.json`) by
`eval/synthetic_papers_2026-12/papers.py`.

`tests/test_synthetic_answers.py` plants one mistake a step really makes in a copy of these answers, rebuilds (free, no
requests) and checks the app's defence. To add a case:

1. Write a function that edits the saved answers (`_edit(folder, step, fn)`, with helpers `_drop`, `_paper_wide`; or your
   own edit of any `<step>.output.json`).
2. Say what the app should do: the right values (`r.matches(column, {value: rows})`), a flag (`r.flagged(kind, words)`),
   or a value kept out (`not r.has(column, value)`).
3. Check it fails without the defence it is about (turn the defence off and run the file).

A mistake the app doesn't handle yet goes in `GAPS` (`python tests/test_synthetic_answers.py --gaps` says whether each is
still open); once fixed it becomes a `test_` case. A new trap that needs a new paper: add it to `papers.py`, record a
run of it, add it to `make_fixtures.py`.
