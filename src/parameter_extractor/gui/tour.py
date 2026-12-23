"""The guided tour: a one-time walkthrough for a new user -- choosing a data pack (a built-in one,
or drafting one with New…), adding papers, and running them, with each step explained -- that restricts input to the
highlighted controls. Shown once, on a first launch (QSettings TOUR_DONE); Help > Guided tour… replays it; Skip ends
it at any step.

A tour runs on one window (GuidedTour(window, steps)); the main window's (main_steps) branches into the windows its
highlighted controls open, each with a tour of its own in the same form -- the guided New data pack window
(assistant_steps) and the Models window (gui/models_tours.py) -- and picks up again when that window closes.

How input is restricted: an overlay over the window paints the dimming, leaving the highlighted controls unpainted, and
lets every event through (it is transparent for the mouse); an application event filter drops mouse presses, wheel
and key presses meant for that window outside the highlighted controls and the bubble. (A first version cut the holes
with a mask: on macOS a changed mask left stale drawing -- controls dimmed until hovered, the last step's bubble and
highlights behind.) Highlights that touch are drawn as one."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, List, Optional

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSettings, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSpinBox, QApplication, QBoxLayout, QComboBox, QFrame, QHeaderView,
                               QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSlider, QTextEdit,
                               QVBoxLayout, QWidget)

TOUR_DONE = "guided_tour_done"           # QSettings: the main tour was finished or skipped
MARGIN = 6                               # around a highlighted control
MERGE = 18                               # highlights closer than this are drawn as one (a field and its label)
BLOCKED = (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick,
           QEvent.Type.Wheel, QEvent.Type.ContextMenu, QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride,
           QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop,
           QEvent.Type.ToolTip)                  # a dimmed control's tooltip over the bubble


@dataclass
class Step:
    title: str
    text: object                                             # rich text, or a callable giving it
    targets: Callable[[], List[QWidget]] = lambda: []        # none: the bubble in the middle of the window
    ready: Optional[Callable[[], bool]] = None               # Next waits for it
    waiting: str = ""                                        # said while it isn't
    note: Optional[Callable[[], str]] = None                 # a line under the text, kept up to date
    advance: Optional[Callable[[], bool]] = None             # moves on by itself when it holds
    next_label: str = "Next"
    extra: Optional[tuple] = None                            # (label, action): a button of its own, above the others
    alt: Optional[tuple] = None                              # (label, action): a second one beside it (another way)
    hide_next: bool = False
    drops: bool = False                                      # files may be dropped on the window in this step
    show: Optional[Callable[[], None]] = None                # run when the step is shown (e.g. select a row)
    other: Optional[tuple] = None                            # (label, action): a third way, on a row of its own
    other2: Optional[tuple] = None                           # (label, action): a fourth way, beside the third
    when: Optional[Callable[[], bool]] = None                # shown only when it holds (else passed over)
    prompt: Optional[Callable[[], str]] = None               # what to do now, in a box that stands out, kept up to date
    buttons: Optional[Callable[[], List[tuple]]] = None      # the step's buttons, changing with the user's choices:
                                                             # (label, action) each, tinted; in place of extra ... other2
    caution: Optional[tuple] = None                          # (words, explanation): a coloured chip, explained on hover


def reveal(widget: QWidget) -> None:
    """Scroll every scroll area holding `widget` so that it shows (the pack editor's pages scroll)."""
    from PySide6.QtWidgets import QScrollArea
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, QScrollArea) and parent.widget() is not None and parent.widget().isAncestorOf(widget):
            parent.ensureWidgetVisible(widget, 0, 0)
        parent = parent.parentWidget()


def shown_rect(widget: QWidget, window: QWidget) -> QRect:
    """The part of `widget` that shows (inside the scroll areas holding it), in `window`'s coordinates."""
    rect = QRect(widget.mapTo(window, QPoint(0, 0)), widget.size())
    parent = widget.parentWidget()
    while parent is not None and parent is not window:
        rect = rect.intersected(QRect(parent.mapTo(window, QPoint(0, 0)), parent.size()))
        parent = parent.parentWidget()
    return rect


def rich(lead: str = "", items=(), note: str = "") -> str:
    """A bubble's text laid out for reading (long ones were 'chunky'): a lead sentence, then each
    (term, what it is) with the term on a line of its own (bold and underlined: a heading, unlike bold words in the
    text), then a muted note."""
    from parameter_extractor.gui import themes
    parts = [f"<p style='margin:0 0 10px 0; line-height:125%'>{lead}</p>"] if lead else []
    for term, text in items:
        parts.append(f"<p style='margin:0 0 8px 0; line-height:120%'><b><u>{term}</u></b><br>{text}</p>")
    if note:
        parts.append(f"<p style='margin:4px 0 0 0; line-height:120%; color:{themes.MARKS['tour_muted'].name()}'>"
                     f"{note}</p>")
    return "".join(parts)


def form_label(widget: QWidget) -> Optional[QWidget]:
    """The label that names `widget`, if any (a highlighted field takes its name with it): its form label -- also when the
    field is a row of the form (a line edit and its Choose… button), or a part of one --, else a label just before it
    in its row or grid row, else a short one-line label just above it."""
    w = widget
    for _ in range(3):
        parent = w.parentWidget()
        if parent is None:
            return None
        label = _label_for(parent, w)
        if label is not None:
            return label
        own = parent.layout()
        if not (isinstance(own, QBoxLayout) and own.direction() in (QBoxLayout.Direction.LeftToRight,
                                                                    QBoxLayout.Direction.RightToLeft)):
            return None                      # only a row (a field and its buttons) passes its label on
        w = parent
    return None


def _layout_of(parent: QWidget, w: QWidget):
    """The layout of `parent` (or a layout nested in it) that holds `w` directly. The layouts are walked from the
    parent's own, not gathered with findChildren: that wraps every layout of every descendant, and dropping those
    wrappers again could delete objects Qt still uses (an editable combo box's line edit)."""
    todo = [parent.layout()] if parent.layout() is not None else []
    while todo:
        layout = todo.pop()
        if layout.indexOf(w) >= 0:
            return layout
        for i in range(layout.count()):
            item = layout.itemAt(i)
            inner = item.layout() if item is not None else None
            if inner is not None:
                todo.append(inner)
    return None


