"""One lock for every use of PDFium (pypdfium2).

PDFium isn't thread-safe -- not even for different documents -- and several threads can want it at once: the cost
estimate reading added papers, a queue's reading of papers, the building of a queue's datasets. Every function that
opens a PDF with pypdfium2 holds this lock until it has closed it (`@pdfium_locked`). Re-entrant, so one such function
may call another.

At exit pypdfium2 closes whatever is still open; a background thread inside PDFium then crashes the interpreter. So
the lock is taken (and kept) before that: a thread inside PDFium finishes first, the others wait at the lock."""

import atexit
import functools
import threading

PDFIUM = threading.RLock()
EXIT_WAIT_SEC = 10
_guarded = False


def _hold_at_exit() -> None:
    PDFIUM.acquire(timeout=EXIT_WAIT_SEC)       # never released: the interpreter is closing


def _guard_exit() -> None:
    global _guarded
    if not _guarded:
        import pypdfium2  # noqa: F401 -- its exit handler registered before ours, so ours runs first
        atexit.register(_hold_at_exit)
        _guarded = True


def pdfium_locked(fn):
    @functools.wraps(fn)
    def run(*args, **kwargs):
        with PDFIUM:
            _guard_exit()
            return fn(*args, **kwargs)
    return run
