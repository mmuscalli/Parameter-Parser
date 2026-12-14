"""How a run is getting on (the user, 2026-12-13: "if it's taking more than a few minutes on a given stage, it's tough to
tell whether it got stuck or is still progressing").

- `ProgressBar`: the app's progress bar, a slim rounded track filled in the accent colour. While a job is under way a
  soft sheen moves along it, or with no known total a segment slides back and forth. It has QProgressBar's methods
  (setRange, setValue, ...), so every window uses it in place of one.
- `StepStrip`: a paper's steps as small nodes in the data pack Map's colours (structure_canvas.step_nodes), grouped
  in the order they run. Read → row plan and paper details → the extraction steps (in parallel) → the dataset, with
  arrows between the groups. The step under way is lit and pulses. A done step gets a tick, and a step a server left
  out gets a cross.
- `RunMirror`: the same steps, smaller, in another window (the figure review: The user, 2026-12-13, the digitizer covers
  the main window), with a "Figure suggestions" chip placed where they are expected: a model server answers its
  requests in turn, so suggestions asked while steps wait for it come after those steps.
- `Activity`: what each request is doing, from the requests themselves (RunContext.activity, about once a second
  per step): waiting for the model server, reading the paper, thinking, writing (~N tokens). With a clock, so a
  long step shows it is still moving.
Drawing only: the animation timers run only while a widget is shown and a job is under way.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QLabel, QSizePolicy, QToolTip, QVBoxLayout, QWidget

from parameter_extractor.gui import themes

FRAME_MS = 40            # animation frame (25 a second): cheap -- one small widget repainted


def _accent(w: QWidget) -> QColor:
    return w.palette().color(QPalette.ColorRole.Highlight)


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(int(a.red() * (1 - t) + b.red() * t), int(a.green() * (1 - t) + b.green() * t),
                  int(a.blue() * (1 - t) + b.blue() * t))


def _vivid(color: QColor, dark: bool) -> QColor:
    """A colour that stands out on the window: lighter on a dark one, darker on a light one, as far as it needs."""
    c = QColor(color)
    if dark:
        while c.lightness() < 150 and c.lightness() > 0:
            c = c.lighter(125)
        return c if c.lightness() else QColor(220, 220, 220)
    while c.lightness() > 120:
        c = c.darker(115)
    return c


def clock(seconds: float) -> str:
    seconds = int(max(0, seconds))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class _Animated(QWidget):
    """A widget with a frame timer that runs only while it's shown and `_animating()` says so."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._frame)
        self._t0 = time.monotonic()

    def _animating(self) -> bool:
        return False

    def _frame(self) -> None:
        if not self.isVisible() or not self._animating():
            self._timer.stop()
        self.update()

    def _kick(self) -> None:
        if self.isVisible() and self._animating() and not self._timer.isActive():
            self._timer.start()
        elif not self._animating():
            self._timer.stop()
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._kick()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _phase(self, period: float) -> float:
        """0..1, repeating every `period` seconds."""
        return ((time.monotonic() - self._t0) / period) % 1.0


