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

from parameter_extractor.calculators.plan_checks import merge_product_rows, merged_rows_flag  # noqa: E402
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
