"""
Windows stay inside the usable part of the screen (gui/widgets.py install_screen_keeper): a dialog opened from a window
that fills the screen came out lower, its bottom under the Dock. Offline.

Run with: python tests/test_window_placement.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from PySide6.QtWidgets import QApplication, QDialog, QMainWindow  # noqa: E402

app = QApplication.instance() or QApplication([])


def _pump(seconds: float = 0.4) -> None:
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def test_a_window_placed_past_the_bottom_is_moved_up():
    from parameter_extractor.gui.widgets import fit_to_screen, install_screen_keeper
    install_screen_keeper(app)
    install_screen_keeper(app)                                                # once
    area = app.primaryScreen().availableGeometry()
    main = QMainWindow()
    main.setGeometry(area)
    main.show()
    _pump()
    d = QDialog(main)
    fit_to_screen(d, 1200, 760)
    d.move(d.x(), area.bottom() - 100)                                        # most of it below the screen
    d.show()
    _pump()
    frame = d.frameGeometry()
    assert frame.bottom() <= area.bottom() and frame.top() >= area.top(), (area, frame)
    tall = QDialog(main)
    tall.resize(400, area.height() + 400)                                     # larger than the screen: shortened
    tall.show()
    _pump()
    assert tall.frameGeometry().height() <= area.height() + 1 and tall.frameGeometry().top() >= area.top()
    d.close(), tall.close(), main.close()


def test_a_move_by_the_window_system_just_after_showing_is_corrected():
    from parameter_extractor.gui.widgets import install_screen_keeper
    install_screen_keeper(app)
    area = app.primaryScreen().availableGeometry()
    d = QDialog()
    d.resize(600, area.height() - 120)
    d.move(area.left() + 40, area.top() + 10)
    d.show()
    _pump(0.2)
    d.move(d.x(), area.bottom() - 200)                 # as macOS offsets a new dialog from its parent
    _pump(0.2)
    frame = d.frameGeometry()
    assert frame.bottom() <= area.bottom() and frame.top() >= area.top(), (area, frame)
    d._shown_at -= 60                                  # long after the show: a move is the user's, left alone
    d.move(d.x(), area.bottom() - 200)
    _pump(0.2)
    assert d.y() == area.bottom() - 200, d.geometry()
    d.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All window placement tests passed.")
