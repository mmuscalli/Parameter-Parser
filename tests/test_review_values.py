"""The new-variables review with a drafted pack (a MALDI paper): a range with no unit becomes a
range column; a value that doesn't fit its category's type opens as 'Any (as found)', not on an error; suggested
column names stay short; a message box never comes back hidden under the window it blocks. No API calls."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from parameter_extractor.ingestion.new_variables import _categorised, group_new_variables, stored_value  # noqa: E402
from parameter_extractor.registry import concise_column_name  # noqa: E402
from parameter_extractor.schemas.variables import NewVariable  # noqa: E402


def _param(name, text, category="spectrum_quality"):
    return _categorised(NewVariable(kind="parameter", name=name, alias_name=name,
                                    proposed_column=concise_column_name(name), value_text=text,
                                    origin="methodology", row_ids=["001001001"]), category)


def test_a_range_without_a_unit():
    v = _param("signal resolution m/Δm", "220-280")
    assert v.proposed_column == "signal_resolution_range"
    assert stored_value(v, v.proposed_column, "number") == ("220:280", "")
    with_unit = _param("reaction time", "10-200 s", "")
    assert with_unit.proposed_column.endswith("_range_hr")                    # as before: converted to its unit
    single = _param("mass", "343.2")
    assert "range" not in single.proposed_column


def test_concise_names():
    assert concise_column_name("mass difference of modified nucleotide X (found)") == \
        "mass_difference_modified_nucleotide_found"
    assert concise_column_name("signal resolution m/Δm") == "signal_resolution"
    assert concise_column_name("time of flight in the linear mode with delayed extraction").count("_") <= 4
    assert concise_column_name("pH") == "ph" and concise_column_name("Δ") == concise_column_name("Δ")


def test_the_review_opens_without_errors():
    from parameter_extractor.gui.variable_review import VariableReviewDialog
    from parameter_extractor.registry import VariableRegistry
    groups = group_new_variables([_param("mass accuracy", "better than ±2 mass units (deviation <0.05%)"),
                                  _param("signal resolution m/Δm", "220-280")])
    d = VariableReviewDialog(groups, [], VariableRegistry(None))
    rows = {g.name: r for r, g in enumerate(d.groups)}
    assert d.value_type(rows["mass accuracy"]) == "any"                     # its text doesn't fit 'number'
    assert d.problems() == [], d.problems()                                  # nothing refused by default


def test_remember_all_at_once():
    """One box ticks or unticks Remember for every variable (the heading too), skips assumed values, shows a mixed
    state, and is the next review's default."""
    from PySide6.QtCore import Qt
    from parameter_extractor.gui.variable_review import REMEMBER_COL, VariableReviewDialog
    from parameter_extractor.ingestion.new_variables import VariableGroup
    from parameter_extractor.registry import VariableRegistry
    assumed = VariableGroup(kind="assumed_value", name="initial_temperature_C", alias_name="t @ s",
                            proposed_column="initial_temperature_C",
                            values=[NewVariable(kind="assumed_value", name="initial_temperature_C", value=130,
                                                set_label="s", origin="methodology (assumed)")])
    groups = group_new_variables([_param("mass accuracy", "2"), _param("signal resolution m/Δm", "250")]) + [assumed]
    d = VariableReviewDialog(groups, [], VariableRegistry(None))
    plain = [b for b, g in zip(d.remember_boxes, d.groups) if g.kind != "assumed_value"]
    held = [b for b, g in zip(d.remember_boxes, d.groups) if g.kind == "assumed_value"]
    assert all(b.isChecked() for b in plain) and d.remember_all.checkState() == Qt.CheckState.Checked
    d.remember_all.click()                                                   # untick all
    assert not any(b.isChecked() for b in plain) and d.remember_all.checkState() == Qt.CheckState.Unchecked
    plain[0].setChecked(True)
    assert d.remember_all.checkState() == Qt.CheckState.PartiallyChecked
    d.remember_all.click()                                                   # mixed -> all
    assert all(b.isChecked() for b in plain)
    d.table.horizontalHeader().sectionClicked.emit(REMEMBER_COL)            # the heading toggles too
    assert not any(b.isChecked() for b in plain) and not any(b.isChecked() for b in held)
    d._accept_suggestions()
    assert not any(x.remember for x in d.decisions())
    d2 = VariableReviewDialog(groups, [], VariableRegistry(None))           # the choice carries over
    assert not any(b.isChecked() for b in d2.remember_boxes)
    d2.set_remember_all(True)
    d3 = VariableReviewDialog(groups, [], VariableRegistry(None))
    assert all(b.isChecked() for b, g in zip(d3.remember_boxes, d3.groups) if g.kind != "assumed_value")
    assert not any(b.isChecked() for b, g in zip(d3.remember_boxes, d3.groups) if g.kind == "assumed_value")


