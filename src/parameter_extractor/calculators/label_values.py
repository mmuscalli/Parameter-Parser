"""
What a row's own label states (the user, 2026-11-12: Cleaves2008's '150 C, 20 min' row had 100 C; replaces a
temperature-only check -- one rule for every quantity a label gives, not one per parameter).

The row plan names each set and row ('0.1 M glycine, 20 min, 2400 psi'; '150 C, 20 min'; 't = 15 min';
'[Gly]0 = 3e-4 M'). Local, no model:
- `label_quantities(label)`: the quantities in a label, read with the app's unit table (units.py), each with its kind
  (dimension: temperature, time, pressure, concentration, ..., or pH) and, for a concentration, the compound it names
  ('0.1 M glycine', '[Gly]0 = 3e-4 M'). A condition may follow a compound's name ('Gly-Gly 240 °C', 'glycine at
  240 °C'; not a concentration: 'Gly 0.0875 M' stays unread); other leading words may change what a quantity is
  ('quench 5 °C'): skipped. Other words after a quantity ('24 h wet-dry cycles') may change what it is:
  skipped. A kind given twice in one label ('25/300 C', two temperatures) is skipped --
  ambiguous.
- A row's quantities come from its sample label, then its set label for kinds the sample label doesn't give.
- `fill_from_labels` (before the fill-in rules): a kind none of the row's columns holds is written into the column the
  data pack names for it (pack.json `label_columns`, e.g. {"temperature": "initial_temperature_C", "time":
  "duration_hr"}), converted to that column's unit -- the explicit statement first. Concentrations go only to the
  named compound's existing starting-concentration column.
- The columns a quantity is compared with: the pack's label column for its kind and the columns column_pairs relate
  to it (not a quench temperature or an analysis setting); a pack without label_columns: every column of the kind.
- `label_mismatches` (after everything): a row whose columns of a kind all disagree with its label (2%, or 0.5 in the
  column's unit) -- one conflicting_values flag per set, whatever filled the value.
Rows not in the row plan (digitized figure rows) have no plan label and are skipped.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from parameter_extractor.ingestion.flatten_to_template import row_to_template_dict, set_row_value
from parameter_extractor.schemas.row_schema import CellSource
from parameter_extractor.validation.plausibility_checks import Flag

TOLERANCE = 0.02            # labels round ('2400 psi' = 165.47 bar, the row may say 165)


@dataclass
class LabelQuantity:
    kind: str               # a units.py dimension, or "pH"
    text: str               # as written in the label ('20 min')
    value: float            # in `unit`
    unit: str               # canonical unit ('min'); 'pH' for pH
    name: str = ""          # the compound a concentration names


def _segments(label: str) -> List[str]:
    return [s.strip() for s in re.split(r"[,;()]", label or "") if s.strip()]


def label_quantities(label: str) -> List[LabelQuantity]:
    """The quantities a row label states (module text)."""
    from parameter_extractor.units import dimension_of, parse_quantity
    found: List[LabelQuantity] = []
    for seg in _segments(label):
        m = re.fullmatch(r"pH\s*=?\s*(\d+(?:\.\d+)?)", seg, re.IGNORECASE)
        if m:
            found.append(LabelQuantity("pH", seg, float(m.group(1)), "pH"))
            continue
        name, text = "", seg
        m = re.fullmatch(r"(.+?)\s*=\s*(.+)", seg)                  # 't = 15 min', '[Gly]0 = 3e-4 M'
        if m:
            name, text = m.group(1).strip(), m.group(2).strip()
        q, tail = parse_quantity(text), False
        if q is None:                                               # '0.1 M glycine': quantity, then a name
            words = text.split()
            # a tail with another number is a list ('100 °C and 200 °C'), not a name: skipped
            for k in range(min(4, len(words) - 1), 0, -1):
                if any(re.search(r"\d", w) for w in words[k:]):
                    break
                q = parse_quantity(" ".join(words[:k]))
                if q is not None:
                    name, text, tail = " ".join(words[k:]), " ".join(words[:k]), True
                    break
        lead = ""
        if q is None:                                               # 'Gly-Gly 240 °C': a compound, then a quantity
            # (2026-11-29, faisal2005's sets 'Gly-Gly 240 °C, 20 MPa': the temperature was never read). Only a
            # compound's name (and 'at') may come first: other words ('quench 5 °C', 'dry 80 °C') change what it is
            words = text.split()
            for k in range(1, min(4, len(words))):
                head = " ".join(words[:k])
                if re.search(r"\d", head):
                    break
                compound = _compound(re.sub(r"\s+at$", "", head, flags=re.IGNORECASE))
                q = parse_quantity(" ".join(words[k:])) if compound else None
                if q is not None:
                    lead, text = compound, " ".join(words[k:])
                    break
        if q is None:
            continue
        kind = dimension_of(q[1])
        if lead and kind == "concentration":
            continue                    # 'Gly 0.0875 M' (truman2024): not read -- only conditions after a compound
        # words after a quantity can change what it is ('24 h wet-dry cycles': one cycle, not the duration): kept
        # only for a concentration they name the compound of
        if tail and not (kind == "concentration" and _compound(name)):
            continue
        if kind:
            found.append(LabelQuantity(kind, text, q[0], q[1], _compound(name) if kind == "concentration" else ""))
    counts: Dict[str, int] = {}
    for lq in found:
        counts[lq.kind] = counts.get(lq.kind, 0) + 1
    # one kind twice: ambiguous -- except concentrations of different compounds
    return [lq for lq in found if counts[lq.kind] == 1 or (lq.kind == "concentration" and lq.name)]


def _compound(name: str) -> str:
    """The compound a label names ('glycine', '[Gly]0', 'Gly') as the app's name ('Gly'); '' if none."""
    from parameter_extractor.names import match_species
    name = re.sub(r"^\[(.+?)\]\s*0?$", r"\1", (name or "").strip())   # '[Gly]0' -> 'Gly'
    hit = match_species(name) if name else None
    return hit[0] if hit else ""


