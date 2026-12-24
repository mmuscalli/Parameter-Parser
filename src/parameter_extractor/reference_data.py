"""
Comparisons of a run's values with a reference dataset: a curated database the field keeps of values published in
papers (for exoplanets the NASA Exoplanet Archive, validation/exoplanet_archive.py). Every source is turned into the
same comparison, so the flags, the results' Reference data comparisons tab and its CSV work for any of them:

- `Comparison`: the source, the reference set compared with, a line per record (row) and an `Item` per value that
  doesn't agree -- of one of four types: the value differs (by more than the source's tolerance), it was found but the
  reference doesn't have it, the reference has it but it wasn't found, or a minor difference (the paper's value kept).
- saved as reference_comparison.json in the run folder; `load` reads it, or builds it for a folder saved before it
  existed (from the archive check's own files).
- `flags`: per record, one flag per type (reference_differs, not_in_reference, reference_not_extracted) and a note of
  what matched (reference_match); on the record's row when it has one.
- `grouped`: identical comparisons (the same parameter, found value, reference value and note) on several rows as one
  entry; `write_csv`: every comparison, a line each.
"""
from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

FILE = "reference_comparison.json"

DIFFERS, NOT_IN_REFERENCE, NOT_EXTRACTED, MINOR = "differs", "not_in_reference", "not_extracted", "minor"
TYPES = (DIFFERS, NOT_IN_REFERENCE, NOT_EXTRACTED, MINOR)          # the tab's order
# the flag kind of each type (a minor difference is part of the reference_match note)
FLAG_KINDS = {DIFFERS: "reference_differs", NOT_IN_REFERENCE: "not_in_reference",
              NOT_EXTRACTED: "reference_not_extracted"}
# kinds the reference check raised before its flags were split by type
LEGACY_KINDS = {"archive_check": "reference_differs", "archive_match": "reference_match"}
ARCHIVE = "NASA Exoplanet Archive"


def type_label(kind: str, source: str = "the reference") -> str:
    return {DIFFERS: f"Differs from {source}", NOT_IN_REFERENCE: f"Found, not in {source}",
            NOT_EXTRACTED: f"In {source}, not found", MINOR: "Minor differences (the paper's value kept)"}[kind]


@dataclass
class Item:
    type: str                      # DIFFERS / NOT_IN_REFERENCE / NOT_EXTRACTED / MINOR
    record: str                    # the row's name ('HD 14067 b')
    column: str
    found: object = None           # the run's value (None: not found)
    reference: object = None       # the reference's value (None: it has none)
    solution: str = ""             # the row's fit / solution label, when a record has several rows
    full_id: str = ""
    note: str = ""

    @property
    def row_label(self) -> str:
        return self.record + (f" [{self.solution}]" if self.solution else "")


@dataclass
class Record:
    record: str
    solution: str = ""
    full_id: str = ""
    status: str = "compared"       # compared / not in the reference / no reference set
    matches: int = 0
    compared: int = 0
    note: str = ""                 # how it was matched, or why its differences are expected

    @property
    def row_label(self) -> str:
        return self.record + (f" [{self.solution}]" if self.solution else "")


@dataclass
class Comparison:
    source: str                    # 'NASA Exoplanet Archive'
    reference: str = ""            # the reference set compared with ("Teng et al. 2023")
    records: List[Record] = field(default_factory=list)
    items: List[Item] = field(default_factory=list)
    extra: Dict[str, object] = field(default_factory=dict)   # per record: what the source adds to its match note

    def of_type(self, kind: str) -> List[Item]:
        return [i for i in self.items if i.type == kind]

    def counts(self) -> Dict[str, int]:
        return {t: len(self.of_type(t)) for t in TYPES}

    def to_dict(self) -> dict:
        return {"source": self.source, "reference": self.reference,
                "records": [asdict(r) for r in self.records], "items": [asdict(i) for i in self.items],
                "extra": self.extra}

    @classmethod
    def from_dict(cls, d: dict) -> "Comparison":
        known_r = set(Record.__dataclass_fields__)
        known_i = set(Item.__dataclass_fields__)
        return cls(str(d.get("source") or ""), str(d.get("reference") or ""),
                   [Record(**{k: v for k, v in r.items() if k in known_r}) for r in d.get("records") or []],
                   [Item(**{k: v for k, v in i.items() if k in known_i}) for i in d.get("items") or []],
                   dict(d.get("extra") or {}))


# ---- the NASA Exoplanet Archive's report -> a comparison --------------------------------------------------------

