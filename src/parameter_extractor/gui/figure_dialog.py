"""
Figure review, in two passes:

  1. choose: each figure the PDF contains is shown in turn -- Skip or Digitize;
  2. digitize: an overview of the chosen figures (cards: waiting for suggestions, ready, done), from which
     each opens in the digitizer; ◀ / ▶ move between them, saving goes on to the next one ready, and Finish
     digitizing ends the review (a dashboard, not a waiting room that sends you on).

Digitized figures come back as DigitizedFigure objects for pipeline.finish();
skipped ones never reach the dataset.

Suggestions (pipeline.plan_figure, one API call) are requested only for
figures the user chooses to digitize -- as soon as they're chosen, on a
background thread, so they're often ready by the time that figure's editor
opens. The overview marks a figure whose suggestions have arrived; nothing
opens by itself unless "Open a figure when its suggestions arrive" is ticked
(on slow local models the editor used to sit open for minutes, and work done
before the suggestions was mostly replaced: 2026-12-13).
"""
from __future__ import annotations
import re
import threading
import time
from typing import Callable, Dict, List, Optional

from parameter_extractor.gui.widgets import mute, style_own  # noqa: E402
from PySide6.QtCore import QEvent, QObject, QSettings, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from parameter_extractor.gui.widgets import fit_to_screen  # noqa: E402

from parameter_extractor.digitizing.calibration import read_values
from parameter_extractor.schemas.figures import DigitizedFigure, FigureCandidate, FigurePlan
from parameter_extractor.gui.digitizer import DigitizerWidget

# plan_requester(figure, on_success(plan), on_error(message)) -- called on the GUI
# thread; must deliver the callbacks on the GUI thread too (see PlanBridge).
PlanRequester = Callable[[FigureCandidate, Callable[[FigurePlan], None], Callable[[str], None]], None]



OPEN_WHEN_READY_KEY = "figure_review/open_when_ready"   # QSettings: the overview's "Open a figure when ..." box

# a card's look per state: (chip text, MARKS colour or "accent" for the palette's highlight, border width)
CARD_STATES = {
    "waiting": ("Waiting for suggestions", "muted", 1),
    "ready": ("Suggestions ready", "accent", 2),
    "error": ("No suggestions", "warning", 1),
    "working": ("In progress, not saved", "warning", 2),
    "done": ("Digitized", "ok", 2),
    "auto": ("Read automatically", "ok", 2),
    "skipped": ("Skipped", "muted", 1),
    "todo": ("Not digitized yet", "muted", 1),       # a figure read for itself (no suggestions asked)
}
CARD_BUTTONS = {"waiting": "Start without suggestions", "ready": "Digitize", "error": "Digitize by hand",
                "working": "Continue", "done": "Open again", "auto": "Check", "skipped": "Open again",
                "todo": "Digitize"}


class FigureClock(QObject):
    """Time spent on each figure in the editor: `open` while its editor is shown, `active` the part with input --
    the gaps between clicks, key presses and mouse moves, a gap longer than IDLE_S not counted (the reviewer was
    away). Counts input anywhere in the application while a figure is open, so a message box it raises counts too."""
    IDLE_S = 60.0
    _INPUT = (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseMove,
              QEvent.Type.KeyPress, QEvent.Type.Wheel)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.open_s: Dict[str, float] = {}
        self.active_s: Dict[str, float] = {}
        self.current: Optional[str] = None
        self._since = 0.0                 # when the current figure's editor was shown
        self._last = 0.0                  # its last input
        self._watching = False

    def start(self, figure_id: str) -> None:
        self.stop()
        self.current, self._since = figure_id, time.monotonic()
        self._last = self._since
        app = QApplication.instance()
        if app is not None and not self._watching:
            app.installEventFilter(self)
            self._watching = True

    def stop(self) -> None:
        if self.current is not None:
            now = time.monotonic()
            self.open_s[self.current] = self.open_s.get(self.current, 0.0) + now - self._since
            self.current = None
        if self._watching:
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
            self._watching = False

    def note_input(self, now: Optional[float] = None) -> None:
        if self.current is None:
            return
        now = time.monotonic() if now is None else now
        gap = now - self._last
        if 0 < gap <= self.IDLE_S:
            self.active_s[self.current] = self.active_s.get(self.current, 0.0) + gap
        self._last = now

    def times(self, figure_id: str):
        """(open, active) seconds so far, the figure being worked on included."""
        open_s, active_s = self.open_s.get(figure_id, 0.0), self.active_s.get(figure_id, 0.0)
        if figure_id == self.current:
            open_s += time.monotonic() - self._since
        return round(open_s, 1), round(active_s, 1)

    def eventFilter(self, obj, event) -> bool:
        if self.current is not None and event.type() in self._INPUT:
            self.note_input()
        return False


