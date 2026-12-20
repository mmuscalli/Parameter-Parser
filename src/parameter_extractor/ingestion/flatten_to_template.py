"""
Combine StructurePlan + Methodology + ChemistryExtraction (+ calculators) into
one ExtractedRow per planned sample, and flatten a list of ExtractedRow into
the wide, PaperDataTemplate-shaped CSV your existing pipeline expects -- with
the template's own column names (e.g. paper_DOI, author_list,
sampled_Gly-Gly_aq_%yield) and the column order of column_order.py.

This is the one place that's allowed to know about the wide template's column
names -- every stage upstream of this deliberately stays schema-narrow.
"""
from __future__ import annotations
import csv
import json
import re
from pathlib import Path
from typing import List, Optional

from parameter_extractor.ingestion.data_location import COLUMN as DATA_LOCATION, location
from parameter_extractor.config import settings
from parameter_extractor.schemas.chemistry import ChemistryExtraction
from parameter_extractor.schemas.common import CONFIDENCE_ORDER, confidence_below
from parameter_extractor.schemas.methodology import Methodology
from parameter_extractor.schemas.paper_metadata import PaperMetadata
from parameter_extractor.schemas.row_schema import CellSource, ExtractedRow
from parameter_extractor.schemas.structure_plan import StructurePlan

def template_columns() -> List[str]:
    """The active domain pack's columns, in template order (packs/)."""
    from parameter_extractor.packs import current
    return current().template_columns


def _template_set() -> set:
    from parameter_extractor.packs import current
    pack = current()
    if getattr(pack, "_column_set", None) is None:
        pack._column_set = set(pack.template_columns)
    return pack._column_set


UNRECOGNIZED_SUFFIX = "__UNRECOGNIZED_COLUMN"


# ---- compound columns: ONE format for every compound -- salts, amino acids, peptides,
# nucleotides alike: '<role>_<name>_<phase>_<measure>' ('initial_NaCl_aq_mM', 'initial_Gly_aq_mM',
# 'sampled_Gly-Gly_aq_%yield', 'sampled_4mer_A_aq_mM', 'initial_CO_gas_mM'). PaperDataTemplate.xlsx (frozen)
# wrote amino acids and peptides without the phase and peptides as '<n>peptide_<AA>'; `current_column_name`
# converts those (old datasets, saved digitizations, the registry).
PHASE_CODES = {"aq": "aq", "gas": "gas", "solid": "s"}
SPECIES_ROLES = ("initial", "sampled", "stock", "calculated")   # calculated: by the paper, not measured
SPECIES_MEASURES = ("rate_mM_hr", "mM", "%yield", "%recovered", "ratio")
_LEGACY = re.compile(r"(?P<role>initial|sampled|stock)_(?P<body>.+?)_(?P<measure>rate_mM_hr|mM|%yield|%recovered|ratio)"
                     r"(?P<tail>_err_(?:plus|minus))?")
_MARKERS = re.compile(r"((?:_(?:avg|range))+)$")
_PHASE_AT_END = re.compile(r"_(aq|gas|s)$")


def species_column(role: str, name: str, phase: str = "aq", measure: str = "mM") -> str:
    """The column of a compound's value: 'initial_NaCl_aq_mM', 'sampled_Gly-Gly_aq_%yield'. An amount the name
    carries ('amino acid mixture (10 mM each)') stays out of the column's name (units.without_amount)."""
    from parameter_extractor.names import compact_repeats
    from parameter_extractor.units import without_amount
    return f"{role}_{column_safe_name(compact_repeats(without_amount(name)))}_{PHASE_CODES.get(phase or 'aq', 'aq')}_{measure}"


def current_column_name(column: str) -> str:
    """A compound column in the current format: old peptide names ('sampled_2peptide_Gly_%yield' ->
    'sampled_Gly-Gly_aq_%yield', 'sampled_DKP_Gly_mM' -> 'sampled_cyclo_Gly-Gly_aq_mM') and a missing phase
    ('initial_Gly_mM' -> 'initial_Gly_aq_mM'); averages / ranges / uncertainties kept. Anything else unchanged."""
    m = _LEGACY.fullmatch(column or "")
    if not m:
        return column
    body, markers, phase = m.group("body"), "", ""
    if (mk := _MARKERS.search(body)):
        markers, body = mk.group(1), body[:mk.start()]
    if (ph := _PHASE_AT_END.search(body)):
        phase, body = ph.group(1), body[:ph.start()]
    if not body:
        return column
    from parameter_extractor.names import cyclic_codes, cyclic_name, _oligomer
    old = re.fullmatch(r"(\d+)peptide_([A-Z][a-z]{2})", body)
    if old:
        body = column_safe_name(_oligomer(int(old.group(1)), old.group(2)))
    elif re.fullmatch(r"DKP_[A-Z][a-z]{2}", body) and (codes := cyclic_codes(body)):
        body = cyclic_name(codes)
    return f"{m.group('role')}_{body}_{phase or 'aq'}{markers}_{m.group('measure')}{m.group('tail') or ''}"


