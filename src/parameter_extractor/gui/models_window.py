"""
The Models window (Models > Model profiles… / Connections… / Set up a local model…; model_profiles.py): which models
read a paper, where they run, and the request settings data packs and modules don't decide.

Laid out like the data pack editor: a grouped sidebar --
- GET STARTED: Set up a local model -- this computer's graphics memory (hardware.py) or another computer's, Ollama's
  state, the measured models that fit (model_setup.ADVICE), then one button: download, check the fit (load the model
  and measure how much is on the GPU), and write a ready profile with that model's best settings.
- PROFILES: the built-in Claude profiles (the tested defaults: locked until the user confirms a change, then marked
  as changed, with Reset to default) and the user's own. A profile's page has one table of every step -- its model,
  and on a server its reasoning, temperature and output cap -- each extraction step falling back to the "Extraction
  steps" row, then the profile-wide settings.
- SERVERS: the Anthropic API (its key on its page) and model servers (Ollama / OpenAI-compatible, local or hosted):
  address, key (system keychain), time limit, requests at once, Test connection, and each model's context length,
  images, thinking and prices; on Ollama, Download a model… and Check fit.
The button under the sidebar walks through the page shown (gui/models_tours.py).

Edits go to a working copy; Save writes model_profiles.json (and server keys to the keychain), Cancel drops them.
`chosen_profile`: a profile the setup made, for the main window to choose after Save.
"""
from __future__ import annotations

import atexit
import threading
from typing import Callable, Dict, List, Optional

from parameter_extractor.gui.widgets import mute  # noqa: E402
from PySide6.QtCore import QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFont, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFormLayout, QFrame, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPushButton, QRadioButton, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from parameter_extractor import local_models, model_setup
from parameter_extractor import model_profiles as mp
from parameter_extractor.gui import themes
from parameter_extractor.gui.widgets import fit_to_screen, in_cell, style_rows
from parameter_extractor.pricing import PRICES, PRICES_CHECKED

KIND_ROLE = Qt.ItemDataRole.UserRole          # a sidebar row: ("setup" | "profile" | "server", id)
WARNING_STYLE = "background: rgba(255, 193, 7, 0.18); border: 1px solid rgba(200, 140, 0, 0.6); padding: 6px;"
BUILTIN_NOTE = ("<b>A tested default.</b> The app's measured accuracy and costs are for this profile as it ships. "
                "Changing it affects every run that uses it; Reset to default brings it back.")
CHANGED_NOTE = ("<b>Changed from the tested default.</b> The accuracy and costs measured for {label} no longer apply "
                "to it. Reset to default brings it back.")
PAGES = {"setup": ("Set up a local model", "Run papers on a model on your own computer, or on another computer of "
                   "yours: the app suggests models that fit, downloads one and sets it up."),
         "profile": ("", ""), "server": ("", "")}
HELP = {
    "max_tokens": "The longest answer one step may write, in tokens. Each step also has its own budget, which this "
                  "caps. Default 64,000.",
    "temperature": "Lower values give more repeatable answers. Not set: the model's own default (Claude's is 1.0; the "
                   "app's measurements were made that way). Model servers get 0 unless set, and a step's own "
                   "temperature (Models by step) wins.",
    "prompt_caching": "The paper is sent once and the other steps read it at a tenth of the price. Turning it off makes "
                      "every step pay for the whole paper (useful only for measurements).",
    "parallel_steps": "How many of a paper's steps are sent at the same time (default 6). Lower it if your API key "
                      "hits its per-minute limit. A model server's own limit (its page) still applies. In batch "
                      "mode every step is sent at once (they only wait in Anthropic's queue).",
    "retries": "How often a request is tried again when the API is busy or rate-limited (default 5).",
    "prices": "Price per million tokens for models the app's price table doesn't know, so the cost shown stays "
              f"right (the table was checked {PRICES_CHECKED}).",
    "thinking": "Models like qwen3 and gemma4 reason before they answer (about 1,000 tokens a request): more time, "
                "and less room left for the answer. Off: they answer directly (Ollama's think option). Low / "
                "Medium / High: how much a model with reasoning levels reasons (gpt-oss, which ignores Off: Low "
                "keeps its answers short). A profile can set it per step.",
    "reasoning": "How much the model reasons before it answers in this step: the model's setting (its server's page), "
                 "as the model decides (nothing sent), Off (Ollama's think: false) or a level (Ollama's think level, "
                 "reasoning_effort on OpenAI-compatible servers). gpt-oss takes levels only.",
    "step_temperature": "Randomness of the answer in this step. Profile's: the profile's temperature (Advanced; 0 on a "
                        "server when not set). Some models repeat themselves at 0 (gemma3's paper details): a higher "
                        "value here stops that. A retry after a broken answer is always sampled.",
    "output_cap": "The longest answer this step may write on a server, in tokens, reasoning included. A model that runs "
                  "on without finishing then stops in minutes instead of an hour; the step is asked once more with "
                  "twice the room, then left out. Profile's: the output cap under Advanced and the step's own budget.",
    "context": "Tokens the model holds at once (paper + instructions + answer). Enter what fits in the server's "
               "memory, not the model's reported maximum: a larger value moves the model partly onto the CPU and "
               "makes it several times slower. Check fit measures it.",
    "steps": "Each request a paper makes, and the model that answers it. A data pack's extraction steps take the "
             "Extraction steps row unless they have settings of their own (Same: as that row). On a model server, "
             "reasoning, temperature and output cap can be set per step too.",
}
SAME = "Same"                                  # a step row's settings that follow the "Extraction steps" row


def _hint(text: str = "") -> QLabel:
    label = QLabel(text, wordWrap=True)
    mute(label)
    label.setOpenExternalLinks(True)
    return label


def _price_spin() -> QDoubleSpinBox:
    spin = QDoubleSpinBox(minimum=-0.01, maximum=1000.0, decimals=3, singleStep=0.1, prefix="$")
    spin.setSpecialValueText("—")            # -0.01 shows as '—': not set
    spin.setValue(-0.01)
    return spin


def _price_of(spin: QDoubleSpinBox) -> Optional[float]:
    return None if spin.value() < 0 else round(spin.value(), 4)


def _step_label(name: str) -> str:
    try:
        from parameter_extractor.pipeline import stage_label
        return stage_label(name)
    except Exception:
        return name


_BACKGROUND: set = set()        # tasks without a window to wait for them (Ollama checks), held until they end


def wait_for_background(ms: int = 6000) -> None:
    """At quit: let the short server checks end (each has a time limit) -- Qt aborts the process when a running
    thread is destroyed, which a check to an absent server can be for seconds (Windows retries a refused one)."""
    for task in list(_BACKGROUND):
        task.cancel.set()
        task.wait(ms)


atexit.register(wait_for_background)


class _Task(QThread):
    """A slow job (a download, a fit check) off the window's thread; `run_fn(progress, cancel)` -> result."""
    progress = Signal(float, float, str)      # done, total (0: unknown), text -- bytes: float (an int is 32-bit)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, run_fn: Callable, parent=None):
        super().__init__(parent)
        self.run_fn = run_fn
        self.cancel = threading.Event()

    def run(self) -> None:
        from parameter_extractor import errors
        try:
            result = self.run_fn(lambda done, total, text: self.progress.emit(float(done), float(total), text),
                                 self.cancel)
        except errors.RunCancelledError:
            self.failed.emit("Stopped.")
        except Exception as e:                    # shown in the page, never raised: the window stays usable
            self.failed.emit(str(e))
        else:
            self.done.emit(result)


class _TaskRow(QWidget):
    """A progress bar, a line of text and Stop, for one _Task at a time."""

    def __init__(self):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        from parameter_extractor.gui.run_progress import ProgressBar
        self.bar = ProgressBar()
        self.bar.setMaximumWidth(260)
        self.text = _hint()
        self.stop = QPushButton("Stop", clicked=self._stop)
        h.addWidget(self.bar)
        h.addWidget(self.text, 1)
        h.addWidget(self.stop)
        self.task: Optional[_Task] = None
        self.setVisible(False)

    def start(self, task: _Task, on_done: Callable, on_failed: Callable) -> None:
        self.task = task
        self.bar.setRange(0, 0)
        self.text.setText("Starting…")
        self.stop.setEnabled(True)
        task.progress.connect(self._progress)
        task.done.connect(lambda result: self._ended(lambda: on_done(result)))
        task.failed.connect(lambda message: self._ended(lambda: on_failed(message)))
        self.setVisible(True)
        task.start()

    def _progress(self, done: float, total: float, text: str) -> None:
        if total > 0:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(1000 * done / total))
            self.text.setText(f"{text}  {done / 1e9:.1f} of {total / 1e9:.1f} GB")
        else:
            self.bar.setRange(0, 0)
            self.text.setText(text)

    def _ended(self, then: Callable) -> None:
        self.task = None
        self.setVisible(False)
        then()

    def _stop(self) -> None:
        if self.task is not None:
            self.task.cancel.set()
            self.stop.setEnabled(False)
            self.text.setText("Stopping…")

    @property
    def busy(self) -> bool:
        return self.task is not None


GROUP_ROLE = Qt.ItemDataRole.UserRole + 7          # a heading row in the Model selections table: its group
GROUPS = (("free", "free_group", "Free", "nothing is charged for these with this connection"),
          ("paid", "paid_group", "Paid", "the service bills these at the prices shown"),
          ("unset", "unset_group", "Price not set", "a run's cost shows as unknown; enter the prices to see it"))


def _swatch(color: QColor) -> QIcon:
    """A small square of `color` (a model's group in the Model selections table)."""
    pix = QPixmap(12, 12)
    pix.fill(color)
    return QIcon(pix)


def _section(title: str) -> tuple:
    box = QGroupBox(title)
    return box, QVBoxLayout(box)


def _full_height(table: QTableWidget) -> None:
    """A short table that shows all its rows (the page scrolls, not the table): its height follows its rows."""
    table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    table.setSizePolicy(table.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Fixed)

    def fit(*_):
        rows = sum(table.rowHeight(r) for r in range(table.rowCount()))
        h = rows + table.horizontalHeader().sizeHint().height() + 2 * table.frameWidth() + 2
        table.setFixedHeight(max(h, 60))
    table.verticalHeader().sectionResized.connect(fit)
    if getattr(table, "_refit_timer", None) is not None:      # after style_rows' refit (connected after it: runs after)
        table._refit_timer.timeout.connect(fit)
    table.model().rowsInserted.connect(fit)
    table.model().rowsRemoved.connect(fit)
    fit()


