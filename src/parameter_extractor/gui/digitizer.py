"""
The plot digitizer: a PlotDigitizer-style editor for one figure.

Left: the rendered page, zoomed to the figure. Trackpad: pinch to zoom,
two-finger scroll to move around; mouse: wheel to zoom; Cmd/Ctrl+scroll zooms
either way; drag in Pan mode. Right: tools.

  1. Set X axis / Set Y axis: click two points on each axis and type their
     values (tick marks far apart give the best accuracy). Log scales and
     slightly rotated scans are handled (digitizing/calibration.py).
  2. Variables: which template column each axis feeds, and a multiplier for
     unit conversion -- pre-filled from the model's suggestions when they
     arrive.
  3. Series: one per data set (legend entry / marker), each with its
     experimental conditions (composition, temperature, pH).
  4. Add points: click each data point of the selected series. Drag a point
     to move it; right-click (or Delete mode) removes one; Ctrl+Z undoes.
     Only the selected series is editable -- other series' points can't be
     grabbed, so new points can go right on top of them -- and "Show only the
     selected series" hides the others in crowded areas. Shift+click always
     adds a point, even on top of one of the same series. Tab / Shift+Tab (with the
     figure or the series list focused) selects the next / previous series.
  5. Optional automation: auto-calibrate (digitizing/auto_axes.py), 'Find similar
     points' from one example (auto_points.py), and 'Find points automatically' --
     bar tops / marker centres sorted into the series (auto_detect.py). 'Clear all
     axis markers' empties every coordinate system's calibration (Ctrl+Z undoes).
  6. Curve: click a line -- points along it go to the selected series, evenly spaced,
     at typed x values, at another series' x values or at the vertices it is drawn with.

A figure the PDF draws as vector graphics (digitizing/vectors.py) is read from its
drawing wherever it can be: clicks on a marker go to its exact centre (on a bar's top
edge, to its middle), axis clicks onto the drawn tick mark and axis line, 'Like an
example' and 'Find points automatically' take the drawn markers, bars and error bars,
and the Curve tool the drawn line. A figure that is a picture works on its pixels.

Several coordinate systems ("axes") are supported for multi-panel figures or
a second y-axis: each has its own calibration and columns, and each series
is read against one of them.
'Use in every coordinate system' copies the current one's rounding, columns,
log scales or category setting to all the others (one undo step).

Layout: suggestions (hidden when empty) and the Tool buttons on
top, then three tabs -- Axes (coordinate system, calibration, columns,
rounding, automatic calibration, data reproduced from), Series (list,
conditions, composition, additional options) and Points (series, automatic
point finding, the points table).

The editor works on a schemas.figures.DigitizedFigure; nothing here knows
about rows or files.
"""
from __future__ import annotations
import re
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from parameter_extractor.gui.widgets import mute, style_own  # noqa: E402
from PySide6.QtCore import QEvent, QPointF, QRectF, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QIcon, QKeySequence, QPainter, QPainterPath, QPen,
                           QPixmap, QShortcut)
from PySide6.QtWidgets import (
    QSpinBox, QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QCompleter, QFormLayout, QGraphicsEllipseItem,
    QGraphicsItem, QGraphicsPathItem, QGraphicsPixmapItem, QGraphicsScene, QGraphicsSimpleTextItem,
    QGraphicsView, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QDoubleSpinBox, QFrame, QSlider, QGridLayout, QSizePolicy, QListWidgetItem, QMenu, QPushButton, QScrollArea, QSplitter, QStyledItemDelegate,
    QApplication, QTableWidget, QTableWidgetItem, QTabWidget, QToolButton, QVBoxLayout, QWidget,
)

from parameter_extractor.digitizing import vectors
from parameter_extractor.digitizing.annotate import CALIBRATION_COLOR, SERIES_COLORS
from parameter_extractor.digitizing.auto_figure import (FigureImage, apply_plan as apply_plan_to, calibrate_panel,
                                                        fill_concentrations, find_points, fit_lines, fits_note,
                                                        frame_of, panel_sides,
                                                        with_new_column as _with_new_column,
                                                        with_shared as _with_shared)
from parameter_extractor.gui.widgets import ExpandingLineEdit
from parameter_extractor.digitizing.calibration import (
    CalibrationError, is_categorical, pixel_to_y, read_values, snap, try_pixel_to_data)
from parameter_extractor.schemas.figures import (
    AxisCalibration, AxisVariable, CalibrationPoint, DigitizedFigure, DigitizedPanel,
    DigitizedPoint, DigitizedSeries, FigurePlan, SeriesCondition, SpeciesAmount,
)

# (key, button, one-line hint under the tools, full explanation in the button's tooltip)
MODES = [("pan", "Pan", "Drag to move; scroll or pinch to zoom.", "Drag to move around; scroll to zoom."),
         ("x", "X axis", "Click two labelled ticks on the x axis, then type their values (Axes tab).",
          "Click two well-separated points on the x axis (e.g. two labelled ticks), then type their values in the "
          "Axes tab. The dashed guide through the two points should lie on the printed axis."),
         ("y", "Y axis", "Click two labelled ticks on the y axis, then type their values (Axes tab).",
          "Click two well-separated points on the y axis, then type their values in the Axes tab. The dashed guide "
          "through the two points should lie on the printed axis."),
         ("points", "Add points", "Click each point of the selected series. Drag to adjust; right-click removes.",
          "Click each data point of the selected series. Drag to adjust; right-click to remove; Shift+click adds a "
          "point on top of an existing one; Ctrl+Z undoes."),
         ("curve", "Curve", "Click a line: points along it are shown, to add to the selected series (Find tab: where).",
          "Click a line or curve of the plot: points along it are added to the selected series -- evenly spaced, at "
          "x values you type, at another series' x values, or at every vertex the line is drawn with (Find tab, "
          "'Points along a curve'). A line the PDF draws is read from its drawing exactly; in a picture it is "
          "followed by its colour. They are shown first: Add (Enter) keeps them, Discard (Esc) drops them."),
         ("peaks", "Peaks", "Click a spectrum's or chromatogram's trace: its peaks are shown, to add to the selected "
          "series.",
          "Spectra, chromatograms, mass spectra: click the trace (a noisy line or a stick spectrum) and its peaks are "
          "added to the selected series -- each peak's position and height, and its area. The trace is read by its "
          "colour inside the plot's frame. They are shown first: the Find tab's Prominence, Apart and At most sliders "
          "change them as they move; Add (Enter) keeps them, Discard (Esc) drops them."),
         ("legend", "Legend", "Click a legend entry (in the plot or the caption): a series named from it, and the "
          "markers drawn like its symbol shown.",
          "Click an entry of the plot's legend (its symbol or its text), or of a legend written in the caption "
          "('♦ = glycine'): a new series is named from it, and the markers drawn like its symbol are shown, to add "
          "(Enter). A line without markers: the series is named, then use the Curve or Peaks tool on the line. The "
          "caption's whole legend can be added at once from the Find tab."),
         ("delete", "Delete", "Click a point of the selected series (or a check mark) to remove it.",
          "Click a point of the selected series to remove it, or an axis check's mark."),
         ("errors", "Error bars", "Click the ends of a point's error bars (above / below, or left / right).",
          "Click the ends of a point's error bars. A click above or below a point sets the end of its y error bar "
          "(the selected series' point nearest in x gets it); a click to its left or right sets the end of its x "
          "error bar (the point nearest in y). Right-click near a point removes its error bars; Ctrl+Z undoes."),
         ("box", "Box", "Click a box plot's box: its whiskers and quartiles go to the point.",
          "Box plots: in a drawn figure, click the box and its whiskers and quartiles are read from the drawing; in "
          "a picture, click the whisker top, the box top, the median, the box bottom and the whisker bottom (in any "
          "order). The median is the point's value; the quartiles and whisker ends are written beside it "
          "(..._q3, _q1, _whisker_high, _whisker_low). Right-click removes a point's box; Ctrl+Z undoes.")]
# the tool bar's groups (title, tools)
TOOL_GROUPS = [("Move", ["pan"]), ("Calibrate", ["x", "y"]), ("Place", ["points", "delete", "errors", "box"]),
               ("Find", ["curve", "peaks", "legend"])]
NONE_COLUMN = "(none -- not stored)"
# what an axis's plotted values are (label, log base, k of k / value)
TRANSFORMS = [("as plotted", "", 0.0), ("log10 of the value", "log10", 0.0), ("ln of the value", "ln", 0.0),
              ("1 / value", "", 1.0), ("1000 / value", "", 1000.0), ("10⁴ / value", "", 1e4)]
# where the Curve tool puts points along a line (label, key)
CURVE_CHOICES = [("evenly spaced", "even"), ("at these x values", "values"), ("at another series' x values", "series"),
                 ("at every vertex it is drawn with", "vertices")]
# (label, decimals, snap to a whole number within this many pixels)
ROUND_CHOICES = [("exact", None, 0.0), ("whole numbers", 0, 0.0), ("1 decimal", 1, 0.0), ("2 decimals", 2, 0.0),
                 ("3 decimals", 3, 0.0), ("whole ±3 px, else 1 decimal", 1, 3.0),
                 ("whole ±3 px, else 2 decimals", 2, 3.0)]
# the '+' menu of the Axes tab: kinds of coordinate system to add (label, kind)
PANEL_KINDS = [("Another panel", "panel"), ("A second y axis for this panel (right side)", "right"),
               ("The upper part of a broken y axis", "broken_y"), ("The right part of a broken x axis", "broken_x"),
               ("An inset", "inset")]
# 'Use these settings in every coordinate system' (menu entry, what it copies)
COPY_CHOICES = [("Rounding", "rounding"), ("Columns and multipliers", "columns"), ("Log scales", "log"),
                ("Categories (x axis)", "categories"), ("All of these", "all")]


def _transform_index(var) -> int:
    """The TRANSFORMS entry an axis's settings (or its title) amount to."""
    from parameter_extractor.ingestion.flatten_to_template import log_base, reciprocal_of
    base = log_base(var)
    if base:
        return 1 if base == "log10" else 2
    k = reciprocal_of(var)
    return next((i for i, (_l, b, kk) in enumerate(TRANSFORMS) if not b and kk and abs(kk - k) < 1e-9), 0) if k else 0


def _same_size(a, b) -> bool:
    """Two figures laid out alike: the same render scale and figure areas of the same size (within 2 %)."""
    if not a.figure_bbox or not b.figure_bbox or abs(a.render_scale - b.render_scale) > 1e-6:
        return False
    wa, ha = a.figure_bbox[2] - a.figure_bbox[0], a.figure_bbox[3] - a.figure_bbox[1]
    wb, hb = b.figure_bbox[2] - b.figure_bbox[0], b.figure_bbox[3] - b.figure_bbox[1]
    return wa > 0 and ha > 0 and abs(wa - wb) <= 0.02 * wa and abs(ha - hb) <= 0.02 * ha


class _NoteLabel(QLabel):
    """A wrapped note that hides itself while it has no text (the suggestions box)."""
    def __init__(self):
        super().__init__("", wordWrap=True)
        self.setVisible(False)

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setVisible(bool(text))


class _ElidedLabel(QLabel):
    """One line of text cut to the room it has ('…', the whole text in its tooltip): it never asks for more, so a
    long series name doesn't widen the window."""

    def __init__(self, text: str = "", max_width: int = 0):
        super().__init__()
        self._full = ""
        self._max = max_width
        self.setSizePolicy(QSizePolicy.Policy.Ignored if not max_width else QSizePolicy.Policy.Preferred,
                           QSizePolicy.Policy.Fixed)
        self.setText(text)

    def setText(self, text: str) -> None:
        self._full = text or ""
        self.setToolTip(self._full)
        super().setText(self._full)
        self.updateGeometry()
        self.update()

    def text(self) -> str:
        return self._full

    def sizeHint(self):
        hint = super().sizeHint()
        if self._max:
            hint.setWidth(min(hint.width(), self._max))
        return hint

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setWidth(min(hint.width(), 40))
        return hint

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.setFont(self.font())
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, self.width())
        painter.drawText(self.rect(), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), shown)


class _HintLabel(QLabel):
    """The tools' hint line: its whole text in its tooltip too (it shows two lines at most)."""

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setToolTip(text)


def _muted(text: str) -> QLabel:
    label = QLabel(text)
    mute(label)
    return label


def _section(title: str, help_text: str = "") -> QLabel:
    """A bold sub-heading inside a tab (hover for the longer explanation)."""
    label = QLabel(title)
    label.setStyleSheet("font-weight: 600; margin-top: 6px;")
    if help_text:
        label.setToolTip(help_text)
    return label


def _titled_row(title: str, add, remove, what: str) -> QHBoxLayout:
    """A section heading with small add / remove buttons at its right."""
    row = QHBoxLayout()
    row.addWidget(_section(title))
    row.addStretch(1)
    for text, slot, tip in (("+", add, f"Add a {what}"), ("−", remove, f"Remove the selected {what}")):
        b = QToolButton(text=text, clicked=slot)
        b.setToolTip(tip)
        row.addWidget(b)
    return row


def _expander(title: str):
    """(toggle button, body widget): a section closed until its arrow is clicked."""
    button = QToolButton(text=title, checkable=True, checked=False)
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    button.setArrowType(Qt.ArrowType.RightArrow)
    button.setStyleSheet("QToolButton { border: none; font-weight: 600; }")
    body = QWidget(visible=False)

    def toggle(on: bool) -> None:
        body.setVisible(on)
        button.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
    button.toggled.connect(toggle)
    return button, body


FIXED_CONDITION_ROWS = 2     # temperature and pH head the Conditions table


class _ColumnDelegate(QStyledItemDelegate):
    """Column cells: free text with suggestions from the known columns (a name that isn't
    one becomes a new variable, offered in the review)."""
    def __init__(self, columns: List[str], parent=None):
        super().__init__(parent)
        self.columns = columns

    def createEditor(self, parent, option, index):
        editor = QLineEdit(parent)
        completer = QCompleter(self.columns, editor)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        editor.setCompleter(completer)
        return editor
HIT_RADIUS_PX = 12   # screen pixels


def _fmt(v: Optional[float]) -> str:
    return "" if v is None else f"{v:.6g}"


def _parse_float(text: str) -> Optional[float]:
    try:
        return float(text.strip().replace(",", "."))
    except ValueError:
        return None



