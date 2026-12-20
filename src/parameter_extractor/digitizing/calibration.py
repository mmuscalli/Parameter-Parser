"""
Pixel -> data-value conversion for a digitized plot panel.

The user marks two points on the x axis (X1, X2) and two on the y axis
(Y1, Y2) and types their values, as in PlotDigitizer. Each axis is read
independently: the x value comes from projecting the point onto the line
X1->X2, the y value from projecting it onto Y1->Y2. That stays correct for
scans that are rotated (both axes turn together), and -- unlike treating the
two marker lines as a skewed coordinate system, which this replaced -- a Y
marker clicked a few pixels off the axis doesn't make x drift as the cursor
moves vertically (seen on truman2024). A log axis interpolates in
log10 space.
"""
from __future__ import annotations
import math
from typing import Optional, Tuple

from parameter_extractor.schemas.figures import AxisCalibration, CalibrationPoint, DigitizedPanel


class CalibrationError(ValueError):
    pass


def _fraction_along(origin, direction, point) -> float:
    """How far `point` lies along origin->origin+direction (0 at origin, 1 at the
    end), by perpendicular projection onto that line."""
    dx, dy = direction
    return ((point[0] - origin[0]) * dx + (point[1] - origin[1]) * dy) / (dx * dx + dy * dy)


def _interp(frac: float, v1: float, v2: float, log: bool) -> float:
    if log:
        return 10 ** (math.log10(v1) + frac * (math.log10(v2) - math.log10(v1)))
    return v1 + frac * (v2 - v1)


def _check(cal: AxisCalibration, axis: str) -> None:
    if not cal.complete():
        if cal.log and cal.p1 and cal.p2 and ((cal.p1.value or 0) <= 0 or (cal.p2.value or 0) <= 0):
            raise CalibrationError(f"Log-scale {axis} axis needs positive reference values.")
        raise CalibrationError(f"The {axis} axis isn't calibrated yet: mark two points on it and "
                               f"enter two different values.")


def pixel_to_data(panel: DigitizedPanel, px: float, py: float) -> Tuple[float, float]:
    """Axis values (as read off the plot, before any multiplier) at a pixel."""
    xc, yc = panel.x_cal, panel.y_cal
    _check(xc, "x")
    _check(yc, "y")
    ex = (xc.p2.px - xc.p1.px, xc.p2.py - xc.p1.py)
    ey = (yc.p2.px - yc.p1.px, yc.p2.py - yc.p1.py)
    lx, ly = math.hypot(*ex), math.hypot(*ey)
    if lx < 1e-6 or ly < 1e-6:
        raise CalibrationError(f"The two {'X' if lx < 1e-6 else 'Y'} reference points are at the same "
                               f"place -- put them far apart on the axis.")
    if abs(ex[0] * ey[0] + ex[1] * ey[1]) / (lx * ly) > 0.9:
        raise CalibrationError("The x and y axis reference points run in the same direction -- set the "
                               "X points along the x axis and the Y points along the y axis.")
    s = _fraction_along((xc.p1.px, xc.p1.py), ex, (px, py))
    t = _fraction_along((yc.p1.px, yc.p1.py), ey, (px, py))
    return (_interp(s, xc.p1.value, xc.p2.value, xc.log),
            _interp(t, yc.p1.value, yc.p2.value, yc.log))


def pixel_to_y(panel: DigitizedPanel, px: float, py: float) -> float:
    """The y value alone, for a plot whose x axis isn't numeric (bars of categories: Riggi2023)."""
    yc = panel.y_cal
    _check(yc, "y")
    ey = (yc.p2.px - yc.p1.px, yc.p2.py - yc.p1.py)
    if math.hypot(*ey) < 1e-6:
        raise CalibrationError("The two Y reference points are at the same place -- put them far apart on the axis.")
    return _interp(_fraction_along((yc.p1.px, yc.p1.py), ey, (px, py)), yc.p1.value, yc.p2.value, yc.log)


def _fraction_of(value: float, v1: float, v2: float, log: bool) -> float:
    if log:
        return (math.log10(value) - math.log10(v1)) / (math.log10(v2) - math.log10(v1))
    return (value - v1) / (v2 - v1)


def is_categorical(panel: DigitizedPanel) -> bool:
    """An x axis of categories (bars): marked so, or with no column and no x calibration."""
    return bool(getattr(panel.x, "categorical", False)) or (not panel.x.column and not panel.x_cal.complete())


