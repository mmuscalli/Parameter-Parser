"""
Windows text recognition's corrections (ingestion/windows_ocr.py), checked on drawn words so they run anywhere: a
degree sign read as '0' is put back only where its glyph is a small raised ring ('95°C', never '950' or '100'), a lone
ring between a number and its unit joins the number, and pieces of one number split by the engine ('4', 'X', '1',
'0-54') are joined while separate words stay apart. On Windows, the engine itself on a drawn table.

Run with: python tests/test_windows_ocr.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

FONTS = ["/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
         "/System/Library/Fonts/Supplemental/Georgia.ttf", "C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/times.ttf",
         "C:/Windows/Fonts/georgia.ttf"]


def _fonts():
    found = [f for f in FONTS if Path(f).is_file()]
    assert found, "no test font found"
    return found


def test_a_degree_sign_is_put_back_only_where_its_glyph_is_a_raised_ring():
    from parameter_extractor.ingestion.windows_ocr import _raised_last_glyph
    cases = {"95°": True, "95°C": True, "300°C": True, "25°C,": True, "37°": True, "950": False, "100": False,
             "950C": False, "3000": False, "120.": False, "2.0": False, "10": False, "1260": False, "60": False,
             "200,": False}
    for name in _fonts():
        for size in (14, 18, 24, 32, 40):
            font = ImageFont.truetype(name, size)
            for text, ring in cases.items():
                im = Image.new("L", (400, 120), 255)
                d = ImageDraw.Draw(im)
                d.text((20, 30), text, font=font, fill=0)
                got = _raised_last_glyph(np.asarray(im), d.textbbox((20, 30), text, font=font),
                                         letter_after=bool(re.search(r"[CFK][.,]?$", text)))
                assert got == ring, (Path(name).name, size, text, got)


def test_a_lone_ring_joins_its_number():
    from parameter_extractor.ingestion.windows_ocr import _degrees
    font = ImageFont.truetype(_fonts()[0], 32)
    im = Image.new("L", (400, 80), 255)
    d = ImageDraw.Draw(im)
    d.text((20, 20), "25", font=font, fill=0)
    d.text((62, 20), "°", font=font, fill=0)
    d.text((80, 20), "C", font=font, fill=0)
    d.text((140, 20), "0", font=font, fill=0)

    def box(x, s):                              # the ink's box, as the engine gives it
        piece = Image.new("L", im.size, 255)
        ImageDraw.Draw(piece).text((x, 20), s, font=font, fill=0)
        return Image.eval(piece, lambda v: 255 - v).getbbox()

    words = [("25", box(20, "25")), ("0", box(62, "°")), ("C", box(80, "C"))]
    assert [w for w, _b in _degrees(words, np.asarray(im))] == ["25°", "C"]
    full = [("25", box(20, "25")), ("0", box(140, "0")), ("C", box(80, "C"))]     # a real '0' is full height
    assert [w for w, _b in _degrees(full, np.asarray(im))] == ["25", "0", "C"]


def test_pieces_of_one_number_are_joined():
    from parameter_extractor.ingestion.windows_ocr import _join_numbers
    box = lambda x0, x1: (x0, 0, x1, 18)  # noqa: E731
    assert _join_numbers([("4", box(0, 10)), ("X", box(12, 20)), ("1", box(24, 30)), ("0—54", box(34, 60)),
                          ("Gly", box(100, 130))]) == [("4×10—54", box(0, 60)), ("Gly", box(100, 130))]
    assert _join_numbers([("8", box(0, 10)), ("x", box(13, 20)), ("10¯55", box(24, 60))])[0][0] == "8×10-55"
    assert _join_numbers([("5<10-34", box(0, 60))])[0][0] == "5×10-34"
    assert _join_numbers([("<", box(0, 6)), ("10", box(14, 30))]) == [("<", box(0, 6)), ("10", box(14, 30))]
    assert _join_numbers([("x<10", box(0, 30))])[0][0] == "x<10"                # no exponent: a comparison
    words = [("At", box(0, 20)), ("1", box(27, 33)), ("molecule", box(43, 100)), ("0.5", box(110, 130)),
             ("12", box(140, 160))]
    assert _join_numbers(words) == words                                    # words and table cells stay apart


def test_the_engine_reads_a_drawn_table_on_windows():
    from parameter_extractor.ingestion import table_ocr, windows_ocr
    if sys.platform != "win32":
        assert not windows_ocr.available()
        return
    assert windows_ocr.available() and windows_ocr.language()
    font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 28)
    im = Image.new("RGB", (900, 200), "white")
    d = ImageDraw.Draw(im)
    for (x, y), s in {(20, 20): "Temp.", (250, 20): "25°C", (500, 20): "95°C", (20, 100): "Yield",
                      (250, 100): "0.28", (500, 100): "12.5"}.items():
        d.text((x, y), s, fill="black", font=font)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "table.png"
        im.save(path)
        words = [w.text for w in table_ocr.words(path)]
    assert {"25°C", "95°C", "0.28", "12.5"} <= set(words), words


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All Windows text recognition tests passed.")
