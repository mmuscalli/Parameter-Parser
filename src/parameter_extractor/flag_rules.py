"""
The user's own flag rules (the user, 2026-12-17: "build a more robust framework where the user can actually create fully
new flags through the application itself ... create flag rules from the logic and parameters we already have / use").

A rule is part of a flag profile (flag_settings.Profile.rules, in <app data>/flag_profiles.json) and is checked on a
run's finished values -- its observations: each cell's value with where it came from and its confidence -- after the
app's own checks, so it applies to new runs and to rebuilds of earlier ones, every data pack alike. What it finds is a
flag on the row (kind 'rule.<id>'), listed in Things to check under the row like the app's own row flags, shown /
renamed / regrouped by the profile like any kind. The built-in profile has no rules: runs are unchanged.

Every type reuses logic the app already has:

  range     a number outside a range             (out_of_range: -20 to 400 °C, 0-100 % yield)
  compare   a number compared with another column or a number
  requires  a value without another              (no_starting_composition: products without starting compounds)
  text      text that contains words or matches a pattern
  source    where a value came from: calculated, assumed, from a figure / table / the whole paper, its confidence
            (derived_value, assumed_shared, low_confidence)
  set       across the rows of a set: missing on some, the same on all, or different    (set_gap, repeated_result,
            method_differs)
  formula   an expression of the formula language is true (formulas.py: arithmetic, comparisons, and / or,
            series_max ... over the row's experiment series, sum_of("regex") ...)

Columns are named as in the dataset; several can be given, separated by commas, and `*` stands for any text
(`sampled_*_%yield`). Values are in their column's unit (the unit its name ends with).

`try_on_folder` checks a rule on a finished run's or queue's saved values (free; nothing written).
"""
from __future__ import annotations

import csv
import fnmatch
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

PREFIX = "rule."                    # a rule's flags: kind 'rule.<id>'
GROUP = "rules"                     # Things to check's heading for them unless the profile says otherwise

TYPES: List[Tuple[str, str]] = [
    ("range", "A number outside a range"),
    ("compare", "A number compared with another column or a number"),
    ("requires", "A value without another"),
    ("text", "Text that contains or matches"),
    ("source", "Where a value came from"),
    ("set", "Across the rows of a set"),
    ("formula", "A formula is true"),
]
OPS = ["<", "<=", ">", ">=", "=", "!="]
OP_WORDS = {"<": "is less than", "<=": "is at most", ">": "is more than", ">=": "is at least", "=": "equals",
            "!=": "differs from"}
SOURCES: List[Tuple[str, str]] = [
    ("calculated", "calculated by the app or the paper"),
    ("assumed", "assumed or filled in from other rows"),
    ("figure", "read from a figure"),
    ("table", "read from a table"),
    ("whole_paper", "given for the whole paper"),
    ("below_high", "given with less than 'high' confidence"),
    ("low", "given with 'low' confidence"),
]
SET_CHECKS: List[Tuple[str, str]] = [
    ("gap", "is missing on some rows of a set that most rows give"),
    ("same", "is the same on every row of a set"),
    ("differs", "differs between the rows of a set"),
]
# columns that identify a row, never checked themselves
ROW_KEYS = {"entry_number", "full_id", "set_id", "sample_id", "row_type", "set_type", "run"}


def kind_of(rule_id: str) -> str:
    return PREFIX + rule_id


def is_rule(kind: str) -> bool:
    return bool(kind) and kind.startswith(PREFIX)


def blank(rule_type: str = "range") -> dict:
    """A new rule's settings (every field, so the editor and the files always have them)."""
    return {"id": "", "name": "", "type": rule_type, "enabled": True, "columns": "", "low": None, "high": None,
            "op": ">", "other": "", "tolerance": 0.0, "words": "", "regex": False, "source": "calculated",
            "set_check": "gap", "min_rows": 3, "expression": "", "advice": ""}


def normal(rule: dict) -> dict:
    """A rule as read from a file: every field present, unknown ones dropped."""
    out = blank(str(rule.get("type") or "range"))
    out.update({k: v for k, v in rule.items() if k in out})
    return out


# ---- the values a rule is checked on -------------------------------------------------------------------------------

@dataclass
class Cell:
    value: object
    origin: str = ""
    source: str = ""
    confidence: str = ""