def rounded(value: float, decimals: Optional[int], log: bool = False) -> float:
    """A value rounded to an axis's precision. On a log axis, whose values span decades, `decimals` places would
    turn small values into 0 (Imai1998 Fig. 3: 0.003 mM on a 0.001-10 mM axis rounded to 0.00, and log10(0) stopped
    the figure -- 2026-11-14): there it means decimals + 1 significant figures, and a value that would still round
    to 0 or below keeps its exact value."""
    if decimals is None:
        return value
    if log:
        if value <= 0:
            return value
        digits = decimals + 1 - int(math.floor(math.log10(abs(value)))) - 1
        out = round(value, digits)
        return out if out > 0 else value
    return round(value, decimals)


def _snapped_fraction(t: float, cal: AxisCalibration, decimals: Optional[int], whole_px: float,
                      length: float) -> float:
    """The fraction along an axis for its value rounded: to a whole number when that is within `whole_px` pixels,
    else to `decimals`."""
    value = _interp(t, cal.p1.value, cal.p2.value, cal.log)
    if whole_px and not (cal.log and round(value) <= 0):
        t_whole = _fraction_of(round(value), cal.p1.value, cal.p2.value, cal.log)
        if abs(t_whole - t) * length <= whole_px:
            return t_whole
    return t if decimals is None else _fraction_of(rounded(value, decimals, cal.log), cal.p1.value, cal.p2.value,
                                                   cal.log)


def snap(panel: DigitizedPanel, px: float, py: float) -> Tuple[float, float]:
    """The pixel whose axis values are this pixel's, rounded to each axis's `decimals` (
    a click at x = 1.018 on an integer axis lands on 1). Unchanged where an axis has no rounding or isn't
    calibrated. Each axis is a projection, so the new pixel solves both projections at once; a category
    axis isn't rounded (the point only moves along y)."""
    xd, yd = panel.x.decimals, panel.y.decimals
    xw, yw = getattr(panel.x, "whole_within_px", 0.0), getattr(panel.y, "whole_within_px", 0.0)
    yc = panel.y_cal
    if yd is None and xd is None and not xw and not yw or not yc.complete():
        return px, py
    ey = (yc.p2.px - yc.p1.px, yc.p2.py - yc.p1.py)
    t = _fraction_along((yc.p1.px, yc.p1.py), ey, (px, py))
    t_new = _snapped_fraction(t, yc, yd, yw, math.hypot(*ey))
    xc = panel.x_cal
    if is_categorical(panel) or not xc.complete():
        return px + (t_new - t) * ey[0], py + (t_new - t) * ey[1]
    ex = (xc.p2.px - xc.p1.px, xc.p2.py - xc.p1.py)
    s = _fraction_along((xc.p1.px, xc.p1.py), ex, (px, py))
    s_new = _snapped_fraction(s, xc, xd, xw, math.hypot(*ex))
    # (q - X1).ex = s_new |ex|^2 and (q - Y1).ey = t_new |ey|^2: two linear equations for q
    a1, b1 = ex
    c1 = s_new * (a1 * a1 + b1 * b1) + a1 * xc.p1.px + b1 * xc.p1.py
    a2, b2 = ey
    c2 = t_new * (a2 * a2 + b2 * b2) + a2 * yc.p1.px + b2 * yc.p1.py
    det = a1 * b2 - a2 * b1
    if abs(det) < 1e-9:
        return px, py
    return (c1 * b2 - c2 * b1) / det, (a1 * c2 - a2 * c1) / det


def try_pixel_to_data(panel: DigitizedPanel, px: float, py: float) -> Optional[Tuple[float, float]]:
    try:
        return pixel_to_data(panel, px, py)
    except CalibrationError:
        return None


def read_values(panel: DigitizedPanel, px: float, py: float) -> Optional[Tuple[Optional[float], float]]:
    """(x, y) at a pixel -- x None on a category axis, which needs no x calibration -- or None if the axes the
    panel uses aren't calibrated. Every reader of clicked points goes through this (Riggi2023, 2026-11-12: the save
    check asked for an x calibration on a bar chart)."""
    if is_categorical(panel):
        try:
            return None, pixel_to_y(panel, px, py)
        except CalibrationError:
            return None
    return try_pixel_to_data(panel, px, py)


