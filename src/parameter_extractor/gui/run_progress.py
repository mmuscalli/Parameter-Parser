"""How a run is getting on, including whether a step that takes minutes is still moving.

- `ProgressBar`: the app's progress bar, a slim rounded track filled in the accent colour. While a job is under way a
  soft sheen moves along it, or with no known total a segment slides back and forth. It has QProgressBar's methods
  (setRange, setValue, ...), so every window uses it in place of one.
- `StepStrip`: a paper's steps as small nodes in the data pack Map's colours (structure_canvas.step_nodes). Before and
  after a run, grouped as planned: read → row plan and paper details → the extraction steps (in parallel) → the
  dataset. While it runs they flow right to left: done (folded into one chip) → under way (a lit panel)
  → waiting at the server, in the order it answers → not started. The step under way is lit and pulses. A done step
  gets a tick, and a step a server left out gets a cross.
- `RunMirror`: the same steps, smaller, in another window (the figure review, as the digitizer covers
  the main window), with a "Figure suggestions" chip: waiting, first in line at a model server; arrived, at the end
  (another figure may ask again).
- `Activity`: what each request is doing, from the requests themselves (RunContext.activity, about once a second
  per step): waiting for the model server, reading the paper, thinking, writing (~N tokens). With a clock, so a
  long step shows it is still moving.
Drawing only: the animation timers run only while a widget is shown and a job is under way.
"""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QLabel, QSizePolicy, QStackedLayout, QToolTip, QVBoxLayout, QWidget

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


DONE_STACK = "__done__"      # the chip the finished steps fold into while a run is under way
# the zones of a run under way, left to right: finished (folded), under way, waiting at the server, not started
ZONES = ("done", "now", "next", "later")


