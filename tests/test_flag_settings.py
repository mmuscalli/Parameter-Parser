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


def test_every_kind_says_how_it_is_checked():
    assert set(fs.HOW) == set(fs.CATALOGUE), set(fs.HOW) ^ set(fs.CATALOGUE)
    assert all(len(h) == 3 and all(h) for h in fs.HOW.values())
    # a kind with conditions names them in its test, with their built-in values
    assert "400" in fs.HOW["out_of_range"][2] and "Smallest set checked" in fs.HOW["set_gap"][2]


def _table():
    from parameter_extractor import flag_rules as fr
    obs = []
    for fid, sid, t, yld, gly, src in [("1", "s1", 25.0, 40.0, 10.0, "Table 1"), ("2", "s1", 25.0, 120.0, 10.0,
                                                                                  "Fig. 2"),
                                       ("3", "s1", 500.0, 30.0, None, "Table 1"), ("4", "s1", 25.0, None, 10.0,
                                                                                    "Table 1")]:
        obs += [{"full_id": fid, "set_id": sid, "column": "set_type", "value": "Kinetic"},
                {"full_id": fid, "set_id": sid, "column": "initial_temperature_C", "value": t, "source": src,
                 "confidence": "high" if fid != "3" else "medium"}]
        if yld is not None:
            obs.append({"full_id": fid, "set_id": sid, "column": "sampled_Gly-Gly_aq_%yield", "value": str(yld),
                        "origin": "calculated" if fid == "2" else "chemistry", "source": src})
        if gly is not None:
            obs.append({"full_id": fid, "set_id": sid, "column": "initial_Gly_aq_mM", "value": gly, "source": src})
    return fr.Table.from_observations(obs, "p")


def test_rules_of_every_type():
    from parameter_extractor import flag_rules as fr
    t = _table()
    rule = lambda kind, **kw: dict(fr.blank(kind), id="r", name="R", **kw)
    found = lambda r: sorted(f for f, _w, _c in fr.check(r, t))
    assert found(rule("range", columns="*_temperature_C", low=-20.0, high=400.0)) == ["3"]
    assert found(rule("range", columns="sampled_*_%yield", high=100.0)) == ["2"]
    assert found(rule("compare", columns="sampled_Gly-Gly_aq_%yield", op=">", other="initial_Gly_aq_mM")) == \
        ["1", "2"]
    assert found(rule("compare", columns="initial_temperature_C", op="=", other="25", tolerance=1.0)) == \
        ["1", "2", "4"]
    assert found(rule("requires", columns="sampled_*", other="initial_*_mM")) == ["3"]
    assert found(rule("text", columns="set_type", words="kin")) == ["1", "2", "3", "4"]
    assert found(rule("text", columns="set_type", words="^Kin", regex=True)) == ["1", "2", "3", "4"]
    assert found(rule("source", columns="*", source="figure")) == ["2"]
    assert found(rule("source", columns="*", source="calculated")) == ["2"]
    assert found(rule("source", columns="*", source="below_high")) == ["3"]
    assert found(rule("set", columns="initial_Gly_aq_mM", set_check="gap", min_rows=3)) == ["3"]
    assert found(rule("set", columns="initial_temperature_C", set_check="differs")) == ["1", "2", "3", "4"]
    assert found(rule("set", columns="initial_temperature_C", set_check="same")) == []
    assert found(rule("formula", expression="initial_temperature_C == series_max(initial_temperature_C)")) == ["3"]
    # what stops a rule, in words; such a rule raises nothing
    assert fr.problem(rule("range", columns="x")) and fr.problem(rule("formula", expression="open('x')"))
    assert fr.problem(rule("text", columns="x", words="(", regex=True))
    assert fr.flags([rule("range", columns="")], t) == {}
    assert fr.flags([dict(rule("range", columns="*_temperature_C", high=400.0), enabled=False)], t) == {}
    # flags on the rows, of the rule's own kind, with its name and note
    out = fr.flags([rule("range", columns="*_temperature_C", high=400.0, advice="Check the units.")], t)
    assert list(out) == ["3"] and out["3"][0].kind == "rule.r"
    assert out["3"][0].message == "R: initial_temperature_C = 500, above 400. Check the units."
    assert "is above 400" in fr.describe(rule("range", columns="x", high=400.0))
    # a rule like one of the app's own kinds
    like = fr.like("set_gap", "Missing on some rows")
    assert like["type"] == "set" and like["set_check"] == "gap" and fr.like("table_check", "x") is None