def _row_labels(row, structure) -> Tuple[str, str]:
    """(sample label, set label) of a row from the row plan; ('', '') when the row isn't in it."""
    plan = structure.experiment_sets if structure is not None else []
    n, k = row.set_id[-3:], row.sample_id
    if not (n.isdigit() and k.isdigit()) or not 0 < int(n) <= len(plan):
        return "", ""
    s = plan[int(n) - 1]
    sample = s.samples[int(k) - 1].sample_label if 0 < int(k) <= len(s.samples) else ""
    return sample or "", s.set_label or ""


def _row_quantities(row, structure) -> List[Tuple[LabelQuantity, str]]:
    """(quantity, the label it's from): the sample label's, then the set label's for kinds the sample label lacks."""
    sample, set_label = _row_labels(row, structure)
    own = label_quantities(sample)
    kinds = {(q.kind, q.name) for q in own}
    return [(q, sample) for q in own] + [(q, set_label) for q in label_quantities(set_label)
                                         if (q.kind, q.name) not in kinds]


def _condition_columns(label_columns: Optional[dict], pairs) -> Dict[str, set]:
    """Per kind, the columns a label's quantity describes: the pack's label column and the columns paired with it
    (column_pairs: sampled_temperature_C with initial_temperature_C) -- not every column of that kind (a quench
    temperature, an analysis setting)."""
    out: Dict[str, set] = {}
    for kind, column in (label_columns or {}).items():
        group = {column}
        for pair in pairs or ():
            if column in pair:
                group |= set(pair)
        out[kind] = group
    return out


