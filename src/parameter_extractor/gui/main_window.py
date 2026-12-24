"""
The main window -- one search page (the Focused search and Paper queue windows folded in).

Layout, top to bottom:
  - the data pack and a line saying what the run will do (mode)
  - three panes: Papers (one or many: PDFs, identifiers, a CSV list; a status per paper), Parameters (the area's
    stages and their parameters, ticked: everything = a full extraction, a stage unticked = without it, single
    parameters unticked = a focused search), Run options (grouped; the options for several papers or for a
    focused search only appear when they apply)
  - (a draggable splitter handle: inputs above, everything below it resizes)
  - Run / Cancel buttons, progress bar and status line
  - results tabs: Rows, Flags, Figures, Tables, Equations, Summary, and Search results for a focused search
Settings (API key, ADS token, results folder, online lookups) are in the Settings menu.
"""
from __future__ import annotations
import csv
import json
from pathlib import Path
from typing import Dict, List, Optional

import html
import re

from parameter_extractor.gui import widgets  # noqa: E402
from parameter_extractor.gui.widgets import bring_to_front, mute, style_own  # noqa: E402
from PySide6.QtCore import QSettings, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QActionGroup, QBrush, QColor, QDesktopServices, QFont, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
    QFrame, QMenu, QScrollArea, QSplitter, QToolButton, QWidgetAction,
    QTableWidget, QTableWidgetItem, QTabWidget, QTextBrowser, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from parameter_extractor.gui.widgets import fit_to_screen  # noqa: E402

from parameter_extractor import __version__
from parameter_extractor.config.run_config import RunConfig
from parameter_extractor.gui import key_store
from parameter_extractor.digitizing.annotate import save_digitized
from parameter_extractor.errors import PipelineError, RunCancelledError
from parameter_extractor.gui.figure_dialog import FigureReviewDialog, PlanBridge
from parameter_extractor.gui.variable_review import VariableReviewDialog
from parameter_extractor.gui.worker import PipelineWorker
from parameter_extractor.pricing import PRICES_CHECKED, format_usd
from parameter_extractor.registry import default_arxiv_cache_dir, default_pubchem_cache_path, default_registry_path
from parameter_extractor.pipeline import Extraction, finish, plan_figure, stage_label

DEFAULT_OUTPUT_DIR = widgets.documents_dir() / "Parameter Extractor"   # kept as RUMMAGED: earlier runs are there
# highlight colours: shared with gui/themes.py, which changes them in place for a theme
from parameter_extractor.gui import themes  # noqa: E402
from parameter_extractor.wording import counted  # noqa: E402

FLAGGED_ROW_COLOR = themes.MARKS["flagged_row"]   # soft amber, readable in light and dark themes
ARCHIVE_ROW_COLOR = themes.MARKS["archive_row"]   # soft green: the row (fit) the Exoplanet Archive took
ARCHIVE_DIFF_COLOR = themes.MARKS["archive_diff"]  # orange: a value that differs from the archive's
CORRECTED_COLOR = themes.MARKS["corrected"]       # light blue: a value you corrected (W2)
MARK_TEXT = themes.MARKS["mark_text"]             # text on those
SHOWN_ROLE = Qt.ItemDataRole.UserRole + 2   # a cell's value as shown (what a correction changes)
FLAG_KEY_ROLE = Qt.ItemDataRole.UserRole + 1  # an entry of Things to check: its key (corrections.flag_key)
FLAG_KEYS_ROLE = Qt.ItemDataRole.UserRole + 2  # ... every key it stands for (the same flag on several rows)
FLAG_ENTRY_ROLE = Qt.ItemDataRole.UserRole + 3  # ... its flag_review.Entry
FLAG_TIER_ROLE = Qt.ItemDataRole.UserRole + 4  # a tier's heading: its id (check / assumed / note)
# the value checks against labels, tables and figures (calculators/value_checks.py): one group in Things to check
GROUP_TINT = themes.MARKS["group_tint"]      # every other block of columns (category), faint in either theme
MAX_COLUMN_WIDTH = 260
# Rows tab column order: identify the row, then the measured data, then the
# paper-level details that repeat on every row (DOI, title, ...).
START_TEXT = ("Start here: choose a data pack (1), add papers (2), tick what to extract (3), then press Extract data "
              "(5). Results appear below. New to the app? <a href='help'>Getting started</a>")


def _correction_tip(fix) -> str:
    """Hover text of a corrected value."""
    return (f"Corrected by you ({fix.time.replace('T', ' ')}): extracted value "
            + (repr(fix.extracted) if fix.extracted else "(empty)") + (f"\nNote: {fix.note}" if fix.note else "")
            + "\nRight-click to revert it or add a note.")


def _with_normal_cursor(review):
    """The review window opens while the busy cursor is up: the normal cursor for it."""
    if review is None:
        return None

    def run(*args, **kwargs):
        QApplication.setOverrideCursor(Qt.CursorShape.ArrowCursor)
        try:
            return review(*args, **kwargs)
        finally:
            QApplication.restoreOverrideCursor()
    return run


def _step(number: str, title: str, tip: str) -> QLabel:
    """A numbered step of the workflow ('1  Data pack'), with its explanation on hover."""
    label = QLabel(f"<span style='color: palette(link); font-weight: 700;'>{number}</span>&nbsp;&nbsp;<b>{title}</b>")
    label.setToolTip(tip)
    return label


def _step_box(number: str, title: str, tip: str):
    """A numbered step as a framed box (2 Papers, 3 What to extract, 4 AI model selection): its number and title above
    the frame, coloured like the other steps' ('1 Data pack', '5 Run'). Returns (the whole, the frame to fill)."""
    outer = QWidget()
    v = QVBoxLayout(outer)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(3)
    head = _step(number, title, tip)
    head.setContentsMargins(4, 0, 0, 0)
    v.addWidget(head)
    frame = QGroupBox()
    frame.setToolTip(tip)
    v.addWidget(frame, 1)
    return outer, frame


PRIVACY_NOTE = ("Privacy and cost: each paper's text and table images go to Anthropic (or your own model server) to "
                "read the values, billed to your API key.")
PRIVACY_NOTES = {   # under the Run button, for the chosen way of reading the papers
    "api": PRIVACY_NOTE,
    "local": "Privacy and cost: each paper's text and table images go to your own model server only; nothing is "
             "billed.",
    "agent": "Privacy and cost: nothing is sent or billed from here. The exported requests go wherever your agent "
             "takes them, at its own cost.",
}


STEP_LABELS = {"structure_planner": "Experiment structure", "metadata": "Bibliographic metadata",
               "methodology": "Methodology", "term_search": "Parameters to look for",
               "chemistry": "Solution chemistry",
               "figure_planner": "Figure suggestions", "triage": "Screening",
               "equations": "Equations to LaTeX"}


# (RunConfig.model_profile, label, tooltip) -- costs and accuracy measured 2026-11-03
# (prebiotic, accuracy = share of Standard's reference values)
BUILTIN_MODELS = {"standard": "Claude Sonnet 5.5 (paper details: Haiku 5.5)",
                  "balanced": "Sonnet 5.5 plans, Haiku 5.5 extracts",
                  "economy": "Claude Haiku 5.5 (figures and equations: Sonnet 5.5)"}

MODEL_PROFILE_CHOICES = [
    ("standard", "Standard (Claude Sonnet 5.5) -- most accurate",
     "<b>Standard</b> (recommended): Sonnet 5.5 for every step.<br>"
     "Most accurate. Chemistry papers ~$0.15-0.25; long exoplanet papers up to ~$1.50."),
    ("balanced", "Balanced (Sonnet plans, Haiku extracts) -- half price",
     "<b>Balanced</b>: Sonnet 5.5 works out each paper's samples, Haiku 5.5 reads the values.<br>"
     "About half Standard's cost (~$0.07-0.12 per chemistry paper), ~99% of its values. "
     "Read values once. Not recommended for exoplanets (Economy is cheaper there and as accurate)."),
    ("economy", "Economy (Claude Haiku 5.5) -- cheapest",
     "<b>Economy</b>: Haiku 5.5 for every step.<br>"
     "~1-4 cents per paper; ~96% of Standard's values reading once, ~99% reading three times. "
     "Can miss values stated only in the text. Good for screening many papers."),
]

# how the papers are read (step 4): (key, label, what it is and how it goes -- the choice's tooltip)
METHODS = [
    ("api", "API models (Claude by default)",
     "<b>API models</b>: the papers are read by an AI model through its provider's API, paid per paper. Claude "
     "(Anthropic) is the default and the models the app is validated with -- your Anthropic API key goes in "
     "Models › Anthropic API. OpenAI, Google Gemini and NVIDIA can be added in Models… with their own keys (some have free "
     "tiers); they aren't tested with the app to the same degree.<br><br>Press Extract data: the run happens here, "
     "with an estimate of its cost first."),
    ("local", "Local model",
     "<b>Local model</b>: a model on this computer, or on one on your network (Ollama, LM Studio, ...). Free and "
     "private -- the papers never leave your network -- but slower and less accurate than Claude, so expect more "
     "to review.<br><br>The first time, <i>Set up a local model…</i> checks what the computer can run, downloads a "
     "model that fits and makes a profile; then press Extract data as usual."),
    ("agent", "Another agent (export the requests)",
     "<b>Another agent</b>: an AI assistant or agent you already use answers the requests -- no API key or local "
     "model needed here.<br><br>The app writes every paper's requests into one folder, with a prompt for your agent "
     "on the clipboard. Your agent answers them into the folder; then <i>Import answers…</i> reads the papers with "
     "those answers, like a run here. Not validated like Claude: review the values."),
]
METHOD_HEADERS = {"api": "API models", "local": "Local model", "agent": "Another agent"}
METHOD_NOTES = {"api": "Read here through the model's API; the estimate under the Run button says what it costs.",
                "local": "Read here by a model on your own computer or network: free, private, slower.",
                "agent": "Nothing is sent from here: an agent you use answers the requests."}
AGENT_STEPS = [("Export the requests", "Every paper's, in one folder; the prompt goes on the clipboard."),
               ("Give your agent the prompt", "It writes its answers into that folder."),
               ("Import the answers", "The papers are read with them, like a run here.")]