class _FigureCard(QFrame):
    """A chosen figure on the overview: its picture, state, caption and one button. Wide (picture beside the
    details) when it's the only one."""

    def __init__(self, figure: FigureCandidate, on_open: Callable[[], None]):
        super().__init__()
        self.figure, self.state = figure, ""
        self.setObjectName("figcard")
        self._pixmap = QPixmap(figure.crop_image)
        self.picture = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.picture.setCursor(Qt.CursorShape.PointingHandCursor)
        self.picture.mouseDoubleClickEvent = lambda _e: on_open()
        self.picture.setToolTip("Double-click to open it.")
        self.title = QLabel(f"{figure.figure_id}  ·  {_where(figure)}")
        self.title.setStyleSheet("font-weight: 600; font-size: 14px;")
        self.chip = QLabel()
        self.chip.setFixedHeight(20)
        self.chip.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.detail = QLabel(wordWrap=True)
        mute(self.detail)
        self.caption = QLabel(wordWrap=True)
        self.caption.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.button = QPushButton(clicked=lambda: on_open())
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(14, 14, 14, 14)
        self.grid.setHorizontalSpacing(18)
        self.grid.setVerticalSpacing(8)
        self.holder = QWidget()
        self._wide = None

    def set_state(self, state: str, detail: str) -> None:
        from PySide6.QtGui import QPalette
        from parameter_extractor.gui import themes
        self.state = state
        text, mark, border = CARD_STATES[state]
        qc = self.palette().color(QPalette.ColorRole.Highlight) if mark == "accent" else themes.MARKS[mark]
        colour = qc.name()
        self.chip.setText(text)
        self.chip.setStyleSheet(f"color: {colour}; border: 1px solid {colour}; border-radius: 9px; padding: 1px 9px; "
                                f"font-size: 11px; font-weight: 600;")
        line = colour if border > 1 else "palette(mid)"
        tint = (f"rgba({qc.red()}, {qc.green()}, {qc.blue()}, 0.09)" if border > 1 else "transparent")
        self.setStyleSheet(f"#figcard {{ background: palette(base); border: {border}px solid {line}; "
                           f"border-radius: 10px; }} #figcard > QWidget {{ background: transparent; }}")
        self.setAutoFillBackground(False)
        self._tint = tint
        self.update()
        self.detail.setText(detail)
        self.detail.setVisible(bool(detail))
        self.button.setText(CARD_BUTTONS[state])

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if getattr(self, "_tint", "transparent") != "transparent":   # a ready / done card: a faint wash of its colour
            from PySide6.QtGui import QColor, QPainter
            from PySide6.QtCore import QRectF
            r, g, b, a = (float(x) for x in self._tint[5:-1].split(","))
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(int(r), int(g), int(b), int(a * 255)))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 10, 10)

    def fit(self, width: int, wide: bool, max_image_h: int) -> None:
        if wide != self._wide:
            self._wide = wide
            while self.grid.count():
                self.grid.takeAt(0)
            for w in (self.title, self.chip, self.detail, self.caption, self.button):
                w.setParent(self)              # out of the old holder first: the old layout and holder go, and they
            old = self.holder.layout()         # would take them along (a card changes shape when more figures are
            if old is not None:                # chosen later)
                QWidget().setLayout(old)
            self.holder.deleteLater()
            self.holder = QWidget()
            details = QVBoxLayout(self.holder)
            details.setContentsMargins(0, 0, 0, 0)
            details.setSpacing(8)
            head = QHBoxLayout()
            head.addWidget(self.title)
            head.addWidget(self.chip)
            head.addStretch(1)
            details.addLayout(head)
            details.addWidget(self.detail)
            details.addWidget(self.caption)
            if wide:
                details.addStretch(1)
            row = QHBoxLayout()
            row.addWidget(self.button)
            row.addStretch(1)
            details.addLayout(row)
            if wide:                       # picture left, details right
                self.grid.addWidget(self.picture, 0, 0, Qt.AlignmentFlag.AlignTop)
                self.grid.addWidget(self.holder, 0, 1)
                self.grid.setColumnStretch(1, 1)
            else:
                self.grid.addWidget(self.picture, 0, 0)
                self.grid.addWidget(self.holder, 1, 0)
                self.grid.setColumnStretch(1, 0)
        caption = re.sub(r" ?[(]cid:[0-9]+[)]", "", self.figure.caption or "").strip()
        limit = 900 if wide else 220
        self.caption.setText(caption if len(caption) <= limit else caption[:limit].rsplit(" ", 1)[0] + " …")
        self.caption.setToolTip(caption if len(caption) > limit else "")
        inner = width - 28
        pic_w = int(inner * 0.6) if wide else inner
        self.setFixedWidth(width)
        pic_h = max_image_h
        if not self._pixmap.isNull():
            pic_h = min(max_image_h, max(80, int(self._pixmap.height() * pic_w / max(1, self._pixmap.width()))))
            dpr = self.devicePixelRatioF()
            small = self._pixmap.scaled(int(pic_w * dpr), int(pic_h * dpr), Qt.AspectRatioMode.KeepAspectRatio,
                                        Qt.TransformationMode.SmoothTransformation)
            small.setDevicePixelRatio(dpr)
            self.picture.setPixmap(small)
        self.picture.setFixedSize(pic_w, pic_h)


def _where(f) -> str:
    """'page 4', or 'supplementary information, page S8'."""
    return f"supplementary information, page {f.page_label}" if f.supplement else f"page {f.page}"

