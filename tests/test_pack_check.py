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
        return Path(resume.resume_run(old, RunConfig(api_key="", output_dir=tmp / "runs"), rebuild=True).run_dir)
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


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All pack-check tests passed.")
