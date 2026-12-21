"""
Digitizing a figure without the editor: the model's suggestions (a FigurePlan) applied to a
DigitizedFigure, its axes calibrated (auto_axes.py), its bar tops / markers found and sorted into the series
(auto_detect.py), error bars included -- the same steps the digitizer's buttons run (gui/digitizer.py calls these).

`auto_digitize` does all of it and says whether the figure was EASY: only then may it go into the dataset without
the user opening it ("Digitize easy figures automatically"). Easy means: a numeric data plot of bars or markers
(a line plot counts when every series has markers -- 2026-11-14),
not a duplicate of a table, every coordinate system's axes calibrated (y always; x unless categories), every series
given points, every point found assigned to a series, and no series left ambiguous. Anything else is reported with
its reason, and the figure is left for the user.
"""
from __future__ import annotations
import math
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from parameter_extractor.digitizing.calibration import snap
from parameter_extractor.schemas.figures import (AxisCalibration, AxisVariable, CalibrationPoint, DigitizedFigure,
                                                 DigitizedPanel, DigitizedPoint, DigitizedSeries, FigurePlan,
                                                 SpeciesAmount)

# Automatic reading keeps values exact: snapping every axis to whole numbers within 3 px moved points that weren't
# on whole numbers, and a fixed number of decimals erases an axis of small values. An axis whose points nearly all
# sit on whole numbers (Riggi2023's bars ending on whole lengths, read 2.07 / 4.03 with the axis line a few pixels
# off; time points at whole hours) gets 'whole ±3 px, else 2 decimals' (`whole_number_axes`).
AUTO_WHOLE_WITHIN_PX = 3.0
AUTO_DECIMALS = 2
WHOLE_MIN_POINTS = 5            # points on the axis, at least
WHOLE_SHARE = 0.8               # ... of which this share within WHOLE_CLOSE_PX of a whole number
WHOLE_CLOSE_PX = 1.5
WHOLE_MIN_PX_PER_UNIT = 12.0    # a whole number every 12 px or more: by chance a value is that close 25 % of the time
WHOLE_CHANCE = 1e-3             # ... and that many that close by chance less likely than this (6 points, 5 close at
                                # 12.7 px a unit -- an adsorption isotherm's µmol/g -- is 0.35 %: kept exact)


# ---- the model's suggestions -> the figure's coordinate systems and series ------------------------------------

# a starting concentration printed as a power of ten whose superscript the PDF's text lost: '10-1 M', '10 − 3 mM'
_LOST_POWER = re.compile(r"^\s*10\s*[-−–]\s*(\d{1,2})\s*((?:[mµuμn]?M|mol\s*(?:dm-3|dm−3|/\s*L|L-1|l-1)))\s*$")


def _panel_key(name: str) -> str:
    """'(A)', 'A', 'panel (a)', '(A) left y-axis' -> 'a'."""
    m = re.search(r"\(([A-Za-z])\)|^\s*(?:panel\s*)?([A-Za-z])\b", name or "")
    return (m.group(1) or m.group(2)).lower() if m else (name or "").strip().lower()


def concentration_value(value: str):
    """(Conversion to mM, note): the value as printed; a '10-n M' starting concentration as 10^-n M (no one writes 10
    minus n molar) -- with a note, so it's checked."""
    from parameter_extractor.units import to_column_unit
    conv = to_column_unit(value, None, "mM")
    if conv is not None:
        return conv, ""
    m = _LOST_POWER.match(value or "")
    if m:
        conv = to_column_unit(f"10^-{m.group(1)} {m.group(2)}", None, "mM")
        if conv is not None:
            return conv, (f"'{value}' read as 10^-{m.group(1)} {m.group(2)} (a superscript lost in the PDF's text) "
                          f"-- check it")
    return None, ""


def fill_concentrations(series: List[DigitizedSeries], found, panels=None) -> List[str]:
    """Fill each series' species that have no concentration from the plan's list of
    concentrations found in the paper (converted to mM here, never by the model);
    adds the species if the series doesn't list it yet. Returns what to check: values not used (not convertible to mM
    -- before 2026-11-12 those were dropped without a word, Cleaves2008's '10^-1 M') and '10-n M' read as powers.
    `panels`: the figure's coordinate systems (a concentration for panel '(A)' fills only that panel's series; older
    plans name the panel in `source`, 'caption: panel (A) ...')."""
    notes = []
    for c in found:
        conv, note = concentration_value(c.value)
        if conv is None:
            notes.append(f"{c.species} '{c.value}' ({', '.join(c.series) or 'every series'}): not a "
                         f"concentration the app can put in mM -- enter it in the series' composition")
            continue
        if note:
            notes.append(f"{c.species} {note}")
        panel = getattr(c, "panel", "") or ""
        if not panel:
            m = re.search(r"\bpanel\s*\(?([A-Za-z])\)?(?![A-Za-z])", c.source or "")
            panel = m.group(1) if m else ""
        labels = {l.strip().lower() for l in c.series}
        for s in series:
            if panel and panels is not None and 0 <= s.panel < len(panels) and \
                    _panel_key(panels[s.panel].name) != _panel_key(panel):
                continue                                  # another panel's series (labels repeat across panels)
            base = re.sub(r"\s*\[[^\]]*\]$", "", s.label).strip().lower()   # label without " [marker]"
            own = panels[s.panel].name.strip().lower() if panels is not None and 0 <= s.panel < len(panels) else ""
            bare = base[: -len(own)].strip() if own and base.endswith(own) else base   # without the added ' (B)'
            if labels and base not in labels and bare not in labels and s.label.strip().lower() not in labels:
                continue
            source = f"{'indirect -- ' if c.basis == 'indirect' else ''}{c.source or 'stated in the paper'} " \
                     f"('{c.value}')"
            for i, sp in enumerate(s.initial_species):
                if sp.name.strip().lower() == c.species.strip().lower():
                    if sp.concentration_mM is None:
                        s.initial_species[i] = sp.model_copy(update=dict(
                            concentration_mM=conv.value, basis=c.basis, source=source))
                    break
            else:
                s.initial_species.append(SpeciesAmount(name=c.species, concentration_mM=conv.value,
                                                       basis=c.basis, source=source))
    return notes


