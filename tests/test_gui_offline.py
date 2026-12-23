"""
Offline test of the desktop window -- no API calls, no visible window.

Drives MainWindow like a user (fill in the fields, click "Extract data", wait)
with Qt's offscreen platform, replaying the saved eder1994_auto responses
through the real pipeline (same replay as test_pipeline_offline.py). The
system keychain and the user's saved preferences are never touched.

Set GUI_SCREENSHOT_DIR to also save PNGs of each tab for a visual check.

Run with: python tests/test_gui_offline.py   (needs: pip install -e ".[gui]")
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PARAMETER_EXTRACTOR_NO_KEYCHAIN", "1")      # never the real keychain (macOS asks)
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

try:
    from PySide6.QtCore import QCoreApplication, QSettings
    from PySide6.QtWidgets import QApplication
except ImportError:
    print("SKIP: PySide6 not installed (pip install -e \".[gui]\")")
    raise SystemExit(0)

import pack_facts as pf  # noqa: E402
from parameter_extractor import api_client
from parameter_extractor.gui import key_store, main_window
from parameter_extractor.gui import error_log

# failures provoked by these tests must not land in the user's real errors.log
_ERROR_LOG_DIR = tempfile.mkdtemp()
error_log.error_log_path = lambda: Path(_ERROR_LOG_DIR) / "errors.log"
from parameter_extractor.gui.figure_dialog import FigureReviewDialog
from parameter_extractor.ingestion.figure_finder import find_figures
from parameter_extractor.ingestion.figure_rows import build_figure_rows
from parameter_extractor.schemas.figures import (AxisVariable, FigurePlan, PlannedPanel, PlannedSeries,
                                                 SpeciesAmount)
from parameter_extractor.schemas.methodology import Methodology
from parameter_extractor.schemas.paper_metadata import PaperMetadata
from test_pipeline_offline import PDF, REPLAY_DIR, _replay_send
from parameter_extractor import local_models
_LOCAL_TMP = Path(tempfile.mkdtemp(prefix="pe-local-models-"))
local_models.default_path = lambda: _LOCAL_TMP / "local_models.json"     # never the user's own settings file


from PySide6.QtCore import QObject, Qt, QTimer, Signal


class SkipAllFigures(QObject):
    """Stands in for FigureReviewDialog in the end-to-end test (a human would
    choose): opens, notes whether the extraction was still running at that
    point, then skips every figure a moment later."""
    finished = Signal(int)
    suggestions_changed = Signal(int, int)
    figure_saved = Signal(object)
    seen, opened_while_extracting, statuses, mirror = [], None, [], None
    close_after_ms = 300

    def __init__(self, figures, columns, plan_bridge=None, parent=None, **_):
        super().__init__()
        SkipAllFigures.seen = [f.figure_id for f in figures]
        SkipAllFigures.statuses = []
        self.window, self.digitized, self.skipped = parent, [], [f.figure_id for f in figures]
        self._visible = False
    def set_background_status(self, text): SkipAllFigures.statuses.append(text)
    def set_paper(self, text): pass
    def attach_progress(self, widget): SkipAllFigures.mirror = widget
    def isVisible(self): return self._visible
    def isMinimized(self): return False
    def raise_(self): pass
    def activateWindow(self): pass
    def show(self):
        self._visible = True
        SkipAllFigures.opened_while_extracting = self.window._running
        QTimer.singleShot(SkipAllFigures.close_after_ms, self.reject)
    def reject(self):
        if self._visible:
            self._visible = False
            self.finished.emit(0)

APP = QApplication.instance() or QApplication([])
QCoreApplication.setOrganizationName("ParameterExtractorTests")  # keep the user's prefs untouched
QCoreApplication.setApplicationName("ParameterExtractorTests")


class FakeKeyStore:
    """The API key (default account) plus other secrets by account (the ADS token)."""
    ACCOUNT, ADS_ACCOUNT, LOCAL_ACCOUNT = "anthropic-api-key", "ads-api-token", "local-model-server"
    ZOTERO_ACCOUNT, ZOTERO_LOCAL_ACCOUNT = "zotero-api-key", "zotero-local-write"
    def __init__(self, stored="", ads=""):
        self.stored, self.saved, self.deleted = stored, [], 0
        self.other = {self.ADS_ACCOUNT: ads} if ads else {}
    def load_key(self, account=ACCOUNT):
        return self.stored if account == self.ACCOUNT else self.other.get(account, "")
    def save_key(self, key, account=ACCOUNT):
        if account == self.ACCOUNT:
            self.saved.append(key)
        else:
            self.other[account] = key
        return True
    def delete_key(self, account=ACCOUNT):
        if account == self.ACCOUNT:
            self.deleted += 1
        else:
            self.other.pop(account, None)


def _window(keys: FakeKeyStore, out: Path):
    QSettings().clear()
    with patch.object(main_window, "key_store", keys):
        w = main_window.MainWindow()
    w.out_edit.setText(str(out))
    w.registry_path = out / "test_registry.json"     # never the user's real variable registry
    return w


def _pump(seconds=0.05):
    """Let Qt deliver events. NOT QTest.qWait: it keeps holding Python's GIL,
    so the worker thread never runs (the real app's app.exec() releases it)."""
    APP.processEvents()
    time.sleep(seconds)
    APP.processEvents()


def _wait_until_idle(w, timeout_s=60):
    for _ in range(timeout_s * 20):
        if not w._running:
            return
        _pump()
    raise AssertionError("run did not finish in time")


def _screenshot(w, name):
    d = os.environ.get("GUI_SCREENSHOT_DIR")
    if d:
        w.grab().save(str(Path(d) / f"{name}.png"))


def test_full_run_fills_results():
    if not PDF.is_file():
        print(f"SKIP: needs {PDF}"); return
    keys = FakeKeyStore()
    with tempfile.TemporaryDirectory() as tmp, \
            patch.object(api_client, "_send", _replay_send), \
            patch.object(main_window, "key_store", keys), \
            patch.object(main_window, "FigureReviewDialog", SkipAllFigures):
        w = _window(keys, Path(tmp))
        w.show()
        assert not w.run_btn.isEnabled(), "Extract should be disabled until inputs are filled"
        _screenshot(w, "0_empty")

        w.pdf_edit.setText(str(PDF))
        w.key_edit.setText("replay-not-a-real-key")
        assert w.run_btn.isEnabled()
        assert w.key_edit.echoMode() == w.key_edit.EchoMode.Password

        progress = []
        w.progress.valueChanged.connect(progress.append)
        w.run_btn.click()
        assert w._running and not w.run_btn.isEnabled() and w.cancel_btn.isEnabled()
        _wait_until_idle(w)

        assert "Done: 42 rows" in w.status.text(), w.status.text()
        assert SkipAllFigures.seen == ["Fig. 1", "Fig. 2", "Fig. 3", "Fig. 4", "Fig. 5"]
        assert SkipAllFigures.opened_while_extracting, "figure review should open during extraction"
        mirror = SkipAllFigures.mirror           # the run's steps in the review (run_progress.RunMirror)
        assert mirror is not None and mirror.strip.nodes()[0].name == "parse"
        assert any(n.name == "figure_planner" for n in mirror.strip.nodes())
        assert "Fig. 3: skipped" in w.summary_text.toPlainText()
        assert w.rows_table.rowCount() == 42
        header_items = [w.rows_table.horizontalHeaderItem(i) for i in range(w.rows_table.columnCount())]
        headers = [h.data(Qt.ItemDataRole.UserRole) for h in header_items]
        assert "sampled_Gly-Gly_aq_%yield" in headers and "full_id" in headers
        assert w.flags_tree.topLevelItemCount() >= 1
        # a flag profile hiding a kind: its flags leave Things to check, and come back on request (flag_settings.py)
        from parameter_extractor import flag_settings
        kind = w._shown_result.paper_flags[0].kind
        before = w.flags_tree.topLevelItemCount()
        assert not w.hidden_flags_box.isVisible()
        flag_settings.save([flag_settings.cautious(), flag_settings.Profile("quiet", "Quiet",
                                                                            kinds={kind: {"shown": "hidden"}})],
                           "quiet")
        w._refresh_flags()
        listed = [c.data(0, Qt.ItemDataRole.UserRole) for _g, c in w._flag_entries()]
        assert not any(f.kind == kind for f in listed) and not w.hidden_flags_box.isHidden()
        w.hidden_flags_box.setChecked(True)
        assert w.flags_tree.topLevelItemCount() == before
        w.hidden_flags_box.setChecked(False)
        flag_settings.save([flag_settings.cautious()], flag_settings.BUILT_IN)
        w._refresh_flags()
        assert w.flags_tree.topLevelItemCount() == before
        # identifiers, then the categories' blocks: metadata ... starting species, then products (column_order.py)
        assert headers[:7] == ["entry_number", "full_id", "set_id", "sample_id", "row_type",
                               "set_independent_variable", "set_independent_value"]   # what each set varies
        assert headers.index("paper_title") < headers.index("experiment_type") < headers.index("duration_hr") \
            < headers.index("initial_NaCl_aq_mM") < headers.index("sampled_Gly-Gly_aq_%yield") < headers.index("source_notes")
        bands = {label: (first, last) for label, first, last in w.rows_band.groups}
        assert list(bands)[:3] == ["Row", "Metadata", "Experimental Methodology"] and bands["Row"] == (0, 6)
        assert header_items[7].text() == "paper_title" and "Metadata" in header_items[7].toolTip()
        tip = w.rows_table.item(0, headers.index("sampled_Gly-Gly_aq_%yield")).toolTip()
        assert tip.startswith("From: chemistry (high confidence)") and "Table 1" in tip, tip
        tiers = [w.flags_tree.topLevelItem(i) for i in range(w.flags_tree.topLevelItemCount())]
        assert tiers[0].text(0).startswith("To check (") and tiers[0].isExpanded()   # the tiers, To check first
        groups = [t.child(i) for t in tiers for i in range(t.childCount())]
        assert not any(g.isExpanded() for g in groups)                   # categories start collapsed
        whole_paper = next(g for g in groups if g.text(0).startswith("Whole paper") and g.childCount()
                           and "confidence" in g.child(0).text(0))
        w.flags_tree.setCurrentItem(whole_paper.child(0))
        assert "confidence" in w.flag_details.toPlainText()
        details = w.flag_details.toPlainText()
        assert "Quote from the paper" in details or "not found word for word" in details, details
        assert w.tabs.isEnabled() and w.open_folder_btn.isEnabled()
        assert progress and max(progress) == w.progress.maximum()
        assert keys.saved == [] and keys.deleted == 0, "keychain touched without 'remember' ticked"
        assert w.run_btn.isEnabled() and not w.cancel_btn.isEnabled()

        figures_tab = w.tabs.indexOf(w.figures_view)
        assert w.tabs.tabText(figures_tab) == "Figures (5)"
        assert "Fig. 3" in w.figures_view.toPlainText() and "skipped" in w.figures_view.toPlainText().lower()
        assert "image not kept" in w.figures_view.toPlainText()          # skipped figures' images removed
        assert w.tabs.tabText(w.tabs.indexOf(w.tables_view)) == "Tables (3)"          # eder1994's Tables 1-3
        assert "Table 2" in w.tables_view.toPlainText()
        assert w.tabs.tabText(w.tabs.indexOf(w.equations_view)) == "Equations (1)"   # eder1994's rate law
        for i, name in enumerate(["1_rows", "2_flags", "3_figures", "4_tables", "5_equations", "6_summary"]):
            w.tabs.setCurrentIndex(i); _pump(); _screenshot(w, name)
        w.close()


def test_errors_are_shown_to_the_user():
    keys = FakeKeyStore()
    shown = []
    with tempfile.TemporaryDirectory() as tmp, \
            patch.object(main_window, "key_store", keys), \
            patch.object(main_window.QMessageBox, "critical",
                         lambda parent, title, msg: shown.append((title, msg))):
        w = _window(keys, Path(tmp))
        bad_pdf = Path(tmp) / "not-a-pdf.pdf"
        bad_pdf.write_text("this is not a PDF")
        w.pdf_edit.setText(str(bad_pdf))
        w.key_edit.setText("replay-not-a-real-key")
        w.run_btn.click()
        _wait_until_idle(w)
        assert shown and "not-a-pdf.pdf" in shown[0][1], shown
        assert "error" in w.status.text().lower()
        w.close()


def test_the_anthropic_key_is_set_in_the_models_window():
    """The key kept in the keychain is used at start; the Models window's Anthropic API page changes it (kept in the
    keychain on Save, emptied: forgotten) and the main window takes it back."""
    from PySide6.QtCore import QTimer
    from parameter_extractor import model_profiles as mp
    keys = FakeKeyStore(stored="sk-ant-stored")
    with tempfile.TemporaryDirectory() as tmp, patch.object(main_window, "key_store", keys):
        w = _window(keys, Path(tmp))
        w.models_path = Path(tmp) / "model_profiles.json"
        assert w.key_edit.text() == "sk-ant-stored" and not w.key_edit.isVisible()
        w._save_preferences()
        assert keys.saved == [] and keys.deleted == 0                      # the main window never stores it

        def type_key(key):
            def inside():
                m = QApplication.activeModalWidget()
                assert m._conn().is_anthropic and m.conn_key_edit.text() == w.key_edit.text()
                m.conn_key_edit.setText(key)
                m.save()
            QTimer.singleShot(300, inside)
        type_key("sk-ant-new")
        w.open_anthropic()
        assert w.key_edit.text() == "sk-ant-new" and keys.saved == ["sk-ant-new"]
        type_key("")
        w.open_anthropic()
        assert w.key_edit.text() == "" and keys.deleted == 1
        assert "Models › Anthropic API" in w.settings_hint.text() and "href='anthropic'" in w.settings_hint.text()
        assert mp.ModelStore().anthropic().account == keys.ACCOUNT
        w.close()


def test_review_still_open_when_extraction_finishes():
    """The other ordering: extraction done first, dataset built only once the review closes."""
    if not PDF.is_file():
        print(f"SKIP: needs {PDF}"); return
    keys = FakeKeyStore()
    with tempfile.TemporaryDirectory() as tmp, \
            patch.object(api_client, "_send", _replay_send), \
            patch.object(main_window, "key_store", keys), \
            patch.object(main_window, "FigureReviewDialog", SkipAllFigures), \
            patch.object(SkipAllFigures, "close_after_ms", 8000):
        w = _window(keys, Path(tmp))
        w.pdf_edit.setText(str(PDF)); w.key_edit.setText("replay-not-a-real-key")
        w.run_btn.click()
        for _ in range(400):                        # until the extraction thread is done
            _pump()
            if not w._running:
                break
        assert w._review is not None and w._review.isVisible()
        assert "finish reviewing the figures" in w.status.text(), w.status.text()
        assert not w.run_btn.isEnabled() and not w.tabs.isEnabled()
        for _ in range(400):                        # until the review closes and the dataset is built
            _pump()
            if "Done:" in w.status.text():
                break
        assert "Done: 42 rows" in w.status.text(), w.status.text()
        assert w.run_btn.isEnabled()
        w.close()


def test_new_variables_shown_separately():
    if not PDF.is_file():
        print(f"SKIP: needs {PDF}"); return
    from parameter_extractor.config.run_config import RunConfig
    from parameter_extractor.pipeline import extract, finish
    from test_new_variables import _add_extras
    keys = FakeKeyStore()
    with tempfile.TemporaryDirectory() as tmp, patch.object(api_client, "_send", _replay_send), \
            patch.object(main_window, "key_store", keys):
        ex = extract(PDF, RunConfig.from_settings(api_key="replay", output_dir=Path(tmp)))
        _add_extras(ex)
        result = finish(ex)
        w = _window(keys, Path(tmp))
        w.show_result(result)
        top = [g.text(0) for t in range(w.flags_tree.topLevelItemCount())
                  for g in (w.flags_tree.topLevelItem(t).child(i) for i in range(w.flags_tree.topLevelItem(t).childCount()))]
        assert top[0] == "New variables awaiting review (3)", top      # the first group to check
        summary = w.summary_text.toPlainText()
        assert all(f"Not added  {n}" in summary for n in ("Foo", "RbCl", "stirring rate")), summary
        assert "RbCl" in w.summary_text.toPlainText()
        w.close()


def test_variable_review_window():
    if not PDF.is_file():
        print(f"SKIP: needs {PDF}"); return
    from parameter_extractor.config.run_config import RunConfig
    from parameter_extractor.gui.variable_review import VariableReviewDialog
    from parameter_extractor.ingestion.new_variables import collect_new_variables, group_new_variables
    from parameter_extractor.pipeline import extract
    from parameter_extractor.registry import VariableRegistry
    from test_new_variables import _add_extras
    shown = []
    with tempfile.TemporaryDirectory() as tmp, patch.object(api_client, "_send", _replay_send), \
            patch.object(main_window.QMessageBox, "warning", lambda parent, title, msg: shown.append(msg)):
        ex = extract(PDF, RunConfig.from_settings(api_key="replay", output_dir=Path(tmp)))
        _add_extras(ex)
        from parameter_extractor.ingestion.normalize import normalize_chemistry
        normalize_chemistry(ex.chemistry)               # as finish() does: recorded '2peptide_Gly' -> 'Gly-Gly'
        groups = group_new_variables(collect_new_variables(ex.methodology, ex.chemistry))
        dlg = VariableReviewDialog(groups, ["flowthrough recirculation time"], VariableRegistry(Path(tmp) / "r.json"))
        dlg.show(); _pump()
        assert dlg.paper_line.isHidden()                                      # one paper: not named
        named = VariableReviewDialog(groups, [], VariableRegistry(Path(tmp) / "r2.json"),
                                     paper="Paper 2 of 39 · eder1994 · <Peptide formation>")
        assert named.paper_line.text() == "<Peptide formation>"                # the title, plain text
        assert named.paper_where.text() == "PAPER 2 OF 39 · EDER1994"          # where it is, above it
        assert not named.paper_line.isHidden() and not named.paper_where.isHidden()
        named.deleteLater()
        names = [dlg.table.item(dlg._table_row[i], 0).text() for i in range(len(groups))]
        assert names == ["RbCl", "Foo", "stirring rate"], names
        headers = dlg.category_headers()                                      # grouped by category
        assert [h.split("  (")[0] for h in headers] == ["Starting Species", "Products", "Reaction Conditions"], headers
        assert "format: one number with its unit" in headers[2]
        assert groups[2].proposed_column == "stirring_rate_rpm"               # unit suffix from the format
        assert [d.action for d in dlg.decisions()] == ["ignore"] * 3          # nothing added by default

        dlg.set_action(0, "new_column")                                       # proposed name pre-filled
        dlg.set_action(1, "existing_column", "not_a_column")                  # invalid -> blocked
        dlg.table.selectRow(2); dlg._show_values(2)
        dlg.values_table.item(0, 1).setText("300")                            # edit "300 rpm": the number, rpm kept
        dlg.set_action(2, "new_column", "stirring_rate_rpm")
        dlg._finish()
        assert shown and "isn't an existing column" in shown[0] and dlg.isVisible()
        dlg.set_action(1, "existing_column", "sampled_cyclo_Gly-Gly_aq_%yield")
        _pump(); _screenshot(dlg, "6_variable_review")
        dlg._finish()
        assert dlg.result() == dlg.DialogCode.Accepted
        d = {x.alias_name: (x.action, x.column) for x in dlg.decisions()}
        assert d == {"initial RbCl": ("new_column", "initial_RbCl_aq_mM"),
                     "sampled Foo %": ("existing_column", "sampled_cyclo_Gly-Gly_aq_%yield"),
                     "stirring rate": ("new_column", "stirring_rate_rpm")}
        assert groups[2].values[0].value == 300.0

        # closing the window = add nothing
        dlg2 = VariableReviewDialog(groups, [], VariableRegistry(None))
        dlg2.set_action(0, "new_column"); dlg2.reject()
        assert all(x.action == "ignore" for x in dlg2.decisions())


def test_expanding_text_fields():
    from PySide6.QtCore import QTimer
    from parameter_extractor.gui.widgets import ExpandingLineEdit
    text = "Campbell, T.D. et al., Prebiotic condensation through wet-dry cycling regulated by " \
           "deliquescence, Nat. Commun. 10:4508, 2019 (ref. 15; Supplementary table 8)"
    w = ExpandingLineEdit("Data reproduced from", hint="a hint")
    w.setText(text)
    assert w.toolTip().startswith("<qt>") and "Supplementary table 8" in w.toolTip()
    edits = []
    w.editingFinished.connect(lambda: edits.append(w.text()))
    QTimer.singleShot(0, lambda: (w._editor.setPlainText("New ref\nline two"), w._editor.parent().accept()))
    w.open_editor()
    assert w.text() == "New ref line two" and edits == ["New ref line two"]


class InstantPlans:
    """Stands in for PlanBridge: delivers a fixed plan immediately."""
    def __init__(self, plan): self.plan, self.requests = plan, []
    def request(self, figure, on_success, on_error):
        self.requests.append(figure.figure_id); on_success(self.plan); return 1
    def cancel(self, rid): pass


def test_digitize_a_figure_by_clicking():
    if not PDF.is_file():
        print(f"SKIP: needs {PDF}"); return
    plan = FigurePlan(figure_id="Fig. 5", is_data_plot=True, plot_kind="scatter",
                      duplicates_tabulated_data=False, panels=[PlannedPanel(
                          name="main",
                          x=AxisVariable(label="t/h", column="duration_hr"),
                          y=AxisVariable(label="% Gly-Gly", column="sampled_Gly-Gly_aq_%yield"),
                          series=[PlannedSeries(label="Na+", marker="plus", initial_temperature_C=80,
                                                initial_species=[SpeciesAmount(name="NaCl", concentration_mM=3000)]),
                                  PlannedSeries(label="K+", marker="open circle", initial_temperature_C=80,
                                                initial_species=[SpeciesAmount(name="KCl", concentration_mM=3000)])])])
    with tempfile.TemporaryDirectory() as tmp:
        figures = [f for f in find_figures(str(PDF), Path(tmp)) if f.number in (3, 5)]
        bridge = InstantPlans(plan)
        dlg = FigureReviewDialog(figures, ["duration_hr", "sampled_Gly-Gly_aq_%yield"], plan_bridge=bridge)
        dlg.show(); _pump()
        assert dlg.stack.currentWidget() is dlg.overview_page        # every figure on the overview, not decided
        assert [c.state for c in dlg.cards.values()] == ["undecided", "undecided"]
        assert dlg.cards["Fig. 3"].skip_button.isVisible()
        dlg.cards["Fig. 3"].skip_button.click()               # skip Fig. 3 on its card
        dlg.cards["Fig. 5"].button.click()                    # Digitize Fig. 5: its suggestions asked, in at once
        assert dlg.stack.currentWidget() is dlg.overview_page and dlg.cards["Fig. 5"].state == "ready"
        assert dlg.cards["Fig. 3"].state == "skipped" and not dlg.cards["Fig. 3"].skip_button.isVisible()
        dlg.cards["Fig. 5"].button.click()
        ed = dlg.editor
        assert bridge.requests == ["Fig. 5"]
        assert [s.label for s in ed.fig.series] == ["Na+ [plus]", "K+ [open circle]"]   # suggestions applied
        assert ed.panel.x.column == "duration_hr"

        # calibrate like a user: two clicks per axis + typed values
        s = ed.fig.render_scale
        for axis, pts, vals in (("x", [(60, 200), (240, 200)], ("0", "40")),
                                ("y", [(60, 200), (60, 40)], ("0", "0.8"))):
            ed.set_mode(axis)
            for (px, py), v, k in zip(pts, vals, (1, 2)):
                ed.place_calibration(axis, px * s, py * s)
                edit = ed.cal_edits[(axis, k)][1]
                edit.setText(v); ed._on_cal_value(axis, k)
        ed.set_mode("points")
        ed.series_list.setCurrentRow(1)                       # K+
        ed.add_point(150 * s, 120 * s)                        # -> t = 20 h, yield = 0.4 %
        ed.add_point(195 * s, 100 * s)
        ed.undo()                                             # removes the second point
        assert len(ed.fig.series[1].points) == 1
        assert ed.points_table.item(0, 0).text() == "20" and ed.points_table.item(0, 1).text() == "0.4"
        _pump(); _screenshot(dlg, "4_digitizer")

        import json
        from parameter_extractor.gui.figure_dialog import save_as_you_go
        save_as_you_go(dlg, Path(tmp) / "run" / "figures")
        dlg._save(confirm=False)                              # the last one: back to the overview
        assert dlg.stack.currentWidget() is dlg.overview_page and dlg.cards["Fig. 5"].state == "done"
        on_disk = Path(tmp) / "run" / "figures" / "fig-5.digitized.json"
        assert on_disk.is_file()                              # written when saved, before the review ends
        record = json.loads(on_disk.read_text())
        assert record["time_open_s"] is not None and record["time_open_s"] >= 0
        assert record["time_active_s"] is not None and 0 <= record["time_active_s"] <= record["time_open_s"] + 1
        dlg.finish_btn.click()
        assert dlg.result() == dlg.DialogCode.Accepted
        assert dlg.skipped == ["Fig. 3"] and [d.figure_id for d in dlg.digitized] == ["Fig. 5"]

        meta = PaperMetadata.model_validate_json((REPLAY_DIR / "metadata.output.json").read_text())
        meth = Methodology.model_validate_json((REPLAY_DIR / "methodology.output.json").read_text())
        rows, problems, new_vars = build_figure_rows(dlg.digitized, meta, meth, "001", 14, 43)
        assert problems == [] and len(rows) == 1
        r = rows[0]
        assert (round(r.duration_hr, 6), round(r.extra["sampled_Gly-Gly_aq_%yield"], 6)) == (20.0, 0.4)
        assert r.species_mM == {"initial_KCl_aq_mM": 3000} and "K+" in r.source_notes


def test_figures_are_digitized_or_skipped_on_their_cards():
    """Every figure is a card from the start: Digitize asks its suggestions, Skip leaves it out (Digitize brings it
    back), "Skip all figures from this paper" skips what isn't digitized; figures not decided are skipped at the
    end."""
    if not PDF.is_file():
        print(f"SKIP: needs {PDF}"); return
    plan = FigurePlan(figure_id="x", is_data_plot=True, plot_kind="scatter", duplicates_tabulated_data=False,
                      panels=[])
    with tempfile.TemporaryDirectory() as tmp:
        figures = [f for f in find_figures(str(PDF), Path(tmp)) if f.number in (1, 3, 5)]
        bridge = InstantPlans(plan)
        dlg = FigureReviewDialog(figures, ["duration_hr"], plan_bridge=bridge)
        dlg.show(); _pump()
        assert list(dlg.cards) == ["Fig. 1", "Fig. 3", "Fig. 5"] and bridge.requests == []   # nothing asked yet
        assert dlg.skip_all_btn.text() == "Skip all figures from this paper" and "3 not decided" in \
            dlg.overview_summary.text()
        dlg.cards["Fig. 1"].button.click()                    # Digitize
        dlg.cards["Fig. 3"].skip_button.click()               # Skip
        dlg.cards["Fig. 5"].button.click()
        assert bridge.requests == ["Fig. 1", "Fig. 5"]       # asked when chosen
        assert [dlg.cards[k].state for k in ("Fig. 1", "Fig. 3", "Fig. 5")] == ["ready", "skipped", "ready"]
        assert dlg.cards["Fig. 3"].button.text() == "Digitize"
        dlg.cards["Fig. 1"].button.click()
        assert dlg.stack.currentWidget() is dlg.digitize_page and dlg.editor.fig.figure_id == "Fig. 1"
        assert "1 of 3" in dlg.header.text()
        dlg.cancel_digitizing_btn.click()                     # changed my mind about Fig. 1: on to Fig. 5
        assert dlg.editor.fig.figure_id == "Fig. 5" and "3 of 3" in dlg.header.text()
        dlg.overview_btn.click()
        dlg.cards["Fig. 3"].button.click()                    # a skipped figure brought back
        assert bridge.requests == ["Fig. 1", "Fig. 5", "Fig. 3"] and dlg.cards["Fig. 3"].state == "ready"
        dlg.skip_all_btn.click()                              # every figure not digitized: skipped
        assert all(c.state == "skipped" for c in dlg.cards.values())
        assert not dlg.skip_all_btn.isEnabled()
        dlg.reject()
        assert sorted(dlg.skipped) == ["Fig. 1", "Fig. 3", "Fig. 5"] and dlg.digitized == []


def test_figures_of_several_papers_join_the_overview():
    """A queue's overview: papers' figures added as each is read, under the paper's name with its own Skip all (and
    its supplement's); figures not decided are skipped when it finishes."""
    if not PDF.is_file():
        print(f"SKIP: needs {PDF}"); return
    with tempfile.TemporaryDirectory() as tmp:
        found = [f for f in find_figures(str(PDF), Path(tmp)) if f.number in (1, 3)]
        second = [f.model_copy(update={"supplement": True}) for f in found]
        keys = {}
        for n, figs in ((1, found), (2, second)):
            for f in figs:
                keys[id(f)] = f"{n}/{f.figure_id}"
        bridge = HeldPlans()
        dlg = FigureReviewDialog([], ["duration_hr"], plan_bridge=bridge, key=lambda f: keys[id(f)], papers={})
        dlg.show(); _pump()
        dlg.add_figures(found, {keys[id(f)]: "Paper 1 of 2 · eder1994" for f in found})
        assert list(dlg.cards) == ["1/Fig. 1", "1/Fig. 3"]
        dlg.cards["1/Fig. 1"].button.click()
        dlg.add_figures(second, {keys[id(f)]: "Paper 2 of 2 · other" for f in second})      # the next paper read
        _pump()
        assert list(dlg.cards) == ["1/Fig. 1", "1/Fig. 3", "2/Fig. 1", "2/Fig. 3"]
        heads = {h.paper: h for h in dlg._paper_heads}
        assert set(heads) == {"Paper 1 of 2 · eder1994", "Paper 2 of 2 · other"}
        assert dlg.skip_all_btn.text() == "Skip all figures not decided" and dlg.skip_si_btn.isVisible()
        heads["Paper 2 of 2 · other"].skip_button.click()    # the second paper's figures all skipped
        assert [dlg.cards[k].state for k in dlg.cards] == ["waiting", "undecided", "skipped", "skipped"]
        assert not dlg.skip_si_btn.isVisible()
        assert dlg.pick_all_btn.isEnabled() and dlg.pick_all_btn.text() == "Digitize all figures not decided"
        assert "only for the figures you choose" in dlg.overview_text.text()
        dlg.pick_all_btn.click()                              # the one not decided: chosen, its suggestions asked
        assert [dlg.cards[k].state for k in dlg.cards] == ["waiting", "waiting", "skipped", "skipped"]
        assert bridge.requests == ["Fig. 1", "Fig. 3"] and not dlg.pick_all_btn.isEnabled()
        assert dlg.stack.currentWidget() is dlg.overview_page   # nothing opened
        _pump()
        _screenshot(dlg, "4d_overview_two_papers")
        dlg.finish_btn.click()
        assert dlg.result() == dlg.DialogCode.Accepted and dlg.saved_items() == []
        assert dlg.skipped == ["Fig. 1", "Fig. 3", "Fig. 1", "Fig. 3"]


class HeldPlans:
    """Stands in for PlanBridge: the suggestions arrive when the test says (a slow model server)."""
    def __init__(self): self.waiting, self.requests = {}, []
    def request(self, figure, on_success, on_error):
        self.requests.append(figure.figure_id); self.waiting[figure.figure_id] = on_success; return len(self.requests)
    def cancel(self, rid): pass
    def deliver(self, fid, plan): self.waiting.pop(fid)(plan)


def test_the_overview_of_the_chosen_figures():
    """After choosing, an overview of the chosen figures (cards: waiting, ready, done) that
    nothing leaves by itself; ◀ / ▶ and 'Back to the overview' in the editor, work kept while moving; saving goes
    on to the next figure whose suggestions are in, else back to the overview; Finish digitizing ends it."""
    if not PDF.is_file():
        print(f"SKIP: needs {PDF}"); return
    plan = FigurePlan(figure_id="x", is_data_plot=True, plot_kind="scatter", duplicates_tabulated_data=False,
                      panels=[])
    with tempfile.TemporaryDirectory() as tmp:
        figures = [f for f in find_figures(str(PDF), Path(tmp)) if f.number in (1, 3, 5)]
        bridge = HeldPlans()
        dlg = FigureReviewDialog(figures, ["duration_hr"], plan_bridge=bridge)
        dlg.open_when_ready.setChecked(False)
        dlg.resize(1300, 850)
        dlg.show(); _pump()
        for k in ("Fig. 1", "Fig. 3", "Fig. 5"):              # Digitize on each card
            dlg.cards[k].button.click()
        assert dlg.stack.currentWidget() is dlg.overview_page and dlg.editor is None
        assert [c.state for c in dlg.cards.values()] == ["waiting"] * 3
        assert "Start without" in dlg.cards["Fig. 1"].button.text() and "Fig. 1, Fig. 3, Fig. 5" in dlg.finish_note.text()
        bridge.deliver("Fig. 5", plan)                        # arrives: marked, nothing opens
        _pump(); _screenshot(dlg, "4b_overview")
        assert dlg.stack.currentWidget() is dlg.overview_page and dlg.cards["Fig. 5"].state == "ready"
        assert "1 ready" in dlg.overview_summary.text()
        dlg.cards["Fig. 1"].button.click()                    # start one without its suggestions
        assert dlg.editor.fig.figure_id == "Fig. 1" and dlg.prev_btn.isEnabled() is False
        assert "Fig. 3" in dlg.next_btn.text()
        ed1 = dlg.editor
        dlg.next_btn.click()                                  # ▶ Fig. 3: Fig. 1's editor is kept
        assert dlg.editor.fig.figure_id == "Fig. 3" and "Fig. 1" in dlg.prev_btn.text()
        dlg.prev_btn.click()
        assert dlg.editor is ed1
        dlg.overview_btn.click()
        assert dlg.stack.currentWidget() is dlg.overview_page
        bridge.deliver("Fig. 1", plan)                        # offered in its (kept) editor
        assert ed1.fig.plan is not None
        dlg.cards["Fig. 1"].button.click()
        dlg._save(confirm=False)                              # saved: on to the next one ready -- Fig. 5
        assert dlg.editor.fig.figure_id == "Fig. 5"
        dlg._save(confirm=False)                              # Fig. 3 still waiting: back to the overview
        assert dlg.stack.currentWidget() is dlg.overview_page
        assert [dlg.cards[k].state for k in ("Fig. 1", "Fig. 3", "Fig. 5")] == ["done", "waiting", "done"]
        dlg.open_when_ready.setChecked(True)                  # asked to: the next to arrive opens
        bridge.deliver("Fig. 3", plan)
        assert dlg.editor is not None and dlg.editor.fig.figure_id == "Fig. 3"
        dlg.overview_btn.click()
        dlg.finish_btn.click()
        assert dlg.result() == dlg.DialogCode.Accepted
        assert [d.figure_id for d in dlg.digitized] == ["Fig. 1", "Fig. 5"] and dlg.skipped == ["Fig. 3"]
        dlg.open_when_ready.setChecked(False)


def test_one_chosen_figure_fills_the_overview():
    """One figure: a wide card, the picture beside its details, using the window's width."""
    if not PDF.is_file():
        print(f"SKIP: needs {PDF}"); return
    with tempfile.TemporaryDirectory() as tmp:
        figures = [f for f in find_figures(str(PDF), Path(tmp)) if f.number == 5]
        dlg = FigureReviewDialog(figures, ["duration_hr"], plan_bridge=HeldPlans())
        dlg.resize(1300, 850)
        dlg.show(); _pump()
        _pump()
        card = dlg.cards["Fig. 5"]
        assert card._wide and card.width() > 0.8 * dlg.cards_scroll.viewport().width()
        assert card.picture.width() > 500
        _screenshot(dlg, "4c_overview_one_figure")
        dlg.reject()


def test_equations_tab_shows_found_equations():
    pdf = PDF.parents[1] / "Truman2024" / "truman2024.pdf"
    if not pdf.is_file():
        print(f"SKIP: needs {pdf}"); return
    from types import SimpleNamespace
    from parameter_extractor.ingestion.equation_finder import find_equations
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory() as tmp:
        eqs = find_equations(str(pdf), Path(tmp))
        assert [e.label for e in eqs] == ["1", "2", "3"]
        eqs[2].latex = "K_{eq} = k_{cond} / k_{hyd}"
        w = main_window.MainWindow()
        w._fill_equations(SimpleNamespace(equations=eqs))
        text = w.equations_view.toPlainText()
        assert w.tabs.tabText(w.tabs.indexOf(w.equations_view)) == "Equations (3)"
        assert "Equation (1)" in text and "page 2" in text and "K_{eq} = k_{cond} / k_{hyd}" in text
        w.close()


def test_conditions_table_and_additional_options():
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui.digitizer import DigitizerWidget
    from parameter_extractor.schemas.figures import DigitizedFigure, DigitizedSeries, SeriesCondition
    with tempfile.TemporaryDirectory() as tmp:
        img = Path(tmp) / "p.png"
        from PIL import Image
        Image.new("RGB", (400, 300), "white").save(img)
        fig = DigitizedFigure(figure_id="Fig. 1", number=1, page=1, caption="c", render_scale=3.0,
                              page_image=str(img), series=[DigitizedSeries(
                                  label="s", initial_temperature_C=80.0,
                                  conditions=[SeriesCondition(column="initial_pressure_bar", value="22.2 MPa")])])
        w = DigitizerWidget(fig, ["initial_pressure_bar"])
        w._on_series_selected(0)
        t = w.conditions_table
        assert [t.item(r, 0).text() for r in range(t.rowCount())] == ["Temperature (°C)", "pH", "initial_pressure_bar"]
        assert t.item(0, 1).text() == "80"
        t.item(0, 1).setText("353.15 K")                       # units understood
        assert abs(fig.series[0].initial_temperature_C - 80.0) < 1e-6
        t.item(1, 1).setText("2.6")
        assert fig.series[0].initial_pH == 2.6
        t.setCurrentCell(0, 0); w._remove_condition_row()      # temperature/pH rows can't be removed
        assert len(fig.series[0].conditions) == 1
        t.setCurrentCell(2, 0); w._remove_condition_row()
        assert fig.series[0].conditions == []
        assert not w.more_btn.isChecked() and w.more_options.isHidden()       # closed by default
        w.more_btn.click()
        assert not w.more_options.isHidden()
        assert w.auto_axes_box.isChecked() and w.auto_points_box.isChecked()     # on unless turned off
        w.close()


def test_trackpad_zoom_and_overlapping_points():
    if not PDF.is_file():
        print(f"SKIP: needs {PDF}"); return
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QNativeGestureEvent, QPointingDevice, QWheelEvent
    from PySide6.QtTest import QTest
    from parameter_extractor.gui.digitizer import DigitizerWidget
    from parameter_extractor.schemas.figures import DigitizedFigure

    with tempfile.TemporaryDirectory() as tmp:
        f = next(f for f in find_figures(str(PDF), Path(tmp)) if f.number == 5)
        ed = DigitizerWidget(DigitizedFigure(figure_id=f.figure_id, number=5, page=5, caption="",
                                             render_scale=f.render_scale, page_image=f.page_image,
                                             figure_bbox=f.figure_bbox), ["duration_hr"])
        ed.resize(1200, 800); ed.show(); _pump()
        view, vp = ed.canvas, ed.canvas.viewport()
        centre = QPointF(vp.width() / 2, vp.height() / 2)

        z0 = view.transform().m11()
        pinch = QNativeGestureEvent(Qt.NativeGestureType.ZoomNativeGesture, QPointingDevice.primaryPointingDevice(),
                                    2, centre, centre, vp.mapToGlobal(centre), 0.25, QPointF(), 1)
        APP.sendEvent(vp, pinch)
        assert abs(view.transform().m11() / z0 - 1.25) < 1e-6, "pinch should zoom"

        z1, h0 = view.transform().m11(), view.horizontalScrollBar().value()
        two_finger = QWheelEvent(centre, vp.mapToGlobal(centre), QPoint(-40, 0), QPoint(-120, 0),
                                 Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                 Qt.ScrollPhase.ScrollUpdate, False)
        APP.sendEvent(vp, two_finger)
        assert view.transform().m11() == z1, "two-finger scroll must not zoom"
        assert view.horizontalScrollBar().value() != h0, "two-finger scroll should pan"
        wheel = QWheelEvent(centre, vp.mapToGlobal(centre), QPoint(), QPoint(0, 120),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        APP.sendEvent(vp, wheel)
        assert view.transform().m11() > z1, "mouse wheel should zoom"

        # two series; a click right on top of series A's point, while B is selected, adds to B
        ed.set_mode("points")
        a = ed.add_series("A")
        target = view.mapToScene(centre.toPoint())
        ed.add_point(target.x(), target.y())
        ed.add_series("B"); ed.redraw(); _pump()
        QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centre.toPoint())
        assert len(a.points) == 1 and len(ed.fig.series[1].points) == 1, "click on another series' point adds"

        # on the selected series' own point: plain click grabs it, Shift+click adds another
        QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centre.toPoint())
        assert len(ed.fig.series[1].points) == 1, "plain click on own point should not add"
        QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, centre.toPoint())
        assert len(ed.fig.series[1].points) == 2, "Shift+click should add on top"

        # isolation hides other series; delete only touches the selected series
        ed.isolate_box.setChecked(True)
        shown = {i.series_idx for i in view.scene().items() if type(i).__name__ == "PointItem"}
        assert shown == {1}, shown
        ed.set_mode("delete")
        QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centre.toPoint())
        assert len(a.points) == 1 and len(ed.fig.series[1].points) == 1
        _screenshot(ed, "5_isolated")
        ed.close()


