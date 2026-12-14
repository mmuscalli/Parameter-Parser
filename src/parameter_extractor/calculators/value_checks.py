"""Checks on values against the paper's own structure (the user, 2026-12-03: safeguards for the mistakes the data pack check
planted unnoticed in Cleaves2008 and the synthetic papers; for any chemistry data pack, not the prebiotic pack alone).
Flags only -- nothing is changed. Local and free. Declared as module calculations (packs' `postprocess`): the
solution_chemistry module's `label_compounds`, `repeated_results`, `table_compounds` (they read compound columns,
`<role>_<compound>_<phase>_<measure>`), and the core Rows module's `figure_checks` (any pack can digitize figures).

- label_compounds: a row's label (row plan) that names a compound and its concentration, compound first ('CaCl2 0.50 M',
  'Gly 0.0875 M' -- a form label_values doesn't fill from): the row has no starting value for that compound, or a
  different one (eder1994: a salt read from the neighbouring block).
- repeated_results: a result (sampled_ / calculated_ compound column) the same on every row of a set of 3+ rows -- a
  value given once for the whole paper or set (zeros and 'detected' left out: those repeat honestly).
- table_compounds: a compound printed in a saved table (its header or row labels, from the PDF's text layer) that no
  row from that table has any value for (a product's column left out on every row).
- figure_checks: a panel's y-axis calibration that disagrees with the tick labels read on the figure (a tick label
  misread), and a series whose legend label names one compound but whose values are stored under another (series
  swapped)."""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional

from parameter_extractor.ingestion.flatten_to_template import row_to_template_dict
from parameter_extractor.validation.plausibility_checks import Flag

COMPOUND = re.compile(r"^(initial|stock|sampled|calculated)_(.+?)_(aq|gas|s)_(.+)$")
RESULT_SUFFIX = re.compile(r"_(?:err_plus|err_minus|lim|range\w*|alt\d\w*|mode\d\w*)$")
MIN_ROWS = 3                     # a set this size or larger, for repeated_results
TICK_TOLERANCE = 0.05            # of the calibrated span (linear) -- a misread tick is off by far more
LOG_TICK_TOLERANCE = 0.15        # of the value (log axes: label positions are a few % off; a misread is x10)


def _setting(key: str, _built_in):
    """A condition of the flag profile in use (flag_settings.py); `_built_in`: the constant above, its default there
    (named at the call so the value it replaces is read beside it)."""
    from parameter_extractor.flag_settings import condition
    return condition(key)


def _number(v) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _compound_of(column: str) -> str:
    m = COMPOUND.match(column)
    return m.group(2) if m else ""


def _match(name: str, capitalised: bool = False) -> str:
    """The compound a printed name is (names.match_species: exact rules), trying its capitalised form ('gly2' in a
    legend; `capitalised`) and 'I' read as 'l' (text recognition's 'GIy'). One-letter sequence codes ('AA', 'GG',
    'AAAA...') aren't read as peptides here: in a table or legend they are as often anything else."""
    from parameter_extractor.names import match_species
    name = (name or "").strip()
    if not name:
        return ""
    forms = [name, re.sub(r"(?<=[A-Za-z])I(?=[a-z])", "l", name)]
    if capitalised and re.fullmatch(r"[a-z]{3,}\d*", name):
        forms.append(name[:1].upper() + name[1:])
    for form in dict.fromkeys(forms):
        hit = match_species(form)
        if hit and not (hit[1] == "oligomer notation" and re.fullmatch(r"[A-Z]{2,}", form)):
            return hit[0]
    return ""


# ---- labels ------------------------------------------------------------------------------------------------------------

def label_compound_quantities(label: str):
    """(compound, LabelQuantity) of each 'compound concentration' segment of a label ('CaCl2 0.50 M', '[Gly]0 3e-4 M')."""
    from parameter_extractor.calculators import label_values as lv
    from parameter_extractor.units import dimension_of, parse_quantity
    out = []
    for seg in lv._segments(label):
        words = seg.replace("=", " ").split()
        for k in range(1, min(4, len(words))):
            head, text = " ".join(words[:k]), " ".join(words[k:])
            if re.fullmatch(r"[-+]?[\d.,]+(?:[eE×x][-+]?\d+)?", words[k - 1]):
                break                             # a number: the name ended before it ('CaCl2' itself has a digit)
            compound = lv._compound(re.sub(r"\s+at$", "", head, flags=re.IGNORECASE))
            q = parse_quantity(text) if compound else None
            if q is not None and dimension_of(q[1]) == "concentration":
                out.append((compound, lv.LabelQuantity("concentration", text, q[0], q[1], compound)))
                break
    return out


