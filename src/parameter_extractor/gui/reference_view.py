"""
The results' Reference data comparisons tab: where the run's values and a reference dataset's (the NASA Exoplanet
Archive for exoplanets; reference_data.py) don't agree, by type -- differs, found but not in the reference, in the
reference but not found, minor differences -- each type in its own faint colour, each found value beside the
model's quote for it. Identical comparisons on several
rows are one line (Group identical comparisons); Export… writes every comparison, a line each, as a CSV.
Shown only for runs compared with a reference.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from parameter_extractor import reference_data as ref
from parameter_extractor.gui import themes
from parameter_extractor.gui.widgets import SpacedRows, mute, style_own

# each type's colour (themes.MARKS): a swatch on its heading and a faint tint behind it
TYPE_MARK = {ref.DIFFERS: "archive_diff", ref.NOT_IN_REFERENCE: "ref_not_in", ref.NOT_EXTRACTED: "ref_not_found",
             ref.MINOR: "muted"}
TINT_ALPHA = 46
COLUMNS = ["Parameter", "Found in the paper", "Reference value", "Difference", "Quote / evidence", "Rows", "Note"]
EVIDENCE, ROWS, NOTE = 4, 5, 6
WIDTHS = (170, 120, 120, 120, 320, 90)          # the note takes the rest


def _swatch(colour: QColor) -> QIcon:
    pix = QPixmap(12, 12)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(colour)
    p.drawRoundedRect(1, 1, 10, 10, 3, 3)
    p.end()
    return QIcon(pix)


def _difference(found, reference) -> str:
    diff, rel = ref.difference(found, reference)
    if diff is None:
        return ""
    return f"{diff:+.4g}" + (f" ({rel:+.3g} %)" if rel is not None else "")


class _WrappedRows(SpacedRows):
    """SpacedRows whose quote and note cells wrap onto several lines, measured at their column's width."""

    def __init__(self, tree, gap: int = 4):
        super().__init__(tree, gap=gap)
        self.tree = tree

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if index.column() in (EVIDENCE, NOTE):
            option.features |= option.ViewItemFeature.WrapText

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        if index.column() not in (EVIDENCE, NOTE):
            return size
        text = index.data() or ""
        width = max(40, self.tree.columnWidth(index.column()) - 12)
        if index.column() == NOTE:                     # the last column stretches to the view's edge
            width = max(width, self.tree.viewport().width() - self.tree.header().sectionPosition(NOTE) - 12)
        rect = option.fontMetrics.boundingRect(QRect(0, 0, width, 100000), int(Qt.TextFlag.TextWordWrap), text)
        return QSize(size.width(), max(size.height(), rect.height() + 2 * self.gap + 4))