class NoClickReview(main_window.VariableReviewDialog):
    """The new-variable review, closed at once with its defaults (nothing added)."""
    def exec(self): return 0


def test_archive_adopted_rows():
    """Exoplanet runs: the rows the Exoplanet Archive took for the paper (not a planet's other solutions)."""
    import json as _json
    report = [{"pl_name": "HD 14067 b", "solution": "RV fit", "status": "compared", "matches": ["a"], "differs": [{"column": "pl_orbper", "extracted": 2725.8, "archive": 2744.0}],
               "archive_solution": "joint fit", "reference": "Teng et al. 2023", "default_flag": "1"},
              {"pl_name": "HD 14067 b", "solution": "joint fit", "status": "compared", "matches": ["a", "b"],
               "differs": [{"column": "pl_orbeccen", "extracted": 0.701, "archive": 0.65}],
               "reference": "Teng et al. 2023", "default_flag": "1"},
              {"pl_name": "11 Com b", "status": "compared", "matches": ["a"], "differs": [], "default_flag": "0",
               "reference": "Teng et al. 2023"},
              {"pl_name": "HD 5608 B", "status": "planet not in the archive"}]
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "archive_validation.json").write_text(_json.dumps(report))
        adopted, differing = main_window.MainWindow._archive_marks(tmp, "object model instance")
        assert set(adopted) == {("HD 14067 b", "joint fit"), ("11 Com b", "")}
        assert "the object model instance the archive took" in adopted[("HD 14067 b", "joint fit")]
        assert "2 of 3 values match" in adopted[("HD 14067 b", "joint fit")]
        assert "default parameter set for this planet is from another paper" in adopted[("11 Com b", "")]
        # only the adopted row's differing values are marked (the RV fit's are expected to differ)
        assert list(differing) == [("HD 14067 b", "joint fit")]
        assert "extracted 0.701, archive 0.65" in differing[("HD 14067 b", "joint fit")]["pl_orbeccen"]
        assert main_window.MainWindow._archive_marks(Path(tmp) / "none") == ({}, {})