_COMPOUND = re.compile(r"(?P<role>initial|sampled|stock|calculated)_(?P<name>.+)_(?P<phase>aq|gas|s)(?P<markers>(?:_avg|_range)*)"
                       r"_(?P<measure>rate_mM_hr|mM|%yield|%recovered|ratio)(?P<tail>_err_(?:plus|minus))?")


def canonical_compound_column(column: str) -> str:
    """A compound column named the way the chemistry step would name it: the current format
    (current_column_name), then the compound's canonical name (names.match_species -- 'diglycine' -> 'Gly-Gly')
    or its repeats shortened ('Lys-Lys-Lys-Lys' -> '(Lys)4'). For columns a figure suggests or the user types,
    so a compound read off a plot and the same compound in a table propose ONE column."""
    column = current_column_name(column)
    m = _COMPOUND.fullmatch(column or "")
    if not m:
        return column
    from parameter_extractor.names import compact_repeats, match_species
    matched = match_species(m.group("name"))
    name = column_safe_name(matched[0] if matched else compact_repeats(m.group("name")))
    return (f"{m.group('role')}_{name}_{m.group('phase')}{m.group('markers')}_{m.group('measure')}"
            f"{m.group('tail') or ''}")


def resolve_template_column(species_name: str, role: str) -> str:
    """A compound's starting / measured concentration column; marked with UNRECOGNIZED_SUFFIX when the pack
    doesn't have it (a new variable for the review)."""
    column = species_column(role, species_name)
    return column if column in _template_set() else f"{column}{UNRECOGNIZED_SUFFIX}"


def is_range(entry) -> bool:
    """A value printed as a range ('5-10 mM'): written as 'low:high' text in a '_range' column."""
    return bool(getattr(entry, "concentration_range", None))


def is_percent(entry) -> bool:
    """A value kept as printed (not converted to mM): a % ('per cent' too), or a ratio between products."""
    raw = entry.concentration_unit_raw or ""
    return "%" in raw or getattr(entry, "measure", "yield") == "ratio" or _spelled_percent(raw)


def _spelled_percent(unit: str) -> bool:
    """'per cent', 'percent', 'pct' -- % in words."""
    return bool(unit) and re.fullmatch(r"\s*(?:per\s*cent|percent|pct)\.?\s*", unit, re.IGNORECASE) is not None


def is_rate(entry) -> bool:
    """A rate of change of the species' concentration (hirakawa2025 Tables 2, 4):
    'sampled_<name>_rate_mM_hr', converted to mM/h."""
    return getattr(entry, "measure", "yield") == "rate"


RATE_UNIT = "mM/h"


def rate_value(entry) -> Optional[float]:
    """A rate in mM/h, or None if its unit can't be converted."""
    from parameter_extractor.units import to_column_unit
    if entry.concentration_value is None:
        return None
    c = to_column_unit(entry.concentration_value, entry.concentration_unit_raw or RATE_UNIT, RATE_UNIT)
    return c.value if c else None


# a % of a STARTING material left over, not a product yield (kim2017's "Recovered Nicotinamide (%)")
_RECOVERED_HEADER = re.compile(r"\b(recovered|recovery|unreacted|remaining|residual|left over|unconsumed)\b",
                               re.IGNORECASE)


# '<name>_avg_<unit>' for averaged values: 'sampled_Gly-Gly_aq_avg_mM'
_UNIT_SUFFIX = re.compile(r"(_(?:mM_hr|per_M_hr|per_hr|kJ_mol|mM|uM|%yield|%recovered|ratio|pct|mL_min|mL|uL|hr|h|min|sec|d|C|K|bar|MPa|g|mg|nm|rpm|nt|mer))$")


def _with_marker(column: str, marker: str, unit: str = "") -> str:
    """'_avg' / '_range' just before the column's unit: the dataset's own suffixes, else any unit slug the app reads
    ('crater_diameter_um' -> 'crater_diameter_range_um', 'speed_km_per_s' -> 'speed_range_km_per_s'; organics held-out
    set, 2026-11-09: the marker had gone after the unit)."""
    if _UNIT_SUFFIX.search(column):
        return _UNIT_SUFFIX.sub(marker + r"\1", column)
    if unit:                       # a stage parameter's own unit, also one the app doesn't convert ('kg/yr')
        from parameter_extractor.units import unit_slug
        slug = "_" + unit_slug(unit)
        if len(slug) > 1 and column.endswith(slug):
            return column[: -len(slug)] + marker + slug
    from parameter_extractor.ingestion.observations import unit_slug_suffix
    suffix = unit_slug_suffix(column)
    return column[: -len(suffix)] + marker + suffix if suffix else column + marker


def with_average(column: str) -> str:
    """The column for an AVERAGE of what `column` holds: '_avg' just before the unit."""
    if not column or re.search(r"(?:^|_)avg(?:_|$)", column):     # already says so ('avg_max_..._n', typed in)
        return column
    return _with_marker(column, "_avg")


# an axis title saying its values are logarithms: 'Log % yield', 'log [Gly]', 'log10(k)', 'ln k' -- not 'yield (log scale)'
_LOG_TITLE = re.compile(r"^\s*(?:log\s*10|log|lg)\b|\blog\s*10?\s*[\[(%]", re.IGNORECASE)
_LN_TITLE = re.compile(r"^\s*ln\b|\bln\s*[\[(]")
_LOG_SCALE = re.compile(r"\blog(?:arithmic)?\s+scale\b", re.IGNORECASE)


