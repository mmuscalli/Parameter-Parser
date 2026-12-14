"""
Flags > Flag settings… (the user, 2026-12-14): every kind of flag the app raises, how each is shown, its words and its
group, and the conditions that decide when some are raised -- as flag profiles, shared by every data pack and model
(flag_settings.py), like the Models window's model profiles.

Left: the profiles (the built-in 'Cautious' first, read-only; New / Duplicate / Delete; the one in use marked, "Use
for runs"). Right: the flags by section (flag_settings.SECTIONS: what they are about), one line each -- its words, the
Things to check heading it is listed under, how it's shown (Listed / Listed as a note / Hidden) and its conditions; a
section's banded line sets all of its flags at once. (Until 2026-12-14 the list went by Things to check heading, a line
for the heading and one for each flag: most headings hold one flag of nearly the same words, so lines came in pairs.) Under the list: the selected flag's words, group, what raises it and its
conditions, each with its built-in value. Save writes <app data>/flag_profiles.json; the window never opens another.
"""
from __future__ import annotations

import copy
from typing import Dict, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from parameter_extractor import flag_settings as fs
from parameter_extractor.gui.widgets import clear_cell_widgets, fit_to_screen, in_cell, mute, style_rows

KIND_ROLE = Qt.ItemDataRole.UserRole + 1
SECTION_ROLE = Qt.ItemDataRole.UserRole + 2
MIXED = "mixed"


