"""
Offline tests for reading a queue's papers in worker processes (reading_workers.py, PaperQueue(reading_workers=...)):
the same read paper and the same datasets as reading on a thread; progress from the workers; cancelling stops the
workers at once; a worker that dies mid-paper is replaced and its papers read again. Replays recorded answers
(eder1994, truman2024); no API calls.

Run with: python tests/test_reading_workers.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import csv
import pickle
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "src"))

from parameter_extractor import api_client, pipeline
from parameter_extractor.config.run_config import RunConfig
from parameter_extractor.paper_queue import PaperQueue
from parameter_extractor.reading_workers import (CRASHED, READ_SILENCE_SEC, STALLED, Readers, ping_worker,
                                                 worker_count)
from test_paper_queue import EDER, TRUMAN, routed_send


def _have_papers() -> bool:
    if EDER.is_file() and TRUMAN.is_file():
        return True
    print("SKIP: needs eder1994.pdf and truman2024.pdf")
    return False


def _finished_queue(tmp: Path, workers: int, events: list):
    cfg = RunConfig.from_settings(api_key="x", output_dir=tmp)
    queue = PaperQueue([EDER, tmp / "missing.pdf", TRUMAN], cfg, reading_workers=workers,
                       on_change=lambda p: events.append((p.prefix, p.status)))
    queue.start()
    assert queue.wait(300)
    eder, missing, truman = queue.papers
    assert missing.status == "failed" and "not found" in missing.error, (missing.status, missing.error)
    assert eder.status == truman.status == "extracted", (eder.status, eder.error, truman.status, truman.error)
    eder.skipped, eder.figures_reviewed = [f.figure_id for f in eder.figures], True
    truman.figures_reviewed = True
    for p in (eder, truman):
        queue.finish_paper(p)
    return queue, queue.write_combined()


def test_papers_read_in_workers_give_the_same_datasets_as_on_a_thread():
    if not _have_papers():
        return
    with tempfile.TemporaryDirectory() as tmp, patch.object(api_client, "_send", routed_send):
        here_events, there_events = [], []
        here, here_out = _finished_queue(Path(tmp) / "thread", 0, here_events)
        there, there_out = _finished_queue(Path(tmp) / "workers", 2, there_events)
        rows = [list(csv.reader(open(out["csv"]))) for out in (here_out, there_out)]
        assert rows[0] == rows[1] and len(rows[0]) > 40
        for a, b in zip(here.papers, there.papers):
            if a.extraction is None:
                continue
            assert a.extraction.parsed.to_json() == b.extraction.parsed.to_json()
            assert [(f.figure_id, f.caption) for f in a.extraction.figures] == [
                (f.figure_id, f.caption) for f in b.extraction.figures]
            assert len(a.extraction.tables) == len(b.extraction.tables)
            assert b.extraction.ctx.run_dir.parent == there.out_dir
        # the workers' progress reached the queue: reading, then extracting, in that order
        for prefix in ("001", "003"):
            statuses = [s for p, s in there_events if p == prefix]
            assert "reading" in statuses and statuses.index("reading") < statuses.index("extracting"), statuses


def test_reading_parts_cross_a_process_boundary_and_come_back_whole():
    if not _have_papers():
        return
    with tempfile.TemporaryDirectory() as tmp:
        cfg = RunConfig.from_settings(api_key="x", output_dir=Path(tmp))
        ex = pipeline.read_paper(EDER, cfg)
        parts = pickle.loads(pickle.dumps(pipeline.reading_parts(ex)))
        back = pipeline.from_reading_parts(parts, cfg)
        assert back.parsed.to_json() == ex.parsed.to_json() and back.figures == ex.figures
        assert back.ctx.run_dir == ex.ctx.run_dir and back.ctx.total_steps == ex.ctx.total_steps
        assert back.ctx._step == ex.ctx._step and not back.structure_ready.is_set()


def test_cancelling_stops_the_reading_workers_at_once():
    if not _have_papers():
        return
    with tempfile.TemporaryDirectory() as tmp, patch.object(api_client, "_send", routed_send):
        cfg = RunConfig.from_settings(api_key="x", output_dir=Path(tmp))
        queue = PaperQueue([EDER, TRUMAN], cfg, reading_workers=2)
        queue.start()
        deadline = time.time() + 60
        while time.time() < deadline and not any(p.status == "reading" for p in queue.papers):
            time.sleep(0.02)
        assert any(p.status == "reading" for p in queue.papers), [p.status for p in queue.papers]
        workers = queue._readers.processes()
        assert workers
        stopped = time.time()
        queue.cancel()
        assert queue.wait(20)
        assert {p.status for p in queue.papers} <= {"cancelled", "extracted"}, [p.status for p in queue.papers]
        while time.time() - stopped < 10 and any(w.is_alive() for w in workers):
            time.sleep(0.05)
        assert not any(w.is_alive() for w in workers)
        assert time.time() - stopped < 10


def test_a_worker_that_dies_mid_paper_is_replaced_and_its_papers_read_again():
    if not _have_papers():
        return
    with tempfile.TemporaryDirectory() as tmp:
        cfg = RunConfig.from_settings(api_key="x", output_dir=Path(tmp))
        readers = Readers(2)
        try:
            readers.submit(0, EDER, cfg)
            readers.submit(1, TRUMAN, cfg)
            deadline = time.time() + 60
            while time.time() < deadline and not readers.processes():
                time.sleep(0.02)
            time.sleep(0.5)
            for w in readers.processes():          # as a crash in a PDF library would
                w.kill()
            first = readers.outcome(0)
            second = readers.outcome(1)
            assert first[0] == second[0] == "read", (first, second)
            assert readers._tries[0] == 2 and Path(first[1]["fields"]["pdf_path"]) == EDER
            # a paper whose reading breaks every time fails; the others are read
            readers.submit(2, EDER, cfg)
            readers._tries[2] = Readers.TRIES
            time.sleep(0.5)
            for w in readers.processes():
                w.kill()
            assert readers.outcome(2) == ("failed", CRASHED)
        finally:
            readers.close(stop=True)


def test_a_paper_whose_reading_makes_no_progress_is_stopped():
    """A worker that has sent nothing for READ_SILENCE_SEC (a PDF library looping) is stopped: its paper fails with
    a message saying so, the other papers are read again and come back."""
    if not _have_papers():
        return
    with tempfile.TemporaryDirectory() as tmp:
        cfg = RunConfig.from_settings(api_key="x", output_dir=Path(tmp))
        readers = Readers(2)
        try:
            readers.submit(0, EDER, cfg)
            readers.submit(1, TRUMAN, cfg)
            deadline = time.time() + 60
            while time.time() < deadline and 0 not in readers._heard:
                time.sleep(0.02)
            assert 0 in readers._heard, "no progress from the worker"
            readers._heard[0] -= READ_SILENCE_SEC + 1          # as if it had gone silent that long ago
            assert readers.outcome(0) == ("failed", STALLED.format(minutes=round(READ_SILENCE_SEC / 60)))
            second = readers.outcome(1)
            assert second[0] == "read", second
        finally:
            readers.close(stop=True)


def test_without_working_workers_the_papers_are_read_in_the_apps_process():
    """Workers that can't be started, or that end before reading anything (an install where they don't run): the
    queue reads its papers itself instead of failing them."""
    if not _have_papers():
        return
    import os
    from concurrent.futures import ProcessPoolExecutor
    from parameter_extractor import reading_workers

    def dying_pool(self):
        return ProcessPoolExecutor(max_workers=1, mp_context=self._context, initializer=os._exit, initargs=(3,))

    def no_workers(*a, **k):
        raise OSError("no processes here")

    for fault in ((reading_workers.Readers, "_new_pool", dying_pool), (reading_workers.Readers, "__init__", no_workers)):
        with tempfile.TemporaryDirectory() as tmp, patch.object(api_client, "_send", routed_send), patch.object(*fault):
            cfg = RunConfig.from_settings(api_key="x", output_dir=Path(tmp))
            queue = PaperQueue([EDER, TRUMAN], cfg, reading_workers=2)
            queue.start()
            assert queue.wait(300)
            assert [p.status for p in queue.papers] == ["extracted", "extracted"], (
                fault[1], [(p.status, p.error) for p in queue.papers])


def test_a_worker_can_be_started_and_reports_this_version():
    info = ping_worker()
    import os
    from parameter_extractor import __version__
    assert info["pid"] != os.getpid() and info["version"] == __version__
    assert worker_count(2) >= 1 and worker_count(64) <= max(1, (os.cpu_count() or 2) - 1)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All reading-worker tests passed.")
