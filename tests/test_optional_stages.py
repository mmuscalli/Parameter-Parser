"""
Offline tests for optional stages defined as data (stages/specs/*.json): the
wet-dry spec builds the same models the hand-written stage had, and a new
stage needs only a spec -- trigger, schema, prompt, per-set values and
standard columns all follow from it. No API calls.

Run with: python tests/test_optional_stages.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "src"))

import pack_facts as pf  # noqa: E402
from parameter_extractor.registry import standard_columns
from parameter_extractor.schemas.structure_plan import StructurePlan
from parameter_extractor.stages.optional import StageSpec, load_specs, optional_values, triggered_specs
from test_pipeline_offline import REPLAY_DIR

STRUCTURE = StructurePlan.model_validate_json((REPLAY_DIR / "structure_planner.output.json").read_text())



def test_the_wet_dry_step_starts_on_the_papers_words():
    """'wetting-drying' / 'drying/wetting' cycles (Bujdak1996, 2026-11-29: its sets were planned as time series and the
    step never ran): set names in those spellings, and two mentions in the paper's own text (not its references)."""
    from parameter_extractor import packs
    packs.activate("prebiotic_chemistry")
    spec = load_specs()["wet_dry"]
    plan = lambda label, kind="Time Series": StructurePlan.model_validate({"paper_id": "p", "n_rows": 1,  # noqa: E731
        "experiment_sets": [{"set_label": label, "set_type": kind, "varies": "time", "src": "Table 1",
                             "samples": [{"sample_label": "1 day"}]}]})
    assert spec.triggered(plan("Gly on silica, wetting-drying cycles"))
    assert not spec.triggered(plan("Gly on silica, 80 C"))
    text = "Each wetting-drying cycle lasted 24 h. Drying/wetting cycles were applied.\nReferences\n"
    assert spec.triggered(plan("Gly on silica, 80 C"), text)
    assert not spec.triggered(plan("Gly on silica, 80 C"), "Results.\nReferences\nwet-dry cycles; wet-dry cycling\n")


def test_wet_dry_spec():
    spec = pf.module_step("wet_dry")                         # the Wet-dry module's step
    Item, Result = spec.models()
    assert Result.__name__ == "WetDryConditions"                     # what replays look up
    assert list(Item.model_fields) == ["set_label", "sample_label", "parameter", "value", "unit", "high", "basis", "quote",
                                       "source", "confidence", "note"]          # per sample (cycle_number)
    assert not spec.triggered(STRUCTURE, "")                          # eder1994: no cycling
    truman = StructurePlan.model_validate_json(
        (ROOT / "runs" / "truman2024_auto" / "structure_planner.output.json").read_text())
    assert spec.triggered(truman, "") and len(spec.target_sets(truman)) == 4
    # the wet/dry phase columns are standard columns, in spec order, after any listed ones
    cols = standard_columns(pf.linked("prebiotic_chemistry", "wet_dry"))
    assert cols[cols.index("cycle_number"):cols.index("cycle_number") + 7] == ["cycle_number", "cycle_duration_hr", "wet_phase_temperature_C", "wet_phase_duration_hr",
                         "wet_phase_relative_humidity_pct", "dry_phase_temperature_C", "dry_phase_duration_hr"]
    # cycle number / duration: the wet-dry stage's own columns, not the main vocabulary (2026-10-22)
    from parameter_extractor import packs
    assert "cycle_number" not in packs.current().template_columns


