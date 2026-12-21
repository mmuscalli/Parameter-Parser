"""
Every control a walkthrough page shows is covered by one of its steps: the data pack editor's pages, the Models
window's pages, the Flags window, the main window's tour and the Review new variables windows (one paper, and a
queue's). A control added to one of these windows without a walkthrough step fails here. Not counted: the "?" help
buttons, Save / Cancel / Close, the walkthrough buttons themselves, group frames (their contents are counted) and
what folded sections hold while folded. No API calls.

Run with: python tests/test_walkthrough_coverage.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSpinBox, QApplication,  # noqa: E402
                               QComboBox, QGroupBox, QLineEdit, QPlainTextEdit, QTabBar, QTextEdit, QWidget)

from parameter_extractor import packs  # noqa: E402

app = QApplication.instance() or QApplication([])
CONTROLS = (QAbstractButton, QLineEdit, QComboBox, QAbstractItemView, QAbstractSpinBox, QPlainTextEdit, QTextEdit,
            QTabBar)
NOT_COUNTED = {"?", "Save", "Cancel", "Close", "OK"}


def _pump(t=0.2):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def _name(w) -> str:
    for attr in ("text", "placeholderText", "toolTip"):
        try:
            value = getattr(w, attr)()
        except Exception:
            value = ""
        if value:
            return f"{type(w).__name__} {value[:60]!r}"
    return type(w).__name__


def uncovered(root: QWidget, steps) -> list:
    targets = []
    for step in steps:
        if step.show:
            step.show()
            _pump(0.05)
        targets += [t for t in step.targets() if t is not None]
    out = []
    for w in root.findChildren(QWidget):
        if not isinstance(w, CONTROLS) or isinstance(w, QGroupBox) or not w.isVisibleTo(root):
            continue
        text = w.text() if isinstance(w, QAbstractButton) else ""
        if text in NOT_COUNTED or text.startswith("Walkthrough") or type(w).__name__ == "HelpButton":
            continue
        if any(t is w or t.isAncestorOf(w) for t in targets):
            continue
        parent, inner = w.parentWidget(), False                 # a view's, spin box's or list's own parts
        while parent is not None and parent is not root:
            if isinstance(parent, (QAbstractItemView, QAbstractSpinBox, QComboBox)):
                inner = True
                break
            parent = parent.parentWidget()
        if not inner:
            out.append(_name(w))
    return out


def test_finding_a_highlighted_controls_label_keeps_held_widgets():
    """First in this file (a fresh process): a walkthrough looks up each highlighted control's label. Gathering
    every layout under a tab's page for it (findChildren) left the wrapper of an editable combo box's line edit that
    the digitizer held dead -- calibrating after its walkthrough failed. The layouts are walked from the parent's."""
    import shiboken6
    from PIL import Image
    from parameter_extractor.gui.digitizer import DigitizerWidget
    from parameter_extractor.gui.tour import form_label
    from parameter_extractor.schemas.figures import DigitizedFigure
    with tempfile.TemporaryDirectory() as tmp:
        Image.new("RGB", (400, 300), "white").save(Path(tmp) / "page.png")
        fig = DigitizedFigure(figure_id="Fig. 1", number="1", caption="Fig. 1. A plot.", page=1,
                              page_image=str(Path(tmp) / "page.png"), render_scale=3.0)
        ed = DigitizerWidget(fig, [], plain=True)
        ed.show()
        _pump(0.1)
        kept = ed.panel_combo.lineEdit()
        form_label(ed.tabs.tabBar())
        form_label(ed.tabs.widget(0))
        assert shiboken6.isValid(kept)
        ed.close()


def test_the_data_pack_editors_pages():
    from parameter_extractor.gui import editor_tours
    from parameter_extractor.gui.pack_windows import PackEditor
    with tempfile.TemporaryDirectory() as tmp:
        builtin = next(p for p in sorted(packs.BUILTIN_DIR.iterdir()) if (p / "pack.json").exists()
                       and not p.name.startswith("_"))
        mine = Path(tmp) / "packs" / "coverage_copy"                     # a user's own: everything editable
        shutil.copytree(builtin, mine)
        manifest = json.loads((mine / "pack.json").read_text())
        manifest["id"] = "coverage_copy"
        (mine / "pack.json").write_text(json.dumps(manifest))
        with patch.object(packs, "user_packs_dir", lambda: Path(tmp) / "packs"):
            for folder in (builtin, mine):
                e = PackEditor(folder)
                e.resize(1400, 900)
                e.show()
                _pump()
                for i in range(e.tabs.count()):
                    name = e.page_name(i)
                    e.tabs.setCurrentIndex(i)
                    _pump(0.1)
                    missing = uncovered(e.tab(name), editor_tours.page_steps(e, name))
                    assert not missing, (folder.name, name, missing)
                e.close()


def test_the_models_window():
    from parameter_extractor import model_profiles as mp
    from parameter_extractor.gui import models_tours
    from parameter_extractor.gui.models_window import ModelsWindow

    class Keys:
        @staticmethod
        def get(*_a, **_k):
            return ""

        @staticmethod
        def set(*_a, **_k):
            pass
    store = mp.ModelStore()
    server = store.add_connection("Test server", "ollama", "http://localhost:9")
    on_server = store.add_profile("On the server", server.id)
    for page, ident in (("setup", None), ("profile", "standard"), ("profile", on_server.id),
                        ("server", "anthropic"), ("server", server.id)):
        m = ModelsWindow(store=store, keys=Keys)
        m.show()
        _pump(0.2)
        if ident is None:
            m.show_page("setup")
        else:
            m._select_nav(page, ident)
        _pump(0.3)
        missing = uncovered(m.stack.currentWidget(), models_tours.page_steps(m, page))
        assert not missing, (page, ident, missing)
        m.close()


