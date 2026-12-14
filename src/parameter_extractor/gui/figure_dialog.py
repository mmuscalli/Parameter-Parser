"""
Figure review, in two passes (the user, 2026-10-15):

  1. choose: each figure the PDF contains is shown in turn -- Skip or Digitize;
  2. digitize: then the chosen figures open in the digitizer, one after another.

Digitized figures come back as DigitizedFigure objects for pipeline.finish();
skipped ones never reach the dataset.

Suggestions (pipeline.plan_figure, one API call) are requested only for
figures the user chooses to digitize -- as soon as they're chosen, on a
background thread, so they're often ready by the time that figure's editor
opens. Pass 2 opens first the chosen figures whose suggestions have arrived;
when none has, it waits on a page of its own (the run's steps above it) and
opens the editor when they come -- or at once with "Start without
suggestions" (the user, 2026-12-13: on slow local models the editor sat open for
minutes, and work done before the suggestions was mostly replaced).
"""
from __future__ import annotations
import re
import threading
from typing import Callable, Dict, List, Optional

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea,
                               QStackedWidget, QVBoxLayout, QWidget)

from parameter_extractor.gui.widgets import fit_to_screen  # noqa: E402

from parameter_extractor.digitizing.calibration import read_values
from parameter_extractor.schemas.figures import DigitizedFigure, FigureCandidate, FigurePlan
from parameter_extractor.gui.digitizer import DigitizerWidget

# plan_requester(figure, on_success(plan), on_error(message)) -- called on the GUI
# thread; must deliver the callbacks on the GUI thread too (see PlanBridge).
PlanRequester = Callable[[FigureCandidate, Callable[[FigurePlan], None], Callable[[str], None]], None]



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


