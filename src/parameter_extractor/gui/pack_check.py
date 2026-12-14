"""Data Packs > Check a data pack on past runs… (pack_check.py; the user, 2026-12-02): after changing a data pack, its
effect on the user's own runs -- each rebuilt from its saved answers with the pack as it is now (free; nothing is
written into the runs). Two reports: what changed against each saved dataset (and the user's corrections the app now
finds, or no longer finds), and planted step mistakes per column -- repaired, flagged or silent.

The runs are listed from the results folder (newest first; one data pack at a time, its latest few ticked); other
folders can be added. The check runs in the background, with progress and Stop."""
from __future__ import annotations

import html
import threading
import time
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QHBoxLayout, QHeaderView, QLabel, QPushButton, QSpinBox, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from parameter_extractor import pack_check
from parameter_extractor.gui import themes
from parameter_extractor.gui.widgets import fit_to_screen, style_rows

TICK, NAME, PACK, MADE, REVIEWED = range(5)
TICKED_AT_START = 5                     # the selected pack's latest runs ticked when the window opens
OUTCOME_WORDS = {"repaired": "Repaired", "flagged": "Flagged", "silent": "Not noticed", "failed": "Couldn't rebuild"}


def _note(text: str) -> QLabel:
    label = QLabel(text, wordWrap=True)
    label.setStyleSheet("color: palette(placeholder-text);")
    return label


def _item(text, tip: str = "") -> QTableWidgetItem:
    item = QTableWidgetItem(str(text))
    item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
    if tip:
        item.setToolTip(tip)
    return item


class _Signals(QObject):
    progress = Signal(str)
    done = Signal(object)


