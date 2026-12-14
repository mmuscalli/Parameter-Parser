"""Data Packs > Grow a data pack from a run…, and the link after a queue (pack_growth.py; the user, 2026-11-29): the
quantities a run or queue found without a column, one line each -- how many papers and rows, examples, the column --
with two ticks: write it into this dataset (remembered; the rebuild writes the values, free) and add it to the data
pack (later runs ask for it; the user's own packs only).

review(main, folder) -> True when something was remembered (the caller offers the rebuild).
"""
from __future__ import annotations

import html
from pathlib import Path
from typing import List

from parameter_extractor.gui.widgets import mute  # noqa: E402
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QHeaderView, QLabel,
                               QMessageBox, QTableWidget, QTableWidgetItem, QVBoxLayout)

from parameter_extractor import pack_growth
from parameter_extractor.gui.widgets import fit_to_screen, style_rows

WRITE, ADD, NAME, COLUMN, PAPERS, ROWS, EXAMPLES = range(7)


def _note(text: str) -> QLabel:
    label = QLabel(text, wordWrap=True)
    mute(label)
    return label


def _tick(on: bool, enabled: bool = True, tip: str = "") -> QTableWidgetItem:
    item = QTableWidgetItem()
    flags = Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable
    item.setFlags(flags | Qt.ItemFlag.ItemIsEnabled if enabled else flags)
    item.setCheckState(Qt.CheckState.Checked if on and enabled else Qt.CheckState.Unchecked)
    if tip:
        item.setToolTip(tip)
    return item


