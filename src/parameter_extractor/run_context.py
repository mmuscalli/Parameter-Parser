"""
Per-run state handed to every stage: the config, the run's output folder,
progress reporting, cancellation, and a log of API usage.

Progress and cancellation are what a GUI needs from a run that takes a couple
of minutes: the pipeline calls `ctx.step(...)` before each stage, which
reports progress through the `on_progress` callback and raises
RunCancelledError if the user has pressed cancel. Cancellation takes effect
between stages -- an API call already in flight finishes first.
"""
from __future__ import annotations
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional

from parameter_extractor.config.run_config import RunConfig
from parameter_extractor.errors import ApiKeyMissingError, RunCancelledError


@dataclass
class ProgressEvent:
    step: int          # 1-based index of the current step
    total_steps: int
    stage: str         # machine name, e.g. "chemistry"
    message: str       # human-readable, e.g. "Extracting solution chemistry"
    # what the event is (a step of minutes on a local model should show that it's moving):
    #   "step"     a step starts (or, for parallel steps, ends) -- `state` "left_out" for one a server left out
    #   "note"     what's happening, the step count unchanged
    #   "stages"   the extraction steps about to run in parallel (`stages`)
    #   "activity" a request's own progress, at most about once a second a step (`state`, `tokens`): text
    #              consumers can skip it
    kind: str = "step"
    state: str = ""    # activity: "queued" (waiting for the server), "reading" (sent, nothing back yet),
    #                    "thinking" (reasoning tokens), "writing" (answer tokens), "done"
    tokens: int = 0    # activity: tokens (or streamed pieces) received so far in this request
    stages: tuple = ()
    where: str = ""    # activity: the run folder's name (several papers' requests in one job: pack drafting)


ACTIVITY_EVERY = 1.0   # seconds between two activity events of one step (a change of state is sent at once)


ACTIVITY_WORDS = {"queued": "waiting for the model server", "reading": "reading the paper",
                  "paced": "waiting for the service's rate limit",
                  "thinking": "thinking", "writing": "writing the answer", "done": "done"}


def activity_text(event: ProgressEvent, label: Optional[str] = None) -> str:
    """'Solution chemistry: writing the answer (~1,240 tokens)' -- one line for an activity event."""
    if label is None:
        try:
            from parameter_extractor.pipeline import stage_label
            label = stage_label(event.stage)
        except Exception:
            label = event.stage
    words = ACTIVITY_WORDS.get(event.state, event.state)
    count = f" (~{event.tokens:,} tokens)" if event.tokens and event.state in ("thinking", "writing") else ""
    return f"{label}: {words}{count}"


# a job's activity listener, by its cancel event: a job that makes its own RunContexts deep inside (pack drafting's
# surveys and design) passes its cancel event to every one of them -- a window listening for the job's activity
# registers here for as long as the job runs (activity_for) instead of every function passing a callback along
_JOB_LISTENERS: dict = {}


class activity_for:
    """`with activity_for(cancel_event, callback):` -- the activity of every RunContext made with that cancel event
    and no listener of its own goes to `callback(ProgressEvent)` (from the requests' threads)."""

    def __init__(self, cancel_event, callback):
        self.key, self.callback = id(cancel_event), callback

    def __enter__(self):
        _JOB_LISTENERS[self.key] = self.callback
        return self

    def __exit__(self, *_exc):
        if _JOB_LISTENERS.get(self.key) is self.callback:
            del _JOB_LISTENERS[self.key]
        return False


def report_activity(ctx, stage: str, state: str, tokens: int = 0) -> None:
    """RunContext.activity for any context (tests' stand-ins have none): a progress display only."""
    method = getattr(ctx, "activity", None)
    if callable(method):
        method(stage, state, tokens)


@dataclass
class StageUsage:
    stage: str
    model: str
    input_tokens: int
    output_tokens: int
    elapsed_sec: float
    cost_usd: Optional[float] = None      # estimate from pricing.py; None = model price unknown
    # prompt caching (api_client): the paper's text and table images, written once per run and
    # read by the later steps; `input_tokens` counts only the rest
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0
    batch: bool = False                    # sent through the Message Batches API (half price)
    reused: bool = False                   # answered from an earlier run's folder (resume / rebuild): nothing sent
    # what a reused answer cost when it was first asked (its audit's estimate; 2026-11-18: a resumed queue's papers.csv
    # showed only the cost after resuming -- $3.6-4.5 of $14-17). Not spent by this run: in total_cost(..., True) only
    earlier_cost_usd: Optional[float] = None

    @property
    def prompt_tokens(self) -> int:
        """All input tokens of the request, cached or not."""
        return self.input_tokens + self.cache_write_tokens + self.cache_read_tokens


