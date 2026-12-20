"""
Vector figures: the shapes a PDF draws a plot with, read from the page's content (pdfplumber) when the figure
is found and kept beside it in page-image pixels (`fig-<n>.vectors.json.gz`).

Most journal PDFs of the last decades, and every figure made with a plotting library, draw their plots as
vector graphics: each marker, bar, tick mark, error bar and curve is a path with exact coordinates. Where a
figure has them they are used instead of the page image's pixels:
  - markers: the exact centre of each, its colour, filled or open, its shape -- crosses and pluses too,
    which the image route can't find (`markers`, `similar_markers`, `snap_point`);
  - bars: the exact top of each rectangle standing on the baseline, or the bottom of one hanging below
    it (`bars`);
  - error bars: the straight vertical lines through a marker or a bar's top (`error_bars`);
  - tick marks and axis lines, for calibration (`ticks`, `axis_line`, `snap_calibration`);
  - curves: a line's own vertices, joined over the pieces it is drawn in (`curves`, `curve_at`), sampled
    where the user asks (`sample_at`).
Scanned figures and figures embedded as pictures have no shapes; everything then works on the image
(auto_detect.py, auto_axes.py, auto_points.py) -- and `trace_image` follows a curve by its colour there.

A figure drawn with very many shapes (posterior samples, 2-D maps: up to millions) keeps none (MAX_SHAPES):
there are no points to read off it one by one.
"""
from __future__ import annotations

from dataclasses import dataclass
import gzip
import json
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

Box = Tuple[float, float, float, float]
RGB = Tuple[int, int, int]

FORMAT = 1
MAX_SHAPES = 20000           # more than this in one figure: none kept
PAD_PT = 12.0                # shapes this far outside the figure's area are kept (axes drawn at its edge)
BEZIER_STEPS = 6             # straight pieces per Bezier curve
MARKER_MIN, MARKER_MAX = 2.5, 60.0      # marker sizes, page pixels (the render is 3 px per point)
LIGHT = 235                  # every channel above this: white / background, not a marker's colour
TICK_MAX = 30.0              # pixels: a tick mark is shorter than this
SAME_PX = 0.6                # two shapes this close are the same (a fill drawn, then its outline)


@dataclass
class Shape:
    paths: List[np.ndarray]          # subpaths, each (n, 2) in page pixels; Bezier curves flattened
    closed: List[bool]
    fill: Optional[RGB]              # None: not filled
    stroke: Optional[RGB]            # None: not stroked
    width: float = 1.0               # stroke width, pixels
    dashed: bool = False
    rect: bool = False               # drawn as a rectangle (pdfplumber's 'rect')

    @property
    def box(self) -> Box:
        pts = np.concatenate(self.paths) if self.paths else np.zeros((1, 2))
        return float(pts[:, 0].min()), float(pts[:, 1].min()), float(pts[:, 0].max()), float(pts[:, 1].max())


# ---- reading a page -----------------------------------------------------------------------------------------------

def _rgb(colour) -> Optional[RGB]:
    """A pdfplumber colour (grey, RGB or CMYK, 0-1) as 0-255 RGB; None for none or a pattern."""
    if colour is None or isinstance(colour, str):
        return None
    c = (colour,) if isinstance(colour, (int, float)) else tuple(colour)
    try:
        c = tuple(min(max(float(v), 0.0), 1.0) for v in c)
    except (TypeError, ValueError):
        return None
    if len(c) == 1:
        return (round(255 * c[0]),) * 3
    if len(c) == 3:
        return tuple(round(255 * v) for v in c)
    if len(c) == 4:
        k = c[3]
        return tuple(round(255 * (1 - v) * (1 - k)) for v in c[:3])
    return None


def _bezier(p0, p1, p2, p3) -> List[Tuple[float, float]]:
    out = []
    for i in range(1, BEZIER_STEPS + 1):
        t = i / BEZIER_STEPS
        a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t ** 2, t ** 3
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return out


def _subpaths(obj) -> Tuple[List[List[Tuple[float, float]]], List[bool]]:
    """A pdfplumber object's outline as subpaths of points (PDF points, y down) and whether each is closed."""
    if obj.get("object_type") == "rect":
        x0, t, x1, b = obj["x0"], obj["top"], obj["x1"], obj["bottom"]
        return [[(x0, t), (x1, t), (x1, b), (x0, b), (x0, t)]], [True]
    path = obj.get("path") or []
    if not path:
        pts = [tuple(p) for p in obj.get("pts") or []]
        return ([pts], [False]) if pts else ([], [])
    subs: List[List[Tuple[float, float]]] = []
    closed: List[bool] = []
    cur: List[Tuple[float, float]] = []
    for op in path:
        kind = op[0]
        if kind == "m":
            if len(cur) > 1:
                subs.append(cur)
                closed.append(False)
            cur = [tuple(op[1])]
        elif kind == "l" and cur:
            cur.append(tuple(op[1]))
        elif kind in ("c", "v", "y") and cur:
            pts = [tuple(p) for p in op[1:]]
            if kind == "v":                           # the current point is the first control point
                pts = [cur[-1]] + pts
            elif kind == "y":                         # the end point is the second control point
                pts = pts + [pts[-1]]
            if len(pts) == 3:
                cur.extend(_bezier(cur[-1], *pts))
        elif kind == "h" and cur:
            if cur[-1] != cur[0]:
                cur.append(cur[0])
            subs.append(cur)
            closed.append(True)
            cur = [cur[0]]
    if len(cur) > 1:
        subs.append(cur)
        closed.append(bool(obj.get("fill")) or cur[0] == cur[-1])
    return subs, closed


