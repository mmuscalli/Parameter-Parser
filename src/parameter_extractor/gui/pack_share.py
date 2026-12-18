"""Sharing data packs in the window (pack_sharing.py): Data Packs > Export a data pack… / Import a
data pack…, the Data packs window's Export… / Import… buttons, a .rummagedpack file dropped on the main window or
opened from the Finder (double-click; the app's document type).

export_pack(parent, pack_id) -> the file written, or None; import_pack(parent, path=None) -> the installed pack's id,
or None. Both ask with one small window each; the opener refreshes its pack lists.
"""
from __future__ import annotations

import html
from pathlib import Path
from typing import Optional

from parameter_extractor.gui import widgets  # noqa: E402
from parameter_extractor.gui.widgets import mute  # noqa: E402
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QLabel, QLineEdit,
                               QMessageBox, QRadioButton, QVBoxLayout)

from parameter_extractor import pack_sharing

FILTER = f"Data pack files (*{pack_sharing.SUFFIX})"


def _remembered_text(c: dict) -> str:
    parts = [f"{c[k]} {w}" for k, w in (("columns", "column(s)"), ("names", "name(s)"), ("compounds", "compound(s)"),
                                       ("categories", "category edit(s)")) if c.get(k)]
    return ", ".join(parts)


def _note(text: str) -> QLabel:
    label = QLabel(text, wordWrap=True)
    mute(label)
    return label


def _default_folder() -> str:
    for d in (Path.home() / "Desktop", widgets.documents_dir(), Path.home()):
        if d.is_dir():
            return str(d)
    return ""


# ---- export -------------------------------------------------------------------------------------------------

class ExportDialog(QDialog):
    def __init__(self, pack, parent=None):
        super().__init__(parent)
        from parameter_extractor import modules, parameter_checks
        from parameter_extractor.registry import default_registry_path
        self.setWindowTitle("Export a data pack")
        self.setMinimumWidth(560)
        v = QVBoxLayout(self)
        own = [m for m in modules.resolve(list(pack.own_manifest.modules))
               if m.folder.parent == modules.user_modules_dir()]
        v.addWidget(QLabel(f"<b>{html.escape(pack.label)}</b> as one file to share: its columns, steps, rules and "
                           f"formulas" + (f", and the {len(own)} module(s) of your own it links "
                                          f"({html.escape(', '.join(m.label for m in own))})" if own else "")
                           + ". The app's own modules aren't included: every copy of the app has them.",
                           wordWrap=True))
        kept = pack_sharing.counts(pack_sharing._remembered(pack.id, default_registry_path()))
        self.remembered_box = QCheckBox("What your reviews remembered for it"
                                        + (f" ({_remembered_text(kept)})" if any(kept.values()) else " (nothing yet)"))
        self.remembered_box.setChecked(any(kept.values()))
        self.remembered_box.setEnabled(any(kept.values()))
        self.remembered_box.setToolTip("Columns you accepted for this data pack, other names for variables and "
                                       "compounds, your category edits: the receiver's runs write those columns "
                                       "without asking again. Entries for every data pack stay out.")
        marked = parameter_checks._load_markings().get(pack.id, [])
        self.must_box = QCheckBox(f"Its 'Must answer' columns ({len(marked)})" if marked
                                  else "Its 'Must answer' columns (none marked)")
        self.must_box.setChecked(bool(marked))
        self.must_box.setEnabled(bool(marked))
        v.addWidget(self.remembered_box)
        v.addWidget(self.must_box)
        # a flag profile to use with the pack (flag_sharing.py)
        from parameter_extractor import flag_settings
        own = [p for p in flag_settings.profiles() if not p.built_in]
        flag_row = QFormLayout()
        self.flag_combo = QComboBox()
        self.flag_combo.addItem("None", "")
        for p in own:
            self.flag_combo.addItem(p.name + ("  (in use)" if p.id == flag_settings.active_id() else ""), p.id)
        self.flag_combo.setEnabled(bool(own))
        self.flag_combo.setToolTip("One of your flag profiles, to travel with the data pack: the receiver can add "
                                   "it beside their own and use it. (Flag settings… > Export… sends one alone.)")
        flag_row.addRow("Flag profile to include:" if own else "Flag profile to include (you have none of your own):",
                        self.flag_combo)
        v.addLayout(flag_row)
        v.addWidget(_note("Nothing about your papers or runs goes in the file, and no keys."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.addButton("Save as…", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)


def export_pack(parent, pack_id: Optional[str]) -> Optional[Path]:
    from parameter_extractor import packs
    pack = packs.available().get(pack_id or "")
    if pack is None:
        return None
    dialog = ExportDialog(pack, parent)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    name = "".join(ch for ch in pack.label if ch not in '/\\:*?"<>|').strip() or pack.id
    path, _ = QFileDialog.getSaveFileName(parent, "Export a data pack",
                                          str(Path(_default_folder()) / (name + pack_sharing.SUFFIX)), FILTER)
    if not path:
        return None
    try:
        out = pack_sharing.export_pack(pack.id, Path(path), remembered=dialog.remembered_box.isChecked(),
                                       must_answer=dialog.must_box.isChecked(),
                                       flag_profile=dialog.flag_combo.currentData() or "")
    except (pack_sharing.PackShareError, OSError) as e:
        QMessageBox.warning(parent, "Export a data pack", f"The data pack wasn't exported: {e}")
        return None
    box = QMessageBox(QMessageBox.Icon.Information, "Data pack exported",
                      f"'{pack.label}' was written to:\n{out}", parent=parent)
    box.setInformativeText("Send this one file. The other person opens it with the app (double-click it, drop it "
                           "on the window, or Data Packs > Import a data pack…).")
    show = box.addButton("Show in Finder", box.ButtonRole.ActionRole)
    box.addButton(QMessageBox.StandardButton.Ok)
    box.exec()
    if box.clickedButton() is show:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(out.parent)))
    return out


