"""
Peaks of a spectrum or chromatogram (mass spectra, chromatograms, IR / UV-vis / Raman spectra): the trace is read as
its upper envelope -- for each pixel column, the highest pixel of the trace's colour inside the plot's frame -- so a
noisy line, a stick spectrum (one vertical line per m/z) and a smooth curve read alike, without following the line.
Peaks are the envelope's local maxima that stand out by a share of the tallest peak (their prominence: the height
above the higher of the two lowest points between them and a taller peak on each side) and lie apart by a minimum
distance. Each peak's area is the envelope above the line joining its two bases.

Everything here works in page-image pixels (y down); the caller converts to axis values. A figure drawn as vector
shapes can refine each peak's top onto the drawn vertex (`refine`).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import numpy as np

Box = Tuple[float, float, float, float]


@dataclass
class Peak:
    px: float                   # position (page pixels)
    py: float                   # top
    base_py: float              # the line under the peak, at its position (the higher of its two bases)
    prominence: float           # pixels
    left: int                   # the bases' columns (indices into the envelope)
    right: int
    area_px: float = 0.0        # pixels²: the envelope above the line joining the bases


def trace_colour(rgb: np.ndarray, x: float, y: float, reach: int = 4) -> Optional[Tuple[int, int, int]]:
    """The colour of the trace clicked: the darkest / most saturated pixel near the click (a click rarely lands on
    a 1-pixel line); None when there is only background there."""
    h, w = rgb.shape[:2]
    x0, x1 = max(0, int(x) - reach), min(w, int(x) + reach + 1)
    y0, y1 = max(0, int(y) - reach), min(h, int(y) + reach + 1)
    patch = rgb[y0:y1, x0:x1].reshape(-1, 3).astype(float)
    if patch.size == 0:
        return None
    ink = 255 * 3 - patch.sum(axis=1) + (patch.max(axis=1) - patch.min(axis=1)) * 2
    i = int(np.argmax(ink))
    if ink[i] < 120:
        return None
    return tuple(int(v) for v in patch[i])


def _matches(rgb: np.ndarray, colour, tol: float) -> np.ndarray:
    diff = rgb.astype(np.int32) - np.array(colour, dtype=np.int32)
    return (diff * diff).sum(axis=2) <= tol * tol


def envelope(rgb: np.ndarray, box: Box, colour, tol: float = 60.0,
             exclude: Sequence[Box] = ()) -> Tuple[np.ndarray, np.ndarray]:
    """(columns, top pixel per column) of the trace of `colour` inside `box` (l, t, r, b); columns where the trace
    isn't drawn get the baseline (the lowest top found), so gaps read as no signal. `exclude`: boxes to leave out
    (the plot's printed labels: a peak's label above it isn't its top)."""
    l, t, r, b = (int(round(v)) for v in box)
    region = rgb[t:b, l:r]
    mask = _matches(region, colour, tol)
    for x0, y0, x1, y1 in exclude:
        xa, xb = max(int(x0) - l - 1, 0), min(int(x1) - l + 2, mask.shape[1])
        ya, yb = max(int(y0) - t - 1, 0), min(int(y1) - t + 2, mask.shape[0])
        if xa < xb and ya < yb:
            mask[ya:yb, xa:xb] = False
    has = mask.any(axis=0)
    tops = np.where(has, mask.argmax(axis=0), -1).astype(float)
    if not has.any():
        return np.arange(l, r, dtype=float), np.full(r - l, float(b))
    # the baseline: the lowest ink of any column (where a stick spectrum's lines start; a continuous trace's lowest
    # stretch) -- not the lowest top, which would be the shortest stick's
    bottoms = (mask.shape[0] - 1 - mask[::-1].argmax(axis=0)).astype(float)
    base = bottoms[has].max()
    tops[~has] = base
    return np.arange(l, r, dtype=float), tops + t


def find_peaks(height: np.ndarray, min_prominence: float, min_distance: int = 1) -> List[Tuple[int, float, int, int]]:
    """Local maxima of `height` (taller = higher value) with their prominence and bases: [(index, prominence,
    left base, right base)], tallest first after thinning by `min_distance` (a taller peak wins); plateaus count
    once, at their middle."""
    n = len(height)
    if n < 3:
        return []
    cands = []
    i = 1
    while i < n - 1:
        if height[i] > height[i - 1]:
            j = i
            while j + 1 < n and height[j + 1] == height[i]:
                j += 1
            if j + 1 < n and height[j + 1] < height[i]:
                cands.append((i + j) // 2)
            i = j + 1
        else:
            i += 1
    out = []
    for c in cands:
        top = height[c]
        lo, left = top, c                              # walk left to a taller point (or the end): the lowest on the way
        k = c - 1
        while k >= 0 and height[k] <= top:
            if height[k] < lo:
                lo, left = height[k], k
            k -= 1
        lo_r, right = top, c
        k = c + 1
        while k < n and height[k] <= top:
            if height[k] < lo_r:
                lo_r, right = height[k], k
            k += 1
        prominence = top - max(lo, lo_r)
        if prominence >= min_prominence:
            out.append((c, float(prominence), left, right))
    out.sort(key=lambda p: -height[p[0]])
    kept: List[Tuple[int, float, int, int]] = []
    for p in out:
        if all(abs(p[0] - q[0]) >= min_distance for q in kept):
            kept.append(p)
    return kept


def peaks_in(rgb: np.ndarray, box: Box, colour, min_share: float = 0.05, min_distance: int = 4,
             at_most: int = 50, exclude: Sequence[Box] = (), tol: float = 60.0) -> List[Peak]:
    """The peaks of the trace of `colour` in `box`, left to right: those whose prominence is at least `min_share` of
    the tallest peak's height above the baseline, at least `min_distance` pixels apart, the `at_most` most prominent."""
    xs, tops = envelope(rgb, box, colour, tol, exclude)
    if xs.size < 3:
        return []
    baseline = tops.max()
    height = baseline - tops
    tallest = float(height.max())
    if tallest <= 0:
        return []
    found = find_peaks(height, max(min_share * tallest, 1.0), max(int(min_distance), 1))
    found = sorted(found, key=lambda p: -p[1])[:at_most]
    out = []
    for i, prom, left, right in sorted(found):
        h_l, h_r = height[left], height[right]
        span = max(right - left, 1)
        line = h_l + (h_r - h_l) * (np.arange(left, right + 1) - left) / span
        area = float(np.clip(height[left:right + 1] - line, 0, None).sum())
        under = h_l + (h_r - h_l) * (i - left) / span
        out.append(Peak(px=float(xs[i]), py=float(tops[i]), base_py=float(baseline - under), prominence=prom,
                        left=int(left), right=int(right), area_px=area))
    return out


def area_in_values(peak: Peak, xs_values: np.ndarray, ys_values: np.ndarray) -> float:
    """A peak's area in axis units (x × y): the trace's values above the straight line between its bases, summed
    over its columns (`xs_values`, `ys_values`: the envelope converted to axis values, one per column)."""
    l, r = peak.left, peak.right
    if r <= l:
        return 0.0
    xv, yv = xs_values[l:r + 1], ys_values[l:r + 1]
    line = yv[0] + (yv[-1] - yv[0]) * (xv - xv[0]) / ((xv[-1] - xv[0]) or 1.0)
    above = np.clip(yv - line, 0, None)
    return float(abs(np.trapezoid(above, xv)) if hasattr(np, "trapezoid") else abs(np.trapz(above, xv)))


def refine(shapes, peak: Peak, reach: float = 2.5) -> Tuple[float, float]:
    """A peak's top on the drawn trace: the highest vertex of the figure's shapes within `reach` pixels of it (a
    vector figure's exact value); the envelope's top otherwise."""
    best = None
    for s in shapes or ():
        x0, y0, x1, y1 = s.box
        if x1 < peak.px - reach or x0 > peak.px + reach or y1 < peak.py - reach or y0 > peak.py + reach:
            continue
        for path in s.paths:
            pts = np.asarray(path, dtype=float)
            near = pts[(np.abs(pts[:, 0] - peak.px) <= reach) & (np.abs(pts[:, 1] - peak.py) <= reach)]
            if near.size:
                top = near[np.argmin(near[:, 1])]
                if best is None or top[1] < best[1]:
                    best = (float(top[0]), float(top[1]))
    return best or (peak.px, peak.py)
