"""
Kinds of row (row_types.py; the user, 2026-12-14: several kinds of row and of group per data pack, each row's kind in a
`row_type` column after sample_id, set up in the Structure tab with a picture). One kind: the row plan's request is
exactly what it was. Several: every set of the plan names its kind (`rt`) and the rule lists them. No API calls.
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import json
import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from parameter_extractor import packs, row_types  # noqa: E402
from parameter_extractor.stages import structure_planner as planner  # noqa: E402
from parameter_extractor.schemas.structure_plan import StructurePlan  # noqa: E402

TWO = [{"id": "experiment", "name": "sample", "description": "one time point of an experiment, with its results"},
       {"id": "material", "name": "material", "set_word": "material table", "row_word": "material",
        "description": "one material the paper characterises, without results"}]


@contextmanager
def kinds(declared):
    """The active pack with these kinds of row for a while."""
    manifest = packs.current().manifest
    before = manifest.row_types
    manifest.row_types = declared
    try:
        yield
    finally:
        manifest.row_types = before


def test_one_kind_asks_what_it_always_did():
    packs.activate("prebiotic_chemistry")
    types = row_types.of_pack()
    words = packs.current().manifest.units
    assert [(t.name, t.set_word, t.row_word) for t in types] == [(words["sample"], words["set"], words["sample"])]
    assert planner.answer_format() is StructurePlan and planner.type_ids() == ()
    text = planner.prompt_text("PAPER")
    assert "kinds of row" not in text and "`rt`" not in text
    assert '"rt"' not in json.dumps(StructurePlan.model_json_schema(by_alias=True))      # never asked
    for pack in packs.available().values():                               # every built-in pack: one kind
        assert len(row_types.of_pack(pack)) == 1, pack.id


def test_several_kinds_each_set_says_which():
    packs.activate("prebiotic_chemistry")
    with kinds(TWO):
        assert planner.type_ids() == ("experiment", "material")
        text = planner.prompt_text("PAPER")
        assert "2 kinds of row" in text and "`material`: one row is one material (a set is one material table)" \
            in text and "without results" in text
        Plan = planner.answer_format()
        schema = Plan.model_json_schema(by_alias=True)
        typed = schema["$defs"]["PlannedSet"]
        assert typed["properties"]["rt"]["enum"] == ["experiment", "material"] and "rt" in typed["required"]
        plan = Plan.model_validate({"kind": "experimental", "n_rows": 2, "sets": [
            {"set": "Runs", "type": "Independent", "varies": "mineral", "src": "Figure 2", "rt": "experiment",
             "samples": [{"label": "Quartz"}]},
            {"set": "Minerals", "type": "Independent", "varies": "mineral", "src": "Table 1", "rt": "material",
             "samples": [{"label": "Quartz"}]}]})
        assert [s.row_type for s in plan.experiment_sets] == ["experiment", "material"]
        # a saved answer reads back with the plain format too (resume, Open a results folder)
        again = StructurePlan.model_validate(json.loads(plan.model_dump_json(by_alias=True)))
        assert [s.row_type for s in again.experiment_sets] == ["experiment", "material"]
        from parameter_extractor.ingestion.flatten_to_template import build_rows, row_to_template_dict
        from parameter_extractor.schemas.chemistry import ChemistryExtraction
        from parameter_extractor.schemas.methodology import Methodology
        from parameter_extractor.schemas.paper_metadata import PaperMetadata
        from test_flatten import L
        meta, meth = L(PaperMetadata, "metadata"), L(Methodology, "methodology")
        rows = build_rows(meta, plan, meth, ChemistryExtraction(solutes=[]), "001")
        got = [row_to_template_dict(r)["row_type"] for r in rows]
        assert got == ["sample", "material"], got
        assert row_types.name_for("unknown") == "sample" and row_types.name_for("") == "sample"


def test_checks_of_declared_kinds():
    assert row_types.check(TWO) == []
    assert any("description" in p for p in row_types.check([TWO[0], {"id": "m", "name": "material"}]))
    assert any("same id" in p for p in row_types.check([TWO[1], dict(TWO[1], name="other")]))
    assert any("same name" in p for p in row_types.check([TWO[0], dict(TWO[1], name="Sample")]))


def _pump(app, t=0.2):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def test_the_structure_tab_lists_and_draws_the_kinds():
    from PySide6.QtWidgets import QApplication, QLineEdit
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui.structure_page import StructurePage
    pack = packs.activate("prebiotic_chemistry")
    manifest = json.loads((pack.folder / "pack.json").read_text())
    general_set, general_row = QLineEdit("experiment set"), QLineEdit("sample")
    page = StructurePage(manifest, pack, general_set, general_row)
    page.resize(1000, 700)
    page.show()
    _pump(app)
    assert page.types_list.count() == 1 and not page.remove_type_btn.isEnabled()
    one = page.picture.text()
    assert "Each experiment set" in one and "[" not in one                # one kind: nested boxes as before
    saved = dict(manifest)
    page.store(saved)
    assert "row_types" not in saved                                       # nothing to say: the pack as it was
    # the General tab's row word renames the usual kind that was named after it
    general_row.setText("time point")
    assert page.row_word.text() == "time point" and page.type_name.text() == "time point"
    general_row.setText("sample")
    # a second kind
    page.add_type_btn.click()
    assert page.types_list.count() == 2 and page.types_list.currentRow() == 1 and page.remove_type_btn.isEnabled()
    page.type_name.setText("material")
    page.group_word.setText("material table")
    page.row_word.setText("material")
    page.type_description.setPlainText("one material the paper characterises")
    assert general_set.text() == "experiment set" and general_row.text() == "sample"   # the pack's words untouched
    text = page.picture.text()
    assert "[sample]" in text and "[material] (selected)" in text and "Each material table (material)" in text, text
    page.grab()
    first = next(b for b, _t, _x, d, k in page.picture._layout(page.picture.width()) if k == 0 and d == 1)
    page.picture.chosen.emit(page.picture.branch_at(first.center()))      # a click on the first kind's column
    assert page.types_list.currentRow() == 0
    assert page.row_word.text() == "sample" and page.type_name.text() == "sample"
    assert "[sample] (selected)" in page.picture.text()
    saved = dict(manifest)
    page.store(saved)
    assert saved["row_types"] == [{"id": "sample", "name": "sample"},
                                  {"id": "kind_2", "name": "material", "set_word": "material table",
                                   "row_word": "material", "description": "one material the paper characterises"}]
    assert [t.name for t in row_types.from_manifest(saved)] == ["sample", "material"]
    page.types_list.setCurrentRow(1)
    page.remove_type_btn.click()
    assert page.types_list.count() == 1 and page.type_name.text() == "sample"
    page.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All row type tests passed.")
