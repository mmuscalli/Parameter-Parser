"""
Settings: what is set once, one page each in a sidebar, as the Models window does it. Accounts (the Anthropic API
key, the NASA ADS token, Zotero: each its own page, with what belongs to that account) and the app's own settings (where
results are saved, online lookups, notifications and updates; the developer handoff in developer builds). Which
models answer is the Models window's (gui/models_window.py). Opened from the menu (Settings…, Cmd+,) or the main
window's Settings button. Walkthroughs: gui/settings_tours.py.

The widgets live as long as the main window (which reads them at run time and keeps its old attribute names:
key_edit, out_edit, pubchem_box ...); closing the dialog only hides it.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QBrush, QFont
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QRadioButton, QScrollArea,
                               QStackedWidget, QVBoxLayout, QWidget)

from parameter_extractor.gui import themes
from parameter_extractor.gui.widgets import fit_to_screen, mute

ADS_HELP = ("Optional. Only needed to look papers up by journal ADS bibcode (e.g. 2023PASJ...75.1030T); "
            "arXiv IDs and DOIs work without it. Free: ui.adsabs.harvard.edu → Account → Settings → API Token.")
PAGE_ROLE = Qt.ItemDataRole.UserRole + 1

# page id -> (sidebar name, title, one line under the title)
PAGES: Dict[str, Tuple[str, str, str]] = {
    "anthropic": ("Anthropic", "Anthropic", "The API key Claude's requests are sent with."),
    "ads": ("NASA ADS", "NASA ADS", "Looks papers up by their ADS bibcode. Optional."),
    "zotero": ("Zotero", "Zotero", "Papers from your Zotero library, and tags there after a run. Optional."),
    "results": ("Results", "Results", "Where runs are saved."),
    "lookups": ("Online lookups", "Online lookups", "Checks that ask a public database."),
    "app": ("Notifications and updates", "Notifications and updates", "What the app tells you, and when."),
    "developer": ("Developer", "Developer", "Developer builds only."),
}
GROUPS: List[Tuple[str, List[str]]] = [("Accounts", ["anthropic", "ads", "zotero"]),
                                       ("This app", ["results", "lookups", "app", "developer"])]


def _row(*widgets) -> QWidget:
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(8)
    for i, widget in enumerate(widgets):
        h.addWidget(widget, stretch=1 if i == 0 else 0)
    return w


def _secret(placeholder: str):
    edit = QLineEdit(placeholderText=placeholder, echoMode=QLineEdit.EchoMode.Password)
    show = QCheckBox("Show")
    show.toggled.connect(lambda on: edit.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
    return edit, show


def _hint(text: str = "") -> QLabel:
    label = QLabel(text, wordWrap=True)
    mute(label)
    label.setOpenExternalLinks(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
    return label


def _page() -> Tuple[QWidget, QVBoxLayout]:
    page = QWidget()
    v = QVBoxLayout(page)
    v.setContentsMargins(0, 4, 8, 0)
    v.setSpacing(14)
    return page, v


def _form(layout: QVBoxLayout) -> QFormLayout:
    form = QFormLayout()
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setHorizontalSpacing(12)
    form.setVerticalSpacing(10)
    layout.addLayout(form)
    return form


def _option(layout: QVBoxLayout, box: QCheckBox, note: str) -> None:
    """A switch with a short muted line under it, indented to the switch's text."""
    block = QVBoxLayout()
    block.setSpacing(2)
    block.addWidget(box)
    line = _hint(note)
    line.setContentsMargins(box.style().pixelMetric(box.style().PixelMetric.PM_IndicatorWidth) + 6, 0, 0, 0)
    block.addWidget(line)
    layout.addLayout(block)


