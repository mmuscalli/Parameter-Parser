"""
The data pack editor's Structure tab (branch levels-and-facets, step 2): how this research area's data is organised, in
words and a small picture -- a paper holds its sets ('experiment sets', 'planetary systems'), a set holds its rows
('samples', 'planets') -- and, for every kind of value (the variable categories), what it is recorded for: the paper,
each set, or each row. Changing a kind's level is a dropdown; the level words are the same as on the General tab.

What it changes is how the values are grouped in the nested record (record_tree.py) and the Experiment sets results
tab; the dataset CSV is the same whatever is chosen. The pack's own categories keep their level in their entry
(`level`); a module's or a shared one's level for this pack goes into `category_levels`.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from parameter_extractor.gui.widgets import mute  # noqa: E402
from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import (QComboBox, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
                               QSpinBox, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from parameter_extractor.gui import themes
from parameter_extractor.gui.widgets import clear_cell_widgets, in_cell as _in_cell

RESERVED = {"figure", "assumed"}
class LevelsPicture(QWidget):
    """The levels drawn as nested rounded boxes on a framed background, each with its title and the kinds of value
    recorded for it (2026-12-08, the user: the picture needed a shape framing it; it was a list of text). `text()` gives
    it in words.

    A data pack with several kinds of row (row_types.py; 2026-12-14) draws them side by side inside the paper, one
    column each (a group of that kind holding its rows), the selected kind in full colour and the others faded; with
    one kind the picture is the nested boxes it always was."""
    from PySide6.QtCore import Signal
    chosen = Signal(int)              # a kind of row's column clicked (several kinds)
    PAD, INDENT, GAP, RADIUS = 12, 18, 10, 8
    MAX_COLUMNS = 3                   # more kinds than this: only the selected one beside the paper (too narrow)

    def __init__(self, parent=None):
        from PySide6.QtWidgets import QSizePolicy
        super().__init__(parent)
        self.levels: List[tuple] = []            # (title, what's recorded) from the outside in: the paper's first
        self.branches: List[List[tuple]] = []    # below the paper: one list of levels per kind of row
        self.names: List[str] = []               # each branch's kind of row
        self.selected = 0
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def set_levels(self, levels: List[tuple]) -> None:
        """One kind of row: the paper and its levels, nested."""
        self.set_branches(levels[:1], [list(levels[1:])])

    def set_branches(self, paper: List[tuple], branches: List[List[tuple]], names: Optional[List[str]] = None,
                     selected: int = 0) -> None:
        """The paper's level (a one-item list), and under it each kind of row's levels (`names`: the kinds)."""
        self.levels = list(paper) + (list(branches[0]) if len(branches) == 1 else [])
        self.branches = [list(b) for b in branches]
        self.names = list(names or [])
        self.selected = max(0, min(selected, len(branches) - 1)) if branches else 0
        self.updateGeometry()
        self.update()

    def _shown(self) -> List[int]:
        n = len(self.branches)
        return list(range(n)) if n <= self.MAX_COLUMNS else [self.selected]

    def text(self) -> str:
        if len(self.branches) <= 1:
            return "\n".join(f"{title}: {what}" for title, what in self.levels)
        lines = [f"{title}: {what}" for title, what in self.levels[:1]]
        for i in self._shown():
            name = self.names[i] if i < len(self.names) else f"kind {i + 1}"
            lines.append(f"[{name}]" + (" (selected)" if i == self.selected else ""))
            lines += [f"  {title}: {what}" for title, what in self.branches[i]]
        return "\n".join(lines)

    def _fonts(self):
        bold = QFont(self.font())
        bold.setBold(True)
        small = QFont(self.font())
        small.setPointSizeF(self.font().pointSizeF() * 0.92)
        return bold, small

    def _nested(self, levels: List[tuple], x0: int, y0: int, w0: int, depth0: int = 0) -> List[tuple]:
        """[(box, title rect, text rect, depth)] of `levels` nested inside the column x0..x0+w0 from y0."""
        bold, small = self._fonts()
        fb, fs = QFontMetrics(bold), QFontMetrics(small)
        p, n = self.PAD, len(levels)
        heads = []
        for i, (title, what) in enumerate(levels):
            inner_w = max(w0 - i * (self.INDENT + p) - 2 * p, 60)
            th = fb.boundingRect(QRect(0, 0, inner_w, 2000), Qt.TextFlag.TextWordWrap, title).height()
            wh = fs.boundingRect(QRect(0, 0, inner_w, 2000), Qt.TextFlag.TextWordWrap, what).height()
            heads.append((inner_w, th, wh, p + th + 3 + wh + p))
        heights = [0] * n
        for i in range(n - 1, -1, -1):
            heights[i] = heads[i][3] + (heights[i + 1] + self.GAP if i + 1 < n else 0)
        out, x, y = [], x0, y0
        for i in range(n):
            w = w0 - i * (self.INDENT + p)
            inner_w, th, wh, head = heads[i]
            out.append((QRect(x, y, w, heights[i]), QRect(x + p, y + p, inner_w, th),
                        QRect(x + p, y + p + th + 3, inner_w, wh), depth0 + i, -1))
            x, y = x + self.INDENT, y + head
        return out

    def _layout(self, width: int) -> List[tuple]:
        """Each box: (box, title rect, text rect, depth, branch -- -1 for the paper or a single kind)."""
        p = self.PAD
        if len(self.branches) <= 1:
            return self._nested(self.levels, p, p, width - 2 * p)
        paper = self._nested(self.levels[:1], p, p, width - 2 * p)
        box, title_rect, text_rect, depth, _b = paper[0]
        top = text_rect.bottom() + 1 + p
        shown = self._shown()
        left, right = p + self.INDENT, width - 2 * p
        col_w = max((right - left - self.GAP * (len(shown) - 1)) // len(shown), 90)
        out, bottom = [], top
        for k, i in enumerate(shown):
            boxes = self._nested(self.branches[i], left + k * (col_w + self.GAP), top, col_w, depth0=1)
            out += [(b, t, x, d, i) for b, t, x, d, _ in boxes]
            bottom = max(bottom, boxes[0][0].bottom() if boxes else top)
        box = QRect(box.x(), box.y(), box.width(), bottom - box.y() + self.GAP + 1)
        return [(box, title_rect, text_rect, depth, -1)] + out

    def branch_at(self, pos) -> int:
        """The kind of row whose column is at `pos`, or -1."""
        for box, _t, _x, depth, branch in self._layout(self.width()):
            if branch >= 0 and depth == 1 and box.contains(pos):
                return branch
        return -1

    def mousePressEvent(self, event) -> None:
        branch = self.branch_at(event.position().toPoint())
        if branch >= 0:
            self.chosen.emit(branch)
        super().mousePressEvent(event)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        boxes = self._layout(width)
        return (boxes[0][0].bottom() + self.PAD + 1) if boxes else 0

    def sizeHint(self) -> QSize:
        return QSize(420, self.heightForWidth(420))

    def minimumSizeHint(self) -> QSize:
        return QSize(240, 60)

    def _texts(self) -> List[tuple]:
        """The (title, what) of each box in _layout's order."""
        if len(self.branches) <= 1:
            return list(self.levels)
        out = list(self.levels[:1])
        for i in self._shown():
            out += self.branches[i]
        return out

    def paintEvent(self, _event) -> None:
        from PySide6.QtGui import QColor, QPainter, QPalette, QPen
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = self.palette()
        accent = pal.color(QPalette.ColorRole.Highlight)
        frame = QRect(0, 0, self.width() - 1, self.heightForWidth(self.width()) - 1)
        painter.setPen(QPen(pal.color(QPalette.ColorRole.Mid), 1))
        painter.setBrush(pal.color(QPalette.ColorRole.Base))
        painter.drawRoundedRect(frame, self.RADIUS + 2, self.RADIUS + 2)
        bold, small = self._fonts()
        muted = themes.MARKS["muted"]
        text_colour = pal.color(QPalette.ColorRole.Text)
        for (box, title_rect, text_rect, depth, branch), (title, what) in zip(self._layout(self.width()),
                                                                              self._texts()):
            faded = branch >= 0 and branch != self.selected       # another kind of row than the one selected
            fill = QColor(accent)
            fill.setAlpha((12 + 10 * depth) if faded else (28 + 22 * depth))
            edge = QColor(accent)
            edge.setAlpha(70 if faded else 150)
            painter.setPen(QPen(edge, 2.0 if branch >= 0 and not faded and depth == 1 else 1.2))
            painter.setBrush(fill)
            painter.drawRoundedRect(box, self.RADIUS, self.RADIUS)
            ink = QColor(text_colour)
            if faded:
                ink.setAlpha(150)
            painter.setPen(ink)
            painter.setFont(bold)
            painter.drawText(title_rect, Qt.TextFlag.TextWordWrap, title)
            ink = QColor(muted)
            if faded:
                ink.setAlpha(150)
            painter.setPen(ink)
            painter.setFont(small)
            painter.drawText(text_rect, Qt.TextFlag.TextWordWrap, what)
        painter.end()