class FigureReviewDialog(QDialog):
    # how many figures' suggestions were asked, and how many have arrived (the run's timeline shows them)
    suggestions_changed = Signal(int, int)

    def __init__(self, figures: List[FigureCandidate], template_columns: List[str],
                 plan_bridge: Optional[PlanBridge] = None, parent=None, auto_digitize: bool = False,
                 notes: Optional[Dict[str, str]] = None):
        """`notes`: figure id -> why automatic reading left it out (a finished run's figures offered again,
        gui/unread_review.py), shown with the figure and in its editor."""
        super().__init__(parent)
        # "Digitize easy figures automatically" (the user, 2026-11-03): a chosen figure whose suggestions parse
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
        self.digitize_index = -1                     # pass 2: position in `chosen`
        self.editor: Optional[DigitizerWidget] = None
        self._plans: Dict[str, tuple] = {}           # figure_id -> ("plan", plan) / ("error", message)
        self._plan_requests: Dict[str, int] = {}

        self.header = QLabel()
        self.header.setStyleSheet("font-size: 15px; font-weight: 600;")
        self.bg_status = QLabel()
        self.bg_status.setStyleSheet("color: palette(placeholder-text);")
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
        drow.addWidget(self.digitize_btn)
        drow.addWidget(self.skip_btn)
        drow.addStretch(1)
        drow.addWidget(self.skip_si_btn)
        drow.addWidget(self.skip_rest_btn)
        dv.addLayout(drow)
        self.choose_hint = QLabel()
        self.choose_hint.setStyleSheet("color: palette(placeholder-text);")
        dv.addWidget(self.choose_hint)
        self.stack.addWidget(decide)

        # page 1: digitize (editor inserted per figure)
        self.digitize_page = QWidget()
        self.digitize_layout = QVBoxLayout(self.digitize_page)
        self.digitize_layout.setContentsMargins(0, 0, 0, 0)
        brow = QHBoxLayout()
        self.cancel_digitizing_btn = QPushButton("Skip this figure", clicked=self._skip_digitizing)
        self.save_btn = QPushButton("Save figure data and continue", clicked=lambda: self._save())
        brow.addWidget(self.cancel_digitizing_btn)
        brow.addStretch(1)
        brow.addWidget(self.save_btn)
        self.digitize_layout.addLayout(brow)     # the editor is inserted above this per figure
        self.stack.addWidget(self.digitize_page)

        # page 2: waiting for suggestions (pass 2, when no chosen figure's have arrived)
        self.wait_page = QWidget()
        outer = QHBoxLayout(self.wait_page)
        column = QWidget()
        column.setMaximumWidth(720)
        outer.addStretch(1)
        outer.addWidget(column, 10)
        outer.addStretch(1)
        wv = QVBoxLayout(column)
        wv.addStretch(1)
        self.wait_title = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.wait_title.setStyleSheet("font-size: 15px; font-weight: 600;")
        self.wait_text = QLabel(alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        self.wait_list = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.wait_list.setStyleSheet("color: palette(placeholder-text);")
        self.wait_thumbs = QHBoxLayout()           # the figures still to digitize, small
        self.wait_thumbs.setSpacing(14)
        for w in (self.wait_title, self.wait_text):
            wv.addWidget(w)
        wv.addSpacing(10)
        wv.addLayout(self.wait_thumbs)
        wv.addWidget(self.wait_list)
        wrow = QHBoxLayout()
        self.wait_skip_btn = QPushButton("Skip this figure", clicked=self._skip_digitizing)
        self.start_now_btn = QPushButton("Start without suggestions", clicked=lambda: self._start_digitizing())
        wrow.addStretch(1)
        wrow.addWidget(self.wait_skip_btn)
        wrow.addWidget(self.start_now_btn)
        wrow.addStretch(1)
        wv.addSpacing(8)
        wv.addLayout(wrow)
        wv.addStretch(2)
        self.stack.addWidget(self.wait_page)

        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(self.header, 1)
        top.addWidget(self.bg_status)
        layout.addLayout(top)
        self.progress_slot = QVBoxLayout()          # the run's steps (attach_progress), under the title
        self.progress_slot.setContentsMargins(0, 0, 0, 4)
        layout.addLayout(self.progress_slot)
        layout.addWidget(self.stack, 1)
        self._next()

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
        if self.digitize_index >= 0:
            return self.chosen[self.digitize_index]
        return self.figures[self.index]

    def _next(self) -> None:
        self.index += 1
        if self.index >= len(self.figures):
            self._next_to_digitize()
            return
        f = self.figure
        if f.supplement and f.figure_id in self.skipped:       # 'Skip the supplement's figures'
            self._next()
            return
        self.skip_si_btn.setVisible(any(g.supplement for g in self.figures[self.index:]))
        self.header.setText(f"{f.figure_id} ({_where(f)}) -- figure {self.index + 1} of {len(self.figures)}: "
                            f"digitize or skip?")
        pix = QPixmap(f.crop_image)
        if pix.width() > 1100:
            pix = pix.scaledToWidth(1100, Qt.TransformationMode.SmoothTransformation)
        self.preview.setPixmap(pix)
        note = self.notes.get(f.figure_id)
        self.caption.setText((f"Not read automatically: {note}\n\n" if note else "")
                             + "Caption (as read from the PDF): " + re.sub(r" ?[(]cid:[0-9]+[)]", "", f.caption))
        chosen = ", ".join(c.figure_id for c in self.chosen)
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

    def _skip_rest(self) -> None:
        self.skipped += [f.figure_id for f in self.figures[self.index:]]
        self.index = len(self.figures) - 1
        self._next()

    # ---- pass 2: digitize the chosen figures ---------------------------------------

    def _next_to_digitize(self) -> None:
        self._drop_editor()
        self.digitize_index += 1
        if self.digitize_index >= len(self.chosen):
            self.accept()
            return
        ready = next((i for i in range(self.digitize_index, len(self.chosen)) if self._has_plan(self.chosen[i])),
                     None)
        if ready is not None:                     # suggestions in: that figure first, the others keep their order
            self.chosen.insert(self.digitize_index, self.chosen.pop(ready))
            self._start_digitizing()
        else:
            self._show_waiting()

    def _has_plan(self, f: FigureCandidate) -> bool:
        """Its suggestions (or why there are none) have arrived -- or none are coming (no bridge)."""
        return self.bridge is None or f.figure_id in self._plans

    @property
    def waiting(self) -> bool:
        return self.digitize_index >= 0 and self.editor is None and self.stack.currentWidget() is self.wait_page

    def _show_waiting(self) -> None:
        f = self.figure
        self._request_plan(f)                     # asked when chosen; again only if it never was
        self.header.setText(f"Waiting for suggestions -- {len(self.chosen) - self.digitize_index} of "
                            f"{len(self.chosen)} chosen figure(s) to go")
        self.wait_title.setText("Waiting for the figure suggestions")
        self.wait_text.setText(
            "The model suggests each figure's axes, series and conditions; the editor opens by itself when the "
            "first of them arrives (whichever figure that is). The steps above show when they're expected: they "
            "follow the row plan, and on a model server the step it is answering.\n\nOr start on "
            f"{f.figure_id} now and fill those in yourself -- suggestions that arrive later are offered with "
            "'Apply suggestions', keeping your calibration and points.")
        rest = self.chosen[self.digitize_index:]
        self.wait_list.setText("Still to digitize: " + ", ".join(
            c.figure_id + (" (ready)" if self._has_plan(c) else "") for c in rest))
        while self.wait_thumbs.count():
            item = self.wait_thumbs.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.wait_thumbs.addStretch(1)
        for c in rest[:5]:
            pic = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
            pix = QPixmap(c.crop_image)
            if not pix.isNull():
                dpr = self.devicePixelRatioF()            # sharp on a Retina screen
                small = pix.scaled(int(150 * dpr), int(110 * dpr), Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
                small.setDevicePixelRatio(dpr)
                pic.setPixmap(small)
            name = QLabel(c.figure_id, alignment=Qt.AlignmentFlag.AlignCenter)
            name.setStyleSheet("color: palette(placeholder-text);")
            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.addWidget(pic)
            bl.addWidget(name)
            self.wait_thumbs.addWidget(box)
        self.wait_thumbs.addStretch(1)
        self.start_now_btn.setText(f"Start {f.figure_id} without suggestions")
        self.stack.setCurrentWidget(self.wait_page)
        self.start_now_btn.setFocus()

    def _skip_digitizing(self) -> None:
        self.skipped.append(self.figure.figure_id)
        self._next_to_digitize()

    def reject(self) -> None:
        """Closing the window = skip whatever hasn't been decided or digitized yet
        (figures already saved are kept)."""
        if self.digitize_index < 0:
            self.skipped += [f.figure_id for f in self.figures[max(self.index, 0):]]
            self.skipped += [c.figure_id for c in self.chosen]
        else:
            self.skipped += [c.figure_id for c in self.chosen[self.digitize_index:]]
        self._drop_editor()
        for rid in self._plan_requests.values():
            if self.bridge is not None:
                self.bridge.cancel(rid)
        super().reject()

    def _request_plan(self, f: FigureCandidate) -> None:
        if self.bridge is None or f.figure_id in self._plan_requests:
            return

        def done(kind, value, fid=f.figure_id):
            self._plans[fid] = (kind, value)
            self._plan_requests.pop(fid, None)
            self._suggestions_changed()
            if self.waiting:                      # the first to arrive opens
                i = next((i for i in range(self.digitize_index, len(self.chosen))
                          if self.chosen[i].figure_id == fid), None)
                if i is not None:
                    self.chosen.insert(self.digitize_index, self.chosen.pop(i))
                    self._start_digitizing()
                return
            if self.editor is not None and self.editor.fig.figure_id == fid:
                if kind == "plan" and self.auto_digitize and self.editor._untouched() \
                        and fid not in self._auto_reasons and self._try_auto(self.figure, value):
                    self._next_to_digitize()
                    return
                self._apply_plan(fid)
        self._plan_requests[f.figure_id] = self.bridge.request(
            f, lambda plan: done("plan", plan), lambda msg: done("error", msg))
        self._suggestions_changed()

    def _apply_plan(self, figure_id: str) -> None:
        kind, value = self._plans[figure_id]
        (self.editor.offer_plan(value) if kind == "plan" else self.editor.show_plan_error(value))
        reasons = self._auto_reasons.get(figure_id)
        if reasons:
            self.editor.suggestion_label.setText(
                "Not digitized automatically: " + "; ".join(reasons) + ".\n\n" + self.editor.suggestion_label.text())

    def _try_auto(self, f: FigureCandidate, plan) -> bool:
        """Digitize a figure from its suggestions alone; True (saved, editor skipped) when it's easy."""
        from parameter_extractor.digitizing.auto_figure import auto_digitize, figure_for
        try:
            result = auto_digitize(figure_for(f), plan)
        except Exception as e:                    # never in the way of digitizing by hand
            self._auto_reasons[f.figure_id] = [f"automatic parsing failed ({e})"]
            return False
        if not result.easy:
            self._auto_reasons[f.figure_id] = result.reasons
            return False
        self.digitized.append(result.figure)
        self.auto_done.append(f.figure_id)
        return True

    def _start_digitizing(self) -> None:
        f = self.figure
        self.header.setText(f"Digitizing {f.figure_id} ({_where(f)}) -- {self.digitize_index + 1} of "
                            f"{len(self.chosen)} chosen")
        plan = self._plans.get(f.figure_id)
        if self.auto_digitize and plan and plan[0] == "plan" and f.figure_id not in self._auto_reasons \
                and self._try_auto(f, plan[1]):
            self._next_to_digitize()
            return
        from parameter_extractor.digitizing.auto_figure import figure_for
        model = figure_for(f)
        self.editor = DigitizerWidget(model, self.columns)
        self.digitize_layout.insertWidget(0, self.editor, 1)
        self.stack.setCurrentIndex(1)
        if f.figure_id in self._plans:
            self._apply_plan(f.figure_id)
        elif self.bridge is not None:
            self._request_plan(f)
            self.editor.suggestion_label.setText(
                "Getting suggestions for the axes and series from the figure and caption... You can "
                "start calibrating; when they arrive, 'Apply suggestions' fills in the axes columns and series "
                "and keeps your calibration and points. (They follow the row plan; the steps above show when "
                "they're expected.)")

    def _drop_editor(self) -> None:
        if self.editor is not None:
            self.digitize_layout.removeWidget(self.editor)
            self.editor.deleteLater()
            self.editor = None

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
            elif not (panel.x.column or panel.y.column or s.y_column):
                issues.append(f"'{s.label}': neither axis of '{panel.name}' is assigned to a column.")
        if not any(s.points for s in fig.series):
            issues.append("No points have been clicked yet.")
        from parameter_extractor.ingestion.figure_rows import convert_condition
        for s in fig.series:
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
                + "\n\nThose series will be left out of the dataset. Save anyway?")
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.digitized.append(self.editor.fig)
        self._next_to_digitize()