class SettingsDialog(QDialog):
    # emitted when the dialog is closed: the main window saves the settings then (keys to the keychain
    # too), not only when a run starts -- the ADS token was otherwise lost if no extraction followed
    closed = Signal()
    _zotero_checked = Signal(int, str, str)     # (test number, line to show, the user ID found): from a thread

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        fit_to_screen(self, 880, 520)
        self.page_tour = None
        self._page = ""
        self._pages: Dict[str, int] = {}

        from parameter_extractor import dev_features
        self._developer = dev_features.enabled()

        outer = QVBoxLayout(self)
        body = QHBoxLayout()
        body.setSpacing(18)
        outer.addLayout(body, 1)
        body.addLayout(self._sidebar())
        right = QVBoxLayout()
        right.setSpacing(4)
        self.title = QLabel()
        font = self.title.font()
        font.setPointSizeF(font.pointSizeF() * 1.35)
        font.setBold(True)
        self.title.setFont(font)
        right.addWidget(self.title)
        self.subtitle = _hint()
        right.addWidget(self.subtitle)
        right.addSpacing(10)
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        body.addLayout(right, 1)

        self.handoff_box, self.handoff_edit, self.handoff_btn = None, None, None
        builders = {"anthropic": self._anthropic_page, "ads": self._ads_page, "zotero": self._zotero_page,
                    "results": self._results_page,
                    "lookups": self._lookups_page, "app": self._app_page, "developer": self._developer_page}
        for heading, ids in GROUPS:
            ids = [i for i in ids if i != "developer" or self._developer]
            self._group(heading)
            for pid in ids:
                scroll = QScrollArea(widgetResizable=True)
                scroll.setFrameShape(QScrollArea.Shape.NoFrame)
                scroll.setWidget(builders[pid]())
                self._pages[pid] = self.stack.addWidget(scroll)
                self._entry(pid)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.hide)
        buttons.accepted.connect(self.hide)
        outer.addWidget(buttons)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.show_page("anthropic")

    # ---- the sidebar ---------------------------------------------------------------------------------------------
    def _sidebar(self) -> QVBoxLayout:
        side = QVBoxLayout()
        self.nav = QListWidget()
        self.nav.setObjectName("settingsPages")
        self.nav.setFixedWidth(210)
        self.nav.setFrameShape(QFrame.Shape.NoFrame)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.setStyleSheet("QListWidget#settingsPages { background: palette(window); outline: 0; }"
                               "QListWidget#settingsPages::item { padding: 5px 10px; border-radius: 5px; }"
                               "QListWidget#settingsPages::item:selected { background: palette(highlight); "
                               "color: palette(highlighted-text); }"
                               "QListWidget#settingsPages::item:hover:!selected { "
                               "background: palette(alternate-base); }")
        self.nav.currentItemChanged.connect(self._nav_picked)
        side.addWidget(self.nav, 1)
        self.page_tour_btn = QPushButton("Walkthrough of this page", clicked=self.start_page_tour)
        self.page_tour_btn.setFixedWidth(self.nav.width())
        self.page_tour_btn.setToolTip("A short guided walk through this page: what each part is for.")
        self.page_tour_btn.setAutoDefault(False)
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

    def _entry(self, pid: str) -> None:
        item = QListWidgetItem("   " + PAGES[pid][0])
        item.setData(PAGE_ROLE, pid)
        item.setSizeHint(QSize(0, 30))
        self.nav.addItem(item)

    def _nav_picked(self, item, _previous=None) -> None:
        if item is None or item.data(PAGE_ROLE) is None:
            return
        pid = item.data(PAGE_ROLE)
        if self.page_tour is not None and pid != self._page:
            self.page_tour.close(finished=False)           # a walkthrough is of one page
        self._page = pid
        self.stack.setCurrentIndex(self._pages[pid])
        self.title.setText(PAGES[pid][1])
        self.subtitle.setText(PAGES[pid][2])

    def page_ids(self) -> List[str]:
        return list(self._pages)

    def page(self) -> str:
        return self._page

    def show_page(self, pid: str) -> None:
        for r in range(self.nav.count()):
            if self.nav.item(r).data(PAGE_ROLE) == pid:
                self.nav.setCurrentRow(r)
                return

    def start_page_tour(self) -> None:
        from parameter_extractor.gui import settings_tours
        from parameter_extractor.gui.tour import GuidedTour
        if self.page_tour is not None:
            return

        def ended(_finished):
            self.page_tour = None
            self.page_tour_btn.setEnabled(True)
        self.page_tour = GuidedTour(self, settings_tours.page_steps(self, self._page), persistent=False,
                                    on_end=ended, skip_label="End walkthrough")
        self.page_tour_btn.setEnabled(False)
        self.page_tour.start()

    # ---- the pages -------------------------------------------------------------------------------------------------
    def _anthropic_page(self) -> QWidget:
        page, v = _page()
        form = _form(v)
        self.key_edit, self.show_key_box = _secret("sk-ant-…")
        form.addRow("API key", _row(self.key_edit, self.show_key_box))
        self.remember_key_box = QCheckBox("Remember on this computer (system keychain)")
        form.addRow("", self.remember_key_box)
        self.key_status = _hint()
        form.addRow("", self.key_status)
        self.key_edit.textChanged.connect(self._key_status)
        self._key_status()
        v.addWidget(_hint("Get a key at <a href='https://console.anthropic.com/settings/keys'>console.anthropic.com"
                          "</a> → API keys. It is sent only to Anthropic, with your requests."))
        v.addWidget(_hint("Which Claude model answers each step: <b>Models</b> menu. A local model needs no key."))
        v.addStretch(1)
        return page

    def _key_status(self) -> None:
        key = self.key_edit.text().strip()
        if not key:
            self.key_status.setText("No key yet.")
        elif not key.startswith("sk-ant-"):
            self.key_status.setText("Anthropic keys start with <code>sk-ant-</code>: check it was pasted whole.")
        else:
            self.key_status.setText("Key added.")

    def _ads_page(self) -> QWidget:
        page, v = _page()
        form = _form(v)
        self.ads_edit, self.show_ads_box = _secret("optional")
        self.ads_edit.setToolTip(ADS_HELP)
        form.addRow("API token", _row(self.ads_edit, self.show_ads_box))
        self.remember_ads_box = QCheckBox("Remember on this computer (system keychain)")
        form.addRow("", self.remember_ads_box)
        v.addWidget(_hint("Needed only for journal bibcodes such as <code>2023PASJ...75.1030T</code>. "
                          "arXiv IDs and DOIs work without it."))
        v.addWidget(_hint("Free: <a href='https://ui.adsabs.harvard.edu/user/settings/token'>ui.adsabs.harvard.edu"
                          "</a> → Account → Settings → API Token."))
        v.addStretch(1)
        return page

    def _zotero_page(self) -> QWidget:
        from parameter_extractor import zotero
        page, v = _page()
        self.zotero_local_radio = QRadioButton("Zotero on this computer")
        self.zotero_web_radio = QRadioButton("My library on zotero.org")
        self.zotero_local_radio.setChecked(True)
        group = QButtonGroup(page)
        for b in (self.zotero_local_radio, self.zotero_web_radio):
            group.addButton(b)
        self.zotero_local_note = _hint("Zotero 7 or later, open. Once, in Zotero: Settings › Advanced › tick "
                                       "<b>Allow other applications on this computer to communicate with "
                                       "Zotero</b>. No key; PDFs read from Zotero's folder.")
        self.zotero_mode_box = QWidget()
        mv = QVBoxLayout(self.zotero_mode_box)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.setSpacing(6)
        mv.addWidget(self.zotero_local_radio)
        mv.addWidget(self.zotero_local_note)
        mv.addSpacing(6)
        mv.addWidget(self.zotero_web_radio)
        v.addWidget(self.zotero_mode_box)
        self.zotero_web_box = QWidget()
        wv = QVBoxLayout(self.zotero_web_box)
        wv.setContentsMargins(0, 0, 0, 0)
        wv.setSpacing(10)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)
        wv.addLayout(form)
        self.zotero_key_edit, self.show_zotero_box = _secret("from zotero.org › Settings › Security")
        form.addRow("API key", _row(self.zotero_key_edit, self.show_zotero_box))
        self.remember_zotero_box = QCheckBox("Remember on this computer (system keychain)")
        form.addRow("", self.remember_zotero_box)
        self.zotero_user_edit = QLineEdit(placeholderText="filled in by Test the connection")
        form.addRow("User ID", self.zotero_user_edit)
        wv.addWidget(_hint("<a href='https://www.zotero.org/settings/keys/new'>Make a key</a> with <i>Allow library "
                           "access</i> (and write access, to tag papers), the same for groups. PDFs are downloaded "
                           "once and kept."))
        v.addWidget(self.zotero_web_box)
        self.zotero_test_btn = QPushButton("Test the connection", clicked=self.test_zotero)
        self.zotero_test_btn.setAutoDefault(False)
        self.zotero_status = _hint()
        v.addWidget(_row(self.zotero_status, self.zotero_test_btn))
        self.zotero_tags_box = QWidget()
        tv = QVBoxLayout(self.zotero_tags_box)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.setSpacing(8)
        self.zotero_tag_box = QCheckBox("After a run, tag its papers in Zotero")
        self.zotero_tag_box.setToolTip("Only papers added with From Zotero…. Their other tags are kept.")
        _option(tv, self.zotero_tag_box, f"<i>{zotero.TAG_DONE}</i> or <i>{zotero.TAG_FAILED}</i>; other tags "
                                         f"kept. Zotero 10 on this computer asks first (<b>Always Allow</b>: not "
                                         f"again; undone in its Settings › Advanced).")
        self.zotero_pack_tag_box = QCheckBox("Also tag them with the data pack's name")
        _option(tv, self.zotero_pack_tag_box, "e.g. <i>" + zotero.PACK_TAG.format("Prebiotic chemistry") + "</i>")
        self.zotero_tag_box.toggled.connect(self.zotero_pack_tag_box.setEnabled)
        self.zotero_pack_tag_box.setEnabled(False)
        self.zotero_attach_box = QCheckBox("After a run, attach each paper's data to it")
        self.zotero_attach_box.setToolTip("A CSV in the paper's Zotero entry. A run of one paper: its whole dataset; "
                                          "a run of several: each paper's own rows, without the columns it has "
                                          "no value in. A file of the same name is replaced.")
        _option(tv, self.zotero_attach_box, "e.g. <i>" + zotero.data_file_name("eder1994", "Prebiotic chemistry")
                + "</i>. On this computer it needs <b>Always Allow</b>; zotero.org files count toward your "
                  "storage.")
        v.addWidget(self.zotero_tags_box)
        v.addStretch(1)
        self._zotero_test = 0
        self._zotero_checked.connect(self._on_zotero_checked)
        self.zotero_web_radio.toggled.connect(self._zotero_mode)
        self._zotero_mode()
        return page

    def _zotero_mode(self) -> None:
        self.zotero_web_box.setEnabled(self.zotero_web_radio.isChecked())
        self.zotero_status.setText("")

    def zotero_connection(self):
        from parameter_extractor import zotero
        if self.zotero_web_radio.isChecked():
            return zotero.Connection("web", api_key=self.zotero_key_edit.text().strip(),
                                     user_id=self.zotero_user_edit.text().strip())
        return zotero.Connection("local")

    def test_zotero(self) -> None:
        import threading
        from parameter_extractor import zotero
        self._zotero_test += 1
        n, conn = self._zotero_test, self.zotero_connection()
        self.zotero_status.setText("Asking Zotero…")
        self.zotero_test_btn.setEnabled(False)

        def work():
            try:
                line, found = zotero.check(conn)
                self._zotero_checked.emit(n, line, found.user_id)
            except zotero.ZoteroError as e:
                self._zotero_checked.emit(n, str(e), "")
            except Exception as e:             # noqa: BLE001 -- shown on the page, never a crash
                self._zotero_checked.emit(n, f"{type(e).__name__}: {e}", "")
        threading.Thread(target=work, daemon=True).start()

    def _on_zotero_checked(self, n: int, line: str, user_id: str) -> None:
        if n != self._zotero_test:
            return
        self.zotero_test_btn.setEnabled(True)
        self.zotero_status.setText(line)
        if user_id and self.zotero_web_radio.isChecked():
            self.zotero_user_edit.setText(user_id)

    def _results_page(self) -> QWidget:
        page, v = _page()
        form = _form(v)
        self.out_edit = QLineEdit()
        self.out_btn = QPushButton("Choose…", clicked=self._choose_output_dir)
        form.addRow("Save results to", _row(self.out_edit, self.out_btn))
        v.addWidget(_hint("Each run gets its own folder here: the dataset (CSV), the model's answers and the "
                          "checks. File › Open a results folder… reads them back."))
        v.addStretch(1)
        return page

    def _lookups_page(self) -> QWidget:
        page, v = _page()
        self.pubchem_box = QCheckBox("Use online lookups")
        self.pubchem_box.setToolTip("PubChem: recognises different names for the same compound (e.g. 2'-CMP and "
                                    "cytidine 2'-monophosphate). Exoplanet Archive: compares exoplanet values with "
                                    "the archive's parameter set for the same paper. Only species or planet names "
                                    "are sent; results are kept on this computer.")
        _option(v, self.pubchem_box, "Also in the Settings menu, as a switch.")
        for name, text in (("PubChem", "Recognises other names for the same compound (2'-CMP and cytidine "
                                       "2'-monophosphate)."),
                           ("NASA Exoplanet Archive", "Compares exoplanet values with the archive's for the same "
                                                      "paper, and fills empty catalogue columns.")):
            block = QVBoxLayout()
            block.setSpacing(2)
            block.addWidget(QLabel(f"<b>{name}</b>"))
            block.addWidget(_hint(text))
            v.addLayout(block)
        v.addWidget(_hint("Only compound or planet names are sent; answers are kept on this computer."))
        v.addStretch(1)
        return page

    def _app_page(self) -> QWidget:
        page, v = _page()
        # the Dock icon bounces and a notification says how it went (gui/notify.py)
        self.notify_box = QCheckBox("Tell me when a run ends while the app is in the background")
        self.notify_box.setChecked(True)
        self.notify_box.setToolTip("For runs of 45 seconds or more: the Dock icon bounces and a notification says "
                                   "how the run went -- also when a run waits for your review of figures or new "
                                   "variables. Nothing while the window is in front.")
        _option(v, self.notify_box, "Runs of 45 s or more, and runs waiting for your review.")
        # a newer version (updates.py, gui/update_check.py)
        self.update_box = QCheckBox("Check for a new version when the app opens")
        self.update_box.setChecked(True)
        self.update_box.setToolTip("Asks GitHub for the app's latest release; nothing about you or your papers is "
                                   "sent. A newer version shows a line at the top of the window with its download. "
                                   "Help > Check for updates… asks at any time.")
        _option(v, self.update_box, "At most once a day. Nothing about you or your papers is sent.")
        v.addStretch(1)
        return page

    def _developer_page(self) -> QWidget:
        page, v = _page()
        self.handoff_box = QCheckBox("Answer the model steps in Claude Code instead of the API (handoff)")
        self.handoff_box.setToolTip(
            "Each model request is written to the folder below; answer them in a Claude Code session "
            "(see README.md there) and run the paper again, round by round. No API key or charge. "
            "Developer builds only.")
        _option(v, self.handoff_box, "No API key or charge; answer the requests, then run the paper again.")
        form = _form(v)
        self.handoff_edit = QLineEdit()
        self.handoff_btn = QPushButton("Choose…", clicked=self._choose_handoff_dir)
        form.addRow("Handoff folder", _row(self.handoff_edit, self.handoff_btn))
        v.addStretch(1)
        return page

    # ---- actions ---------------------------------------------------------------------------------------------------
    def _choose_output_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Save results to", self.out_edit.text())
        if path:
            self.out_edit.setText(path)

    def _choose_handoff_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Handoff folder", self.handoff_edit.text())
        if path:
            self.handoff_edit.setText(path)

    def handoff_dir(self):
        """The developer handoff folder when that mode is on, else None."""
        from pathlib import Path
        if self.handoff_box is not None and self.handoff_box.isChecked() and self.handoff_edit.text().strip():
            return Path(self.handoff_edit.text().strip()).expanduser()
        return None

    def hideEvent(self, event) -> None:
        if self.page_tour is not None:
            self.page_tour.close(finished=False)
        super().hideEvent(event)
        self.closed.emit()

    def lock(self, locked: bool) -> None:
        """Read-only while a run uses these settings."""
        for w in (self.key_edit, self.remember_key_box, self.ads_edit, self.remember_ads_box, self.out_edit,
                  self.zotero_mode_box, self.zotero_web_box, self.zotero_tags_box,
                  self.out_btn, self.pubchem_box, self.handoff_box, self.handoff_edit, self.handoff_btn):
            if w is None:
                continue
            w.setEnabled(not locked)


def page_widget(d: SettingsDialog, pid: Optional[str] = None) -> QWidget:
    """The page shown (or `pid`'s), for walkthroughs and tests."""
    return d.stack.widget(d._pages[pid or d.page()])
