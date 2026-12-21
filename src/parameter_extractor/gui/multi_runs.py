"""
The main window's runs over several papers, or for a few parameters (one search page instead of
the Focused search and Paper queue windows). Controllers, not windows: they report to the main window's status line,
progress bar and Papers list.

- FocusedRun: some parameters unticked -> focused_search.run_focused_search over the papers on a background thread;
  results in the "Search results" tab (one row per paper and object, a column per parameter, as
  focused_results.csv).
- QueueRun: a full extraction of several papers -> paper_queue.PaperQueue: each paper read first, its figures joining
  ONE figure overview for the whole queue (grouped by paper) while the extraction carries on, then (optionally) the
  papers' new-variable review, then one combined CSV. "Don't stop for figures": nobody is asked (simple plots read
  automatically with that option on, the rest left for afterwards).
"""
from __future__ import annotations
import threading
import traceback
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot
from PySide6.QtWidgets import QApplication, QTableWidgetItem

from parameter_extractor.errors import PipelineError, RunCancelledError
from parameter_extractor.pricing import format_usd
from parameter_extractor.wording import counted

FOCUSED_STATUS = {"found": "Found", "not found": "Not reported", "not mentioned": "Not mentioned (no API call)",
                  "error": "Couldn't search"}
QUEUE_STATUS = {"waiting": "Waiting", "reading": "Reading", "extracting": "Extracting", "extracted": "Extracted",
                "finished": "Done", "failed": "Failed", "cancelled": "Cancelled"}


# ---- focused search -------------------------------------------------------------------------------------------

class FocusedWorker(QObject):
    progress = Signal(int, int, str)
    succeeded = Signal(object)          # focused_search.FocusedRun
    failed = Signal(str)
    cancelled = Signal()
    done = Signal()

    def __init__(self, items, columns, config, search_words, whole_paper, whole_tables=True, plan_rows=None,
                 check_every=False):
        super().__init__()
        self.args = (items, columns, config, search_words, whole_paper, whole_tables, plan_rows, check_every)
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    @Slot()
    def run(self) -> None:
        from parameter_extractor.focused_search import run_focused_search
        from parameter_extractor.gui.error_log import record
        items, columns, config, words, whole, tables, plan, check_every = self.args
        try:
            run = run_focused_search(items, columns, config, search_words=words, whole_paper=whole, whole_tables=tables,
                                     plan_rows=plan, on_progress=self.progress.emit, cancel_event=self._cancel,
                                     check_every=check_every)
        except RunCancelledError:
            self.cancelled.emit()
        except PipelineError as e:
            self.failed.emit(str(e))
        except Exception as e:
            path = record(traceback.format_exc(), None)
            self.failed.emit(f"Unexpected error ({type(e).__name__}): {e}\n\nDetails saved to:\n{path}")
        else:
            self.succeeded.emit(run)
        finally:
            self.done.emit()