def log_base(axis) -> str:
    """'log10' / 'ln' when an axis's plotted values are logarithms (the user's digitizer choice, else the plan's
    `log_values`, else its title), '' otherwise."""
    label = getattr(axis, "label", "") or ""
    chosen = getattr(axis, "log_values_set", None)
    if chosen is False or (chosen is None and not getattr(axis, "log_values", False) and
                           (_LOG_SCALE.search(label) or not (_LOG_TITLE.search(label) or _LN_TITLE.search(label)))):
        return ""
    if chosen and getattr(axis, "log_base_set", "") in ("log10", "ln"):
        return axis.log_base_set
    return "ln" if _LN_TITLE.search(label) else "log10"


_SUPERSCRIPT = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")
# an axis title of a reciprocal: '1000/T (K-1)', '10^3/T', '10³ K/T', '1/T', '10^4 / T [K^-1]'
_RECIPROCAL_TITLE = re.compile(r"^\s*(1|10+|10\s*\^?\s*\{?(\d)\}?)\s*(?:K\s*)?/\s*T\b")


def reciprocal_of(axis) -> float:
    """k when an axis plots k / quantity (an Arrhenius plot's '1000/T'): the user's digitizer choice, else the axis
    title; 0 otherwise."""
    chosen = getattr(axis, "reciprocal_set", None)
    if chosen is not None:
        return float(chosen) if chosen and chosen > 0 else 0.0
    m = _RECIPROCAL_TITLE.match((getattr(axis, "label", "") or "").translate(_SUPERSCRIPT))
    if not m:
        return 0.0
    if m.group(2):
        return 10.0 ** int(m.group(2))
    return float(m.group(1))


def from_reciprocal(value: float, k: float, column: str = "") -> Optional[float]:
    """The quantity a reciprocal axis plots (k / value), in kelvin -- or in °C for a temperature column in °C
    ('..._temperature_C'); None for 0."""
    if not value:
        return None
    q = k / value
    if re.search(r"temperature.*_C$", column or ""):
        q -= 273.15
    return q


def with_log(column: str, base: str = "log10") -> str:
    """The column for the LOGARITHMS of what `column` holds: '_log10' (or '_ln') just before the unit
    ('sampled_Gly-Gly_aq_%yield' -> 'sampled_Gly-Gly_aq_log10_%yield')."""
    if not column or re.search(r"(?:^|_)(?:log10|ln)(?:_|$)", column):
        return column
    return _with_marker(column, "_" + base)


def without_log(column: str) -> str:
    return re.sub(r"_(?:log10|ln)(?=_|$)", "", column, count=1)


def with_range(column: str, unit: str = "") -> str:
    """The column for a RANGE of what `column` holds: '_range' just before the unit
    ('solid_material_mass_g' -> 'solid_material_mass_range_g'); the cell holds 'low:high'."""
    if not column or "_range_" in column or column.endswith("_range"):
        return column
    return _with_marker(column, "_range", unit)


def without_range(column: str) -> str:
    """'solid_material_mass_range_g' -> 'solid_material_mass_g'."""
    return column.removesuffix("_range") if column.endswith("_range") else column.replace("_range_", "_", 1)


def percent_suffix(entry) -> str:
    """'%recovered' for recovered / unreacted starting material (the model's `meas`, or a column header
    that says so -- older answers), else '%yield'."""
    header = re.search(r"\bcolumn\s+(.+)$", getattr(entry, "source", "") or "")
    if getattr(entry, "measure", "yield") == "ratio":
        return "ratio"                     # tapiero1971's 'ribo : arabino' (II : III)
    recovered = (getattr(entry, "measure", "yield") == "recovered"
                 or bool(header and _RECOVERED_HEADER.search(header.group(1))))
    return "%recovered" if recovered else "%yield"


_BASE_REGISTRY: dict = {}


def base_registry():
    """The active pack's template columns only (no local additions)."""
    from parameter_extractor.packs import current
    from parameter_extractor.registry import VariableRegistry
    pack_id = current().id
    if pack_id not in _BASE_REGISTRY:
        _BASE_REGISTRY[pack_id] = VariableRegistry(None)
    return _BASE_REGISTRY[pack_id]


def species_alias_name(entry) -> str:
    """How the registry remembers a species value: role and % vs concentration
    matter ("initial RbCl" and "sampled RbCl %" are different variables), and so does an average."""
    avg = (" avg" if getattr(entry, "average", False) else "") + (" range" if is_range(entry) else "")
    if entry.role == "sampled" and is_percent(entry):
        return f"{_column_role(entry)} {entry.name}{avg} " + {"%yield": "%", "%recovered": "% recovered"}.get(
            percent_suffix(entry), percent_suffix(entry))
    if is_percent(entry):
        return f"{_column_role(entry)} {entry.name}{avg} %"
    if (printed := printed_measure(entry)):
        return f"{_column_role(entry)} {entry.name}{avg} ({entry.concentration_unit_raw.strip()})"
    return f"{_column_role(entry)} {entry.name}{avg}"


