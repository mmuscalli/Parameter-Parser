"""
Full extraction for many papers, built like the focused search (papers as PDFs
or arXiv IDs / DOIs / ADS bibcodes / reference links, from a list) but running the whole parser:

1. every paper is READ first (pipeline.read_paper: source, PDF parsed, table pages rendered, figures
   and equations found -- local, no API calls), one after another in a background thread (the PDF
   parser keeps one document open at a time), in list order;
2. each paper read goes straight on to its API extraction steps (pipeline.extract_steps), a few
   papers at a time -- so figure review can start with the first paper while the rest are read and
   extracted, and a paper's figure suggestions are ready once its structure has been planned;
3. when a paper's figures have been reviewed (or it has none) and its extraction is done, it can be
   FINISHED (pipeline.finish: rows, new-variable review, checks, files) -- the window does that at
   the end, one paper after another, so a variable the user accepts and remembers for one paper
   applies to the next;
4. a combined CSV of every paper's rows (full_ids made unique by giving each paper its own
   paper_prefix: 001..., 002..., ...), its observations and a papers.csv summary.

Each paper keeps its normal run folder, inside the queue's folder. No GUI code here: the window
(the main window, gui/multi_runs.py) and the command line (--queue) drive it.
"""
from __future__ import annotations
import csv
import dataclasses
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from parameter_extractor.config.run_config import RunConfig
from parameter_extractor.errors import PipelineError, RunCancelledError
from parameter_extractor.paper_source import PaperItem, run_name
from parameter_extractor.wording import counted

# papers extracted at once (direct calls / batch mode). In batch mode each request is its own one-request batch: pooling
# the papers' requests into shared batches (E4) was measured 2026-11-29 and NOT kept -- 12 papers on Economy took 16.3
# min pooled vs 6.3 min (a 24-request batch ends with its slowest request, ~7 min vs ~2 min); as 2026-10-27 for one paper
DIRECT_PARALLEL, BATCH_PARALLEL = 3, 12


def _step_text(event) -> str:
    """A queued paper's step line: the step, or what its request is doing (activity events, about once a second)."""
    if event.kind == "activity":
        from parameter_extractor.run_context import activity_text
        return activity_text(event)
    return event.message


def digitizing_minutes(digitized) -> tuple:
    """(open, active) minutes the figures digitized by hand took in the editor (DigitizedFigure.time_open_s /
    time_active_s); blank when none was timed."""
    timed = [f for f in digitized if getattr(f, "time_open_s", None) is not None]
    if not timed:
        return "", ""
    return (round(sum(f.time_open_s for f in timed) / 60, 1),
            round(sum(f.time_active_s or 0 for f in timed) / 60, 1))


@dataclass
class QueuedPaper:
    item: PaperItem
    prefix: str                       # paper_prefix: full_ids '<prefix><set><sample>' unique across papers
    label: str = ""                   # what the list called it ('Tala Pinto et al. 2020'), else the run name
    status: str = "waiting"           # waiting, reading, extracting, extracted, finished, failed, cancelled
    step: str = ""                    # the latest progress message
    error: str = ""
    extraction: object = None         # pipeline.Extraction once read
    figures_reviewed: bool = False    # set by the window (or True when there are no figures)
    digitized: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    result: object = None             # pipeline.RunResult once finished
    extracted: threading.Event = field(default_factory=threading.Event)   # set when steps end (any way)
    resume_from: Optional[Path] = None   # its run folder in the queue being resumed (resume.py, W1)

    @property
    def figures(self) -> list:
        return list(getattr(self.extraction, "figures", []) or [])

    @property
    def ready_to_finish(self) -> bool:
        return self.status == "extracted" and (self.figures_reviewed or not self.figures)


WARMUP_MAX = 300          # s: the most the other papers wait for the first one's structure plan
_FIRST_LOCK = threading.Lock()


