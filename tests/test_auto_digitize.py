"""
Offline tests for the optional digitizer automation on alargov2002 Fig. 3 (a
scanned plot: no text layer, slightly rotated, two panels with left and
right y-axes, x axis without tick marks, a legend box): automatic axis
calibration and finding markers like a clicked example. No API calls.

Run with: python tests/test_auto_digitize.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import numpy as np
from PIL import Image

from parameter_extractor.digitizing.auto_axes import (AutoAxisError, calibrate_axis, find_boxes_inside,
                                                      find_frames)
from parameter_extractor.digitizing.auto_points import centre_marker, find_similar_points
from parameter_extractor.ingestion.figure_finder import find_figures

PDF = ROOT.parent / "Paper Files" / "Paper Lists" / "Alargov2002" / "alargov2002.pdf"
TICKS = {0: {"bottom": [200, 250, 300, 350, 400, 450], "left": [0, 0.5, 1.0, 1.5, 2.0],
             "right": [0, 10, 20, 30, 40, 50, 60, 70]},
         1: {"bottom": [200, 250, 300, 350, 400, 450], "left": [0, 1, 2, 3, 4, 5, 6, 7],
             "right": [0, 50, 100, 150, 200, 250]}}


def _figure3(tmp):
    fig = next(f for f in find_figures(str(PDF), Path(tmp)) if f.number == 3)
    gray = np.asarray(Image.open(fig.page_image).convert("L"))
    s = fig.render_scale
    region = tuple(int(v * s) for v in fig.figure_bbox)
    return fig, gray, region


def test_frames_and_axes_are_found():
    if not PDF.is_file():
        print(f"SKIP: needs {PDF}"); return
    with tempfile.TemporaryDirectory() as tmp:
        fig, gray, region = _figure3(tmp)
        frames = find_frames(gray, region)
        assert len(frames) == 2 and all(f.has_right_axis for f in frames)
        for i, frame in enumerate(frames):
            for side, labels in TICKS[i].items():
                (x1, y1, v1), (x2, y2, v2), is_log = calibrate_axis(gray, frame, side, labels)
                assert (v1, v2, is_log) == (labels[0], labels[-1], False)
                span = (x2 - x1) if side == "bottom" else (y1 - y2)
                assert span > 200                         # low end at left / bottom
        # panel (a): x 200..450 runs from the frame's left edge to its right edge
        (x1, _, _), (x2, _, _), _ = calibrate_axis(gray, frames[0], "bottom", TICKS[0]["bottom"])
        assert abs(x1 - frames[0].left) < 4 and abs(x2 - frames[0].right) < 4
        try:
            calibrate_axis(gray, frames[0], "left", [0, 1, 2])     # wrong count: refused, not guessed
        except AutoAxisError as e:
            assert "expected 3" in str(e)
        else:
            raise AssertionError("a mismatched set of numbers must not calibrate")


def test_spreadsheet_charts_pale_axes_and_gridlines():
    """mizuuchi2019 / Riggi2023 style: pale grey axis lines with no box, and bar charts drawn with
    only gridlines (no axis lines; bars hide the lower gridlines); two panels stacked in a column."""
    from parameter_extractor.digitizing.auto_axes import _pair_with_gridlines, find_frames
    img = np.full((900, 700), 255, np.uint8)
    # panel 1: pale L-shaped axes (grey 205), 300 x 250
    img[100:351, 100] = 205
    img[350, 100:401] = 205
    # panels 2 and 3: gridlines (grey 185) every 30 px at x 450..650; bars (dark) over the lower ones
    for top in (420, 660):
        for k in range(7):
            img[top + 30 * k, 450:651] = 185
        img[top + 60:top + 181, 455:645] = 90          # bars from value 0 to 4 cover gridlines 0..4
    frames = sorted(find_frames(img, (0, 0, 700, 900)), key=lambda f: f.top)
    assert len(frames) == 3, frames
    pale, g1, g2 = frames
    assert (pale.left, pale.bottom) == (100, 350) and not pale.gridlines
    for f, top in ((g1, 420), (g2, 660)):
        assert abs(f.top - top) <= 1 and abs(f.bottom - (top + 180)) <= 1 and len(f.gridlines) == 7
    positions, values, _ = _pair_with_gridlines(g1.gridlines, [0, 1, 2, 3, 4, 5, 6])
    assert values == [0, 1, 2, 3, 4, 5, 6] and abs(positions[0] - 600) <= 1 and abs(positions[-1] - 420) <= 1
    (ax, ay, av), (bx, by, bv), _ = calibrate_axis(img, g1, "left", [0, 2, 4, 6])
    assert (av, bv) == (0, 6) and abs(ay - 600) <= 1 and abs(by - 420) <= 1


def test_markers_like_an_example_are_found():
    if not PDF.is_file():
        print(f"SKIP: needs {PDF}"); return
    with tempfile.TemporaryDirectory() as tmp:
        fig, gray, region = _figure3(tmp)
        frame = find_frames(gray, region)[0]
        legend = find_boxes_inside(gray, frame)
        assert len(legend) == 1
        (xa, _, _), (xb, _, _), _ = calibrate_axis(gray, frame, "bottom", TICKS[0]["bottom"])
        (_, ya, _), (_, yb, _), _ = calibrate_axis(gray, frame, "left", TICKS[0]["left"])
        X = lambda v: xa + (v - 200) / 250 * (xb - xa)
        Y = lambda v: ya + v / 2.0 * (yb - ya)
        example = centre_marker(gray, X(250) + 4, Y(0.0) - 3)          # a click a few pixels off
        assert abs(example[0] - X(250)) < 3 and abs(example[1] - Y(0.0)) < 3
        area = (frame.left, frame.top, frame.right, frame.bottom)
        found = find_similar_points(gray, example, area, exclude=legend)
        temps = sorted(round(200 + (x - xa) / (xb - xa) * 250) for x, _, _ in found)
        assert len(temps) == 5 and [t // 5 * 5 for t in temps] == [250, 300, 345, 370, 395], temps
        again = find_similar_points(gray, example, area, existing=[(x, y) for x, y, _ in found], exclude=legend)
        assert again == []                                              # nothing twice


def test_digitizer_calibrates_on_suggestions():
    if not PDF.is_file():
        print(f"SKIP: needs {PDF}"); return
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        print("SKIP: PySide6 not installed"); return
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui.digitizer import DigitizerWidget
    from parameter_extractor.schemas.figures import (AxisVariable, DigitizedFigure, FigurePlan, PlannedPanel,
                                                     PlannedSeries)
    with tempfile.TemporaryDirectory() as tmp:
        f, _, _ = _figure3(tmp)
        fig = DigitizedFigure(figure_id=f.figure_id, number=f.number, page=f.page, caption=f.caption,
                              render_scale=f.render_scale, page_image=f.page_image, figure_bbox=f.figure_bbox)
        panels = []
        for name, idx, side in (("(a) left y-axis", 0, "left"), ("(a) right y-axis", 0, "right"),
                                ("(b) left y-axis", 1, "left"), ("(b) right y-axis", 1, "right")):
            panels.append(PlannedPanel(
                name=name, x=AxisVariable(label="T", column="sampled_temperature_C",
                                          tick_labels=TICKS[idx]["bottom"]),
                y=AxisVariable(label="c", column="sampled_Gly_aq_mM", tick_labels=TICKS[idx][side]),
                series=[PlannedSeries(label=f"s{len(panels)}")]))
        plan = FigurePlan(figure_id="Fig. 3", is_data_plot=True, plot_kind="scatter", panels=panels,
                          duplicates_tabulated_data=False)
        w = DigitizerWidget(fig, ["sampled_temperature_C", "sampled_Gly_aq_mM"])
        w.auto_axes_box.setChecked(True)
        w.apply_plan(plan)
        assert all(p.x_cal.complete() and p.y_cal.complete() for p in fig.panels), w.auto_status.text()
        assert [p.y_cal.p2.value for p in fig.panels] == [2.0, 70, 7, 250]
        w.close()


def test_panel_names_are_read_by_whole_words():
    """The planner named a panel '(a) left y-axis (Gly-Gly and diketopiperazine, 22.2 MPa)':
    'diketopiperazine' contains 'top', which used to make it a top x-axis."""
    try:
        from parameter_extractor.gui.digitizer import DigitizerWidget
    except ImportError:
        print("SKIP: PySide6 not installed"); return
    sides = DigitizerWidget._panel_sides
    assert sides("(a) left y-axis (Gly-Gly and diketopiperazine, 22.2 MPa)")[:2] == ("bottom", "left")
    assert sides("(a) right y-axis (Gly, 22.2 MPa)")[:2] == ("bottom", "right")
    assert sides("top x-axis")[:2] == ("top", "left")
    assert sides("(b) left y-axis")[2] == sides("(b) right y-axis")[2]


def test_composition_passages_reach_the_methods():
    """alargov2002's glycine concentrations are only in Methods, which never mentions Fig. 3."""
    if not PDF.is_file():
        print(f"SKIP: needs {PDF}"); return
    from parameter_extractor.ingestion.pdf_parser import parse_pdf
    from parameter_extractor.stages.figure_planner import composition_passages, figure_passages
    pages = parse_pdf(str(PDF)).page_texts
    figure = figure_passages(pages, 3)
    assert "0.065 M" not in figure
    extra = composition_passages(pages, exclude=figure)
    assert "0.065 M" in extra and "0.22 M" in extra and "former case" in extra   # with its context
    assert "Origins Life Evol" not in extra                               # not the reference list


