"""
Text recognition on Windows: the system's OCR engine (Windows.Media.Ocr, through the `winrt` packages), offline and
free like macOS Vision. table_ocr and page_ocr call it on Windows; the results have the same shapes as theirs.

The engine is the one for the user's display languages (English is installed with English Windows); without one,
`available()` is False and the app behaves as on a system without text recognition. It reads lines of words with a
box each; it has no confidence and no language-correction switch. It reads a degree sign as a zero ('95°' ->
'950', '25 0 C'); where the glyph is a small raised ring in the image it is made '°' again (`_degrees`). It splits
numbers in tables into pieces ('4 X 1 0-54'): close pieces are joined (`_join_numbers`). Images larger than the engine's limit are scaled
down and the boxes scaled back. Requests are serialized (one engine, one request at a time).
"""
from __future__ import annotations

import asyncio
import re
import sys
import threading
from pathlib import Path
from typing import List, Optional, Tuple

Box = Tuple[float, float, float, float]          # x0, top, x1, bottom in the image's pixels

_lock = threading.Lock()
_engine_cache: dict = {}


def _engine():
    """The OCR engine for the user's languages (else English if installed), or None."""
    if "engine" not in _engine_cache:
        engine = None
        try:
            from winrt.windows.media.ocr import OcrEngine
            engine = OcrEngine.try_create_from_user_profile_languages()
            if engine is None:
                from winrt.windows.globalization import Language
                english = Language("en-US")
                if OcrEngine.is_language_supported(english):
                    engine = OcrEngine.try_create_from_language(english)
        except Exception:
            engine = None
        _engine_cache["engine"] = engine
    return _engine_cache["engine"]


def available() -> bool:
    return sys.platform == "win32" and _engine() is not None


def language() -> str:
    """The engine's language tag ('en-US'), or ''."""
    engine = _engine()
    try:
        return engine.recognizer_language.language_tag if engine is not None else ""
    except Exception:
        return ""


def _bitmap(img):
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.storage.streams import Buffer
    img = img.convert("L")
    data = img.tobytes()
    buffer = Buffer(len(data))
    buffer.length = len(data)
    memoryview(buffer)[:] = data
    return SoftwareBitmap.create_copy_from_buffer(buffer, BitmapPixelFormat.GRAY8, img.width, img.height)


def _recognize(img):
    """(OCR result, scale from the image to what the engine saw), or (None, 1)."""
    from winrt.windows.media.ocr import OcrEngine
    engine = _engine()
    if engine is None:
        return None, 1.0
    limit = OcrEngine.max_image_dimension
    scale = min(1.0, limit / max(img.width, img.height))
    if scale < 1.0:
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))))

    async def run():
        return await engine.recognize_async(_bitmap(img))

    with _lock:
        loop = asyncio.new_event_loop()          # a loop of its own: callers may be on any thread
        try:
            return loop.run_until_complete(run()), scale
        except Exception:
            return None, 1.0
        finally:
            loop.close()


_ENDS_IN_ZERO = re.compile(r"^(.*\d)0([CFK]?[.,;:)]*)$")


def _components(ink):
    """Connected groups of ink pixels (8-neighbours) in a small boolean array: [(x0, top, x1, bottom, area)]."""
    height, width = ink.shape
    seen = [[False] * width for _ in range(height)]
    found = []
    for y in range(height):
        for x in range(width):
            if not ink[y, x] or seen[y][x]:
                continue
            stack, xs, ys = [(y, x)], [], []
            seen[y][x] = True
            while stack:
                cy, cx = stack.pop()
                xs.append(cx)
                ys.append(cy)
                for ny in (cy - 1, cy, cy + 1):
                    for nx in (cx - 1, cx, cx + 1):
                        if 0 <= ny < height and 0 <= nx < width and ink[ny, nx] and not seen[ny][nx]:
                            seen[ny][nx] = True
                            stack.append((ny, nx))
            found.append((min(xs), min(ys), max(xs) + 1, max(ys) + 1, len(xs)))
    return found


def _raised_last_glyph(gray, box: Box, letter_after: bool = False) -> bool:
    """Whether the word's last digit is drawn as a small raised ring -- a degree sign ('95°' is recognized as '950').
    The glyphs in the word's box: a roundish small one (at most 0.6 of the tallest, at least a quarter of it) in the
    upper part of the line and alone in its column, with glyphs before it and nothing full-height after it but the
    unit's letter when the word has one ('95°C')."""
    import numpy as np
    x0, top, x1, bottom = (int(round(v)) for v in box)
    crop = gray[max(0, top - 1):bottom + 1, max(0, x0 - 1):x1 + 1]
    if crop.size == 0 or crop.shape[0] < 6 or crop.shape[0] * crop.shape[1] > 40000:
        return False
    low, high = int(crop.min()), int(crop.max())
    if high - low < 60:
        return False
    parts = [c for c in _components(crop < (low + high) / 2) if c[4] >= 3]
    if len(parts) < 2:
        return False
    tallest = max(c[3] - c[1] for c in parts)
    line_top = min(c[1] for c in parts)
    tall = [c for c in parts if c[3] - c[1] >= 0.75 * tallest]
    small = [c for c in parts if 0.25 * tallest <= c[3] - c[1] <= 0.6 * tallest and c[3] <= line_top + 0.6 * tallest
             and c[1] <= line_top + 0.15 * tallest and 0.5 <= (c[2] - c[0]) / (c[3] - c[1]) <= 2.0]
    if not small or not tall:
        return False
    ring = max(small, key=lambda c: c[0])
    after = [c for c in tall if c[0] > ring[0]]
    before = [c for c in parts if c is not ring and c[2] <= ring[0] + 1]
    # alone in its column: a '0' broken into arcs by thin strokes has its lower half under it
    under = [c for c in parts if c is not ring and min(c[2], ring[2]) - max(c[0], ring[0]) > 0.3 * (ring[2] - ring[0])]
    return len(after) <= (1 if letter_after else 0) and bool(before) and not under


