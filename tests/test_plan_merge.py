"""
A row plan that splits one experiment into a row per product, merged back before the extraction steps
(calculators/plan_checks.merge_product_rows; the user 2026-12-10, eval/row_plan_check_2026-12: qwen3.8:27b planned
'(Gly)2 @ 50 °C', '(Gly)3 @ 50 °C', 'DKP(Gly) @ 50 °C' for one experiment). Invented plans; no API calls.

Run with: python tests/test_plan_merge.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from parameter_extractor.calculators.plan_checks import (merge_product_rows, merged_rows_flag,  # noqa: E402
                                                         relabel_answers)
from parameter_extractor.schemas.chemistry import ChemistryExtraction  # noqa: E402
from parameter_extractor.schemas.structure_plan import StructurePlan  # noqa: E402

TEMPS = ("50 °C", "90 °C", "120 °C")


def _plan(sets) -> StructurePlan:
    return StructurePlan.model_validate({"sets": [
        {"set": label, "type": "Independent", "varies": varies, "src": src,
         "samples": [{"label": s, "hr": 840.0} for s in samples]} for label, varies, src, samples in sets],
        "n_rows": sum(len(x[3]) for x in sets)})


def _split(products):
    return [f"{p} @ {t}" for p in products for t in TEMPS]


def test_rows_per_product_are_merged_into_one_per_experiment():
    plan = _plan([
        ("Glycine, catalyst A", "catalyst = A, amino acid = glycine", "Table 2", _split(["DKP(Gly)", "(Gly)2", "(Gly)3"])),
        ("Glycine, catalyst B", "catalyst = B, amino acid = glycine", "Table 2", _split(["DKP(Gly)", "(Gly)2", "(Gly)3"])),
        # the name rules don't read 'DKP(Ala)' and only one product per condition is read: same layout, merged too
        ("Alanine, catalyst A", "catalyst = A, amino acid = alanine", "Table 3", _split(["DKP(Ala)", "(Ala)2"])),
    ])
    merged = merge_product_rows(plan)
    assert [[s.sample_label for s in p.samples] for p in plan.experiment_sets] == [list(TEMPS)] * 3
    assert plan.total_planned_rows == 9
    assert [(m["before"], m["after"]) for m in merged] == [(9, 3), (9, 3), (6, 3)]
    assert all(s.duration_hr == 840.0 for p in plan.experiment_sets for s in p.samples)
    flag = merged_rows_flag(merged)
    assert flag.kind == "plan_merged" and "24 rows -> 9" in flag.message and flag.source == "Table 2"
    assert merge_product_rows(plan) == []             # a merged plan isn't caught again (a rebuild merges once)


def test_plans_that_stay_as_they_are():
    cases = [
        # inputs the set says it varies are rows (Rabinowitz1978's additives)
        [("Trimetaphosphate, 14 days", "added substance (none, NaCN, cyanamide, imidazole)", "Table 3",
          [f"{p} @ {t}" for p in ("NaCN", "cyanamide", "imidazole") for t in ("25 °C", "40 °C")])],
        # one condition only: a review's amino acids listed under one condition (FrenkelPinter2020)
        [("Condensing agent: trimetaphosphate", "condensing agent", "Table 1",
          ["Gly, 20 °C", "Ala, 20 °C", "Val, 20 °C"])],
        # time points and concentrations, no species in the labels
        [("Na+ 3.33 M, 81 C", "cation = Na+", "Table 1", ["t = 24 h", "t = 48 h", "t = 97.3 h"])],
        # an oligomer series as its own rows of different conditions (nothing repeats)
        [("Glycine", "temperature", "Table 1", ["(Gly)2 @ 50 °C", "(Gly)3 @ 90 °C", "(Gly)4 @ 120 °C"])],
    ]
    for sets in cases:
        plan = _plan(sets)
        before = plan.model_dump()
        assert merge_product_rows(plan) == [], sets[0][0]
        assert plan.model_dump() == before
    assert merged_rows_flag([]) is None


def _bare(sets, hr=None) -> StructurePlan:
    return StructurePlan.model_validate({"sets": [
        {"set": label, "type": "Independent", "varies": varies, "src": "Table 1",
         "samples": [{"label": x, "hr": hr} for x in samples]} for label, varies, samples in sets],
        "n_rows": sum(len(x[2]) for x in sets)})


def test_sets_of_product_names_alone_are_merged():
    """The condition in the set's label, a row per product named alone (gpt-oss:20b on eder1994; Haiku on
    Cleaves2009): one row per set, labelled with the set's label."""
    oligos = ["Gly-Gly", "Gly-Gly-Gly", "Gly-Gly-Gly-Gly"]
    plan = _bare([(f"Na+ 3.33 mol/dm3, {t}", f"Na+ 3.33 mol/dm3, {t}", oligos) for t in ("81 °C", "82 °C", "90 °C")])
    merged = merge_product_rows(plan)
    assert [[x.sample_label for x in s.samples] for s in plan.experiment_sets] == \
        [[s.set_label] for s in plan.experiment_sets]
    assert plan.total_planned_rows == 3 and [(m["before"], m["after"]) for m in merged] == [(3, 1)] * 3
    assert "9 rows -> 3" in merged_rows_flag(merged).message
    assert merge_product_rows(plan) == []
    # Cleaves2009's layout: 'Gly2' ... 'Gly7'
    plan = _bare([(f"[Gly]0 {c}, {t}", f"initial glycine {c}, temperature {t}", [f"Gly{n}" for n in range(2, 8)])
                  for c in ("3e-4 M", "1e-9 M") for t in ("25 C", "300 C")])
    assert len(merge_product_rows(plan)) == 4 and plan.total_planned_rows == 4


