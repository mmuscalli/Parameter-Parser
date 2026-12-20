"""
Flags > Flag settings…: every kind of flag the app raises, how each is shown, its name and its
group, and the conditions that decide when some are raised -- as flag profiles, shared by every data pack and model
(flag_settings.py), like the Models window's model profiles.

Left: the profiles (the built-in 'Cautious' first, read-only; New / Duplicate / Delete; the one in use marked, "Use
for runs"). Right: the flags by section (flag_settings.SECTIONS: what they are about) as a tree -- each section a
taller banded line in a larger face that opens and closes on a click (all closed when the window opens; 
2026-12-17: the section lines didn't stand out from the flags under them), its box setting all of its flags at once;
one line per flag: its name, the “Things to check” heading it is listed under, how it's shown (Listed / Listed as a
note / Hidden) and its settings. Last, the profile's own rules (flag_rules.py; "New rule").

Under the list, for a flag: its name in lists, its heading, and HOW IT'S CHECKED (flag_settings.HOW: when in a run,
what it looks at, the test with its numbers) with its conditions, or "Make a rule like this" where the test is
fixed. For a rule: its editor (type, columns, the test, a note), the rule in one sentence, and "Try on a run…" (what it
would flag on a finished run's saved values; free). Save writes <app data>/flag_profiles.json; the window never opens
another (the folder chooser of "Try on a run…" is a file dialog).
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPen
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QCompleter, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QPushButton, QScrollArea, QSpinBox,
                               QSplitter, QStackedWidget, QStyleOptionViewItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from parameter_extractor.gui import widgets  # noqa: E402
from parameter_extractor import flag_rules as fr
from parameter_extractor import flag_settings as fs
from parameter_extractor.gui.widgets import fit_to_screen, mute

KIND_ROLE = Qt.ItemDataRole.UserRole + 1
SECTION_ROLE = Qt.ItemDataRole.UserRole + 2
MIXED = "mixed"
RULES = "rules"                        # the rules' section
PAGE_FLAG, PAGE_RULE, PAGE_BLANK, PAGE_SECTION = range(4)
LABEL_WIDTH = 120                      # the details' label column
THINGS = "“Things to check”"           # the results' list of flags, named so (it blended in)
SECTION_HEIGHT = 38                    # a section's line
SECTION_GAP = 18                       # the space above a section (but the first), a thin line in its middle
TYPE_WORDS = {"range": "range", "compare": "comparison", "requires": "needs another", "text": "text",
              "source": "where from", "set": "across a set", "formula": "formula"}


class FlagsWindow(QDialog):
    C_NAME, C_GROUP, C_SHOWN, C_SETTINGS = range(4)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Flag settings")
        fit_to_screen(self, 1160, 820)
        self.saved = False
        self.profiles: List[fs.Profile] = [copy.deepcopy(p) for p in fs.profiles()]
        self.active = fs.active_id()
        self._loading = False
        self._kind: Optional[str] = None
        self._section: Optional[str] = None   # a section clicked (its overview below the list)
        self._open: set = set()               # sections the user opened (all closed when the window opens)
        body = QHBoxLayout(self)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self._sidebar())
        split.addWidget(self._page())
        split.setSizes([250, 910])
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
        note = QLabel(f"Shared by every data pack and model. The one in use applies to new runs and to what "
                      f"{THINGS} shows.", wordWrap=True)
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
        # one profile as one file to share, or bundled with a data pack (flag_sharing.py)
        share = QHBoxLayout()
        self.import_btn = QPushButton("Import…", clicked=lambda: self.import_profile())
        self.import_btn.setToolTip("Add a flag profile someone sent you (a .rummagedflags file). It's added beside "
                                   "yours; Save keeps it.")
        self.export_btn = QPushButton("Export…", clicked=lambda: self.export_profile())
        self.export_btn.setToolTip("Save this profile as one file to send (a .rummagedflags file): its flag "
                                   "settings, conditions, groups and rules. A data pack's Export can include it too.")
        share.addWidget(self.import_btn)
        share.addWidget(self.export_btn)
        v.addLayout(share)
        self.use_btn = QPushButton("Use for runs", clicked=lambda: self._use())
        self.use_btn.setToolTip(f"New runs use this profile's conditions and rules, and {THINGS} shows flags as it "
                                f"says")
        v.addWidget(self.use_btn)
        v.addSpacing(10)
        self.tour_btn = QPushButton("Walkthrough of this window", clicked=lambda: self.start_tour())
        self.tour_btn.setToolTip("A short guided walk through Flag settings: profiles, how flags are shown, how each "
                                 "is checked, and rules of your own. End it at any step.")
        v.addWidget(self.tour_btn)
        self.tour = None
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
            new.groups, new.rules = copy.deepcopy(copy_of.groups), copy.deepcopy(copy_of.rules)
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

    def import_profile(self, path=None) -> Optional[fs.Profile]:
        """Import… : a .rummagedflags file read and checked, added to the list (Save keeps it)."""
        from parameter_extractor import flag_sharing as share
        from PySide6.QtWidgets import QFileDialog
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "Import a flag profile", str(Path.home()),
                                                  f"Flag profiles (*{share.SUFFIX});;All files (*)")
            if not path:
                return None
        try:
            shared = share.read_file(Path(path))
        except share.FlagShareError as e:
            QMessageBox.warning(self, "Import a flag profile", f"{Path(path).name} can't be imported.\n\n{e}")
            return None
        names = {p.name for p in self.profiles}
        name, n = shared.name, 2
        if name in names:
            name = f"{shared.name} (imported)"
            while name in names:
                name, n = f"{shared.name} (imported {n})", n + 1
        new = fs.Profile(fs.new_id(name, {p.id for p in self.profiles}), name, dict(shared.kinds),
                         dict(shared.conditions), dict(shared.groups), [dict(r) for r in shared.rules])
        self.profiles.append(new)
        self._list_profiles(select=new.id)
        notes = [f"'{name}' was added ({shared.summary()}). Save keeps it; 'Use for runs' makes it the one in use."]
        if shared.left_out:
            notes.append("Left out (this version can't use it): " + "; ".join(shared.left_out) + ".")
        if shared.unusable_rules:
            notes.append("Rules to finish before they're checked: " + "; ".join(shared.unusable_rules) + ".")
        QMessageBox.information(self, "Flag profile imported", "\n\n".join(notes))
        return new

    def export_profile(self, path=None) -> Optional[Path]:
        """Export… : the selected profile, as it is now, to one file."""
        from parameter_extractor import flag_sharing as share
        from PySide6.QtWidgets import QFileDialog
        p = self.profile()
        if p.built_in:
            return None
        if path is None:
            name = "".join(ch for ch in p.name if ch not in '/\\:*?"<>|').strip() or p.id
            start = Path.home() / "Desktop" if (Path.home() / "Desktop").is_dir() else Path.home()
            path, _ = QFileDialog.getSaveFileName(self, "Export a flag profile", str(start / (name + share.SUFFIX)),
                                                  f"Flag profiles (*{share.SUFFIX})")
            if not path:
                return None
        try:
            out = share.export_profile(p, Path(path))
        except (share.FlagShareError, OSError) as e:
            QMessageBox.warning(self, "Export a flag profile", f"The profile wasn't exported: {e}")
            return None
        QMessageBox.information(self, "Flag profile exported",
                                f"'{p.name}' was written to:\n{out}\n\nThe other person opens it with Flags > "
                                f"Import a flag profile…, the Import… button here, or by dropping it on the window.")
        return out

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
                                     "changed: Duplicate it, or make a New one, to change flags or add rules.",
                                     wordWrap=True)
        mute(self.read_only_note)
        v.addWidget(self.read_only_note)
        split = QSplitter(Qt.Orientation.Vertical)
        self.tree = _FlagTree()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Flag", "Listed under (in “Things to check”)", "Shown", "Settings"])
        self.tree.setUniformRowHeights(False)
        self.tree.setRootIsDecorated(True)
        self.tree.setAnimated(True)
        self.tree.setExpandsOnDoubleClick(False)            # a click opens a section; a double click would undo it
        self.tree.setIndentation(18)
        head = self.tree.header()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(self.C_NAME, QHeaderView.ResizeMode.Stretch)
        head.setSectionResizeMode(self.C_GROUP, QHeaderView.ResizeMode.Stretch)
        head.setSectionResizeMode(self.C_SHOWN, QHeaderView.ResizeMode.Fixed)
        head.setSectionResizeMode(self.C_SETTINGS, QHeaderView.ResizeMode.Fixed)
        head.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.tree.setColumnWidth(self.C_SHOWN, 190)
        self.tree.setColumnWidth(self.C_SETTINGS, 130)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.currentItemChanged.connect(lambda cur, _prev: self._selected(cur))
        self.tree.itemExpanded.connect(lambda it: self._opened(it, True))
        self.tree.itemCollapsed.connect(lambda it: self._opened(it, False))
        self.tree.itemClicked.connect(lambda it, _c: self._toggle_section(it))
        split.addWidget(self.tree)
        self.details = QStackedWidget()
        self.details.addWidget(self._scrolled(self._flag_details()))
        self.details.addWidget(self._scrolled(self._rule_details()))
        self.details.addWidget(self._scrolled(self._blank_details()))
        self.details.addWidget(self._scrolled(self._section_details()))
        self.details.setCurrentIndex(PAGE_BLANK)
        split.addWidget(self.details)
        split.setSizes([370, 430])
        v.addWidget(split, 1)
        bottom = QHBoxLayout()
        self.summary = QLabel()
        mute(self.summary)
        bottom.addWidget(self.summary, 1)
        self.new_rule_btn = QPushButton("New rule", clicked=lambda: self._new_rule())
        bottom.addWidget(self.new_rule_btn)
        self.reset_profile_btn = QPushButton("Reset every flag", clicked=lambda: self._reset_profile())
        self.reset_profile_btn.setToolTip("Back to the built-in settings for every flag and condition of this profile "
                                          "(its rules are kept)")
        bottom.addWidget(self.reset_profile_btn)
        v.addLayout(bottom)
        return w

    @staticmethod
    def _scrolled(inner: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        area.setWidget(inner)
        return area

    @staticmethod
    def _heading(text: str) -> QLabel:
        """A part of the details page: small bold capitals, muted."""
        label = QLabel(text.upper())
        f = label.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 0.86)
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 108)
        label.setFont(f)
        mute(label)
        return label

    @staticmethod
    def _title() -> QLabel:
        label = QLabel()
        f = label.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 1.12)
        label.setFont(f)
        return label

    def _flag_details(self) -> QWidget:
        """A flag's page (laid out more cleanly): its name and what it is; how it is shown in the
        lists; how it's checked; its settings -- each part under a small heading, with a thin line between them,
        the labels in one right-aligned column."""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 10, 12, 6)
        v.setSpacing(4)
        top = QHBoxLayout()
        self.detail_title = self._title()
        top.addWidget(self.detail_title, 1)
        self.detail_kind = QLabel()
        self.detail_kind.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        mute(self.detail_kind)
        top.addWidget(self.detail_kind, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        v.addLayout(top)
        self.detail_text = QLabel(wordWrap=True)
        self.detail_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(self.detail_text)

        v.addWidget(_Divider())
        self.lists_heading = self._heading("In the lists")
        v.addWidget(self.lists_heading)
        self.form = self._form()
        self.label_edit = QLineEdit()
        self.label_edit.textEdited.connect(lambda t: self._set_kind(label=t.strip()))
        self.label_edit.setToolTip(f"What {THINGS} and the Flagged values window call this flag. Leave it empty for "
                                   f"the app's own name (shown greyed).")
        self.group_combo = QComboBox()
        self.group_combo.activated.connect(lambda _i: self._set_kind(group=self.group_combo.currentData()))
        self.group_combo.setToolTip(f"The heading {THINGS} lists this flag under (flags about one row are listed "
                                    f"under the row)")
        self.new_group_edit = QLineEdit(placeholderText="a new heading")
        self.new_group_edit.returnPressed.connect(lambda: self._new_group())
        self.new_group_btn = QPushButton("Add heading", clicked=lambda: self._new_group())
        self.form.addRow(self._label("Name in lists"), self.label_edit)
        self.form.addRow(self._label("Listed under"), self._row((self.group_combo, 1)))
        self.form.addRow(self._label(""), self._row((self.new_group_edit, 1), self.new_group_btn))
        v.addLayout(self.form)

        v.addWidget(_Divider())
        self.how_heading = self._heading("How it's checked")
        v.addWidget(self.how_heading)
        self.how_form = self._form()
        self.how_when, self.how_looks, self.how_test = (QLabel(wordWrap=True) for _ in range(3))
        for label in (self.how_when, self.how_looks, self.how_test):
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.how_form.addRow(self._label("When", beside_box=False), self.how_when)
        self.how_form.addRow(self._label("Looks at", beside_box=False), self.how_looks)
        self.how_form.addRow(self._label("Raised when", beside_box=False), self.how_test)
        v.addLayout(self.how_form)

        v.addWidget(_Divider())
        self.settings_heading = self._heading("Settings")
        v.addWidget(self.settings_heading)
        self.conditions_box = self._form()
        v.addLayout(self.conditions_box)
        self.conditions_note = QLabel(wordWrap=True)
        mute(self.conditions_note)
        v.addWidget(self.conditions_note)
        row = QHBoxLayout()
        row.setContentsMargins(0, 6, 0, 0)
        self.like_btn = QPushButton("Make a rule like this", clicked=lambda: self._rule_like())
        self.like_btn.setToolTip("A rule of your own that flags the same kind of thing, with every setting yours to "
                                 "change")
        row.addWidget(self.like_btn)
        row.addStretch(1)
        self.reset_kind_btn = QPushButton("Reset this flag", clicked=lambda: self._reset_kind())
        self.reset_kind_btn.setToolTip("This flag's name, heading, how it's shown and its conditions back to the "
                                       "built-in ones")
        row.addWidget(self.reset_kind_btn)
        v.addLayout(row)
        v.addStretch(1)
        self._condition_widgets: Dict[str, QWidget] = {}
        return w

    def _blank_details(self) -> QWidget:
        """Nothing selected (as the window opens): a line saying what selecting shows."""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 10, 12, 6)
        hint = QLabel("Select a flag to see how it's checked, change how it's listed, or set its conditions. Click a "
                      "section to open it.", wordWrap=True)
        mute(hint)
        v.addWidget(hint)
        v.addStretch(1)
        return w

    def _section_details(self) -> QWidget:
        """A section clicked: its flags, each with what raises it."""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 10, 12, 6)
        self.section_title = self._title()
        v.addWidget(self.section_title)
        self.section_text = QLabel(wordWrap=True)
        self.section_text.setTextFormat(Qt.TextFormat.RichText)
        self.section_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(_Divider())
        v.addWidget(self.section_text)
        v.addStretch(1)
        return w

    @staticmethod
    def _form() -> QFormLayout:
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(7)
        return form

    @staticmethod
    def _label(text: str, beside_box: bool = True) -> QLabel:
        """A form's label: one width on every part of the page, so the fields line up; muted; level with the text
        of the box beside it (the top of a wrapped text otherwise)."""
        label = QLabel(text)
        if beside_box:
            label.setContentsMargins(0, 5, 0, 0)
        label.setMinimumWidth(LABEL_WIDTH)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        mute(label)
        return label

    def _rule_details(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 10, 12, 6)
        v.setSpacing(4)
        top = QHBoxLayout()
        self.rule_title = self._title()
        top.addWidget(self.rule_title, 1)
        kind = QLabel("your rule")
        mute(kind)
        top.addWidget(kind, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        v.addLayout(top)
        self.rule_sentence = QLabel(wordWrap=True)
        self.rule_sentence.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(self.rule_sentence)
        self.rule_problem = QLabel(wordWrap=True)
        mute(self.rule_problem)
        v.addWidget(self.rule_problem)
        v.addWidget(_Divider())
        v.addWidget(self._heading("The rule"))
        self.rule_form = self._form()
        self.rule_enabled = QCheckBox("Check this rule in runs")
        self.rule_enabled.toggled.connect(lambda on: self._set_rule(enabled=bool(on)))
        self.rule_name = QLineEdit()
        self.rule_name.textEdited.connect(lambda t: self._set_rule(name=t.strip()))
        self.rule_name.setToolTip("The flag's name in “Things to check” and the Flagged values window")
        self.rule_type = QComboBox()
        for tid, words in fr.TYPES:
            self.rule_type.addItem(words, tid)
        self.rule_type.activated.connect(lambda _i: self._set_rule(type=self.rule_type.currentData()))
        self.rule_columns = QLineEdit(placeholderText="initial_temperature_C   or   sampled_*_%yield, sampled_*_mM")
        self.rule_columns.setToolTip("Dataset columns, separated by commas; * stands for any text. Values are in "
                                     "the unit the column's name ends with.")
        self.rule_columns.textEdited.connect(lambda t: self._set_rule(columns=t))
        self.rule_low = QLineEdit(placeholderText="none")
        self.rule_low.textEdited.connect(lambda t: self._set_rule(low=_float_or_none(t)))
        self.rule_high = QLineEdit(placeholderText="none")
        self.rule_high.textEdited.connect(lambda t: self._set_rule(high=_float_or_none(t)))
        range_row = self._row(QLabel("below"), (self.rule_low, 1), QLabel("or above"), (self.rule_high, 1))
        self.rule_op = QComboBox()
        for op in fr.OPS:
            self.rule_op.addItem(fr.OP_WORDS[op], op)
        self.rule_op.activated.connect(lambda _i: self._set_rule(op=self.rule_op.currentData()))
        self.rule_other = QLineEdit(placeholderText="another column, or a number")
        self.rule_other.textEdited.connect(lambda t: self._set_rule(other=t))
        self.rule_tolerance = QDoubleSpinBox(minimum=0.0, maximum=1000.0, singleStep=1.0, decimals=1, suffix=" %")
        self.rule_tolerance.setToolTip("Leeway, as a share of the larger value: '= within 2 %', '> by more than 2 %'")
        self.rule_tolerance.valueChanged.connect(lambda x: self._set_rule(tolerance=float(x)))
        compare_row = self._row(self.rule_op, (self.rule_other, 1), QLabel("leeway"), self.rule_tolerance)
        self.rule_requires = QLineEdit(placeholderText="initial_*, stock_*")
        self.rule_requires.setToolTip("The row should have a value of at least one of these columns too")
        self.rule_requires.textEdited.connect(lambda t: self._set_rule(other=t))
        self.rule_words = QLineEdit(placeholderText="words, or a regular expression")
        self.rule_words.textEdited.connect(lambda t: self._set_rule(words=t))
        self.rule_regex = QCheckBox("a regular expression")
        self.rule_regex.toggled.connect(lambda on: self._set_rule(regex=bool(on)))
        text_row = self._row((self.rule_words, 1), self.rule_regex)
        self.rule_source = QComboBox()
        for sid, words in fr.SOURCES:
            self.rule_source.addItem(words, sid)
        self.rule_source.activated.connect(lambda _i: self._set_rule(source=self.rule_source.currentData()))
        self.rule_set = QComboBox()
        for sid, words in fr.SET_CHECKS:
            self.rule_set.addItem(words, sid)
        self.rule_set.activated.connect(lambda _i: self._set_rule(set_check=self.rule_set.currentData()))
        self.rule_min_rows = QSpinBox(minimum=2, maximum=1000, suffix=" rows")
        self.rule_min_rows.valueChanged.connect(lambda n: self._set_rule(min_rows=int(n)))
        set_row = self._row((self.rule_set, 1), QLabel("in sets of at least"), self.rule_min_rows)
        self.rule_expression = QLineEdit(placeholderText="duration_hr == series_max(duration_hr) and "
                                                         "sum_of(\"^sampled_.*_%yield$\") > 100")
        self.rule_expression.setToolTip("The formula language of data packs (Formulas tab): columns, numbers, + - * / "
                                        "**, < <= > >= == !=, and / or / not, abs, min, max, sqrt, ln, log10, first(), "
                                        "ifelse(), sum_of(\"regex\") ..., series_max(x) ... over the row's set. True "
                                        "(not zero) flags the row; a missing column leaves it unflagged.")
        self.rule_expression.textEdited.connect(lambda t: self._set_rule(expression=t))
        self.rule_advice = QLineEdit(placeholderText="what the reviewer should check (added to the flag)")
        self.rule_advice.textEdited.connect(lambda t: self._set_rule(advice=t))
        self._rule_rows: Dict[str, QWidget] = {}
        for key, label, field_ in (("enabled", "", self.rule_enabled), ("name", "Name in lists:", self.rule_name),
                                   ("type", "Flag when:", self.rule_type), ("columns", "Columns:", self.rule_columns),
                                   ("range", "Flag values:", range_row), ("compare", "The value:", compare_row),
                                   ("requires", "But none of:", self.rule_requires),
                                   ("text", "The text contains:", text_row),
                                   ("source", "The value was:", self.rule_source), ("set", "The value:", set_row),
                                   ("formula", "Formula:", self.rule_expression),
                                   ("advice", "Note to add:", self.rule_advice)):
            self.rule_form.addRow(self._label(label.rstrip(":")), field_)
            self._rule_rows[key] = field_
        v.addLayout(self.rule_form)
        v.addWidget(_Divider())
        v.addWidget(self._heading("Try it"))
        row = QHBoxLayout()
        self.try_btn = QPushButton("Try on a run…", clicked=lambda: self._try_rule())
        self.try_btn.setToolTip("What this rule would flag on a finished run's (or a queue's) saved values. Free; "
                                "nothing is written.")
        row.addWidget(self.try_btn)
        row.addStretch(1)
        self.delete_rule_btn = QPushButton("Delete rule", clicked=lambda: self._delete_rule())
        row.addWidget(self.delete_rule_btn)
        v.addLayout(row)
        self.try_result = QLabel(wordWrap=True)
        self.try_result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(self.try_result)
        note = QLabel("Rules are checked on every run's finished values, for every data pack, after the app's own "
                      "checks; their flags are listed under the row they're about. They apply to new runs and to "
                      "rebuilds of earlier ones.", wordWrap=True)
        mute(note)
        v.addWidget(note)
        v.addStretch(1)
        completer = QCompleter(fr.known_columns(), self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        for edit in (self.rule_columns, self.rule_other, self.rule_requires):
            edit.setCompleter(completer)
        return w

    @staticmethod
    def _row(*parts) -> QWidget:
        holder = QWidget()
        lay = QHBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        for part in parts:
            widget, stretch = part if isinstance(part, tuple) else (part, 0)
            lay.addWidget(widget, stretch)
        return holder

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
        self.reset_profile_btn.setEnabled(editable and _flags_changed(p))
        self.use_btn.setEnabled(p.id != self.active)
        self.export_btn.setEnabled(not p.built_in)
        self.new_rule_btn.setToolTip("A flag of your own: a test on the run's values, made from the checks the app "
                                     "already has" + ("" if editable else ". The built-in profile can't be changed: "
                                                      "a copy of it is made for the rule."))
        if self._kind and fr.is_rule(self._kind) and p.rule(self._kind) is None:
            self._kind = None
        self._fill_tree()

    # ---- the tree ----------------------------------------------------------------------------------------------------

    def _fill_tree(self) -> None:
        p = self.profile()
        editable = not p.built_in
        self._loading = True
        self.tree.blockSignals(True)
        self.tree.clear()
        titles = p.all_groups()
        for sid, title, kinds in fs.SECTIONS:
            section = self._section_item(sid, title, kinds, p, editable)
            for kid in kinds:
                item = QTreeWidgetItem([p.label(kid), titles.get(p.group(kid), p.group(kid)), "", ""])
                item.setData(self.C_NAME, KIND_ROLE, kid)
                item.setToolTip(self.C_NAME, fs.kind(kid).description)
                item.setToolTip(self.C_GROUP, "The heading “Things to check” lists this flag under")
                section.addChild(item)
                self.tree.setItemWidget(item, self.C_SHOWN, self._shown_combo(
                    {p.shown(kid)}, editable, lambda v, k=kid: self._set_shown((k,), v)))
                self._style_kind_item(item, p, kid)
        rules = self._section_item(RULES, "Your own rules", tuple(fr.kind_of(r["id"]) for r in p.rules), p, editable)
        for r in p.rules:
            kid = fr.kind_of(r["id"])
            item = QTreeWidgetItem([p.label(kid), "listed under its row", "", ""])
            item.setData(self.C_NAME, KIND_ROLE, kid)
            item.setToolTip(self.C_NAME, fr.describe(r))
            rules.addChild(item)
            self.tree.setItemWidget(item, self.C_SHOWN, self._shown_combo(
                {p.shown(kid)}, editable, lambda v, k=kid: self._set_shown((k,), v)))
            self._style_kind_item(item, p, kid)
        if not p.rules:
            empty = QTreeWidgetItem(["No rules yet: New rule (below) makes one from the checks the app has."])
            empty.setFlags(Qt.ItemFlag.ItemIsEnabled)
            empty.setForeground(self.C_NAME, self.palette().placeholderText())
            rules.addChild(empty)
            empty.setFirstColumnSpanned(True)
        for section in self.sections():
            section.setExpanded(section.data(self.C_NAME, SECTION_ROLE) in self._open)
        self.tree.blockSignals(False)
        self._loading = False
        n_hidden = sum(p.shown(k) == "hidden" for k in fs.CATALOGUE)
        n_notes = sum(p.shown(k) == "note" for k in fs.CATALOGUE)
        self.summary.setText(f"{len(fs.CATALOGUE)} kinds of flag: {len(fs.CATALOGUE) - n_hidden - n_notes} listed, "
                             f"{n_notes} as notes, {n_hidden} hidden (kept with the run)."
                             + (f" {len(p.conditions)} condition(s) changed." if p.conditions else "")
                             + (f" {len(p.rules)} rule(s) of your own." if p.rules else ""))
        self._filter()
        if self._kind:
            self._select_kind(self._kind)
        elif self._section:
            self._show_section(self._section)
        else:                                       # nothing selected (as the window opens): a blank page
            self.details.setCurrentIndex(PAGE_BLANK)
            self._mark_current()

    def _section_item(self, sid: str, title: str, kinds, p: fs.Profile, editable: bool) -> QTreeWidgetItem:
        """A section: a taller line in a larger bold face with a count of its flags (and how many are notes or
        hidden) and a box that sets all of its flags at once; a thin line above it with space on both sides
        (_FlagTree.drawRow), the band only on the current section. Opens and closes on a
        click."""
        n_hidden = sum(p.shown(k) == "hidden" for k in kinds)
        n_notes = sum(p.shown(k) == "note" for k in kinds)
        if sid == RULES:
            count = f"{len(kinds)} rule{'s' if len(kinds) != 1 else ''}" if kinds else "none yet"
        else:
            count = f"{len(kinds)} flag{'s' if len(kinds) != 1 else ''}"
        extra = ", ".join(x for x in (f"{n_notes} as notes" if n_notes else "",
                                      f"{n_hidden} hidden" if n_hidden else "") if x)
        item = QTreeWidgetItem([title, count + (f"  ({extra})" if extra else ""), "", ""])
        item.setData(self.C_NAME, SECTION_ROLE, sid)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)                      # not selectable: a click opens / closes it
        item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        big = QFont(self.font())
        big.setBold(True)
        big.setPointSizeF(big.pointSizeF() * 1.18)
        item.setFont(self.C_NAME, big)
        gap = SECTION_GAP if self.tree.topLevelItemCount() else 0
        for c in range(4):
            item.setSizeHint(c, QSize(0, SECTION_HEIGHT + gap))
        item.setForeground(self.C_GROUP, self.palette().placeholderText())
        item.setToolTip(self.C_NAME, "Click to open or close")
        self.tree.addTopLevelItem(item)
        if kinds:
            combo = self._shown_combo({p.shown(k) for k in kinds}, editable,
                                      lambda v, ks=tuple(kinds): self._set_shown(ks, v))
            combo.setToolTip(f"How every flag of '{title}' is shown")
            holder = self._row(combo)                  # transparent: the band painted under it shows through
            holder.layout().setContentsMargins(0, gap + 4, 4, 4)
            holder.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            holder.setAutoFillBackground(False)
            self.tree.setItemWidget(item, self.C_SHOWN, holder)
        return item

    def _band(self) -> QBrush:
        """A section's band: the list's background 30 % of the way to the accent colour (alternateBase is a
        glaring light grey on some dark palettes), so it reads on every theme."""
        pal = self.palette()
        base = pal.base().color()
        high = pal.accent().color() if hasattr(pal, "accent") else pal.highlight().color()  # macOS: grey highlight
        mix = lambda a, b: round(a + (b - a) * 0.30)                                        # when inactive
        return QBrush(QColor(mix(base.red(), high.red()), mix(base.green(), high.green()),
                             mix(base.blue(), high.blue())))

    def _opened(self, item: QTreeWidgetItem, is_open: bool) -> None:
        sid = item.data(self.C_NAME, SECTION_ROLE)
        if sid and not self.find_edit.text().strip():            # a search opens sections without remembering them
            (self._open.add if is_open else self._open.discard)(sid)

    def _toggle_section(self, item: QTreeWidgetItem) -> None:
        if item is not None and item.data(self.C_NAME, SECTION_ROLE):
            item.setExpanded(not item.isExpanded())
            self._kind = None
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(None)
            self.tree.blockSignals(False)
            self._show_section(item.data(self.C_NAME, SECTION_ROLE))

    def _show_section(self, sid: str) -> None:
        """A section's overview below the list: its flags, each with what raises it."""
        import html
        p = self.profile()
        self._section = sid
        if sid == RULES:
            title = "Your own rules"
            entries = [(p.label(fr.kind_of(r["id"])), fr.describe(r)) for r in p.rules] or \
                [("No rules yet", "New rule (below the list) makes one from the checks the app has.")]
        else:
            title, kinds = next(((t, ks) for i, t, ks in fs.SECTIONS if i == sid), (sid, ()))
            entries = [(p.label(k), fs.kind(k).description) for k in kinds]
        self.section_title.setText(title)
        self.section_text.setText("".join(f"<p style='margin-bottom:6px'><b>{html.escape(name, quote=False)}</b><br>"
                                          f"{html.escape(words, quote=False)}</p>" for name, words in entries))
        self.details.setCurrentIndex(PAGE_SECTION)
        self._mark_current()

    def _mark_current(self) -> None:
        """The band on the current section only: the one clicked, or the one of the selected flag."""
        current = self._section
        if self._kind:
            item = self.item_for(self._kind)
            current = item.parent().data(self.C_NAME, SECTION_ROLE) if item is not None and item.parent() else None
        band = self._band()
        for section in self.sections():
            on = section.data(self.C_NAME, SECTION_ROLE) == current
            for c in range(4):
                section.setBackground(c, band if on else QBrush())

    def sections(self) -> List[QTreeWidgetItem]:
        return [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]

    def kind_items(self) -> List[QTreeWidgetItem]:
        return [s.child(j) for s in self.sections() for j in range(s.childCount())
                if s.child(j).data(self.C_NAME, KIND_ROLE)]

    def item_for(self, kid: str) -> Optional[QTreeWidgetItem]:
        return next((it for it in self.kind_items() if it.data(self.C_NAME, KIND_ROLE) == kid), None)

    def shown_box(self, item: QTreeWidgetItem) -> Optional[QComboBox]:
        w = self.tree.itemWidget(item, self.C_SHOWN)
        return w if isinstance(w, QComboBox) else (w.findChild(QComboBox) if w is not None else None)

    def _style_kind_item(self, item: QTreeWidgetItem, p: fs.Profile, kid: str) -> None:
        """A flag's line: hidden flags in muted italics; its group and settings in the secondary colour, a change
        to the flag in bold."""
        muted = self.palette().placeholderText()
        hidden = p.shown(kid) == "hidden"
        f = QFont(self.font())
        f.setItalic(hidden)
        item.setFont(self.C_NAME, f)
        item.setForeground(self.C_NAME, muted if hidden else self.palette().text())
        item.setForeground(self.C_GROUP, muted)
        rule = p.rule(kid)
        n = sum(c.kind == kid for c in fs.CONDITIONS.values())
        changed = rule is None and self._kind_changed(p, kid)
        if rule is not None:
            words = (["off"] if not rule.get("enabled", True) else []) + (["incomplete"] if fr.problem(rule) else [])
            words = words or [TYPE_WORDS.get(rule["type"], rule["type"])]
        else:
            words = [f"{n} condition{'s' if n != 1 else ''}"] if n else ["fixed test"]
            if changed:
                words.append("changed")
        item.setText(self.C_SETTINGS, " · ".join(words))
        bold = QFont(self.font())
        bold.setBold(changed)
        item.setFont(self.C_SETTINGS, bold)
        item.setForeground(self.C_SETTINGS, self.palette().text() if changed else muted)
        item.setToolTip(self.C_SETTINGS, fr.describe(rule) if rule is not None else
                        "Changed from the built-in settings" if changed else
                        "Select the flag to set its conditions below" if n else
                        "No settings: select it to see how it's checked")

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
        """Find: the flags whose name, id, description, how it's checked or heading has the text; their sections
        opened while searching (the ones the user opened come back when the text is cleared)."""
        text = self.find_edit.text().strip().lower()
        p = self.profile()
        self.tree.blockSignals(True)
        for section in self.sections():
            has = False
            for j in range(section.childCount()):
                item = section.child(j)
                kid = item.data(self.C_NAME, KIND_ROLE)
                if not kid:
                    item.setHidden(bool(text))
                    continue
                how = fr.describe(p.rule(kid) or {}) if fr.is_rule(kid) else " ".join(fs.HOW.get(kid, ()))
                match = not text or any(text in t for t in (
                    item.text(self.C_NAME).lower(), kid, fs.kind(kid).description.lower(), how.lower(),
                    item.text(self.C_GROUP).lower()))
                item.setHidden(not match)
                has = has or match
            section.setHidden(bool(text) and not has)
            section.setExpanded(has if text else section.data(self.C_NAME, SECTION_ROLE) in self._open)
        self.tree.blockSignals(False)

    # ---- one flag ----------------------------------------------------------------------------------------------------

    def _selected(self, item: Optional[QTreeWidgetItem]) -> None:
        if item is not None and item.data(self.C_NAME, KIND_ROLE):
            self._kind, self._section = item.data(self.C_NAME, KIND_ROLE), None
            self._show_kind()

    def _select_kind(self, kid: str) -> None:
        item = self.item_for(kid)
        if item is not None:
            section = item.parent()
            self.tree.blockSignals(True)
            if section is None or section.isExpanded():
                self.tree.setCurrentItem(item)
            else:                                          # current in a closed section: the view would open it
                self.tree.setCurrentItem(None)
            self.tree.blockSignals(False)
        self._kind, self._section = kid, None
        self._show_kind()

    def _show_kind(self) -> None:
        p, kid = self.profile(), self._kind
        if not kid:
            return
        self._mark_current()
        if fr.is_rule(kid):
            self._show_rule()
            return
        self.details.setCurrentIndex(PAGE_FLAG)
        editable = not p.built_in
        entry = fs.kind(kid)
        self._loading = True
        self.detail_title.setText(p.label(kid))
        self.detail_text.setText(entry.description or "")
        self.detail_kind.setText(kid)
        self.detail_kind.setToolTip("The flag's kind, as in plausibility_flags.json")
        self.label_edit.setText((p.kinds.get(kid) or {}).get("label", ""))
        self.label_edit.setPlaceholderText(entry.label)
        self.label_edit.setReadOnly(not editable)
        self.group_combo.clear()
        for gid, title in p.all_groups().items():
            self.group_combo.addItem(title, gid)
        self.group_combo.setCurrentIndex(max(self.group_combo.findData(p.group(kid)), 0))
        for w in (self.group_combo, self.new_group_edit, self.new_group_btn):
            w.setEnabled(editable)
        when, looks, test = fs.HOW.get(kid, ("", "", ""))
        self.how_when.setText(when[:1].upper() + when[1:] if when else "—")
        self.how_looks.setText(looks[:1].upper() + looks[1:] if looks else "—")
        self.how_test.setText(test or "—")
        while self.conditions_box.rowCount():
            self.conditions_box.removeRow(0)
        self._condition_widgets = {}
        conditions = [c for c in fs.CONDITIONS.values() if c.kind == kid]
        for c in conditions:
            self.conditions_box.addRow(self._label(c.label), self._condition_widget(c, p, editable))
        can_like = fr.like(kid, p.label(kid)) is not None
        if conditions:
            self.conditions_note.setText("Conditions apply to new runs and to rebuilds of earlier ones.")
        else:
            self.conditions_note.setText("None: this test is fixed in the app. You can change how the flag is named, "
                                         "listed and shown"
                                         + ("; to flag the same kind of thing with settings of your own, make a "
                                            "rule like it." if can_like else
                                            "; New rule (below) flags something of your own."))
        self.like_btn.setVisible(can_like)
        self.reset_kind_btn.setEnabled(editable and self._kind_changed(p, kid))
        self._loading = False

    def _condition_widget(self, c: fs.Condition, p: fs.Profile, editable: bool) -> QWidget:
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
        unit = QLabel(f"{c.unit}   (built in: {c.default:g})" if not c.choices else f"(built in: {c.default})")
        mute(unit)
        holder = self._row(w, unit)
        holder.layout().addStretch(1)
        self._condition_widgets[c.key] = w
        return holder

    # ---- one rule ----------------------------------------------------------------------------------------------------

    def _show_rule(self) -> None:
        p, kid = self.profile(), self._kind
        rule = p.rule(kid)
        if rule is None:
            return
        self.details.setCurrentIndex(PAGE_RULE)
        editable = not p.built_in
        self._loading = True
        self.rule_title.setText(p.label(kid))
        self.rule_enabled.setChecked(bool(rule.get("enabled", True)))
        self.rule_name.setText(rule.get("name", ""))
        self.rule_type.setCurrentIndex(max(self.rule_type.findData(rule["type"]), 0))
        self.rule_columns.setText(str(rule.get("columns") or ""))
        self.rule_low.setText(_shown_number(rule.get("low")))
        self.rule_high.setText(_shown_number(rule.get("high")))
        self.rule_op.setCurrentIndex(max(self.rule_op.findData(rule.get("op")), 0))
        self.rule_other.setText(str(rule.get("other") or ""))
        self.rule_requires.setText(str(rule.get("other") or ""))
        self.rule_tolerance.setValue(float(rule.get("tolerance") or 0))
        self.rule_words.setText(str(rule.get("words") or ""))
        self.rule_regex.setChecked(bool(rule.get("regex")))
        self.rule_source.setCurrentIndex(max(self.rule_source.findData(rule.get("source")), 0))
        self.rule_set.setCurrentIndex(max(self.rule_set.findData(rule.get("set_check")), 0))
        self.rule_min_rows.setValue(int(rule.get("min_rows") or 2))
        self.rule_expression.setText(str(rule.get("expression") or ""))
        self.rule_advice.setText(str(rule.get("advice") or ""))
        for w in (self.rule_enabled, self.rule_name, self.rule_type, self.rule_columns, self.rule_low, self.rule_high,
                  self.rule_op, self.rule_other, self.rule_requires, self.rule_tolerance, self.rule_words,
                  self.rule_regex, self.rule_source, self.rule_set, self.rule_min_rows, self.rule_expression,
                  self.rule_advice, self.delete_rule_btn):
            w.setEnabled(editable)
        self._rule_fields(rule["type"])
        self._rule_words(rule)
        self.try_result.clear()
        self._loading = False

    def _rule_fields(self, rule_type: str) -> None:
        """Only the fields the rule's type uses."""
        shown = {"enabled", "name", "type", "advice", rule_type} | ({"columns"} if rule_type != "formula" else set())
        for key, w in self._rule_rows.items():
            self.rule_form.setRowVisible(w, key in shown)

    def _rule_words(self, rule: dict) -> None:
        self.rule_sentence.setText(fr.describe(rule))
        why = fr.problem(rule)
        self.rule_problem.setText(f"Not checked yet: {why}." if why else "")
        self.rule_problem.setVisible(bool(why))
        self.try_btn.setEnabled(not why)

    def _set_rule(self, **values) -> None:
        if not self._editable() or not self._kind:
            return
        p = self.profile()
        rule = p.rule(self._kind)
        if rule is None:
            return
        rule.update(values)
        if "type" in values:
            self._rule_fields(rule["type"])
            if rule["type"] == "requires":
                self.rule_requires.setText(str(rule.get("other") or ""))
            elif rule["type"] == "compare":
                self.rule_other.setText(str(rule.get("other") or ""))
        self.rule_title.setText(p.label(self._kind))
        self._rule_words(rule)
        item = self.item_for(self._kind)
        if item is not None:
            item.setText(self.C_NAME, p.label(self._kind))
            item.setToolTip(self.C_NAME, fr.describe(rule))
            self._style_kind_item(item, p, self._kind)

    def _new_rule(self, rule: Optional[dict] = None) -> None:
        if self.profile().built_in:                 # the built-in profile can't change: a copy of it takes the rule
            self._new_profile(copy_of=self.profile())
        p = self.profile()
        rule = rule or dict(fr.blank("range"), name="New rule")
        rule["id"] = fs.new_id(rule.get("name") or "rule", {r["id"] for r in p.rules})
        p.rules.append(rule)
        self._open.add(RULES)
        self._kind = fr.kind_of(rule["id"])
        self.find_edit.clear()
        self._fill_tree()
        self.rule_name.setFocus()
        self.rule_name.selectAll()

    def _rule_like(self) -> None:
        if self._kind:
            rule = fr.like(self._kind, self.profile().label(self._kind))
            if rule is not None:
                self._new_rule(rule)

    def _delete_rule(self) -> None:
        p = self.profile()
        if not self._editable() or not self._kind or p.rule(self._kind) is None:
            return
        if QMessageBox.question(self, "Delete rule", f"Delete the rule '{p.label(self._kind)}'?") \
                != QMessageBox.StandardButton.Yes:
            return
        rid = self._kind[len(fr.PREFIX):]
        p.rules = [r for r in p.rules if r["id"] != rid]
        p.kinds.pop(self._kind, None)
        self._kind = None
        self._fill_tree()

    def _try_rule(self, folder: Optional[str] = None) -> None:
        rule = self.profile().rule(self._kind or "")
        if rule is None:
            return
        if folder is None:
            start = widgets.documents_dir() / "Parameter Extractor"
            folder = QFileDialog.getExistingDirectory(self, "A finished run's or queue's folder",
                                                      str(start if start.is_dir() else Path.home()))
        if not folder:
            return
        trial = fr.try_on_folder(rule, Path(folder))
        lines = [trial.summary()]
        lines += [f"    {paper}, row {fid}: {words}" for paper, fid, words in trial.flagged[:6]]
        if len(trial.flagged) > 6:
            lines.append(f"    ... and {len(trial.flagged) - 6} more")
        self.try_result.setText("\n".join(lines))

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
            self._fill_tree()
        else:
            self._refresh_item(self._kind)
        self.reset_profile_btn.setEnabled(_flags_changed(p))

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
        self._fill_tree()
        self.reset_profile_btn.setEnabled(_flags_changed(p))

    def _refresh_item(self, kid: str) -> None:
        p = self.profile()
        item = self.item_for(kid)
        if item is not None:
            item.setText(self.C_NAME, p.label(kid))
            self._style_kind_item(item, p, kid)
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
        self._refresh_item(fs.CONDITIONS[key].kind)
        self.reset_profile_btn.setEnabled(_flags_changed(p))

    def _reset_kind(self) -> None:
        if not self._editable() or not self._kind:
            return
        p = self.profile()
        p.kinds.pop(self._kind, None)
        for c in fs.CONDITIONS.values():
            if c.kind == self._kind:
                p.conditions.pop(c.key, None)
        self._fill_tree()

    def _reset_profile(self) -> None:
        """Every flag back to the built-in settings; the profile's rules (and how they're shown) are kept."""
        if not self._editable():
            return
        p = self.profile()
        p.kinds = {k: v for k, v in p.kinds.items() if fr.is_rule(k)}
        p.conditions, p.groups = {}, {}
        self._show_profile()

    # ---- the walkthrough (the same form as the other windows' walkthroughs) --------------------------

    def start_tour(self) -> None:
        from parameter_extractor.gui.tour import GuidedTour
        if self.tour is not None:
            return

        def ended(_finished):
            self.tour = None
            self.tour_btn.setEnabled(True)
        self.tour = GuidedTour(self, tour_steps(self), persistent=False, on_end=ended, skip_label="End walkthrough")
        self.tour_btn.setEnabled(False)
        self.tour.start()

    def open_section(self, sid: str) -> None:
        """A section opened, as a click would (the walkthrough's steps)."""
        section = next((s for s in self.sections() if s.data(self.C_NAME, SECTION_ROLE) == sid), None)
        if section is not None and not section.isExpanded():
            section.setExpanded(True)
            self._open.add(sid)

    def _save(self) -> None:
        fs.save(self.profiles, self.active)
        self.saved = True
        self.accept()