def _label_for(parent: QWidget, w: QWidget) -> Optional[QWidget]:
    from PySide6.QtWidgets import QFormLayout, QGridLayout
    layout = _layout_of(parent, w)
    if layout is None:
        return None
    if isinstance(layout, QFormLayout):
        label = layout.labelForField(w)
        return label if isinstance(label, QLabel) and label.text().strip() else None
    if isinstance(layout, QGridLayout):
        r, c, _rs, _cs = layout.getItemPosition(layout.indexOf(w))
        for col in range(c - 1, -1, -1):
            item = layout.itemAtPosition(r, col)
            other = item.widget() if item is not None else None
            if isinstance(other, QLabel) and other.text().strip():
                return other
            if other is not None:
                return None
        return None
    if isinstance(layout, QBoxLayout):
        horizontal = layout.direction() in (QBoxLayout.Direction.LeftToRight, QBoxLayout.Direction.RightToLeft)
        for i in range(layout.indexOf(w) - 1, -1, -1):
            other = layout.itemAt(i).widget()
            if other is None:
                continue                     # a spacing or a stretch
            if isinstance(other, QLabel) and other.text().strip() and other.isVisible():
                if horizontal or (not other.wordWrap() and len(other.text()) <= 60):
                    return other
            return None
    return None


def merge(rects: List[QRect]) -> List[QRect]:
    """Rectangles that touch or nearly touch, as one (Extract data beside Cancel: one highlight, not two overlapping)."""
    out = [QRect(r) for r in rects]
    changed = True
    while changed:
        changed = False
        for i in range(len(out)):
            for j in range(i + 1, len(out)):
                if out[i].adjusted(-MERGE, -MERGE, MERGE, MERGE).intersects(out[j]):
                    out[i] = out[i].united(out.pop(j))
                    changed = True
                    break
            if changed:
                break
    return out


class _Overlay(QWidget):
    """Paints the dimming around the holes; every mouse event goes through it (the tour's filter decides)."""

    def __init__(self, window: QWidget):
        super().__init__(window)
        self.holes: List[QRect] = []
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setGeometry(window.rect())

    def set_holes(self, holes: List[QRect]) -> None:
        if holes != self.holes:
            self.holes = holes
            self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        shade = QPainterPath()
        shade.addRect(self.rect())
        for h in self.holes:
            hole = QPainterPath()
            hole.addRoundedRect(h, 8, 8)
            shade = shade.subtracted(hole)
        p.fillPath(shade, QColor(0, 0, 0, 150))
        # the spotlight: an amber ring with a soft glow outside it, never the window's highlight colour -- so it
        # reads as "this part of the window", apart from the tour's card
        from parameter_extractor.gui import themes
        spot = QColor(themes.MARKS["tour_spot"])
        for width, alpha, grow in ((10, 45, 5), (6, 90, 3)):
            glow = QColor(spot)
            glow.setAlpha(alpha)
            p.setPen(QPen(glow, width))
            for h in self.holes:
                p.drawRoundedRect(h.adjusted(-grow, -grow, grow, grow), 9 + grow, 9 + grow)
        p.setPen(QPen(spot, 2.5))
        for h in self.holes:
            p.drawRoundedRect(h.adjusted(-1, -1, 1, 1), 9, 9)


def _tint(colour: QColor, share: float) -> str:
    """`colour` mixed into white (`share` of it): a light tint for the card's backgrounds."""
    r, g, b = (round(255 + (c - 255) * share) for c in (colour.red(), colour.green(), colour.blue()))
    return QColor(r, g, b).name()


