"""The guided tour (the user, 2026-12-08): a one-time walkthrough for a new user -- choosing a data pack (a built-in one,
or drafting one with New…), adding papers, and running them, with each step explained -- that restricts input to the
highlighted controls. Shown once, the first time the app opens (QSettings TOUR_DONE); Help > Guided tour… replays it;
Skip tour ends it at any step.

How input is restricted: an overlay over the main window dims everything and takes the clicks, except holes cut
around the step's highlighted controls (its mask leaves them out, so clicks there reach the controls beneath); key
presses meant for the main window outside them are dropped (an application event filter); the menus are disabled
while it runs. Other windows the highlighted controls open (the file chooser, the guided New data pack window,
Settings) work as usual. Steps can wait: for a paper to be added, for the run to start, then for it to finish."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, List, Optional

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSettings, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

TOUR_DONE = "guided_tour_done"           # QSettings: the tour was finished or skipped
MARGIN = 6                               # around a highlighted control


@dataclass
class Step:
    title: str
    text: str
    targets: Callable[[], List[QWidget]] = lambda: []        # none: the bubble in the middle of the window
    ready: Optional[Callable[[], bool]] = None               # Next waits for it
    waiting: str = ""                                        # said while it isn't
    advance: Optional[Callable[[], bool]] = None             # moves on by itself when it holds
    next_label: str = "Next"
    extra: Optional[tuple] = None                            # (label, action): another button in the bubble
    hide_next: bool = False


class _Overlay(QWidget):
    """Dims the window except the holes; the holes aren't part of it, so clicks there reach the controls."""

    def __init__(self, window: QWidget):
        super().__init__(window)
        self.holes: List[QRect] = []
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setGeometry(window.rect())

    def set_holes(self, holes: List[QRect]) -> None:
        self.holes = holes
        region = QRegion(self.rect())
        for h in holes:
            region = region.subtracted(QRegion(h))
        self.setMask(region)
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
        accent = self.palette().color(self.palette().ColorRole.Highlight)
        p.setPen(QPen(accent, 3))
        for h in self.holes:                   # just outside the hole: the hole itself isn't drawn on (the mask)
            p.drawRoundedRect(h.adjusted(-2, -2, 2, 2), 9, 9)

    def mousePressEvent(self, event) -> None:      # outside the holes and the bubble: nothing happens
        event.accept()


class _Bubble(QFrame):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("tourBubble")
        self.setStyleSheet("QFrame#tourBubble { background: palette(window); border: 2px solid palette(highlight); "
                           "border-radius: 10px; }")
        self.setFixedWidth(380)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 12)
        v.setSpacing(8)
        self.counter = QLabel()
        self.counter.setStyleSheet("color: palette(placeholder-text); border: none;")
        self.title = QLabel()
        self.title.setStyleSheet("font-size: 14pt; font-weight: 700; border: none;")
        self.title.setWordWrap(True)
        self.text = QLabel(wordWrap=True)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.text.setStyleSheet("border: none;")
        self.waiting = QLabel(wordWrap=True)
        self.waiting.setStyleSheet("color: palette(link); border: none;")
        v.addWidget(self.counter)
        v.addWidget(self.title)
        v.addWidget(self.text)
        v.addWidget(self.waiting)
        row = QHBoxLayout()
        self.skip = QPushButton("Skip tour")
        self.skip.setFlat(True)
        self.back = QPushButton("Back")
        self.extra = QPushButton()
        self.next = QPushButton("Next")
        self.next.setDefault(True)
        row.addWidget(self.skip)
        row.addStretch(1)
        row.addWidget(self.back)
        row.addWidget(self.extra)
        row.addWidget(self.next)
        v.addLayout(row)


