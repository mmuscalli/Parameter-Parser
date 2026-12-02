"""Checking a data pack's rules on the user's own runs (the user, 2026-12-02: the synthetic-answers tests, user-side --
"to help evaluate with their own pack steps and recorded answers"). Free: every check is a rebuild from a run's saved
answers (resume.py), nothing is asked of a model, and nothing is written into the runs checked.

Two checks per run:
- **What the change did** (`check_changes`): the run rebuilt with the data pack as it is now, against the dataset the
  run saved. Lists the values that changed, and -- where the user corrected values in review (corrections.py) --
  the corrections the app now gets right by itself, and the corrected values it got right before and now doesn't.
  For a change to the pack's rules, units, formulas, fill settings or label columns. A change to what a step ASKS
  (a column's description, a rule) can't be seen this way: the saved answers are reused (the rebuild notes that the
  request changed); that needs new runs.
- **Which values are protected** (`plant_mistakes`): the mistakes steps really make, planted one column at a time in
  a copy of the saved answers of a configurable step (rows of `values` with a `parameter`): a value LEFT OUT on every
  row, and ONE VALUE (the first row's) given for the whole paper. Each is rebuilt and compared with the unplanted
  rebuild: repaired (every value back), flagged (a new flag names the column), or silent. Only columns whose values
  differ between rows are tried (for others both mistakes change nothing). Built-in steps' own answer formats
  (chemistry, analysis) aren't planted yet.

The user's registry is copied for the rebuilds, so a check never changes what the app remembers."""
from __future__ import annotations

import csv
import json
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

Cell = Tuple[str, str]
KINDS = {"left_out": "left out on every row", "one_value": "one value for the whole paper"}


@dataclass
class Change:
    full_id: str
    column: str
    before: str                  # the app's own value in the saved run (before any correction)
    after: str                   # the app's own value now
    corrected: str = ""          # the user's correction of this cell, if any


@dataclass
class ChangeCheck:
    run: str
    paper: str
    changed: List[Change] = field(default_factory=list)     # cells the user didn't correct
    fixed: List[Change] = field(default_factory=list)       # corrected cells the app now gets right itself
    lost: List[Change] = field(default_factory=list)        # corrected cells it got right before and now doesn't
    request_changed: List[str] = field(default_factory=list)   # steps whose request differs from the saved answer's
    error: str = ""


@dataclass
class Planted:
    run: str
    paper: str
    step: str
    column: str
    kind: str                    # left_out / one_value
    rows: int                    # rows that had a value
    outcome: str = ""            # repaired / flagged / silent / failed
    detail: str = ""


ProgressFn = Optional[Callable[[str], None]]


# ---- the run folders -------------------------------------------------------------------------------------------------

def run_folders(folders) -> List[Path]:
    """Run folders from run or queue folders (a queue: its papers)."""
    from parameter_extractor import resume
    out = []
    for f in folders:
        f = Path(f)
        if resume.is_queue_folder(f) and not (f / resume.CONFIG_FILE).is_file():
            out += [Path(p["run_dir"]) for p in resume.queue_papers(f) if p.get("run_dir")]
        else:
            out.append(f)
    return out


def _cells(run_dir: Path) -> Dict[Cell, str]:
    """The app's own value of every cell (observations.csv: the value, or the extracted one where it was corrected)."""
    obs = next(Path(run_dir).glob("*_observations.csv"), None)
    out: Dict[Cell, str] = {}
    if obs is None:
        return out
    with open(obs, newline="", encoding="utf-8") as f:
        for o in csv.DictReader(f):
            own = o.get("extracted_value", "") if o.get("corrected") else o.get("value", "")
            out[(o.get("full_id", ""), o.get("column", ""))] = own or ""
    return out


def _flags(run_dir: Path) -> List[dict]:
    """The run's flags about values (not notes about the run: 'Rebuilt from the earlier run ...')."""
    from parameter_extractor.flag_targets import NOT_ABOUT_VALUES
    path = Path(run_dir) / "plausibility_flags.json"
    if not path.is_file():
        return []
    data = json.loads(path.read_text())
    flags = list(data.get("paper_level", [])) + [f for fs in (data.get("rows") or {}).values() for f in fs]
    return [f for f in flags if f.get("kind") not in NOT_ABOUT_VALUES and f.get("kind") != "reused_answer"]


