"""
The digitizer without a run (File > Digitize figures from PDFs…, gui/plot_digitizer.py): papers added find their
figures locally, every figure is a card on the overview, a saved figure is written as data files in its paper's
folder (digitizing/plot_export.py), and adding the paper again opens it as it was saved. Nothing is sent.

Run with: python tests/test_plot_digitizer.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import csv
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtWidgets import QApplication  # noqa: E402

from parameter_extractor.schemas.figures import (AxisCalibration, CalibrationPoint, DigitizedFigure,  # noqa: E402
                                                 DigitizedPanel, DigitizedPoint, DigitizedSeries)

app = QApplication.instance() or QApplication([])
PAPERS = ROOT.parent / "Paper Files" / "Paper Lists"
KIM = PAPERS / "Nucleotide Papers" / "Kim2017" / "kim2017.pdf"
TRUMAN = PAPERS / "Initial Easy Papers" / "Truman2024" / "truman2024.pdf"


def _pump(t=0.2):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def _wait(d, limit=120):
    end = time.time() + limit
    while d._reading and time.time() < end:
        _pump(0.1)
    assert not d._reading


def _calibrated(panel: DigitizedPanel) -> None:
    panel.x_cal = AxisCalibration(p1=CalibrationPoint(px=100, py=900, value=0),
                                  p2=CalibrationPoint(px=500, py=900, value=10))
    panel.y_cal = AxisCalibration(p1=CalibrationPoint(px=100, py=900, value=0),
                                  p2=CalibrationPoint(px=100, py=500, value=100))


def test_the_files_of_a_figure():
    from parameter_extractor.digitizing import plot_export
    page = Path(tempfile.mkdtemp()) / "page.png"
    from PIL import Image
    Image.new("RGB", (1000, 1000), "white").save(page)
    fig = DigitizedFigure(figure_id="Fig. 2", number=2, page=1, caption="", render_scale=1, page_image=str(page),
                          panels=[DigitizedPanel(name="(a)"), DigitizedPanel(name="(b)")])
    for p in fig.panels:
        _calibrated(p)
    fig.panels[0].x.column, fig.panels[0].y.column = "Time (h)", "Yield (%)"
    fig.panels[1].y.decimals = 0
    fig.series = [DigitizedSeries(label="A", panel=0, points=[DigitizedPoint(px=140, py=860),
                                                              DigitizedPoint(px=300, py=700, err_hi_py=680,
                                                                             err_lo_py=720)]),
                  DigitizedSeries(label="B", panel=1, points=[DigitizedPoint(px=200, py=796)]),
                  DigitizedSeries(label="empty", panel=1)]
    out = Path(tempfile.mkdtemp())
    written = {p.name for p in plot_export.save(fig, out)}
    assert written == {"fig-2_a.csv", "fig-2_b.csv", "fig-2.digitized.json", "fig-2.digitized.png"}, written
    a = list(csv.reader((out / "fig-2_a.csv").open()))
    assert a == [["series", "Time (h)", "Yield (%)", "Yield (%) error +", "Yield (%) error -"],
                 ["A", "1", "10", "", ""], ["A", "5", "50", "5", "5"]], a
    b = list(csv.reader((out / "fig-2_b.csv").open()))
    assert b == [["series", "x", "y"], ["B", "2.5", "26"]], b          # rounded to the axis's whole numbers
    again = plot_export.saved(out, "2")
    assert again is not None and len(again.series) == 3 and again.panels[0].x.column == "Time (h)"
    fig.panels = fig.panels[:1]                                        # a coordinate system removed: its file goes
    fig.series = fig.series[:1]
    assert {p.name for p in plot_export.save(fig, out)} == {"fig-2.csv", "fig-2.digitized.json",
                                                             "fig-2.digitized.png"}
    assert not (out / "fig-2_a.csv").exists() and not (out / "fig-2_b.csv").exists()


def test_the_window():
    if not (KIM.is_file() and TRUMAN.is_file()):
        print(f"SKIP: needs {KIM} and {TRUMAN}")
        return
    from parameter_extractor.gui.plot_digitizer import PlotDigitizer
    out = Path(tempfile.mkdtemp()) / "Digitized figures"
    d = PlotDigitizer(out)
    d.show()
    _pump()
    assert d.drop_zone.isVisible() and not d.cards_scroll.isVisible()
    assert d.add_papers([KIM, TRUMAN, KIM, ROOT / "README.md"]) == 2       # each PDF once; other files ignored
    _wait(d)
    _pump(0.3)
    papers = set(d.papers.values())
    assert papers == {"kim2017", "truman2024"}, papers
    assert all(d.state(f) == "todo" for f in d.chosen) and d.cards_scroll.isVisible()
    assert not d.drop_zone.isVisible() and len(d.cards) == len(d.chosen)
    first = d.chosen[0]
    key = d.key(first)
    assert key == "kim2017/Fig. 1", key
    d.open_figure(key)
    _pump(0.3)
    ed = d.editor
    assert ed.plain and ed.tabs.count() == 4 and not ed.conditions_table.isVisibleTo(ed)
    _calibrated(ed.fig.panels[0])
    ed.fig.panels[0].y.column = "Yield (%)"
    ed.fig.series = [DigitizedSeries(label="A", points=[DigitizedPoint(px=140, py=860)])]
    assert d.problems() == []                     # no column needed: the axes only have names
    d._save(confirm=False)
    _pump(0.2)
    assert d.state(first) == "done"
    rows = list(csv.reader((out / "kim2017" / "fig-1.csv").open()))
    assert rows == [["series", "x", "Yield (%)"], ["A", "1", "10"]], rows
    pages = d.pages_dir
    d.reject()
    _pump()
    assert not pages.exists()                     # the rendered pages go with the window

    d2 = PlotDigitizer(out)                       # the paper added again: its saved figure opens as it was
    d2.show()
    d2.add_papers([KIM])
    _wait(d2)
    assert d2.state(d2.chosen[0]) == "done" and all(d2.state(f) == "todo" for f in d2.chosen[1:])
    d2.reject()


def test_the_menu():
    from parameter_extractor.gui import main_window
    w = main_window.MainWindow()
    with tempfile.TemporaryDirectory() as tmp:
        w.out_edit.setText(tmp)
        w.plot_digitizer_action.trigger()
        _pump()
        d = w.plot_digitizer
        assert d.isVisible() and d.out_root == Path(tmp) / "Digitized figures"
        w.open_plot_digitizer()                   # again: the same window
        assert w.plot_digitizer is d
        d.reject()
    w.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All plot digitizer tests passed.")