def _columns_of(record: dict, q: LabelQuantity, conditions: Optional[Dict[str, set]] = None) -> List[str]:
    """The row's columns that hold this kind of quantity: the pack's condition columns for it when it names them,
    else every column of the kind (a concentration: its compound's starting columns)."""
    from parameter_extractor.ingestion.observations import unit_for_column
    from parameter_extractor.units import dimension_of
    if q.kind == "concentration":
        return [c for c in record
                if q.name and re.match(rf"^(?:initial|stock)_{re.escape(q.name)}_(?:aq|gas|s)_mM$", c)]
    if conditions and q.kind in conditions:
        return [c for c in record if c in conditions[q.kind]]
    out = []
    for column in record:
        if column.startswith("analysis_") or \
                re.search(r"_(?:err_plus|err_minus|range|alt\d|mode\d|prior\w*|log10|ln)(?:_|$)", column):
            continue
        unit = unit_for_column(column)
        if (q.kind == "pH" and unit == "pH") or (q.kind != "pH" and unit and dimension_of(unit) == q.kind):
            out.append(column)
    return out


def _in_column_unit(q: LabelQuantity, column: str) -> Optional[float]:
    from parameter_extractor.ingestion.observations import unit_for_column
    from parameter_extractor.units import to_column_unit
    if q.kind == "pH":
        return q.value
    conv = to_column_unit(q.text, None, unit_for_column(column))
    return conv.value if conv is not None else None


def _agrees(a: float, b: float) -> bool:
    return abs(a - b) <= max(TOLERANCE * max(abs(a), abs(b)), 0.5 if max(abs(a), abs(b)) >= 10 else 0.0) or a == b


def _number(v) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


_KIND_WORDS = {"temperature": {"temperature", "temperatures", "temp"}, "pressure": {"pressure", "pressures"},
               "time": {"time", "times", "duration"}, "pH": {"ph"}}
_FILLER = {"of", "the", "a", "an", "in", "at", "and", "or", "series", "varied", "varies", "different", "each", "per",
           "estimated", "measured", "calculated", "nominal", "set", "stated", "reported", "approximate"}


def _vocabulary() -> List[str]:
    """The columns the app's own modules name (built-in only: a run doesn't depend on a user's modules)."""
    global _VOCAB
    if _VOCAB is None:
        from parameter_extractor import modules
        _VOCAB = sorted({c for m in modules.available().values() if m.builtin
                         for e in m.manifest.category_columns.values()
                         for c in (e.get("columns", []) if isinstance(e, dict) else e)})
    return _VOCAB


_VOCAB: Optional[List[str]] = None
_DESCRIBED: Optional[Dict[str, set]] = None


def _description_words(column: str) -> set:
    """The words a built-in module column's description names its quantity with, before the kind word ('Peak
    temperature reached in the material during shock compression' -> peak, for shock_temperature_C)."""
    global _DESCRIBED
    if _DESCRIBED is None:
        import json
        from parameter_extractor import modules
        _DESCRIBED = {}
        for m in modules.available().values():
            if not m.builtin:
                continue
            for f in m.stage_files():
                try:
                    spec = json.loads(f.read_text())
                except (OSError, ValueError):
                    continue
                kinds = set().union(*_KIND_WORDS.values())
                for p in spec.get("parameters", []):
                    # only the words naming the quantity: those before its kind word ('Peak temperature reached
                    # ...' -> peak), not the rest ('... after the reactor' would name every reactor temperature)
                    words = re.findall(r"[a-z]+", (p.get("description") or "").lower())
                    head = next((words[:i] for i, w in enumerate(words) if w in kinds), [])
                    _DESCRIBED.setdefault(p.get("column", ""), set()).update(set(head) - _FILLER)
    return _DESCRIBED.get(column, set())


def _set_description(row, structure) -> str:
    plan = structure.experiment_sets if structure is not None else []
    n = row.set_id[-3:]
    if not n.isdigit() or not 0 < int(n) <= len(plan):
        return ""
    s = plan[int(n) - 1]
    return f"{s.set_label or ''}; {getattr(s, 'varying_condition_summary', '') or ''}"