class PackCheckWindow(QDialog):
    def __init__(self, results: Path, pack_id: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Check a data pack on past runs")
        fit_to_screen(self, 1100, 780)
        self.results = Path(results)
        self.report: Optional[pack_check.Report] = None
        self._cancel: Optional[threading.Event] = None
        self._signals = _Signals()
        self._signals.progress.connect(self._show_progress)
        self._signals.done.connect(self._finished)
        from parameter_extractor import packs
        self.labels = {pid: p.label for pid, p in packs.available().items()}

        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 12)
        v.setSpacing(8)
        title = QLabel("<span style='font-size: 15pt'><b>Check a data pack on past runs</b></span>")
        v.addWidget(title)
        v.addWidget(_note("Each run is rebuilt from its saved answers with the data pack as it is now -- free, no "
                          "requests, and the runs themselves aren't changed. A change to what a step asks (a column's "
                          "description, a rule) needs new runs to judge: its saved answers are reused here."))

        pick = QHBoxLayout()
        pick.addWidget(QLabel("Runs made with"))
        self.pack_filter = QComboBox()
        self.pack_filter.addItem("every data pack", "")
        self.runs = pack_check.list_runs(self.results)
        for pid in dict.fromkeys(r.pack for r in self.runs if r.pack):
            self.pack_filter.addItem(self.labels.get(pid, pid), pid)
        pick.addWidget(self.pack_filter)
        pick.addStretch(1)
        self.add_btn = QPushButton("Add a folder…", clicked=self._add_folder)
        self.add_btn.setToolTip("A run's or queue's folder outside the results folder")
        pick.addWidget(self.add_btn)
        v.addLayout(pick)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["", "Paper or queue", "Data pack", "Made", "Your corrections"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(NAME, QHeaderView.ResizeMode.Stretch)
        for c in (TICK, PACK, MADE, REVIEWED):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        style_rows(self.table)
        v.addWidget(self.table)

        opts = QHBoxLayout()
        self.plant_box = QCheckBox("Also plant step mistakes", checked=True)
        self.plant_box.setToolTip("The mistakes steps really make, one at a time: a column's or compound's values left "
                                  "out or given once for the whole paper, a compound named as another, a figure's y "
                                  "axis read wrong or two of its series swapped -- does the data pack repair, flag or "
                                  "miss it?")
        opts.addWidget(self.plant_box)
        opts.addWidget(QLabel("in up to"))
        self.limit = QSpinBox(minimum=1, maximum=50, value=8)
        opts.addWidget(self.limit)
        opts.addWidget(QLabel("columns, compounds and figure panels each, a run"))
        opts.addStretch(1)
        self.status = QLabel()
        self.status.setStyleSheet("color: palette(placeholder-text);")
        # a long progress line ('... named as another compound in one set') must not widen the window
        from PySide6.QtWidgets import QSizePolicy
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        opts.addWidget(self.status)
        from parameter_extractor.gui.run_progress import ProgressBar
        self.progress = ProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setMaximumWidth(140)
        self.progress.setVisible(False)
        opts.addWidget(self.progress)
        self.stop_btn = QPushButton("Stop", clicked=self.stop)
        self.stop_btn.setVisible(False)
        opts.addWidget(self.stop_btn)
        self.check_btn = QPushButton("Check", clicked=self.start)
        self.check_btn.setDefault(True)
        opts.addWidget(self.check_btn)
        v.addLayout(opts)

        self.summary = QLabel(wordWrap=True)
        v.addWidget(self.summary)
        self.tabs = QTabWidget()
        self.changes = self._results_table(["Paper", "Row", "Column", "Before", "Now", "Your value", "What"])
        self.changes.setToolTip("Double-click a value to see it now, in the rebuilt run, with its table or figure; "
                                "right-click to see it in your saved run instead")
        self.changes.cellDoubleClicked.connect(lambda r, _c: self.open_value(r))
        self.changes.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.changes.customContextMenuRequested.connect(self._changes_menu)
        self._change_rows: list = []                  # (ChangeCheck, Change) of each row of the changes table
        self.planted = self._results_table(["Paper", "Step or figure", "Where", "Mistake planted", "Result",
                                            "Details"])
        self.notes = QLabel(wordWrap=True)
        self.notes.setTextFormat(Qt.TextFormat.RichText)
        changes_page = QWidget()
        cv = QVBoxLayout(changes_page)
        cv.setContentsMargins(0, 6, 0, 0)
        cv.addWidget(self.notes)
        cv.addWidget(self.changes, 1)
        self.tabs.addTab(changes_page, "What changed")
        self.tabs.addTab(self.planted, "Planted mistakes")
        v.addWidget(self.tabs, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

        self.pack_filter.currentIndexChanged.connect(lambda _i: self._fill_runs())
        i = self.pack_filter.findData(pack_id)
        self.pack_filter.setCurrentIndex(i if i >= 0 else 0)
        self._fill_runs()
        self._show_report(None)

    # ---- the runs ----------------------------------------------------------------------------------------------------
    def _results_table(self, headers: List[str]) -> QTableWidget:
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.horizontalHeader().setSectionResizeMode(len(headers) - 1, QHeaderView.ResizeMode.Stretch)
        style_rows(t)
        return t

    @staticmethod
    def _fit_columns(t: QTableWidget, caps) -> None:
        """Columns sized to their contents but no wider than their cap (they wrap); the last one takes the rest."""
        t.resizeColumnsToContents()
        for c, cap in enumerate(caps):
            t.setColumnWidth(c, min(t.columnWidth(c), cap))
        t.horizontalHeader().setSectionResizeMode(t.columnCount() - 1, QHeaderView.ResizeMode.Stretch)
        t.resizeRowsToContents()

    def _fill_runs(self) -> None:
        pid = self.pack_filter.currentData() or ""
        shown = [r for r in self.runs if not pid or r.pack == pid]
        t = self.table
        t.setRowCount(0)
        for i, r in enumerate(shown):
            t.insertRow(i)
            tick = QTableWidgetItem()
            tick.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            tick.setCheckState(Qt.CheckState.Checked if (pid and i < TICKED_AT_START) else Qt.CheckState.Unchecked)
            tick.setData(Qt.ItemDataRole.UserRole, str(r.folder))
            t.setItem(i, TICK, tick)
            t.setItem(i, NAME, _item(r.name + (f"  ({r.papers} papers)" if r.queue else ""), str(r.folder)))
            t.setItem(i, PACK, _item(self.labels.get(r.pack, r.pack or "?")))
            t.setItem(i, MADE, _item(time.strftime("%Y-%m-%d %H:%M", time.localtime(r.made))))
            t.setItem(i, REVIEWED, _item(r.corrections or ""))
        if not shown:
            self.status.setText(f"No runs in {self.results}" if not self.runs else "No runs made with this data pack")
        # as tall as its runs, up to six (it scrolls beyond): the reports get the room
        row = max(t.sizeHintForRow(0) if t.rowCount() else 0, self.fontMetrics().height() + 14)
        t.setFixedHeight(t.horizontalHeader().sizeHint().height() + row * max(2, min(6, t.rowCount()))
                         + 2 * t.frameWidth() + 4)

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "A run's or queue's folder", str(self.results))
        if folder:
            self.add_folder(Path(folder))

    def add_folder(self, folder: Path) -> None:
        found = [r for r in pack_check.list_runs(folder.parent) if r.folder == folder]
        info = found[0] if found else pack_check.RunInfo(folder, folder.name, "", folder.stat().st_mtime)
        self.runs.insert(0, info)
        self.pack_filter.setCurrentIndex(0)
        self._fill_runs()
        self.table.item(0, TICK).setCheckState(Qt.CheckState.Checked)

    def ticked(self) -> List[Path]:
        return [Path(self.table.item(i, TICK).data(Qt.ItemDataRole.UserRole)) for i in range(self.table.rowCount())
                if self.table.item(i, TICK).checkState() == Qt.CheckState.Checked]

    # ---- the check -----------------------------------------------------------------------------------------------------
    def start(self) -> None:
        folders = self.ticked()
        if not folders:
            self.status.setText("Tick the runs to check")
            return
        if self.report is not None:
            self.report.close()                       # the last check's rebuilt runs
        self._cancel = threading.Event()
        self._busy(True)
        plant, limit, cancel = self.plant_box.isChecked(), self.limit.value(), self._cancel

        def work():
            try:
                result = pack_check.check_runs(folders, plant=plant, limit=limit, cancel=cancel,
                                               progress=self._signals.progress.emit, keep=True)
            except BaseException as e:            # shown in the window
                result = e
            self._signals.done.emit(result)
        threading.Thread(target=work, daemon=True, name="pack-check").start()

    def stop(self) -> None:
        if self._cancel is not None:
            self._cancel.set()
            self.status.setText("Stopping after the current rebuild…")

    def _busy(self, on: bool) -> None:
        for w in (self.check_btn, self.table, self.pack_filter, self.add_btn, self.plant_box, self.limit):
            w.setEnabled(not on)
        self.progress.setVisible(on)
        self.stop_btn.setVisible(on)

    def _show_progress(self, message: str) -> None:
        self.status.setText(message if len(message) <= 70 else message[:67] + "…")
        self.status.setToolTip(message)

    def _finished(self, result) -> None:
        stopped = self._cancel is not None and self._cancel.is_set()
        self._cancel = None
        self._busy(False)
        if isinstance(result, BaseException):
            self.status.setText(f"The check stopped: {result}")
            return
        self.status.setText("Stopped -- the runs checked so far are shown" if stopped else "Done")
        if not self.isVisible():                     # closed while it ran: nothing will open its rebuilt runs
            result.close()
            return
        self._show_report(result)

    def done_running(self) -> bool:
        return self._cancel is None

    # ---- the reports ---------------------------------------------------------------------------------------------------
    def _show_report(self, report: Optional[pack_check.Report]) -> None:
        self.report = report
        if report is None:
            self.summary.setText("")
            self.notes.setText("")
            self.changes.setRowCount(0)
            self.planted.setRowCount(0)
            return
        changed = sum(len(c.changed) for c in report.changes)
        fixed = sum(len(c.fixed) for c in report.changes)
        lost = sum(len(c.lost) for c in report.changes)
        counts = {k: sum(p.outcome == k for p in report.planted) for k in OUTCOME_WORDS}
        self.summary.setText(
            f"<b>{len(report.changes)}</b> run(s) checked · <b>{changed}</b> value(s) changed · your corrections: "
            f"<b>{fixed}</b> now found by the app, <b>{lost}</b> no longer"
            + (" · planted mistakes: " + ", ".join(f"<b>{n}</b> {OUTCOME_WORDS[k].lower()}" for k, n in counts.items()
                                                    if n) if report.planted else ""))
        notes = []
        for c in report.changes:
            if c.error:
                notes.append(f"<b>{html.escape(c.paper)}</b> couldn't be rebuilt: {html.escape(c.error)}")
            elif c.request_changed:
                notes.append(f"<b>{html.escape(c.paper)}</b>: asked differently now, so not checked here "
                             f"(needs new runs): {html.escape(', '.join(c.request_changed))}")
        if report.nothing_to_plant:
            notes.append("No mistakes planted in " + html.escape(", ".join(report.nothing_to_plant)) + ": no "
                         "column or compound has different values on different rows, and no figure was digitized.")
        self.notes.setText("<br>".join(notes))
        self.notes.setVisible(bool(notes))

        self._change_rows = [(c, ch) for c in report.changes
                             for items in (c.fixed, c.lost, c.changed) for ch in items]
        rows = [(c.paper, ch, what) for c in report.changes
                for what, items in (("Your correction now found", c.fixed), ("Your correction no longer found", c.lost),
                                    ("Changed", c.changed)) for ch in items]
        t = self.changes
        t.setRowCount(len(rows))
        for i, (paper, ch, what) in enumerate(rows):
            for col, text in enumerate((paper, ch.full_id, ch.column, ch.before or "(empty)", ch.after or "(empty)",
                                        ch.corrected, what)):
                t.setItem(i, col, _item(text))
            if what != "Changed":
                good = what.endswith("now found")
                cell = t.item(i, 6)
                cell.setForeground(QBrush(themes.MARKS["note" if good else "error"]))
        self._fit_columns(t, (180, 110, 280, 200, 200, 140))

        t = self.planted
        t.setRowCount(len(report.planted))
        colour = {"silent": "error", "flagged": "warning", "failed": "error"}
        for i, p in enumerate(report.planted):
            for col, text in enumerate((p.paper, p.step, p.column, pack_check.KINDS.get(p.kind, p.kind),
                                        OUTCOME_WORDS.get(p.outcome, p.outcome), p.detail)):
                t.setItem(i, col, _item(text, p.detail if col == 5 else ""))
            if p.outcome in colour:
                t.item(i, 4).setForeground(QBrush(themes.MARKS[colour[p.outcome]]))
        self._fit_columns(t, (150, 180, 300, 230, 130))
        if not rows and report.planted:
            self.tabs.setCurrentIndex(1)

    # ---- a changed value, in the Flagged values view ------------------------------------------------------------------
    def _changes_menu(self, pos) -> None:
        from PySide6.QtWidgets import QMenu
        row = self.changes.rowAt(pos.y())
        if row < 0:
            return
        menu = QMenu(self)
        menu.addAction("See it now (the rebuilt run)", lambda: self.open_value(row))
        menu.addAction("See it in your saved run", lambda: self.open_value(row, saved=True))
        menu.exec(self.changes.viewport().mapToGlobal(pos))

    def open_value(self, row: int, saved: bool = False):
        """The Flagged values view at this changed value: in the rebuilt run (read-only: it is a scratch copy), or in
        the saved run (corrections there are kept, as when it is opened from the main window). Returns the window
        (shown modal over this one; None when the run can't be opened)."""
        from parameter_extractor import run_folder
        from parameter_extractor.gui.flagged_values import FlaggedValuesWindow
        if not 0 <= row < len(self._change_rows):
            return None
        check, change = self._change_rows[row]
        folder = check.run if saved else check.rebuilt
        if not folder or not Path(folder).is_dir():
            self.status.setText("That rebuild is gone -- check again to open it")
            return None
        try:
            result = run_folder.load_result(Path(folder))
        except Exception as e:                       # noqa: BLE001 -- shown, never in the way
            self.status.setText(f"Couldn't open {Path(folder).name}: {e}")
            return None
        note = ("Your saved run: the value as it was" if saved else
                f"The rebuilt run (a check's scratch copy: nothing here is kept). {change.column} of row "
                f"{change.full_id} was {change.before or 'empty'} and is now {change.after or 'empty'}.")
        window = FlaggedValuesWindow(result, parent=self, focus=(change.full_id, change.column), read_only=not saved,
                                     note=note)
        self._open_window = window
        if getattr(self, "_open_modal", True):
            window.exec()
        return window

    def reject(self) -> None:
        self.stop()
        if self.report is not None:
            self.report.close()
        super().reject()