def with_shared(own: list, shared: list) -> list:
    """A series' conditions: its own, plus the figure's shared ones it doesn't set itself."""
    columns = {c.column for c in own}
    return [c.model_copy() for c in own] + [c.model_copy() for c in shared if c.column not in columns]


def with_new_column(var: AxisVariable) -> AxisVariable:
    """A suggested axis with the NEW column the model proposed when none fits, loaded into the column field
    (averaged values: '_avg' added) -- the user sees it while digitizing, and the review asks to accept it."""
    if var.column or not var.new_column or var.categorical:
        return var.model_copy()
    from parameter_extractor.ingestion.flatten_to_template import with_average
    return var.model_copy(update={"column": with_average(var.new_column) if var.average else var.new_column})


# what names a curve drawn through the points rather than measured ('fitted curve', 'model', 'theory', 'trend line')
FIT_WORDS = re.compile(r"\b(fits?|fitted|fitting|model(?:led|ed)?|theor(?:y|etical)|simulat\w*|regression|trend\s*lines?"
                       r"|guides?\s+(?:to|for)\s+the\s+eyes?)\b", re.I)


def _has_marker(marker: Optional[str]) -> bool:
    """A marker drawn at each point (a shape, or crosses / pluses / stars), not a line alone."""
    from parameter_extractor.digitizing.auto_detect import describe
    d = describe(marker or "")
    return d.get("shape") not in (None, "stroke") or bool(d.get("strokes"))


def fit_lines(plan: FigurePlan) -> list:
    """The plan's series that are curves drawn through another series' points (a fit, a model), not data of their
    own: no marker, in a coordinate system where another series has markers, and either a line in a scatter plot
    ('dashed line' in a scatter plot with its fit) or named a fit / model / theory (any kind of plot). They have no
    points to find (the figure was left unread for 'no points' on its fitted curve) and no rows to give."""
    scatter = plan.plot_kind in ("scatter", "scatter_with_fit")
    out = []
    for p in plan.panels or []:
        if not any(_has_marker(sr.marker) for sr in p.series):
            continue
        for sr in p.series:
            if not _line_alone(sr.marker):
                continue
            if scatter and sr.marker or FIT_WORDS.search(" ".join(t for t in (sr.label, sr.notes) if t)):
                out.append(sr)
    return out


# a style that names something drawn at the points, beside its line: 'solid line, points', 'ellipses with a curve'
_AT_POINTS = re.compile(r"\b(points?|markers?|symbols?|dots|data|ellips\w*|ovals?|bars?)\b", re.I)


def _line_alone(marker: Optional[str]) -> bool:
    """Drawn as a line and nothing else ('dashed line', 'thick grey line'), or no style named."""
    from parameter_extractor.digitizing.auto_detect import describe
    if not marker:
        return True
    d = describe(marker)
    return d.get("shape") == "stroke" and not d.get("strokes") and not _AT_POINTS.search(marker)


def apply_plan(fig: DigitizedFigure, plan: FigurePlan) -> bool:
    """The plan's coordinate systems and series into the figure (points already clicked are kept, by position in
    the list); curves fitted through the points (`fit_lines`) are not series. False when the plan has no coordinate
    systems."""
    old_panels, old_series = fig.panels, fig.series
    fits = {id(sr) for sr in fit_lines(plan)}
    panels, series = [], []
    # a label used in several panels ('DKP' in A and B) gets its panel, so the series list tells them apart (
    # a panel-B 'DKP' ended up read against panel A's axes)
    counts: Dict[str, int] = {}
    for pp in plan.panels or []:
        for ps in pp.series:
            counts[ps.label.strip().lower()] = counts.get(ps.label.strip().lower(), 0) + 1
    for i, pp in enumerate(plan.panels or []):
        base = old_panels[i] if i < len(old_panels) else DigitizedPanel()
        x_cal = base.x_cal.model_copy(update={"log": pp.x.scale == "log"})
        y_cal = base.y_cal.model_copy(update={"log": pp.y.scale == "log"})
        x_var, y_var, sideways = with_new_column(pp.x), with_new_column(pp.y), False
        if y_var.categorical and not x_var.categorical:     # bars running sideways: categories down the side
            x_var, y_var, sideways = y_var, x_var, True
            x_cal, y_cal = base.x_cal.model_copy(update={"log": False}), \
                base.y_cal.model_copy(update={"log": pp.x.scale == "log"})
        panels.append(DigitizedPanel(name=pp.name, x_cal=x_cal, y_cal=y_cal, x=x_var, y=y_var,
                                     horizontal_bars=sideways))
        for ps in pp.series:
            if id(ps) in fits:
                continue
            name = ps.label
            if counts.get(ps.label.strip().lower(), 0) > 1 and pp.name and pp.name.lower() not in ps.label.lower():
                name = f"{ps.label} {pp.name}"
            label = name + (f" [{ps.marker}]" if ps.marker and ps.marker not in ps.label else "")
            series.append(DigitizedSeries(
                label=label, panel=i, initial_species=list(ps.initial_species),
                initial_temperature_C=ps.initial_temperature_C, initial_pH=ps.initial_pH,
                conditions=with_shared(ps.conditions, plan.shared_conditions), y_column=ps.y_column,
                notes=ps.notes))
    if not panels:
        return False
    fig.plan_notes = fill_concentrations(series, plan.concentrations, panels)
    for i, s in enumerate(old_series):
        if s.points:
            if i < len(series):
                series[i].points = s.points
            else:
                series.append(s.model_copy(update={"panel": min(s.panel, len(panels) - 1)}))
    fig.plan = plan
    fig.panels, fig.series = panels, series
    if getattr(plan, "rows_by_x", False):          # one row per x value, the series its columns
        fig.rows_by_x = True
    return True