def _px_for_x(panel: DigitizedPanel, curve, value: float) -> Optional[float]:
    """The pixel x along a curve where the coordinate system reads `value` on its x axis (None outside the curve's
    extent, or without an x calibration)."""
    lo, hi = float(curve.pts[:, 0].min()), float(curve.pts[:, 0].max())
    level = float(sorted(curve.pts[:, 1])[len(curve.pts) // 2])

    def read(px):
        xy = try_pixel_to_data(panel, px, level)
        return None if not xy or xy[0] is None else xy[0]
    a, b = read(lo), read(hi)
    if a is None or b is None or a == b:
        return None
    if not min(a, b) - 1e-9 * abs(b - a) <= value <= max(a, b) + 1e-9 * abs(b - a):
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        m = read(mid)
        if m is None:
            return None
        if (m < value) == (a < b):
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


class PointItem(QGraphicsEllipseItem):
    """A data point marker: constant on-screen size, draggable."""

    def __init__(self, series_idx: int, point_idx: int, color: QColor, on_moved: Callable,
                 editable: bool = True, snap_to: Optional[Callable] = None):
        # the selected series' points (the editable ones) stand out: larger, solid, with a white halo; the others
        # small and faint
        r = 7.0 if editable else 4.0
        super().__init__(-r, -r, 2 * r, 2 * r)
        self.series_idx, self.point_idx, self._on_moved = series_idx, point_idx, on_moved
        self._snap = snap_to             # rounds a dragged point to the axes' precision
        self.editable = editable
        if editable:
            self.setPen(QPen(color, 3))
            self.setBrush(QBrush(QColor(color.red(), color.green(), color.blue(), 90)))
        else:
            faint = QColor(color)
            faint.setAlpha(120)
            self.setPen(QPen(faint, 1.5))
            self.setBrush(QBrush(Qt.BrushStyle.NoBrush))
        flags = (QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations
                 | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        if editable:
            flags |= QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            self.setCursor(Qt.CursorShape.SizeAllCursor)
        else:
            self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)   # clicks pass through
        self.setFlags(flags)
        self.setZValue(10 if editable else 5)

    def boundingRect(self) -> QRectF:
        return super().boundingRect().adjusted(-3, -3, 3, 3)

    def paint(self, painter, option, widget=None) -> None:
        super().paint(painter, option, widget)
        if self.editable:                          # a white halo: the selected series reads on dark ink too
            painter.setPen(QPen(QColor(255, 255, 255, 220), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(self.rect().adjusted(-2, -2, 2, 2))

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange and self._snap is not None:
            return self._snap(value)
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            self._on_moved(self.series_idx, self.point_idx, self.pos())
        return super().itemChange(change, value)


# modes in which a click places something: the magnifier follows the cursor in them
PLACING_MODES = ("x", "y", "points", "curve", "delete", "errors", "box", "check_x", "check_y", "example", "peaks",
                 "legend", "z", "corner_0", "corner_1", "corner_2")
# hints for the modes started from a button rather than a tool (key: hint)
OTHER_MODES = {"check_x": "Click a third labelled tick on the x axis, then type its value (Axes tab).",
               "check_y": "Click a third labelled tick on the y axis, then type its value (Axes tab).",
               "z": "Click one end of the colour bar, then the other; type their values (Axes tab, Colour scale).",
               "corner_0": "Click corner A of the ternary diagram (where component A is 100 %).",
               "corner_1": "Click corner B of the ternary diagram.",
               "corner_2": "Click corner C of the ternary diagram.",
               "title_x": "Click the x axis's title in the figure: its words are read into the axis's name.",
               "title_y": "Click the y axis's title in the figure (it may run up the side): its words are read into "
                          "the axis's name."}


class Loupe(QWidget):
    """The magnifier: the figure around the cursor, enlarged, in a small round window beside it (mouse clicks go
    through to the figure)."""
    SIZE = 150
    ZOOM = 4.0

    def __init__(self, canvas: "PlotCanvas"):
        super().__init__(canvas.viewport())
        self.canvas = canvas
        self.centre = QPointF()
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def follow(self, view_pos, scene_pos: QPointF) -> None:
        """Beside the cursor (up and to the right, turned back at the window's edges), showing `scene_pos`."""
        self.centre = scene_pos
        gap, w = 24, self.canvas.viewport().width()
        x = view_pos.x() + gap if view_pos.x() + gap + self.SIZE < w else view_pos.x() - gap - self.SIZE
        y = view_pos.y() - gap - self.SIZE if view_pos.y() - gap - self.SIZE > 0 else view_pos.y() + gap
        self.move(int(max(0, x)), int(max(0, y)))
        self.show()
        self.raise_()
        self.update()

    def source_rect(self) -> QRectF:
        """The part of the figure shown, in scene pixels: ZOOM times the view's own magnification."""
        scale = max(self.canvas.transform().m11(), 1e-6) * self.ZOOM
        half = self.SIZE / scale / 2
        return QRectF(self.centre.x() - half, self.centre.y() - half, 2 * half, 2 * half)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addEllipse(QRectF(1, 1, self.SIZE - 2, self.SIZE - 2))
        painter.setClipPath(clip)
        painter.fillRect(self.rect(), QColor("white"))
        self.canvas.scene().render(painter, QRectF(0, 0, self.SIZE, self.SIZE), self.source_rect())
        painter.setClipping(False)
        mid = self.SIZE / 2
        painter.setPen(QPen(QColor(CALIBRATION_COLOR), 1))
        for a, b in (((mid - 12, mid), (mid - 3, mid)), ((mid + 3, mid), (mid + 12, mid)),
                     ((mid, mid - 12), (mid, mid - 3)), ((mid, mid + 3), (mid, mid + 12))):
            painter.drawLine(QPointF(*a), QPointF(*b))
        painter.setPen(QPen(QColor("#555555"), 2))
        painter.drawEllipse(QRectF(1, 1, self.SIZE - 2, self.SIZE - 2))
        painter.end()


class PlotCanvas(QGraphicsView):
    clicked = Signal(float, float, object)     # scene x, scene y, Qt.MouseButton
    hovered = Signal(float, float)
    cycle_series = Signal(int)                 # Tab: +1, Shift+Tab: -1
    number_key = Signal(int)                   # 1-9: that series

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setMouseTracking(True)
        self.mode = "pan"
        self._pixmap_item: Optional[QGraphicsPixmapItem] = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.loupe = Loupe(self)
        self.magnify = False

    def event(self, event) -> bool:
        """Tab / Shift+Tab select the next / previous series instead of moving the focus."""
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            self.cycle_series.emit(-1 if event.key() == Qt.Key.Key_Backtab else 1)
            return True
        return super().event(event)

    # arrow keys move the current point by a pixel (Shift: five); `nudge(dx, dy)` says whether it did
    ARROWS = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
    nudge = None
    on_enter = None                            # Enter / Esc: a preview kept / dropped (say whether one was shown)
    on_escape = None

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.on_enter is not None and self.on_enter():
            return
        if key == Qt.Key.Key_Escape and self.on_escape is not None and self.on_escape():
            return
        if Qt.Key.Key_1 <= key <= Qt.Key.Key_9 and not event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            self.number_key.emit(key - Qt.Key.Key_0)
            return
        if key in self.ARROWS and self.nudge is not None:
            step = 5.0 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1.0
            dx, dy = self.ARROWS[key]
            if self.nudge(dx * step, dy * step):
                return
        super().keyPressEvent(event)

    def set_image(self, path: str) -> None:
        self.scene().clear()
        self._pixmap_item = self.scene().addPixmap(QPixmap(path))
        self.scene().setSceneRect(self._pixmap_item.boundingRect())

    def zoom_to(self, rect: QRectF) -> None:
        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag if mode == "pan"
                         else QGraphicsView.DragMode.NoDrag)
        self.viewport().setCursor(Qt.CursorShape.OpenHandCursor if mode == "pan"
                                  else Qt.CursorShape.CrossCursor)

    def zoom_by(self, factor: float) -> None:
        current = self.transform().m11()
        if factor > 0 and 0.05 < current * factor < 40:
            self.scale(factor, factor)

    def wheelEvent(self, event) -> None:
        """Mouse wheel zooms. A trackpad's two-finger scroll (it reports pixel
        deltas) pans instead, as elsewhere on macOS; Cmd/Ctrl+scroll zooms either way."""
        zoom_modifier = event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
        if not event.pixelDelta().isNull() and not zoom_modifier:
            return super().wheelEvent(event)
        delta = event.angleDelta().y() or event.pixelDelta().y()
        self.zoom_by(1.15 ** (delta / 120))

    def viewportEvent(self, event) -> bool:
        """Trackpad pinch (macOS native zoom gesture)."""
        if (event.type() == QEvent.Type.NativeGesture
                and event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture):
            self.zoom_by(1.0 + event.value())
            return True
        return super().viewportEvent(event)

    def mousePressEvent(self, event) -> None:
        self.setFocus()                                 # so Tab reaches the canvas after a click
        if self.mode == "pan" or event.button() == Qt.MouseButton.MiddleButton:
            return super().mousePressEvent(event)
        item = self.itemAt(event.position().toPoint())
        if (isinstance(item, PointItem) and item.editable and self.mode == "points"
                and event.button() == Qt.MouseButton.LeftButton
                and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            return super().mousePressEvent(event)      # start dragging the point
        pos = self.mapToScene(event.position().toPoint())
        self.clicked.emit(pos.x(), pos.y(), event.button())

    def mouseMoveEvent(self, event) -> None:
        pos = self.mapToScene(event.position().toPoint())
        self.hovered.emit(pos.x(), pos.y())
        if self.magnify and self.mode in PLACING_MODES:
            self.loupe.follow(event.position(), pos)
        elif self.loupe.isVisible():
            self.loupe.hide()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self.loupe.hide()
        super().leaveEvent(event)

    def set_magnifier(self, on: bool) -> None:
        self.magnify = bool(on)
        if not on:
            self.loupe.hide()

    def scene_hit_radius(self) -> float:
        return HIT_RADIUS_PX / max(self.transform().m11(), 1e-6)


class DigitizerWidget(QWidget):
    changed = Signal()

    def __init__(self, figure: DigitizedFigure, template_columns: List[str], parent=None, plain: bool = False):
        """`plain`: a figure read for itself, not for a dataset (gui/plot_digitizer.py): the axes get names
        instead of columns, and the series' conditions, compositions and the figure's dataset settings are left
        out."""
        super().__init__(parent)
        self.fig = figure
        self.plain = plain
        self.columns = [] if plain else template_columns
        self.panel_idx = 0
        self.series_idx = -1
        self._undo: List[tuple] = []
        self._pending_plan: Optional[FigurePlan] = None
        self._updating = False
        self.current_point: Optional[Tuple[int, int]] = None      # the point the arrow keys move
        self.sibling_figures: Optional[Callable[[], List[Tuple[str, DigitizedFigure]]]] = None

        self.canvas = PlotCanvas()
        self.canvas.set_image(figure.page_image)
        self.canvas.clicked.connect(self._on_canvas_click)
        self.canvas.hovered.connect(self._on_hover)
        self.canvas.cycle_series.connect(self.select_next_series)
        self.canvas.number_key.connect(self.select_series_number)
        self.canvas.nudge = self.nudge
        self.hover_label = QLabel(" ")
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        self._left_layout = lv
        lv.addWidget(self._build_series_strip())
        lv.addWidget(self.canvas, 1)
        lv.addWidget(self.hover_label)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setSpacing(8)
        # suggestions (and warnings like "may duplicate a table") go first, where they're seen; hidden when empty
        self.suggestion_label = _NoteLabel()
        self.suggestion_label.setStyleSheet("background: palette(alternate-base); padding: 6px; border-radius: 4px;")
        self.apply_plan_btn = QPushButton("Apply suggestions", clicked=self._apply_pending_plan,
                                          visible=False)
        rv.addWidget(self.suggestion_label)
        rv.addWidget(self.apply_plan_btn)
        toolbar = self._build_modes()
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self._build_axes_box(), "Axes")
        self.tabs.addTab(self._build_series_box(), "Series")
        self.tabs.addTab(self._build_find_box(), "Find")
        figure_page = self._build_figure_box()
        if plain:                         # its settings are the dataset's; kept (their switches are read), not shown
            figure_page.setParent(self)
            figure_page.hide()
        else:
            self.tabs.addTab(figure_page, "Figure")
        rv.addWidget(self.tabs, 1)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setWidget(right)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)   # the tools fit the width
        scroll.setMinimumWidth(420)

        split = self.split = QSplitter()
        split.addWidget(left)
        split.addWidget(scroll)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(toolbar)
        layout.addWidget(split, 1)
        self._build_preview_bar()

        QShortcut(QKeySequence.StandardKey.Undo, self, activated=self.undo)
        app = QApplication.instance()
        if app is not None:                        # Tab / Shift+Tab: the series, wherever the focus is in here
            app.installEventFilter(self)
        self.magnifier_box.setChecked(QSettings().value("digitizer/magnifier", False, type=bool))
        self._refresh_panels()
        self._refresh_series_list()
        # placing points first: an axis marker placed by a stray click would move a calibration already made
        # (by the suggestions or automatically); the Calibrate tools are one click away
        self.set_mode("points")
        self.redraw()

    @property
    def panel_name(self):
        """The coordinate system's name field: the combo box's own line edit, asked for each time (not kept)."""
        return self.panel_combo.lineEdit()

    def start_tour(self) -> None:
        """The walkthrough of this window (gui/digitizer_tour.py), over the window the editor is in."""
        from parameter_extractor.gui.digitizer_tour import tour_steps
        from parameter_extractor.gui.tour import GuidedTour
        if getattr(self, "tour", None) is not None:
            return

        def ended(_finished):
            self.tour = None
            self.tour_btn.setEnabled(True)
        self.tour = GuidedTour(self.window(), tour_steps(self), persistent=False, on_end=ended,
                               skip_label="End walkthrough")
        self.tour_btn.setEnabled(False)
        self.tour.start()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        total = sum(self.split.sizes())
        if total > 0:                              # the tools take ~40%, at least what they need
            right = max(480, int(total * 0.4))
            self.split.setSizes([max(total - right, 200), right])
        if self.fig.figure_bbox:
            s, (x0, top, x1, bottom) = self.fig.render_scale, self.fig.figure_bbox
            pad = 15
            self.canvas.zoom_to(QRectF((x0 - pad) * s, (top - pad) * s,
                                       (x1 - x0 + 2 * pad) * s, (bottom - top + 2 * pad) * s))

    # ---- layout --------------------------------------------------------------
    # (less to read at once. Short labels on the controls, the explanations in their tooltips;
    # settings only shown where they apply -- one coordinate system has no 'Read against' or 'Copy to all'; the
    # figure-wide settings and the automatic helpers' switches together on a Figure tab.)

    def _build_series_strip(self) -> QWidget:
        """Above the figure, whatever tab is open: the series new points go to -- its colour, name, how its markers
        look in the figure, its coordinate system and points -- with buttons to the previous / next one."""
        strip = self.series_strip = QFrame()
        strip.setObjectName("seriesStrip")
        h = QHBoxLayout(strip)
        h.setContentsMargins(8, 4, 8, 4)
        h.setSpacing(8)
        self.strip_prev = QToolButton(text="◀", clicked=lambda: self.select_next_series(-1))
        self.strip_prev.setToolTip("The previous series (Shift+Tab)")
        self.strip_next = QToolButton(text="▶", clicked=lambda: self.select_next_series(1))
        self.strip_next.setToolTip("The next series (Tab)")
        self.strip_swatch = QLabel()
        self.strip_swatch.setFixedSize(18, 18)
        self.strip_name = _ElidedLabel(max_width=320)
        style_own(self.strip_name, "font-weight: bold; font-size: 15px;")
        self.strip_details = _ElidedLabel()
        mute(self.strip_details)
        self.strip_add = QToolButton(text="+ New series", clicked=lambda: self.add_series())
        self.strip_add.setToolTip("Add a series and select it.")
        h.addWidget(self.strip_prev)
        h.addWidget(self.strip_next)
        h.addWidget(self.strip_swatch)
        h.addWidget(self.strip_name)
        h.addWidget(self.strip_details, 1)
        h.addWidget(self.strip_add)
        self._marker_cache: dict = {}
        self.series_marker_text: dict = {}          # what a legend said a series' symbol is, by series label
        return strip

    def _marker_look(self, si: int) -> str:
        """How the series' markers look in the figure ('filled circles, black'): what its legend entry said, else
        read at its first points (the drawing, else the image); '' when none can be told (bars, a line)."""
        s = self.fig.series[si]
        if s.label in self.series_marker_text:
            return self.series_marker_text[s.label]
        pts = [(round(p.px), round(p.py)) for p in s.points[:5]]
        if not pts:
            return ""
        key = (si, tuple(pts))
        if key in self._marker_cache:
            return self._marker_cache[key]
        from parameter_extractor.digitizing.auto_detect import COLOURS, SOLID, _colour_distance, find_markers, shape_of
        looks = []
        for x, y in pts:
            box = (x - 9, y - 9, x + 9, y + 9)
            try:
                found = (vectors.markers(self._image.vectors, box, self._image.rgb) if self._image.vectors
                         else find_markers(self._image.rgb, box))
            except Exception:                    # an odd image: no description, never an error
                found = []
            near = [f for f in found if abs(f.x - x) <= 4 and abs(f.y - y) <= 4]
            if near:
                f = min(near, key=lambda f: (f.x - x) ** 2 + (f.y - y) ** 2)
                colour = min((n for n in COLOURS if n not in ("gray", "violet")),
                             key=lambda n: _colour_distance(COLOURS[n], f.color))
                shape = shape_of(f)
                fill = "" if f.shape else ("filled " if f.filled > SOLID else "open ")
                looks.append(f"{fill}{shape}s, {colour}")
        text = max(set(looks), key=looks.count) if looks else ""
        self._marker_cache[key] = text
        return text

    def _refresh_series_strip(self) -> None:
        s = self.series
        n = len(self.fig.series)
        self.strip_prev.setEnabled(n > 1)
        self.strip_next.setEnabled(n > 1)
        if s is None:
            self.strip_swatch.clear()
            self.strip_name.setText("No series selected")
            self.strip_details.setText("Add one (+ New series), or let the Legend tool or the Find tab make them.")
            return
        colour = QColor(SERIES_COLORS[self.series_idx % len(SERIES_COLORS)])
        pix = QPixmap(18, 18)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(colour, 3))
        painter.setBrush(QBrush(QColor(colour.red(), colour.green(), colour.blue(), 110)))
        painter.drawEllipse(2, 2, 14, 14)
        painter.end()
        self.strip_swatch.setPixmap(pix)
        self.strip_name.setText(s.label)
        panel = self.fig.panels[min(s.panel, len(self.fig.panels) - 1)]
        look = self._marker_look(self.series_idx)
        parts = [f"{self.series_idx + 1} of {n}"]
        if look:
            parts.append(look)
        if len(self.fig.panels) > 1:
            parts.append(f"on '{panel.name}'")
        parts.append(f"{len(s.points)} point" + ("" if len(s.points) == 1 else "s"))
        self.strip_details.setText("  ·  ".join(parts))

    def _build_modes(self) -> QWidget:
        """The tools, in one bar across the window's top, in groups (moving about, calibrating, placing by hand,
        finding), with the magnifier and undo at its end and a one-line hint for the current tool under it (the full
        text in each tool's tooltip)."""
        box = self.toolbar = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(8, 6, 8, 0)
        v.setSpacing(2)
        row = QHBoxLayout()
        row.setSpacing(3)
        self.mode_group = QButtonGroup(self)
        self.mode_buttons = {}
        labels = {k: (label, hint) for k, label, _short, hint in MODES}
        for gi, (title, keys) in enumerate(TOOL_GROUPS):
            if gi:
                row.addSpacing(6)
                sep = QFrame()
                sep.setFrameShape(QFrame.Shape.VLine)
                sep.setFrameShadow(QFrame.Shadow.Sunken)
                row.addWidget(sep)
                row.addSpacing(6)
            row.addWidget(_muted(title))
            for key in keys:
                label, hint = labels[key]
                b = QToolButton(text=label, checkable=True)
                b.setToolTip(hint)
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
                b.clicked.connect(lambda _=False, k=key: self.set_mode(k))
                self.mode_group.addButton(b)
                self.mode_buttons[key] = b
                row.addWidget(b)
        row.addStretch(1)
        self.magnifier_box = QCheckBox("Magnifier")
        self.magnifier_box.setToolTip("While placing markers or points, show the figure around the cursor "
                                      "enlarged beside it.")
        self.magnifier_box.toggled.connect(self._on_magnifier)
        row.addWidget(self.magnifier_box)
        undo = self.undo_btn = QToolButton(text="Undo")
        undo.setToolTip("Undo the last change (Ctrl+Z / Cmd+Z).")
        undo.clicked.connect(self.undo)
        row.addWidget(undo)
        self.tour_btn = QToolButton(text="Walkthrough")
        self.tour_btn.setToolTip("A guided walk through this window: the tools, the series, each tab and the keys.")
        self.tour_btn.clicked.connect(lambda: self.start_tour())
        row.addWidget(self.tour_btn)
        v.addLayout(row)
        self.mode_hint = _HintLabel()
        mute(self.mode_hint)
        self.mode_hint.setWordWrap(True)
        # two lines, whatever it says: a longer hint never moves the figure or widens the window (the rest in its
        # tooltip)
        self.mode_hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.mode_hint.setFixedHeight(2 * self.mode_hint.fontMetrics().lineSpacing() + 4)
        self.mode_hint.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        v.addWidget(self.mode_hint)
        return box

    def _build_axes_box(self) -> QWidget:
        """Axes tab: the coordinate system (kind, automatic calibration), then one box per axis -- its markers, the
        check from a third tick, its scale, what its values are, its column and rounding -- one under another; a
        ternary diagram's corners and a colour scale in boxes of their own."""
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(8)

        prow = QHBoxLayout()
        self.panel_combo = QComboBox(editable=True)
        self.panel_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.panel_combo.setToolTip("Each panel of the figure, or a second y axis, is its own coordinate system with "
                                    "its own calibration and columns. Type in the box to rename the current one "
                                    "(e.g. the panel letter).")
        self.panel_combo.currentIndexChanged.connect(self._on_panel_selected)
        self.panel_combo.lineEdit().editingFinished.connect(self._on_panel_name)
        add_panel = QToolButton(text="+")
        add_panel.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        add_panel.setToolTip("Add a coordinate system: another panel, a second y axis, the other part of a broken "
                             "axis, or an inset.")
        add_menu = QMenu(add_panel)
        for label, kind in PANEL_KINDS:
            add_menu.addAction(label, lambda k=kind: self.add_panel_like(k))
        add_panel.setMenu(add_menu)
        self.add_panel_btn = add_panel
        self.copy_settings_btn = QPushButton("Copy to all")
        self.copy_settings_btn.setToolTip("Copy this coordinate system's settings to all the others (e.g. one "
                                          "rounding for every panel of a multi-panel bar chart). Ctrl+Z undoes.")
        menu = QMenu(self.copy_settings_btn)
        for label, what in COPY_CHOICES:
            menu.addAction(label, lambda w=what: self.apply_to_all_panels(w))
        self.copy_settings_btn.setMenu(menu)
        prow.addWidget(QLabel("Coordinate system:"))
        prow.addWidget(self.panel_combo, 1)
        prow.addWidget(add_panel)
        prow.addWidget(self.copy_settings_btn)
        v.addLayout(prow)

        krow = QHBoxLayout()
        krow.addWidget(QLabel("Kind:"))
        self.kind_combo = QComboBox()
        self.kind_combo.addItems(["x–y plot", "ternary diagram"])
        self.kind_combo.setToolTip("A ternary diagram is calibrated by its three corners: each point's three "
                                   "components (A, B, C) go in three columns.")
        self.kind_combo.currentIndexChanged.connect(self._on_kind)
        krow.addWidget(self.kind_combo)
        krow.addStretch(1)
        self.settings_from_btn = QPushButton("Settings from…")
        self.settings_from_btn.setToolTip("Use another figure's settings here: its coordinate systems' names, "
                                          "columns, multipliers, rounding, scales and transforms -- and its "
                                          "calibration markers too when the two figures are the same size. Ctrl+Z "
                                          "undoes.")
        self.settings_from_menu = QMenu(self.settings_from_btn)
        self.settings_from_menu.aboutToShow.connect(self._fill_settings_from)
        self.settings_from_btn.setMenu(self.settings_from_menu)
        self.settings_from_btn.setVisible(False)          # shown when the window knows other figures
        krow.addWidget(self.settings_from_btn)
        v.addLayout(krow)

        self.auto_status = _NoteLabel()
        mute(self.auto_status)
        v.addWidget(self.auto_status)
        self.tick_status = _NoteLabel()               # the checks of the calibration, where they are seen
        v.addWidget(self.tick_status)

        self.cal_edits, self.var_widgets, self.var_hints, self.log_value_boxes = {}, {}, {}, {}
        self.axis_boxes, self._axis_rows, self.corner_edits = {}, {}, {}
        for axis in ("x", "y", "c"):
            box = QGroupBox()
            grid = QGridLayout(box)
            grid.setHorizontalSpacing(8)
            grid.setVerticalSpacing(5)
            grid.setColumnStretch(1, 1)
            rows = self._axis_rows[axis] = {}

            def add_row(key, label, widget, rows=rows, grid=grid):
                r = grid.rowCount()
                lab = _muted(label)
                grid.addWidget(lab, r, 0)
                grid.addWidget(widget, r, 1)
                rows[key] = (lab, widget)

            if axis != "c":
                name = axis.upper()
                markers = QWidget()
                mrow = QHBoxLayout(markers)
                mrow.setContentsMargins(0, 0, 0, 0)
                for k in (1, 2):
                    status = QLabel()
                    status.setMinimumWidth(34)
                    edit = QLineEdit(placeholderText="value")
                    edit.setMinimumWidth(60)
                    edit.setToolTip(f"The value printed at {name}{k} (place it with the {name} axis tool).")
                    edit.editingFinished.connect(lambda a=axis, kk=k: self._on_cal_value(a, kk))
                    self.cal_edits[(axis, k)] = (status, edit)
                    mrow.addWidget(status)
                    mrow.addWidget(edit, 1)
                add_row("markers", "Markers", markers)

                check = QWidget()
                crow = QHBoxLayout(check)
                crow.setContentsMargins(0, 0, 0, 0)
                check_btn = QToolButton(text="Place")
                check_btn.setToolTip(f"Check the {axis} calibration: click a third labelled tick on the figure and "
                                     f"type its value; the note under the boxes says how far off the markers read "
                                     f"it.")
                check_btn.clicked.connect(lambda _=False, a=axis: self.set_mode(f"check_{a}"))
                check_edit = QLineEdit(placeholderText="value")
                check_edit.setFixedWidth(70)
                check_edit.editingFinished.connect(lambda a=axis: self._on_check_value(a))
                check_clear = QToolButton(text="×")
                check_clear.setToolTip("Remove the check (also: right-click it, or the Delete tool).")
                check_clear.clicked.connect(lambda _=False, a=axis: self.remove_check(a))
                self.cal_edits[(axis, "check")] = (check_btn, check_edit)
                self.cal_edits[(axis, "check_clear")] = check_clear
                crow.addWidget(check_btn)
                crow.addWidget(check_edit)
                crow.addWidget(check_clear)
                crow.addStretch(1)
                add_row("check", "Check", check)

                scale = QWidget()
                srow = QHBoxLayout(scale)
                srow.setContentsMargins(0, 0, 0, 0)
                log = QCheckBox("log scale")
                log.setToolTip("The axis is drawn on a logarithmic scale (tick values 1, 10, 100, ...).")
                log.toggled.connect(lambda on, a=axis: self._on_log(a, on))
                self.cal_edits[(axis, "log")] = log
                srow.addWidget(log)
                if axis == "x":
                    categories = QCheckBox("categories")
                    categories.setToolTip("Bars of categories on the x axis: no x calibration; each series' "
                                          "category goes in the X column (e.g. solid_material_name), from its "
                                          "condition for that column or else its name.")
                    categories.toggled.connect(self._on_categories)
                    self.cal_edits[("x", "categories")] = categories
                    srow.addWidget(categories)
                else:
                    sideways = QCheckBox("bars run sideways")
                    sideways.setToolTip("Bars running sideways: the categories down the side, the values along the "
                                        "bottom. Place the Y axis markers on the bottom axis (where the values are "
                                        "printed); the categories still go in the X column.")
                    sideways.toggled.connect(self._on_sideways)
                    self.cal_edits[("x", "sideways")] = sideways
                    srow.addWidget(sideways)
                srow.addStretch(1)
                add_row("scale", "Scale", scale)

                transform = QComboBox()
                for label, _base, _k in TRANSFORMS:
                    transform.addItem(label)
                transform.setToolTip("What the axis's plotted values are. Logarithms ('Log % yield', 'ln k') are "
                                     "stored as plotted, in a column of their own ('..._log10_...', '..._ln_...'). "
                                     "A reciprocal ('1000/T (K⁻¹)') is converted back to the quantity (1000 / value: "
                                     "kelvin, or °C for a temperature column in °C). Not for an axis that is only "
                                     "drawn on a log scale (use 'log scale' for that).")
                transform.currentIndexChanged.connect(lambda i, a=axis: self._on_transform(a, i))
                self.log_value_boxes[axis] = transform
                add_row("values", "Values are", transform)

            corner_i = {"x": 0, "y": 1, "c": 2}[axis]
            corner = QWidget()
            corow = QHBoxLayout(corner)
            corow.setContentsMargins(0, 0, 0, 0)
            cbtn = QToolButton(text="Place")
            cbtn.setToolTip(f"Click the diagram's corner where component {'ABC'[corner_i]} is 100 %.")
            cbtn.clicked.connect(lambda _=False, i=corner_i: self.set_mode(f"corner_{i}"))
            cstatus = QLabel()
            cstatus.setMinimumWidth(34)
            cedit = QLineEdit("100")
            cedit.setFixedWidth(70)
            cedit.setToolTip("The component's value at its own corner (100 for percentages, 1 for fractions).")
            cedit.editingFinished.connect(lambda i=corner_i: self._on_corner_value(i))
            self.corner_edits[corner_i] = (cbtn, cstatus, cedit)
            corow.addWidget(cbtn)
            corow.addWidget(cstatus)
            corow.addWidget(_muted("value there"))
            corow.addWidget(cedit)
            corow.addStretch(1)
            add_row("corner", "Corner", corner)

            combo, mult = self._column_combo(axis)
            colw = QWidget()
            colrow = QHBoxLayout(colw)
            colrow.setContentsMargins(0, 0, 0, 0)
            colrow.addWidget(combo, 1)
            if not self.plain:
                colrow.addWidget(_muted("×"))
            colrow.addWidget(mult)
            add_row("column", "Name" if self.plain else "Column", colw)
            rounding = QComboBox()
            for text, _, _ in ROUND_CHOICES:
                rounding.addItem(text)
            rounding.setToolTip(f"Round these values: points snap to this precision when placed or dragged (e.g. "
                                f"whole numbers for an oligomer length), and the stored values are rounded. "
                                f"'whole ±3 px' snaps to a whole number when the point is within 3 pixels of one.")
            rounding.currentIndexChanged.connect(lambda idx, a=axis: self._on_rounding(a, idx))
            self.cal_edits[(axis, "round")] = rounding
            rw = QWidget()
            rrow = QHBoxLayout(rw)
            rrow.setContentsMargins(0, 0, 0, 0)
            rrow.addWidget(rounding)
            rrow.addStretch(1)
            add_row("rounding", "Rounding", rw)
            hint = _NoteLabel()
            mute(hint)
            self.var_hints[axis] = hint
            grid.addWidget(hint, grid.rowCount(), 0, 1, 2)
            self.var_widgets[axis] = (combo, mult)
            self.axis_boxes[axis] = box
            v.addWidget(box)

        # a colour scale: a third variable shown by colour (colour-coded points, heatmap cells)
        zbtn, zbody = _expander("Colour scale (a third variable shown by colour)")
        self.colour_expander = zbtn
        zgrid = QGridLayout(zbody)
        zgrid.setContentsMargins(12, 0, 0, 0)
        zgrid.setColumnStretch(1, 1)
        ends = QWidget()
        erow = QHBoxLayout(ends)
        erow.setContentsMargins(0, 0, 0, 0)
        self.z_edits = {}
        for k in (1, 2):
            status = QLabel()
            status.setMinimumWidth(34)
            edit = QLineEdit(placeholderText="value")
            edit.setMinimumWidth(60)
            edit.editingFinished.connect(lambda kk=k: self._on_z_value(kk))
            self.z_edits[k] = (status, edit)
            erow.addWidget(status)
            erow.addWidget(edit, 1)
        zgrid.addWidget(_muted("Ends"), 0, 0)
        zgrid.addWidget(ends, 0, 1)
        zrow = QHBoxLayout()
        self.z_place_btn = QPushButton("Place ends", clicked=lambda: self.set_mode("z"))
        self.z_place_btn.setToolTip("Click one end of the colour bar, then the other (in the middle of the bar), "
                                    "and type the value printed at each. Each point's colour is then read as a "
                                    "value on that scale.")
        self.z_log = QCheckBox("log scale")
        self.z_log.toggled.connect(self._on_z_log)
        self.z_clear_btn = QPushButton("Clear", clicked=self.clear_colour_scale)
        for w in (self.z_place_btn, self.z_log, self.z_clear_btn):
            zrow.addWidget(w)
        zrow.addStretch(1)
        zgrid.addLayout(zrow, 1, 1)
        zcombo, zmult = self._column_combo("z")
        zcol = QWidget()
        zc = QHBoxLayout(zcol)
        zc.setContentsMargins(0, 0, 0, 0)
        zc.addWidget(zcombo, 1)
        if not self.plain:
            zc.addWidget(_muted("×"))
        zc.addWidget(zmult)
        zgrid.addWidget(_muted("Name" if self.plain else "Column"), 2, 0)
        zgrid.addWidget(zcol, 2, 1)
        self.var_widgets["z"] = (zcombo, zmult)
        self.z_status = _NoteLabel()
        mute(self.z_status)
        zgrid.addWidget(self.z_status, 3, 0, 1, 2)
        v.addWidget(zbtn)
        v.addWidget(zbody)
        v.addStretch(1)
        return page

    def _column_combo(self, axis: str):
        """(column combo, multiplier field) for an axis -- or 'c' (a ternary diagram's third component), 'z' (the
        colour scale's variable)."""
        combo = QComboBox(editable=True)
        if not self.plain:
            combo.addItems([NONE_COLUMN] + self.columns)
        example = {"x": "e.g. Time (h)", "y": "e.g. Yield (%)", "c": "e.g. SiO2 (%)", "z": "e.g. T_eq (K)"}[axis]
        combo.lineEdit().setPlaceholderText(example if self.plain else "choose a column, or type a new name")
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(14)
        completer = QCompleter(self.columns, combo)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        combo.setCompleter(completer)
        combo.currentTextChanged.connect(lambda _t, a=axis: self._on_variable(a))
        mult = QLineEdit("1")
        mult.setMaximumWidth(60)
        mult.setToolTip("Value read × multiplier = value stored in the column")
        mult.editingFinished.connect(lambda a=axis: self._on_variable(a))
        # only ever hidden here: showing a widget that has no parent yet opens it as a window of its own for a
        # moment, which takes the focus from the review window (it fell behind the main window)
        if self.plain:
            mult.hide()
        return combo, mult

    def _build_series_box(self) -> QWidget:
        """Series tab: the list, and the selected series' coordinate system, notes, points, conditions and
        composition."""
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(_section("Series", "Double-click a series to rename it. Tab / Shift+Tab (anywhere in the "
                                          "window) selects the next / previous series; 1-9 on the figure picks one."))
        head.addStretch(1)
        self.isolate_box = QCheckBox("Show only this one")
        self.isolate_box.setToolTip("Hide the other series' points (useful where points overlap). "
                                    "Only the selected series is ever editable.")
        self.isolate_box.toggled.connect(lambda _on: self.redraw())
        head.addWidget(self.isolate_box)
        for text, slot, tip in (("+", lambda: self.add_series(), "Add a series"),
                                ("−", self._remove_series, "Remove the selected series")):
            b = QToolButton(text=text, clicked=slot)
            b.setToolTip(tip)
            head.addWidget(b)
        v.addLayout(head)
        self.series_list = QListWidget()
        self.series_list.setMaximumHeight(170)
        self.series_list.currentRowChanged.connect(self._on_series_selected)
        self.series_list.itemChanged.connect(self._on_series_renamed)
        self.series_list.installEventFilter(self)
        self.series_list.setToolTip("Double-click to rename. Tab / Shift+Tab (anywhere in the window) selects the "
                                    "next / previous series.")
        v.addWidget(self.series_list)

        details = QFormLayout()
        details.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.series_panel_combo = QComboBox()
        self.series_panel_combo.setToolTip("The coordinate system this series' points are read against.")
        self.series_panel_combo.currentIndexChanged.connect(self._on_series_panel)
        self.series_panel_label = QLabel("Read against:")
        details.addRow(self.series_panel_label, self.series_panel_combo)
        self.stacked_box = QCheckBox("a segment of stacked bars")
        self.stacked_box.setToolTip("The series' bars sit on another series' bars: each value is its segment's own "
                                    "size (its top minus the top of the segment below, another series' point at the "
                                    "same x), not the height of its top.")
        self.stacked_box.toggled.connect(self._on_stacked)
        details.addRow("Stacked:", self.stacked_box)
        self.notes_edit = ExpandingLineEdit("Series notes", hint="Notes about this series; they end up in "
                                                                  "each row's source_notes.")
        self.notes_edit.setPlaceholderText("notes for this series' rows")
        self.notes_edit.editingFinished.connect(self._on_conditions_edited)
        details.addRow("Notes:", self.notes_edit)
        v.addLayout(details)

        v.addWidget(_section("Points", "The selected series' points, as read off the axes (before the multiplier "
                                       "and rounding to columns). Pick one to move it with the arrow keys."))
        self.points_table = QTableWidget(0, 2)
        self.points_table.setHorizontalHeaderLabels(["x", "y"])
        self.points_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.points_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.points_table.verticalHeader().setVisible(False)
        self.points_table.setMinimumHeight(150)
        self.points_table.setToolTip("Pick a point here (or click it on the figure) to move it with the arrow keys "
                                     "(Shift: 5 pixels).")
        self.points_table.currentCellChanged.connect(
            lambda row, _c, _r, _c2: setattr(self, "current_point", (self.series_idx, row)) if row >= 0 else None)
        v.addWidget(self.points_table, 1)

        self.conditions_table = QTableWidget(0, 2)
        self.conditions_table.setHorizontalHeaderLabels(["Column", "Value (with unit)"])
        self.conditions_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.conditions_table.verticalHeader().setVisible(False)
        self.conditions_table.setItemDelegateForColumn(0, _ColumnDelegate(self.columns, self))
        self.conditions_table.setMaximumHeight(140)
        self.conditions_table.setToolTip("Temperature and pH, then any other condition (pressure, flow rate, "
                                         "volume, gas, ...). Each goes into its column on every row of this "
                                         "series, converted to the column's unit (e.g. '22.2 MPa' -> 222 in "
                                         "initial_pressure_bar). A column name that doesn't exist yet becomes a "
                                         "new variable for the review.")
        self.conditions_table.itemChanged.connect(self._on_condition_edited)
        conditions_row = _titled_row("Conditions", self._add_condition_row, self._remove_condition_row,
                                     "condition")
        v.addLayout(conditions_row)
        v.addWidget(self.conditions_table)

        self.species_table = QTableWidget(0, 3)
        self.species_table.setHorizontalHeaderLabels(["Species", "mM", "Source"])
        self.species_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.species_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.species_table.verticalHeader().setVisible(False)
        self.species_table.setMaximumHeight(130)
        self.species_table.setToolTip("The series' starting concentrations (e.g. from the caption: '100 mM "
                                      "glycine'), in mM.")
        self.species_table.itemChanged.connect(self._on_species_edited)
        species_row = _titled_row("Starting composition (mM)", self._add_species_row, self._remove_species_row,
                                  "species")
        v.addLayout(species_row)
        v.addWidget(self.species_table)

        # rarely needed settings, out of the way until opened
        self.more_btn, self.more_options = _expander("Additional options")
        more = QFormLayout(self.more_options)
        more.setContentsMargins(12, 0, 0, 0)
        self.series_y_edit = QLineEdit(placeholderText="(the y axis's column)")
        completer = QCompleter(self.columns, self.series_y_edit)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.series_y_edit.setCompleter(completer)
        self.series_y_edit.setToolTip("Only when this series' y values belong in a different column than the "
                                      "axis's -- e.g. an axis 'Gly-Gly and diketopiperazine, mM' shared by two "
                                      "series. Leave empty to use the axis column.")
        self.series_y_edit.editingFinished.connect(self._on_conditions_edited)
        more.addRow("y values go in:", self.series_y_edit)
        v.addWidget(self.more_btn)
        v.addWidget(self.more_options)
        if self.plain:                    # what a dataset row needs; a plot read for itself has none of it
            for row in (conditions_row, species_row):
                for i in range(row.count()):
                    if row.itemAt(i).widget() is not None:
                        row.itemAt(i).widget().hide()
            for w in (self.conditions_table, self.species_table, self.more_btn, self.more_options):
                w.hide()
        v.addStretch(1)
        return page

    def _slider(self, spin, log: bool = False) -> QSlider:
        """A slider beside a spin box, moving with it: dragging it changes the value (and a preview's result) as it
        goes. `log`: spaced by ratio (a share from 0.1 % to 90 %)."""
        lo, hi = spin.minimum(), spin.maximum()
        steps = 1000
        if log:
            import math
            to_pos = lambda v: int(round(steps * math.log(v / lo) / math.log(hi / lo)))
            to_val = lambda p: lo * (hi / lo) ** (p / steps)
        else:
            to_pos = lambda v: int(round(steps * (v - lo) / (hi - lo)))
            to_val = lambda p: lo + (hi - lo) * p / steps
        sl = QSlider(Qt.Orientation.Horizontal)
        sl.setRange(0, steps)
        sl.setValue(to_pos(spin.value()))
        sl.setToolTip(spin.toolTip())

        def from_slider(p):
            val = to_val(p)
            if isinstance(spin, QSpinBox):
                val = int(round(val))
            if abs(to_pos(spin.value()) - p) > 0:
                spin.setValue(val)

        def from_spin(val):
            sl.blockSignals(True)
            sl.setValue(to_pos(val))
            sl.blockSignals(False)
        sl.valueChanged.connect(from_slider)
        spin.valueChanged.connect(from_spin)
        return sl

    def _setting_row(self, grid: QGridLayout, label: str, spin, log: bool = False) -> None:
        r = grid.rowCount()
        grid.addWidget(_muted(label), r, 0)
        spin.slider = self._slider(spin, log)              # (the walkthrough points at both)
        grid.addWidget(spin.slider, r, 1)
        grid.addWidget(spin, r, 2)

    def _build_find_box(self) -> QWidget:
        """Find tab: every automatic way of reading the figure, each with its settings. Peaks, lines, markers like an
        example and legend entries are shown on the figure first (dashed rings): their sliders change the result as
        they move, and Add keeps it (Enter), Discard drops it (Esc)."""
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(6)
        settings = QSettings()

        # the axes
        v.addWidget(_section("Axes", "Finds the plot's frame and its tick numbers and places X1/X2 and Y1/Y2 on the "
                                     "outermost numbered ticks. Zoom to the panel first if the figure has several. "
                                     "Check the markers afterwards (Axes tab). 'Read the axis titles' reads the "
                                     "words printed beside the axes into their names; where it misses one, 'Click "
                                     "the titles…' reads the words you click."))
        arow = QHBoxLayout()
        self.auto_axes_btn = QPushButton("Calibrate this one", clicked=self.auto_calibrate)
        self.auto_axes_btn.setToolTip("The current coordinate system's axis markers, on its outermost numbered "
                                      "ticks.")
        self.auto_axes_all_btn = QPushButton("All", clicked=lambda: self.auto_calibrate_all())
        self.auto_axes_all_btn.setToolTip("Every coordinate system that has no markers yet (clear the markers first "
                                          "to redo one).")
        self.clear_axes_btn = QPushButton("Clear markers", clicked=self.clear_axis_markers)
        self.clear_axes_btn.setToolTip("Removes X1/X2 and Y1/Y2 and their values in every coordinate system "
                                       "(Ctrl+Z puts them back). Columns, log scales and points are kept.")
        for b in (self.auto_axes_btn, self.auto_axes_all_btn, self.clear_axes_btn):
            arow.addWidget(b)
        arow.addStretch(1)
        v.addLayout(arow)
        self.auto_row = [self.auto_axes_btn, self.auto_axes_all_btn, self.clear_axes_btn]
        trow = QHBoxLayout()
        self.titles_btn = QPushButton("Read the axis titles", clicked=lambda: self.read_axis_titles())
        self.titles_btn.setToolTip("Reads the words printed beside the current coordinate system's axes (its x title "
                                   "below the tick numbers, its y title up the side) into the axes' names. Ctrl+Z "
                                   "puts the old names back.")
        self.click_titles_btn = QPushButton("Click the titles…", clicked=self.start_click_titles)
        self.click_titles_btn.setToolTip("Then click the x axis's title, then the y axis's: the words clicked are "
                                         "read into the axes' names (Esc stops).")
        for b in (self.titles_btn, self.click_titles_btn):
            trow.addWidget(b)
        trow.addStretch(1)
        v.addLayout(trow)
        self.find_axes_status = _NoteLabel()
        mute(self.find_axes_status)
        v.addWidget(self.find_axes_status)

        # markers and bars: all of them sorted into the series, or the ones like a clicked example
        v.addWidget(_section("Markers and bars",
                             "Two ways to find data points. 'Find all points' detects every bar top and marker "
                             "(circles, squares, triangles, diamonds, filled or open) in a plot and sorts them into "
                             "the series that have no points yet: by bar order, or by each kind of marker's look "
                             "matched to the series' names ('glycine (filled circles)'); one series takes them all. "
                             "'Points like an example' adds to the selected series only the markers that look like "
                             "one you click. In a figure the PDF draws as vector graphics markers are read exactly "
                             "from its drawing, crosses and pluses too."))
        mgrid = QGridLayout()
        mgrid.setColumnStretch(1, 1)
        mgrid.setHorizontalSpacing(10)
        self.auto_points_btn = QPushButton("Find all points: this plot",
                                           clicked=lambda: self.auto_find_points(make_series=True))
        self.auto_points_btn.setToolTip("Every bar top / marker in the current coordinate system's plot (and any "
                                        "other coordinate system drawn in the same frame, e.g. a second y axis), "
                                        "sorted into the series without points. Ctrl+Z removes them all.")
        self.auto_points_all_btn = QPushButton("Find all points: every plot", clicked=lambda: self.auto_find_points(
            list(range(len(self.fig.panels))), use_view=False, make_series=True))
        self.auto_points_all_btn.setToolTip("The same in each coordinate system of the figure (every panel).")
        self.find_points_btn = QPushButton("Points like an example…", clicked=self._start_find_points)
        self.find_points_btn.setToolTip("Then click one marker of the selected series: the markers that look the "
                                        "same are shown; Add keeps them.")
        for r, (b, what) in enumerate((
                (self.auto_points_btn, "every marker or bar top in the current coordinate system, each kind of "
                                       "marker into a series: one named for it, an empty one, or a new one"),
                (self.auto_points_all_btn, "the same in every coordinate system (panels, second axes)"),
                (self.find_points_btn, "click one marker: those that look the same are shown, for the selected "
                                       "series"))):
            mgrid.addWidget(b, r, 0)
            hint = _muted(what)
            hint.setWordWrap(True)
            mgrid.addWidget(hint, r, 1)
        v.addLayout(mgrid)
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        self.similarity_spin = QDoubleSpinBox(minimum=0.4, maximum=0.99, singleStep=0.05, decimals=2)
        self.similarity_spin.setValue(settings.value("digitizer/similarity", 0.75, type=float))
        self.similarity_spin.setToolTip("How closely a marker must match the example (1 = identical) in a picture. "
                                        "Lower it to catch markers partly covered by lines or other markers; raise "
                                        "it if other series' markers are picked up. (Drawn figures: exact.)")
        self.similarity_spin.valueChanged.connect(lambda val: self._setting_changed("similarity", val, "like"))
        self._setting_row(grid, "Similarity (pictures)", self.similarity_spin)
        v.addLayout(grid)

        # legends: in the plot, or written in the caption
        v.addWidget(_section("Legend",
                             "Click a legend entry with the Legend tool: a series named from it, and the markers "
                             "drawn like its symbol shown to add. A legend written in the caption ('♦ = glycine; "
                             "○ = DKP') is listed below: tick the entries and add them as series, each with the "
                             "markers its symbol describes."))
        lrow = QHBoxLayout()
        self.legend_btn = QPushButton("Click a legend entry", clicked=lambda: self.set_mode("legend"))
        lrow.addWidget(self.legend_btn)
        lrow.addStretch(1)
        v.addLayout(lrow)
        self.caption_list = QListWidget()
        self.caption_list.setMaximumHeight(150)
        self.caption_list.setToolTip("The caption's legend: each entry's symbol and name, and how many of the plot's "
                                     "markers fit its symbol. Ticked entries are shown on the figure.")
        self.caption_list.itemChanged.connect(lambda _i: self._caption_changed())
        v.addWidget(self.caption_list)
        crow = QHBoxLayout()
        self.caption_show_btn = QPushButton("Show their markers", clicked=self.preview_caption)
        self.caption_show_btn.setToolTip("Shows the markers that fit each ticked entry's symbol on the figure.")
        self.caption_add_btn = QPushButton("Add as series", clicked=self.add_caption_series)
        self.caption_add_btn.setToolTip("A series for each ticked entry, named from the caption, with the markers "
                                        "that fit its symbol (one undo step).")
        crow.addWidget(self.caption_show_btn)
        crow.addWidget(self.caption_add_btn)
        crow.addStretch(1)
        v.addLayout(crow)
        self.caption_status = _NoteLabel()
        mute(self.caption_status)
        v.addWidget(self.caption_status)

        # lines
        v.addWidget(_section("Points along a curve",
                             "With the Curve tool, click a line of the plot: points along it are shown, to add to "
                             "the selected series. A line the PDF draws as vector graphics is read exactly from its "
                             "drawing; in a picture it is followed by its colour (dashes and markers on it are "
                             "crossed)."))
        krow = QHBoxLayout()
        self.curve_btn = QPushButton("Click a line", clicked=lambda: self.set_mode("curve"))
        krow.addWidget(self.curve_btn)
        self.curve_how = QComboBox()
        for label, key in CURVE_CHOICES:
            self.curve_how.addItem(label, key)
        saved = settings.value("digitizer/curve_how", "even", type=str)
        self.curve_how.setCurrentIndex(max(self.curve_how.findData(saved), 0))
        self.curve_how.setToolTip("Evenly spaced: a number of points over the line's length in x. At these x values: "
                                  "the values you type (in the x axis' units). At another series' x values: the x of "
                                  "each of its points (a model curve read where the data were measured). At every "
                                  "vertex: the points the line is drawn through (a line plotted point to point).")
        krow.addWidget(self.curve_how, 1)
        v.addLayout(krow)
        self.curve_count = QSpinBox(minimum=2, maximum=500)
        self.curve_count.setValue(settings.value("digitizer/curve_count", 20, type=int))
        self.curve_count.setToolTip("How many points, evenly spaced over the line's extent in x.")
        self.curve_count.valueChanged.connect(lambda n: self._setting_changed("curve_count", n, "curve"))
        self.curve_count_row = QWidget()
        cgrid = QGridLayout(self.curve_count_row)
        cgrid.setContentsMargins(0, 0, 0, 0)
        cgrid.setColumnStretch(1, 1)
        self._setting_row(cgrid, "Points", self.curve_count, log=True)
        v.addWidget(self.curve_count_row)
        self.curve_values = QLineEdit()
        self.curve_values.setPlaceholderText("x values, e.g. 0, 5, 10, 24")
        self.curve_values.setToolTip("The x values to read the line at, in the x axis' units, separated by commas or "
                                     "spaces (the x axis must be calibrated).")
        self.curve_values.editingFinished.connect(lambda: self._setting_changed("", None, "curve"))
        self.curve_series = QComboBox()
        self.curve_series.setToolTip("The series whose points' x values the line is read at.")
        self.curve_series.currentIndexChanged.connect(lambda _i: self._setting_changed("", None, "curve"))
        self.curve_how.currentIndexChanged.connect(self._on_curve_how)
        v.addWidget(self.curve_values)
        v.addWidget(self.curve_series)
        self._on_curve_how()

        # peaks
        v.addWidget(_section("Peaks of a spectrum or chromatogram",
                             "With the Peaks tool, click the trace: its peaks are shown, to add to the selected "
                             "series (each peak's position and height; its area is kept too). The trace is read by "
                             "its colour inside the plot's frame as its upper outline, so a noisy line and a stick "
                             "spectrum read alike; printed labels are left out."))
        qrow = QHBoxLayout()
        self.peaks_btn = QPushButton("Click a trace", clicked=lambda: self.set_mode("peaks"))
        qrow.addWidget(self.peaks_btn)
        qrow.addStretch(1)
        v.addLayout(qrow)
        pgrid = QGridLayout()
        pgrid.setColumnStretch(1, 1)
        self.peak_share = QDoubleSpinBox(minimum=0.1, maximum=90.0, singleStep=1.0, decimals=1, suffix=" %")
        self.peak_share.setValue(settings.value("digitizer/peak_share", 5.0, type=float))
        self.peak_share.setToolTip("A peak counts when it stands out from its surroundings by at least this share of "
                                   "the tallest peak's height (its prominence). Raise it to skip noise.")
        self.peak_share.valueChanged.connect(lambda val: self._setting_changed("peak_share", val, "peaks"))
        self.peak_apart = QSpinBox(minimum=1, maximum=200, suffix=" px")
        self.peak_apart.setValue(settings.value("digitizer/peak_apart", 6, type=int))
        self.peak_apart.setToolTip("Peaks closer than this (page pixels) count once: the taller one.")
        self.peak_apart.valueChanged.connect(lambda val: self._setting_changed("peak_apart", val, "peaks"))
        self.peak_most = QSpinBox(minimum=1, maximum=500)
        self.peak_most.setValue(settings.value("digitizer/peak_most", 50, type=int))
        self.peak_most.setToolTip("At most this many peaks: the most prominent.")
        self.peak_most.valueChanged.connect(lambda val: self._setting_changed("peak_most", val, "peaks"))
        self._setting_row(pgrid, "Prominence", self.peak_share, log=True)
        self._setting_row(pgrid, "Apart", self.peak_apart, log=True)
        self._setting_row(pgrid, "At most", self.peak_most, log=True)
        v.addLayout(pgrid)
        arow = QHBoxLayout()
        arow.addWidget(_muted("Area share (%) to:"))
        self.area_column_combo = QComboBox(editable=True)
        self.area_column_combo.addItems([NONE_COLUMN] + self.columns)
        self.area_column_combo.setToolTip("Each peak's share of its series' total peak area, in percent, goes in this "
                                          "column (e.g. peak_area_pct). None: not stored.")
        self.area_column_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.area_column_combo.setMinimumContentsLength(14)
        self.area_column_combo.currentTextChanged.connect(self._on_area_column)
        arow.addWidget(self.area_column_combo, 1)
        if not self.plain:
            v.addLayout(arow)
        else:
            for i in range(arow.count()):
                w = arow.itemAt(i).widget()
                if w:
                    w.hide()

        # error bars, and what runs by itself
        v.addWidget(_section("Error bars and automatic steps", "Remembered for the next figures. What is read "
                                                               "automatically can be wrong: check it."))
        self.auto_errors_box = QCheckBox("Find error bars whenever points are found")
        self.auto_errors_box.setChecked(settings.value("digitizer/auto_errors", True, type=bool))
        self.auto_errors_box.toggled.connect(lambda on: QSettings().setValue("digitizer/auto_errors", on))
        self.auto_errors_box.setToolTip("Whenever points are found automatically: a thin vertical line from a marker "
                                        "(or a bar's top) ending in a short cap is taken as its error bar. Check "
                                        "them; the 'Error bars' tool sets or corrects one by hand.")
        self.auto_axes_box = QCheckBox("Calibrate the axes when suggestions arrive")
        self.auto_axes_box.setToolTip("Places the axis markers on the outermost numbered ticks, as 'Calibrate this "
                                      "one' above. Check them afterwards.")
        self.auto_axes_box.setChecked(settings.value("digitizer/auto_axes", True, type=bool))
        self.auto_axes_box.toggled.connect(lambda on: QSettings().setValue("digitizer/auto_axes", on))
        self.auto_points_box = QCheckBox("Find the points when suggestions arrive")
        self.auto_points_box.setChecked(settings.value("digitizer/auto_points", True, type=bool))
        self.auto_points_box.toggled.connect(lambda on: QSettings().setValue("digitizer/auto_points", on))
        self.auto_points_box.setToolTip("After the suggestions are applied (and the axes calibrated, if that's "
                                        "on): every coordinate system's points, as 'Find all points: every plot'.")
        v.addWidget(self.auto_errors_box)
        for box in (self.auto_axes_box, self.auto_points_box):
            v.addWidget(box)
            box.setVisible(not self.plain)            # no suggestions without a run
        self.points_status = _NoteLabel()
        mute(self.points_status)
        v.addWidget(self.points_status)
        v.addStretch(1)
        self._fill_caption_list()
        return page

    def _on_area_column(self, text: str) -> None:
        if self._updating:
            return
        text = text.strip()
        self.panel.area_column = "" if text in ("", NONE_COLUMN) else text
        self.changed.emit()

    # ---- automatic finds, shown first (a preview) --------------------------------------------------------------
    # Peaks, lines, markers like an example and legend entries: computed by a `_..._points` method (nothing changed),
    # shown as dashed rings with a bar above the figure (Add / Discard), re-run as their settings change; the
    # `find_peaks_at` / `trace_curve` / `find_points_like` methods add them at once.

    def _peak_points(self, x: float, y: float, series: DigitizedSeries) -> Tuple[List[DigitizedPoint], str]:
        """The peaks of the trace at (x, y) as points (with their areas), and a note."""
        import numpy as np
        from parameter_extractor.digitizing import peaks
        panel = self.fig.panels[min(series.panel, len(self.fig.panels) - 1)]
        rgb = self._image.rgb
        colour = peaks.trace_colour(rgb, x, y)
        if colour is None:
            return [], "No line under the click: click on the trace itself."
        frame = next((f for f in self._frames() if f.contains(x, y)), None)
        if frame is not None:
            box = (frame.left + 3, frame.top + 3, frame.right - 2, frame.bottom - 3)
        else:
            xs = [c.px for c in (panel.x_cal.p1, panel.x_cal.p2) if c] or [0, rgb.shape[1]]
            ys = [c.py for c in (panel.y_cal.p1, panel.y_cal.p2) if c] or [0, rgb.shape[0]]
            box = (min(xs) + 2, min(ys) - 2, max(xs) - 2, max(ys) - 3)
        exclude = list(self.fig.text_boxes) + [(tx - 12, ty - 8, tx + 12, ty + 8)
                                               for tx, ty, _v in self.fig.tick_numbers]
        found = peaks.peaks_in(rgb, box, colour, self.peak_share.value() / 100, self.peak_apart.value(),
                               self.peak_most.value(), exclude)
        if not found:
            return [], "No peaks on that trace: lower 'Prominence' (Find tab)."
        cols, tops = peaks.envelope(rgb, box, colour, 60.0, exclude)
        vals = [read_values(panel, cx, ty) for cx, ty in zip(cols, tops)]
        numeric = all(v is not None and v[0] is not None for v in vals)
        xv = np.array([v[0] for v in vals], dtype=float) if numeric else None
        yv = np.array([v[1] for v in vals], dtype=float) if numeric else None
        out = []
        for pk in found:
            px, py = peaks.refine(self._image.vectors, pk) if self._image.vectors else (pk.px, pk.py)
            area = peaks.area_in_values(pk, xv, yv) if numeric else None
            out.append(DigitizedPoint(px=px, py=py, area=area or None))
        return out, f"{len(out)} peak(s)"

    def _add_found(self, si: int, points: List[DigitizedPoint]) -> int:
        """Points added to series `si` as one undo step; how many."""
        if not points or si >= len(self.fig.series):
            return 0
        series = self.fig.series[si]
        start = len(series.points)
        series.points += points
        self._undo.append((si, list(range(start, len(series.points)))))
        return len(points)

    def find_peaks_at(self, x: float, y: float) -> int:
        """The peaks of the trace clicked, added to the selected series at once (one undo step); how many."""
        if self.series is None:
            self.add_series()
        points, note = self._peak_points(x, y, self.series)
        added = self._add_found(self.series_idx, points)
        self.mode_hint.setText(f"Added {added} peak(s) to '{self.series.label}' (Ctrl+Z removes them all)."
                               if added else note)
        self.redraw()
        return added

    def _setting_changed(self, key: str, value, kind: str) -> None:
        """A Find tab setting moved: remembered, and the preview of its kind found again (after a short pause, so a
        slider's drag doesn't queue a search per step)."""
        if key:
            QSettings().setValue(f"digitizer/{key}", value)
        if self.preview is not None and self.preview["kind"] == kind:
            self._preview_timer.start()

    def _build_preview_bar(self) -> None:
        """The bar above the figure while a preview is shown: what was found, Add, Discard (and the timer that finds
        it again as settings move)."""
        self.preview: Optional[dict] = None
        self._preview_timer = QTimer(self, singleShot=True, interval=150)
        self._preview_timer.timeout.connect(self._rerun_preview)
        bar = self.preview_bar = QFrame()
        bar.setObjectName("previewBar")
        style_own(bar, "QFrame#previewBar { background: palette(window); border: 1px solid palette(mid); "
                       "border-radius: 6px; }")
        h = QHBoxLayout(bar)
        h.setContentsMargins(10, 6, 6, 6)
        self.preview_label = QLabel()
        h.addWidget(self.preview_label, 1)
        self.preview_add_btn = QPushButton("Add", clicked=self.accept_preview)
        self.preview_add_btn.setToolTip("Keep the points shown (Enter).")
        self.preview_discard_btn = QPushButton("Discard", clicked=self.discard_preview)
        self.preview_discard_btn.setToolTip("Drop them (Esc).")
        h.addWidget(self.preview_add_btn)
        h.addWidget(self.preview_discard_btn)
        bar.hide()
        self._left_layout.insertWidget(1, bar)             # right above the figure, covering none of it
        self.canvas.on_enter = lambda: self.accept_preview() if self.preview else False
        self.canvas.on_escape = self._on_escape

    def _compute_preview(self, p: dict) -> Tuple[object, str]:
        kind, (x, y) = p["kind"], p["at"]
        if kind == "caption":
            return self._caption_points(p["entries"])
        series = self.fig.series[p["series"]]
        if kind == "peaks":
            return self._peak_points(x, y, series)
        if kind == "curve":
            return self._curve_points(x, y, series)
        if kind == "entry":
            return p["points"], p["note"]
        return self._like_points(x, y, p.get("skip"))

    def start_preview(self, kind: str, x: float = 0.0, y: float = 0.0, **extra) -> int:
        """Find `kind` ('peaks', 'curve', 'like', 'entry', 'caption') at (x, y) and show it; how many were found."""
        if kind != "caption" and self.series is None:
            self.add_series()
        self.preview = dict(kind=kind, at=(x, y), series=self.series_idx, **extra)
        return self._rerun_preview()

    def _rerun_preview(self) -> int:
        p = self.preview
        if p is None:
            return 0
        if p["kind"] != "caption" and p["series"] >= len(self.fig.series):
            self.discard_preview()
            return 0
        found, note = self._compute_preview(p)
        p["found"] = found
        count = sum(len(v) for v in found.values()) if isinstance(found, dict) else len(found)
        what = {"peaks": "peak(s)", "curve": "point(s) along the line", "like": "marker(s) like the example",
                "entry": "marker(s) like its symbol", "caption": "marker(s) for the caption's entries"}[p["kind"]]
        target = "" if p["kind"] == "caption" else f" for '{self.fig.series[p['series']].label}'"
        where = {"peaks": " -- Prominence / Apart / At most on the Find tab change it",
                 "curve": " -- how many / where on the Find tab change it",
                 "like": " -- Similarity on the Find tab changes it" if not self._image.vectors else "",
                 }.get(p["kind"], "")
        self.preview_label.setText(f"{count} {what}{target}{where}." if count else (note or "Nothing found."))
        if note and count and p["kind"] == "caption":
            self.preview_label.setText(self.preview_label.text() + " " + note)
        self.preview_label.setWordWrap(True)
        self.preview_add_btn.setEnabled(bool(count))
        self._place_preview_bar()
        self.redraw()
        return count

    def _place_preview_bar(self) -> None:
        self.preview_bar.show()

    def accept_preview(self) -> int:
        """Keep what the preview shows (one undo step); how many points."""
        p, self.preview = self.preview, None
        self.preview_bar.hide()
        if p is None:
            return 0
        if p["kind"] == "caption":
            added = self._add_caption_found(p)
        else:
            added = self._add_found(p["series"], list(p.get("found") or []))
            if added:
                self.current_point = (p["series"], len(self.fig.series[p["series"]].points) - 1)
            self.mode_hint.setText(f"Added {added} point(s) to '{self.fig.series[p['series']].label}' (Ctrl+Z "
                                   f"removes them all).")
        self.redraw()
        return added

    def discard_preview(self) -> bool:
        self.preview = None
        self._preview_timer.stop()
        self.preview_bar.hide()
        self.redraw()
        return True

    # ---- legends ---------------------------------------------------------------------------------------------------

    def _legend_words(self, x: float, y: float) -> list:
        """The words of the legend entry at (x, y): the text line the click is on (or just left of), from the PDF's
        text layer, else read from the image."""
        words = [w for w in (self.fig.words or [])]
        if not words:
            from parameter_extractor.ingestion import table_ocr
            if table_ocr.available():
                import tempfile
                from pathlib import Path
                from PIL import Image
                img = Image.open(self.fig.page_image)
                box = (max(0, int(x - 40)), max(0, int(y - 30)), min(img.width, int(x + 700)),
                       min(img.height, int(y + 30)))
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "legend.png"
                    img.crop(box).save(path)
                    words = [(w.box[0] + box[0], w.box[1] + box[1], w.box[2] + box[0], w.box[3] + box[1], w.text)
                             for w in table_ocr.words(path)]
        line = [w for w in words if w[1] - 6 <= y <= w[3] + 6 and w[2] >= x - 6 and w[0] <= x + 400]
        if not line:
            return []
        line.sort(key=lambda w: w[0])
        height = max(w[3] - w[1] for w in line)
        out = [line[0]]
        for w in line[1:]:                                  # the words that follow on, until a wide gap
            if w[0] - out[-1][2] > 2.5 * height:
                break
            out.append(w)
        return out

    def _in_caption(self, y: float) -> bool:
        """Below the figure's area: its caption (or the page's text), not the plot."""
        if not self.fig.figure_bbox:
            return False
        return y > self.fig.figure_bbox[3] * self.fig.render_scale + 2

    def _symbol_at(self, sx: float, sy: float, height: float) -> Optional[Tuple[float, float]]:
        """The centre of a marker drawn at a legend entry's symbol place, None when there's none (a line's entry, or
        a click on a word with nothing beside it)."""
        box = (sx - 3 * height, sy - height, sx + 2 * height, sy + height)
        if self._image.vectors:
            near = vectors.markers(self._image.vectors, box, self._image.rgb)
            if near:
                m = min(near, key=lambda m: (m.x - sx) ** 2 + (m.y - sy) ** 2)
                return m.x, m.y
            return None
        from parameter_extractor.digitizing.auto_detect import find_markers
        found = [f for f in find_markers(self._image.rgb, tuple(int(v) for v in box))
                 if f.size <= 2.5 * height]
        if not found:
            return None
        m = min(found, key=lambda m: (m.x - sx) ** 2 + (m.y - sy) ** 2)
        return m.x, m.y

    def series_from_legend(self, x: float, y: float) -> Optional[DigitizedSeries]:
        """A series named from the legend entry clicked -- in the plot's legend or in the caption's -- and the
        markers drawn like its symbol (not the symbol itself) shown, to add."""
        k = self._caption_entry_at(x, y)
        if k is not None:
            return self._series_from_caption_entry(k)
        if self._in_caption(y):
            self.mode_hint.setText("That's the caption: no legend entry read there. Its legend, if it has one, is "
                                   "listed on the Find tab (Legend).")
            return None
        words = self._legend_words(x, y)
        name = " ".join(w[4] for w in words).strip()
        n_before = len(self.fig.series)
        series = self.add_series(name or None)
        self._undo.append(("series", n_before))
        if words:
            height = max(w[3] - w[1] for w in words)
            sx = x if x < words[0][0] - 2 else words[0][0] - 1.6 * height
            sy = (words[0][1] + words[0][3]) / 2
        else:
            sx, sy, height = x, y, 12.0
        symbol = self._symbol_at(sx, sy, max(height, 8.0))
        self.set_mode("legend")
        named = f"Series '{series.label}'" + (" named from the legend" if name else " (no legend text there)")
        if symbol is None:
            self.mode_hint.setText(f"{named}; no marker symbol beside it -- for a line, use the Curve or Peaks tool "
                                   f"on it.")
            return series
        n = self.start_preview("like", *symbol, skip=(*symbol, max(height, 8.0)))
        self.mode_hint.setText(f"{named}; {n} marker(s) drawn like its symbol shown -- Add keeps them.")
        return series

    # the caption's legend

    def _caption_entries(self) -> list:
        from parameter_extractor.digitizing.caption_legend import entries_for
        if getattr(self, "_caption_cache", None) is None:
            self._caption_cache = entries_for(self.fig)
        return self._caption_cache

    def _caption_entry_at(self, x: float, y: float) -> Optional[int]:
        for i, (box, _d, _n) in enumerate(self._caption_entries()):
            if box and box[0] - 3 <= x <= box[2] + 3 and box[1] - 3 <= y <= box[3] + 3:
                return i
        return None

    def _fill_caption_list(self) -> None:
        from parameter_extractor.digitizing.caption_legend import shared_symbols
        entries = self._caption_entries()
        shared = shared_symbols(entries)
        self.caption_list.blockSignals(True)
        self.caption_list.clear()
        for i, (_b, desc, name) in enumerate(entries):
            item = QListWidgetItem(f"{desc}  =  {name}" + (f"   (same symbol as {', '.join(shared[i])})"
                                                          if i in shared else ""))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.caption_list.addItem(item)
        self.caption_list.blockSignals(False)
        has = bool(entries)
        self.caption_list.setVisible(has)
        self.caption_show_btn.setVisible(has)
        self.caption_add_btn.setVisible(has)
        self.caption_status.setText("" if has else "No legend read in this figure's caption.")

    def _checked_entries(self) -> List[int]:
        return [i for i in range(self.caption_list.count())
                if self.caption_list.item(i).checkState() == Qt.CheckState.Checked]

    def _caption_changed(self) -> None:
        if self.preview is not None and self.preview["kind"] == "caption":
            self.preview["entries"] = self._checked_entries()
            self._preview_timer.start()

    def _caption_points(self, entries: Sequence[int]) -> Tuple[Dict[int, List[DigitizedPoint]], str]:
        """{entry: points} for the caption's entries, by their symbols' descriptions, and a note."""
        from parameter_extractor.digitizing.auto_figure import legend_markers
        every = self._caption_entries()
        existing = [(p.px, p.py) for s in self.fig.series for p in s.points]
        found, notes = legend_markers(self.fig, self._image, [d for _b, d, _n in every], existing)
        out = {i: [DigitizedPoint(px=x, py=y) for x, y in found.get(i, [])] for i in entries}
        counts = {i: len(found.get(i, [])) for i in range(len(every))}
        self.caption_list.blockSignals(True)
        for i in range(min(self.caption_list.count(), len(every))):
            item = self.caption_list.item(i)
            base = item.text().split("  —  ")[0]
            item.setText(f"{base}  —  {counts[i]} marker(s)")
        self.caption_list.blockSignals(False)
        note = "; ".join(notes)
        self.caption_status.setText(note)
        return out, note

    def preview_caption(self) -> int:
        """The markers fitting the ticked caption entries, shown on the figure; how many."""
        return self.start_preview("caption", entries=self._checked_entries())

    def add_caption_series(self) -> int:
        """A series per ticked caption entry with its markers (one undo step); how many series."""
        if self.preview is None or self.preview["kind"] != "caption":
            self.preview_caption()
        n = len(self._checked_entries())
        self.accept_preview()
        return n

    def _add_caption_found(self, p: dict) -> int:
        every = self._caption_entries()
        n_before = len(self.fig.series)
        added = 0
        for i in p["entries"]:
            series = self.add_series(every[i][2])
            self.series_marker_text[series.label] = f"{every[i][1]}s (caption)"
            series.points += list(p["found"].get(i, []))
            added += len(p["found"].get(i, []))
        if len(self.fig.series) > n_before:
            self._undo.append(("series", n_before))
        self._refresh_series_list()
        self.mode_hint.setText(f"{len(self.fig.series) - n_before} series from the caption's legend, with {added} "
                               f"point(s) (Ctrl+Z removes them).")
        return added

    def _series_from_caption_entry(self, k: int) -> DigitizedSeries:
        """The Legend tool on a caption entry: its series, and the markers its symbol describes shown, to add."""
        _b, desc, name = self._caption_entries()[k]
        n_before = len(self.fig.series)
        self.series_marker_text[name] = f"{desc}s (caption)"
        series = self.add_series(name)
        self._undo.append(("series", n_before))
        found, note = self._caption_points([k])
        self.set_mode("legend")
        n = self.start_preview("entry", points=found.get(k, []), note=note)
        self.mode_hint.setText(f"Series '{name}' from the caption ({desc}); {n} marker(s) like it shown -- Add keeps "
                               f"them." + (f" {note}" if note and not n else ""))
        return series

    def set_siblings(self, provider: Optional[Callable[[], List[Tuple[str, DigitizedFigure]]]]) -> None:
        """Where 'Settings from…' finds the other figures (the review window's figures of the same paper)."""
        self.sibling_figures = provider
        self.settings_from_btn.setVisible(provider is not None)

    def nudge(self, dx: float, dy: float) -> bool:
        """The current point (the last placed, dragged or picked in the table) moved by (dx, dy) pixels, its error
        bars and box with it; one undo step each."""
        cur = self.current_point
        if cur is None or cur[0] != self.series_idx or cur[0] >= len(self.fig.series) \
                or cur[1] >= len(self.fig.series[cur[0]].points):
            return False
        si, pi = cur
        old = self.fig.series[si].points[pi]
        self._undo.append(("point", (si, pi, old)))
        self._on_point_moved(si, pi, QPointF(old.px + dx, old.py + dy))
        self.redraw()
        return True

    def select_series_number(self, n: int) -> None:
        """Number keys: series n (1-9) selected."""
        if 1 <= n <= len(self.fig.series):
            self.series_list.setCurrentRow(n - 1)
            self.mode_hint.setText(f"Series {n}: {self.fig.series[n - 1].label}")

    def _on_curve_how(self, *_) -> None:
        how = self.curve_how.currentData()
        QSettings().setValue("digitizer/curve_how", how)
        self.curve_count_row.setVisible(how == "even")
        self.curve_values.setVisible(how == "values")
        self.curve_series.setVisible(how == "series")
        if how == "series":
            self._refresh_curve_series()
        if getattr(self, "preview", None) is not None and self.preview["kind"] == "curve":
            self._preview_timer.start()

    def _refresh_curve_series(self) -> None:
        current = self.curve_series.currentData()
        self.curve_series.blockSignals(True)
        self.curve_series.clear()
        for i, s in enumerate(self.fig.series):
            if i != self.series_idx:
                self.curve_series.addItem(f"{s.label} ({len(s.points)} points)", i)
        k = self.curve_series.findData(current)
        self.curve_series.setCurrentIndex(k if k >= 0 else 0)
        self.curve_series.blockSignals(False)

    def _build_figure_box(self) -> QWidget:
        """Figure tab: settings for the whole figure (what runs by itself is on the Find tab)."""
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(6)
        v.addWidget(_section("This figure"))
        self.source_edit = ExpandingLineEdit(
            "Data reproduced from", hint="If the figure reproduces another publication's data, its original "
                                         "reference. The rows will say so, and a warning is added.")
        self.source_edit.setPlaceholderText("leave empty if this paper measured it")
        self.source_edit.setText(self.fig.data_source)
        self.source_edit.editingFinished.connect(
            lambda: setattr(self.fig, "data_source", self.source_edit.text().strip()))
        sform = QFormLayout()
        sform.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        sform.addRow("Data reproduced from:", self.source_edit)
        v.addLayout(sform)
        self.rows_by_x_box = QCheckBox("One row per x value (the series are columns of one experiment)")
        self.rows_by_x_box.setToolTip(
            "For a figure where each x value is its own experiment and the series are the quantities measured in it "
            "(e.g. product yields at each temperature): the points of a coordinate system at the same x become one "
            "row, each series in its own column (set each series' 'y values go in' column). Off: one row per point, "
            "each series its own experiment set.")
        self.rows_by_x_box.setChecked(bool(self.fig.rows_by_x))
        self.rows_by_x_box.toggled.connect(lambda on: setattr(self.fig, "rows_by_x", bool(on)))
        v.addWidget(self.rows_by_x_box)

        v.addStretch(1)
        return page

    def apply_to_all_panels(self, what: str) -> int:
        """Copy the current coordinate system's settings ('rounding', 'log', 'columns', 'categories' or 'all') to
        every other one; points of coordinate systems whose rounding changed snap to it. One undo step."""
        src = self.panel
        parts = {"rounding", "log", "columns", "categories"} if what == "all" else {what}
        saved = [(p.x.model_copy(), p.y.model_copy(), p.x_cal.log, p.y_cal.log) for p in self.fig.panels]
        points = [list(s.points) for s in self.fig.series]
        changed = 0
        for p in self.fig.panels:
            if p is src:
                continue
            for axis in ("x", "y"):
                a, b = getattr(src, axis), getattr(p, axis)
                if "rounding" in parts:
                    b.decimals, b.whole_within_px = a.decimals, a.whole_within_px
                if "columns" in parts:
                    b.column, b.store, b.multiplier = a.column, a.store, a.multiplier
                    b.new_column, b.average = a.new_column, a.average
                    b.log_values, b.log_values_set = a.log_values, a.log_values_set
                    b.log_base_set, b.reciprocal_set = a.log_base_set, a.reciprocal_set
                if "log" in parts:
                    getattr(p, f"{axis}_cal").log = getattr(src, f"{axis}_cal").log
            if "categories" in parts:
                p.x.categorical = src.x.categorical
            changed += 1
        if "rounding" in parts:                  # already placed points snap to the new precision
            for s in self.fig.series:
                panel = self.fig.panels[min(s.panel, len(self.fig.panels) - 1)]
                if panel is not src:
                    s.points = [pt.model_copy(update={"px": q[0], "py": q[1]})
                                for pt, q in ((pt, snap(panel, pt.px, pt.py)) for pt in s.points)]
        self._undo.append(("panel settings", (saved, points)))
        label = dict((w, l) for l, w in COPY_CHOICES)[what].lower()
        self.auto_status.setText(f"{label[0].upper() + label[1:]} copied from '{src.name}' to {changed} other "
                                 f"coordinate system(s) (Ctrl+Z undoes).")
        self.redraw()
        self.changed.emit()
        return changed

    # ---- modes & canvas interaction -----------------------------------------

    def _on_magnifier(self, on: bool) -> None:
        self.canvas.set_magnifier(on)
        QSettings().setValue("digitizer/magnifier", bool(on))

    def set_mode(self, mode: str) -> None:
        if mode == "curve" and self.curve_how.currentData() == "series":
            self._refresh_curve_series()
        self.canvas.set_mode(mode)
        if mode in OTHER_MODES:                  # started from a button: a check, a colour bar, a corner
            if mode.startswith("check_"):
                self.mode_buttons[mode[-1]].setChecked(True)
            else:
                self.mode_group.setExclusive(False)
                for b in self.mode_buttons.values():
                    b.setChecked(False)
                self.mode_group.setExclusive(True)
            self.mode_hint.setText(OTHER_MODES[mode])
            return
        self.mode_buttons[mode].setChecked(True)
        self.mode_hint.setText(next(short for k, _, short, _h in MODES if k == mode))

    @property
    def panel(self) -> DigitizedPanel:
        return self.fig.panels[self.panel_idx]

    @property
    def series(self) -> Optional[DigitizedSeries]:
        return self.fig.series[self.series_idx] if 0 <= self.series_idx < len(self.fig.series) else None

    def _on_canvas_click(self, x: float, y: float, button) -> None:
        if self.canvas.mode == "example":
            self.set_mode("points")
            if button == Qt.MouseButton.LeftButton:
                self.start_preview("like", x, y)
            return
        mode = self.canvas.mode
        if button == Qt.MouseButton.RightButton and mode in ("x", "y", "check_x", "check_y") \
                and self._check_near(x, y):
            self.remove_check(self._check_near(x, y))
            return
        if mode in ("x", "y") and button == Qt.MouseButton.LeftButton:
            self.place_calibration(mode, x, y)
        elif mode.startswith("check_") and button == Qt.MouseButton.LeftButton:
            self.place_check(mode[-1], x, y)
        elif mode.startswith("corner_") and button == Qt.MouseButton.LeftButton:
            self.place_corner(int(mode[-1]), x, y)
        elif mode == "z" and button == Qt.MouseButton.LeftButton:
            self.place_scale_end(x, y)
        elif mode.startswith("title_") and button == Qt.MouseButton.LeftButton:
            self.pick_axis_title(mode[-1], x, y)
        elif mode == "peaks" and button == Qt.MouseButton.LeftButton:
            self.start_preview("peaks", x, y)
        elif mode == "legend" and button == Qt.MouseButton.LeftButton:
            self.series_from_legend(x, y)
        elif self.canvas.mode == "points":
            if button == Qt.MouseButton.RightButton:
                if self._check_near(x, y) and not self._point_near(x, y, self.canvas.scene_hit_radius()):
                    self.remove_check(self._check_near(x, y))
                else:
                    self.delete_point_near(x, y)
            elif button == Qt.MouseButton.LeftButton:
                self.add_point(x, y)
        elif self.canvas.mode == "curve" and button == Qt.MouseButton.LeftButton:
            self.start_preview("curve", x, y)
        elif self.canvas.mode == "delete" and button == Qt.MouseButton.LeftButton:
            if not self.delete_point_near(x, y) and self._check_near(x, y):
                self.remove_check(self._check_near(x, y))
        elif self.canvas.mode == "errors":
            if button == Qt.MouseButton.RightButton:
                self.clear_error_bar_near(x, y)
            elif button == Qt.MouseButton.LeftButton:
                self.set_error_end(x, y)
        elif self.canvas.mode == "box":
            if button == Qt.MouseButton.RightButton:
                self.clear_box_near(x, y)
            elif button == Qt.MouseButton.LeftButton:
                self.add_box_click(x, y)

    def _point_nearest_in_x(self, x: float):
        """(series index, point index) of the selected series' point nearest in x, or None."""
        s = self.series
        if s is None or not s.points:
            return None
        pi = min(range(len(s.points)), key=lambda i: abs(s.points[i].px - x))
        return self.series_idx, pi

    def _point_nearest_in_y(self, y: float):
        s = self.series
        if s is None or not s.points:
            return None
        pi = min(range(len(s.points)), key=lambda i: abs(s.points[i].py - y))
        return self.series_idx, pi

    def _replace_point(self, si: int, pi: int, **update) -> None:
        """One point changed in place; the old one kept for Ctrl+Z."""
        p = self.fig.series[si].points[pi]
        self._undo.append(("point", (si, pi, p)))
        self.fig.series[si].points[pi] = p.model_copy(update=update)

    def set_error_end(self, x: float, y: float) -> bool:
        """An error bar's end. Above or below a point (the selected series' point nearest in x): its y error bar's
        upper or lower end; to its left or right (the point nearest in y): its x error bar's. Whichever point the
        click is more nearly in line with decides. One undo step each."""
        by_x, by_y = self._point_nearest_in_x(x), self._point_nearest_in_y(y)
        if by_x is None:
            return False
        s = self.fig.series[by_x[0]]
        dx = abs(s.points[by_x[1]].px - x)
        dy = abs(s.points[by_y[1]].py - y)
        if dx <= dy:
            si, pi = by_x
            p = s.points[pi]
            self._replace_point(si, pi, **{"err_hi_py" if y < p.py else "err_lo_py": y})   # pixel y grows down
        else:
            si, pi = by_y
            p = s.points[pi]
            self._replace_point(si, pi, **{"err_left_px" if x < p.px else "err_right_px": x})
        self.redraw()
        return True

    def _point_near(self, x: float, y: float, reach: float):
        """The selected series' point nearest the click within `reach` scene pixels, or None."""
        s = self.series
        if s is None or not s.points:
            return None
        pi = min(range(len(s.points)), key=lambda i: (s.points[i].px - x) ** 2 + (s.points[i].py - y) ** 2)
        p = s.points[pi]
        return (self.series_idx, pi) if (p.px - x) ** 2 + (p.py - y) ** 2 <= reach ** 2 else None

    def clear_error_bar_near(self, x: float, y: float) -> bool:
        found = self._point_nearest_in_x(x)
        if found is None:
            return False
        si, pi = found
        p = self.fig.series[si].points[pi]
        if all(v is None for v in (p.err_hi_py, p.err_lo_py, p.err_left_px, p.err_right_px)):
            return False
        self._replace_point(si, pi, err_hi_py=None, err_lo_py=None, err_left_px=None, err_right_px=None)
        self.redraw()
        return True

    def add_box_click(self, x: float, y: float) -> bool:
        """A box plot for the selected series. In a drawn figure one click on the box reads it whole (the median
        becomes a point, its whiskers and quartiles its box); in a picture five clicks, sorted by height: whisker
        top, box top, median, box bottom, whisker bottom."""
        if self.series is None:
            self.add_series()
        panel = self.fig.panels[min(self.series.panel, len(self.fig.panels) - 1)]
        if self._image.vectors:
            found = vectors.box_at(self._image.vectors, x, y, self.canvas.scene_hit_radius() * 2)
            if found is not None:
                self._box_clicks = []
                bx, by, ends = found
                px, py = snap(panel, bx, by)
                self.series.points.append(DigitizedPoint(px=px, py=py, box=list(ends)))
                self._undo.append((self.series_idx, len(self.series.points) - 1))
                self.mode_hint.setText(f"Box read from the drawing for '{self.series.label}'.")
                self.redraw()
                return True
        clicks = getattr(self, "_box_clicks", [])
        if clicks and abs(clicks[0][0] - x) > self.canvas.scene_hit_radius() * 6:
            clicks = []                                    # a click beside another box starts again
        clicks.append((x, y))
        self._box_clicks = clicks
        if len(clicks) < 5:
            self.mode_hint.setText(f"Box: {len(clicks)} of 5 clicks (whisker top, box top, median, box bottom, "
                                   f"whisker bottom; any order).")
            self.redraw()
            return False
        ys = sorted(c[1] for c in clicks)                 # pixel y grows downwards: top first
        cx = sum(c[0] for c in clicks) / 5
        self._box_clicks = []
        px, py = snap(panel, cx, ys[2])
        self.series.points.append(DigitizedPoint(px=px, py=py, box=[ys[0], ys[1], ys[3], ys[4]]))
        self._undo.append((self.series_idx, len(self.series.points) - 1))
        self.mode_hint.setText(f"Box added to '{self.series.label}'.")
        self.redraw()
        return True

    def clear_box_near(self, x: float, y: float) -> bool:
        self._box_clicks = []
        found = self._point_nearest_in_x(x)
        if found is None or self.fig.series[found[0]].points[found[1]].box is None:
            return False
        self._replace_point(*found, box=None)
        self.redraw()
        return True

    def place_calibration(self, axis: str, x: float, y: float) -> None:
        """Place X1/X2 (or Y1/Y2): fills the first empty slot, otherwise moves the
        nearer of the two. In a vector figure the click goes onto the drawn tick mark (or gridline) and axis line
        next to it."""
        if self._image.vectors:                    # sideways bars: the y markers lie along the bottom axis
            along = "x" if axis == "y" and self.panel.horizontal_bars else axis
            x, y = vectors.snap_calibration(self._image.vectors, along, x, y, self.canvas.scene_hit_radius())
        cal: AxisCalibration = getattr(self.panel, f"{axis}_cal")
        if cal.p1 is None:
            cal.p1, k = CalibrationPoint(px=x, py=y), 1
        elif cal.p2 is None:
            cal.p2, k = CalibrationPoint(px=x, py=y), 2
        else:
            d1 = (cal.p1.px - x) ** 2 + (cal.p1.py - y) ** 2
            d2 = (cal.p2.px - x) ** 2 + (cal.p2.py - y) ** 2
            k = 1 if d1 <= d2 else 2
            old = cal.p1 if k == 1 else cal.p2
            new = CalibrationPoint(px=x, py=y, value=old.value)
            if k == 1:
                cal.p1 = new
            else:
                cal.p2 = new
        self._refresh_calibration()
        self.redraw()
        edit = self.cal_edits[(axis, k)][1]
        if not edit.text():
            edit.setFocus()

    def add_point(self, x: float, y: float) -> None:
        """A point for the selected series where clicked -- in a vector figure on the exact centre of the marker
        clicked, or the middle of a bar's top edge."""
        if self.series is None:
            self.add_series()
        if self._image.vectors:
            hit = vectors.snap_point(self._image.vectors, x, y, self.canvas.scene_hit_radius())
            if hit is not None:
                x, y = hit
        x, y = snap(self.fig.panels[min(self.series.panel, len(self.fig.panels) - 1)], x, y)
        self.series.points.append(DigitizedPoint(px=x, py=y))
        self._undo.append((self.series_idx, len(self.series.points) - 1))
        self.current_point = (self.series_idx, len(self.series.points) - 1)
        self.redraw()

    def delete_point_near(self, x: float, y: float) -> bool:
        """Removes the selected series' point nearest the click, if close enough."""
        r2 = self.canvas.scene_hit_radius() ** 2
        best = None
        for si, s in enumerate(self.fig.series):
            if si != self.series_idx:
                continue
            for pi, p in enumerate(s.points):
                d = (p.px - x) ** 2 + (p.py - y) ** 2
                if d <= r2 and (best is None or d < best[0]):
                    best = (d, si, pi)
        if best is None:
            return False
        del self.fig.series[best[1]].points[best[2]]
        self._undo = [(si, pi) for si, pi in self._undo if isinstance(si, str) or (si, pi) != best[1:]]
        self.redraw()
        return True

    def undo(self) -> None:
        while self._undo:
            si, pi = self._undo.pop()
            if si == "panel settings":          # 'Use these settings in every coordinate system'
                saved, points = pi
                for panel, (x, y, xlog, ylog) in zip(self.fig.panels, saved):
                    panel.x, panel.y = x, y
                    panel.x_cal.log, panel.y_cal.log = xlog, ylog
                for series, pts in zip(self.fig.series, points):
                    series.points = pts
                self._refresh_calibration()
                self.redraw()
                return
            if si == "names":                   # axis titles read: the axes' names back
                for pj, axis, column, store, label in pi:
                    if pj < len(self.fig.panels):
                        var = getattr(self.fig.panels[pj], axis)
                        var.column, var.store, var.label = column, store, label
                self._refresh_calibration()
                self.changed.emit()
                return
            if si == "calibrations":            # 'Clear all axis markers': put them back
                for panel, (x_cal, y_cal) in zip(self.fig.panels, pi):
                    panel.x_cal, panel.y_cal = x_cal, y_cal
                self._refresh_calibration()
                self.redraw()
                return
            if si == "panels":                  # settings taken from another figure: the coordinate systems back
                self.fig.panels[:] = pi
                self.panel_idx = min(self.panel_idx, len(self.fig.panels) - 1)
                self._refresh_panels()
                self._refresh_calibration()
                self.redraw()
                return
            if si == "found series":            # 'Find all points': its points, new series and names undone
                added, n_before, labels = pi
                for sj, idx in added:
                    pts = self.fig.series[sj].points if sj < len(self.fig.series) else []
                    for i in sorted(idx, reverse=True):
                        if i < len(pts):
                            del pts[i]
                del self.fig.series[n_before:]
                for series, label in zip(self.fig.series, labels):
                    series.label = label
                self.series_idx = min(self.series_idx, len(self.fig.series) - 1)
                self._refresh_series_list()
                self.redraw()
                return
            if si == "series":                  # series added (a legend's): removed again
                del self.fig.series[pi:]
                self.series_idx = min(self.series_idx, len(self.fig.series) - 1)
                self._refresh_series_list()
                self.redraw()
                return
            if si == "check":                   # a check mark removed: put back
                pj, axis, cp = pi
                if pj < len(self.fig.panels):
                    getattr(self.fig.panels[pj], f"{axis}_cal").check = cp
                self._refresh_calibration()
                self.redraw()
                return
            if si == "point":                   # a point changed in place (error bars, a box): the old one back
                sj, pj, old = pi
                if sj < len(self.fig.series) and pj < len(self.fig.series[sj].points):
                    self.fig.series[sj].points[pj] = old
                self.redraw()
                return
            if si == "points":                  # automatic points in several series: all go at once
                for sj, idx in pi:
                    pts = self.fig.series[sj].points if sj < len(self.fig.series) else []
                    for i in sorted(idx, reverse=True):
                        if i < len(pts):
                            del pts[i]
                self.redraw()
                return
            if isinstance(pi, list):            # a batch of found points: all go at once
                pts = self.fig.series[si].points if si < len(self.fig.series) else []
                for i in sorted(pi, reverse=True):
                    if i < len(pts):
                        del pts[i]
                self.redraw()
                return
            if si < len(self.fig.series) and pi < len(self.fig.series[si].points):
                del self.fig.series[si].points[pi]
                self.redraw()
                return

    def _on_point_moved(self, si: int, pi: int, pos: QPointF) -> None:
        if si < len(self.fig.series) and pi < len(self.fig.series[si].points):
            old = self.fig.series[si].points[pi]
            dx, dy = pos.x() - old.px, pos.y() - old.py      # its error bars and box move with it
            if abs(dx) < 1e-9 and abs(dy) < 1e-9:              # placed where it is (a redraw): nothing moved
                return
            moved = lambda v, d: v + d if v is not None else None
            self.fig.series[si].points[pi] = old.model_copy(update={
                "px": pos.x(), "py": pos.y(),
                "err_hi_py": moved(old.err_hi_py, dy), "err_lo_py": moved(old.err_lo_py, dy),
                "err_left_px": moved(old.err_left_px, dx), "err_right_px": moved(old.err_right_px, dx),
                "box": [moved(v, dy) for v in old.box] if old.box else old.box, "rgb": None})
            self.current_point = (si, pi)
            self._refresh_points_table()

    def _on_hover(self, x: float, y: float) -> None:
        from parameter_extractor.digitizing.calibration import resolution, ternary_values
        p = self.panel
        name = p.name
        if p.ternary:
            abc = ternary_values(p, x, y)
            self.hover_label.setText(f"{name}: A = {abc[0]:.4g}, B = {abc[1]:.4g}, C = {abc[2]:.4g}" if abc
                                     else f"{name}: place the three corners to read values")
            return
        xy = read_values(p, x, y)
        if xy and xy[0] is None:
            text = f"{name}: y = {xy[1]:.4g} (x: categories)"
        elif xy:
            text = f"{name}: x = {xy[0]:.4g}, y = {xy[1]:.4g}"
            res = resolution(p.y_cal)
            if res:
                text += f"  (half a pixel = {res:.2g} in y)"
        else:
            text = f"{name}: calibrate both axes to read values"
        if p.z_cal.complete():
            from parameter_extractor.digitizing.calibration import colour_value, sample_colour
            z = colour_value(p.z_cal, sample_colour(self._image.rgb, x, y))
            text += f", colour = {z:.4g}" if z is not None else ", colour: not on the scale"
        self.hover_label.setText(text)

    # ---- drawing ---------------------------------------------------------------

    def redraw(self) -> None:
        scene = self.canvas.scene()
        for item in list(scene.items()):
            if not isinstance(item, QGraphicsPixmapItem):
                scene.removeItem(item)
        for pi, panel in enumerate(self.fig.panels):
            active = pi == self.panel_idx
            color = QColor(CALIBRATION_COLOR if active else "#8a8a8a")
            for axis, cal in ((("X", panel.x_cal), ("Y", panel.y_cal)) if not panel.ternary else ()):
                if active and cal.p1 is not None and cal.p2 is not None:
                    # guide line through the two markers, extended: if it doesn't sit on the
                    # printed axis, a marker is misplaced (values are read along this line)
                    dx, dy = cal.p2.px - cal.p1.px, cal.p2.py - cal.p1.py
                    length = max((dx * dx + dy * dy) ** 0.5, 1e-6)
                    ext = 0.25 * length
                    ux, uy = dx / length, dy / length
                    guide = QGraphicsPathItem()
                    gp = QPainterPath()
                    gp.moveTo(cal.p1.px - ux * ext, cal.p1.py - uy * ext)
                    gp.lineTo(cal.p2.px + ux * ext, cal.p2.py + uy * ext)
                    guide.setPath(gp)
                    pen = QPen(QColor(CALIBRATION_COLOR), 0)          # cosmetic: 1 px at any zoom
                    pen.setStyle(Qt.PenStyle.DashLine)
                    guide.setPen(pen)
                    guide.setOpacity(0.7)
                    guide.setZValue(1)
                    scene.addItem(guide)
                for k, cp in enumerate((cal.p1, cal.p2), start=1):
                    if cp is None:
                        continue
                    path = QPainterPath()
                    path.moveTo(-11, 0); path.lineTo(11, 0)
                    path.moveTo(0, -11); path.lineTo(0, 11)
                    cross = QGraphicsPathItem(path)
                    cross.setPen(QPen(color, 2))
                    cross.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
                    cross.setPos(cp.px, cp.py)
                    scene.addItem(cross)
                    text = f"{axis}{k}" + (f"={cp.value:g}" if cp.value is not None else "")
                    if len(self.fig.panels) > 1:
                        text += f" ({panel.name})"
                    label = QGraphicsSimpleTextItem(text)
                    label.setBrush(QBrush(color))
                    label.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
                    label.setPos(cp.px + 6, cp.py + 4)
                    scene.addItem(label)
        from parameter_extractor.digitizing.calibration import TICK_TOLERANCE, axis_value, misreading
        for axis, cal in (("X", self.panel.x_cal), ("Y", self.panel.y_cal)):
            cp = cal.check                                     # the third tick checking the markers
            if cp is None:
                continue
            read = axis_value(cal, cp.px, cp.py) if cp.value is not None else None
            off = misreading(cal, cp.value, read) if read is not None else None
            bad = off is not None and off > TICK_TOLERANCE
            ring = QGraphicsEllipseItem(-4, -4, 8, 8)
            pen = QPen(QColor("#c0392b" if bad else CALIBRATION_COLOR), 1.2)
            pen.setStyle(Qt.PenStyle.DotLine)
            ring.setPen(pen)
            ring.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
            ring.setPos(cp.px, cp.py)
            ring.setToolTip(f"{axis} check" + (f" = {cp.value:g}" if cp.value is not None else "")
                            + " (right-click or the Delete tool removes it)")
            scene.addItem(ring)
            if bad or cp.value is None:                        # labelled only while it needs attention
                label = QGraphicsSimpleTextItem(f"{axis} check" + (f"={cp.value:g}?" if cp.value is not None else ""))
                label.setBrush(QBrush(QColor("#c0392b" if bad else CALIBRATION_COLOR)))
                label.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
                label.setPos(cp.px + 5, cp.py + 3)
                scene.addItem(label)
        p = self.panel
        marks = [(f"{'ABC'[i]}" + (f"={c.value:g}" if c.value is not None else ""), c)
                 for i, c in enumerate(p.corners if p.ternary else []) if c is not None]
        marks += [(f"Z{k}" + (f"={c.value:g}" if c.value is not None else ""), c)
                  for k, c in ((1, p.z_cal.p1), (2, p.z_cal.p2)) if c is not None]
        for text, cp in marks:                                 # ternary corners, colour bar ends
            path = QPainterPath()
            path.moveTo(-8, -8); path.lineTo(8, 8)
            path.moveTo(-8, 8); path.lineTo(8, -8)
            cross = QGraphicsPathItem(path)
            cross.setPen(QPen(QColor(CALIBRATION_COLOR), 2))
            cross.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
            cross.setPos(cp.px, cp.py)
            scene.addItem(cross)
            label = QGraphicsSimpleTextItem(text)
            label.setBrush(QBrush(QColor(CALIBRATION_COLOR)))
            label.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
            label.setPos(cp.px + 6, cp.py + 4)
            scene.addItem(label)
        traced = getattr(self, "_traced", None)
        if traced is not None and self.canvas.mode == "curve":       # the line the Curve tool read last
            path = QPainterPath()
            path.moveTo(*traced.pts[0])
            for px, py in traced.pts[1:]:
                path.lineTo(px, py)
            line = QGraphicsPathItem(path)
            line.setPen(QPen(QColor(CALIBRATION_COLOR), 0))
            line.setOpacity(0.6)
            line.setZValue(1)
            scene.addItem(line)
        for bx, by in getattr(self, "_box_clicks", []) if self.canvas.mode == "box" else []:
            tick = QPainterPath()                                     # a box plot's clicks so far
            tick.moveTo(-6, 0); tick.lineTo(6, 0)
            mark = QGraphicsPathItem(tick)
            mark.setPen(QPen(QColor(CALIBRATION_COLOR), 2))
            mark.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
            mark.setPos(bx, by)
            scene.addItem(mark)
        self._fill_colours()
        isolate = self.isolate_box.isChecked()
        for si, s in enumerate(self.fig.series):
            selected = si == self.series_idx
            if isolate and not selected:
                continue
            color = QColor(SERIES_COLORS[si % len(SERIES_COLORS)])
            if not selected:
                color.setAlpha(110)
            for pi, p in enumerate(s.points):
                panel = self.fig.panels[min(s.panel, len(self.fig.panels) - 1)]
                if p.err_hi_py is not None or p.err_lo_py is not None:     # the error bar, with caps
                    top = p.err_hi_py if p.err_hi_py is not None else p.py
                    bottom = p.err_lo_py if p.err_lo_py is not None else p.py
                    bar = QPainterPath()
                    bar.moveTo(p.px, top); bar.lineTo(p.px, bottom)
                    for end in (p.err_hi_py, p.err_lo_py):
                        if end is not None:
                            bar.moveTo(p.px - 5, end); bar.lineTo(p.px + 5, end)
                    whisker = QGraphicsPathItem(bar)
                    whisker.setPen(QPen(color, 0))
                    whisker.setZValue(2)
                    scene.addItem(whisker)
                if p.err_left_px is not None or p.err_right_px is not None:   # the x error bar, with caps
                    left = p.err_left_px if p.err_left_px is not None else p.px
                    right = p.err_right_px if p.err_right_px is not None else p.px
                    bar = QPainterPath()
                    bar.moveTo(left, p.py); bar.lineTo(right, p.py)
                    for end in (p.err_left_px, p.err_right_px):
                        if end is not None:
                            bar.moveTo(end, p.py - 5); bar.lineTo(end, p.py + 5)
                    whisker = QGraphicsPathItem(bar)
                    whisker.setPen(QPen(color, 0))
                    whisker.setZValue(2)
                    scene.addItem(whisker)
                if p.box:                                                  # a box plot: box and whiskers
                    hi, q3, q1, lo = p.box
                    path = QPainterPath()
                    if q3 is not None and q1 is not None:
                        path.addRect(QRectF(p.px - 8, q3, 16, q1 - q3))
                    for end, edge in ((hi, q3), (lo, q1)):
                        if end is not None:
                            path.moveTo(p.px, edge if edge is not None else p.py); path.lineTo(p.px, end)
                            path.moveTo(p.px - 5, end); path.lineTo(p.px + 5, end)
                    box = QGraphicsPathItem(path)
                    box.setPen(QPen(color, 0))
                    box.setZValue(2)
                    scene.addItem(box)
                item = PointItem(si, pi, color, self._on_point_moved, editable=selected,
                                 snap_to=lambda pos, pn=panel: QPointF(*snap(pn, pos.x(), pos.y())))
                item.setPos(p.px, p.py)
                scene.addItem(item)
        self._draw_preview(scene)
        cur = self.current_point
        if cur and cur[0] < len(self.fig.series) and cur[1] < len(self.fig.series[cur[0]].points) \
                and cur[0] == self.series_idx:
            pt = self.fig.series[cur[0]].points[cur[1]]       # the point the arrow keys move
            ring = QGraphicsEllipseItem(-9, -9, 18, 18)
            ring.setPen(QPen(QColor(CALIBRATION_COLOR), 1))
            ring.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
            ring.setPos(pt.px, pt.py)
            ring.setZValue(3)
            scene.addItem(ring)
        self._refresh_points_table()
        self._refresh_series_icons()
        self._refresh_series_strip()
        self._refresh_tick_check()
        try:
            self.changed.emit()
        except (RuntimeError, TypeError):      # a field's last edit arriving while the window is torn down
            pass

    def _draw_preview(self, scene) -> None:
        """A preview's points: dashed rings in the colour of the series they would go to."""
        p = getattr(self, "preview", None)
        if not p or not p.get("found"):
            return
        found = p["found"]
        if isinstance(found, dict):          # caption entries: each in the colour its new series will have
            groups = [(len(self.fig.series) + k, found.get(i, [])) for k, i in enumerate(p["entries"])]
        else:
            groups = [(p["series"], found)]
        for si, pts in groups:
            colour = QColor(SERIES_COLORS[si % len(SERIES_COLORS)])
            pen = QPen(colour, 2)
            pen.setStyle(Qt.PenStyle.DashLine)
            for pt in pts:
                ring = QGraphicsEllipseItem(-8, -8, 16, 16)
                ring.setPen(pen)
                ring.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
                ring.setPos(pt.px, pt.py)
                ring.setZValue(4)
                scene.addItem(ring)

    def eventFilter(self, obj, event) -> bool:
        """Tab / Shift+Tab select the next / previous series wherever the focus is in this window's editor (the
        figure, a tab's fields, the series list) -- except while a list's or table's cell is being typed in, where
        Tab ends the edit as usual."""
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) \
                and not event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            try:
                visible = self.isVisible()
            except RuntimeError:                   # the editor is gone, its filter not yet
                return False
            fw = QApplication.focusWidget()
            if visible and fw is not None and (fw is self or self.isAncestorOf(fw)) and not self._editing_cell(fw):
                self.select_next_series(-1 if event.key() == Qt.Key.Key_Backtab else 1)
                return True
        return super().eventFilter(obj, event)

    @staticmethod
    def _editing_cell(widget) -> bool:
        w = widget
        while w is not None:
            if isinstance(w, QAbstractItemView) and w.state() == QAbstractItemView.State.EditingState:
                return True
            w = w.parentWidget()
        return False

    def select_next_series(self, step: int = 1) -> None:
        """The next series down the list (Tab), or up (Shift+Tab); wraps around."""
        n = len(self.fig.series)
        if n == 0:
            return
        row = (self.series_idx + step) % n if self.series_idx >= 0 else (0 if step > 0 else n - 1)
        self.series_list.setCurrentRow(row)          # -> _on_series_selected

    # ---- panels (coordinate systems) -------------------------------------------

    def _refresh_panels(self) -> None:
        self._updating = True
        self.panel_combo.clear()
        self.series_panel_combo.clear()
        for p in self.fig.panels:
            self.panel_combo.addItem(p.name)
            self.series_panel_combo.addItem(p.name)
        self.panel_combo.setCurrentIndex(self.panel_idx)
        if self.series:
            self.series_panel_combo.setCurrentIndex(self.series.panel)
        several = len(self.fig.panels) > 1           # only then is there anything to copy to or read against
        self.copy_settings_btn.setVisible(several)
        self.series_panel_combo.setVisible(several)
        self.series_panel_label.setVisible(several)
        self._updating = False
        self._refresh_calibration()

    def _add_panel(self) -> None:
        self.fig.panels.append(DigitizedPanel(name=f"axes {len(self.fig.panels) + 1}"))
        self.panel_idx = len(self.fig.panels) - 1
        self._refresh_panels()
        self.set_mode("x")
        self.redraw()

    def _on_panel_selected(self, idx: int) -> None:
        if self._updating or idx < 0:
            return
        self.panel_idx = idx
        self._refresh_calibration()
        self.redraw()

    def _on_panel_name(self) -> None:
        name = self.panel_name.text().strip()
        if name:
            self.panel.name = name
            self._refresh_panels()

    def _var(self, axis: str, panel: Optional[DigitizedPanel] = None) -> AxisVariable:
        """A coordinate system's variable: 'x', 'y', 'c' (a ternary diagram's third component) or 'z' (the colour
        scale's) -- the last two made when first asked for."""
        p = panel or self.panel
        if axis in ("c", "z") and getattr(p, axis) is None:
            setattr(p, axis, AxisVariable(label="C" if axis == "c" else "colour", column=None))
        return getattr(p, axis)

    def _refresh_calibration(self) -> None:
        self._updating = True
        p = self.panel
        self.panel_name.setText(p.name)
        ternary = bool(p.ternary)
        self.kind_combo.setCurrentIndex(1 if ternary else 0)
        for axis in ("x", "y"):
            cal: AxisCalibration = getattr(p, f"{axis}_cal")
            for k, cp in ((1, cal.p1), (2, cal.p2)):
                status, edit = self.cal_edits[(axis, k)]
                status.setText(f"{axis.upper()}{k} {'✓' if cp else '·'}")
                status.setToolTip("placed" if cp else "not placed yet -- use the axis tool")
                edit.setText(_fmt(cp.value) if cp else "")
                edit.setEnabled(cp is not None)
            self.cal_edits[(axis, "log")].setChecked(cal.log)
            self.log_value_boxes[axis].setCurrentIndex(_transform_index(getattr(p, axis)))
            check = cal.check
            self.cal_edits[(axis, "check")][1].setText(_fmt(check.value) if check and check.value is not None
                                                       else "")
            self.cal_edits[(axis, "check")][1].setEnabled(check is not None)
            self.cal_edits[(axis, "check_clear")].setEnabled(check is not None)
        for axis in ("x", "y", "c"):
            var = self._var(axis) if axis != "c" or ternary else (p.c or AxisVariable(label="C", column=None))
            combo, mult = self.var_widgets[axis]
            combo.setCurrentText(var.column or ("" if var.store else NONE_COLUMN))
            mult.setText(_fmt(var.multiplier))
            self.cal_edits[(axis, "round")].setCurrentIndex(
                next((i for i, (_, d, w) in enumerate(ROUND_CHOICES)
                      if d == var.decimals and w == getattr(var, "whole_within_px", 0.0)), 0))
            self._update_column_hint(axis)
        corners = list(p.corners or []) + [None] * 3
        for i in range(3):
            _btn, status, edit = self.corner_edits[i]
            cp = corners[i]
            status.setText(f"{'ABC'[i]} {'✓' if cp else '·'}")
            edit.setText(_fmt(cp.value) if cp and cp.value is not None else "100")
        # the colour scale
        z = p.z or AxisVariable(label="colour", column=None)
        zc = p.z_cal
        for k, cp in ((1, zc.p1), (2, zc.p2)):
            status, edit = self.z_edits[k]
            status.setText(f"Z{k} {'✓' if cp else '·'}")
            edit.setText(_fmt(cp.value) if cp else "")
            edit.setEnabled(cp is not None)
        self.z_log.setChecked(zc.log)
        combo, mult = self.var_widgets["z"]
        combo.setCurrentText(z.column or ("" if z.store else NONE_COLUMN))
        mult.setText(_fmt(z.multiplier))
        self.z_status.setText(f"{len(zc.colors)} colours read along the bar." if zc.colors else "")
        if (zc.p1 or zc.p2) and not self.colour_expander.isChecked():
            self.colour_expander.setChecked(True)
        self.cal_edits[("x", "categories")].setChecked(bool(p.x.categorical))
        self.cal_edits[("x", "sideways")].setChecked(bool(p.horizontal_bars))
        self.area_column_combo.setCurrentText(p.area_column or NONE_COLUMN)
        self._show_kind()
        self._show_x_calibration()
        self._updating = False
        self._refresh_tick_check()

    def _show_kind(self) -> None:
        """x-y plots show each axis's markers, check, scale and transform; a ternary diagram its corners, and a
        third box for component C."""
        ternary = bool(self.panel.ternary)
        titles = {"x": ("X axis", "Component A (corner A)"), "y": ("Y axis", "Component B (corner B)"),
                  "c": ("", "Component C (corner C)")}
        for axis, rows in self._axis_rows.items():
            self.axis_boxes[axis].setTitle(titles[axis][1 if ternary else 0])
            for key, (label, widget) in rows.items():
                shown = (key == "corner") == ternary or key in ("column", "rounding")
                if key == "values" and self.plain:
                    shown = False
                label.setVisible(shown)
                widget.setVisible(shown)
        self.axis_boxes["c"].setVisible(ternary)
        for w in self.auto_row:                     # the corners are placed by hand
            w.setVisible(not ternary)

    def _show_x_calibration(self) -> None:
        """A category axis needs no x markers: their boxes say so instead of waiting for values."""
        categorical = bool(self.panel.x.categorical)
        for k in (1, 2):
            status, edit = self.cal_edits[("x", k)]
            edit.setPlaceholderText("not needed" if categorical else "value")
            if categorical:
                edit.setEnabled(False)
        self.cal_edits[("x", "log")].setEnabled(not categorical)

    # ---- kinds of coordinate system: ternary diagrams, colour scales, more panels -------------------------------

    def _on_kind(self, index: int) -> None:
        if self._updating:
            return
        p = self.panel
        p.ternary = index == 1
        if p.ternary:
            p.corners = (list(p.corners) + [None] * 3)[:3]
            self._var("c")
            if p.x.label in ("", "x"):
                p.x.label = "A"
            if p.y.label in ("", "y"):
                p.y.label = "B"
            self.set_mode("corner_0" if p.corners[0] is None else "points")
        self._refresh_calibration()
        self.redraw()

    def place_corner(self, i: int, x: float, y: float) -> None:
        """A ternary diagram's corner where clicked (on the drawn triangle's vertex in a vector figure); the next
        corner still missing comes next."""
        if self._image.vectors:
            x, y = vectors.snap_vertex(self._image.vectors, x, y, self.canvas.scene_hit_radius())
        p = self.panel
        corners = (list(p.corners) + [None] * 3)[:3]
        old = corners[i]
        value = old.value if old is not None and old.value is not None else \
            (_parse_float(self.corner_edits[i][2].text()) or 100.0)
        corners[i] = CalibrationPoint(px=x, py=y, value=value)
        p.corners = corners
        from parameter_extractor.digitizing.calibration import apply_ternary
        apply_ternary(p)
        missing = next((j for j in range(3) if corners[j] is None), None)
        self.set_mode(f"corner_{missing}" if missing is not None else "points")
        self._refresh_calibration()
        self.redraw()

    def _on_corner_value(self, i: int) -> None:
        if self._updating:
            return
        p = self.panel
        corners = (list(p.corners) + [None] * 3)[:3]
        value = _parse_float(self.corner_edits[i][2].text())
        if corners[i] is not None and value:
            corners[i].value = value
            p.corners = corners
            from parameter_extractor.digitizing.calibration import apply_ternary
            apply_ternary(p)
            self.redraw()

    def place_scale_end(self, x: float, y: float) -> None:
        """One end of the colour bar (the first empty, else the nearer one moves); with both, the colours along it
        are read."""
        zc = self.panel.z_cal
        if zc.p1 is None:
            zc.p1 = CalibrationPoint(px=x, py=y)
        elif zc.p2 is None:
            zc.p2 = CalibrationPoint(px=x, py=y)
            self.set_mode("points")
        else:
            near1 = (zc.p1.px - x) ** 2 + (zc.p1.py - y) ** 2 <= (zc.p2.px - x) ** 2 + (zc.p2.py - y) ** 2
            old = zc.p1 if near1 else zc.p2
            new = CalibrationPoint(px=x, py=y, value=old.value)
            if near1:
                zc.p1 = new
            else:
                zc.p2 = new
        self._sample_scale()
        self._var("z")
        self._refresh_calibration()
        self.redraw()
        edit = self.z_edits[1 if zc.p2 is None else 2][1]
        if not edit.text():
            edit.setFocus()

    def _sample_scale(self) -> None:
        from parameter_extractor.digitizing.calibration import sample_scale
        zc = self.panel.z_cal
        zc.colors = sample_scale(self._image.rgb, zc.p1, zc.p2) if zc.p1 and zc.p2 else []
        for s in self.fig.series:                       # colours are read again against the new scale
            if self.fig.panels[min(s.panel, len(self.fig.panels) - 1)] is self.panel:
                s.points = [p.model_copy(update={"rgb": None}) for p in s.points]

    def _on_z_value(self, k: int) -> None:
        if self._updating:
            return
        zc = self.panel.z_cal
        cp = zc.p1 if k == 1 else zc.p2
        if cp is not None:
            cp.value = _parse_float(self.z_edits[k][1].text())
            self.redraw()

    def _on_z_log(self, on: bool) -> None:
        if not self._updating:
            self.panel.z_cal.log = bool(on)
            self.redraw()

    def clear_colour_scale(self) -> None:
        from parameter_extractor.schemas.figures import ColorScale
        self.panel.z_cal = ColorScale()
        self._refresh_calibration()
        self.redraw()

    def _fill_colours(self) -> None:
        """Each point's colour, for the coordinate systems with a colour scale (read once; again when moved)."""
        for s in self.fig.series:
            panel = self.fig.panels[min(s.panel, len(self.fig.panels) - 1)]
            if panel.z_cal.p1 is None or panel.z_cal.p2 is None:
                continue
            if any(p.rgb is None for p in s.points):
                from parameter_extractor.digitizing.calibration import sample_colour
                rgb = self._image.rgb
                s.points = [p if p.rgb is not None else p.model_copy(update={"rgb": sample_colour(rgb, p.px, p.py)})
                            for p in s.points]

    def add_panel_like(self, kind: str) -> DigitizedPanel:
        """A new coordinate system: another panel, a second y axis for this one (its x axis shared), the other part
        of a broken axis (the axis that isn't broken shared, the broken one's columns copied), or an inset (the
        columns copied). Its markers still to place: the tool for them is selected."""
        src = self.panel
        base = panel_sides(src.name)[2] or src.name
        new = DigitizedPanel(name=f"axes {len(self.fig.panels) + 1}")
        mode, note = "x", ""
        if kind == "right":
            new = DigitizedPanel(name=f"{base} right y-axis".strip(), x_cal=src.x_cal.model_copy(deep=True),
                                 x=src.x.model_copy())
            mode, note = "y", "Second y axis: place Y1/Y2 on the right axis; the x axis is shared."
        elif kind == "broken_y":
            new = DigitizedPanel(name=f"{base} upper part".strip(), x_cal=src.x_cal.model_copy(deep=True),
                                 x=src.x.model_copy(), y=src.y.model_copy())
            mode, note = "y", ("Broken y axis: place Y1/Y2 on two ticks of the upper part; the points above the break "
                               "go in series read against this coordinate system.")
        elif kind == "broken_x":
            new = DigitizedPanel(name=f"{base} right part".strip(), y_cal=src.y_cal.model_copy(deep=True),
                                 y=src.y.model_copy(), x=src.x.model_copy())
            mode, note = "x", ("Broken x axis: place X1/X2 on two ticks of the right part; the points beyond the break "
                               "go in series read against this coordinate system.")
        elif kind == "inset":
            new = DigitizedPanel(name=f"{base} inset".strip(), x=src.x.model_copy(), y=src.y.model_copy())
            note = "Inset: place its own X1/X2 and Y1/Y2 (the columns are copied from the main plot)."
        self.fig.panels.append(new)
        self.panel_idx = len(self.fig.panels) - 1
        self._refresh_panels()
        self.set_mode(mode)
        self.auto_status.setText(note)
        self.redraw()
        return new

    # ---- settings from another figure -----------------------------------------------------------------------------

    def _fill_settings_from(self) -> None:
        self.settings_from_menu.clear()
        others = self.sibling_figures() if self.sibling_figures else []
        for label, fig in others:
            same = _same_size(fig, self.fig)
            self.settings_from_menu.addAction(f"{label}" + ("  (and its calibration)" if same else ""),
                                              lambda f=fig: self.take_settings(f))
        if not others:
            self.settings_from_menu.addAction("No other figure of this paper is open yet").setEnabled(False)

    def take_settings(self, other: DigitizedFigure) -> str:
        """Another figure's coordinate systems' settings here, panel by panel (names, columns, multipliers, rounding,
        scales, transforms, kinds); their calibration markers too, moved by the figures' offset, when the two figures
        are the same size and this one's markers aren't placed. One undo step."""
        self._undo.append(("panels", [p.model_copy(deep=True) for p in self.fig.panels]))
        same = _same_size(other, self.fig)
        dx = dy = 0.0
        if same:
            s = self.fig.render_scale
            dx = (self.fig.figure_bbox[0] - other.figure_bbox[0]) * s
            dy = (self.fig.figure_bbox[1] - other.figure_bbox[1]) * s

        def moved(cp):
            return None if cp is None else cp.model_copy(update={"px": cp.px + dx, "py": cp.py + dy})
        calibrated = 0
        for i, op in enumerate(other.panels):
            if i >= len(self.fig.panels):
                self.fig.panels.append(DigitizedPanel())
            p = self.fig.panels[i]
            p.name = op.name
            p.x, p.y = op.x.model_copy(), op.y.model_copy()
            p.c = op.c.model_copy() if op.c else None
            p.z = op.z.model_copy() if op.z else None
            p.ternary, p.horizontal_bars, p.area_column = op.ternary, op.horizontal_bars, op.area_column
            p.x_cal.log, p.y_cal.log, p.z_cal.log = op.x_cal.log, op.y_cal.log, op.z_cal.log
            if same and not any((p.x_cal.p1, p.x_cal.p2, p.y_cal.p1, p.y_cal.p2)):
                for cal, ocal in ((p.x_cal, op.x_cal), (p.y_cal, op.y_cal)):
                    cal.p1, cal.p2 = moved(ocal.p1), moved(ocal.p2)
                p.corners = [moved(c) for c in op.corners]
                if op.z_cal.p1 and op.z_cal.p2:
                    p.z_cal.p1, p.z_cal.p2 = moved(op.z_cal.p1), moved(op.z_cal.p2)
                    p.z_cal.colors = list(op.z_cal.colors)
                calibrated += 1
        self._refresh_panels()
        self._refresh_calibration()
        message = (f"Settings taken from {other.figure_id}"
                   + (f", with the calibration of {calibrated} coordinate system(s) (same size: check the markers)"
                      if calibrated else "") + ". Ctrl+Z undoes.")
        self.auto_status.setText(message)
        self.redraw()
        return message

    # ---- checks of the calibration -------------------------------------------------------------------------------

    def remove_check(self, axis: str) -> bool:
        cal: AxisCalibration = getattr(self.panel, f"{axis}_cal")
        if cal.check is None:
            return False
        self._undo.append(("check", (self.panel_idx, axis, cal.check)))
        cal.check = None
        self._refresh_calibration()
        self.redraw()
        return True

    def _check_near(self, x: float, y: float) -> Optional[str]:
        """The axis whose check point (of the current coordinate system) is under the click, if one is."""
        r2 = self.canvas.scene_hit_radius() ** 2
        for axis in ("x", "y"):
            cp = getattr(self.panel, f"{axis}_cal").check
            if cp is not None and (cp.px - x) ** 2 + (cp.py - y) ** 2 <= r2:
                return axis
        return None

    def _on_transform(self, axis: str, index: int) -> None:
        if self._updating or not 0 <= index < len(TRANSFORMS):
            return
        _label, base, k = TRANSFORMS[index]
        var = getattr(self.panel, axis)
        var.log_values_set, var.log_base_set, var.reciprocal_set = bool(base), base, k
        self._update_column_hint(axis)
        self.changed.emit()

    def _on_sideways(self, on: bool) -> None:
        if self._updating:
            return
        self.panel.horizontal_bars = bool(on)
        if on and not self.panel.x.categorical:     # sideways bars have categories down the side
            self.panel.x.categorical = True
        self._refresh_calibration()
        self.redraw()

    def place_check(self, axis: str, x: float, y: float) -> None:
        """The third tick that checks an axis's markers: where clicked (on the drawn tick in a vector figure)."""
        if self._image.vectors:
            along = "x" if axis == "y" and self.panel.horizontal_bars else axis
            x, y = vectors.snap_calibration(self._image.vectors, along, x, y, self.canvas.scene_hit_radius())
        cal: AxisCalibration = getattr(self.panel, f"{axis}_cal")
        old = cal.check
        cal.check = CalibrationPoint(px=x, py=y, value=old.value if old else None)
        self.set_mode(axis)
        self._refresh_calibration()
        self.redraw()
        edit = self.cal_edits[(axis, "check")][1]
        edit.setFocus()
        edit.selectAll()

    def _on_check_value(self, axis: str) -> None:
        if self._updating:
            return
        cal: AxisCalibration = getattr(self.panel, f"{axis}_cal")
        if cal.check is not None:
            cal.check.value = _parse_float(self.cal_edits[(axis, "check")][1].text())
            self.redraw()

    def tick_report(self) -> List[str]:
        """What the checks of the current coordinate system's calibration say, one line per finding: the third
        tick placed by hand, and the figure's other printed tick numbers read with the markers. Lines that
        start with '⚠' disagree."""
        from parameter_extractor.digitizing.calibration import TICK_TOLERANCE, axis_value, misreading, tick_check
        p, lines = self.panel, []
        numbers = list(getattr(self.fig, "tick_numbers", None) or [])
        for axis in ("x", "y"):
            if axis == "x" and p.x.categorical or p.ternary:
                continue
            cal: AxisCalibration = getattr(p, f"{axis}_cal")
            name = axis.upper()
            if cal.check is not None and cal.check.value is not None:
                read = axis_value(cal, cal.check.px, cal.check.py)
                off = misreading(cal, cal.check.value, read) if read is not None else None
                if off is not None:
                    bad = off > TICK_TOLERANCE
                    lines.append(f"{'⚠ ' if bad else '✓ '}{name} check: the tick printed {cal.check.value:g} reads "
                                 f"{read:.4g} with these markers ({off:.1%} of their span off)"
                                 + (" -- check the markers and their values." if bad else "."))
            found = tick_check(cal, numbers) if numbers else None
            if found:
                agreeing, compared, worst = found
                if worst is not None and agreeing * 2 < compared:
                    printed, read, off = worst
                    lines.append(f"⚠ {name}: {compared - agreeing} of {compared} other printed tick numbers don't "
                                 f"fit these markers (the {printed:g} reads {read:.4g}, {off:.0%} of their span "
                                 f"off): check the markers and their values.")
                else:
                    lines.append(f"✓ {name}: {agreeing} of {compared} other printed tick numbers fit these markers.")
        return lines

    def _refresh_tick_check(self) -> None:
        lines = self.tick_report()
        self.tick_status.setText("\n".join(lines))
        warn = any(l.startswith("⚠") for l in lines)
        self.tick_status.setStyleSheet("color: #b35900;" if warn else "")
        if not warn:
            mute(self.tick_status)

    def _update_column_hint(self, axis: str) -> None:
        from parameter_extractor.ingestion.flatten_to_template import log_base, with_log
        var = getattr(self.panel, axis) or AxisVariable(label="C" if axis == "c" else "colour", column=None)
        hint = ""
        if axis not in self.var_hints:
            return
        if self.plain:
            self.var_hints[axis].setText("")
            return
        base = log_base(var)
        if base and var.column:
            hint = f"Logarithms: stored as plotted in '{with_log(var.column, base)}'. "
        from parameter_extractor.ingestion.flatten_to_template import reciprocal_of
        k = 0.0 if base else reciprocal_of(var)
        if k and var.column:
            hint = f"Reciprocal: {k:g} / value is stored in '{var.column}'. "
        if var.column and var.column not in self.columns:
            hint += "New variable: offered in the review at the end (accept it there)."
        elif not var.column and not (axis == "x" and var.categorical):
            from parameter_extractor.ingestion.figure_rows import axis_column_from_label
            hint = ("Not stored." if not var.store or not var.label else
                    f"No column chosen: offered in the review as "
                    f"'{var.new_column or axis_column_from_label(var.label, var.average)}' -- or choose one.")
        if axis == "x" and var.categorical:
            hint = (hint + " " if hint else "") + "Categories: each series' category goes in this column."
        if hint == "Not stored.":                 # the combo already says '(none -- not stored)'
            hint = ""
        self.var_hints[axis].setText(hint)

    def _on_rounding(self, axis: str, index: int) -> None:
        if self._updating:
            return
        var = self._var(axis)
        _, var.decimals, var.whole_within_px = ROUND_CHOICES[index]
        if axis not in ("x", "y"):
            self.changed.emit()
            return
        # points already placed in this coordinate system snap too
        for s in self.fig.series:
            if self.fig.panels[min(s.panel, len(self.fig.panels) - 1)] is self.panel:
                s.points = [p.model_copy(update={"px": q[0], "py": q[1]})
                            for p, q in ((p, snap(self.panel, p.px, p.py)) for p in s.points)]
        self.redraw()

    def _on_categories(self, on: bool) -> None:
        if self._updating:
            return
        self.panel.x.categorical = on
        self._refresh_calibration()
        self.redraw()

    def _on_cal_value(self, axis: str, k: int) -> None:
        if self._updating:
            return
        cal: AxisCalibration = getattr(self.panel, f"{axis}_cal")
        cp = cal.p1 if k == 1 else cal.p2
        if cp is not None:
            cp.value = _parse_float(self.cal_edits[(axis, k)][1].text())
            self.redraw()

    def _on_log(self, axis: str, on: bool) -> None:
        if not self._updating:
            getattr(self.panel, f"{axis}_cal").log = on
            self.redraw()

    def _on_variable(self, axis: str) -> None:
        if self._updating:
            return
        combo, mult = self.var_widgets[axis]
        text = combo.currentText().strip()
        var: AxisVariable = self._var(axis)
        var.column = None if text in ("", NONE_COLUMN) else text
        var.store = text != NONE_COLUMN          # chosen explicitly: nothing stored for this axis
        m = _parse_float(mult.text())
        var.multiplier = m if m else 1.0
        self._update_column_hint(axis)
        self.changed.emit()

    # ---- series ------------------------------------------------------------------

    def add_series(self, label: Optional[str] = None) -> DigitizedSeries:
        s = DigitizedSeries(label=label or f"Series {len(self.fig.series) + 1}", panel=self.panel_idx)
        self.fig.series.append(s)
        self.series_idx = len(self.fig.series) - 1
        self._refresh_series_list()
        return s

    def _remove_series(self) -> None:
        if self.series is None:
            return
        del self.fig.series[self.series_idx]
        self._undo.clear()
        self.series_idx = min(self.series_idx, len(self.fig.series) - 1)
        self._refresh_series_list()
        self.redraw()

    def _refresh_series_list(self) -> None:
        self._updating = True
        self.series_list.clear()
        for s in self.fig.series:
            item = QListWidgetItem(s.label)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            self.series_list.addItem(item)
        self.series_list.setCurrentRow(self.series_idx)
        self._updating = False
        self._refresh_series_icons()
        self._refresh_series_details()
        self._refresh_series_strip()

    def _refresh_series_icons(self) -> None:
        for i in range(self.series_list.count()):
            pix = QPixmap(12, 12)
            pix.fill(QColor(SERIES_COLORS[i % len(SERIES_COLORS)]))
            item = self.series_list.item(i)
            item.setIcon(QIcon(pix))
            n = len(self.fig.series[i].points)
            item.setToolTip(f"{n} point(s), read against '{self.fig.panels[self.fig.series[i].panel].name}'")

    def _on_series_selected(self, row: int) -> None:
        if self._updating:
            return
        self.series_idx = row
        if self.series and self.series.panel != self.panel_idx:
            self.panel_idx = self.series.panel
            self._refresh_panels()
        self._refresh_series_details()
        self.redraw()

    def _on_series_renamed(self, item: QListWidgetItem) -> None:
        if self._updating:
            return
        row = self.series_list.row(item)
        if 0 <= row < len(self.fig.series) and item.text().strip():
            self.fig.series[row].label = item.text().strip()
            self._refresh_series_strip()

    def _on_series_panel(self, idx: int) -> None:
        if not self._updating and self.series and idx >= 0:
            self.series.panel = idx
            self.panel_idx = idx
            self._refresh_panels()
            self.redraw()

    def _on_stacked(self, on: bool) -> None:
        if self._updating or self.series is None:
            return
        self.series.stacked = bool(on)
        self._refresh_points_table()
        self.changed.emit()

    def _refresh_series_details(self) -> None:
        self._updating = True
        s = self.series
        for w in (self.notes_edit, self.species_table, self.series_panel_combo,
                  self.conditions_table, self.series_y_edit, self.stacked_box):
            w.setEnabled(s is not None)
        self.stacked_box.setChecked(bool(s and s.stacked))
        self.notes_edit.setText((s.notes or "") if s else "")
        self.series_y_edit.setText(s.y_column if s else "")
        if s:
            self.series_panel_combo.setCurrentIndex(s.panel)
        self.species_table.setRowCount(0)
        for sp in (s.initial_species if s else []):
            r = self.species_table.rowCount()
            self.species_table.insertRow(r)
            self.species_table.setItem(r, 0, QTableWidgetItem(sp.name))
            self.species_table.setItem(r, 1, QTableWidgetItem(_fmt(sp.concentration_mM)))
            src = QTableWidgetItem(("indirect: " if sp.basis == "indirect" else "") + (sp.source or ""))
            src.setFlags(src.flags() & ~Qt.ItemFlag.ItemIsEditable)
            src.setToolTip(src.text())
            if sp.basis == "indirect":
                src.setForeground(QBrush(QColor("#a0522d")))
            self.species_table.setItem(r, 2, src)
        self.conditions_table.setRowCount(0)
        if s:
            for label, value in (("Temperature (°C)", s.initial_temperature_C), ("pH", s.initial_pH)):
                r = self.conditions_table.rowCount()
                self.conditions_table.insertRow(r)
                name = QTableWidgetItem(label)
                name.setFlags(name.flags() & ~Qt.ItemFlag.ItemIsEditable)
                name.setToolTip("initial_temperature_C (also sampled_temperature_C)" if r == 0 else "initial_pH")
                self.conditions_table.setItem(r, 0, name)
                self.conditions_table.setItem(r, 1, QTableWidgetItem(_fmt(value)))
        for c in (s.conditions if s else []):
            r = self.conditions_table.rowCount()
            self.conditions_table.insertRow(r)
            self.conditions_table.setItem(r, 0, QTableWidgetItem(c.column))
            value = QTableWidgetItem(c.value)
            if c.source:
                value.setToolTip(f"Stated in: {c.source}")
            self.conditions_table.setItem(r, 1, value)
        self._updating = False
        self._refresh_points_table()

    def _on_conditions_edited(self) -> None:
        if self._updating or self.series is None:
            return
        self.series.notes = self.notes_edit.text().strip() or None
        self.series.y_column = self.series_y_edit.text().strip()

    def _add_condition_row(self) -> None:
        if self.series is None:
            return
        self.series.conditions.append(SeriesCondition(column="", value="", source="added by hand"))
        self._refresh_series_details()
        self.conditions_table.editItem(self.conditions_table.item(self.conditions_table.rowCount() - 1, 0))

    def _remove_condition_row(self) -> None:
        r = self.conditions_table.currentRow() - FIXED_CONDITION_ROWS
        if self.series is not None and 0 <= r < len(self.series.conditions):
            del self.series.conditions[r]
            self._refresh_series_details()

    def _on_condition_edited(self, item: QTableWidgetItem) -> None:
        if self._updating or self.series is None:
            return
        if item.row() < FIXED_CONDITION_ROWS:              # temperature / pH rows
            self._on_fixed_condition_edited(item)
            return
        r = item.row() - FIXED_CONDITION_ROWS
        if r >= len(self.series.conditions):
            return
        column, value = self.conditions_table.item(item.row(), 0), self.conditions_table.item(item.row(), 1)
        old = self.series.conditions[r]
        self.series.conditions[r] = old.model_copy(update=dict(
            column=column.text().strip() if column else "", value=value.text().strip() if value else ""))

    def _on_fixed_condition_edited(self, item: QTableWidgetItem) -> None:
        """Temperature accepts a unit ('353 K', '80 °C'); pH a number. Unreadable -> red, not stored."""
        from parameter_extractor.units import to_column_unit
        text = item.text().strip()
        value, ok = None, True
        if text:
            if item.row() == 0:
                conv = to_column_unit(text, None, "°C")
                value, ok = (conv.value, True) if conv else (None, False)
            else:
                value = _parse_float(text)
                ok = value is not None
        if item.row() == 0:
            self.series.initial_temperature_C = value
        else:
            self.series.initial_pH = value
        self._updating = True
        item.setBackground(QBrush(QColor("#f8d7da")) if not ok else QBrush())
        item.setToolTip("" if ok else "Not a readable value -- not stored.")
        self._updating = False

    def _add_species_row(self) -> None:
        if self.series is None:
            return
        self.series.initial_species.append(SpeciesAmount(name="", concentration_mM=None))
        self._refresh_series_details()
        self.species_table.editItem(self.species_table.item(self.species_table.rowCount() - 1, 0))

    def _remove_species_row(self) -> None:
        r = self.species_table.currentRow()
        if self.series is not None and 0 <= r < len(self.series.initial_species):
            del self.series.initial_species[r]
            self._refresh_series_details()

    def _on_species_edited(self, item: QTableWidgetItem) -> None:
        if self._updating or self.series is None:
            return
        r = item.row()
        if r >= len(self.series.initial_species):
            return
        name_item, conc_item = self.species_table.item(r, 0), self.species_table.item(r, 1)
        old = self.series.initial_species[r]
        conc = _parse_float(conc_item.text()) if conc_item else None
        changed = conc != old.concentration_mM
        self.series.initial_species[r] = old.model_copy(update=dict(
            name=(name_item.text().strip() if name_item else ""), concentration_mM=conc,
            basis="stated" if changed else old.basis, source="entered by hand" if changed else old.source))
        if changed:
            self._refresh_series_details()

    # ---- optional automation ------------------------------------------------------

    @property
    def _image(self) -> FigureImage:
        if getattr(self, "_image_cache", None) is None:
            self._image_cache = FigureImage(self.fig)
        return self._image_cache

    def _gray(self):
        return self._image.gray

    def _rgb(self):
        return self._image.rgb

    def _frames(self):
        return self._image.frames

    _panel_sides = staticmethod(panel_sides)

    def _view_centre(self):
        c = self.canvas.mapToScene(self.canvas.viewport().rect().center())
        return c.x(), c.y()

    def _say_axes(self, text: str) -> None:
        """What the automatic calibration did: on the Axes tab, and on the Find tab where it was asked for."""
        self.auto_status.setText(text)
        self.find_axes_status.setText(text)

    def auto_calibrate(self, _checked=False, use_view: bool = True) -> str:
        """Place the current coordinate system's calibration markers automatically."""
        message, _ = calibrate_panel(self.fig, self._image, self.panel_idx,
                                     self._view_centre() if use_view else None)
        if self.plain:                    # a plot read for itself: unnamed axes named from their titles
            read = self.read_axis_titles(use_view=use_view, only_empty=True, quiet=True)
            if read:
                message += " " + read
        self._refresh_calibration()
        self.redraw()
        return message

    def auto_calibrate_all(self) -> None:
        """After suggestions arrive: every coordinate system that isn't calibrated yet."""
        current = self.panel_idx
        messages = []
        for i, panel in enumerate(self.fig.panels):
            if panel.x_cal.p1 or panel.x_cal.p2 or panel.y_cal.p1 or panel.y_cal.p2:
                continue                       # the user has started on it: leave it alone
            self.panel_idx = i
            messages.append(self.auto_calibrate(use_view=False))
        self.panel_idx = current
        self._refresh_panels()
        self._say_axes("\n".join(messages))

    def clear_axis_markers(self) -> None:
        """Remove every coordinate system's calibration markers and their values (one undo step)."""
        saved = [(p.x_cal.model_copy(), p.y_cal.model_copy()) for p in self.fig.panels]
        if not any(c.p1 or c.p2 for p in self.fig.panels for c in (p.x_cal, p.y_cal)):
            self._say_axes("No axis markers to clear.")
            return
        for p in self.fig.panels:
            p.x_cal = AxisCalibration(log=p.x_cal.log)
            p.y_cal = AxisCalibration(log=p.y_cal.log)
        self._undo.append(("calibrations", saved))
        self._say_axes(f"Axis markers cleared in {len(self.fig.panels)} coordinate system(s) "
                                 f"(Ctrl+Z puts them back).")
        self._refresh_calibration()
        self.redraw()

    # ---- axis titles ----------------------------------------------------------------------------------------------

    def _title_text(self, axis: str) -> str:
        """What an axis is called now: its name in the plot digitizer, else its printed title."""
        var = self._var(axis)
        if self.plain:
            return (var.column or "").strip()
        return "" if (var.label or "").strip() in ("", "x", "y") else var.label.strip()

    def _set_titles(self, titles: Dict[str, str], only_empty: bool = False) -> List[str]:
        """Axis titles into the current coordinate system: the plot digitizer's names, else the printed titles a
        column is offered from (one undo step). The axes named, as 'x', 'y'."""
        saved, named = [], []
        for axis in ("x", "y"):
            text = (titles.get(axis) or "").strip()
            if not text or (only_empty and self._title_text(axis)) or text == self._title_text(axis):
                continue
            var = self._var(axis)
            saved.append((self.panel_idx, axis, var.column, var.store, var.label))
            if self.plain:
                var.column, var.store = text, True
            else:
                var.label = text
            named.append(axis)
        if saved:
            self._undo.append(("names", saved))
            self._refresh_calibration()
            self.changed.emit()
        return named

    def read_axis_titles(self, use_view: bool = True, only_empty: bool = False, quiet: bool = False) -> str:
        """Read the current coordinate system's axis titles from the figure (digitizing/axis_titles.py) into its
        axes. The message (for `quiet`, only what was read, else also on the hint line)."""
        from parameter_extractor.digitizing.auto_axes import AutoAxisError
        from parameter_extractor.digitizing.axis_titles import available, find_titles
        try:
            frame = self._frame_of(self.panel_idx, use_view)
        except (AutoAxisError, ValueError, IndexError) as e:
            message = "" if quiet else f"No plot frame found to read titles beside: {e}"
        else:
            x_side, y_side, _ = panel_sides(self.panel.name)
            titles = find_titles(self.fig, frame, x_side, y_side)
            if self.panel.horizontal_bars:       # bars sideways: the values run along the bottom
                titles = {"x": titles["y"], "y": titles["x"]}
            named = self._set_titles(titles, only_empty)
            what = "name" if self.plain else "printed title"
            if named:
                message = "Axis titles read: " + ", ".join(f"{a} '{titles[a]}'" for a in named) + \
                          f" -- check the {what}s (Axes tab); Ctrl+Z puts the old ones back."
            elif quiet:
                message = ""
            elif titles["x"] or titles["y"]:
                message = "The axis titles read are the ones already there."
            else:
                message = ("No axis titles read beside the plot" + ("" if available() else
                           " (the y title needs the system's text recognition)") +
                           ": use 'Click the titles…', or type the names (Axes tab).")
        if message and not quiet:
            self._say_axes(message)
            self.mode_hint.setText(message)
        return message

    def _on_escape(self) -> bool:
        """Esc: drops a preview, or stops clicking axis titles."""
        if self.preview:
            return self.discard_preview()
        if self.canvas.mode.startswith("title_"):
            self._titles_both = False
            self.set_mode(getattr(self, "_titles_from", "pan") or "pan")
            return True
        return False

    def start_click_titles(self) -> None:
        """'Click the titles…': the x axis's title, then the y axis's."""
        self._titles_from = self.canvas.mode if not self.canvas.mode.startswith("title_") else "pan"
        self._titles_both = True
        self.set_mode("title_x")

    def pick_axis_title(self, axis: str, x: float, y: float) -> str:
        """The axis title clicked at (x, y), read into the axis (one undo step each)."""
        from parameter_extractor.digitizing.axis_titles import title_at
        text = title_at(self.fig, x, y, axis)
        if text:
            self._set_titles({axis: text})
            said = f"{axis.upper()} title: '{text}'."
        else:
            said = f"No words read there for the {axis} title -- click on the title's words, or type it (Axes tab)."
        if text and axis == "x" and getattr(self, "_titles_both", False):
            self.set_mode("title_y")
            self.mode_hint.setText(said + " " + OTHER_MODES["title_y"])
        elif text:
            self._titles_both = False
            self.set_mode(getattr(self, "_titles_from", "pan") or "pan")
            self.mode_hint.setText(said + " Ctrl+Z puts the old name back.")
        else:
            self.mode_hint.setText(said)
        self.redraw()
        return text

    def _frame_of(self, panel_idx: int, use_view: bool):
        return frame_of(self.fig, self._image, panel_idx, self._view_centre() if use_view else None)

    def auto_find_points(self, panels: Optional[List[int]] = None, use_view: bool = True,
                         make_series: bool = False) -> str:
        """Find bar tops / marker centres (and their error bars) in the frames of the given coordinate systems
        (default: the current one) and add them to the series there that have no points yet -- with `make_series`
        (the Find tab's buttons), kinds of marker no series describes go to the empty plainly named series, then to
        new ones. One undo step."""
        panels = [self.panel_idx] if panels is None else panels
        n_before = len(self.fig.series)
        labels = [s.label for s in self.fig.series]
        result = find_points(self.fig, self._image, panels, self._view_centre() if use_view else None,
                             error_bars=self.auto_errors_box.isChecked(), make_series=make_series)
        renamed = [s.label for s in self.fig.series[:n_before]] != labels
        if len(self.fig.series) > n_before or renamed:
            self._undo.append(("found series", (result.added, n_before, labels)))
            self.series_idx = max(self.series_idx, 0)
            self._refresh_series_list()
        elif result.added:
            self._undo.append(("points", result.added))
        made = len(self.fig.series) - n_before
        total = sum(len(idx) for _si, idx in result.added)
        if total:
            summary = (f"Found {total} point(s)" + (f", in {made} new series" if made else "")
                       + " -- check them; right-click removes one, Ctrl+Z removes them all.")
        else:
            summary = "No points added: " + (result.message.replace("\n", "; ") or "nothing found in this plot.")
        message = result.message + ("\nCheck every point and error bar -- right-click removes a point, Ctrl+Z "
                                    "removes all that were added." if result.added else "")
        self.points_status.setText(message)
        self.mode_hint.setText(summary)
        self.redraw()
        return message

    def _start_find_points(self) -> None:
        if self.series is None:
            self.add_series()
        self.canvas.set_mode("example")
        self.mode_hint.setText(f"Click one marker of '{self.series.label}' -- the markers that look the same "
                               f"are shown, to add to it.")

    def _like_points(self, x: float, y: float, skip: Optional[Tuple[float, float, float]] = None
                     ) -> Tuple[List[DigitizedPoint], str]:
        """The markers like the one at (x, y), not yet placed, as points, and a note. `skip`: (x, y, radius) of a
        place whose marker isn't one (a legend's symbol)."""
        from parameter_extractor.digitizing.auto_axes import find_boxes_inside
        from parameter_extractor.digitizing.auto_points import centre_marker, find_similar_points
        drawn = None
        if self._image.vectors:                   # a vector figure: the markers drawn exactly like it
            frame = next((f for f in self._frames() if f.contains(x, y)), None)
            area = (frame.left, frame.top, frame.right, frame.bottom) if frame else None
            drawn = vectors.similar_markers(self._image.vectors, x, y, area, self.canvas.scene_hit_radius(),
                                            rgb=self._image.rgb)
        existing = [(p.px, p.py) for s in self.fig.series for p in s.points]
        if drawn is not None:
            found = [(f.x, f.y, 1.0) for f in sorted(drawn, key=lambda f: (f.x, f.y))
                     if not any((f.x - ex) ** 2 + (f.y - ey) ** 2 < max(f.size / 2, 1.0) ** 2 for ex, ey in existing)]
        else:
            gray = self._gray()
            x, y = centre_marker(gray, x, y)
            frame = next((f for f in self._frames() if f.contains(x, y)), None)
            area = (frame.left, frame.top, frame.right, frame.bottom) if frame else self._image.region()
            legends = find_boxes_inside(gray, frame) if frame else []
            found = find_similar_points(gray, (x, y), area, existing=existing,
                                        threshold=self.similarity_spin.value(), exclude=legends)
        if skip is not None:
            found = [f for f in found if (f[0] - skip[0]) ** 2 + (f[1] - skip[1]) ** 2 > skip[2] ** 2]
        note = ("the markers drawn exactly like it, from the PDF's drawing" if drawn is not None else
                "check them: lower 'Similarity' to catch markers partly covered by lines")
        return [DigitizedPoint(px=px, py=py) for px, py, _ in found], note

    def find_points_like(self, x: float, y: float, skip: Optional[Tuple[float, float, float]] = None) -> int:
        """Add the markers like the one at (x, y) to the selected series at once; returns how many."""
        points, note = self._like_points(x, y, skip)
        added = self._add_found(self.series_idx, points)
        self.mode_hint.setText(f"Added {added} point(s) like the example to '{self.series.label}' ({note}). Ctrl+Z "
                               f"removes them all.")
        self.redraw()
        return added

    def _curve_xs(self, curve, panel) -> Tuple[Optional[List[float]], str]:
        """Pixel x positions to read a line at, as the Find tab says; (None, why) when they can't be had."""
        how = self.curve_how.currentData()
        if how == "even":
            return vectors.evenly(curve.pts, self.curve_count.value()), ""
        if how == "values":
            try:
                values = [float(v) for v in re.split(r"[,;\s]+", self.curve_values.text().strip()) if v]
            except ValueError:
                return None, "The x values aren't all numbers."
            if not values:
                return None, "Type the x values to read the line at (Find tab)."
            want = values
        else:
            other = self.curve_series.currentData()
            if other is None or other >= len(self.fig.series) or not self.fig.series[other].points:
                return None, "Choose a series with points (Find tab) to read the line at its x values."
            o = self.fig.series[other]
            o_panel = self.fig.panels[min(o.panel, len(self.fig.panels) - 1)]
            if o_panel is panel:
                return [p.px for p in o.points], ""
            want = [xy[0] for p in o.points for xy in [try_pixel_to_data(o_panel, p.px, p.py)] if xy and xy[0] is not None]
        xs = [px for v in want for px in [_px_for_x(panel, curve, v)] if px is not None]
        if not xs:
            return None, ("Calibrate the x axis first." if try_pixel_to_data(panel, 0, 0) is None
                          else "None of those x values is within the line's extent.")
        return xs, ""

    def _curve_points(self, x: float, y: float, series: DigitizedSeries) -> Tuple[List[DigitizedPoint], str]:
        """Points along the line at (x, y), as the Find tab says, and a note."""
        panel = self.fig.panels[min(series.panel, len(self.fig.panels) - 1)]
        frame = next((f for f in self._frames() if f.contains(x, y)), None)
        box = (frame.left, frame.top, frame.right, frame.bottom) if frame else self._image.region()
        reach = self.canvas.scene_hit_radius()
        curve = vectors.curve_at(self._image.vectors, x, y, reach, box) if self._image.vectors else None
        if curve is None:
            curve = vectors.trace_image(self._rgb(), box, x, y)
        if curve is None:
            return [], "No line under the click -- click right on it (zoom in for a thin one)."
        self._traced = curve
        if self.curve_how.currentData() == "vertices":
            pts = vectors.vertices(curve, y)
        else:
            xs, why = self._curve_xs(curve, panel)
            if xs is None:
                return [], why
            pts = vectors.sample_at(curve, xs, near_y=y)
        l, t, r, b = box
        out: List[DigitizedPoint] = []
        for px, py in pts:
            if not (l - 1 <= px <= r + 1 and t - 1 <= py <= b + 1):
                continue
            px, py = snap(panel, px, py)
            if any(abs(p.px - px) < 0.5 and abs(p.py - py) < 0.5 for p in list(series.points) + out):
                continue
            out.append(DigitizedPoint(px=px, py=py))
        source = "from the PDF's drawing" if curve.source == "drawing" else "followed through the image by its colour"
        return out, source

    def trace_curve(self, x: float, y: float) -> int:
        """Points along the line clicked at (x, y) added to the selected series at once (one undo step); how many."""
        if self.series is None:
            self.add_series()
        points, note = self._curve_points(x, y, self.series)
        added = self._add_found(self.series_idx, points)
        self.mode_hint.setText(f"Added {added} point(s) along the line ({note}) to '{self.series.label}'. Ctrl+Z "
                               f"removes them all." if added else note)
        self.redraw()
        return added

    def _refresh_points_table(self) -> None:
        from parameter_extractor.digitizing.calibration import colour_value, ternary_values
        s = self.series
        pts = s.points if s else []
        panel = self.fig.panels[s.panel] if s and s.panel < len(self.fig.panels) else self.panel
        heads = ["A", "B", "C"] if panel.ternary else ["x", "y"]
        colour = panel.z_cal.complete()
        areas = any(p.area for p in pts)
        heads += (["colour value"] if colour else []) + (["area (%)"] if areas else [])
        self.points_table.setColumnCount(len(heads))
        self.points_table.setHorizontalHeaderLabels(heads)
        self.points_table.setRowCount(len(pts))
        total = sum(p.area for p in pts if p.area) or 0.0
        for i, p in enumerate(pts):
            cells = []
            if panel.ternary:
                abc = ternary_values(panel, p.px, p.py)
                cells = [f"{v:.4g}" for v in abc] if abc else ["—"] * 3
            else:
                xy = read_values(panel, p.px, p.py)
                xtext = "category" if xy and xy[0] is None else f"{xy[0]:.4g}" if xy else "—"
                ytext = f"{xy[1]:.4g}" if xy else "—"
                sideways = panel.horizontal_bars
                y_ends = ((p.err_right_px, p.err_left_px) if sideways else (p.err_hi_py, p.err_lo_py))
                if xy and any(e is not None for e in y_ends):                 # the error bar, as read
                    ends = [(read_values(panel, e, p.py) if sideways else read_values(panel, p.px, e))
                            if e is not None else None for e in y_ends]
                    plus = f"+{abs(ends[0][1] - xy[1]):.3g}" if ends[0] else ""
                    minus = f"−{abs(xy[1] - ends[1][1]):.3g}" if ends[1] else ""
                    ytext += f" ({'/'.join(t for t in (plus, minus) if t)})"
                if xy and p.box:                          # a box plot: whiskers and quartiles, as read
                    vals = [read_values(panel, p.px, e) if e is not None else None for e in p.box]
                    ytext += " [" + ", ".join("—" if v is None else f"{v[1]:.3g}" for v in reversed(vals)) + "]"
                if xy and xy[0] is not None and not sideways and (p.err_left_px is not None
                                                                  or p.err_right_px is not None):
                    ends = [read_values(panel, e, p.py) if e is not None else None
                            for e in (p.err_right_px, p.err_left_px)]
                    plus = f"+{ends[0][0] - xy[0]:.3g}" if ends[0] else ""
                    minus = f"−{xy[0] - ends[1][0]:.3g}" if ends[1] else ""
                    xtext += f" ({'/'.join(t for t in (plus, minus) if t)})"
                cells = [xtext, ytext]
            if colour:
                z = colour_value(panel.z_cal, p.rgb)
                cells.append(f"{z:.4g}" if z is not None else "not on the scale")
            if areas:
                cells.append(f"{100 * p.area / total:.3g}" if p.area and total else "—")
            for c, text in enumerate(cells):
                self.points_table.setItem(i, c, QTableWidgetItem(text))

    # ---- suggestions -------------------------------------------------------------

    def _untouched(self) -> bool:
        return not any(s.points for s in self.fig.series) and len(self.fig.series) <= 1

    def offer_plan(self, plan: FigurePlan) -> None:
        """Model suggestions arrived. Applied straight away if the user hasn't
        started on series yet; otherwise offered via the Apply button so their
        work isn't overwritten."""
        self.fig.plan = plan
        notes = []
        if not plan.is_data_plot:
            notes.append("The model doesn't think this is a numeric data plot -- you may want to skip it.")
        if plan.duplicates_tabulated_data:
            notes.append(f"Possibly the same data as a table: {plan.duplicate_note or ''}")
        if getattr(plan, "rows_by_x", False):
            notes.append("Each x value is one experiment and the series are its measured quantities: one row per x "
                         "value, each series in its own column ('One row per x value', Axes tab).")
        if plan.data_source:
            notes.append(f"This figure reproduces another publication's data: {plan.data_source}")
            if not self.fig.data_source:
                self.fig.data_source = plan.data_source
                self.source_edit.setText(plan.data_source)
        if plan.notes:
            notes.append(plan.notes)
        if self._untouched():
            self.apply_plan(plan)
            notes.insert(0, "Suggestions applied (axes columns, series, conditions) -- check and edit as needed.")
            notes += [f"Concentration: {n}" for n in self.fig.plan_notes]
            fits = fit_lines(plan)
            if fits:
                notes.insert(1, fits_note(fits))
        else:
            self._pending_plan = plan
            self.apply_plan_btn.setVisible(True)
            notes.insert(0, "Suggestions are ready. 'Apply suggestions' fills in axes columns, series names and "
                            "conditions (your calibration and points are kept).")
        self.suggestion_label.setText("\n\n".join(notes))

    def show_plan_error(self, message: str) -> None:
        self.suggestion_label.setText(f"Couldn't get suggestions ({message}). Fill in the axes columns "
                                      f"and series yourself.")

    def _apply_pending_plan(self) -> None:
        if self._pending_plan:
            self.apply_plan(self._pending_plan)
            self.apply_plan_btn.setVisible(False)

    def apply_plan(self, plan: FigurePlan) -> None:
        if not apply_plan_to(self.fig, plan):
            return
        self.rows_by_x_box.setChecked(bool(self.fig.rows_by_x))
        self.panel_idx = 0
        self.series_idx = 0 if self.fig.series else -1
        self._undo.clear()
        self._refresh_panels()
        self._refresh_series_list()
        read = []
        if self.auto_axes_box.isChecked():
            self.auto_calibrate_all()
            if any(p.x_cal.p1 or p.y_cal.p1 for p in self.fig.panels):
                read.append("the axes calibrated")
        if self.auto_points_box.isChecked():
            before = sum(len(s.points) for s in self.fig.series)
            self.auto_find_points(list(range(len(self.fig.panels))), use_view=False)
            found = sum(len(s.points) for s in self.fig.series) - before
            if found:
                read.append(f"{found} point(s) found")
        if read:                        # read without the user: say so, and that it needs checking
            self.mode_hint.setText(f"Read automatically: {' and '.join(read)}. Check them against the figure "
                                   f"before moving on -- automatic reading can misplace an axis marker or a point "
                                   f"(Ctrl+Z undoes it).")
        self.redraw()