def _column_role(entry) -> str:
    """Column prefix: initial / sampled, or stock for a stock-solution concentration
    (stock_<name>_aq_mM -- not a template column; known wherever the species'
    initial column is, see VariableRegistry.is_known_column)."""
    if getattr(entry, "calculated", False):
        return "calculated"                   # a value the paper calculated or modelled
    return "stock" if getattr(entry, "concentration_basis", "mixture") == "stock" else entry.role


_TOTAL_PEPTIDES = re.compile(r"\btotal\b.*\bpeptides?\b", re.IGNORECASE)
# all oligomers of a nucleic acid together ('RNA oligomers', 'total oligomer yield', 'oligomerization yield', 'DNA
# oligomers') -- not one length ('4mer_A')
_TOTAL_OLIGOMERS = re.compile(r"^(?:(?:total|all|rna|dna|nucleic acid)\s+)*(?:oligomers?|oligonucleotides?|"
                              r"oligomeri[sz]ation(?:\s+yield)?|oligomer\s+yield|polymers?)(?:\s+yield)?$", re.IGNORECASE)
TOTAL_OLIGOMERS_COLUMN = "total_sampled_oligomers_yield"
MAX_OLIGOMER_COLUMN = "max_oligomer_length_nt"


def column_for_solute(entry, registry=None) -> Optional[str]:
    """The column an extracted value belongs in -- a template column, or one the
    user accepted earlier (local registry: column or alias) -- or None, making
    it a new variable that stays out of the CSV until the user accepts it (see
    ingestion/new_variables.py). Percent yields go to sampled_<name>_%yield."""
    registry = registry or base_registry()
    alias = registry.column_for("species", species_alias_name(entry))
    if alias:
        return alias
    if entry.role == "sampled" and is_percent(entry) and _TOTAL_PEPTIDES.search(entry.name) \
            and not getattr(entry, "calculated", False):
        return "total_sampled_peptides_yield"      # "Total Gly in peptides", "total peptide yield"
    if entry.role == "sampled" and (is_percent(entry) or getattr(entry, "detection", "") == DETECTED) \
            and _TOTAL_OLIGOMERS.match(entry.name.strip()) and not getattr(entry, "average", False) \
            and not getattr(entry, "calculated", False):
        return TOTAL_OLIGOMERS_COLUMN               # "RNA oligomers" (caimi2025's oligomerization yield)
    if _column_role(entry) == "stock":         # follows wherever the starting concentration was mapped
        initial = registry.column_for("species", f"initial {entry.name}")
        if initial and initial.startswith("initial_") and registry.is_known_column("stock_" + initial[8:]):
            return "stock_" + initial[8:]
    candidates = (_species_column_of(entry),)
    if getattr(entry, "average", False):
        candidates = tuple(with_average(c) for c in candidates)
    if is_range(entry):
        candidates = tuple(with_range(c) for c in candidates)
    return next((c for c in candidates if registry.is_known_column(c)), None)


def unit_token(unit: str) -> str:
    """A printed unit as a column slot (units.unit_slug): 'molecules per joule' -> 'molecules_per_J'."""
    from parameter_extractor.units import unit_slug
    return unit_slug(unit)


def printed_measure(entry) -> Optional[str]:
    """A compound value kept in the unit it's printed in -- one the app can't put in mM (molecules per joule, an
    amount without a reaction volume, mg/mL without a molar mass): 'molecules_per_joule'. Such values were dropped
    without a trace before (organics test set); now they go to the review in their own column."""
    if entry.concentration_value is None or entry.concentration_mM is not None:
        return None
    if is_rate(entry) or is_range(entry) or getattr(entry, "measure", "yield") == "ratio":
        return None
    unit = (entry.concentration_unit_raw or "").strip()
    if not unit or "%" in unit or _spelled_percent(unit):
        return None
    from parameter_extractor.units import _UNITS, canonical_unit
    known = canonical_unit(unit)
    if _UNITS.get(known or "", ("",))[0] == "concentration":
        return None                     # converted to mM by normalize_chemistry
    # a unit the app knows in the app's spelling ('mmole' -> mmol, 'umoles' -> umol, 'ml' -> mL), on the printed
    # value's own scale; so the same unit gives the same column, and one in another unit converts (the review)
    return unit_token(known or unit) or None


def _measure_of(entry) -> str:
    if is_rate(entry):
        return "rate_mM_hr"
    if entry.role == "sampled" and is_percent(entry):
        return percent_suffix(entry)
    if is_percent(entry):
        return "pct"           # a starting composition in % (vol%, mol%, wt%): not a concentration in mM
    return printed_measure(entry) or "mM"


def _species_column_of(entry) -> str:
    """The column of an entry's value, without average / range markers."""
    role = "sampled" if is_rate(entry) and not getattr(entry, "calculated", False) else _column_role(entry)
    return species_column(role, entry.name, getattr(entry, "phase", "aq"), _measure_of(entry))


