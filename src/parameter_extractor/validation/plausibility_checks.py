"""
Cheap, always-on sanity checks -- these don't require a gold-standard answer
key, just physical/chemical plausibility and the model's own confidence.
Distinct from gold_standard_eval.py (which DOES require a known-correct answer
and is toggled off until that exists). Returns Flag objects; never raises or
silently corrects a value.

Flags are structured (kind / message / quote / source) rather than bare
strings so a front end can group, sort and highlight them; `message` alone is
still a complete human-readable sentence.
"""
from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, replace
from typing import Union, Dict, List, Literal, Optional

from parameter_extractor.config import settings
from parameter_extractor.schemas.chemistry import ChemistryExtraction
from parameter_extractor.schemas.common import confidence_below
from parameter_extractor.schemas.methodology import Methodology
from parameter_extractor.schemas.row_schema import ExtractedRow

FlagKind = Literal["out_of_range", "low_confidence", "ambiguous_paper_wide_species",
                   "possible_duplicate", "figure_problem", "new_variable",
                   "term_not_found", "cited_data", "conflicting_values",
                   "assumed_value", "unit_conversion", "derived_value", "lookup_unavailable",
                   "not_calculated", "concentration_not_stated", "duplicate_removed",
                   "reference_differs", "not_in_reference", "reference_not_extracted",
                   "reference_match", "reference_filled", "fit_model", "multimodal",
                   "other_estimates", "assumed_default", "no_results",
                   "identity_not_quoted", "paper_source", "value_range", "reused_answer",
                   "table_check", "table_not_found", "quote_unrelated", "no_starting_composition",
                   "assumed_shared", "method_differs", "set_gap", "for_solution", "plan_mismatch", "plan_merged", "paper_summary", "summary_mixed",
                   "set_no_values",
                   "local_model", "other_assistant",
                   # value checks against the paper's structure (calculators/value_checks.py)
                   "label_compound", "repeated_result", "table_compound", "figure_axis", "figure_series"]


@dataclass
class Flag:
    kind: FlagKind
    message: str
    quote: Optional[str] = None
    source: Optional[str] = None
    # set by validation/quotes.py: quote text NOT found word for word in the paper (the
    # model's own wording, or read from a table image), kept apart from real quotes
    unverified_quote: Optional[str] = None
    table_image_quote: Optional[str] = None   # transcribed by the model from a table sent as an image
    model_note: Optional[str] = None          # the model's explanation (e.g. how a value was derived)
    page: Optional[Union[int, str]] = None   # 'S5': a page of the supplementary information                # page of the quote / table (validation/quotes.py)
    # a note rather than a doubt (the Flagged values window was clogged with them): set where the
    # flag is made, from facts -- a step's 'medium' (not 'low') confidence; passes that disagreed but a majority
    # agreed. Kept and listed in Things to check like any flag; the Flagged values window shows them on request.
    minor: bool = False
    # the flag profile in use hides this kind (flag_settings.py): kept in the file, not listed; None = shown
    hidden: Optional[bool] = None

    def __post_init__(self):
        from parameter_extractor.schemas.common import NOTE_MAX_CHARS, QUOTE_MAX_CHARS, QUOTE_SEPARATOR_SAFE, capped
        if self.quote:                          # each part of a grouped quote kept short
            self.quote = QUOTE_SEPARATOR_SAFE.join(capped(q, QUOTE_MAX_CHARS)
                                                   for q in self.quote.split(QUOTE_SEPARATOR_SAFE))
        if self.model_note:
            self.model_note = capped(self.model_note, NOTE_MAX_CHARS)

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None}

    def __str__(self) -> str:
        return self.message


_METHOD_FIELDS = (
    "experiment_type", "solution_type", "vessel_material", "solvent_name", "analysis_method",
    "headspace_gas", "initial_pressure_bar", "initial_temperature_C", "sampled_temperature_C",
    "initial_pH",
)


def _drop_suffix(confidence, drop_below) -> str:
    if confidence_below(confidence, drop_below):
        return f" -- left BLANK in the CSV (values below '{drop_below}' are dropped)"
    return ""


_LOG_PERCENT = {"log10": (math.log10(100.0), "log10(100%) = 2"), "ln": (math.log(100.0), "ln(100%) = 4.61")}


def percent_problem(column: str, val) -> Optional[str]:
    """Why a % yield / % recovered value can't be right, or None. A plain percentage lies in 0-100; a logarithm of one
    (a '_log10_' / '_ln_' column) is negative for anything under 1 % and can't exceed the log of 100 %."""
    if not column.endswith(("_%yield", "_%recovered")) or not isinstance(val, (int, float)) or isinstance(val, bool):
        return None
    log = re.search(r"_(log10|ln)_", column)
    if log:
        top, words = _LOG_PERCENT[log.group(1)]
        return f"{column}={val} is above {words}, the log of a 100% {column.rsplit('%', 1)[1]}." \
            if val > top + 1e-9 else None
    return None if 0 <= val <= 100 else f"{column}={val} is outside 0-100%."


