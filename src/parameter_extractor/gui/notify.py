"""A notice when a long run ends -- or waits for the person -- while the app is in the background (W5, the user,
2026-11-29: batch runs take 5-10 minutes and local runs half an hour; people switch away).

Two signs, both from Qt (no extra packages): the Dock icon bounces until the app is brought to the front (the
taskbar button flashes on Windows; QApplication.alert), and a system notification (macOS Notification Center /
Windows toast) through a tray icon that is shown only while the message is up. Clicking the notification brings the
window to the front. Nothing when the window is in front, or for runs shorter than MIN_SECONDS; off with Settings >
"Tell me when a run ends while the app is in the background".
"""
from __future__ import annotations

import time
from typing import Optional

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

MIN_SECONDS = 45            # a run this short is watched, not waited for
SHOWN_MS = 20000            # the tray icon (and so the notification's target) stays this long
SETTING = "notify_when_done"


class Notifier(QObject):
    def __init__(self, window, enabled=lambda: True):
        super().__init__(window)
        self.window = window
        self.enabled = enabled
        self.started: Optional[float] = None       # when the current run started (start())
        self._tray: Optional[QSystemTrayIcon] = None
        self.sent: list = []                       # (title, text) of the notices given (tests)

    def start(self) -> None:
        """A run starts now: its end is announced if it took MIN_SECONDS or more."""
        self.started = time.time()

    def in_front(self) -> bool:
        return QGuiApplication.applicationState() == Qt.ApplicationState.ApplicationActive \
            and self.window.isActiveWindow()

    def notify(self, title: str, text: str, ended: bool = True) -> bool:
        """Announce `title` / `text` when the app is in the background; `ended`: the run is over (its start is
        forgotten; a run waiting for a review isn't). True when a notice was given."""
        started = self.started
        if ended:
            self.started = None
        if not self.enabled() or self.in_front():
            return False
        if started is None or time.time() - started < MIN_SECONDS:
            return False
        self.sent.append((title, text))
        QApplication.alert(self.window, 0)         # the Dock icon bounces until the app is in front
        if QSystemTrayIcon.isSystemTrayAvailable() and QSystemTrayIcon.supportsMessages():
            if self._tray is None:
                self._tray = QSystemTrayIcon(self.window.windowIcon(), self)
                self._tray.setToolTip(self.window.windowTitle())
                self._tray.messageClicked.connect(self._bring_to_front)
                self._tray.activated.connect(lambda _reason: self._bring_to_front())
            self._tray.show()
            self._tray.showMessage(title, text, QSystemTrayIcon.MessageIcon.Information, SHOWN_MS)
            QTimer.singleShot(SHOWN_MS, self._tray.hide)
        return True

    def _bring_to_front(self) -> None:
        self.window.showNormal() if self.window.isMinimized() else self.window.show()
        self.window.raise_()
        self.window.activateWindow()