def read_page(page, figure_bbox: Sequence[float]) -> Optional[List[dict]]:
    """The shapes a pdfplumber page draws within (and a little around) a figure's area, in PDF points (y down);
    None when there are more than MAX_SHAPES of them."""
    x0, top, x1, bottom = figure_bbox
    x0, top, x1, bottom = x0 - PAD_PT, top - PAD_PT, x1 + PAD_PT, bottom + PAD_PT
    objs = []
    for kind in ("curve", "rect", "line"):
        for o in page.objects.get(kind, []):
            if o["x1"] < x0 or o["x0"] > x1 or o["bottom"] < top or o["top"] > bottom:
                continue
            objs.append(o)
            if len(objs) > MAX_SHAPES:
                return None
    out = []
    for o in objs:
        subs, closed = _subpaths(o)
        if not subs:
            continue
        fill = _rgb(o.get("non_stroking_color")) if o.get("fill") else None
        stroke = _rgb(o.get("stroking_color")) if o.get("stroke") else None
        if fill is None and stroke is None:
            continue
        dash = o.get("dash")
        dashed = bool(dash and dash[0])
        out.append({"p": subs, "c": closed, "f": fill, "s": stroke, "w": float(o.get("linewidth") or 0.0),
                    "d": dashed, "r": o.get("object_type") == "rect"})
    return out


def save(raw: Optional[List[dict]], offset: Tuple[float, float], scale: float, path: Path) -> str:
    """Write a figure's shapes (from read_page) in page-image pixels; the file's path, '' when there are none."""
    if not raw:
        return ""
    dx, dtop = offset
    shapes = []
    for r in raw:
        subs = [[round(c, 1) for x, y in sp for c in ((x - dx) * scale, (y - dtop) * scale)] for sp in r["p"]]
        shapes.append({"p": subs, "c": [int(c) for c in r["c"]], "f": r["f"], "s": r["s"],
                       "w": round(r["w"] * scale, 2), "d": int(r["d"]), "r": int(r["r"])})
    with gzip.open(path, "wt", compresslevel=6) as f:
        json.dump({"format": FORMAT, "shapes": shapes}, f, separators=(",", ":"))
    return str(path)


_CACHE: Dict[Tuple[str, float], List[Shape]] = {}


def load(path: str) -> List[Shape]:
    """A figure's shapes ([] when it has none, or the file is gone)."""
    if not path:
        return []
    p = Path(path)
    try:
        key = (str(p), p.stat().st_mtime)
    except OSError:
        return []
    if key not in _CACHE:
        try:
            with gzip.open(p, "rt") as f:
                data = json.load(f)
        except (OSError, ValueError, EOFError):
            return []
        shapes = []
        for s in data.get("shapes", []):
            paths = [np.asarray(sp, dtype=float).reshape(-1, 2) for sp in s["p"] if len(sp) >= 2]
            if not paths:
                continue
            shapes.append(Shape(paths=paths, closed=[bool(c) for c in s["c"]][:len(paths)],
                                fill=tuple(s["f"]) if s.get("f") else None,
                                stroke=tuple(s["s"]) if s.get("s") else None,
                                width=float(s.get("w", 1.0)), dashed=bool(s.get("d")), rect=bool(s.get("r"))))
        if len(_CACHE) > 16:
            _CACHE.clear()
        _CACHE[key] = shapes
    return _CACHE[key]


def file_for(fig) -> str:
    """The shapes file of a figure (FigureCandidate or DigitizedFigure): its own, else one of the same name beside
    its page image (a rebuild renders the pages into its own folder)."""
    own = getattr(fig, "vector_file", "") or ""
    if own and Path(own).is_file():
        return own
    if own and getattr(fig, "page_image", ""):
        here = Path(fig.page_image).parent / Path(own).name
        if here.is_file():
            return str(here)
    return ""


# ---- geometry -----------------------------------------------------------------------------------------------------

def _area_centroid(poly: np.ndarray) -> Tuple[float, float, float]:
    x, y = poly[:, 0], poly[:, 1]
    x2, y2 = np.roll(x, -1), np.roll(y, -1)
    cross = x * y2 - x2 * y
    a = cross.sum() / 2
    if abs(a) < 1e-9:
        return 0.0, float(x.mean()), float(y.mean())
    return abs(float(a)), float(((x + x2) * cross).sum() / (6 * a)), float(((y + y2) * cross).sum() / (6 * a))


def _roundness(poly: np.ndarray) -> float:
    """The smaller over the larger principal second moment of the polygon's area: 1 for circles, squares and
    regular shapes (triangles, diamonds, stars), near 0 for a thin dash."""
    x, y = poly[:, 0] - poly[:, 0].mean(), poly[:, 1] - poly[:, 1].mean()
    x2, y2 = np.roll(x, -1), np.roll(y, -1)
    c = x * y2 - x2 * y
    a = c.sum() / 2
    if abs(a) < 1e-9:
        return 0.0
    cx, cy = ((x + x2) * c).sum() / (6 * a), ((y + y2) * c).sum() / (6 * a)
    ixx = (c * (y * y + y * y2 + y2 * y2)).sum() / 12 - a * cy * cy
    iyy = (c * (x * x + x * x2 + x2 * x2)).sum() / 12 - a * cx * cx
    ixy = (c * (x * y2 + 2 * x * y + 2 * x2 * y2 + x2 * y)).sum() / 24 - a * cx * cy
    m = np.array([[ixx, ixy], [ixy, iyy]]) * np.sign(a)
    lo, hi = sorted(np.linalg.eigvalsh(m))
    return float(lo / hi) if hi > 1e-12 else 0.0


MIN_ROUNDNESS = 0.45         # below: a dash of a curve, a sliver -- not a marker


def _light(c: Optional[RGB]) -> bool:
    return c is not None and min(c) >= LIGHT