# ---- the page image ---------------------------------------------------------------------------------------------

class FigureImage:
    """The figure's page render, as greyscale and RGB arrays, and its plot frames (computed once)."""

    def __init__(self, fig: DigitizedFigure):
        self.fig = fig
        self._gray = self._rgb = self._frames = self._vectors = None

    @property
    def vectors(self) -> list:
        """The shapes the PDF draws the figure with (digitizing/vectors.py); [] for a picture."""
        if self._vectors is None:
            from parameter_extractor.digitizing import vectors
            self._vectors = vectors.load(vectors.file_for(self.fig))
        return self._vectors

    @property
    def gray(self):
        if self._gray is None:
            import numpy as np
            from PIL import Image
            self._gray = np.asarray(Image.open(self.fig.page_image).convert("L"))
        return self._gray

    @property
    def rgb(self):
        if self._rgb is None:
            import numpy as np
            from PIL import Image
            self._rgb = np.asarray(Image.open(self.fig.page_image).convert("RGB"))
        return self._rgb

    def region(self) -> Tuple[int, int, int, int]:
        g = self.gray
        if self.fig.figure_bbox:
            s = self.fig.render_scale
            x0, y0, x1, y1 = (v * s for v in self.fig.figure_bbox)
            pad = 30
            return (max(int(x0) - pad, 0), max(int(y0) - pad, 0), min(int(x1) + pad, g.shape[1]),
                    min(int(y1) + pad, g.shape[0]))
        return 0, 0, g.shape[1], g.shape[0]

    @property
    def frames(self):
        if self._frames is None:
            from parameter_extractor.digitizing.auto_axes import find_frames, with_number_frames
            x0, y0, x1, y1 = self.region()
            numbers = [t for t in self.fig.tick_numbers if x0 <= t[0] <= x1 and y0 <= t[1] <= y1]
            self._frames = with_number_frames(find_frames(self.gray, self.region()), self.gray, numbers)
        return self._frames


def panel_sides(name: str):
    """Which frame sides a coordinate system reads from, and its base name: '(a) right
    y-axis' -> ('bottom', 'right', '(a)')."""
    low = name.lower()
    # whole words: "diketopiperazine" contains "top" (a planner panel name, alargov2002)
    y_side = "right" if re.search(r"\bright\b", low) else "left"
    x_side = "top" if re.search(r"\btop\b", low) else "bottom"
    base = re.sub(r"\b(left|right|top|bottom|secondary|primary)\b|\b[xy][- ]?axis\b|\baxis\b", "", low)
    return x_side, y_side, re.sub(r"[\s,;:-]+", " ", base).strip()


# ---- calibration --------------------------------------------------------------------------------------------------

def calibrate_panel(fig: DigitizedFigure, image: FigureImage, panel_idx: int,
                    view_centre: Optional[Tuple[float, float]] = None) -> Tuple[str, Dict[str, bool]]:
    """Place a coordinate system's calibration markers automatically: (message, {'x': ok, 'y': ok}); a category x
    axis counts as ok (nothing to calibrate)."""
    from parameter_extractor.digitizing.auto_axes import AutoAxisError, calibrate_axis, choose_frame
    panel = fig.panels[panel_idx]
    x_side, y_side, base = panel_sides(panel.name)
    bases = list(dict.fromkeys(panel_sides(p.name)[2] for p in fig.panels))
    notes, ok = [], {"x": False, "y": False}
    try:
        frame = choose_frame(image.frames, view_centre, bases.index(base))
    except AutoAxisError as e:
        notes.append(str(e))
    else:
        sides = (("x", x_side, panel.x), ("y", x_side if panel.horizontal_bars else y_side, panel.y))
        bar_plot = fig.plan is not None and fig.plan.plot_kind == "bar"
        for axis, side, var in sides:
            unnamed = not var.column and not var.tick_labels
            if axis == "x" and (var.categorical or panel.horizontal_bars or unnamed and bar_plot):
                notes.append("X: categories (bars), no calibration needed")
                ok["x"] = True
                continue
            try:
                (ax, ay, av), (bx, by, bv), is_log = calibrate_axis(
                    image.gray, frame, side, list(var.tick_labels), fig.tick_numbers)
            except AutoAxisError as e:
                if axis == "x" and unnamed:      # no numbered ticks and no column: categories
                    notes.append("X: no numbered ticks -- taken as categories (bars)")
                    ok["x"] = True
                else:
                    notes.append(f"{axis.upper()}: {e}")
                continue
            if image.vectors:
                (ax, ay), (bx, by) = (_on_drawn_ticks(image.vectors, frame, side, px, py)
                                      for px, py in ((ax, ay), (bx, by)))
            cal: AxisCalibration = getattr(panel, f"{axis}_cal")
            setattr(panel, f"{axis}_cal", AxisCalibration(
                p1=CalibrationPoint(px=float(ax), py=float(ay), value=float(av)),
                p2=CalibrationPoint(px=float(bx), py=float(by), value=float(bv)), log=cal.log or is_log))
            notes.append(f"{axis.upper()}: {av:g} to {bv:g} placed")
            ok[axis] = True
    return f"{panel.name}: " + "; ".join(notes) + " -- check the markers.", ok