@dataclass
class Table:
    """A paper's values: {row id: {column: Cell}}, in row order, with each row's set."""
    rows: Dict[str, Dict[str, Cell]] = field(default_factory=dict)
    sets: Dict[str, str] = field(default_factory=dict)              # row id -> its experiment series
    paper: str = ""

    @classmethod
    def from_observations(cls, observations: Iterable, paper: str = "") -> "Table":
        """From observations (objects or the observations CSV's dicts)."""
        t = cls(paper=paper)
        set_of: Dict[str, str] = {}
        for o in observations:
            get = (lambda k, o=o: o.get(k)) if isinstance(o, dict) else (lambda k, o=o: getattr(o, k, None))
            fid = str(get("full_id") or "")
            if not fid:
                continue
            column = str(get("column") or "")
            t.rows.setdefault(fid, {})[column] = Cell(_value(get("value")), str(get("origin") or ""),
                                                       str(get("source") or ""), str(get("confidence") or ""))
            set_of.setdefault(fid, str(get("set_id") or ""))
        for fid, cells in t.rows.items():
            run = _text(cells.get("run"))
            independent = (_text(cells.get("set_type")) or "").lower() == "independent"
            t.sets[fid] = f"row {fid}" if independent and not run else f"set {set_of.get(fid, '')} {run}".strip()
        return t

    def columns(self) -> List[str]:
        return list(dict.fromkeys(c for cells in self.rows.values() for c in cells))


def _value(v):
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            return s
    return v


def _text(cell: Optional[Cell]) -> str:
    return "" if cell is None or cell.value is None else str(cell.value)


def _number(cell: Optional[Cell]) -> Optional[float]:
    if cell is None or isinstance(cell.value, bool):
        return None
    if isinstance(cell.value, (int, float)):
        return float(cell.value)
    return None


def _filled(cell: Optional[Cell]) -> bool:
    return cell is not None and cell.value is not None and str(cell.value).strip() != ""


def _shown(v) -> str:
    return f"{v:g}" if isinstance(v, float) else str(v)


def columns_matching(spec: str, columns: Iterable[str]) -> List[str]:
    """The columns a rule names: names separated by commas, `*` for any text (case kept: column names are exact)."""
    columns = list(columns)
    out: List[str] = []
    for part in (p.strip() for p in (spec or "").split(",")):
        if not part:
            continue
        if "*" in part or "?" in part:
            out += [c for c in columns if fnmatch.fnmatchcase(c, part) and c not in ROW_KEYS]
        elif part in columns:
            out.append(part)
    return list(dict.fromkeys(out))


# ---- checking ------------------------------------------------------------------------------------------------------

class RuleError(ValueError):
    """A rule that can't be checked as it is (no columns, a bad pattern or formula): said in the editor."""


def problem(rule: dict) -> str:
    """What stops a rule from being checked, in words ('' = nothing)."""
    r = normal(rule)
    t = r["type"]
    if t not in dict(TYPES):
        return f"unknown type '{t}'"
    if t == "formula":
        if not str(r["expression"]).strip():
            return "write the formula"
        from parameter_extractor.formulas import FormulaError, parse
        try:
            parse(r["expression"])
        except FormulaError as e:
            return str(e)
        return ""
    if not str(r["columns"]).strip():
        return "name the column(s) to check"
    if t == "range" and r["low"] is None and r["high"] is None:
        return "give a lowest value, a highest value, or both"
    if t == "range" and r["low"] is not None and r["high"] is not None and float(r["low"]) > float(r["high"]):
        return "the lowest value is above the highest"
    if t == "compare" and not str(r["other"]).strip():
        return "give the other column or a number"
    if t == "compare" and r["op"] not in OPS:
        return f"unknown comparison '{r['op']}'"
    if t == "requires" and not str(r["other"]).strip():
        return "name the column(s) that should have a value too"
    if t == "text":
        if not str(r["words"]).strip():
            return "give the words or the pattern"
        if r["regex"]:
            try:
                re.compile(r["words"])
            except re.error as e:
                return f"the pattern can't be read: {e}"
    if t == "source" and r["source"] not in dict(SOURCES):
        return f"unknown source '{r['source']}'"
    if t == "set" and r["set_check"] not in dict(SET_CHECKS):
        return f"unknown set check '{r['set_check']}'"
    return ""


