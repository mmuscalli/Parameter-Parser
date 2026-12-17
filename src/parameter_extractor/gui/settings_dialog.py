"""
Settings (the user, 2026-10-24: options consolidated so the main window stays uncluttered): the
things set once -- the Anthropic API key, the optional NASA ADS token, where results are saved, online
lookups. Which models answer (Claude or a model server) is the Models window's (gui/models_window.py, 2026-11-11). Opened from the menu (Settings…, Cmd+,) or the main window's Settings button.

The widgets live as long as the main window (which reads them at run time and keeps its old
attribute names: key_edit, out_edit, pubchem_box ...); closing the dialog only hides it.
"""
from __future__ import annotations

from parameter_extractor.gui.widgets import mute  # noqa: E402
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget)

ADS_HELP = ("Optional. Only needed to look papers up by journal ADS bibcode (e.g. 2023PASJ...75.1030T); "
            "arXiv IDs and DOIs work without it. Free: ui.adsabs.harvard.edu → Account → Settings → API Token.")


def _row(*widgets) -> QWidget:
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    for i, widget in enumerate(widgets):
        h.addWidget(widget, stretch=1 if i == 0 else 0)
    return w


def _secret(placeholder: str):
    edit = QLineEdit(placeholderText=placeholder, echoMode=QLineEdit.EchoMode.Password)
    show = QCheckBox("Show")
    show.toggled.connect(lambda on: edit.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
    return edit, show


class SettingsDialog(QDialog):
    # emitted when the dialog is closed: the main window saves the settings then (keys to the keychain
    # too), not only when a run starts -- the ADS token was otherwise lost if no extraction followed
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(680)
        outer = QVBoxLayout(self)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        layout = QVBoxLayout(body)

        models_note = QLabel("Which models read a paper, and local or hosted model servers, are set up in the "
                             "<b>Models</b> menu (Model profiles…, Connections…).", wordWrap=True)
        mute(models_note)
        layout.addWidget(models_note)

        keys = QGroupBox("Accounts")
        form = QFormLayout(keys)
        self.key_edit, self.show_key_box = _secret("sk-ant-…")
        self.remember_key_box = QCheckBox("Remember on this computer (system keychain)")
        form.addRow("Anthropic API key:", _row(self.key_edit, self.show_key_box))
        form.addRow("", self.remember_key_box)
        self.ads_edit, self.show_ads_box = _secret("optional")
        self.ads_edit.setToolTip(ADS_HELP)
        self.remember_ads_box = QCheckBox("Remember on this computer (system keychain)")
        form.addRow("NASA ADS API token:", _row(self.ads_edit, self.show_ads_box))
        form.addRow("", self.remember_ads_box)
        ads_note = QLabel(ADS_HELP, wordWrap=True)
        mute(ads_note)
        form.addRow("", ads_note)
        layout.addWidget(keys)

        files = QGroupBox("Results and lookups")
        form = QFormLayout(files)
        self.out_edit = QLineEdit()
        out_btn = QPushButton("Choose…", clicked=self._choose_output_dir)
        form.addRow("Save results to:", _row(self.out_edit, out_btn))
        self.pubchem_box = QCheckBox("Use online lookups (PubChem names, NASA Exoplanet Archive check)")
        self.pubchem_box.setToolTip("PubChem: recognises different names for the same compound (e.g. 2'-CMP and "
                                    "cytidine 2'-monophosphate). Exoplanet Archive: compares exoplanet values with "
                                    "the archive's parameter set for the same paper. Only species or planet names "
                                    "are sent; results are kept on this computer.")
        form.addRow("", self.pubchem_box)
        # W5 (2026-11-29): the Dock icon bounces and a notification says how it went
        self.notify_box = QCheckBox("Tell me when a run ends while the app is in the background")
        self.notify_box.setChecked(True)
        self.notify_box.setToolTip("For runs of 45 seconds or more: the Dock icon bounces and a notification says "
                                   "how the run went -- also when a run waits for your review of figures or new "
                                   "variables. Nothing while the window is in front.")
        form.addRow("", self.notify_box)
        # a newer version (updates.py, gui/update_check.py; the user, 2026-12-17)
        self.update_box = QCheckBox("Check for a new version when the app opens (at most once a day)")
        self.update_box.setChecked(True)
        self.update_box.setToolTip("Asks GitHub for the app's latest release; nothing about you or your papers is "
                                   "sent. A newer version shows a line at the top of the window with its download. "
                                   "Help > Check for updates… asks at any time.")
        form.addRow("", self.update_box)
        layout.addWidget(files)

        # developer only (dev_features.py): never shown in public builds
        self.handoff_box, self.handoff_edit = None, None
        from parameter_extractor import dev_features
        if dev_features.enabled():
            dev = QGroupBox("Developer")
            form = QFormLayout(dev)
            self.handoff_box = QCheckBox("Answer the model steps in Claude Code instead of the API (handoff)")
            self.handoff_box.setToolTip(
                "Each model request is written to the folder below; answer them in a Claude Code session "
                "(see README.md there) and run the paper again, round by round. No API key or charge. "
                "Developer builds only.")
            self.handoff_edit = QLineEdit()
            handoff_btn = QPushButton("Choose…", clicked=self._choose_handoff_dir)
            form.addRow("", self.handoff_box)
            form.addRow("Handoff folder:", _row(self.handoff_edit, handoff_btn))
            layout.addWidget(dev)

        layout.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.hide)
        buttons.accepted.connect(self.hide)
        outer.addWidget(buttons)

    def _choose_output_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Save results to", self.out_edit.text())
        if path:
            self.out_edit.setText(path)

    def _choose_handoff_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Handoff folder", self.handoff_edit.text())
        if path:
            self.handoff_edit.setText(path)

    def handoff_dir(self):
        """The developer handoff folder when that mode is on, else None."""
        from pathlib import Path
        if self.handoff_box is not None and self.handoff_box.isChecked() and self.handoff_edit.text().strip():
            return Path(self.handoff_edit.text().strip()).expanduser()
        return None

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.closed.emit()

    def lock(self, locked: bool) -> None:
        """Read-only while a run uses these settings."""
        for w in (self.key_edit, self.remember_key_box, self.ads_edit, self.remember_ads_box, self.out_edit,
                  self.pubchem_box, self.handoff_box, self.handoff_edit):
            if w is None:
                continue
            w.setEnabled(not locked)