def test_captions_keep_their_spaces_and_full_width():
    """alargov2002 sets its captions tightly: words ran together ('Figure3.Plotsofthe...'),
    which also hid Figs. 1, 2, 4-6 and made the figure areas half a page wide."""
    if not PDF.is_file():
        print(f"SKIP: needs {PDF}"); return
    with tempfile.TemporaryDirectory() as tmp:
        figs = find_figures(str(PDF), Path(tmp))
        assert [f.number for f in figs] == [1, 2, 3, 4, 5, 6, 7]
        f3 = figs[2]
        assert f3.caption.startswith("Figure 3. Plots of the concentrations of diglycine, diketopiperazine")
        assert all(f.figure_bbox[2] - f.figure_bbox[0] > 400 for f in figs)      # single-column page


def test_concentrations_found_fill_empty_species():
    from parameter_extractor.gui.digitizer import fill_concentrations
    from parameter_extractor.schemas.figures import ConcentrationFound, DigitizedSeries, SpeciesAmount
    series = [DigitizedSeries(label="Gly-Gly (22.2 MPa) [filled circle]",
                              initial_species=[SpeciesAmount(name="Gly", concentration_mM=None)]),
              DigitizedSeries(label="Gly-Gly (40.0 MPa) [filled circle]",
                              initial_species=[SpeciesAmount(name="Gly", concentration_mM=500.0)]),
              DigitizedSeries(label="Gly (40.0 MPa)")]
    fill_concentrations(series, [
        ConcentrationFound(species="Gly", value="0.065 M", series=["Gly-Gly (22.2 MPa)"], basis="indirect",
                           source="Methods: control outlet, hand-operated"),
        ConcentrationFound(species="Gly", value="0.22 M", series=["Gly-Gly (40.0 MPa)", "Gly (40.0 MPa)"],
                           basis="indirect", source="Methods: control outlet, HPLC pump")])
    a, b, c = (s.initial_species[0] for s in series)
    assert (a.concentration_mM, a.basis) == (65.0, "indirect") and "hand-operated" in a.source
    assert b.concentration_mM == 500.0                       # never overwrites a value already there
    assert (c.name, c.concentration_mM) == ("Gly", 220.0)    # added where the series lacked the species


