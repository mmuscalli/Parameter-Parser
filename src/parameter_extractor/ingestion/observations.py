"""
The long-format record: one Observation per value -- which row, which column,
the value, its unit, and where it came from (origin step, quote, source,
confidence).

This is the canonical form of a run's data. The wide, PaperDataTemplate-
shaped CSV is generated FROM it (observations_to_records -> pivot), and it's
also written as observations.csv, where every value keeps its provenance --
the shape a database, unit normalization or cross-paper analysis wants, and
one that never runs out of columns.
"""
from __future__ import annotations
import csv
import re
from pathlib import Path
from typing import List, Optional, Union

from pydantic import BaseModel

from parameter_extractor.schemas.row_schema import ExtractedRow

ROW_KEYS = ("full_id", "set_id", "sample_id", "entry_number")   # identify the row; not observations
OBSERVATION_FIELDS = ["full_id", "set_id", "sample_id", "column", "value", "unit",
                      "origin", "source", "page", "quote", "quote_in_paper", "confidence", "category"]


class Observation(BaseModel):
    full_id: str
    set_id: str
    sample_id: str
    entry_number: int
    column: str
    value: Union[float, int, str]
    unit: str = ""
    origin: str = ""
    source: str = ""
    page: Union[int, str] = ""          # the page the quote / table is on (validation/quotes.py)
    quote: str = ""
    # "yes": found word for word in the paper's text; "table image": transcribed by the model
    # from a table sent as an image (its text layer differs); "no": the model's own wording --
    # check it; "": no quote
    quote_in_paper: str = ""
    confidence: Optional[str] = None
    category: str = ""                  # the column's block in the dataset (column_order.py), when written


QUOTE_IN_PAPER = {"in text": "yes", "table image": "table image", "not found": "no"}


# Unit from the column name, following the template's naming conventions.
# Compound units first: "_mL_min" must win over "_min".
_SUFFIX_UNITS = [
    (r"_per_M_hr$", "M-1h-1"), (r"_per_hr$", "h-1"), (r"_mM_hr$", "mM/h"), (r"_kJ_mol$", "kJ/mol"),   # kinetics
    (r"_mL_min$", "mL/min"), (r"_%yield$", "%"), (r"_%recovered$", "%"), (r"_pct$", "%"), (r"_mM$", "mM"), (r"_C$", "°C"), (r"_hr$", "h"),
    (r"_h$", "h"), (r"_sec$", "s"), (r"_min$", "min"), (r"_bar$", "bar"), (r"_mL$", "mL"),
    (r"_uM$", "µM"), (r"_nM$", "nM"), (r"_M$", "M"), (r"_L$", "L"),     # a data pack's preferred units
    (r"_uL$", "µL"), (r"_g$", "g"), (r"_nm$", "nm"), (r"_rpm$", "rpm"), (r"_K$", "K"),
    (r"_um$", "µm"), (r"_mm$", "mm"), (r"_cm$", "cm"),        # lengths (chamber thickness, tube diameter)
    (r"_nt$", "nt"),                                          # oligomer lengths in nucleotides
    (r"_ms$", "ms"), (r"_us$", "µs"), (r"_ns$", "ns"),        # short times (shock / pulse durations)
    (r"_nmol$", "nmol"), (r"_umol$", "µmol"), (r"_mmol$", "mmol"),   # amounts (product amounts in shock experiments)
    (r"_permil$", "‰"),                                       # isotope delta values (2026-12 modules)
]
# compound units whose slug the generic match below reads wrongly ('_per_M_per_cm' ends like cm-1, '_J_per_mol_K' like K)
_COMPOUND_SUFFIXES = [(r"_per_M_per_cm$", "M-1cm-1"), (r"_per_M_per_s$", "M-1s-1"), (r"_J_per_mol_K$", "J/(molK)")]
# a pH value column and its derived ones (initial_pH, initial_pH_err_plus, initial_pH_range); not a column that
# only starts with the word, like pH_buffer (text: its value was refused as "isn't a number")
_UNITLESS = re.compile(r"(^|_)pH($|_(err|range|alt|avg|mode|lim|prior)|_?\d)")