class GuidedTour(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.w = window
        self.index = -1
        self.active = False
        self.steps = self._steps()
        self.overlay: Optional[_Overlay] = None
        self.bubble: Optional[_Bubble] = None
        self._menus: list = []
        self._timer = QTimer(self, interval=250)
        self._timer.timeout.connect(self._refresh)
        self._run_seen = False
        self._last_run = None

    # ---- the steps -----------------------------------------------------------------------------------------------------
    def _steps(self) -> List[Step]:
        w = self.w

        def has_key() -> bool:
            return bool(w.key_edit.text().strip())

        def has_papers() -> bool:
            return bool(w.papers.items() or w.pdf_edit.text().strip())

        def running() -> bool:
            return bool(w._busy)

        def finished() -> bool:
            last = getattr(w, "_last_run_dir", None)
            return not w._busy and self._run_seen and last is not None and last != self._last_run

        return [
            Step("Welcome to RUMMAGED",
                 "RUMMAGED reads the scientific papers you choose and fills a dataset with the experimental values "
                 "they report, for you to review.<br><br>This tour walks you through a first run: choosing (or "
                 "drafting) a <b>data pack</b>, adding <b>papers</b>, and <b>running</b> them. It takes a few minutes. "
                 "Skip it if you know your way around -- <i>Help › Guided tour</i> replays it.",
                 next_label="Start the tour"),
            Step("Your Anthropic API key",
                 "The app reads papers with Anthropic's Claude models, so a run needs your API key. It is kept in "
                 "the system keychain, never in files.<br><br>Add it in <i>Settings</i> (also where results are "
                 "saved). You can continue without it and add it before you run.",
                 waiting="", extra=("Open Settings…", w.open_settings),
                 ready=None),
            Step("1 · Choose a data pack",
                 "A <b>data pack</b> decides what is extracted: the dataset's columns, the compounds and methods it "
                 "knows, and the steps that read each paper.<br><br>Pick a built-in pack for your field from the "
                 "list (hover over one for its description), or press <b>New…</b> to make your own: the guided "
                 "window drafts one from a few of your papers (a few cents of requests) and lets you review its "
                 "columns.",
                 targets=lambda: [w.pack_combo, w.new_pack_btn, w.pack_description]),
            Step("2 · Add papers",
                 "Add the papers to read: <b>Add PDFs…</b> (or drop PDFs on the window), or type an arXiv ID, DOI or "
                 "link and press Enter. A supplement saved next to a paper, named like it plus <code>_SI</code>, is "
                 "read with it. Several papers run one after another.",
                 targets=lambda: [w.papers_box], ready=has_papers, waiting="Add a paper to continue."),
            Step("3 · What to extract",
                 "The data pack's steps and the values each reads. Everything ticked gives the full dataset. Untick "
                 "a whole step you don't need; untick single values to search only for those across your papers -- "
                 "quicker and cheaper.",
                 targets=lambda: [w.params_box]),
            Step("4 · Options",
                 "How the papers are read. The <b>model profile</b> trades cost against accuracy (Standard is the "
                 "default; Economy is cheapest). <b>Batch mode</b> halves the price for a slower answer. Hover over "
                 "any option for what it does.",
                 targets=lambda: [w.options_box]),
            Step("5 · Run",
                 "The line under the button estimates the cost and time before anything is spent. Press <b>Extract "
                 "data</b> to read your papers: the tour follows the run.",
                 targets=lambda: [w.run_btn, w.estimate_line, w.mode_label],
                 advance=running, hide_next=True, extra=("Finish the tour without running", self.finish)),
            Step("The run",
                 "Each paper is read step by step: a plan of its rows first, then the values, then the app's own "
                 "checks. If a window asks about figures, follow it: plots can be digitized into rows. You can "
                 "cancel at any time and resume later from the saved answers.",
                 targets=lambda: [w.run_btn, w.cancel_btn, w.progress, w.status],
                 advance=finished, hide_next=True, waiting="Waiting for the run to finish…"),
            Step("Your results",
                 "<b>Extracted data</b> is the dataset: hover over a value for where in the paper it came from; "
                 "double-click to correct it. <b>Things to check</b> lists what deserves a second look, and "
                 "<i>Review flagged values…</i> there shows each flagged value beside its table or figure. Every run "
                 "is saved in the results folder; <i>File › Open a results folder…</i> brings one back.",
                 targets=lambda: [w.tabs], next_label="Finish"),
        ]

    # ---- running it ----------------------------------------------------------------------------------------------------
    def start(self) -> None:
        if self.active:
            return
        self.active = True
        self.overlay = _Overlay(self.w)
        self.bubble = _Bubble(self.overlay)
        self.bubble.next.clicked.connect(self.next)
        self.bubble.back.clicked.connect(self.back)
        self.bubble.skip.clicked.connect(self.skip)
        self.bubble.extra.clicked.connect(self._extra)
        self._menus = [(a, a.isEnabled()) for a in self.w.menuBar().actions()]
        for a, _on in self._menus:
            a.setEnabled(False)
        self.w.installEventFilter(self)
        QApplication.instance().installEventFilter(self)
        self.overlay.show()
        self.overlay.raise_()
        self._last_run = getattr(self.w, "_last_run_dir", None)
        self.show_step(0)
        self._timer.start()

    def show_step(self, i: int) -> None:
        self.index = max(0, min(i, len(self.steps) - 1))
        s = self.steps[self.index]
        b = self.bubble
        b.counter.setText(f"Step {self.index + 1} of {len(self.steps)}")
        b.title.setText(s.title)
        b.text.setText(s.text)
        b.back.setVisible(self.index > 0 and not s.advance)
        b.next.setText(s.next_label)
        b.next.setVisible(not s.hide_next)
        b.extra.setVisible(s.extra is not None)
        if s.extra:
            b.extra.setText(s.extra[0])
        self._refresh()

    def _targets(self) -> List[QWidget]:
        return [t for t in self.steps[self.index].targets() if t is not None and t.isVisible()]

    def _refresh(self) -> None:
        if not self.active or self.overlay is None:
            return
        s = self.steps[self.index]
        self.overlay.setGeometry(self.w.rect())
        holes = []
        for t in self._targets():
            top_left = t.mapTo(self.w, QPoint(0, 0))
            holes.append(QRect(top_left, t.size()).adjusted(-MARGIN, -MARGIN, MARGIN, MARGIN))
        self.overlay.set_holes(holes)
        self.overlay.raise_()
        ready = s.ready() if s.ready else True
        self.bubble.next.setEnabled(ready)
        self.bubble.waiting.setText("" if ready else s.waiting)
        self.bubble.waiting.setVisible(bool(self.bubble.waiting.text()))
        if s.title == "5 · Run" and not self.w.run_btn.isEnabled() and not self.w._busy:
            why = ("Extract data is off until your API key is added (Settings)." if not self.w.key_edit.text().strip()
                   else "Extract data is off: add a paper (step 2), or check the status line below the button.")
            self.bubble.waiting.setText(why)
            self.bubble.waiting.setVisible(True)
        if s is self.steps[1]:                      # the key: what Settings now holds
            has = bool(self.w.key_edit.text().strip())
            self.bubble.waiting.setText("Key added." if has else "No key yet: add it now, or later before running.")
            self.bubble.waiting.setVisible(True)
        if self.steps[self.index].advance and self.w._busy:
            self._run_seen = True
        if s.advance and s.advance():
            self.show_step(self.index + 1)
            return
        self._place_bubble(holes)

    def _place_bubble(self, holes: List[QRect]) -> None:
        b, area = self.bubble, self.overlay.rect()
        b.adjustSize()
        if not holes:
            b.move(area.center() - QPoint(b.width() // 2, b.height() // 2))
            return
        box = holes[0]
        for h in holes[1:]:
            box = box.united(h)
        gap = 14
        for x, y in ((box.right() + gap, box.top()), (box.left() - gap - b.width(), box.top()),
                     (box.left(), box.bottom() + gap), (box.left(), box.top() - gap - b.height())):
            rect = QRect(x, y, b.width(), b.height())
            if area.contains(rect) and not any(rect.intersects(h) for h in holes):
                b.move(x, y)
                return
        b.move(max(area.width() - b.width() - 20, 0), max(area.height() - b.height() - 20, 0))

    def next(self) -> None:
        if self.index >= len(self.steps) - 1:
            self.finish()
        else:
            self.show_step(self.index + 1)

    def back(self) -> None:
        self.show_step(self.index - 1)

    def skip(self) -> None:
        self.finish()

    def _extra(self) -> None:
        s = self.steps[self.index]
        if s.extra:
            s.extra[1]()

    def finish(self) -> None:
        """The tour ends (finished or skipped): not shown again on start."""
        QSettings().setValue(TOUR_DONE, True)
        self.close()

    def close(self) -> None:
        if not self.active:
            return
        self.active = False
        self._timer.stop()
        QApplication.instance().removeEventFilter(self)
        self.w.removeEventFilter(self)
        for a, on in self._menus:
            a.setEnabled(on)
        if self.overlay is not None:
            self.overlay.hide()
            self.overlay.deleteLater()
        self.overlay = self.bubble = None

    # ---- input outside the highlighted controls ------------------------------------------------------------------------
    def allowed(self, widget: Optional[QWidget]) -> bool:
        """May this widget of the main window take input now: inside a highlighted control or the bubble."""
        if widget is None:
            return False
        for keep in self._targets() + ([self.bubble] if self.bubble else []):
            if widget is keep or keep.isAncestorOf(widget):
                return True
        return False

    def eventFilter(self, obj, event) -> bool:
        if not self.active:
            return False
        if obj is self.w and event.type() == QEvent.Type.Resize:
            QTimer.singleShot(0, self._refresh)
            return False
        if event.type() in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride, QEvent.Type.Shortcut):
            target = obj if isinstance(obj, QWidget) else QApplication.focusWidget()
            if isinstance(target, QWidget) and target.window() is self.w and not self.allowed(target):
                if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                    return True                    # Escape doesn't end it by accident: Skip tour does
                return True
        if event.type() in (QEvent.Type.DragEnter, QEvent.Type.Drop) and obj is self.w:
            return self.steps[self.index].ready is None      # PDFs dropped on the window: only while adding papers
        return False


def should_start() -> bool:
    return not QSettings().value(TOUR_DONE, False, type=bool)
