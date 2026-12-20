"""Digitizing beyond plain points: x error bars, box plots, stacked and sideways bars (read from the drawing, from
the page image, and by hand), axes that plot transforms of a quantity (log10 / ln as plotted, 1000/T converted back),
the check of a calibration against a third tick, and the digitizer's magnifier. An invented PDF written here gives
the exact values."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_vector_figures import SX, SY, _axes, _close, _pt, _px, _pump, _text  # noqa: E402

# box plots at x = 2, 5, 8: (whisker low, q1, median, q3, whisker high)
BOXES = [(2, (10, 20, 30, 40, 55)), (5, (25, 35, 45, 60, 70)), (8, (5, 15, 20, 30, 50))]
STACKS = [(2, 20, 15), (5, 30, 25), (8, 10, 40)]        # x, lower segment, upper segment
SIDEWAYS = [(25, 3.0), (50, 6.0), (75, 9.0)]            # y position of the bar, its length in x units
XERR = [(3, 30, 0.5), (6, 60, 1.0)]                     # circles with x error bars of +-e


def _boxes_page() -> str:
    out = _axes()
    for x, (lo, q1, med, q3, hi) in BOXES:
        cx, _ = _pt(x, 0)
        y_lo, y_q1, y_med, y_q3, y_hi = (_pt(0, v)[1] for v in (lo, q1, med, q3, hi))
        out += f"0 G 0.7 w {cx - 8:.2f} {y_q1:.2f} 16 {y_q3 - y_q1:.2f} re S\n"
        out += f"{cx - 8:.2f} {y_med:.2f} m {cx + 8:.2f} {y_med:.2f} l S\n"
        for a, b in ((y_q3, y_hi), (y_q1, y_lo)):
            out += f"{cx:.2f} {a:.2f} m {cx:.2f} {b:.2f} l S {cx - 4:.2f} {b:.2f} m {cx + 4:.2f} {b:.2f} l S\n"
    out += "0 g " + _text(200, 360, "Fig. 1. Yields over ten repeats on three minerals.", 9)
    return out


def _stacks_page() -> str:
    out = _axes()
    for x, low, high in STACKS:
        cx, _ = _pt(x, 0)
        out += f"0.2 0.4 0.8 rg {cx - 15:.2f} 400 30 {low * SY:.2f} re f\n"
        out += f"0.9 0.5 0.1 rg {cx - 15:.2f} {400 + low * SY:.2f} 30 {high * SY:.2f} re f\n"
    out += "0 g " + _text(200, 360, "Fig. 2. Products of three runs, stacked.", 9)
    return out


def _sideways_page() -> str:
    out = _axes()
    for y, length in SIDEWAYS:
        _, cy = _pt(0, y)
        out += f"0.2 0.6 0.3 rg 100 {cy - 10:.2f} {length * SX:.2f} 20 re f\n"
    out += "0 g " + _text(200, 360, "Fig. 3. Rates on three surfaces.", 9)
    return out


def _xerr_page() -> str:
    k = 0.5523 * 3
    out = _axes()
    for x, y, e in XERR:
        cx, cy = _pt(x, y)
        out += (f"0 g {cx + 3:.2f} {cy:.2f} m {cx + 3:.2f} {cy + k:.2f} {cx + k:.2f} {cy + 3:.2f} {cx:.2f} {cy + 3:.2f} c "
                f"{cx - k:.2f} {cy + 3:.2f} {cx - 3:.2f} {cy + k:.2f} {cx - 3:.2f} {cy:.2f} c "
                f"{cx - 3:.2f} {cy - k:.2f} {cx - k:.2f} {cy - 3:.2f} {cx:.2f} {cy - 3:.2f} c "
                f"{cx + k:.2f} {cy - 3:.2f} {cx + 3:.2f} {cy - k:.2f} {cx + 3:.2f} {cy:.2f} c f\n")
        left, right = cx - e * SX, cx + e * SX
        out += (f"0 G 0.5 w {left:.2f} {cy:.2f} m {right:.2f} {cy:.2f} l S "
                f"{left:.2f} {cy - 2:.2f} m {left:.2f} {cy + 2:.2f} l S {right:.2f} {cy - 2:.2f} m {right:.2f} "
                f"{cy + 2:.2f} l S\n")
    out += "0 g " + _text(200, 360, "Fig. 4. Rate against temperature with its uncertainty.", 9)
    return out


def write_pdf(path: Path) -> Path:
    contents = [p().encode() for p in (_boxes_page, _stacks_page, _sideways_page, _xerr_page)]
    n = len(contents)
    kids = " ".join(f"{3 + i} 0 R" for i in range(n))
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {n} >>"]
    for i in range(n):
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + n + i} 0 R "
                    f"/Resources << /Font << /F1 {3 + n} 0 R >> >> >>")
    objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    for i, c in enumerate(contents, start=len(objs) + 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n<< /Length {len(c)} >>\nstream\n".encode() + c + b"\nendstream\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(offsets) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(offsets) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))
    return path


def _figures(tmp: str):
    from parameter_extractor.ingestion.figure_finder import find_figures
    pdf = write_pdf(Path(tmp) / "Invented2026.pdf")
    return {c.tag: c for c in find_figures(str(pdf), Path(tmp) / "figures")}


def _frame(image):
    f = image.frames[0]
    return f.left, f.top, f.right, f.bottom


def _calibrated(fig, sideways=False):
    """The invented figures' axes, calibrated exactly (x 0..10, y 0..100; sideways bars' values along the bottom)."""
    from parameter_extractor.schemas.figures import AxisCalibration, CalibrationPoint
    panel = fig.panels[0]
    (ax, ay), (bx, by) = _px(0, 0), _px(10, 0)
    (cx, cy), (dx, dy) = _px(0, 0), _px(0, 100)
    if sideways:
        panel.y_cal = AxisCalibration(p1=CalibrationPoint(px=ax, py=ay, value=0), p2=CalibrationPoint(px=bx, py=by,
                                                                                                    value=10))
        panel.x.categorical, panel.horizontal_bars = True, True
    else:
        panel.x_cal = AxisCalibration(p1=CalibrationPoint(px=ax, py=ay, value=0), p2=CalibrationPoint(px=bx, py=by,
                                                                                                    value=10))
        panel.y_cal = AxisCalibration(p1=CalibrationPoint(px=cx, py=cy, value=0), p2=CalibrationPoint(px=dx, py=dy,
                                                                                                    value=100))
    return panel


def _rows(fig):
    from parameter_extractor import packs
    from parameter_extractor.ingestion.figure_rows import build_figure_rows
    from parameter_extractor.registry import VariableRegistry
    from parameter_extractor.schemas.methodology import empty_methodology
    from parameter_extractor.schemas.paper_metadata import PaperMetadata
    packs.activate("prebiotic_chemistry")
    meta = PaperMetadata(paper_id="p", paper_title="t", authors=["A"], year_published=2026, journal_published="j")
    return build_figure_rows([fig], meta, empty_methodology("p"), "001", 1, 1, registry=VariableRegistry(None))


def test_drawn_box_plots_stacks_sideways_bars_and_x_error_bars():
    from parameter_extractor.digitizing import vectors
    from parameter_extractor.digitizing.auto_figure import FigureImage, figure_for
    with tempfile.TemporaryDirectory() as tmp:
        figs = _figures(tmp)
        # box plots: the median is the point, the whiskers and the box's edges its ends
        image = FigureImage(figure_for(figs["1"]))
        found, used = vectors.detect(image.vectors, _frame(image), "auto")
        assert used == "boxes" and len(found) == 3, (used, len(found))
        for f, (x, (lo, q1, med, q3, hi)) in zip(sorted(found, key=lambda f: f.x), BOXES):
            assert _close((f.x, f.y), _px(x, med), 0.3)
            want = [_px(x, v)[1] for v in (hi, q3, q1, lo)]
            assert all(abs(a - b) <= 0.3 for a, b in zip(f.ends, want)), (f.ends, want)
        # stacked bars: the upper segments are level 1, their point at their own top
        image = FigureImage(figure_for(figs["2"]))
        found, used = vectors.detect(image.vectors, _frame(image), "auto")
        assert used == "bars" and sorted(f.level for f in found) == [0, 0, 0, 1, 1, 1]
        tops = sorted((f.x, f.y) for f in found if f.level == 1)
        for (fx, fy), (x, low, high) in zip(tops, STACKS):
            assert _close((fx, fy), _px(x, low + high), 0.3)
        # bars running sideways: the point at the bar's right end
        image = FigureImage(figure_for(figs["3"]))
        found, used = vectors.detect(image.vectors, _frame(image), "bars", sideways=True)
        assert len(found) == 3
        for f, (y, length) in zip(sorted(found, key=lambda f: -f.y), SIDEWAYS):
            assert _close((f.x, f.y), _px(length, y), 0.3)
        # x error bars beside the markers
        image = FigureImage(figure_for(figs["4"]))
        found, used = vectors.detect(image.vectors, _frame(image), "markers")
        ends = vectors.x_error_bars(image.vectors, _frame(image), found)
        assert len(ends) == 2
        for i, f in enumerate(sorted(found, key=lambda f: f.x)):
            x, y, e = XERR[i]
            left, right = ends[found.index(f)]
            assert abs(left - _px(x - e, y)[0]) <= 0.3 and abs(right - _px(x + e, y)[0]) <= 0.3


def test_sideways_bars_in_a_picture():
    import numpy as np
    from parameter_extractor.digitizing.auto_detect import find_bars_sideways
    rgb = np.full((300, 400, 3), 255, dtype=np.uint8)
    rgb[20:280, 40:42] = 0                                   # the left axis
    rgb[278:280, 40:380] = 0                                 # the bottom axis
    for top, length in ((50, 100), (120, 200), (190, 300)):
        rgb[top:top + 30, 42:42 + length] = (40, 120, 60)
    found = find_bars_sideways(rgb, (40, 20, 380, 280))
    got = sorted((round(f.x), round(f.y)) for f in found)
    assert len(got) == 3, got
    for (x, y), (top, length) in zip(got, ((50, 100), (120, 200), (190, 300))):
        assert abs(x - (42 + length)) <= 2 and abs(y - (top + 15)) <= 2, got


def test_rows_from_boxes_stacks_sideways_bars_and_transformed_axes():
    from parameter_extractor.ingestion.flatten_to_template import from_reciprocal, reciprocal_of
    from parameter_extractor.schemas.figures import AxisVariable as _Axis, DigitizedFigure, DigitizedPanel, \
        DigitizedPoint, DigitizedSeries

    def AxisVariable(column=None, **kw):
        return _Axis(column=column, **kw)
    # a reciprocal axis by its title, or by the user's choice
    assert reciprocal_of(AxisVariable(label="1000/T (K⁻¹)")) == 1000
    assert reciprocal_of(AxisVariable(label="10⁴ K/T")) == 1e4 and reciprocal_of(AxisVariable(label="1/T")) == 1
    assert reciprocal_of(AxisVariable(label="Time (h)")) == 0
    assert reciprocal_of(AxisVariable(label="Temperature", reciprocal_set=1000.0)) == 1000
    assert reciprocal_of(AxisVariable(label="1000/T", reciprocal_set=0.0)) == 0
    assert abs(from_reciprocal(3.0, 1000, "initial_temperature_C") - (1000 / 3 - 273.15)) < 1e-9
    assert abs(from_reciprocal(4.0, 1000, "temperature_K") - 250.0) < 1e-9

    def figure(**panel):
        return DigitizedFigure(figure_id="Fig. 1", number=1, page=1, caption="c", render_scale=3.0, page_image="",
                               panels=[DigitizedPanel(**panel)], series=[])
    # a box plot: the median the value, the quartiles and whiskers beside it
    fig = figure(x=AxisVariable(label="Time (h)", column="duration_hr"),
                 y=AxisVariable(label="Yield (%)", new_column="gly_yield_pct"))
    _calibrated(fig)
    x, (lo, q1, med, q3, hi) = BOXES[0]
    fig.series = [DigitizedSeries(label="A", points=[DigitizedPoint(
        px=_px(x, med)[0], py=_px(x, med)[1], box=[_px(x, v)[1] for v in (hi, q3, q1, lo)])])]
    rows, problems, new_vars = _rows(fig)
    assert not problems and len(rows) == 1
    v = next(v for v in new_vars if v.proposed_column == "gly_yield_pct")
    assert abs(v.value - med) < 1e-6
    assert {k: round(val, 6) for k, val in v.derived.items()} == {"_whisker_high": hi, "_q3": q3, "_q1": q1,
                                                                  "_whisker_low": lo}
    # x error bars beside the x value
    x, y, e = XERR[0]
    fig.series = [DigitizedSeries(label="A", points=[DigitizedPoint(
        px=_px(x, y)[0], py=_px(x, y)[1], err_left_px=_px(x - e, y)[0], err_right_px=_px(x + e, y)[0])])]
    rows, problems, _ = _rows(fig)
    extra = rows[0].extra
    assert abs(rows[0].duration_hr - x) < 1e-6
    assert abs(extra["duration_hr_err_plus"] - e) < 1e-6 and abs(extra["duration_hr_err_minus"] + e) < 1e-6
    # a stacked bar's upper segment: its own size
    x, low, high = STACKS[1]
    fig.series = [DigitizedSeries(label="lower", points=[DigitizedPoint(px=_px(x, low)[0], py=_px(x, low)[1])]),
                  DigitizedSeries(label="upper", stacked=True,
                                  points=[DigitizedPoint(px=_px(x, low + high)[0], py=_px(x, low + high)[1])])]
    rows, problems, new_vars = _rows(fig)
    got = sorted(round(v.value, 6) for v in new_vars if v.proposed_column == "gly_yield_pct")
    assert got == sorted([low, high]), got
    # sideways bars: the value along the bottom, the category down the side; stacked to the right; their error
    # bars horizontal
    fig = figure(x=AxisVariable(label="surface", column="solid_material_name", categorical=True),
                 y=AxisVariable(label="Rate", new_column="rate_per_hr"))
    _calibrated(fig, sideways=True)
    y, length = SIDEWAYS[1]
    fig.series = [DigitizedSeries(label="quartz", points=[DigitizedPoint(
                      px=_px(length, y)[0], py=_px(length, y)[1], err_right_px=_px(length + 0.5, y)[0])]),
                  DigitizedSeries(label="quartz, second step", stacked=True, points=[DigitizedPoint(
                      px=_px(length + 2, y)[0], py=_px(length + 2, y)[1])])]
    rows, problems, new_vars = _rows(fig)
    values = sorted((round(v.value, 6), round(v.err_plus, 6)) for v in new_vars if v.proposed_column == "rate_per_hr")
    assert values == [(2.0, 0.0), (length, 0.5)], values
    # an Arrhenius plot: 1000/T on x goes back to °C; ln k on y stays as plotted in its own column
    fig = figure(x=AxisVariable(label="1000/T (K-1)", column="initial_temperature_C"),
                 y=AxisVariable(label="rate", new_column="rate_per_hr", log_values_set=True, log_base_set="ln"))
    _calibrated(fig)
    fig.series = [DigitizedSeries(label="A", points=[DigitizedPoint(px=_px(3.0, 40)[0], py=_px(3.0, 40)[1])])]
    rows, problems, new_vars = _rows(fig)
    assert not problems
    temperature = getattr(rows[0], "initial_temperature_C", None) or rows[0].extra.get("initial_temperature_C")
    assert abs(temperature - round(1000 / 3 - 273.15, 2)) < 0.01, temperature
    assert {(v.proposed_column, round(v.value, 6)) for v in new_vars} == {("rate_ln_per_hr", 40.0)}


def test_plain_files_carry_the_extras():
    """The plot digitizer's files (no dataset): x error bars and box plots get columns of their own."""
    from parameter_extractor.digitizing.plot_export import tables
    from parameter_extractor.schemas.figures import (AxisVariable, DigitizedFigure, DigitizedPanel, DigitizedPoint,
                                                     DigitizedSeries)
    fig = DigitizedFigure(figure_id="Fig. 1", number=1, page=1, caption="c", render_scale=3.0, page_image="",
                          panels=[DigitizedPanel(x=AxisVariable(label="t", column=None),
                                                 y=AxisVariable(label="Y", column=None))], series=[])
    _calibrated(fig)
    x, (lo, q1, med, q3, hi) = BOXES[0]
    fig.series = [DigitizedSeries(label="A", points=[
        DigitizedPoint(px=_px(x, med)[0], py=_px(x, med)[1], box=[_px(x, v)[1] for v in (hi, q3, q1, lo)],
                       err_right_px=_px(x + 0.5, med)[0])])]
    (_name, header, rows), = tables(fig)
    assert header == ["series", "t", "Y", "t error +", "t error -", "Y whisker high", "Y box top (q3)",
                      "Y box bottom (q1)", "Y whisker low"], header
    assert rows == [["A", "2", "30", "0.5", "", "55", "40", "20", "10"]], rows


