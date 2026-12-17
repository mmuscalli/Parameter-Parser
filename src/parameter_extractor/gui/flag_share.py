"""Importing a flag profile from outside the Flags window (flag_sharing.py; the user, 2026-12-17): Flags > Import a
flag profile…, a .rummagedflags file dropped on the main window or opened from the Finder. One small window: what
the file holds, its name, and whether to use it for new runs. (The Flags window's own Import… adds it to the list
there; Save keeps it.)"""
from __future__ import annotations

import html
from pathlib import Path
from typing import Optional

from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QLabel, QLineEdit,
                               QMessageBox, QVBoxLayout)

from parameter_extractor import flag_sharing
from parameter_extractor.gui.widgets import mute

TITLE = "Import a flag profile"


class ImportFlagsDialog(QDialog):
    def __init__(self, shared: flag_sharing.SharedProfile, parent=None):
        super().__init__(parent)
        from parameter_extractor import __version__
        self.setWindowTitle(TITLE)
        self.setMinimumWidth(540)
        v = QVBoxLayout(self)
        v.addWidget(QLabel(f"<b>{html.escape(shared.name)}</b><br>{html.escape(shared.summary())}", wordWrap=True))
        if shared.exported:
            note = QLabel(f"Exported {shared.exported} with version {shared.app_version} (this app: {__version__}).",
                          wordWrap=True)
            mute(note)
            v.addWidget(note)
        form = QFormLayout()
        self.name_edit = QLineEdit(flag_sharing.free_name(shared.name))
        form.addRow("Name:", self.name_edit)
        v.addLayout(form)
        self.use_box = QCheckBox("Use it for new runs")
        self.use_box.setToolTip("Make it the profile in use (the Flags menu changes it back at any time)")
        v.addWidget(self.use_box)
        for title, items in (("Left out (this version can't use it)", shared.left_out),
                             ("Rules to finish before they're checked", shared.unusable_rules)):
            if items:
                label = QLabel(f"{title}: " + "; ".join(html.escape(x) for x in items) + ".", wordWrap=True)
                mute(label)
                v.addWidget(label)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.addButton("Import", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)


def import_profile(parent, path=None) -> Optional[str]:
    """The imported profile's id, or None."""
    if path is None:
        path, _ = QFileDialog.getOpenFileName(parent, TITLE, str(Path.home()),
                                              f"Flag profiles (*{flag_sharing.SUFFIX});;All files (*)")
        if not path:
            return None
    try:
        shared = flag_sharing.read_file(Path(path))
    except flag_sharing.FlagShareError as e:
        QMessageBox.warning(parent, TITLE, f"{Path(path).name} can't be imported.\n\n{e}")
        return None
    dialog = ImportFlagsDialog(shared, parent)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    try:
        done = flag_sharing.install(shared, name=dialog.name_edit.text(), use=dialog.use_box.isChecked())
    except (flag_sharing.FlagShareError, OSError) as e:
        QMessageBox.warning(parent, TITLE, f"The flag profile wasn't imported: {e}")
        return None
    QMessageBox.information(parent, "Flag profile imported",
                            f"'{done.name}' was added" + (" and is in use for new runs." if dialog.use_box.isChecked()
                                                          else ". Choose it in the Flags menu to use it."))
    return done.id
