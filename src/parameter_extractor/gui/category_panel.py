"""
The Columns tab's kind-of-value panel (pack editor): the settings of the kind of value (variable category) selected
in the column tree, beside it. Every kind can be changed here:

- a user's own data pack's own kinds are changed in its pack.json (the draft, saved with the pack);
- every other kind -- shared by every pack, a module's, the app's own packs' -- is changed in the user's app data
  (kinds.KindStore, saved at once, so it works in the app's read-only packs too): a shared kind for every data pack
  or for this one only ("Change for"), the others for this data pack.

Where a kind's values are recorded and whether they're filled in are this pack's own settings (the Structure tab
keeps them; both tabs show the same). The pack editor's Shared kinds of value page lists the shared ones.
"""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from parameter_extractor import kinds as kd
from parameter_extractor.gui.kinds_page import KindForm, check_values, confirm_app_change
from parameter_extractor.gui.widgets import mute
from parameter_extractor.registry import STANDARD

FORMATS = {"any": "Number or text", "number": "One number with a unit", "text": "Text"}


class CategoryPanel(QWidget):
    """One kind of value's settings. `manifest`: the draft's pack.json (its own kinds are changed in it);
    `structure`: the Structure tab's page (levels and fill settings); `saved`: callable -> {id: VariableCategory}
    of the pack as saved (modules' and shared kinds); `store`: callable -> kinds.KindStore, `pack`: callable -> the
    saved Pack (None before the pack is first saved) -- for changes kept in the user's app data."""

    changed = Signal(str)                  # a kind's name changed (the column tree's header follows)
    remove_requested = Signal(str)
    shared_requested = Signal()            # 'Shared kinds of value…': the editor shows that page

    def __init__(self, manifest: dict, structure, saved: Callable[[], dict], read_only: bool = False,
                 store: Optional[Callable[[], kd.KindStore]] = None, pack: Optional[Callable] = None, parent=None):
        super().__init__(parent)
        self.manifest, self.structure, self._saved, self.read_only = manifest, structure, saved, read_only
        self._store_factory, self._pack = store, pack
        self.store: Optional[kd.KindStore] = None
        self.cid: Optional[str] = None
        self.mode = ""                     # 'pack' (pack.json), 'app' (the user's app data) or '' (looked at)
        self._loading = False
        self.setProperty("appData", True)  # the editor's read-only lock leaves it to this panel
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 0, 0, 0)
        v.setSpacing(6)
        self.title = QLabel(textFormat=Qt.TextFormat.RichText)
        self.title.setStyleSheet("font-size: 15px; font-weight: bold;")
        v.addWidget(self.title)
        self.origin = QLabel(wordWrap=True)
        mute(self.origin)
        v.addWidget(self.origin)
        scope = QHBoxLayout()
        self.scope_label = QLabel("Change for:")
        self.scope = QComboBox()
        self.scope.setToolTip("A shared kind of value: change it for every data pack, or keep a version of it for "
                              "this data pack only.")
        self.scope.currentIndexChanged.connect(lambda _i: self._show_scope())
        scope.addWidget(self.scope_label)
        scope.addWidget(self.scope, 1)
        v.addLayout(scope)
        self.body = KindForm()
        self.label, self.description = self.body.label, self.body.description
        self.value_type, self.max_words = self.body.value_type, self.body.max_words
        self.table_order, self.model_assigns = self.body.table_order, self.body.model_assigns
        self.level = QComboBox()
        self.fill = QComboBox()
        self.fill.setToolTip("Papers often state a method or condition once, for one experiment. Fill in: the rows "
                             "that don't give it get the value the others agree on (marked as assumed).")
        self.body.form.addRow("Recorded for:", self.level)
        self.body.form.addRow("If only some rows give it:", self.fill)
        v.addWidget(self.body)
        self.problem = QLabel(wordWrap=True)
        from parameter_extractor.gui import themes
        self.problem.setStyleSheet(f"color: {themes.css('warning')};")
        self.problem.hide()
        v.addWidget(self.problem)
        self.note = QLabel(wordWrap=True)
        mute(self.note)
        v.addWidget(self.note)
        buttons = QHBoxLayout()
        self.reset_btn = QPushButton("Reset", clicked=self._reset)
        self.reset_btn.setToolTip("Back to the kind of value as it was before your change (for the choice above).")
        self.remove_btn = QPushButton("Remove this kind of value", clicked=self._remove)
        buttons.addWidget(self.reset_btn)
        buttons.addWidget(self.remove_btn)
        buttons.addStretch(1)
        v.addLayout(buttons)
        v.addStretch(1)
        self.all_btn = QPushButton("Shared kinds of value…", clicked=self.shared_requested)
        self.all_btn.setToolTip("The kinds of value every data pack has, changed for every pack at once.")
        v.addWidget(self.all_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        self.body.edited.connect(self._store)
        self.body.ident.editingFinished.connect(self._rename)
        self.description.textChanged.connect(lambda: self._store() if self.mode == "pack" else None)
        for w in (self.level, self.fill):
            w.currentIndexChanged.connect(self._store_level)
        self.show_category(None)

    # ---- showing one ---------------------------------------------------------------------------------------------

    def own_entry(self, cid: Optional[str]) -> Optional[dict]:
        return next((c for c in self.manifest.get("variable_categories", []) if c.get("id") == cid), None)

    def _area(self) -> Optional[str]:
        return self.scope.currentData() if self.scope.count() else None

    def show_category(self, cid: Optional[str], automatic: str = "") -> None:
        """Show `cid`'s settings; None: nothing chosen (`automatic`: what a group of added columns is)."""
        self._loading = True
        try:
            self.cid = cid
            self.problem.hide()
            own = self.own_entry(cid)
            saved = self._saved().get(cid) if cid else None
            kind = self.structure.kind(cid) if cid else None
            pack = self._pack() if self._pack else None
            self.store = self._store_factory() if self._store_factory and pack is not None else None
            if cid is None or (own is None and saved is None):
                self.mode = ""
                self.title.setText(automatic and "Added automatically" or "Choose a kind of value")
                self.origin.setText(automatic or "Click a kind of value (or one of its columns) to see its settings "
                                                 "here.")
                for w in (self.body, self.scope_label, self.scope, self.reset_btn, self.remove_btn):
                    w.setVisible(False)
                self.note.setText("")
                return
            self.body.setVisible(True)
            origin = (kind or {}).get("origin") or ("this data pack" if own is not None else "every data pack")
            self.origin.setText(f"id '{cid}' · from {origin}")
            self.scope.clear()
            if own is not None and not self.read_only:
                self.mode = "pack"
            elif self.store is not None and saved is not None:
                self.mode = "app"
                added = self.store.added_in(cid)
                if cid in self.store.shared_ids() and added != pack.id:
                    self.scope.addItem("Every data pack", STANDARD)
                self.scope.addItem("This data pack only", pack.id)
                if self.store.changed(cid, pack.id) or added == pack.id:
                    self.scope.setCurrentIndex(self.scope.findData(pack.id))
            else:
                self.mode = ""
            self.scope_label.setVisible(self.scope.count() > 1)
            self.scope.setVisible(self.scope.count() > 1)
            for combo, choices, value in ((self.level, self.structure.level_choices(), (kind or {}).get("level")),
                                          (self.fill, self.structure.fill_choices(), (kind or {}).get("fill"))):
                combo.clear()
                for key, text in choices:
                    combo.addItem(text, key)
                combo.setCurrentIndex(max(combo.findData(value), 0))
            self.level.setEnabled(kind is not None and not self.read_only)
            self.fill.setEnabled(kind is not None and not self.read_only and not self.structure.fills_by_patterns())
        finally:
            self._loading = False
        self._show_scope()

    def _show_scope(self) -> None:
        """The kind's values for the choice made ('Change for'), what can be done with it, and what saving means."""
        if self._loading or self.cid is None or not self.mode and not self.body.isVisible():
            return
        self._loading = True
        try:
            cid, own = self.cid, self.own_entry(self.cid)
            if self.mode == "pack":
                values = dict(own)
                values["model_assigns"] = own.get("model_assigns") if own.get("model_assigns") is not None \
                    else not own.get("sources")
            elif self.mode == "app":
                k = self.store.kind(cid, self._area(), self._pack())
                values = kd._fields(k) if k is not None else {}
            else:
                saved = self._saved()[cid]
                values = kd._fields(saved)
            self.body.set_values(values)
            self.title.setText(values.get("label") or cid)
            mine = self.mode == "app" and self.store.added_in(cid) is not None
            self.body.show_id(cid, mine)
            self.body.set_editable(bool(self.mode))
            changed = self.mode == "app" and not mine and self.store.changed(cid, self._area())
            self.reset_btn.setVisible(self.mode == "app" and not mine)
            self.reset_btn.setEnabled(changed)
            pack = self._pack() if self._pack else None
            removable = self.mode == "pack" or (mine and self.store.added_in(cid) == getattr(pack, "id", None))
            self.remove_btn.setVisible(removable)
            self.remove_btn.setEnabled(removable)
            if self.mode == "pack":
                note = "Saved with the data pack. Where it's recorded and whether it's filled in are also on the " \
                       "Structure tab."
            elif self.mode == "app" and self._area() == STANDARD:
                note = "Saved as you change it, for every data pack that has it."
            elif self.mode == "app":
                note = ("Saved as you change it, for this data pack only (in your app data, not the pack's files)."
                        + (" Changed here: this data pack keeps its own version." if changed else ""))
            elif self.read_only:
                note = ""
            else:
                note = "Save the data pack first: then its kinds of value from modules and shared ones can be changed."
            self.note.setText(note)
        finally:
            self._loading = False

    # ---- changes -------------------------------------------------------------------------------------------------

    def _store(self, *_args) -> None:
        if self._loading or self.cid is None or not self.mode:
            return
        values = self.body.values()
        if not values["label"]:
            values.pop("label")
        if self.mode == "pack":
            self._store_pack(values)
            return
        problem = check_values(values)
        self.problem.setText(problem)
        self.problem.setVisible(bool(problem))
        if problem:
            values["model_assigns"] = False
        current = kd._fields(self.store.kind(self.cid, self._area(), self._pack()))
        if all(current.get(k) == v for k, v in values.items()):
            return
        if self.store.added_in(self.cid) is None and not confirm_app_change(self.window(), self.store):
            self._show_scope()
            return
        self.store.set(self.cid, self._area(), values, self._pack())
        self._show_scope()
        if "label" in values and values["label"] != current.get("label"):
            self.structure.set_kind(self.cid, label=values["label"])
            self.changed.emit(self.cid)

    def _store_pack(self, values: dict) -> None:
        own = self.own_entry(self.cid)
        label = values.get("label") or own.get("label") or self.cid
        label_changed = label != own.get("label")
        for field, value, default in (("label", label, None), ("description", values["description"], ""),
                                      ("value_type", values["value_type"], "any"),
                                      ("max_words", values["max_words"], 0),
                                      ("table_order", values["table_order"], 500)):
            if value != own.get(field, default):           # only what changed: pack.json keeps its shape
                own[field] = value
        assigns = own.get("model_assigns") if own.get("model_assigns") is not None else not own.get("sources")
        if values["model_assigns"] != bool(assigns):
            own["model_assigns"] = values["model_assigns"]
        if label_changed:
            self.title.setText(label)
            self.structure.set_kind(self.cid, label=label)
            self.changed.emit(self.cid)

    def _store_level(self, *_args) -> None:
        if self._loading or self.cid is None or self.read_only:
            return
        kind = self.structure.kind(self.cid)
        if kind is not None and (kind["level"], kind["fill"]) != (self.level.currentData(), self.fill.currentData()):
            self.structure.set_kind(self.cid, level=self.level.currentData(), fill=self.fill.currentData())

    def _rename(self) -> None:
        if self.mode != "app" or self.body.ident.isReadOnly() or self.cid is None:
            return
        new = self.body.ident.text().strip()
        problem = self.store.rename(self.cid, new)
        if problem:
            self.problem.setText(problem)
            self.problem.show()
            self.body.ident.setText(self.cid)
        elif new != self.cid:
            self.cid = new
            self.changed.emit(new)

    def _reset(self) -> None:
        if self.mode == "app" and self.cid is not None:
            before = self.title.text()
            self.store.reset(self.cid, self._area())
            self._show_scope()
            if self.title.text() != before:
                self.structure.set_kind(self.cid, label=self.title.text())
                self.changed.emit(self.cid)

    def _remove(self) -> None:
        if self.cid is None:
            return
        if self.mode == "pack":
            self.remove_requested.emit(self.cid)
        elif self.mode == "app":
            self.remove_requested.emit(self.cid)      # the editor asks, then remove_app_kind

    def remove_app_kind(self, cid: str) -> bool:
        """A kind of value the user added to this data pack in their app data, removed."""
        return self.store is not None and self.store.remove(cid)

    def hideEvent(self, event) -> None:
        if self.mode == "app" and self.description.hasFocus():       # typed, then the page left: kept
            self._store()
        super().hideEvent(event)