_SLUG_UNITS: dict = {}


def _unit_by_slug(column: str) -> str:
    """A column ending in a known unit's slug ('peak_shock_pressure_GPa', 'impact_velocity_km_per_s',
    'carbon_flux_kg_per_yr' no -- only units the app converts): that unit. Multi-letter slugs only ('_A', '_V'
    could end any name). For columns drafted packs and review suggestions name after their unit."""
    if not _SLUG_UNITS:
        from parameter_extractor.units import _UNITS, unit_slug
        for unit in _UNITS:
            slug = unit_slug(unit)
            if (len(slug) >= 2 or slug in ("J", "W", "V")) and slug not in ("pct",):
                _SLUG_UNITS.setdefault(slug, unit)
    parts = column.split("_")
    for n in (4, 3, 2, 1):                       # the longest unit slug first ('mol_per_m2_per_s' before 's')
        if len(parts) > n and (unit := _SLUG_UNITS.get("_".join(parts[-n:]))):
            # '..._molecules_per_J' is a rate per joule, not joules: a slug right after 'per' is half of a unit;
            # so is a 'per_...' slug right after a unit ('umol_per_m2': µmol/m², not m⁻²)
            if parts[-n - 1].lower() == "per" or (parts[-n].lower() == "per" and _is_unit_slug(parts[-n - 1])):
                return ""
            return unit
    return ""


def _is_unit_slug(word: str) -> bool:
    from parameter_extractor.units import canonical_unit
    return word in _SLUG_UNITS or canonical_unit(word) is not None


def _denominator_only(column: str, start: int) -> bool:
    """The ending matched at `start` is only the denominator of a unit the app doesn't know ('ug_per_L', 'mg_per_g'):
    not the column's unit."""
    return column[:start].endswith("_per")


def unit_slug_suffix(column: str) -> str:
    """The unit slug a column ends with ('_km_per_s', '_um', '_keV'), or '' -- for placing '_avg' / '_range' before it."""
    if not _SLUG_UNITS:
        _unit_by_slug("x")
    parts = column.split("_")
    for n in (4, 3, 2, 1):
        if len(parts) > n and "_".join(parts[-n:]) in _SLUG_UNITS:
            return "" if parts[-n - 1].lower() == "per" else "_" + "_".join(parts[-n:])
    return ""


def observed_unit(column: str) -> str:
    """The unit written beside a value in the observations file: the column's, or 'log10(%)' for a column of
    logarithms ('..._log10_%yield', a 'Log % yield' axis; 2026-11-12). Conversions keep using unit_for_column."""
    m = re.search(r"_(log10|ln)(?=_|$)", column)
    unit = unit_for_column(column)
    return f"{m.group(1)}({unit})" if m and unit else (m.group(1) if m else unit)


def unit_for_column(column: str) -> str:
    if column.startswith("analysis_"):            # instrument settings: the unit is the column's last slot
        from parameter_extractor.analysis_vocab import unit_for_column as analysis_unit
        unit = analysis_unit(column)
        if unit is not None:
            return unit
    if re.search(r"(method|desc)$", column):
        return ""                                  # text about another column's value (initial_pH_alt1_method)
    column = re.sub(r"_err_(?:plus|minus)$", "", column)    # an uncertainty is in its value's unit
    for pattern, unit in _COMPOUND_SUFFIXES:
        if re.search(pattern, column):
            return unit
    if "_per_" in column and (unit := _unit_by_slug(column)):
        return unit       # a whole compound unit first ('heating_rate_K_per_min' is K/min, not min; 2026-12 modules)
    if _UNITLESS.search(column):
        return "pH"
    for pattern, unit in _SUFFIX_UNITS:
        m = re.search(pattern, column)
        if m:
            return "" if "per" not in pattern and _denominator_only(column, m.start()) else unit
    return _unit_by_slug(column)