def _inside(x: float, y: float, box: Optional[Box], margin: float = 0.0) -> bool:
    return box is None or (box[0] - margin <= x <= box[2] + margin and box[1] - margin <= y <= box[3] + margin)


@dataclass
class Segment:
    vertical: bool
    pos: float               # x of a vertical segment, y of a horizontal one
    a: float                 # its extent along itself (a < b)
    b: float
    color: Optional[RGB]


def segments(shapes: Sequence[Shape]) -> List[Segment]:
    """Every straight vertical or horizontal piece the shapes stroke (and hairline filled rectangles, how some
    programs draw error bars and ticks)."""
    out: List[Segment] = []
    for s in shapes:
        if s.stroke is not None and not (s.rect and s.fill is not None):
            for sp in s.paths:
                for (x0, y0), (x1, y1) in zip(sp[:-1], sp[1:]):
                    if abs(x1 - x0) <= 0.3 and abs(y1 - y0) > 0.3:
                        out.append(Segment(True, (x0 + x1) / 2, min(y0, y1), max(y0, y1), s.stroke))
                    elif abs(y1 - y0) <= 0.3 and abs(x1 - x0) > 0.3:
                        out.append(Segment(False, (y0 + y1) / 2, min(x0, x1), max(x0, x1), s.stroke))
        elif s.fill is not None and len(s.paths) == 1:
            x0, y0, x1, y1 = s.box
            if x1 - x0 <= 2.5 < y1 - y0:
                out.append(Segment(True, (x0 + x1) / 2, y0, y1, s.fill))
            elif y1 - y0 <= 2.5 < x1 - x0:
                out.append(Segment(False, (y0 + y1) / 2, x0, x1, s.fill))
    return out


# ---- markers ------------------------------------------------------------------------------------------------------

def _cross_kind(s: Shape, box: Box) -> str:
    """'plus', 'cross' or 'star' for a marker drawn with straight strokes through its centre; '' otherwise."""
    x0, y0, x1, y1 = box
    cx, cy, size = (x0 + x1) / 2, (y0 + y1) / 2, max(x1 - x0, y1 - y0)
    strokes = []
    for sp in s.paths:
        if len(sp) != 2:
            return ""
        (ax, ay), (bx, by) = sp
        length = float(np.hypot(bx - ax, by - ay))
        if length < 0.5 * size:
            return ""
        # the line through the centre
        d = abs((bx - ax) * (ay - cy) - (ax - cx) * (by - ay)) / max(length, 1e-9)
        if d > 0.2 * size:
            return ""
        strokes.append((abs(bx - ax) <= 0.15 * length) or (abs(by - ay) <= 0.15 * length))
    if len(strokes) < 2:
        return ""
    if len(strokes) >= 3:
        return "star"
    return "plus" if all(strokes) else "cross" if not any(strokes) else ""


def _merge_same(found: list) -> list:
    """Shapes drawn twice at one place (the fill, then its outline): one marker with the fill's colour."""
    out: list = []
    for f in sorted(found, key=lambda f: (round(f.x), round(f.y))):
        twin = next((g for g in out if abs(g.x - f.x) <= SAME_PX and abs(g.y - f.y) <= SAME_PX
                     and abs(g.size - f.size) <= 2 * SAME_PX + 0.1 * g.size), None)
        if twin is None:
            out.append(f)
        elif f.filled > twin.filled:                 # the filled one says the colour
            out[out.index(twin)] = f
    return out


def _stroke_groups(shapes: Sequence[Shape]) -> List[Shape]:
    """Markers made of strokes put back together: a '+' or 'x' saved as one path of several strokes is read as one
    object per stroke, so straight strokes of one colour and width that share a midpoint become one shape."""
    buckets: Dict[Tuple[int, int], List[Tuple[float, float, Shape]]] = {}
    for s in shapes:
        if s.stroke is None or s.fill is not None or len(s.paths) != 1 or len(s.paths[0]) != 2:
            continue
        (ax, ay), (bx, by) = s.paths[0]
        length = float(np.hypot(bx - ax, by - ay))
        if not MARKER_MIN <= length <= MARKER_MAX * 1.5:
            continue
        mx, my = (ax + bx) / 2, (ay + by) / 2
        buckets.setdefault((round(mx), round(my)), []).append((mx, my, s))
    out: List[Shape] = []
    used = set()
    for (kx, ky), items in buckets.items():
        for mx, my, s in items:
            if id(s) in used:
                continue
            group = [s]
            used.add(id(s))
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for nx, ny, t in buckets.get((kx + dx, ky + dy), []):
                        if id(t) not in used and abs(nx - mx) <= SAME_PX and abs(ny - my) <= SAME_PX \
                                and t.stroke == s.stroke and abs(t.width - s.width) <= 0.1:
                            group.append(t)
                            used.add(id(t))
            if len(group) >= 2:
                out.append(Shape(paths=[g.paths[0] for g in group], closed=[False] * len(group), fill=None,
                                 stroke=s.stroke, width=s.width))
    return out