# ---- import -------------------------------------------------------------------------------------------------

class ImportDialog(QDialog):
    """What the file holds, and how to install it: its name, a new id or replacing the user's own pack of that id,
    the remembered entries and 'Must answer' columns."""

    def __init__(self, info: pack_sharing.PackageInfo, parent=None):
        super().__init__(parent)
        from parameter_extractor import __version__, packs
        self.info = info
        self.setWindowTitle("Import a data pack")
        self.setMinimumWidth(600)
        v = QVBoxLayout(self)
        written = f"Exported {info.exported} with version {info.app_version}" if info.exported else ""
        v.addWidget(QLabel(f"<b>{html.escape(info.label)}</b><br>{html.escape(info.description)}", wordWrap=True))
        v.addWidget(_note(f"{written} (this app: {__version__})."
                          + (f" Brings the module(s) {', '.join(m.get('label', m.get('id')) for m in info.modules)}."
                             if info.modules else "")))
        form = QFormLayout()
        self.label_edit = QLineEdit(info.label)
        form.addRow("Name:", self.label_edit)
        v.addLayout(form)
        existing = packs.available(include_template=True).get(info.pack_id)
        self.replace_btn = self.copy_btn = None
        self.new_id = pack_sharing.free_id(info.pack_id)
        if existing is not None:
            mine = pack_sharing.is_users_pack(info.pack_id)
            v.addWidget(QLabel(f"You already have a data pack with this id: <b>{html.escape(existing.label)}</b>"
                               + ("" if mine else " (one of the app's own)") + ".", wordWrap=True))
            self.copy_btn = QRadioButton(f"Keep both: import this one as '{self.new_id}'")
            self.copy_btn.setChecked(True)
            v.addWidget(self.copy_btn)
            if mine:
                self.replace_btn = QRadioButton(f"Replace yours (it's kept in the app's pack_backups folder)")
                v.addWidget(self.replace_btn)
            if self.label_edit.text() == existing.label:
                self.label_edit.setText(f"{info.label} (imported)")
                self.copy_btn.toggled.connect(lambda on: self.label_edit.setText(
                    f"{info.label} (imported)" if on else info.label))
        self.remembered_box = QCheckBox("Add what the sender's reviews remembered for it ("
                                        + _remembered_text(info.remembered) + ")")
        self.remembered_box.setVisible(any(info.remembered.values()))
        self.remembered_box.setChecked(True)
        self.remembered_box.setToolTip("Columns the sender accepted, other names, compound names: your runs with this "
                                       "data pack write those columns without asking. Your own entries are kept.")
        self.must_box = QCheckBox(f"Mark its {len(info.must_answer)} 'Must answer' column(s)")
        self.must_box.setVisible(bool(info.must_answer))
        self.must_box.setChecked(True)
        v.addWidget(self.remembered_box)
        v.addWidget(self.must_box)
        self.flags_box = QCheckBox(f"Add its flag profile '{info.flag_profile}' beside yours")
        self.flags_box.setVisible(bool(info.flag_profile))
        self.flags_box.setChecked(True)
        self.flags_box.setToolTip("The flag settings the sender uses with this data pack (Flags > Flag settings…). "
                                  "Yours are kept; a profile of the same name gets '(imported)'.")
        self.use_flags_box = QCheckBox("and use it for new runs")
        self.use_flags_box.setVisible(bool(info.flag_profile))
        self.flags_box.toggled.connect(self.use_flags_box.setEnabled)
        v.addWidget(self.flags_box)
        flags_indent = QFormLayout()
        flags_indent.setContentsMargins(24, 0, 0, 0)
        flags_indent.addRow(self.use_flags_box)
        v.addLayout(flags_indent)
        v.addWidget(_note("A data pack's prompts and rules go with your papers' requests to the model: look them "
                          "over in its editor (Rules, Steps) before the first run."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.addButton("Import", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    @property
    def replace(self) -> bool:
        return self.replace_btn is not None and self.replace_btn.isChecked()

    @property
    def pack_id(self) -> str:
        return self.info.pack_id if self.replace or self.copy_btn is None else self.new_id


def import_pack(parent, path=None) -> Optional[str]:
    title = "Import a data pack"
    if path is None:
        path, _ = QFileDialog.getOpenFileName(parent, title, _default_folder(), FILTER + ";;All files (*)")
        if not path:
            return None
    try:
        info = pack_sharing.read_package(Path(path))
        missing = pack_sharing.missing_app_modules(info)
        if missing:
            raise pack_sharing.PackShareError(
                f"It links modules this version of the app doesn't have ({', '.join(missing)}); it was exported with "
                f"version {info.app_version}. Update the app to import it.")
    except pack_sharing.PackShareError as e:
        QMessageBox.warning(parent, title, f"{Path(path).name} can't be imported.\n\n{e}")
        return None
    dialog = ImportDialog(info, parent)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    try:
        result = pack_sharing.import_pack(Path(path), new_id=dialog.pack_id, label=dialog.label_edit.text(),
                                          replace=dialog.replace, remembered=dialog.remembered_box.isChecked(),
                                          must_answer=dialog.must_box.isChecked(),
                                          flag_profile=dialog.flags_box.isChecked(),
                                          use_flag_profile=dialog.use_flags_box.isChecked())
    except (pack_sharing.PackShareError, OSError) as e:
        QMessageBox.warning(parent, title, f"The data pack wasn't imported: {e}")
        return None
    lines = [f"'{result.label}' is installed and can be chosen as the data pack (step 1)."]
    if result.modules_added:
        lines.append(f"Modules added: {', '.join(result.modules_added)}"
                     + (f" (renamed, as yours have the same id: {', '.join(f'{a} -> {b}' for a, b in result.modules_renamed.items())})"
                        if result.modules_renamed else "") + ".")
    if result.remembered_added:
        lines.append(f"{result.remembered_added} remembered entr{'y' if result.remembered_added == 1 else 'ies'} added.")
    if result.replaced_backup:
        lines.append(f"Your earlier version was kept in {result.replaced_backup}.")
    flags = result.flag_profile
    if flags is not None:
        lines.append(f"Flag profile '{flags.name}' added" + (" and in use for new runs" if dialog.use_flags_box.isChecked()
                                                             else " (Flags menu to use it)") + ".")
        result.problems += [f"flag profile: left out: {x}" for x in flags.left_out]
        result.problems += [f"flag profile: rule to finish: {x}" for x in flags.unusable_rules]
    box = QMessageBox(QMessageBox.Icon.Information if not result.problems else QMessageBox.Icon.Warning,
                      "Data pack imported", "\n\n".join(lines), parent=parent)
    if result.problems:
        box.setInformativeText("Its check found things to look at (Data Packs > Check data pack…):")
        box.setDetailedText("\n".join(result.problems))
    box.exec()
    return result.pack_id
