"""Checking a data pack on the user's own runs (pack_check.py; the user, 2026-12-02): what a change did against the saved
dataset and the user's corrections, and which values planted step mistakes leave repaired, flagged or silent. On the
synthetic papers' recorded answers (tests/fixtures/synthetic). No API calls; the runs checked are never written to."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def _full_run(paper: str, tmp: Path, patch=None, before=None) -> Path:
    """A complete run folder made from a fixture (as a user's run would be), optionally with a planted mistake and a
    rule turned off while it is made (`before`: a function run first, returning its undo)."""
    import shutil
    from parameter_extractor import resume
    from parameter_extractor.config.run_config import RunConfig
    from test_synthetic_answers import FIXTURES
    old = tmp / f"{paper}_fixture"
    shutil.copytree(FIXTURES / paper, old)
    pdf = tmp / f"{paper}.pdf"
    shutil.copy(FIXTURES / "papers" / f"{paper}.pdf", pdf)
    for name, key in (("source.json", "pdf"), ("run_config.json", "item")):
        data = json.loads((old / name).read_text())
        data[key] = str(pdf)
        (old / name).write_text(json.dumps(data))
    if patch:
        patch(old)
    undo = before() if before else None
    try:
        return Path(resume.resume_run(old, RunConfig(api_key="", output_dir=tmp / "runs", rebuild_missing_empty=True),
                                      rebuild=True).run_dir)
    finally:
        if undo:
            undo()


def test_an_unchanged_pack_changes_nothing_and_writes_nothing():
    from parameter_extractor import pack_check
    with tempfile.TemporaryDirectory() as tmp:
        run = _full_run("S2", Path(tmp))
        files = {p: p.stat().st_mtime for p in run.rglob("*") if p.is_file()}
        c = pack_check.check_changes(run)
        assert not c.error and c.changed == [] and c.fixed == [] and c.lost == []
        assert {p: p.stat().st_mtime for p in run.rglob("*") if p.is_file()} == files      # nothing written


def test_a_rule_change_shows_the_corrections_it_now_finds():
    """A run made while a rule was off (one temperature for the whole paper left on every row); the user corrected one
    row in review. With the rule on again: that correction is now found by the app, the rows not corrected show as
    changed."""
    from parameter_extractor import corrections as corr
    from parameter_extractor import pack_check
    from parameter_extractor.calculators import label_values as lv
    from test_synthetic_answers import _both, _drop, _edit, _paper_wide

    def rule_off():
        real = lv.replace_uniform_values
        lv.replace_uniform_values = lambda *a, **k: []
        return lambda: setattr(lv, "replace_uniform_values", real)
    plant = lambda d: _edit(d, "experimental_conditions", _both(  # noqa: E731
        _drop("initial_temperature_C"), _drop("sampled_temperature_C"),
        _paper_wide("initial_temperature_C", 50.0, "°C", "heated at three different temperatures of 50, 90 and 120 °C")))
    with tempfile.TemporaryDirectory() as tmp:
        run = _full_run("S2", Path(tmp), plant, rule_off)
        rows = sorted({fid for (fid, col), v in pack_check._cells(run).items() if col == "initial_temperature_C"})
        corr.correct(run, rows[1], "initial_temperature_C", "50.0", "90.0")        # row 2 is 'Gly 90 °C'
        c = pack_check.check_changes(run)
        assert [(x.full_id, x.after) for x in c.fixed] == [(rows[1], "90.0")], c.fixed
        assert any(x.column == "initial_temperature_C" and x.before == "50.0" and x.after == "120.0" for x in c.changed)
        assert c.lost == []
        assert "1 now found by the app" in pack_check.report_text(pack_check.Report(changes=[c]))


def test_planted_mistakes_are_repaired_flagged_or_silent():
    from parameter_extractor import pack_check
    with tempfile.TemporaryDirectory() as tmp:
        run = _full_run("S2", Path(tmp))
        found = {(step, col) for step, col, _n in pack_check.candidates(run)}
        assert ("experimental_conditions", "initial_temperature_C") in found
        assert all(col != "initial_pH" for _s, col in found)              # the same on every row: nothing to plant
        planted = pack_check.plant_mistakes(run, limit=4)
        outcome = {(p.column, p.kind): p.outcome for p in planted}
        assert outcome[("initial_temperature_C", "left_out")] == "repaired"      # from the rows' labels
        assert outcome[("initial_temperature_C", "one_value")] == "repaired"     # replace_uniform_values
        assert outcome[("solid_material_name", "left_out")] == "silent"          # nothing guards it (yet)
        assert all(p.outcome in ("repaired", "flagged", "silent") for p in planted)



def test_chemistry_mistakes_are_planted():
    """The chemistry step's answers (synthetic S1: four salts, one a set; Gly-Gly yields on every row): a compound's
    values left out / given once, and a salt named as another (eder1994's blank cell) -- each rebuilt and judged."""
    from parameter_extractor import pack_check
    with tempfile.TemporaryDirectory() as tmp:
        run = _full_run("S1", Path(tmp))
        found = pack_check._chemistry_mistakes(run)
        kinds = {(m.target.split(" (")[0], m.kind) for m in found}
        assert ("Gly-Gly", "left_out") in kinds and ("Gly-Gly", "one_value") in kinds
        assert any(m.kind == "other_compound" and m.target.startswith("CaCl2") for m in found), kinds
        planted = pack_check.plant_mistakes(run, limit=8)
        swap = next(p for p in planted if p.kind == "other_compound" and p.column.startswith("CaCl2"))
        assert swap.outcome in ("flagged", "silent") and "CaCl2" in swap.detail or "KCl" in swap.detail, swap
        left = next(p for p in planted if p.kind == "left_out" and p.column.startswith("Gly-Gly ("))
        assert left.outcome != "repaired" and "sampled_Gly-Gly_aq_%yield" in left.detail, left
        assert all(p.outcome in ("repaired", "flagged", "silent") for p in planted), \
            [p for p in planted if p.outcome == "failed"]


def test_figure_mistakes_edit_the_saved_figure():
    """A digitized figure's panel: the y axis read wrong (the calibration's second value off) and two series swapped
    (their columns exchanged) -- planted in a copy of the saved figure."""
    from parameter_extractor import pack_check
    with tempfile.TemporaryDirectory() as tmp:
        run = Path(tmp) / "run"
        (run / "figures").mkdir(parents=True)
        fig = {"figure_id": "Fig. 3", "panels": [{"name": "(A)", "y_cal": {"p1": {"px": 0, "py": 100, "value": 0.0},
                                                                          "p2": {"px": 0, "py": 0, "value": 50.0},
                                                                          "log": False}}],
               "series": [{"label": "Gly-Gly", "panel": 0, "y_column": "sampled_Gly-Gly_aq_%yield",
                           "points": [{"px": 1, "py": 50}]},
                          {"label": "DKP", "panel": 0, "y_column": "sampled_cyclo_Gly-Gly_aq_%yield",
                           "points": [{"px": 2, "py": 60}, {"px": 3, "py": 70}]}]}
        (run / "figures" / "fig-3.digitized.json").write_text(json.dumps(fig))
        found = {m.kind: m for m in pack_check._figure_mistakes(run)}
        assert set(found) == {"axis_misread", "series_swapped"} and found["series_swapped"].rows == 3
        copy = Path(tmp) / "copy"
        import shutil
        shutil.copytree(run, copy)
        found["axis_misread"].plant(copy)
        found["series_swapped"].plant(copy)
        planted = json.loads((copy / "figures" / "fig-3.digitized.json").read_text())
        assert planted["panels"][0]["y_cal"]["p2"]["value"] == 100.0               # the span doubled
        assert [s["y_column"] for s in planted["series"]] == ["sampled_cyclo_Gly-Gly_aq_%yield",
                                                              "sampled_Gly-Gly_aq_%yield"]

if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All pack-check tests passed.")