def from_archive_report(report: List[dict], reference: str, row_word: str = "row") -> Comparison:
    """validation/exoplanet_archive.compare's report as a comparison."""
    comp = Comparison(ARCHIVE, reference)
    for e in report:
        base = dict(record=e["pl_name"], solution=e.get("solution", ""), full_id=e.get("full_id", ""))
        named = (f"the archive's {e['archive_name']}" + (", matched by orbital period" if e.get("matched_by") else "")
                 if e.get("archive_name") else "")
        if e["status"] != "compared":
            refs = ", ".join(e.get("archive_references", [])) or "none"
            absent = e["status"] == "planet not in the archive"
            note = ("planet not in the archive" if absent else
                    f"no parameter set from '{reference}' for this planet (the archive has: {refs})")
            comp.records.append(Record(**base, status="not in the reference" if absent else "no reference set",
                                       note=note))
            comp.items += [Item(NOT_IN_REFERENCE, **base, column=v["column"], found=v["extracted"], note=note)
                           for v in e.get("not_in_archive", [])]
            continue
        expected = (f"the archive took this planet's [{e['archive_solution']}] {row_word}: differences expected"
                    if e.get("archive_solution") else "")
        note = "; ".join(n for n in (named, expected) if n)
        comp.records.append(Record(**base, matches=len(e["matches"]), compared=len(e["matches"]) + len(e["differs"]),
                                   note=note))
        comp.items += [Item(DIFFERS, **base, column=d["column"], found=d["extracted"], reference=d["archive"],
                            note=expected) for d in e["differs"]]
        comp.items += [Item(NOT_IN_REFERENCE, **base, column=v["column"], found=v["extracted"], note=expected)
                       for v in e.get("not_in_archive", [])]
        comp.items += [Item(NOT_EXTRACTED, **base, column=c, reference=e.get("archived", {}).get(c),
                            note=expected or "") for c in e["not_extracted"]]
        comp.items += [Item(MINOR, **base, column=m["column"], found=m["extracted"], reference=m["archive"],
                            note=m["why"]) for m in e.get("minor", [])]
        extra = {}
        if e.get("matched_mode"):
            extra["matched_mode"] = e["matched_mode"]
        if e.get("in_other_solution"):
            extra["in_other_solution"] = e["in_other_solution"]
        if extra:
            comp.extra[_record_key(base["record"], base["solution"])] = extra
    return comp


def _record_key(record: str, solution: str) -> str:
    return f"{record}\t{solution}"


# ---- saved and read back --------------------------------------------------------------------------------------