def _named_otherwise(q: LabelQuantity, target: str, described: str, record: dict) -> str:
    """The column of the same kind the row plan's description of the set names this quantity as, when it isn't the
    label column (tingle1991: 'shock pressure' -- a shot's peak pressure, not its starting pressure; 2026-12-02).
    A phrase of the description holding the kind's word ('shock pressure', 'heating time') is matched by its other
    words against the columns of that kind the row and the app's modules have; '' when it names the label column,
    names nothing, or no other column fits."""
    from parameter_extractor.ingestion.observations import unit_for_column
    from parameter_extractor.units import dimension_of
    kind_words = _KIND_WORDS.get(q.kind)
    if not kind_words:
        return ""
    def kind_of(column):
        unit = unit_for_column(column)
        return "pH" if unit == "pH" else (dimension_of(unit) if unit else "")
    same = re.sub(r"^(?:initial|sampled|stock)_", "", target)        # the same condition at another time
    candidates = [c for c in dict.fromkeys(list(record) + _vocabulary())
                  if c != target and not c.startswith("analysis_") and kind_of(c) == q.kind
                  and re.sub(r"^(?:initial|sampled|stock)_", "", c) != same]
    for phrase in re.split(r"[;,()/]", described or ""):
        words = set(re.findall(r"[a-z]+", phrase.lower()))
        if not words & kind_words:
            continue
        qualifiers = {w for w in words - kind_words - _FILLER if len(w) > 1}     # not a unit's letter ('°C')
        if not qualifiers or qualifiers & set(target.lower().split("_")):
            continue
        def words(c):
            return set(c.lower().split("_")) | _description_words(c)
        best = max(candidates, key=lambda c: (len(qualifiers & set(c.lower().split("_"))), len(qualifiers & words(c))),
                   default="")
        if best and qualifiers & words(best):
            return best
    return ""


def replace_uniform_values(rows, structure, label_columns: Optional[dict], pairs=()) -> List[Flag]:
    """A value the same on every row of a set whose own labels give different values of its kind (shanker2012,
    2026-12-02: a step gave 'heated at 50, 90 and 120 °C' once as 50 for the whole paper, and the rows 'Gly 50 C',
    'Gly 90 C', 'Gly 120 C' all got 50): one value can't hold for rows whose labels differ, so each row whose label
    disagrees gets its label's value. A conflicting_values flag a set says what was replaced. Values that differ
    between the rows (read row by row) are never touched; rows without a label quantity of the kind are left out.
    Only a value that IS one of the labels' values (a set's first row copied to the rest: 50 of 50 / 90 / 120 C) --
    a value none of the labels gives is a condition the rows share (synthetic S3, 2026-12-02: capsules at 25 C and
    1 bar, shots labelled with their peak 640 K and 12 GPa), and neither is a quantity the row plan's description
    names as another column ('peak pressure' -> peak_shock_pressure_bar)."""
    if not label_columns:
        return []
    conditions = _condition_columns(label_columns, pairs)
    by_set: Dict[str, list] = {}
    for r in rows:
        by_set.setdefault(r.set_id, []).append(r)
    flags = []
    for sid, members in by_set.items():
        for kind, target in label_columns.items():
            if kind == "concentration":
                continue
            labelled = []
            for r in members:
                q = next(((q, label) for q, label in _row_quantities(r, structure) if q.kind == kind), None)
                if q is not None:
                    labelled.append((r, q[0], q[1]))
            stated = {round(_in_column_unit(q, target), 6) for _r, q, _l in labelled
                      if _in_column_unit(q, target) is not None}
            if len(labelled) < 2 or len(stated) < 2:
                continue
            if any(_named_otherwise(q, target, _set_description(r, structure), row_to_template_dict(r))
                   for r, q, _l in labelled):
                continue
            for column in sorted(conditions.get(kind, {target})):
                values = [_number(row_to_template_dict(r).get(column)) for r, _q, _l in labelled]
                if None in values or len({round(v, 6) for v in values}) != 1:
                    continue                      # not one value on every labelled row: read row by row
                if not any(_agrees(values[0], _in_column_unit(q, column)) for _r, q, _l in labelled
                           if _in_column_unit(q, column) is not None):
                    continue                      # none of the labels gives it: a condition the rows share
                done = []
                for r, q, label in labelled:
                    want = _in_column_unit(q, column)
                    if want is None or _agrees(values[0], want):
                        continue
                    set_row_value(r, column, round(want, 6), CellSource(
                        origin="row label", source=f"the row plan's label '{label}'", confidence="medium"))
                    done.append(f"{r.full_id} '{label}' -> {want:g}")
                if done:
                    flags.append(Flag(
                        "conflicting_values",
                        f"{column} was {values[0]:g} on every row of set {sid}, but the rows' own labels in the row "
                        f"plan give different values ({', '.join(f'{v:g}' for v in sorted(stated))} in the "
                        f"column's unit): one value can't hold for all of them, so each row whose label disagrees "
                        f"now has its label's value: " + "; ".join(done[:8]) + (" ..." if len(done) > 8 else "")
                        + ". Check the paper."))
    return flags