def test_sets_of_compounds_alone_stay():
    cases = [
        # different compounds as rows are inputs the set varies (Caimi2024's nucleotides, Flores1973's phosphates)
        [(lab, "nucleotide", ["2',3'-cGMP", "2',3'-cUMP", "2',3'-cAMP", "2',3'-cCMP"]) for lab in ("dry", "wet-dry")],
        [(lab, "orthophosphate identity", ["Na2HPO4", "NaH2PO4.H2O", "K2HPO4"]) for lab in ("A", "B")],
        # one set of oligomers only: nothing crosses
        [("Glycine at 81 °C", "temperature", ["Gly-Gly", "Gly-Gly-Gly"])],
        # the oligomers are what the sets vary (named in the set's label): inputs
        [(f"Hydrolysis of (Gly)n, {t}", "peptide length", ["Gly-Gly", "Gly-Gly-Gly"]) for t in ("50 °C", "90 °C")],
        # mixed units: not one series
        [(t, "temperature", ["Gly-Gly", "Ala-Ala"]) for t in ("50 °C", "90 °C")],
    ]
    for sets in cases:
        plan = _bare(sets)
        before = plan.model_dump()
        assert merge_product_rows(plan) == [], sets[0]
        assert plan.model_dump() == before


def test_answers_made_for_the_split_plan_follow_the_merge():
    """A rebuild of a run from before the merge: its steps' answers name the per-product rows ('Gly2'), moved to
    the merged row; answers naming the merged rows (a new run) stay."""
    plan = _bare([(f"[Gly]0 3e-4 M, {t}", f"glycine 3e-4 M, {t}", ["Gly2", "Gly3"]) for t in ("25 C", "300 C")])
    merged = merge_product_rows(plan)
    chem = ChemistryExtraction.model_validate({"solutes": [
        {"name": n, "set_label": "[Gly]0 3e-4 M, 25 C", "sample_label": label, "role": "sampled",
         "concentration_value": 1.0, "concentration_unit_raw": "M", "ph": "aq"}
        for n, label in (("Gly2", "Gly2"), ("Gly3", "Gly3"), ("Gly", ""), ("Gly2", "[Gly]0 3e-4 M, 25 C"))]})
    assert relabel_answers([None, chem, ("spec", [chem])], merged) == 2
    assert [s.sample_label for s in chem.solutes] == ["[Gly]0 3e-4 M, 25 C", "[Gly]0 3e-4 M, 25 C", "",
                                                       "[Gly]0 3e-4 M, 25 C"]
    assert relabel_answers(chem, merged) == 0 and relabel_answers(chem, []) == 0


def test_the_planner_step_merges_and_the_saved_answer_stays_the_models():
    """run_structure_planner merges what the model answered; the run's flag comes from it; the sent answer format
    is unchanged (the private record isn't part of the schema)."""
    from parameter_extractor.stages import structure_planner as stage
    answer = _plan([("Glycine, catalyst A", "catalyst = A", "Table 2", _split(["(Gly)2", "(Gly)3"]))])
    notes = []
    ctx = SimpleNamespace(config=SimpleNamespace(rows_from_text=False, check_columns=(), check_every_parameter=False),
                          note=lambda stage_, msg: notes.append(msg))
    with patch.object(stage, "call_structured", lambda *a, **k: answer.model_copy(deep=True)), \
            patch.object(stage, "checks", lambda config: ()), \
            patch.object(stage, "prompt_text", lambda *a, **k: "prompt"):
        plan = stage.run_structure_planner(ctx, "paper text")
    assert [s.sample_label for s in plan.experiment_sets[0].samples] == list(TEMPS)
    assert plan._merged and "6 rows -> 3" in notes[0]
    assert len(answer.experiment_sets[0].samples) == 6     # the model's answer object untouched
    schema = json.dumps(StructurePlan.model_json_schema())
    assert "_merged" not in schema and "merged" not in StructurePlan.model_fields


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All row-plan merge tests passed.")