def label_compounds(rows, structure) -> List[Flag]:
    from parameter_extractor.calculators import label_values as lv
    missing: Dict[str, list] = defaultdict(list)
    differs: Dict[str, list] = defaultdict(list)
    for r in rows:
        sample, set_label = lv._row_labels(r, structure)
        record = row_to_template_dict(r)
        seen = set()
        for label in (sample, set_label):
            for compound, q in label_compound_quantities(label):
                if compound in seen:
                    continue
                seen.add(compound)
                if any(_compound_of(c) == compound and c.startswith(("sampled_", "calculated_")) for c in record):
                    continue                     # a product's amount in the label: not a starting composition
                cols = [c for c in record if re.match(rf"^(?:initial|stock)_{re.escape(compound)}_(?:aq|gas|s)_mM$", c)]
                held = [(c, _number(record.get(c))) for c in cols if _number(record.get(c)) is not None]
                core = re.sub(r"(?:\d*[+-])$", "", compound)
                if not held and core != compound and any(
                        c.startswith(("initial_", "stock_")) and core in (_compound_of(c) or "")
                        and _number(record.get(c)) is not None for c in record):
                    continue                     # an ion named, its salt recorded (NH4+ -> NH4Cl): not missing
                if not held:
                    others = [f"{_compound_of(c)} {_number(record[c]):g} mM" for c in record
                              if c.startswith("initial_") and c.endswith("_mM") and _number(record.get(c)) is not None]
                    missing[r.set_id].append(f"{r.full_id} '{label}' names {compound} {q.text}"
                                             + (f", the row has {', '.join(others[:3])}" if others else ""))
                    continue
                for c, v in held:
                    want = lv._in_column_unit(q, c)
                    if want is not None and not lv._agrees(v, want):
                        differs[r.set_id].append(f"{r.full_id} '{label}' says {compound} {q.text}, but {c} = {v:g}")
    flags = [Flag("label_compound", f"Rows whose label names a starting compound the row has no value for (set {sid}): "
                  + "; ".join(items[:6]) + (" ..." if len(items) > 6 else "")
                  + ". A compound read as another (a blank cell filled from the block beside it)? Check the table.")
             for sid, items in missing.items()]
    flags += [Flag("conflicting_values", f"Values that differ from their rows' own labels in the row plan (set {sid}): "
                   + "; ".join(items[:6]) + (" ..." if len(items) > 6 else "") + ". Check the paper.")
              for sid, items in differs.items()]
    return flags


# ---- results -----------------------------------------------------------------------------------------------------------

def repeated_results(rows) -> List[Flag]:
    by_set: Dict[str, list] = defaultdict(list)
    for r in rows:
        by_set[r.set_id].append(row_to_template_dict(r))
    found: Dict[str, list] = defaultdict(list)
    for sid, records in by_set.items():
        if len(records) < _setting("repeated_result.min_rows", MIN_ROWS):
            continue
        columns = {c for rec in records for c in rec
                   if c.startswith(("sampled_", "calculated_")) and _compound_of(c) and not RESULT_SUFFIX.search(c)}
        for c in sorted(columns):
            values = [_number(rec.get(c)) for rec in records]
            if None in values or len({f"{v:.9g}" for v in values}) != 1 or values[0] == 0:
                continue
            found[c].append(f"set {sid} ({len(records)} rows) = {values[0]:g}")
    return [Flag("repeated_result", f"{c} is the same on every row of a set: " + "; ".join(items[:6])
                 + (" ..." if len(items) > 6 else "") + ". Measured results rarely repeat exactly -- one value given for "
                 "the whole paper or set? Check the paper.") for c, items in found.items()]


# ---- tables ------------------------------------------------------------------------------------------------------------

RECOGNITION_SECONDS = 30         # text recognition of one table image, at most (it can hang: 2026-12-03)


def _table_words(pdf, entry):
    """The table's words: from the PDF's text layer, else by text recognition on its image -- in a thread with a time
    limit (2026-12-03: a recognition call hung for 46 min in a test run); None when neither gives words in time."""
    import threading
    from parameter_extractor.ingestion.table_locate import TableWords
    words = TableWords(pdf, entry, recognise=False)
    if not words.problem and words.words:
        return words
    found = []
    worker = threading.Thread(target=lambda: found.append(TableWords(pdf, entry)), daemon=True, name="table-words")
    worker.start()
    worker.join(RECOGNITION_SECONDS)
    return found[0] if found and found[0].words else None