def save(comp: Comparison, run_dir) -> Path:
    path = Path(run_dir) / FILE
    path.write_text(json.dumps(comp.to_dict(), indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    return path


def load(run_dir, csv_path=None) -> Optional[Comparison]:
    """The run's comparison: reference_comparison.json, else -- a folder saved before it -- built again from the
    archive check's saved parameter sets and the run's dataset (no lookup). None: the run compared with nothing."""
    if not run_dir:
        return None
    run_dir = Path(run_dir)
    path = run_dir / FILE
    if path.is_file():
        try:
            return Comparison.from_dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return None
    return _from_archive_files(run_dir, csv_path)


def _from_archive_files(run_dir: Path, csv_path=None) -> Optional[Comparison]:
    report_path, rows_path = run_dir / "archive_validation.json", run_dir / "archive_rows.json"
    if not report_path.is_file():
        return None
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    reference = next((e.get("reference") for e in report if e.get("reference")), "")
    csv_path = Path(csv_path) if csv_path else next(iter(sorted(run_dir.glob("*_extracted.csv"))), None)
    if rows_path.is_file() and csv_path and csv_path.is_file():
        from parameter_extractor.validation import exoplanet_archive as archive
        try:
            archive_rows = json.loads(rows_path.read_text(encoding="utf-8"))
            with open(csv_path, newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                records = list(reader)
                header = set(reader.fieldnames or [])
            # the dataset holds the values filled from the archive too: those aren't the paper's to compare
            report = archive.compare(records, archive_rows, reference,
                                     {c for c in header if not archive.fillable(c)})
        except (OSError, ValueError, KeyError):
            pass
    return from_archive_report(report, reference)


# ---- flags ------------------------------------------------------------------------------------------------------

def _shown(value) -> str:
    if isinstance(value, float):
        return f"{value:.6g}"
    if isinstance(value, (int,)) or value is None:
        return "" if value is None else str(value)
    try:
        return f"{float(value):.6g}" if str(value).strip() else ""
    except ValueError:
        return f"'{value}'"


def _listed(items: List[Item], with_values: bool, limit: int = 30) -> str:
    parts = []
    for i in items[:limit]:
        if not with_values:
            parts.append(i.column)
        elif i.type == DIFFERS:
            parts.append(f"{i.column} {_shown(i.found)} vs {_shown(i.reference)}")
        elif i.type == NOT_IN_REFERENCE:
            parts.append(f"{i.column} {_shown(i.found)}")
        else:
            parts.append(i.column + (f" ({_shown(i.reference)})" if i.reference not in (None, "") else ""))
    return "; ".join(parts) + (f"; and {len(items) - limit} more" if len(items) > limit else "")


def flags(comp: Comparison, row_word: str = "row"):
    """(paper flags, {full_id: flags}): for each record a flag per type of discrepancy and a note of what matched."""
    from parameter_extractor.validation.plausibility_checks import Flag
    paper: List = []
    rows: Dict[str, List] = {}
    by_record: Dict[Tuple[str, str], List[Item]] = {}
    for i in comp.items:
        by_record.setdefault((i.record, i.solution), []).append(i)
    missing: Dict[tuple, list] = {}
    the_set = f"the {comp.source}'s" + (f" '{comp.reference}' parameter set" if comp.reference else " values")
    for r in comp.records:
        name = r.row_label + (f" ({r.note.split(';')[0]})" if r.note.startswith("the archive's ") else "")
        items = by_record.get((r.record, r.solution), [])
        kinds = {t: [i for i in items if i.type == t] for t in TYPES}
        expected = next((n for n in r.note.split("; ") if "differences expected" in n), "")
        other = f" -- {expected.replace(': differences expected', ', so differences here are expected')}" \
            if expected else ""
        out: List = []
        if r.status != "compared":
            found = kinds[NOT_IN_REFERENCE]
            out.append(Flag("not_in_reference",
                            f"{name}: {r.note} ({comp.source}, '{comp.reference}')"
                            + (f"; {len(found)} value(s) found here can't be compared" if found else "") + "."))
        else:
            if kinds[DIFFERS]:
                out.append(Flag("reference_differs",
                                f"{name}: {len(kinds[DIFFERS])} value(s) differ from {the_set}{other}: "
                                f"{_listed(kinds[DIFFERS], True)}."))
            if kinds[NOT_IN_REFERENCE]:
                out.append(Flag("not_in_reference",
                                f"{name}: {len(kinds[NOT_IN_REFERENCE])} value(s) found that {the_set} leaves "
                                f"empty: {_listed(kinds[NOT_IN_REFERENCE], True)}."))
            if kinds[NOT_EXTRACTED]:             # rows missing the same values: one flag (below)
                key = (tuple(i.column for i in kinds[NOT_EXTRACTED]), expected)
                missing.setdefault(key, []).append((r, name, kinds[NOT_EXTRACTED]))
            extra = comp.extra.get(_record_key(r.record, r.solution), {})
            out.append(Flag(
                "reference_match",
                f"{name}: {r.matches} of {r.compared} values match {the_set}"
                + (f"; minor differences, the paper's values kept: "
                   + "; ".join(f"{m.column} {m.found} vs {m.reference} ({m.note})" for m in kinds[MINOR])
                   if kinds[MINOR] else "")
                + (f"; matched another recorded value: "
                   + "; ".join(f"{c} ({how})" for c, how in extra["matched_mode"].items())
                   if extra.get("matched_mode") else "")
                + "".join(f"; {len(cols)} more of the reference's values ({', '.join(cols[:6])}"
                          f"{'...' if len(cols) > 6 else ''}) are in this planet's [{solution}] {row_word}"
                          for solution, cols in (extra.get("in_other_solution") or {}).items()) + "."))
        if r.full_id:
            rows.setdefault(r.full_id, []).extend(out)
        else:
            paper.extend(out)
    for (columns, expected), found in missing.items():
        other = f" -- {expected.replace(': differences expected', ', so this is expected')}" if expected else ""
        listed = _listed(found[0][2], False)
        if len(found) == 1:
            r, name, items = found[0]
            flag = Flag("reference_not_extracted",
                        f"{name}: {the_set} has {len(items)} value(s) "
                        + (f"this {row_word} does not give{other}" if expected else "not extracted") + f": {listed}.")
            if r.full_id:
                rows.setdefault(r.full_id, []).append(flag)
            else:
                paper.append(flag)
            continue
        names = [n for _r, n, _i in found]
        paper.append(Flag("reference_not_extracted",
                          f"{listed}: {the_set} has {'this value' if len(columns) == 1 else 'these values'} for "
                          f"{len(found)} rows, not extracted for any of them{other}: {', '.join(names[:12])}"
                          f"{f' and {len(names) - 12} more' if len(names) > 12 else ''}."))
    return paper, rows


def upgrade_flags(paper_flags: List, row_flags: Dict[str, List], comp: Optional[Comparison], row_word: str = "row"):
    """A run saved before the reference flags were split by type: its archive_check / archive_match flags replaced
    by the comparison's (the note of values filled from the archive kept, as reference_filled)."""
    old = [f for f in paper_flags if f.kind in LEGACY_KINDS]
    if not old:
        return paper_flags, row_flags
    kept = []
    for f in paper_flags:
        if f.kind not in LEGACY_KINDS:
            kept.append(f)
        elif "filled from the" in (f.message or ""):
            f.kind = "reference_filled"
            kept.append(f)
    if comp is None:                       # nothing to rebuild from: the old flags under their new kinds
        for f in old:
            if f.kind in LEGACY_KINDS:
                f.kind = LEGACY_KINDS[f.kind]
                kept.append(f)
        return kept, row_flags
    paper, rows = flags(comp, row_word)
    row_flags = {fid: list(fs) for fid, fs in row_flags.items()}
    for fid, fs in rows.items():
        row_flags.setdefault(fid, []).extend(fs)
    return kept + paper, row_flags


# ---- the tab and its file ---------------------------------------------------------------------------------------

@dataclass
class Group:
    type: str
    column: str
    found: object
    reference: object
    note: str
    items: List[Item]

    @property
    def rows(self) -> List[str]:
        return [i.row_label for i in self.items]


def grouped(items: List[Item]) -> List[Group]:
    """Identical comparisons (type, parameter, found value, reference value, note) on several rows: one group each,
    in the items' order."""
    groups: Dict[tuple, Group] = {}
    for i in items:
        key = (i.type, i.column, _shown(i.found), _shown(i.reference), i.note)
        if key in groups:
            groups[key].items.append(i)
        else:
            groups[key] = Group(i.type, i.column, i.found, i.reference, i.note, [i])
    return list(groups.values())


def difference(found, reference) -> Tuple[Optional[float], Optional[float]]:
    """(found - reference, the same as % of the reference) for two numbers; (None, None) otherwise."""
    try:
        a, b = float(found), float(reference)
    except (TypeError, ValueError):
        return None, None
    return a - b, (100.0 * (a - b) / abs(b) if b else None)


def evidence_of(rows) -> Dict[Tuple[str, str], object]:
    """{(full_id, column): where the value came from} for a run's rows (objects with `full_id` and `provenance`)."""
    out: Dict[Tuple[str, str], object] = {}
    for r in rows or ():
        for column, src in (getattr(r, "provenance", None) or {}).items():
            if src is not None:
                out[(r.full_id, column)] = src
    return out


def where_of(src) -> str:
    """'Table 3, p. 9': where a value's quote is from."""
    if src is None:
        return ""
    page = getattr(src, "page", None)
    return ", ".join(x for x in (getattr(src, "source", "") or "", f"p. {page}" if page else "") if x)


def evidence_text(src) -> str:
    """A value's quote (or, without one, where it is from) as one line: 'HD 2952 b P 312.08 (Table 3, p. 9)'."""
    if src is None:
        return ""
    quote = (getattr(src, "quote", "") or "").strip()
    where = where_of(src)
    if quote:
        return f"{quote} ({where})" if where else quote
    return where


CSV_COLUMNS = ["paper", "reference_source", "reference_set", "comparison", "row", "solution", "full_id", "parameter",
               "parameter_name", "found", "reference_value", "difference", "difference_%", "quote", "quote_source",
               "note"]


def write_csv(comp: Comparison, path, paper: str = "", pack_id: str = "", types=TYPES, evidence=None) -> int:
    """Every comparison of the chosen types, a line each (grouped ones too), with the found value's quote and where
    it is from (`evidence`: `evidence_of` the run's rows); returns the number of lines."""
    evidence = evidence or {}
    from parameter_extractor import column_labels
    lines = 0
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(CSV_COLUMNS)
        for t in TYPES:
            if t not in types:
                continue
            for i in comp.of_type(t):
                diff, rel = difference(i.found, i.reference) if t in (DIFFERS, MINOR) else (None, None)
                try:
                    words = column_labels.readable(i.column, pack_id)
                except Exception:          # noqa: BLE001 -- the words are a convenience
                    words = ""
                src = evidence.get((i.full_id, i.column)) if i.found is not None else None
                quote = (getattr(src, "quote", "") or "") if src is not None else ""
                w.writerow([paper, comp.source, comp.reference, type_label(t, "the " + comp.source if comp.source else "the reference"), i.record, i.solution,
                            i.full_id, i.column, words, "" if i.found is None else i.found,
                            "" if i.reference is None else i.reference,
                            "" if diff is None else f"{diff:.6g}", "" if rel is None else f"{rel:.3g}",
                            quote, where_of(src), i.note])
                lines += 1
    return lines
