"""The guided New data pack window (pack creation usable and understandable for new users --
especially for a field none of the app's own data packs is close to). Four pages:

  1. What will you extract?  a name, a sentence, the papers (the papers to run, or 5-10 typical ones), the cost;
                             the id and the survey passes under Advanced.
  2. Where to start          the papers are surveyed (pack_drafting.survey_papers: under a cent a paper), then what
                             they report and the app's advice (pack_start.advise): draft a pack from them, use one of
                             the app's own as it is, start from a copy, or (advanced) the empty template.
  3. Your dataset's columns  the drafted pack as the dataset it gives -- a tick, the column (editable), unit, category,
                             how many papers report it, examples; the words for a group of rows and a row
                             (pack_start.apply_review). Steps, prompts and modules stay in the editor.
  4. Ready                   use it for the next run; what to do after the first run (Grow the data pack); the editor.

The opener reads `created` (a new pack), `use_pack` (the pack chosen for the next run), `open_editor`, `draft_result`;
this window never opens another one (the opener does, after it closes).
"""
from __future__ import annotations

import html
import threading
from typing import Optional

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QFormLayout,
                               QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QPushButton, QRadioButton, QStackedWidget,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from parameter_extractor import packs
from parameter_extractor.gui.widgets import fit_to_screen, style_rows

PAPERS, START, COLUMNS, READY = range(4)
KEEP, COLUMN, UNIT, CATEGORY, NPAPERS, EXAMPLES = range(6)
TITLES = ["What will you extract?", "Where to start", "Your dataset's columns", "Ready"]
STEPS = ["Papers", "Where to start", "Columns", "Ready"]
SUBTITLES = [
    "Name the field and add a few papers. Nothing is extracted yet.",
    "What the papers report, and the app's advice.",
    "The columns your dataset gets. Untick or rename any; the rest can wait for the editor.",
    "Your data pack is ready to use."]
HELP = [
    "A data pack decides your dataset's columns and how a paper's results become rows. The app surveys the papers "
    "(what each one reports -- under a cent a paper), suggests where to start, and shows you the columns before "
    "anything is extracted.\n\nPapers: 5-10 typical ones that differ from each other work well; "
    "the papers you're going to run give more of what they report a column.",
    "The advice compares what several of the papers report with what each of the app's own data packs records. "
    "Using one as it is keeps its tested rules; a pack drafted from the papers gets its columns from them, on the "
    "shared parts (modules) they call for. A copy, or the empty template, is for changing a pack by hand.",
    "These are the columns the drafted pack asks for itself. The app's shared parts add more (the paper's details, "
    "identifiers, compounds, analysis methods ...). Steps, prompts and formulas are in the editor.",
    "After a first run, Data Packs > Grow a data pack from a run… lists what the papers reported that has no column "
    "yet, and adds what you choose (no cost)."]


def _note(text: str = "", indent: int = 0) -> QLabel:
    label = QLabel(text, wordWrap=True)
    from parameter_extractor.gui.widgets import style_own
    style_own(label, f"color: palette(placeholder-text); margin-left: {indent}px;")
    label.setTextFormat(Qt.TextFormat.RichText)
    return label


def _section(text: str) -> QLabel:
    label = QLabel(f"<b>{text}</b>")
    label.setStyleSheet("margin-top: 6px;")
    return label


class _Signals(QObject):
    progress = Signal(int, int, str)
    activity = Signal(object)            # run_context.ProgressEvent of a request (gui/run_progress.JobStatus)
    done = Signal(str, object)           # what finished ('survey' / 'design'), its result or an Exception


