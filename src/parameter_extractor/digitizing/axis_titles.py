"""
Axis titles read from a figure: the words printed beside an axis ('Time (h)', 'Yield (%)'), for the digitizer's axis
name fields.

The text is read by the system's text recognition (ingestion/table_ocr.py) from the rendered page, so it works for
figures drawn as vector graphics and for pictures alike -- a y axis's title is usually turned on its side, and the
PDF's text layer leaves such words out. A y title is read from the region turned upright (read both ways when the
first reading finds no words). Without text recognition, an x title still comes from the PDF's text layer
(`fig.words`); a y title then can't be read.

`find_titles(fig, frame)`: the titles beside a plot frame, found automatically -- the first line of words beyond the
tick numbers. `title_at(fig, x, y, axis)`: the title the user clicked on.
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

Box = Tuple[float, float, float, float]
Words = List[Tuple[float, float, float, float, str]]        # (x0, top, x1, bottom, text), page-image pixels

_LETTER = re.compile(r"[A-Za-zÀ-ÿΑ-ωµ°%]")
_FIGURE = re.compile(r"(fig(ure)?s?\b|fig\.)", re.I)          # the caption's start, beside a plot
# '(a) Gly (mM)', 'A Concentration / mM': the panel's letter before the title (Cyrillic lookalikes too)
_PANEL_LETTER = re.compile(r"^[(\[]?[a-hA-HАВСаЬс][)\]]?\s+(?=[A-Za-zА-яΔД]{2,}|\()")
_NUMBER = re.compile(r"[-+−–]?\d+([.,]\d+)?([eE×x]\s*10\^?[-−–]?\d+)?%?")


def available() -> bool:
    from parameter_extractor.ingestion import table_ocr
    return table_ocr.available()


def _page(fig):
    from PIL import Image
    return Image.open(fig.page_image).convert("RGB")


def read_region(img, box: Box, turn: int = 0) -> Words:
    """The words text recognition reads in `box` of the page image, turned `turn` degrees counter-clockwise first
    (270, a quarter turn clockwise: text running bottom to top, a left y axis's title, reads upright), positioned
    back on the page."""
    from parameter_extractor.ingestion import table_ocr
    x0, y0 = max(0, int(box[0])), max(0, int(box[1]))
    x1, y1 = min(img.width, int(box[2])), min(img.height, int(box[3]))
    if x1 - x0 < 8 or y1 - y0 < 8 or not table_ocr.available():
        return []
    crop = img.crop((x0, y0, x1, y1))
    if turn:
        crop = crop.rotate(turn, expand=True)
    scale = 2 if max(crop.size) < 1200 else 1          # small print reads better enlarged
    if scale > 1:
        crop = crop.resize((crop.width * scale, crop.height * scale))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "region.png"
        crop.save(path)
        found = table_ocr.words(path)
    w, h = x1 - x0, y1 - y0
    out = []
    for word in found:
        a, b, c, d = (v / scale for v in word.box)
        if turn == 90:          # turned counter-clockwise: the crop's (u, v) is the page's (w - v, u)
            a, b, c, d = w - d, a, w - b, c
        elif turn == 270:       # clockwise: (u, v) is (v, h - u)
            a, b, c, d = b, h - c, d, h - a
        if len(word.text.strip()) >= 3 and (d - b > c - a) != bool(turn):
            continue            # a word running the other way (a level word read from a turned region, or so)
        out.append((x0 + a, y0 + b, x0 + c, y0 + d, word.text))
    return out


def _is_word(text: str) -> bool:
    """A word, not a tick number or a misread one ('05132O', '-3'): at least half its letters and digits letters."""
    letters = len(_LETTER.findall(text))
    digits = len(re.findall(r"\d", text))
    return letters >= 1 and letters >= digits and not _NUMBER.fullmatch(text.strip())


def _letters(line: Words) -> int:
    return sum(len(_LETTER.findall(w[4])) for w in line if _is_word(w[4]))


def _lines(words: Words, vertical: bool) -> List[Words]:
    """Words grouped into lines (side by side across x, or for text turned on its side, across y), each in the
    order text recognition read it."""
    across = (lambda w: (w[0], w[2])) if vertical else (lambda w: (w[1], w[3]))
    order = {id(w): i for i, w in enumerate(words)}
    lines: List[Words] = []
    for w in sorted(words, key=lambda w: sum(across(w))):
        a, b = across(w)
        for line in lines:
            la = min(across(v)[0] for v in line)
            lb = max(across(v)[1] for v in line)
            if min(b, lb) - max(a, la) > 0.5 * min(b - a, lb - la):
                line.append(w)
                break
        else:
            lines.append([w])
    return [sorted(line, key=lambda w: order[id(w)]) for line in lines]


def _gap(a, b, vertical: bool) -> float:
    """The space between two neighbouring words along their line."""
    return max(a[1] - b[3], b[1] - a[3]) if vertical else max(a[0] - b[2], b[0] - a[2])


def _runs(line: Words, vertical: bool) -> int:
    """How many separate runs of words a line has: tick labels sit far apart, a title's words close together."""
    if not line:
        return 0
    key = (lambda w: w[1]) if vertical else (lambda w: w[0])
    ws = sorted(line, key=key)
    size = max((w[2] - w[0]) if vertical else (w[3] - w[1]) for w in ws)
    return 1 + sum(_gap(a, b, vertical) > 2.0 * size for a, b in zip(ws, ws[1:]))


def _text(line: Words) -> str:
    text = " ".join(w[4] for w in line if w[4].strip())
    text = re.sub(r"\s+([)\]},.;:])", r"\1", text)
    text = re.sub(r"([(\[{])\s+", r"\1", text)
    return text.strip()


def _title_line(words: Words, vertical: bool, nearest_to: float, span: float) -> str:
    """The text of the line that is the title: of the lines holding a word, the nearest to the axis (the tick
    numbers come first, then the title) -- not a row of tick labels set far apart, not a line longer than the axis
    (the caption's), not the caption's 'Fig.'; one of 3+ letters before a shorter one ('co', a misread '-3')."""
    def centre(line):
        return sum(((w[0] + w[2]) if vertical else (w[1] + w[3])) / 2 for w in line) / len(line)

    def length(line):
        return (max(w[3] for w in line) - min(w[1] for w in line)) if vertical else \
            (max(w[2] for w in line) - min(w[0] for w in line))

    lines = [line for line in _lines(words, vertical)
             if _letters(line) >= 2 and _runs(line, vertical) <= 2 and length(line) <= 1.3 * span
             and len(_text(line)) <= 80 and not _FIGURE.match(_text(line))]
    if not lines:
        return ""
    lines = [best for best in (_main_run(line, vertical) for line in lines) if _looks_like_title(best)]
    if not lines:
        return ""
    lines.sort(key=lambda line: abs(centre(line) - nearest_to))
    return _PANEL_LETTER.sub("", _text(lines[0])).strip()


def _main_run(line: Words, vertical: bool) -> Words:
    """The run of words of a line with the most letters: a title, without the caption's 'FIG. 3.' or a panel's
    words that share its line further along."""
    key = (lambda w: w[1]) if vertical else (lambda w: w[0])
    order = {id(w): i for i, w in enumerate(line)}
    ws = sorted(line, key=key)
    size = max((w[2] - w[0]) if vertical else (w[3] - w[1]) for w in ws)
    runs, run = [], [ws[0]]
    for a, b in zip(ws, ws[1:]):
        if _gap(a, b, vertical) > 2.0 * size:
            runs.append(run)
            run = []
        run.append(b)
    runs.append(run)
    best = max(runs, key=_letters)
    return sorted(best, key=lambda w: order[id(w)])


_SHORT_TITLE = re.compile(r"^(pH|pK\w*|[A-Za-zα-ωΑ-Ω]{1,3}\d?\s*[(\[/,].*)$")   # 'pH', 'T (°C)', 't / s', 'Eh, V'


def _looks_like_title(line: Words) -> bool:
    """Words, not a reading of tick numbers or marks ('co 10', 'of', 'is s'): a word of 3+ letters, or a short
    title of a symbol and its unit."""
    if any(len(_LETTER.findall(w[4])) >= 3 and _is_word(w[4]) for w in line):
        return True
    return bool(_SHORT_TITLE.match(_text(line)))


def _text_layer(fig, box: Box) -> Words:
    return [w for w in (fig.words or [])
            if box[0] <= (w[0] + w[2]) / 2 <= box[2] and box[1] <= (w[1] + w[3]) / 2 <= box[3]]


def _limit(fig) -> float:
    """How far down the page a title can be: the figure area's bottom (its caption starts there)."""
    if fig.figure_bbox:
        return fig.figure_bbox[3] * (fig.render_scale or 1.0) + 2
    return float("inf")


def x_title(fig, frame, img=None, side: str = "bottom") -> str:
    """The title under (or over) a frame's x axis."""
    left, top, right, bottom = frame.left, frame.top, frame.right, frame.bottom
    reach = max(40.0, 0.3 * (bottom - top))
    width = right - left
    if side == "top":
        box = (left - 0.1 * width, top - reach, right + 0.1 * width, top - 2)
        edge = top
    else:
        box = (left - 0.1 * width, bottom + 2, right + 0.1 * width, min(bottom + reach, _limit(fig)))
        edge = bottom
    words = sorted(_text_layer(fig, box), key=lambda w: w[0])
    title = _title_line(words, False, edge, width)
    if not title and available():
        title = _title_line(read_region(img or _page(fig), box), False, edge, width)
    return title


def y_title(fig, frame, img=None, side: str = "left") -> str:
    """The title beside a frame's y axis, turned on its side."""
    if not available():
        return ""
    left, top, right, bottom = frame.left, frame.top, frame.right, frame.bottom
    # the tick numbers and the title: about 90 points of print at most, less on a small plot
    reach = min(max(50.0, 0.35 * (right - left)), 90 * (fig.render_scale or 2.0))
    height = bottom - top
    a, b = max(0.0, top - 0.3 * height), bottom + 0.3 * height     # a long title runs past the axis's ends
    box, edge = ((right + 2, a, right + reach, b), right) if side == "right" else ((max(0.0, left - reach), a,
                                                                                   left - 2, b), left)
    img = img or _page(fig)
    for turn in (270, 90):              # bottom to top (the usual way), else top to bottom
        title = _title_line(read_region(img, box, turn), True, edge, height)
        if title:
            return title
    return ""


def find_titles(fig, frame, x_side: str = "bottom", y_side: str = "left") -> Dict[str, str]:
    """{'x': title, 'y': title} beside a plot frame ('' where none was read)."""
    img = _page(fig) if available() else None
    return {"x": x_title(fig, frame, img, x_side), "y": y_title(fig, frame, img, y_side)}


def title_at(fig, x: float, y: float, axis: str) -> str:
    """The title the user clicked on (page-image pixels): for 'x', the line of words at the click; for 'y', the words
    turned on their side through it -- else a level line there."""
    s = fig.render_scale or 1.0
    size = 12 * s                               # about a line of print
    img = _page(fig) if available() else None
    level_box = (x - 25 * size, y - 1.2 * size, x + 25 * size, y + 1.2 * size)
    upright_box = (x - 1.2 * size, y - 25 * size, x + 1.2 * size, y + 25 * size)
    if axis == "y" and img is not None:
        for turn in (270, 90):
            words = [w for w in read_region(img, upright_box, turn) if w[0] - 4 <= x <= w[2] + 4]
            line = _clicked_line(words, x, y, vertical=True)
            if line:
                return line
    on_line = lambda ws: [w for w in ws if w[1] - 4 <= y <= w[3] + 4]   # noqa: E731
    words = on_line(sorted(_text_layer(fig, level_box), key=lambda w: w[0]))
    if not any(w[0] - 4 <= x <= w[2] + 4 for w in words) and img is not None:
        words = on_line(read_region(img, (x - 25 * size, y - 1.2 * size, x + 25 * size, y + 1.2 * size)))
    return _clicked_line(words, x, y, vertical=False)


def _clicked_line(words: Words, x: float, y: float, vertical: bool) -> str:
    """The run of words through the click (in reading order), up to a wide gap on either side."""
    if not words:
        return ""
    size = max((w[2] - w[0]) if vertical else (w[3] - w[1]) for w in words)
    pos = y if vertical else x
    mid = (lambda w: (w[1] + w[3]) / 2) if vertical else (lambda w: (w[0] + w[2]) / 2)  # noqa: E731
    at = (lambda w: w[1] - 3 <= y <= w[3] + 3) if vertical else (lambda w: w[0] - 3 <= x <= w[2] + 3)  # noqa: E731
    hit = next((i for i, w in enumerate(words) if at(w)), None)
    if hit is None:
        hit = min(range(len(words)), key=lambda i: abs(mid(words[i]) - pos))
    lo = hi = hit
    while lo > 0 and _gap(words[lo - 1], words[lo], vertical) <= 2.0 * size:
        lo -= 1
    while hi + 1 < len(words) and _gap(words[hi], words[hi + 1], vertical) <= 2.0 * size:
        hi += 1
    return _text(words[lo:hi + 1])