_OLD_PERCENT = re.compile(r"^(\S+_%(?:yield|recovered))=(\S+) is outside 0-100%\.$")


def recheck_saved(flags: List["Flag"]) -> List["Flag"]:
    """Flags read back from an older run, with its out_of_range % flags checked again by today's rule (a log column's
    negative values were once flagged as outside 0-100 %): dropped where the value is fine, reworded where it isn't.
    The run's file is left as it was."""
    out = []
    for f in flags:
        m = _OLD_PERCENT.match(f.message or "") if f.kind == "out_of_range" else None
        if m and re.search(r"_(?:log10|ln)_", m.group(1)):
            try:
                problem = percent_problem(m.group(1), float(m.group(2)))
            except ValueError:
                problem = f.message
            if problem is None:
                continue
            f = replace(f, message=problem)
        out.append(f)
    return out


def check_row(
    row: ExtractedRow,
    flag_below: Optional[str] = settings.CONFIDENCE_FLAG_BELOW,
    drop_below: Optional[str] = settings.CONFIDENCE_DROP_BELOW,
) -> List[Flag]:
    flags: List[Flag] = []
    out_of_range = lambda msg: flags.append(Flag("out_of_range", msg))
    from parameter_extractor.flag_settings import condition     # the flag profile's range (-20 to 400 °C built in)
    low, high = condition("out_of_range.temperature_min"), condition("out_of_range.temperature_max")

    if row.initial_temperature_C is not None and not (low <= row.initial_temperature_C <= high):
        out_of_range(f"initial_temperature_C={row.initial_temperature_C} is outside a plausible "
                     f"range for an aqueous-phase prebiotic experiment -- check extraction.")

    if row.sampled_temperature_C is not None and not (low <= row.sampled_temperature_C <= high):
        out_of_range(f"sampled_temperature_C={row.sampled_temperature_C} is outside a plausible range.")

    if row.initial_pressure_bar is not None and row.initial_pressure_bar < 0:
        out_of_range("initial_pressure_bar is negative -- not physically possible.")

    for column, val in row.extra.items():            # every compound's % yield / % recovered
        problem = percent_problem(column, val)
        if problem:
            out_of_range(problem)

    for name, conc in row.species_mM.items():
        if conc is not None and conc < 0:
            out_of_range(f"{name}={conc} mM is negative -- not physically possible.")

    if row.duration_hr is not None and row.duration_hr < 0:
        out_of_range("duration_hr is negative.")

    if row.extraction_confidence and confidence_below(row.extraction_confidence, flag_below):
        flags.append(Flag("low_confidence",
                          f"lowest confidence among this row's measured values is "
                          f"'{row.extraction_confidence}' -- verify against the paper"
                          f"{_drop_suffix(row.extraction_confidence, drop_below)}."))

    return flags


# Pure water is 55.5 M: no compound dissolved in water is more concentrated (Bujdak1994: a header's
# 'c(gly)/mmol' read as an amount gave 10 mmol / 1 mL = 10,000 mM up to 1,000,000 mM, for glycine printed as 0.01-1 M).
# Over 1,436 saved datasets only that paper's wrong values exceed even 20 M.
MAX_AQUEOUS_MM = 55_500.0
_AQUEOUS = re.compile(r"^(?:initial|stock|sampled|calculated)_(.+?)_aq_(?:(?:range|avg)_)*mM$")
_WATER_NAMES = {"H2O", "D2O", "water"}
_FROM_AMOUNT = "reaction volume"          # how calculators/amounts.py names a value it calculated, in its provenance


def check_concentrations(rows: List[ExtractedRow]) -> List[Flag]:
    """One flag per column holding a concentration in water that can't exist. Values of the column calculated the same
    way (from an amount and the reaction volume) are named with it: the same reading made them, so they are probably
    off by the same factor even where they are possible by themselves. Values are never changed."""
    cells: Dict[str, List[tuple]] = {}                       # column -> [(row id, highest mM, from an amount)]
    for row in rows:
        for column, value in {**row.extra, **row.species_mM}.items():
            m = _AQUEOUS.match(column)
            if not m or m.group(1) in _WATER_NAMES:
                continue
            try:
                highest = max(float(x) for x in str(value).split(":"))
            except ValueError:                               # 'detected', ''
                continue
            src = row.provenance.get(column)
            cells.setdefault(column, []).append((row.full_id, highest, bool(src) and _FROM_AMOUNT in src.source))
    flags = []
    for column, found in cells.items():
        from parameter_extractor.flag_settings import condition
        limit = condition("out_of_range.max_aqueous_mM")      # MAX_AQUEOUS_MM built in
        over = [c for c in found if c[1] > limit]
        if not over:
            continue
        also = [c for c in found if c not in over and c[2]] if any(c[2] for c in over) else []
        message = (f"{column}: {len(over)} value(s) up to {max(c[1] for c in over):g} mM -- more than pure water's "
                   f"55.5 M, so not possible in solution. A unit or an amount was probably misread: check it against "
                   f"the paper.")
        if also:
            message += (f" {len(also)} more value(s) of this column were calculated from amounts the same way "
                        f"({min(c[1] for c in also):g} to {max(c[1] for c in also):g} mM) and may be off by the same "
                        f"factor.")
        flags.append(Flag("out_of_range", f"{message} Rows: {', '.join(c[0] for c in over + also)}"))
    return flags