def _same(a: str, b: str) -> bool:
    if a == b:
        return True
    try:
        x, y = float(a), float(b)
    except (TypeError, ValueError):
        return False
    return abs(x - y) <= max(1e-6 * max(abs(x), abs(y)), 1e-9)


class _Rebuilder:
    """Rebuilds into a scratch folder, with a copy of the user's registry."""

    def __init__(self, base=None):
        from parameter_extractor.config.run_config import RunConfig
        from parameter_extractor.registry import default_registry_path
        self.tmp = Path(tempfile.mkdtemp(prefix="pack_check_"))
        registry = default_registry_path()
        copy = self.tmp / "registry.json"
        if registry and Path(registry).is_file():
            shutil.copy(registry, copy)
        self.base = base or RunConfig(api_key="", output_dir=self.tmp / "out")
        self.base.registry_path = copy
        self.base.output_dir = self.tmp / "out"

    def rebuild(self, old: Path) -> Path:
        from parameter_extractor import resume
        result = resume.resume_run(Path(old), self.base, rebuild=True)
        return Path(result.run_dir)

    def copy(self, old: Path, name: str) -> Path:
        dest = self.tmp / "copies" / name
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(old, dest, ignore=shutil.ignore_patterns("page_images"))
        return dest

    def close(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)


def _paper(run_dir: Path) -> str:
    obs = next(Path(run_dir).glob("*_observations.csv"), None)
    return obs.name.removesuffix("_observations.csv") if obs else Path(run_dir).name


# ---- what the change did ---------------------------------------------------------------------------------------------

def check_changes(run_dir: Path, rebuilder: Optional[_Rebuilder] = None) -> ChangeCheck:
    from parameter_extractor import corrections as corr
    run_dir = Path(run_dir)
    out = ChangeCheck(run=str(run_dir), paper=_paper(run_dir))
    own = rebuilder or _Rebuilder()
    try:
        # rebuilt from a copy without the corrections: carried over, they would hide the app's own new values
        copy = own.copy(run_dir, f"{out.paper}_changes")
        for name in (corr.CORRECTIONS_FILE, corr.CHECKED_FILE):
            (copy / name).unlink(missing_ok=True)
        new = own.rebuild(copy)
        before, after = _cells(run_dir), _cells(new)
        corrected = {k: c.value for k, c in corr.load(run_dir).items()}
        for cell in sorted(set(before) | set(after)):
            b, a = before.get(cell, ""), after.get(cell, "")
            fixed = corrected.get(cell)
            if fixed is not None:
                if _same(a, fixed) and not _same(b, fixed):
                    out.fixed.append(Change(*cell, b, a, fixed))
                elif _same(b, fixed) and not _same(a, fixed):
                    out.lost.append(Change(*cell, b, a, fixed))
            elif not _same(a, b):
                out.changed.append(Change(*cell, b, a))
        for audit in new.glob("*.audit.json"):
            if json.loads(audit.read_text()).get("request_changed"):
                out.request_changed.append(audit.name.removesuffix(".audit.json"))
    except Exception as e:                       # noqa: BLE001 -- one run's problem doesn't stop the others
        out.error = f"{type(e).__name__}: {e}"
    finally:
        if rebuilder is None:
            own.close()
    return out


# ---- which values are protected --------------------------------------------------------------------------------------

def _step_answers(run_dir: Path) -> Dict[str, dict]:
    """The configurable steps' saved answers: {step: answer} for those with rows of values."""
    out = {}
    for f in Path(run_dir).glob("*.output.json"):
        try:
            data = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("rows"), list) and \
                all(isinstance(r, dict) and isinstance(r.get("values"), list) for r in data["rows"]):
            out[f.name.removesuffix(".output.json")] = data
    return out


def _key(v: dict) -> str:
    return v.get("text") or str(v.get("value"))