def test_calibration_checked_against_a_third_tick():
    from parameter_extractor.digitizing.calibration import tick_check
    from parameter_extractor.schemas.figures import AxisCalibration, CalibrationPoint
    cal = AxisCalibration(p1=CalibrationPoint(px=100, py=500, value=0), p2=CalibrationPoint(px=500, py=500, value=10))
    numbers = [(100, 530, 0), (180, 530, 2), (260, 530, 4), (340, 530, 6), (420, 530, 8), (500, 530, 10),
               (60, 300, 50)]                                    # the last: the other axis's number
    agreeing, compared, worst = tick_check(cal, numbers)
    assert (agreeing, compared, worst) == (4, 4, None)
    cal.p2.value = 12                                            # a mistyped marker value
    agreeing, compared, worst = tick_check(cal, numbers)
    assert agreeing < compared and worst[0] == 10 and abs(worst[1] - 12) < 1e-9     # the farthest off
    assert tick_check(AxisCalibration(), numbers) is None


def test_the_digitizer_window():
    from PySide6.QtCore import QPointF, QSettings, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    from parameter_extractor.digitizing.auto_figure import figure_for
    from parameter_extractor.digitizing.calibration import read_values
    from parameter_extractor.gui.digitizer import TRANSFORMS, DigitizerWidget
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory() as tmp:
        figs = _figures(tmp)
        # box plots: one click on a drawn box reads it whole
        fig = figure_for(figs["1"])
        w = DigitizerWidget(fig, [])
        w.resize(1300, 800)
        w.show()
        _pump(app)
        _calibrated(w.fig)
        w._refresh_calibration()
        w.add_series("A")
        w.set_mode("box")
        x, (lo, q1, med, q3, hi) = BOXES[1]
        assert w.add_box_click(*_px(x, med - 5))
        p = w.series.points[-1]
        assert abs(read_values(w.panel, p.px, p.py)[1] - med) < 1e-6
        assert [round(read_values(w.panel, p.px, e)[1], 6) for e in p.box] == [hi, q3, q1, lo]
        assert "[" in w.points_table.item(0, 1).text()
        # in a picture: five clicks, in any order
        w._image._vectors = []
        for v in (q1, hi, med, lo, q3):
            w.add_box_click(_px(x, v)[0] + 0.5, _px(x, v)[1])
        p = w.series.points[-1]
        assert len(w.series.points) == 2 and abs(read_values(w.panel, p.px, p.py)[1] - med) < 1e-6
        assert [round(read_values(w.panel, p.px, e)[1], 6) for e in p.box] == [hi, q3, q1, lo]
        assert w.clear_box_near(p.px, p.py) and w.series.points[-1].box is None
        w.undo()
        assert w.series.points[-1].box is not None
        # error bars: beside a point the x ends, above / below it the y ends; drag moves them along
        w.add_series("B")
        w.set_mode("points")
        px, py = _px(5, 50)
        w.add_point(px, py)
        w.set_mode("errors")
        w.set_error_end(px + 30, py + 1)
        w.set_error_end(px - 20, py - 1)
        w.set_error_end(px + 1, py - 25)
        p = w.series.points[-1]
        assert (p.err_right_px, p.err_left_px, p.err_hi_py) == (px + 30, px - 20, py - 25), p
        assert "(+" in w.points_table.item(0, 0).text()
        w._on_point_moved(w.series_idx, 0, QPointF(px + 10, py))
        assert w.series.points[0].err_right_px == px + 40
        w.undo()
        assert w.series.points[0].err_hi_py is None
        assert w.clear_error_bar_near(px, py) and w.series.points[0].err_left_px is None
        # stacked series, sideways bars, transforms
        w.stacked_box.setChecked(True)
        assert w.series.stacked
        w.cal_edits[("x", "sideways")].setChecked(True)
        assert w.panel.horizontal_bars and w.panel.x.categorical
        w.cal_edits[("x", "sideways")].setChecked(False)
        w.cal_edits[("x", "categories")].setChecked(False)
        combo = w.log_value_boxes["x"]
        combo.setCurrentIndex([t[2] for t in TRANSFORMS].index(1000.0))
        assert w.panel.x.reciprocal_set == 1000.0 and w.panel.x.log_values_set is False
        combo.setCurrentIndex([t[1] for t in TRANSFORMS].index("ln"))
        assert w.panel.x.log_base_set == "ln" and w.panel.x.log_values_set and w.panel.x.reciprocal_set == 0
        combo.setCurrentIndex(0)
        w.panel.y.label = "1000/T (K-1)"                          # a title read as a reciprocal
        w._refresh_calibration()
        assert TRANSFORMS[w.log_value_boxes["y"].currentIndex()][2] == 1000.0
        # the third-tick check: the figure's printed numbers, and one placed by hand
        assert w.fig.tick_numbers
        assert any(l.startswith("✓ X") for l in w.tick_report()), w.tick_report()
        w.panel.x_cal.p2.value = 12.0
        assert any(l.startswith("⚠ X") for l in w.tick_report()), w.tick_report()
        w.panel.x_cal.p2.value = 10.0
        w.set_mode("check_y")
        w._on_canvas_click(*_px(0, 60), Qt.MouseButton.LeftButton)
        assert w.panel.y_cal.check is not None and w.canvas.mode == "y"
        w.cal_edits[("y", "check")][1].setText("60")
        w._on_check_value("y")
        assert any(l.startswith("✓ Y check") for l in w.tick_report())
        w.cal_edits[("y", "check")][1].setText("70")
        w._on_check_value("y")
        assert any(l.startswith("⚠ Y check") for l in w.tick_report())
        # the magnifier follows the cursor while placing, and is remembered
        w.magnifier_box.setChecked(True)
        assert QSettings().value("digitizer/magnifier", False, type=bool)
        w.set_mode("points")
        view = w.canvas.mapFromScene(QPointF(*_px(5, 50)))
        move = QMouseEvent(QMouseEvent.Type.MouseMove, QPointF(view), QPointF(view), Qt.MouseButton.NoButton,
                           Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
        w.canvas.mouseMoveEvent(move)
        _pump(app)
        assert w.canvas.loupe.isVisible()
        r = w.canvas.loupe.source_rect()
        assert abs(r.center().x() - _px(5, 50)[0]) < 1 and r.width() < w.canvas.mapToScene(
            w.canvas.viewport().rect()).boundingRect().width() / 3
        w.canvas.loupe.grab()                                     # it paints
        w.set_mode("pan")
        w.canvas.mouseMoveEvent(move)
        assert not w.canvas.loupe.isVisible()
        w.magnifier_box.setChecked(False)
        w.close()
        w2 = DigitizerWidget(figure_for(figs["2"]), [])
        assert not w2.magnifier_box.isChecked()
        w2.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