class PlanBridge(QObject):
    """Runs plan requests on Python threads and hands results back to the GUI
    thread via a queued signal. Owned by the main window, so a result that
    arrives after its dialog has closed has somewhere safe to land."""
    _done = Signal(int, object, str)

    def __init__(self, plan_fn: Callable[[FigureCandidate], FigurePlan], parent=None):
        super().__init__(parent)
        self._plan_fn = plan_fn
        self._callbacks: Dict[int, tuple] = {}
        self._next = 0
        self._done.connect(self._deliver)

    def request(self, figure: FigureCandidate, on_success, on_error) -> int:
        self._next += 1
        rid = self._next
        self._callbacks[rid] = (on_success, on_error)

        def work():
            try:
                self._done.emit(rid, self._plan_fn(figure), "")
            except Exception as e:  # PipelineError messages are user-readable already
                self._done.emit(rid, None, str(e) or type(e).__name__)
        threading.Thread(target=work, daemon=True).start()
        return rid

    def cancel(self, rid: int) -> None:
        self._callbacks.pop(rid, None)

    def _deliver(self, rid: int, plan, error: str) -> None:
        callbacks = self._callbacks.pop(rid, None)
        if callbacks:
            (callbacks[0](plan) if plan is not None else callbacks[1](error))


def save_as_you_go(dialog: "FigureReviewDialog", figures_dir) -> None:
    """Each figure the review saves written to `figures_dir` (a run's figures/ folder) at once, where the run's
    finish writes it again and a resume finds it (resume.saved_figures) if the app stops before then."""
    from pathlib import Path

    def write(fig) -> None:
        from parameter_extractor.digitizing.annotate import save_digitized
        try:
            save_digitized(fig, Path(figures_dir))
        except Exception as e:                    # never in the way of the review; the finish writes it again
            from parameter_extractor.gui.error_log import record
            record(f"Couldn't save {getattr(fig, 'figure_id', 'a figure')} as it was digitized: {e}")
    dialog.figure_saved.connect(write)