def _on_drawn_ticks(shapes, frame, side: str, px: float, py: float) -> Tuple[float, float]:
    """A calibration marker moved onto the drawn tick mark at its number (the number's centre can sit a little off
    it) and onto the drawn axis line."""
    import numpy as np
    from parameter_extractor.digitizing import vectors
    box = (frame.left, frame.top, frame.right, frame.bottom)
    horizontal = side in ("bottom", "top")
    marks = vectors.ticks(shapes, box, side)
    along = px if horizontal else py
    if len(marks) >= 2:
        step = float(np.median(np.diff(marks)))
        near = min(marks, key=lambda t: abs(t - along))
        if abs(near - along) <= max(3.0, 0.25 * step):
            along = near
    line = vectors.axis_line(shapes, box, side)
    across = (py if horizontal else px) if line is None else line
    return (along, across) if horizontal else (across, along)


def frame_of(fig: DigitizedFigure, image: FigureImage, panel_idx: int,
             view_centre: Optional[Tuple[float, float]] = None):
    """The plot frame a coordinate system reads from: the one holding its calibration markers, else the
    one in view, else by its place among the coordinate systems."""
    from parameter_extractor.digitizing.auto_axes import choose_frame
    frames = image.frames
    panel = fig.panels[panel_idx]
    marks = [(c.px, c.py) for cal in (panel.x_cal, panel.y_cal) for c in (cal.p1, cal.p2) if c]
    if marks and frames:
        mx = sum(x for x, _ in marks) / len(marks)
        my = sum(y for _, y in marks) / len(marks)
        near = lambda f: max(f.left - mx, 0, mx - f.right) + max(f.top - my, 0, my - f.bottom)
        best = min(frames, key=near)
        if near(best) < 40:
            return best
    bases = list(dict.fromkeys(panel_sides(p.name)[2] for p in fig.panels))
    return choose_frame(frames, view_centre, bases.index(panel_sides(panel.name)[2]))


def _frame_key(fig, image, panel_idx: int):
    try:
        f = frame_of(fig, image, panel_idx)
    except Exception:
        return None
    return (f.left, f.top, f.right, f.bottom)


# ---- points ---------------------------------------------------------------------------------------------------------

@dataclass
class PointsResult:
    added: List[Tuple[int, List[int]]] = field(default_factory=list)       # (series, point indexes) for undo
    error_bars: List[Tuple[int, int]] = field(default_factory=list)        # (series, point) that got one
    notes: List[str] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)                     # why it isn't 'easy'
    new_series_from: Optional[int] = None    # the first series find_points made (make_series), for undo

    @property
    def message(self) -> str:
        return "\n".join(self.notes)


_PLAIN_NAME = re.compile(r"series\s*\d+", re.I)


def _sort_into_series(fig: DigitizedFigure, groups: list, series: List[int], panel: int):
    """Kinds of marker given to series, for find_points(make_series=True): each kind to the series whose name
    describes it (one only), the rest to the empty series with plain names, then to new series (appended to
    `series` and fig.series). ({index into series: markers}, '')."""
    from parameter_extractor.digitizing.auto_detect import COLOURS, SOLID, _colour_distance, _fits, describe, shape_of
    from parameter_extractor.digitizing.caption_legend import entries_for
    assigned: Dict[int, list] = {}
    described = [(k, d) for k, si in enumerate(series) for d in [describe(fig.series[si].label)]
                 if d.get("shape") or d.get("color")]
    left = []
    for g in groups:
        fits = sorted((c, k) for k, d in described for c in [_fits(d, g)] if c is not None)
        if fits and not (len(fits) > 1 and abs(fits[0][0] - fits[1][0]) < 1e-6):
            assigned.setdefault(fits[0][1], []).extend(g)
        else:
            left.append(g)
    taken = {k for k, _ in described} | set(assigned)
    plain = [k for k, si in enumerate(series) if k not in taken and not fig.series[si].points]
    legend = [(describe(d), n) for _b, d, n in entries_for(fig)]
    names = {fig.series[si].label for si in series}

    def name_for(g) -> str:
        fit = [(c, n) for d, n in legend if d.get("shape") for c in [_fits(d, g)] if c is not None]
        alike = [n for c, n in fit if fit and abs(c - min(f[0] for f in fit)) < 1e-6]
        if len(alike) == 1 and alike[0] not in names:
            return alike[0]
        f = g[0]
        colour = min((c for c in COLOURS if c not in ("gray", "violet")),
                     key=lambda c: _colour_distance(COLOURS[c], f.color))
        fill = "" if f.shape else ("filled " if f.filled > SOLID else "open ")
        base = f"{fill}{colour} {shape_of(f)}s"
        n, label = 2, base
        while label in names:
            label, n = f"{base} {n}", n + 1
        return label

    for g in sorted(left, key=lambda g: (-len(g), min(f.x for f in g))):
        name = name_for(g)
        if plain:
            k = plain.pop(0)
            if _PLAIN_NAME.fullmatch(fig.series[series[k]].label.strip()) and name:
                fig.series[series[k]].label = name
        else:
            fig.series.append(DigitizedSeries(label=name, panel=panel))
            series.append(len(fig.series) - 1)
            k = len(series) - 1
        names.add(fig.series[series[k]].label)
        assigned[k] = g
    return assigned, ""


