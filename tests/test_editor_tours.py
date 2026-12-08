"""The data pack editor's page walkthroughs (gui/editor_tours.py; the user, 2026-12-08): never started by themselves; the
button under the sidebar starts the one for the page shown; every page has one, every step of it highlights something
on that page (scrolled into view, inside the window); leaving the page or closing the editor ends it. No API calls."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from parameter_extractor import packs  # noqa: E402

app = QApplication.instance() or QApplication([])
QCoreApplication.setOrganizationName("ParameterExtractorTests")


def _pump(t=0.25):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def _editor(folder: Path):
    from parameter_extractor.gui.pack_windows import PackEditor
    e = PackEditor(folder)
    e.resize(1400, 900)
    e.show()
    _pump()
    return e


def _walk_every_page(e) -> None:
    from parameter_extractor.gui import editor_tours
    names = [e.page_name(i) for i in range(e.tabs.count())]
    assert set(names) == set(editor_tours.PAGES), names                  # every page has a walkthrough
    for i, name in enumerate(names):
        e.tabs.setCurrentIndex(i)
        _pump(0.1)
        assert e.page_tour_btn.text() == f"Walkthrough: {name}"
        assert e.page_tour is None                                        # never started by itself
        e.page_tour_btn.click()
        _pump(0.1)
        t = e.page_tour
        assert t is not None and t.active and not e.page_tour_btn.isEnabled()
        for n in range(len(t.steps)):
            assert t.index == n
            _pump(0.25)
            holes = t.overlay.holes
            assert holes, (name, t.steps[n].title)                        # something on the page is highlighted
            area = e.rect().adjusted(-20, -20, 20, 20)
            assert all(area.contains(h) for h in holes), (name, t.steps[n].title, holes)
            assert e.tabs.currentIndex() == i                             # the walkthrough stays on its page
            if n == len(t.steps) - 1:
                assert t.bubble.next.text() == "Done"
            t.bubble.next.click()
        _pump(0.1)
        assert not t.active and e.page_tour is None and e.page_tour_btn.isEnabled()


def test_every_page_of_a_users_data_pack():
    with tempfile.TemporaryDirectory() as tmp, patch.object(packs, "user_packs_dir", lambda: Path(tmp) / "packs"):
        pack = packs.create_pack("tour_test", "Tour test", "", base=Path(tmp) / "packs")
        e = _editor(pack.folder)
        _walk_every_page(e)
        e.close()


def test_every_page_of_a_built_in_data_pack():
    builtin = next(p for p in sorted(packs.BUILTIN_DIR.iterdir()) if (p / "pack.json").exists()
                   and not p.name.startswith("_"))
    e = _editor(builtin)
    assert e.read_only
    _walk_every_page(e)                                                   # read-only: still explained
    e.close()


def test_leaving_the_page_or_closing_ends_it_and_input_stays_on_the_highlights():
    with tempfile.TemporaryDirectory() as tmp, patch.object(packs, "user_packs_dir", lambda: Path(tmp) / "packs"):
        pack = packs.create_pack("tour_test", "Tour test", "", base=Path(tmp) / "packs")
        e = _editor(pack.folder)
        e.tabs.setCurrentIndex(e.tab_index("Columns"))
        _pump(0.1)
        # the button is in the bottom left, under the list of pages
        nav, button = e.tabs.nav.geometry(), e.page_tour_btn.geometry()
        assert e.page_tour_btn.parentWidget() is e.sidebar and button.top() >= nav.bottom()
        e.start_page_tour()
        _pump()
        t = e.page_tour
        assert t.steps[0].title == "The columns"
        press = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(5, 5), QPointF(5, 5), Qt.MouseButton.LeftButton,
                            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        assert t.eventFilter(e.tabs.nav.viewport(), press)                # the sidebar is dimmed and blocked
        assert not t.eventFilter(e.column_tree.viewport(), press)         # the highlighted list isn't
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QHelpEvent
        tip = QHelpEvent(QEvent.Type.ToolTip, QPoint(5, 5), QPoint(5, 5))
        assert t.eventFilter(e.tabs.nav.viewport(), tip)                  # no tooltips from dimmed controls
        t.bubble.next.click()
        _pump()
        assert not t.eventFilter(e.build_values_btn, press)
        e.tabs.setCurrentIndex(e.tab_index("Rules"))                      # leaving the page ends it
        _pump()
        assert not t.active and e.page_tour is None and e.page_tour_btn.text() == "Walkthrough: Rules"
        e.start_page_tour()
        _pump()
        t = e.page_tour
        e.close()                                                         # closing the editor too
        _pump(0.4)
        assert not t.active
        # a field's label is lit with it, as one highlight (2026-12-08, the user: the field alone was confusing)
        e = _editor(pack.folder)
        e.tabs.setCurrentIndex(e.tab_index("General"))
        e.start_page_tour()
        _pump()
        from parameter_extractor.gui.tour import form_label, shown_rect
        label = form_label(e.label_edit)
        assert label is not None and label.text() == "Name:" and label in e.page_tour._targets()
        holes = e.page_tour.overlay.holes
        assert len(holes) == 1 and holes[0].contains(shown_rect(label, e)) and holes[0].contains(
            shown_rect(e.desc_edit, e))
        e.page_tour.close()
        e.close()
        # the Map's Hide sidebar hides the button with the pages
        e = _editor(pack.folder)
        e.tabs.setCurrentIndex(e.tab_index("Map"))
        e.sidebar_btn.setChecked(True)
        assert e.tabs.nav.isHidden() and not e.page_tour_btn.isVisible()
        e.sidebar_btn.setChecked(False)
        assert e.page_tour_btn.isVisible()
        e.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