def _flags_changed(p: fs.Profile) -> bool:
    """Changes to the app's own flags (not the rules)."""
    return bool(p.conditions or p.groups or any(not fr.is_rule(k) for k in p.kinds))


def _float_or_none(text: str) -> Optional[float]:
    try:
        return float(text.strip().replace(",", "."))
    except ValueError:
        return None


def _shown_number(x) -> str:
    return "" if x is None else f"{float(x):g}"


class _FlagTree(QTreeWidget):
    """The flags' tree: above every section but the first, a gap with a thin line in its middle, in the faint colour
    of the app's row separators (widgets.RowSeparatorDelegate); the section's own line is drawn below the gap."""

    def drawRow(self, painter, options, index):
        if index.parent().isValid() or index.row() == 0:
            super().drawRow(painter, options, index)
            return
        line = QColor(self.palette().text().color())
        line.setAlphaF(0.22)
        painter.save()
        painter.setPen(QPen(line, 1))
        y = options.rect.top() + SECTION_GAP // 2
        painter.drawLine(self.viewport().rect().left() + 6, y, self.viewport().rect().right() - 6, y)
        painter.restore()
        below = QStyleOptionViewItem(options)
        below.rect = options.rect.adjusted(0, SECTION_GAP, 0, 0)
        super().drawRow(painter, below, index)