def test_rules_in_a_profile_and_a_run():
    from parameter_extractor import flag_rules as fr
    r = dict(fr.blank("range"), id="hot", name="Too hot", columns="*_temperature_C", high=100.0)
    mine = fs.Profile("mine", "Mine", rules=[r], kinds={"rule.hot": {"shown": "note"}})
    fs.save([fs.cautious(), mine], "mine")
    again = fs.get()
    assert again.rules[0]["name"] == "Too hot" and again.label("rule.hot") == "Too hot"
    assert again.group("rule.hot") == "rules" and again.shown("rule.hot") == "note"
    assert fs.kind("rule.gone").group == "rules"              # a rule an earlier run had, now deleted
    # the pipeline's step: flags on the rows from the observations
    out = fr.flags(again.rules, _table(), {"rule.hot": again.label("rule.hot")})
    assert list(out) == ["3"]
    fs.apply([], out, again)
    assert out["3"][0].minor                                   # shown as a note, as the profile says
    # tried on a finished run's saved values (the observations CSV), nothing written
    import csv
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        run = Path(d) / "paper_20261217-000000"
        run.mkdir()
        with (run / "paper_observations.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, ["full_id", "set_id", "column", "value", "origin", "source", "confidence"])
            w.writeheader()
            w.writerow({"full_id": "001", "set_id": "1", "column": "initial_temperature_C", "value": "150"})
            w.writerow({"full_id": "002", "set_id": "1", "column": "initial_temperature_C", "value": "20"})
        before = sorted(p.name for p in run.iterdir())
        for where in (run, Path(d)):                            # a run's folder, or a folder of runs
            trial = fr.try_on_folder(r, where)
            assert (trial.papers, trial.rows, [f for _p, f, _w in trial.flagged]) == (1, 2, ["001"])
        assert sorted(p.name for p in run.iterdir()) == before
        assert "1 of 2 row(s)" in trial.summary()
    fs.save([fs.cautious()], fs.BUILT_IN)
    fs.use("")
    assert not fs.get().rules                                  # the built-in profile: no rules, runs unchanged


def test_the_flags_window():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui.flags_window import FlagsWindow, SECTION_ROLE, KIND_ROLE, RULES
    fs.save([fs.cautious()], fs.BUILT_IN)
    w = FlagsWindow()
    w.show()
    _pump(app)
    assert w.profile().built_in and not w.delete_btn.isEnabled() and w.read_only_note.isVisible()
    kinds = [it.data(0, KIND_ROLE) for it in w.kind_items()]
    assert sorted(kinds) == sorted(fs.CATALOGUE)                              # every kind, once
    sections = [s.data(0, SECTION_ROLE) for s in w.sections()]
    assert sections == [sid for sid, _t, _k in fs.SECTIONS] + [RULES]
    # sections: closed when the window opens, a larger bold face, taller; a click opens one
    assert not any(s.isExpanded() for s in w.sections())
    first = w.sections()[0]
    assert first.font(0).bold() and first.font(0).pointSizeF() > w.kind_items()[0].font(0).pointSizeF()
    assert first.sizeHint(0).height() >= 34
    # nothing selected as the window opens: a blank page; no section on the band
    from parameter_extractor.gui.flags_window import PAGE_BLANK, PAGE_SECTION
    assert w.details.currentIndex() == PAGE_BLANK and w.tree.currentItem() is None
    assert not any(_banded(s) for s in w.sections())
    w._toggle_section(first)
    assert first.isExpanded() and fs.SECTIONS[0][0] in w._open
    assert w.details.currentIndex() == PAGE_SECTION and "The model wasn't sure" in w.section_text.text()
    assert [_banded(s) for s in w.sections()].count(True) == 1 and _banded(first)
    # a gap with a line above every section but the first
    assert w.sections()[1].sizeHint(0).height() > first.sizeHint(0).height()
    assert "“Things to check”" in w.tree.headerItem().text(1)
    w._toggle_section(first)
    assert not first.isExpanded()
    item = w.item_for("reused_answer")
    assert item.text(w.C_GROUP) == fs.group_titles()["reuse"]
    assert w.item_for("out_of_range").text(w.C_SETTINGS).startswith("3 conditions")
    assert w.item_for("table_check").text(w.C_SETTINGS) == "fixed test"
    assert not w.shown_box(w.item_for("value_range")).isEnabled()           # the built-in one: read-only
    # how it's checked, for a flag without conditions too
    w._select_kind("quote_unrelated")
    assert w.details.currentIndex() == 0 and "distinctive words" in w.how_test.text()
    assert w.detail_kind.text() == "quote_unrelated"
    marked = [s.data(0, SECTION_ROLE) for s in w.sections() if _banded(s)]
    assert marked == ["values"]                                                # the selected flag's section
    assert "fixed in the app" in w.conditions_note.text() and w.like_btn.isHidden()
    w._select_kind("set_gap")
    assert not w.like_btn.isHidden()
    w.new_btn.click()
    assert w.profile().name == "My flags" and not w.profile().built_in and w.delete_btn.isEnabled()
    w.find_edit.setText("range, not one")
    shown = [it.data(0, KIND_ROLE) for it in w.kind_items() if not it.isHidden()]
    assert shown == ["value_range"] and w.item_for("value_range").parent().isExpanded()
    w.find_edit.setText("distinctive words")                                 # how it's checked is searched too
    assert [it.data(0, KIND_ROLE) for it in w.kind_items() if not it.isHidden()] == ["quote_unrelated"]
    w.find_edit.clear()
    assert not any(s.isExpanded() for s in w.sections())                      # back as the user left them
    w._select_kind("value_range")
    box = w.shown_box(w.item_for("value_range"))
    box.setCurrentIndex(box.findData("hidden"))
    box.activated.emit(box.currentIndex())
    assert w.profile().shown("value_range") == "hidden"
    assert w.item_for("value_range").font(0).italic()                         # a hidden flag: muted italics
    # a section's box sets every flag of it
    g = next(s for s in w.sections() if s.data(0, SECTION_ROLE) == "exoplanets")
    box = w.shown_box(g)
    box.setCurrentIndex(box.findData("note"))
    box.activated.emit(box.currentIndex())
    assert all(w.profile().shown(k) == "note" for k in ("fit_model", "multimodal", "other_estimates",
                                                         "archive_check", "archive_match"))
    # name, a new heading and a condition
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
    # a rule like set_gap, then a new rule of its own, edited
    w._select_kind("set_gap")
    w.like_btn.click()
    assert len(w.profile().rules) == 1 and w.details.currentIndex() == 1
    assert w.profile().rules[0]["set_check"] == "gap" and w.sections()[-1].isExpanded()
    w.new_rule_btn.click()
    rule = w.profile().rules[-1]
    assert w.rule_problem.isVisible() and not w.try_btn.isEnabled()          # no columns yet: not checked
    w.rule_name.setText("Too hot")
    w.rule_name.textEdited.emit("Too hot")
    w.rule_columns.setText("*_temperature_C")
    w.rule_columns.textEdited.emit("*_temperature_C")
    w.rule_high.setText("100")
    w.rule_high.textEdited.emit("100")
    assert rule["name"] == "Too hot" and rule["high"] == 100.0 and not fr_problem(rule)
    assert w.try_btn.isEnabled() and "above 100" in w.rule_sentence.text()
    assert w.item_for("rule." + rule["id"]).text(0) == "Too hot"
    w.rule_type.setCurrentIndex(w.rule_type.findData("formula"))
    w.rule_type.activated.emit(w.rule_type.currentIndex())
    assert rule["type"] == "formula" and w.rule_expression.isVisibleTo(w) and not w.rule_columns.isVisibleTo(w)
    w.rule_type.setCurrentIndex(w.rule_type.findData("range"))
    w.rule_type.activated.emit(w.rule_type.currentIndex())
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        w._try_rule(d)
        assert "No finished run" in w.try_result.text()
    w.grab()
    w.use_btn.click()
    w.save_btn.click()
    assert w.saved
    saved = fs.get()
    assert saved.name == "My flags" and fs.active_id() == saved.id and saved.shown("value_range") == "hidden"
    assert saved.condition("out_of_range.temperature_max") == 650.0
    assert [r["name"] for r in saved.rules][-1] == "Too hot"
    # Reset this flag / Reset every flag (the rules stay)
    w2 = FlagsWindow()
    w2._select_kind("out_of_range")
    w2.reset_kind_btn.click()
    assert "out_of_range" not in w2.profile().kinds and not w2.profile().conditions
    w2.reset_profile_btn.click()
    assert not w2.profile().kinds and not w2.profile().groups and len(w2.profile().rules) == 2
    # New rule on the built-in profile: a copy of it takes the rule
    w2.profile_list.setCurrentRow(0)
    w2.new_rule_btn.click()
    assert not w2.profile().built_in and len(w2.profile().rules) == 1
    w2.reject()
    fs.save([fs.cautious()], fs.BUILT_IN)


def test_the_flags_walkthrough():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui.flags_window import FlagsWindow
    fs.save([fs.cautious()], fs.BUILT_IN)
    w = FlagsWindow()
    w.show()
    _pump(app)
    w.tour_btn.click()
    t = w.tour
    assert t is not None and t.active and not w.tour_btn.isEnabled()
    titles = []
    for n in range(len(t.steps)):
        _pump(app, 0.25)
        titles.append(t.bubble.title.text())
        if n:                                                                 # something lit on every step but the first
            assert t.overlay.holes, t.bubble.title.text()
            area = w.rect()
            assert all(area.intersects(h) for h in t.overlay.holes), t.bubble.title.text()
        if t.bubble.title.text() == "A flag's details":                       # a field's label lit with it
            label = w.form.labelForField(w.label_edit)
            from parameter_extractor.gui.tour import shown_rect
            assert any(h.contains(shown_rect(label, w)) for h in t.overlay.holes)
        if n < len(t.steps) - 1:
            t.bubble.next.click()
    assert titles[0] == "Flag settings" and t.bubble.next.text() == "Done"
    t.bubble.next.click()
    _pump(app)
    assert w.tour is None and w.tour_btn.isEnabled()
    w.reject()


def _banded(item):
    from PySide6.QtCore import Qt
    return item.background(0).style() != Qt.BrushStyle.NoBrush


def fr_problem(rule):
    from parameter_extractor import flag_rules
    return flag_rules.problem(rule)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All flag settings tests passed.")
