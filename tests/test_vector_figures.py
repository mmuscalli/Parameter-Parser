"""Vector figures: a plot the PDF draws as paths is read from its drawing (digitizing/vectors.py) -- markers' exact
centres (crosses too), bars, error bars, tick marks for calibration, curves -- in automatic reading and in the
digitizer (snapping clicks, 'Like an example', the Curve tool). An invented PDF written here gives the exact values;
two real papers cover how journals save plots (dashes drawn as filled pieces, lines saved as thin outlines)."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PAPERS = Path(__file__).resolve().parents[2] / "Paper Files" / "Accuracy Test 2026-11"

# the invented plot: x 0..10 over 100..400 pt, y 0..100 over 400..600 pt (PDF coordinates, y up)
X0, Y0, SX, SY = 100.0, 400.0, 30.0, 2.0
CIRCLES = [(1, 20), (3, 45), (5, 61), (7, 72)]          # filled black, error bars of +-5
SQUARES = [(2, 30), (4, 50), (6, 66)]                   # open red
PLUSES = [(8, 80), (9, 85)]                             # blue strokes
LINE = [(0, 10), (2, 35), (4, 55), (6, 68), (8, 79), (10, 88)]
BARS = [(2, 40), (5, 70), (8, 25)]                      # page 2: centre x, height
SCALE = 3.0                                             # figure_finder.RENDER_SCALE
PAGE_H = 792.0


def _pt(x, y):
    return X0 + SX * x, Y0 + SY * y


def _px(x, y):
    """Page-image pixels of a data point."""
    px, py = _pt(x, y)
    return px * SCALE, (PAGE_H - py) * SCALE


def _text(x, y, s, size=8):
    return f"BT /F1 {size} Tf {x:.2f} {y:.2f} Td ({s}) Tj ET\n"


def _axes(x_ticks=range(0, 11, 2)) -> str:
    out = "0 G 0.8 w 100 400 m 400 400 l 400 600 l 100 600 l h S\n"
    for v in x_ticks:
        x, _ = _pt(v, 0)
        out += f"{x:.2f} 400 m {x:.2f} 395 l S\n" + _text(x - 2.2 * len(str(v)), 385, v)
    for v in range(0, 101, 20):
        _, y = _pt(0, v)
        out += f"100 {y:.2f} m 95 {y:.2f} l S\n" + _text(92 - 4.45 * len(str(v)), y - 2.8, v)
    return out


def _page_one() -> str:
    k = 0.5523 * 3
    out = _axes()
    for x, y in CIRCLES:
        cx, cy = _pt(x, y)
        out += (f"0 g {cx + 3:.2f} {cy:.2f} m {cx + 3:.2f} {cy + k:.2f} {cx + k:.2f} {cy + 3:.2f} {cx:.2f} {cy + 3:.2f} c "
                f"{cx - k:.2f} {cy + 3:.2f} {cx - 3:.2f} {cy + k:.2f} {cx - 3:.2f} {cy:.2f} c "
                f"{cx - 3:.2f} {cy - k:.2f} {cx - k:.2f} {cy - 3:.2f} {cx:.2f} {cy - 3:.2f} c "
                f"{cx + k:.2f} {cy - 3:.2f} {cx + 3:.2f} {cy - k:.2f} {cx + 3:.2f} {cy:.2f} c f\n")
        lo, hi = cy - 5 * SY, cy + 5 * SY
        out += (f"0 G 0.5 w {cx:.2f} {lo:.2f} m {cx:.2f} {hi:.2f} l S "
                f"{cx - 2:.2f} {lo:.2f} m {cx + 2:.2f} {lo:.2f} l S {cx - 2:.2f} {hi:.2f} m {cx + 2:.2f} {hi:.2f} l S\n")
    for x, y in SQUARES:
        cx, cy = _pt(x, y)
        out += f"1 0 0 RG 0.7 w {cx - 3:.2f} {cy - 3:.2f} 6 6 re S\n"
    for x, y in PLUSES:
        cx, cy = _pt(x, y)
        out += f"0 0 1 RG 0.7 w {cx - 3:.2f} {cy:.2f} m {cx + 3:.2f} {cy:.2f} l {cx:.2f} {cy - 3:.2f} m {cx:.2f} {cy + 3:.2f} l S\n"
    out += "0 0.5 0 RG 1 w " + " ".join(f"{_pt(x, y)[0]:.2f} {_pt(x, y)[1]:.2f} {'m' if i == 0 else 'l'}"
                                         for i, (x, y) in enumerate(LINE)) + " S\n"
    out += "0 G " + _text(200, 360, "Fig. 1. Yield of the product against time in three experiments.", 9)
    return out


def _page_two() -> str:
    out = _axes()
    for x, h in BARS:
        cx, _ = _pt(x, 0)
        out += f"0.2 0.4 0.8 rg {cx - 15:.2f} 400 30 {h * SY:.2f} re f\n"
    out += "0 g " + _text(200, 360, "Fig. 2. Yields on three minerals after one week.", 9)
    return out


def write_pdf(path: Path) -> Path:
    """A two-page PDF with a vector scatter plot (with a line) and a bar chart, written by hand."""
    contents = [_page_one().encode(), _page_two().encode()]
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>"]
    for i in range(2):
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {6 + i} 0 R "
                    f"/Resources << /Font << /F1 5 0 R >> >> >>")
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


def _close(a, b, tol=0.05):
    return abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol


def test_shapes_kept_with_the_figure_and_read_exactly():
    from parameter_extractor.digitizing import vectors
    from parameter_extractor.digitizing.auto_detect import group_by_appearance, shape_of
    with tempfile.TemporaryDirectory() as tmp:
        figs = _figures(tmp)
        assert set(figs) == {"1", "2"}
        one = figs["1"]
        assert one.vector_file.endswith("fig-1.vectors.json.gz") and Path(one.vector_file).is_file()
        shapes = vectors.load(one.vector_file)
        frame = (*_px(0, 100)[:1], _px(0, 100)[1], _px(10, 0)[0], _px(10, 0)[1])     # left, top, right, bottom
        found = vectors.markers(shapes, frame)
        by_shape = {}
        for g in group_by_appearance(found):
            by_shape[(shape_of(g[0]), g[0].filled > 0.85)] = sorted((f.x, f.y) for f in g)
        expect = {("circle", True): CIRCLES, ("square", False): SQUARES, ("plus", False): PLUSES}
        assert set(by_shape) == set(expect), by_shape.keys()
        for key, pts in expect.items():
            assert all(_close(a, _px(*b)) for a, b in zip(by_shape[key], sorted(pts))), (key, by_shape[key])
        # error bars: the circles' +-5, nothing on the others
        bars = vectors.error_bars(shapes, frame, found)
        circles = [i for i, f in enumerate(found) if shape_of(f) == "circle"]
        assert sorted(bars) == sorted(circles)
        for i in circles:
            hi, lo = bars[i]
            assert abs((lo - hi) - 10 * SY * SCALE) < 0.1
        # tick marks on both axes, exactly where they are drawn
        assert [round(t, 1) for t in vectors.ticks(shapes, frame, "bottom")] == \
               [round(_px(v, 0)[0], 1) for v in range(0, 11, 2)]
        assert len(vectors.ticks(shapes, frame, "left")) == 6
        # the line: its own vertices, and read anywhere along it
        curve = vectors.curve_at(shapes, *_px(3, 45), reach=8, box=frame)
        assert curve is not None and curve.source == "drawing"
        assert all(_close(a, _px(*b)) for a, b in zip(vectors.vertices(curve), LINE))
        (x, y), = vectors.sample_at(curve, [_px(3, 0)[0]])
        assert _close((x, y), _px(3, 45))                 # halfway between (2, 35) and (4, 55)
        # a bar chart: each bar's top, standing on the axis
        two = vectors.load(figs["2"].vector_file)
        found, used = vectors.detect(two, frame)
        assert used == "bars" and len(found) == 3
        assert all(_close((f.x, f.y), _px(x, h)) for f, (x, h) in zip(sorted(found, key=lambda f: f.x), BARS))


def test_automatic_reading_takes_the_drawing():
    from parameter_extractor.digitizing.auto_figure import FigureImage, apply_plan, calibrate_panel, figure_for, \
        find_points
    from parameter_extractor.digitizing.calibration import read_values
    from parameter_extractor.schemas.figures import AxisVariable, FigurePlan, PlannedPanel, PlannedSeries
    with tempfile.TemporaryDirectory() as tmp:
        fig = figure_for(_figures(tmp)["1"])
        plan = FigurePlan(figure_id="Fig. 1", is_data_plot=True, plot_kind="scatter", duplicates_tabulated_data=False, panels=[PlannedPanel(
            name="main", x=AxisVariable(label="t/h", column=None, tick_labels=[0, 2, 4, 6, 8, 10]),
            y=AxisVariable(label="yield / %", column=None, tick_labels=[0, 20, 40, 60, 80, 100]),
            series=[PlannedSeries(label="A", marker="filled black circles"),
                    PlannedSeries(label="B", marker="open red squares"),
                    PlannedSeries(label="C", marker="blue plus signs")])])
        assert apply_plan(fig, plan)
        image = FigureImage(fig)
        assert image.vectors
        msg, ok = calibrate_panel(fig, image, 0)
        assert ok == {"x": True, "y": True}, msg
        result = find_points(fig, image, [0])
        assert "from the PDF's drawing" in result.message, result.message
        values = {s.label.split(" [")[0]: [read_values(fig.panels[0], p.px, p.py) for p in s.points] for s in fig.series}
        for label, pts in (("A", CIRCLES), ("B", SQUARES), ("C", PLUSES)):
            got = sorted(values[label])
            assert len(got) == len(pts), (label, got)
            assert all(abs(g[0] - x) < 1e-6 and abs(g[1] - y) < 1e-6 for g, (x, y) in zip(got, pts)), (label, got)
        # the circles' error bars, read off the axis: +-5 exactly
        a = next(s for s in fig.series if s.label.startswith("A"))
        for p in a.points:
            top = read_values(fig.panels[0], p.px, p.err_hi_py)[1]
            y = read_values(fig.panels[0], p.px, p.py)[1]
            assert abs(top - y - 5) < 1e-6


def test_crosses_are_findable_only_with_the_drawing():
    from parameter_extractor.digitizing.auto_figure import _unfindable_series
    from parameter_extractor.schemas.figures import AxisVariable, FigurePlan, PlannedPanel, PlannedSeries
    plan = FigurePlan(figure_id="Fig. 1", is_data_plot=True, plot_kind="line", duplicates_tabulated_data=False, panels=[PlannedPanel(
        name="main", x=AxisVariable(label="x", column=None), y=AxisVariable(label="y", column=None),
        series=[PlannedSeries(label="a", marker="open circles"), PlannedSeries(label="b", marker="crosses"),
                PlannedSeries(label="c", marker="dashed line")])])
    assert [s.label for s in _unfindable_series(plan)] == ["b", "c"]
    assert [s.label for s in _unfindable_series(plan, drawn=True)] == ["c"]


def test_a_curve_fitted_through_the_points_is_not_a_series():
    """A scatter plot with its fit: the curve, drawn as a line alone beside series with markers, is not data of its
    own -- no series is made for it (one with no points left the figure unread), and the figure reads."""
    from parameter_extractor.digitizing.auto_figure import auto_digitize, figure_for, fit_lines
    from parameter_extractor.schemas.figures import AxisVariable, FigurePlan, PlannedPanel, PlannedSeries

    def plan(kind, *series, more_panels=()):
        return FigurePlan(figure_id="Fig. 1", is_data_plot=True, plot_kind=kind, duplicates_tabulated_data=False,
                          panels=[PlannedPanel(name="main", x=AxisVariable(label="x", column=None),
                                               y=AxisVariable(label="y", column=None),
                                               series=[PlannedSeries(label=l, marker=m, notes=n) for l, m, n in s])
                                  for s in (series, *more_panels)])

    def fits(p):
        return [s.label for s in fit_lines(p)]
    circles = ("data", "open circles", None)
    assert fits(plan("scatter_with_fit", circles, ("Dashed curve", "dashed line", None))) == ["Dashed curve"]
    assert fits(plan("scatter", circles, ("eq. 3", "thick grey line", "calculated"))) == ["eq. 3"]
    # named a fit / model: in any kind of plot, also with no style named
    assert fits(plan("line", circles, ("model", "solid line", None), ("b", "", "fitted curve"))) == ["model", "b"]
    # in a line plot a line alone may be data: only when it's named a fit
    assert fits(plan("line", circles, ("run 2", "dashed line", None))) == []
    # something drawn at the points as well (a shape the detector doesn't know): data
    assert fits(plan("scatter_with_fit", circles, ("curve 1", "solid line, points", None),
                     ("2N", "filled ellipses with fitted curve", "curve 2, fitted"))) == []
    # no series with markers in its coordinate system: the lines are the data
    assert fits(plan("scatter_with_fit", ("a", "dashed line", None), ("b", "solid line", None))) == []
    assert fits(plan("scatter_with_fit", circles, more_panels=[(("fit", "dashed line", None),)])) == []
    # read automatically: the figure's markers, the fitted curve named and left out
    with tempfile.TemporaryDirectory() as tmp:
        p = FigurePlan(figure_id="Fig. 1", is_data_plot=True, plot_kind="scatter_with_fit",
                       duplicates_tabulated_data=False, panels=[PlannedPanel(
                           name="main", x=AxisVariable(label="t/h", column=None, tick_labels=[0, 2, 4, 6, 8, 10]),
                           y=AxisVariable(label="yield / %", column=None, tick_labels=[0, 20, 40, 60, 80, 100]),
                           series=[PlannedSeries(label="A", marker="filled black circles"),
                                   PlannedSeries(label="Fit to A", marker="solid line"),
                                   PlannedSeries(label="B", marker="open red squares"),
                                   PlannedSeries(label="C", marker="blue plus signs")])])
        r = auto_digitize(figure_for(_figures(tmp)["1"]), p)
        assert r.easy, r.reasons
        assert [s.label.split(" [")[0] for s in r.figure.series] == ["A", "B", "C"]
        assert [len(s.points) for s in r.figure.series] == [len(CIRCLES), len(SQUARES), len(PLUSES)]
        assert "fitted through the points, not data: 'Fit to A'" in r.summary, r.summary
        # in the editor: no series for it, and the suggestions' note says what became of it
        from PySide6.QtWidgets import QApplication
        from parameter_extractor.gui.digitizer import DigitizerWidget
        app = QApplication.instance() or QApplication([])  # noqa: F841
        ed = DigitizerWidget(figure_for(_figures(tmp)["1"]), ["a_column"])
        ed.offer_plan(p)
        assert [s.label.split(" [")[0] for s in ed.fig.series] == ["A", "B", "C"]
        assert "Taken as a curve fitted through the points" in ed.suggestion_label.text()
        ed.deleteLater()


def _pump(app, seconds=0.2):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def test_the_digitizer_snaps_to_the_drawing_and_traces_lines():
    from PySide6.QtWidgets import QApplication
    from parameter_extractor.digitizing.auto_figure import figure_for
    from parameter_extractor.digitizing.calibration import read_values
    from parameter_extractor.gui.digitizer import DigitizerWidget
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory() as tmp:
        fig = figure_for(_figures(tmp)["1"])
        w = DigitizerWidget(fig, [])
        w.resize(1300, 800)
        w.show()
        _pump(app)
        # calibration clicks a little off the ticks land on them, and on the axis line
        for axis, (a, b) in (("x", ((0, 0), (10, 0))), ("y", ((0, 0), (0, 100)))):
            for v, (x, y) in enumerate((a, b)):
                px, py = _px(x, y)
                w.place_calibration(axis, px + 2.0, py - 1.5)
            cal = getattr(w.panel, f"{axis}_cal")
            assert _close((cal.p1.px, cal.p1.py), _px(*a)) and _close((cal.p2.px, cal.p2.py), _px(*b)), cal
            cal.p1.value, cal.p2.value = (0.0, 10.0) if axis == "x" else (0.0, 100.0)
        # a click near a marker goes to its centre
        w.add_series("A")
        px, py = _px(*CIRCLES[1])
        w.add_point(px + 3.0, py - 2.0)
        assert _close((w.series.points[-1].px, w.series.points[-1].py), (px, py))
        x, y = read_values(w.panel, w.series.points[-1].px, w.series.points[-1].py)
        assert abs(x - 3) < 1e-6 and abs(y - 45) < 1e-6
        # 'Like an example' takes the markers drawn the same way (the one placed is not added twice)
        assert w.find_points_like(px + 1, py) == len(CIRCLES) - 1
        # the Curve tool, at typed x values and at the line's vertices
        w.add_series("model")
        w.set_mode("curve")
        w.curve_how.setCurrentIndex(w.curve_how.findData("values"))
        w.curve_values.setText("1, 3, 5")
        assert w.trace_curve(*_px(5, 61.5)) == 3
        got = [read_values(w.panel, p.px, p.py) for p in w.series.points]
        assert [(round(a, 6), round(b, 6)) for a, b in got] == [(1, 22.5), (3, 45), (5, 61.5)]
        w.undo()
        assert not w.series.points
        w.curve_how.setCurrentIndex(w.curve_how.findData("vertices"))
        assert w.trace_curve(*_px(9, 83.5)) == len(LINE)
        w.curve_how.setCurrentIndex(w.curve_how.findData("series"))
        w.curve_series.setCurrentIndex(w.curve_series.findData(0))      # series A: its four circles' x
        w.undo()
        assert w.trace_curve(*_px(9, 83.5)) == 4
        w.close()


def test_a_line_followed_through_the_image():
    import numpy as np
    from parameter_extractor.digitizing import vectors
    rgb = np.full((200, 300, 3), 255, dtype=np.uint8)
    xs = np.arange(20, 280)
    ys = (100 + 60 * np.sin(xs / 40.0)).round().astype(int)
    for x, y in zip(xs, ys):
        if (x // 12) % 3 != 2:                          # dashed: every third piece of 12 px left out
            rgb[y - 1:y + 2, x] = (200, 30, 30)
    rgb[90:110, 150:152] = (0, 0, 0)                   # a black line across it
    curve = vectors.trace_image(rgb, (0, 0, 299, 199), 50.5, float(ys[30]))     # on a dash
    assert curve is not None and curve.source == "image"
    assert curve.pts[0][0] <= 22 and curve.pts[-1][0] >= 270      # its ends (the last 4 px are a gap)
    for x, y in vectors.sample_at(curve, [50, 150, 250]):
        assert abs(y - (100 + 60 * np.sin(x / 40.0))) <= 1.0


def test_journal_figures_dashes_and_outlines():
    """Naka2006 Fig. 5: a dashed fit drawn as filled dashes (not markers) beside 11 open circles. Kitadai2017 Fig. 2:
    species curves saved as thin filled outlines, read as lines."""
    from parameter_extractor.digitizing import vectors
    from parameter_extractor.digitizing.auto_figure import FigureImage, figure_for
    from parameter_extractor.ingestion.figure_finder import find_figures
    naka = next(PAPERS.rglob("Naka2006.pdf"), None) if PAPERS.is_dir() else None
    kitadai = next(PAPERS.rglob("Kitadai2017.pdf"), None) if PAPERS.is_dir() else None
    if naka is None or kitadai is None:
        print(f"SKIP: needs Naka2006.pdf and Kitadai2017.pdf in {PAPERS}"); return
    with tempfile.TemporaryDirectory() as tmp:
        fig = next(c for c in find_figures(str(naka), Path(tmp) / "n") if c.tag == "5")
        image = FigureImage(figure_for(fig))
        f = image.frames[0]
        found, used = vectors.detect(image.vectors, (f.left, f.top, f.right, f.bottom), "markers")
        assert used == "markers" and len(found) == 11 and all(m.filled < 0.85 for m in found)
        fig = next(c for c in find_figures(str(kitadai), Path(tmp) / "k") if c.tag == "2")
        lines = [c for c in vectors.curves(vectors.load(fig.vector_file)) if c.outline]
        assert len(lines) >= 20
        # each read as one line: a single crossing where it is drawn
        c = max(lines, key=lambda c: np.ptp(c.pts[:, 0]))
        mid = float(np.median(c.pts[:, 0]))
        assert len(vectors.crossings(c.pts, mid, c.outline)) >= 1


import numpy as np  # noqa: E402  (used by the last test)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