class _Divider(QWidget):
    """A thin line across the details page with space above and below, in the row separators' faint colour."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(17)

    def paintEvent(self, _event):
        from PySide6.QtGui import QPainter
        line = QColor(self.palette().text().color())
        line.setAlphaF(0.18)
        painter = QPainter(self)
        painter.setPen(QPen(line, 1))
        painter.drawLine(0, self.height() // 2, self.width(), self.height() // 2)
        painter.end()


def tour_steps(w: "FlagsWindow") -> list:
    """The Flag settings walkthrough: what flags are, profiles, the list, how a flag is shown, how it's checked, its
    settings, rules of your own, and saving."""
    from parameter_extractor.gui.tour import Step, rich

    def show_flag(kid: str):
        def show():
            w.find_edit.clear()
            section = next((sid for sid, _t, kinds in fs.SECTIONS if kid in kinds), "")
            w.open_section(section)
            w._select_kind(kid)
            w.tree.scrollToItem(w.item_for(kid), QAbstractItemView.ScrollHint.PositionAtCenter)
        return show

    def shown_box():
        item = w.item_for("set_gap")
        return w.shown_box(item) if item is not None else None

    return [
        Step("Flag settings",
             rich(f"A flag is the app saying <i>check this value</i>: a low confidence, a unit it couldn't read, a "
                  f"row missing what its set has. Flags are listed after a run in {THINGS}.",
                  [("Here", "you choose which flags are listed and how, see exactly how each one is checked, change "
                            "the conditions of some, and add flags of your own.")],
                  "Nothing here changes what the model is asked: only what is flagged and shown.")),
        Step("Flag profiles",
             rich("All these settings are kept as a profile, shared by every data pack and model.", [
                 ("Cautious (every flag)", "The app's own settings. It can't be changed."),
                 ("New / Duplicate", "Make a profile to change; Duplicate starts from the one selected."),
                 ("Import… / Export…", "A profile as one file to send or receive; a data pack's export can "
                                       "include one too."),
                 ("Use for runs", f"The profile new runs use, and that {THINGS} follows."),
                 ("Name", "The selected profile's name, above the list of flags (yours can be renamed).")]),
             targets=lambda: [w.profile_list, w.new_btn, w.duplicate_btn, w.delete_btn, w.import_btn, w.export_btn,
                              w.use_btn, w.name_edit]),
        Step("The flags, by what they're about",
             rich("Every kind of flag the app raises, in sections. Click a section to open or close it.", [
                 ("Listed under", f"The heading {THINGS} lists the flag under."),
                 ("Settings", "How many conditions you can change, or 'fixed test' when there are none.")]),
             targets=lambda: [w.tree], show=lambda: w.open_section("rows")),
        Step("How a flag is shown",
             rich("Each flag, and each section at once, can be:", [
                 ("Listed", f"In {THINGS}, as usual."),
                 ("Listed as a note", "Still listed; the Flagged values window shows notes only on request."),
                 ("Hidden (kept on file)", "Not shown, but kept with the run: another profile shows it again.")],
                 "Changes need a profile of your own (not the built-in one)."),
             targets=lambda: [shown_box()], show=show_flag("set_gap")),
        Step("A flag's details",
             rich("Select a flag to see it below the list.", [
                 ("Name in lists", "Rename it in the lists; empty keeps the app's name."),
                 ("Listed under", f"Move it under another heading of {THINGS}, or one of your own.")]),
             targets=lambda: [w.lists_heading, w.label_edit, w.group_combo, w.new_group_edit, w.new_group_btn],
             show=show_flag("set_gap")),
        Step("How it's checked",
             rich("What raises the flag, in plain words:", [
                 ("When", "The point in a run where it's checked."),
                 ("Looks at", "The values it checks."),
                 ("Raised when", "The test, with the numbers it uses. Numbers you can change are named as "
                                 "conditions; the rest are fixed in the app.")]),
             targets=lambda: [w.how_heading, w.how_when, w.how_looks, w.how_test], show=show_flag("set_gap")),
        Step("Its settings",
             rich("Some flags have conditions: a limit, a tolerance, a smallest set size. They apply to new runs and "
                  "to rebuilds of earlier ones.", [
                     ("Make a rule like this", "Where a test is fixed, start a rule of your own that flags the same "
                                               "kind of thing, with every setting yours to change."),
                     ("Reset this flag", "Its name, heading, how it's shown and its conditions back to the app's.")]),
             targets=lambda: [w.settings_heading, *w._condition_widgets.values(), w.like_btn, w.reset_kind_btn],
             show=show_flag("set_gap")),
        Step("Rules of your own",
             rich("New rule makes a flag of your own from the checks the app already has:", [
                 ("Kinds of rule", "a number outside a range; one column compared with another; a value without "
                                   "another; text that matches; where a value came from (calculated, a figure, a "
                                   "low confidence); across the rows of a set; or a formula."),
                 ("Try on a run…", "Shows what a rule would flag on a finished run's saved values, before you use "
                                   "it. Free; nothing is written.")],
                 "Rules are listed last, under Your own rules; their flags are listed under the row they're about."),
             targets=lambda: [w.new_rule_btn]),
        Step("Reset every flag",
             rich("Puts every flag and condition of this profile back to the app's settings.", [],
                  "Your rules are kept."),
             targets=lambda: [w.reset_profile_btn]),
        Step("Find and save",
             rich("Find a flag by any word of its name, what raises it or how it's checked.", [
                 ("Save", "Keeps your profiles and the one in use. Cancel leaves everything as it was.")]),
             targets=lambda: [w.find_edit, w.save_btn], next_label="Done"),
    ]
