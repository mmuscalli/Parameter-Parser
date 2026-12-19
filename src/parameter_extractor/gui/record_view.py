"""
The results by experiment: the run's data in its structure, easy to read and to correct without knowing the app.

The paper's record (record_tree.py, <paper>_record.json) as the paper reads: on the left the paper, its sets (the pack's
word: 'experiment set', 'planetary system') and their rows ('sample', 'planet'), each with its label from the paper and
how many things to check it has; on the right everything that applies to the one selected, grouped by kind of value
(conditions, products, ...), each with a name in words, its amount and unit, and what it's recorded for -- this sample,
or its set ('all 3 samples'), or the paper; below, where the selected value came from.

Double-click an amount to correct it: a value shared by several rows asks whether to change it for all of them or only
for the rows under the selection. Right-click a corrected value to undo it. Corrections go through corrections.py like
the table's (the CSVs, the record and corrections.json together), so both tabs always show the same data.
"""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import QPoint, QPointF, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPalette, QPen
from PySide6.QtWidgets import (QAbstractItemView, QHeaderView, QInputDialog, QLabel, QMenu, QMessageBox, QSplitter,
                               QStyledItemDelegate, QTextBrowser, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

NODE_ROLE = Qt.ItemDataRole.UserRole
VALUE_ROLE = Qt.ItemDataRole.UserRole + 1
# a record made here for a run from before records existed: from its observations file and row plan
MADE_FROM = "observations and row plan"
TIER_ROLE = Qt.ItemDataRole.UserRole + 2      # how strongly an item is set off from the one above it (TIERS)

# Space above and below an item's text and the line over it, by how high it stands (levels
# divided more clearly the higher they are; a level's name close to what it holds; the rows themselves as before).
# tier: (space above the text, space below it, line width, line opacity). The values panel's headings use the set's.
TIERS = {"paper": (14, 3, 2, 150), "set": (8, 1, 1, 90), "run": (4, 1, 1, 45), "row": (0, 0, 0, 0), "note": (6, 0, 0, 0)}
# below the last row before a line: about the space between that line and the next item's text
BLOCK_END = {"paper": 10, "set": 7, "run": 3}


def _tier_name(index) -> str:
    return index.sibling(index.row(), 0).data(TIER_ROLE) or "row"


def _next_shown(view, index):
    """The item drawn right below this one: its first child when it's open, else the next one at its level or
    further up."""
    first = index.sibling(index.row(), 0)
    model = first.model()
    if model.rowCount(first) and view.isExpanded(first):
        return model.index(0, 0, first)
    while first.isValid():
        nxt = first.sibling(first.row() + 1, 0)
        if nxt.isValid():
            return nxt
        first = first.parent()
    return first


def tier_pads(view, index) -> tuple:
    """(space above the text, space below it) for a row: its tier's, and room before the line under it when the
    next row starts a block."""
    tier = _tier_name(index)
    top, bottom = TIERS.get(tier, TIERS["row"])[:2]
    if index.row() == 0 and not index.parent().isValid():
        top = min(top, 2)                              # the tree's first row: nothing above it
    nxt = _next_shown(view, index)
    if nxt.isValid():
        bottom += BLOCK_END.get(_tier_name(nxt), 0)
    return top, bottom


class TierDelegate(QStyledItemDelegate):
    """Rows of a tree a little taller and with a line over them by their tier (TIER_ROLE on the first column, TIERS):
    the text sits in the row's middle part (more space above than below), the line at the top of the row across
    every column, none over the tree's first row; a row before a new block keeps room above that block's line."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        top, bottom = tier_pads(self.view, index)
        return QSize(size.width(), size.height() + top + bottom)

    def paint(self, painter, option, index):
        from PySide6.QtWidgets import QStyle, QStyleOptionViewItem
        top, bottom = tier_pads(self.view, index)
        full = QRect(option.rect)
        if option.state & QStyle.StateFlag.State_Selected:      # the whole row highlighted, padding too
            group = QPalette.ColorGroup.Active if option.state & QStyle.StateFlag.State_Active \
                else QPalette.ColorGroup.Inactive                  # grey when the list isn't focused, as the row
            painter.fillRect(full, option.palette.color(group, QPalette.ColorRole.Highlight))
        inner = QStyleOptionViewItem(option)
        inner.rect = full.adjusted(0, top, 0, -bottom)
        super().paint(painter, inner, index)
        _t, _b, width, alpha = TIERS.get(_tier_name(index), TIERS["row"])
        if not width or (index.row() == 0 and not index.parent().isValid()):
            return
        color = QColor(option.palette.color(QPalette.ColorRole.Text))
        color.setAlpha(alpha)
        painter.save()
        painter.setPen(QPen(color, width))
        y = full.top() + width / 2
        left = 0 if index.column() == 0 else full.left()       # under the branch arrows too
        painter.drawLine(QPointF(left, y), QPointF(full.right() + 1, y))
        painter.restore()


class TierTree(QTreeWidget):
    """A tree whose branch arrows sit level with their item's text (TierDelegate moves the text off the row's
    middle)."""

    def drawBranches(self, painter, rect, index):
        top, bottom = tier_pads(self, index)
        if self.selectionModel() is not None and self.selectionModel().isSelected(index):
            group = QPalette.ColorGroup.Active if self.hasFocus() and self.isActiveWindow() \
                else QPalette.ColorGroup.Inactive                  # the same colour as the rest of the row
            painter.fillRect(rect, self.palette().color(group, QPalette.ColorRole.Highlight))
        super().drawBranches(painter, rect.adjusted(0, top, 0, -bottom), index)


def _cap(word: str) -> str:
    return word[:1].upper() + word[1:]


def plural(word: str, n: int = 2) -> str:
    if n == 1:
        return word
    return word + ("es" if word.endswith(("s", "x", "ch", "sh")) else "s")


def _a(word: str) -> str:
    return ("an " if word[:1].lower() in "aeiou" else "a ") + word


def _text(value) -> str:
    """A value as the dataset writes it (the CSV's text): what corrections compare with."""
    return "" if value is None else str(value)


class RecordView(QWidget):
    """The Experiment sets tab (its title follows the data pack: see title_for)."""
    corrected = Signal()                       # a value was corrected or a correction undone: refresh the table

    def __init__(self, parent=None):
        super().__init__(parent)
        self.result = None
        self.registry_path: Optional[Path] = None
        self._data: Optional[dict] = None
        self._paper = None
        self._parent: Dict[int, object] = {}
        self._filling = False
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 0)
        self.intro = QLabel(wordWrap=True, textFormat=Qt.TextFormat.RichText)
        v.addWidget(self.intro)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.tree = TierTree()
        self.tree.setHeaderHidden(True)
        self.tree.currentItemChanged.connect(lambda cur, _prev: self._show_node(cur))
        self.tree.setItemDelegate(TierDelegate(self.tree))
        split.addWidget(self.tree)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        self.heading = QLabel(wordWrap=True, textFormat=Qt.TextFormat.RichText)
        rv.addWidget(self.heading)
        self.values = TierTree()
        self.values.setHeaderLabels(["Value", "Amount", "Unit", "Recorded for"])
        self.values.setRootIsDecorated(False)
        self.values.setItemDelegate(TierDelegate(self.values))
        self.values.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)   # kept to the pixel (_anchor)
        self.values.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.values.itemDoubleClicked.connect(self._start_edit)
        self.values.itemChanged.connect(self._edited)
        self.values.currentItemChanged.connect(lambda cur, _prev: self._show_source(cur))
        self.values.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.values.customContextMenuRequested.connect(self._menu)
        head = self.values.header()
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        head.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for i in (2, 3):
            head.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        self.values.setColumnWidth(0, 300)
        vsplit = QSplitter(Qt.Orientation.Vertical)    # the values get most of the room; drag to change it
        vsplit.addWidget(self.values)
        self.source = QTextBrowser(placeholderText="Select a value to see where in the paper it came from.")
        self.source.setMinimumHeight(48)
        vsplit.addWidget(self.source)
        vsplit.setStretchFactor(0, 4)
        vsplit.setStretchFactor(1, 1)
        rv.addWidget(vsplit, 1)
        split.addWidget(right)
        split.setSizes([330, 700])
        v.addWidget(split, 1)

    # ---- the record ---------------------------------------------------------------------------------------------

    @staticmethod
    def title_for(pack) -> str:
        """The tab's title: the pack's word for a set, plural ('Experiment sets', 'Planetary systems')."""
        from parameter_extractor import record_tree
        try:
            word = record_tree.levels(pack)[1].label if len(record_tree.levels(pack)) > 2 else "experiment"
        except Exception:                             # noqa: BLE001
            word = "experiment set"
        return _cap(plural(word))

    def show_result(self, result, registry_path: Optional[Path] = None) -> None:
        self.result, self.registry_path = result, registry_path
        self._load()
        self._fill()

    def _load(self) -> None:
        """The run's record: <paper>_record.json, or -- a run from before it existed -- made from its observations
        file (an opened folder: the run's own record of every value, corrections included) or its rows, and written
        into the run's folder with its corrections marked (so later corrections reach it)."""
        from parameter_extractor import packs, record_tree
        r = self.result
        path = getattr(r, "record_path", None)
        data = json.loads(Path(path).read_text(encoding="utf-8")) if path and Path(path).is_file() else None
        # a record this tab made for an older run before it read the run's row plan (no labels, no runs): made again
        obs = getattr(r, "observations_path", None)
        if data is not None and "app_version" not in data and data.get("made_from") != MADE_FROM \
                and getattr(r, "run_dir", None) and obs and Path(obs).is_file():
            data = None
        self._data = data if data is not None else self._make_record()
        self._paper = record_tree.from_json(self._data)
        self._parent = {}
        self._facet_of: Dict[str, str] = {}

        def walk(node, d):
            for facet, values in d.get("facets", {}).items():
                for column in values:
                    self._facet_of[column] = facet
            for child, cd in zip(node.children, d.get("children", [])):
                self._parent[id(child)] = node
                walk(child, cd)
        walk(self._paper, self._data["paper"])
        self._facet_labels = {f["id"]: f.get("label", f["id"]) for f in self._data.get("facets", [])}
        self._facet_order = [f["id"] for f in self._data.get("facets", [])]
        self._words = [lv["label"] for lv in self._data.get("levels", [])]
        levels = self._data.get("levels", [])
        self._alone = levels[-1].get("alone", "") if levels else ""       # a row outside a run ('planet')
        self._run_level = next((i for i, lv in enumerate(levels) if lv["id"] == "run"), None)

    def _make_record(self) -> dict:
        import csv
        from parameter_extractor import corrections as corr, packs, record_tree
        from parameter_extractor.column_order import ColumnOrder
        from parameter_extractor.ingestion.observations import read_observations_csv, rows_to_observations
        r = self.result
        pack = packs.available().get(getattr(r, "pack", "") or "") or packs.current()
        order = ColumnOrder(pack=pack, chosen={a["column"]: a.get("category", "") for a in r.accepted_variables})
        facets = record_tree.Facets(order, record_tree.levels(pack))
        obs_path = getattr(r, "observations_path", None)
        if obs_path and Path(obs_path).is_file():
            entries = {}
            if r.csv_path and Path(r.csv_path).is_file():
                with open(r.csv_path, newline="", encoding="utf-8") as f:
                    entries = {row.get("full_id", ""): row.get("entry_number", "") for row in csv.DictReader(f)}
            observations = read_observations_csv(Path(obs_path), {k: v for k, v in entries.items() if v})
        elif r.rows and not hasattr(r.rows[0], "model_dump"):       # an old folder's saved rows, no observations
            from parameter_extractor.ingestion.observations import Observation, _typed
            observations = [Observation(full_id=row.full_id, set_id=row.set_id, sample_id=row.sample_id,
                                        entry_number=i, column=c, value=_typed(str(v)))
                            for i, row in enumerate(r.rows, 1) for c, v in row.values.items()
                            if v not in ("", None) and c not in ("full_id", "set_id", "sample_id", "entry_number")]
        else:
            observations = rows_to_observations(r.rows)
        labels, runs = {}, {}
        plan_file = Path(r.run_dir) / "structure_planner.output.json" if r.run_dir else None
        if plan_file is not None and plan_file.is_file():      # the run's own row plan: labels and runs
            try:
                from parameter_extractor.schemas.structure_plan import StructurePlan
                plan = StructurePlan.model_validate_json(plan_file.read_text(encoding="utf-8"))
                from parameter_extractor.calculators.plan_checks import merge_product_rows
                merge_product_rows(plan)          # the plan the steps read (the saved one is the model's)
                labels = record_tree.plan_labels(plan, observations)
                runs = record_tree.plan_runs(plan, observations, bool(getattr(pack.manifest, "runs_from_labels", False)))
            except Exception:                         # noqa: BLE001 -- labels are a courtesy
                labels, runs = {}, {}
        if runs:
            facets = record_tree.Facets(order, record_tree.levels(pack, runs=True))
        data = record_tree.to_json(record_tree.build(observations, facets, labels, runs), facets,
                                   {"paper": r.paper_id, "data_pack": pack.id, "made_from": MADE_FROM})
        if r.run_dir and Path(r.run_dir).is_dir() and r.csv_path:
            r.record_path = Path(r.csv_path).with_name(Path(r.csv_path).name.replace("_extracted.csv", "_record.json"))
            r.record_path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            fixes = corr.load(r.run_dir)
            if fixes:                                  # marked as corrected, with the extracted value beside them
                corr._write_record(r.record_path, [(c, True) for c in fixes.values()])
                data = json.loads(r.record_path.read_text(encoding="utf-8"))
        return data

    # ---- the tree on the left -----------------------------------------------------------------------------------

    def _rows_under(self, node) -> List:
        if not node.children:
            return [node]
        return [leaf for c in node.children for leaf in self._rows_under(c)]

    def _flags(self, node) -> int:
        flags = getattr(self.result, "row_flags", {}) or {}
        return sum(len(flags.get(leaf.id, [])) for leaf in self._rows_under(node))

    def _word(self, node) -> str:
        if not node.children and self._alone:          # a row: 'fit solution' within a run, 'planet' outside one
            parent = self._parent.get(id(node))
            if parent is None or parent.level != self._run_level:
                return self._alone
        return self._words[node.level] if node.level < len(self._words) else "item"

    def _tier(self, node) -> str:
        if not node.children:
            return "row"
        if node.level == 0:
            return "paper"
        return "run" if node.level == self._run_level else "set"

    def _rows_word(self, node) -> str:
        """What the rows under a node are called: their one word, or 'row' when they're called differently."""
        words = {self._word(leaf) for leaf in self._rows_under(node)}
        return words.pop() if len(words) == 1 else "row"

    def _rows_text(self, node) -> str:
        n = len(self._rows_under(node))
        return f"{n} {plural(self._rows_word(node), n)}"

    def _title(self) -> str:
        meta = self._paper.values.get("paper_title")
        return str(meta["value"]) if meta else (self._data.get("paper") or {}).get("id", "") or "this paper"

    def _fill(self, keep: Optional[str] = None) -> None:
        self._filling = True
        try:
            self.tree.clear()
            paper = self._paper
            rows = self._rows_under(paper)
            set_word = self._words[1] if len(self._words) > 2 else ""
            row_word = self._rows_word(paper)
            sets = paper.children if set_word else []
            top = QTreeWidgetItem([f"Paper: {self._title()}"])
            top.setData(0, NODE_ROLE, paper)
            top.setData(0, TIER_ROLE, "paper")
            bold = QFont()
            bold.setBold(True)
            top.setFont(0, bold)
            self.tree.addTopLevelItem(top)
            current = top
            def add(parent_item, node):                # any depth: a set, its runs (if any), their samples
                found = None
                for i, child in enumerate(node.children, 1):
                    item = self._node_item(child, i)
                    parent_item.addChild(item)
                    if keep == child.id:
                        found = item
                    found = add(item, child) or found
                    item.setExpanded(len(rows) <= 60)
                return found
            current = add(top, paper) or current
            top.setExpanded(True)
            if sets:
                what = f"the paper, its {len(sets)} {plural(set_word, len(sets))} and their {self._rows_text(paper)}"
                shared = f"A value recorded for {_a(set_word)} applies to every {row_word} in it."
            else:
                what = f"the paper and its {self._rows_text(paper)}"
                shared = ""
            self.intro.setText(
                f"<b>{html.escape(_cap(what))}.</b> {html.escape(shared)} <span style='color:gray'>Select one to see "
                f"its values; double-click an amount to correct it.</span>")
            self.tree.setCurrentItem(current)
        finally:
            self._filling = False
        self._show_node(self.tree.currentItem())

    def _node_item(self, node, n: int) -> QTreeWidgetItem:
        word = _cap(self._word(node))
        label = node.label
        if not label and node.children:              # not named by the row plan (a figure's rows): described
            from parameter_extractor import record_tree
            label = record_tree.describe_set(node, (self._data or {}).get("data_pack", ""))
        if label and label.lower().startswith(word.lower()):
            text = label                              # it names itself ('Run 13'): no 'Run 1: Run 13'
        else:
            text = f"{word} {n}" + (f": {label}" if label else "")
        if node.children:
            text += f"  ({self._rows_text(node)})"
        flags = self._flags(node)
        if flags:
            text += f"  -- {flags} to check"
        item = QTreeWidgetItem([text])
        item.setData(0, NODE_ROLE, node)
        item.setData(0, TIER_ROLE, self._tier(node))
        item.setToolTip(0, f"{word} {node.id}" + (f" -- {flags} thing(s) to check (Things to check tab)" if flags
                                                  else ""))
        return item

    # ---- the values on the right ---------------------------------------------------------------------------------

    def _ancestors(self, node) -> List:
        """The node and the nodes above it, from the paper down."""
        out = [node]
        while id(out[0]) in self._parent:
            out.insert(0, self._parent[id(out[0])])
        return out

    def _seen(self, payload: dict, selected) -> dict:
        """A value as the selection has it: a row its own copy (stated, or assumed from the other rows)."""
        from parameter_extractor import record_tree
        return record_tree.resolve(payload, selected.id) if not selected.children else payload

    def _recorded_for(self, holder, selected, payload: Optional[dict] = None) -> str:
        from parameter_extractor import record_tree
        n = len(self._rows_under(holder))
        row_word = self._word(selected) if not selected.children else self._rows_word(holder)
        payload = payload or {}
        mine = self._seen(payload, selected)
        if not selected.children and record_tree._is_assumed(mine):
            return f"this {row_word} -- assumed: the others state it, this one doesn't"
        if holder is selected and not holder.children:
            return f"this {row_word}"
        if holder.level == 0:
            text = f"the paper (every {row_word})" if n > 1 else "the paper"
        else:
            text = f"{'this' if holder is selected else 'its'} {self._word(holder)} (all {self._rows_text(holder)})"
        assumed = payload.get(record_tree.ASSUMED)
        if assumed and selected.children:
            k = len([r for r in assumed["rows"] if r in {x.id for x in self._rows_under(selected)}])
            if k:
                text += f" -- assumed for {k} of them"
        return text

    def _show_node(self, item) -> None:
        if self._filling or item is None or self._paper is None:
            return
        from parameter_extractor import column_labels
        node = item.data(0, NODE_ROLE)
        pack_id = self._data.get("data_pack", "")
        anchor = self._anchor()
        self._filling = True
        try:
            self.values.clear()
            self.source.clear()
            word = _cap(self._word(node))
            n_rows = len(self._rows_under(node))
            row_word = self._word(node) if not node.children else self._rows_word(node)
            if node.level == 0:
                lead = f"<b>The paper</b>: {html.escape(self._title())}"
                note = f"Values recorded once for the whole paper; select a {html.escape(self._words[1] if len(self._words) > 2 else row_word)} for more."
            elif node.children:
                lead = f"<b>{html.escape(word)}</b>" + (f": {html.escape(node.label)}" if node.label else "")
                note = (f"{self._rows_text(node)}. Shown: what applies to all of them; what differs "
                        f"between them is listed under each {html.escape(row_word)}.")
            else:
                lead = f"<b>{html.escape(word)}</b>" + (f": {html.escape(node.label)}" if node.label else "")
                note = f"Everything recorded for this {html.escape(row_word)}, with what it shares with others."
            self.heading.setText(f"{lead}<br><span style='color:gray'>{note}</span>")
            holders = self._ancestors(node)
            on_paper = len(self._paper.values) if node.level > 0 else 0
            if node.level > 0:                       # the paper's own values are shown on the paper only
                holders = holders[1:]
            entries = [(column, payload, holder) for holder in holders for column, payload in holder.values.items()
                       if column != "run"]            # the run is the tree's own item ('Run 13')
            groups: Dict[str, list] = {}
            for e in entries:
                groups.setdefault(self._facet_of.get(e[0], "other"), []).append(e)
            bold = QFont()
            bold.setBold(True)
            set_word = self._words[1] if len(self._words) > 2 else "set"
            labels = dict(self._facet_labels, row=f"What {'this' if node.level == 1 else 'its'} {set_word} varies",
                          provenance="Notes on how it was read")
            for facet in sorted(groups, key=lambda f: self._facet_order.index(f) if f in self._facet_order else 10**6):
                head = QTreeWidgetItem([labels.get(facet, _cap(facet))])
                head.setData(0, TIER_ROLE, "set")              # a kind of value: set off like a set on the left
                head.setFont(0, bold)
                head.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.values.addTopLevelItem(head)
                head.setFirstColumnSpanned(True)
                for column, held, holder in groups[facet]:
                    payload = self._seen(held, node)
                    name = column_labels.readable(column, pack_id)
                    corrected = bool(payload.get("corrected"))
                    shown = _text(payload.get("value"))
                    if column == "set_independent_variable":     # a column's name: in words
                        shown = ", ".join(column_labels.readable(c.strip(), pack_id) for c in shown.split(",") if c)
                    shown_unit = payload.get("unit", "") or column_labels.unit(column, pack_id)   # archive labels
                    item = QTreeWidgetItem([name, shown, shown_unit,
                                            self._recorded_for(holder, node, held)])
                    item.setData(0, VALUE_ROLE, (column, holder))
                    item.setToolTip(0, column)
                    if self._correctable(column):
                        item.setToolTip(1, "Double-click to correct" + (" (corrected: right-click to undo)"
                                                                       if corrected else ""))
                        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
                    else:
                        item.setToolTip(1, "Worked out by the app from the other values: correct those instead")
                    if corrected:
                        f = item.font(1)
                        f.setItalic(True)
                        item.setFont(1, f)
                        item.setText(3, item.text(3) + " -- corrected")
                    if holder is not node:
                        item.setForeground(3, self.palette().placeholderText())
                    if "assumed" in item.text(3):              # not stated for (all of) it: shown lighter
                        item.setForeground(1, self.palette().placeholderText())
                    self.values.addTopLevelItem(item)
            if not entries:
                self.values.addTopLevelItem(QTreeWidgetItem([f"Nothing recorded for this {self._word(node)} "
                                                             f"itself: see its {plural(row_word)}."]))
            if on_paper:
                note = QTreeWidgetItem([f"Also {on_paper} value{'s' if on_paper != 1 else ''} recorded for the whole "
                                        f"paper (title, authors, ...): select the paper to see them."])
                note.setForeground(0, self.palette().placeholderText())
                note.setData(0, TIER_ROLE, "note")
                note.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.values.addTopLevelItem(note)
                note.setFirstColumnSpanned(True)
        finally:
            self._filling = False
        self._scroll_to(anchor)

    # ---- the values panel keeps its place from one sample to the next, so the same part can be compared without
    # scrolling again -------------------------------------------------------------------------------------------------

    def _anchor(self) -> Optional[tuple]:
        """What the values panel shows at its top: (column or None, its kind of value's heading, pixels above the
        top). None when it is at the top (it stays there)."""
        if self.values.verticalScrollBar().value() == 0:
            return None
        item = self.values.itemAt(QPoint(4, 1))
        if item is None:
            return None
        held = item.data(0, VALUE_ROLE)
        heading = item
        i = self.values.indexOfTopLevelItem(item)
        while heading is not None and heading.data(0, TIER_ROLE) != "set" and i > 0:
            i -= 1
            heading = self.values.topLevelItem(i)
        return (held[0] if held else None, heading.text(0) if heading is not None else "",
                self.values.visualItemRect(item).top())

    def _scroll_to(self, anchor: Optional[tuple]) -> None:
        """The same value at the same height as before -- else the start of the same kind of value; else the top."""
        if anchor is None:
            return
        column, heading, offset = anchor
        items = [self.values.topLevelItem(i) for i in range(self.values.topLevelItemCount())]
        target = next((it for it in items if column and (it.data(0, VALUE_ROLE) or (None,))[0] == column), None) \
            or next((it for it in items if it.data(0, TIER_ROLE) == "set" and it.text(0) == heading), None)
        if target is None:
            return
        self.values.doItemsLayout()                  # the rows' places, before the panel is next drawn
        bar = self.values.verticalScrollBar()
        same = not column or target.data(0, VALUE_ROLE) is not None     # the very row: at its old height too
        bar.setValue(bar.value() + self.values.visualItemRect(target).top() - (offset if same else 0))

    def _show_source(self, item) -> None:
        if item is None or item.data(0, VALUE_ROLE) is None:
            self.source.clear()
            return
        from parameter_extractor import column_labels
        column, holder = item.data(0, VALUE_ROLE)
        node = self.tree.currentItem().data(0, NODE_ROLE)
        p = self._seen(holder.values.get(column, {}), node)
        parts = [f"<b>{html.escape(column_labels.readable(column, self._data.get('data_pack', '')))}</b> "
                 f"<span style='color:gray'>(column {html.escape(column)})</span>"]
        about = column_labels.description(column, self._data.get("data_pack", ""))
        if about:
            parts.append(f"<span style='color:gray'>{html.escape(about)}</span>")
        where = ", ".join(x for x in (p.get("source", ""), f"page {p['page']}" if p.get("page") else "") if x)
        if where:
            parts.append(f"<b>From:</b> {html.escape(where)}")
        if p.get("quote"):
            check = {"yes": "found word for word in the paper", "table image": "read from the table's image",
                     "no": "the model's wording -- not found in the paper's text"}.get(p.get("quote_in_paper", ""), "")
            parts.append(f"<b>Quote:</b> <i>“{html.escape(str(p['quote']))}”</i>"
                         + (f" <span style='color:gray'>({check})</span>" if check else ""))
        if p.get("confidence"):
            parts.append(f"<b>Confidence:</b> {html.escape(str(p['confidence']))}")
        from parameter_extractor import record_tree
        row_word = self._word(node) if not node.children else self._rows_word(node)
        if record_tree._is_assumed(p):
            parts.append(f"<b>Assumed</b>: the paper doesn't state it for this {html.escape(row_word)}; the "
                         f"{html.escape(plural(row_word))} around it that do all give this value, so it is assumed "
                         f"the same (flagged under Things to check). Correct it if the paper says otherwise.")
        elif record_tree.ASSUMED in p and node.children:
            k = len(p[record_tree.ASSUMED]["rows"])
            parts.append(f"<b>Assumed for {k} {html.escape(plural(row_word, k))}</b> that don't state it: the "
                         f"others all give this value.")
        if p.get("origin"):
            parts.append(f"<span style='color:gray'>Found by: {html.escape(str(p['origin']))}</span>")
        if p.get("corrected"):
            parts.append(f"<b>Corrected</b> by you (extracted: {html.escape(_text(p.get('extracted_value')) or 'empty')}"
                         f"){': ' + html.escape(p['corrected'][5:]) if str(p['corrected']).startswith('yes: ') else ''}")
        self.source.setHtml("<br>".join(parts))

    # ---- correcting ----------------------------------------------------------------------------------------------

    def _correctable(self, column: str) -> bool:
        """Values the reviewer may change: not the row's ids, what a set varies or the reading notes (worked out
        from the other values)."""
        from parameter_extractor import corrections as corr
        return column not in corr.FIXED_COLUMNS and self._facet_of.get(column) not in ("row", "provenance")

    def _start_edit(self, item, column: int) -> None:
        data = item.data(0, VALUE_ROLE)
        if data is not None and self._editable() and self._correctable(data[0]):
            self.values.editItem(item, 1)

    def _editable(self) -> bool:
        r = self.result
        return bool(r is not None and r.run_dir and getattr(r, "record_path", None))

    def _targets(self, holder) -> Optional[List[str]]:
        """The rows a change of this value applies to: all that share it, or -- when the selection covers only some
        of them -- the person chooses. None = cancelled."""
        node = self.tree.currentItem().data(0, NODE_ROLE)
        shared = [leaf.id for leaf in self._rows_under(holder)]
        here = [leaf.id for leaf in self._rows_under(node) if leaf.id in shared]
        if len(shared) <= 1 or set(here) == set(shared):
            return shared
        row_word = self._rows_word(holder)
        box = QMessageBox(self)
        box.setWindowTitle("Change a shared value")
        box.setText(f"This value is shared by {len(shared)} {plural(row_word, len(shared))}.")
        box.setInformativeText(f"Change it for all of them, or only for the {len(here)} "
                               f"{plural(row_word, len(here))} you selected?")
        all_btn = box.addButton(f"All {len(shared)}", QMessageBox.ButtonRole.AcceptRole)
        some_btn = box.addButton(f"Only {'this one' if len(here) == 1 else f'these {len(here)}'}",
                                 QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        if box.clickedButton() is all_btn:
            return shared
        if box.clickedButton() is some_btn:
            return here
        return None

    def _edited(self, item, col: int) -> None:
        if self._filling or col != 1 or item.data(0, VALUE_ROLE) is None:
            return
        from parameter_extractor import corrections as corr
        column, holder = item.data(0, VALUE_ROLE)
        before = _text(self._seen(holder.values.get(column, {}),
                                  self.tree.currentItem().data(0, NODE_ROLE)).get("value"))
        text = item.text(1)
        if text == before:
            return
        registry = None
        try:
            from parameter_extractor.registry import VariableRegistry
            registry = VariableRegistry(self.registry_path) if self.registry_path else None
        except Exception:                             # noqa: BLE001
            pass
        value, problem = corr.stored_value(column, text, registry)
        if problem:
            QMessageBox.warning(self, "Not a valid value", f"{problem}. The value wasn't changed.")
            self._reshow()
            return
        targets = self._targets(holder)
        if not targets:
            self._reshow()
            return
        try:
            corr.correct_many(self.result.run_dir, [(full_id, column, before, value) for full_id in targets])
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Not saved", str(e))
        self._after_change()

    def _menu(self, pos) -> None:
        item = self.values.itemAt(pos)
        if item is None or item.data(0, VALUE_ROLE) is None or not self._editable():
            return
        from parameter_extractor import corrections as corr
        column, holder = item.data(0, VALUE_ROLE)
        menu = QMenu(self)
        edit = menu.addAction("Correct this value… (or double-click it)")
        fixes = corr.load(self.result.run_dir)
        mine = [leaf.id for leaf in self._rows_under(holder) if (leaf.id, column) in fixes]
        undo = menu.addAction(f"Undo my correction (back to "
                              f"{_text(holder.values[column].get('extracted_value')) or 'empty'})") if mine else None
        note = menu.addAction("Add or change the correction's note…") if mine else None
        chosen = menu.exec(self.values.viewport().mapToGlobal(pos))
        if chosen is edit:
            self.values.editItem(item, 1)
        elif undo is not None and chosen is undo:
            corr.restore(self.result.run_dir, [(full_id, column, None) for full_id in mine])
            self._after_change()
        elif note is not None and chosen is note:
            text, ok = QInputDialog.getText(self, "Note", "Why this value was corrected:",
                                            text=fixes[(mine[0], column)].note)
            if ok:
                for full_id in mine:
                    corr.set_note(self.result.run_dir, full_id, column, text.strip())
                self._after_change()

    def _reshow(self) -> None:
        self._show_node(self.tree.currentItem())

    def _after_change(self) -> None:
        """Read the record back (corrections.py wrote it), keep the selection, tell the window."""
        current = self.tree.currentItem()
        keep = current.data(0, NODE_ROLE).id if current is not None else None
        self._load()
        self._fill(keep)
        self.corrected.emit()

    def refresh(self) -> None:
        """After a correction made elsewhere (the Extracted data table)."""
        if self.result is not None:
            self._after_change_quiet()

    def _after_change_quiet(self) -> None:
        current = self.tree.currentItem()
        keep = current.data(0, NODE_ROLE).id if current is not None else None
        self._load()
        self._fill(keep)