def _panel_steps(pack_id) -> list:
    """What the Parameters panel lists for a data pack: its chemistry step (when it has one) first, then every
    switchable step in run order -- taken from the pack, so linking or unlinking a module changes the expectation."""
    from parameter_extractor import packs
    from parameter_extractor.stages.optional import toggleable_stages
    pack = packs.available()[pack_id]
    names = [t.name for t in toggleable_stages(pack)]
    return (["chemistry"] if pack.uses("chemistry") and "chemistry" not in names else []) + names


def test_stage_toggles():
    """Research area -> its switchable stages, as groups in the Parameters panel; a stage unticked is
    skipped (checked with a cycling paper, truman2024, whose wet-dry stage would otherwise run); choices are kept per
    area; area and parameters are locked during a run. No API calls."""
    from test_pipeline_offline import make_replay
    root = Path(__file__).resolve().parents[1]
    truman = root.parent / "Paper Files" / "Paper Lists" / "Initial Easy Papers" / "Truman2024" / "truman2024.pdf"
    keys = FakeKeyStore()
    pre = pf.linked("prebiotic_chemistry", "wet_dry").id       # a pack with the Wet-dry module's step (Prebiotic itself)
    with tempfile.TemporaryDirectory() as tmp, patch.object(main_window, "key_store", keys):
        w = _window(keys, Path(tmp))
        w.pack_combo.setCurrentIndex(w.pack_combo.findData("exoplanets"))
        assert list(w.params.groups) == _panel_steps("exoplanets") and "fit_models" in w.params.groups
        assert all(w.params.stage_on(n) for n in w.params.groups)
        assert "EXOFAST" in w.params.groups["fit_models"].toolTip(0)
        w.params.set_stage("fit_models", False)
        assert w.optional_stage_choices()["fit_models"] == "off" and not w.params.focused
        assert "without Fitting models" in w.mode_label.text()                 # still a full extraction
        w.pack_combo.setCurrentIndex(w.pack_combo.findData(pre))
        groups = list(w.params.groups)                  # the core step first, then the area's switchable steps
        assert groups == _panel_steps(pre) and groups[0] == "chemistry" and "wet_dry" in groups
        assert "when the paper calls for it" in w.params.groups["wet_dry"].text(1)       # a step's row: its count
        assert "calls for it" not in w.params.groups["wet_dry"].text(0)
        w.pack_combo.setCurrentIndex(w.pack_combo.findData("exoplanets"))
        assert not w.params.stage_on("fit_models")                            # remembered for this area
        w.pack_combo.setCurrentIndex(w.pack_combo.findData(pre))
        w.close()
        w2 = main_window.MainWindow()                                       # and across restarts
        w2.pack_combo.setCurrentIndex(w2.pack_combo.findData("exoplanets"))
        assert not w2.params.stage_on("fit_models")
        w2.pack_combo.setCurrentIndex(w2.pack_combo.findData(pre))
        w2.close()
        if not truman.is_file():
            print(f"SKIP (run part): needs {truman}"); return

    replay = make_replay(root / "runs" / "truman2024_auto")
    for ticked in (False, True):
        calls = []
        def send(ctx, **kw):
            calls.append(kw["response_model"].__name__)
            return replay(ctx, **kw)
        with tempfile.TemporaryDirectory() as tmp, patch.object(api_client, "_send", send), \
                patch.object(main_window, "key_store", keys), \
                patch.object(main_window, "FigureReviewDialog", SkipAllFigures), \
                patch.object(main_window, "VariableReviewDialog", NoClickReview):
            w = _window(keys, Path(tmp))
            w.registry_path = None                                           # template + standard columns only
            w.pack_combo.setCurrentIndex(w.pack_combo.findData(pre))
            w.params.set_stage("wet_dry", ticked)
            w.pdf_edit.setText(str(truman)); w.key_edit.setText("replay-not-a-real-key")
            w.run_btn.click()
            assert not w.pack_combo.isEnabled() and not w.params.isEnabled()   # locked while running
            for _ in range(1200):
                _pump()
                if "Done:" in w.status.text() or "failed" in w.status.text().lower():
                    break
            assert "Done:" in w.status.text(), w.status.text()
            assert ("WetDryConditions" in calls) == ticked, calls
            assert w.pack_combo.isEnabled() and w.params.isEnabled()
            summary = w.summary_text.toPlainText()
            assert ("Wet-dry" in summary) == ticked, summary
            w.close()


