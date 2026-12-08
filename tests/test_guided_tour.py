"""The guided tour (gui/tour.py; the user, 2026-12-08): shown once, the first time the app opens; input only in the
highlighted controls and the bubble (the overlay's mask, key presses filtered, menus off); a step that waits (a paper
added) holds Next; Skip ends it for good; Help > Guided tour replays it. No API calls."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
QCoreApplication.setOrganizationName("ParameterExtractorTests")


def _pump(t=0.3):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def _window():
    from parameter_extractor.gui.main_window import MainWindow
    w = MainWindow()
    w.resize(1300, 860)
    w.show()
    _pump()
    return w


def test_shown_once_and_skip_ends_it():
    from parameter_extractor.gui.tour import TOUR_DONE, should_start
    QSettings().clear()                                                   # a first launch: nothing saved yet
    assert should_start()
    w = _window()
    w.start_tour_if_new()
    _pump()
    t = w.tour
    assert t.active and t.overlay.isVisible() and t.bubble.title.text() == "Welcome to RUMMAGED"
    assert not any(a.isEnabled() for a in w.menuBar().actions())          # the menus are off
    t.bubble.skip.click()
    _pump()
    assert not t.active and t.overlay is None and not should_start()
    assert any(a.isEnabled() for a in w.menuBar().actions())              # and back on
    w.start_tour_if_new()                                                 # not again
    assert not w.tour.active
    w.tour_action.trigger()                                               # Help > Guided tour replays it
    _pump()
    assert w.tour.active
    w.tour.close()
    w.close()


def test_input_only_in_the_highlighted_controls():
    w = _window()
    w.start_tour()
    t = w.tour
    t.show_step(2)                                                        # the data pack
    _pump()
    assert t.bubble.title.text().endswith("Choose a data pack")
    combo, papers = w.pack_combo, w.papers_box
    inside = combo.mapTo(w, QPoint(combo.width() // 2, combo.height() // 2))
    outside = papers.mapTo(w, QPoint(papers.width() // 2, papers.height() // 2))
    mask = t.overlay.mask()
    assert not mask.contains(inside) and mask.contains(outside)           # clicks: the combo yes, the papers no
    assert t.allowed(w.new_pack_btn) and not t.allowed(w.run_btn) and t.allowed(t.bubble.next)
    key = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier, "a")
    assert t.eventFilter(w.pdf_edit, key) and not t.eventFilter(combo, key)   # keys outside it are dropped
    w.tour.close()
    w.close()


def test_a_step_that_waits_for_a_paper():
    w = _window()
    w.start_tour()
    t = w.tour
    t.show_step(3)                                                        # add papers
    _pump()
    assert not t.bubble.next.isEnabled() and "Add a paper" in t.bubble.waiting.text()
    w.pdf_edit.setText("2301.00001")
    _pump()
    assert t.bubble.next.isEnabled()
    t.next()
    assert t.bubble.title.text().endswith("What to extract")
    t.back()
    assert t.bubble.title.text().endswith("Add papers")
    t.show_step(6)                                                        # run: no key -> says why
    _pump()
    assert not t.bubble.next.isVisible() and "API key" in t.bubble.waiting.text()
    t.bubble.extra.click()                                                # Finish the tour without running
    _pump()
    assert not t.active
    w.close()


def test_not_shown_to_someone_who_used_the_app_before():
    from parameter_extractor.gui.tour import should_start
    QSettings().clear()
    QSettings().setValue("main_split_v2", b"saved")                       # a window layout from earlier use
    w = _window()
    w.start_tour_if_new()
    assert getattr(w, "tour", None) is None and not should_start()
    w.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All guided-tour tests passed.")
