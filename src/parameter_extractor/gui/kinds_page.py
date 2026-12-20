"""
The pack editor's "Shared kinds of value" page: the kinds of value every data pack has (Metadata, Experimental
methodology, Other, and the user's own shared ones), changed for every pack at once. A list beside the chosen kind's
settings; changes are saved as they are made (kinds.KindStore: the user's app data, not a pack's files), so the page
works the same in the app's read-only packs. A data pack's own kinds -- and its own version of a shared one -- are
on its Columns tab.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout,
                               QWidget)

from parameter_extractor import kinds as kd
from parameter_extractor.gui.widgets import mute
from parameter_extractor.registry import STANDARD

FORMATS = {"any": "Number or text", "number": "One number with a unit", "text": "Text"}


class KindForm(QWidget):
    """A kind of value's settings, as a form (the shared page and the Columns tab's panel)."""
    edited = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        form = QFormLayout(self)
        form.setContentsMargins(0, 6, 0, 0)
        form.setVerticalSpacing(10)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.label = QLineEdit()
        self.ident = QLineEdit()
        self.ident.setToolTip("How data packs and remembered columns refer to it: lower-case letters, digits and _. "
                              "Only your own kinds of value can be renamed.")
        self.description = QPlainTextEdit()
        self.description.setFixedHeight(76)
        self.description.setToolTip("What the model is told this kind of value holds.")
        self.value_type = QComboBox()
        for key, text in FORMATS.items():
            self.value_type.addItem(text, key)
        self.max_words = QSpinBox(minimum=0, maximum=200, specialValueText="no limit")
        self.table_order = QSpinBox(minimum=0, maximum=10000)
        self.table_order.setToolTip("Where its block of columns sits in the dataset (lower = further left).")
        for spin in (self.max_words, self.table_order):
            spin.setMinimumWidth(120)
        self.model_assigns = QCheckBox("The model may add values to it")
        self.model_assigns.setToolTip("A step's 'other values' answers may go into this kind of value (it then "
                                      "needs a description: the model is told what it holds).")
        for text, w in (("Name:", self.label), ("ID:", self.ident), ("Description:", self.description),
                        ("Value format:", self.value_type), ("Max words:", self.max_words),
                        ("Table order:", self.table_order), ("", self.model_assigns)):
            form.addRow(text, w)
        self.form = form
        self.label.editingFinished.connect(self.edited)
        self.description.installEventFilter(self)       # kept when it loses focus, not at every key
        self.value_type.currentIndexChanged.connect(self.edited)
        self.max_words.valueChanged.connect(self.edited)
        self.table_order.valueChanged.connect(self.edited)
        self.model_assigns.toggled.connect(self.edited)

    def eventFilter(self, obj, event) -> bool:
        from PySide6.QtCore import QEvent
        if obj is self.description and event.type() == QEvent.Type.FocusOut:
            self.edited.emit()
        return super().eventFilter(obj, event)

    def set_values(self, values: dict) -> None:
        for w in (self.label, self.description, self.value_type, self.max_words, self.table_order,
                  self.model_assigns):
            w.blockSignals(True)
        try:
            self.label.setText(values.get("label") or "")
            self.description.setPlainText(values.get("description") or "")
            self.value_type.setCurrentIndex(max(self.value_type.findData(values.get("value_type") or "any"), 0))
            self.max_words.setValue(int(values.get("max_words") or 0))
            order = values.get("table_order")
            self.table_order.setValue(int(order if order is not None else 500))
            self.model_assigns.setChecked(bool(values.get("model_assigns")))
        finally:
            for w in (self.label, self.description, self.value_type, self.max_words, self.table_order,
                      self.model_assigns):
                w.blockSignals(False)

    def values(self) -> dict:
        return {"label": self.label.text().strip(), "description": self.description.toPlainText().strip(),
                "value_type": self.value_type.currentData(), "max_words": self.max_words.value(),
                "table_order": self.table_order.value(), "model_assigns": self.model_assigns.isChecked()}

    def set_editable(self, on: bool) -> None:
        for w in (self.label, self.description):
            w.setReadOnly(not on)
        for w in (self.value_type, self.max_words, self.table_order, self.model_assigns):
            w.setEnabled(on)

    def show_id(self, cid: str, renamable: bool) -> None:
        self.ident.setText(cid)
        self.ident.setReadOnly(not renamable)
        self.ident.setEnabled(renamable)                # the app's kinds keep their id: shown greyed


def confirm_app_change(parent, store) -> bool:
    """Asks once per window before the first change to one of the app's kinds of value."""
    if getattr(parent, "_kind_change_confirmed", False):
        return True
    answer = QMessageBox.warning(parent, "Change one of the app's kinds of value?", kd.WARNING + "\n\nChange it "
                                 "anyway? (Reset puts it back.)",
                                 QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                 QMessageBox.StandardButton.Cancel)
    parent._kind_change_confirmed = answer == QMessageBox.StandardButton.Yes
    return parent._kind_change_confirmed


