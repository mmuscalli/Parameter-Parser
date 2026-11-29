"""
Formulas: calculations a research area declares without code (the user, 2026-11-05). pack.json:

    "formulas": [
      {"column": "temperature_K", "expression": "temperature_C + 273.15",
       "description": "the temperature in kelvin", "if_present": "check"}
    ]

Each formula fills its column on every row where all its inputs have values, after the review (so accepted values
count), in list order (a later formula can use an earlier one's column). The column's unit is whatever its name
says (temperature_K: K); inputs are in their own columns' units -- the formula does any conversion itself.

The expression language -- parsed with Python's `ast` and evaluated by a whitelist, never eval():
  columns          temperature_C, or `sampled_Gly-Gly_aq_%yield` in backticks (names with - % ( ) etc.)
  numbers          2, 0.5, 1e-3; constants pi, e
  arithmetic       + - * / ** and parentheses; comparisons < <= > >= == != ; and, or, not
  functions        abs, min, max, round(x, digits), sqrt, exp, ln, log10
                   whole(x)                 x when it's a whole number (to 1e-6), else missing: counts from a
                                            ratio (2026-11-29: cycle_number = whole(duration_hr / cycle_duration_hr))
                   first(a, b, ...)         the first value that's there (e.g. first(measured_T, set_T))
                   ifelse(test, a, b)       a when test is true, else b
                   sum_of("regex"), mean_of, max_of, min_of, count_of
                                            over the row's columns whose NAME matches the pattern
                                            (e.g. sum_of("^sampled_.*_aq_%yield$"))
                   series_max(x), series_min, series_sum, series_mean, series_count
                                            x (a column or an expression) over the rows of the row's experiment
                                            series: its set's rows -- its run's, in a set with runs -- or the row
                                            alone in an Independent set (each row its own experiment). E.g.
                                            duration_hr == series_max(duration_hr): the series' last sample
                                            (2026-11-19: the prebiotic dataset's is_last_sample, is_max_peptide_yield)
A column without a numeric value is MISSING: the result is missing too (the cell stays empty), except inside
first() / count_of() and the aggregates (which skip missing columns). Text values ('detected') count as missing.

if_present -- what happens where the row already has a value in the formula's column (e.g. the paper states it):
  "check"   (default) keep the paper's value; a calculated value that differs (> 1% or 0.05 absolute) is flagged
  "keep"    keep it, no comparison
  "replace" the formula's value replaces it
"""
from __future__ import annotations
import ast
import math
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

IF_PRESENT = ("check", "keep", "replace")
CHECK_RELATIVE, CHECK_ABSOLUTE = 0.01, 0.05


class _Missing:
    def __repr__(self):
        return "MISSING"


MISSING = _Missing()


class FormulaError(ValueError):
    """An expression that can't be used (bad syntax, an unknown function, a disallowed construct)."""


_BACKTICK = re.compile(r"`([^`]+)`")
_SERIES = {"series_max", "series_min", "series_sum", "series_mean", "series_count"}
SERIES = "\x00series"          # a row's values: its experiment series' rows' values, for the series_ functions
_FUNCTIONS = {"abs", "min", "max", "round", "whole", "sqrt", "exp", "ln", "log10", "first", "ifelse",
              "sum_of", "mean_of", "max_of", "min_of", "count_of", "col"} | _SERIES
_AGGREGATES = {"sum_of", "mean_of", "max_of", "min_of", "count_of"}
_CONSTANTS = {"pi": math.pi, "e": math.e}
FUNCTION_HELP = [            # (what to write, what it does): the editor's reference, one entry per line
    ("a + b   a - b   a * b   a / b", "arithmetic"),
    ("a ** b", "a to the power b"),
    ("( ... )", "grouping"),
    ("<  <=  >  >=  ==  !=", "comparisons (1 = true, 0 = false)"),
    ("and   or   not", "combine tests"),
    ("pi   e", "constants"),
    ("abs(x)", "absolute value"),
    ("min(a, b, ...)   max(a, b, ...)", "smallest, largest"),
    ("round(x, digits)", "rounded to that many decimals"),
    ("whole(x)", "x when it's a whole number, else nothing (e.g. whole(duration_hr / cycle_duration_hr))"),
    ("sqrt(x)   exp(x)", "square root, e to the power x"),
    ("ln(x)   log10(x)", "natural, base-10 logarithm"),
    ("first(a, b, ...)", "the first value that's there"),
    ("ifelse(test, a, b)", "a if the test is true, else b"),
    ('sum_of("pattern")', "sum of the columns whose names match"),
    ('mean_of("pattern")', "their average"),
    ('max_of("pattern")   min_of(...)', "their largest, smallest"),
    ('count_of("pattern")', "how many of them have a value"),
    ("series_max(x)   series_min(x)", "largest, smallest of x over the row's experiment series (its set or run)"),
    ("series_sum(x)   series_mean(x)   series_count(x)", "their sum, average, how many have a value"),
    ("`name-with-%`", "a column name with - % ( ) goes in backticks"),
]


