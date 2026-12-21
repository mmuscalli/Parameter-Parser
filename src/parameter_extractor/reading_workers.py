"""Papers read in worker processes: a queue's reading phase (pipeline.read_paper) off the app's own process.

Reading a paper -- parsing, table images, figures, equations -- is local and mostly pure Python. On a thread it shares
the interpreter lock with the window's thread, whose frames then come late; and PDFium reads one document at a time
per process. In worker processes the window keeps its turns and several papers are read at once.

A worker runs read_paper exactly as the app would, with the same RunConfig, writing into the paper's own run folder;
its progress events are sent back as they happen, and the read paper as pipeline.reading_parts, made into an
Extraction here (pipeline.from_reading_parts). Cancelling stops the workers at once (their papers are cancelled).

Workers are started with "spawn" (fresh interpreters: macOS and Windows' default, and safe with the Objective-C
libraries text recognition uses); a built app calls multiprocessing.freeze_support() first thing so a worker started
from it runs the worker, not the app.
"""
from __future__ import annotations

import multiprocessing
import os
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from typing import Callable, Optional

DEFAULT_WORKERS = 2

_events = None          # in a worker: the queue its progress events go back on


def worker_count(requested: int = DEFAULT_WORKERS) -> int:
    """Workers to start: as requested, leaving the window at least one core."""
    return max(1, min(requested, (os.cpu_count() or 2) - 1))


def _init(events) -> None:
    global _events
    _events = events


def _read(index: int, item, config) -> tuple:
    """In a worker: one paper read. ("read", parts) | ("cancelled", "") | ("failed", message) -- outcomes as plain
    values (an exception would have to be rebuilt in the app, and not every one can be)."""
    from parameter_extractor.errors import PipelineError, RunCancelledError
    from parameter_extractor.pipeline import read_paper, reading_parts
    try:
        ex = read_paper(item, config, on_progress=lambda event: _events.put((index, event)))
        return "read", reading_parts(ex)
    except RunCancelledError:
        return "cancelled", ""
    except PipelineError as e:
        return "failed", str(e)
    except Exception as e:                      # one bad paper doesn't stop the others
        return "failed", f"{type(e).__name__}: {e}"


def _ping() -> dict:
    """In a worker: what it can load (the self-check)."""
    import pypdfium2
    import pdfplumber
    from parameter_extractor import __version__
    return {"pid": os.getpid(), "version": __version__, "pdfium": str(pypdfium2.version.PYPDFIUM_INFO),
            "pdfplumber": pdfplumber.__version__}


# A paper's reading that has sent no progress for this long is stuck (a PDF library looping on a damaged file, or
# so): its worker is stopped and the paper fails with STALLED; the other papers are read again. Reading reports
# each part it reads, and the slowest part seen (text recognition of a long scanned paper) takes a few minutes.
READ_SILENCE_SEC = 20 * 60
STALLED = ("The paper's reading made no progress for {minutes} minutes and was stopped: the PDF may be damaged or "
           "unusually large. Try it alone, or run it again later.")

CRASHED = ("The paper's reading stopped unexpectedly twice (its worker process ended): the PDF may be damaged, "
           "or the computer ran short of memory.")


