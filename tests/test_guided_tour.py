"""The guided tour (gui/tour.py): shown once, the first time the app opens; input only in the
highlighted controls and the bubble (the overlay's mask, key presses filtered, menus off); a step that waits (a paper
added) holds Next; Skip ends it for good; Help > Guided tour replays it; Review new variables, when it opens during
the tour, gets its own steps. No API calls."""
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
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtCore import QPointF
    w = _window()
    w.start_tour()
    t = w.tour
    t.show_step(1)                                                        # the data pack
    _pump()
    assert t.bubble.title.text().endswith("Choose a data pack")
    assert t.overlay.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)   # no mask: it only paints
    press = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(5, 5), QPointF(5, 5), Qt.MouseButton.LeftButton,
                        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    assert not t.eventFilter(w.pack_combo, press) and not t.eventFilter(w.new_pack_btn, press)
    assert t.eventFilter(w.run_btn, press) and t.eventFilter(w.papers.id_edit, press)       # outside: dropped
    assert not t.eventFilter(t.bubble.next, press)                                          # the bubble works
    key = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier, "a")
    w.pdf_edit.setFocus()
    _pump(0.1)
    assert t.eventFilter(w.pdf_edit, key)                                  # keys outside it are dropped
    holes = t.overlay.holes                         # the data pack row (list, New…, Edit…, All data packs…): touching
    from parameter_extractor.gui.tour import shown_rect
    for b in (w.pack_combo, w.new_pack_btn, w.edit_pack_btn, w.packs_btn):
        assert any(h.contains(shown_rect(b, w)) for h in holes), (b, holes)
    assert not t.eventFilter(w.edit_pack_btn, press) and not t.eventFilter(w.packs_btn, press)
    w.tour.close()
    w.close()


def test_touching_highlights_merge():
    from PySide6.QtCore import QRect
    from parameter_extractor.gui.tour import merge
    assert merge([QRect(0, 0, 100, 30), QRect(105, 0, 60, 30)]) == [QRect(0, 0, 165, 30)]
    assert len(merge([QRect(0, 0, 100, 30), QRect(300, 0, 60, 30)])) == 2


def test_the_settings_branch():
    w = _window()
    w.start_tour()
    t = w.tour
    t.show_step(4)                                                         # AI model selection
    _pump()
    w.method_buttons["api"].click()                                        # a way chosen: its buttons show
    _pump()
    assert t.bubble.alt.text() == "Open Settings…"
    t.bubble.alt.click()                                                   # Open Settings…
    _pump()
    branch = t.branch
    assert branch is not None and branch.active and branch.w is w.settings_dialog
    assert branch.bubble.skip.text() == "Skip this part" and branch.allowed(w.settings_dialog.out_edit)
    branch.show_step(len(branch.steps) - 1)
    branch.bubble.next.click()                                             # Close Settings
    _pump()
    assert not branch.active and not w.settings_dialog.isVisible() and t.branch is None
    assert t.active and t.index == 4                                       # the main tour where it was
    t.close()
    w.close()


def test_the_new_data_pack_branch_hands_back():
    """New… during the tour: the guided window opens with its own tour; cancelled, the main tour is back at the
    data pack step and says so."""
    from PySide6.QtCore import QTimer
    w = _window()
    w.start_tour()
    t = w.tour
    t.show_step(1)
    _pump()
    seen = []

    def inside():
        dlg = QApplication.activeModalWidget()
        seen.append((type(dlg).__name__, t.branch is not None and t.branch.active,
                     t.branch.bubble.title.text() if t.branch else ""))
        dlg.reject()
    QTimer.singleShot(600, inside)
    w.new_pack_btn.click()
    _pump()
    assert seen == [("NewPackAssistant", True, "Name your data pack")], seen
    assert t.active and t.index == 1 and "No new data pack" in t.bubble.waiting.text()
    t.close()
    w.close()