def axis_value(cal: AxisCalibration, px: float, py: float) -> Optional[float]:
    """The value one axis's two markers give at a pixel (projected onto their line); None while they aren't
    complete."""
    if not cal.complete():
        return None
    e = (cal.p2.px - cal.p1.px, cal.p2.py - cal.p1.py)
    if math.hypot(*e) < 1e-6:
        return None
    return _interp(_fraction_along((cal.p1.px, cal.p1.py), e, (px, py)), cal.p1.value, cal.p2.value, cal.log)


def misreading(cal: AxisCalibration, printed: float, read: float) -> Optional[float]:
    """How far a value read with the markers is from the value printed there, as a share of the markers' span (in
    log space on a log axis); None when it can't be told."""
    if not cal.complete():
        return None
    try:
        if cal.log:
            if printed <= 0 or read <= 0:
                return None
            span = abs(math.log10(cal.p2.value) - math.log10(cal.p1.value))
            return abs(math.log10(read) - math.log10(printed)) / span if span else None
        span = abs(cal.p2.value - cal.p1.value)
        return abs(read - printed) / span if span else None
    except (ValueError, ZeroDivisionError):
        return None


# a third tick read within this share of the markers' span agrees with them
TICK_TOLERANCE = 0.02


def tick_check(cal: AxisCalibration, numbers, reach: float = 60.0) -> Optional[Tuple[int, int, Optional[tuple]]]:
    """The axis's other printed tick numbers read with its two markers: (agreeing, compared, worst) -- worst
    (printed, read, share off) the number that disagrees most -- or None when the markers aren't complete or no
    other number lies along the axis. `numbers`: (x, y, value) of the figure's printed numbers, in page-image pixels;
    one belongs to the axis when it lies beside the markers' line (within `reach` pixels, or 15 % of their span)
    and between them or a little beyond, and isn't one of the markers' own values."""
    if not cal.complete():
        return None
    e = (cal.p2.px - cal.p1.px, cal.p2.py - cal.p1.py)
    length = math.hypot(*e)
    if length < 1e-6:
        return None
    limit = max(reach, 0.15 * length)
    agreeing, compared, worst = 0, 0, None
    for x, y, value in numbers:
        if value in (cal.p1.value, cal.p2.value) or (cal.log and value <= 0):
            continue
        f = _fraction_along((cal.p1.px, cal.p1.py), e, (x, y))
        if not -0.15 <= f <= 1.15:
            continue
        across = abs((x - cal.p1.px) * e[1] - (y - cal.p1.py) * e[0]) / length
        if across > limit:
            continue
        read = _interp(f, cal.p1.value, cal.p2.value, cal.log)
        off = misreading(cal, value, read)
        if off is None:
            continue
        compared += 1
        if off <= TICK_TOLERANCE:
            agreeing += 1
        elif worst is None or off > worst[2]:
            worst = (value, read, off)
    return (agreeing, compared, worst) if compared else None


# ---- ternary diagrams ----------------------------------------------------------------------------------------------

def ternary_complete(panel: DigitizedPanel) -> bool:
    corners = list(getattr(panel, "corners", None) or [])
    return (bool(getattr(panel, "ternary", False)) and len(corners) == 3 and all(
        c is not None and c.value is not None and c.value != 0 for c in corners))


def ternary_axes(corners) -> Optional[Tuple[AxisCalibration, AxisCalibration]]:
    """The x and y calibrations a ternary diagram's corners give: component A along the altitude from side BC (0)
    to corner A (its value there), component B likewise -- the projection onto that line is the component's share,
    so the plain two-marker reading gives it exactly. None for corners in a line."""
    if len(corners) != 3 or any(c is None or c.value is None for c in corners):
        return None
    out = []
    for i in (0, 1):
        apex, b, c = corners[i], corners[(i + 1) % 3], corners[(i + 2) % 3]
        dx, dy = c.px - b.px, c.py - b.py
        d2 = dx * dx + dy * dy
        if d2 < 1e-9:
            return None
        t = ((apex.px - b.px) * dx + (apex.py - b.py) * dy) / d2
        foot = (b.px + t * dx, b.py + t * dy)
        if math.hypot(apex.px - foot[0], apex.py - foot[1]) < 1e-6:
            return None
        out.append(AxisCalibration(p1=CalibrationPoint(px=foot[0], py=foot[1], value=0.0),
                                   p2=CalibrationPoint(px=apex.px, py=apex.py, value=apex.value)))
    return out[0], out[1]