class _Bubble(QFrame):
    """The tour's card: one look on every theme (it took the window's colours, like the highlights,
    so the two were hard to tell apart) -- a light card with a blue border and a 'Guide' line, a shadow under it; the
    controls it is about get an amber ring instead (_Overlay)."""

    def __init__(self, parent: QWidget, skip_label: str):
        super().__init__(parent)
        from PySide6.QtWidgets import QGraphicsDropShadowEffect
        from parameter_extractor.gui import themes
        m = themes.MARKS
        card, text, muted, accent = (m["tour_card"].name(), m["tour_text"].name(), m["tour_muted"].name(),
                                     m["tour_accent"].name())
        self.setObjectName("tourBubble")
        self.setStyleSheet(
            f"QFrame#tourBubble {{ background: {card}; border: 2px solid {accent}; border-radius: 12px; }}"
            f"QFrame#tourBubble QLabel {{ border: none; background: transparent; color: {text}; }}"
            f"QFrame#tourBubble QLabel#tourCounter {{ color: {accent}; font-weight: 700; letter-spacing: 1px; }}"
            f"QFrame#tourBubble QLabel#tourWaiting {{ color: {accent}; }}"
            f"QFrame#tourBubble QPushButton {{ background: white; color: {text}; border: 1px solid #c4c8cf; "
            f"border-radius: 6px; padding: 5px 14px; }}"
            f"QFrame#tourBubble QPushButton:hover {{ background: #eef1f6; }}"
            f"QFrame#tourBubble QPushButton[choice=\"true\"] {{ background: {_tint(m['tour_accent'], 0.12)}; "
            f"border: 1px solid {_tint(m['tour_accent'], 0.55)}; color: {m['tour_accent'].darker(130).name()}; "
            f"font-weight: 600; }}"
            f"QFrame#tourBubble QPushButton[choice=\"true\"]:hover {{ background: {_tint(m['tour_accent'], 0.22)}; }}"
            f"QFrame#tourBubble QLabel#tourPrompt {{ background: {_tint(m['tour_spot'], 0.22)}; border: 1px solid "
            f"{m['tour_spot'].name()}; border-radius: 7px; padding: 7px 9px; font-weight: 600; }}"
            f"QFrame#tourBubble QLabel#tourCaution {{ background: {_tint(m['tour_spot'], 0.35)}; border: 1px solid "
            f"{m['tour_spot'].darker(115).name()}; border-radius: 9px; padding: 2px 9px; font-size: 11px; }}"
            f"QFrame#tourBubble QPushButton#tourNext {{ background: {accent}; color: white; border: 1px solid "
            f"{accent}; font-weight: 600; }}"
            f"QFrame#tourBubble QPushButton#tourNext:hover {{ background: {m['tour_accent'].darker(115).name()}; }}"
            f"QFrame#tourBubble QPushButton:disabled {{ background: #f1f1f1; color: #a6a9ae; border-color: "
            f"#dadde2; }}"
            f"QFrame#tourBubble QPushButton#tourNext:disabled {{ background: {_tint(m['tour_accent'], 0.30)}; "
            f"border-color: {_tint(m['tour_accent'], 0.30)}; color: white; }}")
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(0, 0, 0, 140))
        self.setGraphicsEffect(shadow)
        self.setFixedWidth(450)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 14, 18, 14)
        v.setSpacing(8)
        self.counter = QLabel()
        self.counter.setObjectName("tourCounter")
        self.title = QLabel(wordWrap=True)
        self.title.setStyleSheet("font-size: 14pt; font-weight: 700;")
        self.text = QLabel(wordWrap=True)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.waiting = QLabel(wordWrap=True)
        self.waiting.setObjectName("tourWaiting")
        v.addWidget(self.counter)
        v.addWidget(self.title)
        v.addSpacing(4)                              # the text a little apart from its title
        v.addWidget(self.text)
        self.caution = QLabel()                      # a chip: the explanation on hover (Step.caution)
        self.caution.setObjectName("tourCaution")
        caution_row = QHBoxLayout()
        caution_row.addWidget(self.caution)
        caution_row.addStretch(1)
        v.addLayout(caution_row)
        self.prompt = QLabel(wordWrap=True)          # what to do now (Step.prompt)
        self.prompt.setObjectName("tourPrompt")
        self.prompt.setTextFormat(Qt.TextFormat.RichText)
        v.addWidget(self.prompt)
        v.addWidget(self.waiting)
        self.extra = QPushButton()
        self.alt = QPushButton()
        extra_row = QHBoxLayout()
        extra_row.addWidget(self.extra)
        extra_row.addWidget(self.alt)
        extra_row.addStretch(1)
        v.addLayout(extra_row)
        self.other = QPushButton()
        self.other2 = QPushButton()
        other_row = QHBoxLayout()
        other_row.addWidget(self.other)
        other_row.addWidget(self.other2)
        other_row.addStretch(1)
        v.addLayout(other_row)
        row = QHBoxLayout()
        self.skip = QPushButton(skip_label)          # a button of its own (bare text was lost)
        self.back = QPushButton("Back")
        self.next = QPushButton("Next")
        self.next.setObjectName("tourNext")
        self.next.setDefault(True)
        row.addWidget(self.skip)
        row.addStretch(1)
        row.addWidget(self.back)
        row.addWidget(self.next)
        v.addLayout(row)