def check_extraction(
    methodology: Methodology,
    chemistry: ChemistryExtraction,
    flag_below: Optional[str] = settings.CONFIDENCE_FLAG_BELOW,
    drop_below: Optional[str] = settings.CONFIDENCE_DROP_BELOW,
    wet_dry=None,
    optional=None,
) -> List[Flag]:
    """Paper-level flags: problems with values that apply to many rows at once
    (paper-wide methodology, initial compositions), reported once here rather
    than repeated on every row they affect."""
    flags: List[Flag] = []

    for name in sorted(chemistry.ambiguous_paper_wide_species()):
        for s in chemistry.solutes:
            if s.variable == name and s.role == "initial" and s.set_label is None:
                flags.append(Flag(
                    "ambiguous_paper_wide_species",
                    f"{name} = {s.concentration_value} {s.concentration_unit_raw} was extracted "
                    f"as paper-wide (no set_label), but {name} is also given for specific sets "
                    f"-- most likely a set-specific value missing its set_label. NOT applied to "
                    f"any row; assign it to the right set by hand.",
                    quote=s.quote, source=s.source))

    for label, name in sorted(chemistry.conflicting_set_species()):
        values = sorted({s.concentration_value for s in chemistry.solutes
                         if s.role == "initial" and s.set_label == label and s.variable == name and not s.sample_label},
                        key=lambda v: (v is None, v))
        flags.append(Flag(
            "conflicting_values",
            f"{name} in set '{label}' was extracted with several different starting values "
            f"({', '.join(str(v) for v in values)}) and nothing saying which sample each belongs to. "
            f"NOT written to any row; enter them by hand."))

    for field in _METHOD_FIELDS:
        f = getattr(methodology, field)
        if f.value is not None and confidence_below(f.confidence, flag_below):
            flags.append(Flag(
                "low_confidence",
                f"methodology.{field} = {f.value!r} has confidence '{f.confidence}' "
                f"(applies to every row){_drop_suffix(f.confidence, drop_below)}.",
                quote=f.quote or None, source=f.source or None, minor=_medium(f.confidence)))

    def _is_text(spec, column: str) -> bool:
        """A text parameter of the step: its value is the text, never the placeholder number."""
        return any(p.column == column and p.kind == "text" for p in spec.parameters)

    def _as_printed(value, unit):
        return f"{value:g} {unit}".strip() if isinstance(value, (int, float)) and unit else value

    # per-set and cycling values (assumed ones are reported separately: never written)
    # (name, value, where -- "set 'a'", "'HD 1397 b'" for one sample/planet, "every ... set", ...)
    per_set = [(o.field_name, o.value, f"set '{o.set_label}'", o.confidence, o.basis, o.quote, o.source, o.note)
               for o in methodology.per_set_overrides]
    from parameter_extractor.stages.optional import optional_results
    # numbers with the unit they were printed in ('20 MPa', faisal2005): the flag shows the paper's
    # value, which the CSV holds converted ('200' bar) -- a bare '20' read as wrong
    per_set += [(c.parameter, getattr(c, "text", "") or ("(no text given)" if _is_text(spec, c.parameter)
                                                         else _as_printed(c.value, getattr(c, "unit", ""))),
                 f"'{c.sample_label}'" if getattr(c, "sample_label", "") else
                 f"set '{c.set_label}'" if c.set_label else f"every {spec.set_word} set",
                 c.confidence, c.basis, c.quote, c.source, c.note)
                for spec, result in optional_results(optional, wet_dry) for c in result.parameters]
    # one flag per field and confidence level, listing every set it applies to -- the same doubt
    # repeated set by set (kim2019: sampled_temperature_C in 10 sets) is one thing to check
    groups: Dict[tuple, list] = {}
    for name, value, label, confidence, basis, quote, source, note in per_set:
        if basis != "assumed" and confidence_below(confidence, flag_below):
            groups.setdefault((name, confidence, basis == "derived"), []).append(
                (label, f"{value:g}" if isinstance(value, (int, float)) else f"'{value}'", quote, source, note))
    for (name, confidence, derived), items in groups.items():
        how = " (derived from stated values)" if derived else ""
        if len(items) == 1:
            label, value = items[0][:2]
            message = f"{name} = {value} for {label} has confidence '{confidence}'{how}"
        else:
            listed = "; ".join(f"{i[0].removeprefix('set ')} = {i[1]}" for i in items)
            message = f"{name} has confidence '{confidence}' in {len(items)} sets{how}: {listed}"
        flags.append(Flag("low_confidence", message + f"{_drop_suffix(confidence, drop_below)}.",
                          minor=_medium(confidence), **_joined(items)))

    # starting species: no concentration in the paper is its own (always reported) problem;
    # otherwise one flag per species and confidence level
    chem_groups: Dict[tuple, list] = {}
    unread: Dict[str, list] = {}               # table cells that aren't one number, per species (never dropped silently)
    for s in chemistry.solutes:
        if (s.role == "sampled" and s.concentration_value is None and not getattr(s, "detection", "")
                and (s.conversion_note or "").startswith("table cell")):
            unread.setdefault(s.name, []).append(s)
    for name, entries in unread.items():
        cells = "; ".join(f"{e.sample_label or e.set_label or 'paper'}: {e.conversion_note.split(chr(39))[1]}"
                          for e in entries[:6])
        flags.append(Flag("value_not_read", f"{name}: {len(entries)} table cell(s) aren't a single number (a range, a "
                                            f"limit or a lost exponent), so nothing was written for them -- {cells}"
                                            + (" ..." if len(entries) > 6 else "") + ". Enter them by hand if needed.",
                          quote=entries[0].quote or None, source=entries[0].source or None))
    unstated: Dict[str, list] = {}             # species -> starting-mixture entries with no amount (one flag each)
    for s in chemistry.solutes:
        if s.role != "initial":
            continue
        where = f"set '{s.set_label}'" if s.set_label else "every set"
        if s.concentration_value is None and s.concentration_mM is None and s.role == "initial":
            unstated.setdefault(s.name, []).append((where, s))
        elif confidence_below(s.confidence, flag_below):
            high = getattr(s, "concentration_high", None)
            value = (f"{s.concentration_value:g}{f'-{high:g}' if high and high > s.concentration_value else ''} "
                     f"{s.concentration_unit_raw or ''}".strip()
                     if s.concentration_value is not None else f"{s.concentration_mM:g} mM")
            if s.derived:
                value += " (calculated)"
            chem_groups.setdefault((s.variable, s.confidence), []).append((where, value, s.quote, s.source))
    for name, entries in unstated.items():
        wheres = [w for w, _ in entries]
        reasons = list(dict.fromkeys(e.conversion_note for _, e in entries if e.conversion_note))   # e.g. a range
        where = wheres[0] if len(wheres) == 1 else f"{len(wheres)} sets: " + "; ".join(wheres[:6]) + (
            " ..." if len(wheres) > 6 else "")
        first = entries[0][1]
        flags.append(Flag(
            "concentration_not_stated",
            f"{name} is part of the starting mixture ({where}), but no single concentration was found in the paper"
            + (f" ({'; '.join(reasons[:3])})" if reasons else "")
            + " -- nothing was written for it. Check the paper or its supplementary information.",
            quote=first.quote or None, source=first.source or None))
    for (variable, confidence), items in chem_groups.items():
        listed = "; ".join(f"{i[1]} ({i[0]})" for i in items)
        flags.append(Flag("low_confidence", f"initial {variable} = {listed} has confidence '{confidence}'"
                          f"{_drop_suffix(confidence, drop_below)}.", minor=_medium(confidence), **_joined(items)))

    return flags


def _medium(confidence) -> bool:
    """A step's 'medium' confidence: a note (Flag.minor); 'low' stays a doubt."""
    return str(confidence or "").lower() == "medium"


def _joined(items) -> dict:
    """quote/source (and the model's notes) for a grouped flag: each distinct one once, in order."""
    def distinct(values):
        seen = list(dict.fromkeys(v for v in values if v))
        return " | ".join(seen) or None
    out = {"quote": distinct(i[2] for i in items), "source": distinct(i[3] for i in items)}
    if any(len(i) > 4 and i[4] for i in items):
        out["model_note"] = distinct(i[4] for i in items if len(i) > 4)
    return out


def flags_to_json(paper_flags: List[Flag], row_flags: Dict[str, List[Flag]]) -> dict:
    """The plausibility_flags.json layout."""
    return {
        "paper_level": [f.to_dict() for f in paper_flags],
        "rows": {row_id: [f.to_dict() for f in fs] for row_id, fs in row_flags.items()},
    }
