"""Growing a data pack from what a run found, and drafting from many papers (the user, 2026-11-29: drafted packs lose a
third of the values by having no column for them). A queue's values without a column, one line per quantity over its
papers; remembered (a rebuild then writes them) or added to the pack; the design request reading many surveys merged.
No API calls."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from parameter_extractor import pack_growth, packs  # noqa: E402
from parameter_extractor.pack_editing import PackDraft  # noqa: E402
from parameter_extractor.registry import VariableRegistry, default_registry_path  # noqa: E402


def _value(kind, name, alias, column, **kw):
    return dict(kind=kind, name=name, alias_name=alias, proposed_column=column, origin=kw.pop("origin", "methodology"),
                row_ids=kw.pop("rows", ["001001001"]), **kw)


def _queue(root: Path, pack_id: str) -> Path:
    """A finished queue of two papers that left values out."""
    queue = root / "queue_20261129-120000"
    queue.mkdir(parents=True)
    papers = {"001": ("Smith2001", [
        _value("parameter", "stirring rate", "stirring rate", "stirring_rate_rpm", value=300.0, unit="rpm",
               rows=["001001001", "001001002"], quote="stirred at 300 rpm"),
        _value("parameter", "quench temperature", "quench temperature", "quench_temperature_C", value_text="0 °C"),
        _value("species", "Gly", "sampled Gly % recovered", "sampled_Gly_aq_%recovered", value=30.1, unit="%",
               role="sampled", origin="chemistry"),
        _value("parameter", "BET instrument", "BET instrument", "analysis_BET_instrument", value_text="Nova 2200e",
               origin="analysis"),
        _value("assumed_value", "pressure", "pressure", "initial_pressure_bar", value=1.0)]),
        "002": ("Jones2005", [
            _value("parameter", "stirring speed", "stirring speed", "stirring_rate_rpm", value=500.0, unit="rpm",
                   quote="at 500 rpm"),
            _value("species", "Gly", "sampled Gly % recovered", "sampled_Gly_aq_%recovered", value=77.0, unit="%",
                   role="sampled", origin="chemistry"),
            _value("parameter", "BET instrument", "BET instrument", "analysis_BET_instrument",
                   value_text="ASAP 2010", origin="analysis")])}
    (queue / "queue.json").write_text(json.dumps({"papers": [{"prefix": p, "item": f"{n}.pdf", "label": ""}
                                                             for p, (n, _) in papers.items()]}))
    for prefix, (name, left_out) in papers.items():
        run = queue / f"{name}_20261129-120000"
        run.mkdir()
        (run / "run_config.json").write_text(json.dumps({"item": f"{name}.pdf",
                                                         "config": {"paper_prefix": prefix, "pack": pack_id}}))
        (run / "new_variables.json").write_text(json.dumps({"left_out": left_out, "decisions": []}))
    return queue


def _pack(pack_id="grow_test") -> packs.Pack:
    if pack_id in packs.available():
        return packs.available()[pack_id]
    return packs.create_pack(pack_id, "Grow test", "A pack to grow", source=packs.available()["prebiotic_chemistry"])


def test_what_a_queue_found_without_a_column():
    pack = _pack()
    with tempfile.TemporaryDirectory() as tmp:
        queue = _queue(Path(tmp), pack.id)
        assert pack_growth.pack_of(queue) == pack.id
        found = pack_growth.found_without_column(queue)
        by = {q.column: q for q in found}
        assert "initial_pressure_bar" not in by                               # an assumed value: never offered
        stir, speed = [q for q in found if q.column == "stirring_rate_rpm"]     # a line a name
        assert {stir.name, speed.name} == {"stirring rate", "stirring speed"}
        stir, speed = sorted((stir, speed), key=lambda q: q.name)
        assert stir.papers == ["Smith2001"] and stir.rows == 2 and stir.same_column == ["stirring speed"]
        assert speed.papers == ["Jones2005"] and speed.column_papers == stir.column_papers == 2
        assert stir.examples() == ["300 rpm (Smith2001)"] and stir.numeric
        assert by["quench_temperature_C"].examples() == ["0 °C (Smith2001)"]   # as printed: no doubled unit
        assert found[0].column in ("stirring_rate_rpm", "sampled_Gly_aq_%recovered", "analysis_BET_instrument")
        assert [len(q.papers) for q in found] == sorted((len(q.papers) for q in found), reverse=True)
        assert not pack_growth.can_add(by["analysis_BET_instrument"]) and pack_growth.can_add(stir)


def test_remembered_and_added_to_the_pack():
    pack = _pack()
    with tempfile.TemporaryDirectory() as tmp:
        queue = _queue(Path(tmp), pack.id)
        found = {q.name: q for q in pack_growth.found_without_column(queue)}
        chosen = [found["stirring rate"], found["stirring speed"], found["Gly"], found["BET instrument"]]
        assert len(pack_growth.suggestions(chosen[:2], pack.folder)) == 1     # one column for two names
        done, problems = pack_growth.add_to_pack(chosen, pack.folder)
        assert not [p for p in problems if p.level == "error"], problems
        draft = PackDraft.load(pack.folder)
        params = {p["column"]: p for spec in draft.stages.values() for p in spec.get("parameters", [])}
        assert "stirring_rate_rpm" in params and params["stirring_rate_rpm"].get("unit") == "rpm"
        assert "300 rpm" in params["stirring_rate_rpm"]["description"]
        assert "sampled_Gly_aq_%recovered" in draft.columns                   # a compound's own column
        assert "analysis_BET_instrument" not in params                        # the analysis vocabulary keeps it
        pack_growth.remember(chosen, pack.id)
        reg = VariableRegistry(default_registry_path(), pack.id)
        assert reg.alias_for("parameter", "stirring rate") == "stirring_rate_rpm"
        assert reg.alias_for("parameter", "stirring speed") == "stirring_rate_rpm"      # both were ticked
        assert reg.alias_for("species", "sampled Gly % recovered") == "sampled_Gly_aq_%recovered"
        left = {q.column for q in pack_growth.found_without_column(queue)}
        assert left == {"quench_temperature_C"}                                # learnt: not offered again


def test_a_name_not_ticked_is_not_remembered():
    """Two quantities proposed for one column (2026-12-01: 'pH drop upon rehydration cycles' -> cycle_number)."""
    with tempfile.TemporaryDirectory() as tmp:
        queue = _queue(Path(tmp), "prebiotic_chemistry")
        for name, v in (("Smith2001", _value("parameter", "pH drop upon  cycles", "pH drop upon  cycles",
                                             "cycle_number_x", value_text="2 pH units")),
                        ("Jones2005", _value("parameter", "number of cycles", "number of cycles", "cycle_number_x",
                                             value_text="2")),
                        ("Jones2005", _value("parameter", "Number of cycles", "Number of cycles", "cycle_number_x",
                                             value_text="3"))):
            path = next(queue.glob(name + "_*")) / "new_variables.json"
            saved = json.loads(path.read_text())
            saved["left_out"].append(v)
            path.write_text(json.dumps(saved))
        same = {q.name: q for q in pack_growth.found_without_column(queue) if q.column == "cycle_number_x"}
        assert len(same) == 2 and same["number of cycles"].rows == 2          # upper / lower case: one name
        registry_path = Path(tmp) / "registry.json"
        pack_growth.remember([same["number of cycles"]], "prebiotic_chemistry", registry_path)
        reg = VariableRegistry(registry_path, "prebiotic_chemistry")
        assert reg.alias_for("parameter", "number of cycles") == "cycle_number_x"
        assert reg.alias_for("parameter", "pH drop upon cycles") is None
        left = {q.name for q in pack_growth.found_without_column(queue, registry_path)}
        assert "pH drop upon  cycles" in left and "number of cycles" not in left


def test_drafting_from_many_papers_reads_them_merged():
    from parameter_extractor import pack_drafting as d
    from parameter_extractor.pack_drafting import PaperSurvey, SurveyVariable, SurveyedPaper

    def paper(n, extra=()):
        vs = [SurveyVariable(name="reaction temperature", column="reaction_temperature", unit="°C", kind="number",
                             role="condition", description="Temperature of the reaction.", level="set",
                             uncertainty=False, where="table", example=f"{60 + n} °C")]
        vs += [SurveyVariable(name=x, column=x, unit="", kind="text", role="condition", description=x, level="row",
                              uncertainty=False, where="text", example="yes") for x in extra]
        return SurveyedPaper(item=f"P{n}.pdf", name=f"P{n}", survey=PaperSurvey(
            field="peptides", row_unit="a time point", set_unit="a condition", variables=vs, compounds=[], notes=""))
    few = [paper(n) for n in range(3)]
    assert d._survey_digest(few).startswith("PAPER 1 (P0)")                   # as before (requests unchanged)
    many = [paper(n, ["vessel_material"] if n < 4 else []) for n in range(12)]
    digest = d._survey_digest(many)
    assert digest.startswith("12 PAPERS") and digest.count('"column": "reaction_temperature"') == 1
    line = next(l for l in digest.splitlines() if '"reaction_temperature"' in l)
    assert json.loads(line)["papers"] == 12 and len(json.loads(line)["examples"]) == 3
    assert json.loads(next(l for l in digest.splitlines() if '"vessel_material"' in l))["papers"] == 4
    assert digest.index("reaction_temperature") < digest.index("vessel_material")      # most reported first
    # the design request: from sample papers exactly as before; from many, every variable kept (2026-11-30)
    from unittest.mock import patch
    from parameter_extractor import api_client
    from parameter_extractor.config.run_config import RunConfig
    seen = []

    def call(ctx, **kw):
        seen.append(kw["user_content"])
        raise RuntimeError("stop")
    with tempfile.TemporaryDirectory() as tmp, patch.object(api_client, "call_structured", call):
        for papers in (few, many):
            try:
                d.synthesize(papers, RunConfig(api_key="x", output_dir=Path(tmp)), Path(tmp), "peptides", "")
            except RuntimeError:
                pass
    assert d.SINGLE_PAPER_RULE in seen[0] and d.SINGLE_PAPER_RULE_BATCH not in seen[0] and "{{" not in seen[0]
    assert d.SINGLE_PAPER_RULE_BATCH in seen[1] and d.SINGLE_PAPER_RULE not in seen[1] and "{{" not in seen[1]
    low, high = d.draft_cost(40, 2)
    assert 0 < low < high < 1.5 and d.draft_cost(5, 1)[1] < high


def test_the_windows():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from parameter_extractor.gui.pack_growth import ADD, WRITE, GrowDialog
    from parameter_extractor.gui.pack_windows import NewPackDialog
    app = QApplication.instance() or QApplication([])  # noqa: F841
    with tempfile.TemporaryDirectory() as tmp:
        pack = _pack("grow_window")
        queue = _queue(Path(tmp), pack.id)
        found = pack_growth.found_without_column(queue)
        w = GrowDialog(queue, found, pack)
        rows = {q.column: r for r, q in enumerate(found)}
        names = {q.name: r for r, q in enumerate(found)}
        gly, stir, quench = rows["sampled_Gly_aq_%recovered"], names["stirring rate"], rows["quench_temperature_C"]
        assert w.table.item(gly, WRITE).checkState() == Qt.CheckState.Checked              # 2 papers: ticked
        assert w.table.item(gly, ADD).checkState() == Qt.CheckState.Checked
        for r in (stir, names["stirring speed"]):                # one column under two names: shown, not ticked
            assert not w.table.isRowHidden(r) and w.table.item(r, WRITE).checkState() == Qt.CheckState.Unchecked
        assert "stirring speed" in w.table.item(stir, 2).toolTip()
        w.table.item(stir, ADD).setCheckState(Qt.CheckState.Checked)
        assert w.table.item(quench, WRITE).checkState() == Qt.CheckState.Unchecked and w.table.isRowHidden(quench)
        w.singles_box.setChecked(True)
        assert not w.table.isRowHidden(quench)
        w.table.item(quench, ADD).setCheckState(Qt.CheckState.Checked)                     # adding writes too
        assert w.table.item(quench, WRITE).checkState() == Qt.CheckState.Checked
        assert not w.table.item(rows["analysis_BET_instrument"], ADD).flags() & Qt.ItemFlag.ItemIsEnabled
        write, add = w.chosen()
        assert {q.column for q in add} == {"stirring_rate_rpm", "sampled_Gly_aq_%recovered", "quench_temperature_C"}
        builtin = GrowDialog(queue, found, packs.available()["prebiotic_chemistry"])         # the app's own: write only
        assert not builtin.table.item(stir, ADD).flags() & Qt.ItemFlag.ItemIsEnabled
        n = NewPackDialog(config=lambda: None, papers_to_run=lambda: [Path(tmp) / "a.pdf", Path(tmp) / "b.pdf"])
        n._add_papers_to_run()
        assert n.papers.count() == 2 and "2 paper(s)" in n.cost_label.text() and "large pack" not in n.cost_label.text()


def test_menu_and_queue_link():
    src = (ROOT / "src/parameter_extractor/gui/main_window.py").read_text()
    assert "Grow a data pack from a run…" in src and "href='grow'" in src and "papers_to_run=self.papers.items" in src


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All pack-growth tests passed.")