def test_the_bubble_keeps_off_the_usable_buttons():
    """Highlights over most of a window (New data pack's papers step: the papers, Cancel, Survey the papers): the
    bubble goes where it hides none of the step's buttons, and moves when papers are added (it sat
    on 'Survey the papers')."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QAbstractButton
    w = _window()
    w.start_tour()
    t = w.tour
    t.show_step(1)
    _pump()
    seen = {}

    def inside():
        a = QApplication.activeModalWidget()
        a.resize(1200, 720)
        a.label_edit.setText("Test")
        _pump(0.3)
        b = t.branch
        b.next()
        _pump(0.5)
        for n in range(4):
            a.papers.add_items([f"10.1000/test.{n}"])
        _pump(0.5)
        bubble = b.bubble.geometry()
        buttons = [x for target in b._targets() for x in [target] + target.findChildren(QAbstractButton)
                   if isinstance(x, QAbstractButton) and x.isVisible()]
        seen["title"] = b.bubble.title.text()
        seen["covered"] = [x.text() for x in buttons
                           if bubble.intersects(QRect(x.mapTo(a, QPoint(0, 0)), x.size()))]
        seen["buttons"] = len(buttons)
        a.reject()
    from PySide6.QtCore import QPoint, QRect
    QTimer.singleShot(600, inside)
    w.new_pack_btn.click()
    _pump()
    assert seen["title"] == "Sample papers" and seen["buttons"] >= 6, seen
    assert seen["covered"] == [], seen
    t.close()
    w.close()


def test_a_step_that_waits_for_a_paper():
    w = _window()
    w.start_tour()
    t = w.tour
    t.show_step(2)                                                        # add papers
    _pump()
    assert not t.bubble.next.isEnabled() and "Add a paper" in t.bubble.waiting.text()
    w.pdf_edit.setText("2301.00001")
    _pump()
    assert t.bubble.next.isEnabled()
    t.next()
    assert t.bubble.title.text().endswith("What to extract")
    t.back()
    assert t.bubble.title.text().endswith("Add papers")
    t.show_step(5)                                                        # run: no key -> says why
    _pump()
    assert not t.bubble.next.isVisible() and "API key" in t.bubble.waiting.text()
    t.bubble.extra.click()                                                # Finish the tour without running
    _pump()
    assert not t.active
    w.close()


def test_an_assistant_of_ones_own_instead_of_a_key():
    """No key and no local model: the model step offers an assistant the user already has; the Run step exports the
    requests for it; then the assistant's turn, whose Import the answers… starts the run the tour follows. Without an
    export that step is passed over."""
    from unittest.mock import patch
    from parameter_extractor.gui import exchange_dialogs
    w = _window()
    w.key_edit.setText("")
    w.start_tour()
    t = w.tour
    t.show_step(4)                                                        # AI model selection
    _pump()
    b = t.bubble
    assert not any(x.isVisible() for x in (b.extra, b.alt, b.other, b.other2))    # nothing until a way is chosen
    assert "Choose one of the three ways" in b.prompt.text() and not b.next.isEnabled()
    assert "Claude (recommended), other API keys" in b.text.text()
    assert b.caution.isVisible() and "aren't tested" in b.caution.toolTip()   # the disclaimer: on hover
    w.method_buttons["local"].click()
    _pump()
    assert [x.text() for x in (b.extra, b.alt) if x.isVisible()] == ["Set up a local model…", "Open Settings…"]
    assert b.extra.property("choice") and b.next.isEnabled()
    w.method_buttons["api"].click()
    _pump()
    assert b.extra.text() == "Use Claude or another API…" and not b.other.isVisible()
    w.method_buttons["agent"].click()
    _pump()
    assert b.extra.text() == "Use my own assistant…" and "step 5" in b.prompt.text()
    b.extra.click()                                                       # an assistant of my own
    _pump()
    assert t.via_assistant and t.bubble.title.text() == "5 · Run"
    assert "export" in t.bubble.waiting.text()
    titles = [s.title for s in t.steps]
    run, turn = titles.index("5 · Run"), titles.index("Your assistant's turn")
    assert turn == run + 1
    t.show_step(run)
    _pump()
    assert t.bubble.other.isVisible() and "Export" in t.bubble.other.text() and "assistant" in t.bubble.waiting.text()
    t.bubble.other.click()                                                # no paper yet: back to the papers
    _pump()
    assert t.bubble.title.text().endswith("Add papers")
    w.pdf_edit.setText("2301.00001")
    _pump()
    assert "press Export requests" in w.status.text() and w.run_btn.text().startswith("Export requests")
    asked = []
    with patch.object(type(w), "export_requests", lambda self, folder=None: asked.append(1)), \
            patch.object(exchange_dialogs, "explain_export", lambda *a: None):
        t.show_step(run)
        t.bubble.other.click()
        assert asked == [1]
        w._export_finished(Path("/tmp/out"), [], False)                      # the export has written a package
        _pump()
    assert t.bubble.title.text() == "Your assistant's turn" and "Import the answers" in t.bubble.extra.text()
    imported = []
    with patch.object(type(w), "import_answers", lambda self, folder=None: imported.append(1)):
        t.bubble.extra.click()
    assert imported == [1]
    t.exported = False                                                    # no export: the step is passed over
    t.show_step(run)
    t.next()
    assert t.bubble.title.text() == "The run"
    t.back()
    assert t.bubble.title.text() == "5 · Run"
    t.finish()
    w.close()


def _new_variables():
    from parameter_extractor.ingestion.new_variables import _categorised, group_new_variables
    from parameter_extractor.registry import concise_column_name
    from parameter_extractor.schemas.variables import NewVariable
    return group_new_variables([_categorised(NewVariable(
        kind="parameter", name=n, alias_name=n, proposed_column=concise_column_name(n), value_text=v,
        origin="methodology", row_ids=["001001001"]), "spectrum_quality") for n, v in
        (("mass accuracy", "0.05%"), ("signal resolution", "220-280"))])


def test_the_new_variables_branch():
    """Review new variables opens in the middle of building the dataset (a modal window): during the tour, its own
    steps, each lighting something; Done leaves the window to the user; the main tour carries on after it. Without
    the tour, nothing."""
    from PySide6.QtCore import QTimer
    from parameter_extractor.registry import VariableRegistry
    w = _window()
    w.start_tour()
    t = w.tour
    t.show_step(7)                                                        # the run
    seen = {}

    def inside():
        dialog = QApplication.activeModalWidget()
        b = t.branch
        seen["branch"] = b is not None and b.active and b.w is dialog
        if seen["branch"]:
            seen["titles"] = []
            for i in range(len(b.steps)):
                b.show_step(i)
                _pump(0.1)
                seen["titles"].append(b.bubble.title.text())
                assert b.overlay.holes, b.bubble.title.text()            # something lit on every step
            assert b.bubble.next.text() == "Done"
            b.next()
            seen["after_done"] = not b.active and dialog.isVisible()     # the window stays, for the user
        dialog.reject()
    QTimer.singleShot(800, inside)
    decisions = w._review_new_variables(_new_variables(), [], VariableRegistry(None))
    assert seen["branch"] and seen["after_done"], seen
    assert seen["titles"][0] == "New variables" and len(seen["titles"]) == 4
    assert {d.action for d in decisions} == {"ignore"}
    _pump()
    assert t.active and t.branch is None and t.bubble.title.text() == "The run"
    t.close()

    seen.clear()                                                          # no tour: no steps
    from parameter_extractor.gui.tour import GuidedTour

    def plain():
        dialog = QApplication.activeModalWidget()
        seen["tours"] = dialog.findChildren(GuidedTour)
        dialog.reject()
    QTimer.singleShot(800, plain)
    w._review_new_variables(_new_variables(), [], VariableRegistry(None))
    assert seen == {"tours": []}, seen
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