def set_row_value(row: ExtractedRow, column: str, value, source: Optional[CellSource] = None) -> None:
    """Write a value into any column of a row: a dedicated field if the row has
    one, a concentration column, or `extra` (other template / accepted columns)."""
    column = current_column_name(column)
    if source is not None:
        row.provenance[column] = source
    field = _FIELD_FOR_TEMPLATE.get(column, column)
    if field in ExtractedRow.model_fields and field not in _NOT_VALUE_FIELDS:
        setattr(row, field, value)
    elif column.endswith("_mM") and isinstance(value, (int, float)):
        row.species_mM[column] = value
    else:
        row.extra[column] = value


_NOT_VALUE_FIELDS = {"full_id", "set_id", "sample_id", "row_type", "set_type", "entry_number", "paper_doi",
                     "paper_title", "authors", "year_published", "journal_published",
                     "species_mM", "extra", "source_notes", "extraction_confidence"}


def column_safe_name(name: str) -> str:
    """A species name usable inside a column name: whitespace/commas/quotes -> '_'
    ("cytidine 2'-phosphate" -> "cytidine_2'-phosphate"); primes etc. are kept,
    since they matter chemically (2'- vs 5'-phosphate)."""
    name = re.sub(r"\s+:\s+", " to ", name.strip())        # a ratio 'II : III' -> 'II_to_III' (2':3' stays)
    return re.sub(r'[\s,;"]+', "_", name).strip("_")


def is_peptide_column(column: str) -> bool:
    from parameter_extractor.registry import is_peptide_column as check
    return check(column)


def is_oligonucleotide_column(column: str) -> bool:
    from parameter_extractor.registry import is_oligonucleotide_column as check
    return check(column)


def proposed_column_for_solute(entry) -> str:
    """What the column would be called if this new variable were accepted."""
    column = _proposed_column(entry)
    column = with_average(column) if getattr(entry, "average", False) else column
    return with_range(column) if is_range(entry) else column


def _proposed_column(entry) -> str:
    return _species_column_of(entry)


DETECTED = "detected"          # a result the paper names without an amount (calculators/amounts.py)


def _solute_value(entry):
    if is_range(entry):
        return entry.concentration_range
    if is_rate(entry):
        return rate_value(entry)
    value = entry.concentration_value if (is_percent(entry) or printed_measure(entry)) else entry.concentration_mM
    if value is None and entry.role == "sampled" and getattr(entry, "detection", "") == "detected":
        return DETECTED
    return value


# rows that aren't the paper's own experiments (the row plan's `rk`)
RESULT_TYPE = "result_type"
RESULT_TYPES = {"field_sample": "field sample", "model": "model"}

ERROR_SUFFIXES = ("_err_plus", "_err_minus")   # the prebiotic pack's uncertainty columns (as its conditions step's)
LIMIT_SUFFIX = "_lim"                           # its limit flag: 1 an upper limit ('<'), -1 a lower one ('>')


def error_cells(entry, column: str) -> dict:
    """{column_err_plus: x, column_err_minus: -y} for a value with an uncertainty, in the column's unit (the same
    conversion as the value: mM from the printed unit, % as printed); {} without one."""
    plus, minus = getattr(entry, "err_plus", 0.0) or 0.0, getattr(entry, "err_minus", 0.0) or 0.0
    limit = {"upper": 1, "lower": -1}.get(getattr(entry, "limit", "") or "")
    if entry.concentration_value is None or is_range(entry):
        return {}
    if limit:                       # '<0.2': the bound is the value, '<column>_lim' says it's a limit
        return {column + LIMIT_SUFFIX: limit, **(error_cells(entry.model_copy(update={"limit": ""}), column)
                                                 if hasattr(entry, "model_copy") else {})}
    if not (plus or minus) or entry.concentration_value == 0:
        return {}
    if is_percent(entry) or getattr(entry, "measure", "yield") == "ratio":
        factor = 1.0
    elif is_rate(entry):
        converted = rate_value(entry)
        if converted is None:
            return {}
        factor = converted / entry.concentration_value
    elif entry.concentration_mM is not None:
        factor = entry.concentration_mM / entry.concentration_value
    else:
        return {}
    from parameter_extractor.units import _tidy
    out = {}
    if plus:
        out[column + ERROR_SUFFIXES[0]] = _tidy(abs(plus) * factor)
    if minus:
        out[column + ERROR_SUFFIXES[1]] = -_tidy(abs(minus) * factor)
    return out


def _lowest_confidence(entries) -> Optional[str]:
    levels = [s.confidence for s in entries]
    return min(levels, key=CONFIDENCE_ORDER.index) if levels else None




def _from_extracted(field, origin: str = "methodology") -> CellSource:
    return CellSource(origin=origin, quote=field.quote or "", source=field.source or "",
                      confidence=field.confidence)


def _from_solute(s) -> CellSource:
    source = s.source or ""
    if s.conversion_note:
        source = f"{source} [{s.conversion_note}]" if source else s.conversion_note
    if getattr(s, "identified_by", ""):
        source = f"{source} [identified from: {s.identified_by}]"
    return CellSource(origin="calculated" if s.derived else "chemistry", quote=s.quote or "", source=source,
                      confidence=s.confidence)


_METHOD_COLUMNS = {   # template column -> Methodology field
    "experiment_type": "experiment_type", "solution_type": "solution_type",
    "vessel_material": "vessel_material", "solvent_name": "solvent_name",
    "analysis_method": "analysis_method", "headspace_gas_name": "headspace_gas",
    "initial_pressure_bar": "initial_pressure_bar", "initial_temperature_C": "initial_temperature_C",
    "sampled_temperature_C": "sampled_temperature_C",
}