def markers(shapes: Sequence[Shape], box: Optional[Box] = None, rgb: Optional[np.ndarray] = None) -> list:
    """Markers (auto_detect.Found, kind 'marker') whose centres are in `box` (None: anywhere): small closed shapes
    and small crosses, pluses and stars of straight strokes. Exact centres; colour, filled or open and shape from the
    path -- and with the page image (`rgb`), a marker the drawing says is filled but whose centre is light is open (a
    ring saved as an outer and an inner disc, over a white one)."""
    from parameter_extractor.digitizing.auto_detect import Found
    found = []
    for s in list(shapes) + _stroke_groups(shapes):
        x0, y0, x1, y1 = s.box
        w, h = x1 - x0, y1 - y0
        size = max(w, h)
        if not (MARKER_MIN <= size <= MARKER_MAX) or min(w, h) < 0.4 * size:
            continue
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if not _inside(cx, cy, box, size / 2):
            continue
        closed = [sp for sp, c in zip(s.paths, s.closed) if c and len(sp) >= 3]
        if closed and (s.fill is not None or s.stroke is not None):
            outline = max(closed, key=lambda sp: _area_centroid(sp)[0])
            if _roundness(outline) < MIN_ROUNDNESS:
                continue
            area, gx, gy = _area_centroid(outline)
            solid = s.fill is not None and not _light(s.fill)
            colour = s.fill if solid else (s.stroke or s.fill)
            if colour is None or (_light(colour) and not solid):
                continue                                         # a white shape: a gap drawn over something
            found.append(Found(x=cx, y=cy, kind="marker", color=tuple(float(c) for c in colour),
                               filled=1.0 if solid else 0.45, fill_ratio=area / max(w * h, 1e-9),
                               pointing=(gy - cy) / max(h, 1e-9), sideways=(gx - cx) / max(w, 1e-9),
                               size=size, box=(x0, y0, x1, y1)))
        elif s.stroke is not None and not closed:
            kind = _cross_kind(s, (x0, y0, x1, y1))
            if kind and not _light(s.stroke):
                found.append(Found(x=cx, y=cy, kind="marker", color=tuple(float(c) for c in s.stroke), filled=0.3,
                                   fill_ratio=0.0, size=size, box=(x0, y0, x1, y1), shape=kind))
    found = _merge_same(found)
    if rgb is not None:
        for f in found:
            if f.filled > 0.85 and f.size >= 5 and _light_centre(rgb, f.x, f.y):
                f.filled = 0.45
    return found


def _light_centre(rgb: np.ndarray, x: float, y: float) -> bool:
    """The page image's 3 x 3 pixels at (x, y) are light (their median)."""
    h, w = rgb.shape[:2]
    xi, yi = int(round(x)), int(round(y))
    if not (1 <= xi < w - 1 and 1 <= yi < h - 1):
        return False
    return float(np.median(rgb[yi - 1:yi + 2, xi - 1:xi + 2, :3].astype(float).mean(axis=2))) > 200


def similar_markers(shapes: Sequence[Shape], x: float, y: float, box: Optional[Box] = None,
                    reach: float = 8.0, rgb: Optional[np.ndarray] = None) -> Optional[list]:
    """The markers that look exactly like the one at (x, y): same shape, filled or open, colour and size. None when
    no marker is there."""
    from parameter_extractor.digitizing.auto_detect import _colour_distance, shape_of
    every = markers(shapes, rgb=rgb)
    here = [f for f in every if _inside(x, y, f.box, reach)]
    if not here:
        return None
    ex = min(here, key=lambda f: (f.x - x) ** 2 + (f.y - y) ** 2)
    return [f for f in every if _inside(f.x, f.y, box)
            and shape_of(f) == shape_of(ex) and (f.filled > 0.85) == (ex.filled > 0.85)
            and _colour_distance(f.color, ex.color) < 25 and abs(f.size - ex.size) <= max(0.6, 0.1 * ex.size)]


# ---- bars ---------------------------------------------------------------------------------------------------------

MIN_BAR_PX = 3.0


def _rects(shapes: Sequence[Shape], box: Box, sideways: bool = False) -> List[Tuple[Box, RGB]]:
    out: List[Tuple[Box, RGB]] = []
    l, t, r, b = box
    for s in shapes:
        if len(s.paths) != 1:
            continue
        sp = s.paths[0]
        if not s.rect:
            pts = sp[:-1] if len(sp) == 5 and np.allclose(sp[0], sp[-1], atol=0.3) else sp
            if len(pts) != 4 or not all(abs(p[0] - q[0]) <= 0.3 or abs(p[1] - q[1]) <= 0.3
                                        for p, q in zip(pts, np.roll(pts, -1, axis=0))):
                continue
        x0, y0, x1, y1 = s.box
        if x0 < l - 2 or x1 > r + 2 or y0 < t - 2 or y1 > b + 2:
            continue
        across, along = ((y1 - y0, x1 - x0) if sideways else (x1 - x0, y1 - y0))
        if across < MIN_BAR_PX or along < 0.5:
            continue
        if across > 0.6 * ((b - t) if sideways else (r - l)):      # a background, a legend's box
            continue
        colour = s.fill if s.fill is not None and not _light(s.fill) else s.stroke
        if colour is None or _light(colour):
            continue
        if any(abs(x0 - q[0][0]) <= SAME_PX and abs(x1 - q[0][2]) <= SAME_PX and abs(y0 - q[0][1]) <= SAME_PX
               and abs(y1 - q[0][3]) <= SAME_PX for q in out):
            continue                                 # its outline, drawn again
        out.append(((x0, y0, x1, y1), colour))
    return out