class FocusedRun(QObject):
    finished = Signal()

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.result = None
        self._thread: Optional[QThread] = None
        self._worker: Optional[FocusedWorker] = None

    @property
    def running(self) -> bool:
        return self._thread is not None

    def start(self, items, columns, config, words, whole_paper, whole_tables, plan_rows, check_every=False) -> None:
        m = self.main
        self._worker = FocusedWorker(items, columns, config, words, whole_paper, whole_tables, plan_rows, check_every)
        self._thread = QThread(self)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self._on_progress)
        self._worker.succeeded.connect(self._on_succeeded)
        self._worker.failed.connect(lambda msg: m.report_failure("Search failed", msg))
        self._worker.cancelled.connect(lambda: m.status.setText("Cancelled."))
        self._worker.done.connect(self._on_done)
        m.progress.setRange(0, max(len(items), 1))
        m.progress.setValue(0)
        m.progress.setActive(True)
        m.run_view.stop()
        m.queue_view.stop()
        m.status.setText(f"Searching {len(items)} paper(s) for {', '.join(columns)}…")
        self._thread.start()

    def cancel(self) -> None:
        if self._worker:
            self._worker.cancel()
            self.main.status.setText("Cancelling -- papers already being read finish first…")

    def _on_progress(self, done: int, total: int, message: str) -> None:
        self.main.progress.setRange(0, max(total, 1))
        self.main.progress.setValue(done)
        self.main.status.setText(f"{done} of {total}: {message}")

    def _on_succeeded(self, run) -> None:
        from parameter_extractor import packs
        from parameter_extractor.focused_search import cell_text, result_columns, value_tip, wide_rows
        self.result = run
        m, table = self.main, self.main.search_table
        columns = result_columns(run.params, run.outcomes)
        rows = wide_rows(run.outcomes)
        units = packs.current().manifest.units          # the searched pack's set / row words
        headers = ["Paper", units.get("set", "set").capitalize(), units.get("sample", "sample").capitalize(),
                   "Result"] + [name + (f" [{p.unit}]" if part == "value" and p.unit else "")
                                for name, p, part in columns] + ["Read from"]
        table.clear()
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        for c, (name, p, part) in enumerate(columns, start=4):
            table.horizontalHeaderItem(c).setToolTip(p.description)
        table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            o = row.outcome
            result = FOCUSED_STATUS.get(o.status, o.status)
            fixed = [(o.reference or o.title or o.paper, "\n".join(x for x in (o.reference, o.item, o.title) if x)),
                     (row.set, row.set), (row.obj, row.obj), (result, o.message or result)]
            for c, (text, tip) in enumerate(fixed):
                item = QTableWidgetItem(str(text))
                item.setToolTip(tip)
                table.setItem(r, c, item)
            for c, (name, p, part) in enumerate(columns, start=4):
                values = row.cells.get(p.column, [])
                item = QTableWidgetItem(cell_text(values, p, part))
                if values:
                    item.setToolTip(value_tip(values))
                table.setItem(r, c, item)
            item = QTableWidgetItem(o.read_from)
            item.setToolTip(o.read_from)
            table.setItem(r, len(headers) - 1, item)
        table.resizeColumnsToContents()
        for c in range(table.columnCount()):
            table.setColumnWidth(c, min(table.columnWidth(c), 260))
        # each paper's own outcome in the Papers list
        by_item = {}
        for o in run.outcomes:
            by_item.setdefault(o.item, FOCUSED_STATUS.get(o.status, o.status))
        for r, item in enumerate(m.papers.items()):
            m.papers.set_status(r, by_item.get(str(item), ""))
        counts = {}
        for o in run.outcomes:
            key = FOCUSED_STATUS.get(o.status, o.status)
            counts[key] = counts.get(key, 0) + 1
        m.status.setText(f"Done: {', '.join(f'{n} {s.lower()}' for s, n in counts.items())}. Estimated cost "
                         f"{format_usd(run.cost_usd)}. Saved to {run.out_dir}")
        m.show_search_results(run)

    def failed_items(self) -> list:
        from parameter_extractor.ingestion.arxiv_source import PaperRef
        failed = [o for o in self.result.outcomes if o.status == "error"] if self.result else []
        return [Path(o.item) if o.item.lower().endswith(".pdf") else PaperRef(o.item, o.reference) for o in failed]

    def _on_done(self) -> None:
        self._thread.quit()
        self._thread.wait()
        self._thread, self._worker = None, None
        self.finished.emit()


# ---- paper queue ------------------------------------------------------------------------------------------------

class _Relay(QObject):
    """Queue events come from worker threads; this hands them to the window's thread."""
    changed = Signal(object)
    event = Signal(object, object)       # (paper, its ProgressEvent)
    note = Signal(str)                   # a status line, from the thread that builds the datasets
    gathered = Signal(object)            # [(paper, what its review would ask)], for the review window
    built = Signal(object)               # the queue's combined files (write_combined), or the error that stopped it


def again_words(n: int, rebuild: bool) -> str:
    """What a rebuilt or resumed run is doing, in words (it looks like a new run otherwise)."""
    if rebuild:
        return (f"Rebuilding {n} paper(s) from their saved answers: nothing is sent to the model and it costs "
                f"nothing; the datasets are written to a new folder.")
    return (f"Resuming {n} paper(s): their saved answers are reused; only the steps that didn't finish are asked "
            f"(and billed).")