_QUOTED = re.compile(r"""(?<![\w'"])(["'])((?:(?!\1).)*)\1""")


def _prepare(expression: str) -> str:
    """Quoted text taken as written -- a pattern's backslashes are the pattern's (a backslash-bracket is a
    bracket, not an escape Python warns about); then backtick names -> col("...") calls (identifiers can't hold
    - % ( ))."""
    text = _QUOTED.sub(lambda m: f"r{m.group(1)}{m.group(2)}{m.group(1)}", expression or "")
    return _BACKTICK.sub(lambda m: f"col({m.group(1)!r})", text)


@dataclass
class Formula:
    column: str
    expression: str
    description: str = ""
    if_present: str = "check"
    _tree: Optional[ast.AST] = field(default=None, repr=False)

    @classmethod
    def from_dict(cls, d: dict) -> "Formula":
        return cls(column=(d.get("column") or "").strip(), expression=(d.get("expression") or "").strip(),
                   description=d.get("description", ""), if_present=d.get("if_present", "check") or "check")

    @property
    def tree(self) -> ast.AST:
        if self._tree is None:
            self._tree = parse(self.expression)
        return self._tree

    def inputs(self) -> List[str]:
        """The columns the expression names (not the aggregates' patterns)."""
        return referenced_columns(self.tree)

    def patterns(self) -> List[str]:
        return [a.args[0].value for a in ast.walk(self.tree)
                if isinstance(a, ast.Call) and isinstance(a.func, ast.Name) and a.func.id in _AGGREGATES
                and a.args and isinstance(a.args[0], ast.Constant)]


def parse(expression: str) -> ast.AST:
    """The checked syntax tree of an expression; FormulaError when it isn't allowed."""
    if not (expression or "").strip():
        raise FormulaError("the formula is empty")
    try:
        tree = ast.parse(_prepare(expression), mode="eval")
    except SyntaxError as e:
        raise FormulaError(f"not a formula ({e.msg})") from None
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCTIONS:
                name = getattr(node.func, "id", "?")
                raise FormulaError(f"unknown function '{name}'")
            if node.keywords:
                raise FormulaError(f"{node.func.id}() takes its values in order, without names")
            if node.func.id in _AGGREGATES | {"col"}:
                if len(node.args) != 1 or not isinstance(node.args[0], ast.Constant) \
                        or not isinstance(node.args[0].value, str):
                    raise FormulaError(f"{node.func.id}() takes one text in quotes")
                if node.func.id in _AGGREGATES:
                    try:
                        re.compile(node.args[0].value)
                    except re.error as e:
                        raise FormulaError(f"{node.func.id}(): not a valid pattern ({e})") from None
            if node.func.id == "ifelse" and len(node.args) != 3:
                raise FormulaError("ifelse() takes three values: test, then, else")
            if node.func.id in _SERIES:
                if len(node.args) != 1:
                    raise FormulaError(f"{node.func.id}() takes one value: a column or an expression")
                if any(isinstance(n, ast.Call) and getattr(n.func, "id", "") in _SERIES for n in ast.walk(node.args[0])):
                    raise FormulaError(f"{node.func.id}() can't hold another series_ function")
        elif isinstance(node, (ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.Name, ast.Load,
                               ast.operator, ast.unaryop, ast.boolop, ast.cmpop)):
            pass
        elif isinstance(node, ast.Constant):
            if not isinstance(node.value, (int, float, str)) or isinstance(node.value, bool):
                raise FormulaError(f"'{node.value}' can't be used in a formula")
        else:
            raise FormulaError(f"'{type(node).__name__}' isn't allowed in a formula")
    for node in ast.walk(tree):                   # text only as col() / pattern arguments
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if not _is_call_argument(tree, node):
                raise FormulaError(f"text '{node.value}' can only be a column name in backticks or a pattern")
    return tree


def _is_call_argument(tree: ast.AST, constant: ast.Constant) -> bool:
    return any(isinstance(n, ast.Call) and getattr(n.func, "id", "") in _AGGREGATES | {"col"} and constant in n.args
               for n in ast.walk(tree))


def referenced_columns(tree: ast.AST) -> List[str]:
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in _FUNCTIONS \
                and node.id not in _CONSTANTS:
            out.append(node.id)
        elif isinstance(node, ast.Call) and getattr(node.func, "id", "") == "col":
            out.append(node.args[0].value)
    return list(dict.fromkeys(out))