class NewPackAssistant(QDialog):
    def __init__(self, parent=None, config=None, papers_to_run=None):
        super().__init__(parent)
        self.setWindowTitle("New data pack")
        fit_to_screen(self, 980, 820)
        self._config = config
        self._papers_to_run = papers_to_run or (lambda: [])
        self.created: Optional[packs.Pack] = None
        self.use_pack: Optional[str] = None
        self.open_editor = False
        self.draft_result = None
        self.surveys, self.work_dir, self.advice = None, None, None
        self._cancel: Optional[threading.Event] = None
        self._signals = _Signals()
        self._signals.progress.connect(self._progress)
        self._signals.done.connect(self._finished)
        self._id_edited = False

        from parameter_extractor.gui.pack_windows import HelpButton
        outer = QHBoxLayout(self)
        outer.setSpacing(18)
        # the steps, as the data pack editor lists its pages
        self.nav = QListWidget()
        self.nav.setObjectName("assistantSteps")
        self.nav.setFixedWidth(170)
        self.nav.setFrameShape(QFrame.Shape.NoFrame)
        self.nav.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.nav.setStyleSheet("QListWidget#assistantSteps { background: palette(window); outline: 0; }"
                               "QListWidget#assistantSteps::item { padding: 6px 10px; border-radius: 5px; }"
                               "QListWidget#assistantSteps::item:selected { background: palette(highlight); "
                               "color: palette(highlighted-text); }")
        for i, name in enumerate(STEPS):
            item = QListWidgetItem(f"{i + 1}  {name}")
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.nav.addItem(item)
        # shows where you are; a click doesn't move (the buttons do)
        self.nav.currentRowChanged.connect(
            lambda row: row != self.pages.currentIndex() and self.nav.setCurrentRow(self.pages.currentIndex()))
        outer.addWidget(self.nav)
        v = QVBoxLayout()
        v.setSpacing(8)
        outer.addLayout(v, 1)
        head = QHBoxLayout()
        self.title = QLabel()
        font = self.title.font()
        font.setPointSizeF(font.pointSizeF() * 1.35)
        font.setBold(True)
        self.title.setFont(font)
        self.help_btn = HelpButton("")
        head.addWidget(self.title)
        head.addWidget(self.help_btn)
        head.addStretch(1)
        v.addLayout(head)
        self.subtitle = _note()
        v.addWidget(self.subtitle)
        self.steps = self.subtitle                # (kept for callers reading the old name)
        self.pages = QStackedWidget()
        v.addWidget(self.pages, 1)
        for build in (self._papers_page, self._start_page, self._columns_page, self._ready_page):
            self.pages.addWidget(build())
        from parameter_extractor.gui.run_progress import JobStatus, ProgressBar
        self.progress_bar = ProgressBar(visible=False)
        self.status = _note()
        self.job = JobStatus(bar=self.progress_bar)     # the requests' activity and a clock while it works
        self._signals.activity.connect(self.job.activity)
        self.error = QLabel(wordWrap=True)
        from parameter_extractor.gui import themes
        self.error.setStyleSheet(f"color: {themes.MARKS['error'].name()};")
        for w in (self.progress_bar, self.status, self.job, self.error):
            v.addWidget(w)
        row = QHBoxLayout()
        self.cancel_btn = QPushButton("Cancel", clicked=self._cancel_clicked)
        self.back_btn = QPushButton("Back", clicked=self._back)
        self.next_btn = QPushButton("Next", clicked=self._next, default=True)
        row.addWidget(self.cancel_btn)
        row.addStretch(1)
        row.addWidget(self.back_btn)
        row.addWidget(self.next_btn)
        v.addLayout(row)
        self._show(PAPERS)

    # ---- pages ----------------------------------------------------------------------------------------------------
    def _papers_page(self) -> QWidget:
        from parameter_extractor.gui.paper_list import PaperListPanel
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 4, 0, 0)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.label_edit = QLineEdit(placeholderText="e.g. Mineral surface catalysis")
        self.label_edit.textChanged.connect(self._on_label)
        self.desc_edit = QPlainTextEdit(placeholderText="Optional: the field, and what one row should be")
        self.desc_edit.setFixedHeight(self.label_edit.sizeHint().height() * 2)
        form.addRow("Name:", self.label_edit)
        form.addRow("About:", self.desc_edit)
        v.addLayout(form)
        v.addWidget(_section("Papers"))
        v.addWidget(_note("5-10 typical papers that differ from each other, or the ones you'll run."))
        self.papers = PaperListPanel()
        self.papers.setMinimumHeight(200)
        self.papers.message.connect(lambda m: self.error.setText(m))
        self.papers.changed.connect(self._show_cost)
        v.addWidget(self.papers, 1)
        row = QHBoxLayout()
        self.run_papers_btn = QPushButton("Add the papers to run", clicked=self._add_papers_to_run)
        self.run_papers_btn.setToolTip("The papers in the main window's list.")
        self.cost_label = _note()
        row.addWidget(self.run_papers_btn)
        row.addWidget(self.cost_label, 1)
        v.addLayout(row)
        from parameter_extractor.gui.pack_windows import _disclosure
        self.advanced, inner = _disclosure("Advanced", bold=False)
        af = QFormLayout(inner)
        af.setContentsMargins(22, 0, 0, 0)
        self.id_edit = QLineEdit(placeholderText="filled in from the name")
        self.id_edit.textEdited.connect(lambda _t: setattr(self, "_id_edited", True))
        self.id_edit.setToolTip("Lower-case letters, digits and '_'. Fixed once created: remembered variables and "
                                "categories are stored under it.")
        self.passes_combo = QComboBox()
        for n, text in ((1, "1 pass (cheapest)"), (2, "2 passes, merged (recommended)"), (3, "3 passes, merged")):
            self.passes_combo.addItem(text, n)
        self.passes_combo.setCurrentIndex(1)
        self.passes_combo.currentIndexChanged.connect(lambda _i: self._show_cost())
        af.addRow("ID:", self.id_edit)
        af.addRow("Survey passes:", self.passes_combo)
        self.skip_btn = QPushButton("Start without papers…", clicked=self._skip_survey)
        self.skip_btn.setToolTip("A copy of a data pack, or the empty template: no survey.")
        af.addRow("", self.skip_btn)
        v.addWidget(self.advanced)
        v.addWidget(inner)
        self._show_cost()
        return w

    def _start_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 4, 0, 0)
        v.setSpacing(6)
        self.summary = QLabel(wordWrap=True)
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        v.addWidget(self.summary)
        self.advice_label = QLabel(wordWrap=True)
        self.advice_label.setTextFormat(Qt.TextFormat.RichText)
        self.advice_label.setObjectName("advice")
        self.advice_label.setStyleSheet("QLabel#advice { background: palette(alternate-base); border-radius: 6px; "
                                        "padding: 10px 12px; margin: 8px 0 6px 0; }")
        v.addWidget(self.advice_label)
        v.addWidget(_section("Start from"))
        self.choice = QButtonGroup(self)
        self.draft_btn = QRadioButton("Draft a data pack from these papers")
        self.use_btn = QRadioButton()
        self.copy_btn = QRadioButton("Start from a copy of:")
        self.empty_btn = QRadioButton("Start from the empty template (advanced: you define every column)")
        self.copy_combo = QComboBox()
        for pack_id, pack in sorted(packs.available().items(), key=lambda kv: kv[1].label):
            self.copy_combo.addItem(pack.label, pack_id)
        self.draft_note, self.use_note = _note(indent=24), _note(indent=24)
        for b in (self.draft_btn, self.use_btn, self.copy_btn, self.empty_btn):
            self.choice.addButton(b)
        v.addWidget(self.draft_btn)
        v.addWidget(self.draft_note)
        v.addWidget(self.use_btn)
        v.addWidget(self.use_note)
        row = QHBoxLayout()
        row.addWidget(self.copy_btn)
        row.addWidget(self.copy_combo, 1)
        v.addLayout(row)
        v.addWidget(self.empty_btn)
        v.addStretch(1)
        return w

    def _columns_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 4, 0, 0)
        self.columns_intro = QLabel(wordWrap=True)
        self.columns_intro.setTextFormat(Qt.TextFormat.RichText)
        v.addWidget(self.columns_intro)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Keep", "Column", "Unit", "Category", "Papers", "Examples"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        for c, width in ((KEEP, 50), (COLUMN, 250), (UNIT, 70), (CATEGORY, 150), (NPAPERS, 60)):
            self.table.setColumnWidth(c, width)
        self.table.horizontalHeader().setSectionResizeMode(EXAMPLES, QHeaderView.ResizeMode.Stretch)
        style_rows(self.table)
        self.table.setWordWrap(False)                       # one line a column; the full text in the tooltips
        self.table.setColumnWidth(CATEGORY, 200)
        v.addWidget(self.table, 1)
        self.modules_note = _note()
        v.addWidget(self.modules_note)
        words = QHBoxLayout()
        self.set_edit, self.sample_edit = QLineEdit(), QLineEdit()
        words.addWidget(QLabel("One row is a"))
        words.addWidget(self.sample_edit, 1)
        words.addSpacing(12)
        words.addWidget(QLabel("in a group called a"))
        words.addWidget(self.set_edit, 1)
        v.addLayout(words)
        from parameter_extractor.gui.pack_windows import _disclosure
        self.rules_btn, rules_box = _disclosure("How a paper becomes rows", bold=False)
        rl = QVBoxLayout(rules_box)
        rl.setContentsMargins(22, 0, 0, 0)
        self.rules_note = _note()
        rl.addWidget(self.rules_note)
        v.addWidget(self.rules_btn)
        v.addWidget(rules_box)
        return w

    def _ready_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 4, 0, 0)
        v.setSpacing(8)
        self.ready_label = QLabel(wordWrap=True)
        self.ready_label.setTextFormat(Qt.TextFormat.RichText)
        v.addWidget(self.ready_label)
        self.use_now_box = QCheckBox("Use it for the next run")
        self.use_now_box.setChecked(True)
        v.addWidget(self.use_now_box)
        self.editor_box = QCheckBox("Open it in the editor (steps, rules, formulas, modules)")
        v.addWidget(self.editor_box)
        v.addSpacing(10)
        v.addWidget(_section("Next"))
        v.addWidget(_note("1. Run a few papers with it and look at the results.<br>"
                          "2. <b>Data Packs › Grow a data pack from a run…</b> adds what they reported without a "
                          "column.<br>3. <b>Data Packs › Check data pack…</b> shows anything that would misbehave."))
        v.addStretch(1)
        return w

    # ---- moving between pages ------------------------------------------------------------------------------------
    def _show(self, page: int) -> None:
        self.pages.setCurrentIndex(page)
        self.title.setText(TITLES[page])
        self.subtitle.setText(SUBTITLES[page])
        self.help_btn.help_text = HELP[page]
        self.help_btn.setToolTip(HELP[page])
        from PySide6.QtGui import QBrush
        pal = self.palette()
        for i in range(self.nav.count()):
            item = self.nav.item(i)
            item.setText(("✓  " if i < page else f"{i + 1}  ") + STEPS[i])
            item.setForeground(QBrush(pal.text().color() if i <= page else pal.placeholderText().color()))
            font = item.font()
            font.setBold(i == page)
            item.setFont(font)
        self.nav.setCurrentRow(page)
        self.back_btn.setVisible(page == START)
        self.next_btn.setText({PAPERS: "Survey the papers", START: "Next", COLUMNS: "Save the data pack",
                               READY: "Done"}[page])
        self.cancel_btn.setText("Discard the draft" if page == COLUMNS else "Cancel")
        self.cancel_btn.setVisible(page != READY)
        self.error.setText("")

    def _busy(self, on: bool, message: str = "") -> None:
        if on:
            try:
                local = bool(self._config and getattr(self._config(), "is_local", False))
            except Exception:                    # noqa: BLE001 -- only the wording of a waiting note
                local = False
            self.job.start(local=local)
        else:
            self.job.stop()
        self.status.setText(message)
        for b in (self.next_btn, self.back_btn):
            b.setEnabled(not on)
        self.pages.setEnabled(not on)
        self.cancel_btn.setText("Stop" if on else ("Discard the draft" if self.pages.currentIndex() == COLUMNS
                                                    else "Cancel"))

    def _next(self) -> None:
        page = self.pages.currentIndex()
        if page == PAPERS:
            self._survey()
        elif page == START:
            self._start()
        elif page == COLUMNS:
            self._save_review()
        else:
            self.use_pack = (self.created.id if self.created else self.use_pack) if self.use_now_box.isChecked() \
                else None
            self.open_editor = self.editor_box.isChecked() and self.created is not None
            self.accept()

    def _back(self) -> None:
        if self.pages.currentIndex() == START:
            self._show(PAPERS)

    def _cancel_clicked(self) -> None:
        if self._cancel is not None:              # a survey or design is running: stop it
            self._cancel.set()
            self.status.setText("Stopping after the current request…")
            return
        if self.pages.currentIndex() == COLUMNS and self.created is not None:
            if QMessageBox.question(self, "Discard the draft", f"Remove the drafted data pack "
                                    f"'{self.created.label}'?") != QMessageBox.StandardButton.Yes:
                return
            packs.delete_pack(self.created.id)
            self.created = None
        self.reject()

    # ---- page 1 ----------------------------------------------------------------------------------------------------
    def _on_label(self, text: str) -> None:
        from parameter_extractor.gui.pack_windows import suggest_id
        if not self._id_edited:
            self.id_edit.setText(suggest_id(text))

    def _add_papers_to_run(self) -> None:
        items = list(self._papers_to_run())
        if not items:
            self.error.setText("The main window's paper list is empty: add papers here, or there first.")
            return
        self.papers.add_items(items)
        self._show_cost()

    def _show_cost(self) -> None:
        from parameter_extractor.pack_drafting import SURVEY_PASS_USD
        n = self.papers.count()
        self.run_papers_btn.setEnabled(bool(list(self._papers_to_run())))
        passes = self.passes_combo.currentData() or 2
        self.cost_label.setText(f"{n} paper(s) · survey about ${n * passes * SURVEY_PASS_USD:.2f}, a drafted pack "
                                f"$0.10-0.35 more" if n else "PDFs, arXiv IDs or DOIs")

    def _check_name(self) -> bool:
        from parameter_extractor.pack_drafting import check_new_id
        try:
            check_new_id(self.id_edit.text().strip(), self.label_edit.text())
        except ValueError as e:
            self.error.setText(str(e))
            return False
        return True

    def _survey(self) -> None:
        from parameter_extractor import pack_drafting
        if not self._check_name():
            return
        items = self.papers.items()
        if not items:
            self.error.setText("Add a few papers first (or Advanced > Start without papers).")
            return
        config = self._config() if self._config else None
        if config is None or (config.needs_api_key and not config.api_key):
            self.error.setText("Surveying reads the papers with the API: add your Anthropic API key in Models › "
                               "Anthropic API first (or choose a model server's profile there).")
            return
        label, description, passes = self.label_edit.text().strip(), self.desc_edit.toPlainText(), \
            self.passes_combo.currentData()
        self._run("survey", lambda: pack_drafting.survey_papers(
            items, config, label, description, passes=passes, on_progress=self._signals.progress.emit,
            cancel_event=self._cancel), f"Surveying {len(items)} paper(s)…")

    def _skip_survey(self) -> None:
        if not self._check_name():
            return
        self.surveys, self.advice = None, None
        self._fill_start()
        self._show(START)

    # ---- page 2 ----------------------------------------------------------------------------------------------------
    def _fill_start(self) -> None:
        from parameter_extractor import pack_start
        a = self.advice
        if a is None:                             # no papers: a copy or the template
            self.summary.setText("No papers surveyed: start from a copy of a data pack, or the empty template.")
            self.advice_label.setVisible(False)
            self.advice_label.setText("")
            for b in (self.draft_btn, self.use_btn):
                b.setVisible(False)
            self.draft_note.setVisible(False)
            self.use_note.setVisible(False)
            self.copy_btn.setChecked(True)
            self.copy_combo.setCurrentIndex(max(self.copy_combo.findData(packs.DEFAULT_PACK), 0))
            return
        common = ", ".join(f"{html.escape(name)} ({n})" for name, n in pack_start.most_reported(self.surveys, 6))
        failed = [p.name for p in self.surveys if not (p.survey and p.survey.variables)]
        facts = [("Papers", f"{a.papers} surveyed, {a.quantities} different quantities"
                  + (f" · not read: {html.escape(', '.join(failed))}" if failed else "")),
                 ("One row", html.escape(a.row_unit)), ("A group", html.escape(a.set_unit)),
                 ("Most reported", common)]
        self.summary.setText("<table cellspacing='0' cellpadding='3'>" + "".join(
            f"<tr><td style='color:gray; padding-right:14px'>{k}</td><td>{val}</td></tr>" for k, val in facts if val)
            + "</table>")
        self.advice_label.setText(f"<b>Advice</b>&nbsp; {html.escape(a.reason)}")
        self.advice_label.setVisible(True)
        from parameter_extractor.pack_start import WORTH_NAMING
        pack = packs.available().get(a.pack_id) if a.best >= WORTH_NAMING else None
        self.use_btn.setText(f"Use the app's '{pack.label}' as it is" if pack else "")
        self.use_btn.setVisible(pack is not None)
        self.use_note.setVisible(pack is not None)
        self.use_note.setText(f"Records {a.best:.0%} of what they commonly report · no new data pack" if pack else "")
        self.draft_btn.setText("Draft a data pack from these papers")
        self.draft_btn.setVisible(True)
        self.draft_note.setVisible(True)
        from parameter_extractor import modules as module_store
        known = {**module_store.available(), **module_store.core()}
        parts = ", ".join(known[m].label if m in known else m for m in a.modules)
        self.draft_note.setText("One request, about $0.10-0.35 · you see the columns next"
                                + (f" · on {html.escape(parts)}" if parts else ""))
        recommended = self.use_btn if (a.choice == "use" and pack) else self.draft_btn
        recommended.setText(recommended.text().replace(" (recommended)", "") + " (recommended)")
        recommended.setChecked(True)
        i = self.copy_combo.findData(a.pack_id or packs.DEFAULT_PACK)
        if i >= 0:
            self.copy_combo.setCurrentIndex(i)

    def _start(self) -> None:
        if self.draft_btn.isChecked():
            self._design()
            return
        if self.use_btn.isChecked() and self.advice is not None:
            self.use_pack = self.advice.pack_id
            pack = packs.available()[self.use_pack]
            self.ready_label.setText(f"<b>{html.escape(pack.label)}</b> · the app's own data pack, as it is")
            self.editor_box.setVisible(False)
            self._show(READY)
            return
        source = packs.available().get(self.copy_combo.currentData()) if self.copy_btn.isChecked() else None
        try:
            self.created = packs.create_pack(self.id_edit.text().strip(), self.label_edit.text(),
                                             self.desc_edit.toPlainText(), source=source)
        except (ValueError, OSError) as e:
            self.error.setText(str(e))
            return
        self.editor_box.setChecked(True)          # a copy or the template is made into the field's in the editor
        self.ready_label.setText(f"<b>{html.escape(self.created.label)}</b> · "
                                 + (f"a copy of '{html.escape(source.label)}'" if source else
                                    "from the empty template: define its columns and steps in the editor"))
        self._show(READY)

    def _design(self) -> None:
        from parameter_extractor import pack_drafting
        config = self._config()
        pack_id, label, description = self.id_edit.text().strip(), self.label_edit.text().strip(), \
            self.desc_edit.toPlainText()
        items, surveys, work_dir = self.papers.items(), self.surveys, self.work_dir

        def work():
            from parameter_extractor.pubchem import PubChem
            from parameter_extractor.registry import default_pubchem_cache_path
            pubchem = PubChem(config.pubchem_cache_path or default_pubchem_cache_path()) if config.use_pubchem \
                else None
            result = pack_drafting.draft_pack(items, pack_id, label, description, config,
                                              on_progress=self._signals.progress.emit, cancel_event=self._cancel,
                                              surveys=surveys, work_dir=work_dir, pubchem=pubchem)
            if pubchem is not None:
                pubchem.save()
            return result
        self._run("design", work, "Designing the data pack from the surveys…")

    # ---- page 3 ----------------------------------------------------------------------------------------------------
    def _fill_columns(self) -> None:
        from parameter_extractor import pack_start
        from parameter_extractor.pack_editing import PackDraft
        r = self.draft_result
        items = pack_start.review_items(r)
        draft = PackDraft.load(r.pack.folder)
        self.columns_intro.setText(f"<b>{html.escape(r.pack.label)}</b> · {len(items)} columns of its own · drafted "
                                   f"for ${r.cost_usd:.2f}")
        self.table.setRowCount(0)
        for it in items:
            row = self.table.rowCount()
            self.table.insertRow(row)
            keep = QTableWidgetItem()
            keep.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            keep.setCheckState(Qt.CheckState.Checked)
            column = QTableWidgetItem(it.column)
            column.setData(Qt.ItemDataRole.UserRole, it.column)
            column.setToolTip(f"{it.description}\n(asked by the step '{it.step}')")
            category = QTableWidgetItem(it.category)
            category.setToolTip(it.category)
            cells = [keep, column, QTableWidgetItem(it.unit), category,
                     QTableWidgetItem(str(it.papers) if it.papers else ""), QTableWidgetItem("; ".join(it.examples))]
            cells[EXAMPLES].setToolTip(it.description)
            for c, cell in enumerate(cells):
                if c not in (KEEP, COLUMN):
                    cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(row, c, cell)
        mods = draft.linked_modules()
        compounds = len(draft.species)
        self.modules_note.setText(
            f"Plus {len(set(draft.module_columns()))} columns from the shared parts: the paper's details"
            + (", " + html.escape(", ".join(m.label for m in mods)) if mods else "")
            + (f" ({compounds} compounds)" if compounds else "") + ".")
        units = draft.manifest.get("units", {})
        self.set_edit.setText(units.get("set", "experiment set"))
        self.sample_edit.setText(units.get("sample", "sample"))
        rules = [x for x in r.proposal.row_rules if x.strip()]
        self.rules_note.setText("<br>".join(f"· {html.escape(x)}" for x in rules[:6]) if rules else "")
        self.rules_btn.setVisible(bool(rules))

    def _save_review(self) -> None:
        from parameter_extractor import pack_start
        keep, renames = {}, {}
        for row in range(self.table.rowCount()):
            item = self.table.item(row, COLUMN)
            original = item.data(Qt.ItemDataRole.UserRole)
            keep[original] = self.table.item(row, KEEP).checkState() == Qt.CheckState.Checked
            renames[original] = item.text()
        try:
            done = pack_start.apply_review(self.created.folder, keep, renames, self.set_edit.text(),
                                           self.sample_edit.text())
        except (ValueError, OSError, PermissionError) as e:
            self.error.setText(str(e))
            return
        kept = sum(keep.values())
        self.ready_label.setText(f"<b>{html.escape(self.created.label)}</b> · {kept} columns of its own"
                                 + (f" · {len(done)} change(s) from your review" if done else ""))
        self._show(READY)

    # ---- background work -------------------------------------------------------------------------------------------
    def _run(self, what: str, fn, message: str) -> None:
        self._cancel = threading.Event()
        self._busy(True, message)

        cancel = self._cancel

        def work():
            from parameter_extractor.run_context import activity_for
            try:
                with activity_for(cancel, self._signals.activity.emit):
                    result = fn()
            except BaseException as e:           # shown in the window
                result = e
            self._signals.done.emit(what, result)
        threading.Thread(target=work, daemon=True, name=f"pack-{what}").start()

    def _progress(self, done: int, total: int, message: str) -> None:
        self.progress_bar.setRange(0, max(total, 1))
        self.progress_bar.setValue(done)
        self.status.setText(message)

    def _finished(self, what: str, result) -> None:
        self._cancel = None
        self._busy(False)
        if isinstance(result, BaseException):
            from parameter_extractor.errors import RunCancelledError
            self.error.setText("Stopped." if isinstance(result, RunCancelledError) else str(result))
            return
        if what == "survey":
            from parameter_extractor import pack_start
            self.surveys, self.work_dir = result
            if not any(p.survey and p.survey.variables for p in self.surveys):
                self.error.setText("None of the papers could be read: " + "; ".join(
                    f"{p.name}: {p.error or 'nothing found'}" for p in self.surveys))
                return
            self.advice = pack_start.advise(self.surveys)
            self._fill_start()
            self._show(START)
        else:
            self.draft_result = result
            self.created = result.pack
            self._fill_columns()
            self._show(COLUMNS)

    def reject(self) -> None:
        if self._cancel is not None:
            self._cancel.set()
        super().reject()