def build_rows(
    metadata: PaperMetadata,
    structure: StructurePlan,
    methodology: Methodology,
    chemistry: ChemistryExtraction,
    paper_prefix: str,
    drop_below: Optional[str] = settings.CONFIDENCE_DROP_BELOW,
    registry=None,
    wet_dry=None,
    optional=None,
) -> List[ExtractedRow]:
    """`drop_below`: values whose confidence ranks below this are left blank
    (None = keep everything). They're still reported by the plausibility checks."""
    rows: List[ExtractedRow] = []

    def _kept(confidence: Optional[str]) -> bool:
        return not confidence_below(confidence, drop_below)

    def _method_value(field):
        """A paper-wide methodology value, unless it's below the drop threshold."""
        return field.value if _kept(field.confidence) else None

    # species constant across the whole paper (set_label is None) -- minus any
    # that also appear per-set, which are left out and flagged instead (see
    # ChemistryExtraction.ambiguous_paper_wide_species)
    ambiguous = chemistry.ambiguous_paper_wide_species()
    constant_species = {
        s.variable: s for s in chemistry.solutes
        if s.set_label is None and s.role == "initial" and s.variable not in ambiguous
        and _kept(s.confidence)
    }

    # optional stages' values per set (stages/optional.py: '' = every set the stage concerns,
    # set-specific wins; assumed values never written -- offered in the review)
    from parameter_extractor.stages.optional import optional_results, optional_values
    stage_values = [(spec, optional_values(spec, result, structure))
                    for spec, result in optional_results(optional, wet_dry)]

    from parameter_extractor import row_types
    types = row_types.of_pack()
    entry_number = 0
    has_experiments = any(getattr(p, "result_kind", "experiment") == "experiment" for p in structure.experiment_sets)
    for set_idx, pset in enumerate(structure.experiment_sets, start=1):
        set_id = f"{paper_prefix}{set_idx:03d}"
        # field samples / model values next to experiments (result_type): the paper-wide conditions and
        # starting compounds describe the experiments -- only the set's own values reach these rows
        apart = has_experiments and getattr(pset, "result_kind", "experiment") != "experiment"
        paper_wide = (lambda field: None) if apart else _method_value
        # initial species for the whole set; ones with a sample_label (a starting
        # concentration that differs per sample, e.g. truman2024's Table 2) are applied
        # per sample below -- keying them by name here would let the last one win
        conflicting = {name for (label, name) in chemistry.conflicting_set_species() if label == pset.set_label}
        set_species = {
            s.variable: s for s in chemistry.solutes
            if s.set_label == pset.set_label and s.role == "initial" and _kept(s.confidence)
            and not s.sample_label and s.variable not in conflicting
        }
        per_sample_initial = [
            s for s in chemistry.solutes
            if s.set_label == pset.set_label and s.role == "initial" and _kept(s.confidence)
            and s.sample_label
        ]
        merged_species = {**({} if apart else constant_species), **set_species}
        species_mM, species_prov = {}, {}
        range_cells = {}                       # starting concentrations printed as ranges: 'low:high' text
        for s in merged_species.values():
            if s.concentration_mM is not None and (col := column_for_solute(s, registry)):
                species_mM[col] = s.concentration_mM
                species_prov[col] = _from_solute(s)
                range_cells.update(error_cells(s, col))
            elif is_range(s) and (col := column_for_solute(s, registry)):
                range_cells[col] = s.concentration_range
                species_prov[col] = _from_solute(s)
            elif (value := _solute_value(s)) is not None and (col := column_for_solute(s, registry)):
                range_cells[col] = value          # (a % composition, a value in its printed unit)
                species_prov[col] = _from_solute(s)

        sampled_for_set = [
            s for s in chemistry.solutes
            if s.set_label == pset.set_label and s.role == "sampled"
        ]

        override = methodology.overrides_for(pset.set_label)

        for sample_idx, sample in enumerate(pset.samples, start=1):
            entry_number += 1
            sample_id = f"{sample_idx:03d}"
            full_id = f"{set_id}{sample_id}"

            # a set's AVERAGE given without a sample (individual runs in the set) goes on
            # each of its rows, in the '_avg' column
            sampled_here = [s for s in sampled_for_set if s.sample_label == sample.sample_label
                            or (not s.sample_label and getattr(s, "average", False))]
            sampled_kept = [s for s in sampled_here if _kept(s.confidence)]
            sampled_mM, extra, prov = {}, dict(range_cells), dict(species_prov)
            row_species = dict(species_mM)
            for s in per_sample_initial:
                if s.sample_label != sample.sample_label or not (col := column_for_solute(s, registry)):
                    continue
                if s.concentration_mM is not None:
                    row_species[col] = s.concentration_mM
                    prov[col] = _from_solute(s)
                    extra.update(error_cells(s, col))
                elif is_range(s):
                    extra[col] = s.concentration_range
                    prov[col] = _from_solute(s)
                elif (value := _solute_value(s)) is not None:
                    extra[col] = value
                    prov[col] = _from_solute(s)
            for s in sampled_kept:
                col, value = column_for_solute(s, registry), _solute_value(s)
                if col is None or value is None:
                    continue
                prov[col] = _from_solute(s)
                if not isinstance(value, str):
                    extra.update(error_cells(s, col))
                if isinstance(value, str):              # 'detected': text, in extra (wins over a field)
                    extra[col] = value
                elif col.endswith("_mM"):
                    sampled_mM[col] = value
                else:
                    extra[col] = value

            meta_src = CellSource(origin="metadata", source=metadata.source)
            for col in ("paper_DOI", "paper_title", "year_published", "journal_published"):
                prov[col] = meta_src
            if metadata.authors:
                prov["author_list"] = meta_src
            if metadata.doi_source == "crossref_api":
                prov["paper_DOI"] = CellSource(origin="CrossRef", source=metadata.doi_note or "",
                                               quote=metadata.doi_match_title or "")
            for col, fname in _METHOD_COLUMNS.items():
                prov[col] = _from_extracted(getattr(methodology, fname))
            if "initial_pH" in override:            # no dedicated field: template column via extra
                extra["initial_pH"] = override["initial_pH"]
            elif paper_wide(methodology.initial_pH) is not None:
                extra["initial_pH"] = paper_wide(methodology.initial_pH)
                prov["initial_pH"] = _from_extracted(methodology.initial_pH)
            for fname, o in methodology.override_details(pset.set_label).items():
                prov[fname] = CellSource(
                    origin="methodology (per set)" + (", derived" if o.basis == "derived" else ""),
                    source=o.source or pset.source_table_or_section,
                    quote=o.quote,       # never the set summary: that's the model's wording, not the paper's
                    confidence=o.confidence)
            structure_src = CellSource(origin="structure", source=sample.source)
            prov["set_type"] = CellSource(origin="structure", source=pset.source_table_or_section)
            prov["duration_hr"] = structure_src
            duration = sample.duration_hr
            high = getattr(sample, "duration_hr_high", None)
            if duration is not None and high is not None and high > duration:   # '3-7 days'
                from parameter_extractor.units import format_range
                extra["duration_range_hr"] = format_range(duration, high)
                prov["duration_range_hr"] = structure_src
                duration = None
            stage_cells = {}                     # written after the row exists: some have dedicated fields
            for spec, values in stage_values:
                # whole-set values first, so a value for this sample (row) wins
                for (label, sample_label, param), v in sorted(values.items(), key=lambda kv: bool(kv[0][1])):
                    if (label == pset.set_label and sample_label in ("", sample.sample_label)
                            and _kept(v.confidence)):
                        stage_cells[param] = (v.value, CellSource(
                            origin=spec.origin_label + (", derived" if v.basis == "derived" else ""),
                            quote=v.quote, confidence=v.confidence,
                            source=v.source + (f" [{v.note}]" if v.note else "")))
            extra[DATA_LOCATION] = location(sample.source, pset.source_table_or_section)
            prov[DATA_LOCATION] = CellSource(origin="structure", source=sample.source or pset.source_table_or_section)
            # every row's kind (row_types.py): its set's `rt` in a pack with several, else the pack's one
            extra[row_types.COLUMN] = row_types.name_for(getattr(pset, "row_type", ""), types)
            prov[row_types.COLUMN] = CellSource(origin="structure", source=pset.source_table_or_section)
            run = (getattr(sample, "run", "") or "").strip()
            if run:                     # one of several experiments in its set, each sampled more than once (step 4)
                extra[RUN_COLUMN] = run
                prov[RUN_COLUMN] = CellSource(origin="structure", source=pset.source_table_or_section)
            kind = getattr(pset, "result_kind", "experiment")
            if kind != "experiment":
                extra[RESULT_TYPE] = RESULT_TYPES[kind]
                prov[RESULT_TYPE] = CellSource(origin="structure", source=pset.source_table_or_section)
            if pset.data_source:
                prov["original_data_reference"] = CellSource(
                    origin="structure (data reproduced from another publication)",
                    source=pset.source_table_or_section)

            rows.append(ExtractedRow(
                provenance=prov,
                full_id=full_id, set_id=set_id, sample_id=sample_id,
                set_type=pset.set_type, entry_number=entry_number,
                paper_doi=metadata.paper_doi, paper_title=metadata.paper_title,
                authors=metadata.authors, year_published=metadata.year_published,
                journal_published=metadata.journal_published,
                experiment_type=paper_wide(methodology.experiment_type) or "",
                solution_type=paper_wide(methodology.solution_type) or "",
                duration_hr=duration,
                vessel_material=paper_wide(methodology.vessel_material),
                solvent_name=paper_wide(methodology.solvent_name),
                analysis_method=_method_value(methodology.analysis_method),     # how every sample was measured
                headspace_gas=paper_wide(methodology.headspace_gas),
                initial_temperature_C=override.get(
                    "initial_temperature_C", paper_wide(methodology.initial_temperature_C)),
                initial_pressure_bar=override.get("initial_pressure_bar",
                                                  paper_wide(methodology.initial_pressure_bar)),
                sampled_temperature_C=override.get(
                    "sampled_temperature_C", paper_wide(methodology.sampled_temperature_C)),
                species_mM={**row_species, **sampled_mM},
                extra=extra,
                # lowest confidence among this row's MEASURED values, including any
                # dropped by drop_below, so check_row still flags them
                extraction_confidence=_lowest_confidence(sampled_here),
                source_notes=f"set: {pset.varying_condition_summary}; sample source: {sample.source}",
                original_data_reference=pset.data_source or None,
            ))
            for param, (value, src) in stage_cells.items():
                set_row_value(rows[-1], param, value, src)

    return rows