def test_a_new_stage_needs_only_a_spec():
    spec = StageSpec.model_validate({
        "name": "uv_irradiation", "label": "UV irradiation conditions", "set_word": "irradiated",
        "trigger": {"keywords": ["UV", "ultraviolet"]},
        "intro": "This paper irradiates samples with UV light.",
        "parameters": [{"column": "uv_wavelength_nm", "unit": "nm", "description": "peak wavelength"},
                       {"column": "uv_flux_W_m2", "unit": "W m-2", "description": "irradiance at the sample"}],
        "rules": ["A lamp's nominal power is not the irradiance at the sample."]})
    assert spec.model_name == "UvIrradiationResult" and spec.origin_label == "uv irradiation conditions"
    assert not spec.triggered(STRUCTURE, "heated at 80 C")
    assert spec.triggered(STRUCTURE, "samples were exposed to ultraviolet light (254 nm)")
    assert not spec.triggered(STRUCTURE, "ultraviolets")                     # whole words only
    Item, Result = spec.models()
    prompt = spec.prompt(STRUCTURE, "PAPER")
    assert "- `uv_wavelength_nm` (nm): peak wavelength" in prompt and "nominal power" in prompt
    assert "every irradiated set" in prompt and "Return a UvIrradiationResult object." in prompt
    result = Result.model_validate({"parameters": [
        {"set_label": "", "parameter": "uv_wavelength_nm", "value": 254, "quote": "254 nm", "source": "Methods",
         "confidence": "high"},
        {"set_label": STRUCTURE.experiment_sets[0].set_label, "parameter": "uv_wavelength_nm", "value": 185,
         "quote": "185 nm", "source": "Table 1", "confidence": "high"},
        {"set_label": "", "parameter": "uv_flux_W_m2", "value": 5, "basis": "assumed", "quote": "", "source": "",
         "confidence": "low"}]})
    values = optional_values(spec, result, STRUCTURE)
    first, second = STRUCTURE.experiment_sets[0].set_label, STRUCTURE.experiment_sets[1].set_label
    assert values[(first, "", "uv_wavelength_nm")].value == 185                  # set-specific wins
    assert values[(second, "", "uv_wavelength_nm")].value == 254                 # keyword stage: every set
    assert not any(k[2] == "uv_flux_W_m2" for k in values)                  # assumed: left to the review
    # parameters are limited to the spec's columns: others (a pack dropped them, or a model slip) are
    # skipped, not written, and don't fail the step (2026-10-22)
    kept = Result.model_validate({"parameters": [
        {"set_label": "", "parameter": "not_a_column", "value": 1, "quote": "", "source": "", "confidence": "low"},
        {"set_label": "", "parameter": "uv_wavelength_nm", "value": 254, "quote": "", "source": "", "confidence": "low"}]})
    assert [v.parameter for v in kept.parameters] == ["uv_wavelength_nm"]


def test_user_choices():
    truman = StructurePlan.model_validate_json(
        (ROOT / "runs" / "truman2024_auto" / "structure_planner.output.json").read_text())
    names = lambda s, c=None: [x.name for x in triggered_specs(s, "", c)]
    specs = load_specs()
    # the steps that run for every paper (the pack's and any always-on module step), plus these, in run order
    runs = lambda *extra: [n for n, sp in specs.items() if sp.trigger.always or n in extra]
    assert "experimental_conditions" in runs()
    assert names(truman) == runs("wet_dry") and names(STRUCTURE) == runs()
    assert names(truman, {"wet_dry": "off"}) == runs()
    assert names(STRUCTURE, {"wet_dry": "on"}) == runs("wet_dry")



def test_compact_answer_format():
    """The model answers in rows of values with short field names, empty fields left out (30% fewer
    output tokens); the code reads the usual names; old flat answers still load."""
    from parameter_extractor import packs
    from parameter_extractor.stages.optional import CORE_FIELDS, load_specs
    packs.activate("exoplanets")
    try:
        spec = load_specs()["planet_parameters"]
        Item, Result = spec.models()
        schema = Result.model_json_schema()
        item = schema["$defs"][f"{spec.model_name}Value"]
        assert item["required"] == CORE_FIELDS and "u" in CORE_FIELDS and "set_label" not in item["properties"]
        assert {"ep", "em", "lim", "mode", "meth", "n", "b"} <= set(item["properties"])
        row = schema["$defs"][f"{spec.model_name}Row"]
        assert row["required"] == ["set", "values"] and "sample" in row["properties"]
        assert set(schema["properties"]) == {"rows", "notes", "grids"}    # grids: tables the app read (2026-11-07)
        answer = Result.model_validate({"rows": [
            {"set": "HD 14067", "sample": "HD 14067 b [joint fit]", "values": [
                {"col": "pl_orbper", "v": 7.513, "u": "yr", "ep": 0.044, "em": -0.038, "q": "7.513", "src": "Table 4",
                 "c": "high"},
                {"col": "pl_orbincl", "v": 39, "mode": "i < 90 deg", "q": "39", "src": "Table 4", "c": "medium",
                 "b": "derived", "n": "from the prograde mode"}]},
            {"set": "HD 14067", "values": [{"col": "pl_rvamp", "v": 100.2, "q": "100.17", "src": "Table 3", "c": "high"}]}],
            "notes": ""})
        flat = answer.parameters
        assert [(v.set_label, v.sample_label, v.parameter) for v in flat] == [
            ("HD 14067", "HD 14067 b [joint fit]", "pl_orbper"), ("HD 14067", "HD 14067 b [joint fit]", "pl_orbincl"),
            ("HD 14067", "", "pl_rvamp")]
        assert (flat[0].unit, flat[0].err_plus, flat[1].mode, flat[1].basis, flat[2].note) == ("yr", 0.044, "i < 90 deg", "derived", "")
        assert Result.model_validate_json(answer.model_dump_json()).parameters == flat          # recordings replay
        old = Result.model_validate({"parameters": [{"set_label": "11 Com", "sample_label": "11 Com b",
                                                     "parameter": "pl_orbper", "value": 323.21, "quote": "323.21",
                                                     "source": "Table 3", "confidence": "high"}]})
        assert old.parameters[0].sample_label == "11 Com b"                                    # old flat format
    finally:
        packs.activate("prebiotic_chemistry")