class Readers:
    """A pool of reading workers. submit() starts a paper; outcome() waits for it, watching the cancel event.
    `on_event(index, ProgressEvent)` gets each paper's progress, on a thread of its own.

    A worker that dies mid-paper (a crash in a PDF library, memory) breaks the whole pool: a new one is started and
    the papers it had are read again; a paper whose reading breaks twice fails, the others go on."""

    TRIES = 2

    def __init__(self, workers: int = DEFAULT_WORKERS,
                 on_event: Optional[Callable[[int, object], None]] = None):
        self._context = multiprocessing.get_context("spawn")
        self._workers = worker_count(workers)
        self._events = self._context.Queue()
        self._events.cancel_join_thread()      # quitting never waits on an undelivered event
        self._on_event = on_event or (lambda index, event: None)
        self._lock = threading.Lock()
        self._jobs: dict = {}                  # index -> (item, config)
        self._futures: dict = {}               # index -> Future
        self._tries: dict = {}
        self._heard: dict = {}                 # index -> when its worker last reported
        self._stuck: set = set()               # papers stopped for making no progress
        self._closed = self._stopped = False
        self.working = False                   # a worker has returned a paper's outcome: workers run here
        self._pool = self._new_pool()
        self._relay = threading.Thread(target=self._relay_events, daemon=True, name="reading-events")
        self._relay.start()

    def _new_pool(self) -> ProcessPoolExecutor:
        return ProcessPoolExecutor(max_workers=self._workers, mp_context=self._context,
                                   initializer=_init, initargs=(self._events,))

    def _relay_events(self) -> None:
        while True:
            try:
                message = self._events.get()
            except (EOFError, OSError):
                return
            if message is None:
                return
            self._heard[message[0]] = time.monotonic()
            try:
                self._on_event(*message)
            except Exception:                   # a display problem never stops the reading
                pass

    def submit(self, index: int, item, config) -> None:
        with self._lock:
            if self._closed:                    # stopped already: its outcome is "cancelled"
                return
            self._jobs[index], self._tries[index] = (item, config), 1
            self._futures[index] = self._pool.submit(_read, index, item, config)

    def outcome(self, index: int, cancel_event: Optional[threading.Event] = None) -> tuple:
        """The paper's outcome (see _read); ("cancelled", "") once the cancel event is set or the workers stopped;
        ("unavailable", "") if no worker has ever finished a paper and this one's reading broke every time: workers
        don't run in this install (the papers are then read in the app's process)."""
        while True:
            if self._stopped or (cancel_event is not None and cancel_event.is_set()):
                return "cancelled", ""
            future = self._futures[index]
            try:
                result = future.result(timeout=0.2)
                self.working = True
                return result
            except TimeoutError:
                self._watch(index, future)
                continue
            except BrokenProcessPool:
                if self._stopped or (cancel_event is not None and cancel_event.is_set()):
                    return "cancelled", ""
                if index in self._stuck:
                    return "failed", STALLED.format(minutes=round(READ_SILENCE_SEC / 60))
                if not self._restart(index):
                    return ("failed", CRASHED) if self.working else ("unavailable", "")
            except Exception as e:              # the paper's parts couldn't be sent back
                return "failed", f"{type(e).__name__}: {e}"

    def _watch(self, index: int, future) -> None:
        """A paper being read that has sent nothing for READ_SILENCE_SEC: its worker is stopped (the pool breaks;
        _restart reads the other papers again, not this one)."""
        heard = self._heard.get(index)        # from its first event: a paper waiting for a worker isn't counted
        if heard is None or future.done() or index in self._stuck or time.monotonic() - heard <= READ_SILENCE_SEC:
            return
        with self._lock:
            self._stuck.add(index)
            self._tries[index] = self.TRIES
            for process in list((getattr(self._pool, "_processes", None) or {}).values()):
                try:
                    process.terminate()
                except Exception:
                    pass

    def _restart(self, index: int) -> bool:
        """A new pool for the broken one, every paper it hadn't finished submitted again (`index` only if it has a
        try left: False if not)."""
        with self._lock:
            if self._stopped:
                return False
            broken = self._futures[index]
            if self._pool is not None and any(f is broken for f in self._futures.values()):
                self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = self._new_pool()
            again = True
            for j, future in sorted(self._futures.items()):
                if future.done() and not isinstance(future.exception(), BrokenProcessPool):
                    continue                    # read (or failed on its own): kept
                if j in self._stuck:
                    continue                    # stopped for making no progress: not read again
                if j == index:
                    if self._tries[j] >= self.TRIES:
                        again = False
                        continue
                    self._tries[j] += 1
                item, config = self._jobs[j]
                self._heard.pop(j, None)        # its clock starts again with the new worker's first event
                self._futures[j] = self._pool.submit(_read, j, item, config)
            return again

    def close(self, stop: bool = False) -> None:
        """No more papers. `stop`: the workers end now, mid-paper (a cancel); else each finishes what it reads."""
        with self._lock:
            if self._closed and not stop:
                return
            self._closed = True
            self._stopped = self._stopped or stop
            if stop:
                terminate = getattr(self._pool, "terminate_workers", None)    # Python 3.14+
                if terminate is not None:
                    terminate()
                else:
                    for process in list((getattr(self._pool, "_processes", None) or {}).values()):
                        try:
                            process.terminate()
                        except Exception:
                            pass
            self._pool.shutdown(wait=False, cancel_futures=True)
        try:
            self._events.put(None)
        except Exception:
            pass

    def processes(self) -> list:
        """The current workers (tests)."""
        return list((getattr(self._pool, "_processes", None) or {}).values())


def ping_worker(timeout: float = 120) -> dict:
    """Start one worker and ask what it loaded (diagnostics): proves a worker can be started from this install."""
    started = time.perf_counter()
    readers = Readers(1)
    try:
        info = readers._pool.submit(_ping).result(timeout=timeout)
    finally:
        readers.close()
    info["seconds"] = round(time.perf_counter() - started, 1)
    return info