def _turned(f):
    """A found bar seen with its axes swapped (categories down the side ordered as across)."""
    from dataclasses import replace
    return replace(f, x=f.y, y=f.x)


def _assign_stacked(groups: List[list], series_text: Sequence[str]) -> Tuple[Dict[int, list], str]:
    """A stacked bar chart's segments: each colour is a series. Matched by the colours the series' descriptions name
    when every one names a different one; else in stack order, the lowest segments to the first series."""
    from parameter_extractor.digitizing.auto_detect import _colour_distance, describe
    if len(groups) != len(series_text):
        return {}, (f"{len(groups)} colours of segment found but {len(series_text)} series here -- nothing added; "
                    f"adjust the series or place the points by hand")
    descs = [describe(t) for t in series_text]
    if all("color" in d for d in descs) and len({d["color"] for d in descs}) == len(descs):
        mean = lambda g: tuple(sum(f.color[c] for f in g) / len(g) for c in range(3))  # noqa: E731
        pairs = sorted((_colour_distance(mean(g), d["color"]), gi, si) for gi, g in enumerate(groups)
                       for si, d in enumerate(descs))
        out, used_g = {}, set()
        for dist, gi, si in pairs:
            if gi not in used_g and si not in out and dist / 255 <= 0.55:
                out[si] = groups[gi]
                used_g.add(gi)
        if len(out) == len(groups):
            return out, ""
    ordered = sorted(groups, key=lambda g: sum(f.level for f in g) / len(g))
    return {i: g for i, g in enumerate(ordered)}, ("stacked segments given to the series in stack order, lowest "
                                                   "first -- check which series each colour is")


def _one_per_marker(points: list) -> Tuple[list, int]:
    """A series' points with any two that overlap -- the same x within half a marker, y within two and a half --
    merged into the first: one marker found twice (its body and an error bar's cap: kumar2012 Fig. 2a).
    (points, how many were merged)"""
    kept: list = []
    merged = 0
    for f in sorted(points, key=lambda f: (f.x, f.y)):
        size = max(f.size, 4.0)
        if any(abs(f.x - k.x) < 0.5 * size and abs(f.y - k.y) < 2.5 * size for k in kept):
            merged += 1
        else:
            kept.append(f)
    return kept, merged


def _without_legend_symbols(found: list, text_boxes) -> Tuple[list, int]:
    """Markers that are a legend's symbols, not data: a word starts just right of the marker, level with it (a
    legend without a box around it -- 2026-11-29: in P1's figures such symbols were 'markers not matched to a series'
    and kept figures from being read). Bars are kept. (markers, how many were left out)"""
    keep, dropped = [], 0
    for f in found:
        size = max(f.size, 4.0)
        legend = f.kind == "marker" and any(
            0 < x0 - (f.x + size / 2) < 3.5 * size and top - 0.3 * size <= f.y <= bottom + 0.3 * size
            and (x1 - x0) > 1.5 * size                        # a word, not a tick or a stray mark
            for x0, top, x1, bottom in text_boxes)
        if legend:
            dropped += 1
        else:
            keep.append(f)
    return keep, dropped


