"""
Flag settings and profiles (flag_settings.py, gui/flags_window.py; the user, 2026-12-14: flags edited in a window of
their own, with profiles like the Models window's). The built-in profile changes nothing; a profile's conditions
change what the checks flag; hidden kinds are kept, marked, and listed only on request. No API calls.
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import ast
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from parameter_extractor import flag_settings as fs  # noqa: E402
from parameter_extractor.validation.plausibility_checks import Flag  # noqa: E402


def _raised_kinds() -> set:
    """Every kind the code raises with a literal: Flag('kind', ...) / Flag(kind='kind', ...)."""
    kinds = set()
    for path in (SRC / "parameter_extractor").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) == "Flag":
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    kinds.add(node.args[0].value)
                kinds |= {kw.value.value for kw in node.keywords
                          if kw.arg == "kind" and isinstance(kw.value, ast.Constant)}
    from parameter_extractor.pipeline import MIXING_FLAG_KINDS
    return kinds | set(MIXING_FLAG_KINDS.values()) | {"archive_match", "table_check", "table_not_found"}


def test_every_kind_raised_is_in_the_catalogue():
    missing = _raised_kinds() - set(fs.CATALOGUE)
    assert not missing, f"add these to flag_settings.CATALOGUE (words, group, what raises them): {sorted(missing)}"
    groups = dict(fs.GROUPS)
    assert all(k.group in groups and k.label and k.description for k in fs.CATALOGUE.values())
    assert all(c.kind in fs.CATALOGUE for c in fs.CONDITIONS.values())


def test_the_built_in_profile_changes_nothing():
    from parameter_extractor.calculators import value_checks
    from parameter_extractor.validation import plausibility_checks as pc
    p = fs.use("")
    assert p.built_in and fs.active_id() == fs.BUILT_IN
    # the conditions' built-in values are the constants the checks had
    assert fs.condition("out_of_range.max_aqueous_mM") == pc.MAX_AQUEOUS_MM
    assert fs.condition("repeated_result.min_rows") == value_checks.MIN_ROWS
    assert fs.condition("figure_axis.tolerance") == value_checks.TICK_TOLERANCE
    assert fs.condition("figure_axis.log_tolerance") == value_checks.LOG_TICK_TOLERANCE
    flags = [Flag("low_confidence", "x"), Flag("out_of_range", "y")]
    fs.apply(flags, {})
    assert [f.to_dict() for f in flags] == [{"kind": "low_confidence", "message": "x", "minor": False},
                                            {"kind": "out_of_range", "message": "y", "minor": False}]


def test_a_profile_marks_hides_and_changes_conditions():
    from parameter_extractor.schemas.row_schema import ExtractedRow
    from parameter_extractor.validation.plausibility_checks import check_row
    mine = fs.Profile("mine", "Mine", kinds={"low_confidence": {"shown": "note"}, "value_range": {"shown": "hidden"},
                                             "out_of_range": {"label": "Odd value", "group": "my_odd"}},
                      conditions={"out_of_range.temperature_max": 600.0}, groups={"my_odd": "Odd values"})
    fs.save([fs.cautious(), mine], "mine")
    assert fs.active_id() == "mine" and [p.id for p in fs.profiles()] == ["cautious", "mine"]
    again = fs.get()
    assert again.label("out_of_range") == "Odd value" and again.group("out_of_range") == "my_odd"
    assert list(again.all_groups())[-2:] == ["my_odd", fs.PAPER_GROUP]       # its own groups before Whole paper
    row = ExtractedRow(full_id="1", set_id="1", sample_id="1", set_type="Independent", entry_number=1,
                       paper_title="t", authors=["a"], year_published=2000, journal_published="j",
                       experiment_type="Batch", solution_type="Wet", initial_temperature_C=500.0)
    fs.use("cautious")
    assert any(f.kind == "out_of_range" for f in check_row(row))             # 500 °C: over the built-in 400
    fs.use("mine")
    assert not any(f.kind == "out_of_range" for f in check_row(row))         # under this profile's 600
    flags = [Flag("low_confidence", "a"), Flag("value_range", "b"), Flag("cited_data", "c")]
    rows = {"001": [Flag("value_range", "d")]}
    fs.apply(flags, rows)
    assert [(f.minor, f.hidden) for f in flags] == [(True, None), (False, True), (False, None)]
    assert rows["001"][0].hidden and json.loads(json.dumps(flags[1].to_dict()))["hidden"] is True   # kept, marked
    assert [f.kind for f in fs.visible(flags)] == ["low_confidence", "cited_data"]
    assert len(fs.visible(flags, hidden_too=True)) == 3
    assert fs.is_note(flags[0]) and not fs.is_note(flags[2])
    fs.save([fs.cautious()], fs.BUILT_IN)
    fs.use("")


def _pump(app, t=0.2):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def test_every_kind_is_in_one_section():
    listed = [k for _sid, _title, kinds in fs.SECTIONS for k in kinds]
    assert sorted(listed) == sorted(fs.CATALOGUE), set(listed) ^ set(fs.CATALOGUE)


def test_the_flags_window():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui.flags_window import FlagsWindow, SECTION_ROLE, KIND_ROLE
    fs.save([fs.cautious()], fs.BUILT_IN)
    w = FlagsWindow()
    w.show()
    _pump(app)
    assert w.profile().built_in and not w.delete_btn.isEnabled() and w.read_only_note.isVisible()
    kinds = [w.table.item(r, 0).data(KIND_ROLE) for r in range(w.table.rowCount())]
    assert set(k for k in kinds if k) == set(fs.CATALOGUE)                  # every kind, once
    sections = [w.table.item(r, 0).data(SECTION_ROLE) for r in range(w.table.rowCount())
                if w.table.item(r, 0).data(SECTION_ROLE)]
    assert sections == [sid for sid, _t, _k in fs.SECTIONS]
    # one line per flag (no heading line repeating a one-flag group); its Things to check heading in its own column
    assert len(kinds) == len(fs.CATALOGUE) + len(fs.SECTIONS)
    row = next(r for r in range(w.table.rowCount()) if w.table.item(r, 0).data(KIND_ROLE) == "reused_answer")
    assert w.table.item(row, w.C_GROUP).text() == fs.group_titles()["reuse"]
    row = next(r for r in range(w.table.rowCount()) if w.table.item(r, 0).data(KIND_ROLE) == "out_of_range")
    assert w.table.item(row, w.C_SETTINGS).text().startswith("3 conditions")
    combo = w.table.cellWidget(1, w.C_SHOWN).findChild(type(w.group_combo))
    assert not combo.isEnabled()                                              # the built-in one: read-only
    w.new_btn.click()
    assert w.profile().name == "My flags" and not w.profile().built_in and w.delete_btn.isEnabled()
    w.find_edit.setText("range, not one")
    shown = [r for r in range(w.table.rowCount()) if not w.table.isRowHidden(r)]
    assert [w.table.item(r, 0).data(KIND_ROLE) for r in shown if w.table.item(r, 0).data(KIND_ROLE)] == \
        ["value_range"]
    w.find_edit.clear()
    w._select_kind("value_range")
    row = next(r for r in range(w.table.rowCount()) if w.table.item(r, 0).data(KIND_ROLE) == "value_range")
    box = w.table.cellWidget(row, w.C_SHOWN).findChild(type(w.group_combo))
    box.setCurrentIndex(box.findData("hidden"))
    box.activated.emit(box.currentIndex())
    assert w.profile().shown("value_range") == "hidden"
    row = next(r for r in range(w.table.rowCount()) if w.table.item(r, 0).data(KIND_ROLE) == "value_range")
    assert w.table.item(row, 0).font().italic()                               # a hidden flag: muted italics
    # a section's line sets every flag of it
    g = next(r for r in range(w.table.rowCount()) if w.table.item(r, 0).data(SECTION_ROLE) == "exoplanets")
    box = w.table.cellWidget(g, w.C_SHOWN).findChild(type(w.group_combo))
    box.setCurrentIndex(box.findData("note"))
    box.activated.emit(box.currentIndex())
    assert all(w.profile().shown(k) == "note" for k in ("fit_model", "multimodal", "other_estimates",
                                                         "archive_check", "archive_match"))
    # words, a new group and a condition
    w._select_kind("out_of_range")
    w.label_edit.setText("Odd value")
    w.label_edit.textEdited.emit("Odd value")
    w.new_group_edit.setText("Odd values")
    w.new_group_btn.click()
    assert w.profile().group("out_of_range") in w.profile().groups and w.profile().label("out_of_range") == \
        "Odd value"
    spin = w._condition_widgets["out_of_range.temperature_max"]
    spin.setValue(650.0)
    assert w.profile().conditions == {"out_of_range.temperature_max": 650.0}
    w.grab()
    w.use_btn.click()
    w.save_btn.click()
    assert w.saved
    saved = fs.get()
    assert saved.name == "My flags" and fs.active_id() == saved.id and saved.shown("value_range") == "hidden"
    assert saved.condition("out_of_range.temperature_max") == 650.0
    # Reset this flag / Reset every flag
    w2 = FlagsWindow()
    w2._select_kind("out_of_range")
    w2.reset_kind_btn.click()
    assert "out_of_range" not in w2.profile().kinds and not w2.profile().conditions
    w2.reset_profile_btn.click()
    assert not w2.profile().changed()
    w2.reject()
    fs.save([fs.cautious()], fs.BUILT_IN)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All flag settings tests passed.")
