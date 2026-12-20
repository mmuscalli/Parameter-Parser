"""
A digitized figure written as plain data files, for the plot digitizer (gui/plot_digitizer.py): no dataset, no
columns -- each coordinate system's series and their points, as read off the axes.

Per figure, in its paper's folder:
  fig-<tag>.csv                   one row per point: series, x, y (and the error bar's ends when marked); headed
                                  with the axes' names. A figure with several coordinate systems (panels, a second
                                  y axis) gets one file each: fig-<tag>_<panel>.csv.
  fig-<tag>.digitized.png         the figure with the calibration markers and the points drawn on it
  fig-<tag>.digitized.json        everything needed to open it again in the digitizer
"""
from __future__ import annotations

import csv
import math
import re
from pathlib import Path
from typing import List, Optional, Tuple

from parameter_extractor.digitizing.calibration import read_values, rounded
from parameter_extractor.schemas.figures import DigitizedFigure, DigitizedPanel

SAVED_SUFFIX = ".digitized.json"


def axis_name(panel: DigitizedPanel, axis: str) -> str:
    """What an axis is called in the files: the name typed for it, else its printed title, else 'x' / 'y'."""
    var = getattr(panel, axis)
    for name in (var.column, var.label):
        if name and name.strip() and name.strip() not in ("x", "y"):
            return name.strip()
    return axis


def _number(value: Optional[float], decimals: Optional[int], log: bool) -> str:
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return ""
    # rounded to the axis's precision when one is set; else six significant figures (a click is no finer)
    return f"{rounded(value, decimals, log):.10g}" if decimals is not None else f"{value:.6g}"


def _file_part(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_") or "panel"


def tables(fig: DigitizedFigure) -> List[Tuple[str, List[str], List[List[str]]]]:
    """[(file name, header, rows)] -- one table per coordinate system with points."""
    out = []
    many = len(fig.panels) > 1
    used = set()
    for i, panel in enumerate(fig.panels):
        series = [s for s in fig.series if s.panel == i and s.points]
        if not series:
            continue
        x_name, y_name = axis_name(panel, "x"), axis_name(panel, "y")
        errors = any(p.err_hi_py is not None or p.err_lo_py is not None for s in series for p in s.points)
        header = ["series", x_name, y_name] + ([f"{y_name} error +", f"{y_name} error -"] if errors else [])
        rows = []
        for s in series:
            for p in s.points:
                xy = read_values(panel, p.px, p.py)
                if xy is None:
                    continue
                x, y = xy
                row = [s.label, s.label if x is None else _number(x, panel.x.decimals, panel.x_cal.log),
                       _number(y, panel.y.decimals, panel.y_cal.log)]
                if errors:
                    for end in (p.err_hi_py, p.err_lo_py):
                        e = read_values(panel, p.px, end) if end is not None else None
                        row.append("" if e is None else _number(abs(e[1] - y), panel.y.decimals, False))
                rows.append(row)
        name = f"fig-{fig.tag}"
        if many:
            part = _file_part(panel.name or f"panel{i + 1}")
            while part in used:
                part += f"_{i + 1}"
            used.add(part)
            name += f"_{part}"
        out.append((name + ".csv", header, rows))
    return out


def save(fig: DigitizedFigure, folder: Path) -> List[Path]:
    """Writes the figure's files into `folder` (its paper's); returns the paths written. Files of an earlier save of
    the same figure that this one no longer has (a coordinate system removed) are removed."""
    from parameter_extractor.digitizing.annotate import save_digitized
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for name, header, rows in tables(fig):
        path = folder / name
        with path.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)
        written.append(path)
    for old in folder.glob(f"fig-{fig.tag}*.csv"):
        if old not in written and re.fullmatch(rf"fig-{re.escape(fig.tag)}(_.+)?\.csv", old.name):
            old.unlink()
    written += list(save_digitized(fig, folder))
    return written


def saved(folder: Path, tag: str) -> Optional[DigitizedFigure]:
    """A figure saved before in `folder` (to open it again), or None."""
    path = folder / f"fig-{tag}{SAVED_SUFFIX}"
    if not path.is_file():
        return None
    try:
        return DigitizedFigure.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception:
        return None
