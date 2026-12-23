"""
Offline tests for the full-extraction paper queue (paper_queue.py): papers read first (figures available
for review at once), extracted in parallel, finished one by one, a combined CSV with full_ids unique
across papers; a failing paper doesn't stop the others; cancelling. Replays recorded answers (eder1994,
truman2024); no API calls.

Run with: python tests/test_paper_queue.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import csv
import json
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "src"))

from parameter_extractor import api_client
from parameter_extractor.config.run_config import RunConfig
from parameter_extractor.paper_queue import PaperQueue, run_queue
from test_pipeline_offline import PDF as EDER, make_replay

TRUMAN = ROOT.parent / "Paper Files" / "Paper Lists" / "Initial Easy Papers" / "Truman2024" / "truman2024.pdf"
REPLAYS = {"eder1994": make_replay(ROOT / "runs" / "eder1994_auto"),
           "truman2024": make_replay(ROOT / "runs" / "truman2024_auto")}


def routed_send(ctx, **kw):
    """Each paper's recorded answers, by its run folder."""
    name = next(n for n in REPLAYS if Path(ctx.run_dir).name.startswith(n))
    return REPLAYS[name](ctx, **kw)


def test_queue_reads_extracts_and_combines():
    if not (EDER.is_file() and TRUMAN.is_file()):
        print("SKIP: needs eder1994.pdf and truman2024.pdf"); return
    events = []
    with tempfile.TemporaryDirectory() as tmp, patch.object(api_client, "_send", routed_send):
        cfg = RunConfig.from_settings(api_key="x", output_dir=Path(tmp))
        queue = PaperQueue([EDER, Path(tmp) / "missing.pdf", TRUMAN], cfg,
                           on_change=lambda p: events.append((p.prefix, p.status)))
        queue.start()
        assert queue.wait(300)
        eder, missing, truman = queue.papers
        assert [p.prefix for p in queue.papers] == ["001", "002", "003"]
        assert missing.status == "failed" and "not found" in missing.error
        assert eder.status == truman.status == "extracted"
        assert ("001", "reading") in events and ("001", "extracting") in events
        assert len(eder.figures) == 5 and not eder.ready_to_finish          # figures await review
        eder.skipped, eder.figures_reviewed = [f.figure_id for f in eder.figures], True
        truman.figures_reviewed = True
        assert eder.ready_to_finish and truman.ready_to_finish
        for p in (eder, truman):
            queue.finish_paper(p)
        assert eder.status == truman.status == "finished"
        assert eder.result.run_dir.parent == queue.out_dir                    # run folders inside the queue's
        out = queue.write_combined()
        rows = list(csv.DictReader(open(out["csv"])))
        assert out["finished"] == 2 and len(rows) == len(eder.result.rows) + len(truman.result.rows)
        ids = [r["full_id"] for r in rows]
        assert len(set(ids)) == len(ids) and ids[0].startswith("001") and ids[-1].startswith("003")
        papers = list(csv.DictReader(open(out["papers_csv"])))
        assert [p["status"] for p in papers] == ["finished", "failed", "finished"]
        assert out["observations"].read_text().count("full_id,") == 1          # one header
        record = json.loads(out["record"].read_text())                       # every paper's nested record in one
        assert [p["paper"]["id"] for p in record["papers"]] == ["001", "003"] and record["levels"][0]["id"] == "paper"


def test_queue_without_a_person_and_cancelling():
    if not EDER.is_file():
        print("SKIP: needs eder1994.pdf"); return
    with tempfile.TemporaryDirectory() as tmp, patch.object(api_client, "_send", routed_send):
        cfg = RunConfig.from_settings(api_key="x", output_dir=Path(tmp))
        queue = run_queue([EDER], cfg)                                       # command line: no reviews
        [paper] = queue.papers
        assert paper.status == "finished" and len(paper.result.rows) == 42
        assert len(paper.skipped) == 5                                       # figures skipped, not lost
        assert (queue.out_dir / "combined_extracted.csv").is_file()
        # an unexpected error while one paper is finished fails that paper only (a ValueError in a flag's
        # text stopped a whole queue before its papers.csv was written)
        from parameter_extractor import pipeline
        def broken(*a, **k):
            raise ValueError("Unknown format code 'g' for object of type 'str'")
        with patch.object(pipeline, "finish", broken):
            failing = run_queue([EDER], RunConfig.from_settings(api_key="x", output_dir=Path(tmp) / "again"))
        assert failing.papers[0].status == "failed" and "ValueError" in failing.papers[0].error
        assert (failing.out_dir / "papers.csv").is_file()
        cancel = threading.Event()
        cancel.set()
        stopped = PaperQueue([EDER, EDER.with_name("x.pdf")], cfg, cancel_event=cancel)
        stopped.start()
        assert stopped.wait(60) and {p.status for p in stopped.papers} == {"cancelled"}


def test_the_first_paper_caches_the_shared_instructions_before_the_rest_start():
    """Shared, cached instructions: the second paper sends nothing until the first paper's structure
    plan is back -- otherwise both would pay to write the same cached prefix."""
    if not (EDER.is_file() and TRUMAN.is_file()):
        print("SKIP: needs eder1994.pdf and truman2024.pdf"); return
    import threading
    calls, lock = [], threading.Lock()

    def send(ctx, **kw):
        name = Path(ctx.run_dir).name.split("_")[0]
        with lock:
            calls.append((name, api_client._streamed.stage, "start"))
        out = routed_send(ctx, **kw)
        with lock:
            calls.append((name, api_client._streamed.stage, "end"))
        return out
    with tempfile.TemporaryDirectory() as tmp, patch.object(api_client, "_send", send):
        queue = PaperQueue([EDER, TRUMAN], RunConfig.from_settings(api_key="x", output_dir=Path(tmp)), parallel=3)
        queue.start()
        assert queue.wait(300)
    first_plan_done = calls.index(("eder1994", "structure_planner", "end"))
    truman_start = min(i for i, c in enumerate(calls) if c[0] == "truman2024" and c[2] == "start")
    assert truman_start > first_plan_done, calls[:8]