def describe(rule: dict) -> str:
    """The rule in one sentence: 'Flags a row when ...'."""
    r = normal(rule)
    t, cols = r["type"], str(r["columns"]).strip() or "(no column)"
    if t == "range":
        lo, hi = r["low"], r["high"]
        if lo is not None and hi is not None:
            what = f"is outside {_shown(float(lo))} to {_shown(float(hi))}"
        elif lo is not None:
            what = f"is below {_shown(float(lo))}"
        else:
            what = f"is above {_shown(float(hi or 0))}"
        return f"Flags a row when a value of {cols} {what} (in the column's own unit)."
    if t == "compare":
        tol = float(r["tolerance"] or 0)
        return (f"Flags a row when {cols} {OP_WORDS.get(r['op'], r['op'])} {str(r['other']).strip() or '(nothing)'}"
                + (f" (by more than {tol:g} %)" if tol and r["op"] != "=" else "") + ".")
    if t == "requires":
        return f"Flags a row that has a value of {cols} but none of {str(r['other']).strip() or '(nothing)'}."
    if t == "text":
        how = f"matches the pattern /{r['words']}/" if r["regex"] else f"contains '{r['words']}' (any case)"
        return f"Flags a row when the text of {cols} {how}."
    if t == "source":
        return f"Flags a row when a value of {cols} was {dict(SOURCES).get(r['source'], r['source'])}."
    if t == "set":
        n = int(r["min_rows"] or 2)
        return (f"Flags rows where {cols} {dict(SET_CHECKS).get(r['set_check'], r['set_check'])} "
                f"(sets of {n} rows or more).")
    if t == "formula":
        return f"Flags a row when the formula {str(r['expression']).strip() or '(none)'} is true."
    return ""


def check(rule: dict, table: Table) -> List[Tuple[str, str, List[str]]]:
    """[(row id, what was found, the columns it is about)] for one paper. Raises RuleError for a rule that can't be
    checked."""
    r = normal(rule)
    why = problem(r)
    if why:
        raise RuleError(why)
    t = r["type"]
    if t == "formula":
        return _check_formula(r, table)
    if t == "set":
        return _check_set(r, table)
    cols = columns_matching(r["columns"], table.columns())
    found: List[Tuple[str, str, List[str]]] = []
    for fid, cells in table.rows.items():
        hits: List[Tuple[str, str]] = []                 # (column, words)
        if t == "requires":
            have = [c for c in cols if _filled(cells.get(c))]
            others = columns_matching(r["other"], table.columns())
            if have and not any(_filled(cells.get(c)) for c in others):
                hits.append((have[0], f"{', '.join(have[:4])}{' ...' if len(have) > 4 else ''} given, but no value "
                                      f"of {str(r['other']).strip()}"))
        for c in cols if t != "requires" else ():
            cell = cells.get(c)
            if not _filled(cell):
                continue
            words = _one(r, c, cell, cells)
            if words:
                hits.append((c, words))
        if hits:
            found.append((fid, "; ".join(w for _c, w in hits), [c for c, _w in hits]))
    return found