class ProgressBar(_Animated):
    """QProgressBar's API, drawn the app's way. `setActive(True / False)` says whether a job is under way (the sheen);
    by default it is while the bar isn't full."""

    HEIGHT = 8
    valueChanged = Signal(int)

    def __init__(self, parent=None, minimum: int = 0, maximum: int = 100, value: int = 0, textVisible: bool = False,
                 visible: bool = True):
        super().__init__(parent)
        self._min, self._max, self._value = minimum, maximum, value
        self._active: Optional[bool] = None
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(80)
        if not visible:
            self.setVisible(False)

    # ---- QProgressBar's methods ----
    def setRange(self, minimum: int, maximum: int) -> None:
        self._min, self._max = int(minimum), int(maximum)
        self._value = max(self._min, min(self._value, self._max)) if self._max > self._min else self._min
        self._kick()

    def setMinimum(self, minimum: int) -> None:
        self.setRange(minimum, max(minimum, self._max))

    def setMaximum(self, maximum: int) -> None:
        self.setRange(min(self._min, maximum), maximum)

    def minimum(self) -> int:
        return self._min

    def maximum(self) -> int:
        return self._max

    def setValue(self, value: int) -> None:
        before = self._value
        self._value = max(self._min, min(int(value), self._max)) if self._max > self._min else self._min
        if self._value != before:
            self.valueChanged.emit(self._value)
        self._kick()

    def value(self) -> int:
        return self._value

    def reset(self) -> None:
        self.setValue(self._min)

    def setTextVisible(self, _on: bool) -> None:
        pass

    # ---- ours ----
    def setActive(self, active: Optional[bool]) -> None:
        """True: a job is under way (the sheen moves); False: still; None: under way while not full."""
        self._active = active
        self._kick()

    def indeterminate(self) -> bool:
        return self._max <= self._min

    def fraction(self) -> float:
        return 0.0 if self.indeterminate() else (self._value - self._min) / (self._max - self._min)

    def _animating(self) -> bool:
        if self._active is not None:
            return self._active
        return self.indeterminate() or self._value < self._max

    def sizeHint(self) -> QSize:
        return QSize(200, self.HEIGHT + 4)

    def minimumSizeHint(self) -> QSize:
        return QSize(80, self.HEIGHT + 4)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = self.palette()
        window, text, accent = (pal.color(QPalette.ColorRole.Window), pal.color(QPalette.ColorRole.Text),
                                _accent(self))
        h = self.HEIGHT
        track = QRectF(0.5, (self.height() - h) / 2, self.width() - 1, h)
        radius = h / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_mix(window, text, 0.12))
        p.drawRoundedRect(track, radius, radius)
        clip = QPainterPath()
        clip.addRoundedRect(track, radius, radius)
        p.setClipPath(clip)
        moving = self._animating()
        if self.indeterminate():
            if moving:                    # no total: a segment slides back and forth
                t = self._phase(1.6)
                t = 2 * t if t < 0.5 else 2 - 2 * t
                t = t * t * (3 - 2 * t)
                seg = track.width() * 0.28
                x = track.left() + (track.width() - seg) * t
                grad = QLinearGradient(x, 0, x + seg, 0)
                faded = QColor(accent)
                faded.setAlpha(0)
                grad.setColorAt(0, faded)
                grad.setColorAt(0.5, accent)
                grad.setColorAt(1, faded)
                p.setBrush(grad)
                p.drawRect(QRectF(x, track.top(), seg, h))
            return
        done = QRectF(track.left(), track.top(), track.width() * self.fraction(), h)
        if done.width() > 0:
            grad = QLinearGradient(done.left(), 0, done.right(), 0)
            grad.setColorAt(0, _mix(accent, window, 0.25))
            grad.setColorAt(1, accent)
            p.setBrush(grad)
            p.drawRoundedRect(done, radius, radius)
        if moving:                        # under way: a soft light travels along the bar
            t = self._phase(2.2)
            width = max(60.0, track.width() * 0.18)
            x = track.left() - width + (track.width() + width) * t
            light = QColor(255, 255, 255, 90 if window.lightness() < 128 else 120)
            clear = QColor(255, 255, 255, 0)
            grad = QLinearGradient(x, 0, x + width, 0)
            grad.setColorAt(0, clear)
            grad.setColorAt(0.5, light)
            grad.setColorAt(1, clear)
            p.setBrush(grad)
            p.drawRect(QRectF(x, track.top(), width, h))


# ---- a paper's steps ---------------------------------------------------------------------------------------------------

PENDING, RUNNING, DONE, LEFT_OUT = "pending", "running", "done", "left_out"
WORKING = ("queued", "reading", "thinking", "writing", RUNNING)     # states of a step under way
SEQUENTIAL = ("parse", "structure_planner", "assemble", "triage")   # their step event is their start
SUGGESTIONS = "figure_planner"      # the figure suggestions' requests (stages/figure_planner.py)
SHORT = {"parse": "Read the paper", "structure_planner": "Row plan", "metadata": "Paper details",
         "assemble": "Build the dataset", "triage": "Screening"}


@dataclass
class Node:
    name: str
    label: str
    color: QColor
    state: str = PENDING
    tokens: int = 0
    since: float = 0.0                  # when it started (monotonic); 0: not yet
    ended: float = 0.0
    note: str = ""                      # the step's last message (a left-out step: why)
    marker: str = "dot"                 # "diamond": not a step of the pack (the figure suggestions)


@dataclass
class _Placed:
    node: Node
    rect: QRectF