def fill_from_labels(rows, structure, label_columns: Optional[dict], pairs=()) -> List[Flag]:
    """Write each label quantity no column of its row holds into the pack's column for its kind (module text)."""
    if not label_columns:
        return []
    flags = replace_uniform_values(rows, structure, label_columns, pairs)
    conditions = _condition_columns(label_columns, pairs)
    filled: Dict[str, list] = {}
    for r in rows:
        record = row_to_template_dict(r)
        for q, label in _row_quantities(r, structure):
            target = label_columns.get(q.kind) if q.kind != "concentration" else None
            if not target or any(_number(record.get(c)) is not None for c in _columns_of(record, q, conditions)):
                continue
            value = _in_column_unit(q, target)
            if value is None:
                continue
            # already recorded under another column of its kind (an accepted new variable, a module's column the
            # condition columns don't include): not written twice (tingle1991's peak pressure, 2026-12-02)
            if any(_agrees(v, w) for c in _columns_of(record, q) if c != target
                   for v, w in [(_number(record.get(c)), _in_column_unit(q, c))] if v is not None and w is not None):
                continue
            if _named_otherwise(q, target, _set_description(r, structure), record):
                continue
            set_row_value(r, target, round(value, 6), CellSource(
                origin="row label", source=f"the row plan's label '{label}'", confidence="medium"))
            record[target] = value
            filled.setdefault(r.set_id, []).append((r.full_id, target, q.text))
    return flags + [Flag("derived_value",
                 f"{len(items)} value(s) taken from the rows' own labels in the row plan (set {sid}): "
                 + "; ".join(f"{fid} {col} = {text}" for fid, col, text in items[:8])
                 + (" ..." if len(items) > 8 else "") + ".")
            for sid, items in filled.items()]


def label_mismatches(rows, structure, label_columns: Optional[dict] = None, pairs=()) -> List[Flag]:
    """A row whose columns of a kind all disagree with what its label states -- one flag per set."""
    conditions = _condition_columns(label_columns, pairs)
    wrong: Dict[str, list] = {}
    for r in rows:
        record = row_to_template_dict(r)
        for q, label in _row_quantities(r, structure):
            values = [(c, _number(record.get(c))) for c in _columns_of(record, q, conditions)]
            values = [(c, v) for c, v in values if v is not None]
            if not values:
                continue
            expected = {c: _in_column_unit(q, c) for c, _v in values}
            if any(expected[c] is not None and _agrees(v, expected[c]) for c, v in values):
                continue
            if all(expected[c] is None for c, _v in values):
                continue
            c, v = values[0]
            wrong.setdefault(r.set_id, []).append((r.full_id, label, q.text, c, v))
    return [Flag("conflicting_values",
                 f"Values that differ from their rows' own labels in the row plan (set {sid}): "
                 + "; ".join(f"{fid} '{label}' says {text}, but {col} = {v:g}" for fid, label, text, col, v in
                             items[:8])
                 + (" ..." if len(items) > 8 else "") + ". Check them against the paper.")
            for sid, items in wrong.items()]