# ExtractedRow field -> template column, where the names differ (Python field
# names can't contain '%'). Every other field already uses the template's name.
FIELD_TO_TEMPLATE = {
    "paper_doi": "paper_DOI",
    "headspace_gas": "headspace_gas_name",
}
_FIELD_FOR_TEMPLATE = {col: field for field, col in FIELD_TO_TEMPLATE.items()}
# every author in one column (was author1..author7): "; " between names, so
# the list splits cleanly and a name can be searched for
AUTHOR_SEPARATOR = "; "
def row_to_template_dict(row: ExtractedRow) -> dict:
    """{template column: value} for one row, using the template's own names."""
    data = row.model_dump(exclude={"species_mM", "extra", "authors", "provenance"})
    out = {FIELD_TO_TEMPLATE.get(k, k): v for k, v in data.items()}
    if not out.get("year_published"):
        out["year_published"] = None            # 0 = the paper doesn't print its year (metadata prompt)
    authors = [a.replace(AUTHOR_SEPARATOR, ", ").strip() for a in row.authors if a and a.strip()]
    if authors:
        out["author_list"] = AUTHOR_SEPARATOR.join(authors)
    out.update(row.species_mM)
    out.update(row.extra)
    return out


# What each set varies (calculators/set_variables.py), next to the row ids.
# Which run of its set a row belongs to (the row plan's `run`: several experiments in one set, each sampled more than
# once -- Huber1998's runs 13-24, each at 1 d and 4 d): next to the ids, empty for most papers.
RUN_COLUMN = "run"
SET_COLUMNS = [RUN_COLUMN, "set_independent_variable", "set_independent_value"]
# Not template columns: our provenance, always last (the optional one only when filled).
PROVENANCE_COLUMNS = ["yield_below_threshold_note", "source_notes", "extraction_confidence"]
OPTIONAL_PROVENANCE_COLUMNS = ["original_data_reference"]


