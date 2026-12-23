"""
Flags in tiers and merged entries (flag_review.py): every kind has a tier, only the check tier counts as things to
check, the same flag on several rows is one entry ticked once for all, repeated values in a message shown once.
Offline.

Run with: python tests/test_flag_review.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from parameter_extractor import flag_review, flag_settings  # noqa: E402
from parameter_extractor.validation.plausibility_checks import Flag  # noqa: E402


def test_every_kind_has_a_tier():
    assert set(flag_settings.KIND_TIERS) == set(flag_settings.CATALOGUE), \
        set(flag_settings.CATALOGUE) ^ set(flag_settings.KIND_TIERS)
    assert set(flag_settings.KIND_TIERS.values()) == {t for t, _label in flag_review.TIERS}
    assert flag_settings.kind_tier("rule.mine") == "check"                  # a rule of the user's own


def test_tiers():
    tier = flag_review.tier
    assert tier(Flag("identity_not_quoted", "x")) == "check"
    assert tier(Flag("low_confidence", "x", minor=True)) == "note"          # a 'medium' confidence note
    assert tier(Flag("assumed_default", "x")) == "assumed"
    assert tier(Flag("analysis", "HPLC: 3 settings recorded")) == "note"
    assert tier(Flag("derived_value", "is_last_sample calculated for 3 row(s) by the formula ...")) == "note"
    assert tier(Flag("derived_value", "4 result(s) the paper reports as not detected were written as 0")) == \
        "assumed"
    quiet = flag_settings.Profile("q", "Q", kinds={"identity_not_quoted": {"shown": "note"}})
    assert tier(Flag("identity_not_quoted", "x"), quiet) == "note"          # a profile's 'listed as a note'


def test_the_same_flag_on_several_rows_is_one_entry():
    same = "lowest confidence among this row's measured values is 'medium' -- verify against the paper."
    rows = {f"00100{n}": [Flag("low_confidence", same)] for n in range(1, 6)}
    rows["001009"] = [Flag("out_of_range", "x=500 is outside 0-100%.")]
    paper = [Flag("analysis", "HPLC: 2 settings recorded -- column, detector."), Flag("assumed_default", "25 °C")]
    listed = flag_review.entries(paper, rows)
    assert len(listed) == 4
    merged = next(e for e in listed if e.kind == "low_confidence")
    assert merged.rows == [f"00100{n}" for n in range(1, 6)] and merged.where() == "5 rows"
    assert len(set(merged.keys())) == 5                                      # one checked mark per row, as before
    assert flag_review.counts(listed) == {"check": 2, "assumed": 1, "note": 1}
    assert flag_review.to_check(paper, rows) == 2
    assert flag_review.summary_line(listed) == "2 to check  ·  1 assumed  ·  1 note"


def test_repeated_values_shown_once():
    m = "size has confidence 'medium' in 4 sets: 'A' = '1 nm'; 'B' = '2 nm'; 'A' = '1 nm'; 'B' = '2 nm'."
    assert flag_review.compact(m) == "size has confidence 'medium' in 4 sets: 'A' = '1 nm'; 'B' = '2 nm' (each ×2)."
    assert flag_review.compact("x: 'A' = 1; 'B' = 2; 'A' = 1.") == "x: 'A' = 1 (×2); 'B' = 2."
    assert flag_review.compact("nothing repeated: a; b.") == "nothing repeated: a; b."


def test_a_flag_names_its_column():
    cols = ["full_id", "solvent_name", "initial_Gly_aq_mM", "is_last_sample"]
    assert flag_review.subject(Flag("assumed_default", "solvent_name: the paper says 'water' ..."), cols) == \
        "solvent_name"
    assert flag_review.subject(Flag("derived_value", "is_last_sample calculated for 3 row(s) by the formula "
                                                     "is_last_sample = duration_hr == ..."), cols) == "is_last_sample"
    assert flag_review.subject(Flag("low_confidence", "initial Gly = 0.01 M (set 'a')"), cols) == "initial_Gly_aq_mM"
    assert flag_review.subject(Flag("analysis", "HPLC: 2 settings"), cols) == ""


def test_things_to_check_ticks_a_merged_entry_once():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from types import SimpleNamespace as NS
    from parameter_extractor import corrections as corr
    from parameter_extractor.gui import main_window
    same = "lowest confidence among this row's measured values is 'low' -- verify against the paper."
    with tempfile.TemporaryDirectory() as tmp:
        result = NS(run_dir=Path(tmp), paper_flags=[Flag("analysis", "HPLC: 2 settings recorded")],
                    row_flags={"001001": [Flag("low_confidence", same)], "001002": [Flag("low_confidence", same)]})
        w = main_window.MainWindow()
        w._shown_result = result
        w._fill_flags(result)
        w._update_flags_title()
        tiers = [w.flags_tree.topLevelItem(i).text(0) for i in range(w.flags_tree.topLevelItemCount())]
        assert tiers == ["To check (1)", "Notes (1)"], tiers
        assert w.tabs.tabText(w.tabs.indexOf(w._flags_page)) == "Things to check (1)"
        assert w.flags_summary.text() == "1 to check  ·  1 note"
        entry = next(c for _g, c in w._flag_entries() if w._entry_tier(c) == "check")
        assert entry.text(2) == "2 rows"
        entry.setCheckState(0, Qt.CheckState.Checked)
        assert len(corr.load_checked(Path(tmp))) == 2                       # both rows' flags checked
        assert w.tabs.tabText(w.tabs.indexOf(w._flags_page)) == "Things to check (0 of 1 left)"
        w.flags_tree.setCurrentItem(entry)
        assert "001001, 001002" in w.flag_details.toPlainText()
        entry.setCheckState(0, Qt.CheckState.Unchecked)
        assert not corr.load_checked(Path(tmp))
        w.close()


def test_one_value_marked_on_its_own():
    """A value's own mark wins over its flag's; an entry with a value kept open isn't checked; ticking the entry
    drops the marks that contradict it."""
    from parameter_extractor import corrections as corr
    checked = {"k1", corr.value_mark("k1", "001", "a", False), corr.value_mark("k2", "002", "b", True)}
    assert not corr.value_checked(checked, "k1", "001", "a") and corr.value_checked(checked, "k1", "003", "a")
    assert corr.value_checked(checked, "k2", "002", "b") and not corr.value_checked(checked, "k2", "003", "b")
    assert not corr.entry_checked(checked, ["k1"]) and not corr.entry_checked(checked, ["k2"])
    on = corr.set_entry(checked, ["k1"], True)
    assert corr.entry_checked(on, ["k1"]) and corr.value_checked(on, "k1", "001", "a")
    off = corr.set_entry(checked, ["k2"], False)
    assert not corr.value_checked(off, "k2", "002", "b")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All flag review tests passed.")
