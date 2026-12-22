"""Entry point for the desktop app: `parameter-extractor-gui`."""
from __future__ import annotations
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from parameter_extractor import __version__


from parameter_extractor import APP_TITLE  # noqa: E402

GUI_SWITCH_INTERVAL = 0.001      # seconds a Python thread runs before another may take over (sys.setswitchinterval)


def main() -> int:
    if "--self-check" in sys.argv:   # diagnostics, no window (see diagnostics.py)
        from parameter_extractor.diagnostics import main as self_check
        return self_check(sys.argv[1:])

    # Windows starts a new process for every double-clicked file: hand it to the running app instead
    from parameter_extractor.gui import single_instance
    from parameter_extractor import dev_features
    tag = "dev" if dev_features.enabled() else ""
    if single_instance.hand_over([a for a in sys.argv[1:] if a.lower().endswith(SHARED)], tag):
        return 0

    # The window's thread shares Python with the threads that read papers (pure-Python PDF parsing). At the default
    # 5 ms switch interval it waits up to 5 ms for every turn, and an animation frame needs many turns: frames came
    # hundreds of ms late while a queue's papers were read. At 1 ms they're rarely late, and reading is no slower.
    sys.setswitchinterval(GUI_SWITCH_INTERVAL)
    app = QApplication(sys.argv)
    # the stored names stay (where QSettings keeps your preferences); the name shown is RUMMAGED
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
    from parameter_extractor.gui.widgets import install_screen_keeper
    install_screen_keeper(app)  # a window never opens with its bottom under the Dock
    from PySide6.QtCore import QSettings
    from parameter_extractor.gui import themes
    themes.apply(app, str(QSettings().value(themes.THEME_KEY, themes.DEFAULT)))   # Settings > Theme

    # a data pack or flag profile file opened by double-click (the app's document types) or given on the command line
    opened = PackFiles(app)
    receiver = single_instance.Receiver(tag, app)        # Windows: files from later launches
    opened.paths += [Path(a) for a in sys.argv[1:] if a.lower().endswith(SHARED)]

    from parameter_extractor.gui.main_window import MainWindow  # after QApplication exists
    window = MainWindow()
    window.show()
    from PySide6.QtCore import QTimer
    QTimer.singleShot(500, window.start_tour_if_new)      # the guided tour, the first time (gui/tour.py)
    QTimer.singleShot(4000, window.check_for_updates_quietly)   # a newer version? (gui/update_check.py)
    opened.window = window
    opened.deliver()

    def from_later_launch(paths):
        single_instance.bring_to_front(window)
        opened.paths += [Path(p) for p in paths]
        opened.deliver()
    receiver.received.connect(from_later_launch)
    try:
        return app.exec()
    finally:
        receiver.close()


SHARED = (".rummagedpack", ".rummagedflags")       # a data pack (pack_sharing.py), a flag profile (flag_sharing.py)


class PackFiles(QObject):
    """Shared files to open: macOS hands a double-clicked one to the running app as a FileOpen event (at launch,
    before the window exists, too); Windows passes them on the command line (single_instance.py). Kept until the
    window can import them (pack_share.py, flag_share.py)."""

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
