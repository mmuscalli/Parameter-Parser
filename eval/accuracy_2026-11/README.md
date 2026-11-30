# Accuracy evaluation, November 2026

Plan (Mickey's doc): "Accuracy Evaluation Plan" on claude.ai. Four batches, each run by several arms, scored against
the hand dataset (P1), the Exoplanet Archive (E1) and a validated model standard (all batches).

| File | What it is |
|---|---|
| `REPORT.md` | the final write-up: what was run, results per batch and arm, findings, app findings, limits |
| `make_subsets.py` | copies the prebiotic batches P1 (60), P2 (16), P3 (10) into `Paper Files/Accuracy Test 2026-11/` |
| `make_exoplanet_subset.py` | E1: 30 discovery papers sampled by detection method (seed 20261120) + Teng 2023 + Nielsen 2019; saves each paper's archive parameter sets |
| `batches.json` | batch -> paper key -> its PDF / arXiv id, hand-dataset id, archive reference |
| `score.py` | the scorer (docstring: what is compared and how; section 2b, 2026-11-30: the same fact under any column, from the runs' observations -- `any_column_matches.csv` lists the cross-column matches to check). Beyond evaluate_v3: names that mean the same compound match (silica = SiO2, argon = Ar), and two-letter names ('Ar', 'N2') are compared at all -- the study's word matcher skipped them |
| `make_draft_samples.py`, `drafts.json` | Phase 1: the papers each drafted pack was made from; `model_standard` lists the standard's papers |
| `redraft_from_saved.py` | a drafted pack written again from its saved surveys and design (nothing asked) |
| `inspect_misses.py` | one paper's printed hand values a run misses, next to the run's values (validation) |
| `arms_mscheck.json`, `results_mscheck/` | Phase 2: the 12 P1 model-standard runs scored as an arm against the hand data (0.858) |
| `arms.json` | which queue folders are which arm, and `model_standard`: the standard's run folders per batch (P1 12, P2 16, P3 10, E1 10 papers; Phases 2 and 5); `python score.py arms.json` |
| `arms_redraft.json`, `results_redraft/` | 2026-11-22: the drafted packs written again (lab_experiment module, E1 on the exoplanet pack) on the 22 P1 + E1 model-standard papers: C (old), C2, C2r (C2 rebuilt with the compound vocabulary), C3 (vocabulary + solid-material description), C4 (2026-11-24: conditions in the pack's first step, module conditions and vocabularies, µmol/mL; the standard's Alargov2002 rebuilt with that unit fix), C4r (C4 rebuilt with the row-label fix), C5 (C4 repeated, for run-to-run variation) |
| `arms_batchdraft.json`, `results_batchdraft/` | 2026-11-30: P2 and P3 drafted from 5 papers (C6) and from the whole batch (G) with 0.6.32, each also grown from its run (C6g, Gg); the built-in (A) and the first drafted arm (C) for reference |
| `column_gaps.py` | the model-standard values (P1, reviewed) an arm misses for lack of a column, by quantity (a pack's columns as its runs wrote them) |
| `miss_causes.py` | the misses in columns the pack has, each given a cause: elsewhere, near, not printed, other rows, not recorded |
| `arms_test.json`, `results_test/` | Phase 0 check: the study's curated queue rebuilt on 2026-11-20 against the hand data, and against its 11-17 queue as a stand-in model standard (same answers: 1.0) |
| `arms_v3check.json`, `results_test_v3check/` | Phase 0 check: the hand scores reproduce `evaluate_v3.py` exactly (46 papers, every count) |

Run from the repository root with the project venv: `PARAMETER_EXTRACTOR_NO_KEYCHAIN=1 ../.venv/bin/python eval/accuracy_2026-11/score.py eval/accuracy_2026-11/arms.json`.
