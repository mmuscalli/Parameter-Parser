"""Entry point for the desktop app: `parameter-extractor-gui`."""
from __future__ import annotations
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from parameter_extractor import __version__


from parameter_extractor import APP_TITLE  # noqa: E402


def main() -> int:
    if "--self-check" in sys.argv:   # diagnostics, no window (see diagnostics.py)
        from parameter_extractor.diagnostics import main as self_check
        return self_check(sys.argv[1:])

    app = QApplication(sys.argv)
    # the stored names stay (where QSettings keeps your preferences); the name shown is RUMMAGED (2026-11-26)
    app.setApplicationName("Parameter Extractor")
    app.setOrganizationName("Parameter Extractor")   # where QSettings stores preferences
    app.setApplicationDisplayName(APP_TITLE)
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QIcon(str(Path(__file__).parent / "resources" / "app.png")))
    from parameter_extractor.gui.error_log import install_excepthook
    install_excepthook()        # errors in the window itself are recorded and shown, not lost
    from parameter_extractor.gui.widgets import install_wheel_guard
    install_wheel_guard(app)    # scrolling past a dropdown doesn't change it
    from parameter_extractor.gui.widgets import install_modal_raiser
    install_modal_raiser(app)   # a message box never comes back hidden under the window it blocks
    from PySide6.QtCore import QSettings
    from parameter_extractor.gui import themes
    themes.apply(app, str(QSettings().value(themes.THEME_KEY, themes.DEFAULT)))   # Settings > Theme

    # a data pack file opened from the Finder (double-click: the app's document type) or given on the command line
    opened = PackFiles(app)
    opened.paths += [Path(a) for a in sys.argv[1:] if a.lower().endswith(SHARED)]

    from parameter_extractor.gui.main_window import MainWindow  # after QApplication exists
    window = MainWindow()
    window.show()
    from PySide6.QtCore import QTimer
    QTimer.singleShot(500, window.start_tour_if_new)      # the guided tour, the first time (gui/tour.py)
    QTimer.singleShot(4000, window.check_for_updates_quietly)   # a newer version? (gui/update_check.py)
    opened.window = window
    opened.deliver()
    return app.exec()


SHARED = (".rummagedpack", ".rummagedflags")       # a data pack (pack_sharing.py), a flag profile (flag_sharing.py)


class PackFiles(QObject):
    """macOS hands a double-clicked .rummagedpack to the running app as a FileOpen event (at launch, before the
    window exists, too): kept until the window can import it (pack_share.py)."""

    def __init__(self, app):
        super().__init__(app)
        self.paths, self.window = [], None
        app.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.FileOpen and event.file().lower().endswith(SHARED):
            self.paths.append(Path(event.file()))
            self.deliver()
            return True
        return False

    def deliver(self) -> None:
        if self.window is None:
            return
        while self.paths:
            path = self.paths.pop(0)
            QTimer.singleShot(0, lambda p=path: self.window.open_shared_file(p))


if __name__ == "__main__":
    raise SystemExit(main())
