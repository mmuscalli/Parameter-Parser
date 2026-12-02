"""Score a run's dataset against a synthetic paper's truth (papers/truth.json; README). Values match within 1%
(0.005 absolute for small yields). For each paper:
- found: expected (column, value) rows present, counted up to the number expected
- extra: rows with a value in an expected column that isn't one of the expected values
- never: values of another kind in a column they must not be in
- rows: expected tuples found together on one row
Usage: score.py PAPER RUN_FOLDER [RUN_FOLDER ...]"""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

TRUTH = json.loads((Path(__file__).parent / "papers" / "truth.json").read_text())


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= max(0.01 * max(abs(a), abs(b)), 0.005)


def dataset(run: Path) -> list:
    f = next(run.glob("*_extracted.csv"))
    return list(csv.DictReader(open(f, newline="", encoding="utf-8")))


def score(paper: str, run: Path) -> dict:
    t, rows = TRUTH[paper], dataset(run)
    found = expected = extra = 0
    missing_cols = []
    for col, want in t["values"].items():
        want = {float(k): n for k, n in want.items()}
        expected += sum(want.values())
        got = [_num(r.get(col)) for r in rows if _num(r.get(col)) is not None]
        if col not in (rows[0] if rows else {}):
            missing_cols.append(col)
        left = dict(want)
        for g in got:
            hit = next((k for k in left if left[k] > 0 and _same(g, k)), None)
            if hit is None:
                extra += 1
            else:
                left[hit] -= 1
                found += 1
    never = []
    for col, bad in t["never"].items():
        for r in rows:
            g = _num(r.get(col))
            if g is not None and any(_same(g, b) for b in bad):
                never.append(f"{r.get('full_id')} {col}={g:g}")
    tuples = sum(any(all(_num(r.get(c)) is not None and _same(_num(r.get(c)), float(v)) for c, v in want.items())
                     for r in rows) for want in t["rows"])
    return {"found": found, "expected": expected, "extra": extra, "never": never, "rows": tuples,
            "rows_expected": len(t["rows"]), "missing_columns": missing_cols, "dataset_rows": len(rows)}


if __name__ == "__main__":
    paper = sys.argv[1]
    for run in sys.argv[2:]:
        s = score(paper, Path(run))
        print(f"{Path(run).name:40} found {s['found']}/{s['expected']} extra {s['extra']} never {len(s['never'])} "
              f"rows {s['rows']}/{s['rows_expected']} ({s['dataset_rows']} dataset rows)"
              + (f" missing columns {s['missing_columns']}" if s["missing_columns"] else ""))
        for n in s["never"][:6]:
            print("     never:", n)