def ordered_columns(present: set, column_categories: Optional[dict] = None, registry=None) -> List[str]:
    """The pack's template columns (all of them, empty ones too, so every paper's CSV has the same columns),
    the app's standard columns that are filled, any other filled columns (accepted in review) and our
    provenance columns -- in the order of column_order.py: row identifiers, then
    one block per variable category (metadata, methodology, conditions, ..., starting species, products,
    other), provenance last. `column_categories`: the categories this run's review accepted columns under."""
    from parameter_extractor.column_order import ColumnOrder
    from parameter_extractor.registry import standard_columns
    provenance = set(PROVENANCE_COLUMNS) | set(OPTIONAL_PROVENANCE_COLUMNS)
    standard = [c for c in standard_columns() if c in present]
    extras = sorted(c for c in present
                    if c not in _template_set() and c not in provenance and c not in standard)
    optional = [c for c in OPTIONAL_PROVENANCE_COLUMNS if c in present]
    # what each set varies (calculators/set_variables.py): in every dataset with starting conditions, empty or not, so
    # every paper's CSV has the same Row block (not in datasets without any, e.g. exoplanets)
    has_conditions = any(c.startswith("initial_") or c == "duration_hr" for c in present)
    row_columns = [c for c in SET_COLUMNS if has_conditions and c not in standard and c not in extras]
    columns = template_columns() + row_columns + standard + extras + PROVENANCE_COLUMNS + optional
    return ColumnOrder(chosen=column_categories, registry=registry).ordered(columns)


def write_template_csv(records: List[dict], out_path: Path, column_categories: Optional[dict] = None,
                       registry=None) -> None:
    """Ordered with the default compound names (template places kept), then written with each compound's ACTIVE
    name (compound_names.py; only when the user chose one)."""
    from parameter_extractor.compound_names import renames_for
    present = {k for r in records for k, v in r.items() if v not in (None, "")}
    header = ordered_columns(present, column_categories, registry)
    renames = renames_for(header, registry)
    write_template_csv.header = [renames.get(c, c) for c in header]   # for the column list written next to it
    write_template_csv.renames = renames
    with open(out_path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(write_template_csv.header)
        for r in records:
            writer.writerow(["" if r.get(c) is None else r.get(c) for c in header])


def write_csv(rows: List[ExtractedRow], out_path: Path, column_categories: Optional[dict] = None,
              registry=None) -> None:
    """The dataset CSV, with PaperDataTemplate.xlsx's column names and order --
    generated from the long-format record (ingestion/observations.py), the
    run's canonical data."""
    from parameter_extractor.ingestion.observations import observations_to_records, rows_to_observations
    write_template_csv(observations_to_records(rows_to_observations(rows)), out_path, column_categories, registry)
