"""
"Review new variables": shown before the CSV is written whenever the paper
reports variables that have no column yet (or a searched-for parameter wasn't
found). Nothing here goes into the dataset unless the user adds it:

  - Don't add (default)  -- values stay out of the CSV (kept in new_variables.json)
  - New column           -- values go into a new column (name editable),
                            added after the template's columns
  - Existing column      -- values go into a column that already exists (the
                            name is treated as a synonym of it from now on)

"Data type" restricts what the column holds (value_types.py: number, whole number, text, yes / no):
values are converted to it ('triplicate' -> 3) and one that can't be blocks building the dataset until it's
edited or the type changed. Built-in columns show their own type; a new column's type is remembered.

With "Remember" ticked, the choice is saved to the local registry and the
variable is recognised automatically on later papers. Individual values can
be edited first (e.g. "300 rpm" -> 300). PaperDataTemplate itself is never
modified.

Variables are listed under their category (variable_categories.py: the pack's own, e.g. Chemical
Species, then Metadata / Experimental Methodology, then figure columns and assumed values), each
with a header line saying what belongs there and in what format; a value that doesn't follow its
category's format is marked with ⚠. Methods taking `row` mean the variable's index in `groups`;
the table has the header lines in between (`_table_row`, `_group_at`).

A compound found both in a table (or the text) and on a figure axis is ONE line (new_variables
`_merge_figure_axes_into_compounds`), named with both sources; every value has an Include box, and such a line
has one switch per source above its values (e.g. leave out Fig. 3's readings). Unticked values stay out of the CSV
(kept as left out in new_variables.json).

Suggestions the dataset already holds (`duplicate_of`: the rows' material, new_variables.mark_duplicates; values a
step already wrote, mark_repeated_values) are listed last, under a header of their own, muted, suggested "Don't add"
(so they don't mix with the viable suggestions at a glance). A line's Column list starts with its
similar existing columns, a separator, then every column; choosing "Existing column" picks the first of them.
"""
from __future__ import annotations
import re
from typing import List

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QCompleter, QDialog, QHBoxLayout,
                               QHeaderView, QLabel, QMessageBox, QPushButton, QSplitter, QStyledItemDelegate,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from parameter_extractor.gui import themes

from parameter_extractor.gui.widgets import fit_to_screen, mute, style_own  # noqa: E402

from parameter_extractor.ingestion.new_variables import VariableDecision, VariableGroup, stored_value
from parameter_extractor.names import closest_names, vocabulary
from parameter_extractor.registry import VariableRegistry
from parameter_extractor.value_types import TYPES, column_type
from parameter_extractor.variable_categories import by_id

ACTIONS = [("ignore", "Don't add"), ("new_column", "New column"), ("existing_column", "Existing column")]
KIND_LABELS = {"species": "Species", "parameter": "Experimental parameter", "figure_axis": "Figure axis",
               "assumed_value": "ASSUMED value (not stated in the paper)"}
COLS = ["Variable", "Values", "Example", "Similar existing", "Add as", "Column", "Data type", "Remember"]
NAME_COL, COUNT_COL, EXAMPLE_COL, SIMILAR_COL, ACTION_COL, COLUMN_COL, DTYPE_COL, REMEMBER_COL = range(8)
# each column's share of the table's width, and its least width: fitted again when the window is resized, so the
# table fits a laptop screen without scrolling sideways (a column can still be dragged wider)
SHARES = {NAME_COL: (0.17, 110), COUNT_COL: (0.05, 52), EXAMPLE_COL: (0.13, 90), SIMILAR_COL: (0.17, 100),
          ACTION_COL: (0.115, 110), COLUMN_COL: (0.185, 160), DTYPE_COL: (0.12, 128), REMEMBER_COL: (0.06, 80)}
FLEXIBLE = (NAME_COL, EXAMPLE_COL, SIMILAR_COL, COLUMN_COL)      # give up width when the least widths overflow
HEADER_ROLE = Qt.ItemDataRole.UserRole + 2        # a category header line's whole text (category_headers)
HEADER_TINT_ROLE = Qt.ItemDataRole.UserRole + 3   # a header line's cell: its tint (drawn below a gap, _HeaderGap)
REMEMBER_KEY = "variable_review/remember"     # QSettings: the last "Remember for later papers" choice
VALUE_COL, UNIT_COL, STORED_COL, QUOTE_COL, INCLUDE_COL = 1, 2, 3, 4, 6     # in the values table
VALUE_WIDTHS = {VALUE_COL: 100, UNIT_COL: 160, STORED_COL: 220, 5: 110, INCLUDE_COL: 64}
REPEATS = "__repeats__"           # the header of the lines the dataset already holds
# a new column's suggested data type, from its category's format (variable_categories.py)
CATEGORY_TYPE = {"number": "number", "text": "text"}


def _value_text(v) -> str:
    if v.value is not None:
        return f"{v.value:g}" + (f" {v.unit}" if v.unit and v.unit not in ("mM", "%") else "")
    return v.value_text or ""