def candidates(run_dir: Path) -> List[Tuple[str, str, int]]:
    """(step, column, rows) a mistake can be planted in: values given per set or row that differ between them."""
    out = []
    for step, data in sorted(_step_answers(run_dir).items()):
        per: Dict[str, List[dict]] = {}
        for row in data["rows"]:
            if not (row.get("set_label") or row.get("sample_label")):
                continue                      # paper-wide: nothing to leave out row by row
            for v in row["values"]:
                per.setdefault(v.get("parameter", ""), []).append(v)
        for column, values in sorted(per.items()):
            if column and len(values) >= 2 and len({_key(v) for v in values}) >= 2:
                out.append((step, column, len(values)))
    return out


def _plant(folder: Path, step: str, column: str, kind: str) -> None:
    path = folder / f"{step}.output.json"
    data = json.loads(path.read_text())
    first = None
    for row in data["rows"]:
        if not (row.get("set_label") or row.get("sample_label")):
            continue
        keep = []
        for v in row["values"]:
            if v.get("parameter") == column:
                first = first or dict(v)
            else:
                keep.append(v)
        row["values"] = keep
    if kind == "one_value" and first is not None:
        first.update(set_label="", sample_label="")
        paper = next((r for r in data["rows"] if not (r.get("set_label") or r.get("sample_label"))), None)
        if paper is None:
            paper = {"set_label": "", "sample_label": "", "values": []}
            data["rows"].insert(0, paper)
        paper["values"].append(first)
    path.write_text(json.dumps(data))


def plant_mistakes(run_dir: Path, rebuilder: Optional[_Rebuilder] = None, limit: int = 8,
                   progress: ProgressFn = None, cancel=None) -> List[Planted]:
    run_dir = Path(run_dir)
    paper = _paper(run_dir)
    own = rebuilder or _Rebuilder()
    out: List[Planted] = []
    try:
        base_copy = own.copy(run_dir, f"{paper}_0")
        baseline_dir = own.rebuild(base_copy)
        baseline, base_flags = _cells(baseline_dir), _flags(baseline_dir)
        seen = {json.dumps(f, sort_keys=True) for f in base_flags}
        n = 0
        for step, column, rows in candidates(run_dir)[:limit]:
            for kind in KINDS:
                n += 1
                if cancel is not None and cancel.is_set():
                    return out
                p = Planted(str(run_dir), paper, step, column, kind, rows)
                if progress:
                    progress(f"{paper}: {column} {KINDS[kind]}")
                try:
                    folder = own.copy(run_dir, f"{paper}_{n}")
                    _plant(folder, step, column, kind)
                    new = own.rebuild(folder)
                    got = _cells(new)
                    want = {c: v for c, v in baseline.items() if c[1] == column and v != ""}
                    wrong = [c for c, v in want.items() if not _same(got.get(c, ""), v)]
                    fresh = [f for f in _flags(new) if json.dumps(f, sort_keys=True) not in seen
                             and column in (f.get("message") or "")]
                    if not wrong:
                        p.outcome, p.detail = "repaired", f"all {len(want)} value(s) back"
                    elif fresh:
                        p.outcome = "flagged"
                        p.detail = f"{len(wrong)} of {len(want)} value(s) wrong; flagged: {fresh[0]['message'][:160]}"
                    else:
                        p.outcome = "silent"
                        p.detail = f"{len(wrong)} of {len(want)} value(s) wrong or missing, no flag names {column}"
                except Exception as e:           # noqa: BLE001
                    p.outcome, p.detail = "failed", f"{type(e).__name__}: {e}"
                out.append(p)
    finally:
        if rebuilder is None:
            own.close()
    return out


# ---- several runs, and a report --------------------------------------------------------------------------------------

@dataclass
class Report:
    changes: List[ChangeCheck] = field(default_factory=list)
    planted: List[Planted] = field(default_factory=list)
    nothing_to_plant: List[str] = field(default_factory=list)     # papers with no column that differs between rows