def rows_to_observations(rows: List[ExtractedRow]) -> List[Observation]:
    from parameter_extractor.ingestion.flatten_to_template import row_to_template_dict
    out: List[Observation] = []
    for row in rows:
        record = row_to_template_dict(row)
        for column, value in record.items():
            if column in ROW_KEYS or value is None or value == "":
                continue
            src = row.provenance.get(column)
            out.append(Observation(
                full_id=row.full_id, set_id=row.set_id, sample_id=row.sample_id,
                entry_number=row.entry_number, column=column, value=value, unit=observed_unit(column),
                origin=src.origin if src else ("pipeline" if column in _PIPELINE_COLUMNS else ""),
                source=src.source if src else "", quote=src.quote if src else "",
                page=src.page if src and src.page else "",
                quote_in_paper=QUOTE_IN_PAPER.get(src.quote_check, "") if src else "",
                confidence=src.confidence if src else None))
    return out


_PIPELINE_COLUMNS = {"source_notes", "extraction_confidence", "yield_below_threshold_note",
                     "original_data_reference"}


def observations_to_records(observations: List[Observation]) -> List[dict]:
    """Pivot back to one {column: value} dict per row, in row order."""
    records: dict = {}
    for o in observations:
        rec = records.setdefault(o.full_id, {"full_id": o.full_id, "set_id": o.set_id,
                                             "sample_id": o.sample_id, "entry_number": o.entry_number})
        rec[o.column] = o.value
    return list(records.values())


def write_observations_csv(observations: List[Observation], out_path: Path, order=None,
                           renames: Optional[dict] = None) -> None:
    """One line per value; `order` (column_order.ColumnOrder) fills each value's category; `renames` = columns
    written under a compound's active name (compound_names.renames_for)."""
    renames = renames or {}
    with open(out_path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(OBSERVATION_FIELDS)
        for o in observations:
            d = o.model_dump()
            if order is not None:
                d["category"] = order.label_of(o.column)
            d["column"] = renames.get(o.column, o.column)
            writer.writerow(["" if d[k] is None else d[k] for k in OBSERVATION_FIELDS])


_INT = re.compile(r"^-?\d+$")
_FLOAT = re.compile(r"^-?(\d+\.\d*|\.\d+|\d+)([eE][-+]?\d+)?$")


def _typed(text: str):
    """A value read back from a CSV: a number where the text is one ('1994', '81.0'), else the text."""
    if _INT.match(text):
        return int(text)
    if _FLOAT.match(text):
        return float(text)
    return text


def read_observations_csv(path: Path, entry_numbers: Optional[dict] = None) -> List[Observation]:
    """A run's observations file read back (an opened run folder): numbers as numbers; `entry_numbers`
    {full_id: n} from its dataset CSV (the file doesn't repeat them). Values corrected by the reviewer are read as
    corrected (corrections.py writes them into the file)."""
    out: List[Observation] = []
    entry_numbers = entry_numbers or {}
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if not r.get("full_id") or not r.get("column") or r.get("value", "") == "":
                continue
            page = r.get("page", "")
            out.append(Observation(
                full_id=r["full_id"], set_id=r.get("set_id", ""), sample_id=r.get("sample_id", ""),
                entry_number=int(entry_numbers.get(r["full_id"]) or len(entry_numbers) + 1 or 0),
                column=r["column"], value=_typed(r["value"]), unit=r.get("unit", ""), origin=r.get("origin", ""),
                source=r.get("source", ""), page=int(page) if page.isdigit() else page, quote=r.get("quote", ""),
                quote_in_paper=r.get("quote_in_paper", ""), confidence=r.get("confidence") or None))
    return out
