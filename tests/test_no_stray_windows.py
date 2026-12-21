"""
No widget opens as a window of its own while the app's windows are built. A widget shown (`show()`,
`setVisible(True)`) before it has a parent becomes a top-level window for a moment: it flashes and takes the focus,
and the window being built falls behind the one that opened it (the figure editor opened under the main window).
Checked on the windows built while the user works: the figure overview and its editor (both kinds), the data pack
editor's pages, the reviews of new variables (one paper, a queue's) and the data pack import window. No API calls.

Run with: python tests/test_no_stray_windows.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import dataclasses
import os
import sys
import tempfile
import time
import traceback
from contextlib import contextmanager
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from PySide6.QtWidgets import QApplication, QDialog, QMainWindow, QMenu, QWidget  # noqa: E402

from parameter_extractor import packs  # noqa: E402

app = QApplication.instance() or QApplication([])
WINDOWS = (QDialog, QMainWindow, QMenu)          # meant to be windows


def _pump(t=0.2):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


@contextmanager
def watching(allowed=()):
    """Every widget without a parent the app's code shows, with where (the windows under test are `allowed`)."""
    stray = []
    show, set_visible = QWidget.show, QWidget.setVisible

    def check(w, on):
        if on and w.parent() is None and not isinstance(w, WINDOWS) and w not in allowed and not w.isVisible():
            here = [f for f in traceback.extract_stack()[:-2] if "parameter_extractor" in f.filename]
            if here:
                stray.append(f"{type(w).__name__} at {Path(here[-1].filename).name}:{here[-1].lineno}")

    def patched_show(self):
        check(self, True)
        return show(self)

    def patched_set_visible(self, on):
        check(self, on)
        return set_visible(self, on)
    QWidget.show, QWidget.setVisible = patched_show, patched_set_visible
    try:
        yield stray
    finally:
        QWidget.show, QWidget.setVisible = show, set_visible


def _figure(tmp: Path, n: int):
    from PIL import Image
    from parameter_extractor.ingestion.figure_finder import FigureCandidate
    page, crop = tmp / f"page{n}.png", tmp / f"crop{n}.png"
    Image.new("RGB", (600, 800), "white").save(page)
    Image.new("RGB", (300, 200), "white").save(crop)
    return FigureCandidate(figure_id=f"Fig. {n}", number=n, page=1, caption=f"Fig. {n}. A plot.",
                           figure_bbox=(10, 10, 110, 80), caption_bbox=(10, 82, 110, 90), page_image=str(page),
                           crop_image=str(crop), render_scale=3.0)


def test_the_figure_overview_and_its_editor():
    from parameter_extractor.gui.figure_dialog import FigureReviewDialog

    class NoPlans:                       # suggestions asked, never answered (the editor opens without them)
        def request(self, figure, on_success, on_error):
            return 1

        def cancel(self, rid):
            pass
    with tempfile.TemporaryDirectory() as tmp:
        for plain in (False, True):
            main = QMainWindow()
            main.show()
            with watching() as stray:
                d = FigureReviewDialog([_figure(Path(tmp), 1), _figure(Path(tmp), 2)], ["duration_hr"],
                                       plan_bridge=None if plain else NoPlans(), parent=main, plain=plain)
                d.show()
                _pump()
                d.add_figures([_figure(Path(tmp), 3)])          # a queue's next paper: more cards
                _pump()
                d.open_figure("Fig. 1")
                _pump(0.3)
                d._step(1)                                      # the next figure's editor
                _pump(0.3)
            assert d.stack.currentWidget() is d.digitize_page and d.editor is not None
            assert not stray, (plain, stray)
            d.reject()
            main.close()


def test_the_data_pack_editor():
    from parameter_extractor.gui.pack_windows import PackEditor
    builtin = next(p for p in sorted(packs.BUILTIN_DIR.iterdir()) if (p / "pack.json").exists()
                   and not p.name.startswith("_"))
    with watching() as stray:
        e = PackEditor(builtin)
        with watching(allowed=(e,)) as shown:
            e.show()
            _pump()
            for i in range(e.tabs.count()):
                e.tabs.setCurrentIndex(i)
                _pump(0.05)
        e.close()
    assert not stray + shown, stray + shown


def test_the_reviews_of_new_variables():
    from test_gui_offline import _review_groups
    from parameter_extractor.gui.queue_review import PaperReview, QueueReviewDialog
    from parameter_extractor.gui.variable_review import VariableReviewDialog
    from parameter_extractor.registry import VariableRegistry
    with tempfile.TemporaryDirectory() as tmp:
        registry = VariableRegistry(Path(tmp) / "r.json")
        known = next(c for c in registry.known_columns() if c.startswith("initial_") and c.endswith("_aq_mM"))
        with watching() as stray:
            d = VariableReviewDialog(_review_groups(known), [], registry)
            d.show()
            _pump()
            d.close()
            papers = [PaperReview(heading=f"Paper {n} of 2 · p{n} · A title", short=f"{n}. p{n}", name=f"paper {n}",
                                  groups=_review_groups(known), unfound=[], registry=registry) for n in (1, 2)]
            q = QueueReviewDialog(papers)
            q.show()
            _pump(0.3)
            q.hide()
        assert not stray, stray


def test_the_data_pack_import_window():
    from parameter_extractor import pack_sharing
    from parameter_extractor.gui.pack_share import ImportDialog
    builtin = next(p for p in sorted(packs.BUILTIN_DIR.iterdir()) if (p / "pack.json").exists()
                   and not p.name.startswith("_"))
    with tempfile.TemporaryDirectory() as tmp:
        info = pack_sharing.read_package(pack_sharing.export_pack(builtin.name, Path(tmp) / "p"))
        # every optional part offered: each row is shown or hidden as the window is built
        info = dataclasses.replace(info, flag_profile="a profile", must_answer=["a_column"],
                                   remembered={k: ["x"] for k in (info.remembered or {"columns": []})})
        with watching() as stray:
            d = ImportDialog(info)
            d.show()
            _pump()
            d.close()
        assert not stray, stray


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