def test_settings_and_run_options():
    """Set-once things in Settings (a menu since 2026-11-08), per-run choices in the grouped Run options pane; the
    options for several papers / a focused search only show when they apply."""
    keys = FakeKeyStore(ads="ads-stored")
    with tempfile.TemporaryDirectory() as tmp, patch.object(main_window, "key_store", keys):
        w = _window(keys, Path(tmp))
        w.show()
        _pump()
        assert w.out_edit.window() is w.settings_dialog and not w.key_edit.isVisible()   # the key: Models' page
        assert w.ads_edit.text() == "ads-stored" and w.remember_ads_box.isChecked()   # from the keychain
        titles = [a.text() for a in w.menuBar().actions()]
        assert titles[:4] == ["File", "Settings", "Models", "Data Packs"], titles
        assert w.suggest_box.isChecked() and w.current_config().suggest_new_variables   # on by default
        cfg = w.current_config()
        assert cfg.save_images and not cfg.save_all_figure_images and cfg.focus_terms == []
        w.images_box.setChecked(False)
        assert not w.all_figures_box.isEnabled()
        w.images_box.setChecked(True)
        w.batch_box.setChecked(True)
        w.arxiv_box.setChecked(True)
        w.suggest_box.setChecked(False)
        w.auto_figures_box.setChecked(True)
        assert w.current_config().auto_digitize_figures
        w.auto_figures_box.setChecked(False)
        # mode-dependent groups: hidden for one paper and a full extraction
        assert not w.multi_widget.isVisible() and not w.focused_widget.isVisible()
        assert w.mode_label.text() == "Full extraction"
        assert w.settings_hint.isVisible() and "API key" in w.settings_hint.text()       # no key yet
        w.key_edit.setText("k")
        assert not w.settings_hint.isVisible()
        w.open_settings()
        assert w.settings_dialog.isVisible()
        w.settings_dialog.hide()
        w.lookups_action.setChecked(False)
        assert not w.pubchem_box.isChecked() and not w.current_config().use_pubchem   # the Settings menu's switch
        w.lookups_action.setChecked(True)
        config = w.current_config()
        assert config.prefer_arxiv and config.batch_mode and config.ads_token == "ads-stored"
        assert not config.suggest_new_variables
        w._save_preferences()
        assert QSettings().value("suggest_new_variables", type=bool) is False
        w.remember_ads_box.setChecked(False)
        w._save_preferences()
        assert keys.other == {}                                            # un-ticked: forgotten
        # the paper field also takes identifiers
        for text, expected in (("10.1093/pasj/psad056", "10.1093/pasj/psad056"), ("arXiv:2308.05343", "arXiv:2308.05343"),
                               (str(Path(tmp) / "missing.pdf"), None)):
            w.pdf_edit.setText(text)
            assert w.paper_item() == expected, text
        w.pdf_edit.setText("")
        _screenshot(w, "settings_main")
        w.close()