class QueueRun(QObject):
    finished = Signal()

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.queue = None
        self.summary: Optional[dict] = None
        self._review = None                      # the figure overview open now (every paper's figures)
        self._in_review: list = []               # the papers whose figures are on it
        self._fig_keys: dict = {}                # id(figure) -> its key there ('<paper number>/<figure id>')
        self._fig_paper: dict = {}               # figure key -> its paper
        self.skip_remaining_figures = False
        self._finishing = False
        self._review_variables_at_end = True
        self._figure_pool = None                 # automatic reading of papers' figures when nobody reviews them
        self._reading_figures: set = set()       # those papers (ids), while it runs
        self._relay = _Relay()
        self._relay.changed.connect(self._paper_changed)
        self._relay.event.connect(lambda paper, e: self.main.queue_view.event_in(paper, e))
        self._relay.note.connect(lambda text: self.main.status.setText(text))
        self._relay.gathered.connect(self._review_all)
        self._relay.built.connect(self._built)
        self._build_thread = None
        self._timer = QTimer(self, interval=700, timeout=self._tick)

    @property
    def running(self) -> bool:
        return self.queue is not None and not self.summary

    def start(self, items, config, review_figures: bool, review_variables: bool, resume_from=None,
              rebuild: bool = False) -> None:
        """`resume_from`: an earlier queue's folder (resume / rebuild, resume.py): its papers, reusing their answers."""
        from parameter_extractor.paper_queue import PaperQueue
        from parameter_extractor.reading_workers import DEFAULT_WORKERS
        m = self.main
        self.summary, self._finishing = None, False
        self.skip_remaining_figures = not review_figures
        self._review_variables_at_end = review_variables
        self.queue = PaperQueue(items, config, on_change=self._relay.changed.emit, on_event=self._relay.event.emit,
                                resume_from=resume_from, rebuild=rebuild,
                                # papers read in worker processes: the window's frames stay on time meanwhile
                                reading_workers=DEFAULT_WORKERS)
        for paper in self.queue.papers:
            self._paper_changed(paper)
        m.progress.setRange(0, len(self.queue.papers))
        m.progress.setValue(0)
        m.progress.setActive(True)
        m.run_view.stop()
        from parameter_extractor import packs
        n = len(self.queue.papers)
        words = again_words(n, rebuild) if resume_from else ""
        m.queue_view.start(self.queue, packs.current(), note=words)
        if resume_from:
            m.mode_label.setText(("Rebuilding" if rebuild else "Resuming") + f" {n} paper(s) -- "
                                 + ("nothing sent, no cost" if rebuild else "saved answers reused"))
        m.status.setText(words or f"Reading {n} paper(s)…")
        self.queue.start()
        self._timer.start()

    def show_saved(self, saved) -> None:
        """An earlier queue read back from its folder (paper_queue.saved_queue): shown as a queue that has just
        ended -- each paper's status in the Papers list, its results when selected."""
        self.queue, self.summary, self._finishing = saved, {"opened": str(saved.out_dir)}, False
        for paper in saved.papers:
            self._paper_changed(paper)

    def cancel(self) -> None:
        if self.queue is not None and not self.summary:
            self.queue.cancel()
            self.main.status.setText("Cancelling -- steps already running finish first…")

    def skip_figures(self) -> None:
        self.skip_remaining_figures = True

    def _row_of(self, paper) -> int:
        """The paper's row in the Papers list (the queue folds supplements into their papers and drops repeats,
        so positions can differ)."""
        rows = {str(item): r for r, item in enumerate(self.main.papers.items())}
        return rows.get(str(paper.item), self.queue.papers.index(paper))

    def _paper_changed(self, paper) -> None:
        if self.queue is None or paper not in self.queue.papers:
            return
        self.main.queue_view.paper_changed(paper)
        figures = paper.figures
        fig_text = ("" if not figures else f", {len(paper.digitized)}/{len(figures)} figures digitized"
                    if paper.figures_reviewed else f", reading {len(figures)} figures automatically"
                    if id(paper) in self._reading_figures else f", {len(figures)} figures to review")
        rows = f", {counted(len(paper.result.rows), 'row')}" if paper.result is not None else ""
        status = QUEUE_STATUS.get(paper.status, paper.status) + rows + fig_text
        self.main.papers.set_status(self._row_of(paper), status, paper.error or paper.step or status)
        done = sum(p.status in ("finished", "failed", "cancelled", "extracted") for p in self.queue.papers)
        self.main.progress.setValue(done)

    def _ready_for_review(self) -> list:
        """Papers read whose figures aren't on the overview yet, in the list's order (a paper still being read
        holds back the ones after it, so the overview keeps the list's order)."""
        out = []
        for paper in self.queue.papers:
            if paper.extraction is None and paper.status in ("waiting", "reading"):
                break
            if paper.extraction is not None and paper.figures and not paper.figures_reviewed \
                    and paper not in self._in_review and id(paper) not in self._reading_figures \
                    and paper.status not in ("failed", "cancelled"):
                out.append(paper)
        return out

    def _tick(self) -> None:
        """Every 0.7 s: the papers just read onto the figure overview, or -- when everything is extracted and
        reviewed -- assemble."""
        if self.queue is None or self._finishing:
            return
        if self.skip_remaining_figures:
            for paper in self.queue.papers:
                if paper.extraction is not None and not paper.figures_reviewed and paper not in self._in_review \
                        and id(paper) not in self._reading_figures:
                    if self._reads_figures(paper):
                        self._read_figures(paper)
                    else:
                        paper.skipped = [f.figure_id for f in paper.figures]
                        paper.figures_reviewed = True
                        self._paper_changed(paper)
        else:
            ready = self._ready_for_review()
            if ready:
                self._add_to_review(ready)
        waiting = [p for p in self.queue.papers if not p.extracted.is_set()]
        if self._review is not None:
            reading = [p for p in self.queue.papers if p.extraction is None and p.status in ("waiting", "reading")]
            self._review.set_background_status(
                f"{len(reading)} paper(s) still to be read: their figures join this overview as each is read."
                if reading else "Every paper has been read." + (f" {len(waiting)} still being extracted."
                                                               if waiting else ""))
        if self._review is None and self.queue.all_extracted and not waiting:
            if any(p.extraction is not None and p.figures and not p.figures_reviewed
                   and p.status not in ("failed", "cancelled") for p in self.queue.papers):
                return
            self._finish_all()
        elif self._review is None:
            self.main.status.setText(f"Figures reviewed so far -- {len(waiting)} paper(s) still being read or "
                                     f"extracted…")

    def paper_line(self, paper) -> str:
        """'Paper 3 of 39 · kim2017 · <its title>' for the review windows (the title once the paper's details are in)."""
        title = getattr(getattr(paper.extraction, "metadata", None), "paper_title", "") or ""
        n = self.queue.papers.index(paper) + 1 if paper in self.queue.papers else 0
        parts = ([f"Paper {n} of {len(self.queue.papers)}"] if n else []) + [paper.label] + \
            ([title.strip()] if title.strip() else [])
        return " · ".join(parts)

    @staticmethod
    def _reads_figures(paper) -> bool:
        """Figures nobody reviews are read automatically (every figure's suggestions asked, the easy plots kept, the
        others offered afterwards with those suggestions -- as paper_queue.run_queue) with "Read simple plots
        automatically" on."""
        config = paper.extraction.ctx.config
        return bool(config.auto_digitize_figures and not config.rebuild and paper.figures
                    and paper.status not in ("failed", "cancelled"))

    def _read_figures(self, paper) -> None:
        from concurrent.futures import ThreadPoolExecutor
        from parameter_extractor.pipeline import auto_digitize_figures
        if self._figure_pool is None:
            self._figure_pool = ThreadPoolExecutor(max_workers=max(1, self.queue.parallel),
                                                   thread_name_prefix="queue-figures")
        self._reading_figures.add(id(paper))
        only = set(paper.skipped) if paper.digitized else None     # a resumed paper: the figures still to read

        def work():
            try:
                found, still = auto_digitize_figures(paper.extraction, only=only)
            except Exception as e:                   # never stops the queue: the paper's figures left out
                found, still = [], [f.figure_id for f in paper.figures if f.figure_id not in
                                    {d.figure_id for d in paper.digitized}]
                paper.extraction.auto_figure_notes.append(f"automatic digitizing failed ({e})")
            paper.digitized, paper.skipped = paper.digitized + found, still
            paper.figures_reviewed = True
            self._reading_figures.discard(id(paper))
            self._relay.changed.emit(paper)
        self._figure_pool.submit(work)

    def _key(self, fig) -> str:
        return self._fig_keys.get(id(fig), fig.figure_id)

    def _plan(self, fig):
        from parameter_extractor.pipeline import plan_figure
        return plan_figure(self._fig_paper[self._key(fig)].extraction, fig)

    def _add_to_review(self, papers) -> None:
        """The papers' figures onto the queue's one figure overview (opened with the first)."""
        from parameter_extractor.gui import figure_dialog
        figures, names = [], {}
        for paper in papers:
            n = self.queue.papers.index(paper) + 1
            for fig in paper.extraction.figures:
                key = f"{n}/{fig.figure_id}"
                self._fig_keys[id(fig)] = key
                self._fig_paper[key] = paper
                names[key] = self.paper_line(paper)
                figures.append(fig)
            self._in_review.append(paper)
        if self._review is None:
            first = papers[0].extraction
            bridge = figure_dialog.PlanBridge(self._plan, parent=self.main)
            self._review = figure_dialog.FigureReviewDialog(
                [], first.vocab["all_columns"], plan_bridge=bridge, parent=self.main,
                auto_digitize=first.ctx.config.auto_digitize_figures, key=self._key, papers={})
            self._review.setWindowTitle("Figures -- the queue's papers")
            self._review.figure_saved_as.connect(self._write_figure)
            self._review.finished.connect(self._review_closed)
            self._review.add_figures(figures, names)
            from parameter_extractor.gui.widgets import bring_to_front
            bring_to_front(self._review)
            self.main.notifier.notify("Figures to review", f"The figures of {papers[0].label} are ready for review.",
                                      ended=False)
        else:
            self._review.add_figures(figures, names)
        self.main.status.setText(f"Figures of {len(self._in_review)} paper(s) on the overview -- digitize or skip "
                                 f"them while the others are read…")
        for paper in papers:
            self._paper_changed(paper)

    def _write_figure(self, key: str, fig) -> None:
        """Each figure as it is saved, into its paper's run folder (the finish writes it again; a resume finds it)."""
        from parameter_extractor.digitizing.annotate import save_digitized
        paper = self._fig_paper.get(key)
        if paper is None:
            return
        try:
            save_digitized(fig, paper.extraction.ctx.run_dir / "figures")
        except Exception as e:                    # never in the way of the review; the finish writes it again
            from parameter_extractor.gui.error_log import record
            record(f"Couldn't save {getattr(fig, 'figure_id', 'a figure')} as it was digitized: {e}")

    def _review_closed(self, _result: int) -> None:
        """The overview finished (or closed): each paper on it gets its digitized figures, the rest skipped. Papers
        read later open a new overview."""
        review, papers = self._review, self._in_review
        self._review, self._in_review = None, []
        saved = review.saved_items() if review is not None else []
        for paper in papers:
            mine = {k: fig for k, fig in saved if self._fig_paper.get(k) is paper}
            keys = {f"{self.queue.papers.index(paper) + 1}/{f.figure_id}" for f in paper.figures}
            paper.digitized = [fig for k, fig in mine.items() if k in keys]
            done = {fig.figure_id for fig in paper.digitized}
            paper.skipped = [f.figure_id for f in paper.figures if f.figure_id not in done]
            paper.figures_reviewed = True
            self._paper_changed(paper)

    def _finish_all(self) -> None:
        """Every paper extracted and reviewed: what each paper's new variables would ask gathered, the review window,
        then the papers assembled one by one and the combined files. The gathering and the building run on a thread
        of their own, so the window keeps answering through a long queue (lookups such as PubChem can be slow)."""
        import threading
        self._finishing = True
        self._timer.stop()
        if self._figure_pool is not None:
            self._figure_pool.shutdown(wait=False)
            self._figure_pool = None
        work = self._gather if self._review_variables_at_end else (lambda: self._build_all(None))
        self._build_thread = threading.Thread(target=work, daemon=True, name="queue-build")
        self._build_thread.start()

    def _gather(self) -> None:
        """(Its own thread.) Each extracted paper's finish run up to its review to see what it would ask
        (paper_queue.to_review: on copies, nothing written); handed to _review_all."""
        extracted = [p for p in self.queue.papers if p.status == "extracted"]
        asked = []
        try:
            for i, paper in enumerate(extracted, start=1):
                if self.queue.cancel_event.is_set():
                    break
                self._relay.note.emit(f"Gathering the new variables to review: paper {i} of {len(extracted)} "
                                      f"({paper.label})…")
                found = self.queue.to_review(paper)
                if found is not None:
                    asked.append((paper, found))
        except Exception as e:                       # noqa: BLE001 -- shown in the window, never a silent stop
            self._relay.built.emit(e)
            return
        self._relay.gathered.emit(asked)

    def _review_all(self, asked: list) -> None:
        """Every extracted paper's new variables in ONE window (gui/queue_review.py), before any paper is built;
        then the build, with {id(paper): (the groups reviewed, the decisions)}."""
        import threading
        from parameter_extractor.gui.queue_review import PaperReview, QueueReviewDialog
        m, papers, reviews = self.main, [], []
        for paper, (groups, unfound, registry) in asked:
            n = self.queue.papers.index(paper) + 1
            papers.append(paper)
            reviews.append(PaperReview(heading=self.paper_line(paper), short=f"{n}. {paper.label}",
                                       name=f"paper {n} ({paper.label})", groups=groups, unfound=unfound,
                                       registry=registry))
        reviewed = {}
        if reviews and not self.queue.cancel_event.is_set():
            dialog = QueueReviewDialog(reviews, parent=m)
            tour = getattr(m, "tour", None)
            if tour is not None and tour.active:   # the guided tour explains the window, once it is on screen
                from PySide6.QtCore import QTimer
                from parameter_extractor.gui.tour import queue_review_steps
                QTimer.singleShot(150, lambda: dialog.isVisible() and tour.active
                                  and tour.start_branch(dialog, queue_review_steps(dialog)))
            m.status.setText(f"Review the new variables of {len(reviews)} paper(s) to finish the queue…")
            m.notifier.notify("Waiting for your review", f"Review the new variables of {len(reviews)} paper(s) to "
                                                         f"finish the queue.", ended=False)
            dialog.exec()
            reviewed = {id(p): (r.groups, r.decisions) for p, r in zip(papers, reviews)}
            # deleted now, by Qt, on this thread: left to Python's garbage collector (the window is in reference
            # cycles through its connections), it was deleted with its embedded reviews at whatever moment a
            # collection ran -- during the build -- and that crashed the app
            dialog.deleteLater()
            del dialog
        m.status.setText("Building the datasets…")
        self._build_thread = threading.Thread(target=self._build_all, args=(reviewed,), daemon=True,
                                              name="queue-build")
        self._build_thread.start()

    def _build_all(self, reviewed) -> None:
        """The build itself (its own thread): nothing here touches a widget; progress goes through the relay."""
        from parameter_extractor.digitizing.annotate import save_digitized
        from parameter_extractor.ingestion.new_variables import carry_decisions
        relay = self._relay
        papers = self.queue.papers
        todo = [p for p in papers if p.status == "extracted"]
        try:
            for paper in papers:
                if self.queue.cancel_event.is_set():   # Cancel, or quitting: the papers built so far are kept
                    break
                if paper.status == "extracted":
                    relay.note.emit(f"Building the datasets: {paper.label} ({todo.index(paper) + 1} of {len(todo)})…")
                    review = None
                    if reviewed is not None:      # the window's choices for this paper ('Don't add' if not asked)
                        groups, decisions = reviewed.get(id(paper), ([], []))
                        review = (lambda now, _unfound, registry, g=groups, d=decisions:
                                  carry_decisions(now, g, d, registry))
                    self.queue.finish_paper(paper, review=review)
                elif paper.digitized and paper.extraction is not None:      # don't lose the clicking
                    for fig in paper.digitized:
                        save_digitized(fig, paper.extraction.ctx.run_dir / "figures")
                relay.changed.emit(paper)
            relay.note.emit("Writing the combined files…")
            relay.built.emit(self.queue.write_combined())
        except Exception as e:                       # noqa: BLE001 -- shown in the window, never a silent stop
            relay.built.emit(e)

    def _built(self, summary) -> None:
        m = self.main
        self._build_thread = None
        if isinstance(summary, Exception):
            import traceback
            from parameter_extractor.gui.error_log import record
            record("".join(traceback.format_exception(summary)))
            self.summary = {"folder": self.queue.out_dir, "papers": len(self.queue.papers), "finished": 0,
                            "rows": 0, "cost_usd": 0.0, "error": str(summary)}
            m.queue_view.finish()
            m.status.setText(f"The combined files couldn't be written: {summary}. Each paper's own files are in "
                             f"{self.queue.out_dir}")
            self.finished.emit()
            return
        self.summary = summary
        m.queue_view.finish()
        s = self.summary
        failed = sum(p.status == "failed" for p in self.queue.papers)
        m.status.setText(f"Done: {s['finished']} of {s['papers']} paper(s) assembled, {counted(s['rows'], 'row')}"
                         + (f", {failed} failed (see the Papers list)" if failed else "")
                         + f". Estimated cost ${s['cost_usd']:.2f}"
                         + (f" (${s['cost_total_usd']:.2f} with the answers reused from the earlier run)"
                            if s.get("cost_total_usd", 0) - s["cost_usd"] > 0.005 else "")
                         + f". Saved to {self.queue.out_dir}")
        m.progress.setValue(m.progress.maximum())
        self.finished.emit()

    def result_of(self, row: int):
        """The RunResult of the paper in that row of the Papers list (to show it), or None."""
        if self.queue is None:
            return None
        return next((p.result for p in self.queue.papers if self._row_of(p) == row), None)