def test_batch_mode_sends_each_request_as_its_own_batch():
    """E4 measured and not kept: pooling a queue's requests into shared batches made 12 papers take 16.3
    min instead of 6.3. A queue's papers have no shared collector; 12 run at once in batch mode."""
    from parameter_extractor.paper_queue import BATCH_PARALLEL
    if not (EDER.is_file() and TRUMAN.is_file()):
        print("SKIP: needs eder1994.pdf and truman2024.pdf"); return
    seen = []

    def send(ctx, **kw):
        seen.append(ctx.batch_collector)
        return routed_send(ctx, **kw)
    with tempfile.TemporaryDirectory() as tmp, patch.object(api_client, "_send", send):
        queue = PaperQueue([EDER, TRUMAN], RunConfig.from_settings(api_key="x", output_dir=Path(tmp),
                                                                   batch_mode=True))
        assert queue.parallel == BATCH_PARALLEL == 12
        queue.start()
        assert queue.wait(300)
        assert seen and all(c is None for c in seen)


def _suggested(groups, registry, remember=True):
    """'Add all as suggested', every value of the first group edited: what a reviewer might decide."""
    from parameter_extractor.ingestion.new_variables import VariableDecision
    out = []
    for g in groups:
        if g.kind == "assumed_value" or g.duplicate_of:
            continue
        known = registry.is_known_column(g.proposed_column)
        out.append(VariableDecision(alias_name=g.alias_name, kind=g.kind, column=g.proposed_column,
                                    action="existing_column" if known else "new_column", remember=remember))
    return out


def _run(tmp, name, finish_all):
    cfg = RunConfig.from_settings(api_key="x", output_dir=Path(tmp) / name, registry_path=Path(tmp) / name / "r.json")
    queue = PaperQueue([EDER, TRUMAN], cfg)
    queue.start()
    assert queue.wait(300)
    for p in queue.papers:
        p.skipped, p.figures_reviewed = [f.figure_id for f in p.figures], True
    finish_all(queue)
    return [Path(p.result.csv_path).read_text() for p in queue.papers], queue


def test_one_review_for_every_paper_builds_what_a_review_per_paper_did():
    """The queue's single review window (to_review on every paper first, then each built with carry_decisions)
    builds the same datasets as reviewing each paper as it is built -- remembered choices included -- and the
    review-only pass leaves the papers' answers as they were."""
    from parameter_extractor.ingestion.new_variables import carry_decisions
    if not (EDER.is_file() and TRUMAN.is_file()):
        print("SKIP: needs eder1994.pdf and truman2024.pdf"); return
    with tempfile.TemporaryDirectory() as tmp, patch.object(api_client, "_send", routed_send):
        def per_paper(queue):
            for p in queue.papers:
                queue.finish_paper(p, review=lambda g, u, r: _suggested(g, r))

        def all_at_once(queue):
            asked = {}
            for p in queue.papers:
                before = p.extraction.chemistry.model_dump_json()
                found = queue.to_review(p)
                assert p.extraction.chemistry.model_dump_json() == before      # copies normalized, not the paper
                if found:
                    groups, unfound, registry = found
                    asked[id(p)] = (groups, _suggested(groups, registry))
            assert asked
            for p in queue.papers:
                groups, decisions = asked.get(id(p), ([], []))
                queue.finish_paper(p, review=lambda now, u, r, g=groups, d=decisions: carry_decisions(now, g, d, r))

        old, q1 = _run(tmp, "per_paper", per_paper)
        new, q2 = _run(tmp, "all_at_once", all_at_once)
        assert all(p.status == "finished" for p in q1.papers + q2.papers)
        assert old == new
        assert (Path(tmp) / "per_paper" / "r.json").read_text() == (Path(tmp) / "all_at_once" / "r.json").read_text()


def test_the_whole_run_counts_things_to_check_by_kind_adding_up_to_the_total():
    from types import SimpleNamespace as NS
    from parameter_extractor import paper_queue
    from parameter_extractor.validation.plausibility_checks import Flag
    with tempfile.TemporaryDirectory() as tmp:
        def paper(prefix, flags, row_flags):
            res = NS(rows=[], paper_flags=flags, row_flags=row_flags, usage=[], run_dir=tmp)
            return paper_queue.QueuedPaper(item=None, prefix=prefix, status="finished", result=res)
        a = paper("001", [Flag("unit_unknown", "a"), Flag("unit_unknown", "b"), Flag("value_pointer", "c")],
                  {"001001001": [Flag("unit_unknown", "a")], "001001002": [Flag("unit_unknown", "b")]})
        b = paper("002", [Flag("unit_unknown", "d")], {})
        data = paper_queue.overview([a, b])
    # the same flag on a row and on the paper is one entry; the check tier adds up to the total
    kinds = {label: (papers, things, rows) for tier, label, _column, papers, things, rows in data["flag_kinds"]
             if tier == "check"}
    assert sum(t for _p, t, _r in kinds.values()) == data["totals"]["to_check"] == 4
    assert sorted(kinds.values()) == [(1, 1, 0), (2, 3, 2)]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All paper-queue tests passed.")