def bars(shapes: Sequence[Shape], box: Box, sideways: bool = False) -> list:
    """Bars (auto_detect.Found, kind 'bar') in a plot frame: rectangles standing on a common baseline (the point at
    their far end), or reaching the other way from it (a negative value); with `sideways`, bars growing to the right
    from a common left edge. A stack's upper segments are bars too, `level` 1, 2, ... (their value is measured from
    the segment below: DigitizedSeries.stacked)."""
    from parameter_extractor.digitizing.auto_detect import Found
    rects = _rects(shapes, box, sideways)
    if not rects:
        return []

    def ends(r):
        """(start, end, lo, hi): where a positive bar starts and ends on the value axis, its extent across it."""
        x0, y0, x1, y1 = r
        return (x0, x1, y0, y1) if sideways else (y1, y0, x0, x1)
    starts: Dict[int, int] = {}
    for r, _ in rects:
        starts[round(ends(r)[0])] = starts.get(round(ends(r)[0]), 0) + 1
    base, count = max(starts.items(), key=lambda kv: (kv[1], -kv[0] if sideways else kv[0]))
    edge = box[0] if sideways else box[3]
    if count < 2 and abs(base - edge) > 2:
        return []
    levels: Dict[int, int] = {}
    for i, (r, _) in enumerate(rects):
        start, end = ends(r)[:2]
        if abs(start - base) <= 1.5 or abs(end - base) <= 1.5 and abs(start - base) > 1:
            levels[i] = 0
    grown = True
    while grown:                                     # segments standing on a placed one: a stack
        grown = False
        for i, (r, _) in enumerate(rects):
            if i in levels:
                continue
            start, _end, lo, hi = ends(r)
            for j, lvl in list(levels.items()):
                _s, e_j, lo_j, hi_j = ends(rects[j][0])
                if abs(start - e_j) <= 1.5 and min(hi, hi_j) - max(lo, lo_j) >= 0.5 * (hi - lo):
                    levels[i], grown = lvl + 1, True
                    break
    out = []
    for i, (r, colour) in enumerate(rects):
        if i not in levels:
            continue
        start, end, lo, hi = ends(r)
        value_at = start if levels[i] == 0 and abs(end - base) <= 1.5 and abs(start - base) > 1 else end
        mid = (lo + hi) / 2
        x, y = (value_at, mid) if sideways else (mid, value_at)
        out.append(Found(x=x, y=y, kind="bar", color=tuple(float(c) for c in colour), size=hi - lo, box=r,
                         level=levels[i]))
    return out


# ---- box plots ----------------------------------------------------------------------------------------------------

def _box_from(shapes: Sequence[Shape], r: Box, segs: List[Segment]) -> Optional[Tuple[float, float, List]]:
    """(x, median y, [upper whisker end, box top, box bottom, lower whisker end]) for a rectangle with a median line
    across it -- an upright box plot's box -- or None."""
    x0, y0, x1, y1 = r
    w = x1 - x0
    medians = [g.pos for g in segs if not g.vertical and y0 + 1.0 < g.pos < y1 - 1.0
               and g.a <= x0 + 0.2 * w and g.b >= x1 - 0.2 * w]
    if not medians:
        return None
    cx = (x0 + x1) / 2
    near = [g for g in segs if g.vertical and abs(g.pos - cx) <= max(1.0, 0.1 * w)]
    top, bottom = y0, y1
    grown = True
    while grown:
        grown = False
        for g in near:
            if g.a < top - 0.5 and g.b >= top - 1.0:
                top, grown = g.a, True
            if g.b > bottom + 0.5 and g.a <= bottom + 1.0:
                bottom, grown = g.b, True
    return cx, medians[0], [top if top < y0 - 1 else None, y0, y1, bottom if bottom > y1 + 1 else None]


def boxes(shapes: Sequence[Shape], box: Box) -> list:
    """Box plots' boxes (auto_detect.Found, kind 'box') in a frame: the point at the median, `ends` the whiskers'
    ends and the box's edges (DigitizedPoint.box)."""
    from parameter_extractor.digitizing.auto_detect import Found
    segs = segments(shapes)
    out = []
    for r, colour in _rects(shapes, box):
        got = _box_from(shapes, r, segs)
        if got:
            cx, med, ends = got
            out.append(Found(x=cx, y=med, kind="box", color=tuple(float(c) for c in colour), size=r[2] - r[0],
                             box=r, ends=tuple(ends)))
    return out


def box_at(shapes: Sequence[Shape], x: float, y: float, reach: float) -> Optional[Tuple[float, float, List]]:
    """The box plot's box drawn where clicked: (x, median y, ends) as `_box_from`; None when there is none."""
    segs = segments(shapes)
    big = (-1e9, -1e9, 1e9, 1e9)
    for r, _ in _rects(shapes, big):
        if r[0] - reach <= x <= r[2] + reach and r[1] - reach <= y <= r[3] + reach:
            got = _box_from(shapes, r, segs)
            if got:
                return got
    return None


def detect(shapes: Sequence[Shape], box: Box, kind: str = "auto", sideways: bool = False,
           rgb: Optional[np.ndarray] = None) -> Tuple[list, str]:
    """As auto_detect.detect_points, from the shapes: (found, kind used); nothing found -> ([], kind). Box plots'
    boxes are found before markers ('boxes')."""
    if kind in ("auto", "bars"):
        found = bars(shapes, box, sideways)
        if kind == "bars" or sideways:
            return found, "bars"
        if len(found) >= 2:
            median = float(np.median([b.size for b in found]))
            if sum(0.7 * median <= b.size <= 1.3 * median for b in found) >= 2:
                return found, "bars"
    found = boxes(shapes, box)
    if found:
        return found, "boxes"
    return markers(shapes, box, rgb), "markers"


# ---- error bars ---------------------------------------------------------------------------------------------------

