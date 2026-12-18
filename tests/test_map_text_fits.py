"""
The Map's text stays inside its cards with taller fonts (Windows draws points at 96 dpi with Segoe UI's tall
lines; the Mac at 72 dpi). Drawn offscreen with the Map's fonts 20 % larger. No API calls.

Run with: python tests/test_map_text_fits.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QGraphicsPathItem, QGraphicsSimpleTextItem  # noqa: E402

from parameter_extractor import packs  # noqa: E402

app = QApplication.instance() or QApplication([])


def _scene(pid):
    """The pack's Map drawn with every font 20 % larger."""
    from unittest.mock import patch
    from parameter_extractor.gui import structure_canvas as sc
    plain = sc._font
    with patch.object(sc, "_font", lambda size, bold=False: plain(size * 1.2, bold)):
        return sc.build_scene(packs.activate(pid))


def _overflows(scene):
    """Text items that start inside a filled card but end below it: (text, overflow in px)."""
    cards = [i.sceneBoundingRect() for i in scene.items()
             if isinstance(i, QGraphicsPathItem) and i.brush().style() != Qt.BrushStyle.NoBrush]
    out = []
    for t in scene.items():
        if not isinstance(t, QGraphicsSimpleTextItem) or not t.isVisible():
            continue
        r = t.sceneBoundingRect()
        inside = [c for c in cards if c.contains(r.topLeft()) and c.width() > r.width() * 0.5]
        if not inside:
            continue
        card = min(inside, key=lambda c: c.width() * c.height())
        if r.bottom() > card.bottom() + 1:
            out.append((t.text(), round(r.bottom() - card.bottom(), 1)))
    return out


def test_the_paper_card_holds_its_lines_with_tall_fonts():
    from parameter_extractor.gui.structure_canvas import TARGET
    for pid in ("prebiotic_chemistry", "exoplanets"):
        scene = _scene(pid)
        paper = [i for i in scene.items() if i.data(TARGET) == "paper"]
        assert len(paper) == 1, pid
        box = paper[0].sceneBoundingRect()
        lines = [t for t in scene.items() if isinstance(t, QGraphicsSimpleTextItem)
                 and box.contains(t.sceneBoundingRect().topLeft())]
        assert {t.text() for t in lines} >= {"The paper", "(+ supplement)"}, pid
        assert all(t.sceneBoundingRect().bottom() <= box.bottom() + 1 for t in lines), pid


def test_no_card_text_overflows_with_tall_fonts():
    for pid in ("prebiotic_chemistry", "exoplanets"):
        assert _overflows(_scene(pid)) == [], pid
    packs.activate("prebiotic_chemistry")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All map text tests passed.")