class StepStrip(_Animated):
    """The paper's steps as small nodes, wrapped to the width. `set_groups([[Node, ...], ...])`; `update_step(...)`."""

    CHIP_H = 24
    GAP = 6
    ARROW_W = 22
    MAX_LABEL = 150

    def __init__(self, parent=None, compact: bool = False):
        super().__init__(parent)
        self.groups: List[List[Node]] = []
        self._placed: List[_Placed] = []
        self._arrows: List[QPointF] = []
        self._panels: List[QRectF] = []
        self.describer = describe           # a chip's tool tip
        if compact:                         # another window's copy: smaller chips, the same colours
            self.CHIP_H, self.GAP, self.ARROW_W, self.MAX_LABEL = 20, 4, 18, 120
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._font = QFont(self.font())
        self._font.setPointSizeF(max(8.5 if compact else 9.0, self.font().pointSizeF() * (0.82 if compact else 0.9)))
        self._bold = QFont(self._font)
        self._bold.setBold(True)

    # ---- content ----
    def set_groups(self, groups: List[List[Node]]) -> None:
        self.groups = [g for g in groups if g]
        self._fit()
        self._kick()

    def _fit(self) -> None:
        """Its height: what its chips need at its width (they wrap)."""
        need = self.heightForWidth(self.width() if self.width() > 100 else 900)
        if need != self.height() or self.minimumHeight() != need:
            self.setFixedHeight(need)

    def nodes(self) -> List[Node]:
        return [n for g in self.groups for n in g]

    def node(self, name: str) -> Optional[Node]:
        return next((n for n in self.nodes() if n.name == name), None)

    def _animating(self) -> bool:
        return any(n.state in WORKING for n in self.nodes())

    def changed(self) -> None:
        self._kick()

    # ---- layout ----
    def _chip_width(self, node: Node) -> float:
        fm = QFontMetricsF(self._bold)
        return min(fm.horizontalAdvance(node.label), self.MAX_LABEL) + self.CHIP_H + 10

    def _layout(self, width: float) -> tuple:
        """(placed chips, arrows, panels, height) at `width` -- pure: Qt asks heightForWidth at trial widths, and
        the chips' places for drawing and hovering must stay those at the strip's own width (2026-12-13: hovering
        the steps after a wrap at a trial width showed nothing)."""
        placed, arrows, panels = [], [], []
        x, y, row_h = 0.0, 2.0, self.CHIP_H
        for gi, group in enumerate(self.groups):
            if gi:
                if x + self.ARROW_W + self._chip_width(group[0]) > width and x > 0:
                    x, y = 0.0, y + row_h + self.GAP + 4
                arrows.append(QPointF(x + self.ARROW_W / 2, y + self.CHIP_H / 2))
                x += self.ARROW_W
            start = (x, y)
            for node in group:
                w = self._chip_width(node)
                if x + w > width and x > 0:
                    if len(group) > 1:
                        panels.append(QRectF(start[0] - 3, start[1] - 3, x - start[0] + 6 - self.GAP,
                                             self.CHIP_H + 6))
                    x, y = 0.0, y + row_h + self.GAP + 4
                    start = (x, y)
                placed.append(_Placed(node, QRectF(x, y, w, self.CHIP_H)))
                x += w + self.GAP
            if len(group) > 1:            # steps that run together: a faint panel behind them
                panels.append(QRectF(start[0] - 3, start[1] - 3, x - start[0] + 6 - self.GAP, self.CHIP_H + 6))
            x -= self.GAP
        return placed, arrows, panels, (y + self.CHIP_H + 4 if self.groups else 0)

    def _place(self) -> None:
        """The chips' places at the strip's own width (drawing, hovering)."""
        self._placed, self._arrows, self._panels, _h = self._layout(self.width())

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return int(self._layout(max(width, 100))[3])

    def sizeHint(self) -> QSize:
        return QSize(600, self.heightForWidth(self.width() or 600))

    def minimumSizeHint(self) -> QSize:
        return QSize(100, self.heightForWidth(self.width() or 600))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    # ---- drawing ----
    def paintEvent(self, _event) -> None:
        self._place()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = self.palette()
        window, text = pal.color(QPalette.ColorRole.Window), pal.color(QPalette.ColorRole.Text)
        muted = themes.MARKS["muted"]
        dark = window.lightness() < 128
        for panel in self._panels:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_mix(window, text, 0.05))
            p.drawRoundedRect(panel, 8, 8)
        p.setPen(QPen(muted, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        for a in self._arrows:            # a chevron arrow to the next group
            p.drawLine(QPointF(a.x() - 6, a.y()), QPointF(a.x() + 5, a.y()))
            p.drawLine(QPointF(a.x() + 1, a.y() - 4), QPointF(a.x() + 5, a.y()))
            p.drawLine(QPointF(a.x() + 1, a.y() + 4), QPointF(a.x() + 5, a.y()))
        pulse = 0.5 - 0.5 * math.cos(2 * math.pi * self._phase(1.4))
        for placed in self._placed:
            self._chip(p, placed.node, placed.rect, window, text, muted, dark, pulse)

    def _chip(self, p: QPainter, node: Node, r: QRectF, window: QColor, text: QColor, muted: QColor, dark: bool,
              pulse: float) -> None:
        col = QColor(node.color)
        state = node.state
        working = state in WORKING and state != "queued"
        tag = node.marker == "diamond"    # not one of the pack's steps (the figure suggestions): a tag, not a pill
        radius = 5.0 if tag else r.height() / 2
        if tag and state not in (DONE, LEFT_OUT) and not working:   # a faint tint: easy to find while it waits
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_mix(window, col, 0.16 if dark else 0.10))
            p.drawRoundedRect(r, radius, radius)
        if state == "queued":             # waiting its turn at the server: outlined in its colour, still
            p.setPen(QPen(_mix(col, window, 0.2), 1.4 if tag else 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
        elif working:                     # under way: filled in its colour, a thick bright outline, a breathing glow
            vivid = _vivid(col, dark)        # a dark Map colour on a dark window (navy) still stands out
            glow = QColor(vivid)
            glow.setAlpha(int(70 + 100 * pulse))
            p.setPen(QPen(glow, 6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(-2, -2, 2, 2), radius + 2, radius + 2)
            p.setPen(QPen(vivid, 2.2))
            p.setBrush(_mix(window, col, 0.45 if dark else 0.26))
        elif state == DONE:               # finished: quieter, so the step under way stands out
            p.setPen(QPen(_mix(col, window, 0.55), 1.0))
            p.setBrush(_mix(window, col, 0.07 if dark else 0.04))
        elif state == LEFT_OUT:
            p.setPen(QPen(themes.MARKS["error"], 1.2, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
        elif tag:                         # the suggestions, not asked yet: their colour, dashed
            p.setPen(QPen(_mix(col, window, 0.3), 1.2, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
        else:                             # to come
            p.setPen(QPen(_mix(muted, window, 0.45), 1.0, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, radius, radius)
        # the colour dot (the Map's colour): a tick when done, a cross when left out
        half = r.height() / 2
        c = QPointF(r.left() + half + 1, r.center().y())
        p.setPen(Qt.PenStyle.NoPen)
        dot = col if state != PENDING or tag else _mix(col, window, 0.55)
        p.setBrush(dot if state != LEFT_OUT else themes.MARKS["error"])
        size = 6 if r.height() >= 24 else 5.2
        if node.marker == "diamond":          # not one of the pack's steps
            d = size + 1
            p.drawPolygon([QPointF(c.x(), c.y() - d), QPointF(c.x() + d, c.y()), QPointF(c.x(), c.y() + d),
                           QPointF(c.x() - d, c.y())])
        else:
            p.drawEllipse(c, size, size)
        mark = QColor(window) if dot.lightness() > 140 and not dark else QColor(255, 255, 255)
        if dot.lightness() > 170:
            mark = QColor(30, 30, 30)
        pen = QPen(mark, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        if state == DONE:
            p.setPen(pen)
            p.drawPolyline([QPointF(c.x() - 3, c.y()), QPointF(c.x() - 0.8, c.y() + 2.4), QPointF(c.x() + 3.2,
                                                                                               c.y() - 2.4)])
        elif state == LEFT_OUT:
            p.setPen(QPen(QColor(255, 255, 255), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(c.x() - 2.4, c.y() - 2.4), QPointF(c.x() + 2.4, c.y() + 2.4))
            p.drawLine(QPointF(c.x() + 2.4, c.y() - 2.4), QPointF(c.x() - 2.4, c.y() + 2.4))
        elif state == "queued":           # three dots: waiting
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(mark)
            for dx in (-3, 0, 3):
                p.drawEllipse(QPointF(c.x() + dx, c.y()), 0.9, 0.9)
        elif working:                     # a small ring that turns
            p.setPen(QPen(mark, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            start = int(-self._phase(1.0) * 360 * 16)
            p.drawArc(QRectF(c.x() - 3, c.y() - 3, 6, 6), start, 260 * 16)
        font = self._bold if working else self._font
        p.setFont(font)
        p.setPen(text if state != PENDING or tag else muted)
        fm = QFontMetricsF(font)
        left = 2 * half + 0
        label = fm.elidedText(node.label, Qt.TextElideMode.ElideRight, r.width() - left - 6)
        p.drawText(QRectF(r.left() + left, r.top(), r.width() - left - 4, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)

    # ---- hovering: what the step is doing ----
    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        self._place()
        for placed in self._placed:
            if placed.rect.contains(pos):
                QToolTip.showText(event.globalPosition().toPoint(), self.describer(placed.node), self)
                return
        QToolTip.hideText()


def describe(node: Node) -> str:
    """A step's state in words (the strip's tool tip)."""
    from parameter_extractor.run_context import ACTIVITY_WORDS
    now = time.monotonic()
    if node.state == PENDING:
        return f"{node.label}: to come"
    if node.state == DONE:
        took = f" in {clock(node.ended - node.since)}" if node.since and node.ended else ""
        return f"{node.label}: done{took}"
    if node.state == LEFT_OUT:
        return f"{node.label}: left out" + (f" -- {node.note}" if node.note else "")
    words = ACTIVITY_WORDS.get(node.state, "under way")
    count = f", ~{node.tokens:,} tokens" if node.tokens and node.state in ("thinking", "writing") else ""
    return f"{node.label}: {words}{count} · {clock(now - node.since) if node.since else ''}".rstrip(" ·")


# ---- the whole display -----------------------------------------------------------------------------------------------

class RunProgress(QWidget):
    """The main window's run display: the step strip and a live line under it. Fed with run_context.ProgressEvents
    (`event(e)`); `start(pack)` before a paper, `finish(ok)` after. The bar is the window's own (`bar`)."""

    def __init__(self, bar: ProgressBar, parent=None):
        super().__init__(parent)
        self.bar = bar
        self.strip = StepStrip(self)
        self.line = QLabel(wordWrap=True)
        self.line.setTextFormat(Qt.TextFormat.RichText)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(self.strip)
        lay.addWidget(self.line)
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._refresh)
        self.started = 0.0
        self.step_text = ""
        self.last_event = 0.0
        self.extra: Dict[str, Node] = {}          # requests outside the strip (repairs, figure suggestions)
        self.suggest: Optional[Node] = None       # the figure suggestions (shown in mirrors, RunMirror)
        self.asked = self.arrived = 0
        self._asked_at: List[float] = []          # when each figure's suggestions were asked (in turn)
        self._mirrors: List["RunMirror"] = []
        self.setVisible(False)

    # ---- a run ----
    def start(self, pack=None) -> None:
        from parameter_extractor.gui.structure_canvas import step_nodes
        try:
            mapped = step_nodes(pack, self.palette()) if pack is not None else []
        except Exception:                           # a pack the Map can't draw: the strip without its colours
            mapped = []
        self._mapped = {name: (label, color) for name, label, color in mapped}
        neutral = QColor(self.palette().color(QPalette.ColorRole.Text))
        first = [n for n in ("structure_planner", "metadata")]
        later = [n for n, _l, _c in mapped if n not in first]
        self._neutral = neutral
        self.strip.set_groups([[self._node("parse")], [self._node(n) for n in first],
                               [self._node(n) for n in later], [self._node("assemble")]])
        self.extra = {}
        # the text's colour: no step of a pack has it (the Map's are hues), with its own shape (a tag) and marker
        self.suggest = Node(SUGGESTIONS, "Figure suggestions", QColor(self.palette().color(QPalette.ColorRole.Text)),
                            marker="diamond")
        self.extra[SUGGESTIONS] = self.suggest
        self.asked = self.arrived = 0
        self._asked_at = []
        self._mirrors = []                        # an earlier paper's figure review: no longer followed
        self.started = self.last_event = time.monotonic()
        self.step_text = "Starting…"
        self.bar.setActive(True)
        self.setVisible(True)
        self._tick.start()
        self._refresh()

    def _node(self, name: str) -> Node:
        label, color = self._mapped.get(name, ("", None))
        if name in SHORT:
            label = SHORT[name]
        else:
            try:
                from parameter_extractor.pipeline import stage_label
                label = stage_label(name)
            except Exception:
                label = label or name
        return Node(name, label, QColor(color) if color is not None else QColor(self._neutral))

    def finish(self, ok: bool) -> None:
        """The run ended: every step done (ok), or left as it stood."""
        now = time.monotonic()
        if ok:
            for n in self.strip.nodes():
                if n.state != LEFT_OUT:
                    if not n.since:
                        n.since = now
                    n.state, n.ended = DONE, n.ended or now
        else:
            for n in self.strip.nodes():
                if n.state in WORKING:
                    n.state = PENDING
        self.step_text = ""
        self._tick.stop()
        self.bar.setActive(False)
        self.strip.changed()
        self.line.setText(f"Took {clock(now - self.started)}." if ok and self.started else "")
        self._sync()

    def stop(self) -> None:
        """Hidden (another kind of run: a queue, a search)."""
        self._tick.stop()
        self.setVisible(False)

    # ---- events ----
    def event_in(self, e) -> None:
        now = time.monotonic()
        self.last_event = now
        kind = getattr(e, "kind", "step")
        if kind == "activity":
            node = self.strip.node(e.stage)
            if node is None:
                node = self.extra.setdefault(e.stage, self._node(e.stage))
            if node.state in (DONE, LEFT_OUT) and e.stage not in self.extra:
                return                         # the strip's steps end with their step event
            if e.state == "done":
                if e.stage in self.extra:      # a request outside the strip has ended
                    node.state, node.ended = DONE, now
                    if node is self.suggest:
                        self._suggest_state(now)
                    self._refresh()
                return
            if not node.since:
                node.since = now
            node.state, node.tokens = e.state, e.tokens if e.state in ("thinking", "writing") else 0
            self.strip.changed()
            self._refresh()
            return
        if e.total_steps:
            self.bar.setRange(0, e.total_steps)
            self.bar.setValue(max(0, e.step - 1))
            self.step_text = f"Step {e.step} of {e.total_steps}"
        if kind == "stages":
            self._end("structure_planner", now)
            names = [n for n in e.stages if n not in ("metadata", "structure_planner")]
            order = list(self._mapped)
            names.sort(key=lambda n: order.index(n) if n in order else len(order))
            groups = self.strip.groups
            if len(groups) >= 4:
                kept = {n.name: n for n in groups[2]}
                groups[2] = [kept.get(n) or self._node(n) for n in names]
            for n in groups[2] if len(groups) >= 4 else []:
                if n.state == PENDING:
                    n.state, n.since = RUNNING, now
            meta = self.strip.node("metadata")
            if meta is not None and "metadata" in e.stages and meta.state == PENDING:
                meta.state, meta.since = RUNNING, meta.since or now
            self.strip.set_groups(groups)
        elif kind == "step":
            if e.stage in SEQUENTIAL:          # a sequential step starts: the ones before it are done
                for n in self.strip.nodes():
                    if n.name == e.stage:
                        break
                    if n.state in WORKING or (n.state == PENDING and e.stage == "assemble"):
                        self._end(n.name, now)
                node = self.strip.node(e.stage)
                if node is not None:
                    node.state, node.since = RUNNING, node.since or now
                if e.stage == "structure_planner":     # the paper's details are asked alongside the row plan
                    meta = self.strip.node("metadata")
                    if meta is not None and meta.state == PENDING:
                        meta.state, meta.since = RUNNING, now
            else:                              # a parallel step's event: it has ended
                self._end(e.stage, now, left_out=e.state == "left_out", note=e.message)
            self.strip.changed()
        self._refresh()

    def _end(self, name: str, now: float, left_out: bool = False, note: str = "") -> None:
        node = self.strip.node(name) or self.extra.get(name)
        if node is None:
            return
        node.state = LEFT_OUT if left_out else DONE
        node.since, node.ended, node.note = node.since or now, now, note

    # ---- the figure suggestions (the figure review asks them; RunMirror shows them) ----
    def suggestions(self, asked: int, arrived: int) -> None:
        """How many figures' suggestions were asked and have arrived (FigureReviewDialog.suggestions_changed)."""
        now = time.monotonic()
        self._asked_at += [now] * max(0, asked - len(self._asked_at))
        self.asked, self.arrived = asked, arrived
        self._suggest_state(now)
        self._refresh()

    def _suggest_state(self, now: float) -> None:
        n = self.suggest
        if n is None:
            return
        if not self.asked:
            n.state = PENDING
        elif self.arrived >= self.asked:
            n.state, n.ended = DONE, n.ended or now
        else:                                  # the oldest one still to come: its wait (requests go in turn)
            n.since = self._asked_at[min(self.arrived, len(self._asked_at) - 1)] if self._asked_at else now
            if n.state in (PENDING, DONE):     # its request's own activity says more when it comes
                n.state, n.ended = "queued", 0.0

    def ahead_of_suggestions(self) -> List[Node]:
        """The steps a model server answers before the figure suggestions: those under way at it, and those waiting
        that were asked first (its requests wait in turn: local_models._gate)."""
        s = self.suggest
        if s is None or s.state not in WORKING:
            return []
        out = []
        for n in self.strip.nodes():
            if n.state == "queued":            # waiting too: first if it was asked first
                if s.state == "queued" and n.since and n.since <= s.since:
                    out.append(n)
            elif n.state in WORKING:           # being answered now
                out.append(n)
        return out

    def timeline(self) -> List[List[Node]]:
        """The strip's groups with the figure suggestions placed where they are expected: among the extraction steps
        (they run alongside them), after the steps a model server answers first; before the row plan's answer,
        at the start of the steps; not asked yet, at their end."""
        groups = [list(g) for g in self.strip.groups]
        s = self.suggest
        if s is None or len(groups) < 4:
            return groups
        mid = groups[2]
        if s.state == PENDING:
            groups[2] = mid + [s]
            return groups
        ahead = set(id(n) for n in self.ahead_of_suggestions())
        first = [n for n in mid if n.state in (DONE, LEFT_OUT) or id(n) in ahead]
        groups[2] = first + [s] + [n for n in mid if n not in first]
        return groups

    def describe_node(self, node: Node) -> str:
        if node is not self.suggest:
            return describe(node)
        if not self.asked:
            return "Figure suggestions: asked for each figure you choose to digitize"
        got = f"{self.arrived} of {self.asked} arrived"
        if node.state == DONE:
            return f"Figure suggestions: {got}"
        ahead = [n.label for n in self.ahead_of_suggestions()]
        if node.state == "queued" and ahead:
            return f"Figure suggestions: {got} · the model server answers {', '.join(ahead)} first"
        return describe(node).replace("Figure suggestions:", f"Figure suggestions ({got}):", 1)

    def mirror(self, parent=None) -> "RunMirror":
        """A smaller copy of the display for another window (the figure review); it follows this one."""
        m = RunMirror(self, parent)
        self._mirrors.append(m)
        m.sync()
        return m

    def _sync(self) -> None:
        for m in list(self._mirrors):
            try:
                m.sync()
            except RuntimeError:               # its window has gone
                self._mirrors.remove(m)

    # ---- the line under the strip ----
    def _refresh(self) -> None:
        self.line.setText(self.text())
        self._sync()

    def text(self) -> str:
        """'Step 4 of 9 · Solution chemistry: writing the answer (~1,240 tokens), 2:41 · 3 more under way · 12:05'"""
        from parameter_extractor.run_context import ACTIVITY_WORDS
        now = time.monotonic()
        working = [n for n in self.strip.nodes() + list(self.extra.values()) if n.state in WORKING]
        rank = {"writing": 0, "thinking": 1, "reading": 2, RUNNING: 3, "queued": 4}
        working.sort(key=lambda n: (rank.get(n.state, 5), n.since))
        parts = [self.step_text] if self.step_text else []
        if working:
            lead = working[0]
            words = ACTIVITY_WORDS.get(lead.state, "under way")
            count = f" (~{lead.tokens:,} tokens)" if lead.tokens and lead.state in ("thinking", "writing") else ""
            parts.append(f"<b>{lead.label}</b>: {words}{count}, {clock(now - lead.since)}")
            others = working[1:]
            if others:
                waiting = sum(1 for n in others if n.state == "queued")
                busy = len(others) - waiting
                more = []
                if busy:
                    more.append(f"{busy} more under way")
                if waiting:
                    more.append(f"{waiting} waiting for the model server")
                parts.append(", ".join(more))
        if self.started:
            parts.append(f"{clock(now - self.started)} in all")
        quiet = now - self.last_event
        line = " · ".join(parts)
        if working and quiet > 90 and working[0].state in ("reading", "queued", RUNNING):
            muted = themes.css("muted")
            line += (f"<br><span style='color:{muted}'>No word from the model for {clock(quiet)}: a local model "
                     f"reads a long paper for minutes before it writes anything. The run stops by itself if the "
                     f"server's time limit passes.</span>")
        return line


class RunMirror(QWidget):
    """The run's steps in another window (the figure review), smaller: the same nodes and colours, the figure
    suggestions placed where they are expected, and the live line. RunProgress keeps it up to date."""

    def __init__(self, run: "RunProgress", parent=None):
        super().__init__(parent)
        self.run = run
        self.strip = StepStrip(self, compact=True)
        self.strip.describer = run.describe_node
        self.line = QLabel(wordWrap=True)
        self.line.setTextFormat(Qt.TextFormat.RichText)
        f = self.line.font()
        f.setPointSizeF(f.pointSizeF() * 0.9)
        self.line.setFont(f)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        lay.addWidget(self.strip)
        lay.addWidget(self.line)

    def sync(self) -> None:
        self.strip.set_groups(self.run.timeline())
        self.line.setText(self.run.text())


class Activity:
    """Activity events of a job with no steps to draw (pack drafting: several papers surveyed at once) -> one line:
    'smith2020: writing the answer (~800 tokens) · 2 more under way'. Thread-safe to feed through a Qt signal."""

    def __init__(self):
        self.requests: Dict[Tuple[str, str], Node] = {}
        self.last_event = 0.0

    def add(self, e) -> None:
        key = (e.where, e.stage)
        now = time.monotonic()
        self.last_event = now
        node = self.requests.get(key)
        if node is None:
            node = self.requests[key] = Node(e.stage, e.where or e.stage, QColor(), since=now)
        node.state, node.tokens = e.state, e.tokens
        if e.state == "done":
            node.ended = now

    def text(self) -> str:
        from parameter_extractor.run_context import ACTIVITY_WORDS
        live = [n for n in self.requests.values() if n.state in WORKING]
        if not live:
            return ""
        rank = {"writing": 0, "thinking": 1, "reading": 2, "queued": 3}
        live.sort(key=lambda n: (rank.get(n.state, 4), n.since))
        lead = live[0]
        count = f" (~{lead.tokens:,} tokens)" if lead.tokens and lead.state in ("thinking", "writing") else ""
        text = f"{lead.label}: {ACTIVITY_WORDS.get(lead.state, lead.state)}{count}"
        if len(live) > 1:
            text += f" · {len(live) - 1} more under way"
        return text


class JobStatus(QWidget):
    """A drafting window's progress: the bar, what's being done, and a line that shows it's moving -- the requests'
    activity and a clock. `start(text)`, `progress(done, total, message)`, `activity(event)`, `stop()`."""

    def __init__(self, parent=None, bar: Optional[ProgressBar] = None, status: Optional[QLabel] = None):
        super().__init__(parent)
        self.bar = bar or ProgressBar(textVisible=False)
        self.status = status
        self.live = QLabel(wordWrap=True)
        self.live.setStyleSheet(f"color: {themes.css('muted')};")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        if bar is None:
            lay.addWidget(self.bar)
        lay.addWidget(self.live)
        self.acts = Activity()
        self.started = 0.0
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._refresh)
        self.setVisible(False)

    def start(self) -> None:
        self.acts = Activity()
        self.started = time.monotonic()
        self.bar.setRange(0, 0)
        self.bar.setActive(True)
        self.bar.setVisible(True)
        self.setVisible(True)
        self._tick.start()
        self._refresh()

    def progress(self, done: int, total: int) -> None:
        self.bar.setRange(0, max(total, 1))
        self.bar.setValue(done)

    def activity(self, event) -> None:
        self.acts.add(event)
        self._refresh()

    def stop(self) -> None:
        self._tick.stop()
        self.bar.setActive(False)
        self.bar.setVisible(False)
        self.setVisible(False)

    def _refresh(self) -> None:
        if not self.started:
            return
        parts = [x for x in (self.acts.text(), f"{clock(time.monotonic() - self.started)}") if x]
        self.live.setText(" · ".join(parts))