def _one(r: dict, column: str, cell: Cell, cells: Dict[str, Cell]) -> str:
    t = r["type"]
    if t == "range":
        x = _number(cell)
        if x is None:
            return ""
        lo, hi = r["low"], r["high"]
        if lo is not None and x < float(lo):
            return f"{column} = {_shown(x)}, below {_shown(float(lo))}"
        if hi is not None and x > float(hi):
            return f"{column} = {_shown(x)}, above {_shown(float(hi))}"
        return ""
    if t == "compare":
        x = _number(cell)
        if x is None:
            return ""
        other = str(r["other"]).strip()
        try:
            y, named = float(other), other
        except ValueError:
            y, named = _number(cells.get(other)), other
            if y is None:
                return ""
            named = f"{other} = {_shown(y)}"
        tol = float(r["tolerance"] or 0) / 100.0
        margin = tol * max(abs(x), abs(y))
        op = r["op"]
        hit = {"<": x < y - margin, "<=": x <= y + margin, ">": x > y + margin, ">=": x >= y - margin,
               "=": abs(x - y) <= margin, "!=": abs(x - y) > margin}[op]
        return f"{column} = {_shown(x)} {OP_WORDS[op]} {named}" if hit else ""
    if t == "text":
        text = _text(cell)
        hit = re.search(r["words"], text) if r["regex"] else str(r["words"]).lower() in text.lower()
        return f"{column} = '{text[:80]}'" if hit else ""
    if t == "source":
        origin, source, conf = cell.origin.lower(), cell.source.lower(), cell.confidence.lower()
        hit = {"calculated": origin == "calculated" or "derived" in origin or "calculated" in source,
               "assumed": "assumed" in origin,
               "figure": source.startswith(("fig", "figure")) or "series conditions" in origin,
               "table": source.startswith("table"),
               "whole_paper": "whole paper" in origin,
               "below_high": conf in ("medium", "low"),
               "low": conf == "low"}[r["source"]]
        if not hit:
            return ""
        where = f" ({cell.origin}{', ' + cell.source if cell.source else ''}" \
                f"{', confidence ' + cell.confidence if cell.confidence else ''})"
        return f"{column} = {_shown(cell.value)}{where}"
    return ""


def _check_set(r: dict, table: Table) -> List[Tuple[str, str, List[str]]]:
    by_set: Dict[str, List[str]] = {}
    for fid in table.rows:
        by_set.setdefault(table.sets.get(fid, ""), []).append(fid)
    cols = columns_matching(r["columns"], table.columns())
    found: Dict[str, List[Tuple[str, str]]] = {}
    n_min = max(2, int(r["min_rows"] or 2))
    for series, members in by_set.items():
        if len(members) < n_min or series.startswith("row "):
            continue
        for c in cols:
            have = [f for f in members if _filled(table.rows[f].get(c))]
            values = {_shown(table.rows[f][c].value) for f in have}
            check = r["set_check"]
            if check == "gap" and have and len(have) > len(members) - len(have) and len(have) < len(members):
                value = next(iter(values)) if len(values) == 1 else "values"
                for f in members:
                    if f not in have:
                        found.setdefault(f, []).append(
                            (c, f"no {c}, which {len(have)} other row(s) of its {series} give ({value})"))
            elif check == "same" and len(have) == len(members) and len(values) == 1:
                for f in members:
                    found.setdefault(f, []).append((c, f"{c} = {next(iter(values))} on all {len(members)} rows of its "
                                                       f"{series}"))
            elif check == "differs" and len(values) > 1:
                shown = ", ".join(sorted(values)[:5]) + (" ..." if len(values) > 5 else "")
                for f in have:
                    found.setdefault(f, []).append((c, f"{c} = {_shown(table.rows[f][c].value)}; its {series} has "
                                                       f"{len(values)} different values ({shown})"))
    return [(f, "; ".join(w for _c, w in hits), [c for c, _w in hits]) for f, hits in found.items()]


def _check_formula(r: dict, table: Table) -> List[Tuple[str, str, List[str]]]:
    from parameter_extractor.formulas import MISSING, SERIES, evaluate, parse, referenced_columns
    tree = parse(r["expression"])
    used = referenced_columns(tree)
    records = {fid: {c: (cell.value if isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool)
                         else None) for c, cell in cells.items()} for fid, cells in table.rows.items()}
    series: Dict[str, list] = {}
    for fid, rec in records.items():
        series.setdefault(table.sets.get(fid, ""), []).append(rec)
    found = []
    for fid, rec in records.items():
        try:
            value = evaluate(tree, {**rec, SERIES: series[table.sets.get(fid, "")]})
        except (ZeroDivisionError, ValueError, OverflowError, TypeError):
            continue
        if value is MISSING or not value:
            continue
        shown = ", ".join(f"{c} = {_shown(rec[c])}" for c in used if rec.get(c) is not None)
        found.append((fid, f"{r['expression']}" + (f" with {shown}" if shown else ""), [c for c in used
                                                                                      if rec.get(c) is not None]))
    return found