def test_tokens_are_remembered_without_a_run():
    """The ADS token typed into Settings was gone after reopening the app --
    keys were only saved when an extraction started. Now: on closing Settings and on quitting."""
    keys = FakeKeyStore()
    with tempfile.TemporaryDirectory() as tmp, patch.object(main_window, "key_store", keys):
        w = _window(keys, Path(tmp))
        w.show(); _pump()
        w.open_settings(); _pump()
        w.ads_edit.setText("ads-new")
        w.remember_ads_box.setChecked(True)
        w.settings_dialog.hide(); _pump()                                 # closing Settings saves it
        assert keys.other == {keys.ADS_ACCOUNT: "ads-new"}
        w.ads_edit.setText("ads-changed")
        w.close(); _pump()                                                # quitting saves too
        assert keys.other[keys.ADS_ACCOUNT] == "ads-changed"
        w2 = _window(keys, Path(tmp))                                     # "reopening the app"
        assert w2.ads_edit.text() == "ads-changed" and w2.remember_ads_box.isChecked()
        w2.ads_edit.setText("")                                           # emptied: forgotten
        w2.settings_dialog.show(); w2.settings_dialog.hide(); _pump()
        assert keys.ADS_ACCOUNT not in keys.other
        w2.close()


def test_a_paper_by_arxiv_id_from_the_window():
    from parameter_extractor import packs
    from parameter_extractor.ingestion import arxiv_source as ax
    from parameter_extractor.validation import exoplanet_archive
    from test_arxiv_source import FIX, fake_get
    from test_pipeline_offline import make_replay
    keys = FakeKeyStore()
    saved = __import__("json").loads((FIX / "archive_rows.json").read_text())
    try:
        with tempfile.TemporaryDirectory() as tmp, patch.object(api_client, "_send", make_replay(FIX)), \
                patch.object(ax, "_get", fake_get()), patch.object(main_window, "key_store", keys), \
                patch.object(exoplanet_archive, "fetch_parameter_sets", lambda names, ref: saved):
            w = _window(keys, Path(tmp))
            w.pack_combo.setCurrentIndex(w.pack_combo.findData("exoplanets"))
            w.pdf_edit.setText("arXiv:1811.01882")
            w.key_edit.setText("replay-not-a-real-key")
            assert w.run_btn.isEnabled()
            w.run_btn.click()
            _wait_until_idle(w)
            assert "Done: 1 row " in w.status.text(), w.status.text()
            groups = [g.text(0) for t in range(w.flags_tree.topLevelItemCount())
                      for g in (w.flags_tree.topLevelItem(t).child(i) for i in range(w.flags_tree.topLevelItem(t).childCount()))]
            assert any(g.startswith("Where the paper's text came from") for g in groups), groups
            w.close()
    finally:
        packs.activate("prebiotic_chemistry")