FILL_WIDTH = 330                 # the 'If only some rows give it' column, the same in both tables (they line up)


def _section(title: str, hint: str, help_text: str) -> QWidget:
    """A section's title (with a '?' holding the details) and a one-line hint under it."""
    from parameter_extractor.gui.pack_windows import HelpButton
    w = QWidget()
    v = QVBoxLayout(w)
    v.setContentsMargins(0, 0, 0, 2)
    v.setSpacing(1)
    row = QHBoxLayout()
    label = QLabel(title)
    font = label.font()
    font.setBold(True)
    font.setPointSizeF(font.pointSizeF() * 1.12)
    label.setFont(font)
    row.addWidget(label)
    if help_text:
        row.addWidget(HelpButton(help_text))
    row.addStretch(1)
    v.addLayout(row)
    if hint:
        note = QLabel(hint, wordWrap=True)
        mute(note)
        v.addWidget(note)
    return w


class StructurePage(QWidget):
    K_NAME, K_FROM, K_LEVEL, K_FILL = range(4)    # the kinds-of-value table's columns
    V_NAME, V_FILL = range(2)                     # the single values' table

    @staticmethod
    def _table_style(table: QTableWidget, widths: dict) -> None:
        """Name first (stretched), the given fixed widths, the fill column last at FILL_WIDTH; a vertical scroll bar
        always there, so both tables' last columns end at the same place."""
        from parameter_extractor.gui.widgets import style_rows
        table.verticalHeader().setVisible(False)
        style_rows(table)
        head = table.horizontalHeader()
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        head.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for c in range(1, table.columnCount()):
            head.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
            table.setColumnWidth(c, widths.get(c, FILL_WIDTH))
        table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)

    def __init__(self, manifest: dict, pack=None, set_edit: Optional[QLineEdit] = None,
                 sample_edit: Optional[QLineEdit] = None, parent=None):
        super().__init__(parent)
        self.manifest = manifest
        self._set_edit, self._sample_edit = set_edit, sample_edit
        self._syncing = False
        v = QVBoxLayout(self)
        v.setSpacing(6)
        # laid out in three sections (2026-11-26, the user: a block of text and two tables whose 'If only some rows
        # give it' columns didn't line up): the levels, beside their picture; each kind of value; single values. The
        # fill column is the last one of both tables, the same width, so the two line up.
        v.addWidget(_section(
            "Levels", "A paper is divided into groups of rows; each group holds rows -- the rows of the dataset.",
            "Every kind of value is recorded for one of three levels: the paper (the title, the authors), each group "
            "(how its experiments were set up) or each row (what was measured). The words are the same as on the "
            "General tab."))
        levels = QHBoxLayout()
        levels.setSpacing(24)
        # kinds of row (row_types.py; 2026-12-14, the user: "allow for multiple types of 'rows' and corresponding
        # 'sets of rows' to be defined for a pack"): a list; the selected kind's words and definition under it; the
        # first kind's words are the pack's own (the General tab's)
        from parameter_extractor import row_types
        self._types = [t.to_dict() | {"set_word": t.set_word, "row_word": t.row_word}
                       for t in row_types.from_manifest(manifest)]
        self._type_index = 0
        left = QVBoxLayout()
        left.setSpacing(4)
        kinds_head = QHBoxLayout()
        kinds_label = QLabel("Kinds of row:")
        kinds_label.setToolTip("Most research areas have one kind of row. Add another when papers report two kinds "
                               "of thing as rows -- e.g. experiments' samples, and materials characterised without "
                               "results -- each in groups of its own. Every row's kind is written in row_type.")
        kinds_head.addWidget(kinds_label)
        kinds_head.addStretch(1)
        self.add_type_btn = QPushButton("Add a kind of row", clicked=lambda: self._add_type())
        self.remove_type_btn = QPushButton("Remove", clicked=lambda: self._remove_type())
        kinds_head.addWidget(self.add_type_btn)
        kinds_head.addWidget(self.remove_type_btn)
        left.addLayout(kinds_head)
        from PySide6.QtWidgets import QListWidget, QPlainTextEdit
        self.types_list = QListWidget()
        left.addWidget(self.types_list)
        names = QFormLayout()
        names.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        units = manifest.get("units", {})
        self.type_name = QLineEdit(self._types[0]["name"])
        self.type_name.setToolTip("Written in every row's row_type column (right after sample_id).")
        self.group_word = QLineEdit(units.get("set", "set"))
        self.row_word = QLineEdit(units.get("sample", "sample"))
        self.type_description = QPlainTextEdit(self._types[0].get("description", ""))
        self.type_description.setPlaceholderText("What one row of this kind is -- the row plan is told it when the "
                                                 "data pack has more than one kind")
        self.type_description.setMaximumHeight(60)
        names.addRow("Its name (row_type):", self.type_name)
        names.addRow("One group of rows is called:", self.group_word)
        names.addRow("One row is called:", self.row_word)
        names.addRow("What one row is:", self.type_description)
        left.addLayout(names)
        left.addStretch(1)
        levels.addLayout(left, 2)
        self.type_name.textChanged.connect(lambda _t: self._type_edited())
        self.type_description.textChanged.connect(lambda: self._type_edited())
        for mine, theirs in ((self.group_word, set_edit), (self.row_word, sample_edit)):
            mine.textChanged.connect(lambda _t: self._type_edited())
            if theirs is not None:                    # the General tab's same words: the first kind's
                mine.textChanged.connect(lambda t, w=theirs: self._type_index == 0 and self._sync(w, t))
                theirs.textChanged.connect(lambda t, w=mine: self._general_words(w, t))
        self.types_list.currentRowChanged.connect(lambda r: self._select_type(r))
        self.picture = LevelsPicture()
        self.picture.chosen.connect(lambda i: self.types_list.setCurrentRow(i))
        picture_box = QVBoxLayout()                   # at the top, whatever the words' height
        picture_box.addWidget(self.picture)
        picture_box.addStretch(1)
        levels.addLayout(picture_box, 3)
        v.addLayout(levels)
        v.addSpacing(14)

        v.addWidget(_section(
            "What each kind of value is recorded for",
            "Recorded for: the level it belongs to. If only some rows give it: leave the others empty, or fill them "
            "in from their group or from the whole paper.",
            "A value recorded for a group is stored once when all its rows share it, and per row when they differ; "
            "one recorded for each row always stays with its row. This decides how results are arranged in the "
            "results tab named after your groups and in the nested record (JSON); the dataset table has the same "
            "values whatever you choose.\n\nFilling in: papers often state a method or condition once, for one "
            "experiment. The rows that don't give it get the value the others agree on (marked as assumed, and "
            "listed under Things to check); never filled when the rows that give it disagree."))
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Kind of value", "Comes from", "Recorded for",
                                              "If only some rows give it"])
        self.table.horizontalHeaderItem(self.K_FILL).setToolTip(
            "Papers often state a method or condition once, for one experiment. Fill in: the rows that don't give it "
            "get the value the others agree on (marked as assumed, and listed under Things to check). Never filled "
            "when the rows that give it disagree.")
        self._table_style(self.table, {self.K_FROM: 230, self.K_LEVEL: 210})
        v.addWidget(self.table, 1)
        v.addSpacing(14)

        # single columns with a setting of their own (a time that differs per row is never filled in)
        v.addWidget(_section(
            "Single values with their own setting",
            "A column that shouldn't follow its kind's setting -- e.g. a duration, which differs from row to row, is "
            "never filled in.", ""))
        self.columns = QTableWidget(0, 2)
        self.columns.setHorizontalHeaderLabels(["Value (column)", "If only some rows give it"])
        self._table_style(self.columns, {})
        self.columns.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.columns.setMaximumHeight(150)
        v.addWidget(self.columns)
        add = QHBoxLayout()
        self.new_column = QLineEdit(placeholderText="a column's name, e.g. stirring_rate_rpm")
        self.new_column.returnPressed.connect(self._add_column)
        self.add_column_btn = QPushButton("Add", clicked=self._add_column)
        self.remove_column_btn = QPushButton("Remove selected", clicked=self._remove_selected)
        add.addWidget(self.new_column, 1)
        add.addWidget(self.add_column_btn)
        add.addSpacing(12)
        add.addWidget(self.remove_column_btn)
        v.addLayout(add)
        self.fill_note = QLabel(wordWrap=True)
        mute(self.fill_note)
        v.addWidget(self.fill_note)
        v.addSpacing(6)
        # advanced: how many levels a paper's record may have (the user, 2026-11-18: four by default, an override)
        from parameter_extractor import record_tree
        self.advanced_btn = QToolButton(text="Advanced", checkable=True)
        self.advanced_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.advanced_btn.setArrowType(Qt.ArrowType.RightArrow)
        self.advanced_btn.setStyleSheet("QToolButton { border: none; font-weight: bold; }")
        self.advanced = QWidget()
        av = QFormLayout(self.advanced)
        self.level_limit = QSpinBox(minimum=record_tree.MAX_LEVELS, maximum=12)
        self.level_limit.setValue(max(int(manifest.get("level_limit") or 0), record_tree.MAX_LEVELS))
        self.level_limit.setToolTip("A paper's record has the paper, its groups and their rows -- and, where a group "
                                    "holds several separate experiments each sampled over time, a run between them "
                                    f"(four levels). Raise this only for a research area that needs more.")
        av.addRow("Most levels a paper's record may have:", self.level_limit)
        av.addRow(QLabel("<span style='color:gray'>The levels come from each paper's row plan: the paper, its "
                         "groups, a run where a group holds several experiments each sampled over time, and the "
                         "rows.</span>", textFormat=Qt.TextFormat.RichText, wordWrap=True))
        self.advanced.setVisible(False)
        self.advanced_btn.toggled.connect(lambda on: (self.advanced.setVisible(on), self.advanced_btn.setArrowType(
            Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)))
        v.addWidget(self.advanced_btn)
        v.addWidget(self.advanced)
        self._kinds: List[dict] = []
        self._column_fill: Dict[str, str] = {}
        self.fill_changed = False
        self.load(pack)
        self._list_types()

    # ---- the words ----------------------------------------------------------------------------------------------

    def combo(self, row: int, column: int, table: Optional[QTableWidget] = None) -> Optional[QComboBox]:
        """The dropdown in a cell of the kinds table (or `table`): held centred in its row (widgets.in_cell)."""
        holder = (table or self.table).cellWidget(row, column)
        return holder if isinstance(holder, QComboBox) or holder is None else holder.findChild(QComboBox)

    def _sync(self, widget: QLineEdit, text: str) -> None:
        if self._syncing or widget.text() == text:
            return
        self._syncing = True
        try:
            widget.setText(text)
        finally:
            self._syncing = False

    def _words(self):
        """The data pack's own words for a group and a row: its first kind of row's (the General tab's)."""
        first = self._types[0]
        return (first.get("set_word") or "").strip() or "set", (first.get("row_word") or "").strip() or "sample"

    # ---- kinds of row (row_types.py) -----------------------------------------------------------------------------

    def _list_types(self) -> None:
        self.types_list.blockSignals(True)
        self.types_list.clear()
        for i, t in enumerate(self._types):
            self.types_list.addItem(f"{t.get('name') or '(no name)'}" + ("  -- the usual kind" if i == 0 and
                                                                         len(self._types) > 1 else ""))
        self.types_list.setCurrentRow(self._type_index)
        self.types_list.blockSignals(False)
        row_h = max(self.types_list.sizeHintForRow(0), self.fontMetrics().height() + 4)   # as tall as its kinds
        self.types_list.setFixedHeight(row_h * min(max(len(self._types), 2), 5) + 2 * self.types_list.frameWidth() + 4)
        self.remove_type_btn.setEnabled(self._type_index > 0)

    def _select_type(self, index: int) -> None:
        if not 0 <= index < len(self._types):
            return
        self._type_index = index
        t = self._types[index]
        self._syncing_form = True
        try:
            self.type_name.setText(t.get("name", ""))
            self.group_word.setText(t.get("set_word", ""))
            self.row_word.setText(t.get("row_word", ""))
            self.type_description.setPlainText(t.get("description", ""))
        finally:
            self._syncing_form = False
        self.remove_type_btn.setEnabled(index > 0)
        self._draw()

    def _type_edited(self) -> None:
        if getattr(self, "_syncing_form", False) or not hasattr(self, "types_list"):
            return
        t = self._types[self._type_index]
        old_words = (t.get("set_word"), t.get("row_word"))
        name = self.type_name.text().strip()
        row = self.row_word.text().strip()
        if self._type_index == 0 and name == t.get("name") == old_words[1] and row != old_words[1]:
            name = row                                # the usual kind named after the row word: it follows it
            self._syncing_form = True
            try:
                self.type_name.setText(name)
            finally:
                self._syncing_form = False
        t["name"] = name
        t["set_word"] = self.group_word.text().strip()
        t["row_word"] = self.row_word.text().strip()
        t["description"] = self.type_description.toPlainText().strip()
        item = self.types_list.item(self._type_index)
        if item is not None:
            item.setText((t["name"] or "(no name)") + ("  -- the usual kind" if self._type_index == 0 and
                                                       len(self._types) > 1 else ""))
        if self._type_index == 0 and old_words != (t["set_word"], t["row_word"]):
            self._words_changed()
        else:
            self._draw()

    def _general_words(self, mine: QLineEdit, text: str) -> None:
        """The General tab changed the pack's words: the first kind's."""
        key = "set_word" if mine is self.group_word else "row_word"
        if self._type_index == 0:
            self._sync(mine, text)
        elif self._types[0].get(key) != text:
            first = self._types[0]
            if key == "row_word" and first.get("name") == first.get("row_word"):
                first["name"] = text                  # named after the row word: it follows it
                self._list_types()
            first[key] = text
            self._words_changed()

    def _add_type(self) -> None:
        from parameter_extractor import row_types
        taken = {t.get("id") for t in self._types} | {t.get("name") for t in self._types}
        n = len(self._types) + 1
        name = f"kind {n}"
        while name in taken:
            n += 1
            name = f"kind {n}"
        self._types.append({"id": row_types.slug(name), "name": name, "set_word": "group", "row_word": name,
                            "description": ""})
        self._type_index = len(self._types) - 1
        self._list_types()
        self._select_type(self._type_index)
        self.type_name.setFocus()
        self.type_name.selectAll()

    def _remove_type(self) -> None:
        if self._type_index <= 0:
            return                                    # the usual kind stays
        del self._types[self._type_index]
        self._type_index = min(self._type_index, len(self._types) - 1)
        self._list_types()
        self._select_type(self._type_index)

    def row_types(self) -> List[dict]:
        """The kinds of row as they'd be saved (the first one's words are the pack's units)."""
        from parameter_extractor import row_types
        out = []
        for i, t in enumerate(self._types):
            entry = {"id": t.get("id") or row_types.slug(t.get("name", "")), "name": t.get("name", "").strip()}
            if i:
                entry.update(set_word=t.get("set_word", ""), row_word=t.get("row_word", ""))
            if t.get("description"):
                entry["description"] = t["description"]
            out.append(entry)
        return out

    def _level_choices(self):
        group, row = self._words()
        return [("paper", "the paper"), ("set", f"each {group}"), ("sample", f"each {row}")]

    def _fill_choices(self):
        group, row = self._words()
        return [("none", "leave the others empty"), ("set", f"fill in from its {group} (or figure / table)"),
                ("paper", "fill in across the paper")]

    def _words_changed(self) -> None:
        for r in range(self.table.rowCount()):
            for col, choices in ((self.K_LEVEL, self._level_choices()), (self.K_FILL, self._fill_choices())):
                combo = self.combo(r, col)
                if combo is not None:
                    for i, (_v, text) in enumerate(choices):
                        combo.setItemText(i, text)
        for r in range(self.columns.rowCount()):
            combo = self.combo(r, self.V_FILL, self.columns)
            if combo is not None:
                for i, (_v, text) in enumerate(self._fill_choices()):
                    combo.setItemText(i, text)
        self._draw()

    # ---- the kinds of value ---------------------------------------------------------------------------------------

    def load(self, pack=None) -> None:
        """The pack's categories as saved (its modules' and the shared ones included), each with its level here."""
        from parameter_extractor import variable_categories as vc
        own = {c.get("id"): c for c in self.manifest.get("variable_categories", [])}
        chosen = dict(self.manifest.get("category_levels") or {})
        module_of: Dict[str, str] = {}
        cats = []
        if pack is not None:
            for mod in getattr(pack, "modules", []) or []:
                for c in mod.manifest.variable_categories:
                    module_of.setdefault(c.get("id"), mod.label)
            try:
                cats = [c for c in vc.categories(pack) if c.id not in RESERVED]
            except Exception:                         # noqa: BLE001 -- a pack that can't load: its own only
                cats = []
        if not cats:
            cats = [vc.VariableCategory(**c) for c in own.values()]
        from parameter_extractor.calculators import shared_values
        fills, self._column_fill = {}, {}
        self._patterns = False
        if pack is not None:
            fills, self._column_fill = shared_values.fill_choices(pack)
            legacy = not shared_values.uses_fill_settings(pack.own_manifest)
            self._patterns = legacy and any((pack.manifest.shared_columns or {}).get("patterns") or
                                            (pack.manifest.group_columns or {}).get("patterns") for _ in [0])
        self._kinds = []
        for c in cats:
            if c.id in own:
                origin, default = "this data pack", own[c.id].get("level", "")
            elif c.id in module_of:
                origin, default = f"module: {module_of[c.id]}", c.level
            else:
                origin, default = "every data pack (shared)", c.level
            self._kinds.append({"id": c.id, "label": c.label, "description": c.description, "origin": origin,
                                "own": c.id in own, "default": default or "sample",
                                "level": chosen.get(c.id) or (own[c.id].get("level") if c.id in own else "")
                                or default or "sample",
                                "fill": fills.get(c.id) or "none"})
        self._fill()
        self._fill_columns()

    # ---- one kind of value, from the Columns tab's category panel (gui/category_panel.py) ----------------------------

    def kind(self, cid: str) -> Optional[dict]:
        """A kind of value's entry here (id, label, level, fill, origin, own, ...), or None."""
        return next((k for k in self._kinds if k["id"] == cid), None)

    def level_choices(self):
        return self._level_choices()

    def fill_choices(self):
        return self._fill_choices()

    def fills_by_patterns(self) -> bool:
        """An older pack choosing the values to fill in by name patterns: its fill settings are edited in pack.json."""
        return self._patterns

    def set_kind(self, cid: str, **values) -> None:
        """Change a kind of value's level, fill or label here (the table follows)."""
        k = self.kind(cid)
        if k is None:
            return
        if "fill" in values and values["fill"] != k["fill"]:
            self.fill_changed = True
        k.update({f: v for f, v in values.items() if f in ("level", "fill", "label")})
        self._fill()

    def add_kind(self, cid: str, label: str) -> None:
        """A kind of value the pack has just been given (recorded for each row, not filled in)."""
        if self.kind(cid) is None:
            self._kinds.append({"id": cid, "label": label, "description": "", "origin": "this data pack",
                                "own": True, "default": "sample", "level": "sample", "fill": "none"})
            self._fill()

    def remove_kind(self, cid: str) -> None:
        self._kinds = [k for k in self._kinds if k["id"] != cid]
        self._fill()

    def _fill(self) -> None:
        clear_cell_widgets(self.table)                 # refilled in an open window: the old ones away now
        self.table.setRowCount(len(self._kinds))
        for r, k in enumerate(self._kinds):
            name = QTableWidgetItem(k["label"])
            name.setFlags(Qt.ItemFlag.ItemIsEnabled)
            name.setToolTip(k["description"] or k["id"])
            self.table.setItem(r, self.K_NAME, name)
            origin = QTableWidgetItem(k["origin"])
            origin.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(r, self.K_FROM, origin)
            combo = QComboBox()
            for lv, text in self._level_choices():
                combo.addItem(text, lv)
            combo.setCurrentIndex(max(combo.findData(k["level"]), 0))
            combo.currentIndexChanged.connect(lambda _i, r=r, c=combo: self._moved(r, c.currentData()))
            self.table.setCellWidget(r, self.K_LEVEL, _in_cell(combo))
            fill = QComboBox()
            for f, text in self._fill_choices():
                fill.addItem(text, f)
            fill.setCurrentIndex(max(fill.findData(k["fill"]), 0))
            fill.currentIndexChanged.connect(lambda _i, r=r, c=fill: self._fill_set(r, c.currentData()))
            fill.setEnabled(not self._patterns)
            self.table.setCellWidget(r, self.K_FILL, _in_cell(fill))
        self.fill_note.setText("This data pack chooses the values to fill in by name patterns (pack.json "
                               "shared_columns / group_columns): edit them there." if self._patterns else "")
        self._draw()

    def _fill_set(self, row: int, fill: str) -> None:
        self._kinds[row]["fill"] = fill
        self.fill_changed = True

    def _fill_columns(self) -> None:
        clear_cell_widgets(self.columns)               # refilled in an open window: the old ones away now
        self.columns.setRowCount(len(self._column_fill))
        for r, (column, fill) in enumerate(sorted(self._column_fill.items())):
            name = QTableWidgetItem(column)
            name.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.columns.setItem(r, self.V_NAME, name)
            combo = QComboBox()
            for f, text in self._fill_choices():
                combo.addItem(text, f)
            combo.setCurrentIndex(max(combo.findData(fill), 0))
            combo.currentIndexChanged.connect(lambda _i, col=column, c=combo: self._column_set(col, c.currentData()))
            combo.setEnabled(not self._patterns)
            self.columns.setCellWidget(r, self.V_FILL, _in_cell(combo))
        self.remove_column_btn.setEnabled(not self._patterns)

    def _column_set(self, column: str, fill: str) -> None:
        self._column_fill[column] = fill
        self.fill_changed = True

    def _remove_column(self, column: str) -> None:
        self._column_fill.pop(column, None)
        self.fill_changed = True
        self._fill_columns()

    def _remove_selected(self) -> None:
        for r in sorted({i.row() for i in self.columns.selectedIndexes()}, reverse=True):
            item = self.columns.item(r, self.V_NAME)
            if item is not None:
                self._column_fill.pop(item.text(), None)
                self.fill_changed = True
        self._fill_columns()

    def _add_column(self) -> None:
        column = self.new_column.text().strip()
        if not column or self._patterns:
            return
        self._column_fill.setdefault(column, "none")
        self.fill_changed = True
        self.new_column.clear()
        self._fill_columns()

    def _moved(self, row: int, level: str) -> None:
        self._kinds[row]["level"] = level
        self._draw()

    def _draw(self) -> None:
        """The picture: the levels, nested, each with the kinds of value recorded for it; a pack with several kinds of
        row has one column per kind inside the paper."""
        if not hasattr(self, "picture"):
            return
        at = {lv: [k["label"] for k in self._kinds if k["level"] == lv] for lv in ("paper", "set", "sample")}
        def listed(kinds: List[str]) -> str:
            return ", ".join(kinds) if kinds else "nothing recorded here"
        several = len(self._types) > 1
        branches = []
        for t in self._types:
            group = (t.get("set_word") or "").strip() or "group"
            row = (t.get("row_word") or "").strip() or "row"
            tag = f" ({t.get('name')})" if several and t.get("name") else ""
            branches.append([(f"Each {group}{tag}", listed(at["set"])),
                             (f"Each {row} (one row of the dataset)", listed(at["sample"]))])
        self.picture.set_branches([("The paper", listed(at["paper"]))], branches,
                                  [t.get("name", "") for t in self._types], self._type_index)

    # ---- saving -------------------------------------------------------------------------------------------------

    def store(self, manifest: dict) -> None:
        """The choices into the manifest: a pack's own category keeps its level in its entry; another category's level
        for this pack goes into category_levels when it differs from the category's own."""
        from parameter_extractor import record_tree
        if self.level_limit.value() > record_tree.MAX_LEVELS:
            manifest["level_limit"] = self.level_limit.value()
        else:
            manifest.pop("level_limit", None)
        types = self.row_types()
        usual = types[0]
        if len(types) > 1 or usual.get("description") or usual["name"] != self._words()[1]:
            manifest["row_types"] = types
        else:
            manifest.pop("row_types", None)          # one kind named after the row word: nothing to say
        own = {c.get("id"): c for c in manifest.get("variable_categories", [])}
        levels = {}
        for k in self._kinds:
            if k["id"] in own:
                if k["level"] == "sample":
                    own[k["id"]].pop("level", None)
                else:
                    own[k["id"]]["level"] = k["level"]
            elif k["level"] != k["default"]:
                levels[k["id"]] = k["level"]
        if levels:
            manifest["category_levels"] = levels
        else:
            manifest.pop("category_levels", None)
        if not self.fill_changed or self._patterns:   # an older pack's lists stay as they are until a fill changes
            return
        fills = {}
        for k in self._kinds:
            if k["id"] in own:
                if k["fill"] in ("set", "paper"):
                    own[k["id"]]["fill"] = k["fill"]
                else:
                    own[k["id"]].pop("fill", None)
            elif k["fill"] in ("set", "paper"):
                fills[k["id"]] = k["fill"]
        for key, value in (("category_fill", fills), ("fill_columns", dict(sorted(self._column_fill.items())))):
            if value:
                manifest[key] = value
            else:
                manifest.pop(key, None)
        manifest.pop("shared_columns", None)          # replaced by the settings above
        manifest.pop("group_columns", None)