def test_whole_numbers_only_where_nearly_every_point_sits_on_one():
    """Automatic reading keeps every axis exact; an axis whose points nearly all sit on whole numbers (a day count,
    a number of cycles) is rounded to whole numbers within 3 px, its points snapped; a set rounding is kept."""
    from parameter_extractor.digitizing.auto_figure import whole_number_axes
    from parameter_extractor.schemas.figures import (AxisCalibration, CalibrationPoint, DigitizedFigure,
                                                     DigitizedPanel, DigitizedPoint, DigitizedSeries)

    def figure(xs, ys):
        panel = DigitizedPanel()
        # x: 0..10 over 400 px (40 px a unit); y: 0..1 over 300 px (300 px a unit, values like 0.37)
        panel.x_cal = AxisCalibration(p1=CalibrationPoint(px=100, py=400, value=0),
                                      p2=CalibrationPoint(px=500, py=400, value=10))
        panel.y_cal = AxisCalibration(p1=CalibrationPoint(px=100, py=400, value=0),
                                      p2=CalibrationPoint(px=100, py=100, value=1))
        pts = [DigitizedPoint(px=100 + 40 * x, py=400 - 300 * y) for x, y in zip(xs, ys)]
        return DigitizedFigure(figure_id="Fig. 1", number=1, page=1, caption="", render_scale=1, page_image="",
                               panels=[panel], series=[DigitizedSeries(label="a", points=pts)])

    ys = [0.11, 0.37, 0.52, 0.64, 0.83, 0.91]
    fig = figure([1.01, 2, 2.98, 4.02, 5, 6.01], ys)          # whole days, read within a pixel
    changed = whole_number_axes(fig)
    assert len(changed) == 1 and changed[0].endswith(" x"), changed
    panel = fig.panels[0]
    assert panel.x.whole_within_px == 3 and panel.y.decimals is None and not panel.y.whole_within_px
    assert [p.px for p in fig.series[0].points] == [140, 180, 220, 260, 300, 340], "snapped to the whole numbers"
    assert whole_number_axes(figure([1.3, 2.6, 3.1, 4.7, 5.5, 6.2], ys)) == [], "values between: kept exact"
    assert whole_number_axes(figure([1, 2, 3], ys[:3])) == [], "too few points to tell"
    fig = figure([1, 2, 3, 4, 5, 6], ys)
    fig.panels[0].x.decimals = 1                              # the user's rounding is kept
    assert whole_number_axes(fig) == []


def test_errors_are_recorded():
    import tempfile
    from unittest.mock import patch
    try:
        from parameter_extractor.gui import error_log
    except ImportError:
        print("SKIP: PySide6 not installed"); return
    with tempfile.TemporaryDirectory() as tmp, \
            patch.object(error_log, "error_log_path", lambda: Path(tmp) / "errors.log"):
        run = Path(tmp) / "alargov2002_20261016-022152"
        run.mkdir()
        assert error_log.latest_run_dir(Path(tmp), Path("x/alargov2002.pdf"), 0) == run
        error_log.record("Traceback: boom", run)
        assert "boom" in (Path(tmp) / "errors.log").read_text() and "boom" in (run / "error.txt").read_text()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All auto-digitize tests passed.")