class MainWindow(QMainWindow):
    _figures_read = Signal(object)      # "Don't stop for figures": a single run's figures read automatically

    def __init__(self):
        super().__init__()
        from parameter_extractor import APP_TITLE
        self.setWindowTitle(APP_TITLE)
        fit_to_screen(self, 1300, 900)
        self.setAcceptDrops(True)

        self._settings = QSettings()        # non-secret preferences only (never the key)
        self._thread: Optional[QThread] = None
        self._worker: Optional[PipelineWorker] = None
        self._close_when_done = False
        self._quitting = False
        self._variable_review = None    # the review of new variables while it is open (closed on quitting)
        self._resume_old = None         # the run folder a running resume / rebuild reuses (resume.py)
        self._resumed_figures = None    # its digitized figures (digitized, skipped)
        self._auto_figures = None       # "Don't stop for figures": "pending" while read, then (digitized, skipped)
        self._unattended_dir = None     # that run's folder, while its figures were read without asking
        self._figures_read.connect(self._on_figures_read)
        self._unread_folder = None      # a finished queue with figures automatic reading left out (the status link)
        self._grow_folder = None        # a finished queue with values found without a column (the status link)
        self._stopped_dir = None        # the folder of the last run that failed or was cancelled
        self._pending_resume = None     # Resume chosen in a failure message: started once the run has ended
        self._key_was_stored = False
        # one run = background extraction + (optionally) a figure review running alongside it
        self._extraction: Optional[Extraction] = None   # live object, filled in as steps complete
        self._extraction_ok = False
        self._review: Optional[FigureReviewDialog] = None
        self.registry_path = default_registry_path()     # local additions to the variable list
        from parameter_extractor.model_profiles import default_path as models_default_path
        self.models_path = models_default_path()          # model profiles and connections (Models window)
        self._load_category_edits()

        # inputs above, run controls + results below, with a handle between them the user can
        # drag (the results were squeezed); the inputs scroll when made small
        inputs = QScrollArea()
        inputs.setWidget(self._build_inputs())
        inputs.setWidgetResizable(True)
        inputs.setFrameShape(QFrame.Shape.NoFrame)
        inputs.setMinimumHeight(80)
        lower = QWidget()
        lower_layout = QVBoxLayout(lower)
        lower_layout.setContentsMargins(0, 0, 0, 0)
        lower_layout.addLayout(self._build_run_controls())
        self.tabs = self._build_results()
        self.tabs.setMinimumHeight(90)                   # its pages' own minimums would keep the inputs short
        lower_layout.addWidget(self.tabs, stretch=1)
        self.main_split = QSplitter(Qt.Orientation.Vertical)
        self.main_split.addWidget(inputs)
        self.main_split.addWidget(lower)
        self.main_split.setChildrenCollapsible(False)
        self.main_split.setHandleWidth(10)
        # until there are results the inputs take the height (the results area stays small); the first results
        # glide up to the height the user last gave them, else most of it (_reveal_results)
        self._results_shown = False
        self.main_split.setStretchFactor(0, 1)
        self.main_split.setStretchFactor(1, 0)
        self.main_split.setSizes([760, 140])
        self.main_split.splitterMoved.connect(lambda *_: self._split_moved())
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addWidget(self.main_split)
        self.setCentralWidget(central)
        # a newer version (gui/update_check.py): a line above everything, when the check at launch finds one
        from parameter_extractor.gui import update_check
        self.update_banner = update_check.attach_banner(layout, central)
        self.update_checker = update_check.Checker(self)
        self.update_checker.done.connect(self._update_checked)
        self._update_asked = False

        quit_action = QAction("Quit", self, shortcut=QKeySequence.StandardKey.Quit,
                              triggered=self.close)
        quit_action.setMenuRole(QAction.MenuRole.QuitRole)
        self.addAction(quit_action)
        file_menu = self.menuBar().addMenu("File")
        self.add_pdfs_action = QAction("Add PDFs…", self, shortcut=QKeySequence.StandardKey.Open,
                                       triggered=self._choose_pdf)
        self.add_list_action = QAction("Add papers from a list (CSV)…", self, triggered=lambda: self.papers.add_list())
        file_menu.addAction(self.add_pdfs_action)
        file_menu.addAction(self.add_list_action)
        file_menu.addSeparator()
        # an earlier run shown in the results tabs (W3)
        self.open_results_action = QAction("Open a results folder…", self, triggered=lambda: self._open_results_folder())
        file_menu.addAction(self.open_results_action)
        # W1: a stopped run asked again only for what's missing; a dataset rebuilt from saved answers
        self.resume_action = QAction("Resume a stopped run…", self, triggered=lambda: self.resume_run())
        self.rebuild_action = QAction("Rebuild a run's dataset from its saved answers…", self,
                                      triggered=lambda: self.resume_run(rebuild=True))
        file_menu.addAction(self.resume_action)
        file_menu.addAction(self.rebuild_action)
        # the figures a finished run or queue didn't digitize, read by hand, then rebuilt
        self.unread_figures_action = QAction("Review a run's unread figures…", self,
                                             triggered=lambda: self.review_unread_figures())
        file_menu.addAction(self.unread_figures_action)
        # the digitizer alone: figures found locally, no run, nothing sent (gui/plot_digitizer.py)
        self.plot_digitizer_action = QAction("Digitize figures from PDFs…", self,
                                             triggered=lambda: self.open_plot_digitizer())
        file_menu.addAction(self.plot_digitizer_action)
        file_menu.addSeparator()
        # requests answered by another assistant the user chooses (exchange.py)
        self.export_requests_action = QAction("Export requests for another assistant…", self,
                                              triggered=lambda: self.export_requests())
        self.import_answers_action = QAction("Import answers from another assistant…", self,
                                             triggered=lambda: self.import_answers())
        file_menu.addAction(self.export_requests_action)
        file_menu.addAction(self.import_answers_action)
        file_menu.addSeparator()
        file_menu.addAction(quit_action)
        # Settings: a menu like Data Packs, not a button
        settings_menu = self.menuBar().addMenu("Settings")
        self.settings_action = QAction("Settings…", self, shortcut=QKeySequence.StandardKey.Preferences,
                                       triggered=self.open_settings)
        self.settings_action.setMenuRole(QAction.MenuRole.PreferencesRole)   # macOS: also in the app menu
        self.settings_menu_action = QAction("API keys, results folder and lookups…", self,
                                            triggered=self.open_settings)
        self.output_action = QAction("Choose the results folder…", self, triggered=self._choose_output_dir)
        self.open_output_action = QAction("Open the results folder", self,
                                          triggered=lambda: self._open(Path(self.out_edit.text().strip()).expanduser()))
        self.lookups_action = QAction("Online lookups (PubChem, NASA Exoplanet Archive)", self, checkable=True)
        self.lookups_action.setToolTip("Names compounds through PubChem and checks exoplanet values against the "
                                       "NASA Exoplanet Archive (no paper text is sent there).")
        for action in (self.settings_menu_action, self.settings_action):
            settings_menu.addAction(action)
        settings_menu.addSeparator()
        for action in (self.output_action, self.open_output_action, self.lookups_action):
            settings_menu.addAction(action)
        settings_menu.addSeparator()
        # Theme (gui/themes.py): the window's colours and the highlight colours
        self.theme_menu = settings_menu.addMenu("Theme")
        self.theme_menu.setToolTipsVisible(True)
        self.theme_actions = QActionGroup(self)
        self.theme_actions.setExclusive(True)
        for theme in themes.THEMES.values():
            action = QAction(theme.label, self, checkable=True, checked=theme.id == themes.current())
            action.setToolTip(theme.description)
            action.setData(theme.id)
            action.triggered.connect(lambda _checked=False, t=theme.id: self._set_theme(t))
            self.theme_actions.addAction(action)
            self.theme_menu.addAction(action)
        settings_menu.setToolTipsVisible(True)
        # which models read a paper and where they run (model_profiles.py): the provider used to be
        # chosen in Settings; now every profile names its own connection
        models_menu = self.menuBar().addMenu("Models")
        self.model_profiles_action = QAction("Model profiles…", self, triggered=lambda: self.open_models())
        self.model_connections_action = QAction("Connections (API and model servers)…", self,
                                                triggered=lambda: self.open_models("connections"))
        self.model_setup_action = QAction("Set up a local model…", self, triggered=lambda: self.open_models("setup"))
        self.model_setup_action.setToolTip("Run papers on a model on your own computer: models that fit it, "
                                           "downloaded and set up for you.")
        models_menu.addAction(self.model_profiles_action)
        models_menu.addAction(self.model_connections_action)
        models_menu.addSeparator()
        models_menu.addAction(self.model_setup_action)
        # what's flagged and how it's listed (flag_settings.py): profiles shared by every pack and model
        self.flags_menu = QMenu("Flags", self)           # placed after Data Packs (below)
        self.flag_settings_action = QAction("Flag settings…", self, triggered=lambda: self.open_flag_settings())
        self.flag_settings_action.setToolTip("Every kind of flag: how it's listed, its words and group, and the "
                                             "conditions that raise it -- as profiles")
        self.import_flags_action = QAction("Import a flag profile…", self, triggered=lambda: self.import_flag_profile())
        self.import_flags_action.setToolTip("Add a flag profile someone sent you (a .rummagedflags file; dropping it "
                                            "on the window or double-clicking it works too). Flag settings… > "
                                            "Export… sends one of yours.")
        self.flags_menu.aboutToShow.connect(lambda: self._fill_flags_menu())
        self._fill_flags_menu()
        # one menu for everything about research areas (the Variables and Data Packs menus
        # overlapped). Two layers: what a pack DEFINES (its window: columns, compounds, analysis methods, stages,
        # rules, formulas) and what YOU taught the app in reviews (accepted columns, synonyms, compound names,
        # changes to pack columns, categories) -- kept apart so they apply on top of any pack.
        packs_menu = self.menuBar().addMenu("Data Packs")
        self.packs_window_action = QAction("All data packs and modules…", self, triggered=self.open_packs_window)
        self.packs_window_action.setToolTip("Every data pack and shared module: what each is made of and what happens "
                                            "to a paper with it; new, copy, edit, check, remove")
        packs_menu.addAction(self.packs_window_action)
        packs_menu.addSeparator()
        self.new_pack_action = QAction("New data pack…", self, triggered=lambda: self.new_pack())
        self.edit_pack_action = QAction("Edit data pack…", self, triggered=lambda: self.edit_pack())
        self.edit_pack_action.setToolTip("What the pack defines: columns, compounds, analysis methods, steps, "
                                         "rules, formulas")
        self.copy_pack_action = QAction("Copy a data pack…", self, triggered=lambda: self.copy_pack())
        self.check_pack_action = QAction("Check data pack…", self, triggered=lambda: self.check_pack())
        self.check_runs_action = QAction("Check a data pack on past runs…", self,
                                         triggered=lambda: self.check_pack_on_runs())
        self.check_runs_action.setToolTip("After changing a data pack: your runs rebuilt with it (free) -- what "
                                          "changed, which of your corrections it now finds, and which values it "
                                          "repairs, flags or misses when a step leaves them out")
        self.remove_pack_action = QAction("Remove data pack…", self, triggered=lambda: self.remove_pack())
        self.packs_folder_action = QAction("Open data packs folder", self, triggered=self.open_packs_folder)
        self.registry_action = QAction("Remembered from your reviews…", self, triggered=lambda: self.open_registry())
        self.registry_action.setToolTip("Columns you accepted, synonyms, compound names and your changes to pack "
                                        "columns, by data pack")
        self.categories_action = QAction("Kinds of value…", self, triggered=self.open_categories)
        self.categories_action.setToolTip("The kinds of value every data pack shares; a data pack's own are on its "
                                          "Columns tab")
        # sharing (pack_sharing.py): one .rummagedpack file each way
        self.export_pack_action = QAction("Export a data pack…", self, triggered=lambda: self.export_data_pack())
        self.export_pack_action.setToolTip("One file to send: the pack, its modules of your own, and (if you like) "
                                           "what your reviews remembered for it")
        self.grow_pack_action = QAction("Grow a data pack from a run…", self, triggered=lambda: self.grow_pack())
        self.grow_pack_action.setToolTip("What a finished run or queue found without a column: write it into that "
                                         "dataset and add it to the pack (no requests)")
        self.import_pack_action = QAction("Import a data pack…", self, triggered=lambda: self.import_data_pack())
        self.import_pack_action.setToolTip("Install a data pack someone sent you (a .rummagedpack file; dropping it "
                                           "on the window or double-clicking it works too)")
        packs_menu.setToolTipsVisible(True)
        for action in (self.new_pack_action, self.edit_pack_action, self.copy_pack_action, self.check_pack_action,
                       self.check_runs_action, self.grow_pack_action):
            packs_menu.addAction(action)
        packs_menu.addSeparator()
        packs_menu.addAction(self.import_pack_action)
        packs_menu.addAction(self.export_pack_action)
        packs_menu.addSeparator()
        packs_menu.addAction(self.registry_action)
        packs_menu.addAction(self.categories_action)
        packs_menu.addSeparator()
        packs_menu.addAction(self.remove_pack_action)
        packs_menu.addAction(self.packs_folder_action)
        self.menuBar().addMenu(self.flags_menu)
        help_menu = self.menuBar().addMenu("Help")
        self.getting_started_action = QAction("Getting started…", self, triggered=self.show_getting_started)
        help_menu.addAction(self.getting_started_action)
        self.tour_action = QAction("Guided tour…", self, triggered=lambda: self.start_tour())
        self.tour_action.setToolTip("A walk through a first run: a data pack, papers, the run and its results")
        help_menu.addAction(self.tour_action)
        self.how_packs_action = QAction("How data packs work…", self, triggered=self.show_how_packs_work)
        help_menu.addAction(self.how_packs_action)
        help_menu.addSeparator()
        self.report_action = QAction("Report a problem…", self, triggered=self.report_problem)
        self.report_action.setToolTip("Save one file to send to the developer: what happened, the app's version and "
                                      "error log, and a run's settings (no keys, no papers)")
        help_menu.addAction(self.report_action)
        self.update_action = QAction("Check for updates…", self, triggered=lambda: self.check_for_updates())
        self.update_action.setToolTip("Is a newer version out? Asks GitHub for the latest release (nothing about you "
                                      "is sent) and offers its download for this computer.")
        help_menu.addAction(self.update_action)
        self.about_action = QAction("About RUMMAGED", self, triggered=self.show_about)
        self.about_action.setMenuRole(QAction.MenuRole.AboutRole)      # macOS: in the app menu
        help_menu.addAction(self.about_action)

        from parameter_extractor.gui.multi_runs import FocusedRun, QueueRun
        self.focused_run = FocusedRun(self)
        self.focused_run.finished.connect(self._multi_done)
        self.queue_run = QueueRun(self)
        self.queue_run.finished.connect(self._multi_done)
        self.lookups_action.setChecked(self.pubchem_box.isChecked())
        self.lookups_action.toggled.connect(self.pubchem_box.setChecked)
        self.pubchem_box.toggled.connect(self.lookups_action.setChecked)

        # the estimate follows every option that changes what a run asks (estimate_line.py)
        for signal in (self.profile_combo.currentIndexChanged, self.passes_combo.currentIndexChanged,
                       self.pack_combo.currentIndexChanged, self.batch_box.toggled, self.auto_figures_box.toggled,
                       self.suggest_box.toggled, self.equations_box.toggled):
            signal.connect(lambda *_: self.estimate_line.refresh(shown=not self.params.focused))

        self._load_preferences()
        self._update_run_enabled()

    # ---- layout ---------------------------------------------------------------

    def _build_inputs(self) -> QWidget:
        """The data pack, then three panes -- Papers, Parameters, Run options -- and the notes below them.
        Set-once things (ADS token, results folder, online lookups) are in Settings (gui/settings_dialog.py, the
        Settings menu); their widgets keep their names here. The Anthropic API key is set in the Models window, like
        every other service's: `key_edit` holds it here (never shown)."""
        from parameter_extractor.gui.paper_list import PaperListPanel
        from parameter_extractor.gui.parameter_panel import ParameterPanel
        from parameter_extractor.gui.settings_dialog import SettingsDialog
        self.settings_dialog = SettingsDialog(self)
        self.settings_dialog.closed.connect(self._save_preferences)
        # W5: a notice when a long run ends (or waits for a review) while the app is in the background
        from parameter_extractor.gui.notify import Notifier
        self.notifier = Notifier(self, enabled=lambda: self.settings_dialog.notify_box.isChecked())
        d = self.settings_dialog
        self.key_edit = QLineEdit(self, echoMode=QLineEdit.EchoMode.Password)   # the Anthropic key in use (Models >
        self.key_edit.hide()                                                    # Anthropic API sets it; never shown)
        self.ads_edit, self.remember_ads_box = d.ads_edit, d.remember_ads_box
        self.zotero_key_edit, self.remember_zotero_box = d.zotero_key_edit, d.remember_zotero_box
        # papers added from Zotero (as listed -> (library, item key)), tagged there when their run ends
        from parameter_extractor.gui.zotero_tagging import ZoteroTagging
        self.zotero_origins: dict = {}
        self.zotero_attach: set = set()   # papers (as listed) whose data is attached in Zotero after a run
        self.zotero_tagging = ZoteroTagging(self)
        self.zotero_tagging.finished.connect(lambda line: self.status.setText(f"{self.status.text()} {line}"))
        self.zotero_tagging.key_kept.connect(lambda key: key_store.save_key(key, key_store.ZOTERO_LOCAL_ACCOUNT))
        self._single_item = None
        self.out_edit, self.pubchem_box = d.out_edit, d.pubchem_box
        for edit in (self.key_edit, self.out_edit):
            edit.textChanged.connect(self._update_run_enabled)
        if d.handoff_box is not None:          # developer builds only
            d.handoff_box.toggled.connect(self._update_run_enabled)
            d.handoff_edit.textChanged.connect(self._update_run_enabled)

        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        # the workflow, numbered (scientists new to the app): 1 data pack, 2 papers, 3 what to
        # extract, 4 options, 5 run -- results below
        head = QHBoxLayout()
        head.addWidget(_step("1", "Data pack",
                             "A data pack decides what is extracted: the dataset's columns, the compounds and "
                             "methods it knows, and the steps that read a paper. Choose the one for your field, or "
                             "make your own (New…)."))
        from parameter_extractor import packs
        self.pack_combo = QComboBox()
        for pack_id, pack in sorted(packs.available().items(), key=lambda kv: kv[1].label):
            self.pack_combo.addItem(pack.label, pack_id)
            self.pack_combo.setItemData(self.pack_combo.count() - 1, pack.manifest.description,
                                        Qt.ItemDataRole.ToolTipRole)
        self.pack_combo.setToolTip("The data pack used for this run: which columns the dataset has and what is read "
                                   "from each paper. Hover over a pack in the list for its description.")
        self.pack_combo.currentIndexChanged.connect(self._on_pack_changed)
        self.pack_combo.setMinimumContentsLength(22)
        head.addWidget(self.pack_combo)
        self.new_pack_btn = QPushButton("New…", clicked=lambda: self.new_pack())
        self.new_pack_btn.setToolTip("Make a data pack for your own field: from a template, a copy of another pack, "
                                     "or drafted automatically from a few sample papers.")
        self.edit_pack_btn = QPushButton("Edit…", clicked=self._edit_current_pack)
        self.edit_pack_btn.setToolTip("Look at or change this data pack: its columns, compounds, steps and rules. "
                                      "The app's own packs can be viewed and copied.")
        self.packs_btn = QPushButton("All data packs…", clicked=self.open_packs_window)
        self.packs_btn.setToolTip("Every data pack and shared module: what each is made of and what happens to a paper "
                                  "with it (every request to the AI model and where it comes from).")
        head.addWidget(self.new_pack_btn)
        head.addWidget(self.edit_pack_btn)
        head.addWidget(self.packs_btn)
        head.addSpacing(12)
        from parameter_extractor.gui.widgets import ElidedLabel
        self.pack_description = ElidedLabel()          # one line, '…' where it doesn't fit; all of it on hover
        mute(self.pack_description)
        self.pack_description.setMinimumWidth(100)
        head.addWidget(self.pack_description, 1)
        v.addLayout(head)
        self.mode_label = QLabel()                    # what the run will do (shown beside the Run button)
        self.mode_label.setStyleSheet("QLabel { font-weight: 600; color: palette(link); }")
        self.mode_label.setToolTip("What pressing the button will do. Everything ticked under 'What to extract': a "
                                   "full extraction (several papers: one after another). A whole step unticked: "
                                   "the extraction skips it. Single values unticked: a quick, cheaper search for just "
                                   "those values (a 'focused search').")

        self.top_split = QSplitter(Qt.Orientation.Horizontal)
        papers_box, frame = _step_box("2", "Papers", "The papers to read: add PDFs (or drop them on the window), "
                                                     "type an arXiv ID or DOI, or add a list.")
        self.papers_box = papers_box                     # (the guided tour highlights the boxes)
        pl = QVBoxLayout(frame)
        self.papers = PaperListPanel()
        self.papers.changed.connect(self._update_run_enabled)
        self.papers.message.connect(self.status_message)
        self.papers.selected.connect(self._paper_selected)
        self.papers.zotero_requested.connect(self.add_from_zotero)
        self.pdf_edit = self.papers.id_edit            # the typed paper: run directly, or Enter adds it
        self.pdf_edit.textChanged.connect(self._update_run_enabled)
        pl.addWidget(self.papers)
        self.top_split.addWidget(papers_box)

        params_box, frame = _step_box("3", "What to extract", "The data pack's steps and the values each one reads. "
                                                              "Everything ticked = the full dataset. Untick what you "
                                                              "don't need.")
        self.params_box = params_box
        ql = QVBoxLayout(frame)
        self.params = ParameterPanel()
        self.params.changed.connect(self._update_run_enabled)
        ql.addWidget(self.params)
        self.top_split.addWidget(params_box)

        options_box, frame = _step_box("4", "AI model selection", "How the papers are read: an AI model through its "
                                       "API (Claude by default), a local model, or another agent you give the "
                                       "requests to -- then that way's settings, and what else is done and saved.")
        self.options_box = options_box
        ol = QVBoxLayout(frame)
        ol.setContentsMargins(4, 4, 4, 4)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        options = self._build_options()
        scroll.setWidget(options)
        ol.addWidget(scroll)
        # never narrower than its content (no sideways scrolling here: a narrower column cut off its right edge)
        options_box.setMinimumWidth(options.minimumSizeHint().width() + scroll.verticalScrollBar().sizeHint().width()
                                    + 2 * 4 + 6)
        self.top_split.addWidget(options_box)
        self.top_split.setStretchFactor(0, 3)
        self.top_split.setStretchFactor(1, 4)
        self.top_split.setStretchFactor(2, 3)
        self.top_split.setSizes([330, 430, 330])
        saved = self._settings.value("top_split")
        if saved is not None:
            self.top_split.restoreState(saved)
        self.top_split.splitterMoved.connect(lambda *_: self._settings.setValue("top_split",
                                                                                 self.top_split.saveState()))
        v.addWidget(self.top_split, 1)

        return page

    def show_how_packs_work(self) -> None:
        """Steps, calculations, data packs, modules (the words the windows use) and where model requests come from."""
        from PySide6.QtWidgets import QDialog, QTextBrowser
        from parameter_extractor import pack_overview
        dlg = QDialog(self)
        dlg.setWindowTitle("How data packs work")
        fit_to_screen(dlg, 820, 640)
        v = QVBoxLayout(dlg)
        view = QTextBrowser()
        view.document().setDocumentMargin(18)
        view.setHtml(pack_overview.parts_html("How data packs work")
                     + "<p>To see every request and calculation of a particular data pack, and where each one comes "
                       "from, open <i>Data Packs › All data packs and modules…</i> or the pack's <i>Overview</i> "
                       "tab.</p>")
        v.addWidget(view, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        open_btn = QPushButton("All data packs and modules…")
        wanted = []                               # opened once this window has closed, not from inside it
        open_btn.clicked.connect(lambda: (wanted.append(True), dlg.accept()))
        row.addWidget(open_btn)
        close = QPushButton("Close", default=True)
        close.clicked.connect(dlg.accept)
        row.addWidget(close)
        v.addLayout(row)
        dlg.exec()
        if wanted:
            self.open_packs_window()

    def check_for_updates(self) -> None:
        """Help > Check for updates…: asks now and says what it found (gui/update_check.py)."""
        self._update_asked = True
        self.status_message("Checking for a new version…")
        self.update_checker.start()

    def check_for_updates_quietly(self) -> None:
        """When the app opens (gui/app.py): the built app, once a day, if Settings allows; a newer version shows a
        line at the top of the window, anything else nothing."""
        from parameter_extractor.gui import update_check
        if update_check.automatic_allowed():
            self.update_checker.start()

    def _update_checked(self, result) -> None:
        from parameter_extractor.gui import update_check
        self.update_checker.finish()
        if self._update_asked:
            self._update_asked = False
            self.status_message(START_TEXT if not self._busy else "")
            update_check.show_result(self, result)
        else:
            self.update_banner.show_result(result)

    def report_problem(self) -> None:
        """Help > Report a problem… (gui/report_problem.py): the last run's folder offered."""
        from parameter_extractor.gui.report_problem import ReportProblemDialog
        info = {"Data pack": self.pack_combo.currentData() or "",
                "Model profile": self.profile_combo.currentData() or ""}
        ReportProblemDialog(self, getattr(self, "_last_run_dir", None), {k: v for k, v in info.items() if v}).exec()

    def show_about(self) -> None:
        """The app's name, what it stands for and its version (Parameter Extractor became RUMMAGED)."""
        from parameter_extractor import APP_FULL_NAME, APP_TITLE, __version__
        from PySide6.QtWidgets import QDialog, QDialogButtonBox
        dlg = QDialog(self)                               # the full logo large over the name 
        dlg.setWindowTitle(f"About {APP_TITLE}")
        v = QVBoxLayout(dlg)
        v.setContentsMargins(28, 24, 28, 18)
        v.setSpacing(10)
        logo = QPixmap(str(Path(__file__).parent / "resources" / "logo.png"))   # the full logo (the icon: the box)
        if not logo.isNull():
            ratio = self.devicePixelRatioF()
            image = logo.scaledToWidth(round(480 * ratio), Qt.TransformationMode.SmoothTransformation)
            image.setDevicePixelRatio(ratio)
            picture = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
            picture.setPixmap(image)
            v.addWidget(picture)
        text = QLabel(f"<h2>{APP_TITLE}</h2><p>{APP_FULL_NAME}</p><p>Version {__version__}</p>"
                      "<p style='color:gray'>Reads the papers you choose and fills a dataset with the values they "
                      "report, for you to review. Formerly Parameter Extractor.</p>",
                      textFormat=Qt.TextFormat.RichText, wordWrap=True, alignment=Qt.AlignmentFlag.AlignCenter)
        text.setFixedWidth(480)
        v.addWidget(text, 0, Qt.AlignmentFlag.AlignHCenter)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok, accepted=dlg.accept)
        v.addWidget(buttons)
        self._about_dialog = dlg
        dlg.exec()

    def start_tour(self) -> None:
        """Help > Guided tour…, and the first time the app opens (gui/tour.py)."""
        from parameter_extractor.gui.tour import GuidedTour
        if self._busy or (getattr(self, "tour", None) is not None and self.tour.active):
            return
        self.tour = GuidedTour(self)
        self.tour.start()

    def start_tour_if_new(self) -> None:
        """The tour on a first launch only: someone who used the app before (a saved window layout) isn't shown it on
        updating -- Help > Guided tour… is there for them."""
        from parameter_extractor.gui.tour import TOUR_DONE, should_start
        if not should_start():
            return
        if self._settings.contains("main_split_v2") or self._settings.contains("top_split"):
            self._settings.setValue(TOUR_DONE, True)
            return
        self.start_tour()

    def show_getting_started(self) -> None:
        """The workflow, step by step (Help menu; also offered on first launch): gui/help_window.py."""
        from parameter_extractor.gui.help_window import GettingStartedDialog
        GettingStartedDialog(self).exec()

    def _edit_current_pack(self) -> None:
        """The editor for the pack chosen above (the menu's Edit… asks which one)."""
        from parameter_extractor import packs
        pack = packs.available().get(self.pack_combo.currentData() or "")
        if pack is not None:
            self._open_pack_editor(pack.folder)

    def _show_pack_description(self) -> None:
        from parameter_extractor import packs
        pack = packs.available().get(self.pack_combo.currentData() or "")
        text = (pack.manifest.description or "") if pack else ""
        first = text.split(". ")[0].rstrip(".") + "." if text else ""
        self.pack_description.setText(first)
        self.pack_description.setToolTip(text)

    @staticmethod
    def _section(title: str) -> QLabel:
        label = QLabel(title)
        label.setStyleSheet("QLabel { font-weight: 600; margin-top: 8px; }")
        return label

    def _build_options(self) -> QWidget:
        """The run options, grouped (they had outgrown one dropdown). The groups for several
        papers and for a focused search only show when they apply."""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(6, 0, 6, 6)
        v.setSpacing(4)

        # how the papers are read: the choice decides which of the settings below apply (only those show)
        self.method_box = QWidget()
        mb = QVBoxLayout(self.method_box)
        mb.setContentsMargins(0, 4, 0, 0)
        mb.setSpacing(2)
        from PySide6.QtWidgets import QButtonGroup, QRadioButton
        self.method_group = QButtonGroup(self)
        self.method_buttons: Dict[str, QRadioButton] = {}
        for key, label, tip in METHODS:
            button = QRadioButton(label)
            button.setToolTip(tip)
            self.method_group.addButton(button)
            self.method_buttons[key] = button
            mb.addWidget(button)
            button.toggled.connect(lambda on, key=key: on and self._method_chosen(key))
        v.addWidget(self.method_box)
        head = QHBoxLayout()
        head.setContentsMargins(0, 8, 0, 0)
        self.method_header = QLabel()                 # the chosen way, over its settings
        self.method_header.setStyleSheet("QLabel { font-weight: 700; font-size: 14px; }")
        head.addWidget(self.method_header, 1)
        self.models_btn = QPushButton("Models…", clicked=lambda: self.open_models())
        self.models_btn.setToolTip("Model profiles and connections: which models read a paper, where they run, and "
                                   "their settings (Models menu).")
        head.addWidget(self.models_btn)
        v.addLayout(head)
        self.method_note = QLabel(wordWrap=True)      # one line on the chosen way
        mute(self.method_note)
        v.addWidget(self.method_note)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.profile_combo = QComboBox()
        self.profile_combo.currentIndexChanged.connect(lambda _i: self._profile_chosen())
        form.addRow("Model:", self.profile_combo)
        self.profile_models = QLabel(wordWrap=True)       # which models the chosen profile uses
        mute(self.profile_models)
        form.addRow("", self.profile_models)
        self.passes_combo = QComboBox()
        for n, label in ((1, "Once"), (2, "Twice, keep the majority"), (3, "Three times, keep the majority")):
            self.passes_combo.addItem(label, n)
        self.passes_combo.setToolTip(
            "Read each paper's values more than once and keep the value most readings agree on. Catches values a "
            "single reading misses now and then, at the cost of those readings. Recommended: three times with "
            "Economy, once with Standard or Balanced. Disagreements are listed under Things to check.")
        form.addRow("Read values:", self.passes_combo)
        self._models_form = form
        v.addLayout(form)
        # a local model: none set up yet -> the setup, right here
        self.local_setup = QWidget()
        ls = QVBoxLayout(self.local_setup)
        ls.setContentsMargins(0, 0, 0, 0)
        self.local_setup_note = QLabel("No local model is set up yet. The app checks what this computer (or one on "
                                       "your network) can run, downloads a model that fits and makes a profile.",
                                       wordWrap=True)
        mute(self.local_setup_note)
        ls.addWidget(self.local_setup_note)
        self.local_setup_btn = QPushButton("Set up a local model…", clicked=lambda: self.open_models("setup"))
        self.local_setup_btn.setToolTip("Models > Set up a local model: Ollama on this computer or another one on "
                                        "your network, a model that fits its graphics memory, and a profile for it.")
        ls.addWidget(self.local_setup_btn, 0, Qt.AlignmentFlag.AlignLeft)
        v.addWidget(self.local_setup)
        # another agent: the requests exported as one package, its answers imported
        self.agent_widget = QWidget()
        av = QVBoxLayout(self.agent_widget)
        av.setContentsMargins(0, 0, 0, 0)
        av.setSpacing(10)
        self.agent_steps = QWidget()                 # three short steps: a number, a title, one muted line
        grid = QGridLayout(self.agent_steps)
        grid.setContentsMargins(0, 2, 0, 2)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        for row, (title, detail) in enumerate(AGENT_STEPS):
            number = QLabel(f"<span style='color: palette(link); font-weight: 700;'>{row + 1}</span>")
            grid.addWidget(number, row, 0, Qt.AlignmentFlag.AlignTop)
            words = QLabel(f"<b>{title}</b><br><span style='color: palette(placeholder-text);'>{detail}</span>",
                           wordWrap=True, textFormat=Qt.TextFormat.RichText)
            grid.addWidget(words, row, 1)
        grid.setColumnStretch(1, 1)
        av.addWidget(self.agent_steps)
        arow = QHBoxLayout()
        self.agent_export_btn = QPushButton("Export requests…", clicked=lambda: self.export_requests())
        self.agent_export_btn.setToolTip("Write the chosen papers' requests as one package for your agent (nothing "
                                         "is sent); the same as step 5's button.")
        self.agent_import_btn = QPushButton("Import answers…", clicked=lambda: self.import_answers())
        self.agent_import_btn.setToolTip("Choose a package your agent has answered: its papers are read with those "
                                         "answers (no requests sent).")
        arow.addWidget(self.agent_export_btn)
        arow.addWidget(self.agent_import_btn)
        arow.addStretch(1)
        av.addLayout(arow)
        self.agent_note = QLabel("Not validated like Claude: review the values.", wordWrap=True)
        self.agent_note.setToolTip("The app checks only that each answer fits its format, not that the values are "
                                   "right: compare them with the papers.")
        mute(self.agent_note)
        av.addWidget(self.agent_note)
        v.addWidget(self.agent_widget)
        self.batch_box = QCheckBox("Half price, slower (batch mode)")
        self.batch_box.setToolTip("Anthropic answers these requests at half the price, but each step waits in a queue "
                                  "-- usually a few minutes, at most 24 hours -- so a paper takes much longer. The "
                                  "results are the same. Best for papers you don't need right away.")
        self._batch_tip = self.batch_box.toolTip()
        v.addWidget(self.batch_box)

        # the groups of options, closed until opened
        from parameter_extractor.gui.widgets import CollapsibleSection
        self.paper_text_section = CollapsibleSection("Paper text")
        v.addWidget(self.paper_text_section)
        self.arxiv_box = QCheckBox("Read the arXiv version when there is one")
        self.arxiv_box.setToolTip("If the paper is on arXiv, read arXiv's text instead of the PDF: cheaper (less text "
                                  "to read) and exact table values. It is the preprint, which can differ from the "
                                  "published paper (noted under Things to check), and its figures can't be "
                                  "digitized. Papers added by arXiv ID or DOI are always read from arXiv.")
        self.si_box = QCheckBox("Also read the supplementary information")
        self.si_box.setChecked(True)
        self.si_box.setToolTip("Put the supplementary PDF in the same folder as the paper, named like the paper plus "
                               "'_SI' (e.g. smith2020.pdf and smith2020_SI.pdf). It is read with the paper; its pages "
                               "are cited as S1, S2, ...")
        self.paper_text_section.body.addWidget(self.arxiv_box)
        self.paper_text_section.body.addWidget(self.si_box)

        self.review_widget = QWidget()            # not used by a focused search: hidden then
        rv = QVBoxLayout(self.review_widget)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(4)
        self.reading_section = CollapsibleSection("While reading")
        rv.addWidget(self.reading_section)
        self.suggest_box = QCheckBox("Suggest values the data pack has no column for")
        self.suggest_box.setChecked(True)
        self.suggest_box.setToolTip("Also note conditions and compounds the dataset has no column for yet (e.g. a "
                                    "stirring rate) and offer them at the end, so you can add them as new columns. "
                                    "Untick for a shorter review at the end.")
        self.auto_figures_box = QCheckBox("Read simple plots automatically")
        self.auto_figures_box.setToolTip(
            "For figures you choose to digitize: a simple bar chart or scatter plot is read without opening the "
            "digitizer (and listed under Things to check, so you can verify it). Other figures open in the digitizer "
            "as usual. With 'Don't stop for figures': every figure of each paper is tried.")
        self.dont_stop_box = QCheckBox("Don't stop for figures")
        self.dont_stop_box.setToolTip(
            "Off (the default): each paper's figures open in an overview as soon as it has been read, to digitize or "
            "skip while the extraction carries on (a run of several papers: one overview, the papers' figures "
            "joining it as each is read). On: the run never waits for you -- with 'Read simple plots "
            "automatically' the simple plots are read, the other figures left out; they can be digitized after "
            "the run (a link at the end, or File › Review a run's unread figures…).")
        self.shared_box = QCheckBox("Fill in methods the experiments share")
        self.shared_box.setChecked(True)
        self.shared_box.setToolTip(
            "Methods stated once are filled into the experiments that don't repeat them -- within an experiment set or "
            "figure when its rows agree, across the paper when every row agrees (analysis, vessel, solvent ...), and "
            "between related columns (e.g. the sampled temperature from the initial one when every row giving both has "
            "them equal). Assumed, and listed under Things to check; never over a value the paper gives. Done on this "
            "computer, no extra cost. Rows of calculated values or of data from other papers are left alone.")
        self.text_rows_box = QCheckBox("Make rows from results in the body text too")
        self.text_rows_box.setToolTip(
            "Off (the default): rows come only from the paper's tables and the figures you digitize. On: a result "
            "stated in the text or a caption also gets a row when the paper gives its conditions completely "
            "(composition, temperature and duration). Text results are often passing remarks that repeat a table's "
            "data, so they are left out unless you turn this on; they are listed as excluded in the run's notes.")
        self.check_all_box = QCheckBox("Answer for every value of the steps (for tests; about 5-10% more)")
        self.check_all_box.setToolTip(
            "For controlled tests: each step has to say, for every value it asks for, whether the paper reports it "
            "(reported / not reported / unclear, with a note) -- written to parameter_checks.csv, with a flag where "
            "the answers and the values disagree. It changes what the steps are asked, so compare runs made the "
            "same way. Single columns, compounds included, are marked 'Must answer' in the data pack's Columns "
            "tab: those are always answered for.")
        for box in (self.suggest_box, self.text_rows_box, self.shared_box, self.auto_figures_box, self.dont_stop_box,
                    self.check_all_box):
            self.reading_section.body.addWidget(box)

        self.saved_section = CollapsibleSection("Saved with the results")
        rv.addWidget(self.saved_section)
        self.images_box = QCheckBox("Images of the tables and digitized figures")
        self.images_box.setChecked(True)
        self.images_box.setToolTip("Keep a crop of every table (the Tables tab) and the images of the figures you "
                                   "digitize in the run folder, for checking values and flags against the paper.")
        self.all_figures_box = QCheckBox("Also images of figures not digitized")
        self.all_figures_box.setToolTip("Figures are rendered for the figure review; normally only the ones you "
                                        "digitize are kept. Tick to keep every figure's image.")
        self.images_box.toggled.connect(self.all_figures_box.setEnabled)
        self.equations_box = QCheckBox("Numbered equations as text (LaTeX)")
        self.equations_box.setToolTip("Equations the authors number ('(1)', 'Eq. 2') are always shown in the Equations "
                                      "tab as images. Ticked, they're also written out as LaTeX (about 2 cents for a "
                                      "dozen equations).")
        for box in (self.images_box, self.all_figures_box, self.equations_box):
            self.saved_section.body.addWidget(box)
        v.addWidget(self.review_widget)

        # only with several papers (a full extraction runs them as a queue)
        self.multi_widget = QWidget()
        mv = QVBoxLayout(self.multi_widget)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.setSpacing(4)
        mv.addWidget(self._section("Several papers"))
        self.review_variables_box = QCheckBox("Review suggested new columns at the end")
        self.review_variables_box.setToolTip("When every paper is done, each paper's suggested new columns are shown in "
                                             "turn (your choices carry over). Unticked, they stay out of the dataset "
                                             "(listed in each paper's new_variables.json).")
        mv.addWidget(self.review_variables_box)
        self._first_group = v.indexOf(self.paper_text_section)   # the groups that apply to this run: first of them
        v.insertWidget(self._first_group, self.multi_widget)

        # only for a focused search (single parameters unticked)
        self.focused_widget = QWidget()
        fv = QVBoxLayout(self.focused_widget)
        fv.setContentsMargins(0, 0, 0, 0)
        fv.setSpacing(4)
        fv.addWidget(self._section("Searching for a few values"))
        self.words_edit = QLineEdit(placeholderText="Search words, e.g. EXOFAST (optional)")
        self.words_edit.setToolTip("Only papers containing one of these words are read, and only the passages around "
                                   "them (separate words with commas). Left empty: words from the chosen values' "
                                   "descriptions.")
        self.tables_box = QCheckBox("Keep whole tables")
        self.tables_box.setToolTip("When a search word is in or just above a table, read the whole table -- table rows "
                                   "rarely contain the search words themselves. Costs a little more.")
        self.plan_box = QCheckBox("One row per sample, as in a full extraction")
        self.plan_box.setToolTip("First work out each paper's samples (as a full extraction does), then find the "
                                 "values for each sample. Roughly doubles the cost of a search.")
        self.whole_box = QCheckBox("Read the whole paper (finds more, costs more)")
        self.whole_box.setToolTip("Normally only the passages around the search words are read. Tick to read the whole "
                                  "paper instead.")
        self.whole_box.toggled.connect(lambda on: self.tables_box.setEnabled(not on))
        self.check_every_box = QCheckBox("Answer for every value, found or not (for tests)")
        self.check_every_box.setToolTip("The model has to say, for each value you chose, whether the paper reports it "
                                        "(reported / not reported / unclear, with a note) -- written to "
                                        "parameter_checks.csv. For controlled tests of what a search finds.")
        for x in (self.words_edit, self.tables_box, self.plan_box, self.whole_box, self.check_every_box):
            fv.addWidget(x)
        v.insertWidget(self._first_group, self.focused_widget)
        v.addStretch(1)
        return w

    def option_toggles(self) -> List[QCheckBox]:
        """The on/off run options, in the panel's order."""
        return [self.batch_box, self.arxiv_box, self.si_box, self.suggest_box, self.text_rows_box, self.shared_box, self.auto_figures_box,
                self.dont_stop_box, self.check_all_box, self.images_box, self.all_figures_box, self.equations_box]

    def _update_options_summary(self, *_args) -> None:
        """Kept for callers of the old summary line: the mode line says what the run will do now."""
        self._update_mode()

    def run_items(self) -> list:
        """The papers to run: the list, plus a paper typed in the field and not yet added."""
        items = self.papers.items()
        typed = self.paper_item() if self.pdf_edit.text().strip() else None
        if typed is not None and str(typed) not in {str(i) for i in items}:
            items = items + [typed]
        return items

    def _update_mode(self) -> None:
        """The mode line, the Run button's text, and which option groups show: several papers -> a queue
        (multi_widget), single parameters unticked -> a focused search (focused_widget)."""
        n = len(self.run_items())
        agent = self.method == "agent"
        focused = self.params.focused and not agent      # another agent answers a full extraction's requests
        self.multi_widget.setVisible(n > 1 and not focused)
        self.focused_widget.setVisible(focused)
        self.review_widget.setVisible(not focused)     # figures, new variables, saved images: full extraction only
        # a focused search: one call per paper; another agent: each request answered once
        self._models_form.setRowVisible(self.passes_combo, not focused and not agent)
        if agent:
            off = self.params.stages_off()
            self.mode_label.setText(f"Export the requests of {counted(n, 'paper')} for your agent -- one package, "
                                    f"nothing sent" + (f" -- without {', '.join(off)}" if off else "") if n else
                                    "Export the requests for your agent")
            self.run_btn.setText("Export requests…")
            if hasattr(self, "estimate_line"):
                self.estimate_line.refresh(shown=False)
            return
        if focused:
            k = len(self.params.checked_columns())
            self.mode_label.setText(f"Search for {k} value{'s' if k != 1 else ''} only"
                                    + (f" in {n} papers" if n > 1 else ""))
            self.run_btn.setText(f"Search {n} paper{'s' if n != 1 else ''}" if n else "Search")
        else:
            off = self.params.stages_off()
            narrowed = self.params.scope_summary()
            self.mode_label.setText("Full extraction" + (f" of {n} papers (one after another)" if n > 1 else "")
                                    + (f" -- without {', '.join(off)}" if off else "")
                                    + (f" -- only {narrowed}" if narrowed else ""))
            self.run_btn.setText(f"Extract data from {n} papers" if n > 1 else "Extract data")
        if hasattr(self, "estimate_line"):
            self.estimate_line.refresh(shown=not focused)

    def _model_store(self):
        from parameter_extractor.model_profiles import ModelStore
        return ModelStore(self.models_path)

    def _refresh_profiles(self) -> None:
        """The Model list: every profile (model_profiles.py) -- the Claude defaults first, then the user's own grouped
        by connection; the chosen one decides where requests go."""
        from parameter_extractor import model_profiles as mp
        store = self._model_store()
        method = self.method if self.method != "agent" else "api"     # the agent's runs (imports) take no model
        wanted = self.profile_combo.currentData() or self._settings.value(f"model_profile/{method}", "") or \
            self._settings.value("model_profile", "standard") or "standard"
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        last = None
        for p in store.profiles():
            if self._profile_kind(store, p) != method:              # only the chosen way's models
                continue
            if last is not None and p.connection != last:
                self.profile_combo.insertSeparator(self.profile_combo.count())
            last = p.connection
            label = p.label + (" (changed)" if store.is_changed(p.id) else "")   # short: the column is narrow;
            self.profile_combo.addItem(label, p.id)                               # its models on the line below
            tip = dict((k, t) for k, _l, t in MODEL_PROFILE_CHOICES).get(p.id, "") if p.builtin else ""
            self.profile_combo.setItemData(self.profile_combo.count() - 1,
                                           (tip + "<br><br>" if tip else "") + mp.summary(store, p),
                                           Qt.ItemDataRole.ToolTipRole)
        self.profile_combo.setToolTip("Which models read the paper and where they run. Hover over an entry for its "
                                      "models; Models… to change them or add your own.")
        self.profile_combo.setCurrentIndex(max(0, self.profile_combo.findData(wanted)))
        self.profile_combo.blockSignals(False)
        self._profile_chosen()
        self._show_method()

    @staticmethod
    def _profile_kind(store, profile) -> str:
        """'local' for a profile on a server of the user's own (this computer or their network), else 'api' (Claude,
        or a hosted service: OpenAI, Gemini, NVIDIA, ...)."""
        conn = store.connection(profile.connection) if profile else None
        return "local" if conn is not None and not conn.is_anthropic and conn.is_private and not conn.service \
            else "api"

    @property
    def method(self) -> str:
        """How the papers are read (step 4): 'api', 'local' or 'agent'."""
        return getattr(self, "_method", "api")

    def set_method(self, key: str) -> None:
        """Choose how the papers are read (the step's radio buttons do the same)."""
        button = self.method_buttons.get(key)
        if button is not None and not button.isChecked():
            button.setChecked(True)                  # -> _method_chosen
        elif button is not None:
            self._method_chosen(key)

    def _method_chosen(self, key: str) -> None:
        if key == self.method and getattr(self, "_method_shown", False):
            return
        if self.profile_combo.currentData() and self.method != "agent":   # each way keeps its own model
            self._settings.setValue(f"model_profile/{self.method}", self.profile_combo.currentData())
        self._method = key
        self._settings.setValue("model_method", key)
        if self.profile_combo.count() or key != "agent":
            self._refresh_profiles()                 # -> _show_method
        else:
            self._show_method()

    def choose_profile(self, profile_id: str) -> None:
        """A profile chosen from outside the list (the Models window, the tour): its way first, then it."""
        store = self._model_store()
        p = store.profile(profile_id)
        if p is None:
            return
        self._settings.setValue(f"model_profile/{self._profile_kind(store, p)}", profile_id)
        self.set_method(self._profile_kind(store, p))
        i = self.profile_combo.findData(profile_id)
        if i >= 0:
            self.profile_combo.setCurrentIndex(i)

    def _show_method(self) -> None:
        """Only the chosen way's settings show: its model (API, local), how often values are read, batch mode (Claude),
        the local setup (none set up yet), the agent's steps; the other option groups as they apply."""
        if not hasattr(self, "method_header"):
            return
        self._method_shown = True
        method = self.method
        if hasattr(self, "privacy_note"):
            self.privacy_note.setText(PRIVACY_NOTES.get(method, PRIVACY_NOTE))
        button = self.method_buttons[method]
        if not button.isChecked():
            button.blockSignals(True)
            button.setChecked(True)
            button.blockSignals(False)
        self.method_header.setText(METHOD_HEADERS[method])
        self.method_note.setText(METHOD_NOTES[method])
        agent = method == "agent"
        no_local = method == "local" and self.profile_combo.count() == 0
        self._models_form.setRowVisible(self.profile_combo, not agent and not no_local)
        self._models_form.setRowVisible(self.profile_models, not agent and not no_local and
                                        bool(self.profile_models.text()))
        self.local_setup.setVisible(no_local)
        self.agent_widget.setVisible(agent)
        self.batch_box.setVisible(method == "api")
        self.equations_box.setVisible(not agent)     # equations as LaTeX: not asked of another agent
        self._update_run_enabled()

    def _profile_provider(self) -> str:
        """'anthropic' or 'local' (a model server) for the chosen profile."""
        from parameter_extractor import model_profiles as mp
        store = self._model_store()
        p = store.profile(self.profile_combo.currentData() or "standard")
        conn = store.connection(p.connection) if p else None
        return "anthropic" if conn is None or conn.is_anthropic else "local"

    def _profile_chosen(self) -> None:
        self._show_profile_models()
        self._batch_available()
        self._update_run_enabled()

    def _show_profile_models(self) -> None:
        """The line under the Model dropdown: the chosen profile's models, or the server it runs on."""
        store = self._model_store()
        p = store.profile(self.profile_combo.currentData() or "standard")
        if p is None:
            self.profile_models.setText("")
            return
        conn = store.connection(p.connection)
        if conn is not None and not conn.is_anthropic:
            text = f"On {conn.name}"
        else:
            text = BUILTIN_MODELS.get(p.id, "") if p.builtin and not store.is_changed(p.id) else ""
            if not text:
                models = list(dict.fromkeys(m for m in (p.roles or {}).values() if m))
                text = ", ".join(models)
        self.profile_models.setText(text)
        self.profile_models.setHidden(not text)
        if hasattr(self, "method_header"):
            self._models_form.setRowVisible(self.profile_models, bool(text) and self.method != "agent")

    def _batch_available(self) -> None:
        """Batch mode is the Anthropic API's; a run on a model server never uses it. With a server the box is greyed
        out and shown unticked (a box that could still be ticked was confusing); the user's
        choice is kept for when a Claude profile is chosen again."""
        anthropic = self._profile_provider() == "anthropic"
        box = self.batch_box
        box.blockSignals(True)
        if anthropic and getattr(self, "_batch_wanted", None) is not None:
            box.setChecked(self._batch_wanted)
            self._batch_wanted = None
        elif not anthropic:
            if getattr(self, "_batch_wanted", None) is None:
                self._batch_wanted = box.isChecked()
            box.setChecked(False)
        box.blockSignals(False)
        box.setEnabled(anthropic and not self._busy_inputs_locked())
        box.setToolTip(getattr(self, "_batch_tip", "") if anthropic else
                       "Not available with a model server: batch mode is the Anthropic API's.")

    def _busy_inputs_locked(self) -> bool:
        return bool(getattr(self, "_inputs_locked", False))

    def batch_mode_wanted(self) -> bool:
        """The user's batch choice, also while a server profile hides it (saved as it was)."""
        wanted = getattr(self, "_batch_wanted", None)
        return self.batch_box.isChecked() if wanted is None else wanted

    def open_anthropic(self) -> None:
        """The Anthropic API's page of the Models window, where its key goes."""
        from parameter_extractor import model_profiles
        self.open_models("connections", select=model_profiles.ANTHROPIC)

    def open_models(self, tab: str = "profiles", on_open=None, select: Optional[str] = None):
        """Models > Model profiles… / Connections… / Set up a local model… (gui/models_window.py). `on_open(window)`
        runs once the window shows (the main tour's branch); a profile the setup made is chosen after Save. Returns
        the window, closed."""
        from PySide6.QtCore import QTimer
        from parameter_extractor.gui.models_window import ModelsWindow
        window = ModelsWindow(self, store=self._model_store(), keys=key_store, tab=tab, select=select,
                              anthropic_key=self.key_edit.text().strip())
        if on_open is not None:
            QTimer.singleShot(0, lambda: on_open(window))
        window.exec()
        if window.saved:
            self.key_edit.setText(window.anthropic_key())     # saved in the keychain by the window
            self._refresh_profiles()
            if window.chosen_profile:
                self.choose_profile(window.chosen_profile)
        return window

    def _fill_flags_menu(self) -> None:
        """Flags: Flag settings…, then the profiles to choose the one in use."""
        from parameter_extractor import flag_settings
        menu = self.flags_menu
        menu.clear()
        menu.setToolTipsVisible(True)
        menu.addAction(self.flag_settings_action)
        menu.addAction(self.import_flags_action)
        menu.addSeparator()
        group = QActionGroup(menu)
        group.setExclusive(True)
        active = flag_settings.active_id()
        for profile in flag_settings.profiles():
            action = QAction(profile.name, menu, checkable=True, checked=profile.id == active)
            action.triggered.connect(lambda _c=False, pid=profile.id: self._use_flag_profile(pid))
            group.addAction(action)
            menu.addAction(action)

    def _use_flag_profile(self, profile_id: str) -> None:
        from parameter_extractor import flag_settings
        flag_settings.save(flag_settings.profiles(), profile_id)
        self._refresh_flags()

    def import_flag_profile(self, path=None) -> Optional[str]:
        """Flags > Import a flag profile…, a dropped .rummagedflags, or one opened from the Finder (gui/flag_share.py)."""
        from parameter_extractor.gui import flag_share
        new = flag_share.import_profile(self, path)
        if new:
            self._fill_flags_menu()
            self._refresh_flags()
        return new

    def open_flag_settings(self):
        """Flags > Flag settings… (gui/flags_window.py). Things to check follows a saved change at once. Returns the
        window, closed."""
        from parameter_extractor.gui.flags_window import FlagsWindow
        window = FlagsWindow(self)
        window.exec()
        if window.saved:
            self._refresh_flags()
        return window

    def open_settings(self) -> None:
        bring_to_front(self.settings_dialog)

    def add_from_zotero(self):
        """The papers step's From Zotero…: papers chosen in the user's Zotero library added to the list."""
        conn = self.settings_dialog.zotero_connection()
        if conn.mode == "web" and not (conn.api_key and conn.user_id):
            self.settings_dialog.show_page("zotero")
            self.open_settings()
            self.status_message("Zotero: add your zotero.org API key and test the connection, then From Zotero… "
                                "again (or choose Zotero on this computer).")
            return None
        from parameter_extractor.gui.zotero_dialog import ZoteroDialog
        dialog = ZoteroDialog(conn, self)
        if dialog.exec() and dialog.chosen:
            self.zotero_origins.update(dialog.origins)
            self.zotero_attach -= set(dialog.origins)
            self.zotero_attach |= set(dialog.attach)
            added = self.papers.add_items(dialog.chosen)
            text = f"Added {added} paper(s) from Zotero."
            if added < len(dialog.chosen):
                text += f" {len(dialog.chosen) - added} already in the list."
            if dialog.problems:
                text += f" Not added ({len(dialog.problems)}): " + "; ".join(dialog.problems[:3])
                text += " …" if len(dialog.problems) > 3 else ""
            self.status_message(text)
        elif dialog.problems:
            self.status_message("Nothing added from Zotero: " + "; ".join(dialog.problems[:3]))
        return dialog

    def tag_in_zotero(self, outcomes, files=None) -> bool:
        """[(paper as listed, read?)]: the papers that came from Zotero tagged there, and `files` ({paper: (its
        dataset, leave out empty columns?)}) attached to the papers ticked for it in the Zotero window (tags as
        chosen in Settings > Zotero); on a thread, the outcome added to the status line. False when nothing is
        done."""
        d = self.settings_dialog
        files = {str(k): v for k, v in (files or {}).items() if str(k) in self.zotero_attach}
        tag, attach = d.zotero_tag_box.isChecked(), bool(files)
        if not (tag or attach) or not self.zotero_origins:
            return False
        from parameter_extractor import packs
        conn = d.zotero_connection()
        local_key = key_store.load_key(key_store.ZOTERO_LOCAL_ACCOUNT) if conn.mode == "local" else ""
        label = packs.current().manifest.label
        return self.zotero_tagging.after_run(conn, outcomes, self.zotero_origins, local_key=local_key, tag=tag,
                                             pack_tag=label if d.zotero_pack_tag_box.isChecked() else "",
                                             files=files if attach else None,
                                             pack_label=label)

    def _build_run_controls(self) -> QVBoxLayout:
        self.run_btn = QPushButton("Extract data", clicked=self._start_run, default=True)
        self.run_btn.setStyleSheet("QPushButton { font-weight: 600; padding: 4px 18px; }")
        self.run_btn.setToolTip("Read the papers and extract the data (step 5). Results appear in the tabs below and "
                                "are saved to the results folder (Settings).")
        self.cancel_btn = QPushButton("Cancel", clicked=self._cancel_run, enabled=False)
        self.skip_figures_btn = QPushButton("Skip figures of the remaining papers", clicked=self._skip_figures)
        self.skip_figures_btn.setHidden(True)
        self.retry_btn = QPushButton("Retry failed papers", clicked=self._retry_failed)
        self.retry_btn.setToolTip("Search again only the papers whose result was 'Couldn't search' (e.g. arXiv was "
                                  "busy), with the same parameters.")
        self.retry_btn.setHidden(True)
        from parameter_extractor.gui.run_progress import ProgressBar, QueueProgress, RunProgress
        self.progress = ProgressBar(minimum=0, maximum=6, value=0)
        self.progress.setActive(False)
        # a paper's steps in its data pack Map's colours and what the step under way is doing (gui/run_progress.py)
        self.run_view = RunProgress(self.progress)
        # a run of several papers: the papers as chips, and the steps of the one under way
        self.queue_view = QueueProgress(self.progress)
        self.status = QLabel(START_TEXT, wordWrap=True)
        self._start_texts = {START_TEXT}                  # the starting lines shown so far (_start_line)
        buttons = QHBoxLayout()
        buttons.addWidget(_step("5", "Run", "Press the button: the papers are read and the values extracted. You "
                                            "may be asked to check figures and new variables along the way."))
        for b in (self.run_btn, self.cancel_btn, self.skip_figures_btn, self.retry_btn):
            buttons.addWidget(b)
        buttons.addSpacing(10)
        buttons.addWidget(self.mode_label)
        buttons.addWidget(self.progress, stretch=1)
        # what's missing before a run (API key, results folder): right under the Run button, where it's seen
        self.settings_hint = QLabel(wordWrap=True)
        self.settings_hint.setStyleSheet("QLabel { color: palette(link); font-weight: 600; }")
        self.settings_hint.linkActivated.connect(self._status_link)
        self.status.setTextFormat(Qt.TextFormat.RichText)
        self.status.linkActivated.connect(self._status_link)
        self.privacy_note = QLabel(PRIVACY_NOTE, wordWrap=True)
        mute(self.privacy_note)
        # W4: what the run will cost and take, before it starts (estimate.py)
        from parameter_extractor.gui.estimate_line import EstimateLine
        self.estimate_line = EstimateLine(self.current_config, self.run_items, lambda: self._busy, self)
        col = QVBoxLayout()
        col.addLayout(buttons)
        col.addWidget(self.estimate_line)
        col.addWidget(self.settings_hint)
        col.addWidget(self.run_view)
        col.addWidget(self.queue_view)
        col.addWidget(self.status)
        col.addWidget(self.privacy_note)
        return col

    def status_message(self, text: str) -> None:
        self.status.setText(text)

    def _build_results(self) -> QTabWidget:
        from parameter_extractor.gui.widgets import GroupedTabBar
        tabs = QTabWidget()
        tabs.setTabBar(GroupedTabBar())              # a colour per group of tabs (themes.MARKS 'tab_*')

        self.rows_table = QTableWidget()
        from parameter_extractor.gui.widgets import ColumnGroupBand
        self.rows_band = ColumnGroupBand(self.rows_table)         # names each block of columns once
        # W2: double-click a value to correct it (saved with the run; right-click to revert or add a note)
        self.rows_table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                        | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.rows_table.itemChanged.connect(self._cell_edited)
        self.rows_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.rows_table.customContextMenuRequested.connect(self._rows_menu)
        self._filling_rows = False
        self._shown_result = None
        self.rows_table.setAlternatingRowColors(True)
        self.rows_legend = QLabel(wordWrap=True)
        self.rows_legend.setHidden(True)
        rows_page = QWidget()
        rows_layout = QVBoxLayout(rows_page)
        rows_layout.setContentsMargins(0, 0, 0, 0)
        rows_layout.setSpacing(0)
        rows_layout.addWidget(self.rows_band)
        rows_layout.addWidget(self.rows_table, stretch=1)
        rows_layout.addWidget(self.rows_legend)
        self._rows_page = rows_page

        self.flags_tree = QTreeWidget()
        self.flags_tree.setHeaderLabels(["Issue", "Quote from the paper", "Where"])
        self.flags_tree.itemChanged.connect(self._flag_checked)        # W2: tick an entry once you've dealt with it
        self.unchecked_only_box = QCheckBox("Show only the entries not checked yet")
        self.unchecked_only_box.toggled.connect(lambda _on: self._apply_flag_filter())
        # flags of kinds the flag profile hides (flag_settings.py): kept, shown on request
        self.hidden_flags_box = QCheckBox("Show hidden flags")
        self.hidden_flags_box.setToolTip("Flags of kinds your flag profile hides (Flags > Flag settings…). They are "
                                         "kept with the run; tick to list them too.")
        self.hidden_flags_box.setVisible(False)
        self.hidden_flags_box.toggled.connect(lambda _on: self._refresh_flags())
        # one line per entry, spaced like the app's other lists; the Issue column takes the room
        from parameter_extractor.gui.widgets import SpacedRows
        self.flags_tree.setItemDelegate(SpacedRows(self.flags_tree, gap=4))
        self.flags_tree.setUniformRowHeights(False)
        self.flags_tree.setIndentation(18)
        self.flags_tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        head = self.flags_tree.header()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        head.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        head.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        self.flags_tree.currentItemChanged.connect(self._show_flag_details)
        self.flag_details = QTextBrowser(placeholderText="Select a flag to see the full "
                                                         "issue and the supporting quote.")
        flags_split = QSplitter(Qt.Orientation.Vertical)
        flags_top = QWidget()
        ft = QVBoxLayout(flags_top)
        ft.setContentsMargins(0, 6, 0, 0)
        ft.setSpacing(8)
        flags_row = QHBoxLayout()
        flags_row.setContentsMargins(4, 0, 4, 0)
        # the tiers' counts (flag_review.py): only the first is things to check
        self.flags_summary = QLabel()
        self.flags_summary.setToolTip("To check: values that may be wrong. Assumed: values the app filled in by a "
                                      "convention. Notes: what was done, nothing to fix unless it surprises you.")
        style_own(self.flags_summary, "font-weight: 600; font-size: 14px;")
        flags_row.addWidget(self.flags_summary)
        flags_row.addSpacing(12)
        flags_row.addWidget(self.unchecked_only_box)
        flags_row.addWidget(self.hidden_flags_box)
        flags_row.addStretch(1)
        # the way to work through the flags: one value at a time (in the colour of the Things to check tab)
        self.review_flagged_btn = QPushButton("Review flagged values…", clicked=lambda: self.review_flagged_values())
        self.review_flagged_btn.setToolTip("The flagged values one at a time, the things to check first, each beside "
                                           "the table or figure it came from: Enter checks the flag on all its values "
                                           "and moves on, D marks one value checked or unchecked, E changes the cell's value, → skips, "
                                           "← goes back.")
        self._style_review_btn()
        flags_row.addWidget(self.review_flagged_btn)
        ft.addLayout(flags_row)
        ft.addWidget(self.flags_tree, 1)
        flags_split.addWidget(flags_top)
        flags_split.addWidget(self.flag_details)
        flags_split.setSizes([400, 160])
        self._flags_page = flags_split

        # the same data by experiment: the paper, its sets, their rows (record_view.py; branch levels-and-facets)
        from parameter_extractor.gui.record_view import RecordView
        self.record_view = RecordView()
        self.record_view.corrected.connect(lambda: self._fill_rows(self._shown_result, from_record=True))
        sets_page = self._sets_page = QWidget()       # the pack's word for a set as the page's heading
        sl = QVBoxLayout(sets_page)
        sl.setContentsMargins(0, 6, 0, 0)
        sl.setSpacing(4)
        self.sets_heading = QLabel("Experiment sets")
        style_own(self.sets_heading, "font-size: 17px; font-weight: 700; padding: 2px 6px;")
        sl.addWidget(self.sets_heading)
        sl.addWidget(self.record_view, 1)

        # where the values and a reference dataset's disagree (reference_data.py): only for runs compared with one
        from parameter_extractor.gui.reference_view import ReferenceView
        self.reference_view = ReferenceView()

        # left to right: the data (by set, then the full table), what to check, what the paper holds, the run
        for page, title, group, tip in (
                (sets_page, "Sets of data", "tab_data",
                 "The data arranged the way the work was done: the paper, its sets and their samples. Select one to "
                 "see everything recorded for it, and where each value came from; double-click a value to correct "
                 "it."),
                (rows_page, "Full data table", "tab_data",
                 "The dataset: one row per sample, one column per value. Hover over a value to see where in the paper "
                 "it came from. Double-click a value to correct it (saved with the run and in its files; right-click "
                 "to revert it or add a note)."),
                (flags_split, "Things to check", "tab_check",
                 "Values worth a second look (uncertain, calculated, assumed, or disagreeing), and notes about the "
                 "paper -- grouped by kind. Select one for the details and the quote; tick it once you've dealt with "
                 "it (saved with the run)."),
                (self.reference_view, "Reference data comparisons", "tab_check",
                 "Where the values found in the paper and a reference dataset's (e.g. the NASA Exoplanet Archive's) "
                 "disagree: values that differ, values the reference doesn't have, and values it has that weren't "
                 "found. Export them as a CSV.")):
            index = tabs.addTab(page, title)
            tabs.setTabToolTip(index, tip)
            tabs.tabBar().setTabData(index, group)
        tabs.setTabVisible(tabs.indexOf(self.reference_view), False)

        # figures, tables and labelled equations as cards (gui/result_pages.py)
        from parameter_extractor.gui.result_pages import CardList, SummaryView
        self.figures_view = CardList("Figures found in the paper appear here.")
        self.tables_view = CardList("Tables found in the paper appear here.")
        self.equations_view = CardList("Equations the authors label, e.g. '(1)' or 'Eq. 2', appear here.")
        for page, title, tip in (
                (self.figures_view, "Figures", "The paper's figures, and the ones you digitized (values read off the "
                                               "plot)."),
                (self.tables_view, "Tables", "The paper's tables as images, to compare the extracted values with."),
                (self.equations_view, "Equations", "Equations the authors number or name.")):
            index = tabs.addTab(page, title)
            tabs.setTabToolTip(index, tip)
            tabs.tabBar().setTabData(index, "tab_paper")

        self.open_folder_btn = QPushButton("Open results folder", enabled=False,
                                           clicked=lambda: self._open(self._last_run_dir))
        self.open_csv_btn = QPushButton("Open CSV", enabled=False,
                                        clicked=lambda: self._open(self._last_csv))
        self.summary_text = SummaryView([self.open_folder_btn, self.open_csv_btn])
        index = tabs.addTab(self.summary_text, "Summary")
        tabs.setTabToolTip(index, "What the run did and cost, and where the files were saved.")
        tabs.tabBar().setTabData(index, "tab_run")

        # a focused search's results: one row per paper and object, a column per parameter (focused_results.csv)
        self.search_table = QTableWidget(0, 4)
        self.search_table.setHorizontalHeaderLabels(["Paper", "Set", "Object", "Result"])
        self.search_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.search_index = tabs.addTab(self.search_table, "Search results")
        tabs.tabBar().setTabData(self.search_index, "tab_data")
        tabs.setTabVisible(self.search_index, False)
        # a run of several papers as a whole (paper_queue.overview): shown after a queue
        from parameter_extractor.gui.result_pages import QueueSummaryView
        self.queue_summary = QueueSummaryView()
        self.queue_index = tabs.addTab(self.queue_summary, "Whole run")
        tabs.setTabToolTip(self.queue_index, "Every paper of the run: totals, a line per paper, the kinds of flag raised "
                                             "and the new columns added.")
        tabs.tabBar().setTabData(self.queue_index, "tab_run")
        tabs.setTabVisible(self.queue_index, False)

        tabs.setEnabled(False)
        return tabs

    @staticmethod
    def _row(*widgets) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        for i, widget in enumerate(widgets):
            h.addWidget(widget, stretch=1 if i == 0 else 0)
        return w

    # ---- preferences (QSettings for paths; keychain for the key) -------------

    def _load_preferences(self) -> None:
        self.out_edit.setText(self._settings.value("output_dir", str(DEFAULT_OUTPUT_DIR)))
        self.pubchem_box.setChecked(self._settings.value("use_pubchem", True, type=bool))
        self.settings_dialog.notify_box.setChecked(self._settings.value("notify_when_done", True, type=bool))
        from parameter_extractor.gui.update_check import AUTO_KEY
        self.settings_dialog.update_box.setChecked(self._settings.value(AUTO_KEY, True, type=bool))
        saved_pack = self._settings.value("pack", "prebiotic_chemistry")
        index = self.pack_combo.findData(saved_pack)
        self.pack_combo.setCurrentIndex(index if index >= 0 else self.pack_combo.findData("prebiotic_chemistry"))
        self.params.load(self.pack_combo.currentData(), self.registry_path)           # no change signal if index 0 was kept
        self._show_pack_description()
        self.equations_box.setChecked(self._settings.value("equations_to_latex", False, type=bool))
        if self._settings.value("provider", "anthropic") == "local":      # chosen before profiles named connections
            from parameter_extractor.model_profiles import _slug
            self._settings.setValue("model_profile", _slug(self._settings.value("local_model_profile", "") or ""))
            self._settings.setValue("provider", "")
        method = self._settings.value("model_method", "") or ""
        if method not in METHOD_HEADERS:               # before the choice: the way of the profile last used
            store = self._model_store()
            method = self._profile_kind(store, store.profile(self._settings.value("model_profile", "standard") or
                                                             "standard"))
        self._method = method
        self._refresh_profiles()
        self._batch_wanted = None
        self.batch_box.setChecked(self._settings.value("batch_mode", False, type=bool))
        self._batch_available()                      # a server profile: greyed out, the choice kept
        self.arxiv_box.setChecked(self._settings.value("prefer_arxiv", False, type=bool))
        self.suggest_box.setChecked(self._settings.value("suggest_new_variables", True, type=bool))
        self.shared_box.setChecked(self._settings.value("fill_shared_values", True, type=bool))
        self.text_rows_box.setChecked(self._settings.value("rows_from_text", False, type=bool))
        self.check_all_box.setChecked(self._settings.value("check_every_parameter", False, type=bool))
        self.si_box.setChecked(self._settings.value("include_supplements", True, type=bool))
        self.images_box.setChecked(self._settings.value("save_images", True, type=bool))
        self.all_figures_box.setChecked(self._settings.value("save_all_figure_images", False, type=bool))
        self.auto_figures_box.setChecked(self._settings.value("auto_digitize_figures", False, type=bool))
        self.all_figures_box.setEnabled(self.images_box.isChecked())
        self.passes_combo.setCurrentIndex(max(0, self.passes_combo.findData(self._settings.value("passes", 1, type=int))))
        if self.settings_dialog.handoff_box is not None:
            self.settings_dialog.handoff_edit.setText(self._settings.value("dev/handoff_dir", ""))
            self.settings_dialog.handoff_box.setChecked(self._settings.value("dev/handoff", False, type=bool))
        self.dont_stop_box.setChecked(self._settings.value("figures/dont_stop", False, type=bool))
        self.review_variables_box.setChecked(self._settings.value("queue/review_variables", True, type=bool))
        self.words_edit.setText(self._settings.value("focused/search_words", ""))
        self.whole_box.setChecked(self._settings.value("focused/whole_paper", False, type=bool))
        self.tables_box.setChecked(self._settings.value("focused/whole_tables", True, type=bool))
        self.check_every_box.setChecked(self._settings.value("focused/check_every", False, type=bool))
        self._load_plan_box()
        if self._settings.value("zotero/mode", "local") == "web":
            self.settings_dialog.zotero_web_radio.setChecked(True)
        self.settings_dialog.zotero_user_edit.setText(self._settings.value("zotero/user_id", ""))
        self.settings_dialog.zotero_tag_box.setChecked(self._settings.value("zotero/tag", False, type=bool))
        self.settings_dialog.zotero_pack_tag_box.setChecked(self._settings.value("zotero/pack_tag", False, type=bool))
        stored_zotero = key_store.load_key(key_store.ZOTERO_ACCOUNT)
        self._zotero_was_stored = bool(stored_zotero)
        if stored_zotero:
            self.zotero_key_edit.setText(stored_zotero)
            self.remember_zotero_box.setChecked(True)
        stored_ads = key_store.load_key(key_store.ADS_ACCOUNT)
        self._ads_was_stored = bool(stored_ads)
        if stored_ads:
            self.ads_edit.setText(stored_ads)
            self.remember_ads_box.setChecked(True)
        self._update_options_summary()
        stored_key = key_store.load_key()
        if stored_key:
            self.key_edit.setText(stored_key)

    def _on_pack_changed(self, _index: int) -> None:
        """The chosen area's stages and parameters (and its pack active for the windows opened before a run)."""
        from parameter_extractor import packs
        pack_id = self.pack_combo.currentData()
        if pack_id:
            packs.activate(pack_id)
            self.params.load(pack_id, self.registry_path)
            self._load_plan_box()
        self._show_pack_description()

    def _load_plan_box(self) -> None:
        """'Rows as in a full extraction', per data pack, defaulting to the pack's setting."""
        from parameter_extractor import packs
        pack_id = self.pack_combo.currentData() or "prebiotic_chemistry"
        pack = packs.available().get(pack_id)
        default = bool(pack and pack.manifest.focused_row_plan)
        self.plan_box.setChecked(self._settings.value(f"focused/{pack_id}/plan_rows", default, type=bool))

    def optional_stage_choices(self) -> dict:
        """RunConfig.optional_stages: stages unticked in the Parameters panel are 'off'; the rest run as usual."""
        return self.params.optional_stage_choices()

    def focus_terms(self) -> list:
        """'Parameters to look for' left the window; the backend option stays (CLI --look-for)."""
        return []

    def _save_preferences(self) -> None:
        self._settings.setValue("output_dir", self.out_edit.text().strip())
        self._settings.setValue("figures/dont_stop", self.dont_stop_box.isChecked())
        self._settings.setValue("queue/review_variables", self.review_variables_box.isChecked())
        self._settings.setValue("focused/search_words", self.words_edit.text())
        self._settings.setValue("focused/whole_paper", self.whole_box.isChecked())
        self._settings.setValue("focused/whole_tables", self.tables_box.isChecked())
        self._settings.setValue("focused/check_every", self.check_every_box.isChecked())
        if self.pack_combo.currentData():
            self._settings.setValue(f"focused/{self.pack_combo.currentData()}/plan_rows", self.plan_box.isChecked())
        self._settings.setValue("use_pubchem", self.pubchem_box.isChecked())
        self._settings.setValue("notify_when_done", self.settings_dialog.notify_box.isChecked())
        from parameter_extractor.gui.update_check import AUTO_KEY
        self._settings.setValue(AUTO_KEY, self.settings_dialog.update_box.isChecked())
        self._settings.setValue("pack", self.pack_combo.currentData())
        self._settings.setValue("equations_to_latex", self.equations_box.isChecked())
        if self.profile_combo.currentData():
            self._settings.setValue("model_profile", self.profile_combo.currentData())
            if self.method != "agent":
                self._settings.setValue(f"model_profile/{self.method}", self.profile_combo.currentData())
        self._settings.setValue("model_method", self.method)
        self._settings.setValue("batch_mode", self.batch_mode_wanted())
        self._settings.setValue("prefer_arxiv", self.arxiv_box.isChecked())
        self._settings.setValue("suggest_new_variables", self.suggest_box.isChecked())
        self._settings.setValue("fill_shared_values", self.shared_box.isChecked())
        self._settings.setValue("rows_from_text", self.text_rows_box.isChecked())
        self._settings.setValue("check_every_parameter", self.check_all_box.isChecked())
        self._settings.setValue("include_supplements", self.si_box.isChecked())
        self._settings.setValue("save_images", self.images_box.isChecked())
        self._settings.setValue("save_all_figure_images", self.all_figures_box.isChecked())
        self._settings.setValue("auto_digitize_figures", self.auto_figures_box.isChecked())
        self._settings.setValue("passes", self.passes_combo.currentData() or 1)
        if self.settings_dialog.handoff_box is not None:
            self._settings.setValue("dev/handoff", self.settings_dialog.handoff_box.isChecked())
            self._settings.setValue("dev/handoff_dir", self.settings_dialog.handoff_edit.text().strip())
        # keys: saved when "remember" is ticked; forgotten when it's un-ticked or the field is emptied
        ads = self.ads_edit.text().strip()
        if self.remember_ads_box.isChecked() and ads:
            if not key_store.save_key(ads, key_store.ADS_ACCOUNT):
                self.status.setText("Note: couldn't save the ADS token to the system keychain.")
            self._ads_was_stored = True
        elif self._ads_was_stored:
            key_store.delete_key(key_store.ADS_ACCOUNT)
            self._ads_was_stored = False
        self._settings.setValue("zotero/mode", "web" if self.settings_dialog.zotero_web_radio.isChecked() else "local")
        self._settings.setValue("zotero/user_id", self.settings_dialog.zotero_user_edit.text().strip())
        self._settings.setValue("zotero/tag", self.settings_dialog.zotero_tag_box.isChecked())
        self._settings.setValue("zotero/pack_tag", self.settings_dialog.zotero_pack_tag_box.isChecked())
        zkey = self.zotero_key_edit.text().strip()
        if self.remember_zotero_box.isChecked() and zkey:
            if not key_store.save_key(zkey, key_store.ZOTERO_ACCOUNT):
                self.status.setText("Note: couldn't save the Zotero key to the system keychain.")
            self._zotero_was_stored = True
        elif self._zotero_was_stored:
            key_store.delete_key(key_store.ZOTERO_ACCOUNT)
            self._zotero_was_stored = False

    # ---- input handling -------------------------------------------------------

    def _choose_pdf(self) -> None:
        self.papers.add_pdfs()

    def _set_pdf(self, path: Path) -> None:
        self.papers.add_items([path])
        self._settings.setValue("last_pdf_dir", str(path.parent))

    def _choose_output_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Save results to", self.out_edit.text())
        if path:
            self.out_edit.setText(path)

    def dragEnterEvent(self, event) -> None:
        if (self._dropped_pdfs(event) or self._dropped_packs(event) or self._dropped_flags(event)) and not self._busy:
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        pdfs = self._dropped_pdfs(event)
        if pdfs:
            self.papers.add_items(pdfs)
        for path in self._dropped_packs(event):              # a data pack someone sent (pack_share.py)
            QTimer.singleShot(0, lambda p=path: self.import_data_pack(p))
        for path in self._dropped_flags(event):              # a flag profile (flag_share.py)
            QTimer.singleShot(0, lambda p=path: self.import_flag_profile(p))

    @staticmethod
    def _dropped_packs(event) -> List[Path]:
        from parameter_extractor.pack_sharing import SUFFIX
        return [Path(u.toLocalFile()) for u in event.mimeData().urls()
                if u.isLocalFile() and u.toLocalFile().lower().endswith(SUFFIX)]

    @staticmethod
    def _dropped_flags(event) -> List[Path]:
        from parameter_extractor.flag_sharing import SUFFIX
        return [Path(u.toLocalFile()) for u in event.mimeData().urls()
                if u.isLocalFile() and u.toLocalFile().lower().endswith(SUFFIX)]

    def open_shared_file(self, path: Path) -> None:
        """A file opened from the Finder or the command line: a data pack or a flag profile."""
        from parameter_extractor.flag_sharing import SUFFIX
        if str(path).lower().endswith(SUFFIX):
            self.import_flag_profile(path)
        else:
            self.import_data_pack(path)

    def export_data_pack(self, pack_id: Optional[str] = None) -> None:
        """Data Packs > Export a data pack… (gui/pack_share.py)."""
        from parameter_extractor.gui import pack_share
        from parameter_extractor.gui.pack_windows import choose_pack
        if pack_id is None:
            pack = choose_pack(self, "Export a data pack")
            if pack is None:
                return
            pack_id = pack.id
        pack_share.export_pack(self, pack_id)

    def import_data_pack(self, path=None) -> Optional[str]:
        """Data Packs > Import a data pack…, a dropped .rummagedpack, or one opened from the Finder."""
        from parameter_extractor.gui import pack_share
        if self._busy:
            QMessageBox.information(self, "Import a data pack", "A run is going: import the data pack once it has "
                                                                "ended.")
            return None
        new = pack_share.import_pack(self, path)
        if new:
            self.refresh_packs()                      # listed in step 1; the current choice is kept
        return new

    @staticmethod
    def _dropped_pdfs(event) -> List[Path]:
        return [Path(u.toLocalFile()) for u in event.mimeData().urls()
                if u.isLocalFile() and u.toLocalFile().lower().endswith(".pdf")]

    @property
    def _running(self) -> bool:
        """The background extraction is running."""
        return self._thread is not None

    @property
    def _busy(self) -> bool:
        """Something is running: a single paper's extraction and/or its figure review, a run of several papers,
        or a focused search."""
        return self._running or self._review is not None or self.focused_run.running or self.queue_run.running \
            or getattr(self, "_exporting", False)

    def _update_run_enabled(self, *_args) -> None:
        handoff = self.settings_dialog.handoff_dir() is not None      # developer mode: no key needed
        agent = self.method == "agent"                                # another agent: nothing sent, no key
        local = self._profile_provider() == "local" or agent          # a model server: no Anthropic key either
        items = self.run_items()
        ready = bool(items and (handoff or local or self.key_edit.text().strip()) and self.out_edit.text().strip())
        if self.method == "local" and self.profile_combo.count() == 0:   # no local model set up yet
            ready = False
        problems = "" if agent else self._profile_problems()
        if problems:
            ready = False
        if self.params.focused and not self.params.checked_columns() and not agent:
            ready = False
        self.run_btn.setEnabled(ready and not self._busy)
        if hasattr(self, "agent_export_btn"):
            self.agent_export_btn.setEnabled(bool(items) and not self._busy)
            self.agent_import_btn.setEnabled(not self._busy)
        missing = [what for what, edit in (("your Anthropic API key", self.key_edit),
                                           ("a folder for the results", self.out_edit))
                   if not edit.text().strip() and not ((handoff or local) and edit is self.key_edit)]
        text = " ".join(f"Add {what} in <a href='{where}'>{name}</a>." for what, where, name in
                        self._missing_places(missing))
        if problems:
            text = (text + "<br>" if text else "") + f"The model profile can't run: {problems}. Fix it in " \
                f"<a href='models'>Models…</a>"
        self.settings_hint.setText(text)
        self.settings_hint.setVisible(bool(text))
        self._update_mode()
        starting = getattr(self, "_start_texts", ())        # (none before the run controls are built)
        if starting and not self._busy and self.status.text() in starting:   # still the starting line: move on
            self.status_message(self._start_line(items, missing, problems))

    @staticmethod
    def _missing_places(missing) -> list:
        """(what, link, where) for each missing thing: the API key in Models' Anthropic page, a folder in Settings."""
        return [(what, "anthropic", "Models › Anthropic API…") if "API key" in what else (what, "settings", "Settings…")
                for what in missing]

    def _start_line(self, items, missing, problems) -> str:
        """The starting line names the next thing to do: add papers, add the key, tick a value, then run."""
        help_link = " New to the app? <a href='help'>Getting started</a>"
        if not items:
            text = START_TEXT
        elif self.method == "agent":
            text = (f"Ready: press Export requests (5) to write the requests of {counted(len(items), 'paper')} for "
                    f"your agent. Then give it the prompt, and import its answers (step 4)." + help_link)
        elif self.method == "local" and self.profile_combo.count() == 0:
            text = (f"{counted(len(items), 'paper')} added. Next: set up a local model (step 4), then press "
                    f"Extract data (5)." + help_link)
        elif missing or problems:
            no_key = any("API key" in m for m in missing)
            text = (f"{counted(len(items), 'paper')} added. Next: "
                    + (" and ".join(f"add {what} in <a href='{where}'>{name}</a>" for what, where, name in
                                    self._missing_places(missing)) if missing else
                       "fix the model profile in <a href='models'>Models…</a>")
                    + ", then press Extract data (5)."
                    + (" No key? <a href='export'>Export the requests</a> for an AI assistant you already use."
                       if no_key else "") + help_link)
        elif self.params.focused and not self.params.checked_columns():
            text = "Next: tick at least one value to search for (3), then press Extract data (5)." + help_link
        else:
            text = (f"Ready: press Extract data (5) to read {counted(len(items), 'paper')}. Results appear below."
                    + help_link)
        self._start_texts.add(text)
        return text

    # ---- running ---------------------------------------------------------------
    #
    # A run has two parts that overlap: the extraction on a worker thread
    # (pipeline.extract) and, if the paper has figures, the figure review,
    # opened as soon as the PDF has been read. The dataset is built
    # (pipeline.finish) when BOTH are done, whichever finishes last.

    def current_config(self) -> RunConfig:
        """The run configuration the window's settings and run options describe (also used by the
        focused-search window)."""
        config = RunConfig(api_key=self.key_edit.text().strip(),
                         output_dir=Path(self.out_edit.text().strip()).expanduser(),
                         registry_path=self.registry_path, focus_terms=self.focus_terms(),
                         use_pubchem=self.pubchem_box.isChecked(),
                         equations_to_latex=self.equations_box.isChecked(),
                         pack=self.pack_combo.currentData() or "prebiotic_chemistry",
                         online_checks=self.pubchem_box.isChecked(),
                         optional_stages=self.optional_stage_choices(), scopes=self.params.scopes(),
                         model_profile=self.profile_combo.currentData() or "standard",
                         batch_mode=self.batch_box.isChecked() and self._profile_provider() == "anthropic",
                         prefer_arxiv=self.arxiv_box.isChecked(), ads_token=self.ads_edit.text().strip(),
                         suggest_new_variables=self.suggest_box.isChecked(),
                         fill_shared_values=self.shared_box.isChecked(),
                         rows_from_text=self.text_rows_box.isChecked(),
                         check_every_parameter=self.check_all_box.isChecked(),
                         include_supplements=self.si_box.isChecked(),
                         save_images=self.images_box.isChecked(),
                         save_all_figure_images=self.images_box.isChecked() and self.all_figures_box.isChecked(),
                         auto_digitize_figures=self.auto_figures_box.isChecked(),
                         passes=self.passes_combo.currentData() or 1,
                         handoff_dir=self.settings_dialog.handoff_dir(),
                         pubchem_cache_path=default_pubchem_cache_path(), arxiv_cache_dir=default_arxiv_cache_dir())
        return self._with_profile(config)

    def _with_profile(self, config: RunConfig) -> RunConfig:
        """The chosen model profile applied (model_profiles.apply): where requests go, the model per role, its
        settings. A profile that can't run is left out here; _update_run_enabled says why and keeps Run off."""
        from parameter_extractor import model_profiles as mp
        from parameter_extractor.errors import PipelineError
        store = self._model_store()
        p = store.profile(config.model_profile)
        conn = store.connection(p.connection) if p else None
        key = ""
        if conn is not None and not conn.is_anthropic:
            try:
                key = key_store.load_key(conn.account) or ""
            except Exception:
                key = ""
        try:
            return mp.apply(config, config.model_profile, store, key=key)
        except PipelineError:
            return config

    def _profile_problems(self) -> str:
        from parameter_extractor import model_profiles as mp
        store = self._model_store()
        p = store.profile(self.profile_combo.currentData() or "standard")
        if p is None:
            return "it no longer exists"
        return "; ".join(store.problems(p))

    def paper_item(self):
        """The paper field: a PDF path, or an arXiv ID / DOI / ADS bibcode (paper_source); None if
        it's neither."""
        from parameter_extractor.ingestion.arxiv_source import identifier_in_cell
        from parameter_extractor.paper_source import is_identifier
        text = self.pdf_edit.text().strip()
        if is_identifier(text):
            return text
        if not text.lower().endswith(".pdf") and (ref := identifier_in_cell(text)):
            return ref                                    # a pasted reference link (Exoplanet Archive, ADS)
        pdf = Path(text).expanduser()
        return pdf if pdf.is_file() else None

    def _start_run(self) -> None:
        """One paper, all parameters: the full extraction with its figure review (below). Several papers: a queue
        (gui/multi_runs.QueueRun). Single parameters unticked: a focused search (gui/multi_runs.FocusedRun). Another
        agent (step 4): the papers' requests exported for it instead."""
        if self.method == "agent":
            self.export_requests()
            return
        items = self.run_items()
        if not items:
            QMessageBox.warning(self, "Paper not found",
                                f"There's no PDF at:\n{self.pdf_edit.text().strip()}\n\nand it isn't an arXiv "
                                f"ID, DOI or ADS bibcode either.")
            return
        missing = [str(i) for i in items if isinstance(i, Path) and not i.is_file()]
        if missing:
            QMessageBox.warning(self, "Papers not found", "No PDF at:\n" + "\n".join(missing[:10]))
            return
        self._save_preferences()
        self.tabs.setTabVisible(self.queue_index, False)      # the last queue's Whole run: until this run ends
        config = self.current_config()
        if self.params.focused or len(items) > 1:
            if self.pdf_edit.text().strip():          # the typed paper joins the list it runs with
                self.papers.add_typed()
            self.papers.clear_statuses()
            self.retry_btn.setHidden(True)
            if self.params.focused:
                words = [w.strip() for w in self.words_edit.text().split(",") if w.strip()]
                self.notifier.start()
                self.focused_run.start(items, self.params.checked_columns(), config, words, self.whole_box.isChecked(),
                                       self.tables_box.isChecked(), self.plan_box.isChecked(),
                                       self.check_every_box.isChecked())
            else:
                self.skip_figures_btn.setHidden(self.dont_stop_box.isChecked())
                self.skip_figures_btn.setEnabled(True)
                self.notifier.start()
                self.queue_run.start(items, config, not self.dont_stop_box.isChecked(),
                                     self.review_variables_box.isChecked())
            self._set_inputs_enabled(False)          # after starting: it counts as running now
            self.cancel_btn.setEnabled(True)
            return
        pdf = items[0]

        self._start_single(pdf, config)

    # ---- requests for another assistant (exchange.py) ----------------------------------------------------------------

    def export_requests(self, folder: Optional[Path] = None) -> None:
        """The chosen paper(s)' requests written as packages for an assistant outside the app (nothing is sent)."""
        from parameter_extractor.gui.exchange_dialogs import ExportTask
        if self._busy:                         # the export swaps parts of the pipeline while it records: not alongside
            return
        items = self.run_items()
        if not items:
            QMessageBox.information(self, "Export requests", "Choose a paper (or several) first: the requests are "
                                                             "made for those papers, with this data pack and options.")
            return
        if folder is None:
            start = self.out_edit.text().strip() or str(Path.home())
            chosen = QFileDialog.getExistingDirectory(self, "Where to put the packages", start)
            if not chosen:
                return
            folder = Path(chosen)
        self._save_preferences()
        self.export_task = ExportTask(items, self.current_config(), folder, self)
        self.export_task.finished.connect(self._export_finished)
        self.export_task.progress.connect(self._export_progress)
        self._exporting = True
        self._set_inputs_enabled(False)
        self._update_run_enabled()
        self.run_view.stop()
        self.queue_view.stop()
        self.progress.setRange(0, 2 * len(items))
        self.progress.setValue(0)
        self.progress.setActive(True)
        n = len(items)
        self.mode_label.setText(f"Exporting the requests for {n} paper{'s' if n != 1 else ''} -- one package, "
                                f"nothing sent")
        self.cancel_btn.setEnabled(True)
        self.export_task.start()

    def _export_progress(self, done: int, total: int, line: str) -> None:
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(done)
        self.status.setText(line)

    def _export_finished(self, folder, problems, cancelled: bool) -> None:
        from parameter_extractor.gui.exchange_dialogs import explain_export
        self._exporting = False
        self.progress.setActive(False)
        self.cancel_btn.setEnabled(False)
        self._set_inputs_enabled(True)
        self._update_run_enabled()
        self._update_mode()
        if cancelled:
            self.status.setText("Export cancelled: nothing was written.")
            return
        self.progress.setValue(self.progress.maximum())
        self.status.setText(f"Requests for your assistant written to {folder}." if folder is not None else
                            "No requests were written.")
        tour = getattr(self, "tour", None)
        if folder is not None and tour is not None and tour.active:  # the guided tour goes on to the assistant's turn
            tour.exported = True
        explain_export(self, folder, problems)

    def import_answers(self, folder: Optional[Path] = None) -> None:
        """A package another assistant answered: its paper run with those answers (no requests sent)."""
        from parameter_extractor import exchange
        from parameter_extractor.errors import PipelineError
        if self._busy:
            return
        if folder is None:
            chosen = QFileDialog.getExistingDirectory(self, "Choose an answered package", self.out_edit.text().strip()
                                                      or str(Path.home()))
            if not chosen:
                return
            folder = Path(chosen)
        try:
            missing = exchange.missing_answers(folder)
            items = exchange.paper_items(folder)
        except PipelineError as e:
            QMessageBox.warning(self, "Not a package", str(e))
            return
        if missing:
            shown = ", ".join(missing[:12]) + (f" and {len(missing) - 12} more" if len(missing) > 12 else "")
            QMessageBox.warning(self, "Answers missing", f"The package still lacks {len(missing)} answer(s): "
                                f"{shown}.\n\nAnswer them (INSTRUCTIONS.md in the package), then import again.")
            return
        out = self.out_edit.text().strip()
        if not out:
            QMessageBox.information(self, "Import answers", "Choose a folder for the results first.")
            return
        config = exchange.import_config(folder, self.current_config())
        papers = [Path(i) if i.lower().endswith(".pdf") else i for i in items]
        if len(papers) == 1 and not exchange.is_batch(folder):
            self._start_single(papers[0], config)
            return
        # a package of several papers: one run of several papers, as a queue (the Papers list shows them)
        self.papers.clear()
        self.papers.add_items(papers)
        self.papers.clear_statuses()
        self.retry_btn.setHidden(True)
        self.skip_figures_btn.setHidden(self.dont_stop_box.isChecked())
        self.skip_figures_btn.setEnabled(True)
        self.notifier.start()
        self.tabs.setTabVisible(self.queue_index, False)
        self.queue_run.start(papers, config, not self.dont_stop_box.isChecked(), self.review_variables_box.isChecked())
        self.mode_label.setText(f"Importing your assistant's answers for {len(papers)} papers -- nothing sent")
        self._set_inputs_enabled(False)
        self.cancel_btn.setEnabled(True)

    def _start_single(self, pdf, config, resume_from=None) -> None:
        """One paper on the background worker (a new run, or a resumed / rebuilt one)."""
        self._single_item = pdf
        self._extraction, self._extraction_ok, self._review = None, False, None
        self._resume_old, self._resumed_figures, self._stopped_dir = resume_from, None, None
        self._auto_figures = self._unattended_dir = None
        self.notifier.start()
        self._worker = PipelineWorker(pdf, config)
        self._thread = QThread(self)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self._on_progress)
        self._worker.figures_found.connect(self._on_figures_found)
        self._worker.succeeded.connect(self._on_succeeded)
        self._worker.failed.connect(self._on_failed)
        self._worker.cancelled.connect(self._on_cancelled)
        self._worker.done.connect(self._on_done)

        self._set_inputs_enabled(False)
        self.cancel_btn.setEnabled(True)
        self.progress.setValue(0)
        from parameter_extractor import packs
        self.queue_view.stop()
        self.run_view.start(packs.current())
        self.run_view.local = bool(getattr(config, "is_local", False))
        self.status.setText(f"Starting on {pdf.name if isinstance(pdf, Path) else pdf}…")
        self._thread.start()

    def _multi_done(self) -> None:
        """A run of several papers, or a focused search, has ended."""
        if self._close_when_done:                         # asked to quit while it ran
            QTimer.singleShot(0, self.close)
        QTimer.singleShot(0, lambda: self.notifier.notify(       # once the status line says how it went
            "Queue finished" if self.queue_run.summary else "Search finished",
            re.sub(r"<[^>]+>", "", self.status.text())[:200]))
        self.cancel_btn.setEnabled(False)
        self.progress.setActive(False)
        self.skip_figures_btn.setHidden(True)
        self._update_mode()                               # a rebuild's words gone
        failed = self.focused_run.failed_items() if self.focused_run.result is not None else []
        self.retry_btn.setText(f"Retry failed papers ({len(failed)})")
        self.retry_btn.setHidden(not failed)
        if self.queue_run.summary:
            s = self.queue_run.summary
            self._last_run_dir, self._last_csv = self.queue_run.queue.out_dir, Path(s["csv"]) if "csv" in s else None
            first = next((r for r in range(self.papers.count()) if self.queue_run.result_of(r) is not None), None)
            if first is not None:
                self.papers.table.selectRow(first)        # its results in the tabs; select another paper to switch
            self.show_queue_summary(self.queue_run.queue)
            queue = self.queue_run.queue
            if queue.config.auto_digitize_figures and not queue.rebuild:
                from parameter_extractor import unread_figures
                n = unread_figures.counts(queue.out_dir)["plots"]
                if n:                                     # offered, never in the way
                    self._unread_folder = queue.out_dir
                    self.status.setText(self.status.text() + f" <a href='unread'>Review the {n} figure(s) "
                                                             f"automatic reading couldn't read</a>")
            if not queue.rebuild:
                self.tag_in_zotero([(p.item, p.status == "finished") for p in queue.papers
                                    if p.status in ("finished", "failed")],
                                   {p.item: (p.result.csv_path, True) for p in queue.papers
                                    if p.status == "finished" and p.result is not None})
            if not queue.rebuild:                         # values without a column, in 2+ papers (pack_growth.py)
                from parameter_extractor import pack_growth
                common = [q for q in pack_growth.found_without_column(queue.out_dir, self.registry_path)
                          if max(len(q.papers), q.column_papers) >= pack_growth.MIN_PAPERS]
                common = {q.column for q in common}           # several names may share a column
                if common:
                    self._grow_folder = queue.out_dir
                    self.status.setText(self.status.text() + f" <a href='grow'>{len(common)} quantit"
                                        f"{'y' if len(common) == 1 else 'ies'} found in several papers have no "
                                        f"column: grow the data pack</a>")
        self._set_inputs_enabled(True)

    def _skip_figures(self) -> None:
        self.queue_run.skip_figures()
        self.skip_figures_btn.setEnabled(False)

    def _retry_failed(self) -> None:
        """The paper list becomes the papers the focused search couldn't search (labels kept), and it runs again."""
        failed = self.focused_run.failed_items()
        if failed:
            self.papers.clear()
            self.papers.add_items(failed)
            self._start_run()

    def show_queue_summary(self, queue) -> None:
        """The Whole run tab, for a queue that has ended."""
        from parameter_extractor.paper_queue import overview
        from parameter_extractor.pricing import format_usd

        def open_paper(index: int) -> None:
            if 0 <= index < len(queue.papers):
                self.papers.table.selectRow(self.queue_run._row_of(queue.papers[index]))
                self.tabs.setCurrentWidget(self._sets_page)
        self.queue_summary.show_queue(overview(queue.papers), str(queue.out_dir), format_usd, open_paper)
        self.tabs.setEnabled(True)
        self.tabs.setTabVisible(self.queue_index, True)

    def _paper_selected(self, row: int) -> None:
        """After a run of several papers: the selected paper's results in the tabs."""
        if self._busy:
            return
        result = self.queue_run.result_of(row)
        if result is not None:
            self.show_result(result)
            self.status.setText(f"Showing {self.papers.table.item(row, 0).text()}: {counted(len(result.rows), 'row')}. "
                                f"All papers: {self.queue_run.queue.out_dir}")

    def show_search_results(self, run) -> None:
        self.tabs.setEnabled(True)
        self.tabs.setTabVisible(self.search_index, True)
        self.tabs.setCurrentIndex(self.search_index)
        self._last_run_dir, self._last_csv = run.out_dir, run.results_csv
        self.open_folder_btn.setEnabled(True)
        self.open_csv_btn.setEnabled(True)

    def report_failure(self, title: str, message: str) -> None:
        self.status.setText(f"{title}.")
        self.notifier.notify(title, message[:200])
        QMessageBox.critical(self, title, message)

    def _cancel_run(self) -> None:
        if getattr(self, "_exporting", False):
            self.export_task.cancel()
            self.status.setText("Cancelling the export…")
        elif self.focused_run.running:
            self.focused_run.cancel()
        elif self.queue_run.running:
            self.queue_run.cancel()
        elif self._worker:
            self._worker.cancel()
            self.status.setText("Cancelling — stopping after the current step finishes…")
        self.cancel_btn.setEnabled(False)

    def _on_progress(self, event) -> None:
        """A run_context.ProgressEvent of the paper's run: the step strip and its line follow every event (requests'
        activity too, about once a second a step); the status line only the steps and notes."""
        self.run_view.event_in(event)
        if event.kind == "activity":
            return
        self.status.setText(event.message)          # the figure review shows the steps (RunMirror)

    def _on_figures_found(self, extraction: Extraction) -> None:
        """The PDF has been read and has figures: start the review now, while the
        extraction carries on in the background."""
        self._extraction = extraction
        if self._quitting:
            return
        if self.dont_stop_box.isChecked():          # nobody asked: simple plots read, the rest left for later
            self._read_figures_unattended(extraction)
            return
        bridge = PlanBridge(lambda fig: plan_figure(extraction, fig), parent=self)
        self._review = FigureReviewDialog(extraction.figures, extraction.vocab["all_columns"],
                                          plan_bridge=bridge, parent=self,
                                          auto_digitize=extraction.ctx.config.auto_digitize_figures)
        from parameter_extractor.gui.figure_dialog import save_as_you_go
        save_as_you_go(self._review, extraction.ctx.run_dir / "figures")
        self._review.finished.connect(self._on_review_closed)
        # the run's steps in the review too, smaller (the digitizer covers this window)
        self._review.attach_progress(self.run_view.mirror())
        self._review.suggestions_changed.connect(self.run_view.suggestions)
        bring_to_front(self._review)
        self._update_run_enabled()

    def _read_figures_unattended(self, extraction: Extraction) -> None:
        """'Don't stop for figures' on one paper: with 'Read simple plots automatically', every figure's
        suggestions asked and the simple plots read on a thread (as a queue does); else every figure skipped."""
        config = extraction.ctx.config
        if not (config.auto_digitize_figures and not config.rebuild):
            self._auto_figures = ([], [f.figure_id for f in extraction.figures])
            return
        self._auto_figures = "pending"
        self._unattended_dir = extraction.ctx.run_dir
        import threading
        from parameter_extractor.pipeline import auto_digitize_figures

        def work():
            try:
                found, still = auto_digitize_figures(extraction)
            except Exception as e:                   # never stops the run: the figures left out
                found, still = [], [f.figure_id for f in extraction.figures]
                extraction.auto_figure_notes.append(f"automatic digitizing failed ({e})")
            self._figures_read.emit((found, still))
        threading.Thread(target=work, daemon=True, name="figures-unattended").start()

    def _on_figures_read(self, result) -> None:
        self._auto_figures = result
        self._maybe_finish()

    def _on_succeeded(self, extraction: Extraction) -> None:
        self._extraction, self._extraction_ok = extraction, True
        if self._worker is not None and self._worker.digitized is not None:     # a resumed run
            self._resumed_figures = (self._worker.digitized, self._worker.skipped)

    def _resumable(self) -> Optional[Path]:
        """The folder of the run that just stopped, if resuming it would save something: it saved its paper and
        settings, and at least one step's answer (else Resume would just run the paper again)."""
        from parameter_extractor.resume import CONFIG_FILE
        folder = getattr(self._worker, "stopped_run_dir", None) if self._worker is not None else None
        if not folder or not (Path(folder) / CONFIG_FILE).is_file():
            return None
        return folder if any(Path(folder).glob("*.output.json")) else None

    def _ask_resume(self, message: str) -> bool:
        """The failure message with a Resume button; True when it was chosen."""
        box = QMessageBox(QMessageBox.Icon.Critical, "Extraction failed", message, parent=self)
        box.setInformativeText("Resume runs it again in a new folder: the steps that were answered are reused "
                               "at no cost, and only the missing ones are asked.")
        resume_btn = box.addButton("Resume", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Close", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is resume_btn

    def _on_failed(self, message: str) -> None:
        self.run_view.finish(False)
        self.status.setText("The run stopped with an error.")
        if self._single_item is not None:
            self.tag_in_zotero([(self._single_item, False)])
        self.notifier.notify("The run stopped with an error", message[:200])
        self._stopped_dir = self._resumable()
        if self._stopped_dir is None:
            QMessageBox.critical(self, "Extraction failed", message)
            return
        if self._ask_resume(message):
            self._pending_resume = self._stopped_dir       # started once this run has ended (_maybe_finish)
        else:
            self.status.setText("The run stopped with an error. <a href='resume'>Resume it</a> "
                                "(only the missing steps are asked).")

    def _on_cancelled(self) -> None:
        self.run_view.finish(False)
        self._stopped_dir = self._resumable()
        self.status.setText("Run cancelled. Partial outputs were kept in the run folder."
                            + (" <a href='resume'>Resume it</a> (only the missing steps are asked)."
                               if self._stopped_dir else ""))

    def _status_link(self, link: str) -> None:
        if link == "help":
            self.show_getting_started()
        elif link == "resume" and self._stopped_dir is not None:
            self.resume_run(self._stopped_dir)
        elif link == "unread" and self._unread_folder is not None:
            self.review_unread_figures(self._unread_folder)
        elif link == "grow" and self._grow_folder is not None:
            self.grow_pack(self._grow_folder)
        elif link == "settings":
            self.open_settings()
        elif link == "models":
            self.open_models()
        elif link == "anthropic":
            self.open_anthropic()
        elif link == "export":
            self.set_method("agent")
            self.export_requests()

    def grow_pack(self, folder=None) -> None:
        """Data Packs > Grow a data pack from a run… (and the link after a queue): what a finished run or queue found
        without a column, written into its dataset and added to the pack (gui/pack_growth.py), then a free rebuild."""
        from parameter_extractor.gui import pack_growth
        if self._busy:
            return
        if folder is None:
            folder = QFileDialog.getExistingDirectory(self, "Grow a data pack: choose a run's or queue's folder",
                                                      self.out_edit.text())
            if not folder:
                return
        folder = Path(folder)
        if not pack_growth.review(self, folder):
            return
        self._grow_folder = None
        self.refresh_packs()
        again = QMessageBox.question(self, "Grow the data pack", f"Rebuild {folder.name} now, so its dataset has "
                                     f"these values? (Its saved answers are reused: no requests, no cost; a new "
                                     f"folder next to it.)")
        if again == QMessageBox.StandardButton.Yes:
            self.resume_run(folder, rebuild=True)

    def review_unread_figures(self, folder=None) -> None:
        """File > Review a run's unread figures… (and the link after a queue that read its figures automatically):
        the figures a finished run or queue didn't digitize, reviewed and digitized by hand (gui/unread_review.py),
        then the run or queue rebuilt with them into a new folder."""
        from parameter_extractor.gui import unread_review
        if self._busy:
            return
        if folder is None:
            folder = QFileDialog.getExistingDirectory(self, "Review a run's unread figures: choose the run's or "
                                                            "queue's folder", self.out_edit.text())
            if not folder:
                return
        added = unread_review.review(self, Path(folder))
        if added is not None:
            self._unread_folder = None
            self.resume_run(Path(folder), rebuild=True, added_figures=str(added))

    def open_plot_digitizer(self, paths=()) -> None:
        """File > Digitize figures from PDFs…: the digitizer without a run (gui/plot_digitizer.py), beside this
        window; one at a time (open again: brought to the front, `paths` added to it)."""
        from parameter_extractor.gui.plot_digitizer import PlotDigitizer, output_root
        d = getattr(self, "plot_digitizer", None)
        if d is None or not d.isVisible():
            d = self.plot_digitizer = PlotDigitizer(output_root(Path(self.out_edit.text().strip()
                                                                     or str(DEFAULT_OUTPUT_DIR))), self)
            d.setModal(False)
            d.show()
        d.add_papers(paths)
        bring_to_front(d)

    def resume_run(self, folder=None, rebuild: bool = False, added_figures: str = "") -> None:
        """File > Resume a stopped run… / Rebuild a run's dataset… (W1, resume.py): a run folder or a paper queue's
        folder, run again into a NEW folder next to it, reusing its saved answers. `added_figures`: figures
        digitized after the run (RunConfig.added_figures, gui/unread_review.py)."""
        from parameter_extractor import resume
        from parameter_extractor.errors import PipelineError
        if self._busy:
            return
        what = "Rebuild a run's dataset" if rebuild else "Resume a stopped run"
        if folder is None:
            folder = QFileDialog.getExistingDirectory(self, f"{what}: choose its folder", self.out_edit.text())
            if not folder:
                return
        folder = Path(folder)
        base = self.current_config()
        base.output_dir = folder.parent                  # the new folder next to the old one
        base.added_figures = added_figures
        try:
            if resume.is_queue_folder(folder) and not (folder / resume.CONFIG_FILE).is_file():
                papers = resume.queue_papers(folder)
                self.papers.clear()
                self.papers.add_items([p["item"] for p in papers])
                self.papers.clear_statuses()
                self.retry_btn.setHidden(True)
                self.skip_figures_btn.setHidden(rebuild or self.dont_stop_box.isChecked())
                self.skip_figures_btn.setEnabled(True)
                self.notifier.start()
                self.queue_run.start([], base, not self.dont_stop_box.isChecked() and not rebuild,
                                     self.review_variables_box.isChecked(), resume_from=folder, rebuild=rebuild)
                self._set_inputs_enabled(False)
                self.cancel_btn.setEnabled(True)
                return
            config = resume.config_for(folder, base, rebuild)
            item = resume.original_item(folder)
        except PipelineError as e:
            QMessageBox.warning(self, what, str(e))
            return
        paper = Path(item) if str(item).lower().endswith(".pdf") else item
        self.papers.clear()                              # the paper being run, as for a queue
        self.papers.add_items([paper])
        self.papers.clear_statuses()
        self._start_single(paper, config, resume_from=folder)
        from parameter_extractor.gui.multi_runs import again_words
        self.mode_label.setText(f"{'Rebuilding' if rebuild else 'Resuming'} {folder.name} -- "
                                + ("nothing sent, no cost" if rebuild else "saved answers reused"))
        self.status.setText(again_words(1, rebuild).replace("1 paper(s)", folder.name)
                            + (" With the figures just digitized." if added_figures else ""))

    def _on_done(self) -> None:
        self._thread.quit()
        self._thread.wait()
        self._thread.deleteLater()
        self._worker.deleteLater()
        self._thread = self._worker = None
        self.cancel_btn.setEnabled(False)
        self._maybe_finish()

    def _on_review_closed(self, _result: int) -> None:
        self._maybe_finish()

    def _maybe_finish(self) -> None:
        review_open = self._review is not None and self._review.isVisible()
        if self._auto_figures == "pending":             # 'Don't stop for figures': still reading them
            if not self._running:
                self.status.setText("Text extraction finished -- reading the simple plots automatically…")
            return
        if self._running:
            if not review_open and self._review is not None:
                self.status.setText("Figures reviewed — waiting for the text extraction to finish…")
            return
        if review_open:
            if self._extraction_ok and not self._quitting:
                self._review.set_background_status("Text extraction finished. Finish reviewing the "
                                                   "figures to build the dataset.")
                self.status.setText("Text extraction finished — finish reviewing the figures to build "
                                    "the dataset.")
                self.notifier.notify("Text extraction finished", "Finish reviewing the figures to build the "
                                                                 "dataset.", ended=False)
                return
            self._review.reject()     # run failed / cancelled / quitting: closes -> back here
            return

        review, self._review = self._review, None
        digitized = review.digitized if review else []
        skipped = review.skipped if review else []
        if isinstance(self._auto_figures, tuple):        # read without stopping ('Don't stop for figures')
            digitized, skipped = self._auto_figures
        self._auto_figures = None
        if self._resumed_figures is not None:             # a resumed run: the earlier run's figures
            digitized, skipped = self._resumed_figures
        extraction = self._extraction
        if self._extraction_ok and not self._quitting:
            self._finish(extraction, digitized, skipped)
        elif digitized and extraction is not None:
            # don't lose the user's clicking: keep the records even though no dataset was built
            for fig in digitized:
                save_digitized(fig, extraction.ctx.run_dir / "figures")
            if not self._quitting:
                QMessageBox.information(
                    self, "Figure work saved",
                    f"The dataset wasn't built, but the {len(digitized)} digitized figure(s) were "
                    f"saved to:\n{extraction.ctx.run_dir / 'figures'}")
        self._extraction, self._extraction_ok = None, False
        self._resume_old = self._resumed_figures = None
        self._set_inputs_enabled(True)
        self._update_mode()                               # a rebuild's words gone
        if self._close_when_done:
            self.close()
        elif self._pending_resume is not None:            # Resume chosen in the failure message
            folder, self._pending_resume = self._pending_resume, None
            QTimer.singleShot(0, lambda: self.resume_run(folder))

    def _review_new_variables(self, groups, unfound_terms, registry):
        """Asked by pipeline.finish() before the CSV is written, if anything new was found."""
        self.status.setText("Review the new variables to finish building the dataset…")
        self.notifier.notify("Waiting for your review", "Review the new variables to finish building the dataset.",
                             ended=False)
        dialog = VariableReviewDialog(groups, unfound_terms, registry, parent=self)
        tour = getattr(self, "tour", None)
        if tour is not None and tour.active:     # the guided tour explains the window, once it is on screen (tour.py)
            from parameter_extractor.gui.tour import review_steps
            QTimer.singleShot(150, lambda: dialog.isVisible() and tour.active
                              and tour.start_branch(dialog, review_steps(dialog)))
        self._variable_review = dialog
        try:
            dialog.exec()
        finally:
            self._variable_review = None
        decisions = dialog.decisions()
        dialog.deleteLater()                     # by Qt, now: not by the garbage collector during the build
        if self._quitting:      # closed because the app is quitting: nothing decided, nothing built (Resume asks again)
            raise RunCancelledError()
        return decisions

    def _finish(self, extraction: Extraction, digitized, skipped) -> None:
        # the worker that reported progress so far is gone; report the last step here
        extraction.ctx.on_progress = self._on_progress
        review = self._review_new_variables
        if self._resume_old is not None:          # variables decided in the earlier run's review: decided again
            from parameter_extractor.resume import review_with_saved
            review = review_with_saved(self._resume_old, review)
        # the dataset is built here, on the window's thread (the review of new variables opens in the middle of it):
        # say so and show the busy cursor, rather than looking frozen for a few seconds
        self.status.setText("Building the dataset (rows, calculations, checks)…")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        try:
            result = finish(extraction, digitized, skipped, review=_with_normal_cursor(review))
        except Exception as e:
            # any failure here ends the run cleanly (an unexpected error left the window on 'Step
            # 10 of 10' until the app was force-closed): the error recorded, the digitized figures kept, the window
            # usable again (_maybe_finish goes on after this returns)
            QApplication.restoreOverrideCursor()
            saved = self._keep_figures(extraction, digitized)
            if isinstance(e, RunCancelledError):          # quitting during the review: no message box
                self._on_cancelled()
                return
            if isinstance(e, PipelineError):
                message = str(e)
            else:
                import traceback
                from parameter_extractor.gui.error_log import record
                log = record("Building the dataset failed:\n" + traceback.format_exc(), extraction.ctx.run_dir)
                message = (f"Building the dataset failed ({type(e).__name__}: {e}). This is a bug in the app; the "
                           f"details were saved to {log}.")
            self._on_failed(message + (f"\n\nYour {saved} digitized figure(s) were saved to "
                                       f"{extraction.ctx.run_dir / 'figures'}; File > Rebuild a run's dataset… "
                                       f"builds it again from the saved answers and figures." if saved else ""))
            return
        QApplication.restoreOverrideCursor()
        self.progress.setValue(self.progress.maximum())
        from parameter_extractor.gui.result_pages import wall_seconds
        self.run_view.finish(True, took=wall_seconds(result.run_dir))
        from parameter_extractor import flag_review
        flagged = flag_review.summary_line(flag_review.entries(result.paper_flags, result.row_flags))
        n_fig_rows = sum(f["points"] for f in result.figures)
        self.status.setText(f"Done: {counted(len(result.rows), 'row')} extracted"
                            + (f" ({n_fig_rows} digitized from figures)" if n_fig_rows else "")
                            + f"; flagged: {flagged.lower()}. Saved to {result.run_dir}")
        self.show_result(result)
        # a resumed run that had stopped before its dataset: its figures nobody decided on were not offered
        stopped_early = (self._resume_old is not None and not extraction.ctx.config.rebuild
                         and not any(Path(self._resume_old).glob("*_extracted.csv")))
        if self._unattended_dir is not None or stopped_early:   # the figures not read, offered afterwards
            from parameter_extractor import unread_figures
            n = unread_figures.counts(result.run_dir)["plots"]
            if n:
                self._unread_folder = result.run_dir
                self.status.setText(self.status.text() + (
                    f" <a href='unread'>Review the {n} figure(s) automatic reading couldn't read</a>"
                    if self._unattended_dir is not None else
                    f" The run had stopped before its figures were read: <a href='unread'>review its {n} "
                    f"figure(s)</a> to add their values."))
            self._unattended_dir = None
        if self._single_item is not None:
            self.tag_in_zotero([(self._single_item, True)], {self._single_item: (result.csv_path, True)})
        self.notifier.notify(f"{result.run_dir.name.rsplit('_', 1)[0]}: run finished",
                             f"{counted(len(result.rows), 'row')}; flagged: {flagged.lower()}.")

    @staticmethod
    def _keep_figures(extraction, digitized) -> int:
        """Save the digitized figures of a run whose dataset couldn't be built; how many were saved."""
        n = 0
        for fig in digitized or []:
            try:
                save_digitized(fig, extraction.ctx.run_dir / "figures")
                n += 1
            except Exception:                        # (keep going: one bad figure doesn't lose the others)
                pass
        return n

    def open_registry(self, area: Optional[str] = None) -> None:
        """View / undo what the variable registry remembered from earlier reviews (`area`: shown filtered)."""
        from parameter_extractor.gui.registry_dialog import RegistryDialog
        RegistryDialog(self.registry_path, parent=self, area=area if isinstance(area, str) else None).exec()
        self._load_category_edits()

    # ---- Data Packs menu ------------------------------------------------------------------

    def new_pack(self, source: Optional[str] = None) -> None:
        if source is None:                       # the guided window; a copy keeps the short form
            return self._new_pack_guided()
        from parameter_extractor.gui.pack_windows import NewPackDialog
        dlg = NewPackDialog(self, source=source, config=self.current_config, papers_to_run=self.papers.items)
        if dlg.exec() and dlg.created is not None:
            if dlg.draft_result is not None:
                r = dlg.draft_result
                surveyed = sum(1 for p in r.papers if p.survey)
                self.status.setText(f"Drafted '{dlg.created.label}' from {surveyed} paper(s) (${r.cost_usd:.3f}): "
                                    f"{sum(len(s.parameters) for s in r.proposal.stages)} parameters in "
                                    f"{len(r.proposal.stages)} step(s)"
                                    + (f"; {r.compound_lines[0]}" if r.compound_lines else "")
                                    + ". Check and edit it in the editor; drafted_from.md in its folder lists where "
                                      "each parameter came from.")
            self.refresh_packs(select=dlg.created.id)
            self._open_pack_editor(dlg.created.folder)

    def _new_pack_guided(self) -> None:
        """Data Packs > New data pack…: the guided window (gui/pack_assistant.py) -- papers, where to start, the
        columns, ready; then the pack chosen for the next run and, if asked, its editor (opened here, after it)."""
        from parameter_extractor.gui.pack_assistant import NewPackAssistant
        dlg = NewPackAssistant(self, config=self.current_config, papers_to_run=self.papers.items)
        tour = getattr(self, "tour", None)
        guided = tour is not None and tour.active
        if guided:                               # the guided tour goes with it (gui/tour.py), once it is on screen
            from parameter_extractor.gui.tour import assistant_steps
            QTimer.singleShot(150, lambda: dlg.isVisible() and tour.start_branch(dlg, assistant_steps(dlg)))
        accepted = dlg.exec()
        if guided:
            from parameter_extractor.gui.tour import after_new_pack
            made = dlg.created if accepted else None
            after_new_pack(tour, made.label if made is not None else "",
                           bool(made is not None and dlg.use_pack == made.id))
        if not accepted:
            self.refresh_packs()                 # (a draft closed half-way stays a pack of its own)
            return
        self.refresh_packs(select=dlg.use_pack)
        if dlg.created is not None:
            self.status.setText(f"Data pack '{dlg.created.label}' is ready"
                                + (" and chosen for the next run." if dlg.use_pack == dlg.created.id else "."))
        if dlg.open_editor and dlg.created is not None:
            self._open_pack_editor(dlg.created.folder)

    def copy_pack(self) -> None:
        self.new_pack(source=self.pack_combo.currentData())

    def edit_pack(self, tab=0) -> None:
        from parameter_extractor.gui.pack_windows import choose_pack
        pack = choose_pack(self, "Edit data pack" if not tab else "Check data pack")
        if pack is not None:
            self._open_pack_editor(pack.folder, tab)

    def open_packs_window(self) -> None:
        """Modal, but shown without a nested event loop: the window steps aside while an editor is open, and hiding a
        window that runs its own exec() loop would end that loop and unbalance the modal chain."""
        from parameter_extractor.gui.packs_window import DataPacksWindow
        old = getattr(self, "_packs_window", None)
        try:
            if old is not None and old.isVisible():
                old.raise_()
                old.activateWindow()
                return
        except RuntimeError:                      # deleted when it closed
            pass
        w = DataPacksWindow(self)
        w.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        w.setWindowModality(Qt.WindowModality.ApplicationModal)
        self._packs_window = w
        bring_to_front(w)

    def check_pack(self) -> None:
        self.edit_pack(tab="Check")

    def check_pack_on_runs(self) -> None:
        """Data Packs > Check a data pack on past runs… (gui/pack_check.py): the runs in the results folder rebuilt
        with the selected data pack as it is now."""
        from parameter_extractor.gui.pack_check import PackCheckWindow
        if self._busy:
            return
        results = Path(self.out_edit.text().strip() or ".").expanduser()
        PackCheckWindow(results, self.pack_combo.currentData() or "", self).exec()

    def _open_pack_editor(self, folder, tab=0, parent=None) -> None:
        """The editor on a pack folder, opened at a tab (its index or name)."""
        from parameter_extractor.gui.pack_windows import PackEditor
        while folder is not None:                # an editor can ask for the next one (its copy, its rewritten files)
            editor = PackEditor(folder, parent or self, self.registry_path, config=self.current_config)
            editor.saved.connect(lambda pack_id: self.refresh_packs(select=pack_id))
            editor.tabs.setCurrentIndex(editor.tab_index(tab) if isinstance(tab, str) else tab)
            editor.exec()
            folder, tab = editor.next_folder, 0

    def remove_pack(self) -> None:
        """Two confirmations (a warning, then typing DELETE); then the Data pack list is refreshed."""
        from parameter_extractor.gui.pack_windows import remove_pack
        if remove_pack(self):
            self.refresh_packs()

    def open_packs_folder(self) -> None:
        from parameter_extractor import packs
        folder = packs.user_packs_dir()
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def refresh_packs(self, select: Optional[str] = None) -> None:
        """The Data pack list again (a pack was created or saved), keeping the choice unless `select`."""
        from parameter_extractor import packs
        keep = select or self.pack_combo.currentData()
        self.pack_combo.blockSignals(True)
        self.pack_combo.clear()
        for pack_id, pack in sorted(packs.available().items(), key=lambda kv: kv[1].label):
            self.pack_combo.addItem(pack.label, pack_id)
            self.pack_combo.setItemData(self.pack_combo.count() - 1, pack.manifest.description,
                                        Qt.ItemDataRole.ToolTipRole)
        index = self.pack_combo.findData(keep)
        if index < 0:                          # the chosen area was removed: back to the default one
            index = self.pack_combo.findData(packs.DEFAULT_PACK)
        self.pack_combo.setCurrentIndex(max(index, 0))
        self.pack_combo.blockSignals(False)
        self._on_pack_changed(self.pack_combo.currentIndex())

    def open_categories(self) -> None:
        """Data Packs > Kinds of value…: the selected data pack's editor on its Shared kinds of value page (a pack's
        own kinds are on its Columns tab, a step away)."""
        from parameter_extractor import packs
        pack = packs.available().get(self.pack_combo.currentData() or "") or packs.current()
        self._open_pack_editor(pack.folder, "Shared kinds of value")
        self._load_category_edits()

    def _load_category_edits(self) -> None:
        """The user's category edits, for the Rows tab's blocks (runs load them again themselves)."""
        from parameter_extractor import variable_categories
        from parameter_extractor.registry import VariableRegistry
        try:
            variable_categories.use_local(VariableRegistry(self.registry_path).local_categories)
        except Exception:                      # a damaged registry file shouldn't stop the window
            variable_categories.use_local({})

    def _set_inputs_enabled(self, enabled: bool) -> None:
        """Locked while anything runs (the pack is active during a run; one run at a time)."""
        for w in (self.registry_action, self.categories_action, self.pack_combo, self.new_pack_action,
                  self.new_pack_btn, self.edit_pack_btn, self.packs_btn, self.packs_window_action,
                  self.edit_pack_action, self.copy_pack_action, self.remove_pack_action, self.import_pack_action,
                  self.grow_pack_action,
                  self.unread_figures_action, self.params,
                  self.profile_combo, self.models_btn, self.model_profiles_action, *self.method_buttons.values(),
                  self.local_setup_btn,
                  self.model_connections_action, self.passes_combo, self.words_edit, self.add_pdfs_action, self.add_list_action,
                  self.open_results_action, self.resume_action, self.rebuild_action,
                  self.export_requests_action, self.import_answers_action,
                  self.output_action, self.lookups_action, *self.option_toggles(),
                  self.review_variables_box, self.tables_box, self.plan_box, self.whole_box, self.check_every_box):
            w.setEnabled(enabled)
        self._inputs_locked = not enabled
        if enabled:
            self._batch_available()                  # greyed out again on a model server
            self.all_figures_box.setEnabled(self.images_box.isChecked())
            self.tables_box.setEnabled(not self.whole_box.isChecked())
        self.papers.set_locked(not enabled)
        self.settings_dialog.lock(not enabled)
        self._update_run_enabled()

    # ---- results ---------------------------------------------------------------

    def _open_results_folder(self, folder=None, pick=None) -> None:
        """File > Open a results folder… (W3): an earlier run shown in the results tabs, read from its folder. A
        queue folder (or any folder holding several runs) asks which paper; `pick` chooses one by name (tests)."""
        from parameter_extractor import run_folder
        from parameter_extractor.errors import PipelineError
        if self._busy:
            return
        if folder is None:
            # the results folder's runs, grouped by data pack (gui/open_results.py); it records the
            # choice and closes, and this opens it
            from PySide6.QtWidgets import QDialog
            from parameter_extractor.gui.open_results import OpenResultsDialog
            dialog = OpenResultsDialog(Path(self.out_edit.text().strip() or ".").expanduser(), self)
            if dialog.exec() != QDialog.DialogCode.Accepted or dialog.chosen is None:
                return
            folder, pick = dialog.chosen, dialog.pick or pick
        from parameter_extractor import resume
        if resume.is_queue_folder(Path(folder)) and not (Path(folder) / resume.CONFIG_FILE).is_file():
            self._open_queue(Path(folder), pick)          # a queue: all of it, as when it ended
            return
        found = run_folder.runs_in(Path(folder))
        if not found:
            QMessageBox.information(self, "Open a results folder",
                                    f"{folder} isn't a results folder of this app, and holds none: a run's folder "
                                    "has a run_summary.json file.")
            return
        chosen = found[0]
        if len(found) > 1:
            names = [p.name for p in found]
            if pick is None:
                pick, ok = QInputDialog.getItem(self, "Open a results folder",
                                                f"{len(found)} runs in this folder. Show which?", names, 0, False)
                if not ok:
                    return
            chosen = found[names.index(pick)]
        try:
            result = run_folder.load_result(chosen)
        except PipelineError as e:
            QMessageBox.warning(self, "Open a results folder", str(e))
            return
        self.show_result(result)
        note = f" ({len(result.opened_notes)} part(s) missing: see Summary)" if result.opened_notes else ""
        self.status.setText(f"Showing an earlier run, {chosen.name}: {counted(len(result.rows), 'row')}{note}.")

    def _open_queue(self, folder: Path, pick: Optional[str] = None) -> None:
        """An earlier queue opened whole: its papers in the Papers list with how each ended, the Whole run tab, and
        a paper's results when it is selected (`pick`: that paper's folder name, else the first that finished)."""
        from parameter_extractor.errors import PipelineError
        from parameter_extractor.paper_queue import saved_queue
        self.status.setText(f"Reading {folder.name}…")
        QApplication.processEvents()
        try:
            saved = saved_queue(folder)
        except PipelineError as e:
            QMessageBox.warning(self, "Open a results folder", str(e))
            return
        self.papers.clear()
        self.papers.add_items([p.item for p in saved.papers])
        self.papers.clear_statuses()
        self.queue_view.stop()
        self.run_view.stop()
        self.queue_run.show_saved(saved)
        self.show_queue_summary(saved)
        finished = [p for p in saved.papers if p.result is not None]
        chosen = next((p for p in finished if pick and Path(p.result.run_dir).name == pick),
                      finished[0] if finished else None)
        if chosen is not None:
            self.papers.table.selectRow(self.queue_run._row_of(chosen))
            self.show_result(chosen.result)
        if pick is None:
            self.tabs.setCurrentIndex(self.queue_index)    # the whole run first
        self.status.setText(f"Showing an earlier queue, {folder.name}: {len(finished)} of {len(saved.papers)} "
                            f"paper(s) with results" + (f" ({len(saved.notes)} couldn't be read: see the Papers list)"
                                                         if saved.notes else "")
                            + ". Select a paper to see its results.")

    def show_result(self, result) -> None:
        self._last_run_dir, self._last_csv = result.run_dir, result.csv_path
        self._fill_rows(result)
        self._fill_record(result)
        self._fill_flags(result)
        self._fill_reference(result)
        self._fill_figures(result)
        self._fill_tables(result)
        self._fill_equations(result)
        self._fill_summary(result)
        self.open_folder_btn.setEnabled(True)
        self.open_csv_btn.setEnabled(True)
        self.tabs.setEnabled(True)
        self._reveal_results()
        self._update_flags_title()
        self.tabs.setCurrentWidget(self._sets_page)             # the leftmost tab: the data by set

    def _fill_reference(self, result) -> None:
        """The Reference data comparisons tab: shown only when the run was compared with a reference dataset."""
        from parameter_extractor import reference_data
        try:
            comp = reference_data.load(result.run_dir, result.csv_path)
        except Exception:                        # noqa: BLE001 -- a broken file never stops the results
            comp = None
        self.reference_view.show_comparison(comp, paper=result.paper_id, pack_id=result.pack, run_dir=result.run_dir,
                                            evidence=reference_data.evidence_of(result.rows) if comp else None)
        index = self.tabs.indexOf(self.reference_view)
        self.tabs.setTabText(index, f"Reference data comparisons ({self.reference_view.discrepancies()})")
        self.tabs.setTabVisible(index, comp is not None)

    RESULTS_SHARE = 0.75          # results loaded: the inputs take about a quarter of the height
    RESULTS_BEFORE = 140          # the results area before there are any: the tabs and a little of the table
    RESULTS_MIN = 300             # what the results keep when the inputs are given their whole height

    def _split_moved(self) -> None:
        """The handle dragged: with results shown, the inputs' height is kept for the next first results."""
        self._settings.setValue("main_split_v2", self.main_split.saveState())    # (the guided tour: used before)
        if self._results_shown:
            self._settings.setValue("main_split_inputs", self.main_split.sizes()[0])

    def _inputs_take_space(self) -> None:
        """No results yet: the inputs take all but a small results area."""
        total = sum(self.main_split.sizes())
        lower = max(self.RESULTS_BEFORE, self.main_split.widget(1).minimumSizeHint().height())
        if total > lower:
            self.main_split.setSizes([total - lower, lower])

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._results_shown:
            QTimer.singleShot(0, self._inputs_take_space)

    def _reveal_results(self) -> None:
        """Results just shown (a run finished, an earlier run opened, a queue's paper selected): the results area
        glides up until the inputs take the height the user last gave them with results shown, else about a
        quarter -- only when they take more (a layout made smaller by hand is left alone)."""
        from PySide6.QtCore import QEasingCurve, QVariantAnimation
        if not self._results_shown:
            self._results_shown = True
            self.main_split.setStretchFactor(0, 0)
            self.main_split.setStretchFactor(1, 1)         # from now on a taller window grows the results
        sizes = self.main_split.sizes()
        total = sum(sizes)
        if total <= 0:
            return
        kept = self._settings.value("main_split_inputs", 0, type=int)
        share = int(total * (1 - self.RESULTS_SHARE))
        # on a short screen a quarter hid the panels' buttons: at least the inputs' whole height, while the
        # results keep RESULTS_MIN
        whole = self.main_split.widget(0).widget().minimumSizeHint().height()
        share = max(share, min(whole, total - self.RESULTS_MIN))
        target = max(self.main_split.widget(0).minimumHeight(),
                     kept if 0 < kept < total - self.RESULTS_BEFORE else share)
        if sizes[0] <= target + 4:
            return
        anim = getattr(self, "_split_anim", None)
        if anim is not None:
            anim.stop()
        self._split_anim = anim = QVariantAnimation(self, startValue=sizes[0], endValue=target, duration=450)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(lambda v: self.main_split.setSizes([int(v), total - int(v)]))
        anim.start()

    def _fill_rows(self, result, from_record: bool = False) -> None:
        """Shows the CSV exactly as saved, minus columns that are empty in every row. The Sets of data tab follows
        a correction made here (and this table one made there: `from_record`)."""
        self._filling_rows = True
        try:
            self._fill_rows_now(result)
        finally:
            self._filling_rows = False
        if not from_record and self.record_view.result is result:
            try:
                self.record_view.refresh()
            except Exception:                   # the second view never gets in the way of the table
                pass

    def _fill_record(self, result) -> None:
        """The Sets of data tab (record_view.py): headed with the pack's word for a set."""
        from parameter_extractor import packs
        from parameter_extractor.gui.record_view import RecordView
        pack = packs.available().get(getattr(result, "pack", "") or self.pack_combo.currentData() or "")
        index = self.tabs.indexOf(self._sets_page)
        try:
            self.sets_heading.setText(RecordView.title_for(pack) if pack else "Experiment sets")
            self.record_view.show_result(result, self.registry_path)
            self.tabs.setTabEnabled(index, True)
        except Exception as e:                  # an older or damaged folder: the table still shows everything
            self.tabs.setTabEnabled(index, False)
            self.tabs.setTabToolTip(index, f"Not available for this run ({type(e).__name__}: {e})")

    def _fill_rows_now(self, result) -> None:
        with open(result.csv_path, newline="") as f:
            reader = list(csv.reader(f))
        header, body = reader[0], reader[1:]
        non_empty = [h for i, h in enumerate(header) if any(r[i] for r in body)]
        keep = [header.index(h) for h in non_empty]       # the CSV's order: column_order.py
        from parameter_extractor import packs
        from parameter_extractor.column_order import ColumnOrder
        from parameter_extractor.registry import VariableRegistry
        # the pack the run used: an opened folder names it; a run that just finished used the (locked) combo's
        run_pack = packs.available().get(getattr(result, "pack", "") or self.pack_combo.currentData() or "")
        try:
            order = ColumnOrder(pack=run_pack, registry=VariableRegistry(self.registry_path, pack=run_pack),
                                chosen={a["column"]: a.get("category", "") for a in result.accepted_variables})
        except Exception:                   # the order is a convenience: never in the way of the results
            order = None
        try:                                # columns written under a compound's active name: provenance is kept
            from parameter_extractor.compound_names import CompoundNames      # under the default name
            default_of = CompoundNames(VariableRegistry(self.registry_path, pack=run_pack)).to_default
        except Exception:
            default_of = lambda c: c
        t = self.rows_table
        t.clear()
        t.setColumnCount(len(keep))
        t.setRowCount(len(body))
        # each block of columns (Row, Metadata, Experimental Methodology, ...) named in a band above its
        # columns; alternate blocks lightly tinted
        tinted, groups = set(), []
        for c, i in enumerate(keep):
            label = order.label_of(header[i]) if order else ""
            if not groups or groups[-1][0] != label:
                groups.append([label, c, c])
            groups[-1][2] = c
            item = QTableWidgetItem(header[i])
            item.setData(Qt.ItemDataRole.UserRole, header[i])
            if label:
                item.setToolTip(f"{header[i]} ({label})")
            t.setHorizontalHeaderItem(c, item)
            if (len(groups) - 1) % 2:
                tinted.add(c)
        self.rows_band.set_groups([tuple(g) for g in groups] if order else [])
        id_col = header.index("full_id")
        self._shown_result = result
        from parameter_extractor import corrections as corr
        corrected = corr.load(result.run_dir) if result.run_dir else {}
        provenance = {r.full_id: r.provenance for r in result.rows}
        row_word = packs.row_word(run_pack) if run_pack else "row"
        adopted, differing = self._archive_marks(result.run_dir, row_word)
        name_col = header.index("pl_name") if "pl_name" in header else None
        fit_col = header.index("pl_fitlabel") if "pl_fitlabel" in header else None
        n_adopted = n_differ = 0
        for r, row in enumerate(body):
            flags = result.row_flags.get(row[id_col], [])
            prov = provenance.get(row[id_col], {})
            archive_note = adopted.get((row[name_col], row[fit_col] if fit_col is not None else "")) \
                if name_col is not None else None
            n_adopted += archive_note is not None
            cell_notes = differing.get((row[name_col], row[fit_col] if fit_col is not None else ""), {}) \
                if name_col is not None else {}
            for c, i in enumerate(keep):
                item = QTableWidgetItem(row[i])
                if c in tinted:
                    item.setBackground(QBrush(GROUP_TINT))
                tip = self._provenance_tip(prov.get(header[i]) or prov.get(default_of(header[i]))) if row[i] else ""
                if not tip and len(row[i]) > 30:            # no provenance (source_notes ...): the full text
                    tip = row[i]
                if flags:
                    item.setBackground(QBrush(FLAGGED_ROW_COLOR))
                    item.setForeground(QBrush(MARK_TEXT))
                    tip = "\n".join(f.message for f in flags) + ("\n\n" + tip if tip else "")
                if archive_note is not None and not (flags and c == 0):   # a flagged row keeps amber in its id cell
                    item.setBackground(QBrush(ARCHIVE_ROW_COLOR))
                    item.setForeground(QBrush(MARK_TEXT))
                if archive_note is not None:
                    tip = archive_note + ("\n\n" + tip if tip else "")
                if header[i] in cell_notes:             # this value differs from the archive's
                    item.setBackground(QBrush(ARCHIVE_DIFF_COLOR))
                    item.setForeground(QBrush(MARK_TEXT))
                    tip = cell_notes[header[i]] + ("\n\n" + tip if tip else "")
                    n_differ += 1
                item.setData(SHOWN_ROLE, row[i])
                if header[i] in corr.FIXED_COLUMNS:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                fix = corrected.get((row[id_col], header[i]))
                if fix is not None:                     # W2: a value you corrected
                    item.setBackground(QBrush(CORRECTED_COLOR))
                    item.setForeground(QBrush(MARK_TEXT))
                    tip = _correction_tip(fix) + ("\n\n" + tip if tip else "")
                if tip:
                    item.setToolTip(tip)
                t.setItem(r, c, item)
        t.resizeColumnsToContents()
        for c in range(t.columnCount()):
            t.setColumnWidth(c, min(t.columnWidth(c), MAX_COLUMN_WIDTH))
        self.rows_legend.setText(
            f"Green rows ({n_adopted}): the {row_word} the NASA Exoplanet Archive took for this paper. Orange cells "
            f"({n_differ}): values that differ from the archive's. Amber: rows with flags (a flagged green row keeps "
            f"amber in its first cell). Hover for details.")
        self.rows_legend.setHidden(not n_adopted)

    @staticmethod
    def _archive_marks(run_dir, row_word: str = "row"):
        """From archive_validation.json (exoplanet runs with online lookups): ({(pl_name, fit label):
        hover note} for the rows the Exoplanet Archive's parameter set for this paper corresponds to --
        compared, and not another fit of the planet than the one it took --, and {same key: {column:
        hover note}} for those rows' values that differ from the archive's)."""
        path = Path(run_dir) / "archive_validation.json" if run_dir else None
        try:
            report = json.loads(path.read_text()) if path and path.is_file() else []
        except (OSError, ValueError):
            return {}, {}
        adopted, differing = {}, {}
        for e in report:
            if e.get("status") != "compared" or e.get("archive_solution"):
                continue                        # another fit than the archive's: differences expected
            key = (e["pl_name"], e.get("solution", ""))
            n = len(e.get("matches", [])) + len(e.get("differs", []))
            default = ("it is also the archive's default parameter set for this planet"
                       if str(e.get("default_flag")) == "1" else
                       "the archive's default parameter set for this planet is from another paper")
            adopted[key] = (f"NASA Exoplanet Archive: this row is the {row_word} the archive took for "
                            f"'{e.get('reference', 'this paper')}' ({len(e.get('matches', []))} of {n} values "
                            f"match); {default}.")
            for d in e.get("differs", []):
                shown = (f"{d['extracted']:.6g}" if isinstance(d["extracted"], (int, float)) else f"'{d['extracted']}'")
                archived = (f"{d['archive']:.6g}" if isinstance(d["archive"], (int, float)) else f"'{d['archive']}'")
                differing.setdefault(key, {})[d["column"]] = (
                    f"Differs from the NASA Exoplanet Archive: extracted {shown}, archive {archived}. Check the "
                    f"paper -- a misread, or the archive took this value from elsewhere.")
        return adopted, differing

    @staticmethod
    def _provenance_tip(src) -> str:
        """Hover text for a cell: where its value came from."""
        if src is None:
            return ""
        lines = [f"From: {src.origin}" + (f" ({src.confidence} confidence)"
                                          if src.confidence in ("high", "medium", "low") else "")]
        if src.source or src.page:
            lines.append("Where: " + ", ".join(x for x in (src.source, f"p. {src.page}" if src.page else "") if x))
        if src.quote and src.quote_check == "table image":
            lines.append(f"Read from the table's image (the model's transcription; the table's text layer "
                         f"differs): {src.quote}")
        elif src.quote and src.quote_check == "not found":
            lines.append(f"Model's wording (not found word for word in the paper's text): {src.quote}")
        elif src.quote:
            lines.append(f"\u201c{src.quote}\u201d")
        return "\n".join(lines)

    def _fill_flags(self, result) -> None:
        """Things to check: the run's flags in their tiers (flag_review.py) -- To check, Assumed by the app, Notes --,
        each by its group; the same flag on several rows is one entry, ticked once for all of them."""
        tree = self.flags_tree
        tree.clear()
        self.flag_details.clear()

        from parameter_extractor import corrections as corr
        from parameter_extractor import flag_review, flag_settings
        checked = corr.load_checked(result.run_dir) if result.run_dir else set()
        tree.blockSignals(True)
        # grouped as the flag profile in use says (flag_settings.py: the app's groups, in their order, the profile's
        # own before Whole paper); kinds it hides are left out unless "Show hidden flags" is ticked
        profile = flag_settings.get()
        hidden_too = self.hidden_flags_box.isChecked()
        all_flags = [*result.paper_flags, *(f for fs in result.row_flags.values() for f in fs)]
        n_hidden = len(all_flags) - len(flag_settings.visible(all_flags, profile))
        self.hidden_flags_box.setText(f"Show hidden flags ({n_hidden})" if n_hidden else "Show hidden flags")
        self.hidden_flags_box.setVisible(bool(n_hidden))
        listed = flag_review.entries(result.paper_flags, result.row_flags, profile, hidden_too)
        self.flags_summary.setText(flag_review.summary_line(listed))
        from parameter_extractor.gui.flagged_values import _split_merged
        tier_font = QFont(tree.font())
        tier_font.setBold(True)
        tier_font.setPointSizeF(tier_font.pointSizeF() + 1.5)
        group_font = QFont(tree.font())
        group_font.setWeight(QFont.Weight.DemiBold)
        muted = QBrush(themes.MARKS["muted"])
        tier_colour = {"check": QBrush(QColor(themes.MARKS["tab_check"]))}
        groups = profile.all_groups()
        for tier_id, tier_title in flag_review.TIERS:
            in_tier = [e for e in listed if e.tier == tier_id]
            if not in_tier:
                continue
            top = QTreeWidgetItem([f"{tier_title} ({len(in_tier)})"])
            top.setFont(0, tier_font)
            if tier_id in tier_colour:
                top.setForeground(0, tier_colour[tier_id])
            top.setToolTip(0, flag_review.TIER_HELP[tier_id])
            top.setData(0, FLAG_TIER_ROLE, tier_id)
            tree.addTopLevelItem(top)
            top.setFirstColumnSpanned(True)
            by_group: dict = {}
            for e in in_tier:
                by_group.setdefault(e.group if e.group in groups else flag_settings.PAPER_GROUP, []).append(e)
            for gid, title in groups.items():
                if not by_group.get(gid):
                    continue
                group = QTreeWidgetItem([f"{title} ({len(by_group[gid])})"])
                group.setFont(0, group_font)
                for e in by_group[gid]:
                    f = e.flag
                    shown = f.quote or (f"table image: {f.table_image_quote}" if f.table_image_quote else
                                        f"model's words: {f.unverified_quote}" if f.unverified_quote else "")
                    full = flag_review.compact(f.message)
                    lead, merged = _split_merged(f.message or "")
                    message = " ".join(flag_review.compact(lead).split("\n")[0].split())   # one line; details below
                    if merged:
                        message += f"   (+{len(merged)} more on the same value)"
                    child = QTreeWidgetItem([message, " ".join(shown.split()), e.where()])
                    child.setData(0, Qt.ItemDataRole.UserRole, f)
                    keys = e.keys()
                    child.setData(0, FLAG_KEY_ROLE, keys[0])
                    child.setData(0, FLAG_KEYS_ROLE, keys)
                    child.setData(0, FLAG_ENTRY_ROLE, e)
                    child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    child.setCheckState(0, Qt.CheckState.Checked if corr.entry_checked(checked, keys)
                                        else Qt.CheckState.Unchecked)
                    child.setToolTip(0, full)
                    child.setToolTip(1, shown)
                    child.setForeground(2, muted)
                    if len(e.rows) > 1:
                        child.setToolTip(2, "Rows: " + ", ".join(e.rows))
                    if not f.quote and (f.unverified_quote or f.table_image_quote):
                        child.setForeground(1, muted)
                    group.addChild(child)
                top.addChild(group)
                group.setFirstColumnSpanned(True)
                group.setExpanded(False)      # collapsed until the user opens a category
            top.setExpanded(tier_id != "note")   # the notes folded: nothing to fix there
        if not listed:
            tree.addTopLevelItem(QTreeWidgetItem(["Nothing was flagged."]))
        tree.setColumnWidth(1, 340)
        tree.resizeColumnToContents(2)
        tree.setColumnWidth(2, min(max(tree.columnWidth(2) + 16, 120), 260))
        tree.blockSignals(False)
        self._apply_flag_filter()

    # ---- W2: corrections and checked marks -------------------------------------------------------------------
    def _style_review_btn(self) -> None:
        """Review flagged values… in the Things to check tab's colour (again after a theme change)."""
        c = QColor(themes.MARKS["tab_check"])
        text = "#000000" if c.lightnessF() > 0.55 else "#ffffff"
        self.review_flagged_btn.setStyleSheet(
            f"QPushButton {{ background: {c.name()}; color: {text}; border: none; border-radius: 6px; "
            f"font-weight: 600; padding: 5px 16px; }}"
            f"QPushButton:hover {{ background: {c.lighter(110).name()}; }}"
            f"QPushButton:pressed {{ background: {c.darker(115).name()}; }}"
            f"QPushButton:disabled {{ background: rgba({c.red()}, {c.green()}, {c.blue()}, 90); color: {text}; }}")

    def review_flagged_values(self, one_by_one: bool = True) -> None:
        """Things to check > Review flagged values… (gui/flagged_values.py), one value at a time."""
        result = self._shown_result
        if result is None or not result.csv_path:
            return
        from parameter_extractor.gui.flagged_values import FlaggedValuesWindow
        from parameter_extractor.registry import VariableRegistry
        try:
            registry = VariableRegistry(self.registry_path) if self.registry_path else None
        except Exception:
            registry = None
        FlaggedValuesWindow(result, registry, self, on_changed=self._refresh_results, one_by_one=one_by_one).exec()

    def _set_theme(self, theme_id: str) -> None:
        """Settings > Theme: applied at once and remembered; the shown results are refilled in the new colours."""
        used = themes.apply(QApplication.instance(), theme_id)
        QSettings().setValue(themes.THEME_KEY, used)
        for action in self.theme_actions.actions():
            action.setChecked(action.data() == used)
        self._style_review_btn()
        self._refresh_results()
        self.update()

    def _refresh_flags(self) -> None:
        """Things to check again (a flag profile changed, or hidden flags shown / hidden)."""
        if self._shown_result is not None:
            self._fill_flags(self._shown_result)
            self._update_flags_title()

    def _refresh_results(self) -> None:
        """After corrections or ticks made elsewhere (the Flagged values window): both tabs again from the files."""
        if self._shown_result is not None:
            self._fill_rows(self._shown_result)
            self._fill_flags(self._shown_result)
            self._fill_reference(self._shown_result)
            self._update_flags_title()

    def _flag_entries(self):
        """(group item, entry item) for every entry of Things to check, under its tier and group."""
        tree = self.flags_tree

        def walk(parent):
            for i in range(parent.childCount()):
                child = parent.child(i)
                if child.data(0, FLAG_KEY_ROLE):
                    yield parent, child
                else:
                    yield from walk(child)
        yield from walk(tree.invisibleRootItem())

    @staticmethod
    def _entry_tier(item) -> str:
        entry = item.data(0, FLAG_ENTRY_ROLE)
        return getattr(entry, "tier", "check")

    def _update_flags_title(self) -> None:
        """The tab counts the things to check (the check tier); assumed values and notes are counted in the tab."""
        entries = [child for _g, child in self._flag_entries() if self._entry_tier(child) == "check"]
        left = sum(child.checkState(0) != Qt.CheckState.Checked for child in entries)
        if entries and left < len(entries):
            self.tabs.setTabText(self.tabs.indexOf(self._flags_page), f"Things to check ({left} of {len(entries)} left)")
        else:
            self.tabs.setTabText(self.tabs.indexOf(self._flags_page), f"Things to check ({len(entries)})")

    def _apply_flag_filter(self) -> None:
        only = self.unchecked_only_box.isChecked()
        for _group, child in self._flag_entries():
            child.setHidden(only and child.checkState(0) == Qt.CheckState.Checked)

        def hide_empty(item) -> bool:           # a group or tier with nothing left shown
            if item.data(0, FLAG_KEY_ROLE):
                return item.isHidden()
            if item.childCount() == 0:
                return False
            empty = all([hide_empty(item.child(i)) for i in range(item.childCount())])
            item.setHidden(only and empty)
            return item.isHidden()
        root = self.flags_tree.invisibleRootItem()
        for g in range(root.childCount()):
            hide_empty(root.child(g))

    def _flag_checked(self, item, column: int) -> None:
        key = item.data(0, FLAG_KEY_ROLE) if item is not None else None
        run_dir = getattr(self._shown_result, "run_dir", None)
        if not key or column != 0 or not run_dir:
            return
        from parameter_extractor import corrections as corr
        mine = set(item.data(0, FLAG_KEYS_ROLE) or [key])          # every row the entry stands for
        corr.save_checked(run_dir, corr.set_entry(corr.load_checked(run_dir), mine,
                                                  item.checkState(0) == Qt.CheckState.Checked))
        self._update_flags_title()
        self._apply_flag_filter()

    def _cell_column(self, item) -> tuple:
        """(full_id, column) of a cell of the Full data table."""
        t = self.rows_table
        header = [t.horizontalHeaderItem(c).data(Qt.ItemDataRole.UserRole) for c in range(t.columnCount())]
        id_col = header.index("full_id") if "full_id" in header else -1
        full_id = t.item(item.row(), id_col).text() if id_col >= 0 and t.item(item.row(), id_col) else ""
        return full_id, header[item.column()]

    def _cell_edited(self, item) -> None:
        """A value typed into the Full data table: checked against its column, saved as a correction, files updated."""
        if self._filling_rows or self._shown_result is None or not self._shown_result.run_dir:
            return
        from parameter_extractor import corrections as corr
        from parameter_extractor.registry import VariableRegistry
        full_id, column = self._cell_column(item)
        before = item.data(SHOWN_ROLE) or ""
        if not full_id or item.text() == before:
            return
        try:
            registry = VariableRegistry(self.registry_path) if self.registry_path else None
        except Exception:
            registry = None
        value, problem = corr.stored_value(column, item.text(), registry)
        if problem:
            QMessageBox.warning(self, "Not a valid value", f"{column}: {problem}. The value wasn't changed.")
            self._set_cell_text(item, before)
            return
        try:
            fix = corr.correct(self._shown_result.run_dir, full_id, column, before, value)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Not saved", str(e))
            self._set_cell_text(item, before)
            return
        self._fill_rows(self._shown_result)
        self.status.setText(f"Corrected {column} of row {full_id}: {value or '(empty)'}" if fix else
                            f"{column} of row {full_id} is back to the extracted value.")

    def _set_cell_text(self, item, text: str) -> None:
        self._filling_rows = True
        try:
            item.setText(text)
        finally:
            self._filling_rows = False

    def _rows_menu(self, pos) -> None:
        item = self.rows_table.itemAt(pos)
        run_dir = getattr(self._shown_result, "run_dir", None)
        if item is None or not run_dir:
            return
        from parameter_extractor import corrections as corr
        full_id, column = self._cell_column(item)
        if column in corr.FIXED_COLUMNS:
            return
        fix = corr.load(run_dir).get((full_id, column))
        menu = QMenu(self)
        edit = menu.addAction("Correct this value… (or double-click it)")
        revert = menu.addAction(f"Revert to the extracted value ({fix.extracted or 'empty'})") if fix else None
        note = menu.addAction("Add or change the correction's note…") if fix else None
        chosen = menu.exec(self.rows_table.viewport().mapToGlobal(pos))
        if chosen is edit:
            self.rows_table.editItem(item)
        elif revert is not None and chosen is revert:
            corr.revert(run_dir, full_id, column)
            self._fill_rows(self._shown_result)
            self.status.setText(f"{column} of row {full_id} is back to the extracted value.")
        elif note is not None and chosen is note:
            text, ok = QInputDialog.getText(self, "Note", f"Why {column} of row {full_id} was corrected:",
                                            text=fix.note)
            if ok:
                corr.set_note(run_dir, full_id, column, text.strip())
                self._fill_rows(self._shown_result)

    def _show_flag_details(self, item, _previous=None) -> None:
        flag = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if flag is None:
            self.flag_details.clear()
            return
        quote = (f"<p><b>Quote from the paper</b><br><i>\u201c{html.escape(flag.quote)}\u201d</i></p>"
                 if flag.quote else "")
        if flag.table_image_quote:
            quote += (f"<p><b>Read from the table's image</b> (the model's transcription; the table's text "
                      f"layer differs)<br><i>{html.escape(flag.table_image_quote)}</i></p>")
        if flag.unverified_quote:
            quote += (f"<p><b>Model's wording \u2014 not found word for word in the paper's text</b><br>"
                      f"{html.escape(flag.unverified_quote)}<br><span style='color:gray'>The model's own "
                      f"description, not a quote. Check the paper.</span></p>")
        if flag.model_note:
            quote += f"<p><b>Model's note</b><br>{html.escape(flag.model_note)}</p>"
        where = ", ".join(x for x in (flag.source or "", f"page {flag.page}" if flag.page else "") if x)
        source = f"<p><b>Where</b><br>{html.escape(where)}</p>" if where else ""
        rows = getattr(item.data(0, FLAG_ENTRY_ROLE), "rows", [])
        if rows:
            source += (f"<p><b>{'Rows' if len(rows) > 1 else 'Row'}</b> (the same flag on each; one tick for all)"
                       f"<br>{html.escape(', '.join(rows))}</p>")
        from parameter_extractor.gui.flagged_values import details_style, flag_message_html
        muted = self.palette().color(self.palette().ColorRole.PlaceholderText).name()
        self.flag_details.setHtml(details_style(muted) + flag_message_html(flag.message) + quote + source)

    def _fill_figures(self, result) -> None:
        from parameter_extractor.gui.result_pages import figure_cards
        figures = result.figures
        self.tabs.setTabText(self.tabs.indexOf(self.figures_view), f"Figures ({len(figures)})")
        if not figures:
            self.figures_view.set_message("No figures were found in this paper.")
            return
        self.figures_view.set_cards("", figure_cards(figures, getattr(result, "rows", None)))

    def _fill_tables(self, result) -> None:
        from parameter_extractor.gui.result_pages import table_cards
        tables = getattr(result, "tables", []) or []
        self.tabs.setTabText(self.tabs.indexOf(self.tables_view), f"Tables ({len(tables)})")
        if not tables:
            self.tables_view.set_message(
                "No table images. Tables are cropped from the paper's table pages when &ldquo;Save table and "
                "figure images&rdquo; is on (Options); a paper read from arXiv text has none.")
            return
        self.tables_view.set_cards(
            "Crops of the paper's tables, for checking values and flags (&ldquo;Where: Table 2&rdquo; in a cell's "
            "hover text). The values themselves were read from the full page images.",
            table_cards(tables, getattr(result, "rows", None)))

    def _fill_equations(self, result) -> None:
        from parameter_extractor.gui.result_pages import equation_cards
        equations = result.equations
        self.tabs.setTabText(self.tabs.indexOf(self.equations_view), f"Equations ({len(equations)})")
        if not equations:
            self.equations_view.set_message(
                "No labelled equations found. Only equations the authors number or name (&ldquo;(1)&rdquo;, "
                "&ldquo;Eq. 2&rdquo;) are collected; reaction schemes drawn as images are figures.")
            return
        converted = any(e.latex for e in equations)
        self.equations_view.set_cards(
            "" if converted else "Tick &ldquo;Convert labelled equations to LaTeX&rdquo; before a run to get each "
                                 "one as LaTeX as well (one small API call).",
            equation_cards(equations))

    def _fill_summary(self, result) -> None:
        opened = ""
        if getattr(result, "opened", False):
            from parameter_extractor import packs
            run_pack = packs.available().get(result.pack) if result.pack else None
            made = [f"data pack: {html.escape(run_pack.manifest.label if run_pack else result.pack)}"] if result.pack \
                else []
            made += [f"made by version {html.escape(result.app_version)}"] if result.app_version else []
            missing = "; ".join(html.escape(n) for n in result.opened_notes)
            opened = (f"An earlier run, opened from its folder{' (' + '; '.join(made) + ')' if made else ''}. "
                      f"Nothing was asked of the model again."
                      + (f"<br>Parts of this folder couldn't be shown: {missing}." if missing else ""))
        self.summary_text.show_result(
            result, step_label=lambda name: STEP_LABELS.get(name) or stage_label(name), format_usd=format_usd,
            version=__version__, prices_checked=PRICES_CHECKED, opened=opened,
            variables=self._variable_lines(result), open_tab=self._open_result_tab)

    def _open_result_tab(self, which: str) -> None:
        """The Summary's tiles: 'flags' -> Things to check, 'rows' -> the extracted data."""
        self.tabs.setCurrentWidget(self._flags_page if which == "flags" else self._rows_page)

    @staticmethod
    def _variable_lines(result) -> list:
        """(what, name, detail) rows for the Summary's Variables and sources table."""
        lines = []
        cited = [f for f in result.paper_flags if f.kind == "cited_data"]
        if cited:
            n_rows = sum(1 for r in result.rows if r.original_data_reference)
            lines.append(("From other publications", f"{n_rows} row(s) in {len(cited)} set(s) / figure(s)",
                          "see original_data_reference and Things to check"))
        for a in result.accepted_variables or []:
            lines.append(("Added", a["name"], f"{a['column']} ({a['how']})"))
        for name in sorted({v.name for v in result.new_variables}):
            lines.append(("Not added", name, "kept in new_variables.json"))
        for term in result.unfound_terms or []:
            lines.append(("Not stated in the paper", term, "searched for"))
        return lines

    @staticmethod
    def _open(path: Path) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    # ---- closing ---------------------------------------------------------------

    def closeEvent(self, event) -> None:
        if not self._busy:
            self._save_preferences()            # keys too: they may have been entered with no run since
            event.accept()
            return
        detail = ("The current step will finish first (this can take up to a minute)."
                  if self._running else "Figures not yet saved will be lost.")
        answer = QMessageBox.question(
            self, "Run in progress",
            f"A paper is still being processed. Stop it and quit without building the dataset?\n\n{detail}")
        if answer == QMessageBox.StandardButton.Yes:
            self._close_when_done = self._quitting = True
            self._cancel_run()
            if self._review is not None and self._review.isVisible():
                self._review.reject()       # -> _maybe_finish(), which closes once all has stopped
            if self._variable_review is not None and self._variable_review.isVisible():
                self._variable_review.done(0)   # no decisions recorded (_review_new_variables)
        event.ignore()
