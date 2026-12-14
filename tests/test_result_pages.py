"""The results' Figures, Tables, Equations and Summary tabs as cards (gui/result_pages.py; the user, 2026-12-13): what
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
        paper_flags=[1, 2], row_flags={}, usage=usage, figures=[{"figure_id": "Fig. 3", "status": "skipped"}],
        input_tokens=1000, cached_tokens=0, output_tokens=200, cost_usd=0.0)
    for _ in range(2):                                      # shown twice: the buttons survive the first page's end
        view.show_result(result, step_label=lambda n: "Solution chemistry", format_usd=lambda c: "$0.000",
                         version="0.7.22", prices_checked="2026-12", variables=[("", "Not added: Foo.")])
        _pump(0.1)
    text = view.toPlainText()
    for want in ("Riggi2023", "Minerals", "2 things to check", "Fig. 3: skipped", "Not added: Foo.",
                 "Solution chemistry", "Total", "RUMMAGED 0.7.22", "Models: qwen3.8:27b"):
        assert want in text, (want, text)
    assert folder.parent() is not None and csv.parent() is not None
    view.set_message("Nothing yet.")
    _pump(0.1)
    assert folder.text() == "Open results folder"           # not deleted with the page


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All result page tests passed.")