class FigureReviewDialog(QDialog):
    # how many figures' suggestions were asked, and how many have arrived (the run's timeline shows them)
    suggestions_changed = Signal(int, int)
    # a figure saved (by hand or read automatically), as soon as it is: the opener can write it to disk at once, so
    # a long review lost to a crash keeps what was saved
    figure_saved = Signal(object)
    figure_saved_as = Signal(str, object)     # the same, with the figure's key (figures of several papers)

    def __init__(self, figures: List[FigureCandidate], template_columns: List[str],
                 plan_bridge: Optional[PlanBridge] = None, parent=None, auto_digitize: bool = False,
                 notes: Optional[Dict[str, str]] = None, key: Optional[Callable[[FigureCandidate], str]] = None,
                 papers: Optional[Dict[str, str]] = None, plain: bool = False):
        """`notes`: figure key -> why automatic reading left it out (a finished run's figures offered again,
        gui/unread_review.py), shown with the figure and in its editor. `key`: what tells figures apart (default
        their figure id; figures of several papers repeat ids). `papers`: figure key -> its paper's name, for
        figures of several papers in one review: the overview groups them by paper and choosing can be paused
        (Back to the overview; the overview's Choose the rest goes on). `plain`: figures read for themselves, not for
        a dataset (gui/plot_digitizer.py): no choosing pass (every figure is on the overview), no suggestions, axes
        named instead of assigned to columns."""
        super().__init__(parent)
        self.plain = plain
        self.key = key or (lambda f: f.figure_id)
        self.papers = papers or {}
        # "Digitize easy figures automatically": a chosen figure whose suggestions parse
        # cleanly (digitizing/auto_figure.py) is saved without opening the editor; the others open as usual
        self.auto_digitize = auto_digitize
        self.auto_done: List[str] = []
        self.notes = {k: v for k, v in (notes or {}).items() if v}
        self._auto_reasons: Dict[str, List[str]] = {k: [v] for k, v in self.notes.items()}
        self.setWindowTitle("Figures")
        fit_to_screen(self, 1400, 900)
        self.figures = figures
        self.columns = template_columns
        self.bridge = plan_bridge
        self.digitized: List[DigitizedFigure] = []
        self.skipped: List[str] = []
        self.chosen: List[FigureCandidate] = []      # to digitize, in the order chosen
        self.index = -1                              # pass 1: figure being decided
        self._pass2 = False                          # pass 2: the overview and the editors
        self.current: Optional[FigureCandidate] = None   # pass 2: the figure in the editor (None: the overview)
        self.editor: Optional[DigitizerWidget] = None    # its editor
        self.editors: Dict[str, DigitizerWidget] = {}    # every figure opened, kept until the review ends
        self._saved: Dict[str, DigitizedFigure] = {}     # figure key -> saved (by hand or automatically)
        self._set_aside: set = set()                     # skipped in pass 2 (can be opened again)
        self._plans: Dict[str, tuple] = {}           # figure key -> ("plan", plan) / ("error", message)
        self._plan_requests: Dict[str, int] = {}
        self.clock = FigureClock(self)

        # which paper these figures are from (a queue reviews its papers one after another; set_paper)
        self.paper_line = QLabel(textFormat=Qt.TextFormat.PlainText, wordWrap=True)
        style_own(self.paper_line, "font-weight: 600;")
        self.paper_line.setVisible(False)
        self.header = QLabel()
        self.header.setStyleSheet("font-size: 15px; font-weight: 600;")
        self.bg_status = QLabel()
        mute(self.bg_status)
        self.stack = QStackedWidget()

        # page 0: choose
        decide = QWidget()
        dv = QVBoxLayout(decide)
        self.preview = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setWidget(self.preview)
        dv.addWidget(scroll, 1)
        from parameter_extractor.gui.widgets import ClampedText
        self.caption = ClampedText(lines=4)              # a long caption scrolls (some run on for a page)
        dv.addWidget(self.caption)
        drow = QHBoxLayout()
        self.digitize_btn = QPushButton("Digitize this figure", clicked=self._choose, default=True)
        self.skip_btn = QPushButton("Skip", clicked=self._skip)
        self.skip_rest_btn = QPushButton("Skip all remaining figures", clicked=self._skip_rest)
        # a supplement can hold dozens of figures (pulletikurti2022_SI: 90, mostly NMR spectra)
        self.skip_si_btn = QPushButton("Skip the supplement's figures", clicked=self._skip_supplement)
        self.skip_si_btn.setVisible(any(f.supplement for f in figures))
        # figures of several papers: choosing can be paused, the overview's 'Choose the rest' goes on
        self.pause_btn = QPushButton("Back to the overview", clicked=self._pause_choosing)
        self.pause_btn.setToolTip("Digitize the figures chosen so far; the rest stay to be chosen (the overview's "
                                  "'Choose the rest' comes back here).")
        self.pause_btn.setVisible(bool(self.papers))
        self.skip_paper_btn = QPushButton("Skip the rest of this paper's figures", clicked=self._skip_paper)
        self.skip_paper_btn.setVisible(bool(self.papers))
        drow.addWidget(self.digitize_btn)
        drow.addWidget(self.skip_btn)
        drow.addStretch(1)
        drow.addWidget(self.pause_btn)
        drow.addWidget(self.skip_paper_btn)
        drow.addWidget(self.skip_si_btn)
        drow.addWidget(self.skip_rest_btn)
        dv.addLayout(drow)
        self.choose_hint = QLabel()
        mute(self.choose_hint)
        dv.addWidget(self.choose_hint)
        self.stack.addWidget(decide)

        # page 1: digitize -- one editor per figure opened, kept while the user moves between figures
        self.digitize_page = QWidget()
        self.digitize_layout = QVBoxLayout(self.digitize_page)
        self.digitize_layout.setContentsMargins(0, 0, 0, 0)
        self.editor_stack = QStackedWidget()
        self.digitize_layout.addWidget(self.editor_stack, 1)
        brow = QHBoxLayout()
        self.cancel_digitizing_btn = QPushButton("Skip this figure", clicked=lambda: self._skip_digitizing())
        self.prev_btn = QPushButton("◀", clicked=lambda: self._step(-1))
        self.overview_btn = QPushButton("Back to the overview", clicked=lambda: self.show_overview())
        self.next_btn = QPushButton("▶", clicked=lambda: self._step(1))
        self.save_btn = QPushButton("Save figure data and continue", clicked=lambda: self._save())
        self.overview_btn.setToolTip("All the chosen figures: which have suggestions, which are done. Your work on "
                                     "this figure is kept.")
        brow.addWidget(self.cancel_digitizing_btn)
        brow.addStretch(1)
        for b in (self.prev_btn, self.overview_btn, self.next_btn):
            brow.addWidget(b)
        brow.addStretch(1)
        brow.addWidget(self.save_btn)
        self.digitize_layout.addLayout(brow)
        self.stack.addWidget(self.digitize_page)

        # page 2: the overview (a dashboard of the chosen figures -- which have suggestions,
        # which are done -- that nothing leaves by itself unless asked to)
        self.overview_page = QWidget()
        ov = QVBoxLayout(self.overview_page)
        ov.setContentsMargins(0, 0, 0, 0)
        orow = QHBoxLayout()
        self.overview_summary = QLabel()
        self.overview_summary.setStyleSheet("font-weight: 600;")
        self.open_when_ready = QCheckBox("Open a figure when its suggestions arrive")
        self.open_when_ready.setToolTip("Off: figures whose suggestions arrive are marked here and you open them. "
                                        "On: the first to arrive opens by itself (while this overview is shown).")
        self.open_when_ready.setChecked(QSettings().value(OPEN_WHEN_READY_KEY, False, type=bool))
        self.open_when_ready.toggled.connect(lambda on: QSettings().setValue(OPEN_WHEN_READY_KEY, on))
        orow.addWidget(self.overview_summary, 1)
        orow.addWidget(self.open_when_ready)
        ov.addLayout(orow)
        # figures not chosen or skipped yet (choosing paused): how many, and back to choosing
        self.undecided_bar = QFrame()
        self.undecided_bar.setObjectName("undecidedBar")
        style_own(self.undecided_bar, "QFrame#undecidedBar { border: 1px solid palette(highlight); "
                                      "border-radius: 6px; }")
        ub = QHBoxLayout(self.undecided_bar)
        ub.setContentsMargins(10, 6, 10, 6)
        self.undecided_label = QLabel()
        self.choose_rest_btn = QPushButton("Choose the rest", clicked=self._resume_choosing)
        ub.addWidget(self.undecided_label, 1)
        ub.addWidget(self.choose_rest_btn)
        self.undecided_bar.hide()
        ov.addWidget(self.undecided_bar)
        self.overview_text = QLabel(wordWrap=True)
        mute(self.overview_text)
        ov.addWidget(self.overview_text)
        self.cards_scroll = QScrollArea(widgetResizable=True)
        self.cards_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.cards_host = QWidget()
        self.cards_grid = QGridLayout(self.cards_host)
        self.cards_grid.setSpacing(16)
        self.cards_grid.setContentsMargins(0, 8, 0, 8)
        self.cards_scroll.setWidget(self.cards_host)
        self.cards_scroll.viewport().installEventFilter(self)
        ov.addWidget(self.cards_scroll, 1)
        frow = QHBoxLayout()
        self.finish_note = QLabel()
        mute(self.finish_note)
        self.finish_btn = QPushButton("Finish digitizing", clicked=lambda: self.finish())
        frow.addWidget(self.finish_note, 1)
        frow.addWidget(self.finish_btn)
        ov.addLayout(frow)
        self.stack.addWidget(self.overview_page)
        self.cards: Dict[str, "_FigureCard"] = {}
        self._paper_heads: List[QLabel] = []          # the overview's paper names (figures of several papers)
        self._card_layout = (0, False)

        layout = QVBoxLayout(self)
        layout.addWidget(self.paper_line)
        top = QHBoxLayout()
        top.addWidget(self.header, 1)
        top.addWidget(self.bg_status)
        layout.addLayout(top)
        self.progress_slot = QVBoxLayout()          # the run's steps (attach_progress), under the title
        self.progress_slot.setContentsMargins(0, 0, 0, 4)
        layout.addLayout(self.progress_slot)
        layout.addWidget(self.stack, 1)
        if plain:
            self._pass2 = True
            self.show_overview()
        else:
            self._next()

    def set_paper(self, text: str) -> None:
        """The paper these figures are from, above the title (plain text)."""
        self.paper_line.setText(text)
        self.paper_line.setVisible(bool(text))

    def set_background_status(self, text: str) -> None:
        """Shows how the text extraction running alongside this review is doing."""
        self.bg_status.setText(text)

    def attach_progress(self, widget: QWidget) -> None:
        """The run's steps under the title (run_progress.RunMirror: the main window's step strip, smaller, with
        where the figure suggestions are expected) -- the digitizer covers the main window."""
        self.progress_slot.addWidget(widget)

    def _suggestions_changed(self) -> None:
        self.suggestions_changed.emit(len(self._plans) + len(self._plan_requests), len(self._plans))

    # ---- pass 1: choose ----------------------------------------------------------

    @property
    def figure(self) -> FigureCandidate:
        """The figure on screen: being decided (pass 1) or digitized (pass 2)."""
        if self._pass2:
            return self.current
        return self.figures[self.index]

    def _next(self) -> None:
        self.index += 1
        if self.index >= len(self.figures):
            self._start_pass2()
            return
        f = self.figure
        if f.supplement and f.figure_id in self.skipped:       # 'Skip the supplement's figures'
            self._next()
            return
        self.skip_si_btn.setVisible(any(g.supplement for g in self.figures[self.index:]))
        if self.papers:
            self.set_paper(self.papers.get(self.key(f), ""))
        self.header.setText(f"{f.figure_id} ({_where(f)}) -- figure {self.index + 1} of {len(self.figures)}: "
                            f"digitize or skip?")
        pix = QPixmap(f.crop_image)
        if pix.width() > 1100:
            pix = pix.scaledToWidth(1100, Qt.TransformationMode.SmoothTransformation)
        self.preview.setPixmap(pix)
        note = self.notes.get(self.key(f))
        self.caption.setText((f"Not read automatically: {note}\n\n" if note else "")
                             + "Caption (as read from the PDF): " + re.sub(r" ?[(]cid:[0-9]+[)]", "", f.caption))
        chosen = ", ".join(c.figure_id for c in self.chosen)
        if self.papers:                    # several papers: a count, not the names
            chosen = f"{len(self.chosen)} chosen" if self.chosen else ""
            self.pause_btn.setText("Back to the overview" + (f" ({len(self.chosen)} chosen)" if self.chosen else ""))
        self.choose_hint.setText(
            "Choose for every figure first; the ones you pick to digitize then open one after another"
            + (f" (so far: {chosen})." if chosen else ".")
            + " Skipped figures are left out of the dataset; digitized points are added as extra rows, "
              "marked 'digitized'.")
        self.stack.setCurrentIndex(0)
        self.digitize_btn.setFocus()

    def _choose(self) -> None:
        f = self.figure
        self.chosen.append(f)
        self._request_plan(f)              # prefetch: usually ready by the time the editor opens
        self._next()

    def _skip(self) -> None:
        self.skipped.append(self.figure.figure_id)
        self._next()

    def _skip_supplement(self) -> None:
        """Skip every figure of the supplementary information still to be decided."""
        self.skipped += [f.figure_id for f in self.figures[self.index:] if f.supplement]
        self.index -= 1
        self._next()

    def _skip_paper(self) -> None:
        """Skip the figures still to be decided of the paper on screen (figures of several papers)."""
        paper = self.papers.get(self.key(self.figure))
        i = self.index
        while i < len(self.figures) and self.papers.get(self.key(self.figures[i])) == paper:
            self.skipped.append(self.figures[i].figure_id)
            i += 1
        self.index = i - 1
        self._next()

    def _skip_rest(self) -> None:
        self.skipped += [f.figure_id for f in self.figures[self.index:]]
        self.index = len(self.figures) - 1
        self._next()

    # ---- pass 2: digitize the chosen figures, from the overview ---------------------
    # Each chosen figure has one state (`state`): waiting for its suggestions, ready, couldn't get them, being
    # worked on, digitized (by hand or automatically) or set aside. The overview shows them as cards; an editor
    # opened for a figure is kept until the review ends, so moving between figures loses nothing.

    def _start_pass2(self) -> None:
        if not self.chosen:
            self.accept()
            return
        self._pass2 = True
        if self.auto_digitize:
            for f in self.chosen:
                self._maybe_auto(f)
        self.show_overview()

    def undecided(self) -> List[FigureCandidate]:
        """Figures not chosen or skipped yet (choosing paused with 'Back to the overview')."""
        if not self._pass2 or self.index >= len(self.figures):
            return []
        taken = {self.key(c) for c in self.chosen}
        return [f for f in self.figures[max(self.index, 0):] if self.key(f) not in taken
                and not (f.supplement and f.figure_id in self.skipped)]     # 'Skip the supplement's figures'

    def _pause_choosing(self) -> None:
        """To the overview with the figures chosen so far; the current one and those after it wait."""
        self._pass2 = True
        if self.auto_digitize:
            for f in self.chosen:
                self._maybe_auto(f)
        self.show_overview()

    def _resume_choosing(self) -> None:
        """Back to choosing, from the first figure not decided yet."""
        self.clock.stop()
        self._pass2, self.current, self.editor = False, None, None
        self.index -= 1
        self._next()

    def saved_items(self) -> list:
        """[(key, figure)] of the figures saved, in the order chosen."""
        return [(self.key(f), self._saved[self.key(f)]) for f in self.chosen if self.key(f) in self._saved]

    def state(self, f: FigureCandidate) -> str:
        fid = self.key(f)
        if fid in self._saved:
            return "auto" if fid in self.auto_done else "done"
        if fid in self._set_aside:
            return "skipped"
        ed = self.editors.get(fid)
        if ed is not None and not ed._untouched():
            return "working"
        if self.bridge is None:
            return "todo" if self.plain else "ready"
        kind = self._plans.get(fid, (None,))[0]
        return {"plan": "ready", "error": "error"}.get(kind, "waiting")

    def _done(self, f: FigureCandidate) -> bool:
        return self.state(f) in ("done", "auto", "skipped")

    def show_overview(self) -> None:
        self.clock.stop()
        if self.papers:
            self.set_paper("")
        self.current = None
        self.editor = None
        n_done = sum(self.state(f) in ("done", "auto") for f in self.chosen)
        n_ready = sum(self.state(f) == "ready" for f in self.chosen)
        n_wait = sum(self.state(f) == "waiting" for f in self.chosen)
        self.header.setText(f"Digitize the chosen figures -- {n_done} of {len(self.chosen)} done")
        parts = [f"{n_done} digitized"] + ([f"{n_ready} ready"] if n_ready else []) + \
            ([f"{n_wait} waiting for suggestions"] if n_wait else [])
        self.overview_summary.setText(" · ".join(parts))
        self.overview_text.setText(
            "Open a figure to digitize it. The model suggests each figure's axes, series and conditions; a figure "
            "whose suggestions are in is marked 'Suggestions ready'. They follow the row plan, and on a model server "
            "the step it is answering (the steps above show when). You can start on any figure without them: "
            "suggestions that arrive later are offered with 'Apply suggestions', keeping your calibration and points.")
        left = [f for f in self.chosen if not self._done(f)]
        undecided = self.undecided()
        self.undecided_bar.setVisible(bool(undecided))
        if undecided:
            papers = len({self.papers.get(self.key(f), "") for f in undecided})
            self.undecided_label.setText(f"<b>{len(undecided)} figure(s)</b> of {papers} paper(s) not chosen or "
                                         f"skipped yet.")
        names = [f"{f.figure_id} ({self.papers[self.key(f)]})" if self.papers.get(self.key(f)) else f.figure_id
                 for f in left]
        self.finish_note.setText(
            ("All chosen figures are done." if not left else
             f"{', '.join(names[:6])}{f' and {len(names) - 6} more' if len(names) > 6 else ''} not digitized yet: "
             f"left out of the dataset if you finish now.")
            + (f" The {len(undecided)} not chosen yet are left out too." if undecided else ""))
        self.finish_btn.setDefault(True)
        self._fill_cards()
        self.stack.setCurrentWidget(self.overview_page)

    def _fill_cards(self) -> None:
        for f in self.chosen:
            card = self.cards.get(self.key(f))
            if card is None:
                card = self.cards[self.key(f)] = _FigureCard(f, lambda fid=self.key(f): self.open_figure(fid))
            card.set_state(self.state(f), self._card_detail(f))
        self._lay_out_cards(force=True)

    def _card_detail(self, f: FigureCandidate) -> str:
        fid = self.key(f)
        if fid in self._saved:
            fig = self._saved[fid]
            n = sum(len(s.points) for s in fig.series)
            return f"{n} point(s) in {sum(bool(s.points) for s in fig.series)} series"
        if fid in self.notes:
            return f"Not read automatically: {self.notes[fid]}"
        kind, value = self._plans.get(fid, (None, None))
        if kind == "error":
            return f"No suggestions ({value}); digitize it by hand."
        if kind == "plan" and self._auto_reasons.get(fid):
            return "Not read automatically: " + "; ".join(self._auto_reasons[fid])
        return ""

    def eventFilter(self, obj, event) -> bool:
        if obj is self.cards_scroll.viewport() and event.type() == QEvent.Type.Resize:
            self._lay_out_cards()
        return super().eventFilter(obj, event)

    def _lay_out_cards(self, force: bool = False) -> None:
        """One figure: a wide card (picture beside its details); more: a grid of cards as wide as fits."""
        if not self.cards:
            return
        width = max(300, self.cards_scroll.viewport().width() - 4)
        height = max(260, self.cards_scroll.viewport().height() - 20)
        n = len(self.chosen)
        cols = 1 if n == 1 else max(1, min(n, width // 360))
        if not force and self._card_layout == (cols, width):
            return
        self._card_layout = (cols, width)
        while self.cards_grid.count():
            self.cards_grid.takeAt(0)
        card_w = width if n == 1 else (width - 16 * (cols - 1)) // cols
        for head in self._paper_heads:
            head.hide()                    # at once: deleteLater waits for the event loop
            head.deleteLater()
        self._paper_heads = []
        row = col = 0
        paper = None
        for f in self.chosen:
            card = self.cards[self.key(f)]
            card.fit(card_w, wide=n == 1, max_image_h=min(height - 40, 560) if n == 1 else 240)
            if self.papers and self.papers.get(self.key(f), "") != paper:      # a paper's figures under its name
                paper = self.papers.get(self.key(f), "")
                if col:
                    row, col = row + 1, 0
                head = QLabel(paper, textFormat=Qt.TextFormat.PlainText)
                style_own(head, "font-weight: 600; font-size: 14px; padding-top: 6px;")
                self._paper_heads.append(head)
                self.cards_grid.addWidget(head, row, 0, 1, cols)
                row += 1
            self.cards_grid.addWidget(card, row, col, Qt.AlignmentFlag.AlignTop)
            col += 1
            if col == cols:
                row, col = row + 1, 0
        for c in range(cols):
            self.cards_grid.setColumnStretch(c, 1)
        for r in range(self.cards_grid.rowCount()):
            self.cards_grid.setRowStretch(r, 0)
        self.cards_grid.setRowStretch(row + (1 if col else 0), 1)

    def open_figure(self, figure_id: str) -> None:
        """The figure's editor (made the first time; suggestions applied when in). `figure_id`: its key."""
        f = next(c for c in self.chosen if self.key(c) == figure_id)
        self._set_aside.discard(figure_id)
        self.current = f
        ed = self.editors.get(figure_id)
        if ed is None:
            from parameter_extractor.digitizing.auto_figure import figure_for
            model = self._saved[figure_id].model_copy(deep=True) if figure_id in self._saved else figure_for(f)
            ed = self.editors[figure_id] = DigitizerWidget(model, self.columns, plain=self.plain)
            self.editor_stack.addWidget(ed)
            if figure_id in self._saved:
                ed.suggestion_label.setText("Read automatically from the suggestions; check it, change what's "
                                            "wrong and save again." if figure_id in self.auto_done else
                                            "Saved; change what you like and save again.")
            elif figure_id in self._plans:
                self._apply_plan(figure_id)
            elif self.bridge is not None:
                self._request_plan(f)
                ed.suggestion_label.setText(
                    "Getting suggestions for the axes and series from the figure and caption... You can start "
                    "calibrating; when they arrive, 'Apply suggestions' fills in the axes columns and series and "
                    "keeps your calibration and points. (They follow the row plan; the steps above show when "
                    "they're expected.)")
        self.editor = ed
        self.editor_stack.setCurrentWidget(ed)
        if self.papers:
            self.set_paper(self.papers.get(figure_id, ""))
        self.clock.start(figure_id)
        i = self.chosen.index(f)
        self.header.setText(f"Digitizing {f.figure_id} ({_where(f)}) -- {i + 1} of {len(self.chosen)}"
                            + ("" if self.plain else " chosen"))
        prev, nxt = (self.chosen[i - 1] if i > 0 else None), (self.chosen[i + 1] if i + 1 < len(self.chosen) else None)
        self.prev_btn.setText(f"◀  {prev.figure_id}" if prev else "◀")
        self.next_btn.setText(f"{nxt.figure_id}  ▶" if nxt else "▶")
        self.prev_btn.setEnabled(prev is not None)
        self.next_btn.setEnabled(nxt is not None)
        self.save_btn.setDefault(True)
        self.stack.setCurrentWidget(self.digitize_page)

    def _step(self, by: int) -> None:
        i = self.chosen.index(self.current) + by
        if 0 <= i < len(self.chosen):
            self.open_figure(self.key(self.chosen[i]))

    def _after(self) -> None:
        """After saving or skipping a figure: the next one not done whose suggestions are in (after this one, then
        from the start); else the overview."""
        i = self.chosen.index(self.current)
        order = self.chosen[i + 1:] + self.chosen[:i]
        nxt = next((f for f in order if not self._done(f) and self.state(f) in ("ready", "error", "working", "todo")), None)
        if nxt is not None:
            self.open_figure(self.key(nxt))
        else:
            self.show_overview()

    def _skip_digitizing(self) -> None:
        self._set_aside.add(self.key(self.current))
        self._after()

    def finish(self) -> None:
        """Out of the review: the figures not saved are left out (a figure with unsaved points asks first)."""
        unsaved = [f.figure_id for f in self.chosen if self.state(f) == "working"]
        if unsaved and QMessageBox.question(
                self, "Finish digitizing?",
                f"{', '.join(unsaved)} {'has' if len(unsaved) == 1 else 'have'} points that aren't saved; they'll "
                f"{'not be saved' if self.plain else 'be left out of the dataset'}. Finish anyway?") \
                != QMessageBox.StandardButton.Yes:
            return
        self._close_pass2()
        self.accept()

    def _close_pass2(self) -> None:
        self.clock.stop()
        self.digitized = [self._saved[self.key(f)] for f in self.chosen if self.key(f) in self._saved]
        self.skipped += [f.figure_id for f in self.chosen if self.key(f) not in self._saved]
        for ed in self.editors.values():
            ed.deleteLater()
        self.editors.clear()
        self.editor = None

    def reject(self) -> None:
        """Closing the window = skip whatever hasn't been decided or digitized yet
        (figures already saved are kept)."""
        taken = {self.key(c) for c in self.chosen}
        if not self._pass2:                  # what was still to be chosen (a figure saved before is kept)
            self.skipped += [f.figure_id for f in self.figures[max(self.index, 0):] if self.key(f) not in taken]
        self._close_pass2()
        for rid in self._plan_requests.values():
            if self.bridge is not None:
                self.bridge.cancel(rid)
        super().reject()

    def _request_plan(self, f: FigureCandidate) -> None:
        if self.bridge is None or self.key(f) in self._plan_requests:
            return

        def done(kind, value, fid=self.key(f)):
            self._plans[fid] = (kind, value)
            self._plan_requests.pop(fid, None)
            self._suggestions_changed()
            if not self._pass2:
                return
            fig = next((c for c in self.chosen if self.key(c) == fid), None)
            if fig is None:
                return
            if fid in self.editors:
                self._apply_plan(fid)
            elif kind == "plan" and self.auto_digitize:
                self._maybe_auto(fig)
            if self.stack.currentWidget() is self.overview_page:
                if self.open_when_ready.isChecked() and not self._done(fig):
                    self.open_figure(fid)
                else:
                    self.show_overview()          # its card: 'Suggestions ready'
        self._plan_requests[self.key(f)] = self.bridge.request(
            f, lambda plan: done("plan", plan), lambda msg: done("error", msg))
        self._suggestions_changed()

    def _apply_plan(self, figure_id: str) -> None:
        ed = self.editors[figure_id]
        kind, value = self._plans[figure_id]
        (ed.offer_plan(value) if kind == "plan" else ed.show_plan_error(value))
        reasons = self._auto_reasons.get(figure_id)
        if reasons:
            ed.suggestion_label.setText(
                "Not digitized automatically: " + "; ".join(reasons) + ".\n\n" + ed.suggestion_label.text())

    def _maybe_auto(self, f: FigureCandidate) -> None:
        """'Digitize easy figures automatically': a figure not opened yet whose suggestions read cleanly is saved."""
        fid = self.key(f)
        plan = self._plans.get(fid)
        if plan and plan[0] == "plan" and fid not in self.editors and fid not in self._saved \
                and fid not in self._auto_reasons:
            self._try_auto(f, plan[1])

    def _try_auto(self, f: FigureCandidate, plan) -> bool:
        """Digitize a figure from its suggestions alone; True (saved, editor skipped) when it's easy."""
        from parameter_extractor.digitizing.auto_figure import auto_digitize, figure_for
        try:
            result = auto_digitize(figure_for(f), plan)
        except Exception as e:                    # never in the way of digitizing by hand
            self._auto_reasons[self.key(f)] = [f"automatic parsing failed ({e})"]
            return False
        if not result.easy:
            self._auto_reasons[self.key(f)] = result.reasons
            return False
        self._saved[self.key(f)] = result.figure
        self.auto_done.append(self.key(f))
        self.figure_saved.emit(result.figure)
        self.figure_saved_as.emit(self.key(f), result.figure)
        return True

    def problems(self) -> List[str]:
        """What would stop the clicked points from becoming rows."""
        fig = self.editor.fig
        issues = []
        for s in fig.series:
            if not s.points:
                continue
            panel = fig.panels[s.panel]
            if read_values(panel, s.points[0].px, s.points[0].py) is None:
                issues.append(f"'{s.label}': its axes ('{panel.name}') aren't fully calibrated.")
            elif not self.plain and not (panel.x.column or panel.y.column or s.y_column):
                issues.append(f"'{s.label}': neither axis of '{panel.name}' is assigned to a column.")
        if not any(s.points for s in fig.series):
            issues.append("No points have been clicked yet.")
        from parameter_extractor.ingestion.figure_rows import convert_condition
        for s in ([] if self.plain else fig.series):
            for c in s.conditions:
                _, _, problem = convert_condition(c)
                if problem and s.points:
                    issues.append(f"'{s.label}': condition {c.column or '(no column)'} -- {problem}.")
        return issues

    def _save(self, confirm: bool = True) -> None:
        issues = self.problems()
        if issues and confirm:
            answer = QMessageBox.question(
                self, "Save anyway?",
                "Some of this figure's data can't be used yet:\n\n- " + "\n- ".join(issues)
                + ("\n\nThose series will be left out of the figure's files." if self.plain else
                   "\n\nThose series will be left out of the dataset.") + " Save anyway?")
            if answer != QMessageBox.StandardButton.Yes:
                return
        fid = self.key(self.current)
        fig = self._saved[fid] = self.editor.fig
        fig.time_open_s, fig.time_active_s = self.clock.times(fid)
        if fid in self.auto_done:                # checked and saved by hand: the user's now
            self.auto_done.remove(fid)
        self.figure_saved.emit(fig)
        self.figure_saved_as.emit(fid, fig)
        self._after()