def check_values(values: dict) -> str:
    """What's missing before the values can be kept ('' = nothing)."""
    if values.get("model_assigns") and not values.get("description"):
        return "Add a description before letting the model put values in it: the model is told what it holds."
    return ""


class SharedKindsPage(QWidget):
    changed = Signal()                     # a shared kind changed (the Columns tab shows them too)

    def __init__(self, store_factory, parent=None):
        """`store_factory`: callable -> kinds.KindStore (read when the page is shown: another window may have
        changed them)."""
        super().__init__(parent)
        self._store_factory = store_factory
        self.store: Optional[kd.KindStore] = None
        self.cid: Optional[str] = None
        self.setProperty("appData", True)            # the user's app data: usable in the app's read-only packs
        row = QHBoxLayout(self)
        row.setSpacing(18)
        side = QVBoxLayout()
        self.list = QListWidget()
        self.list.setFixedWidth(260)
        self.list.currentItemChanged.connect(lambda item, _old: self._show(item.data(Qt.ItemDataRole.UserRole)
                                                                           if item else None))
        side.addWidget(self.list, 1)
        self.add_btn = QPushButton("Add a kind of value", clicked=lambda: self.add())
        self.add_btn.setToolTip("A kind of value of your own, in every data pack (before Other).")
        side.addWidget(self.add_btn)
        row.addLayout(side)
        right = QVBoxLayout()
        right.setSpacing(6)
        self.title = QLabel()
        self.title.setStyleSheet("font-size: 15px; font-weight: bold;")
        self.origin = QLabel(wordWrap=True)
        mute(self.origin)
        right.addWidget(self.title)
        right.addWidget(self.origin)
        self.form = KindForm()
        self.form.edited.connect(self._store)
        self.form.ident.editingFinished.connect(self._rename)
        right.addWidget(self.form)
        self.problem = QLabel(wordWrap=True)
        from parameter_extractor.gui import themes
        self.problem.setStyleSheet(f"color: {themes.css('warning')};")
        self.problem.hide()
        right.addWidget(self.problem)
        buttons = QHBoxLayout()
        self.reset_btn = QPushButton("Reset to the app's", clicked=self._reset)
        self.remove_btn = QPushButton("Remove", clicked=self._remove)
        buttons.addWidget(self.reset_btn)
        buttons.addWidget(self.remove_btn)
        buttons.addStretch(1)
        right.addLayout(buttons)
        note = QLabel("Saved as you change it, for every data pack. A data pack can keep its own version of one: "
                      "choose it on that pack's Columns tab.", wordWrap=True)
        mute(note)
        right.addWidget(note)
        right.addStretch(1)
        row.addLayout(right, 1)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.reload()

    def reload(self) -> None:
        self.store = self._store_factory()
        keep = self.cid
        self.list.blockSignals(True)
        self.list.clear()
        for k in self.store.shared():
            item = QListWidgetItem(k.label + ("  • changed" if self.store.changed(k.id, STANDARD) else "")
                                   + ("  • yours" if self.store.added_in(k.id) else ""))
            item.setData(Qt.ItemDataRole.UserRole, k.id)
            item.setSizeHint(QSize(0, 28))
            self.list.addItem(item)
        self.list.blockSignals(False)
        ids = [self.list.item(r).data(Qt.ItemDataRole.UserRole) for r in range(self.list.count())]
        self.list.setCurrentRow(ids.index(keep) if keep in ids else 0)
        self._show(self.list.currentItem().data(Qt.ItemDataRole.UserRole) if self.list.currentItem() else None)

    def _show(self, cid: Optional[str]) -> None:
        self.cid = cid
        kind = self.store.kind(cid, STANDARD) if cid and self.store else None
        self.form.setVisible(kind is not None)
        self.problem.hide()
        if kind is None:
            self.title.setText("")
            self.origin.setText("")
            self.reset_btn.hide()
            self.remove_btn.hide()
            return
        mine = self.store.added_in(cid) is not None
        self.title.setText(kind.label)
        self.origin.setText("Yours, in every data pack." if mine else
                            "The app's" + (", changed by you." if self.store.changed(cid, STANDARD) else "."))
        self.form.set_values(kd._fields(kind))
        self.form.show_id(cid, mine)
        self.form.set_editable(True)
        self.reset_btn.setVisible(not mine)
        self.reset_btn.setEnabled(self.store.changed(cid, STANDARD))
        self.remove_btn.setVisible(mine)

    def _store(self) -> None:
        if self.cid is None or self.store is None:
            return
        values = self.form.values()
        if not values["label"]:
            values.pop("label")
        problem = check_values(values)
        self.problem.setText(problem)
        self.problem.setVisible(bool(problem))
        if problem:
            values["model_assigns"] = False
        mine = self.store.added_in(self.cid) is not None
        current = kd._fields(self.store.kind(self.cid, STANDARD))
        if all(current.get(k) == v for k, v in values.items()):
            return
        if not mine and not confirm_app_change(self, self.store):
            self._show(self.cid)
            return
        self.store.set(self.cid, STANDARD, values)
        self._refresh_row()
        self.changed.emit()

    def _refresh_row(self) -> None:
        item = self.list.currentItem()
        kind = self.store.kind(self.cid, STANDARD)
        if item is not None and kind is not None:
            item.setText(kind.label + ("  • changed" if self.store.changed(kind.id, STANDARD) else "")
                         + ("  • yours" if self.store.added_in(kind.id) else ""))
            self.title.setText(kind.label)
            self.reset_btn.setEnabled(self.store.changed(kind.id, STANDARD))
            if self.store.added_in(kind.id) is None:
                self.origin.setText("The app's" + (", changed by you." if self.store.changed(kind.id, STANDARD)
                                                   else "."))

    def _rename(self) -> None:
        if self.cid is None or self.store is None or self.form.ident.isReadOnly():
            return
        new = self.form.ident.text().strip()
        problem = self.store.rename(self.cid, new)
        if problem:
            self.problem.setText(problem)
            self.problem.show()
            self.form.ident.setText(self.cid)
            return
        if new != self.cid:
            self.cid = new
            self.reload()
            self.changed.emit()

    def _reset(self) -> None:
        if self.cid is not None:
            self.store.reset(self.cid, STANDARD)
            self._show(self.cid)
            self._refresh_row()
            self.changed.emit()

    def add(self, label: str = "New kind of value") -> str:
        cid = self.store.add(STANDARD, label)
        self.cid = cid
        self.reload()
        self.form.label.setFocus()
        self.form.label.selectAll()
        self.changed.emit()
        return cid

    def _remove(self) -> None:
        if self.cid is None:
            return
        used = self.store.used_by(self.cid)
        if used and QMessageBox.question(
                self, "Remove this kind of value?", f"{len(used)} remembered column(s) are in it "
                f"({', '.join(used[:5])}{' …' if len(used) > 5 else ''}); they'll be placed by their names instead. "
                f"Remove it?") != QMessageBox.StandardButton.Yes:
            return
        self.store.remove(self.cid)
        self.cid = None
        self.reload()
        self.changed.emit()
