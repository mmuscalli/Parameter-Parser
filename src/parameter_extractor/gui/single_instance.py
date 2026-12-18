"""One running app per user on Windows: a second launch hands its files to the first and exits.

macOS sends a double-clicked document to the running app itself (a FileOpen event, gui/app.PackFiles). Windows
starts a new process for every double-click instead, so the first instance listens on a named pipe for this user and
a later launch sends it its command-line files (and a request to come to the front) before quitting. The pipe is the
standard library's (multiprocessing.connection), so the build needs no Qt networking module.
"""
from __future__ import annotations

import getpass
import hashlib
import sys
import threading
from multiprocessing.connection import Client, Listener
from typing import List, Optional

from PySide6.QtCore import QObject, Signal

AUTH = b"RUMMAGED-single-instance"
TIMEOUT_SEC = 2


def address(tag: str = "") -> str:
    """This user's pipe name (one per app, so the developer build and the public one don't share)."""
    user = hashlib.sha1(getpass.getuser().encode("utf-8", "replace")).hexdigest()[:12]
    return rf"\\.\pipe\RUMMAGED-{tag or 'app'}-{user}"


def enabled() -> bool:
    return sys.platform == "win32"


def hand_over(paths: List[str], tag: str = "") -> bool:
    """Send `paths` to a running instance. True when one took them (this launch should then exit)."""
    if not enabled():
        return False
    try:
        conn = Client(address(tag), authkey=AUTH)
    except OSError:
        return False                       # none running
    try:
        conn.send({"paths": list(paths)})
        return bool(conn.poll(TIMEOUT_SEC) and conn.recv() == "ok")
    except (OSError, EOFError):
        return False
    finally:
        conn.close()


class Receiver(QObject):
    """Listens for later launches; `received` (in the GUI thread) carries their files ([] = just come forward)."""

    received = Signal(list)

    def __init__(self, tag: str = "", parent: Optional[QObject] = None):
        super().__init__(parent)
        self.listener: Optional[Listener] = None
        if not enabled():
            return
        try:
            self.listener = Listener(address(tag), authkey=AUTH)
        except OSError:
            return                         # another instance owns the pipe: run without forwarding
        threading.Thread(target=self._serve, name="single-instance", daemon=True).start()

    def _serve(self) -> None:
        while self.listener is not None:
            try:
                conn = self.listener.accept()
            except Exception:              # a launch that didn't authenticate, or the listener closed
                if self.listener is None:
                    return
                continue
            try:
                message = conn.recv() if conn.poll(TIMEOUT_SEC) else {}
                paths = [str(p) for p in (message.get("paths") or [])] if isinstance(message, dict) else []
                conn.send("ok")
                self.received.emit(paths)
            except (OSError, EOFError):
                pass
            finally:
                conn.close()

    def close(self) -> None:
        listener, self.listener = self.listener, None
        if listener is not None:
            listener.close()


def bring_to_front(window) -> None:
    """Show a window that may be minimised or behind others (Windows only lets the app flash its button otherwise)."""
    from PySide6.QtCore import Qt
    if window.windowState() & Qt.WindowState.WindowMinimized:
        window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
    window.show()
    window.raise_()
    window.activateWindow()