_NUMBER_AND_REST = re.compile(r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(.*?)\s*")


def split_value(v) -> tuple:
    """(number or text, unit) as the review shows them: a number with its unit; a text that starts with a number
    ('0.43 umol mL-1/solution') split the same way; other text whole, no unit."""
    if v.value is not None:
        return f"{v.value:g}", v.unit or ""
    text = (v.value_text or "").strip()
    m = _NUMBER_AND_REST.fullmatch(text)
    if m and m.group(2) and not m.group(2)[0].isdigit():
        return m.group(1), m.group(2)
    return text, ""


def unit_known(unit: str) -> bool:
    """A unit the app can convert ('' -- none -- counts as known: the column's own)."""
    from parameter_extractor.units import canonical_unit
    return not unit.strip() or canonical_unit(unit) is not None


def set_number(v, number: float, unit: str) -> None:
    """A value as number + unit (no unit: the column's own). The text keeps both, so a column without a unit gets
    '300 rpm' and one with a unit converts it (new_variables.stored_value)."""
    unit = unit.strip()
    v.value, v.unit = float(number), unit or None
    v.value_text = f"{float(number):g} {unit}" if unit else None


def edit_value(v, text: str) -> None:
    """The Value cell as the reviewer typed it: a number keeps the unit beside it; a number followed by a unit sets
    both; anything else is text (no unit)."""
    text = text.strip()
    m = _NUMBER_AND_REST.fullmatch(text)
    if m and not m.group(2):
        set_number(v, float(m.group(1)), split_value(v)[1])
    elif m and not m.group(2)[0].isdigit():
        set_number(v, float(m.group(1)), m.group(2))
    else:
        v.value, v.value_text, v.unit = None, text, None


def edit_unit(v, unit: str) -> bool:
    """The Unit cell edited: the value's number with that unit (False: the value has no number)."""
    number = split_value(v)[0]
    try:
        set_number(v, float(number), unit)
    except ValueError:
        return False
    return True


def units_like(column: str) -> List[str]:
    """The units of the same kind as a column's (its Unit cell offers them); [] when the column has none."""
    from parameter_extractor.ingestion.observations import unit_for_column
    from parameter_extractor.units import _UNITS, canonical_unit, dimension_of
    unit = unit_for_column(column) if column else ""
    dimension = dimension_of(canonical_unit(unit) or unit) if unit else None
    return [u for u, (d, _f) in _UNITS.items() if d == dimension] if dimension else []


def _where(v) -> str:
    if v.set_label is None:
        return "whole paper"
    return v.set_label + (f" / {v.sample_label}" if v.sample_label else "")


HEADER_GAP = 12          # space above a category's header line, so it doesn't touch the last line of the one above


class _HeaderGap(QStyledItemDelegate):
    """Draws a category's header line below a gap (its row is HEADER_GAP taller); other cells as usual."""

    def paint(self, p, option, index) -> None:
        tint = index.data(HEADER_TINT_ROLE)
        if tint is None:
            super().paint(p, option, index)
            return
        r = option.rect.adjusted(0, HEADER_GAP if index.row() else 0, 0, 0)
        p.save()
        p.fillRect(r, tint)
        text = index.data() or ""
        if text:
            p.setFont(index.data(Qt.ItemDataRole.FontRole) or option.font)
            p.setPen(option.palette.color(QPalette.ColorRole.Text))
            room = r.adjusted(6, 0, -4, 0)
            p.drawText(room, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                       p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, room.width()))
        p.restore()


class _UnitDelegate(QStyledItemDelegate):
    """The Unit cell's editor: typed freely, with the units of the line's column's kind offered."""

    def __init__(self, dialog: "VariableReviewDialog"):
        super().__init__(dialog)
        self.dialog = dialog

    def createEditor(self, parent, option, index):
        box = QComboBox(parent, editable=True)
        d = self.dialog
        column = d.column_boxes[d._shown].currentText().strip() if 0 <= d._shown < len(d.column_boxes) else ""
        box.addItems(units_like(column))
        return box

    def setEditorData(self, editor, index):
        editor.setCurrentText(index.data() or "")

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText().strip())


