"""More kinds of figure in the digitizer: colour as a third variable (a colour bar calibrated by its ends), ternary
diagrams (calibrated by their corners), peaks of chromatograms and stick mass spectra, series named from a legend,
a second y axis / broken axis / inset in one click, settings taken from another figure, the arrow keys and number keys,
check marks removed like points, and the reading resolution's note. An invented PDF written here gives exact values;
the chromatography module the peaks can go to is tested with the other topic modules."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import math
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_vector_figures import SY, _axes, _pt, _px, _pump, _text  # noqa: E402
from test_figure_extras import _calibrated, _rows  # noqa: E402

COLOURED = [(2, 30, 20.0), (5, 50, 50.0), (8, 70, 80.0)]      # x, y, value shown by colour (0..100)
CORNERS = [(250, 600), (100, 400), (400, 400)]                   # ternary corners A, B, C (PDF points)
MIXES = [(0.6, 0.3, 0.1), (0.2, 0.5, 0.3), (1 / 3, 1 / 3, 1 / 3)]
GAUSSIANS = [(2.0, 60.0, 0.15), (5.0, 30.0, 0.2), (7.5, 80.0, 0.1)]   # retention, height, width
STICKS = [(2.0, 20), (3.5, 100), (5.0, 45), (6.0, 10), (8.4, 60)]
GLY = [(2, 20), (4, 40), (6, 60)]
ALA = [(3, 70), (5, 55), (7, 35)]


def _colour(v):
    return v / 100, 0.0, 1 - v / 100


def _circle(cx, cy, r=3.0):
    k = 0.5523 * r
    return (f"{cx + r:.2f} {cy:.2f} m {cx + r:.2f} {cy + k:.2f} {cx + k:.2f} {cy + r:.2f} {cx:.2f} {cy + r:.2f} c "
            f"{cx - k:.2f} {cy + r:.2f} {cx - r:.2f} {cy + k:.2f} {cx - r:.2f} {cy:.2f} c "
            f"{cx - r:.2f} {cy - k:.2f} {cx - k:.2f} {cy - r:.2f} {cx:.2f} {cy - r:.2f} c "
            f"{cx + k:.2f} {cy - r:.2f} {cx + r:.2f} {cy - k:.2f} {cx + r:.2f} {cy:.2f} c f\n")


def _colour_page():
    out = _axes()
    for i in range(50):                                     # the colour bar: 0 at the bottom, 100 at the top
        r, g, b = _colour((i + 0.5) * 2)
        out += f"{r:.3f} {g:.3f} {b:.3f} rg 420 {400 + 4 * i} 12 4 re f\n"
    out += "0 g " + _text(436, 397, "0") + _text(436, 597, "100")
    for x, y, v in COLOURED:
        r, g, b = _colour(v)
        out += f"{r:.3f} {g:.3f} {b:.3f} rg " + _circle(*_pt(x, y), 4)
    return out + "0 g " + _text(200, 360, "Fig. 1. Planets coloured by their equilibrium temperature.", 9)


def _ternary_point(a, b, c):
    return (a * CORNERS[0][0] + b * CORNERS[1][0] + c * CORNERS[2][0],
            a * CORNERS[0][1] + b * CORNERS[1][1] + c * CORNERS[2][1])


def _ternary_page():
    (ax, ay), (bx, by), (cx, cy) = CORNERS
    out = f"0 G 0.8 w {ax} {ay} m {bx} {by} l {cx} {cy} l h S\n"
    out += "0 g " + _text(ax - 3, ay + 6, "SiO2") + _text(bx - 30, by - 4, "MgO") + _text(cx + 4, cy - 4, "FeO")
    for mix in MIXES:
        out += "0 g " + _circle(*_ternary_point(*mix))
    return out + _text(200, 360, "Fig. 2. Compositions of the glasses.", 9)


def _chromatogram_y(x):
    return 5 + sum(h * math.exp(-(x - x0) ** 2 / (2 * w * w)) for x0, h, w in GAUSSIANS) \
        + 0.6 * math.sin(37 * x) * math.sin(11 * x)


def _chromatogram_page():
    out = _axes()
    pts = [_pt(i * 0.02, _chromatogram_y(i * 0.02)) for i in range(501)]
    out += "0 0 0.8 RG 0.8 w " + " ".join(f"{x:.2f} {y:.2f} {'m' if i == 0 else 'l'}"
                                          for i, (x, y) in enumerate(pts)) + " S\n"
    return out + "0 g " + _text(200, 360, "Fig. 3. HPLC chromatogram of the products after 24 h.", 9)


def _sticks_page():
    out = _axes()
    for x, h in STICKS:
        px, _ = _pt(x, 0)
        out += f"0 G 1 w {px:.2f} 400 m {px:.2f} {400 + h * SY:.2f} l S\n"
    tx, ty = _pt(3.5, 100)
    out += "0 g " + _text(tx - 6, ty + 4, "147")
    return out + _text(200, 360, "Fig. 4. Mass spectrum of the product.", 9)


def _legend_page():
    out = _axes()
    for x, y in GLY:
        out += "0 g " + _circle(*_pt(x, y))
    for x, y in ALA:
        px, py = _pt(x, y)
        out += f"1 0 0 RG 0.7 w {px - 3:.2f} {py - 3:.2f} 6 6 re S\n"
    out += "0 g " + _circle(120, 585) + _text(130, 582, "Glycine")
    out += "1 0 0 RG 0.7 w 117 567 6 6 re S\n0 g " + _text(130, 567, "Alanine")
    return out + _text(200, 360, "Fig. 5. Yields of two amino acids.", 9)


PAGES = (_colour_page, _ternary_page, _chromatogram_page, _sticks_page, _legend_page)


def write_pdf(path: Path) -> Path:
    contents = [p().encode() for p in PAGES]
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


def _ppx(x, y):
    """Page-image pixels of a point given in PDF points."""
    return x * 3.0, (792.0 - y) * 3.0


def _window(app, candidate, columns=()):
    from parameter_extractor.digitizing.auto_figure import figure_for
    from parameter_extractor.gui.digitizer import DigitizerWidget
    w = DigitizerWidget(figure_for(candidate), list(columns))
    w.resize(1300, 850)
    w.show()
    _pump(app)
    return w


def test_peaks_of_a_chromatogram_and_a_stick_spectrum():
    from parameter_extractor.digitizing import peaks
    from parameter_extractor.digitizing.auto_figure import FigureImage, figure_for
    with tempfile.TemporaryDirectory() as tmp:
        figs = _figures(tmp)
        image = FigureImage(figure_for(figs["3"]))
        f = image.frames[0]
        box = (f.left + 3, f.top + 3, f.right - 2, f.bottom - 3)
        colour = peaks.trace_colour(image.rgb, *_px(5.0, _chromatogram_y(5.0)))
        assert colour is not None and colour[2] > 150, colour
        found = peaks.peaks_in(image.rgb, box, colour, 0.05, 6)
        assert len(found) == 3, [(p.px, p.py) for p in found]
        for pk, (x0, h, w) in zip(found, GAUSSIANS):
            ex, ey = _px(x0, _chromatogram_y(x0))
            assert abs(pk.px - ex) <= 2.5 and abs(pk.py - ey) <= 3, (pk.px, ex, pk.py, ey)
        # areas follow height x width (Gaussians): 60*0.15 : 30*0.2 : 80*0.1 = 9 : 6 : 8
        a = [pk.area_px for pk in found]
        assert abs(a[0] / a[2] - 9 / 8) < 0.15 and abs(a[1] / a[2] - 6 / 8) < 0.15, a
        # a stick spectrum: every stick, its label left out
        fig = figure_for(figs["4"])
        image = FigureImage(fig)
        f = image.frames[0]
        box = (f.left + 3, f.top + 3, f.right - 2, f.bottom - 3)
        found = peaks.peaks_in(image.rgb, box, (0, 0, 0), 0.05, 6, exclude=fig.text_boxes)
        assert [round((pk.px / 3 - 100) / 30, 1) for pk in found] == [x for x, _ in STICKS], found
        tall = max(found, key=lambda p: -p.py)
        assert abs(tall.py - _px(3.5, 100)[1]) <= 2


def test_the_new_figure_kinds_in_the_window():
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication
    from parameter_extractor.digitizing.calibration import read_values, ternary_values
    from parameter_extractor.digitizing.plot_export import tables
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory() as tmp:
        figs = _figures(tmp)

        # colour as a third variable: the bar's two ends, then each point's colour reads as a value
        w = _window(app, figs["1"])
        _calibrated(w.fig)
        w._refresh_calibration()
        w.set_mode("z")
        w._on_canvas_click(*_ppx(426, 400.5), Qt.MouseButton.LeftButton)
        w._on_canvas_click(*_ppx(426, 599.5), Qt.MouseButton.LeftButton)
        w.z_edits[1][1].setText("0")
        w._on_z_value(1)
        w.z_edits[2][1].setText("100")
        w._on_z_value(2)
        assert w.panel.z_cal.complete() and w.colour_expander.isChecked()
        w.var_widgets["z"][0].setCurrentText("equilibrium_temperature_K")
        w.add_series("planets")
        w.set_mode("points")
        for x, y, _v in COLOURED:
            w.add_point(*_px(x, y))
        assert w.points_table.horizontalHeaderItem(2).text() == "colour value"
        got = [float(w.points_table.item(i, 2).text()) for i in range(3)]
        assert all(abs(g - v) <= 3 for g, (_x, _y, v) in zip(got, COLOURED)), got
        w.fig.panels[0].y.new_column = "planet_radius"
        rows, problems, new_vars = _rows(w.fig)
        zs = sorted(v.value for v in new_vars if v.proposed_column == "equilibrium_temperature_K")
        assert len(zs) == 3 and all(abs(a - b) <= 3 for a, b in zip(zs, [20, 50, 80])), zs
        (_n, header, trows), = tables(w.fig)
        assert header[-1] == "equilibrium_temperature_K" and abs(float(trows[1][-1]) - 50) <= 3
        w.close()

        # a ternary diagram: three corners, then each point's three components
        w = _window(app, figs["2"])
        w.kind_combo.setCurrentIndex(1)
        assert w.canvas.mode == "corner_0" and w.axis_boxes["c"].isVisibleTo(w)
        assert not w._axis_rows["x"]["markers"][1].isVisibleTo(w) and w._axis_rows["x"]["corner"][1].isVisibleTo(w)
        for x, y in CORNERS:
            px, py = _ppx(x, y)
            w._on_canvas_click(px + 2, py - 1, Qt.MouseButton.LeftButton)     # snaps onto the drawn vertex
        assert w.canvas.mode == "points"
        assert all(abs(c.px - _ppx(*xy)[0]) < 0.2 and abs(c.py - _ppx(*xy)[1]) < 0.2
                   for c, xy in zip(w.panel.corners, CORNERS))
        w.add_series("glasses")
        for mix in MIXES:
            w.add_point(*_ppx(*_ternary_point(*mix)))
        for p, mix in zip(w.series.points, MIXES):
            abc = ternary_values(w.panel, p.px, p.py)
            assert all(abs(a - 100 * m) < 0.5 for a, m in zip(abc, mix)), (abc, mix)
        assert w.points_table.horizontalHeaderItem(2).text() == "C"
        w.var_widgets["x"][0].setCurrentText("SiO2_wt_pct")
        w.var_widgets["y"][0].setCurrentText("MgO_wt_pct")
        w.var_widgets["c"][0].setCurrentText("FeO_wt_pct")
        rows, problems, new_vars = _rows(w.fig)
        assert not problems and len(rows) == 3, problems
        got = {(v.proposed_column, round(v.value)) for v in new_vars}
        assert {("SiO2_wt_pct", 60), ("MgO_wt_pct", 30), ("FeO_wt_pct", 10)} <= got, got
        w.close()

        # peaks: one click on the trace; their area shares to a column
        w = _window(app, figs["3"], ["peak_area_pct"])
        _calibrated(w.fig)
        w._refresh_calibration()
        w.add_series("products")
        w.set_mode("peaks")
        w._on_canvas_click(*_px(7.5, _chromatogram_y(7.5) - 20), Qt.MouseButton.LeftButton)   # off the line
        assert not w.series.points
        w._on_canvas_click(*_px(5.0, _chromatogram_y(5.0)), Qt.MouseButton.LeftButton)
        # shown first, changed live by the settings' sliders, kept with Add
        assert not w.series.points and w.preview["kind"] == "peaks" and len(w.preview["found"]) == 3
        assert w.preview_bar.isVisible() and "3 peak(s)" in w.preview_label.text()
        w.peak_share.setValue(60.0)
        for _ in range(30):
            _pump(app, 0.02)
            if len(w.preview["found"]) < 3:
                break
        assert 0 < len(w.preview["found"]) < 3, len(w.preview["found"])
        w.peak_share.setValue(5.0)
        _pump(app, 0.4)
        assert len(w.preview["found"]) == 3
        assert w.accept_preview() == 3 and w.preview is None and not w.preview_bar.isVisible()
        xs = [read_values(w.panel, p.px, p.py)[0] for p in w.series.points]
        assert len(xs) == 3 and all(abs(a - b[0]) < 0.08 for a, b in zip(xs, GAUSSIANS)), xs
        assert w.points_table.horizontalHeaderItem(2).text() == "area (%)"
        w.area_column_combo.setCurrentText("peak_area_pct")
        w.fig.panels[0].x.column, w.fig.panels[0].y.new_column = "retention_time_min", "peak_height"
        rows, problems, new_vars = _rows(w.fig)
        # written directly when the pack links the module that has the column, else offered for review
        shares = ([float(r.extra["peak_area_pct"]) for r in rows if r.extra.get("peak_area_pct") not in (None, "")]
                  or [v.value for v in new_vars if v.proposed_column == "peak_area_pct"])
        assert abs(sum(shares) - 100) < 0.1 and abs(shares[0] - 100 * 9 / 23) < 4, shares
        w.undo()
        assert not w.series.points
        w.close()

        # a legend entry: a series named from it, with the markers drawn like its symbol (not the symbol)
        w = _window(app, figs["5"])
        _calibrated(w.fig)
        w._refresh_calibration()
        w.set_mode("legend")
        w._on_canvas_click(*_ppx(140, 584), Qt.MouseButton.LeftButton)          # on the word 'Glycine'
        assert w.series.label == "Glycine" and len(w.preview["found"]) == 3, (w.series.label, w.preview)
        w.accept_preview()
        assert len(w.series.points) == 3
        got = sorted((round(read_values(w.panel, p.px, p.py)[0], 3), round(read_values(w.panel, p.px, p.py)[1], 3))
                     for p in w.series.points)
        assert got == sorted(GLY), got
        w._on_canvas_click(*_ppx(120, 570), Qt.MouseButton.LeftButton)          # on the square symbol
        assert w.series.label == "Alanine" and len(w.preview["found"]) == 3
        w.canvas.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
        assert w.preview is None and len(w.series.points) == 3

        # number keys pick a series; arrow keys move the current point
        w.canvas.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_1, Qt.KeyboardModifier.NoModifier))
        assert w.series_idx == 0
        w.set_mode("points")
        w.add_point(*_px(9, 90))
        before = w.series.points[-1]
        w.canvas.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier))
        w.canvas.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Up, Qt.KeyboardModifier.ShiftModifier))
        after = w.series.points[-1]
        assert (round(after.px - before.px, 6), round(after.py - before.py, 6)) == (1.0, -5.0)
        w.undo()
        assert round(w.series.points[-1].py - before.py, 6) == 0

        # check marks: removed by right-click, the Delete tool or their ×; Ctrl+Z puts them back
        w.set_mode("check_y")
        w._on_canvas_click(*_px(0, 60), Qt.MouseButton.LeftButton)
        assert w.panel.y_cal.check is not None
        w.set_mode("points")
        w._on_canvas_click(*_px(0, 60), Qt.MouseButton.RightButton)
        assert w.panel.y_cal.check is None
        w.undo()
        assert w.panel.y_cal.check is not None
        w.set_mode("delete")
        w._on_canvas_click(*_px(0, 60), Qt.MouseButton.LeftButton)
        assert w.panel.y_cal.check is None
        w.undo()
        w.cal_edits[("y", "check_clear")].click()
        assert w.panel.y_cal.check is None

        # a second y axis, a broken axis, an inset: one click each
        w.var_widgets["x"][0].setCurrentText("duration_hr")
        right = w.add_panel_like("right")
        assert right.x_cal.p1 is not None and right.x.column == "duration_hr" and right.y_cal.p1 is None
        assert w.canvas.mode == "y" and len(w.fig.panels) == 2
        broken = w.add_panel_like("broken_y")
        assert broken.x_cal.p2 is not None and broken.y.label == right.y.label and "upper part" in broken.name
        inset = w.add_panel_like("inset")
        assert inset.x.column == "duration_hr" and inset.x_cal.p1 is None and w.canvas.mode == "x"
        assert w.mode_buttons["peaks"].isVisible() and w.mode_buttons["legend"].isVisible()
        w.close()


def test_a_legend_in_a_caption_read_from_its_text():
    """Figures found before captions' characters were kept: the legend from the caption's text -- symbols and words."""
    from parameter_extractor.digitizing.caption_legend import from_text, shared_symbols
    got = from_text("Fig. 1 Yields of glycine (filled circles) and alanine (open squares) vs time. Red triangles: DKP; "
                    "● = Gly2, ○ = Gly3.")
    assert set(got) == {("filled circle", "Gly2"), ("open circle", "Gly3"), ("red triangles", "DKP"),
                        ("filled circles", "glycine"), ("open squares", "alanine")}, got
    assert from_text("Fig. 2 Yields at 200 °C (no legend here).") == []
    entries = [(None, "filled triangle", "gly3"), (None, "filled square", "gly4"), (None, "filled triangle", "gly5")]
    assert shared_symbols(entries) == {0: ["gly5"], 2: ["gly3"]}


def test_settings_from_another_figure_and_the_resolution_note():
    from PySide6.QtWidgets import QApplication
    from parameter_extractor.schemas.figures import DigitizedPoint, DigitizedSeries
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory() as tmp:
        figs = _figures(tmp)
        first = _window(app, figs["1"])
        _calibrated(first.fig)
        first.fig.panels[0].x.column, first.fig.panels[0].y.decimals = "duration_hr", 1
        second = _window(app, figs["3"])
        second.set_siblings(lambda: [("Fig. 1", first.fig)])
        assert second.settings_from_btn.isVisibleTo(second)
        second._fill_settings_from()
        assert [a.text() for a in second.settings_from_menu.actions()] == ["Fig. 1  (and its calibration)"]
        second.settings_from_menu.actions()[0].trigger()
        p = second.fig.panels[0]
        assert p.x.column == "duration_hr" and p.y.decimals == 1 and p.x_cal.p1 is not None
        second.undo()
        assert second.fig.panels[0].x.column is None and second.fig.panels[0].x_cal.p1 is None
        # another size: the columns, not the calibration
        first.fig.figure_bbox = (first.fig.figure_bbox[0], first.fig.figure_bbox[1], first.fig.figure_bbox[2] + 50,
                                 first.fig.figure_bbox[3])
        second.take_settings(first.fig)
        assert second.fig.panels[0].x.column == "duration_hr" and second.fig.panels[0].x_cal.p1 is None
        first.close()
        second.close()
        # a value closer to zero than half a pixel can show is noted
        fig = first.fig.model_copy(deep=True)
        fig.panels[0].y.new_column = "yield_pct"
        x0, y0 = _px(2, 0)
        fig.series = [DigitizedSeries(label="A", points=[DigitizedPoint(px=x0, py=y0 - 0.1),
                                                         DigitizedPoint(px=_px(4, 0)[0], py=_px(4, 30)[1])])]
        rows, problems, _ = _rows(fig)
        assert any("closer to zero than half a pixel" in p and "point(s) 1 " in p for p in problems), problems


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