def find_points(fig: DigitizedFigure, image: FigureImage, panels: Sequence[int],
                view_centre: Optional[Tuple[float, float]] = None, error_bars: bool = True,
                skipped: Sequence[str] = (), make_series: bool = False) -> PointsResult:
    """Find bar tops / marker centres (and their error bars) in the frames of the given coordinate systems and add
    them to the series there that have no points yet. `make_series` (asked for by hand): markers that no series'
    name describes go to the empty series with plain names ('Series 1'), then to new series -- named from the
    caption's legend when one entry fits them, else by their look ('open black circles')."""
    from parameter_extractor.digitizing.auto_axes import AutoAxisError, find_boxes_inside
    from parameter_extractor.digitizing.auto_detect import (assign_to_series, detect_points, find_error_bars,
                                                            group_by_appearance)
    out = PointsResult()
    by_frame = {}
    for pi in panels:
        try:
            frame = frame_of(fig, image, pi, view_centre)
        except AutoAxisError as e:
            out.notes.append(f"{fig.panels[pi].name}: {e}")
            out.problems.append(f"{fig.panels[pi].name}: no plot frame")
            continue
        key = (frame.left, frame.top, frame.right, frame.bottom)
        by_frame.setdefault(key, (frame, []))[1].append(pi)
    for key, (frame, group) in by_frame.items():
        # every coordinate system drawn in this frame (a second y axis shares it)
        group = sorted(set(group) | {i for i in range(len(fig.panels)) if i not in group
                                     and _frame_key(fig, image, i) == key})
        series = [i for i, s in enumerate(fig.series) if min(s.panel, len(fig.panels) - 1) in group]
        names = ", ".join(fig.panels[i].name for i in group)
        if not series and not make_series:
            out.notes.append(f"{names}: no series to put points in")
            continue
        plot = fig.plan.plot_kind if fig.plan else ""
        kind = ("bars" if plot == "bar" or any(fig.panels[i].x.categorical for i in group)
                else "markers" if plot in ("scatter", "scatter_with_fit", "line") else "auto")
        # (a line plot's points are its markers: guessing took its connecting lines for bars -- 2026-11-14)
        box = (frame.left, frame.top, frame.right, frame.bottom)
        sideways = any(fig.panels[i].horizontal_bars for i in group)
        if sideways:
            kind = "bars"
        drawn = False
        if image.vectors:                         # a vector plot: its markers and bars exactly, from the drawing
            from parameter_extractor.digitizing import vectors
            found, used = vectors.detect(image.vectors, box, kind, sideways, rgb=image.rgb)
            drawn = bool(found)
        if not drawn and sideways:
            from parameter_extractor.digitizing.auto_detect import find_bars_sideways
            found, used = find_bars_sideways(image.rgb, box), "bars"
        elif not drawn:
            found, used = detect_points(image.rgb, box, kind,
                                        exclude=find_boxes_inside(image.gray, frame) + list(fig.text_boxes),
                                        tick_numbers=fig.tick_numbers)
        found, symbols = _without_legend_symbols(found, fig.text_boxes)
        if symbols:
            out.notes.append(f"{names}: {symbols} legend symbol(s) left out (a word just right of each)")
        if not found:
            out.notes.append(f"{names}: no {used if used in ('bars', 'boxes') else 'markers'} found")
            out.problems.append(f"{names}: nothing found")
            continue
        x_bars: dict = {}
        if not error_bars or sideways or used == "boxes":
            bars = {}
        elif drawn:
            bars = vectors.error_bars(image.vectors, box, found)
            x_bars = vectors.x_error_bars(image.vectors, box, found) if used == "markers" else {}
        else:
            bars = find_error_bars(image.rgb, box, found)
        index = {id(f): i for i, f in enumerate(found)}
        texts = [fig.series[i].label for i in series]
        stacked = used == "bars" and any(getattr(f, "level", 0) for f in found)
        if stacked:
            assigned, note = _assign_stacked(group_by_appearance(found), texts)
        elif sideways:                            # categories down the side: in order from the top
            turned = [_turned(f) for f in found]
            back = {id(t): f for t, f in zip(turned, found)}
            assigned, note = assign_to_series(group_by_appearance(turned), texts, skipped=skipped)
            assigned = {k: [back[id(t)] for t in v] for k, v in assigned.items()}
        elif make_series and used == "markers":
            before = len(fig.series)
            assigned, note = _sort_into_series(fig, group_by_appearance(found), series, group[0])
            if len(fig.series) > before and out.new_series_from is None:
                out.new_series_from = before
        elif not series:
            out.notes.append(f"{names}: no series to put the {used} in")
            continue
        else:
            assigned, note = assign_to_series(group_by_appearance(found), texts, skipped=skipped)
        stray = len(found) - sum(len(v) for v in assigned.values())
        if note and 0 < stray <= 2 and stray <= 0.05 * len(found):
            # one or two stray marks among dozens (a pale legend symbol, a misread blob): said, not a reason to leave
            # the figure unread (kumar2012 Fig. 7: 1 of 60)
            out.notes.append(f"{names}: {note}")
        elif note:
            out.problems.append(f"{names}: {note}")
        existing = [(p.px, p.py) for i in series for p in fig.series[i].points]
        counts, with_bars = [], 0
        for k in list(assigned) if used == "markers" else ():
            assigned[k], twins = _one_per_marker(assigned[k])
            if twins:
                out.notes.append(f"{names}: {twins} point(s) found twice on one marker merged ('{fig.series[series[k]].label}')")
        for k, pts in assigned.items():
            si = series[k]
            s = fig.series[si]
            if s.points:
                continue                          # the user's points are never touched
            panel = fig.panels[min(s.panel, len(fig.panels) - 1)]
            start = len(s.points)
            if stacked:
                s.stacked = True
            for f in sorted(pts, key=lambda f: (f.x, f.y)):
                if not stacked and any((f.x - x) ** 2 + (f.y - y) ** 2 < max(f.size, 6) ** 2 for x, y in existing):
                    continue
                x, y = snap(panel, f.x, f.y)
                hi, lo = bars.get(index[id(f)], (None, None))
                left, right = x_bars.get(index[id(f)], (None, None))
                s.points.append(DigitizedPoint(px=x, py=y, err_hi_py=hi, err_lo_py=lo, err_left_px=left,
                                               err_right_px=right, box=list(f.ends) if f.kind == "box" else None))
                if hi is not None or lo is not None or left is not None or right is not None:
                    out.error_bars.append((si, len(s.points) - 1))
                    with_bars += 1
            if len(s.points) > start:
                out.added.append((si, list(range(start, len(s.points)))))
                counts.append(f"{len(s.points) - start} to '{s.label}'")
        for k, si in enumerate(series):
            if k not in assigned and not fig.series[si].points:
                out.problems.append(f"no points for '{fig.series[si].label}'")
        what = ({"bars": "bar ends" if sideways else "bar tops", "boxes": "box plots' boxes"}.get(used, "markers")
                + (" (stacked)" if stacked else "") + (" (exact, from the PDF's drawing)" if drawn else ""))
        msg = f"{names}: {len(found)} {what} found" + (f"; added {', '.join(counts)}" if counts else
                                                       "; none added (series already have points)" if assigned
                                                       else "")
        if with_bars:
            msg += f"; {with_bars} with error bars"
        out.notes.append(msg + (f". {note}" if note else ""))
    return out


# ---- the whole figure -------------------------------------------------------------------------------------------

def figure_for(candidate) -> DigitizedFigure:
    """An empty DigitizedFigure for a found figure (ingestion/figure_finder.FigureCandidate)."""
    f = candidate
    return DigitizedFigure(figure_id=f.figure_id, number=f.number, page=f.page, caption=f.caption,
                           render_scale=f.render_scale, page_image=f.page_image, figure_bbox=f.figure_bbox,
                           tick_numbers=list(f.tick_numbers), text_boxes=list(f.text_boxes), words=list(f.words),
                           legend=list(f.legend),
                           supplement=f.supplement, page_label=f.page_label, prefix=f.prefix,
                           vector_file=f.vector_file)