def _lone_ring(box: Box, before: Box) -> bool:
    """A word recognized as '0' on its own between a number and a unit ('20-25 0 C' for '20-25°C'): a degree sign
    when it is small beside the number (at most 0.6 of its height) and ends in its upper part."""
    height = before[3] - before[1]
    return height > 0 and box[3] - box[1] <= 0.6 * height and box[3] <= before[1] + 0.6 * height


def _degrees(words: List[Tuple[str, Box]], gray) -> List[Tuple[str, Box]]:
    """A line's words with degree signs read as '0' put back: a trailing '0' drawn as a small raised ring ('950' ->
    '95°'), and a lone ring between a number and C / F / K joined to the number ('25 0 C' -> '25° C')."""
    out: List[Tuple[str, Box]] = []
    for k, (word, box) in enumerate(words):
        m = _ENDS_IN_ZERO.match(word)
        if m and _raised_last_glyph(gray, box, letter_after=bool(re.match(r"[CFK]", m.group(2)))):
            word = f"{m.group(1)}°{m.group(2)}"
        elif (word in ("0", "o", "O") and out and re.search(r"\d$", out[-1][0]) and k + 1 < len(words)
              and re.match(r"[CFK]\b", words[k + 1][0]) and _lone_ring(box, out[-1][1])):
            prev, pbox = out.pop()
            word, box = prev + "°", (pbox[0], min(pbox[1], box[1]), box[2], max(pbox[3], box[3]))
        out.append((word, box))
    return out


_PIECE = re.compile(r"^[\d.xX×\-—–−¯]+$")
JOIN_GAP = 0.26              # pieces of one number are closer than this (in line heights); words are further apart


def _join_numbers(words: List[Tuple[str, Box]]) -> List[Tuple[str, Box]]:
    """Pieces of one number joined: Windows splits '4×10-54' into '4', 'X', '1', '0-54' (gaps of 0.1-0.25 of the
    line's height; words are 0.3 or more apart). The joined text gets '×' for a letter x before '10' and '-' for '¯';
    a '<' glued between a digit and '10' with a signed exponent ('5<10-34') is '×'."""
    out: List[Tuple[str, Box]] = []
    for word, box in words:
        if out and _PIECE.match(word) and _PIECE.match(out[-1][0]) and re.search(r"\d", out[-1][0] + word):
            prev, pbox = out[-1]
            height = max(box[3] - box[1], pbox[3] - pbox[1])
            if height > 0 and box[0] - pbox[2] < JOIN_GAP * height:
                out[-1] = (prev + word, (pbox[0], min(pbox[1], box[1]), max(pbox[2], box[2]), max(pbox[3], box[3])))
                continue
        out.append((word, box))
    out = [(re.sub(r"(?<=\d)[xX](?=10)", "×", w.replace("¯", "-")) if _PIECE.match(w) else w, b) for w, b in out]
    # '×' read as '<' inside scientific notation ('5<10-34'): glued between a digit and 10 with a signed exponent
    return [(_TIMES_AS_LESS.sub("×", w), b) for w, b in out]


_TIMES_AS_LESS = re.compile(r"(?<=\d)<(?=10[-−–—¯+]\d)")


def _open(image: Path):
    from PIL import Image
    try:
        with Image.open(image) as im:
            im.load()
            return im.copy()
    except Exception:
        return None


def _lines(image: Path) -> Tuple[List[Tuple[str, List[Tuple[str, Box]]]], Optional[Tuple[int, int]]]:
    """[(line text, [(word, box)])] in the image's pixels, and the image's size."""
    img = _open(image)
    if img is None:
        return [], None
    result, scale = _recognize(img)
    if result is None:
        return [], (img.width, img.height)
    import numpy as np
    gray = np.asarray(img.convert("L"))
    out = []
    for line in result.lines:
        found = []
        for word in line.words:
            r = word.bounding_rect
            found.append((word.text, (r.x / scale, r.y / scale, (r.x + r.width) / scale, (r.y + r.height) / scale)))
        if not found:
            continue
        fixed = _join_numbers(_degrees(found, gray))
        text = line.text if fixed == found else " ".join(w for w, _b in fixed)
        out.append((text, fixed))
    return out, (img.width, img.height)


def words(image: Path) -> List[Tuple[str, Box]]:
    """Every recognized word of an image file with its box in the image's pixels."""
    lines, _size = _lines(image)
    return [w for _text, found in lines for w in found]


def lines(image: Path) -> List[Tuple[str, Box]]:
    """The recognized lines of an image file with their boxes as fractions of the image (top-left origin)."""
    found, size = _lines(image)
    if not size:
        return []
    width, height = size
    out = []
    for text, ws in found:
        x0, top = min(b[0] for _w, b in ws), min(b[1] for _w, b in ws)
        x1, bottom = max(b[2] for _w, b in ws), max(b[3] for _w, b in ws)
        out.append((text, (x0 / width, top / height, x1 / width, bottom / height)))
    return out