def ternary_values(panel: DigitizedPanel, px: float, py: float) -> Optional[Tuple[float, float, float]]:
    """A point's three components (A, B, C) on a ternary diagram; None until its corners are placed with values."""
    if not ternary_complete(panel):
        return None
    axes = ternary_axes(panel.corners)
    if axes is None:
        return None
    a, b = (_interp(_fraction_along((cal.p1.px, cal.p1.py), (cal.p2.px - cal.p1.px, cal.p2.py - cal.p1.py),
                                    (px, py)), 0.0, cal.p2.value, False) for cal in axes)
    ca, cb, cc = (c.value for c in panel.corners)
    return a, b, cc * (1.0 - a / ca - b / cb)


def apply_ternary(panel: DigitizedPanel) -> bool:
    """A ternary panel's x and y calibrations set from its corners (x = A, y = B); False while incomplete."""
    if not ternary_complete(panel):
        return False
    axes = ternary_axes(panel.corners)
    if axes is None:
        return False
    panel.x_cal, panel.y_cal = (cal.model_copy(update={"log": False}) for cal in axes)
    return True


# ---- colour scales -------------------------------------------------------------------------------------------------

def sample_colour(rgb, px: float, py: float, radius: int = 1) -> Optional[Tuple[int, int, int]]:
    """The median colour of the (2 radius + 1)² pixels around a point of an RGB image array."""
    import numpy as np
    h, w = rgb.shape[:2]
    x, y = int(round(px)), int(round(py))
    if not (0 <= x < w and 0 <= y < h):
        return None
    patch = rgb[max(0, y - radius):y + radius + 1, max(0, x - radius):x + radius + 1].reshape(-1, 3)
    return tuple(int(v) for v in np.median(patch, axis=0))


def sample_scale(rgb, p1, p2, n: int = 64) -> list:
    """The colours along a colour bar from p1 to p2: n samples, each the median of a few pixels across the bar."""
    out = []
    for i in range(n):
        t = i / (n - 1)
        c = sample_colour(rgb, p1.px + t * (p2.px - p1.px), p1.py + t * (p2.py - p1.py), 1)
        if c is not None:
            out.append(c)
    return out


# a colour farther than this from every colour of the bar (RGB distance) isn't on the scale
COLOUR_REACH = 60.0


def colour_value(scale, rgb) -> Optional[float]:
    """The value a colour stands for on a calibrated colour scale (between the two samples nearest it), or None
    when the colour isn't on the scale."""
    if rgb is None or not scale.complete():
        return None
    cols = [tuple(float(v) for v in c) for c in scale.colors]
    target = tuple(float(v) for v in rgb)

    def d2(a, b):
        return sum((x - y) ** 2 for x, y in zip(a, b))
    best, where = None, 0.0
    for i in range(len(cols) - 1):                   # the nearest point on each segment between two samples
        a, b = cols[i], cols[i + 1]
        ab = tuple(y - x for x, y in zip(a, b))
        n2 = sum(v * v for v in ab)
        t = 0.0 if n2 < 1e-9 else max(0.0, min(1.0, sum((p - x) * v for p, x, v in zip(target, a, ab)) / n2))
        dist = d2(target, tuple(x + t * v for x, v in zip(a, ab)))
        if best is None or dist < best:
            best, where = dist, (i + t) / (len(cols) - 1)
    if best is None or best > COLOUR_REACH ** 2:
        return None
    return _interp(where, scale.p1.value, scale.p2.value, scale.log)


# ---- reading resolution ---------------------------------------------------------------------------------------------

def resolution(cal: AxisCalibration, pixels: float = 0.5) -> Optional[float]:
    """How much of an axis's value `pixels` of the page image span (half a pixel: what a click can't tell apart);
    None for an uncalibrated or log axis (there it is relative, not absolute)."""
    if not cal.complete() or cal.log:
        return None
    length = math.hypot(cal.p2.px - cal.p1.px, cal.p2.py - cal.p1.py)
    return abs(cal.p2.value - cal.p1.value) * pixels / length if length > 1e-6 else None