@dataclass
class AutoResult:
    figure: DigitizedFigure
    easy: bool
    reasons: List[str]
    summary: str


def _findable(marker: str, drawn: bool) -> bool:
    """Whether a series' marker can be found: a shape, or -- among a vector figure's shapes -- crosses, pluses and
    stars too."""
    from parameter_extractor.digitizing.auto_detect import describe
    d = describe(marker or "")
    return d.get("shape") not in (None, "stroke") or drawn and bool(d.get("strokes"))


def markers_on_every_series(plan: FigurePlan, drawn: bool = False) -> bool:
    """A line plot whose every series is drawn with a marker shape the detector finds ('filled circles', 'open
    squares'): its points are the markers, and the connecting lines are opened away like other thin lines (
    2026-11-14: 66 line plots of the pack study were left out). A series drawn only as a line ('dashed line', or no
    marker named) has no points to find."""
    series = [s for p in plan.panels for s in p.series]
    return bool(series) and all(_findable(s.marker, drawn) for s in series)


def _unfindable_series(plan: FigurePlan, drawn: bool = False) -> list:
    """The series whose marker the detector can't find: a line alone, crosses and asterisks (unless `drawn`: the
    figure's shapes are known), or none named."""
    return [sr for p in plan.panels for sr in p.series if not _findable(sr.marker, drawn)]


def _without_series(plan: FigurePlan, drop: list) -> FigurePlan:
    """The plan with these series taken out (a copy)."""
    gone = {id(sr) for sr in drop}
    out = plan.model_copy(deep=True)
    for p_new, p_old in zip(out.panels, plan.panels):
        p_new.series = [n for n, o in zip(p_new.series, p_old.series) if id(o) not in gone]
    return out


def fits_note(fits: list) -> str:
    """What a figure's fitted curves became, in words."""
    names = "; ".join(f"'{sr.label}'" + (f" ({sr.marker})" if sr.marker and sr.marker not in sr.label else "")
                      for sr in fits)
    return (f"Taken as {'a curve' if len(fits) == 1 else 'curves'} fitted through the points, not data: {names} -- "
            f"not made a series. To read {'it' if len(fits) == 1 else 'one'} anyway: + New series, then Find > Curve.")


def auto_digitize(fig: DigitizedFigure, plan: Optional[FigurePlan]) -> AutoResult:
    """Suggestions applied, axes calibrated, points (and error bars) found; `easy` says whether the result may go
    into the dataset without the user checking it in the editor (see the module docstring)."""
    reasons: List[str] = []
    if plan is None:
        return AutoResult(fig, False, ["no suggestions for this figure"], "")
    if not plan.is_data_plot:
        reasons.append("not a numeric data plot")
    if plan.duplicates_tabulated_data:
        reasons.append("may repeat a table's data")
    # series drawn without a marker the detector finds (crosses, asterisks, a line alone) are left out and named,
    # when other series have such markers (kumar2012's six figures, 9-16 series of diamonds,
    # squares and triangles, were refused for one series of crosses each)
    drawn = bool(FigureImage(fig).vectors)
    fits = fit_lines(plan)                   # curves through the points: not series (apply_plan leaves them out)
    fit_ids = {id(sr) for sr in fits}
    left_out = [sr for sr in (_unfindable_series(plan, drawn) if plan.plot_kind == "line" else [])  # scatter as before
                if id(sr) not in fit_ids]
    all_series = [sr for p in plan.panels for sr in p.series if id(sr) not in fit_ids]
    if left_out and len(left_out) < len(all_series):
        plan = _without_series(plan, left_out)
    elif plan.plot_kind == "line" and not markers_on_every_series(_without_series(plan, fits), drawn):
        reasons.append("a line plot without markers on every series (only the markers of a line plot can be "
                       "found automatically)")
    if plan.plot_kind not in ("bar", "scatter", "scatter_with_fit", "line"):
        reasons.append(f"a {plan.plot_kind or 'kind of'} plot (only bar charts, scatter plots and line plots with "
                       f"markers are parsed automatically)")
    if reasons or not apply_plan(fig, plan):
        return AutoResult(fig, False, reasons or ["the suggestions have no coordinate systems"], "")
    image = FigureImage(fig)
    notes = []
    for i, panel in enumerate(fig.panels):
        msg, ok = calibrate_panel(fig, image, i)
        notes.append(msg)
        for axis, done in ok.items():
            if not done:
                reasons.append(f"{panel.name}: {axis} axis not calibrated")
    for i, panel in enumerate(fig.panels):
        # a plot area read from its axis numbers without its box's top and right lines may end too early (at the last
        # number read): points beyond it would be missed without a word (Steinman1966 Fig. 3)
        try:
            frame = frame_of(fig, image, i)
        except Exception:
            continue
        if frame.from_numbers and not (frame.has_top_axis and frame.has_right_axis):
            reasons.append(f"{panel.name}: plot area estimated from its axis numbers -- check that every point was "
                           f"found")
    if not reasons:
        result = find_points(fig, image, list(range(len(fig.panels))),
                             skipped=[f"{sr.label} [{sr.marker}]" for sr in left_out]
                             if left_out and len(left_out) < len(all_series) else ())
        notes += result.notes
        reasons += result.problems
        if not any(s.points for s in fig.series):
            reasons.append("no points found")
        whole = whole_number_axes(fig)
        if whole:
            notes.append("rounded to whole numbers within 3 px (nearly every point sits on one): "
                         + ", ".join(whole))
    if left_out and len(left_out) < len(all_series):
        notes.append("not read automatically (no marker the detector finds -- add them by hand if wanted): "
                     + "; ".join(f"'{sr.label}' ({sr.marker or 'no marker named'})" for sr in left_out))
    if fits:
        notes.append(fits_note(fits))
    if not reasons:
        fig.auto_digitized, fig.auto_summary = True, "\n".join(notes)
    return AutoResult(fig, not reasons, reasons, "\n".join(notes))