class ReferenceView(QWidget):
    """The comparisons of one run (`show_comparison`); `toPlainText` for tests."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.comparison: Optional[ref.Comparison] = None
        self.paper = ""
        self.pack_id = ""
        self.run_dir: Optional[Path] = None
        self.evidence: dict = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.setSpacing(6)
        self.heading = QLabel("Reference data comparisons")
        style_own(self.heading, "font-size: 17px; font-weight: 700; padding: 2px 6px;")
        layout.addWidget(self.heading)
        self.summary = QLabel(wordWrap=True)
        style_own(self.summary, "padding: 0 6px;")
        layout.addWidget(self.summary)

        row = QHBoxLayout()
        row.setContentsMargins(4, 0, 4, 0)
        self.group_box = QCheckBox("Group identical comparisons", checked=True)
        self.group_box.setToolTip("The same parameter with the same values on several rows as one line (the Rows "
                                  "column says which). Untick to see a line per row.")
        self.group_box.toggled.connect(lambda _on: self._fill())
        row.addWidget(self.group_box)
        row.addStretch(1)
        self.saved_label = QLabel()
        mute(self.saved_label)
        row.addWidget(self.saved_label)
        self.export_btn = QPushButton("Export comparisons as CSV…", clicked=self.export)
        self.export_btn.setToolTip("Every comparison in this tab, a line each, with the parameter, the value found, the "
                                   "reference's value, their difference and the model's quote for the value.")
        row.addWidget(self.export_btn)
        layout.addLayout(row)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(COLUMNS)
        self.tree.setItemDelegate(_WrappedRows(self.tree, gap=4))
        self.tree.setUniformRowHeights(False)
        self.tree.setIndentation(18)
        self.tree.setSortingEnabled(False)
        self.tree.setAlternatingRowColors(False)
        self.tree.setWordWrap(True)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideNone)                 # quotes and notes read whole, on several lines if need be
        head = self.tree.header()
        head.setStretchLastSection(True)
        head.sectionResized.connect(lambda *_: self.tree.scheduleDelayedItemsLayout())   # wrapped rows re-measured
        for i in range(len(COLUMNS) - 1):
            head.setSectionResizeMode(i, QHeaderView.ResizeMode.Interactive)
        for c, width in enumerate(WIDTHS):          # before any rows: wrapped rows are measured at these widths
            self.tree.setColumnWidth(c, width)
        layout.addWidget(self.tree, 1)

    # ---- filling ----------------------------------------------------------------------------------------------

    def show_comparison(self, comp: Optional[ref.Comparison], paper: str = "", pack_id: str = "",
                        run_dir=None, evidence=None) -> None:
        """`evidence`: {(full_id, column): where the value came from} (`reference_data.evidence_of` the run's rows)."""
        self.comparison, self.paper, self.pack_id = comp, paper, pack_id
        self.evidence = evidence or {}
        self.run_dir = Path(run_dir) if run_dir else None
        self.saved_label.setText("")
        self._fill()

    def _fill(self) -> None:
        self.tree.clear()
        comp = self.comparison
        if comp is None:
            self.summary.setText("")
            self.export_btn.setEnabled(False)
            return
        source = comp.source or "the reference"
        self.heading.setText(f"Compared with the {source}")
        counts = comp.counts()
        compared = [r for r in comp.records if r.status == "compared"]
        absent = [r for r in comp.records if r.status != "compared"]
        matched = sum(r.matches for r in compared)
        parts = [f"{len(comp.records)} rows compared" + (f" with its '{comp.reference}' records" if comp.reference
                                                          else ""),
                 f"{matched} values match"]
        if absent:
            parts.append(f"{len(absent)} rows it doesn't have")
        self.summary.setText(" · ".join(parts) + ".")
        self.export_btn.setEnabled(bool(comp.items))
        if not comp.items:
            QTreeWidgetItem(self.tree, ["Every value compared matches the reference."])
            return
        bold = QFont(self.tree.font())
        bold.setBold(True)
        for kind in ref.TYPES:
            items = comp.of_type(kind)
            if not items:
                continue
            colour = QColor(themes.MARKS[TYPE_MARK[kind]])
            groups = ref.grouped(items) if self.group_box.isChecked() else \
                [ref.Group(i.type, i.column, i.found, i.reference, i.note, [i]) for i in items]
            # differences on rows the reference didn't take (another fit of the same planet) after the others
            groups.sort(key=lambda g: "differences expected" in g.note)
            top = QTreeWidgetItem(self.tree, [f"{ref.type_label(kind, 'the ' + source)}  ({len(items)})"])
            top.setFont(0, bold)
            top.setIcon(0, _swatch(colour))
            top.setFirstColumnSpanned(True)
            top.setData(0, Qt.ItemDataRole.UserRole, kind)
            tint = QColor(colour)
            tint.setAlpha(TINT_ALPHA)
            for c in range(len(COLUMNS)):
                top.setBackground(c, QBrush(tint))
            top.setToolTip(0, _TYPE_TIPS[kind].format(source=source))
            for g in groups:
                rows = g.rows
                shown_rows = rows[0] if len(rows) == 1 else f"{len(rows)} rows: {rows[0]}, …"
                quote, quote_tip = self._evidence(g)
                child = QTreeWidgetItem(top, [
                    g.column, "" if g.found is None else ref._shown(g.found).strip("'"),
                    "" if g.reference is None else ref._shown(g.reference).strip("'"),
                    _difference(g.found, g.reference) if kind in (ref.DIFFERS, ref.MINOR) else "",
                    quote, shown_rows, g.note])
                child.setIcon(0, _swatch(colour))
                child.setToolTip(EVIDENCE, quote_tip)
                child.setToolTip(ROWS, "\n".join(rows))
                child.setToolTip(NOTE, g.note)
                try:
                    from parameter_extractor import column_labels
                    child.setToolTip(0, f"{g.column}\n{column_labels.readable(g.column, self.pack_id)}")
                except Exception:              # noqa: BLE001 -- the words are a convenience
                    pass
                for c in (1, 2, 3):
                    child.setTextAlignment(c, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            top.setExpanded(kind != ref.MINOR)        # minor differences: the paper's values kept, folded
        self.tree.doItemsLayout()                   # row heights for the wrapped quotes and notes

    def _evidence(self, group) -> tuple:
        """(the quote shown, its hover text) for a line: the model's quote for the found value (none for values not
        found); rows quoted differently show the first and say how many others there are."""
        if group.found is None:
            return "", ""
        quotes, tips = [], []
        for item in group.items:
            text = ref.evidence_text(self.evidence.get((item.full_id, item.column)))
            if text and text not in quotes:
                quotes.append(text)
            if text:
                tips.append(f"{item.row_label}: {text}" if len(group.items) > 1 else text)
        if not quotes:
            return "", ""
        shown = quotes[0] + (f"  (+{len(quotes) - 1} other quote{'s' if len(quotes) > 2 else ''})"
                             if len(quotes) > 1 else "")
        return shown, "\n".join(tips[:40]) + ("\n…" if len(tips) > 40 else "")

    # ---- export -----------------------------------------------------------------------------------------------

    def default_path(self) -> Path:
        from parameter_extractor.file_names import short_name
        name = f"{short_name(self.paper) if self.paper else 'run'}_reference_comparisons.csv"
        return (self.run_dir or Path.home()) / name

    def export(self) -> Optional[Path]:
        if self.comparison is None:
            return None
        path, _ = QFileDialog.getSaveFileName(self, "Export the comparisons", str(self.default_path()),
                                              "CSV files (*.csv)")
        if not path:
            return None
        if not path.lower().endswith(".csv"):
            path += ".csv"
        lines = ref.write_csv(self.comparison, path, paper=self.paper, pack_id=self.pack_id, evidence=self.evidence)
        self.saved_label.setText(f"{lines} comparisons saved to {Path(path).name}")
        return Path(path)

    def discrepancies(self) -> int:
        """Comparisons that disagree (minor differences not counted): the tab's count."""
        if self.comparison is None:
            return 0
        return sum(1 for i in self.comparison.items if i.type != ref.MINOR)

    def toPlainText(self) -> str:
        out = [self.heading.text(), self.summary.text()]
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            out.append(top.text(0))
            for j in range(top.childCount()):
                ch = top.child(j)
                out.append("  " + " | ".join(ch.text(c) for c in range(len(COLUMNS))))
        return "\n".join(out)


_TYPE_TIPS = {
    ref.DIFFERS: "Values found in the paper that differ from the {source}'s by more than the paper's rounding.",
    ref.NOT_IN_REFERENCE: "Values found in the paper that the {source} doesn't have for that row (or rows the "
                          "{source} doesn't have at all).",
    ref.NOT_EXTRACTED: "Values the {source} has for a row that the run didn't find in the paper.",
    ref.MINOR: "Small differences where the paper's value is kept: uncertainties within 20 %, names worded "
               "differently.",
}
