"""File > Open a results folder… (earlier runs listed like the data pack check's -- name, data pack,
created; grouped by data pack, newest first within each; and a button for a folder elsewhere, as before).

The runs and queues of the results folder (pack_check.list_runs), one group a data pack (groups ordered by their newest
run); a queue's papers under it. Choosing records the folder (and, for a queue's paper, which one) and closes; the main
window opens it (the window-chain rule: tests/test_window_chains.py)."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Dict, List, Optional

from parameter_extractor.gui.widgets import mute  # noqa: E402
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from parameter_extractor import pack_check
from parameter_extractor.gui.widgets import fit_to_screen

NAME, PACK, CREATED = range(3)
FOLDER_ROLE = Qt.ItemDataRole.UserRole        # a run's or queue's folder (str); a queue's paper: (queue, paper name)


def _when(t: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


class OpenResultsDialog(QDialog):
    def __init__(self, results: Path, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Open a results folder")
        fit_to_screen(self, 900, 640)
        self.results = Path(results)
        self.chosen: Optional[Path] = None           # what to open (a run, or a queue)
        self.pick: Optional[str] = None              # a queue's paper (its folder's name)
        from parameter_extractor import packs
        self.labels = {pid: p.label for pid, p in packs.available().items()}

        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 12)
        v.setSpacing(8)
        v.addWidget(QLabel("<span style='font-size: 15pt'><b>Open a results folder</b></span>"))
        where = QLabel(f"Runs and queues in {self.results} -- grouped by data pack, newest first. A queue opens "
                       f"whole (its Whole run tab, every paper's results); its papers are under it.", wordWrap=True)
        mute(where)
        v.addWidget(where)
        self.filter = QLineEdit(placeholderText="Filter by paper, folder name or data pack")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)
        v.addWidget(self.filter)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Name", "Data pack", "Created"])
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        h = self.tree.header()
        h.setSectionResizeMode(NAME, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(PACK, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(CREATED, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemDoubleClicked.connect(lambda item, _c: self._open(item))
        self.tree.currentItemChanged.connect(lambda item, _p: self._selection(item))
        v.addWidget(self.tree, 1)
        self.empty = QLabel(wordWrap=True)
        mute(self.empty)
        v.addWidget(self.empty)

        row = QHBoxLayout()
        self.other_btn = QPushButton("Choose another folder…", clicked=self.choose_other)
        self.other_btn.setToolTip("A run's or queue's folder somewhere else")
        row.addWidget(self.other_btn)
        row.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Open | QDialogButtonBox.StandardButton.Cancel)
        self.open_btn = buttons.button(QDialogButtonBox.StandardButton.Open)
        buttons.accepted.connect(lambda: self._open(self.tree.currentItem()))
        buttons.rejected.connect(self.reject)
        row.addWidget(buttons)
        v.addLayout(row)
        self._fill()

    # ---- the list ------------------------------------------------------------------------------------------------------
    def _fill(self) -> None:
        runs = pack_check.list_runs(self.results)
        groups: Dict[str, List[pack_check.RunInfo]] = {}
        for r in runs:                               # newest first already
            groups.setdefault(r.pack or "", []).append(r)
        self.tree.clear()
        for pid, members in sorted(groups.items(), key=lambda kv: -kv[1][0].made):
            label = self.labels.get(pid, f"{pid} (not installed)" if pid else "Unknown data pack")
            top = QTreeWidgetItem([f"{label}  ({len(members)})", "", ""])
            font = top.font(NAME)
            font.setBold(True)
            top.setFont(NAME, font)
            top.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.tree.addTopLevelItem(top)
            for r in members:
                name = r.name + (f"  ({r.papers} papers)" if r.queue else "")
                item = QTreeWidgetItem([name, label, _when(r.made)])
                item.setData(NAME, FOLDER_ROLE, str(r.folder))
                item.setToolTip(NAME, str(r.folder))
                top.addChild(item)
                if r.queue:
                    from parameter_extractor import run_folder
                    papers = run_folder.runs_in(r.folder)        # as the main window opens a queue's paper: by name
                    item.setText(NAME, f"{r.name}  ({len(papers)} papers)")
                    for paper in papers:
                        child = QTreeWidgetItem([pack_check._paper(paper), label, _when(pack_check.created(paper))])
                        child.setData(NAME, FOLDER_ROLE, (str(r.folder), paper.name))
                        child.setToolTip(NAME, str(paper))
                        item.addChild(child)
            top.setExpanded(True)
        self.empty.setText("" if runs else f"No runs in {self.results}. Choose another folder to open one from "
                                           f"elsewhere.")
        self.empty.setVisible(not runs)
        self._selection(None)

    def _apply_filter(self, text: str) -> None:
        text = text.strip().lower()
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            shown = 0
            for j in range(top.childCount()):
                item = top.child(j)
                papers = [item.child(k).text(NAME).lower() for k in range(item.childCount())]
                hit = not text or text in item.text(NAME).lower() or text in item.text(PACK).lower() \
                    or text in Path(item.toolTip(NAME)).name.lower() or any(text in p for p in papers)
                item.setHidden(not hit)
                shown += hit
            top.setHidden(shown == 0)

    def _selection(self, item) -> None:
        self.open_btn.setEnabled(item is not None and item.data(NAME, FOLDER_ROLE) is not None)

    # ---- choosing ------------------------------------------------------------------------------------------------------
    def _open(self, item) -> None:
        data = item.data(NAME, FOLDER_ROLE) if item is not None else None
        if data is None:
            return
        if isinstance(data, (tuple, list)):          # a queue's paper
            self.chosen, self.pick = Path(data[0]), data[1]
        else:
            self.chosen, self.pick = Path(data), None
        self.accept()

    def choose_other(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Open a results folder", str(self.results))
        if folder:
            self.chosen, self.pick = Path(folder), None
            self.accept()

    def select(self, folder: Path, paper: str = "") -> bool:
        """Select a run (or a queue's paper) in the list -- tests."""
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for j in range(top.childCount()):
                item = top.child(j)
                if item.data(NAME, FOLDER_ROLE) == str(folder) and not paper:
                    self.tree.setCurrentItem(item)
                    return True
                for k in range(item.childCount()):
                    if item.child(k).data(NAME, FOLDER_ROLE) == (str(folder), paper):
                        self.tree.setCurrentItem(item.child(k))
                        return True
        return False