def whole_number_axes(fig: DigitizedFigure) -> List[str]:
    """Axes the user hasn't given a rounding whose automatically found points nearly all sit on whole numbers: set to
    'whole ±3 px, else 2 decimals' and their points snapped again. The axes changed ('Panel A x')."""
    from parameter_extractor.digitizing.calibration import is_categorical
    changed = []
    for pi, panel in enumerate(fig.panels):
        points = [p for s in fig.series if min(s.panel, len(fig.panels) - 1) == pi for p in s.points]
        hit = False
        for axis, var, cal in (("x", panel.x, panel.x_cal), ("y", panel.y, panel.y_cal)):
            if var.decimals is not None or var.whole_within_px or not cal.complete() or cal.log \
                    or (axis == "x" and is_categorical(panel)) or len(points) < WHOLE_MIN_POINTS:
                continue
            ex, ey = cal.p2.px - cal.p1.px, cal.p2.py - cal.p1.py
            length = (ex * ex + ey * ey) ** 0.5
            span = abs(cal.p2.value - cal.p1.value)
            if not span or length / span < WHOLE_MIN_PX_PER_UNIT:
                continue
            per_unit = length / span
            close = 0
            for p in points:
                t = ((p.px - cal.p1.px) * ex + (p.py - cal.p1.py) * ey) / (length * length)
                value = cal.p1.value + t * (cal.p2.value - cal.p1.value)
                close += abs(value - round(value)) * per_unit <= WHOLE_CLOSE_PX
            n, near = len(points), min(1.0, 2 * WHOLE_CLOSE_PX / per_unit)    # by chance this close
            chance = sum(math.comb(n, k) * near ** k * (1 - near) ** (n - k) for k in range(close, n + 1))
            if close >= WHOLE_SHARE * n and chance < WHOLE_CHANCE:
                var.decimals, var.whole_within_px = AUTO_DECIMALS, AUTO_WHOLE_WITHIN_PX
                changed.append(f"{panel.name} {axis}")
                hit = True
        if hit:
            for s in fig.series:
                if min(s.panel, len(fig.panels) - 1) == pi:
                    for p in s.points:
                        p.px, p.py = snap(panel, p.px, p.py)
    return changed


def legend_markers(fig: DigitizedFigure, image: FigureImage, descriptions: Sequence[str],
                   existing: Sequence[Tuple[float, float]] = ()) -> Tuple[Dict[int, List[Tuple[float, float]]], List[str]]:
    """The plot's markers sorted to the entries of a legend by their descriptions ('filled diamond', from the caption
    or the legend): {entry index: [(x, y)]} and notes. A kind of marker goes to the one entry it fits best; one two
    entries describe alike (a caption giving two series the same symbol) goes to neither. Markers already placed
    (`existing`) and a legend's own symbols drawn in the plot are left out."""
    from parameter_extractor.digitizing.auto_axes import find_boxes_inside
    from parameter_extractor.digitizing.auto_detect import _fits, describe, detect_points, group_by_appearance
    descs = [describe(d) for d in descriptions]
    found: list = []
    if image.vectors:
        from parameter_extractor.digitizing import vectors
        x0, y0, x1, y1 = image.region()
        found = vectors.markers(image.vectors, (x0, y0, x1, y1), image.rgb)
    if not found:
        x0, y0, x1, y1 = image.region()
        frames = [f for f in image.frames if x0 <= f.left and f.right <= x1 and y0 <= f.top and f.bottom <= y1] \
            or list(image.frames)
        for f in frames:
            got, _ = detect_points(image.rgb, (f.left, f.top, f.right, f.bottom), "markers",
                                   exclude=find_boxes_inside(image.gray, f) + list(fig.text_boxes),
                                   tick_numbers=fig.tick_numbers)
            found += [g for g in got if not any(abs(g.x - h.x) < 2 and abs(g.y - h.y) < 2 for h in found)]
    found, _symbols = _without_legend_symbols(found, fig.text_boxes)
    found = [f for f in found if not any((f.x - ex) ** 2 + (f.y - ey) ** 2 < max(f.size / 2, 2.0) ** 2
                                         for ex, ey in existing)]
    out: Dict[int, List[Tuple[float, float]]] = {}
    notes: List[str] = []
    unmatched = 0
    for g in group_by_appearance(found):
        fits = sorted((c, i) for i, d in enumerate(descs) if d.get("shape") for c in [_fits(d, g)] if c is not None)
        if not fits:
            unmatched += len(g)
            continue
        alike = [i for c, i in fits if abs(c - fits[0][0]) < 1e-6 and descs[i] == descs[fits[0][1]]]
        if len(alike) > 1:
            notes.append(f"{len(g)} {descriptions[fits[0][1]]} marker(s) fit {len(alike)} entries alike -- "
                         f"not added; use 'Points like an example' for each")
            continue
        out.setdefault(fits[0][1], []).extend((f.x, f.y) for f in sorted(g, key=lambda f: (f.x, f.y)))
    if unmatched:
        notes.append(f"{unmatched} marker(s) fit no entry")
    return out, notes