def error_bars(shapes: Sequence[Shape], box: Box, found: Sequence) -> Dict[int, Tuple[Optional[float], Optional[float]]]:
    """{index in found: (upper end's y, lower end's y)} from the straight vertical lines through each marker or a
    bar's top; an end that doesn't reach past the marker is None. Lines across most of the frame (gridlines) don't
    count."""
    height = box[3] - box[1]
    segs = [s for s in segments(shapes) if s.vertical and s.b - s.a < 0.9 * height
            and box[0] - 2 <= s.pos <= box[2] + 2]
    out: Dict[int, Tuple[Optional[float], Optional[float]]] = {}
    for i, f in enumerate(found):
        tol = max(0.8, 0.08 * f.size)
        near = [s for s in segs if abs(s.pos - f.x) <= tol]
        if not near:
            continue
        if f.kind == "bar":
            edge_hi = edge_lo = f.y
        else:
            edge_hi, edge_lo = f.box[1], f.box[3]
        lo_y, hi_y = edge_hi, edge_lo
        grown = True
        while grown:
            grown = False
            for s in near:
                if s.a <= hi_y + 1.0 and s.b >= lo_y - 1.0 and (s.a < lo_y or s.b > hi_y):
                    lo_y, hi_y, grown = min(lo_y, s.a), max(hi_y, s.b), True
        top = lo_y if lo_y < edge_hi - 1.0 else None
        bottom = hi_y if hi_y > edge_lo + 1.0 else None
        if top is not None or bottom is not None:
            out[i] = (top, bottom)
    return out


def x_error_bars(shapes: Sequence[Shape], box: Box, found: Sequence) -> Dict[int, Tuple[Optional[float], Optional[float]]]:
    """{index in found: (left end's x, right end's x)} from the straight horizontal lines through each marker; an end
    that doesn't reach past the marker is None. Lines across most of the frame don't count."""
    width = box[2] - box[0]
    segs = [s for s in segments(shapes) if not s.vertical and s.b - s.a < 0.9 * width
            and box[1] - 2 <= s.pos <= box[3] + 2]
    out: Dict[int, Tuple[Optional[float], Optional[float]]] = {}
    for i, f in enumerate(found):
        if f.kind != "marker":
            continue
        tol = max(0.8, 0.08 * f.size)
        near = [s for s in segs if abs(s.pos - f.y) <= tol]
        if not near:
            continue
        edge_l, edge_r = f.box[0], f.box[2]
        lo_x, hi_x = edge_l, edge_r
        grown = True
        while grown:
            grown = False
            for s in near:
                if s.a <= hi_x + 1.0 and s.b >= lo_x - 1.0 and (s.a < lo_x or s.b > hi_x):
                    lo_x, hi_x, grown = min(lo_x, s.a), max(hi_x, s.b), True
        left = lo_x if lo_x < edge_l - 1.0 else None
        right = hi_x if hi_x > edge_r + 1.0 else None
        if left is not None or right is not None:
            out[i] = (left, right)
    return out


# ---- axes ---------------------------------------------------------------------------------------------------------

def axis_line(shapes: Sequence[Shape], frame: Box, side: str, reach: float = 5.0) -> Optional[float]:
    """The exact y (bottom / top) or x (left / right) of the axis line drawn along a frame's side, if one is."""
    l, t, r, b = frame
    horizontal = side in ("bottom", "top")
    want = {"bottom": b, "top": t, "left": l, "right": r}[side]
    span = (r - l) if horizontal else (b - t)
    best = None
    for s in segments(shapes):
        if s.vertical == horizontal or s.b - s.a < 0.5 * span or abs(s.pos - want) > reach:
            continue
        if best is None or abs(s.pos - want) < abs(best - want):
            best = s.pos
    return best


def ticks(shapes: Sequence[Shape], frame: Box, side: str) -> List[float]:
    """Positions of the tick marks on one side of a frame: x for bottom / top, y for left / right -- short lines
    across the axis line, pointing in or out."""
    l, t, r, b = frame
    horizontal = side in ("bottom", "top")
    line = axis_line(shapes, frame, side)
    if line is None:
        line = {"bottom": b, "top": t, "left": l, "right": r}[side]
    lo, hi = (l, r) if horizontal else (t, b)
    out: List[float] = []
    for s in segments(shapes):
        if s.vertical != horizontal or s.b - s.a > TICK_MAX or not (lo - 1.5 <= s.pos <= hi + 1.5):
            continue
        if min(abs(s.a - line), abs(s.b - line)) <= 1.5 or s.a - 1.5 <= line <= s.b + 1.5:
            if not any(abs(s.pos - p) <= 0.3 for p in out):
                out.append(s.pos)
    return sorted(out)


def snap_calibration(shapes: Sequence[Shape], axis: str, x: float, y: float,
                     reach: float) -> Tuple[float, float]:
    """A calibration click moved onto the drawn tick mark or gridline next to it (along the axis) and onto the axis
    line (across it), where they are within `reach`; unchanged where nothing is."""
    vertical_marks = axis == "x"
    along, across = (x, y) if vertical_marks else (y, x)
    best_along = best_across = None
    for s in segments(shapes):
        if s.vertical == vertical_marks:            # a tick or gridline of this axis
            if abs(s.pos - along) <= reach and s.a - reach <= across <= s.b + reach:
                if best_along is None or abs(s.pos - along) < abs(best_along - along):
                    best_along = s.pos
        elif s.b - s.a >= 4 * reach and abs(s.pos - across) <= reach and s.a - reach <= along <= s.b + reach:
            if best_across is None or abs(s.pos - across) < abs(best_across - across):
                best_across = s.pos              # the axis line itself
    along = along if best_along is None else best_along
    across = across if best_across is None else best_across
    return (along, across) if vertical_marks else (across, along)


def snap_point(shapes: Sequence[Shape], x: float, y: float, reach: float) -> Optional[Tuple[float, float]]:
    """A click on a drawn marker moved to its exact centre, or one at a bar's top edge to the middle of that
    edge; None when nothing drawn is there."""
    here = [f for f in markers(shapes) if _inside(x, y, f.box, reach * 0.5)]
    if here:
        f = min(here, key=lambda f: (f.x - x) ** 2 + (f.y - y) ** 2)
        return f.x, f.y
    for s in shapes:
        solid = s.fill is not None and not _light(s.fill)
        outline = s.fill is None and s.stroke is not None and not _light(s.stroke)
        if len(s.paths) != 1 or not (solid or outline and s.rect):
            continue
        x0, y0, x1, y1 = s.box
        if x1 - x0 >= MIN_BAR_PX and y1 - y0 > reach and x0 <= x <= x1 and abs(y - y0) <= reach * 0.5:
            return (x0 + x1) / 2, y0
    return None