def test_the_flags_window():
    from parameter_extractor.gui import flags_window as fw
    w = fw.FlagsWindow()
    w.resize(1200, 800)
    w.show()
    _pump(0.3)
    missing = uncovered(w, fw.tour_steps(w))
    assert not missing, missing
    w.close()


def test_the_figure_digitizer():
    """Both kinds of digitizer (in a run, and reading figures for themselves): every control of every tab."""
    from PIL import Image
    from parameter_extractor.gui.digitizer import DigitizerWidget
    from parameter_extractor.gui.digitizer_tour import tour_steps
    from parameter_extractor.gui.tour import Step
    from parameter_extractor.schemas.figures import DigitizedFigure
    with tempfile.TemporaryDirectory() as tmp:
        Image.new("RGB", (400, 300), "white").save(Path(tmp) / "page.png")
        for plain in (True, False):
            fig = DigitizedFigure(figure_id="Fig. 1", number="1", caption="Fig. 1. A plot.", page=1,
                                  page_image=str(Path(tmp) / "page.png"), render_scale=3.0)
            ed = DigitizerWidget(fig, ["a_column"], plain=plain)
            ed.resize(1400, 900)
            ed.show()
            _pump(0.3)
            steps = tour_steps(ed)
            assert len(steps) >= 12
            targets = []                                      # every step's, each shown as the walkthrough shows it
            for step in steps:
                if step.show:
                    step.show()
                    _pump(0.02)
                targets += [t for t in step.targets() if t is not None]
            covered = Step("all", "", targets=lambda: targets)
            for i in range(ed.tabs.count()):
                ed.tabs.setCurrentIndex(i)
                _pump(0.05)
                missing = uncovered(ed, [covered])
                assert not missing, (plain, ed.tabs.tabText(i), missing)
            ed.start_tour()                                   # it runs: every step shown in turn
            _pump(0.2)
            for _ in steps[1:]:
                ed.tour.next()
                _pump(0.05)
            ed.tour.finish()
            _pump(0.1)
            assert ed.tour is None and ed.tour_btn.isEnabled()
            ed._refresh_panels()                              # the coordinate system's name field still there
            ed.close()


def test_the_settings_window():
    from parameter_extractor.gui import settings_tours
    from parameter_extractor.gui.settings_dialog import SettingsDialog
    for dev in ("", "1"):
        with patch.dict(os.environ, {"PARAMETER_EXTRACTOR_DEV": dev}):
            d = SettingsDialog()
        assert ("developer" in d.page_ids()) == bool(dev)
        d.show()
        _pump(0.2)
        for page in d.page_ids():
            d.show_page(page)
            _pump(0.1)
            assert d.page() == page
            missing = uncovered(d, settings_tours.page_steps(d, page))
            assert not missing, (page, missing)
        # the main tour's branch: each step's controls are on the page it shows
        for step in settings_tours.branch_steps(d):
            if step.show:
                step.show()
                _pump(0.05)
            assert all(t.isVisible() for t in step.targets()), step.title
        d.hide()


def test_the_main_windows_tour():
    from parameter_extractor.gui import main_window, tour
    w = main_window.MainWindow()
    w.resize(1290, 900)
    w.show()
    _pump(0.4)
    missing = uncovered(w, tour.main_steps(w, tour.GuidedTour(w, [])))
    assert not missing, missing
    w.close()


def test_the_review_windows_and_the_queues_branch():
    from test_gui_offline import _review_groups
    from parameter_extractor.gui import tour
    from parameter_extractor.gui.queue_review import PaperReview, QueueReviewDialog
    from parameter_extractor.gui.variable_review import VariableReviewDialog
    from parameter_extractor.registry import VariableRegistry
    with tempfile.TemporaryDirectory() as tmp:
        registry = VariableRegistry(Path(tmp) / "r.json")
        known = next(c for c in registry.known_columns() if c.startswith("initial_") and c.endswith("_aq_mM"))
        d = VariableReviewDialog(_review_groups(known), [], registry)
        d.resize(1300, 850)
        d.show()
        _pump(0.3)
        assert not uncovered(d, tour.review_steps(d))
        d.close()
        papers = [PaperReview(heading=f"Paper {n} of 2 · p{n} · A title", short=f"{n}. p{n}", name=f"paper {n}",
                              groups=_review_groups(known), unfound=[], registry=registry) for n in (1, 2)]
        q = QueueReviewDialog(papers)
        q.resize(1400, 900)
        q.show()
        _pump(0.3)
        steps = tour.queue_review_steps(q)
        assert not uncovered(q, steps)
        # as a branch of the main tour: every step lights something in the window
        main = QWidget()
        t = tour.GuidedTour(main, [tour.Step("x", "x")], persistent=False)
        t.start()
        t.start_branch(q, steps)
        branch = t.branch
        for n in range(len(steps)):
            _pump(0.15)
            assert branch.overlay.holes, steps[n].title
            branch.next()
        q.hide()                     # closing asks before leaving the review
        t.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All walkthrough coverage tests passed.")
