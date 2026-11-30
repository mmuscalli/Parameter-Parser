"""The guided New data pack window (the user, 2026-11-30): papers -> where to start (surveys + advice) -> the dataset's
columns (keep / rename, row words) -> ready. Surveys and the design request are stood in for; no API calls."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from parameter_extractor import pack_drafting, pack_start, packs  # noqa: E402
from parameter_extractor.config.run_config import RunConfig  # noqa: E402
from parameter_extractor.pack_drafting import PaperSurvey, SurveyVariable, SurveyedPaper  # noqa: E402
from parameter_extractor.pack_editing import PackDraft  # noqa: E402


def _var(column, unit="", kind="number", role="condition", example=""):
    return SurveyVariable(name=column.replace("_", " "), column=column, unit=unit, kind=kind, role=role,
                          description=column, level="set", uncertainty=False, where="table", example=example)


def _papers(field_vars, n=4):
    """n papers: each reports the field's variables (so they're common) and one of its own."""
    return [SurveyedPaper(item=f"P{i}.pdf", name=f"P{i}", survey=PaperSurvey(
        field="f", row_unit="one time point", set_unit="one condition", compounds=[], notes="",
        variables=list(field_vars) + [_var(f"own_quantity_{i}")])) for i in range(n)]


PREBIOTIC = [_var("reaction_temperature", "°C", example="80 °C"), _var("pH", "", example="7"),
             _var("reaction_time", "h"), _var("glycine_concentration", "mM"), _var("peptide_yield", "%"),
             _var("rate_constant", "h-1")]
IMPACTS = [_var("impact_velocity", "km/s", example="5 km/s"), _var("crater_diameter", "µm"),
           _var("projectile_material", kind="text"), _var("peak_shock_pressure", "GPa"), _var("target_porosity", "%"),
           _var("capture_efficiency", "%")]


def test_advice_from_surveys():
    near = pack_start.advise(_papers(PREBIOTIC))
    assert near.choice == "use" and near.pack_id == "prebiotic_chemistry" and near.best >= pack_start.COVERS_WELL
    far = pack_start.advise(_papers(IMPACTS))
    assert far.choice == "draft" and far.best < pack_start.COVERS_WELL and "Draft" in far.reason
    assert far.papers == 4 and far.quantities == len(IMPACTS) + 4 and far.row_unit == "one time point"
    assert pack_start.most_reported(_papers(IMPACTS), 2)[0][1] == 4


def _drafted(pack_id="cells_drafted"):
    """What draft_pack returns, on a pack made from the template (its example step: 6 parameters)."""
    pack = packs.create_pack(pack_id, "Cells drafted", "")
    draft = PackDraft.load(pack.folder)
    columns = [e["column"] for spec in draft.stages.values() for e in spec.get("parameters", [])]
    by_column = {c: SimpleNamespace(column=c, papers=3) for c in columns}
    proposal = SimpleNamespace(row_rules=["One row is one time point.", "A set is one condition."], stages=[],
                               set_word="condition", sample_word="time point")
    return SimpleNamespace(pack=pack, proposal=proposal, papers=_papers(PREBIOTIC), by_column=by_column,
                           cost_usd=0.21, problems=[], compound_lines=[]), columns


def test_review_as_a_dataset():
    result, columns = _drafted("review_test")
    items = pack_start.review_items(result)
    assert [i.column for i in items] == columns and all(i.papers == 3 for i in items)
    keep = {c: c != "pressure_bar" for c in columns}
    done = pack_start.apply_review(result.pack.folder, keep, {"temperature_C": "initial_temperature_C"},
                                   "condition", "time point")
    draft = PackDraft.load(result.pack.folder)
    now = [e["column"] for spec in draft.stages.values() for e in spec.get("parameters", [])]
    assert "pressure_bar" not in now and "initial_temperature_C" in now and "temperature_C" not in now
    assert "pressure_bar" not in draft.columns and "initial_temperature_C" in draft.columns
    assert draft.manifest["units"]["set"] == "condition" and any("pressure_bar" in d for d in done)
    try:
        pack_start.apply_review(result.pack.folder, {}, {"pH": "bad name!"})
        raise AssertionError("a bad column name is refused")
    except ValueError:
        pass
    packs.delete_pack("review_test")


def _pump(cond, seconds=10):
    end = time.time() + seconds
    while time.time() < end and not cond():
        app.processEvents()
        time.sleep(0.02)
    assert cond()


def test_the_guided_window():
    from parameter_extractor.gui.pack_assistant import COLUMNS, KEEP, READY, START, NewPackAssistant
    with tempfile.TemporaryDirectory() as tmp:
        calls = {}

        def survey(items, config, label, description="", passes=2, on_progress=None, cancel_event=None, **kw):
            calls["survey"] = (len(items), label, passes)
            return _papers(IMPACTS), Path(tmp)

        def draft(items, pack_id, label, description, config, surveys=None, work_dir=None, **kw):
            calls["design"] = (pack_id, len(surveys or []), work_dir)
            return _drafted(pack_id)[0]
        config = lambda: RunConfig(api_key="x", output_dir=Path(tmp))   # noqa: E731
        with patch.object(pack_drafting, "survey_papers", survey), patch.object(pack_drafting, "draft_pack", draft):
            w = NewPackAssistant(config=config, papers_to_run=lambda: [Path(tmp) / "a.pdf", Path(tmp) / "b.pdf"])
            w.show()
            w._next()
            assert w.error.text() and w.pages.currentIndex() == 0              # no name yet
            w.label_edit.setText("Impact organics")
            assert w.id_edit.text() == "impact_organics"
            w._next()
            assert "Add a few papers" in w.error.text()                         # no papers yet
            w._add_papers_to_run()
            assert w.papers.count() == 2 and "2 paper(s)" in w.cost_label.text()
            w._next()                                                          # survey
            _pump(lambda: w.pages.currentIndex() == START)
            assert calls["survey"] == (2, "Impact organics", 2)
            assert "Draft" in w.advice_label.text() and w.draft_btn.isChecked()
            assert "(recommended)" in w.draft_btn.text() and "impact velocity" in w.summary.text()
            w._next()                                                          # design
            _pump(lambda: w.pages.currentIndex() == COLUMNS)
            assert calls["design"][:2] == ("impact_organics", 4) and calls["design"][2] == Path(tmp)
            assert w.table.rowCount() == 6 and "shared parts" in w.modules_note.text()
            w.table.item(1, KEEP).setCheckState(Qt.CheckState.Unchecked)       # pressure_bar
            w.set_edit.setText("shot")
            w._next()                                                          # save the review
            assert w.pages.currentIndex() == READY and "columns of its own" in w.ready_label.text()
            w._next()
            assert w.result() == w.DialogCode.Accepted and w.use_pack == "impact_organics" and not w.open_editor
            draft_now = PackDraft.load(packs.available()["impact_organics"].folder)
            assert "pressure_bar" not in draft_now.columns and draft_now.manifest["units"]["set"] == "shot"

            # papers near the prebiotic pack: the advice is to use it as it is; no pack is made
            w2 = NewPackAssistant(config=config, papers_to_run=lambda: [Path(tmp) / "a.pdf"])
            w2.label_edit.setText("Peptides again")
            w2._add_papers_to_run()
            with patch.object(pack_drafting, "survey_papers", lambda *a, **k: (_papers(PREBIOTIC), Path(tmp))):
                w2._next()
                _pump(lambda: w2.pages.currentIndex() == START)
            assert w2.use_btn.isChecked() and "(recommended)" in w2.use_btn.text()
            w2._next()
            assert w2.pages.currentIndex() == READY and w2.created is None
            w2._next()
            assert w2.use_pack == "prebiotic_chemistry" and "peptides_again" not in packs.available()

            # no papers: a copy, from Advanced
            w3 = NewPackAssistant(config=config)
            w3.label_edit.setText("Copy of exoplanets")
            w3._skip_survey()
            assert w3.pages.currentIndex() == START and w3.copy_btn.isChecked() and not w3.draft_btn.isVisible()
            w3.copy_combo.setCurrentIndex(w3.copy_combo.findData("exoplanets"))
            w3._next()
            assert w3.created is not None and w3.editor_box.isChecked()
            w3._next()
            assert w3.open_editor and w3.use_pack == "copy_of_exoplanets"
        for pid in ("impact_organics", "copy_of_exoplanets"):
            packs.delete_pack(pid)


def test_the_menu_opens_it():
    src = (ROOT / "src/parameter_extractor/gui/main_window.py").read_text()
    assert "NewPackAssistant" in src and "return self._new_pack_guided()" in src


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All guided New data pack tests passed.")