def _number(value):
    if isinstance(value, bool) or value is None or value == "":
        return MISSING
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else MISSING
    try:
        return float(str(value).strip())
    except ValueError:
        return MISSING                               # text ('detected', 'low:high')


def evaluate(expression, values: Dict[str, object]):
    """The expression's value for one row's {column: value}; MISSING when an input is missing. Raises
    ZeroDivisionError / ValueError (math domain) for impossible arithmetic."""
    tree = expression if isinstance(expression, ast.AST) else parse(expression)
    return _eval(tree.body if isinstance(tree, ast.Expression) else tree, values)


def _eval(node, values):
    if isinstance(node, ast.Constant):
        return float(node.value) if isinstance(node.value, (int, float)) else node.value
    if isinstance(node, ast.Name):
        if node.id in _CONSTANTS:
            return _CONSTANTS[node.id]
        return _number(values.get(node.id))
    if isinstance(node, ast.UnaryOp):
        x = _eval(node.operand, values)
        if x is MISSING:
            return MISSING
        return -x if isinstance(node.op, ast.USub) else x if isinstance(node.op, ast.UAdd) else float(not x)
    if isinstance(node, ast.BinOp):
        a, b = _eval(node.left, values), _eval(node.right, values)
        if a is MISSING or b is MISSING:
            return MISSING
        op = type(node.op)
        ops = {ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Mult: lambda: a * b, ast.Div: lambda: a / b,
               ast.Pow: lambda: a ** b, ast.Mod: lambda: a % b, ast.FloorDiv: lambda: a // b}
        if op not in ops:
            raise FormulaError("that operator isn't allowed")
        result = ops[op]()
        if isinstance(result, complex):
            raise ValueError("math domain error")
        return result
    if isinstance(node, ast.Compare):
        left = _eval(node.left, values)
        for op, right_node in zip(node.ops, node.comparators):
            right = _eval(right_node, values)
            if left is MISSING or right is MISSING:
                return MISSING
            ok = {ast.Lt: left < right, ast.LtE: left <= right, ast.Gt: left > right, ast.GtE: left >= right,
                  ast.Eq: left == right, ast.NotEq: left != right}.get(type(op))
            if not ok:
                return 0.0
            left = right
        return 1.0
    if isinstance(node, ast.BoolOp):
        parts = [_eval(v, values) for v in node.values]
        if any(p is MISSING for p in parts):
            return MISSING
        return float(all(parts)) if isinstance(node.op, ast.And) else float(any(parts))
    if isinstance(node, ast.Call):
        name = node.func.id
        if name == "col":
            return _number(values.get(node.args[0].value))
        if name in _AGGREGATES:
            pattern = re.compile(node.args[0].value)
            # a limit ('<0.2', its '<column>_lim' set) is a bound, not a value to add up or average (2026-11-21)
            nums = [n for c, v in values.items() if c != SERIES and pattern.search(c)
                    and _number(values.get(c + "_lim")) in (MISSING, 0.0)
                    and (n := _number(v)) is not MISSING]
            if name == "count_of":
                return float(len(nums))
            if not nums:
                return MISSING
            return {"sum_of": sum(nums), "mean_of": sum(nums) / len(nums), "max_of": max(nums),
                    "min_of": min(nums)}[name]
        if name in _SERIES:                     # the argument on every row of the series (just this row alone)
            nums = [n for rec in values.get(SERIES) or [values]
                    if (n := _eval(node.args[0], rec)) is not MISSING and not isinstance(n, str)]
            if name == "series_count":
                return float(len(nums))
            if not nums:
                return MISSING
            return {"series_max": max(nums), "series_min": min(nums), "series_sum": sum(nums),
                    "series_mean": sum(nums) / len(nums)}[name]
        if name == "first":
            for arg in node.args:
                v = _eval(arg, values)
                if v is not MISSING:
                    return v
            return MISSING
        if name == "ifelse":
            test = _eval(node.args[0], values)
            if test is MISSING:
                return MISSING
            return _eval(node.args[1] if test else node.args[2], values)
        args = [_eval(a, values) for a in node.args]
        if any(a is MISSING for a in args):
            return MISSING
        if name == "round":
            return float(round(args[0], int(args[1]) if len(args) > 1 else 0))
        if name == "whole":
            return float(round(args[0])) if abs(args[0] - round(args[0])) < 1e-6 else MISSING
        fn = {"abs": abs, "min": min, "max": max, "sqrt": math.sqrt, "exp": math.exp, "ln": math.log,
              "log10": math.log10}[name]
        return float(fn(*args))
    raise FormulaError(f"'{type(node).__name__}' isn't allowed in a formula")


def _tidy(x: float) -> float:
    return float(f"{x:.10g}")


def _differs(a: float, b: float) -> bool:
    return abs(a - b) > max(CHECK_ABSOLUTE, CHECK_RELATIVE * max(abs(a), abs(b)))


@dataclass
class FormulaOutcome:
    formula: Formula
    filled: List[str] = field(default_factory=list)                      # full_ids
    differing: List[Tuple[str, float, float]] = field(default_factory=list)   # (full_id, kept, calculated)
    failed: List[Tuple[str, str]] = field(default_factory=list)          # (full_id, why)


def series_key(row, record: dict) -> tuple:
    """A row's experiment series: the rows of its set (of its run, in a set with runs); in an Independent set
    without runs, the row alone -- each row there is a separate experiment."""
    run = record.get("run") or ""
    if not run and (getattr(row, "set_type", "") or "").lower() == "independent":
        return ("row", row.full_id)
    return ("set", row.set_id, run)


def apply_formulas(rows, formulas: List[dict]) -> List[FormulaOutcome]:
    """Fill each formula's column on the rows (see the module docstring); returns what each formula did."""
    from parameter_extractor.ingestion.flatten_to_template import row_to_template_dict, set_row_value
    from parameter_extractor.schemas.common import CONFIDENCE_ORDER
    from parameter_extractor.schemas.row_schema import CellSource
    outcomes = []
    for raw in formulas:
        f = Formula.from_dict(raw)
        outcome = FormulaOutcome(f)
        outcomes.append(outcome)
        try:
            tree = f.tree
        except FormulaError as e:
            outcome.failed.append(("", str(e)))
            continue
        inputs = f.inputs()
        records = {row.full_id: row_to_template_dict(row) for row in rows}    # as earlier formulas left them
        series: Dict[tuple, list] = {}
        for row in rows:
            series.setdefault(series_key(row, records[row.full_id]), []).append(records[row.full_id])
        for row in rows:
            record = records[row.full_id]
            try:
                value = evaluate(tree, {**record, SERIES: series[series_key(row, record)]})
            except (ZeroDivisionError, ValueError, OverflowError, TypeError) as e:
                outcome.failed.append((row.full_id, "division by zero" if isinstance(e, ZeroDivisionError) else str(e)))
                continue
            if value is MISSING:
                continue
            value = _tidy(float(value))
            existing = _number(record.get(f.column))
            if existing is not MISSING and f.if_present != "replace":
                if f.if_present == "check" and _differs(existing, value):
                    outcome.differing.append((row.full_id, existing, value))
                continue
            used = [c for c in inputs if _number(record.get(c)) is not MISSING]
            levels = [row.provenance[c].confidence for c in used
                      if c in row.provenance and row.provenance[c].confidence in CONFIDENCE_ORDER]
            shown = ", ".join(f"{c} = {record[c]:g}" if isinstance(record[c], (int, float)) else f"{c} = {record[c]}"
                              for c in used)
            set_row_value(row, f.column, value, CellSource(
                origin="calculated", source=f"formula {f.column} = {f.expression}" + (f" with {shown}" if shown else ""),
                confidence=min(levels, key=CONFIDENCE_ORDER.index) if levels else None))
            outcome.filled.append(row.full_id)
    return outcomes


def formula_flags(outcomes: List[FormulaOutcome]):
    """One flag per formula for what it calculated (derived_value), one for values that differ from the paper's
    (conflicting_values) and one for rows it couldn't calculate (not_calculated) -- grouped, never one per row."""
    from parameter_extractor.validation.plausibility_checks import Flag
    flags = []
    for o in outcomes:
        f = o.formula
        if o.filled:
            flags.append(Flag("derived_value", f"{f.column} calculated for {len(o.filled)} row(s) by the research "
                                               f"area's formula {f.column} = {f.expression}"
                                               + (f" ({f.description})" if f.description else "")
                                               + ". Hover a value to see the inputs used."))
        if o.differing:
            listed = "; ".join(f"row {r}: {kept:g} kept, {calc:g} calculated" for r, kept, calc in o.differing[:6])
            more = f"; ... ({len(o.differing) - 6} more)" if len(o.differing) > 6 else ""
            flags.append(Flag("conflicting_values", f"{f.column}: the paper's value differs from the formula "
                                                    f"{f.expression} for {len(o.differing)} row(s) ({listed}{more}). "
                                                    f"The paper's values were kept."))
        if o.failed:
            reasons = sorted({why for _r, why in o.failed})
            rows = [r for r, _w in o.failed if r]
            flags.append(Flag("not_calculated", f"{f.column} (formula {f.expression}) not calculated"
                                                + (f" for {len(rows)} row(s)" if rows else "") + f": {'; '.join(reasons)}."))
    return flags
