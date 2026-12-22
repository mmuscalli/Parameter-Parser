"""
Two helpers of the research-area editor, each a review window -- nothing changes until Apply:

  CompoundSetupDialog  'Find compounds…': compound_setup.find_compounds -- LOCAL (column names, the draft's surveys,
                       description examples) + PubChem's free name lookups, no model. Lists the compounds found (CID,
                       PubChem title, the columns they'll get, where they were found) and the parameters the chemistry
                       step replaces, each with a tick; Apply rewrites the pack (chemistry step on, prompt copied).
  AdditionsDialog      'Suggest additions from papers…': pack_drafting.suggest_additions -- a cheap survey of each new
                       sample paper (Haiku) + one request comparing them with the pack (Sonnet). Lists the suggested
                       parameters, stages, categories, rules and compounds with a tick each; Apply writes the ticked
                       ones (compounds looked up on PubChem).
"""
from __future__ import annotations
import threading
from pathlib import Path
from typing import Callable, Optional

from parameter_extractor.gui.widgets import mute  # noqa: E402
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from parameter_extractor.gui.widgets import style_rows, fit_to_screen


def _hint(text: str) -> QLabel:
    label = QLabel(text, wordWrap=True)
    mute(label)
    return label


def _checked_item(text: str, on: bool) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setFlags((item.flags() | Qt.ItemFlag.ItemIsUserCheckable) & ~Qt.ItemFlag.ItemIsEditable)
    item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
    return item