# ---- curves -------------------------------------------------------------------------------------------------------

@dataclass
class Curve:
    pts: np.ndarray              # (n, 2) page pixels, in drawing order
    color: Optional[RGB]
    width: float = 1.0
    dashed: bool = False
    source: str = "drawing"      # 'drawing' (the PDF's path) or 'image' (traced by colour)
    # a line drawn as a thin filled outline (how some illustration programs save strokes): its thickness, pixels;
    # `pts` is then the outline, and the line runs midway between its two edges
    outline: float = 0.0


def _straight_axis_line(sp: np.ndarray) -> bool:
    return bool(np.ptp(sp[:, 0]) <= 0.3 or np.ptp(sp[:, 1]) <= 0.3)


def curves(shapes: Sequence[Shape], box: Optional[Box] = None) -> List[Curve]:
    """The lines drawn in a plot (stroked, open, not markers, not axis-aligned rules), each piece joined to the
    next of the same style where one ends at the other's start."""
    pieces: List[Curve] = []
    for s in shapes:
        if s.fill is not None and not _light(s.fill) and len(s.paths) == 1 and s.closed[0] and not s.rect:
            sp = s.paths[0]
            ext = max(np.ptp(sp[:, 0]), np.ptp(sp[:, 1]))
            perimeter = float(np.hypot(*np.diff(sp, axis=0).T).sum())
            thick = 2 * _area_centroid(sp)[0] / max(perimeter, 1e-9)
            # a rule, a frame's edge -- or an axis saved with its tick marks: most of it on one straight line
            straight = min(np.ptp(sp[:, 0]), np.ptp(sp[:, 1])) <= 3 * thick + 0.5 or any(
                np.mean(np.abs(sp[:, k] - np.median(sp[:, k])) <= thick + 1.0) >= 0.7 for k in (0, 1))
            lo, hi = sp.min(axis=0), sp.max(axis=0)          # a frame or box: nearly all of it on its own edges
            on_edges = (np.abs(sp - lo) <= thick + 1.0).any(axis=1) | (np.abs(sp - hi) <= thick + 1.0).any(axis=1)
            straight = straight or float(np.mean(on_edges)) >= 0.9
            if ext >= OUTLINE_MIN_PX and thick <= OUTLINE_MAX_THICK and not straight and \
                    (box is None or any(_inside(px, py, box, 2) for px, py in sp)):
                pieces.append(Curve(sp.copy(), s.fill, 2 * thick, outline=thick))
            continue
        if s.stroke is None or s.fill is not None and not _light(s.fill) and all(s.closed):
            continue
        for sp, closed in zip(s.paths, s.closed):
            if len(sp) < 2:
                continue
            ext = max(np.ptp(sp[:, 0]), np.ptp(sp[:, 1]))
            if closed and ext <= MARKER_MAX or ext < MARKER_MAX / 6 or _straight_axis_line(sp):
                continue                          # a marker's outline, a tick, a gridline
            if box is not None and not any(_inside(px, py, box, 2) for px, py in sp):
                continue
            pieces.append(Curve(sp.copy(), s.stroke, s.width, s.dashed))
    joined: List[Curve] = []
    for c in pieces:
        last = joined[-1] if joined else None
        if last is not None and not c.outline and not last.outline and last.color == c.color and abs(last.width - c.width) <= 0.1 \
                and last.dashed == c.dashed and float(np.hypot(*(last.pts[-1] - c.pts[0]))) <= 1.0:
            last.pts = np.concatenate([last.pts, c.pts[1:]])
        else:
            joined.append(c)
    return joined


def _distance_to(pts: np.ndarray, x: float, y: float) -> float:
    a, b = pts[:-1], pts[1:]
    d = b - a
    length2 = (d ** 2).sum(axis=1)
    t = np.clip(((x - a[:, 0]) * d[:, 0] + (y - a[:, 1]) * d[:, 1]) / np.maximum(length2, 1e-12), 0, 1)
    px, py = a[:, 0] + t * d[:, 0], a[:, 1] + t * d[:, 1]
    return float(np.sqrt(((px - x) ** 2 + (py - y) ** 2).min()))


OUTLINE_MIN_PX = 15.0        # a filled outline at least this long and
OUTLINE_MAX_THICK = 4.5      # at most this thick (twice its area over its perimeter) is a line


def curve_at(shapes: Sequence[Shape], x: float, y: float, reach: float, box: Optional[Box] = None) -> Optional[Curve]:
    """The drawn curve passing nearest (x, y), within `reach`."""
    best = None
    for c in curves(shapes, box):
        d = _distance_to(c.pts, x, y)
        if d <= reach and (best is None or d < best[0]):
            best = (d, c)
    return best[1] if best else None


def crossings(pts: np.ndarray, x: float, outline: float = 0.0) -> List[float]:
    """The curve's y wherever it passes x (linear between its vertices). An outline (`outline`: its thickness):
    the middle of each pair of edges that close together."""
    if outline:
        edges = sorted(crossings(pts, x))
        out, i = [], 0
        while i + 1 < len(edges):
            if edges[i + 1] - edges[i] <= 3 * outline + 1.0:
                out.append((edges[i] + edges[i + 1]) / 2)
                i += 2
            else:
                i += 1
        return out
    out = []
    for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:]):
        if x0 == x1:
            if x0 == x:
                out.append((y0 + y1) / 2)
            continue
        if min(x0, x1) <= x <= max(x0, x1):
            out.append(y0 + (y1 - y0) * (x - x0) / (x1 - x0))
    return out