def test_a_buried_message_box_comes_back_on_top():
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialog, QMessageBox
    from parameter_extractor.gui.widgets import install_modal_raiser, raise_modal_window
    install_modal_raiser(app)
    install_modal_raiser(app)                                                 # once
    seen = []
    owner = QDialog()
    owner.show()

    def check():
        box = QApplication.activeModalWidget()
        seen.append(isinstance(box, QMessageBox))
        owner.raise_()                                                       # as if restacked under it
        raise_modal_window()
        seen.append(QApplication.activeModalWidget() is box and box.isVisible())
        box.accept()
    QTimer.singleShot(50, check)
    QMessageBox.warning(owner, "Check the columns", "a problem")
    end = time.time() + 2
    while time.time() < end and len(seen) < 2:
        app.processEvents()
    assert seen == [True, True]


def _repeat(name, text, rows=("001001001",), value=None, unit=None):
    from parameter_extractor.ingestion.new_variables import VariableGroup
    v = NewVariable(kind="parameter", name=name, alias_name=name, proposed_column=concise_column_name(name),
                    value_text=text, value=value, unit=unit, origin="methodology", row_ids=list(rows))
    return VariableGroup(kind="parameter", name=name, alias_name=name, proposed_column=v.proposed_column, values=[v])


def test_a_suggestion_a_step_already_wrote():
    """2026-12-14 (the topic-module test run): the general conditions step offered values a module had written --
    marked as repeats (suggested Don't add), in the column's unit, with a word of the name in the column's."""
    from parameter_extractor.ingestion.new_variables import repeated_column
    records = {"001001001": {"delta13C_permil": 8.0, "triplet_energy_kJ_mol": 274.052, "redox_potential_V": -1.5,
                             "replicates": 8.0, "full_id": "001001001"},
               "001001002": {"delta13C_permil": 38.0}}
    assert repeated_column(_repeat("Ribose δ13C", "+8 ‰"), records) == "delta13C_permil"
    assert repeated_column(_repeat("Ribose δ13C", "+38 ± 2 ‰", rows=("001001001", "001001002")),
                           records) == "delta13C_permil"                 # on one of its rows
    assert repeated_column(_repeat("TXO triplet energy", "65.5 kcal/mol"), records) == "triplet_energy_kJ_mol"
    assert repeated_column(_repeat("Ar-TT+ reduction potential", "≈ −1.5 V vs SCE"), records) == "redox_potential_V"
    assert repeated_column(_repeat("PTH potential", None, value=-1500, unit="mV"), records) == "redox_potential_V"
    assert repeated_column(_repeat("stirring time", "8 h"), records) == ""          # 8, but no shared word
    assert repeated_column(_repeat("Ribose δ13C", "+9 ‰"), records) == ""           # another value
    assert repeated_column(_repeat("Ribose δ13C", "+8 ‰", rows=("001001009",)), records) == ""   # not its rows
    assert repeated_column(_repeat("aryl triplet energy", "60-66 kcal/mol"), records) == ""      # a range
    assert repeated_column(_repeat("Ribose δ13C", "not detected"), records) == ""


def test_repeats_listed_last_and_similar_columns_first():
    """What the dataset already holds goes to the end, muted, under its own header, Don't add;
    an Existing column's list starts with the similar columns, a separator, then the rest."""
    from parameter_extractor.gui.variable_review import VariableReviewDialog
    from parameter_extractor.registry import VariableRegistry
    registry = VariableRegistry(None)
    held = next(c for c in registry.known_columns() if "temperature" in c)  # a column of the app's pack
    repeat = _repeat("Ribose δ13C", "+8 ‰")
    repeat.duplicate_of, repeat.duplicate_why = held, "the same values on its rows"
    fresh = _repeat("stirring speed", "300 rpm")
    assert "stirring_agitation" in registry.known_columns()                 # the general lab column
    dlg = VariableReviewDialog([repeat, fresh], [], registry)
    assert dlg.groups == [fresh, repeat]                                   # the repeat last
    from parameter_extractor.gui.variable_review import SIMILAR_COL
    header = dlg.category_headers()[-1]
    assert header.startswith("Already in the dataset  (1)") and "Don't add" in header
    item = dlg.table.item(dlg._table_row[1], 0)
    assert item.font().italic() and f"already in {held} (the same values" in dlg.table.item(
        dlg._table_row[1], SIMILAR_COL).text()
    dlg._accept_suggestions()
    assert [d.action for d in dlg.decisions()] == ["new_column", "ignore"]
    box = dlg.column_boxes[0]
    top = dlg.similar_columns[0]
    assert top and top[0] == "stirring_agitation", top
    assert [box.itemText(i) for i in range(len(top))] == top and box.itemText(len(top)) == ""   # the separator
    assert box.count() == len(set(dlg._columns) | set(top)) + 1             # every column once, + the separator
    dlg.set_action(0, "ignore"); box.setCurrentText("stirring_speed")
    dlg.set_action(0, "existing_column")                                    # picks the likeliest existing column
    assert box.currentText() == "stirring_agitation"
    assert dlg.column_boxes[1].itemText(0) == held             # the column that already holds it
    dlg.reject()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All review-value tests passed.")