class PaperQueue:
    def __init__(self, items: Sequence[PaperItem], config: RunConfig,
                 on_change: Optional[Callable[[QueuedPaper], None]] = None,
                 on_event: Optional[Callable[[QueuedPaper, object], None]] = None,
                 cancel_event: Optional[threading.Event] = None, parallel: int = 0, digitize_by_hand: bool = True,
                 resume_from: Optional[Path] = None, rebuild: bool = False, turn_on: Sequence[str] = (),
                 reading_workers: int = 0):
        """`reading_workers`: papers read in that many worker processes (reading_workers.py), several at once and off
        this process's interpreter lock; 0 reads them one by one on a thread of this process.
        `resume_from`: an earlier queue's folder (resume / rebuild, W1): the papers are its papers (`items` is
        ignored), each reusing the answers saved in its old run folder; this queue still gets a new folder.
        `turn_on`: settings a resume turns on for every paper (resume.CAN_TURN_ON)."""
        old_papers = []
        if resume_from is not None:
            from parameter_extractor.resume import queue_papers
            old_papers = queue_papers(Path(resume_from))
            items = [p["item"] for p in old_papers]
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.out_dir = Path(config.output_dir) / f"queue_{stamp}"
        n = 2
        while self.out_dir.exists():
            self.out_dir, n = Path(config.output_dir) / f"queue_{stamp}_{n}", n + 1
        self.out_dir.mkdir(parents=True)
        self.config = config
        self.digitize_by_hand = digitize_by_hand    # False (run_queue): a paper with no rows skips its steps
        # a paper's supplementary information is read with it, not queued on its own (supplements.py)
        from parameter_extractor.ingestion.supplements import drop_supplements
        items, self.folded_supplements = drop_supplements(list(dict.fromkeys(items))) \
            if config.include_supplements else (list(dict.fromkeys(items)), [])
        self.papers = [QueuedPaper(item=item, prefix=f"{i:03d}", label=getattr(item, "label", "") or run_name(item))
                       for i, item in enumerate(items, start=1)]
        self.resume_from, self.rebuild = (Path(resume_from) if resume_from else None), rebuild
        self.turn_on = tuple(turn_on)
        for paper, old in zip(self.papers, old_papers):        # the same papers in the same order: same prefixes
            paper.prefix, paper.label, paper.resume_from = old["prefix"], old["label"] or paper.label, old["run_dir"]
        # the paper list, written first: a queue that stops part-way can be resumed from it
        (self.out_dir / "queue.json").write_text(json.dumps(
            {"papers": [{"prefix": p.prefix, "item": str(p.item), "label": p.label} for p in self.papers],
             "resumed_from": str(self.resume_from) if self.resume_from else None, "rebuild": rebuild},
            indent=2, ensure_ascii=False))
        self.on_change = on_change or (lambda paper: None)
        self.on_event = on_event or (lambda paper, event: None)   # each paper's ProgressEvents (its step strip)
        self.cancel_event = cancel_event or threading.Event()
        # a model server: as many papers at once as it takes requests (usually 1) -- papers taking turns would make
        # each evict the other's prompt from the server's memory, so it reads every paper again for each step (E1)
        server = int((config.local or {}).get("parallel") or 1) if config.is_local else 0
        self.parallel = parallel or server or (BATCH_PARALLEL if config.batch_mode else DIRECT_PARALLEL)
        self._pool: Optional[ThreadPoolExecutor] = None
        self._reader: Optional[threading.Thread] = None
        self.reading_done = threading.Event()
        self.reading_workers = reading_workers
        self._readers = None                      # reading_workers.Readers while they read
        self._status_lock = threading.RLock()     # a worker's late progress vs the paper moving on
        # the shared, cached prefix (tool list + every step's instructions, api_client.PaperContext) is written by
        # the first request that sends it; papers started together would each write it (measured 2026-11-07: 3 of
        # 5 did). So the first paper's extraction goes alone until its structure plan is back, then the rest
        # follow and read the prefix at 10%. Not in batch mode (requests wait in Anthropic's queue anyway).
        if config.shared_instructions is None:     # automatic: on for a queue (several papers share the prefix)
            config = dataclasses.replace(config, shared_instructions=True)
            self.config = config
        self._warm = (config.prompt_caching and config.shared_instructions and not config.batch_mode
                      and not config.handoff_dir)
        self._warmed = threading.Event()
        self._first: Optional[QueuedPaper] = None

    # ---- running --------------------------------------------------------------------------------
    def start(self) -> None:
        """Read the papers (in order, in the background) and extract each one as soon as it's read."""
        self._pool = ThreadPoolExecutor(max_workers=self.parallel, thread_name_prefix="queue")
        self._reader = threading.Thread(target=self._read_all, daemon=True, name="queue-reader")
        self._reader.start()

    def _config_for(self, paper: QueuedPaper) -> RunConfig:
        config = dataclasses.replace(self.config, paper_prefix=paper.prefix, output_dir=self.out_dir)
        if paper.resume_from is not None:           # that paper's own earlier settings, reusing its answers
            from parameter_extractor.resume import config_for
            config = config_for(paper.resume_from, config, self.rebuild, self.turn_on)
            config.paper_prefix, config.output_dir = paper.prefix, self.out_dir
        return config

    def _set(self, paper: QueuedPaper, status: str = "", step: str = "", error: str = "") -> None:
        if status:
            paper.status = status
        if step:
            paper.step = step
        if error:
            paper.error = error
        self.on_change(paper)

    def _progress(self, paper: QueuedPaper, event) -> None:
        self.on_event(paper, event)
        self._set(paper, step=_step_text(event))

    def _read_all(self) -> None:
        readers = None
        try:
            if self.reading_workers:
                readers = self._start_readers()
            for i, paper in enumerate(self.papers):
                if self.cancel_event.is_set():
                    self._set(paper, "cancelled")
                    paper.extracted.set()
                    continue
                outcome, value = ("unavailable", "") if readers is None else self._read_there(
                    paper, readers.outcome(i, self.cancel_event))
                if outcome == "unavailable":         # no workers (or none that run here): read on this thread
                    if readers is not None:
                        readers.close(stop=True)
                        readers = self._readers = None
                    self._set(paper, "reading", "Reading the paper")
                    outcome, value = self._read_here(paper)
                if outcome != "read":
                    self._set(paper, outcome, error=value)
                    paper.extracted.set()
                    continue
                paper.extraction = value
                if paper.resume_from is not None:     # figures digitized in the earlier run: not offered again
                    from parameter_extractor.resume import saved_figures
                    paper.digitized, paper.skipped = saved_figures(
                        paper.resume_from, paper.extraction.ctx.run_dir, [f.figure_id for f in paper.figures],
                        paper.extraction.ctx.config.added_figures)
                    if self.rebuild:                 # no figure read again: the earlier run's reasons kept
                        from parameter_extractor.resume import saved_figure_notes
                        paper.extraction.auto_figure_notes = saved_figure_notes(paper.resume_from, paper.skipped)
                    paper.figures_reviewed = paper.figures_reviewed or bool(paper.digitized) or self.rebuild
                if not paper.figures:
                    paper.figures_reviewed = True
                # no figure will become rows: a paper with no rows from tables or text skips its extraction steps
                paper.extraction.no_figure_rows = not paper.digitized and (not paper.figures or (
                    not self.digitize_by_hand and not paper.extraction.ctx.config.auto_digitize_figures))
                with self._status_lock:
                    self._set(paper, "extracting", "Waiting for its turn")
                self._pool.submit(self._extract, paper)
        finally:
            if readers is not None:
                readers.close(stop=self.cancel_event.is_set())
            self.reading_done.set()
            self._pool.shutdown(wait=False)

    def _start_readers(self):
        """The reading workers, every paper given to them in order (their outcomes are taken in the same order); None
        if they can't be started -- the papers are then read on this thread, as without workers."""
        from parameter_extractor.reading_workers import Readers
        readers = None
        try:
            readers = self._readers = Readers(self.reading_workers, on_event=self._worker_event)
            if self.cancel_event.is_set():       # cancelled while the workers started
                readers.close(stop=True)
            for i, paper in enumerate(self.papers):
                readers.submit(i, paper.item, self._config_for(paper))
            return readers
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning("reading workers couldn't be started (%s: %s); papers read here",
                                                type(e).__name__, e)
            if readers is not None:
                readers.close(stop=True)
            self._readers = None
            return None

    def _read_here(self, paper: QueuedPaper) -> tuple:
        """The paper read on this thread: ("read", Extraction) | ("cancelled", "") | ("failed", why)."""
        from parameter_extractor.pipeline import read_paper
        try:
            return "read", read_paper(paper.item, self._config_for(paper), cancel_event=self.cancel_event,
                                      on_progress=lambda e, p=paper: self._progress(p, e))
        except RunCancelledError:
            return "cancelled", ""
        except PipelineError as e:
            return "failed", str(e)
        except Exception as e:                   # one bad paper doesn't stop the others
            return "failed", f"{type(e).__name__}: {e}"

    def _read_there(self, paper: QueuedPaper, outcome: tuple) -> tuple:
        """A worker's outcome (reading_workers.Readers.outcome), the read paper made into this process's Extraction."""
        kind, value = outcome
        if kind != "read":
            return kind, value
        from parameter_extractor.pipeline import from_reading_parts
        try:
            return "read", from_reading_parts(value, self._config_for(paper), cancel_event=self.cancel_event,
                                              on_progress=lambda e, p=paper: self._progress(p, e))
        except PipelineError as e:
            return "failed", str(e)
        except Exception as e:
            return "failed", f"{type(e).__name__}: {e}"

    def _worker_event(self, index: int, event) -> None:
        """A paper's progress from its worker (on the events' own thread). Events arriving after the paper's reading
        was taken in are dropped: its step line already says what comes next."""
        paper = self.papers[index]
        with self._status_lock:
            if paper.status not in ("waiting", "reading") or self.cancel_event.is_set():
                return
            if paper.status == "waiting":
                self._set(paper, "reading", "Reading the paper")
            self._progress(paper, event)

    def _extract(self, paper: QueuedPaper) -> None:
        from parameter_extractor.pipeline import extract_steps
        first = False
        try:
            if self.cancel_event.is_set():
                raise RunCancelledError()
            if self._warm:
                with _FIRST_LOCK:
                    first = self._first is None
                    if first:
                        self._first = paper
                if first:                    # its structure plan back = the shared prefix is in the cache
                    ex = paper.extraction
                    threading.Thread(target=lambda: (ex.structure_ready.wait(WARMUP_MAX), self._warmed.set()),
                                     daemon=True).start()
                else:
                    self._set(paper, step="Waiting for the first paper's cached instructions")
                    while not self._warmed.wait(1.0):
                        if self.cancel_event.is_set():
                            raise RunCancelledError()
            paper.extraction.ctx.on_progress = lambda e, p=paper: self._progress(p, e)
            extract_steps(paper.extraction)
            self._set(paper, "extracted", "Extracted -- waiting to be assembled")
        except RunCancelledError:
            self._set(paper, "cancelled")
        except PipelineError as e:
            self._set(paper, "failed", error=str(e))
        except Exception as e:
            self._set(paper, "failed", error=f"{type(e).__name__}: {e}")
        finally:
            if first:
                self._warmed.set()          # failed or done: never keep the others waiting
            ex = paper.extraction
            if ex is not None and not ex.structure_ready.is_set():   # ended before its row plan (cancelled)
                ex.failure = ex.failure or paper.error or "cancelled before the row plan"
                ex.structure_ready.set()    # the figures waiting for it (plan_figure) stop instead of waiting on
            paper.extracted.set()

    def wait(self, timeout: Optional[float] = None) -> bool:
        """Until every paper has been read and its extraction has ended (any way)."""
        if not self.reading_done.wait(timeout):
            return False
        return all(p.extracted.wait(timeout) for p in self.papers)

    @property
    def all_extracted(self) -> bool:
        return self.reading_done.is_set() and all(p.extracted.is_set() for p in self.papers)

    def cancel(self) -> None:
        self.cancel_event.set()
        if self._readers is not None:          # papers being read in workers: stopped now, not after the paper
            self._readers.close(stop=True)

    # ---- finishing ------------------------------------------------------------------------------
    def to_review(self, paper: QueuedPaper):
        """What the paper's new-variable review would show, without building it: (groups, unfound terms, registry), or
        None when there is nothing to ask (or it fails -- finish_paper reports that). The paper's finish runs up to its
        review and stops there (pipeline.finish_steps), writing nothing; a resumed paper's groups its earlier review
        decided are left out (decided again the same way). finish_paper builds it afterwards."""
        import copy
        from parameter_extractor.pipeline import finish_steps
        ex = paper.extraction        # its answers copied: finish normalizes and filters them in place
        trial = dataclasses.replace(
            ex, **{name: copy.deepcopy(getattr(ex, name)) for name in (
                "structure", "metadata", "methodology", "chemistry", "term_search", "fit_models", "analysis",
                "optional", "abbreviations", "ambient_notes", "auto_figure_notes", "grid_problems")})
        steps = finish_steps(trial, copy.deepcopy(paper.digitized), list(paper.skipped), asks=True)
        try:
            groups, unfound, registry = next(steps)
        except StopIteration:
            return None
        except Exception:                                # noqa: BLE001 -- reported when it is built
            return None
        finally:
            steps.close()
        if paper.resume_from is not None:
            from parameter_extractor.resume import saved_decisions
            saved = {(d.kind, d.alias_name) for d in saved_decisions(paper.resume_from)}
            decided = [g for g in groups if (g.kind, g.alias_name) in saved]
            groups = [g for g in groups if (g.kind, g.alias_name) not in saved]
            if not groups and (not unfound or decided):
                return None
        return groups, unfound, registry

    def finish_paper(self, paper: QueuedPaper, review=None):
        """Rows, review (review(groups, unfound_terms, registry) -> decisions, or None: nothing new is
        added) and files for one extracted paper. Its digitized figures become rows too."""
        from parameter_extractor.pipeline import finish
        if paper.resume_from is not None:               # variables decided in the earlier review: decided again
            from parameter_extractor.resume import review_with_saved
            review = review_with_saved(paper.resume_from, review)
        try:
            paper.result = finish(paper.extraction, paper.digitized, paper.skipped, review=review)
            self._set(paper, "finished", counted(len(paper.result.rows), "row"))
        except PipelineError as e:
            self._set(paper, "failed", error=str(e))
        except Exception as e:                           # noqa: BLE001 -- one paper never stops the others' finishing
            self._set(paper, "failed", error=f"{type(e).__name__}: {e}")
        return paper.result

    def write_combined(self) -> dict:
        """combined_extracted.csv (every finished paper's rows), combined_observations.csv and
        papers.csv in the queue's folder; returns their paths and counts."""
        from parameter_extractor.ingestion.flatten_to_template import write_csv
        from parameter_extractor.run_context import total_cost
        finished = [p for p in self.papers if p.result is not None]
        rows = [r for p in finished for r in p.result.rows]
        out = {"folder": self.out_dir, "papers": len(self.papers), "finished": len(finished), "rows": len(rows)}
        if rows:
            out["csv"] = self.out_dir / "combined_extracted.csv"
            # each paper's accepted columns keep the category they were accepted under
            chosen = {a["column"]: a.get("category", "") for p in finished for a in p.result.accepted_variables}
            from parameter_extractor.registry import VariableRegistry
            registry = VariableRegistry(self.config.registry_path, self.config.pack) \
                if self.config.registry_path else None          # compounds' active names, as in each paper's CSV
            write_csv(rows, out["csv"], column_categories=chosen, registry=registry)
            observations = [p.result.observations_path for p in finished if p.result.observations_path]
            if observations:
                out["observations"] = self.out_dir / "combined_observations.csv"
                with open(out["observations"], "w", encoding="utf-8") as f:
                    for i, path in enumerate(observations):
                        lines = Path(path).read_text(encoding="utf-8").splitlines(keepends=True)
                        f.writelines(lines if i == 0 else lines[1:])
            records = [p.result.record_path for p in finished if getattr(p.result, "record_path", None)
                       and Path(p.result.record_path).is_file()]
            if records:                               # every paper's nested record in one (record_tree.py)
                from parameter_extractor import record_tree
                out["record"] = self.out_dir / "combined_record.json"
                combined = record_tree.combine([json.loads(Path(r).read_text(encoding="utf-8")) for r in records])
                out["record"].write_text(json.dumps(combined, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        out["papers_csv"] = self.out_dir / "papers.csv"
        with open(out["papers_csv"], "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            # cost_usd: what this run spent; cost_total_usd: with what the answers it reused from an earlier run
            # cost when they were asked (a resumed or rebuilt queue)
            w.writerow(["prefix", "item", "label", "status", "rows", "flags", "figures_digitized", "cost_usd",
                        "run_folder", "error", "cost_total_usd", "digitizing_open_min", "digitizing_active_min"])
            for p in self.papers:
                r = p.result
                w.writerow([p.prefix, str(p.item), p.label, p.status, len(r.rows) if r else "",
                            (len(r.paper_flags) + sum(len(x) for x in r.row_flags.values())) if r else "",
                            len(p.digitized), round(total_cost(r.usage) or 0, 4) if r else "",
                            str(r.run_dir) if r else (str(p.extraction.ctx.run_dir) if p.extraction else ""),
                            p.error, round(total_cost(r.usage, True) or 0, 4) if r else "", *digitizing_minutes(p.digitized)])
        out["cost_usd"] = sum((total_cost(p.result.usage) or 0) for p in finished)
        out["cost_total_usd"] = round(sum((total_cost(p.result.usage, True) or 0) for p in finished), 4)
        (self.out_dir / "queue_summary.json").write_text(json.dumps(
            {k: str(v) if isinstance(v, Path) else v for k, v in out.items()}
            | {"config": self.config.to_public_dict()}, indent=2))
        return out


def run_queue(items: Sequence[PaperItem], config: RunConfig, on_change=None, cancel_event=None,
              parallel: int = 0, resume_from: Optional[Path] = None, rebuild: bool = False,
              turn_on: Sequence[str] = ()) -> PaperQueue:
    """The whole queue without a person: figures skipped, no new-variable review (new variables stay
    out of the CSV, listed in each paper's new_variables.json). For the command line."""
    queue = PaperQueue(items, config, on_change=on_change, cancel_event=cancel_event, parallel=parallel,
                       digitize_by_hand=False, resume_from=resume_from, rebuild=rebuild, turn_on=turn_on)
    queue.start()
    queue.wait()
    extracted = [p for p in queue.papers if p.status == "extracted"]
    # the easy figures, from their suggestions: every paper's at once (paper after paper, each figure a
    # batch wait, a 56-paper queue would have needed ~9 h for its figures); as many papers as the queue runs at once
    # each paper's own settings decide (a resumed paper's are its earlier run's, plus what the resume turned on); a
    # resumed paper keeps the figures its earlier run digitized and reads the others
    def auto(p):
        return p.extraction.ctx.config.auto_digitize_figures and not p.extraction.ctx.config.rebuild

    wanted = [p for p in extracted if auto(p) and p.figures and (not p.digitized or p.skipped)]
    if wanted:
        from concurrent.futures import ThreadPoolExecutor
        from parameter_extractor.pipeline import auto_digitize_figures

        def read(p):
            return auto_digitize_figures(p.extraction, only=set(p.skipped) if p.digitized else None)
        with ThreadPoolExecutor(max_workers=max(1, min(len(wanted), queue.parallel)),
                                thread_name_prefix="paper-figures") as pool:
            for paper, (found, still) in zip(wanted, pool.map(read, wanted)):
                paper.digitized, paper.skipped = paper.digitized + found, still
    for paper in extracted:
        if not paper.digitized and not (auto(paper) and paper.figures):
            paper.skipped = [f.figure_id for f in paper.figures]
        paper.figures_reviewed = True
        queue.finish_paper(paper)
    queue.write_combined()
    return queue


def _dataset_columns(result) -> list:
    """A finished paper's dataset columns (its CSV's header), for naming what a flag is about."""
    import csv as _csv
    try:
        with open(result.csv_path, newline="", encoding="utf-8") as f:
            return next(_csv.reader(f), [])
    except (OSError, TypeError, AttributeError, StopIteration):
        return []


def overview(papers: Sequence[QueuedPaper]) -> dict:
    """The whole run at a glance (the window's Whole run tab): totals and one line per paper -- status, title, rows,
    things to check (the check tier of Things to check, flag_review.py), figures, the time spent digitizing by hand,
    cost, the new columns added in the review -- and the issues across the papers: one line per tier, kind and column
    (the papers that raised it, its entries, the rows it marks), the things to check first."""
    import json as _json
    from parameter_extractor import flag_review, flag_settings
    from parameter_extractor.run_context import total_cost
    profile = flag_settings.get()
    lines, issues = [], {}
    for i, p in enumerate(papers, start=1):
        r = p.result
        meta = getattr(p.extraction, "metadata", None)
        title = (getattr(r.rows[0], "paper_title", "") if r is not None and r.rows else "") or \
            (getattr(meta, "paper_title", "") or "")
        line = {"n": i, "prefix": p.prefix, "label": p.label, "title": title, "status": p.status, "error": p.error,
                "rows": len(r.rows) if r else 0, "to_check": 0, "rows_marked": 0,
                "figures": len(p.figures), "digitized": len(p.digitized),
                "digitizing_active_min": digitizing_minutes(p.digitized)[1] or 0.0,
                "cost_usd": (total_cost(r.usage) or 0.0) if r else 0.0,
                "cost_total_usd": (total_cost(r.usage, including_reused=True) or 0.0) if r else 0.0, "added": []}
        if r is not None:
            listed = flag_review.entries(r.paper_flags, r.row_flags, profile)
            n = flag_review.counts(listed)
            line["to_check"], line["assumed"], line["notes"] = n["check"], n["assumed"], n["note"]
            line["rows_marked"] = len(r.row_flags)
            columns = _dataset_columns(r)
            for e in listed:
                key = (e.tier, e.kind, flag_review.subject(e.flag, columns))
                issue = issues.setdefault(key, [set(), 0, set()])
                issue[0].add(i)
                issue[1] += 1
                issue[2].update((i, row) for row in e.rows)
            try:
                saved = _json.loads((Path(r.run_dir) / "new_variables.json").read_text(encoding="utf-8"))
                line["added"] = [a["column"] for a in saved.get("accepted", [])
                                 if str(a.get("how", "")).startswith("accepted in review")]
            except (OSError, ValueError):
                pass
        lines.append(line)
    totals = {"papers": len(lines), "finished": sum(x["status"] == "finished" for x in lines),
              "failed": sum(x["status"] in ("failed", "cancelled") for x in lines),
              "rows": sum(x["rows"] for x in lines), "to_check": sum(x["to_check"] for x in lines),
              "assumed": sum(x.get("assumed", 0) for x in lines), "notes": sum(x.get("notes", 0) for x in lines),
              "figures": sum(x["figures"] for x in lines), "digitized": sum(x["digitized"] for x in lines),
              "digitizing_active_min": round(sum(x["digitizing_active_min"] for x in lines), 1),
              "cost_usd": sum(x["cost_usd"] for x in lines),
              "cost_total_usd": sum(x["cost_total_usd"] for x in lines),
              "added": sorted({c for x in lines for c in x["added"]})}
    # (tier, kind's words, column or '', papers, entries, rows), the tiers in order, most papers first
    order = {t: n for n, (t, _label) in enumerate(flag_review.TIERS)}
    flag_kinds = sorted(((t, profile.label(k), column, len(x[0]), x[1], len(x[2]))
                         for (t, k, column), x in issues.items()),
                        key=lambda x: (order.get(x[0], 9), -x[3], -x[4], x[1], x[2]))
    return {"totals": totals, "papers": lines, "flag_kinds": flag_kinds}


@dataclass
class SavedQueue:
    """An earlier queue read back from its folder (`saved_queue`): its papers as the window shows a queue that has
    just ended -- the Papers list, each paper's results, the Whole run tab."""
    papers: List[QueuedPaper]
    out_dir: Path
    notes: List[str] = field(default_factory=list)      # papers that couldn't be read back, and why


@dataclass
class _SavedExtraction:
    """What `overview` and the Papers list read of a paper's extraction, from its run folder."""
    figures: list
    metadata: object = None


def saved_queue(folder: Path) -> SavedQueue:
    """A queue's folder read back (resume.queue_papers, run_folder.load_result): each paper finished with its result,
    or failed with why it couldn't be read; its figures (run_summary.json) and the ones digitized (with their times).
    Reads only; raises PipelineError for a folder that isn't a queue's."""
    import json as _json
    from parameter_extractor import resume, run_folder
    from parameter_extractor.errors import PipelineError
    folder = Path(folder)
    papers, notes = [], []
    for entry in resume.queue_papers(folder):
        paper = QueuedPaper(item=entry["item"], prefix=entry["prefix"], label=entry.get("label") or "",
                            figures_reviewed=True)
        run_dir = entry.get("run_dir")
        if run_dir is None or not run_folder.is_run_folder(Path(run_dir)):
            paper.status, paper.error = "failed", "it didn't finish in this queue (no results saved)"
        else:
            run_dir = Path(run_dir)
            paper.label = paper.label or run_dir.name.rsplit("_", 1)[0]
            try:
                paper.result = run_folder.load_result(run_dir)
                paper.status = "finished"
            except PipelineError as e:
                paper.status, paper.error = "failed", str(e)
            try:
                summary = _json.loads((run_dir / "run_summary.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                summary = {}
            ids = [f.get("figure_id", "") for f in summary.get("figures", [])]
            paper.extraction = _SavedExtraction(figures=ids)
            paper.digitized = resume.saved_figures(run_dir, run_dir, ids)[0]
        if paper.error:
            notes.append(f"{paper.label or paper.prefix}: {paper.error}")
        papers.append(paper)
    return SavedQueue(papers=papers, out_dir=folder, notes=notes)
