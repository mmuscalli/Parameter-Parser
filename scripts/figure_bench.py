"""Re-read a queue's figures automatically with the suggestions it saved -- no requests, free (2026-11-29, the user:
work on the figures automatic reading can't parse yet). Each paper's figures are found again in its PDF (cached),
its saved figure_planner.fig<N>.output.json applied, and the automatic reader (digitizing/auto_figure.auto_digitize)
run; how many figures it reads and why the others aren't is printed, and every figure's outcome saved as JSON.

    ../.venv/bin/python scripts/figure_bench.py QUEUE_FOLDER OUT.json [--compare EARLIER.json]

A queue run with figures read automatically (or with the window's suggestions asked) has the suggestions. Compare
two outputs to see which figures a change made readable, and which it lost.
"""
from __future__ import annotations

import argparse
import glob
import json
import pickle
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
CACHE = ROOT / "runs" / ".figure_bench_cache"          # found figures per paper (runs/ is local, never pushed)


def bench(queue: Path) -> list:
    from parameter_extractor.digitizing.auto_figure import auto_digitize, figure_for
    from parameter_extractor.ingestion.figure_finder import find_figures
    from parameter_extractor.schemas.figures import FigurePlan
    out = []
    for run in sorted(p for p in queue.iterdir() if (p / "run_summary.json").is_file()):
        paper = run.name.rsplit("_", 1)[0]
        pdf = json.loads((run / "run_summary.json").read_text()).get("source_pdf")
        if not pdf or not Path(pdf).is_file():
            continue
        cache = CACHE / f"{paper}.pkl"
        if cache.is_file():
            figures = pickle.loads(cache.read_bytes())
        else:
            (CACHE / paper).mkdir(parents=True, exist_ok=True)
            figures = find_figures(pdf, CACHE / paper)
            cache.write_bytes(pickle.dumps(figures))
        for f in figures:
            saved = run / f"figure_planner.fig{re.sub(r'[^0-9]', '', f.figure_id)}.output.json"
            plan = FigurePlan.model_validate_json(saved.read_text()) if saved.is_file() else None
            rec = dict(paper=paper, fig=f.figure_id, kind=plan.plot_kind if plan else None,
                       data_plot=plan.is_data_plot if plan else None)
            try:
                r = auto_digitize(figure_for(f), plan)
                rec.update(easy=r.easy, reasons=r.reasons, summary=r.summary,
                           points=sum(len(s.points) for s in r.figure.series))
            except Exception as e:                     # one figure never stops the bench
                rec.update(easy=False, reasons=[f"error {type(e).__name__}: {e}"[:160]], summary="", points=0)
            out.append(rec)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("queue", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--compare", type=Path, help="an earlier output: the figures now read and those lost")
    args = ap.parse_args()
    out = bench(args.queue)
    args.out.write_text(json.dumps(out, indent=1))
    data = [x for x in out if x["data_plot"]]
    print(f"{len(out)} figures, {len(data)} data plots, {sum(x['easy'] for x in out)} read automatically")
    why = Counter(re.sub(r"\d+(\.\d+)?", "N", re.sub(r"^[^:]{0,30}: ", "", r))[:90]
                  for x in data if not x["easy"] for r in x["reasons"])
    for reason, n in why.most_common(12):
        print(f"  {n:4} {reason}")
    if args.compare:
        before = {(x["paper"], x["fig"]): x["easy"] for x in json.loads(args.compare.read_text())}
        now = {(x["paper"], x["fig"]): x["easy"] for x in out}
        print("now read:", [k for k, e in now.items() if e and not before.get(k)])
        print("lost:    ", [k for k, e in now.items() if before.get(k) and not e])


if __name__ == "__main__":
    main()