def test_a_rate_law_listed_among_other_goes_to_kinetic_model():
    """The user's eder1994 run (2026-11-12): the kinetics step listed 'rate law for diglycine formation' among `other`
    (offered as a new column) instead of kinetic_model. reroute_other moves it where the step has no value for those
    experiments; other entries, and entries for which a value is already given, stay."""
    from parameter_extractor.stages.optional import reroute_other
    spec = pf.module_step("kinetics")
    _, Result = spec.models()
    other = [{"nm": "rate law for diglycine formation", "cat": "kinetics", "v": "d[GG]/dt = k[Gly]^2", "set": "",
              "q": "d[GG]/dt", "src": "eq. 1", "c": "medium"},
             {"nm": "k2 GG -> DKP", "cat": "kinetics", "v": "0.01 h-1", "set": "", "q": "k2", "src": "Table 3",
              "c": "high"}]
    res = Result.model_validate({"rows": [], "other": other})
    assert reroute_other(spec, res) == 1 and [o.name for o in res.other] == ["k2 GG -> DKP"]
    moved = [v for r in res.rows for v in r.values]
    assert [(v.parameter, v.text) for v in moved] == [("kinetic_model", "d[GG]/dt = k[Gly]^2")]
    assert "rate law for diglycine formation" in moved[0].note
    given = Result.model_validate({"rows": [{"set": "", "sample": "", "values": [
        {"col": "kinetic_model", "v": 0, "u": "", "txt": "pseudo-first-order", "q": "", "src": "", "c": "high"}]}],
        "other": other})
    assert reroute_other(spec, given) == 0 and len(given.other) == 2          # already given: left for the review


def test_a_rows_label_picks_its_value_among_a_sets_conflicting_ones():
    """Rode1990 (2026-11-24): the step gave a set one temperature per table row, none for a sample -- every row got
    the first. A sample whose own label states one of the set's values takes that one; one whose label states none
    keeps the first; the conflict is still reported."""
    plan = StructurePlan.model_validate({"experiment_sets": [{
        "set_label": "Gly/Cu variation", "set_type": "Independent", "varying_condition_summary": "",
        "source_table_or_section": "Table II", "samples": [
            {"sample_label": "Gly 0.8/Cu 0.4, 86 C, Ar", "duration_hr": 264},
            {"sample_label": "Gly 0.8/Cu 0.2, 75 C, air", "duration_hr": 264},
            {"sample_label": "Gly 1.2/Cu 0.4, Ar", "duration_hr": 264}]}], "n_rows": 3})
    spec = StageSpec.model_validate({"name": "conds", "label": "Conditions", "trigger": {"always": True}, "intro": "",
                                     "parameters": [{"column": "initial_temperature_C", "unit": "°C",
                                                     "description": "temperature"}]})
    _Item, Result = spec.models()
    result = Result.model_validate({"parameters": [
        {"set_label": "Gly/Cu variation", "parameter": "initial_temperature_C", "value": v, "unit": "C",
         "quote": q, "source": "Table II", "confidence": "high"} for v, q in ((80, "1.2 0.4 80"), (86, "0.8 0.4 86"),
                                                                                (75, "0.8 0.2 75"))]})
    conflicts = []
    values = optional_values(spec, result, plan, conflicts=conflicts)
    assert values[("Gly/Cu variation", "", "initial_temperature_C")].value == 80          # the set's first
    assert values[("Gly/Cu variation", "Gly 0.8/Cu 0.4, 86 C, Ar", "initial_temperature_C")].value == 86
    assert values[("Gly/Cu variation", "Gly 0.8/Cu 0.2, 75 C, air", "initial_temperature_C")].value == 75
    assert "label says 86 C" in values[("Gly/Cu variation", "Gly 0.8/Cu 0.4, 86 C, Ar", "initial_temperature_C")].note
    assert ("Gly/Cu variation", "Gly 1.2/Cu 0.4, Ar", "initial_temperature_C") not in values
    assert len(conflicts) == 2


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All optional-stage tests passed.")