def sample_at(curve: Curve, xs: Sequence[float], near_y: Optional[float] = None) -> List[Tuple[float, float]]:
    """Points of the curve at these x positions (pixels); where it passes one more than once, the crossing
    nearest the previous point (the first: nearest `near_y`). x positions it doesn't reach are left out."""
    out: List[Tuple[float, float]] = []
    prev = near_y
    for x in xs:
        ys = crossings(curve.pts, x, curve.outline)
        if not ys:
            continue
        y = ys[0] if prev is None else min(ys, key=lambda v: abs(v - prev))
        out.append((float(x), float(y)))
        prev = y
    return out


def evenly(pts: np.ndarray, n: int) -> List[float]:
    """n x positions spread evenly over the curve's extent, its two ends included."""
    lo, hi = float(pts[:, 0].min()), float(pts[:, 0].max())
    if n <= 1 or hi - lo < 1e-9:
        return [lo]
    return [lo + (hi - lo) * i / (n - 1) for i in range(n)]


def vertices(curve: Curve, near_y: Optional[float] = None) -> List[Tuple[float, float]]:
    """The curve's own vertices (a drawn line's data points, when it was plotted point to point); an outline's
    line at each of its vertices' x."""
    if curve.outline:
        return sample_at(curve, sorted(set(round(float(x), 2) for x in curve.pts[:, 0])), near_y)
    out: List[Tuple[float, float]] = []
    for x, y in curve.pts:
        if not out or abs(out[-1][0] - x) > 1e-6 or abs(out[-1][1] - y) > 1e-6:
            out.append((float(x), float(y)))
    return out


# ---- tracing a curve in the image ---------------------------------------------------------------------------------

TRACE_COLOUR_TOL = 70        # colour distance (0-441) from the clicked line's colour
TRACE_MAX_GAP = 14           # columns: a gap this wide (a dash, a marker in another colour) is crossed
TRACE_MAX_JUMP = 6           # pixels a line moves between neighbouring columns (more across a gap)


def _line_colour(rgb: np.ndarray, x: int, y: int, reach: int = 4) -> Optional[np.ndarray]:
    from parameter_extractor.digitizing.auto_detect import ink_mask
    y0, x0 = max(y - reach, 0), max(x - reach, 0)
    patch = rgb[y0:y + reach + 1, x0:x + reach + 1].astype(int)
    ink = ink_mask(patch.astype(np.uint8))
    if not ink.any():
        return None
    ys, xs = np.nonzero(ink)
    k = int(np.argmin((ys + y0 - y) ** 2 + (xs + x0 - x) ** 2))
    return patch[ys[k], xs[k]]


def trace_image(rgb: np.ndarray, box: Box, x: float, y: float) -> Optional[Curve]:
    """A curve followed through the page image from a click on it: the clicked line's colour, column by column to
    the left and right, keeping to the run of that colour nearest the last one (dashes and markers in another
    colour crossed up to TRACE_MAX_GAP columns). None when the click isn't on a line."""
    ix, iy = int(round(x)), int(round(y))
    colour = _line_colour(rgb, ix, iy)
    if colour is None:
        return None
    l, t, r, b = (int(round(v)) for v in box)
    l, t = max(l, 0), max(t, 0)
    r, b = min(r, rgb.shape[1] - 1), min(b, rgb.shape[0] - 1)
    region = rgb[t:b + 1, l:r + 1].astype(int)
    dist = np.sqrt(((region - colour[None, None, :]) ** 2).sum(axis=2))
    lum = region.mean(axis=2)
    mask = (dist <= TRACE_COLOUR_TOL) & (lum < 235)
    if not (l <= ix <= r):
        return None

    def runs(col: int) -> List[float]:
        c = mask[:, col - l]
        out, start = [], None
        for i, v in enumerate(np.append(c, False)):
            if v and start is None:
                start = i
            elif not v and start is not None:
                out.append(t + (start + i - 1) / 2)
                start = None
        return out

    def walk(step: int, y0: float) -> List[Tuple[float, float]]:
        pts, prev, gap = [], y0, 0
        col = ix + step
        while l <= col <= r:
            near = [c for c in runs(col) if abs(c - prev) <= TRACE_MAX_JUMP + 2 * gap]
            if near:
                prev = min(near, key=lambda c: abs(c - prev))
                pts.append((float(col), prev))
                gap = 0
            else:
                gap += 1
                if gap > TRACE_MAX_GAP:
                    break
            col += step
        return pts

    start = [c for c in runs(ix) if abs(c - iy) <= TRACE_MAX_JUMP]
    if not start:
        return None
    y0 = min(start, key=lambda c: abs(c - iy))
    pts = list(reversed(walk(-1, y0))) + [(float(ix), y0)] + walk(1, y0)
    if len(pts) < 3:
        return None
    return Curve(np.asarray(pts, dtype=float), tuple(int(c) for c in colour), source="image")


def snap_vertex(shapes: Sequence[Shape], x: float, y: float, reach: float) -> Tuple[float, float]:
    """A click onto the nearest drawn vertex (a ternary diagram's corner) within `reach`; unchanged when none is."""
    best, where = reach * reach, (x, y)
    for s in shapes:
        x0, y0, x1, y1 = s.box
        if x1 < x - reach or x0 > x + reach or y1 < y - reach or y0 > y + reach:
            continue
        for path in s.paths:
            pts = np.asarray(path, dtype=float)
            d = (pts[:, 0] - x) ** 2 + (pts[:, 1] - y) ** 2
            i = int(np.argmin(d))
            if d[i] < best:
                best, where = float(d[i]), (float(pts[i, 0]), float(pts[i, 1]))
    return where
