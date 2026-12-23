"""The results' Figures, Tables, Equations and Summary tabs as cards (gui/result_pages.py): what
each card says, images fitted to the width and never enlarged, a caption the PDF holds twice shown once, and the
Summary keeping the main window's Open buttons across results. No API calls.

Run with: python tests/test_result_pages.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from parameter_extractor.validation.plausibility_checks import Flag  # noqa: E402

from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from parameter_extractor.gui import result_pages as rp  # noqa: E402
from parameter_extractor.schemas.row_schema import CellSource  # noqa: E402

app = QApplication.instance() or QApplication([])


def _pump(t=0.2):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def _row(sources):
    return SimpleNamespace(provenance={f"c{i}": CellSource(origin=o, source=s) for i, (o, s) in enumerate(sources)},
                           set_id="001001")


def test_what_the_cards_say():
    rows = [_row([("Fig. 2", ""), ("chemistry", "Table 1"), ("chemistry", "Table 10, row 3")]),
            _row([("Fig. 2", ""), ("analysis", "Methods")])]
    assert rp.values_citing(rows, "Fig. 2") == 2 and rp.values_citing(rows, "Table 1") == 1
    caption = "Figure 1. Typical mass spectrum of products"
    with tempfile.TemporaryDirectory() as tmp:
        image = Path(tmp) / "fig.png"
        img = QImage(2400, 600, QImage.Format.Format_RGB32)
        img.fill(QColor("white"))
        img.save(str(image))
        figs = [{"figure_id": "Fig. 1", "status": "skipped", "page": 6, "caption": f"{caption} {caption}",
                 "image_note": "image not kept"},
                {"figure_id": "Fig. 2", "status": "digitized", "series": 3, "points": 40, "page": "S8",
                 "annotated_image": str(image)},
                {"figure_id": "Fig. 3", "status": "not digitized", "reason": "a log axis"}]
        cards = rp.figure_cards(figs, rows)
        assert cards[0].caption == caption and cards[0].chips == [("Skipped", "muted")]
        assert cards[1].facts == ["3 series, 40 points (the points clicked are marked)",
                                  "2 values in the dataset from it"] and cards[1].page == "page S8"
        assert cards[2].warning == "Not read automatically: a log axis"
        view = rp.CardList()
        view.resize(900, 700)
        view.show()
        view.set_cards("Intro", cards)
        _pump()
        card = view.cards[1]
        assert card.image is not None and card.image.width() <= 900 and card.image.width() > 300   # fitted
        view.resize(4000, 700)
        _pump()
        assert card.image.width() <= rp.CARD_MAX                     # at most the card's width, never enlarged
        card.image.grab()                                            # decoded when drawn
        text = view.toPlainText()
        assert "Intro" in text and "image not kept" in text and "Not read automatically" in text
        view.set_message("Nothing here.")
        assert view.toPlainText() == "Nothing here." and view.cards == []
    eq = SimpleNamespace(label="2", page=3, image="", latex="k = A e^{-E/RT}", latex_note="", text="k = A e")
    eq_cards = rp.equation_cards([eq, SimpleNamespace(label="3", page=4, image="", latex="", latex_note="unclear",
                                                      text="x  =\n y")])
    assert eq_cards[0].code == "k = A e^{-E/RT}" and eq_cards[1].facts == ["Text in the PDF: x = y"]
    card = rp.Card(eq_cards[0])
    copy = [b for b in card.findChildren(QPushButton) if b.text() == "Copy"][0]
    copy.click()
    assert QApplication.clipboard().text() == "k = A e^{-E/RT}"


def test_the_summary_keeps_the_open_buttons():
    folder, csv = QPushButton("Open results folder"), QPushButton("Open CSV")
    view = rp.SummaryView([folder, csv])
    usage = [SimpleNamespace(stage="chemistry", model="qwen3.8:27b", prompt_tokens=1000, cache_read_tokens=0,
                             output_tokens=200, cost_usd=0.0, elapsed_sec=61, batch=False, reused=False)]
    result = SimpleNamespace(
        paper_id="Riggi2023", run_dir=Path("/tmp/run"), csv_path=Path("/tmp/run/R_extracted.csv"),
        observations_path=None, rows=[SimpleNamespace(set_id="001001", paper_title="Minerals", journal_published="Life",
                                                      year_published=2023)],
        paper_flags=[Flag("low_confidence", "a"), Flag("out_of_range", "b")], row_flags={}, usage=usage, figures=[{"figure_id": "Fig. 3", "status": "skipped"}],
        input_tokens=1000, cached_tokens=0, output_tokens=200, cost_usd=0.0)
    opened = []
    with tempfile.TemporaryDirectory() as tmp:
        result.run_dir = Path(tmp)
        (Path(tmp) / "run_summary.json").write_text('{"provider": "local", "started": "2026-12-13T22:51:48", '
                                                     '"finished": "2026-12-13T23:03:35"}')
        for _ in range(2):                                  # shown twice: the buttons survive the first page's end
            view.show_result(result, step_label=lambda n: "Solution chemistry", format_usd=lambda c: "$0.000",
                             version="0.7.22", prices_checked="2026-12",
                             variables=[("Not added", "Foo", "kept in new_variables.json")] * 14,
                             open_tab=opened.append)
            _pump(0.1)
    text = view.toPlainText()
    for want in ("Riggi2023", "Minerals", "2 things to check", "Fig. 3: skipped", "Not added  Foo",
                 "Solution chemistry", "RUMMAGED 0.7.22", "Models: qwen3.8:27b", "Free a local model",
                 "Total  ", "11:47", "the run's 11:47 from start to finish", "add up to more (1:01)",
                 "nothing to pay"):
        assert want in text, (want, text)
    assert rp.wall_seconds({"started": "2026-12-13T22:51:48", "finished": "2026-12-13T23:03:35"}) == 707
    assert rp.wall_seconds(Path("/nonexistent")) == 0.0
    tiles = view.findChildren(rp._Tile)
    flags = next(t for t in tiles if "things to check" in t.text)
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    flags.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(5, 5), QPointF(5, 5),
                                        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
                                        Qt.KeyboardModifier.NoModifier))
    assert opened == ["flags"]
    from PySide6.QtWidgets import QTableWidget
    variables = [t for t in view.findChildren(QTableWidget) if t.columnCount() == 3][0]
    assert variables.rowCount() == 14 and variables.height() < 14 * variables.rowHeight(0)   # it scrolls
    assert folder.parent() is not None and csv.parent() is not None
    view.set_message("Nothing yet.")
    _pump(0.1)
    assert folder.text() == "Open results folder"           # not deleted with the page


def test_long_captions_scroll():
    from parameter_extractor.gui.widgets import ClampedText
    short, long = ClampedText("One line.", lines=4), ClampedText("A long caption. " * 400, lines=4)
    for w in (short, long):
        w.resize(600, 50)
        w.show()
    _pump(0.1)
    line = long.view.fontMetrics().lineSpacing()
    assert short.height() < 2 * line + 6 and long.height() <= 4 * line + 6, (short.height(), long.height())
    assert long.view.verticalScrollBar().maximum() > 0 and long.text().startswith("A long caption.")


def test_a_digitized_figure_is_cut_around_what_was_read():
    """Riggi2023's Fig. 2: the figure finder took most of the page as the figure; the saved image is cut
    around the points and calibration marks (room for the axes' labels left and below), and the box is saved, so the
    Flagged values window boxes points on it; older files (no box) keep the old cut."""
    from PIL import Image
    from parameter_extractor.digitizing.annotate import crop_box, figure_area_box, save_digitized
    from parameter_extractor.schemas.figures import (AxisCalibration, CalibrationPoint, DigitizedFigure,
                                                     DigitizedPanel, DigitizedPoint, DigitizedSeries)
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "page.png"
        Image.new("RGB", (1800, 2500), "white").save(page)
        panel = DigitizedPanel(y_cal=AxisCalibration(p1=CalibrationPoint(px=600, py=1300, value=0),
                                                     p2=CalibrationPoint(px=600, py=1000, value=6)))
        fig = DigitizedFigure(figure_id="Fig. 2", number=2, page=7, caption="", render_scale=3.0,
                              page_image=str(page), figure_bbox=[20, 15, 580, 630], panels=[panel],
                              series=[DigitizedSeries(label="a", points=[DigitizedPoint(px=700 + 50 * i, py=1100)
                                                                         for i in range(6)])])
        area, box = figure_area_box(fig, 1800, 2500), crop_box(fig, 1800, 2500)
        assert (box[2] - box[0]) * (box[3] - box[1]) < 0.5 * (area[2] - area[0]) * (area[3] - area[1])
        assert box[0] <= 600 - 75 * 3 and box[3] >= 1300 + 75 * 3          # the axis labels' room
        json_path, png = save_digitized(fig, Path(tmp) / "out")
        saved = DigitizedFigure.model_validate_json(json_path.read_text())
        assert saved.annotated_box == box and Image.open(png).size == (int(box[2]) - int(box[0]),
                                                                        int(box[3]) - int(box[1]))
        # a figure that fills its detected area: cut as before
        fig.figure_bbox = [195, 320, 300, 450]
        assert crop_box(fig, 1800, 2500) == figure_area_box(fig, 1800, 2500)



def test_a_muted_label_s_tooltip_keeps_the_theme_s_colours():
    """A style sheet without a selector reached the label's tooltip too: the estimate under Extract data showed its
    tooltip in the muted colour, faint on Art Deco. widgets.mute / style_own keep it out."""
    import time as _time
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QPalette
    from PySide6.QtWidgets import QLabel, QToolTip
    from parameter_extractor.gui import themes
    from parameter_extractor.gui.widgets import mute, style_own
    app = QApplication.instance()
    themes.apply(app, "art_deco")
    try:
        label = QLabel("About no charge")
        mute(label)
        big = QLabel("Total")
        style_own(big, "font-size: 20px; color: palette(placeholder-text);")
        for w in (label, big):
            w.show()
            QToolTip.showText(w.mapToGlobal(QPoint(2, 2)), "how it was estimated", w)
            end = _time.time() + 0.5
            tips = []
            while _time.time() < end and not tips:
                app.processEvents()
                tips = [t for t in app.topLevelWidgets() if t.metaObject().className() == "QTipLabel"]
                _time.sleep(0.02)
            assert tips
            tip = tips[0]
            assert tip.palette().color(tip.foregroundRole()) == app.palette().color(QPalette.ColorRole.ToolTipText)
            assert tip.font().pixelSize() != 20
            assert w.palette().color(w.foregroundRole()) == app.palette().color(QPalette.ColorRole.PlaceholderText)
            QToolTip.hideText()
            w.close()
    finally:
        themes.apply(app, themes.DEFAULT)

if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All result page tests passed.")