class VariableReviewDialog(QDialog):
    def __init__(self, groups: List[VariableGroup], unfound_terms: List[str], registry: VariableRegistry,
                 parent=None, paper: str = "", embedded: bool = False):
        """`paper`: which paper the variables are from, shown above them. `embedded`: one page of the review of
        several papers (gui/queue_review.py) -- no Build button of its own; that window builds them all."""
        super().__init__(parent)
        self.embedded = embedded
        self.setWindowTitle("Review new variables")
        if embedded:
            self.setWindowFlags(Qt.WindowType.Widget)
        else:
            fit_to_screen(self, 1250, 760)
        # what the dataset already holds goes last (its own header), the order otherwise kept
        groups = [g for g in groups if not g.duplicate_of] + [g for g in groups if g.duplicate_of]
        self.groups, self.registry = groups, registry
        self._shown = -1
        self._columns = registry.known_columns()
        from parameter_extractor.ingestion.new_variables import stem_index
        self._stems = stem_index(self._columns)              # columns by their name without the unit

        n = len(groups)
        self.intro = intro = QLabel(
            f"<b>{n}</b> new variable{'s' if n != 1 else ''} &nbsp;·&nbsp; nothing is added unless you choose a "
            f"column for it &nbsp;·&nbsp; <i>Remember</i> reuses a choice on later papers", wordWrap=True)
        intro.setToolTip("These variables have no column in the dataset yet. 'Add as' decides where each goes: "
                         "Don't add (kept in new_variables.json only), a New column, or an Existing column. With "
                         "Remember ticked, the choice is reused automatically for later papers. Select a variable "
                         "to see its values below; a value or its unit can be edited there.")
        mute(intro)
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        from parameter_extractor.gui.queue_review import split_heading
        where, title = split_heading(paper) if paper else ("", "")
        self.paper_where = QLabel(where.upper(), textFormat=Qt.TextFormat.PlainText)
        style_own(self.paper_where, "font-size: 11px; font-weight: 600; letter-spacing: 1px;")
        mute(self.paper_where)
        self.paper_line = QLabel(title or where, textFormat=Qt.TextFormat.PlainText, wordWrap=True)
        style_own(self.paper_line, "font-size: 16px; font-weight: 600;")
        layout.addWidget(self.paper_where)
        layout.addWidget(self.paper_line)
        self.paper_where.setVisible(bool(where and title))
        self.paper_line.setVisible(bool(paper))
        layout.addWidget(intro)
        if unfound_terms:
            nf = QLabel("Searched for, but <b>not stated in the paper</b>: " + "; ".join(unfound_terms),
                        wordWrap=True)
            nf.setObjectName("notFound")
            style_own(nf, "QLabel#notFound { border: 1px solid palette(mid); border-radius: 6px; padding: 6px; }")
            layout.addWidget(nf)

        headers = []                       # (table row, category id) of each category's header line
        self._table_row, self._group_at = [], {}
        for i, g in enumerate(groups):
            key = REPEATS if g.duplicate_of else g.category
            if not headers or headers[-1][1] != key:
                headers.append((i + len(headers), key))
            self._table_row.append(i + len(headers))
            self._group_at[self._table_row[-1]] = i
        self.table = QTableWidget(len(groups) + len(headers), len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        hh = self.table.horizontalHeader()
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setStretchLastSection(False)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.action_boxes, self.column_boxes, self.remember_boxes, self.type_boxes = [], [], [], []
        self.similar_columns = []          # per line: the columns at the top of its Column list
        self.new_names = [g.proposed_column for g in groups]   # per line: its new column's name (switching back restores it)
        muted = self.palette().color(QPalette.ColorRole.PlaceholderText)
        for r, g in enumerate(groups):
            t = self._table_row[r]
            example = next((_value_text(v) for v in g.values if _value_text(v)), "")
            notes = sorted({v.format_note for v in g.values if v.format_note})
            similar = (f"already in {g.duplicate_of} ({g.duplicate_why or 'its rows name it'})" if g.duplicate_of
                       else self._similar(g))
            identity = next((v for v in g.values if v.pubchem_cid), None)
            sources = g.sources
            name = g.name + (f"   (in {' and '.join(sources)})" if g.merged else "")
            if g.kind == "assumed_value":                    # a guess: said in its name, in red (below)
                name += "   (ASSUMED: not in the paper)"
            for c, text in enumerate([name, str(len(g.values)), ("⚠ " if notes else "") + example, similar]):
                item = QTableWidgetItem(text)
                item.setToolTip(text + ("\n\nFormat: " + "; ".join(notes) if c == EXAMPLE_COL and notes else ""))
                if c == NAME_COL:
                    item.setToolTip(f"{text}\n{KIND_LABELS[g.kind]}")
                if c == COUNT_COL:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if c == COUNT_COL and len(sources) > 1:
                    item.setToolTip("\n".join(f"{label}: {n} value(s)" for label, n in sources.items()))
                if c == NAME_COL and g.merged:
                    item.setToolTip(f"{g.name} appears in {' and '.join(sources)}: one decision adds all of its "
                                    "values. To keep only some, untick them (or a whole source) in the list below.")
                if c == NAME_COL and identity:
                    item.setToolTip(f"{text}\n{KIND_LABELS[g.kind]}\nPubChem: {identity.pubchem_title} "
                                    f"(CID {identity.pubchem_cid})")
                if g.duplicate_of:                       # already in the dataset: secondary
                    item.setForeground(muted)
                    font = item.font()
                    font.setItalic(True)
                    item.setFont(font)
                self.table.setItem(t, c, item)
            action = QComboBox()
            for _, label in ACTIONS:
                action.addItem(label)
            column = QComboBox(editable=True)
            top = self._similar_columns(g)
            self.similar_columns.append(top)
            column.addItems(top)
            if top:
                column.insertSeparator(len(top))
            column.addItems([c for c in self._columns if c not in top])
            completer = QCompleter(self._columns, column)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            column.setCompleter(completer)
            column.setCurrentText(g.proposed_column)
            column.setEnabled(False)
            dtype = QComboBox()
            for key, label in TYPES.items():
                dtype.addItem(label, key)
            dtype.setEnabled(False)
            dtype.setToolTip("What the column holds. Values are converted to it ('triplicate' -> 3 for a whole "
                             "number); a value that can't be is marked below and must be edited first.")
            remember = QCheckBox()
            remember.setChecked(g.kind != "assumed_value" and self._remember_default())
            remember.toggled.connect(lambda _on: self._sync_remember_all())
            remember.setEnabled(False)
            if g.kind == "assumed_value":     # a guess is decided per paper: never remembered
                remember.setToolTip("Assumed values are never remembered for later papers.")
                for c in range(SIMILAR_COL + 1):
                    self.table.item(t, c).setForeground(Qt.GlobalColor.darkRed)
            action.currentIndexChanged.connect(lambda i, row=r: self._on_action(row, i))
            column.currentTextChanged.connect(lambda _t, row=r: self._on_column(row))
            dtype.currentIndexChanged.connect(lambda _i, row=r: self._refresh_preview(row))
            self.table.setCellWidget(t, ACTION_COL, action)
            self.table.setCellWidget(t, COLUMN_COL, column)
            self.table.setCellWidget(t, DTYPE_COL, dtype)
            self.table.setCellWidget(t, REMEMBER_COL, self._centered(remember))
            self.action_boxes.append(action)
            self.column_boxes.append(column)
            self.remember_boxes.append(remember)
            self.type_boxes.append(dtype)
        for r in range(len(groups)):
            self._on_column(r)                              # each data type box shows its column's type
        self._fit_columns()
        self.table.viewport().installEventFilter(self)
        self.table.horizontalHeaderItem(COUNT_COL).setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.horizontalHeaderItem(REMEMBER_COL).setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.verticalHeader().setVisible(False)       # numbers would count the header lines
        self.table.setItemDelegate(_HeaderGap(self.table))
        for row, category_id in headers:
            self._add_header(row, category_id, sum(1 for g in groups if (REPEATS if g.duplicate_of else g.category)
                                                   == category_id))

        self.values_table = QTableWidget(0, 7)
        self.values_table.setHorizontalHeaderLabels(["Applies to", "Value", "Unit", "Stored as", "Quote", "From",
                                                     "Include"])
        self.values_table.horizontalHeaderItem(VALUE_COL).setToolTip(
            "The value as the paper gives it: double-click to edit (a number keeps the unit beside it; 'number unit' "
            "sets both; anything else is kept as text).")
        self.values_table.horizontalHeaderItem(UNIT_COL).setToolTip(
            "The value's unit, as the paper gives it. A unit the app doesn't know is shown in red: its values can't "
            "be converted to the column's unit -- correct it (the list offers the units of the column's kind). "
            "Empty: the value is in the column's own unit.")
        vh = self.values_table.horizontalHeader()
        vh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        vh.setSectionResizeMode(QUOTE_COL, QHeaderView.ResizeMode.Stretch)
        for col, width in VALUE_WIDTHS.items():          # a unit and its conversion read whole
            self.values_table.setColumnWidth(col, width)
        self.values_table.horizontalHeaderItem(INCLUDE_COL).setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.values_table.verticalHeader().setVisible(False)
        self.values_table.setWordWrap(False)
        self.values_table.setItemDelegateForColumn(UNIT_COL, _UnitDelegate(self))
        self.values_table.itemChanged.connect(self._on_value_edited)
        self.table.currentCellChanged.connect(self._on_current_cell)

        # one switch per source for a line found in several (a table and a figure)
        self.source_row = QHBoxLayout()
        self.source_box = QWidget()
        self.source_box.setLayout(self.source_row)
        self.source_box.hide()
        self.source_checks = {}
        self.values_panel = values_panel = QWidget()
        vp = QVBoxLayout(values_panel)
        vp.setContentsMargins(0, 6, 0, 0)
        vp.setSpacing(4)
        # the selected variable: its name, its category (what belongs there, in what format) and how to edit
        self.values_head = QLabel(wordWrap=True)
        self.values_head.setTextFormat(Qt.TextFormat.RichText)
        vp.addWidget(self.values_head)
        vp.addWidget(self.source_box)
        vp.addWidget(self.values_table, 1)
        # the selected value's quote in the paper's own words: a table row's quote often ends on the value
        self.context_line = QLabel(wordWrap=True)
        self.context_line.setTextFormat(Qt.TextFormat.RichText)
        self.context_line.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        vp.addWidget(self.context_line)
        self.values_table.currentCellChanged.connect(lambda r, *_: self._show_context(r))
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.table)
        split.addWidget(values_panel)
        split.setSizes([380, 260])
        layout.addWidget(split, 1)

        buttons = QHBoxLayout()
        self.suggest_btn = QPushButton("Add all as suggested", clicked=self._accept_suggestions)
        self.none_btn = QPushButton("Don't add any", clicked=self._add_none)
        # tick / untick the Remember column at once (testing, every variable added and none
        # remembered); the header does the same. The choice is kept for the next paper.
        self.remember_all = QCheckBox("Remember for later papers")
        self.remember_all.setToolTip("Tick or untick Remember for every variable (clicking the Remember heading "
                                     "does the same). Assumed values are never remembered. Kept for the next "
                                     "paper.")
        self.remember_all.clicked.connect(lambda _c: self.set_remember_all(not self._all_remembered()))
        self.table.horizontalHeader().sectionClicked.connect(
            lambda col: col == REMEMBER_COL and self.set_remember_all(not self._all_remembered()))
        self.merge_btn = QPushButton("Merge each with its similar column", clicked=self._merge_with_similar)
        self.merge_btn.setToolTip("Every line whose 'Similar existing' names one column goes into that column "
                                  "(Existing column), its values converted to that column's unit. Lines with no "
                                  "similar column, several, or one in a unit they don't convert to, are left as they "
                                  "are.")
        self.merge_btn.setEnabled(any(self.single_similar(r) for r in range(len(groups))))
        buttons.addWidget(self.suggest_btn)
        buttons.addWidget(self.merge_btn)
        buttons.addSpacing(12)
        buttons.addWidget(self.remember_all)
        buttons.addStretch(1)
        buttons.addWidget(self.none_btn)
        self.build_btn = QPushButton("Build dataset", clicked=self._finish, default=not embedded)
        if embedded:
            self.build_btn.hide()
        if embedded:
            self.none_btn.setText("Don't add any from this paper")
        buttons.addWidget(self.build_btn)
        layout.addLayout(buttons)
        self._sync_remember_all()
        self._label_build()
        if groups:
            self.table.selectRow(self._table_row[0])
            self._show_values(0)

    def _add_header(self, row: int, category_id: str, count: int) -> None:
        """A category's header line across the table: its name, what belongs there, its format."""
        category = None if category_id == REPEATS else by_id(category_id)
        label = category.label if category else "Other"
        text = f"{label}  ({count})"
        if category_id == REPEATS:
            text = (f"Already in the dataset  ({count})   ·   suggested: Don't add   ·   a step already wrote these "
                    "values, or the rows name them; add one only if it is a different quantity")
        if category and category.id not in ("figure", "assumed"):
            text += f"   ·   format: {category.format_rule()}"
        if category and category.description:
            text += f"   ·   {category.description}"
        # on the grid (no span): the name and count in the first column, the line tinted across; what belongs
        # there and its format in the tooltip and above the values of a variable selected under it
        for c in range(len(COLS)):
            item = QTableWidgetItem(f"{label}  ({count})" if c == NAME_COL else "")
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)        # not selectable
            if c == NAME_COL:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
                item.setData(HEADER_ROLE, text)
            tint = QColor(self.palette().color(QPalette.ColorRole.Highlight))
            tint.setAlphaF(0.14)                            # a faint wash of the accent, in every theme
            item.setData(HEADER_TINT_ROLE, tint)
            item.setToolTip(text)
            self.table.setItem(row, c, item)
        if row:
            self.table.setRowHeight(row, self.table.verticalHeader().defaultSectionSize() + HEADER_GAP)

    def _fit_columns(self) -> None:
        """Each column its share of the table's width (at least its least width)."""
        width = max(self.table.viewport().width(), 860)
        widths = {col: max(least, int(width * share)) for col, (share, least) in SHARES.items()}
        over = sum(widths.values()) - width
        if over > 0:                         # taken from the flexible columns, in proportion, down to their least
            room = {c: widths[c] - SHARES[c][1] for c in FLEXIBLE}
            total = sum(room.values()) or 1
            for c in FLEXIBLE:
                widths[c] -= min(room[c], int(over * room[c] / total) + 1)
        widths[SIMILAR_COL] += max(0, width - sum(widths.values()) - 2)     # what is left over
        for col, w in widths.items():
            self.table.setColumnWidth(col, w)

    def eventFilter(self, obj, event) -> bool:
        from PySide6.QtCore import QEvent
        if obj is self.table.viewport() and event.type() == QEvent.Type.Resize:
            self._fit_columns()
        return super().eventFilter(obj, event)

    def category_headers(self) -> List[str]:
        """The header lines' whole texts (name, count, format, what belongs there), in order."""
        return [self.table.item(r, 0).data(HEADER_ROLE) for r in range(self.table.rowCount())
                if r not in self._group_at]

    def category_text(self, row: int) -> str:
        """What the line's category holds and in what format, for the line above its values."""
        g = self.groups[row]
        if g.duplicate_of:
            return "already in the dataset: a step already wrote these values, or the rows name them"
        category = by_id(g.category)
        if category is None:
            return ""
        parts = [category.label]
        if category.description:
            parts.append(category.description)
        if category.id not in ("figure", "assumed"):
            parts.append(f"format: {category.format_rule()}")
        return " · ".join(parts)

    def _on_current_cell(self, table_row: int, *_):
        if table_row in self._group_at:
            self._show_values(self._group_at[table_row])

    @staticmethod
    def _centered(widget) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h.addWidget(widget)
        return w

    # ---- interaction -----------------------------------------------------------

    def set_action(self, row: int, action: str, column: str = None) -> None:
        self.action_boxes[row].setCurrentIndex([a for a, _ in ACTIONS].index(action))
        if column is not None:
            self.column_boxes[row].setCurrentText(column)

    def _hint_names(self, g: VariableGroup) -> List[str]:
        """Names close to the line's (compounds or columns)."""
        if self.registry.is_known_column(g.proposed_column):
            return []
        pool = vocabulary() if g.kind == "species" else self._columns
        return closest_names(g.name, pool, n=2)

    def _other_units(self, g: VariableGroup) -> list:
        """Existing columns of the line's quantity in another unit (new_variables.other_units)."""
        from parameter_extractor.ingestion.new_variables import other_units
        if self.registry.is_known_column(g.proposed_column):
            return []
        return other_units(g.proposed_column, self._stems)

    def _similar(self, g: VariableGroup) -> str:
        """A hint only -- never applied automatically: the same quantity in another unit first (whether its values
        convert), then names close to the line's."""
        from parameter_extractor.ingestion.observations import unit_for_column
        if self.registry.is_known_column(g.proposed_column):      # the column it would go into exists already
            return f"{g.proposed_column} (exists)"
        parts = [f"{c} (in {unit_for_column(c)})" if ok else f"{c} (in {unit_for_column(c)}; doesn't convert: {why})"
                 for c, ok, why in self._other_units(g)]
        return ", ".join(parts + [n for n in self._hint_names(g) if n not in {c for c, _o, _w in self._other_units(g)}])

    def _similar_columns(self, g: VariableGroup) -> List[str]:
        """Existing columns this line may belong to, best first: the one that already holds it, the columns named in
        its 'Similar existing' hint, columns close to its name or proposed column (a compound's: those naming it)."""
        out = [g.duplicate_of] if g.duplicate_of else []
        if self.registry.is_known_column(g.proposed_column):
            out.append(g.proposed_column)
        out += [c for c, converts, _why in self._other_units(g) if converts]
        if g.kind == "species":
            for name in [g.name] + closest_names(g.name, vocabulary(), n=2):
                out += [c for c in self._columns if f"_{name}_" in c][:3]
        words = [w for w in re.findall(r"[a-z0-9]+", g.name.lower()) if len(w) >= 4]
        if words:                          # columns sharing the most of its name's words, shorter first
            scored = [(sum(w in c.lower() for w in words), c) for c in self._columns]
            out += [c for n, c in sorted((x for x in scored if x[0]), key=lambda x: (-x[0], len(x[1])))[:3]]
        out += closest_names(g.name, self._columns, n=3, cutoff=0.6)
        out += closest_names(g.proposed_column, self._columns, n=3, cutoff=0.7)
        known = set(self._columns)
        return [c for c in dict.fromkeys(out) if c in known][:6]

    def _on_action(self, row: int, index: int) -> None:
        action = ACTIONS[index][0]
        box = self.column_boxes[row]
        if (action == "existing_column" and self.similar_columns[row]
                and not self.registry.is_known_column(box.currentText().strip())):
            box.setCurrentText(self.similar_columns[row][0])     # the likeliest existing column, ready to confirm
        elif action == "new_column" and self.registry.is_known_column(box.currentText().strip()) \
                and not self.registry.is_known_column(self.new_names[row]):
            box.setCurrentText(self.new_names[row])              # back to its new column's name (suggested or typed)
        self.column_boxes[row].setEnabled(action != "ignore")
        self.remember_boxes[row].setEnabled(action != "ignore" and self.groups[row].kind != "assumed_value")
        self._on_column(row)
        self._label_build()

    def left_out(self) -> int:
        """How many lines are set to "Don't add"."""
        return sum(ACTIONS[b.currentIndex()][0] == "ignore" for b in self.action_boxes)

    def _label_build(self) -> None:
        """The build button says what building now does with the lines: every line starts as "Don't add"."""
        if not hasattr(self, "build_btn"):
            return
        n, total = self.left_out(), len(self.groups)
        self.build_btn.setText("Build dataset" if n == 0 else
                               f"Build without {'this one' if total == 1 else f'these {n}'}" if n == total else
                               f"Build, leaving out {n}")
        self.build_btn.setToolTip(
            "Builds the dataset with the choices above." + (
                f" {n} line(s) set to 'Don't add' are left out of it (their values stay in new_variables.json); "
                f"'Add all as suggested' sets every line to its suggested column." if n else ""))

    def _fixed_type(self, column: str) -> bool:
        """A built-in column (template or the pack's stages): its data type is shown, not changed here."""
        return self.registry.is_known_column(column) and column not in self.registry.added_columns

    def _on_column(self, row: int) -> None:
        """The data type box follows the chosen column: a known column's own type (fixed for built-in
        ones), else the category's suggestion for a new column."""
        box = self.type_boxes[row]
        action = ACTIONS[self.action_boxes[row].currentIndex()][0]
        column = self.column_boxes[row].currentText().strip()
        edit = self.column_boxes[row].lineEdit()
        if edit is not None and not edit.hasFocus():  # a long name shown from its start (its end was shown)
            edit.setCursorPosition(0)
        self.column_boxes[row].setToolTip(column)
        if column and action != "existing_column" and not self.registry.is_known_column(column) \
                and row < len(self.new_names):
            self.new_names[row] = column                         # a new column's name as typed
        if self.registry.is_known_column(column):
            kind = column_type(column, self.registry)
        else:
            category = by_id(self.groups[row].category)
            kind = CATEGORY_TYPE.get(category.value_type if category else "", "any")
            # the category's type only when every value fits it ('better than ±2 mass units'
            # under a numbers category opened on an error); else as found, so nothing is refused by default
            if kind != "any" and any(stored_value(v, column, kind)[1].startswith("not stored")
                                     for v in self.groups[row].values if v.include):
                kind = "any"
        box.blockSignals(True)
        box.setCurrentIndex(max(box.findData(kind), 0))
        box.blockSignals(False)
        box.setEnabled(action != "ignore" and not self._fixed_type(column))
        self._refresh_preview(row)

    def value_type(self, row: int) -> str:
        return self.type_boxes[row].currentData() or "any"

    def set_value_type(self, row: int, value_type: str) -> None:
        self.type_boxes[row].setCurrentIndex(self.type_boxes[row].findData(value_type))

    def _refresh_preview(self, row: int) -> None:
        if row == self._shown:
            self._show_values(row)

    # ---- Remember, all at once ----
    @staticmethod
    def _remember_default() -> bool:
        return QSettings().value(REMEMBER_KEY, True, type=bool)

    def _rememberable(self) -> List[QCheckBox]:
        return [b for b, g in zip(self.remember_boxes, self.groups) if g.kind != "assumed_value"]

    def _all_remembered(self) -> bool:
        boxes = self._rememberable()
        return bool(boxes) and all(b.isChecked() for b in boxes)

    def set_remember_all(self, on: bool) -> None:
        """Remember ticked (or not) for every variable that can be remembered; kept as the next paper's default."""
        for b in self._rememberable():
            b.blockSignals(True)
            b.setChecked(on)
            b.blockSignals(False)
        QSettings().setValue(REMEMBER_KEY, on)
        self._sync_remember_all()

    def _sync_remember_all(self) -> None:
        if not hasattr(self, "remember_all"):
            return
        boxes = self._rememberable()
        n = sum(b.isChecked() for b in boxes)
        state = (Qt.CheckState.Checked if boxes and n == len(boxes) else
                 Qt.CheckState.Unchecked if n == 0 else Qt.CheckState.PartiallyChecked)
        self.remember_all.blockSignals(True)
        self.remember_all.setTristate(state == Qt.CheckState.PartiallyChecked)
        self.remember_all.setCheckState(state)
        self.remember_all.blockSignals(False)
        self.remember_all.setEnabled(bool(boxes))

    def _accept_suggestions(self) -> None:
        """Suggested columns for new variables -- but assumed values stay "Don't add":
        including a guess is always a deliberate, per-value choice; and a compound its rows already name as their
        material (`duplicate_of`) is "Don't add" too (it can still be added by hand)."""
        for r, g in enumerate(self.groups):
            if g.kind == "assumed_value":
                continue
            if g.duplicate_of:      # already in the dataset (new_variables.mark_duplicates / mark_repeated_values)
                self.set_action(r, "ignore")
                continue
            known = self.registry.is_known_column(g.proposed_column)
            self.set_action(r, "existing_column" if known else "new_column", g.proposed_column)

    def single_similar(self, row: int) -> str:
        """The one existing column a line's 'Similar existing' points to ('' when none or several): its suggested
        column when that already exists; else the one column of its quantity in another unit when its values
        convert; else the hint's only name -- a column, or a compound whose one column in the line's list names it."""
        g = self.groups[row]
        if g.kind == "assumed_value" or g.duplicate_of:
            return ""
        if self.registry.is_known_column(g.proposed_column):
            return g.proposed_column
        others = self._other_units(g)
        if others:                         # the same quantity in another unit: only when it is one, and converts
            return others[0][0] if len(others) == 1 and others[0][1] else ""
        hint = self._hint_names(g)
        if len(hint) != 1:
            return ""
        if self.registry.is_known_column(hint[0]):
            return hint[0]
        named = [c for c in self.similar_columns[row] if f"_{hint[0]}_" in c]
        return named[0] if len(named) == 1 else ""

    def _merge_with_similar(self) -> None:
        """Every line with one similar existing column: merged into it ('Existing column'); the others unchanged."""
        for r in range(len(self.groups)):
            column = self.single_similar(r)
            if column:
                self.set_action(r, "existing_column", column)

    def _add_none(self) -> None:
        for r in range(len(self.groups)):
            self.set_action(r, "ignore")
        if not self.embedded:
            self._finish()

    def carry_over(self, earlier: dict) -> int:
        """Choices remembered for earlier papers of the same review (`earlier`: (kind, alias name) -> (decision, where
        it was made)) applied to the same variables here, marked so. Returns how many lines took one."""
        n = 0
        for r, g in enumerate(self.groups):
            found = earlier.get((g.kind, g.alias_name))
            if found is None or g.kind == "assumed_value":
                continue
            d, where = found
            self.set_action(r, d.action, d.column)
            if d.value_type and self.type_boxes[r].isEnabled():
                self.set_value_type(r, d.value_type)
            self.remember_boxes[r].setChecked(d.remember)
            item = self.table.item(self._table_row[r], SIMILAR_COL)
            item.setText(f"as chosen for {where}" + (f"  ·  {item.text()}" if item.text() else ""))
            item.setToolTip(f"Remembered when you reviewed {where}: {d.column}. Change it here if this paper's "
                            f"{g.name} is a different quantity.")
            n += 1
        return n

    def _show_values(self, row: int) -> None:
        self._shown = row
        t = self.values_table
        t.blockSignals(True)
        values = self.groups[row].values if 0 <= row < len(self.groups) else []
        t.setRowCount(len(values))
        action = ACTIONS[self.action_boxes[row].currentIndex()][0] if values else "ignore"
        column = self.column_boxes[row].currentText().strip() if values else ""
        self._fill_source_checks(values)
        if 0 <= row < len(self.groups):
            from html import escape
            what = self.category_text(row)
            grey = self.palette().color(QPalette.ColorRole.PlaceholderText).name()
            from parameter_extractor.ingestion.observations import unit_for_column
            stored_in = unit_for_column(column) if column and action != "ignore" else ""
            where = (f" Stored in {escape(stored_in)}, the unit in the column's name: to store them in another "
                     f"unit, change the column's ending (Data Packs &gt; Edit &gt; General sets the units suggested)."
                     if stored_in and stored_in != "pH" else "")
            self.values_head.setText(f"<b>{escape(self.groups[row].name)}</b>"
                                     + (f" &nbsp;<span style='color: {grey}'>{escape(what)}</span>" if what else "")
                                     + f"<br><span style='color: {grey}'>Its values: double-click a value or a unit "
                                       f"to edit it (the Unit is the paper's); untick Include to leave one out."
                                       f"{where}</span>")
        for i, v in enumerate(values):
            refused = False
            if not v.include:
                stored = "(left out)"
            elif action == "ignore" or not column:
                stored = "(not added)"
            else:
                value, note = stored_value(v, column, self.value_type(row))
                refused = note.startswith("not stored")
                stored = ("⚠ " + note[len("not stored: "):] if refused else
                          (f"{value:g}" if isinstance(value, float) else str(value)) + (f"  ({note})" if note else ""))
            number, unit = split_value(v)
            for c, text in enumerate([_where(v), number, unit, stored, v.quote or "", v.origin]):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if c not in (VALUE_COL, UNIT_COL):
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if c == STORED_COL and refused:
                    item.setForeground(Qt.GlobalColor.darkRed)
                if c == UNIT_COL and not unit_known(unit):
                    item.setForeground(QColor(themes.css("error")))
                    item.setToolTip(f"'{unit}' isn't a unit the app knows: this value can't be converted. Correct it, "
                                    f"or clear it if the value is in the column's own unit.")
                if not v.include:
                    item.setForeground(Qt.GlobalColor.gray)
                t.setItem(i, c, item)
            box = QTableWidgetItem()
            box.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            box.setCheckState(Qt.CheckState.Checked if v.include else Qt.CheckState.Unchecked)
            box.setToolTip("Unticked: this value stays out of the CSV (kept as left out)")
            t.setItem(i, INCLUDE_COL, box)
        t.resizeColumnToContents(0)
        t.setColumnWidth(0, min(max(t.columnWidth(0), 90), 200))
        t.blockSignals(False)
        self._show_context(max(t.currentRow(), 0))

    def context_text(self, value_row: int) -> str:
        """The line under the values: the selected value's quote with the paper's words around it (rich text)."""
        from html import escape
        values = self.groups[self._shown].values if 0 <= self._shown < len(self.groups) else []
        if not 0 <= value_row < len(values):
            return ""
        v = values[value_row]
        grey = self.palette().color(QPalette.ColorRole.PlaceholderText).name()
        if not (v.context_before or v.context_after):
            return (f"<span style='color: {grey}'>In the paper: {escape(v.quote)} (not found as printed: "
                    f"no words around it)</span>") if v.quote else ""
        where = f"page {v.context_page}" if v.context_page else "the paper"
        return (f"<span style='color: {grey}'>In the paper ({escape(where)}):</span> "
                f"<span style='color: {grey}'>{escape(v.context_before)}</span> <b>{escape(v.quote or '')}</b> "
                f"<span style='color: {grey}'>{escape(v.context_after)}</span>")

    def _show_context(self, value_row: int) -> None:
        text = self.context_text(value_row)
        self.context_line.setText(text)
        self.context_line.setVisible(bool(text))

    def _fill_source_checks(self, values) -> None:
        """'Include: [x] Table 1 (4)  [x] Fig. 3 (8)' above the values of a line found in several sources."""
        from parameter_extractor.ingestion.new_variables import source_label
        while self.source_row.count():
            w = self.source_row.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.source_checks = {}
        by_source = {}
        for v in values:
            by_source.setdefault(source_label(v), []).append(v)
        merged = any(v.kind == "figure_axis" for v in values) and any(v.kind != "figure_axis" for v in values)
        self.source_box.setVisible(merged)
        if not merged:
            return
        self.source_row.addWidget(QLabel("Include values from:"))
        for label, vs in by_source.items():
            box = QCheckBox(f"{label} ({len(vs)})")
            box.setTristate(False)
            box.setChecked(all(v.include for v in vs))
            box.toggled.connect(lambda on, vs=vs: self._set_included(vs, on))
            self.source_row.addWidget(box)
            self.source_checks[label] = box
        self.source_row.addStretch(1)

    def _set_included(self, values, on: bool) -> None:
        for v in values:
            v.include = on
        self._show_values(self._shown)

    def _on_value_edited(self, item: QTableWidgetItem) -> None:
        if item.column() == INCLUDE_COL and 0 <= self._shown < len(self.groups):
            v = self.groups[self._shown].values[item.row()]
            on = item.checkState() == Qt.CheckState.Checked
            if v.include != on:
                v.include = on
                from PySide6.QtCore import QTimer
                QTimer.singleShot(0, lambda: self._show_values(self._shown))   # not inside the item's signal
            return
        if item.column() not in (VALUE_COL, UNIT_COL) or not (0 <= self._shown < len(self.groups)):
            return
        v = self.groups[self._shown].values[item.row()]
        if item.column() == VALUE_COL:
            edit_value(v, item.text())
        elif not edit_unit(v, item.text()) and item.text().strip():
            QMessageBox.information(self, "No number", "This value is text, so it has no unit to change: edit the "
                                                       "value itself.")
        if item.row() == 0:     # keep the summary line's example in step with the edit
            self.table.item(self._table_row[self._shown], EXAMPLE_COL).setText(_value_text(v))
        from PySide6.QtCore import QTimer
        shown = self._shown
        QTimer.singleShot(0, lambda: self._shown == shown and self._show_values(shown))   # its Stored as, again

    # ---- result --------------------------------------------------------------------

    def decisions(self) -> List[VariableDecision]:
        out = []
        for r, g in enumerate(self.groups):
            action = ACTIONS[self.action_boxes[r].currentIndex()][0]
            column = self.column_boxes[r].currentText().strip()
            if action == "new_column" and self.registry.is_known_column(column):
                action = "existing_column"      # typed an existing name: it's a merge
            out.append(VariableDecision(alias_name=g.alias_name, kind=g.kind, action=action, column=column,
                                        remember=self.remember_boxes[r].isChecked(),
                                        value_type="" if self._fixed_type(column) else self.value_type(r)))
        return out

    def problems(self) -> List[str]:
        issues = []
        for r, (g, d) in enumerate(zip(self.groups, self.decisions())):
            if d.action == "ignore":
                continue
            if not d.column:
                issues.append(f"'{g.name}': enter a column name.")
            elif any(ch in d.column for ch in ",\n\t\""):
                issues.append(f"'{g.name}': column names can't contain commas, quotes or line breaks.")
            elif d.action == "existing_column" and not self.registry.is_known_column(d.column):
                issues.append(f"'{g.name}': '{d.column}' isn't an existing column -- choose one from the "
                              f"list, or pick 'New column'.")
            else:
                kind = d.value_type or column_type(d.column, self.registry)
                notes = [(v, stored_value(v, d.column, kind)[1]) for v in g.values if v.include]
                bad = [_value_text(v) for v, n in notes if n.startswith("not converted")]
                wrong = [_value_text(v) for v, n in notes if n.startswith("not stored")]
                if bad:
                    issues.append(f"'{g.name}': {', '.join(repr(b) for b in bad[:3])} can't be converted to the "
                                  f"unit of {d.column}. Edit the value(s) below, or choose another column.")
                if wrong:
                    issues.append(f"'{g.name}': {', '.join(repr(b) for b in wrong[:3])} can't be stored as "
                                  f"{TYPES[kind].lower()}. Edit the value(s) below, or choose another data type.")
        return issues

    def _finish(self) -> None:
        issues = self.problems()
        if issues:
            QMessageBox.warning(self, "Check the columns", "\n".join(issues))
            return
        self.accept()

    def reject(self) -> None:
        """Closing the window adds nothing (same as "Don't add any")."""
        for r in range(len(self.groups)):
            self.set_action(r, "ignore")
        super().reject()