def test_focused_search_from_the_main_page():
    """Single parameters unticked -> a focused search over the papers, from the main page."""
    from parameter_extractor import packs
    from parameter_extractor.ingestion import arxiv_source as ax
    from test_arxiv_source import fake_get
    from test_focused_search import _fake_send
    keys = FakeKeyStore()
    calls = []
    try:
        with tempfile.TemporaryDirectory() as tmp, patch.object(api_client, "_send", _fake_send(calls)), \
                patch.object(ax, "_get", fake_get()), patch.object(main_window, "key_store", keys):
            w = _window(keys, Path(tmp))
            w.show(); _pump()
            w.key_edit.setText("x")
            w.pack_combo.setCurrentIndex(w.pack_combo.findData("exoplanets"))
            groups = [w.params.tree.topLevelItem(i).text(0) for i in range(w.params.tree.topLevelItemCount())]
            assert groups[:3] == ["Planet parameters", "Stellar parameters", "System and discovery"]
            assert "Fitting models" in groups
            # untick everything, then tick two fitting-model columns: a focused search
            for name in list(w.params.groups):
                w.params.set_stage(name, False)
            assert not w.params.focused and not w.run_btn.isEnabled()          # nothing to run
            w.params.filter_edit.setText("exofast")
            visible = [w.params.tree.topLevelItem(i) for i in range(w.params.tree.topLevelItemCount())
                       if not w.params.tree.topLevelItem(i).isHidden()]
            assert [g.text(0) for g in visible] == ["Fitting models"]
            w.params.filter_edit.setText("")
            for column in ("pl_fitsoftware", "pl_fitexofastver"):
                w.params.set_column(column, True)
            assert w.params.focused and w.params.checked_columns() == ["pl_fitsoftware", "pl_fitexofastver"]
            assert w.focused_widget.isVisible() and not w.multi_widget.isVisible()
            w.pdf_edit.setText("arXiv:1811.01882, not-an-id")
            w.papers.add_typed()
            assert w.papers.count() == 1 and w.pdf_edit.text() == "not-an-id"
            w.pdf_edit.setText("")
            w.papers.add_items([PDF])
            assert "Search for 2 values only in 2 papers" == w.mode_label.text()
            assert w.run_btn.text() == "Search 2 papers"
            w.words_edit.setText("EXOFAST")
            assert w.tables_box.isChecked() and w.tables_box.isEnabled()           # whole tables by default
            w.whole_box.setChecked(True)
            assert not w.tables_box.isEnabled()                                     # whole paper covers them
            w.whole_box.setChecked(False)
            assert w.run_btn.isEnabled()
            w.run_btn.click()
            assert not w.run_btn.isEnabled() and not w.pack_combo.isEnabled()       # locked while searching
            for _ in range(600):
                if not w.focused_run.running:
                    break
                _pump()
            assert "Done:" in w.status.text(), w.status.text()
            t = w.search_table
            assert t.rowCount() == 2 and len(calls) == 1
            assert w.tabs.currentIndex() == w.search_index and w.tabs.isTabVisible(w.search_index)
            headers = [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())]
            assert headers == ["Paper", "Planetary system", "Planet", "Result", "pl_fitsoftware", "pl_fitexofastver",
                               "Read from"]                                     # the pack's row words
            by_result = {t.item(r, 3).text(): r for r in range(2)}
            found = by_result["Found"]
            assert (t.item(found, 4).text(), t.item(found, 5).text()) == ("EXOFASTv2", "2")
            assert "using EXOFASTv2" in t.item(found, 5).toolTip()                 # the quote on hover
            assert "Not mentioned (no API call)" in by_result
            assert sorted(w.papers.table.item(r, 1).text() for r in range(2)) == ["Found", "Not mentioned (no API call)"]
            assert w.open_csv_btn.isEnabled() and w.pack_combo.isEnabled() and w.retry_btn.isHidden()
            _screenshot(w, "focused_search")
            w.close()
    finally:
        packs.activate("prebiotic_chemistry")

class SkipReview(QObject):
    """Stands in for FigureReviewDialog in the queue: opens, then skips every figure."""
    finished = Signal(int)
    figure_saved = Signal(object)
    figure_saved_as = Signal(str, object)
    suggestions_changed = Signal(int, int)
    opened, papers = [], []
    def __init__(self, figures, columns, plan_bridge=None, parent=None, **_):
        super().__init__()
        self.figures, self.digitized, self.skipped = list(figures), [], [f.figure_id for f in figures]
    def add_figures(self, figures, papers=None):
        self.figures += figures
        SkipReview.papers += sorted(set((papers or {}).values()))
    def saved_items(self): return []
    def setWindowTitle(self, title): SkipReview.opened.append(title)
    def set_paper(self, text): SkipReview.papers.append(text)
    def set_background_status(self, text): pass
    def attach_progress(self, widget): pass
    def show(self): QTimer.singleShot(50, lambda: self.finished.emit(0))
    def isMinimized(self): return False
    def raise_(self): pass
    def activateWindow(self): pass


def test_several_papers_from_the_main_page():
    """A full extraction of several papers from the main page: papers read first, each paper's figures
    reviewed as it's read, the rest without the user, then a combined CSV; each paper's results selectable."""
    from parameter_extractor.gui import figure_dialog
    from test_paper_queue import EDER, TRUMAN, routed_send
    if not (EDER.is_file() and TRUMAN.is_file()):
        print("SKIP: needs eder1994.pdf and truman2024.pdf"); return
    keys = FakeKeyStore()
    SkipReview.opened, SkipReview.papers = [], []
    with tempfile.TemporaryDirectory() as tmp, patch.object(api_client, "_send", routed_send), \
            patch.object(main_window, "key_store", keys), patch.object(figure_dialog, "FigureReviewDialog", SkipReview):
        w = _window(keys, Path(tmp))
        w.show(); _pump()
        w.key_edit.setText("x")
        w.papers.add_items([EDER, TRUMAN])
        assert w.multi_widget.isVisible() and w.run_btn.text() == "Extract data from 2 papers"
        assert w.mode_label.text().startswith("Full extraction of 2 papers")
        w.review_variables_box.setChecked(False)              # unattended to the end
        import threading
        from parameter_extractor.paper_queue import PaperQueue
        built_on, finish_paper = [], PaperQueue.finish_paper
        def recorded(self, paper, review=None):                # the datasets are built off the window's thread
            built_on.append(threading.current_thread() is threading.main_thread())
            return finish_paper(self, paper, review=review)
        w.run_btn.click()
        assert w.queue_run.running and not w.run_btn.isEnabled() and not w.skip_figures_btn.isHidden()
        qv, seen_steps = w.queue_view, set()
        w.queue_run.queue.finish_paper = recorded.__get__(w.queue_run.queue)
        assert qv.isVisible() and not w.run_view.isVisible()
        for _ in range(1200):
            if w.queue_run.summary:
                break
            if qv.focus is not None:
                seen_steps.add(qv.focus.label)
                assert qv.steps[id(qv.focus)].isVisible() and qv.focus.label in qv.heading.text()
            _pump()
        s = w.queue_run.summary
        assert s, w.status.text()
        assert built_on == [False, False], built_on
        # the queue's display: both papers folded into the done chip, each paper's steps followed in turn
        assert seen_steps and set(qv.steps) == {id(p) for p in w.queue_run.queue.papers}
        assert [z for z, _ in qv.papers.zones()] == ["plan"] and all(n.state == "done" for n in qv.papers.nodes())
        assert "2 of 2 done" in qv.line.text(), qv.line.text()
        qv.finish(); qv.papers.set_finished(False)
        assert qv.papers.zones()[0][0] == "done" and qv.papers._stack.label == "2 done"
        qv.papers.set_finished(True)
        # one overview for the queue (another only if the first was finished before a paper was read)
        assert SkipReview.opened and set(SkipReview.opened) == {"Figures -- the queue's papers"}, SkipReview.opened
        # each paper's figures under its name, its place in the queue first
        assert any(t.startswith("Paper 1 of 2 · eder1994") for t in SkipReview.papers), SkipReview.papers
        assert any(t.startswith("Paper 2 of 2 · truman2024") for t in SkipReview.papers), SkipReview.papers
        statuses = [w.papers.table.item(r, 1).text() for r in range(2)]
        assert statuses[0].startswith("Done, 42 rows, 0/5 figures digitized"), statuses
        assert statuses[1].startswith("Done"), statuses
        assert Path(s["csv"]).is_file() and w.pack_combo.isEnabled() and w.skip_figures_btn.isHidden()
        assert w.rows_table.rowCount() == 42                    # the first paper's results shown
        # the run as a whole: its tab, a line per paper; double-clicking one shows that paper
        assert w.tabs.isTabVisible(w.queue_index)
        text = w.queue_summary.toPlainText()
        assert "2 papers" in text and "2 of 2 papers done" in text and f"{s['rows']:,} rows" in text, text
        assert w.queue_summary.table.rowCount() == 2 and w.queue_summary.table.item(1, 1).text() == "truman2024"
        w.queue_summary.on_paper(1)
        _pump()
        assert w.rows_table.rowCount() == s["rows"] - 42
        w.queue_summary.on_paper(0)
        _pump()
        w.papers.table.selectRow(1)
        _pump()
        assert w.rows_table.rowCount() == s["rows"] - 42        # the second paper's
        _screenshot(w, "several_papers")
        w.close()