def check_runs(folders, plant: bool = True, limit: int = 8, progress: ProgressFn = None, cancel=None) -> Report:
    report = Report()
    rebuilder = _Rebuilder()
    try:
        for run in run_folders(folders):
            if cancel is not None and cancel.is_set():
                break
            if progress:
                progress(f"{_paper(run)}: rebuilding with the data pack as it is now")
            report.changes.append(check_changes(run, rebuilder))
            if plant and not report.changes[-1].error:
                found = plant_mistakes(run, rebuilder, limit, progress, cancel)
                report.planted += found
                if not found:
                    report.nothing_to_plant.append(_paper(run))
    finally:
        rebuilder.close()
    return report


def report_text(report: Report, most: int = 12) -> str:
    lines = []
    for c in report.changes:
        lines.append(f"== {c.paper}  ({c.run})")
        if c.error:
            lines.append(f"   could not be rebuilt: {c.error}")
            continue
        if c.request_changed:
            lines.append(f"   asked differently now (saved answers reused, so not checked): {', '.join(c.request_changed)}")
        lines.append(f"   {len(c.changed)} value(s) changed; your corrections: {len(c.fixed)} now found by the app, "
                     f"{len(c.lost)} no longer")
        for label, items in (("now found", c.fixed), ("no longer found", c.lost), ("changed", c.changed)):
            for ch in items[:most]:
                lines.append(f"     {label}: {ch.full_id} {ch.column}: {ch.before or '(empty)'} -> {ch.after or '(empty)'}"
                             + (f" (your value {ch.corrected})" if ch.corrected else ""))
            if len(items) > most:
                lines.append(f"     ... {len(items) - most} more {label}")
    if report.nothing_to_plant:
        lines.append(f"== No mistakes planted in {', '.join(report.nothing_to_plant)}: no configurable step's answer "
                     f"gives a column different values on different rows (the chemistry step's and digitized "
                     f"figures' values aren't planted yet)")
    if report.planted:
        lines.append("== Planted mistakes (repaired / flagged / silent)")
        for p in report.planted:
            lines.append(f"   {p.paper} {p.column} ({p.step}), {KINDS.get(p.kind, p.kind)}: {p.outcome} -- {p.detail}")
        counts = {k: sum(p.outcome == k for p in report.planted) for k in ("repaired", "flagged", "silent", "failed")}
        lines.append("   " + ", ".join(f"{n} {k}" for k, n in counts.items() if n))
    return "\n".join(lines)


# ---- the runs a window offers ----------------------------------------------------------------------------------------

@dataclass
class RunInfo:
    folder: Path
    name: str                    # the paper's, or the queue's folder name
    pack: str                    # the data pack id it was made with
    made: float                  # when (the folder's time)
    papers: int = 1              # a queue: its papers
    corrections: int = 0         # values corrected in review
    queue: bool = False


def _settings(run: Path) -> dict:
    try:
        data = json.loads((run / "run_config.json").read_text())
    except (OSError, ValueError):
        return {}
    return data.get("config", data) if isinstance(data, dict) else {}


def list_runs(results: Path, limit: int = 300) -> List[RunInfo]:
    """The runs and queues in a results folder (newest first): what the window lists to check."""
    from parameter_extractor import corrections as corr
    from parameter_extractor import resume
    results = Path(results)
    out: List[RunInfo] = []
    if not results.is_dir():
        return out
    for d in sorted((p for p in results.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True):
        try:                                     # a folder of an older version, or not a run: left out
            if (d / resume.CONFIG_FILE).is_file():
                out.append(RunInfo(d, _paper(d), _settings(d).get("pack", ""), d.stat().st_mtime,
                                   corrections=len(corr.load(d))))
            elif resume.is_queue_folder(d):
                papers = run_folders([d])
                if papers:
                    out.append(RunInfo(d, d.name, _settings(papers[0]).get("pack", ""), d.stat().st_mtime,
                                       papers=len(papers), corrections=sum(len(corr.load(p)) for p in papers),
                                       queue=True))
        except Exception:                        # noqa: BLE001
            continue
        if len(out) >= limit:
            break
    return out