class GrowDialog(QDialog):
    def __init__(self, folder: Path, found: List[pack_growth.FoundQuantity], pack, parent=None):
        super().__init__(parent)
        from parameter_extractor.pack_sharing import is_users_pack
        self.found, self.pack = found, pack
        self.editable = pack is not None and is_users_pack(pack.id)
        self.setWindowTitle("Grow the data pack")
        fit_to_screen(self, 1180, 760)
        v = QVBoxLayout(self)
        several = sum(len(q.papers) >= pack_growth.MIN_PAPERS for q in found)
        v.addWidget(QLabel(f"<b>{html.escape(Path(folder).name)}</b> found <b>{len(found)}</b> quantit"
                           f"{'y' if len(found) == 1 else 'ies'} that <b>{html.escape(pack.label if pack else '?')}</b> "
                           f"has no column for ({several} in {pack_growth.MIN_PAPERS} or more papers). Their values "
                           f"were kept with their quotes; nothing was written.", wordWrap=True))
        v.addWidget(_note(
            "<b>Write into this dataset</b>: remembered for this data pack, as accepting it in a review would be; the "
            "rebuild that follows writes the values (no requests, no cost), and later runs write them too. "
            "<b>Add to the data pack</b>: a column of the pack's step that found it (or its closest), or a compound "
            "of the chemistry step, so later runs ask for it -- "
            + ("for your own data packs." if self.editable else "not for the app's own data packs (copy it first: "
                                                                "Data Packs > Copy a data pack).")
            + " The column names can be edited. Each name is a line of its own, also when several share a column."))
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Write", "Add to pack", "Quantity", "Column", "Papers", "Rows",
                                              "Examples"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        head = self.table.horizontalHeader()
        for c, w in ((WRITE, 60), (ADD, 95), (NAME, 230), (COLUMN, 260), (PAPERS, 60), (ROWS, 55)):
            self.table.setColumnWidth(c, w)
        head.setSectionResizeMode(EXAMPLES, QHeaderView.ResizeMode.Stretch)
        style_rows(self.table)
        folder_of = pack.folder if pack is not None else None
        for q in found:
            r = self.table.rowCount()
            self.table.insertRow(r)
            common = len(q.papers) >= pack_growth.MIN_PAPERS
            there = folder_of is not None and pack_growth.in_pack(q, folder_of)
            addable = self.editable and pack_growth.can_add(q) and not there
            self.table.setItem(r, WRITE, _tick(common))
            why = ("the pack has this column already: writing it is enough" if there else
                   "an analysis setting: the analysis module's vocabulary keeps it" if q.column.startswith("analysis_")
                   else "a figure's axis column: this dataset only" if q.kind == "figure_axis" else
                   "" if self.editable else "the app's own data packs can't be changed")
            self.table.setItem(r, ADD, _tick(common and addable, addable, why))
            name = QTableWidgetItem(q.name)
            name.setToolTip(f"{q.kind}: {q.alias_name}\nfound by: {q.origin}"
                            + (f"\nAlso proposed for this column, each on its own line: {'; '.join(q.same_column)}. "
                               f"Tick only the ones that are the same quantity." if q.same_column else ""))
            column = QTableWidgetItem(q.column)
            column.setToolTip("Edit the name if you like (the app's formats: <role>_<compound>_<phase>_<measure> for "
                              "compounds, a unit suffix for numbers).")
            quotes = [v.get("quote", "") for v in q.values if v.get("quote")][:3]
            examples = QTableWidgetItem("; ".join(q.examples()))
            examples.setToolTip("\n\n".join(f"“{x}”" for x in quotes))
            papers = QTableWidgetItem(str(len(q.papers)))
            papers.setToolTip(", ".join(q.papers))
            for c, item in ((NAME, name), (COLUMN, column), (PAPERS, papers), (ROWS, QTableWidgetItem(str(q.rows))),
                            (EXAMPLES, examples)):
                if c != COLUMN:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(r, c, item)
        self.table.itemChanged.connect(self._ticked)
        v.addWidget(self.table, 1)
        self.singles_box = QCheckBox("Show the quantities found in one paper only")
        self.singles_box.toggled.connect(self._filter)
        v.addWidget(self.singles_box)
        self._filter(False)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.apply_btn = buttons.addButton("Apply", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    def _filter(self, singles: bool) -> None:
        for r, q in enumerate(self.found):
            # a column several papers report under different names: each name is shown, unticked
            self.table.setRowHidden(r, not singles and max(len(q.papers), q.column_papers) < pack_growth.MIN_PAPERS)

    def _ticked(self, item: QTableWidgetItem) -> None:
        """Adding to the pack writes into this dataset too (the run's values are in the new column)."""
        if item.column() == ADD and item.checkState() == Qt.CheckState.Checked:
            write = self.table.item(item.row(), WRITE)
            if write.checkState() != Qt.CheckState.Checked:
                write.setCheckState(Qt.CheckState.Checked)

    def chosen(self) -> tuple:
        """(to write, to add): the ticked quantities with their (edited) columns."""
        write, add = [], []
        for r, q in enumerate(self.found):
            q.column = self.table.item(r, COLUMN).text().strip() or q.column
            if self.table.item(r, ADD).checkState() == Qt.CheckState.Checked:
                add.append(q)
                write.append(q)
            elif self.table.item(r, WRITE).checkState() == Qt.CheckState.Checked:
                write.append(q)
        return write, add


def review(main, folder: Path) -> bool:
    from parameter_extractor import packs
    title = "Grow the data pack"
    folder = Path(folder)
    pack_id = pack_growth.pack_of(folder)
    pack = packs.available().get(pack_id)
    if pack is None:
        QMessageBox.information(main, title, f"{folder.name} doesn't say which data pack it was run with, or that "
                                             f"data pack isn't here any more.")
        return False
    found = pack_growth.found_without_column(folder, main.registry_path, pack_id)
    if not found:
        QMessageBox.information(main, title, f"{folder.name}: every value it found has a column (or was decided "
                                             f"in a review).")
        return False
    dialog = GrowDialog(folder, found, pack, main)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return False
    write, add = dialog.chosen()
    if not write:
        return False
    lines, problems = [], []
    if add:
        named = {id(q): q.column for q in add}
        try:
            pubchem = None
            if getattr(main, "pubchem_box", None) is not None and main.pubchem_box.isChecked():
                from parameter_extractor.pubchem import PubChem
                from parameter_extractor.registry import default_pubchem_cache_path
                pubchem = PubChem(default_pubchem_cache_path())
            done, problems = pack_growth.add_to_pack(add, pack.folder, pubchem=pubchem)
            lines.append(f"Added to '{pack.label}': {len(done)} change(s).")
            final = {named[id(q)]: q.column for q in add}      # a name only written follows its column's final name
            for q in write:
                q.column = final.get(q.column, q.column)
        except Exception as e:                       # the pack stays as it was; writing still goes ahead
            QMessageBox.warning(main, title, f"The data pack couldn't be changed ({type(e).__name__}: {e}).")
    pack_growth.remember(write, pack.id, main.registry_path)
    lines.insert(0, f"{len(write)} quantit{'y' if len(write) == 1 else 'ies'} remembered for '{pack.label}'.")
    errors = [p for p in problems if getattr(p, "level", "") == "error"]
    if errors:
        lines.append("The data pack's check found problems (Data Packs > Check data pack…):\n"
                     + "\n".join(f"- {p}" for p in errors[:6]))
    QMessageBox.information(main, title, "\n\n".join(lines))
    return True