def test_figure_clock_counts_only_time_with_input():
    """Time on a figure: all of it while its editor is shown, and the part with input (a pause longer than IDLE_S
    is the reviewer away, not counted); figures apart; the minutes per paper in the queue's papers.csv."""
    from parameter_extractor.gui.figure_dialog import FigureClock
    from parameter_extractor.paper_queue import digitizing_minutes
    from parameter_extractor.schemas.figures import DigitizedFigure
    clock = FigureClock()
    clock.start("Fig. 1")
    t0 = clock._last
    for dt in (5, 10, 15):                       # clicks 5 s apart
        clock.note_input(t0 + dt)
    clock.note_input(t0 + 15 + FigureClock.IDLE_S + 30)     # back after a long pause: not counted
    clock.note_input(t0 + 15 + FigureClock.IDLE_S + 32)
    assert clock.times("Fig. 1")[1] == 17.0
    clock.start("Fig. 2")                        # another figure: its own count; the first one's open time kept
    assert clock.times("Fig. 2")[1] == 0 and "Fig. 1" in clock.open_s
    clock.stop()
    assert clock.current is None and not clock._watching
    figs = [DigitizedFigure(figure_id="Fig. 1", number=1, page=1, caption="", render_scale=1, page_image="",
                            time_open_s=600, time_active_s=300),
            DigitizedFigure(figure_id="Fig. 2", number=2, page=1, caption="", render_scale=1, page_image="",
                            time_open_s=120, time_active_s=60),
            DigitizedFigure(figure_id="Fig. 3", number=3, page=1, caption="", render_scale=1, page_image="",
                            auto_digitized=True)]                  # read automatically: no time
    assert digitizing_minutes(figs) == (12.0, 6.0)
    assert digitizing_minutes(figs[2:]) == ("", "")


def test_queue_without_review_reads_figures_automatically():
    """A queue from the window with figure review off and 'Read simple plots automatically' on: each paper's
    figures go to automatic reading (every figure's suggestions asked, the easy ones kept; as the command line's
    --auto-figures) instead of all being skipped."""
    from parameter_extractor import pipeline
    from parameter_extractor.gui import figure_dialog
    from test_paper_queue import EDER, TRUMAN, routed_send
    if not (EDER.is_file() and TRUMAN.is_file()):
        print("SKIP: needs eder1994.pdf and truman2024.pdf"); return
    keys, read = FakeKeyStore(), []

    def fake_auto(ex, only=None):
        read.append((Path(ex.ctx.run_dir).name.split("_")[0], len(ex.figures), only))
        return [], [f.figure_id for f in ex.figures]
    SkipReview.opened = []
    with tempfile.TemporaryDirectory() as tmp, patch.object(api_client, "_send", routed_send), \
            patch.object(main_window, "key_store", keys), patch.object(figure_dialog, "FigureReviewDialog", SkipReview), \
            patch.object(pipeline, "auto_digitize_figures", fake_auto):
        w = _window(keys, Path(tmp))
        w.show(); _pump()
        w.key_edit.setText("x")
        w.papers.add_items([EDER, TRUMAN])
        w.review_variables_box.setChecked(False)
        w.dont_stop_box.setChecked(True)
        w.auto_figures_box.setChecked(True)
        w.run_btn.click()
        for _ in range(1200):
            if w.queue_run.summary:
                break
            _pump()
        assert w.queue_run.summary, w.status.text()
        assert SkipReview.opened == [], SkipReview.opened      # no review window
        papers = {name: (n, only) for name, n, only in read}
        assert papers.get("eder1994") == (5, None), read        # every paper with figures read once
        assert all(n > 0 for n, _ in papers.values()) and len(read) == len(papers)
        statuses = [w.papers.table.item(r, 1).text() for r in range(2)]
        assert statuses[0].startswith("Done, 42 rows, 0/5 figures digitized"), statuses
        w.auto_figures_box.setChecked(False)
        w.dont_stop_box.setChecked(False)
        w.close()



def _review_groups(known_column):
    """Two lines: a compound whose suggested column exists (its values with a unit written with what it was
    measured in), and a new parameter."""
    from parameter_extractor.ingestion.new_variables import group_new_variables
    from parameter_extractor.schemas.variables import NewVariable
    return group_new_variables([
        NewVariable(kind="species", name="Gly", alias_name="initial Gly", proposed_column=known_column, value=0.454,
                    unit="µmol mL-1/sample", set_label="Run 1", origin="chemistry", quote="350 C 0.4540"),
        NewVariable(kind="parameter", name="stirring rate", alias_name="stirring rate",
                    proposed_column="stirring_rate_rpm", value=300, unit="rpm", set_label="Run 1",
                    origin="methodology")])


def test_review_merges_converts_and_keeps_edits():
    """The new-variable review: 'Merge each with its similar column'; a concentration written 'µmol mL-1/sample'
    stored in an mM column; a typed value kept (a bare number in the column's unit); a new column's suggested name
    back when switching from Existing column to New column."""
    from parameter_extractor.gui.variable_review import VariableReviewDialog
    from parameter_extractor.registry import VariableRegistry
    with tempfile.TemporaryDirectory() as tmp:
        registry = VariableRegistry(Path(tmp) / "r.json")
        known = next(c for c in registry.known_columns() if c.startswith("initial_") and c.endswith("_aq_mM"))
        groups = _review_groups(known)
        dlg = VariableReviewDialog(groups, [], registry)
        dlg.show(); _pump()
        row = {g.name: r for r, g in enumerate(dlg.groups)}
        gly, stir = row["Gly"], row["stirring rate"]
        assert dlg.single_similar(gly) == known and dlg.merge_btn.isEnabled()
        dlg.merge_btn.click()
        d = {x.alias_name: x for x in dlg.decisions()}
        assert (d["initial Gly"].action, d["initial Gly"].column) == ("existing_column", known)
        assert d["stirring rate"].action == "ignore"                       # no similar column: left as it was
        assert not [p for p in dlg.problems() if "Gly" in p]               # 0.454 µmol mL-1/sample -> 0.454 mM
        dlg.table.selectRow(dlg._table_row[gly]); _pump()
        assert dlg.values_table.item(0, 3).text().startswith("0.454")

        dlg.set_action(stir, "new_column")
        assert dlg.column_boxes[stir].currentText() == "stirring_rate_rpm"
        dlg.set_action(stir, "existing_column", known)                     # tried an existing column ...
        dlg.set_action(stir, "new_column")                                 # ... and back: its own name again
        assert dlg.column_boxes[stir].currentText() == "stirring_rate_rpm"

        dlg.table.selectRow(dlg._table_row[stir]); _pump()
        t = dlg.values_table
        assert (t.item(0, 1).text(), t.item(0, 2).text()) == ("300", "rpm")     # number and unit apart
        t.item(0, 1).setText("250")                                        # typed: kept, with the unit beside it
        _pump()
        v = dlg.groups[stir].values[0]
        assert (v.value, v.unit) == (250.0, "rpm") and t.item(0, 1).text() == "250"
        t.item(0, 2).setText("")                                           # no unit: the column's own
        _pump()
        assert (v.value, v.unit, v.value_text) == (250.0, None, None)
        t.item(0, 1).setText("280 rpm")                                    # a number and a unit typed together
        _pump()
        assert (v.value, v.unit) == (280.0, "rpm") and t.item(0, 2).text() == "rpm"

        # a unit the app doesn't know: red, and the value isn't converted until it's corrected
        dlg.table.selectRow(dlg._table_row[gly]); _pump()
        g = dlg.groups[gly].values[0]
        g.value, g.unit, g.value_text = None, None, "0.43 umol -1mL/solution"
        dlg._show_values(gly); _pump()
        assert (t.item(0, 1).text(), t.item(0, 2).text()) == ("0.43", "umol -1mL/solution")
        assert t.item(0, 2).foreground().color() != t.item(0, 1).foreground().color()
        assert [p for p in dlg.problems() if "Gly" in p]                   # can't be converted to mM yet
        t.item(0, 2).setText("µmol/mL")
        _pump()
        assert (g.value, g.unit) == (0.43, "µmol/mL") and not [p for p in dlg.problems() if "Gly" in p]
        assert t.item(0, 3).text().startswith("0.43")                       # stored as 0.43 mM
        dlg.close()


