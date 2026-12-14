"""
Rows that lack what their row plan says varies (the user, 2026-11-17: Huber1998's Table 1 -- 46 runs, a pH per run, the
page image perfectly legible -- came back with no pH in 2 of 3 runs, the conditions step noting "not provided row-by-row
here"; a table read incompletely should be caught, not trusted).

Local, no model, after every row exists. The row plan names, per set, what distinguishes its rows (`varies`: "pH per
run", "temperature = 80-95 C", "elapsed time"). For each set of two or more rows and each kind of condition the
pack's label columns cover (temperature, time, pressure, pH -- `label_columns`, which drafted packs get too), when the
plan says that condition varies but the set's rows have no value for it, or the same one on every row, one
`plan_mismatch` flag names the set, its table and the column: the table was probably read incompletely. Nothing is
filled or changed.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

from parameter_extractor.ingestion.flatten_to_template import row_to_template_dict
from parameter_extractor.validation.plausibility_checks import Flag

# A condition varies WITHIN a set only when the plan says so: several values of it (a list or a range) or a variation
# word next to it. `varies` mostly says what sets a set apart from the others ("T = 50 C", "initial pH 8"): one value
# is the set's own, never a sign of rows that differ (the first version flagged 90 sets in 21 of 56 papers for that).
_NUM = r"(?<![\w.\-/])\d+(?:\.\d+)?"
_NUMLIST = rf"{_NUM}(?:\s*(?:,|-|–|to|and|or|vs\.?)\s*\d+(?:\.\d+)?)*"
VALUES = {
    "pH": rf"\bp[HD]\b\s*[=:≈~]?\s*\(?({_NUMLIST})",
    "temperature": rf"({_NUMLIST})(?:\s*°\s*C|\s+C)\b",          # '94 C', '94 °C' -- not '14C glycine'
    "pressure": rf"({_NUMLIST})\s*(?:bar|MPa|kPa|psi|atm)\b",
    "time": rf"({_NUMLIST})\s*(?:h|hr|hrs|hours?|d|days?|min|minutes?|weeks?)\b",
}
KIND_WORDS = {
    "pH": r"\bp[HD]\b",
    "temperature": r"\btemperatures?\b|\bT\b",
    "pressure": r"\bpressures?\b",
    "time": r"\btimes?\b|\bdurations?\b|\btime points?\b|\bsampling\b",
}
_VARIATION = r"per\s+(?:run|row|entry|sample|experiment)|vary|varies|varied|varying|different|differ\w*|series|sweep|each"


def varies_evidence(kind: str, varies: str) -> str:
    """How the plan's `varies` text says the set's rows differ in this kind of condition: 'list' (several values,
    'pH 8.0, 9.0, 10.5', '1.4 vs 2.6'), 'word' ('pH per run', 'different pH'), 'range' ('pH 7.5-9.9': rows that
    differ, or one imprecise condition) or '' (not said: one value is the set's own -- 'T = 50 C', 'initial pH 8')."""
    text = varies or ""
    found = ""
    for m in re.finditer(VALUES[kind], text, re.IGNORECASE):
        part = m.group(1)
        n = len(re.findall(r"\d+(?:\.\d+)?", part))
        commas = part.count(",")
        if n >= 3 and commas or re.search(r"\b(?:and|or|vs)\b", part) and n >= 2:
            return "list"
        if n == 2 and not commas:
            found = "range"
    word = KIND_WORDS[kind]
    near = rf"(?:{_VARIATION})\W+(?:[\w/()\[\]-]+\W+){{0,12}}?(?:{word})|(?:{word})\W+(?:\w+\W+){{0,2}}?(?:{_VARIATION})"
    if re.search(near, text, re.IGNORECASE):
        return "word"
    return found


def says_varies(kind: str, varies: str) -> bool:
    return bool(varies_evidence(kind, varies))


def _values(records: List[dict], column: str) -> set:
    out = set()
    for rec in records:
        for c in [k for k in rec if k == column or k.replace("_range", "") == column]:      # its range column too
            v = rec.get(c)
            if v not in (None, "") and not (isinstance(v, float) and v != v):
                out.add(str(round(v, 6)) if isinstance(v, (int, float)) else str(v).strip())
    return out


def plan_mismatch_flags(rows, structure, label_columns: Optional[dict]) -> List[Flag]:
    if not rows or structure is None or not label_columns:
        return []
    plan = structure.experiment_sets
    by_set: Dict[int, list] = {}
    for r in rows:
        n = r.set_id[-3:]
        if n.isdigit() and 0 < int(n) <= len(plan) and not r.original_data_reference:
            by_set.setdefault(int(n), []).append(r)
    flags = []
    for n, members in sorted(by_set.items()):
        if len(members) < 2:
            continue
        pset = plan[n - 1]
        varies = pset.varying_condition_summary or ""
        records = [row_to_template_dict(r) for r in members]
        for kind, column in label_columns.items():
            evidence = varies_evidence(kind, varies) if kind in VALUES else ""
            if not evidence:
                continue
            values = _values(records, column)
            if len(values) > 1 or (evidence == "range" and values):
                continue                    # a range with one value on the rows may be one imprecise condition
            where = pset.source_table_or_section or "its source"
            state = f"the same {column} on every row ({next(iter(values))})" if values else f"no {column}"
            flags.append(Flag(
                "plan_mismatch",
                f"Set {members[0].set_id} ({pset.set_label}, {where}): the row plan says its rows differ in {kind} "
                f"('{varies}'), but its {len(members)} rows have {state}. {where} was probably read incompletely -- "
                f"check the column against the paper and enter the values per row.",
                source=where))
    return flags


# ---- sets with nothing of their own (2026-12-13) --------------------------------------------------------------------
# The user: gpt-oss:20b planned Table 3 of eder1994 -- literature stability constants the paper used to model a species
# distribution -- as a set of 9 'experiment' rows. No step gave them a value; they only took the paper-wide conditions.
# A set whose rows got no value of their own from any step (a value that isn't the same on every row of the paper)
# is flagged, whatever the paper: a table that isn't the paper's experiments, a step that missed the set (Claude on
# Hirakawa2025's Tables 3-4), or values the pack has no column for (Parnell2007's field samples; 26 Claude papers of
# eval/accuracy_2026-11 rebuilt: these 2 flagged, both real).

PLAN_ORIGINS = {"structure", "set structure", "metadata", "arXiv record", "CrossRef", "calculated", ""}
_NOT_VALUES = {"entry_number", "full_id", "set_id", "sample_id", "row_type", "set_type", "set_independent_variable",
               "set_independent_value", "is_last_sample", "is_max_peptide_yield", "source_notes", "data_location",
               "extraction_confidence", "result_basis", "result_type"}


def _own_cells(row) -> Dict[str, str]:
    """column -> value of the row's cells a step, a figure or a fit gave (not the row plan's, the paper details'
    or a calculation's)."""
    values = row_to_template_dict(row)
    out = {}
    for column, value in values.items():
        if value in (None, "") or column in _NOT_VALUES:
            continue
        src = row.provenance.get(column)
        if src is None or (src.origin or "") in PLAN_ORIGINS:
            continue
        out[column] = str(value)
    return out


def empty_set_flags(rows, structure=None) -> List[Flag]:
    """One flag listing the sets whose rows got no value of their own from any step (a paper of 2+ sets: a value
    on every row of the paper alike is the paper's, not the set's; one set: any value counts)."""
    by_set: Dict[str, list] = {}
    for r in rows or []:
        by_set.setdefault(r.set_id, []).append(r)
    if not by_set:
        return []
    own = {r.full_id: _own_cells(r) for r in rows}
    shared = set()
    if len(by_set) > 1:                       # the same value on every row: the paper's (its conditions)
        columns = set().union(*own.values()) if own else set()
        for column in columns:
            values = {own[r.full_id].get(column) for r in rows}
            if len(values) == 1 and None not in values:
                shared.add(column)
    plan = getattr(structure, "experiment_sets", None) or []
    empty = []
    for set_id, members in by_set.items():
        if any(set(own[r.full_id]) - shared for r in members):
            continue
        n = set_id[-3:]
        pset = plan[int(n) - 1] if n.isdigit() and 0 < int(n) <= len(plan) else None
        where = (pset.source_table_or_section or "") if pset else ""
        label = f" ({pset.set_label}{', ' + where if where else ''})" if pset else ""
        empty.append(f"set {set_id}{label}: {len(members)} row{'s' if len(members) != 1 else ''}")
    if not empty:
        return []
    return [Flag("set_no_values", _message(empty, every=len(empty) == len(by_set)))]


def _message(empty: List[str], every: bool) -> str:
    head = ("No set got a value of its own from any extraction step" if every else
            f"{len(empty)} set{'s' if len(empty) != 1 else ''} got no value of {'their' if len(empty) != 1 else 'its'} "
            f"own from any extraction step")
    return (f"{head} -- only the row plan's labels and the paper's shared conditions: {'; '.join(empty)}. A step "
            f"may have missed their values (add them by hand), the data pack may have no column for them (Data "
            f"Packs > Grow a data pack from a run…), or they may not be experiments of the paper -- a table of "
            f"literature constants or model inputs (remove their rows).")


# ---- a row plan that splits one experiment into a row per product (2026-12-10) -----------------------------------
# The user: wire in the row-plan check (eval/row_plan_check_2026-12). qwen3.8:27b planned iqubal2017's Table 2 as
# 'DKP(Gly) @ 50 °C', '(Gly)2 @ 50 °C', '(Gly)3 @ 50 °C', ... -- 90 rows for 36 experiments, the products being the
# table's column groups -- and then recorded no product at all. Over 2,416 saved plans this fired on that plan and
# kumar2012's (local) and on none of Claude's. Runs between the row plan and the extraction steps, so the steps read the
# repaired plan; a plan it doesn't catch is left exactly as it is. The saved answer (structure_planner.output.json)
# stays the model's: whatever reads it back (a rebuild, the results by set) merges it again the same way.

_PART_SEP = re.compile(r"\s*(?:@|,(?=\s)|;|\s/\s|\bat\b|\bin\b|–|—|\s-\s)\s*")
_LABEL_NOTE = re.compile(r"\s*\((?:trace|n\.?d\.?|not detected|nd)\)\s*", re.I)


def _parts(label: str) -> List[str]:
    return [p.strip() for p in _PART_SEP.split(_LABEL_NOTE.sub(" ", label or "")) if p.strip()]


def _species(part: str) -> Optional[str]:
    from parameter_extractor import names
    hit = names.match_species(part)
    return hit[0] if hit else None


def _split_by_product(pset) -> Dict[str, List[str]]:
    """{condition: [products]} when the set's samples are one experiment split by product: two or more species
    share the rest of a label (and the duration), none of them named in the set's label or `varies` (inputs a set
    varies are rows: Rabinowitz1978's additives), and at least two conditions each come with two species or more (the
    products cross the conditions; a review's amino acids listed under one condition stay). {} otherwise."""
    groups: Dict[tuple, set] = {}
    for smp in pset.samples:
        ps = _parts(smp.sample_label)
        hits = [(i, n) for i, n in ((i, _species(p)) for i, p in enumerate(ps)) if n]
        if len(ps) < 2 or len(hits) != 1:
            continue
        i, name = hits[0]
        rest = " | ".join(p.lower() for j, p in enumerate(ps) if j != i)
        groups.setdefault((rest, smp.duration_hr), set()).add(name)
    named, low = _named_in(pset)
    split = {k[0]: sorted(v) for k, v in groups.items()
             if len(v) >= 2 and not any(n in named or n.lower() in low for n in v)}
    return split if len(split) >= 2 else {}


def _without(label: str, i: int) -> str:
    ps = _parts(label)
    return ", ".join(p for j, p in enumerate(ps) if j != i) if len(ps) > 1 and i < len(ps) else label


def _crossed(samples, i: int) -> bool:
    """Leaving out part i of every label, at least two conditions each repeat."""
    if any(len(_parts(s.sample_label)) < 2 for s in samples):
        return False
    counts: Dict[tuple, int] = {}
    for s in samples:
        k = (_without(s.sample_label, i).lower(), s.duration_hr)
        counts[k] = counts.get(k, 0) + 1
    return sum(1 for n in counts.values() if n >= 2) >= 2


def _named_in(pset) -> tuple:
    """The species a set's label or `varies` names, and the two lower-cased (inputs a set varies are rows)."""
    said = f"{pset.set_label} {pset.varying_condition_summary or ''}"
    return {_species(p) for p in _parts(said)} | {_species(w) for w in re.split(r"[\s,;()=]+", said) if w}, said.lower()


def _bare_products(pset) -> List[str]:
    """The products when every sample of a set is a product's name alone, at one time point: the experiment's
    condition is in the set's label and each product made a row ('Na+ 3.33 mol/dm3, 81 °C': 'Gly-Gly',
    'Gly-Gly-Gly', 'Gly-Gly-Gly-Gly'; gpt-oss:20b on eder1994, Haiku on Cleaves2008/2009). The names must be one
    oligomer series (one unit, two lengths or more: what a condensation makes); different compounds as rows are
    inputs the set varies (Caimi2024's nucleotides, Flores1973's phosphates) and stay; so do sets whose `varies`
    has no value in it, only what the rows differ by ('peptide length': the starting peptides of a hydrolysis
    study). None named in the set's label or `varies`. [] otherwise."""
    if len(pset.samples) < 2 or len({s.duration_hr for s in pset.samples}) != 1:
        return []
    if not re.search(r"\d", pset.varying_condition_summary or ""):
        return []        # `varies` names what the rows differ by ('peptide length', 'nucleotide'): inputs
    found = []
    for smp in pset.samples:
        ps = _parts(smp.sample_label)
        name = _species(ps[0]) if len(ps) == 1 else None
        if not name:
            return []
        found.append(name)
    from parameter_extractor import names
    series = {names.homopolymer(n) for n in found}
    if None in series or len({(k, u) for k, u, _ in series}) != 1 or len(series) < 2:
        return []
    named, low = _named_in(pset)
    if len(set(found)) < 2 or any(n in named or n.lower() in low for n in found):
        return []
    return sorted(set(found))


def _merge_bare(plan) -> List[dict]:
    """Sets of product names alone (`_bare_products`) merged into one row each, when two sets or more list the same
    products (the products cross the conditions; one set of species alone stays: a list of the compounds a review
    covers). The row is labelled with the set's label."""
    bare = {id(s): _bare_products(s) for s in plan.experiment_sets}
    lists: Dict[tuple, int] = {}
    for v in bare.values():
        if v:
            lists[tuple(v)] = lists.get(tuple(v), 0) + 1
    merged = []
    for s in plan.experiment_sets:
        v = bare[id(s)]
        if not v or lists[tuple(v)] < 2:
            continue
        before, labels = len(s.samples), {smp.sample_label: s.set_label for smp in s.samples}
        s.samples = [s.samples[0].model_copy(update={"sample_label": s.set_label})]
        merged.append({"set": s.set_label, "source": s.source_table_or_section, "before": before, "after": 1,
                       "products": list(v), "labels": labels})
    return merged


def merge_product_rows(plan) -> List[dict]:
    """Merges a plan's samples split by product back into one per experiment, in place: once a set is caught
    (`_split_by_product`), every set whose labels have the same layout -- the product in the same place, crossing
    the conditions -- is merged, also where the name rules don't read the product ('DKP(Ala) @ 50 °C'); the product
    is left out of the label (it is a column the steps fill). Sets whose samples are product names alone are merged
    too (`_merge_bare`). Returns what was merged:
    [{'set', 'source', 'before', 'after', 'products', 'labels': {old sample label: new}}]; [] for a plan it doesn't
    catch (left untouched)."""
    bare = _merge_bare(plan)
    caught = {id(s): _split_by_product(s) for s in plan.experiment_sets}
    if not any(caught.values()):
        if bare:
            plan.total_planned_rows = sum(len(s.samples) for s in plan.experiment_sets)
        return bare
    where: Dict[int, int] = {}
    for s in plan.experiment_sets:
        for smp in s.samples:
            ps = _parts(smp.sample_label)
            for i, p in enumerate(ps):
                if len(ps) > 1 and _species(p):
                    where[i] = where.get(i, 0) + 1
    i = max(where, key=where.get)
    merged = []
    for s in plan.experiment_sets:
        if not _crossed(s.samples, i):
            continue
        keep, seen, products, labels = [], set(), set(sum(caught[id(s)].values(), [])), {}
        for smp in s.samples:
            label = _without(smp.sample_label, i)
            labels[smp.sample_label] = label
            ps = _parts(smp.sample_label)
            if i < len(ps):
                products.add(ps[i])
            k = (label.lower(), smp.duration_hr)
            if k not in seen:
                seen.add(k)
                keep.append(smp.model_copy(update={"sample_label": label}))
        before = len(s.samples)
        s.samples = keep
        merged.append({"set": s.set_label, "source": s.source_table_or_section, "before": before,
                       "after": len(keep), "products": sorted(p for p in products if p), "labels": labels})
    plan.total_planned_rows = sum(len(s.samples) for s in plan.experiment_sets)
    return bare + merged


def relabel_answers(answers, merged: List[dict]) -> int:
    """The steps' answers made for the plan before it was merged -- a rebuild or resume of a run from before the
    merge, whose answers name the per-product rows ('Gly2') -- moved to the merged rows, in place: every answer
    object with a set_label and a sample_label (the chemistry's species, the conditions, a configurable step's
    values; in lists, dicts and tuples). Answers made for the merged plan name its labels and are left as they are.
    Returns how many labels changed."""
    labels = {(m["set"], old): new for m in merged for old, new in (m.get("labels") or {}).items() if old != new}
    if not labels:
        return 0
    seen, changed = set(), 0

    def walk(x):
        nonlocal changed
        if id(x) in seen or x is None or isinstance(x, (str, bytes, int, float, bool)):
            return
        seen.add(id(x))
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, (list, tuple, set)):
            for v in x:
                walk(v)
        elif hasattr(x, "model_fields"):
            set_label, sample_label = getattr(x, "set_label", None), getattr(x, "sample_label", None)
            if isinstance(set_label, str) and isinstance(sample_label, str) \
                    and (new := labels.get((set_label, sample_label))) is not None:
                x.sample_label = new
                changed += 1
            for name in type(x).model_fields:
                walk(getattr(x, name, None))

    walk(answers)
    return changed


def merged_rows_flag(merged: List[dict]) -> Optional[Flag]:
    """One flag for a plan merged by `merge_product_rows`: which sets, how many rows before and after."""
    if not merged:
        return None
    before, after = sum(m["before"] for m in merged), sum(m["after"] for m in merged)
    sets = "; ".join(f"'{m['set']}' {m['before']} -> {m['after']}" for m in merged[:6]) + \
        (f"; and {len(merged) - 6} more" if len(merged) > 6 else "")
    products = sorted({p for m in merged for p in m["products"]})
    return Flag("plan_merged",
                f"The row plan made a row per product ({', '.join(products[:8])}{', ...' if len(products) > 8 else ''}) "
                f"for experiments that are one row each; the app merged them before the extraction steps: "
                f"{before} rows -> {after} ({sets}). The products are columns. Check the rows against "
                f"{merged[0]['source'] or 'the table'}; the model's own plan is in structure_planner.output.json.",
                source=merged[0]["source"] or None)