# ---- a label's concentration that no row has (2026-11-21) ------------------------------------------------------------
# Eder1994's sets are its table's sub-headers ('Na+ 3.33 mol dm-3, 81 C'). One Standard run's chemistry answer gave only
# the paper-wide glycine and CuCl2: every set lost its salt, and fill_from_labels couldn't help -- 'Na+' names no
# compound the app knows, and a concentration goes only into its compound's existing column. A missing salt is a
# result-changing gap, so it's pointed out (never filled: the label is a model's copy of the heading, and the
# compound may be one the user hasn't accepted yet).

def label_concentrations(label: str) -> List[Tuple[str, float]]:
    """[(text as written, mM)] for each concentration a label states, its compound before or after it or none
    ('Na+ 3.33 mol dm-3', '0.5 M NaCl', '[Gly]0 = 3e-4 M'). A range ('0.42-0.49 M') isn't one value: skipped."""
    from parameter_extractor.units import convert, dimension_of, parse_quantity
    out = []
    for seg in _segments(label):
        seg = re.sub(r"^.*?=\s*", "", seg)                           # '[Gly]0 = 3e-4 M' -> '3e-4 M'
        for m in re.finditer(r"(?<![\w.\-−–+])\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?![\d.]*\s*[-−–]\s*\d)", seg):
            words = seg[m.end():].split()
            for k in (3, 2, 1):                                         # 'mol dm-3' before 'mol'
                text = " ".join([m.group(0)] + words[:k])
                q = parse_quantity(text, "concentration")
                if q and dimension_of(q[1]) == "concentration":
                    out.append((text, convert(q[0], q[1], "mM")))
                    break
    return out


def label_gaps(rows, structure, chemistry=None) -> List[Flag]:
    """A set whose label states a concentration that none of its rows has as a starting amount, and the chemistry
    answer doesn't give for the set either (values held for review count) -- one flag per set."""
    plan = structure.experiment_sets if structure is not None else []
    by_set: Dict[int, list] = {}
    for r in rows:
        n = r.set_id[-3:]
        if n.isdigit() and 0 < int(n) <= len(plan):
            by_set.setdefault(int(n), []).append(r)
    solutes = list(getattr(chemistry, "solutes", None) or [])
    gaps: Dict[str, list] = {}                                 # by table: one flag per table, its sets listed
    for n, members in sorted(by_set.items()):
        pset = plan[n - 1]
        wanted = label_concentrations(pset.set_label)
        if not wanted:
            continue
        have = [v for rec in (row_to_template_dict(r) for r in members) for c, v in rec.items()
                if re.match(r"^(?:initial|stock)_.+_mM$", c) and _number(v) is not None]
        have = [float(v) for v in have] + [
            s.concentration_mM for s in solutes if s.role in ("initial", "stock") and s.concentration_mM is not None
            and (s.set_label or "") in ("", pset.set_label)]
        missing = [text for text, mM in wanted if mM and not any(abs(h - mM) <= TOLERANCE * abs(mM) for h in have)]
        if missing:
            gaps.setdefault(pset.source_table_or_section or "its source", []).append(
                (members[0].set_id, pset.set_label, missing))
    return [Flag("plan_mismatch",
                 f"{len(items)} set(s) of {where} whose label gives a concentration none of their rows has as a starting "
                 f"amount -- the compound was probably left out: "
                 + "; ".join(f"set {sid} ({label}): {', '.join(miss)}" for sid, label, miss in items[:8])
                 + (" ..." if len(items) > 8 else "") + f". Check {where} and enter it.", source=where)
            for where, items in gaps.items()]