def _plain(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
    item.setToolTip(text)
    return item


def _table(headers) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    t.horizontalHeader().setStretchLastSection(True)
    style_rows(t)
    return t


# ---- compounds -----------------------------------------------------------------------------------------------------

class CompoundSetupDialog(QDialog):
    """Review what compound_setup found; `applied` lists what was done after Apply."""

    def __init__(self, folder: Path, parent=None, pubchem_path: Optional[Path] = None, lookups: bool = True):
        super().__init__(parent)
        from parameter_extractor import compound_setup
        from parameter_extractor.pack_editing import PackDraft
        self.folder, self.applied, self.problems = Path(folder), [], []
        self.setWindowTitle("Find compounds and tidy column names")
        fit_to_screen(self, 1080, 720)
        v = QVBoxLayout(self)
        v.addWidget(_hint("Compounds named in this data pack's columns, in its sample papers' examples and in its "
                          "parameter descriptions -- found by the app itself and identified on PubChem (free; only the "
                          "names are sent). Applying switches the chemistry step on: it records every dissolved "
                          "compound in its own column ('initial_MgCl2_aq_mM', 'sampled_UMP_aq_%yield'), matched to the "
                          "compounds below by name and PubChem identity, so the parameters ticked below aren't needed. "
                          "Untick anything that isn't right."))
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            pubchem = None
            if lookups:
                from parameter_extractor.pubchem import PubChem
                from parameter_extractor.registry import default_pubchem_cache_path
                pubchem = PubChem(pubchem_path or default_pubchem_cache_path())
            self.pubchem = pubchem
            self.plan = compound_setup.find_compounds(PackDraft.load(self.folder), pubchem)
        finally:
            QApplication.restoreOverrideCursor()
        if self.plan.note:
            v.addWidget(_hint(self.plan.note))
        v.addWidget(QLabel(f"<b>Compounds ({len(self.plan.compounds)})</b>"))
        self.compound_table = _table(["Compound", "PubChem CID", "PubChem name", "Columns", "Found in"])
        for c in self.plan.compounds:
            r = self.compound_table.rowCount()
            self.compound_table.insertRow(r)
            self.compound_table.setItem(r, 0, _checked_item(c.name, c.include))
            self.compound_table.setItem(r, 1, _plain(str(c.cid) if c.cid else "not on PubChem"))
            self.compound_table.setItem(r, 2, _plain(c.title))
            self.compound_table.setItem(r, 3, _plain(", ".join(c.columns())))
            self.compound_table.setItem(r, 4, _plain("; ".join(c.sources)))
        self.compound_table.setColumnWidth(0, 170)
        self.compound_table.setColumnWidth(1, 100)
        self.compound_table.setColumnWidth(2, 190)
        self.compound_table.setColumnWidth(3, 280)
        v.addWidget(self.compound_table, 2)
        v.addWidget(QLabel(f"<b>Parameters the chemistry step replaces ({len(self.plan.replacements)})</b>"))
        self.replace_table = _table(["Parameter", "Why"])
        for rep in self.plan.replacements:
            r = self.replace_table.rowCount()
            self.replace_table.insertRow(r)
            self.replace_table.setItem(r, 0, _checked_item(rep.column, rep.include))
            self.replace_table.setItem(r, 1, _plain(rep.reason))
        self.replace_table.setColumnWidth(0, 280)
        v.addWidget(self.replace_table, 1)
        v.addWidget(QLabel(f"<b>Column names changed to the app's conventions ({len(self.plan.renames)})</b>"))
        self.rename_table = _table(["Column", "Becomes", "Why"])
        for rn in self.plan.renames:
            r = self.rename_table.rowCount()
            self.rename_table.insertRow(r)
            self.rename_table.setItem(r, 0, _checked_item(rn.column, rn.include))
            self.rename_table.setItem(r, 1, _plain(rn.new or "(removed: duration_hr)"))
            self.rename_table.setItem(r, 2, _plain(rn.reason))
        self.rename_table.setColumnWidth(0, 260)
        self.rename_table.setColumnWidth(1, 220)
        v.addWidget(self.rename_table, 1)
        if self.plan.not_identified:
            v.addWidget(_hint("Not identified as compounds (left alone): " + ", ".join(self.plan.not_identified)))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.apply_btn = buttons.addButton("Apply", QDialogButtonBox.ButtonRole.AcceptRole)
        self.apply_btn.setEnabled(not self.plan.empty)
        if self.plan.empty:
            v.addWidget(_hint("No compounds found in this data pack's columns, and its column names already follow "
                              "the app's conventions."))
        buttons.accepted.connect(self.apply)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    def apply(self) -> None:
        from parameter_extractor import compound_setup
        for r, c in enumerate(self.plan.compounds):
            c.include = self.compound_table.item(r, 0).checkState() == Qt.CheckState.Checked
        for r, rep in enumerate(self.plan.replacements):
            rep.include = self.replace_table.item(r, 0).checkState() == Qt.CheckState.Checked
        for r, rn in enumerate(self.plan.renames):
            rn.include = self.rename_table.item(r, 0).checkState() == Qt.CheckState.Checked
        _, self.applied, self.problems = compound_setup.set_up_compounds(self.folder, self.pubchem, plan=self.plan)
        self.accept()


# ---- additions -----------------------------------------------------------------------------------------------------

from parameter_extractor.gui.run_progress import JobStatus, ProgressBar  # noqa: E402
from parameter_extractor.run_context import activity_for  # noqa: E402

class _Signals(QObject):
    progress = Signal(int, int, str)
    done = Signal(object)
    activity = Signal(object)          # run_context.ProgressEvent of a request (gui/run_progress.JobStatus)


KIND_LABELS = {"parameter": "Parameter", "stage": "New step", "category": "New category", "rule": "Rule",
               "compound": "Compound"}


class AdditionsDialog(QDialog):
    """Sample papers -> suggestions -> the ticked ones written into the pack; `applied` after Apply."""

    def __init__(self, folder: Path, config: Callable, parent=None):
        super().__init__(parent)
        from parameter_extractor.gui.paper_list import PaperListPanel
        self.folder, self._config, self.applied, self.problems = Path(folder), config, [], []
        self.result_ = None
        self._cancel = None
        self.setWindowTitle("Suggest additions from papers")
        fit_to_screen(self, 1100, 760)
        v = QVBoxLayout(self)
        v.addWidget(_hint("Add a few papers this data pack hasn't been tuned on. Each is surveyed cheaply for the "
                          "variables it reports (Claude Haiku, a few cents a paper), then one request (Claude Sonnet) "
                          "compares them with the data pack and suggests what's missing: parameters, steps, "
                          "categories, rules and compounds. Nothing changes until you Apply the ticked suggestions."))
        self.papers = PaperListPanel()
        self.papers.setMaximumHeight(200)
        v.addWidget(self.papers)
        row = QHBoxLayout()
        self.run_btn = QPushButton("Get suggestions", clicked=self.run)
        row.addWidget(self.run_btn)
        self.passes_combo = QComboBox()
        for n, text in ((1, "1 survey pass"), (2, "2 survey passes, merged"), (3, "3 survey passes, merged")):
            self.passes_combo.addItem(text, n)
        self.passes_combo.setToolTip("How many times each paper is surveyed (Claude Haiku, about a cent or two a pass "
                                     "per paper); the variables and compounds of all passes are merged.")
        self.passes_combo.setCurrentIndex(max(0, self.passes_combo.findData(
            QSettings().value("draft/survey_passes", 2, type=int))))
        row.addWidget(self.passes_combo)
        self.tidy_box = QCheckBox("App's naming conventions")
        self.tidy_box.setToolTip("Suggested names for quantities the app already has a convention for are changed to it "
                                 "(pH -> initial_pH, reaction temperature -> initial_temperature_C, ...), local.")
        self.tidy_box.setChecked(QSettings().value("draft/tidy_names", True, type=bool))
        row.addWidget(self.tidy_box)
        self.progress = ProgressBar(visible=False)
        row.addWidget(self.progress, 1)
        v.addLayout(row)
        self.status = _hint("")
        v.addWidget(self.status)
        self.job = JobStatus(bar=self.progress)          # the requests' activity and a clock while it works
        v.addWidget(self.job)
        self.table = _table(["Suggestion", "Type", "Details", "Papers", "Why"])
        self.table.setColumnWidth(0, 250)
        self.table.setColumnWidth(1, 100)
        self.table.setColumnWidth(2, 420)
        self.table.setColumnWidth(3, 60)
        v.addWidget(self.table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.apply_btn = buttons.addButton("Apply ticked suggestions", QDialogButtonBox.ButtonRole.AcceptRole)
        self.apply_btn.setEnabled(False)
        buttons.accepted.connect(self.apply)
        buttons.rejected.connect(self._cancel_or_close)
        v.addWidget(buttons)

    def run(self) -> None:
        from parameter_extractor import pack_drafting
        items = self.papers.items()
        if not items:
            self.status.setText("Add a few sample papers first.")
            return
        config = self._config()
        if config.needs_api_key and not config.api_key:
            self.status.setText("This reads the papers with the API: add your Anthropic API key in Models › Anthropic "
                                "API first (or choose a model server's profile there).")
            return
        self._cancel = threading.Event()
        self._signals = _Signals()
        self._signals.progress.connect(self._on_progress)
        self._signals.done.connect(self._on_done)
        self._signals.activity.connect(self.job.activity)
        self.run_btn.setEnabled(False)
        self.papers.set_locked(True)
        self.job.start(local=bool(getattr(config, "is_local", False)))

        passes, tidy = self.passes_combo.currentData(), self.tidy_box.isChecked()
        QSettings().setValue("draft/survey_passes", passes)
        QSettings().setValue("draft/tidy_names", tidy)

        def work():
            try:
                with activity_for(self._cancel, self._signals.activity.emit):
                    result = pack_drafting.suggest_additions(self.folder, items, config,
                                                             on_progress=self._signals.progress.emit,
                                                             cancel_event=self._cancel, passes=passes, tidy=tidy)
            except BaseException as e:
                result = e
            self._signals.done.emit(result)
        threading.Thread(target=work, daemon=True, name="pack-additions").start()

    def _on_progress(self, done: int, total: int, message: str) -> None:
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(done)
        self.status.setText(message)

    def _on_done(self, result) -> None:
        self._cancel = None
        self.run_btn.setEnabled(True)
        self.papers.set_locked(False)
        self.job.stop()
        if isinstance(result, BaseException):
            from parameter_extractor.errors import RunCancelledError
            self.status.setText("Cancelled." if isinstance(result, RunCancelledError) else str(result))
            return
        self.result_ = result
        self.show_suggestions(result)

    def show_suggestions(self, result) -> None:
        self.result_ = result
        self.table.setRowCount(0)
        for s in result.suggestions:
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setItem(r, 0, _checked_item(s.title, s.include))
            self.table.setItem(r, 1, _plain(KIND_LABELS.get(s.kind, s.kind)))
            self.table.setItem(r, 2, _plain(s.detail))
            self.table.setItem(r, 3, _plain(str(s.papers) if s.papers else ""))
            self.table.setItem(r, 4, _plain(s.reason))
        surveyed = sum(1 for p in result.papers if p.survey)
        failed = [f"{p.name} ({p.error or 'no variables'})" for p in result.papers if not (p.survey and
                                                                                           p.survey.variables)]
        self.status.setText(f"{len(result.suggestions)} suggestion(s) from {surveyed} paper(s), ${result.cost_usd:.3f}."
                            + (f" Not read: {', '.join(failed)}." if failed else "")
                            + (f" Already covered: {', '.join(result.left_out[:8])}." if result.left_out else "")
                            + (f" Notes: {result.notes}" if result.notes else ""))
        self.apply_btn.setEnabled(bool(result.suggestions))

    def apply(self) -> None:
        from parameter_extractor import pack_drafting
        from parameter_extractor.pubchem import PubChem
        from parameter_extractor.registry import default_pubchem_cache_path
        if self.result_ is None:
            return
        for r, s in enumerate(self.result_.suggestions):
            s.include = self.table.item(r, 0).checkState() == Qt.CheckState.Checked
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.applied, self.problems = pack_drafting.apply_additions(
                self.folder, self.result_.suggestions, PubChem(default_pubchem_cache_path()))
        finally:
            QApplication.restoreOverrideCursor()
        self.accept()

    def _cancel_or_close(self) -> None:
        if self._cancel is not None:
            self._cancel.set()
            self.status.setText("Cancelling after the current request…")
            return
        self.reject()


# ---- modules from sample papers ----------------------------------------------------------------------------

class ModuleDraftDialog(QDialog):
    """Sample papers -> proposed modules (module_drafting) -> the ticked ones written to the user's modules folder;
    `written` after Write."""

    def __init__(self, config: Callable, parent=None):
        super().__init__(parent)
        from parameter_extractor.gui.paper_list import PaperListPanel
        self._config, self.written, self.result_, self._cancel = config, [], None, None
        self.setWindowTitle("Suggest modules from papers")
        fit_to_screen(self, 1150, 780)
        v = QVBoxLayout(self)
        v.addWidget(_hint("Add papers from one or several fields. Each is surveyed for the variables it reports "
                          "(Claude Haiku, about a cent a paper; surveys made before are reused), then one request "
                          "(Claude Sonnet: measured $0.31 for 40 papers) proposes modules -- topics that recur across "
                          "papers and that no existing module records. The app then checks each proposal: values an "
                          "existing module records are left out, core conditions (temperature, pH, solid material ...) "
                          "are added to a pack only when it lacks them, evidence words must fit the papers. Nothing is "
                          "written until you tick proposals and press Write."))
        self.papers = PaperListPanel()
        self.papers.setMaximumHeight(210)
        v.addWidget(self.papers)
        row = QHBoxLayout()
        self.run_btn = QPushButton("Propose modules", clicked=self.run)
        row.addWidget(self.run_btn)
        self.passes_combo = QComboBox()
        for n, text in ((1, "1 survey pass"), (2, "2 survey passes, merged"), (3, "3 survey passes, merged")):
            self.passes_combo.addItem(text, n)
        self.passes_combo.setCurrentIndex(max(0, self.passes_combo.findData(
            QSettings().value("draft/survey_passes", 2, type=int))))
        row.addWidget(self.passes_combo)
        self.progress = ProgressBar(visible=False)
        row.addWidget(self.progress, 1)
        v.addLayout(row)
        self.status = _hint("")
        v.addWidget(self.status)
        self.job = JobStatus(bar=self.progress)          # the requests' activity and a clock while it works
        v.addWidget(self.job)
        self.table = _table(["Module", "Values", "Evidence words", "Papers", "Checks"])
        self.table.horizontalHeaderItem(2).setToolTip("The module's step runs for papers that use these words (at "
                                                      "least three times); drafts link the module from them.")
        self.table.setColumnWidth(0, 230)
        self.table.setColumnWidth(1, 330)
        self.table.setColumnWidth(2, 260)
        self.table.setColumnWidth(3, 60)
        v.addWidget(self.table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.write_btn = buttons.addButton("Write ticked modules", QDialogButtonBox.ButtonRole.AcceptRole)
        self.write_btn.setEnabled(False)
        buttons.accepted.connect(self.write)
        buttons.rejected.connect(self._cancel_or_close)
        v.addWidget(buttons)

    def run(self) -> None:
        from parameter_extractor import module_drafting
        from parameter_extractor.registry import default_registry_path
        items = self.papers.items()
        if not items:
            self.status.setText("Add some sample papers first.")
            return
        config = self._config()
        if config.needs_api_key and not config.api_key:
            self.status.setText("This reads the papers with the API: add your Anthropic API key in Models › Anthropic "
                                "API first.")
            return
        self._cancel = threading.Event()
        self._signals = _Signals()
        self._signals.progress.connect(self._on_progress)
        self._signals.done.connect(self._on_done)
        self._signals.activity.connect(self.job.activity)
        self.run_btn.setEnabled(False)
        self.papers.set_locked(True)
        self.job.start(local=bool(getattr(config, "is_local", False)))
        passes = self.passes_combo.currentData()
        QSettings().setValue("draft/survey_passes", passes)
        cache = default_registry_path().parent / "survey_cache"

        def work():
            try:
                with activity_for(self._cancel, self._signals.activity.emit):
                    result = module_drafting.draft_modules(items, config, on_progress=self._signals.progress.emit,
                                                           cancel_event=self._cancel, passes=passes,
                                                           survey_cache=cache)
            except BaseException as e:
                result = e
            self._signals.done.emit(result)
        threading.Thread(target=work, daemon=True, name="module-draft").start()

    def _on_progress(self, done: int, total: int, message: str) -> None:
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(done)
        self.status.setText(message)

    def _on_done(self, result) -> None:
        self._cancel = None
        self.run_btn.setEnabled(True)
        self.papers.set_locked(False)
        self.job.stop()
        if isinstance(result, BaseException):
            from parameter_extractor.errors import RunCancelledError
            self.status.setText("Cancelled." if isinstance(result, RunCancelledError) else str(result))
            return
        self.show_result(result)

    def show_result(self, result) -> None:
        from parameter_extractor import modules as module_store
        self.result_ = result
        self.table.setRowCount(0)
        for c in result.modules:
            r = self.table.rowCount()
            self.table.insertRow(r)
            title = c.proposal.label + (f"  (addition to {module_store.available()[c.extends].label})"
                                        if c.extends in module_store.available() else "")
            item = _checked_item(title, c.include)
            item.setToolTip(c.proposal.description)
            if c.extends and module_store.available().get(c.extends) is not None and \
                    module_store.available()[c.extends].builtin:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked)
                item.setToolTip("An addition to one of the app's own modules: listed in the report for its "
                                "developers; it can't be written into the app from here.")
            self.table.setItem(r, 0, item)
            self.table.setItem(r, 1, _plain(", ".join(p["column"] for p in c.parameters)
                                            + (f"; if a pack lacks them: {', '.join(p['column'] for p in c.pack_parameters)}"
                                               if c.pack_parameters else "")))
            self.table.setItem(r, 2, _plain(", ".join(c.evidence)))
            self.table.setItem(r, 3, _plain(str(len(c.papers_with_evidence))))
            self.table.setItem(r, 4, _plain("; ".join(c.notes)))
        surveyed = sum(1 for p in result.papers if p.survey)
        self.status.setText(f"{len(result.modules)} module(s) proposed from {surveyed} paper(s), ${result.cost_usd:.3f}."
                            + (f" Left out: {'; '.join(result.left_out[:4])}." if result.left_out else "")
                            + f" Report: {result.work_dir / 'module_draft.md'}")
        self.write_btn.setEnabled(bool(result.modules))

    def write(self) -> None:
        from parameter_extractor import module_drafting
        if self.result_ is None:
            return
        for r, c in enumerate(self.result_.modules):
            c.include = self.table.item(r, 0).checkState() == Qt.CheckState.Checked
        try:
            self.written = [p for p in (module_drafting.write_module(c) for c in self.result_.modules if c.include)
                            if p is not None]
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, "Not written", str(e))
            return
        self.accept()

    def _cancel_or_close(self) -> None:
        if self._cancel is not None:
            self._cancel.set()
            self.status.setText("Cancelling after the current request…")
            return
        self.reject()