def flags(rules: List[dict], table: Table, labels: Optional[Dict[str, str]] = None) -> Dict[str, list]:
    """{row id: [Flag]} for a paper's values under a profile's rules (enabled ones that can be checked)."""
    from parameter_extractor.validation.plausibility_checks import Flag
    out: Dict[str, list] = {}
    for raw in rules:
        r = normal(raw)
        if not r["enabled"] or not r["id"] or problem(r):
            continue
        name = (labels or {}).get(kind_of(r["id"])) or r["name"] or r["id"]
        for fid, words, _cols in check(r, table):
            advice = str(r["advice"]).strip()
            out.setdefault(fid, []).append(Flag(kind_of(r["id"]), f"{name}: {words}." + (f" {advice}" if advice
                                                                                          else "")))
    return out


# ---- trying a rule on saved runs ------------------------------------------------------------------------------------

@dataclass
class Trial:
    papers: int = 0
    rows: int = 0
    flagged: List[Tuple[str, str, str]] = field(default_factory=list)      # (paper, row id, what was found)

    def summary(self) -> str:
        if not self.papers:
            return "No finished run found in that folder (it holds no *_observations.csv)."
        n = len({(p, r) for p, r, _w in self.flagged})
        return (f"Would flag {n} of {self.rows} row(s) in {len({p for p, _r, _w in self.flagged})} of "
                f"{self.papers} paper(s).")


def observation_files(folder: Path) -> List[Path]:
    """A run's observations, or every run's of a queue (its papers' folders), or of a folder of runs."""
    folder = Path(folder)
    own = sorted(folder.glob("*_observations.csv"))
    return own or sorted(folder.glob("*/*_observations.csv"))[:500]


def try_on_folder(rule: dict, folder: Path) -> Trial:
    """What a rule would flag on a finished run's (or queue's) saved values. Free; nothing written."""
    trial = Trial()
    for path in observation_files(folder):
        try:
            with path.open(encoding="utf-8", newline="") as fh:
                table = Table.from_observations(csv.DictReader(fh), paper=path.name.removesuffix("_observations.csv"))
        except (OSError, csv.Error, UnicodeDecodeError):
            continue
        trial.papers += 1
        trial.rows += len(table.rows)
        trial.flagged += [(table.paper, fid, words) for fid, words, _c in check(rule, table)]
    return trial


# ---- the columns a rule can name (for the editor's completion) -------------------------------------------------------

_known: List[str] = []


def known_columns() -> List[str]:
    """Every column of every data pack the app has (its own and the user's), for completing names in the editor."""
    global _known
    if _known:
        return _known
    out: List[str] = []
    try:
        from parameter_extractor import packs
        from parameter_extractor.pack_editing import PackDraft
        for pack in packs.available().values():
            try:
                out += PackDraft.load(pack.folder).all_columns()
            except Exception:                    # noqa: BLE001 -- a pack that can't be read: its columns left out
                continue
    except Exception:                            # noqa: BLE001
        pass
    _known = sorted(dict.fromkeys(c for c in out if c and c not in ROW_KEYS))
    return _known


# ---- a rule like one of the app's own flags (the Flags window's "Make a rule like this") -----------------------------

LIKE: Dict[str, dict] = {
    "out_of_range": {"type": "range", "columns": "initial_temperature_C, sampled_temperature_C", "low": -20.0,
                     "high": 400.0},
    "low_confidence": {"type": "source", "columns": "*", "source": "below_high"},
    "derived_value": {"type": "source", "columns": "*", "source": "calculated"},
    "assumed_shared": {"type": "source", "columns": "*", "source": "assumed"},
    "assumed_default": {"type": "source", "columns": "*", "source": "assumed"},
    "set_gap": {"type": "set", "columns": "initial_*", "set_check": "gap", "min_rows": 3},
    "repeated_result": {"type": "set", "columns": "sampled_*", "set_check": "same", "min_rows": 3},
    "method_differs": {"type": "set", "columns": "analysis_*", "set_check": "differs", "min_rows": 2},
    "no_starting_composition": {"type": "requires", "columns": "sampled_*", "other": "initial_*, stock_*"},
    "value_range": {"type": "text", "columns": "*_range_*", "words": ":"},
}


def like(kind_id: str, name: str) -> Optional[dict]:
    """A new rule that flags what an app's kind flags, to change; None when no rule type can."""
    base = LIKE.get(kind_id)
    if base is None:
        return None
    rule = blank(base["type"])
    rule.update(base)
    rule["name"] = f"{name} (my rule)"
    return rule