class GuidedTour(QObject):
    """A tour of one window. `persistent`: the main tour (its end is remembered: not shown again on start); a branch
    isn't, and ends when its window closes. `on_end(finished)` runs when it ends."""

    def __init__(self, window: QWidget, steps: Optional[List[Step]] = None, persistent: bool = True,
                 on_end: Optional[Callable[[bool], None]] = None, skip_label: str = "Skip tour"):
        super().__init__(window)
        self.w = window
        self.persistent, self.on_end, self.skip_label = persistent, on_end, skip_label
        self.index = -1
        self.previous_index = -1
        self.active = False
        self.steps = steps if steps is not None else main_steps(window, self)
        self.intro = 1 if steps is None else 0   # the main tour's welcome comes before its numbered steps
        self.overlay: Optional[_Overlay] = None
        self.bubble: Optional[_Bubble] = None
        self._menus: list = []
        self._timer = QTimer(self, interval=200)
        self._timer.timeout.connect(self._refresh)
        self._run_seen = False
        self._last_run = None
        self._message = ""                    # a line said once on the next step shown (after a branch)
        self.branch: Optional["GuidedTour"] = None
        self._placed = None                   # what the bubble's place was worked out for
        self.via_assistant = False            # main tour: the papers go to an assistant of the user's (exchange.py)
        self.picked: Optional[str] = None     # ... the way chosen in its AI model selection step (api / local / agent)
        self.exported = False                 # ... and their requests have been exported

    # ---- running it ----------------------------------------------------------------------------------------------------
    def start(self, at: int = 0) -> None:
        if self.active:
            return
        self.active = True
        self.overlay = _Overlay(self.w)
        self.bubble = _Bubble(self.w, self.skip_label)
        self.bubble.next.clicked.connect(self.next)
        self.bubble.back.clicked.connect(self.back)
        self.bubble.skip.clicked.connect(self.skip)
        self.bubble.extra.clicked.connect(self._extra)
        self.bubble.alt.clicked.connect(self._alt)
        self.bubble.other.clicked.connect(self._other)
        self.bubble.other2.clicked.connect(self._other2)
        menu_bar = getattr(self.w, "menuBar", None)
        if self.persistent and callable(menu_bar):
            self._menus = [(a, a.isEnabled()) for a in menu_bar().actions()]
            for a, _on in self._menus:
                a.setEnabled(False)
        QApplication.instance().installEventFilter(self)
        self.overlay.show()
        self.bubble.show()
        self._last_run = getattr(self.w, "_last_run_dir", None)
        self.show_step(at)
        self._timer.start()

    def show_step(self, i: int, message: str = "", direction: int = 1) -> None:
        i = max(0, min(i, len(self.steps) - 1))
        while self.steps[i].when is not None and not self.steps[i].when():     # passed over, the way the tour goes
            nxt = i + (1 if direction >= 0 else -1)
            if not 0 <= nxt < len(self.steps):
                break
            i = nxt
        self.previous_index = self.index      # where the tour came from (-1 at its start; the same on a re-show)
        self.index = i
        self._message = message
        s = self.steps[self.index]
        b = self.bubble
        n = self.index + 1 - self.intro
        b.counter.setText(f"GUIDE  ·  STEP {n} OF {len(self.steps) - self.intro}" if n > 0 else "GUIDE")
        b.title.setText(s.title)
        b.text.setText(s.text() if callable(s.text) else s.text)
        b.back.setVisible(self.index > 0 and not s.advance)
        b.next.setText(s.next_label)
        b.next.setVisible(not s.hide_next)
        b.caution.setVisible(s.caution is not None)
        if s.caution:
            b.caution.setText(s.caution[0])
            b.caution.setToolTip(s.caution[1])
        self._buttons_shown = None
        if s.show is not None:
            s.show()
        for t in self._targets()[:1]:
            reveal(t)
        self._refresh()

    def _targets(self) -> List[QWidget]:
        if not self.active:
            return []
        shown = [t for t in self.steps[self.index].targets() if t is not None and t.isVisible()]
        labels = [form_label(t) for t in shown]
        return shown + [lab for lab in labels if lab is not None and lab.isVisible() and lab not in shown]

    def _refresh(self) -> None:
        if not self.active or self.overlay is None:
            return
        if not self.persistent and not self.w.isVisible():   # a branch's window closed: the branch ends with it
            self.close(finished=True)
            return
        s = self.steps[self.index]
        if self.overlay.geometry() != self.w.rect():
            self.overlay.setGeometry(self.w.rect())
        shown = [shown_rect(t, self.w) for t in self._targets()]
        holes = merge([r.adjusted(-MARGIN, -MARGIN, MARGIN, MARGIN) for r in shown if not r.isEmpty()])
        self.overlay.set_holes(holes)
        ready = s.ready() if s.ready else True
        self.bubble.next.setEnabled(ready)
        lines = [self._message] if self._message else []
        if s.note:
            lines.append(s.note())
        if not ready and s.waiting:
            lines.append(s.waiting)
        self._show_buttons(s)
        prompt = s.prompt() if s.prompt else ""
        if self.bubble.prompt.text() != prompt:
            self.bubble.prompt.setText(prompt)
        self.bubble.prompt.setVisible(bool(prompt))
        text = "<br>".join(x for x in lines if x)
        if self.bubble.waiting.text() != text:
            self.bubble.waiting.setText(text)
        self.bubble.waiting.setVisible(bool(text))
        if self.persistent and s.advance and getattr(self.w, "_busy", False) and \
                not getattr(self.w, "_exporting", False):
            self._run_seen = True
        if s.advance and s.advance():
            self.show_step(self.index + 1)
            return
        self.overlay.raise_()
        self.bubble.raise_()
        self._place_bubble(holes)

    def _place_bubble(self, holes: List[QRect]) -> None:
        """Beside the highlights where it fits; else where it hides the least of what the step leaves usable -- the
        highlighted controls first, then the highlights (in New data pack the bubble sat on
        'Survey the papers'). Worked out again only when the highlights, the controls in them (papers added to a
        list) or the bubble's size change."""
        b, area = self.bubble, self.w.rect()
        b.adjustSize()
        # the size hint measures the wrapped text at its natural width, wider than the bubble's: the height at the
        # bubble's own width, or the last lines of a long step are cut off
        lay = b.layout()
        if lay is not None and lay.hasHeightForWidth():
            b.resize(b.width(), max(b.height(), lay.heightForWidth(b.width())))
        controls = self._usable_controls() if holes else []
        key = tuple((r.x(), r.y(), r.width(), r.height()) for r in holes + [QRect(QPoint(), area.size())] + controls) \
            + (b.width(), b.height())
        if key == self._placed:
            return
        self._placed = key
        if not holes:
            spot = area.center() - QPoint(b.width() // 2, b.height() // 2)
        else:
            box = holes[0]
            for h in holes[1:]:
                box = box.united(h)
            gap, spot = 14, None
            for x, y in ((box.right() + gap, box.top()), (box.left() - gap - b.width(), box.top()),
                         (box.left(), box.bottom() + gap), (box.left(), box.top() - gap - b.height()),
                         (area.width() - b.width() - 20, box.bottom() + gap),
                         (area.width() - b.width() - 20, box.top() - gap - b.height())):
                rect = QRect(x, y, b.width(), b.height())
                if area.contains(rect) and not any(rect.intersects(h) for h in holes):
                    spot = QPoint(x, y)
                    break
            if spot is None:
                spot = self._least_covering(holes, controls, b.size(), area)
        if b.pos() != spot:
            b.move(spot)

    def _usable_controls(self) -> List[QRect]:
        """Where the controls the step leaves usable are (buttons, fields, lists, and labels with text: a cost line the
        step points to), in the window's coordinates."""
        kinds = (QAbstractButton, QLineEdit, QComboBox, QAbstractSpinBox, QAbstractItemView, QTextEdit,
                 QPlainTextEdit, QSlider, QLabel)
        out = []
        for t in self._targets():
            for wdg in [t] + t.findChildren(QWidget):
                if (isinstance(wdg, kinds) and wdg.isVisible() and not (self.bubble and self.bubble.isAncestorOf(wdg))
                        and not (isinstance(wdg, QLabel) and not wdg.text().strip())):
                    r = self._content_rect(wdg)
                    if not r.isEmpty():
                        out.append(r)
        return out

    def _content_rect(self, wdg: QWidget) -> QRect:
        """A list's rows and a label's text (their empty parts are free room for the bubble); anything else whole."""
        r = shown_rect(wdg, self.w)
        if isinstance(wdg, QLabel) and not wdg.wordWrap() and not r.isEmpty():
            used = min(wdg.sizeHint().width(), r.width())
            if wdg.alignment() & Qt.AlignmentFlag.AlignRight:
                r.setLeft(r.right() - used)
            elif wdg.alignment() & Qt.AlignmentFlag.AlignHCenter:
                r = QRect(r.center().x() - used // 2, r.top(), used, r.height())
            else:
                r.setWidth(used)
        if isinstance(wdg, QAbstractItemView) and not isinstance(wdg, QHeaderView) and wdg.model() is not None:
            rows = wdg.model().rowCount()
            if rows == 0:
                return QRect()
            last = wdg.visualRect(wdg.model().index(rows - 1, 0))
            port = wdg.viewport()
            bottom = port.mapTo(self.w, QPoint(0, min(last.bottom(), port.height()) if last.isValid()
                                               else port.height())).y()
            r.setBottom(min(r.bottom(), bottom))
        return r

    def _least_covering(self, holes: List[QRect], controls: List[QRect], size, area: QRect) -> QPoint:
        """The bubble's place, over a grid of the window, that covers the least: each usable control by the share of
        it covered (weighted: a button hidden is worse than a highlight's empty part), then each highlight's share;
        ties go to the spot nearest the bottom right (where the bubble usually sits)."""
        w, h = size.width(), size.height()
        pad, step = 20, 16
        xs = range(pad, max(area.width() - w - pad, pad) + 1, step)
        ys = range(pad, max(area.height() - h - pad, pad) + 1, step)

        def share(rect: QRect, of: QRect) -> float:
            cut = rect.intersected(of)
            return 0.0 if cut.isEmpty() else (cut.width() * cut.height()) / max(of.width() * of.height(), 1)

        best, best_spot = None, QPoint(max(area.width() - w - pad, 0), max(area.height() - h - pad, 0))
        for y in ys:
            for x in xs:
                rect = QRect(x, y, w, h)
                score = (round(10 * sum(share(rect, c) for c in controls) + sum(share(rect, o) for o in holes), 3),
                         (area.width() - x - w) + (area.height() - y - h))
                if best is None or score < best:
                    best, best_spot = score, QPoint(x, y)
        return best_spot

    def next(self) -> None:
        if self.index >= len(self.steps) - 1:
            self.close(finished=True)
        else:
            self.show_step(self.index + 1)

    def back(self) -> None:
        self.show_step(self.index - 1, direction=-1)

    def skip(self) -> None:
        self.close(finished=False)

    def finish(self) -> None:
        self.close(finished=True)

    def _specs(self, s: Step) -> List[Optional[tuple]]:
        """The step's four buttons as (label, action) or None: its `buttons` now, else extra, alt, other, other2."""
        if s.buttons is not None:
            return (list(s.buttons()) + [None] * 4)[:4]
        return [s.extra, s.alt, s.other, s.other2]

    def _show_buttons(self, s: Step) -> None:
        specs = self._specs(s)
        labels = [spec[0] if spec else None for spec in specs]
        if labels == getattr(self, "_buttons_shown", None):
            return
        self._buttons_shown = labels
        b = self.bubble
        for button, label in zip((b.extra, b.alt, b.other, b.other2), labels):
            button.setVisible(label is not None)
            if label is not None:
                button.setText(label)
            choice = s.buttons is not None
            if button.property("choice") != choice:
                button.setProperty("choice", choice)
                button.style().unpolish(button)
                button.style().polish(button)

    def _press(self, i: int) -> None:
        spec = self._specs(self.steps[self.index])[i]
        if spec:
            spec[1]()

    def _extra(self) -> None:
        self._press(0)

    def _alt(self) -> None:
        self._press(1)

    def _other(self) -> None:
        self._press(2)

    def _other2(self) -> None:
        self._press(3)

    def close(self, finished: bool = True) -> None:
        if not self.active:
            return
        self.active = False
        self._timer.stop()
        if self.branch is not None:
            self.branch.close(finished=False)
        QApplication.instance().removeEventFilter(self)
        for a, on in self._menus:
            a.setEnabled(on)
        for widget in (self.overlay, self.bubble):
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self.overlay = self.bubble = None
        if self.persistent:
            QSettings().setValue(TOUR_DONE, True)
        if self.on_end is not None:
            self.on_end(finished)

    # ---- branches ----------------------------------------------------------------------------------------------------
    def start_branch(self, window: QWidget, steps: List[Step], on_end: Optional[Callable[[bool], None]] = None):
        """A tour of a window this tour's controls opened; when it ends, on_end(finished) (e.g. this tour moves on)."""
        if self.branch is not None:
            self.branch.close(finished=False)

        def ended(finished):
            self.branch = None
            if on_end is not None:
                on_end(finished)
        self.branch = GuidedTour(window, steps, persistent=False, on_end=ended, skip_label="Skip this part")
        self.branch.start()
        return self.branch

    # ---- input outside the highlighted controls ------------------------------------------------------------------------
    def allowed(self, widget: Optional[QWidget]) -> bool:
        """May this widget of the window take input now: inside a highlighted control or the bubble."""
        if widget is None:
            return False
        for keep in self._targets() + ([self.bubble] if self.bubble else []):
            if widget is keep or keep.isAncestorOf(widget):
                return True
        return False

    def eventFilter(self, obj, event) -> bool:
        if not self.active or event.type() not in BLOCKED:
            return False
        target = obj if isinstance(obj, QWidget) else None
        if event.type() in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride):
            target = QApplication.focusWidget() or target
        if not isinstance(target, QWidget) or target.window() is not self.w:
            return False                          # another window (a file chooser, a branch's window): its own
        if event.type() in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
            return not self.steps[self.index].drops
        return not self.allowed(target)


def should_start() -> bool:
    return not QSettings().value(TOUR_DONE, False, type=bool)


# ---- the main window's tour ----------------------------------------------------------------------------------------------

PACK_STEP, PAPERS_STEP, MODEL_STEP, RUN_STEP = 1, 2, 4, 5    # the main tour's steps, numbered as in the window


CAUTION = ("\u26a0\u00a0Models other than Claude: less tested",
           "Models other than Claude aren't tested with the app to the same degree: expect more to review. You can "
           "go on without choosing and decide before you run.")


def main_steps(w, tour: GuidedTour) -> List[Step]:
    def has_papers() -> bool:
        return bool(w.papers.items() or w.pdf_edit.text().strip())

    def running() -> bool:                      # a run, not an export of the requests
        return bool(w._busy) and not getattr(w, "_exporting", False)

    def no_model() -> bool:
        return not w.key_edit.text().strip() and not local()

    def finished() -> bool:
        last = getattr(w, "_last_run_dir", None)
        return not w._busy and tour._run_seen and last is not None and last != tour._last_run

    def local() -> bool:
        return w._profile_provider() == "local"

    def hosted() -> str:
        """The chosen profile's service when it runs on a hosted one (OpenAI, Gemini, ...), else ''."""
        if not local():
            return ""
        store = w._model_store()
        p = store.profile(w.profile_combo.currentData() or "")
        conn = store.connection(p.connection) if p else None
        return conn.name if conn is not None and not conn.is_private else ""

    def key_note() -> str:
        if tour.via_assistant or w.method == "agent":
            return "Your own assistant answers the requests: no key needed (step 5 exports them)."
        if tour.picked == "local" and not local():
            return "No local model set up yet."
        if hosted():
            return (f"Your runs use '{w.profile_combo.currentText().split('  —  ')[0]}' on {hosted()}: its key is "
                    f"in Models, no Anthropic key needed.")
        if local():
            return f"Your runs use '{w.profile_combo.currentText().split('  —  ')[0]}', a local model: no key needed."
        return "Key added." if w.key_edit.text().strip() else "No key yet: add it now, or later before running."

    def run_note() -> str:
        if w.run_btn.isEnabled() or w._busy:
            return ""
        if w.method == "agent":
            return "Add a paper (step 2): its requests are what you export for your assistant."
        if no_model():
            return ("Extract data is off until your API key is added (Models › Anthropic API). No key? Export the "
                    "requests for "
                    "an assistant you already use (below)." if not tour.via_assistant else
                    "Export the requests for your assistant (below).")
        return "Extract data is off: add a paper (step 2), or check the status line below the button."

    def use_assistant():
        tour.via_assistant = True
        w.set_method("agent")
        tour.show_step(RUN_STEP, message="'Another agent' is chosen: here you export your papers' requests for your "
                                         "assistant instead of running them.")

    def export_for_assistant():
        w.set_method("agent")
        if not (w.papers.items() or w.pdf_edit.text().strip()):
            tour.show_step(PAPERS_STEP, message="Add a paper first: its requests are what you export.")
            return
        w.export_requests()                  # a folder chooser, then the export; _export_finished tells the tour

    def set_up_local():
        """The Models window's setup page, with its branch; back here when it closes (a profile made: on to step 5)."""
        from parameter_extractor.gui import models_tours

        def branch(window):
            tour.start_branch(window, models_tours.setup_branch_steps(window),
                              on_end=lambda finished: window.save() if finished and window.isVisible() else None)
        window = w.open_models("setup", on_open=branch)
        if not tour.active:
            return
        if window.saved and window.chosen_profile and local():
            tour.show_step(RUN_STEP, message=f"Your runs now use '{window.store.profile(window.chosen_profile).label}'"
                                             f": no API key needed.")
        else:
            tour.show_step(tour.index, message="No local model set up: add your API key, or try again.")

    def set_up_service():
        """The Models window with the API branch (Claude or a hosted service); back here when it closes (a key or a
        profile made: on to step 5)."""
        from parameter_extractor.gui import models_tours

        def branch(window):
            tour.start_branch(window, models_tours.service_branch_steps(window),
                              on_end=lambda finished: window.save() if finished and window.isVisible() else None)
        window = w.open_models("profiles", on_open=branch)
        if not tour.active:
            return
        if window.saved and window.chosen_profile and hosted():
            tour.show_step(RUN_STEP, message=f"Your runs now use '{window.store.profile(window.chosen_profile).label}'"
                                             f" on {hosted()}.")
        elif window.saved and w.key_edit.text().strip() and not local():
            tour.show_step(RUN_STEP, message=f"Your runs now use Claude ('{w.profile_combo.currentText().split('  —  ')[0]}"
                                             f"'): your API key is in Models › Anthropic API.")
        else:
            tour.show_step(tour.index, message="No API model set up: choose another way, or try again.")

    for key, button in getattr(w, "method_buttons", {}).items():    # which way the user picks in step 4
        button.clicked.connect(lambda _on=False, k=key: setattr(tour, "picked", k))

    def model_prompt() -> str:
        picked = tour.picked
        if picked is None:
            return "&#9758;&nbsp; Choose one of the three ways in <i>AI model selection</i> (highlighted) to continue."
        from parameter_extractor.gui.main_window import METHODS
        names = {key: label for key, label, _tip in METHODS}
        chosen = (f"Chosen: <b>{names.get(picked, picked)}</b> (choose another way in <i>AI model selection</i> to "
                  f"change it).<br>")
        if picked == "api":
            return chosen + ("<b>Use Claude or another API…</b> adds your key in the Models window: Claude's "
                             "(recommended) or another service's. Next goes on without it, to add later.")
        if picked == "local":
            return chosen + ("<b>Set up a local model…</b> finds a model that runs well on this computer (or one on "
                             "your network) and sets it up.")
        return chosen + ("<b>Use my own assistant…</b>: at step 5 you export the requests for it instead of running "
                         "them here.")

    def run_text() -> str:
        if w.method == "agent":
            return rich("Press <b>Export requests…</b>: every paper's requests go into one folder for your agent; the "
                        "tour follows the export.", [
                            ("Nothing is spent here", "The app sends nothing and bills nothing. Any cost is your "
                                                      "agent's own."),
                            ("While it exports", "The bar beside the button and the line below it follow each paper; "
                                                 "the folder is named when it's done.")])
        return rich("Press <b>Extract data</b> to read your papers; the tour follows the run.", [
                        ("Before you press it", "The line under the button estimates the cost and time. Nothing is "
                                                "spent until you press it.")])

    def model_buttons() -> List[tuple]:
        first = {"api": ("Use Claude or another API…", set_up_service), "local": ("Set up a local model…", set_up_local),
                 "agent": ("Use my own assistant…", use_assistant)}.get(tour.picked)
        return [first] if first else []

    return [
        Step("Welcome to RUMMAGED",
             rich("RUMMAGED reads the scientific papers you choose and fills a dataset with the experimental values "
                  "they report, for you to review. This tour walks you through a first run, in a few minutes:", [
                      ("Choose a data pack", "Or draft your own from a few papers."),
                      ("Add papers", "PDFs, arXiv IDs or DOIs."),
                      ("Run them", "And look at the results.")],
                  "Know your way around? Skip it: <i>Help › Guided tour</i> replays it."),
             next_label="Start the tour"),
        Step("1 · Choose a data pack",
             rich("A <b>data pack</b> decides what is extracted: the dataset's columns, the compounds and methods it "
                  "knows, and the steps that read each paper.", [
                      ("A built-in pack", "Pick one for your field from the list; hover over one for its "
                                          "description."),
                      ("New…", "Make your own: a guided window drafts one from a few of your papers (a few cents of "
                               "requests). The tour goes with you."),
                      ("Edit…", "Opens the chosen data pack in the editor: its columns, steps, rules and formulas, "
                                "each page with a walkthrough of its own."),
                      ("All data packs…", "Every data pack, yours and the app's, and the shared modules.")]),
             targets=lambda: [w.pack_combo, w.new_pack_btn, w.edit_pack_btn, w.packs_btn, w.pack_description]),
        Step("2 · Add papers",
             rich("The papers to read. Several run one after another.", [
                      ("PDFs", "<b>Add PDFs…</b>, or drop them on the window."),
                      ("From Zotero…", "Choose papers in your Zotero library (set up in Settings › Zotero)."),
                      ("arXiv ID, DOI or link", "Type it and press Enter."),
                      ("Supplements", "A file next to a paper, named like it plus <code>_SI</code>, is read with "
                                      "it.")]),
             targets=lambda: [w.papers_box], ready=has_papers, waiting="Add a paper to continue.", drops=True),
        Step("3 · What to extract",
             rich("The data pack's steps, and the values each one reads.", [
                      ("Everything ticked", "The full dataset."),
                      ("Untick a step", "Leaves out a step you don't need."),
                      ("Untick single values", "Searches only for the ones left, across your papers: quicker and "
                                               "cheaper.")]),
             targets=lambda: [w.params_box]),
        Step("4 · AI model selection",
             rich("Papers are read by an AI model. Choose how in <i>AI model selection</i>; only that way's settings "
                  "show under it.", [
                      ("Claude (recommended), other API keys", "Claude, Anthropic's models, is the default and the "
                       "most accurate: a few cents to a dollar a paper. Models from OpenAI, Google Gemini or NVIDIA "
                       "work through their own keys too (some free)."),
                      ("Local model", "Free and private, on your own computer or one on your network; less accurate, "
                                      "so expect more review. The app picks a model that fits and sets it up."),
                      ("Another agent", "An AI assistant or agent you already use answers the requests: the app "
                                        "writes them to a folder and imports its answers.")]),
             targets=lambda: [w.options_box],
             # the way already chosen in the window (back from a Models window: the one picked there, kept)
             show=lambda: tour.previous_index != MODEL_STEP and setattr(tour, "picked", w.method or None),
             caution=CAUTION, prompt=model_prompt, buttons=model_buttons, ready=lambda: tour.picked is not None,
             note=lambda: key_note() if tour.picked else ""),
        Step("5 · Run", run_text,
             targets=lambda: [w.run_btn, w.estimate_line, w.mode_label, w.progress, w.status, w.privacy_note],
             note=run_note,
             advance=lambda: running() or tour.exported, hide_next=True,
             extra=("Finish the tour without running", tour.finish),
             other=("Export the requests for my assistant…", export_for_assistant)),
        Step("Your assistant's turn",
             rich("The requests are in a folder for your assistant, and a prompt for it is on the clipboard.", [
                      ("Give it the prompt", "Paste it into your assistant (one that can open the folder). It "
                                             "answers each request into the folder's <code>answers</code>."),
                      ("Then import", "<b>Import the answers…</b> below (or later: <i>File › Import answers from "
                                      "another assistant…</i>). The paper is then read with them, like a run here; "
                                      "an answer that doesn't fit is named, to fix and import again."),
                      ("Review", "The app hasn't been tried with your assistant: check the values against the "
                                 "paper.")]),
             when=lambda: tour.exported, advance=running, hide_next=True,
             extra=("Import the answers…", lambda: w.import_answers()),
             alt=("Finish the tour for now", tour.finish)),
        Step("The run",
             rich("Each paper is read step by step: a plan of its rows first, then the values, then the app's own "
                  "checks.", [
                      ("The steps", "One node each, in the data pack Map's colours: done, under way, still to come; "
                                    "the line under them says what the step under way is doing."),
                      ("Several papers", "Each paper is a chip above its steps; many fold into <i>+ n more</i>. Click "
                                         "a paper to follow its steps."),
                      ("Figures", "If a window asks about them, follow it: plots can be digitized into rows."),
                      ("New variables", "If the papers report values your data pack has no column for, a window "
                                        "asks which to add; the tour explains it."),
                      ("Cancel", "At any time; you can resume later from the saved answers.")]),
             targets=lambda: [w.run_btn, w.cancel_btn, w.skip_figures_btn, w.progress, w.run_view, w.queue_view,
                              w.status],
             advance=finished, hide_next=True, note=lambda: "Waiting for the run to finish…"),
        Step("Your results",
             rich("", [
                      ("Sets of data", "The values arranged by group of rows (the data pack's word for them heads "
                                       "the page), with each group's conditions. The results open here."),
                      ("Full data table", "The dataset. Hover over a value for where in the paper it came from; "
                                          "double-click to correct it."),
                      ("Things to check", "What deserves a second look. <i>Review flagged values…</i> there shows "
                                          "each flagged value beside its table or figure."),
                      ("Figures, Tables, Equations", "What the app found in the paper, and what became rows."),
                      ("Summary", "What the run did and cost, and where its files were saved."),
                      ("Whole run", "After several papers: every paper's outcome, rows, cost and things to check.")],
                  "Every run is saved in the results folder; <i>File › Open a results folder…</i> brings one back."),
             targets=lambda: [w.tabs], next_label="Finish"),
    ]


def after_new_pack(tour: GuidedTour, created_label: str, chosen: bool) -> None:
    """The main tour after the New data pack window closed: on to the papers with the new pack, or back at the data
    pack step (cancelled)."""
    if not tour.active:
        return
    if created_label:
        tour.show_step(PAPERS_STEP, message=f"'{created_label}' is ready" + (" and chosen for your run." if chosen
                                                                             else "."))
    else:
        tour.show_step(PACK_STEP, message="No new data pack: choose one from the list, or try New… again.")


# ---- branches: the windows the main tour's controls open -------------------------------------------------------------------

def assistant_steps(a) -> List[Step]:
    """The guided New data pack window (gui/pack_assistant.py), page by page; its own Next / Back / Cancel stay lit."""
    from parameter_extractor.gui import pack_assistant as pa

    def past(n):
        return lambda: a.pages.currentIndex() > n

    nav = [a.next_btn, a.back_btn, a.cancel_btn]
    return [
        Step("Name your data pack",
             rich("", [
                      ("Name", "What you'll pick it by in the main window."),
                      ("Description", "Optional: a line about the field and what one row should be.")]),
             targets=lambda: [a.label_edit, a.desc_edit, a.cancel_btn],
             ready=lambda: bool(a.label_edit.text().strip()), waiting="Type a name to continue."),
        Step("Sample papers",
             rich("Each paper is surveyed for what it reports; the cost is shown.", [
                      ("Which papers", "5-10 typical papers that differ from each other, or the ones you'll run."),
                      ("Add the papers to run", "Takes the main window's papers."),
                      ("Advanced", "The data pack's ID, how many times each paper is surveyed (more passes find "
                                   "more), or <i>Start without papers…</i>: a copy of a data pack, or the empty "
                                   "template.")],
                  "Then press <b>Next</b> at the bottom of the window."),
             targets=lambda: [a.papers, a.run_papers_btn, a.cost_label, a.advanced] + nav,
             advance=past(pa.PAPERS), hide_next=True, drops=True,
             note=lambda: "Surveying the papers…" if not a.next_btn.isEnabled() and a.papers.items() else ""),
        Step("Where to start",
             rich("The survey's summary, and advice:", [
                      ("A built-in data pack", "When one already records most of what your papers report."),
                      ("A draft", "Made from your papers, otherwise.")],
                  "Choose, then press <b>Next</b>."),
             targets=lambda: [a.summary, a.advice_label, a.draft_btn, a.use_btn, a.copy_btn, a.empty_btn,
                              a.copy_combo] + nav,
             advance=past(pa.START), hide_next=True,
             note=lambda: "Drafting the data pack…" if not a.next_btn.isEnabled() else ""),
        Step("The columns",
             rich("The dataset your pack will make: one line a column, with examples from your papers.", [
                      ("Untick or rename", "A column you don't want, or want called something else."),
                      ("Set and row", "What they're called, below the list."),
                      ("How a paper becomes rows", "The rules drafted from your papers for what one row is; edit "
                                                   "them later on the editor's Rules page.")],
                  "Then press <b>Next</b>."),
             targets=lambda: [a.table, a.set_edit, a.sample_edit, a.rules_btn] + nav,
             advance=past(pa.COLUMNS), hide_next=True),
        Step("Ready",
             rich("", [
                      ("Use it for the next run", "Chooses it in the main window."),
                      ("The editor", "Steps, rules, formulas: there whenever you want more control.")],
                  "Press <b>Finish</b> to go back to the main tour."),
             targets=lambda: [a.ready_label, a.use_now_box, a.editor_box] + nav, hide_next=True),
    ]


def review_steps(d, queue=None) -> List[Step]:
    """Review new variables (gui/variable_review.py), when it opens during the main tour's run. `queue`: the queue's
    window (gui/queue_review.py), one such page per paper -- `d` is then a callable giving the page shown."""
    page = d if callable(d) else (lambda: d)
    first = lambda: (page().action_boxes[:1] + page().column_boxes[:1] + page().type_boxes[:1]
                     + [b.parentWidget() for b in page().remember_boxes[:1]])
    steps = [
        Step("New variables",
             rich("The paper reports values your data pack has no column for. They are listed here, grouped by "
                  "kind of value.", [
                      ("Nothing is added unless you add it", "Values you don't add stay out of the dataset."),
                      ("Similar existing", "A column you may already have for it.")],
                  "Assumed values (in red) are the model's guesses, not stated in the paper."),
             targets=lambda: [page().intro, page().table]),
        Step("Your choice for each",
             rich("Each variable's line ends with what to do with it:", [
                      ("Add as", "<i>Don't add</i>, a <i>New column</i>, or an <i>Existing column</i> it belongs "
                                 "in."),
                      ("Column and Data type", "The column's name, and whether it holds numbers or text."),
                      ("Remember", "Reuses the choice for later papers, without asking.")]),
             targets=first),
        Step("Its values",
             rich("The selected variable's values, each with the quote it came from.", [
                      ("Value and Unit", "Edit one the model read wrongly; a unit the app doesn't know is red, and "
                                         "the units of the column's kind are offered."),
                      ("Stored as", "The value as the column will hold it, converted to the column's unit."),
                      ("Include", "Untick a value to leave it out.")]),
             targets=lambda: [page().values_panel]),
        Step("Choices for every line at once" if queue is not None else "Build the dataset",
             rich("", [
                      ("Add all as suggested", "Fills in the suggested column for each (assumed values excepted); "
                                               "check them, then build."),
                      ("Merge each with its similar column", "Every line with one similar existing column goes "
                                                             "into it, its values converted to that column's unit."),
                      ("Don't add any", "Leaves them all out."),
                      ("Remember for later papers", "Ticks or unticks Remember on every line.")]
                  + ([] if queue is not None else [("Build", "Builds it with your choices; its label says how "
                                                             "many lines are left out.")]),
                  "<i>Data Packs › Grow a data pack from a run…</i> can add left-out values to your pack later."),
             targets=lambda: [page().suggest_btn, page().merge_btn, page().none_btn, page().remember_all,
                              page().build_btn],
             next_label="Next" if queue is not None else "Done"),
    ]
    if queue is None:
        return steps
    q = queue
    return [
        Step("Every paper's new variables",
             rich("Several papers were read: their new variables are reviewed here, in one window.", [
                      ("The papers", "On the left, each with how far its review is. Click one to open it."),
                      ("Previous / Next paper", "Or Tab and Shift+Tab. A choice you remember on one paper is "
                                                "taken over by the papers you open after it.")]),
             targets=lambda: [q.list, q.prev_btn, q.next_btn]),
        *steps,
        Step("Build the datasets",
             rich("When you've looked at the papers, <b>Build the datasets…</b> says what it will do and asks "
                  "before it builds.", [], "A paper you didn't open is built with what it took over."),
             targets=lambda: [q.build_btn], next_label="Done"),
    ]


def queue_review_steps(q) -> List[Step]:
    """The queue's Review new variables window (gui/queue_review.py), when it opens during the main tour's run."""
    return review_steps(lambda: q.page(q.current()), queue=q)