def table_compounds(rows, tables, pdf) -> List[Flag]:
    """Compounds printed in a saved table that no row from that table has a value for."""
    from parameter_extractor.ingestion.data_location import location
    flags = []
    for entry in tables or []:
        where = location(entry.get("table_id", ""))
        from_table = [row_to_template_dict(r) for r in rows if (getattr(r, "data_location", "") or
                                                               row_to_template_dict(r).get("data_location", "")) == where]
        if not from_table:
            continue
        words = _table_words(pdf, entry)
        if words is None or not words.words:
            continue
        named, joined = {}, defaultdict(dict)
        texts = [w.text.strip(" ,;:()[]") for w in words.words]
        for k, text in enumerate(texts):
            if len(text) < 2 or re.fullmatch(r"[-+.\d×x/%*°]+", text):
                continue
            prev = texts[k - 1] if k else ""
            if re.fullmatch(r"[A-Z][a-z]?", prev) and re.fullmatch(r"[A-Z][A-Z\d]+", text):
                continue                         # a formula split by its subscripts ('Na' 'CO' of Na2CO3)
            nxt = texts[k + 1] if k + 1 < len(texts) else ""
            # a subscript read as its own word ('Gly' '4' in a recognised table): joined, but kept only as part of a
            # ladder (two oligomers n and n+1 of the same name) -- 'Gly (10 mM)', 'Gly 40 [%]' are a name and a number
            if re.fullmatch(r"\d{1,2}", nxt):
                c = _match(text + nxt)
                if c:
                    joined[text][int(nxt)] = (c, text + nxt)
                    continue
            compound = _match(text)
            if compound:
                named.setdefault(compound, text)
        for head, by_n in joined.items():
            # a ladder: 3+ joined names each within 2 of the next (Cleaves2008's recognised 'Gly 3', 'Gly 4', 'Gly 6' --
            # its '5' read as 's'); 'Ala (10 mM)' and 'Ala 12' in a summary table are no ladder
            ns, chain, ladder = sorted(by_n), [], []
            for n in ns:
                if chain and n - chain[-1] > 2:
                    ladder += chain if len(chain) >= 3 else []
                    chain = []
                chain.append(n)
            ladder += chain if len(chain) >= 3 else []
            for n in ladder:
                named.setdefault(*by_n[n])
        have = {_compound_of(c) for rec in from_table for c, v in rec.items() if _compound_of(c) and v not in (None, "")}
        # an ion printed, its salt recorded (eder1994: 'NH4+' in the table, NH4Cl in the rows): not lacking
        cores = {c: re.sub(r"(?:\d*[+-])$", "", c) for c in named}
        lacking = sorted(c for c in named if c not in have
                         and not (cores[c] != c and any(cores[c] in h for h in have)))
        if lacking:
            flags.append(Flag("table_compound", f"{entry.get('table_id', 'A table')} prints "
                              + ", ".join(f"'{named[c]}' ({c})" for c in lacking[:8])
                              + f", but none of the {len(from_table)} row(s) from it has a value for "
                              + ("it" if len(lacking) == 1 else "them")
                              + ". A column the extraction left out? Check the table.",
                              source=entry.get("table_id") or None))
    return flags


# ---- figures -----------------------------------------------------------------------------------------------------------

def _predict(cal, py: float) -> Optional[float]:
    import math
    a, b = cal.p1, cal.p2
    if a is None or b is None or a.value is None or b.value is None or a.py == b.py:
        return None
    t = (py - a.py) / (b.py - a.py)
    if cal.log:
        if a.value <= 0 or b.value <= 0:
            return None
        return 10 ** (math.log10(a.value) + t * (math.log10(b.value) - math.log10(a.value)))
    return a.value + t * (b.value - a.value)


def figure_checks(figures) -> List[Flag]:
    flags = []
    for fig in figures or []:
        ticks = list(getattr(fig, "tick_numbers", None) or [])
        for i, panel in enumerate(fig.panels or []):
            cal = panel.y_cal
            if cal is None or not cal.complete():
                continue
            lo, hi = sorted((cal.p1.py, cal.p2.py))
            span = abs(cal.p2.value - cal.p1.value)
            axis_x = cal.p1.px
            near = [t for t in ticks if axis_x - 160 <= t[0] <= axis_x + 12 and lo - 0.25 * (hi - lo) <= t[1] <= hi + 0.25 * (hi - lo)]
            checked, wrong = 0, []
            for px, py, value in near:
                want = _predict(cal, py)
                if want is None:
                    continue
                checked += 1
                tol = (_setting("figure_axis.log_tolerance", LOG_TICK_TOLERANCE) * abs(want) if cal.log
                       else _setting("figure_axis.tolerance", TICK_TOLERANCE) * span) + 1e-9
                if abs(want - value) > tol:
                    wrong.append(f"the label {value:g} where the calibration gives {want:.3g}")
            if checked >= 2 and len(wrong) >= 2 and len(wrong) * 2 > checked:
                name = panel.name if panel.name and panel.name != "main" else f"panel {i + 1}"
                flags.append(Flag("figure_axis", f"{fig.figure_id} {name}: the y axis's calibration disagrees with the "
                                  f"tick labels read on the figure ({'; '.join(wrong[:3])}) -- a tick label misread? "
                                  f"Every value of the panel depends on it: check the calibration in the digitizer.",
                                  source=fig.figure_id, page=getattr(fig, "page", None)))
        for s in fig.series or []:
            head = re.split(r"[(\[]", s.label or "")[0].strip()
            named = _match(head, capitalised=True) if head else ""
            stored = _compound_of(s.y_column or "")
            if named and stored and named != stored and s.points:
                flags.append(Flag("figure_series", f"{fig.figure_id}: series '{s.label}' names {named}, but its values "
                                  f"are stored as {s.y_column} ({stored}) -- two series swapped? Check the legend.",
                                  source=fig.figure_id, page=getattr(fig, "page", None)))
    return flags
