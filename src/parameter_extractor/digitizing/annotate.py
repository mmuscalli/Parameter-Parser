"""
Audit trail for a digitized figure: <out_dir>/fig-<N>.digitized.json (the
calibration, every clicked pixel and its computed value, the suggestions the
user started from) and fig-<N>.digitized.png (the figure with the calibration
marks and clicked points drawn on it), so anyone can check what was read
from where.
"""
from __future__ import annotations
import json
from pathlib import Path
from typing import Tuple

from PIL import Image, ImageDraw

from parameter_extractor.digitizing.calibration import read_values
from parameter_extractor.schemas.figures import DigitizedFigure

SERIES_COLORS = ["#d62728", "#1f77b4", "#2ca02c", "#9467bd", "#ff7f0e", "#17becf",
                 "#e377c2", "#8c564b", "#bcbd22", "#7f7f7f"]
CALIBRATION_COLOR = "#0050c8"


def figure_area_box(fig: DigitizedFigure, width: int, height: int) -> list:
    """The detected figure area, widened to include every point, padded (page pixels). How the image was cut before
    2026-12-13 -- still the box for older .digitized.json files (no annotated_box)."""
    xs = [p.px for s in fig.series for p in s.points]
    ys = [p.py for s in fig.series for p in s.points]
    s = fig.render_scale
    box = [v * s for v in fig.figure_bbox] if fig.figure_bbox else [min(xs, default=0), min(ys, default=0),
                                                                     max(xs, default=width),
                                                                     max(ys, default=height)]
    if xs:
        box = [min(box[0], min(xs)), min(box[1], min(ys)), max(box[2], max(xs)), max(box[3], max(ys))]
    pad = 40
    return [max(0, box[0] - pad), max(0, box[1] - pad), min(width, box[2] + pad), min(height, box[3] + pad)]


def crop_box(fig: DigitizedFigure, width: int, height: int) -> list:
    """Where fig-<N>.digitized.png is cut from the page render. The detected figure area -- unless it is far larger
    than what was digitized (the figure finder took most of Riggi2023's page 7 for Fig. 2, 2026-12-13): then the
    points and calibration marks, with room for the axes' numbers and titles. Saved in the file (annotated_box)."""
    area = figure_area_box(fig, width, height)
    xs = [p.px for s in fig.series for p in s.points]
    ys = [p.py for s in fig.series for p in s.points]
    for panel in fig.panels:
        for cal in (panel.x_cal, panel.y_cal):
            for cp in (cal.p1, cal.p2):
                if cp is not None:
                    xs.append(cp.px)
                    ys.append(cp.py)
    if len(xs) < 2:
        return area
    # the axes' numbers, titles and (often slanted) category labels are left of and below the marks: more room there
    extent = 0.12 * max(max(xs) - min(xs), max(ys) - min(ys))
    near, far = 30 * fig.render_scale + extent, 75 * fig.render_scale + extent      # PDF points, at the render's scale
    tight = [max(area[0], min(xs) - far), max(area[1], min(ys) - near), min(area[2], max(xs) + near),
             min(area[3], max(ys) + far)]
    size = lambda b: max(1.0, b[2] - b[0]) * max(1.0, b[3] - b[1])   # noqa: E731
    return tight if size(area) > 1.3 * size(tight) else area


def save_digitized(fig: DigitizedFigure, out_dir: Path) -> Tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    record = fig.model_dump()
    for s_rec, series in zip(record["series"], fig.series):
        panel = fig.panels[series.panel]
        for p_rec, pt in zip(s_rec["points"], series.points):
            xy = read_values(panel, pt.px, pt.py)
            p_rec["x_axis_value"], p_rec["y_axis_value"] = xy if xy else (None, None)
    img = Image.open(fig.page_image).convert("RGB")
    box = crop_box(fig, img.width, img.height)
    record["annotated_box"] = box
    json_path = out_dir / f"fig-{fig.tag}.digitized.json"
    json_path.write_text(json.dumps(record, indent=2, ensure_ascii=False))

    draw = ImageDraw.Draw(img)
    xs, ys = [], []
    for i, panel in enumerate(fig.panels):
        for axis, cal in (("X", panel.x_cal), ("Y", panel.y_cal)):
            for k, cp in enumerate((cal.p1, cal.p2), start=1):
                if cp is None:
                    continue
                xs.append(cp.px); ys.append(cp.py)
                r = 14
                draw.line([(cp.px - r, cp.py), (cp.px + r, cp.py)], fill=CALIBRATION_COLOR, width=3)
                draw.line([(cp.px, cp.py - r), (cp.px, cp.py + r)], fill=CALIBRATION_COLOR, width=3)
                label = f"{axis}{k}" + (f"={cp.value:g}" if cp.value is not None else "")
                draw.text((cp.px + 8, cp.py + 6), label + (f" [{i + 1}]" if len(fig.panels) > 1 else ""),
                          fill=CALIBRATION_COLOR)
    for j, series in enumerate(fig.series):
        color = SERIES_COLORS[j % len(SERIES_COLORS)]
        for pt in series.points:
            xs.append(pt.px); ys.append(pt.py)
            draw.ellipse([pt.px - 7, pt.py - 7, pt.px + 7, pt.py + 7], outline=color, width=3)

    crop = img.crop([int(v) for v in box])
    legend = ImageDraw.Draw(crop)
    for j, series in enumerate(fig.series):
        legend.text((8, 8 + 14 * j), f"● {series.label} ({len(series.points)} pts)",
                    fill=SERIES_COLORS[j % len(SERIES_COLORS)])
    png_path = out_dir / f"fig-{fig.tag}.digitized.png"
    crop.save(png_path)
    return json_path, png_path