class StepStrip(_Animated):
    """The paper's steps as small nodes, wrapped to the width. `set_groups([[Node, ...], ...])`: the steps in the
    order they're planned.

    While a run is under way the chips flow one way, right to left (with steps side by side and
    some asked more than once it was hard to see what ran and what came next): the finished steps fold into one
    "done" chip at the left (its tool tip lists them, with their times), then everything under way on a lit panel,
    then what waits at the model server in the order it answers (the figure suggestions first:
    local_models.URGENT_STAGES), then what hasn't started, in plan order. A step that moves glides there. Before the
    run starts and after it ends (`finished`), the steps are shown as planned, in their groups."""

    node_clicked = Signal(object)        # a chip clicked (the Node)
    # the folded chip's words: '<n> done, <m> left out' (a queue's papers: 'failed')
    DONE_WORDS = ("done", "left out")
    COUNT_APART = False                  # True: '<n> done' counts only those not left out (a queue's papers)

    CHIP_H = 24
    GAP = 6
    ARROW_W = 22
    NOW_PAD = 8         # the panel behind the steps under way reaches this far past them
    MAX_LABEL = 150

    def __init__(self, parent=None, compact: bool = False):
        super().__init__(parent)
        self.groups: List[List[Node]] = []
        self.finished = False                # the run has ended: every step in its planned place
        self._stack = Node(DONE_STACK, "", QColor(themes.MARKS["muted"]), state=DONE, marker="stack")
        self._shown: Dict[int, QRectF] = {}  # where each chip is drawn now (it glides to its place)
        self._placed: List[_Placed] = []
        self._arrows: List[QPointF] = []
        self._panels: List[QRectF] = []
        self.describer = describe           # a chip's tool tip
        self.height_zones = None            # set: () -> zones, the most the strip shows (its height, kept steady)
        # one row, always (a queue's strips): labels shortened to fit, and what still doesn't fit folded into a
        # '+N' chip at the end -- the strip never changes height, so nothing under it moves while a run is busy
        self.one_row = False
        self.overflow = Node("__overflow__", "", QColor(themes.MARKS["muted"]))
        self.overflowed: List[Node] = []    # the chips folded into it (its tool tip; a click offers them)
        self._cap = 0.0                     # a shorter label width while fitting one row
        # (width, cap) while the run is under way: labels only get shorter, never longer again -- chips widening
        # and narrowing as papers start and end slid every chip over its neighbours
        self._steady: Optional[Tuple[float, float]] = None
        self.steady_labels = False          # set for a queue's paper chips (a paper's steps widen again as they fold)
        if compact:                         # another window's copy: smaller chips, the same colours
            self.CHIP_H, self.GAP, self.ARROW_W, self.MAX_LABEL, self.NOW_PAD = 20, 4, 18, 120, 6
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

    def set_finished(self, finished: bool) -> None:
        if finished != self.finished:
            self.finished = finished
            self._steady = None
            self._fit()
            self._kick()

    def nodes(self) -> List[Node]:
        return [n for g in self.groups for n in g]

    def flowing(self) -> bool:
        """The run is under way: the chips flow (else they stand as planned)."""
        return not self.finished and any(n.state != PENDING for n in self.nodes() if n.marker != "diamond")

    def zones(self) -> List[Tuple[str, List[Node]]]:
        """What is drawn, left to right: [(zone, nodes)] -- ZONES while the run is under way, else ('plan', group)
        for each planned group."""
        if not self.flowing():
            return [("plan", g) for g in self.groups]
        planned = self.nodes()
        done = [n for n in planned if n.state in (DONE, LEFT_OUT) and n.marker != "diamond"]
        now = sorted((n for n in planned if n.state in WORKING and n.state != "queued"), key=lambda n: n.since)
        waiting = sorted((n for n in planned if n.state == "queued"), key=lambda n: (n.marker != "diamond", n.since))
        # not started, in plan order; the figure suggestions, all arrived, wait at the end for the next figure's
        later = [n for n in planned if n.state == PENDING or (n.marker == "diamond" and n.state in (DONE, LEFT_OUT))]
        if done:
            left = sum(n.state == LEFT_OUT for n in done)
            ok = len(done) - left if self.COUNT_APART else len(done)
            self._stack.label = f"{ok} {self.DONE_WORDS[0]}" + (f", {left} {self.DONE_WORDS[1]}" if left else "")
            self._stack.color = QColor(themes.MARKS["muted"])
        out = [("done", [self._stack])] if done else []
        return out + [(zone, nodes) for zone, nodes in (("now", now), ("next", waiting), ("later", later)) if nodes]

    def done_nodes(self) -> List[Node]:
        return [n for n in self.nodes() if n.state in (DONE, LEFT_OUT) and n.marker != "diamond"]

    def node(self, name: str) -> Optional[Node]:
        return next((n for n in self.nodes() if n.name == name), None)

    def _animating(self) -> bool:
        return any(n.state in WORKING for n in self.nodes()) or self._gliding()

    def _gliding(self) -> bool:
        targets = {id(pl.node): pl.rect for pl in self._placed}
        return any(abs(r.x() - targets[k].x()) + abs(r.y() - targets[k].y()) > 0.5
                   for k, r in self._shown.items() if k in targets)

    def changed(self) -> None:
        self._kick()

    # ---- layout ----
    def _chip_width(self, node: Node) -> float:
        fm = QFontMetricsF(self._bold)
        if node.marker == "stack":           # a fixed width: growing as steps finish would push the others right
            n = len(self.nodes())
            return fm.horizontalAdvance(f"{n} {self.DONE_WORDS[0]}, {n} {self.DONE_WORDS[1]}") + self.CHIP_H + 10
        return min(fm.horizontalAdvance(node.label), self._cap or self.MAX_LABEL) + self.CHIP_H + 10

    def _row_width(self, zones) -> float:
        """The width of `zones` on one row, unwrapped (as _layout places them)."""
        x = 0.0
        for gi, (zone, group) in enumerate(zones):
            pad = self.NOW_PAD if zone == "now" else 3
            x += (self.ARROW_W if gi else 0) + pad - 3
            x += sum(self._chip_width(n) + self.GAP for n in group)
            x += pad - 3 - self.GAP
        return x

    SHORTEST = 64                            # the narrowest a label gets before chips are folded

    def _one_row(self, width: float, zones) -> list:
        """`zones` fitted to one row at `width`: labels shortened (self._cap), then the last chips folded into the
        '+N' chip (self.overflowed)."""
        caps = [c for c in (self.MAX_LABEL, 120, 96, 80, self.SHORTEST) if c <= self.MAX_LABEL]
        steady = self.steady_labels and self.flowing()
        if steady and self._steady is not None and abs(self._steady[0] - width) < 0.5:
            caps = [c for c in caps if c <= self._steady[1]] or [self.SHORTEST]
        for cap in caps:
            self._cap = cap
            if self._row_width(zones) <= width:
                self.overflowed = []
                if steady:
                    self._steady = (width, cap)
                return zones
        self._cap = caps[-1]
        if steady:
            self._steady = (width, self._cap)
        zones = [(z, list(g)) for z, g in zones]
        folded: List[Node] = []
        while zones:
            last = zones[-1][1]
            folded.insert(0, last.pop())
            if not last:
                zones.pop()
            self.overflow.label = f"+{len(folded)}"
            if self._row_width(zones + [("later", [self.overflow])]) <= width:
                break
        self.overflowed = folded
        return zones + [("later", [self.overflow])]

    def _layout(self, width: float, zones=None) -> tuple:
        """(placed chips, arrows, panels, height) at `width` -- pure: Qt asks heightForWidth at trial widths, and
        the chips' places for drawing and hovering must stay those at the strip's own width (hovering
        the steps after a wrap at a trial width showed nothing)."""
        placed, arrows, panels = [], [], []
        x, y, row_h = 0.0, 4.0, self.CHIP_H
        zones = self.zones() if zones is None else zones
        if self.one_row:
            zones = self._one_row(width, zones)
            width = float("inf")                 # nothing wraps
        for gi, (zone, group) in enumerate(zones):
            if gi:
                if x + self.ARROW_W + self._chip_width(group[0]) > width and x > 0:
                    x, y = 0.0, y + row_h + self.GAP + 4
                arrows.append(QPointF(x + self.ARROW_W / 2, y + self.CHIP_H / 2))
                x += self.ARROW_W
            # under way: a wider panel, so its tint shows around the chips (hard to see)
            pad = self.NOW_PAD if zone == "now" else 3
            x += pad - 3
            start = (x, y)
            for node in group:
                w = self._chip_width(node)
                if x + w > width and x > 0:
                    if len(group) > 1 or zone == "now":
                        panels.append((QRectF(start[0] - pad, start[1] - 4, x - start[0] + 2 * pad - self.GAP,
                                              self.CHIP_H + 8), zone))
                    x, y = pad - 3, y + row_h + self.GAP + 4
                    start = (x, y)
                placed.append(_Placed(node, QRectF(x, y, w, self.CHIP_H)))
                x += w + self.GAP
            if len(group) > 1 or zone == "now":   # steps that run together / under way: a panel behind them
                panels.append((QRectF(start[0] - pad, start[1] - 4, x - start[0] + 2 * pad - self.GAP,
                               self.CHIP_H + 8), zone))
            x += pad - 3 - self.GAP
        return placed, arrows, panels, (y + self.CHIP_H + 5 if zones else 0)

    def _place(self) -> None:
        """The chips' places at the strip's own width (drawing, hovering)."""
        self._placed, self._arrows, self._panels, _h = self._layout(self.width())

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        """The taller of the planned and the flowing layout: the strip keeps one height through a run."""
        if self.one_row:
            return int(4 + self.CHIP_H + 5)
        flowing = int(self._layout(max(width, 100))[3])
        if self.height_zones is not None:
            return max(flowing, int(self._layout(max(width, 100), self.height_zones())[3]))
        finished, self.finished = self.finished, True
        try:
            planned = int(self._layout(max(width, 100))[3])
        finally:
            self.finished = finished
        return max(flowing, planned)

    def sizeHint(self) -> QSize:
        return QSize(600, self.heightForWidth(self.width() or 600))

    def minimumSizeHint(self) -> QSize:
        return QSize(100, self.heightForWidth(self.width() or 600))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    # ---- drawing ----
    def _glide(self) -> Dict[int, QRectF]:
        """Each chip's drawn place, a step closer to its own (a chip that appears starts there)."""
        shown = {}
        for pl in self._placed:
            k, target = id(pl.node), pl.rect
            cur = self._shown.get(k)
            if cur is None or abs(cur.x() - target.x()) + abs(cur.y() - target.y()) < 0.5:
                shown[k] = QRectF(target)
            else:
                shown[k] = QRectF(cur.x() + (target.x() - cur.x()) * 0.3, cur.y() + (target.y() - cur.y()) * 0.3,
                                  target.width(), target.height())
        self._shown = shown
        return shown

    def paintEvent(self, _event) -> None:
        self._place()
        shown = self._glide()
        if self._gliding() and not self._timer.isActive():
            self._kick()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = self.palette()
        window, text = pal.color(QPalette.ColorRole.Window), pal.color(QPalette.ColorRole.Text)
        muted = themes.MARKS["muted"]
        dark = window.lightness() < 128
        accent = _accent(self)
        for panel, zone in self._panels:
            p.setPen(Qt.PenStyle.NoPen)
            if zone == "now":             # under way: a panel in the accent colour, so it's found at a glance
                p.setBrush(_mix(window, accent, 0.30 if dark else 0.20))
                p.setPen(QPen(_mix(window, accent, 0.75), 1.4))
            else:
                p.setBrush(_mix(window, text, 0.05))
            p.drawRoundedRect(panel, 8, 8)
        p.setPen(QPen(muted, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        for a in self._arrows:            # a chevron arrow to the next group
            p.drawLine(QPointF(a.x() - 6, a.y()), QPointF(a.x() + 5, a.y()))
            p.drawLine(QPointF(a.x() + 1, a.y() - 4), QPointF(a.x() + 5, a.y()))
            p.drawLine(QPointF(a.x() + 1, a.y() + 4), QPointF(a.x() + 5, a.y()))
        pulse = 0.5 - 0.5 * math.cos(2 * math.pi * self._phase(1.4))
        for placed in self._placed:
            self._chip(p, placed.node, shown.get(id(placed.node), placed.rect), window, text, muted, dark, pulse)

    def _chip(self, p: QPainter, node: Node, r: QRectF, window: QColor, text: QColor, muted: QColor, dark: bool,
              pulse: float) -> None:
        if node.marker == "stack":
            self._stack_chip(p, r, window, text, muted, dark)
            return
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

    def _stack_chip(self, p: QPainter, r: QRectF, window: QColor, text: QColor, muted: QColor, dark: bool) -> None:
        """The finished steps: a quiet pill with their colours as a small stack of ticked dots, and the count."""
        radius = r.height() / 2
        p.setPen(QPen(_mix(muted, window, 0.35), 1.0))
        p.setBrush(_mix(window, text, 0.04))
        p.drawRoundedRect(r, radius, radius)
        done = self.done_nodes()[-3:]
        size = 6 if r.height() >= 24 else 5.2
        cy = r.center().y()
        x0 = r.left() + radius + 1 - 3 * (len(done) - 1)
        for i, n in enumerate(done):
            c = QPointF(x0 + 3 * i + 3 * (len(done) - 1), cy)
            p.setPen(QPen(window, 1.2))
            p.setBrush(QColor(n.color) if n.state != LEFT_OUT else themes.MARKS["error"])
            p.drawEllipse(c, size, size)
        if done:
            c = QPointF(r.left() + radius + 1 + 3 * (len(done) - 1), cy)
            dot = QColor(done[-1].color)
            mark = QColor(30, 30, 30) if dot.lightness() > 170 else QColor(255, 255, 255)
            p.setPen(QPen(mark, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPolyline([QPointF(c.x() - 3, c.y()), QPointF(c.x() - 0.8, c.y() + 2.4),
                            QPointF(c.x() + 3.2, c.y() - 2.4)])
        p.setFont(self._font)
        p.setPen(muted)
        left = 2 * radius + 3 * max(0, len(done) - 1) + 2
        p.drawText(QRectF(r.left() + left, r.top(), r.width() - left - 4, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._stack.label)

    def describe_done(self) -> str:
        """The done chip's tool tip: every finished step, in the order they finished, with its time."""
        done = sorted(self.done_nodes(), key=lambda n: n.ended or n.since)
        return "Done:\n" + "\n".join(self.describer(n) for n in done) if done else ""

    def mousePressEvent(self, event) -> None:
        pos = event.position()
        self._place()
        for placed in self._placed:
            if placed.rect.contains(pos):
                self.node_clicked.emit(placed.node)
                return
        super().mousePressEvent(event)

    # ---- hovering: what the step is doing ----
    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        self._place()
        for placed in self._placed:
            if placed.rect.contains(pos):
                tip = self.describe_done() if placed.node.marker == "stack" else \
                    "Also:\n" + "\n".join(n.label for n in self.overflowed) if placed.node is self.overflow else \
                    self.describer(placed.node)
                QToolTip.showText(event.globalPosition().toPoint(), tip, self)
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
        note = node.note.split(" -- ", 1)[-1] if node.note.startswith(node.label) else node.note
        return f"{node.label}: left out" + (f" -- {note}" if note else "")
    words = ACTIVITY_WORDS.get(node.state, "under way")
    count = f", ~{node.tokens:,} tokens" if node.tokens and node.state in ("thinking", "writing") else ""
    return f"{node.label}: {words}{count} · {clock(now - node.since) if node.since else ''}".rstrip(" ·")


# ---- the whole display -----------------------------------------------------------------------------------------------

class _OneLine(QLabel):
    """A label that stays one line high: text too long for its width is cut (the whole text in its tool tip), and
    it never widens the window."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWordWrap(False)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setToolTip(text if len(re.sub(r"<[^>]+>", "", text)) > 60 else "")

    # the height of a line with bold text in it, empty or not: on some platforms a bold run makes the line a pixel
    # taller, which moved everything under it when the first text came
    _PROBE = "<b>Ág</b> Ág · 0:00"

    def _line_height(self) -> int:
        key = self.font().key()
        if getattr(self, "_probed", (None, 0))[0] != key:
            probe = QLabel()
            probe.setFont(self.font())
            probe.setTextFormat(Qt.TextFormat.RichText)
            probe.setText(self._PROBE)
            self._probed = (key, probe.sizeHint().height())
        return self._probed[1]

    def sizeHint(self) -> QSize:
        size = super().sizeHint()
        size.setHeight(max(size.height(), self._line_height()))
        return size

    def minimumSizeHint(self) -> QSize:
        size = super().minimumSizeHint()
        size.setHeight(max(size.height(), self._line_height()))
        return size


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
        self.local = False                        # the run's model is on a server of the user's (local_models)
        self.extra: Dict[str, Node] = {}          # requests outside the strip (repairs, figure suggestions)
        self.suggest: Optional[Node] = None       # the figure suggestions (shown in mirrors, RunMirror)
        self.asked = self.arrived = 0
        self._asked_at: List[float] = []          # when each figure's suggestions were asked (in turn)
        self._mirrors: List["RunMirror"] = []
        self.setVisible(False)

    def one_line(self) -> None:
        """Its live line kept to one line (a queue's papers: each the same height)."""
        old = self.line
        self.line = _OneLine()
        self.line.setTextFormat(Qt.TextFormat.RichText)
        self.layout().replaceWidget(old, self.line)
        old.deleteLater()

    # ---- a run ----
    def start(self, pack=None, show: bool = True) -> None:
        """`show`: False keeps it as shown or hidden (a queue's papers: only the followed paper's is shown; showing one
        for an instant moved everything under it)."""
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
        self.strip.set_finished(False)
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
        if show:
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

    def finish(self, ok: bool, took: float = 0.0) -> None:
        """The run ended: every step done (ok), or left as it stood. `took`: the run's saved start to finish
        (run_summary.json), so this line and the Summary's Total agree; else the time this strip measured."""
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
        self.strip.set_finished(True)            # every step back in its planned place, ticked (hover: its time)
        self.strip.changed()
        self.line.setText(f"Took {clock(took or now - self.started)} from start to finish (the Summary lists each "
                          f"step's time)." if ok and (took or self.started) else "")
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
        """The steps a model server answers before the figure suggestions: only those under way at it -- waiting
        steps let the suggestions go first (local_models.URGENT_STAGES)."""
        s = self.suggest
        if s is None or s.state not in WORKING:
            return []
        return [n for n in self.strip.nodes() if n.state in WORKING and n.state != "queued"]

    def timeline(self) -> List[List[Node]]:
        """The strip's groups with the figure suggestions among the extraction steps (they run alongside them); the
        strip itself puts each chip in its zone -- waiting suggestions first in line at a model server."""
        groups = [list(g) for g in self.strip.groups]
        if self.suggest is not None and len(groups) >= 4:
            groups[2] = groups[2] + [self.suggest]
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
        note = quiet_note(working[0].state if working else "", working[0].label if working else "", quiet,
                          self.local)
        if note:
            line += f"<br><span style='color:{themes.css('muted')}'>{note}</span>"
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
        self.strip.finished = self.run.strip.finished
        self.strip.set_groups(self.run.timeline())
        self.line.setText(self.run.text())


QUIET_SEC = 90           # nothing new for this long: the progress line says so, and what happens next


def quiet_note(state: str, label: str, quiet: float, local: bool = False) -> str:
    """What a progress line adds when a job has reported nothing for `quiet` seconds ('' when it's not that long):
    how long, why it can be normal, and what ends it."""
    if not state or quiet <= QUIET_SEC:
        return ""
    if local and state in ("reading", "queued", RUNNING):
        return (f"No word from the model for {clock(quiet)}: a local model reads a long paper for minutes before it "
                f"writes anything. The run stops by itself if the server's time limit passes.")
    if state == RUNNING:
        return (f"Nothing new for {clock(quiet)}: {label or 'this step'} is still working on this computer (a long "
                f"or scanned paper can take minutes). Cancel stops it.")
    from parameter_extractor.api_client import STREAM_SILENCE_SEC
    return (f"No word from the model for {clock(quiet)}. A request silent for {STREAM_SILENCE_SEC // 60} minutes "
            f"is asked again, and the step stops with a message if it stays silent; Cancel stops it now.")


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
        self.started = self.heard = 0.0           # when it began; when it last reported progress
        self.local = False
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._refresh)
        self.setVisible(False)

    def start(self, local: bool = False) -> None:
        self.acts = Activity()
        self.started = self.heard = time.monotonic()
        self.local = local
        self.bar.setRange(0, 0)
        self.bar.setActive(True)
        self.bar.setVisible(True)
        self.setVisible(True)
        self._tick.start()
        self._refresh()

    def progress(self, done: int, total: int) -> None:
        self.heard = time.monotonic()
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
        now = time.monotonic()
        parts = [x for x in (self.acts.text(), f"{clock(now - self.started)}") if x]
        live = [n for n in self.acts.requests.values() if n.state in WORKING]
        quiet = now - max(self.acts.last_event, self.heard)
        note = quiet_note(live[0].state if live else RUNNING, live[0].label if live else "", quiet, self.local)
        self.live.setText(" · ".join(parts) + (f"\n{note}" if note else ""))


# ---- a run of several papers -------------------------------------------------------------------------------------

PAPER_WORDS = {"waiting": "waiting", "reading": "being read", "extracting": "being extracted",
               "extracted": "extracted, waiting to be assembled", "finished": "done", "failed": "failed",
               "cancelled": "cancelled"}
NEXT_SHOWN = 4           # waiting papers shown as chips; the rest fold into one '+N more' chip
ALL_SHOWN = 10           # a queue of more papers is condensed: never more chips than below, however long it is
NOW_SHOWN = 4            # condensed: papers under way shown as chips; the rest fold into '+N more under way'


class QueueProgress(QWidget):
    """The main window's display for a run of several papers (paper_queue): the papers as chips flowing one way like
    a paper's steps -- the finished ones folded into one chip at the left ('12 done, 1 failed'), the papers being read
    or extracted on the lit panel, then the next few in line and '+N more' -- and under them the step strip of ONE
    paper (RunProgress): the first paper in the list still being worked on, or the one whose chip was clicked. Fed
    with the queue's paper changes (`paper_changed`) and each paper's ProgressEvents (`event_in`).

    A queue of more than ALL_SHOWN papers is condensed: at most NOW_SHOWN papers under way as chips ('+N more under
    way' for the rest), the finished ones stay folded after the queue ends, and the strip keeps one height (the most it
    can show), so a long queue never grows the window paper by paper. The folded chips open a list of their papers."""

    def __init__(self, bar: ProgressBar, parent=None):
        super().__init__(parent)
        self.bar = bar
        self.papers = StepStrip(self)
        self.papers.DONE_WORDS = ("done", "failed")
        self.papers.COUNT_APART = True
        self.papers.describer = self._describe
        self.papers.node_clicked.connect(self._clicked)
        self.papers.one_row = True               # one row each, so nothing under them moves as papers start
        self.papers.steady_labels = True
        self.heading = _OneLine()
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        f = self.heading.font()
        f.setBold(True)
        self.heading.setFont(f)
        self.steps_host = QWidget(self)
        # one paper's steps at a time, stacked: every paper's strip has the same place and the host one height, so
        # following another paper (or one starting) moves nothing
        self._steps_layout = QStackedLayout(self.steps_host)
        self._steps_layout.setContentsMargins(0, 0, 0, 0)
        self.line = _OneLine()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(self.papers)
        lay.addWidget(self.heading)
        lay.addWidget(self.steps_host)
        lay.addWidget(self.line)
        lay.addStretch(1)                  # room it is given beyond its own goes below it, never between its lines
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._refresh)
        self.queue = None
        self.pack = None
        self.nodes: Dict[int, Node] = {}
        self.steps: Dict[int, RunProgress] = {}
        self.focus = None                 # the paper whose steps are shown
        self.pinned = None                # chosen by clicking its chip (else the focus follows the queue)
        self.started = 0.0
        self._more = Node("__more__", "", QColor(themes.MARKS["muted"]))
        self._busy = Node("__busy__", "", QColor(_accent(self)), state=RUNNING)
        self.condensed = False
        self.setVisible(False)

    # ---- a queue ----
    def start(self, queue, pack=None, note: str = "") -> None:
        """`note`: what kind of run it is, when not a new one ('rebuilt from the saved answers: ...')."""
        self.queue, self.pack = queue, pack
        for rp in self.steps.values():
            rp.deleteLater()
        self.steps, self.focus, self.pinned = {}, None, None
        accent = _accent(self)
        n = len(queue.papers)
        self.nodes = {id(p): Node(p.prefix, f"{i}. {p.label}", QColor(accent))
                      for i, p in enumerate(queue.papers, start=1)}
        self.papers.set_finished(False)
        self.papers._steady = None                  # a new queue: its labels as long as they fit again
        self.condensed = n > ALL_SHOWN
        self.papers.height_zones = self._most_shown if self.condensed else None
        self.started = time.monotonic()
        self.heading.setText(note or f"{n} paper(s): each is read, then its steps run, a few papers at a time.")
        self._regroup()
        self.setVisible(True)
        self._tick.start()
        self._refresh()

    def stop(self) -> None:
        self._tick.stop()
        self.setVisible(False)

    def finish(self) -> None:
        """The queue has ended: every paper as it ended, its last paper's steps still shown."""
        self._tick.stop()
        self.papers.set_finished(not self.condensed)    # condensed: the finished papers stay folded
        self._regroup()
        self._refresh()

    def _paper(self, node: Node):
        return next((p for p in self.queue.papers if self.nodes.get(id(p)) is node), None) if self.queue else None

    # ---- the papers' chips ----
    def paper_changed(self, paper) -> None:
        node = self.nodes.get(id(paper))
        if node is None:
            return
        now = time.monotonic()
        state = {"waiting": PENDING, "reading": RUNNING, "extracting": RUNNING, "extracted": DONE,
                 "finished": DONE, "failed": LEFT_OUT, "cancelled": LEFT_OUT}.get(paper.status, PENDING)
        if state != PENDING and not node.since:
            node.since = now
        if state in (DONE, LEFT_OUT) and not node.ended:
            node.ended = now
        node.state, node.note = state, paper.error or paper.step
        if paper.status in ("reading", "extracting"):
            self.steps_for(paper)
        if paper.status == "finished" and id(paper) in self.steps:
            self.steps[id(paper)].finish(True)
        self._follow()
        self._regroup()
        self._refresh()

    def _regroup(self) -> None:
        """The chips: every paper but the waiting ones after the first NEXT_SHOWN, which fold into '+N more' (and,
        condensed, the papers under way after the first NOW_SHOWN, into '+N more under way')."""
        if self.queue is None:
            return
        ordered = [self.nodes[id(p)] for p in self.queue.papers]
        waiting = [n for n in ordered if n.state == PENDING]
        working = [n for n in ordered if n.state in WORKING]
        hidden = set(map(id, working[NOW_SHOWN:])) if self.condensed and len(working) > NOW_SHOWN + 1 else set()
        shown = [n for n in ordered if (n.state != PENDING or n in waiting[:NEXT_SHOWN]) and id(n) not in hidden]
        if hidden:
            self._busy.label = f"+{len(hidden)} more under way"
            self._busy.since = float("inf")          # after the papers under way
            self._busy.color = QColor(_accent(self))
            shown.append(self._busy)
        rest = len(waiting) - NEXT_SHOWN
        if rest > 0:
            self._more.label = f"+{rest} more"
            shown.append(self._more)
        self.papers.set_groups([shown])
        self.papers.changed()

    def _most_shown(self) -> list:
        """The most a condensed strip can show (its height): the finished chip, NOW_SHOWN papers under way and the
        fold, the next NEXT_SHOWN and '+N more', each as wide as a chip gets."""
        wide = "W" * 40
        stack = self.papers._stack
        return [("done", [stack]), ("now", [Node(f"__n{i}", wide, QColor()) for i in range(NOW_SHOWN + 1)]),
                ("later", [Node(f"__l{i}", wide, QColor()) for i in range(NEXT_SHOWN + 1)])]

    def folded(self, node: Node) -> list:
        """The papers a folded chip stands for, in queue order."""
        if self.queue is None:
            return []
        if node.marker == "stack":
            return [p for p in self.queue.papers if self.nodes[id(p)].state in (DONE, LEFT_OUT)]
        if node is self._busy:
            shown = {id(n) for n in self.papers.nodes()}
            return [p for p in self.queue.papers if self.nodes[id(p)].state in WORKING
                    and id(self.nodes[id(p)]) not in shown]
        return []

    def _describe(self, node: Node) -> str:
        if node is self._busy:
            return "Also under way:\n" + "\n".join(self.nodes[id(p)].label for p in self.folded(node)) + \
                "\nClick to choose one and show its steps."
        if node is self._more:
            later = [self.nodes[id(p)].label for p in self.queue.papers if self.nodes[id(p)].state == PENDING]
            return "Waiting:\n" + "\n".join(later[NEXT_SHOWN:])
        paper = self._paper(node)
        if paper is None:
            return node.label
        took = ""
        if node.since:
            took = f" · {clock((node.ended or time.monotonic()) - node.since)}"
        tip = f"{node.label}: {PAPER_WORDS.get(paper.status, paper.status)}{took}"
        if paper.error:
            tip += f"\n{paper.error}"
        elif paper.step and paper.status in ("reading", "extracting"):
            tip += f"\n{paper.step}"
        if id(paper) in self.steps and paper is not self.focus:
            tip += "\nClick to show its steps."
        return tip

    # ---- one paper's steps ----
    def steps_for(self, paper) -> RunProgress:
        """The paper's step strip (made when it starts), shown only while it is the focus."""
        rp = self.steps.get(id(paper))
        if rp is None:
            rp = RunProgress(ProgressBar(self), self.steps_host)
            rp.bar.hide()
            rp.strip.one_row = True                 # every paper's steps the same height: switching moves nothing
            rp.one_line()
            rp.setVisible(False)
            self._steps_layout.addWidget(rp)        # the stack shows only its current one
            self.steps[id(paper)] = rp
            rp.start(self.pack, show=False)
            self._follow()
        return rp

    def event_in(self, paper, event) -> None:
        self.steps_for(paper).event_in(event)

    def _working(self, paper) -> bool:
        return paper.status in ("reading", "extracting")

    def _follow(self) -> None:
        """The focus: the clicked paper while it is under way, else the first paper in the list under way (or the
        last one shown, when none is)."""
        if self.queue is None:
            return
        if self.pinned is not None and not self._working(self.pinned):
            self.pinned = None
        target = self.pinned or next((p for p in self.queue.papers if self._working(p) and id(p) in self.steps), None)
        if target is not None and target is not self.focus:
            self.show_paper(target)

    def show_paper(self, paper) -> None:
        if id(paper) not in self.steps:
            return
        self.focus = paper
        self._steps_layout.setCurrentWidget(self.steps[id(paper)])
        self._refresh()

    def _clicked(self, node: Node) -> None:
        if node.marker == "stack" or node is self._busy:
            self._choose(self.folded(node))
            return
        if node is self.papers.overflow:          # the chips that didn't fit on the row
            papers = []
            for n in self.papers.overflowed:
                papers += self.folded(n) if n is self._busy else [p for p in [self._paper(n)] if p is not None]
            self._choose(papers)
            return
        paper = self._paper(node)
        if paper is not None and id(paper) in self.steps:
            self.pinned = paper if self._working(paper) else None
            self.show_paper(paper)

    def _choose(self, papers: list) -> None:
        """A list of the folded papers under the pointer; the one chosen shows its steps."""
        from PySide6.QtGui import QCursor
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        for paper in papers:
            node = self.nodes[id(paper)]
            words = PAPER_WORDS.get(paper.status, paper.status)
            act = menu.addAction(f"{node.label}  ·  {words}")
            act.setEnabled(id(paper) in self.steps)
            act.triggered.connect(lambda _c=False, p=paper: self._clicked(self.nodes[id(p)]))
        if papers:
            menu.popup(QCursor.pos())
        self._menu = menu                            # tests read it

    # ---- the line ----
    def _refresh(self) -> None:
        if self.queue is None:
            return
        papers = self.queue.papers
        if self.focus is not None:
            n = papers.index(self.focus) + 1 if self.focus in papers else 0
            how = "chosen" if self.pinned is self.focus else "the first under way; click another paper to follow it"
            self.heading.setText(f"Paper {n} of {len(papers)} · {self.focus.label} -- its steps ({how})")
        counts = {}
        for p in papers:
            counts[p.status] = counts.get(p.status, 0) + 1
        parts = []
        working = counts.get("reading", 0) + counts.get("extracting", 0)
        if working:
            parts.append(f"{working} being read or extracted")
        done = counts.get("extracted", 0) + counts.get("finished", 0)
        if done:
            parts.append(f"{done} of {len(papers)} done")
        if counts.get("failed"):
            parts.append(f"{counts['failed']} failed")
        if counts.get("waiting"):
            parts.append(f"{counts['waiting']} waiting")
        if self.started:
            parts.append(f"{clock(time.monotonic() - self.started)} in all")
        self.line.setText(" · ".join(parts))

    def text(self) -> str:
        return self.line.text()