class FlagsWindow(QDialog):
    C_NAME, C_GROUP, C_SHOWN, C_SETTINGS = range(4)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Flag settings")
        fit_to_screen(self, 1120, 760)
        self.saved = False
        self.profiles: List[fs.Profile] = [copy.deepcopy(p) for p in fs.profiles()]
        self.active = fs.active_id()
        self._loading = False
        self._kind: Optional[str] = None
        body = QHBoxLayout(self)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self._sidebar())
        split.addWidget(self._page())
        split.setSizes([250, 870])
        split.setChildrenCollapsible(False)
        outer = QVBoxLayout()
        outer.addWidget(split, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        self.save_btn = buttons.button(QDialogButtonBox.StandardButton.Save)
        outer.addWidget(buttons)
        body.addLayout(outer)
        self._list_profiles(select=self.active)

    # ---- the profiles ------------------------------------------------------------------------------------------------

    def _sidebar(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 6, 0)
        head = QLabel("Flag profiles")
        font = head.font()
        font.setBold(True)
        head.setFont(font)
        v.addWidget(head)
        note = QLabel("Shared by every data pack and model. The one in use applies to new runs and to what Things to "
                      "check shows.", wordWrap=True)
        mute(note)
        v.addWidget(note)
        self.profile_list = QListWidget()
        self.profile_list.currentRowChanged.connect(lambda _r: self._show_profile())
        v.addWidget(self.profile_list, 1)
        row = QHBoxLayout()
        self.new_btn = QPushButton("New", clicked=lambda: self._new_profile(copy_of=None))
        self.new_btn.setToolTip("A new profile with the built-in settings, to change")
        self.duplicate_btn = QPushButton("Duplicate", clicked=lambda: self._new_profile(copy_of=self.profile()))
        self.delete_btn = QPushButton("Delete", clicked=lambda: self._delete_profile())
        for b in (self.new_btn, self.duplicate_btn, self.delete_btn):
            row.addWidget(b)
        v.addLayout(row)
        self.use_btn = QPushButton("Use for runs", clicked=lambda: self._use())
        self.use_btn.setToolTip("New runs use this profile's conditions, and Things to check shows flags as it says")
        v.addWidget(self.use_btn)
        return w

    def profile(self) -> fs.Profile:
        r = self.profile_list.currentRow()
        return self.profiles[r] if 0 <= r < len(self.profiles) else self.profiles[0]

    def _list_profiles(self, select: str = "") -> None:
        self.profile_list.blockSignals(True)
        self.profile_list.clear()
        for p in self.profiles:
            item = QListWidgetItem(p.name + ("   (in use)" if p.id == self.active else ""))
            if p.id == self.active:
                f = item.font()
                f.setBold(True)
                item.setFont(f)
            self.profile_list.addItem(item)
        index = next((i for i, p in enumerate(self.profiles) if p.id == select), 0)
        self.profile_list.setCurrentRow(index)
        self.profile_list.blockSignals(False)
        self._show_profile()

    def _new_profile(self, copy_of: Optional[fs.Profile]) -> None:
        taken = {p.id for p in self.profiles}
        names = {p.name for p in self.profiles}
        base = f"{copy_of.name.split(' (')[0]} (copy)" if copy_of is not None else "My flags"
        name, n = base, 2
        while name in names:
            name, n = f"{base} {n}", n + 1
        new = fs.Profile(fs.new_id(name, taken), name)
        if copy_of is not None:
            new.kinds, new.conditions = copy.deepcopy(copy_of.kinds), copy.deepcopy(copy_of.conditions)
            new.groups = copy.deepcopy(copy_of.groups)
        self.profiles.append(new)
        self._list_profiles(select=new.id)
        self.name_edit.setFocus()
        self.name_edit.selectAll()

    def _delete_profile(self) -> None:
        p = self.profile()
        if p.built_in:
            return
        if QMessageBox.question(self, "Delete flag profile", f"Delete the flag profile '{p.name}'?") \
                != QMessageBox.StandardButton.Yes:
            return
        self.profiles = [q for q in self.profiles if q.id != p.id]
        if self.active == p.id:
            self.active = fs.BUILT_IN
        self._list_profiles(select=self.active)

    def _use(self) -> None:
        self.active = self.profile().id
        self._list_profiles(select=self.active)

    # ---- one profile -------------------------------------------------------------------------------------------------

    def _page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(6, 0, 0, 0)
        top = QHBoxLayout()
        top.addWidget(QLabel("Name:"))
        self.name_edit = QLineEdit()
        self.name_edit.textEdited.connect(lambda t: self._renamed(t))
        top.addWidget(self.name_edit, 1)
        self.find_edit = QLineEdit(placeholderText="Find a flag")
        self.find_edit.textChanged.connect(lambda _t: self._filter())
        top.addSpacing(12)
        top.addWidget(self.find_edit, 1)
        v.addLayout(top)
        self.read_only_note = QLabel("The built-in profile lists every flag with the app's own settings and can't be "
                                     "changed: Duplicate it, or make a New one, to change flags.", wordWrap=True)
        mute(self.read_only_note)
        v.addWidget(self.read_only_note)
        split = QSplitter(Qt.Orientation.Vertical)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Flag", "Things to check lists it under", "Shown", "Conditions"])
        self.table.verticalHeader().setVisible(False)
        style_rows(self.table)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(self.C_NAME, QHeaderView.ResizeMode.Stretch)
        head.setSectionResizeMode(self.C_GROUP, QHeaderView.ResizeMode.Stretch)
        head.setSectionResizeMode(self.C_SHOWN, QHeaderView.ResizeMode.Fixed)
        head.setSectionResizeMode(self.C_SETTINGS, QHeaderView.ResizeMode.Fixed)
        head.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setColumnWidth(self.C_SHOWN, 190)
        self.table.setColumnWidth(self.C_SETTINGS, 120)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.currentCellChanged.connect(lambda r, _c, _pr, _pc: self._selected(r))
        split.addWidget(self.table)
        split.addWidget(self._details())
        split.setSizes([440, 260])
        v.addWidget(split, 1)
        bottom = QHBoxLayout()
        self.summary = QLabel()
        mute(self.summary)
        bottom.addWidget(self.summary, 1)
        self.reset_profile_btn = QPushButton("Reset every flag", clicked=lambda: self._reset_profile())
        self.reset_profile_btn.setToolTip("Back to the built-in settings for every flag and condition of this profile")
        bottom.addWidget(self.reset_profile_btn)
        v.addLayout(bottom)
        return w

    def _details(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 6, 0, 0)
        self.detail_title = QLabel()
        f = self.detail_title.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 1.08)
        self.detail_title.setFont(f)
        v.addWidget(self.detail_title)
        self.detail_text = QLabel(wordWrap=True)
        self.detail_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(self.detail_text)
        self.form = QFormLayout()
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.label_edit = QLineEdit()
        self.label_edit.textEdited.connect(lambda t: self._set_kind(label=t.strip()))
        self.group_combo = QComboBox()
        self.group_combo.activated.connect(lambda _i: self._set_kind(group=self.group_combo.currentData()))
        group_row = QHBoxLayout()
        group_row.addWidget(self.group_combo, 1)
        self.new_group_edit = QLineEdit(placeholderText="a new group's title")
        self.new_group_edit.returnPressed.connect(lambda: self._new_group())
        self.new_group_btn = QPushButton("Add group", clicked=lambda: self._new_group())
        group_row.addWidget(self.new_group_edit, 1)
        group_row.addWidget(self.new_group_btn)
        self.form.addRow("Its words:", self.label_edit)
        self.form.addRow("Things to check heading:", group_row)
        v.addLayout(self.form)
        self.conditions_box = QFormLayout()
        self.conditions_box.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        v.addLayout(self.conditions_box)
        self.conditions_note = QLabel("Conditions apply to new runs and to rebuilds of earlier ones.", wordWrap=True)
        mute(self.conditions_note)
        v.addWidget(self.conditions_note)
        row = QHBoxLayout()
        row.addStretch(1)
        self.reset_kind_btn = QPushButton("Reset this flag", clicked=lambda: self._reset_kind())
        row.addWidget(self.reset_kind_btn)
        v.addLayout(row)
        v.addStretch(1)
        self._condition_widgets: Dict[str, QWidget] = {}
        return w

    def _renamed(self, text: str) -> None:
        p = self.profile()
        if p.built_in or not text.strip():
            return
        p.name = text.strip()
        item = self.profile_list.currentItem()
        if item is not None:
            item.setText(p.name + ("   (in use)" if p.id == self.active else ""))

    def _show_profile(self) -> None:
        p = self.profile()
        editable = not p.built_in
        self.name_edit.setText(p.name)
        self.name_edit.setReadOnly(not editable)
        self.read_only_note.setVisible(not editable)
        self.delete_btn.setEnabled(editable)
        self.reset_profile_btn.setEnabled(editable and p.changed())
        self.use_btn.setEnabled(p.id != self.active)
        self._fill_table()

    def _fill_table(self) -> None:
        p = self.profile()
        editable = not p.built_in
        self._loading = True
        clear_cell_widgets(self.table)
        self.table.clearSpans()
        self.table.setRowCount(0)
        titles = p.all_groups()
        for sid, title, kinds in fs.SECTIONS:
            self._section_row(sid, title, kinds, p, editable)
            for kid in kinds:
                r = self.table.rowCount()
                self.table.insertRow(r)
                item = QTableWidgetItem(p.label(kid))
                item.setData(KIND_ROLE, kid)
                item.setToolTip(fs.kind(kid).description)
                self.table.setItem(r, self.C_NAME, item)
                group = QTableWidgetItem(titles.get(p.group(kid), p.group(kid)))
                group.setToolTip("The heading Things to check lists this flag under")
                self.table.setItem(r, self.C_GROUP, group)
                self.table.setCellWidget(r, self.C_SHOWN, in_cell(self._shown_combo(
                    {p.shown(kid)}, editable, lambda v, k=kid: self._set_shown((k,), v))))
                self.table.setItem(r, self.C_SETTINGS, QTableWidgetItem())
                self._style_kind_row(r, p, kid)
        self._loading = False
        n_hidden = sum(p.shown(k) == "hidden" for k in fs.CATALOGUE)
        n_notes = sum(p.shown(k) == "note" for k in fs.CATALOGUE)
        self.summary.setText(f"{len(fs.CATALOGUE)} kinds of flag: {len(fs.CATALOGUE) - n_hidden - n_notes} listed, "
                             f"{n_notes} as notes, {n_hidden} hidden (kept with the run)."
                             + (f" {len(p.conditions)} condition(s) changed." if p.conditions else ""))
        self._filter()
        self._select_kind(self._kind or next(iter(fs.CATALOGUE)))

    def _section_row(self, sid: str, title: str, kinds, p: fs.Profile, editable: bool) -> None:
        """A section's line: its title on a band across the list, and a box that sets all of its flags at once."""
        r = self.table.rowCount()
        self.table.insertRow(r)
        band = self._band()
        bold = QFont(self.font())
        bold.setBold(True)
        bold.setPointSizeF(bold.pointSizeF() * 1.05)
        item = QTableWidgetItem(f"{title}   ·   {len(kinds)} flags")
        item.setFont(bold)
        item.setData(SECTION_ROLE, sid)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)                      # not selectable
        self.table.setItem(r, self.C_NAME, item)
        self.table.setSpan(r, self.C_NAME, 1, 2)
        combo = self._shown_combo({p.shown(k) for k in kinds}, editable,
                                  lambda v, ks=tuple(kinds): self._set_shown(ks, v))
        combo.setToolTip(f"How every flag of '{title}' is shown")
        holder = in_cell(combo)
        holder.setAutoFillBackground(True)
        pal = holder.palette()
        pal.setBrush(holder.backgroundRole(), band)
        holder.setPalette(pal)
        self.table.setCellWidget(r, self.C_SHOWN, holder)
        for c in (self.C_NAME, self.C_GROUP, self.C_SETTINGS):
            cell = self.table.item(r, c) or QTableWidgetItem()
            cell.setFlags(Qt.ItemFlag.ItemIsEnabled)
            cell.setBackground(band)
            if self.table.item(r, c) is None:
                self.table.setItem(r, c, cell)

    def _band(self) -> QBrush:
        """A section's band: the list's background 30 % of the way to the accent colour (alternateBase is a
        glaring light grey on some dark palettes), so it reads on every theme."""
        pal = self.palette()
        base = pal.base().color()
        high = pal.accent().color() if hasattr(pal, "accent") else pal.highlight().color()  # macOS: grey highlight
        mix = lambda a, b: round(a + (b - a) * 0.30)                                        # when inactive
        return QBrush(QColor(mix(base.red(), high.red()), mix(base.green(), high.green()),
                             mix(base.blue(), high.blue())))

    def _style_kind_row(self, r: int, p: fs.Profile, kid: str) -> None:
        """A flag's line: hidden flags in muted italics; its group and conditions in the secondary colour, a change
        to the flag in bold."""
        muted = self.palette().placeholderText()
        hidden = p.shown(kid) == "hidden"
        name = self.table.item(r, self.C_NAME)
        f = QFont(self.font())
        f.setItalic(hidden)
        name.setFont(f)
        name.setForeground(muted if hidden else self.palette().text())
        self.table.item(r, self.C_GROUP).setForeground(muted)
        n = sum(c.kind == kid for c in fs.CONDITIONS.values())
        changed = self._kind_changed(p, kid)
        words = [f"{n} condition{'s' if n != 1 else ''}"] if n else []
        if changed:
            words.append("changed")
        cell = self.table.item(r, self.C_SETTINGS)
        cell.setText(" · ".join(words) or "—")
        bold = QFont(self.font())
        bold.setBold(changed)
        cell.setFont(bold)
        cell.setForeground(self.palette().text() if changed else muted)
        cell.setToolTip("Changed from the built-in settings" if changed else
                        ("Select the flag to set its conditions below" if n else "No conditions to set"))

    def _shown_combo(self, values: set, editable: bool, on_change) -> QComboBox:
        combo = QComboBox()
        for value in fs.SHOWN:
            combo.addItem(fs.SHOWN_WORDS[value], value)
        if len(values) > 1:
            combo.addItem("Mixed", MIXED)
            combo.setCurrentIndex(combo.count() - 1)
        else:
            combo.setCurrentIndex(max(combo.findData(next(iter(values))), 0))
        combo.setEnabled(editable)
        combo.activated.connect(lambda _i, c=combo: c.currentData() != MIXED and on_change(c.currentData()))
        return combo

    @staticmethod
    def _kind_changed(p: fs.Profile, kid: str) -> bool:
        return bool(p.kinds.get(kid)) or any(c.kind == kid and c.key in p.conditions for c in fs.CONDITIONS.values())

    def _filter(self) -> None:
        text = self.find_edit.text().strip().lower()
        section_row, section_has = None, False
        for r in range(self.table.rowCount()):
            item = self.table.item(r, self.C_NAME)
            if item.data(SECTION_ROLE):
                if section_row is not None:
                    self.table.setRowHidden(section_row, not section_has)
                section_row, section_has = r, False
                continue
            kid = item.data(KIND_ROLE)
            match = not text or any(text in t for t in (
                item.text().lower(), kid, fs.kind(kid).description.lower(),
                self.table.item(r, self.C_GROUP).text().lower()))
            self.table.setRowHidden(r, not match)
            section_has = section_has or match
        if section_row is not None:
            self.table.setRowHidden(section_row, not section_has)

    # ---- one flag ----------------------------------------------------------------------------------------------------

    def _selected(self, row: int) -> None:
        item = self.table.item(row, self.C_NAME) if row >= 0 else None
        if item is not None and item.data(KIND_ROLE):
            self._kind = item.data(KIND_ROLE)
            self._show_kind()

    def _select_kind(self, kid: str) -> None:
        for r in range(self.table.rowCount()):
            item = self.table.item(r, self.C_NAME)
            if item is not None and item.data(KIND_ROLE) == kid:
                self.table.setCurrentCell(r, self.C_NAME)
                break
        self._kind = kid
        self._show_kind()

    def _show_kind(self) -> None:
        p, kid = self.profile(), self._kind
        if not kid:
            return
        editable = not p.built_in
        entry = fs.kind(kid)
        self._loading = True
        self.detail_title.setText(p.label(kid))
        self.detail_text.setText(f"{entry.description}\n(kind: {kid})" if entry.description else f"(kind: {kid})")
        self.label_edit.setText((p.kinds.get(kid) or {}).get("label", ""))
        self.label_edit.setPlaceholderText(entry.label)
        self.label_edit.setReadOnly(not editable)
        self.group_combo.clear()
        for gid, title in p.all_groups().items():
            self.group_combo.addItem(title, gid)
        self.group_combo.setCurrentIndex(max(self.group_combo.findData(p.group(kid)), 0))
        for w in (self.group_combo, self.new_group_edit, self.new_group_btn):
            w.setEnabled(editable)
        while self.conditions_box.rowCount():
            self.conditions_box.removeRow(0)
        self._condition_widgets = {}
        conditions = [c for c in fs.CONDITIONS.values() if c.kind == kid]
        for c in conditions:
            self.conditions_box.addRow(c.label + ":", self._condition_widget(c, p, editable))
        self.conditions_note.setVisible(bool(conditions))
        self.reset_kind_btn.setEnabled(editable and self._kind_changed(p, kid))
        self._loading = False

    def _condition_widget(self, c: fs.Condition, p: fs.Profile, editable: bool) -> QWidget:
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        value = p.condition(c.key)
        if c.choices:
            w = QComboBox()
            for choice in c.choices:
                w.addItem(choice, choice)
            w.setCurrentIndex(max(w.findData(value), 0))
            w.activated.connect(lambda _i, key=c.key, box=w: self._set_condition(key, box.currentData()))
        elif isinstance(c.default, int):
            w = QSpinBox(minimum=int(c.minimum), maximum=int(c.maximum), singleStep=int(c.step) or 1)
            w.setValue(int(value))
            w.valueChanged.connect(lambda v, key=c.key: self._set_condition(key, int(v)))
        else:
            w = QDoubleSpinBox(minimum=c.minimum, maximum=c.maximum, singleStep=c.step,
                               decimals=3 if c.step < 0.1 else 1)
            w.setValue(float(value))
            w.valueChanged.connect(lambda v, key=c.key: self._set_condition(key, float(v)))
        w.setEnabled(editable)
        if c.help:
            w.setToolTip(c.help)
        row.addWidget(w)
        unit = QLabel(f"{c.unit}   (built in: {c.default:g})" if not c.choices else f"(built in: {c.default})")
        mute(unit)
        row.addWidget(unit)
        row.addStretch(1)
        self._condition_widgets[c.key] = w
        return holder

    # ---- changes -----------------------------------------------------------------------------------------------------

    def _editable(self) -> bool:
        return not self._loading and not self.profile().built_in

    def _set_kind(self, **values) -> None:
        if not self._editable() or not self._kind:
            return
        p = self.profile()
        entry = dict(p.kinds.get(self._kind) or {})
        for key, value in values.items():
            default = {"label": fs.kind(self._kind).label, "group": fs.kind(self._kind).group,
                       "shown": "check"}[key]
            if not value or value == default:
                entry.pop(key, None)
            else:
                entry[key] = value
        if entry:
            p.kinds[self._kind] = entry
        else:
            p.kinds.pop(self._kind, None)
        if "group" in values or "shown" in values:
            self._fill_table()
        else:
            self._refresh_row(self._kind)
        self.reset_profile_btn.setEnabled(p.changed())

    def _set_shown(self, kinds, value: str) -> None:
        if not self._editable():
            return
        p = self.profile()
        for kid in kinds:
            entry = dict(p.kinds.get(kid) or {})
            if value == "check":
                entry.pop("shown", None)
            else:
                entry["shown"] = value
            if entry:
                p.kinds[kid] = entry
            else:
                p.kinds.pop(kid, None)
        self._fill_table()
        self.reset_profile_btn.setEnabled(self.profile().changed())

    def _refresh_row(self, kid: str) -> None:
        p = self.profile()
        for r in range(self.table.rowCount()):
            item = self.table.item(r, self.C_NAME)
            if item is not None and item.data(KIND_ROLE) == kid:
                item.setText(p.label(kid))
                self._style_kind_row(r, p, kid)
        self.detail_title.setText(p.label(kid))
        self.reset_kind_btn.setEnabled(self._kind_changed(p, kid))

    def _new_group(self) -> None:
        title = self.new_group_edit.text().strip()
        if not self._editable() or not title or not self._kind:
            return
        p = self.profile()
        gid = next((g for g, t in p.all_groups().items() if t.lower() == title.lower()), None)
        if gid is None:
            gid = fs.new_id("my_" + title, set(p.all_groups()))
            p.groups[gid] = title
        self.new_group_edit.clear()
        self._set_kind(group=gid)

    def _set_condition(self, key: str, value) -> None:
        if not self._editable():
            return
        p = self.profile()
        if value == fs.CONDITIONS[key].default:
            p.conditions.pop(key, None)
        else:
            p.conditions[key] = value
        self._refresh_row(fs.CONDITIONS[key].kind)
        self.reset_profile_btn.setEnabled(p.changed())

    def _reset_kind(self) -> None:
        if not self._editable() or not self._kind:
            return
        p = self.profile()
        p.kinds.pop(self._kind, None)
        for c in fs.CONDITIONS.values():
            if c.kind == self._kind:
                p.conditions.pop(c.key, None)
        self._fill_table()

    def _reset_profile(self) -> None:
        if not self._editable():
            return
        p = self.profile()
        p.kinds, p.conditions, p.groups = {}, {}, {}
        self._show_profile()

    def _save(self) -> None:
        fs.save(self.profiles, self.active)
        self.saved = True
        self.accept()