def total_cost(usage, including_reused: bool = False) -> Optional[float]:
    """Sum of the estimated costs, or None if any request's price is unknown. `including_reused`: also what the
    answers this run reused from an earlier run cost when they were asked (resume / rebuild) -- the results' cost, not
    this run's spending."""
    costs = [u.cost_usd for u in usage]
    if including_reused:
        costs = [(u.cost_usd or 0.0) + (u.earlier_cost_usd or 0.0) if u.reused else u.cost_usd for u in usage]
    return None if any(c is None for c in costs) else sum(costs)


ProgressCallback = Callable[[ProgressEvent], None]


@dataclass
class RunContext:
    config: RunConfig
    run_dir: Path
    total_steps: int
    on_progress: Optional[ProgressCallback] = None
    cancel_event: Optional[threading.Event] = None
    usage: List[StageUsage] = field(default_factory=list)
    # the paper as every paper-reading step sees it (text + table images), sent first and cached
    paper: Optional["PaperContext"] = None
    _step: int = 0
    _client: object = None
    # api_client.BatchCollector shared by many papers' contexts (focused search in batch mode)
    batch_collector: object = None
    handoff_paper_dir: Optional[Path] = None   # developer handoff mode (handoff.py): this paper's folder
    exchange_paper_dir: Optional[Path] = None  # an import of a batch (exchange.py): this paper's package
    vote_notes: list = field(default_factory=list)   # voting.Disagreement, with several passes
    # the row plan's ids ('S1', 'S1.2') -> labels: later steps may answer with ids (structure_plan.expand_ids)
    plan_ids: dict = field(default_factory=dict)
    # stages run in parallel (pipeline.extract): progress, usage and the client are shared
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    # a request's own progress (activity()): to this callback if set, else to on_progress (pack drafting's contexts
    # have no on_progress, only this)
    on_activity: Optional[ProgressCallback] = None
    _last_activity: dict = field(default_factory=dict, repr=False)

    def step(self, stage: str, message: str, state: str = "") -> None:
        """Mark the start (or, for parallel stages, the end) of the next step: check for
        cancellation, then report it."""
        self.check_cancelled()
        with self._lock:
            self._step += 1
            event = ProgressEvent(self._step, self.total_steps, stage, message, state=state)
        if self.on_progress:
            self.on_progress(event)

    def note(self, stage: str, message: str) -> None:
        """Report what's happening without advancing the step count."""
        if self.on_progress:
            self.on_progress(ProgressEvent(self._step, self.total_steps, stage, message, kind="note"))

    def stages_started(self, stages: List[str], message: str) -> None:
        """The extraction steps now running in parallel (a note, with their names)."""
        if self.on_progress:
            self.on_progress(ProgressEvent(self._step, self.total_steps, "parallel", message, kind="stages",
                                           stages=tuple(stages)))

    def activity(self, stage: str, state: str, tokens: int = 0) -> None:
        """A request's progress: sent on a change of state, else at most every ACTIVITY_EVERY seconds. Never
        raises (a progress display mustn't stop a request)."""
        target = self.on_activity or self.on_progress or (
            _JOB_LISTENERS.get(id(self.cancel_event)) if self.cancel_event is not None else None)
        if target is None:
            return
        import time
        now = time.monotonic()
        with self._lock:
            last = self._last_activity.get(stage)
            if last is not None and last[0] == state and now - last[1] < ACTIVITY_EVERY:
                return
            self._last_activity[stage] = (state, now)
        try:
            target(ProgressEvent(self._step, self.total_steps, stage, "", kind="activity", state=state,
                                 tokens=int(tokens), where=self.run_dir.name if self.run_dir else ""))
        except Exception:
            pass

    def record_usage(self, usage: StageUsage) -> None:
        with self._lock:
            self.usage.append(usage)

    def sort_usage(self, order: List[str]) -> None:
        """Usage in a fixed stage order (parallel stages finish in any order)."""
        rank = {s: i for i, s in enumerate(order)}
        with self._lock:
            self.usage.sort(key=lambda u: rank.get(u.stage, len(order)))

    def check_cancelled(self) -> None:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise RunCancelledError()

    @property
    def client(self):
        """One Anthropic client per run, built from the run's own key."""
        with self._lock:
            if self._client is None:
                if not self.config.api_key:
                    raise ApiKeyMissingError()
                # lazy: parsing/flattening work without the SDK installed. Parallel stages can briefly exceed a
                # key's per-minute token limit: the SDK waits and retries a rate-limited request (retry-after)
                from parameter_extractor.api_client import anthropic_client
                self._client = anthropic_client(self.config.api_key, getattr(self.config, "max_retries", 5))
            return self._client
