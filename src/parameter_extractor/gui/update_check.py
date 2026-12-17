"""The new-version check in the window (updates.py; the user, 2026-12-17).

- Help > Check for updates…: asks now, says what it found (a newer version: download it for this computer, see what's
  new, or skip that version).
- When the app opens (Settings: on by default; the built app only, at most once a day): asks quietly; a newer version
  not skipped shows a line at the top of the main window with the same choices. Nothing is shown when the check
  fails or finds nothing.
The download opens in the browser; the app installs nothing itself.
"""
from __future__ import annotations

import html
import os
import sys
import threading
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, QSettings, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QWidget

from parameter_extractor import updates

AUTO_KEY = "updates/check_at_launch"
LAST_KEY = "updates/last_check"
SKIPPED_KEY = "updates/skipped"
TITLE = "Check for updates"


def automatic_allowed() -> bool:
    """The quiet check at launch: the built app only (never a test or a source checkout, unless asked with
    PARAMETER_EXTRACTOR_CHECK_UPDATES=1), when Settings allows it and a day has passed since the last."""
    if not (getattr(sys, "frozen", False) or os.environ.get("PARAMETER_EXTRACTOR_CHECK_UPDATES") == "1"):
        return False
    s = QSettings()
    if not s.value(AUTO_KEY, True, type=bool):
        return False
    return time.time() - float(s.value(LAST_KEY, 0.0) or 0.0) >= updates.DAY_SEC


class Checker(QObject):
    """Runs updates.check() off the window's thread; `done` carries the updates.Check."""
    done = Signal(object)

    def __init__(self, parent=None, check: Callable[[], updates.Check] = updates.check):
        super().__init__(parent)
        self._check = check
        self.running = False

    def start(self) -> None:
        if self.running:
            return
        self.running = True

        def work():
            result = self._check()
            QSettings().setValue(LAST_KEY, time.time())
            self.done.emit(result)
        threading.Thread(target=work, daemon=True).start()

    def finish(self) -> None:
        self.running = False


def download_words(result: updates.Check) -> str:
    where = updates.PLATFORM_WORDS.get(updates.this_platform(), "")
    if result.asset is not None:
        return f"Download for {where}" if where else "Download"
    return "Open the downloads page"


def open_url(url: str) -> None:
    QDesktopServices.openUrl(QUrl(url))


def show_result(parent, result: updates.Check) -> None:
    """Help > Check for updates…: what the check found, with the download when there's one."""
    if result.status != "newer":
        icon = QMessageBox.Icon.Warning if result.status == "failed" else QMessageBox.Icon.Information
        box = QMessageBox(icon, TITLE, result.message, parent=parent)
        if result.status == "failed":
            box.setInformativeText("Check your internet connection, or look at the downloads page yourself.")
            page = box.addButton("Open the downloads page", QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Ok)
            box.exec()
            if box.clickedButton() is page:
                open_url(updates.RELEASES_PAGE)
            return
        box.exec()
        return
    box = QMessageBox(QMessageBox.Icon.Information, TITLE, result.message, parent=parent)
    more = "Download it, then replace the app in your Applications folder with the new one: your settings, data " \
           "packs and results are kept."
    if result.asset is None:
        more += f"\n\nThis release has no download for this computer ({updates.PLATFORM_WORDS.get(updates.this_platform(), 'this system')}) yet."
    box.setInformativeText(more)
    if result.release and result.release.notes:
        box.setDetailedText(result.release.notes[:4000])
    download = box.addButton(download_words(result), QMessageBox.ButtonRole.AcceptRole)
    skip = box.addButton("Skip this version", QMessageBox.ButtonRole.DestructiveRole)
    box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if box.clickedButton() is download:
        open_url(result.download_url)
    elif box.clickedButton() is skip:
        QSettings().setValue(SKIPPED_KEY, result.release.version)


class UpdateBanner(QFrame):
    """A line at the top of the main window: a newer version, its download, what's new, skip, close."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from parameter_extractor.gui import themes
        tint = themes.MARKS["tour_accent"]
        self.setObjectName("updateBanner")
        self.setStyleSheet(f"QFrame#updateBanner {{ border: 1px solid {tint.name()}; border-radius: 6px; "
                           f"background: rgba({tint.red()}, {tint.green()}, {tint.blue()}, 38); }}")
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 4, 6, 4)
        self.label = QLabel(textFormat=Qt.TextFormat.RichText)
        self.label.linkActivated.connect(self._link)
        row.addWidget(self.label, 1)
        close = QPushButton("✕")
        close.setFlat(True)
        close.setFixedWidth(28)
        close.setToolTip("Not now (Help > Check for updates… shows it again)")
        close.clicked.connect(self.hide)
        row.addWidget(close)
        self.result: Optional[updates.Check] = None
        self.hide()

    def show_result(self, result: updates.Check) -> bool:
        """Shown for a newer version that wasn't skipped; returns whether it shows."""
        if result.status != "newer" or result.release is None \
                or QSettings().value(SKIPPED_KEY, "") == result.release.version:
            return False
        self.result = result
        self.label.setText(f"<b>{html.escape(result.message)}</b>&nbsp;&nbsp; "
                           f"<a href='download'>{html.escape(download_words(result))}</a> &nbsp;·&nbsp; "
                           f"<a href='notes'>What's new</a> &nbsp;·&nbsp; <a href='skip'>Skip this version</a>")
        self.show()
        return True

    def _link(self, which: str) -> None:
        if self.result is None:
            return
        if which == "download":
            open_url(self.result.download_url)
        elif which == "notes":
            open_url(self.result.release.page)
        elif which == "skip":
            QSettings().setValue(SKIPPED_KEY, self.result.release.version)
            self.hide()


def attach_banner(layout, parent: QWidget) -> UpdateBanner:
    banner = UpdateBanner(parent)
    layout.insertWidget(0, banner)
    return banner