def _form(parent_layout) -> QFormLayout:
    form = QFormLayout()
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    parent_layout.addLayout(form)
    return form


class ModelsWindow(QDialog):
    def __init__(self, parent=None, store: Optional[mp.ModelStore] = None, keys=None, tab: str = "profiles",
                 hardware=None, select: Optional[str] = None, anthropic_key: Optional[str] = None):
        super().__init__(parent)
        self.setWindowTitle("Models")
        fit_to_screen(self, 1180, 780)
        self.store = store or mp.ModelStore()
        if keys is None:
            from parameter_extractor.gui import key_store as keys
        self.keys = keys
        self.saved = False
        self.chosen_profile: Optional[str] = None    # a profile the setup made (the main window chooses it)
        self._hardware = hardware                     # hardware.Hardware (detected when the setup page first shows)
        self._unlocked = set()                 # built-in profiles the user confirmed changing (this window)
        self._new_keys: Dict[str, str] = {}    # connection account -> key typed here (saved on Save)
        self._anthropic_key = anthropic_key    # the Anthropic key the app holds now (None: the keychain's)
        self._profile_id: Optional[str] = None
        self._conn_id: Optional[str] = None
        self._page = ""
        self._loading = False
        self._fits: Dict[tuple, str] = {}       # (connection, model) -> the last fit check, as text
        self._rows: List[tuple] = []            # the steps table: (key, "role" | "step")
        # steps added by hand in this window, per profile: their rows stay while still empty (adding a
        # second step dropped the first one's row when it wasn't one of the pack's steps)
        self._added_steps: Dict[str, List[str]] = {}
        self.page_tour = None

        v = QVBoxLayout(self)
        if self.store.migrated_from is not None:
            note = _hint(f"Your local server settings were brought over from {self.store.migrated_from.name} "
                         f"(Settings › Model provider) as the server 'Local server'. Save to keep them here.")
            v.addWidget(note)
        body = QHBoxLayout()
        body.setSpacing(18)
        v.addLayout(body, 1)
        body.addLayout(self._sidebar())
        right = QVBoxLayout()
        right.setSpacing(4)
        header = QHBoxLayout()
        header.setSpacing(10)
        self.title = QLabel()
        font = self.title.font()
        font.setPointSizeF(font.pointSizeF() * 1.35)
        font.setBold(True)
        self.title.setFont(font)
        header.addWidget(self.title)
        header.addStretch(1)
        self.header_actions = QHBoxLayout()
        header.addLayout(self.header_actions)
        right.addLayout(header)
        self.subtitle = _hint()
        right.addWidget(self.subtitle)
        right.addSpacing(6)
        self.stack = QStackedWidget()
        for page in (self._setup_page(), self._profile_page(), self._server_page()):
            scroll = QScrollArea(widgetResizable=True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidget(page)
            self.stack.addWidget(scroll)
        right.addWidget(self.stack, 1)
        body.addLayout(right, 1)
        for b in (self.unlock_btn, self.reset_btn, self.duplicate_btn, self.remove_btn, self.test_btn,
                  self.remove_server_btn):
            self.header_actions.addWidget(b)
            b.hide()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)
        self._fill_nav()
        if tab == "setup":
            self.show_page("setup")
        elif tab == "connections":
            self.select_server(select or mp.ANTHROPIC)
        else:
            self.select_profile(select or "standard")

    # ==== the sidebar ===================================================================================================
    def _sidebar(self) -> QVBoxLayout:
        side = QVBoxLayout()
        self.nav = QListWidget()
        self.nav.setObjectName("modelPages")
        self.nav.setFixedWidth(220)
        self.nav.setFrameShape(QFrame.Shape.NoFrame)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.setStyleSheet("QListWidget#modelPages { background: palette(window); outline: 0; }"
                               "QListWidget#modelPages::item { padding: 5px 10px; border-radius: 5px; }"
                               "QListWidget#modelPages::item:selected { background: palette(highlight); "
                               "color: palette(highlighted-text); }"
                               "QListWidget#modelPages::item:hover:!selected { background: palette(alternate-base); }")
        self.nav.currentItemChanged.connect(self._nav_picked)
        side.addWidget(self.nav, 1)
        row = QHBoxLayout()
        self.new_btn = QPushButton("New profile")
        self.new_menu = QMenu(self.new_btn)
        self.new_btn.setMenu(self.new_menu)
        self.new_menu.aboutToShow.connect(self._fill_new_menu)
        self.add_server_btn = QPushButton("Add a server")
        menu = QMenu(self.add_server_btn)
        menu.addAction("Ollama (local)…", lambda: self.add_server("ollama"))
        menu.addAction("OpenAI-compatible (LM Studio, llama.cpp, vLLM, or a hosted service)…",
                       lambda: self.add_server("openai"))
        menu.addSeparator()
        for preset, label in (("nvidia", "NVIDIA: free models (rate-limited)…"),
                              ("gemini", "Google Gemini: free tier…"),
                              ("gemini_paid", "Google Gemini (paid)…"),
                              ("openrouter", "OpenRouter: free and paid models…"),
                              ("openai", "OpenAI (paid)…")):
            menu.addAction(label, lambda p=preset: self.add_server("openai", preset=p))
        self.add_server_btn.setMenu(menu)
        row.addWidget(self.new_btn)
        row.addWidget(self.add_server_btn)
        side.addLayout(row)
        self.page_tour_btn = QPushButton(clicked=self.start_page_tour)
        side.addWidget(self.page_tour_btn)
        return side

    def _group(self, heading: str) -> None:
        item = QListWidgetItem(heading.upper())
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        font = item.font()
        font.setPointSizeF(font.pointSizeF() * 0.82)
        font.setBold(True)
        font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 108)
        item.setFont(font)
        item.setForeground(QBrush(themes.MARKS["muted"]))
        item.setSizeHint(QSize(0, 22 if self.nav.count() == 0 else 38))
        item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom)
        self.nav.addItem(item)

    def _entry(self, text: str, kind: str, ident: Optional[str], tip: str = "") -> QListWidgetItem:
        item = QListWidgetItem("   " + text)
        item.setData(KIND_ROLE, (kind, ident))
        item.setSizeHint(QSize(0, 30))
        if tip:
            item.setToolTip(tip)
        self.nav.addItem(item)
        return item

    def _profile_text(self, p: mp.Profile) -> str:
        if p.builtin:
            return p.label + ("  (default)" if p.id == "standard" else "") + \
                ("  • changed" if self.store.is_changed(p.id) else "")
        conn = self.store.connection(p.connection)
        return p.label + (f"  · {conn.name}" if conn is not None and not conn.is_anthropic else "")

    def _fill_nav(self) -> None:
        keep = self._nav_now()
        self._loading = True
        self.nav.clear()
        self._group("Get started")
        self._entry("Set up a local model", "setup", None, PAGES["setup"][1])
        self._group("Profiles")
        for p in self.store.profiles():
            self._entry(self._profile_text(p), "profile", p.id, mp.summary(self.store, p))
        self._group("Servers")
        for c in self.store.all_connections():
            self._entry(c.name, "server", c.id, mp.KINDS.get(c.kind, c.kind) + (f" at {c.url}" if c.url else ""))
        self._loading = False
        if keep is not None:
            self._select_nav(*keep)

    def _nav_now(self) -> Optional[tuple]:
        item = self.nav.currentItem() if hasattr(self, "nav") else None
        return item.data(KIND_ROLE) if item is not None else None

    def _select_nav(self, kind: str, ident: Optional[str]) -> bool:
        for r in range(self.nav.count()):
            if self.nav.item(r).data(KIND_ROLE) == (kind, ident):
                self.nav.setCurrentRow(r)
                return True
        return False

    def _nav_picked(self, item, _previous=None) -> None:
        if self._loading or item is None or item.data(KIND_ROLE) is None:
            return
        self._commit_profile()
        self._commit_connection()
        kind, ident = item.data(KIND_ROLE)
        if kind == "profile":
            self._profile_id = ident
            self._load_profile(self.store.profile(ident))
        elif kind == "server":
            self._conn_id = ident
            self._load_connection(self.store.connection(ident))
        self._show(kind)

    def _show(self, kind: str) -> None:
        if self.page_tour is not None and kind != self._page:
            self.page_tour.close(finished=False)       # a walkthrough is of one page
        self._page = kind
        self.stack.setCurrentIndex({"setup": 0, "profile": 1, "server": 2}[kind])
        for b in (self.unlock_btn, self.reset_btn, self.duplicate_btn, self.remove_btn, self.test_btn,
                  self.remove_server_btn):
            b.hide()
        if kind == "setup":
            self.title.setText(PAGES["setup"][0])
            self.subtitle.setText(PAGES["setup"][1])
            self._setup_shown()
        elif kind == "profile":
            self._update_state()
        else:
            conn = self._conn()
            server = conn is not None and not conn.is_anthropic
            self.test_btn.setVisible(conn is not None)
            self.remove_server_btn.setVisible(server)
        self.page_tour_btn.setText(f"Walkthrough: {self.page_name()}")
        self.page_tour_btn.setToolTip("A short guided walk through this page: what each part is for.")

    def page_name(self) -> str:
        return {"setup": "Set up", "profile": "Profile", "server": "Server"}.get(self._page, "")

    def show_page(self, kind: str) -> None:
        if kind == "setup":
            self._select_nav("setup", None)
        elif kind == "profile":
            self.select_profile(self._profile_id or "standard")
        else:
            self.select_server(self._conn_id or mp.ANTHROPIC)

    def select_profile(self, pid: str) -> None:
        self._select_nav("profile", pid)

    def select_server(self, cid: str) -> None:
        self._select_nav("server", cid)

    def start_page_tour(self) -> None:
        from parameter_extractor.gui import models_tours
        from parameter_extractor.gui.tour import GuidedTour
        if self.page_tour is not None:
            return

        def ended(_finished):
            self.page_tour = None
            self.page_tour_btn.setEnabled(True)
        self.page_tour = GuidedTour(self, models_tours.page_steps(self, self._page), persistent=False,
                                    on_end=ended, skip_label="End walkthrough")
        self.page_tour_btn.setEnabled(False)
        self.page_tour.start()

    def _fill_new_menu(self) -> None:
        self.new_menu.clear()
        for conn in self.store.all_connections():
            self.new_menu.addAction(f"On {conn.name}…", lambda c=conn.id: self.new_profile(c))
        self.new_menu.addSeparator()
        self.new_menu.addAction("A local model, set up for this computer…", lambda: self.show_page("setup"))

    # ==== set up a local model ============================================================================================
    def _setup_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 8, 0)
        v.setSpacing(12)

        self.where_box, wv = _section("1 · Where the model runs")
        self.where_group = QButtonGroup(self)
        self.here_radio = QRadioButton("This computer")
        self.other_radio = QRadioButton("Another computer on my network (a desktop with a graphics card, a lab "
                                        "server)")
        self.where_group.addButton(self.here_radio)
        self.where_group.addButton(self.other_radio)
        self.here_radio.setChecked(True)
        wv.addWidget(self.here_radio)
        self.hw_label = _hint()
        self.hw_label.setContentsMargins(24, 0, 0, 4)
        wv.addWidget(self.hw_label)
        wv.addWidget(self.other_radio)
        self.other_box = QWidget()
        of = QFormLayout(self.other_box)
        of.setContentsMargins(24, 0, 0, 0)
        self.other_url = QLineEdit(placeholderText="http://192.168.1.20:11434", minimumWidth=320)
        self.other_url.setToolTip("That computer's address and Ollama's port (11434). Ollama there must accept "
                                  "connections from the network (OLLAMA_HOST=0.0.0.0); keep it on your own network.")
        of.addRow("Its Ollama address:", self.other_url)
        self.other_gpu = QDoubleSpinBox(minimum=0, maximum=512, decimals=0, suffix=" GB", maximumWidth=140)
        self.other_gpu.setSpecialValueText("Unknown")
        self.other_gpu.setToolTip("Its graphics card's memory (an RTX 3090 or 4090: 24 GB). On a Mac: about three "
                                  "quarters of its memory. Check again measures it through Ollama when it's "
                                  "Unknown; a value you enter is kept.")
        of.addRow("Its graphics memory:", self.other_gpu)
        self.other_gpu_note = _hint()
        of.addRow("", self.other_gpu_note)
        wv.addWidget(self.other_box)
        v.addWidget(self.where_box)

        self.ollama_box, ov = _section("2 · Ollama")
        orow = QHBoxLayout()
        self.ollama_status = QLabel(wordWrap=True)
        self.ollama_check_btn = QPushButton("Check again", clicked=self._check_ollama)
        orow.addWidget(self.ollama_status, 1)
        orow.addWidget(self.ollama_check_btn)
        ov.addLayout(orow)
        ov.addWidget(_hint("Ollama runs the models; it's free. Install it from <a href='https://ollama.com/download'>"
                           "ollama.com</a>, open it, then press Check again. The models are downloaded here, through "
                           "it."))
        v.addWidget(self.ollama_box)

        self.advice_box, av = _section("3 · Choose a model")
        av.addWidget(_hint("Measured with this app on a test paper (Eder 1994, 42 rows; docs/local_model_notes.md). "
                           "A model that doesn't fit in the graphics memory runs partly on the CPU, several times "
                           "slower. Claude's Standard profile reads the same paper at 99–100%."))
        self.advice_table = QTableWidget(0, 4)
        self.advice_table.setHorizontalHeaderLabels(["Model", "Download", "On this computer", "How it did"])
        self.advice_table.verticalHeader().setVisible(False)
        self.advice_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.advice_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.advice_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        hh = self.advice_table.horizontalHeader()
        for c in (0, 1, 2):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        style_rows(self.advice_table)
        _full_height(self.advice_table)
        self.advice_table.itemSelectionChanged.connect(self._advice_picked)
        av.addWidget(self.advice_table)
        self.advice_note = _hint()
        av.addWidget(self.advice_note)
        v.addWidget(self.advice_box)

        self.go_box, gv = _section("4 · Set it up")
        grow = QHBoxLayout()
        self.setup_btn = QPushButton(clicked=self.run_setup)
        self.setup_btn.setStyleSheet("QPushButton { font-weight: 600; padding: 4px 14px; }")
        grow.addWidget(self.setup_btn)
        grow.addStretch(1)
        gv.addLayout(grow)
        self.setup_task = _TaskRow()
        gv.addWidget(self.setup_task)
        self.setup_result = QLabel(wordWrap=True)
        self.setup_result.setTextFormat(Qt.TextFormat.RichText)
        gv.addWidget(self.setup_result)
        v.addWidget(self.go_box)
        v.addStretch(1)

        self.here_radio.toggled.connect(self._where_changed)
        self.other_url.editingFinished.connect(self._check_ollama)
        self.other_gpu.valueChanged.connect(self._gpu_entered)
        self._gpu_measured_at: Optional[str] = None     # the address other_gpu was measured at (None: entered)
        self._gpu_at_least = False
        self._gpu_gen = 0
        self._installed: List[str] = []
        self._ollama_ok = False
        self._setup_seen = False
        self._check_gen = 0
        self._conn_gen = 0
        self._checks: List[_Task] = []
        return page

    def _setup_shown(self) -> None:
        if self._hardware is not None:
            self.hw_label.setText(self._hardware.describe())
        else:
            self.hw_label.setText("Looking at this computer…")
        if not self._setup_seen:
            self._setup_seen = True
            self._where_changed()

    def setup_url(self) -> str:
        if self.here_radio.isChecked():
            return local_models.DEFAULT_URLS["ollama"]
        url = self.other_url.text().strip()
        if url and "://" not in url:
            url = "http://" + url
        if url and url.count(":") < 2:
            url += ":11434"
        return url

    def gpu_gb(self) -> Optional[float]:
        if self.here_radio.isChecked():
            return self._hardware.gpu_gb if self._hardware else None
        return self.other_gpu.value() or None

    def gpu_at_least(self) -> bool:
        """The other computer's memory is a lower bound (measured with a model that all fit)."""
        return self.other_radio.isChecked() and self._gpu_at_least

    def _gpu_entered(self, _value) -> None:
        """Typed by the user: kept (never measured over)."""
        self._gpu_measured_at, self._gpu_at_least = None, False
        self._gpu_gen += 1                                 # a measurement still running goes unheard
        self.other_gpu_note.setText("")
        self._fill_advice()

    def _measure_gpu(self, url: str) -> None:
        """The other computer's graphics memory through its Ollama (model_setup.read_gpu), off the window's thread:
        when it's Unknown or was measured before, never over a value the user entered."""
        self._gpu_gen += 1
        gen = self._gpu_gen
        self.other_gpu_note.setText("Finding its graphics memory through Ollama…")

        def job(progress, cancel):
            sizes = model_setup.installed_sizes(url)
            reading = model_setup.read_gpu(url, sizes, on_progress=lambda text: progress(0, 0, text), cancel=cancel)
            return gen, url, reading
        task = _Task(job)
        task.progress.connect(lambda _d, _t, text, g=gen: self._gpu_gen == g and self.other_gpu_note.setText(text))
        task.done.connect(self._gpu_read)
        _BACKGROUND.add(task)
        task.finished.connect(lambda t=task: _BACKGROUND.discard(t))
        self._checks = [t for t in self._checks if t.isRunning()] + [task]
        task.start()

    def _gpu_read(self, result) -> None:
        gen, url, reading = result
        if gen != self._gpu_gen or url != self.setup_url():
            return
        self.other_gpu_note.setText(reading.describe())
        if not reading.gb and self._gpu_measured_at not in (None, url):      # another computer's: not this one's
            self.other_gpu.blockSignals(True)
            self.other_gpu.setValue(0)
            self.other_gpu.blockSignals(False)
            self._gpu_measured_at, self._gpu_at_least = None, False
        if reading.gb:
            self.other_gpu.blockSignals(True)
            self.other_gpu.setValue(max(1, round(reading.gb)))
            self.other_gpu.blockSignals(False)
            self._gpu_measured_at, self._gpu_at_least = url, reading.at_least
            self.advice_table.setCurrentCell(-1, -1)        # newly measured: the recommendation is picked
        self._fill_advice()

    def _where_changed(self, *_a) -> None:
        self.other_box.setEnabled(self.other_radio.isChecked())
        self._check_ollama()

    def _check_ollama(self) -> None:
        """Whether Ollama answers at the setup's address, and its models -- off the window's thread (an address where
        nothing answers takes seconds); the first time also what this computer's GPU can hold. A newer check
        replaces an older one's answer."""
        url = self.setup_url()
        need_hw = self._hardware is None
        self._check_gen += 1
        gen = self._check_gen
        self._ollama_ok = False
        if not url and not need_hw:
            self._installed = []
            self.ollama_status.setText("Enter the other computer's address.")
            self._fill_advice()
            return
        self.ollama_status.setText(f"Checking {url}…" if url else "Enter the other computer's address.")
        self.ollama_check_btn.setEnabled(False)
        self._advice_picked()

        def job(_progress, _cancel):
            from parameter_extractor import hardware
            hw = hardware.detect() if need_hw else None
            version = model_setup.server_version(url) if url else None
            return gen, hw, url, version, (model_setup.installed(url) if version is not None else [])
        self._background(job, self._ollama_checked)

    def _background(self, job: Callable, slot: Callable) -> None:
        """A short question to a server off the window's thread; `slot(result)` gets the answer on it. Kept in
        _BACKGROUND until it ends, even past the window (closed: the answer goes unheard)."""
        task = _Task(job)
        task.done.connect(slot)
        _BACKGROUND.add(task)
        task.finished.connect(lambda t=task: _BACKGROUND.discard(t))
        self._checks = [t for t in self._checks if t.isRunning()] + [task]
        task.start()

    def _ollama_checked(self, result) -> None:
        gen, hw, url, version, installed = result
        if hw is not None and self._hardware is None:
            self._hardware = hw
            self.hw_label.setText(hw.describe())
        if gen != self._check_gen:              # the address changed since: its own check answers
            return
        self.ollama_check_btn.setEnabled(True)
        self._ollama_ok = version is not None
        self._installed = installed if self._ollama_ok else []
        if not url:
            self.ollama_status.setText("Enter the other computer's address.")
        else:
            self.ollama_status.setText(
                f"<b style='color:{themes.css('ok')}'>●</b> Ollama {version} is "
                f"running at {url}" + (f" with {len(self._installed)} model(s)." if self._installed else
                                       ", with no models yet.") if self._ollama_ok else
                f"<b>○</b> Nothing answers at {url}. Is Ollama installed and open?")
        if (self._ollama_ok and url and self.other_radio.isChecked()
                and (not self.other_gpu.value() or self._gpu_measured_at is not None)):
            self._measure_gpu(url)
        self._fill_advice()

    def checking(self) -> bool:
        """An Ollama check or a Test connection still running (tests wait on it)."""
        return any(t.isRunning() for t in self._checks)

    def _fill_advice(self) -> None:
        gpu = self.gpu_gb()
        keep = self.chosen_advice()
        t = self.advice_table
        t.setRowCount(0)
        at_least = self.gpu_at_least()
        best = model_setup.recommended(gpu, at_least)
        words = {"fits": "Fits", "tight": "Tight", "too large": "Too large",
                 "unknown": ("Maybe (more than measured)" if at_least else "Unknown (enter its memory)")
                 if self.other_radio.isChecked() else "Unknown"}
        for a, verdict in model_setup.recommend(gpu, at_least):
            r = t.rowCount()
            t.insertRow(r)
            is_best = best is not None and a.name == best.name
            fit = words[verdict] + (" · recommended" if is_best else "")
            if verdict in ("tight", "too large"):
                fit += f" (~{a.min_gpu_gb:.0f} GB)"
            cells = [a.name, f"{a.size_gb:.1f} GB" + ("\ninstalled" if a.name in self._installed else ""), fit,
                     a.quality + (f"\n{a.note}" if a.note else "") + ("\nReads table and figure images." if a.vision
                                                                       and "image" not in a.quality else "")]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, a.name)
                if c == 2:
                    if verdict == "fits":
                        item.setForeground(QBrush(themes.MARKS["ok"]))
                    else:
                        item.setForeground(QBrush(themes.MARKS["muted"]))
                    if verdict == "tight":
                        item.setToolTip("The model fits; a long context may not. The fit check after the "
                                        "download decides how much of the paper it can hold.")
                if c == 0 and is_best:
                    f = item.font()
                    f.setBold(True)
                    item.setFont(f)
                t.setItem(r, c, item)
        pick = keep or (best.name if best else None)
        for r in range(t.rowCount()):
            if t.item(r, 0).data(Qt.ItemDataRole.UserRole) == pick:
                t.selectRow(r)
        if t.currentRow() < 0 and t.rowCount():
            t.selectRow(t.rowCount() - 1)
        self.advice_note.setText("" if best else
                                 "None of these fits fully. The smallest still runs, slowly; Claude's Economy profile "
                                 "is the cheap alternative.")
        self._advice_picked()

    def chosen_advice(self) -> Optional[str]:
        r = self.advice_table.currentRow() if hasattr(self, "advice_table") else -1
        return self.advice_table.item(r, 0).data(Qt.ItemDataRole.UserRole) if r >= 0 else None

    def _advice_picked(self) -> None:
        name = self.chosen_advice()
        have = name in self._installed
        self.setup_btn.setText(("Check the fit and create the profile" if have else
                                "Download, check the fit and create the profile") if name else "Choose a model above")
        self.setup_btn.setEnabled(bool(name) and self._ollama_ok and not self.setup_task.busy)
        if name and not self._ollama_ok:
            self.setup_btn.setToolTip("Ollama isn't answering yet (step 2).")
        else:
            self.setup_btn.setToolTip("")

    def run_setup(self) -> None:
        """Download the chosen model if it isn't there, measure its fit, then write the server and the profile."""
        name, url = self.chosen_advice(), self.setup_url()
        if not name or not url or self.setup_task.busy:
            return
        need_download = name not in self._installed

        def job(progress, cancel):
            if need_download:
                model_setup.pull(url, name, lambda d, t, s: progress(d, t, f"Downloading {name}: {s}"), cancel)
            fit = model_setup.check_fit(url, name, on_progress=lambda text: progress(0, 0, text), cancel=cancel)
            vision = next((m["vision"] for m in local_models.list_models(model_setup._settings(url))
                           if m["name"] == name), None)
            return fit, vision
        self.setup_result.setText("")
        self.setup_btn.setEnabled(False)
        self.setup_task.start(_Task(job, self), lambda result: self._setup_done(name, url, *result),
                              self._setup_failed)

    def _setup_done(self, name: str, url: str, fit, vision) -> None:
        context = fit.context or model_setup.MIN_CONTEXT
        here = self.here_radio.isChecked()
        p = model_setup.make_profile(self.store, url, name, context, vision,
                                     label=f"{name} ({'this computer' if here else 'network'})",
                                     server_name="This computer" if here else "Network server")
        self._fits[(p.connection, name)] = fit.describe()
        self.chosen_profile = p.id
        self._installed = sorted(set(self._installed) | {name})
        self._fill_nav()
        self._select_nav("setup", None)
        warn = "" if fit.context else (" It runs partly on the CPU, so expect it to be slow; a smaller model, or a "
                                       "computer with more graphics memory, avoids that.")
        self.setup_result.setText(
            f"<b>Ready:</b> the profile <b>{p.label}</b> ({name}, {fit.describe()}).{warn}<br>"
            f"Save to keep it; the main window then chooses it for your next run. Its page (sidebar, Profiles) shows "
            f"every step's settings.")
        self._fill_advice()

    def _setup_failed(self, message: str) -> None:
        self.setup_result.setText(f"<span style='color:{themes.css('error')}'>{message}</span>")
        self._advice_picked()

    # ==== a profile ======================================================================================================
    def _profile_page(self) -> QWidget:
        page = QWidget()
        ev = QVBoxLayout(page)
        ev.setContentsMargins(0, 0, 8, 0)
        ev.setSpacing(12)
        self.note_label = QLabel(wordWrap=True)
        self.note_label.setStyleSheet(WARNING_STYLE)
        ev.addWidget(self.note_label)
        self.unlock_btn = QPushButton("Change these settings…", clicked=self.unlock)
        self.reset_btn = QPushButton("Reset to default", clicked=self.reset_profile)
        self.duplicate_btn = QPushButton("Duplicate", clicked=lambda: self.duplicate_profile())
        self.remove_btn = QPushButton("Remove", clicked=self.remove_profile)

        self.about_box, av = _section("About this profile")
        form = _form(av)
        self.name_edit = QLineEdit()
        form.addRow("Name:", self.name_edit)
        self.connection_combo = QComboBox()
        form.addRow("Runs on:", self.connection_combo)
        self.description_edit = QLineEdit(placeholderText="optional: what this profile is for")
        form.addRow("Description:", self.description_edit)
        ev.addWidget(self.about_box)

        self.steps_box, sv = _section("Models by step")
        sv.addWidget(_hint(HELP["steps"]))
        self.steps_table = QTableWidget(0, 5)
        self.steps_table.setHorizontalHeaderLabels(["Step", "Model", "Reasoning", "Temperature", "Output cap"])
        for c, tip in ((2, HELP["reasoning"]), (3, HELP["step_temperature"]), (4, HELP["output_cap"])):
            self.steps_table.horizontalHeaderItem(c).setToolTip(tip)
        hh = self.steps_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for c in (2, 3, 4):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.steps_table.verticalHeader().setVisible(False)
        self.steps_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.steps_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        style_rows(self.steps_table)
        _full_height(self.steps_table)
        sv.addWidget(self.steps_table)
        srow = QHBoxLayout()
        self.add_step_btn = QPushButton("Add a step by name…", clicked=lambda: self.add_step_row())
        self.add_step_btn.setToolTip("A step this list doesn't show (another data pack's), with settings of its own.")
        srow.addWidget(self.add_step_btn)
        srow.addStretch(1)
        sv.addLayout(srow)
        ev.addWidget(self.steps_box)

        self.adv_box, adv = _section("Advanced")
        af = _form(adv)
        self.max_tokens_spin = QSpinBox(minimum=1024, maximum=200_000, singleStep=1024, maximumWidth=160)
        self.max_tokens_spin.setGroupSeparatorShown(True)
        self.max_tokens_spin.setToolTip(HELP["max_tokens"])
        af.addRow("Output cap (tokens):", self.max_tokens_spin)
        trow = QHBoxLayout()
        self.temp_box = QCheckBox("Set")
        self.temp_spin = QDoubleSpinBox(minimum=0.0, maximum=2.0, singleStep=0.1, decimals=2, maximumWidth=100)
        self.temp_box.toggled.connect(self.temp_spin.setEnabled)
        trow.addWidget(self.temp_box)
        trow.addWidget(self.temp_spin)
        trow.addStretch(1)
        for wdg in (self.temp_box, self.temp_spin):
            wdg.setToolTip(HELP["temperature"])
        af.addRow("Temperature:", trow)
        self.caching_box = QCheckBox("Reuse the paper across a run's steps (prompt caching)")
        self.caching_box.setToolTip(HELP["prompt_caching"])
        af.addRow("", self.caching_box)
        self.parallel_spin = QSpinBox(minimum=1, maximum=16, maximumWidth=100)
        self.parallel_spin.setToolTip(HELP["parallel_steps"])
        af.addRow("Steps at once:", self.parallel_spin)
        self.retries_spin = QSpinBox(minimum=0, maximum=10, maximumWidth=100)
        self.retries_spin.setToolTip(HELP["retries"])
        self.retries_label = QLabel("Retries:")
        af.addRow(self.retries_label, self.retries_spin)
        ev.addWidget(self.adv_box)
        for wdg in (self.max_tokens_spin, self.temp_spin, self.parallel_spin, self.retries_spin):
            wdg.valueChanged.connect(self._profile_edited)
        for wdg in (self.temp_box, self.caching_box):
            wdg.toggled.connect(self._profile_edited)
        self.name_edit.textChanged.connect(self._profile_edited)
        self.description_edit.textChanged.connect(self._profile_edited)
        self.connection_combo.currentIndexChanged.connect(self._connection_changed)

        self.prices_box, pv = _section("Prices of models the app doesn't know ($ per million tokens)")
        pv.addWidget(_hint(HELP["prices"]))
        self.prices_table = QTableWidget(0, 3)
        self.prices_table.setHorizontalHeaderLabels(["Model", "Input", "Output"])
        self.prices_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.prices_table.verticalHeader().setVisible(False)
        self.prices_table.setMaximumHeight(130)
        pv.addWidget(self.prices_table)
        ev.addWidget(self.prices_box)
        self.problems_label = QLabel(wordWrap=True)
        self.problems_label.setStyleSheet(f"color: {themes.css('error')};")
        ev.addWidget(self.problems_label)
        ev.addStretch(1)
        return page

    def _current(self) -> Optional[mp.Profile]:
        return self.store.profile(self._profile_id) if self._profile_id else None

    def _load_profile(self, p: mp.Profile) -> None:
        self._loading = True
        conn = self.store.connection(p.connection)
        anthropic = conn is not None and conn.is_anthropic
        self.title.setText(p.label)
        self.subtitle.setText(self._profile_subtitle(p, conn))
        self.name_edit.setText(p.label)
        self.description_edit.setText(p.description)
        self.connection_combo.clear()
        for c in self.store.all_connections():
            self.connection_combo.addItem(c.name, c.id)
        self.connection_combo.setCurrentIndex(max(0, self.connection_combo.findData(p.connection)))
        self._fill_steps(conn, p)
        self.max_tokens_spin.setValue(int(p.max_tokens))
        self.temp_box.setChecked(p.temperature is not None)
        self.temp_spin.setValue(float(p.temperature or 0.0))
        self.temp_spin.setEnabled(p.temperature is not None)
        self.caching_box.setChecked(bool(p.prompt_caching))
        self.parallel_spin.setValue(int(p.parallel_steps))
        self.retries_spin.setValue(int(p.retries))
        for wdg in (self.caching_box, self.retries_spin, self.retries_label):
            wdg.setVisible(anthropic)                    # Claude-only settings
        self._fill_prices(p)
        self._loading = False
        self._update_state()

    def _profile_subtitle(self, p: mp.Profile, conn) -> str:
        if conn is None:
            return "Its server is gone: choose another under Runs on."
        where = "Claude models through the Anthropic API" if conn.is_anthropic else \
            f"{mp.KINDS.get(conn.kind, conn.kind)} at {conn.url}" + ("" if conn.is_private else " (hosted)")
        kind = "A tested default" if p.builtin and not self.store.is_changed(p.id) else \
            "A tested default, changed" if p.builtin else "Your profile"
        return f"{kind} · {where}" + (f" · {p.description}" if p.description and not p.builtin else "")

    # ---- the steps table ----------------------------------------------------------------------------------------------
    @staticmethod
    def _step_names() -> list:
        """Extraction steps to offer: the active data pack's configurable steps and the built-in ones it uses."""
        names = []
        try:
            from parameter_extractor import packs
            from parameter_extractor.stages.optional import load_specs
            names += [n for n in packs.current().manifest.builtin_stages if n not in names]
            names += [n for n in load_specs() if n not in names]
        except Exception:                                  # no pack active (tests): the common built-in names
            names = ["chemistry", "analysis"]
        return [n for n in names if n not in mp.NOT_STEPS]

    def _reasoning_combo(self, level: str, same: bool) -> QComboBox:
        combo = QComboBox()
        for value, label in mp.REASONING:
            combo.addItem(SAME if (same and value == "") else label, value)
        combo.setCurrentIndex(max(0, combo.findData(level or "")))
        combo.setToolTip(HELP["reasoning"])
        combo.currentIndexChanged.connect(self._profile_edited)
        return combo

    def _temp_spin(self, value: Optional[float], same: bool) -> QDoubleSpinBox:
        spin = QDoubleSpinBox(minimum=-0.1, maximum=2.0, singleStep=0.1, decimals=1)
        spin.setSpecialValueText(SAME if same else "Profile's")
        spin.setValue(-0.1 if value is None else float(value))
        spin.setToolTip(HELP["step_temperature"])
        spin.valueChanged.connect(self._profile_edited)
        return spin

    def _cap_spin(self, cap: int, same: bool) -> QSpinBox:
        spin = QSpinBox(minimum=0, maximum=200_000, singleStep=1024)
        spin.setSpecialValueText(SAME if same else "Profile's")
        spin.setGroupSeparatorShown(True)
        spin.setValue(int(cap or 0))
        spin.setToolTip(HELP["output_cap"])
        spin.valueChanged.connect(self._profile_edited)
        return spin

    def _model_combo(self, names, chosen: str, same: bool) -> QComboBox:
        combo = QComboBox(editable=True)
        combo.addItems(([""] if same else []) + list(names))
        if chosen and chosen not in names:
            combo.addItem(chosen)
        combo.setCurrentText(chosen)
        if same:
            combo.lineEdit().setPlaceholderText("Same as Extraction steps")
        combo.setToolTip(mp.ROLE_HELP.get("*") if same else "")
        combo.currentTextChanged.connect(self._profile_edited)
        return combo

    def _fill_steps(self, conn, p: mp.Profile) -> None:
        """One row per role and per extraction step (the active pack's, and any the profile sets)."""
        names = list(conn.models) if conn else []
        server = conn is not None and not conn.is_anthropic
        t = self.steps_table
        t.setRowCount(0)
        steps = self._step_names()
        steps += [s for s in mp.steps_of_their_own(p) if s not in steps]
        steps += [s for s in self._added_steps.get(p.id, []) if s not in steps]
        roles = dict(mp.ROLES)
        order = [("structure_planner", "role"), ("metadata", "role"), ("*", "role")] + \
            [(s, "step") for s in steps] + [("figure_planner", "role"), ("equations", "role")]
        self._rows = order
        for key, kind in order:
            r = t.rowCount()
            t.insertRow(r)
            same = kind == "step"
            label = ("      " + _step_label(key)) if same else roles[key]
            item = QTableWidgetItem(label)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            item.setToolTip(mp.ROLE_HELP.get(key, f"The '{key}' step; empty settings follow Extraction steps."))
            if not same:
                font = item.font()
                font.setBold(key == "*")
                item.setFont(font)
            t.setItem(r, 0, item)
            t.setCellWidget(r, 1, in_cell(self._model_combo(names, p.roles.get(key, ""), same)))
            t.setCellWidget(r, 2, in_cell(self._reasoning_combo(p.reasoning.get(key, ""), same)))
            t.setCellWidget(r, 3, in_cell(self._temp_spin(p.temperatures.get(key), same)))
            t.setCellWidget(r, 4, in_cell(self._cap_spin(p.output_caps.get(key, 0), same)))
        for c in (2, 3, 4):
            t.setColumnHidden(c, not server)
        t.resizeColumnsToContents()
        t.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)

    def _cell(self, r: int, c: int):
        holder = self.steps_table.cellWidget(r, c)
        if holder is None:
            return None
        for cls in (QComboBox, QDoubleSpinBox, QSpinBox):
            w = holder.findChild(cls)
            if w is not None:
                return w
        return None

    def row_of(self, key: str) -> int:
        return next((i for i, (k, _kind) in enumerate(self._rows) if k == key), -1)

    def step_widgets(self, key: str) -> dict:
        """The controls of one row of the steps table: model, reasoning, temperature, cap (tests, tours)."""
        r = self.row_of(key)
        return {} if r < 0 else {"model": self._cell(r, 1), "reasoning": self._cell(r, 2),
                                 "temperature": self._cell(r, 3), "cap": self._cell(r, 4)}

    def add_step_row(self, step: Optional[str] = None) -> None:
        p = self._current()
        if p is None:
            return
        if step is None:
            step, ok = QInputDialog.getText(self, "Add a step", "The step's name (as the data pack names it):")
            if not ok or not step.strip():
                return
        step = step.strip()
        if step in mp.NOT_STEPS or self.row_of(step) >= 0:
            return
        self._commit_profile()
        self._added_steps.setdefault(p.id, []).append(step)     # a row of its own, empty until set
        self._fill_steps(self.store.connection(p.connection), p)

    def _steps_now(self) -> Dict[str, tuple]:
        """{key: (model, reasoning, temperature or None, cap)} from the steps table."""
        out = {}
        for r, (key, _kind) in enumerate(self._rows):
            model, reasoning, temp, cap = (self._cell(r, c) for c in (1, 2, 3, 4))
            if model is None:
                continue
            out[key] = (model.currentText().strip(), reasoning.currentData() or "",
                        None if temp.value() < 0 else round(temp.value(), 2), cap.value())
        return out

    def _fill_prices(self, p: mp.Profile) -> None:
        conn = self.store.connection(p.connection)
        unknown = []
        if conn is not None and conn.is_anthropic:
            from parameter_extractor.pricing import _tiers
            chosen = [s[0] for s in self._steps_now().values()]
            unknown = sorted({m for m in chosen if m and _tiers(m) is None})
        self.prices_table.setRowCount(0)
        for model in unknown:
            r = self.prices_table.rowCount()
            self.prices_table.insertRow(r)
            item = QTableWidgetItem(model)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.prices_table.setItem(r, 0, item)
            for c, key in ((1, "input"), (2, "output")):
                spin = _price_spin()
                value = (p.prices.get(model) or {}).get(key)
                if value is not None:
                    spin.setValue(float(value))
                spin.valueChanged.connect(self._profile_edited)
                self.prices_table.setCellWidget(r, c, spin)
        self.prices_box.setVisible(bool(unknown))

    def _editable(self, p: mp.Profile) -> bool:
        return not p.builtin or p.id in self._unlocked or self.store.is_changed(p.id)

    def _update_state(self) -> None:
        p = self._current()
        if p is None:
            return
        editable = self._editable(p)
        for wdg in (self.max_tokens_spin, self.temp_box, self.caching_box, self.parallel_spin, self.retries_spin,
                    self.prices_table, self.steps_table, self.add_step_btn):
            wdg.setEnabled(editable)
        self.temp_spin.setEnabled(editable and self.temp_box.isChecked())
        for wdg in (self.name_edit, self.description_edit, self.connection_combo):
            wdg.setEnabled(not p.builtin)
        changed = p.builtin and self.store.is_changed(p.id)
        self.note_label.setVisible(p.builtin)
        self.note_label.setText(CHANGED_NOTE.format(label=p.label) if changed else BUILTIN_NOTE)
        if self._page == "profile":
            self.unlock_btn.setVisible(p.builtin and not editable)
            self.reset_btn.setVisible(p.builtin)
            self.reset_btn.setEnabled(changed)
            self.duplicate_btn.setVisible(True)
            self.remove_btn.setVisible(not p.builtin)
        problems = self.store.problems(p)
        self.problems_label.setText(("This profile can't run: " + "; ".join(problems) + ".") if problems else "")

    def _confirm_change(self, label: str) -> bool:
        """Asked before a built-in profile can be changed (tests replace it)."""
        answer = QMessageBox.warning(
            self, "Change a default profile?",
            f"{label} is one of the app's tested defaults: its accuracy and costs were measured as it ships, and every "
            f"run that uses it will use your changes.\n\nYou can always go back with Reset to default.",
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        return answer == QMessageBox.StandardButton.Ok

    def unlock(self) -> None:
        p = self._current()
        if p is not None and p.builtin and self._confirm_change(p.label):
            self._unlocked.add(p.id)
            self._update_state()

    def _profile_edited(self, *_a) -> None:
        if self._loading:
            return
        self._commit_profile()
        p = self._current()
        if p is not None:
            self._loading = True
            self._fill_prices(p)
            self._loading = False
            item = self.nav.currentItem()
            if item is not None and item.data(KIND_ROLE) == ("profile", p.id):
                item.setText("   " + self._profile_text(p))
                item.setToolTip(mp.summary(self.store, p))
            self.title.setText(p.label)
            self.subtitle.setText(self._profile_subtitle(p, self.store.connection(p.connection)))
        self._update_state()

    def _commit_profile(self) -> None:
        """The page's values into the working copy."""
        p = self._current()
        if p is None or self._loading or not self._editable(p) or self._page != "profile":
            return
        steps = self._steps_now()
        p.roles = {k: m for k, (m, _l, _t, _c) in steps.items() if m}
        conn = self.store.connection(self.connection_combo.currentData() or p.connection)
        if conn is not None and not conn.is_anthropic:          # servers only (Claude's stay as they are)
            p.reasoning = {k: level for k, (_m, level, _t, _c) in steps.items() if level}
            p.temperatures = {k: temp for k, (_m, _l, temp, _c) in steps.items() if temp is not None}
            p.output_caps = {k: cap for k, (_m, _l, _t, cap) in steps.items() if cap}
        p.max_tokens = self.max_tokens_spin.value()
        p.temperature = round(self.temp_spin.value(), 2) if self.temp_box.isChecked() else None
        p.prompt_caching = self.caching_box.isChecked()
        p.parallel_steps = self.parallel_spin.value()
        p.retries = self.retries_spin.value()
        prices = {}
        for r in range(self.prices_table.rowCount()):
            model = self.prices_table.item(r, 0).text()
            i, o = (_price_of(self.prices_table.cellWidget(r, c)) for c in (1, 2))
            if i is not None or o is not None:
                prices[model] = {"input": i or 0.0, "output": o or 0.0}
        p.prices = prices
        if not p.builtin:
            p.label = self.name_edit.text().strip() or p.label
            p.description = self.description_edit.text().strip()
            p.connection = self.connection_combo.currentData() or p.connection
        self.store.update(p)

    def _connection_changed(self, _i) -> None:
        if self._loading:
            return
        p = self._current()
        if p is None or p.builtin:
            return
        self._commit_profile()
        self._loading = True
        self._load_profile(p)
        self._loading = False
        self._fill_nav()

    def new_profile(self, connection: str, label: Optional[str] = None) -> None:
        self._commit_profile()
        if label is None:
            conn = self.store.connection(connection)
            label, ok = QInputDialog.getText(self, "New profile", f"Name of the new profile on {conn.name}:")
            if not ok or not label.strip():
                return
        p = self.store.add_profile(label.strip(), connection)
        self._fill_nav()
        self.select_profile(p.id)

    def duplicate_profile(self, label: Optional[str] = None) -> None:
        p = self._current()
        if p is None:
            return
        self._commit_profile()
        if label is None:
            label, ok = QInputDialog.getText(self, "Duplicate", "Name of the copy:", text=f"{p.label} (copy)")
            if not ok or not label.strip():
                return
        copy = self.store.add_profile(label.strip(), p.connection, copy_of=p.id)
        self._fill_nav()
        self.select_profile(copy.id)

    def remove_profile(self) -> None:
        p = self._current()
        if p is None or p.builtin:
            return
        self.store.remove_profile(p.id)
        if self.chosen_profile == p.id:
            self.chosen_profile = None
        self._profile_id = None
        self._fill_nav()
        self.select_profile("standard")

    def reset_profile(self) -> None:
        p = self._current()
        if p is None or not p.builtin:
            return
        self.store.reset(p.id)
        self._unlocked.discard(p.id)
        self._load_profile(self.store.profile(p.id))
        self._fill_nav()

    # ==== a server =======================================================================================================
    def _server_page(self) -> QWidget:
        page = QWidget()
        rv = QVBoxLayout(page)
        rv.setContentsMargins(0, 0, 8, 0)
        rv.setSpacing(12)
        self.test_btn = QPushButton("Test connection", clicked=lambda: self.test_connection())
        self.test_btn.setToolTip("Ask the server for its models: new ones are added to the list below.")
        self.remove_server_btn = QPushButton("Remove server", clicked=self.remove_server)
        self.anthropic_info = _hint(
            "Claude models through the Anthropic API: the models the app is validated with, and the recommended "
            "way to read papers. Paste your API key below. Prices come from the app's table (checked "
            f"{PRICES_CHECKED}); a model not in it can still be used in a profile, with prices entered there.")
        rv.addWidget(self.anthropic_info)
        self.server_box, sv = _section("Connection")
        sf = self._server_form = _form(sv)
        self.conn_name_edit = QLineEdit()
        sf.addRow("Name:", self.conn_name_edit)
        self.kind_combo = QComboBox()
        for kind, label in local_models.KINDS.items():
            self.kind_combo.addItem(label, kind)
        sf.addRow("Type:", self.kind_combo)
        self.url_edit = QLineEdit()
        self.url_edit.setToolTip("Where the server listens. Ollama: http://localhost:11434; LM Studio: "
                                 "http://localhost:1234; a hosted service: its https address (e.g. "
                                 "https://api.openai.com or https://openrouter.ai/api).")
        sf.addRow("Address:", self.url_edit)
        self.conn_key_edit = QLineEdit(placeholderText="only if the server asks for one (kept in the system keychain)",
                                       echoMode=QLineEdit.EchoMode.Password)
        sf.addRow("API key:", self.conn_key_edit)
        self.timeout_spin = QSpinBox(minimum=30, maximum=7200, singleStep=60, suffix=" s", maximumWidth=140)
        self.timeout_spin.setToolTip("Longest wait for the next part of an answer. A local machine can take several "
                                     "minutes just to read a long paper. A step that gets nothing in time is asked "
                                     "once more, then left out.")
        sf.addRow("Time limit:", self.timeout_spin)
        self.server_parallel_spin = QSpinBox(minimum=1, maximum=64, maximumWidth=140)
        self.server_parallel_spin.setToolTip("How many requests the server answers at once (Ollama: usually 1). "
                                             "The app's steps wait their turn beyond that.")
        sf.addRow("Requests at once:", self.server_parallel_spin)
        self.per_minute_spin = QSpinBox(minimum=0, maximum=10000, maximumWidth=140, suffix=" a minute")
        self.per_minute_spin.setSpecialValueText("No limit")
        self.per_minute_spin.setToolTip("The most requests the app sends this server in a minute: a hosted service's "
                                        "rate limit (free tiers have one). Steps wait their turn; a refusal for the "
                                        "rate limit is waited out and asked again.")
        sf.addRow("Requests a minute:", self.per_minute_spin)
        self.free_box = QCheckBox("This key is on the service's free tier")
        self.free_box.setToolTip("A free-tier key pays nothing for the models its tier covers: they are listed as "
                                 "Free and priced 0; the others as Paid only, at the service's prices. Before a run "
                                 "with a free model the app checks that the key is still on the free tier (a key "
                                 "whose project has billing set up would be charged) and stops if it isn't. "
                                 "Changing this sets the models' prices again from the app's table.")
        sf.addRow("Free tier:", self.free_box)
        self.service_note = _hint()
        sf.addRow("", self.service_note)
        self.key_note = _hint()                    # the Anthropic key's status and where to get one (its page only)
        sv.addWidget(self.key_note)
        self.conn_status = _hint()
        sv.addWidget(self.conn_status)
        rv.addWidget(self.server_box)

        self.models_box, mv = _section("Model selections")
        self.models_table = QTableWidget(0, 7)
        self.models_table.setHorizontalHeaderLabels(["Model", "Context (tokens)", "Images", "Thinking",
                                                     "Input $/M", "Output $/M", "On the GPU"])
        self.models_table.horizontalHeaderItem(1).setToolTip(HELP["context"])
        self.models_table.horizontalHeaderItem(3).setToolTip(HELP["thinking"])
        self.models_table.horizontalHeaderItem(6).setToolTip("The last fit check (Check fit): how much of the model "
                                                             "the server could hold in its graphics memory.")
        self.models_table.verticalHeader().setVisible(False)
        self.models_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.models_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        style_rows(self.models_table)
        self.models_table.setMinimumHeight(300)
        mv.addWidget(self.models_table)
        mrow = QHBoxLayout()
        self.download_btn = QPushButton("Download a model…", clicked=lambda: self.download_model())
        self.download_btn.setToolTip("Ollama downloads it to the server (the app's measured models are offered; any "
                                     "name from ollama.com/library works).")
        self.fit_btn = QPushButton("Check fit", clicked=self.check_fit)
        self.fit_btn.setToolTip("Load the selected model at a few context lengths and keep the longest the server's "
                                "graphics memory holds entirely (a minute or two).")
        self.add_model_btn = QPushButton("Add by name…", clicked=lambda: self.add_model())
        self.remove_model_btn = QPushButton("Remove model", clicked=self.remove_model)
        for b in (self.download_btn, self.fit_btn, self.add_model_btn, self.remove_model_btn):
            mrow.addWidget(b)
        mrow.addStretch(1)
        mv.addLayout(mrow)
        self.server_task = _TaskRow()
        mv.addWidget(self.server_task)
        self.models_note = _hint(HELP["context"] + " Prices: leave '—' on a server on your own computer or "
                                 "network (free); a hosted service's cost shows as unknown without them.")
        mv.addWidget(self.models_note)
        rv.addWidget(self.models_box)
        rv.addStretch(1)
        for wdg in (self.conn_name_edit, self.url_edit):
            wdg.textChanged.connect(self._conn_edited)
        self.conn_key_edit.textChanged.connect(self._key_edited)
        self.kind_combo.currentIndexChanged.connect(self._kind_changed)
        self.timeout_spin.valueChanged.connect(self._conn_edited)
        self.server_parallel_spin.valueChanged.connect(self._conn_edited)
        self.per_minute_spin.valueChanged.connect(self._conn_edited)
        self.free_box.toggled.connect(self._free_toggled)
        return page

    def _conn(self) -> Optional[mp.Connection]:
        return self.store.connection(self._conn_id) if self._conn_id else None

    def _load_connection(self, conn: mp.Connection) -> None:
        self._loading = True
        anthropic = conn.is_anthropic
        for wdg in (self.conn_name_edit, self.kind_combo, self.url_edit, self.timeout_spin,
                    self.server_parallel_spin, self.per_minute_spin):
            self._server_form.setRowVisible(wdg, not anthropic)   # Anthropic's: only its key
        self.title.setText(conn.name)
        self.subtitle.setText("Where the Claude profiles run." if anthropic else
                              f"{local_models.SERVICE_NAMES.get(conn.service) or mp.KINDS.get(conn.kind, conn.kind)} · "
                              + ("on your computer or network (free)" if conn.is_private else "hosted"))
        self.anthropic_info.setVisible(anthropic)
        for wdg in (self.add_model_btn, self.remove_model_btn, self.models_note):
            wdg.setVisible(not anthropic)
        for wdg in (self.download_btn, self.fit_btn):
            wdg.setVisible(conn.kind == "ollama")
        self.conn_status.setText("")
        if anthropic:
            self.conn_key_edit.setText(self.anthropic_key())
            self.conn_key_edit.setEnabled(True)
        else:
            self.conn_name_edit.setText(conn.name)
            self.kind_combo.setCurrentIndex(max(0, self.kind_combo.findData(conn.kind)))
            self.url_edit.setText(conn.url)
            self.conn_key_edit.setText(self._new_keys.get(conn.account, "") or self._stored_key(conn))
            self.conn_key_edit.setEnabled(conn.kind == "openai")
            self.timeout_spin.setValue(int(conn.timeout_sec))
            self.server_parallel_spin.setValue(int(conn.parallel))
            self.per_minute_spin.setValue(int(conn.per_minute or 0))
        self.free_box.setChecked(bool(conn.free))
        self._server_form.setRowVisible(self.free_box, not anthropic and
                                        conn.service in local_models.FREE_TIER_SERVICES)
        self._show_service_note(conn)
        self._fill_models(conn)
        self._loading = False

    def anthropic_key(self) -> str:
        """The Anthropic API key as it stands in this window: typed here, else the one the app holds."""
        account = mp.ANTHROPIC_KEY_ACCOUNT
        if account in self._new_keys:
            return self._new_keys[account]
        if self._anthropic_key is not None:
            return self._anthropic_key
        return self._stored_key(self.store.anthropic())

    def _stored_key(self, conn: mp.Connection) -> str:
        try:
            return self.keys.load_key(conn.account) or ""
        except Exception:
            return ""

    def _fill_models(self, conn: mp.Connection, maxima: Optional[dict] = None, missing=frozenset()) -> None:
        t = self.models_table
        t.setRowCount(0)
        anthropic = conn.is_anthropic
        for c in (3, 6):
            t.setColumnHidden(c, anthropic)
        groups = {}
        for name, spec in conn.models.items():
            if anthropic:
                tiers = PRICES.get(name, [(None, None, None, None, None)])
                group = local_models.price_group(False, tiers[0][1], tiers[0][2])
            else:
                group = local_models.price_group(conn.is_private and not conn.service, spec.price_input,
                                                 spec.price_output)
            groups.setdefault(group, []).append((name, spec))
        rows = []
        for group, mark, label, words in GROUPS:
            if groups.get(group):
                if group == "paid" and conn.free:
                    label, words = "Paid only", "not covered by the free tier: billed at the prices shown"
                rows.append((group, mark, label, words, None))
                rows += [(group, mark, None, None, m) for m in groups[group]]
        for group, mark, label, words, model in rows:
            r = t.rowCount()
            t.insertRow(r)
            if model is None:                          # a group's heading, across the table
                self._group_heading(r, group, mark, label, words, len(groups[group]))
                continue
            name, spec = model
            item = QTableWidgetItem(name)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            item.setIcon(_swatch(themes.MARKS[mark]))         # its group's colour beside the name
            if name in missing:
                item.setToolTip("Not found on the server the last time it was asked.")
                item.setForeground(Qt.GlobalColor.gray)
            t.setItem(r, 0, item)
            if anthropic:
                tiers = PRICES.get(name, [(None, None, None, None, None)])
                for c, text in ((1, "200,000"), (2, "yes"), (4, f"${tiers[0][1]:g}" if tiers[0][1] is not None else "—"),
                                (5, f"${tiers[0][2]:g}" if tiers[0][2] is not None else "—")):
                    cell = QTableWidgetItem(text)
                    cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    t.setItem(r, c, cell)
                continue
            spin = QSpinBox(minimum=2048, maximum=2_097_152, singleStep=8192)
            spin.setGroupSeparatorShown(True)
            spin.setValue(int(spec.context))
            spin.setToolTip(HELP["context"] + (f" The server reports a maximum of {maxima[name]:,}."
                                               if maxima and maxima.get(name) else ""))
            spin.valueChanged.connect(self._conn_edited)
            t.setCellWidget(r, 1, in_cell(spin))
            box = QCheckBox()
            box.setChecked(bool(spec.vision))
            box.setToolTip("Send this model the table and figure images (only for models that read images).")
            box.toggled.connect(self._conn_edited)
            t.setCellWidget(r, 2, in_cell(box))
            think = QComboBox()
            think.addItem("As the model decides", "model")
            if conn.kind == "ollama":
                think.addItem("Off", "off")
            for level in ("low", "medium", "high"):
                think.addItem(f"Reasoning: {level}", level)
            think.setCurrentIndex(max(0, think.findData(getattr(spec, "thinking", "model"))))
            think.setToolTip(HELP["thinking"] if conn.kind == "ollama" else
                             "Reasoning levels are sent as reasoning_effort (servers that don't know it ignore it); "
                             "OpenAI-compatible servers have no standard switch for turning reasoning off.")
            think.currentIndexChanged.connect(self._conn_edited)
            t.setCellWidget(r, 3, in_cell(think))
            for c, value in ((4, spec.price_input), (5, spec.price_output)):
                p = _price_spin()
                if value is not None:
                    p.setValue(float(value))
                p.valueChanged.connect(self._conn_edited)
                t.setCellWidget(r, c, in_cell(p))
            fit = QTableWidgetItem(self._fits.get((conn.id, name), "not checked"))
            fit.setFlags(fit.flags() & ~Qt.ItemFlag.ItemIsEditable)
            fit.setForeground(QBrush(themes.MARKS["muted"]))
            t.setItem(r, 6, fit)
        t.resizeColumnsToContents()
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        if not anthropic:
            t.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Interactive)

    def _group_heading(self, r: int, group: str, mark: str, label: str, words: str, count: int) -> None:
        """A heading row in the Model selections table: the group's name and what it means, on its colour, with
        room above it (between the groups)."""
        t = self.models_table
        item = QTableWidgetItem(f"{label}  ·  {count} model{'s' if count != 1 else ''}  —  {words}")
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)          # not selectable, not editable
        item.setData(GROUP_ROLE, group)
        font = item.font()
        font.setBold(True)
        item.setFont(font)
        item.setBackground(QBrush(themes.MARKS[mark]))
        item.setForeground(QBrush(themes.MARKS["mark_text"]))
        item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom)
        t.setItem(r, 0, item)
        t.setSpan(r, 0, 1, t.columnCount())
        t.setRowHeight(r, t.verticalHeader().defaultSectionSize() + (14 if r else 4))

    def _model_rows(self) -> List[int]:
        """The rows of the Model selections table that hold a model (not a group's heading)."""
        t = self.models_table
        return [r for r in range(t.rowCount()) if t.item(r, 0) is not None and t.item(r, 0).data(GROUP_ROLE) is None]

    def _selected_model(self) -> Optional[str]:
        r = self.models_table.currentRow()
        return self.models_table.item(r, 0).text() if r in self._model_rows() else None

    def _model_cell(self, r: int, c: int, cls):
        holder = self.models_table.cellWidget(r, c)
        return holder.findChild(cls) if holder is not None else None

    def _models_from_table(self) -> Dict[str, mp.ServerModel]:
        out = {}
        conn = self._conn()
        t = self.models_table
        for r in self._model_rows():
            name = t.item(r, 0).text()
            context, vision = self._model_cell(r, 1, QSpinBox), self._model_cell(r, 2, QCheckBox)
            if context is None or vision is None:          # the Anthropic table is read-only text
                return {}
            before = conn.models.get(name) if conn is not None else None
            out[name] = mp.ServerModel(context=context.value(), vision=vision.isChecked(),
                                       price_input=_price_of(self._model_cell(r, 4, QDoubleSpinBox)),
                                       price_output=_price_of(self._model_cell(r, 5, QDoubleSpinBox)),
                                       price_cached=before.price_cached if before is not None else None,
                                       thinking=self._model_cell(r, 3, QComboBox).currentData() or "model")
        return out

    def _commit_connection(self) -> None:
        conn = self._conn()
        if conn is None or conn.is_anthropic or self._loading or self._page != "server":
            return
        conn.name = self.conn_name_edit.text().strip() or conn.name
        conn.kind = self.kind_combo.currentData() or conn.kind
        conn.url = self.url_edit.text().strip()
        conn.timeout_sec = self.timeout_spin.value()
        conn.parallel = self.server_parallel_spin.value()
        conn.per_minute = self.per_minute_spin.value()
        conn.models = self._models_from_table()

    def _show_service_note(self, conn: mp.Connection) -> None:
        """A hosted service's own note (where its key comes from, its limits and terms) under its settings."""
        if conn.is_anthropic:
            key = self.conn_key_edit.text().strip()
            status = ("No key yet." if not key else "Anthropic keys start with <code>sk-ant-</code>: check it was "
                      "pasted whole." if not key.startswith("sk-ant-") else "Key added: Save keeps it.")
            self.key_note.setText(f"{status} Get a key at <a href='https://console.anthropic.com/settings/keys'>"
                                  "console.anthropic.com</a> → API keys. It is sent only to Anthropic, with your "
                                  "requests.")
            self.key_note.setVisible(True)
            self._server_form.setRowVisible(self.service_note, False)
            self.conn_key_edit.setPlaceholderText("sk-ant-… (kept in the system keychain)")
            return
        self.key_note.setVisible(False)
        self._server_form.setRowVisible(self.service_note, True)
        preset = local_models.PRESETS.get(local_models.preset_of(conn.service, conn.free))
        self.service_note.setText(preset["note"] if preset else "")
        self.service_note.setVisible(bool(preset))
        self.conn_key_edit.setPlaceholderText("the service's API key (kept in the system keychain)" if preset else
                                              "only if the server asks for one (kept in the system keychain)")

    def _conn_edited(self, *_a) -> None:
        if self._loading:
            return
        self._commit_connection()
        conn = self._conn()
        if conn is not None:
            self._show_service_note(conn)
        item = self.nav.currentItem()
        if conn is not None and item is not None and not conn.is_anthropic:
            item.setText("   " + conn.name)
            self.title.setText(conn.name)

    def _free_toggled(self, on: bool) -> None:
        """'This key is on the service's free tier': the models priced again for the tier (or at the service's
        prices) and grouped again."""
        conn = self._conn()
        if conn is None or conn.is_anthropic or self._loading:
            return
        self._commit_connection()
        conn.free = bool(on)
        for name, spec in conn.models.items():
            spec.price_input, spec.price_output, spec.price_cached = local_models.tier_prices(conn.service, name, on)
        self._loading = True
        self._fill_models(conn)
        self._loading = False
        self._show_service_note(conn)

    def _key_edited(self, text: str) -> None:
        conn = self._conn()
        if conn is not None and not self._loading:
            self._new_keys[conn.account] = text.strip()
        if conn is not None and conn.is_anthropic:
            self._show_service_note(conn)

    def _kind_changed(self, _i) -> None:
        if self._loading:
            return
        kind = self.kind_combo.currentData()
        if not self.url_edit.text().strip() or self.url_edit.text().strip() in local_models.DEFAULT_URLS.values():
            self.url_edit.setText(local_models.DEFAULT_URLS[kind])
        self.conn_key_edit.setEnabled(kind == "openai")
        self._conn_edited()
        conn = self._conn()
        if conn is not None:
            for wdg in (self.download_btn, self.fit_btn):
                wdg.setVisible(conn.kind == "ollama")

    def add_server(self, kind: str, name: Optional[str] = None, preset: str = "") -> None:
        """A new server; `preset`: a hosted service ready to use (local_models.PRESETS): its address and limits set,
        the key next."""
        self._commit_connection()
        if name is None:
            default = (local_models.PRESETS[preset]["name"] if preset else
                       "Local server" if kind == "ollama" else "Model server")
            name, ok = QInputDialog.getText(self, "Add a server", "Name for this server:", text=default)
            if not ok or not name.strip():
                return
        conn = self.store.add_connection(name.strip(), kind, preset=preset)
        self._fill_nav()
        self.select_server(conn.id)
        if preset:
            self.conn_status.setText("Paste its API key above, then Test connection to list its models; then New "
                                     "profile > On " + conn.name + "… chooses the models for each step.")
            self.conn_key_edit.setFocus()

    def remove_server(self) -> None:
        conn = self._conn()
        if conn is None or conn.is_anthropic:
            return
        gone = self.store.remove_connection(conn.id)
        if gone:
            QMessageBox.information(self, "Server removed", f"Its profiles were removed too: {', '.join(gone)}.")
        if self.chosen_profile and self.store.profile(self.chosen_profile) is None:
            self.chosen_profile = None
        self._conn_id = None
        self._fill_nav()
        self.select_server(mp.ANTHROPIC)

    def add_model(self, name: Optional[str] = None) -> None:
        conn = self._conn()
        if conn is None or conn.is_anthropic:
            return
        self._commit_connection()
        if name is None:
            name, ok = QInputDialog.getText(self, "Add a model", "The model's name as the server knows it:")
            if not ok or not name.strip():
                return
        conn.models.setdefault(name.strip(), mp.ServerModel())
        self._loading = True
        self._fill_models(conn)
        self._loading = False

    def remove_model(self) -> None:
        conn = self._conn()
        name = self._selected_model()
        if conn is None or conn.is_anthropic or name is None:
            return
        self._commit_connection()
        conn.models.pop(name, None)
        self._loading = True
        self._fill_models(conn)
        self._loading = False

    def _server_settings(self, conn: mp.Connection) -> local_models.LocalSettings:
        return local_models.LocalSettings(kind=conn.kind, url=conn.url, timeout_sec=conn.timeout_sec,
                                          parallel=conn.parallel, per_minute=conn.per_minute, name=conn.name,
                                          api_key=self.conn_key_edit.text().strip())

    def test_connection(self, note: str = "") -> bool:
        """Asks the server for its models, off the window's thread; the answer keeps the settings of models already
        listed and adds the new ones. `note`: shown instead of the count when it answers. False: nothing to ask (Claude's
        page)."""
        conn = self._conn()
        if conn is None:
            return False
        if conn.is_anthropic:
            return self._test_anthropic()
        self._commit_connection()
        settings, cid = self._server_settings(conn), conn.id
        self._conn_gen += 1
        gen = self._conn_gen
        self.conn_status.setText(f"Asking {conn.url or 'the server'} for its models…")
        self.test_btn.setEnabled(False)

        def job(_progress, _cancel):
            try:
                return gen, cid, local_models.list_models(settings), "", note
            except Exception as e:                     # shown, never raised: the window stays usable
                return gen, cid, None, str(e), note
        self._background(job, self._connection_tested)
        return True

    def _test_anthropic(self) -> bool:
        """Asks Anthropic for its model list with the key (free): accepted or not, off the window's thread."""
        key = self.conn_key_edit.text().strip()
        if not key:
            self.conn_status.setText("Paste the API key first.")
            return False
        self._conn_gen += 1
        gen = self._conn_gen
        self.conn_status.setText("Asking Anthropic whether the key works…")
        self.test_btn.setEnabled(False)

        def job(_progress, _cancel):
            from parameter_extractor.api_client import anthropic_client
            try:
                found = [m.id for m in anthropic_client(key, max_retries=1).models.list(limit=100)]
                return gen, found, ""
            except Exception as e:                     # shown, never raised
                return gen, None, str(e) or type(e).__name__
        self._background(job, self._anthropic_tested)
        return True

    def _anthropic_tested(self, result) -> None:
        gen, found, error = result
        if gen != self._conn_gen:
            return
        self.test_btn.setEnabled(True)
        conn = self._conn()
        if self._page != "server" or conn is None or not conn.is_anthropic:
            return
        if found is None:
            words = ("The key was refused: check it was pasted whole." if "401" in error or "authentication" in
                     error.lower() else f"Couldn't reach Anthropic: {error}")
            self.conn_status.setText(words)
            return
        self.conn_status.setText(f"Key accepted: {len(found)} Claude model(s) available. Save keeps it.")

    def _connection_tested(self, result) -> None:
        gen, cid, found, error, note = result
        if gen != self._conn_gen:                      # asked again since: that answer counts
            return
        self.test_btn.setEnabled(True)
        conn = self.store.connection(cid)
        if conn is None:
            return
        shown = self._page == "server" and self._conn_id == cid
        if found is None:
            if shown:
                self.conn_status.setText(error)
            return
        for m in found:
            if m["name"] not in conn.models:
                if conn.is_private and not conn.service:     # what fits in the GPU memory: entered by hand
                    context = min(local_models.DEFAULT_CONTEXT, m["max_context"] or local_models.DEFAULT_CONTEXT)
                else:                                # a hosted service: its model's own context
                    context = m["max_context"] or local_models.DEFAULT_CONTEXT
                a = model_setup.advice(m["name"])
                prices = (local_models.tier_prices(conn.service, m["name"], True) if conn.free else
                          (m.get("price_input"), m.get("price_output"), m.get("price_cached")))
                conn.models[m["name"]] = mp.ServerModel(context=context, vision=bool(m["vision"]),
                                                        price_input=prices[0], price_output=prices[1],
                                                        price_cached=prices[2], thinking=a.thinking if a else "model")
        made = self.store.suggested_profile(conn)
        if made is not None:
            self.chosen_profile = made.id                # the main window chooses it after Save
            note = (f"Connected: {len(found)} model(s). A profile '{made.label}' was made with "
                    f"{made.roles['*']} for every step: choose it as the Model in the main window's 'AI model "
                    f"selection'.")
        if not shown:
            return
        names = {m["name"] for m in found}
        self._loading = True
        self._fill_models(conn, maxima={m["name"]: m["max_context"] for m in found},
                          missing={n for n in conn.models if n not in names})
        self._loading = False
        if made is not None:                           # the sidebar lists the new profile; this page stays
            self._fill_nav()
        self.conn_status.setText(note or (f"Connected: {len(found)} model(s) on the server." if found else
                                          "Connected, but the server has no models yet: Download a model… below."))

    def download_model(self, name: Optional[str] = None) -> None:
        conn = self._conn()
        if conn is None or conn.kind != "ollama" or self.server_task.busy:
            return
        self._commit_connection()
        if name is None:
            choices = [a.name for a in model_setup.ADVICE]
            name, ok = QInputDialog.getItem(self, "Download a model", "The model (any name from ollama.com/library):",
                                            choices, 0, True)
            if not ok or not name.strip():
                return
        name, url = name.strip(), conn.url
        self.conn_status.setText("")
        self.server_task.start(
            _Task(lambda progress, cancel: model_setup.pull(url, name, lambda d, t, s: progress(d, t, s), cancel),
                  self),
            lambda _r: self.test_connection(note=f"{name} is downloaded. Check fit finds the context that fits."),
            lambda message: self.conn_status.setText(message))

    def check_fit(self) -> None:
        conn = self._conn()
        name = self._selected_model()
        if conn is None or conn.kind != "ollama" or self.server_task.busy:
            return
        if name is None:
            self.conn_status.setText("Select a model in the list first.")
            return
        self._commit_connection()
        url, cid = conn.url, conn.id

        def done(fit) -> None:
            self._fits[(cid, name)] = fit.describe()
            c = self.store.connection(cid)
            if c is not None and fit.context and name in c.models:
                c.models[name].context = fit.context
            if self._conn_id == cid:
                self._loading = True
                self._fill_models(c)
                self._loading = False
            self.conn_status.setText(f"{name} {fit.describe()}" + (": its context is set to that." if fit.context
                                                                   else "."))
        self.server_task.start(
            _Task(lambda progress, cancel: model_setup.check_fit(url, name, on_progress=lambda s: progress(0, 0, s),
                                                                 cancel=cancel), self),
            done, lambda message: self.conn_status.setText(message))

    # ==== saving =====================================================================================================
    def _busy(self) -> bool:
        return self.setup_task.busy or self.server_task.busy

    def reject(self) -> None:
        if self._busy():
            for row in (self.setup_task, self.server_task):
                row._stop()
        super().reject()

    def save(self) -> None:
        self._commit_profile()
        self._commit_connection()
        self.store.save()
        for account, key in self._new_keys.items():
            try:
                if key:
                    self.keys.save_key(key, account)
                else:
                    self.keys.delete_key(account)
            except Exception:
                pass                                   # the keychain fails soft (key_store)
        self.saved = True
        self.accept()

    def done(self, result: int) -> None:
        if self.page_tour is not None:
            self.page_tour.close(finished=False)
        for row in (self.setup_task, self.server_task):
            if row.task is not None:
                row.task.cancel.set()
                row.task.wait(3000)
        for task in self._checks:              # a check still waiting on an address: it ends on its own, unheard
            try:
                task.done.disconnect()
            except (RuntimeError, TypeError):
                pass
        self._checks = []
        super().done(result)