def test_review_finds_the_same_quantity_in_another_unit():
    """A suggested column that an existing one holds in another unit: named first under Similar existing, merged
    by the button when the values convert (K -> °C), named but left alone when they don't (mg vs mM)."""
    from parameter_extractor.gui.variable_review import VariableReviewDialog
    from parameter_extractor.ingestion.new_variables import group_new_variables
    from parameter_extractor.ingestion.observations import unit_for_column
    from parameter_extractor.registry import VariableRegistry
    from parameter_extractor.schemas.variables import NewVariable
    with tempfile.TemporaryDirectory() as tmp:
        registry = VariableRegistry(Path(tmp) / "r.json")
        celsius = next(c for c in registry.known_columns() if c.endswith("_temperature_C")
                       and unit_for_column(c) == "°C")
        molar = next(c for c in registry.known_columns() if c.startswith("initial_") and c.endswith("_aq_mM"))
        kelvin, mass = celsius[:-1] + "K", molar[:-2] + "mg"
        groups = group_new_variables([
            NewVariable(kind="parameter", name="temperature in kelvin", alias_name="temperature in kelvin",
                        proposed_column=kelvin, value=353.15, unit="K", set_label="Run 1", origin="methodology"),
            NewVariable(kind="species", name="X", alias_name="initial X mg", proposed_column=mass, value=12,
                        unit="mg", set_label="Run 1", origin="chemistry")])
        dlg = VariableReviewDialog(groups, [], registry)
        dlg.show(); _pump()
        row = {g.alias_name: r for r, g in enumerate(dlg.groups)}
        k, m = row["temperature in kelvin"], row["initial X mg"]
        from parameter_extractor.gui.variable_review import SIMILAR_COL
        hint = lambda r: dlg.table.item(dlg._table_row[r], SIMILAR_COL).text()       # noqa: E731
        assert hint(k).startswith(f"{celsius} (in °C)"), hint(k)
        assert hint(m).startswith(f"{molar} (in mM; doesn't convert: mass vs concentration)"), hint(m)
        assert dlg.similar_columns[k][0] == celsius and dlg.single_similar(k) == celsius
        assert dlg.single_similar(m) == ""
        dlg.merge_btn.click()
        d = {x.alias_name: x for x in dlg.decisions()}
        assert (d["temperature in kelvin"].action, d["temperature in kelvin"].column) == ("existing_column", celsius)
        assert d["initial X mg"].action == "ignore"
        dlg.table.selectRow(dlg._table_row[k]); _pump()
        assert dlg.values_table.item(0, 3).text().startswith("80"), dlg.values_table.item(0, 3).text()
        assert not dlg.problems()
        dlg.close()


def test_the_build_button_says_what_is_left_out():
    """Every line starts as "Don't add": the build button says so ('Build without these 2'), follows the choices,
    and 'Add all as suggested' sets every line to be added."""
    from parameter_extractor.gui.variable_review import VariableReviewDialog
    from parameter_extractor.registry import VariableRegistry
    with tempfile.TemporaryDirectory() as tmp:
        registry = VariableRegistry(Path(tmp) / "r.json")
        known = next(c for c in registry.known_columns() if c.startswith("initial_") and c.endswith("_aq_mM"))
        dlg = VariableReviewDialog(_review_groups(known), [], registry)
        assert dlg.left_out() == 2 and dlg.build_btn.text() == "Build without these 2", dlg.build_btn.text()
        dlg.set_action(0, "existing_column", known)
        assert dlg.build_btn.text() == "Build, leaving out 1"
        dlg.suggest_btn.click()
        assert dlg.left_out() == 0 and dlg.build_btn.text() == "Build dataset"
        dlg.none_btn.click()
        assert dlg.build_btn.text() == "Build without these 2"
        dlg.done(0)


def test_quitting_during_the_review_decides_nothing():
    """The app quitting while the new-variable review is open closes it without recording 'Don't add' for every
    line: the build stops (a cancellation), so Resume asks again."""
    from PySide6.QtCore import QTimer
    from parameter_extractor.errors import RunCancelledError
    from parameter_extractor.registry import VariableRegistry
    with tempfile.TemporaryDirectory() as tmp:
        w = _window(FakeKeyStore(), Path(tmp))
        registry = VariableRegistry(Path(tmp) / "r.json")
        known = next(c for c in registry.known_columns() if c.startswith("initial_") and c.endswith("_aq_mM"))
        seen = []
        def quit_now():
            if w._variable_review is None:
                QTimer.singleShot(50, quit_now)
                return
            seen.append(w._variable_review)
            with patch.object(type(w), "_busy", True), patch.object(main_window.QMessageBox, "question", lambda *a, **k: main_window.QMessageBox.StandardButton.Yes):
                w.close()                         # Stop it and quit? Yes
        QTimer.singleShot(50, quit_now)
        try:
            w._review_new_variables(_review_groups(known), [], registry)
        except RunCancelledError:
            pass
        else:
            raise AssertionError("the review returned decisions after the app quit")
        assert seen and w._variable_review is None and w._quitting
        w._close_when_done = False
        w.deleteLater()


def test_queue_review_window_deleted_before_the_build():
    """The queue's review window is deleted by Qt as soon as it closes, before the build thread starts: left to
    Python's garbage collector (it sits in reference cycles), it was deleted at whatever moment a collection ran
    during the build, and the app crashed."""
    import gc
    import threading
    from types import SimpleNamespace
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent, QTimer
    from PySide6.QtWidgets import QLabel, QWidget
    from parameter_extractor.gui.multi_runs import QueueRun
    from parameter_extractor.registry import VariableRegistry
    with tempfile.TemporaryDirectory() as tmp:
        registry = VariableRegistry(Path(tmp) / "r.json")
        known = next(c for c in registry.known_columns() if c.startswith("initial_") and c.endswith("_aq_mM"))
        main = QWidget()
        main.status, main.notifier, main.tour = QLabel(main), SimpleNamespace(notify=lambda *a, **k: None), None
        papers = [SimpleNamespace(label=f"p{n}") for n in (1, 2)]
        built = threading.Event()
        seen = []
        run = SimpleNamespace(main=main, queue=SimpleNamespace(papers=papers, cancel_event=threading.Event()),
                              paper_line=lambda p: f"A title · {p.label}", _build_thread=None,
                              _build_all=lambda reviewed: (gc.collect(), built.set()))
        def close():
            m = APP.activeModalWidget()
            if m is None:
                QTimer.singleShot(50, close)
                return
            seen.append(m)
            m.done(0)                   # closed (reject() would ask first)
        QTimer.singleShot(50, close)
        QueueRun._review_all(run, [(p, (_review_groups(known), [], registry)) for p in papers])
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert seen and not shiboken6.isValid(seen[0]), "the review window outlived its review"
        assert built.wait(10)
        gc.collect()
        main.deleteLater()


def test_one_review_window_for_every_paper():
    """A queue's new variables in one window: papers listed, ◀ / ▶ between them, a choice remembered on one paper
    taken over by the next paper opened, nothing built until 'Build the datasets'; an unopened paper passes on
    only what it took over."""
    from parameter_extractor.gui import queue_review
    from parameter_extractor.gui.queue_review import PaperReview, QueueReviewDialog
    from parameter_extractor.registry import VariableRegistry
    with tempfile.TemporaryDirectory() as tmp:
        registry = VariableRegistry(Path(tmp) / "r.json")
        known = next(c for c in registry.known_columns() if c.startswith("initial_") and c.endswith("_aq_mM"))
        papers = [PaperReview(heading=f"Paper {n} of 3 · p{n} · A title", short=f"{n}. p{n}", name=f"paper {n} (p{n})",
                              groups=_review_groups(known), unfound=[], registry=registry) for n in (1, 2, 3)]
        dlg = QueueReviewDialog(papers)
        dlg.show(); _pump()
        assert dlg.list.count() == 3 and dlg.current() == 0 and not dlg.prev_btn.isEnabled()
        first = dlg.page(0)
        assert first.paper_line.text() == "A title" and first.build_btn.isHidden()
        assert [dlg.state(i) for i in range(3)] == [queue_review.OPEN, queue_review.NEW, queue_review.NEW]
        stir = next(r for r, g in enumerate(first.groups) if g.name == "stirring rate")
        first.set_action(stir, "new_column")
        first.remember_boxes[stir].setChecked(True)
        dlg.next_btn.click(); _pump()
        second = dlg.page(1)
        assert dlg.current() == 1 and dlg.stack.currentWidget() is second
        s2 = next(r for r, g in enumerate(second.groups) if g.name == "stirring rate")
        assert second.decisions()[s2].action == "new_column"
        assert second.decisions()[s2].column == "stirring_rate_rpm"
        from parameter_extractor.gui.variable_review import SIMILAR_COL
        assert second.table.item(second._table_row[s2], SIMILAR_COL).text().startswith("as chosen for paper 1 (p1)")
        assert sum(d.action != "ignore" for d in second.decisions()) == 1    # only what was remembered
        assert [dlg.state(i) for i in range(3)] == [queue_review.REVIEWED, queue_review.OPEN, queue_review.NEW]
        assert dlg.tally.text() == "1 of 3 reviewed · 1 not opened yet"
        # moving by clicking a card marks nothing; Next (and Tab) does; the mark is a toggle of its own
        dlg.list.setCurrentRow(0); _pump()
        assert dlg.state(1) == queue_review.OPEN
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        card = dlg.list.itemDelegate()
        rect = dlg.list.visualItemRect(dlg.list.item(1))
        mark = card.mark_rect(rect, dlg.list.font()).center().toPoint()
        QTest.mouseClick(dlg.list.viewport(), Qt.MouseButton.LeftButton, pos=mark); _pump()
        assert dlg.state(1) == queue_review.REVIEWED and dlg.current() == 0       # ticked; the paper shown stays
        QTest.mouseClick(dlg.list.viewport(), Qt.MouseButton.LeftButton, pos=mark); _pump()
        assert dlg.state(1) == queue_review.OPEN                                    # unticked
        QTest.mouseClick(dlg.list.viewport(), Qt.MouseButton.LeftButton,
                         pos=QPoint(rect.center().x() + 60, rect.center().y())); _pump()
        assert dlg.current() == 1, dlg.current()                                    # the card itself: opened
        dlg.list.setCurrentRow(0); _pump()
        dlg.activateWindow(); dlg.list.setFocus(); _pump()
        QTest.keyClick(dlg.list, Qt.Key.Key_Tab); _pump()
        assert dlg.current() == 1 and dlg.state(0) == queue_review.REVIEWED
        QTest.keyClick(dlg.focusWidget() or dlg, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier); _pump()
        assert dlg.current() == 0
        dlg.next_btn.click(); _pump()
        asked = []
        with patch.object(dlg, "_ask", lambda text: asked.append(text) or False):
            dlg.build_btn.click(); _pump()                                   # asked first: kept reviewing
        assert dlg.isVisible() and "You have opened 2 of them. The 1 not opened" in asked[0]
        with patch.object(dlg, "_ask", lambda text: True):
            dlg.build_btn.click(); _pump()
        assert dlg.result() == dlg.DialogCode.Accepted
        assert len(papers[0].decisions) == 2                                 # opened: every line decided
        assert [d.alias_name for d in papers[2].decisions] == ["stirring rate"]   # unopened: what it took over


if __name__ == "__main__":
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn):
                fn()
                print(f"PASS: {name}")
        print("All offline GUI tests passed.")
    finally:
        QSettings().clear()
