"""Stage 3c: chemical species and concentrations.

Deliberately modeled as a LIST of (name, concentration) pairs rather than one
field per compound. This mirrors how POLO's own variable mapping treats it:
every initial_<X>_<phase>_mM / sampled_<X>_<phase>_mM column in the wide template maps
to the SAME ontology pattern (status == 'pattern_direct' in
POLO_variable_mapping.csv) -- a repeated soluteName/soluteConcentration pair
on a LiquidPhase node, not 150 distinct ontology properties. Extracting into
that shape first, then mapping names onto the wide template's columns as a
separate flattening step, keeps the schema handed to the model small
regardless of how many species the full template happens to track.
"""
from __future__ import annotations
import re
from typing import List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator
from parameter_extractor.schemas.common import QUOTE_DESC, SOURCE_DESC
from pydantic.json_schema import SkipJsonSchema

Phase = Literal["aq", "gas", "solid"]
# part of the column name since 2026-11-04 ('<role>_<name>_<phase>_<unit>')
PHASE_DESC = ("'aq' dissolved or measured in solution (also products of a dried residue analysed after taking it up "
              "in water); 'gas' an amount of a gas; 'solid' an undissolved solid phase. When unsure, 'aq'.")
Role = Literal["initial", "sampled"]
ConcentrationBasis = Literal["mixture", "stock"]


class AddedSolution(BaseModel):
    """One solution (or pure solvent) combined to make a reaction mixture, with
    the volume added -- what calculators/mixing.py needs to turn stock
    concentrations into mixture concentrations. Flat, no Optional fields
    (structured-output grammar size)."""
    set_label: str = Field(default="", description="The structure-plan set_label this applies to, or '' if "
                                                   "the same in every set.")
    # kim2017 live run (2026-10-29): one set whose samples differ by the volume of one stock added
    sample_label: str = Field(default="", description="Exact sample_label when this volume differs between the "
                                                      "samples of one set; else ''.")
    solution: str = Field(description="Short label, e.g. 'ribose 1,2-cyclic phosphate stock', 'nucleobase "
                                      "solution', 'water'. Species entries refer to it in `stock_solution`.")
    volume: str = Field(description="Volume added, exactly as printed with its unit, e.g. '5 µL', '0.2 mL'.")
    quote: str = Field(default="", description=QUOTE_DESC)
    source: str = Field(default="", description=SOURCE_DESC)


class MolarRatio(BaseModel):
    """A molar ratio between two species that the paper gives instead of (some of)
    their concentrations, e.g. kim2019's "3 : cytosine = 1:2". calculators/mixing.py
    uses it to calculate the missing concentration. Flat, no Optional fields."""
    set_label: str = Field(default="", description="The structure-plan set_label this ratio applies to, or '' "
                                                   "if it's the same in every set.")
    species: str = Field(description="The species whose amount is `species_parts`, named as in `solutes`.")
    reference_species: str = Field(description="The other species (amount `reference_parts`), named as in "
                                               "`solutes`.")
    species_parts: float
    reference_parts: float
    ratio_text: str = Field(description="The ratio exactly as printed, e.g. '3 : cytosine = 1:2'.")
    quote: str = Field(default="", description=QUOTE_DESC)
    source: str = Field(default="", description=SOURCE_DESC)


class TotalPart(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    name: str = Field(alias="nm", description="Species name, as in the species entries' `nm`.")
    share: float = Field(alias="n", description="Its parts in the ratio (1 for '1:1'; for 'A:B = 1:3', "
                                                "A 1 and B 3).")


def _strict_parts(schema: dict) -> None:
    schema["required"] = list(schema.get("properties", {}))


class MixtureTotal(BaseModel):
    """A combined amount or concentration of several species with their ratio (Chen2007:
    'amino acids and/or peptides (1:1 ratio of each component, total 1 mmol)') -- split
    into each species' value by calculators/amounts.py, not by the model."""
    model_config = ConfigDict(populate_by_name=True, json_schema_extra=_strict_parts)
    set_label: str = Field(default="", alias="set", description="Exact structure-plan set_label; '' if the "
                                                                "same in every set.")
    sample_label: str = Field(default="", alias="sample", description="Exact sample_label when the "
                                                                      "components differ by sample; else ''.")
    total: str = Field(description="The combined amount or concentration exactly as printed, e.g. '1 mmol', "
                                   "'10 mM'.")
    parts: List[TotalPart] = Field(description="Every species the total is shared between, with its share. A "
                                               "single species gets the whole total.")
    quote: str = Field(default="", alias="q", description=QUOTE_DESC)
    source: str = Field(default="", alias="src", description=SOURCE_DESC)


def _required(names):
    def extra(schema: dict) -> None:
        schema["required"] = [n for n in names if n in schema.get("properties", {})]
    return extra


class SoluteEntry(BaseModel):
    """One species' concentration. The model's answer format is compact (2026-10-22, like the
    exoplanet stages): short field-name ALIASES, entries grouped per set/sample (SoluteGroup),
    optional fields left out when they don't apply. The code reads the long names; answers
    recorded in the old flat format still load (populate_by_name)."""
    # every field the model must give is REQUIRED in the schema it's sent (_required); the Python defaults only keep
    # one incomplete species from failing the whole step (Haiku left out a `v` twice, truman2024, 2026-11-09): a
    # missing value is 'not given', a missing confidence 'low' (flagged)
    model_config = ConfigDict(populate_by_name=True,
                              json_schema_extra=_required(["nm", "r", "ph", "v", "u", "q", "src", "c"]))

    name: str = Field(alias="nm", description="Species name: the controlled-vocabulary name when it's there "
                                              "(e.g. 'NaCl', 'Gly'), else as the paper writes it.")
    # not asked of the model (nothing reads it); kept for older recordings and calculators/mixing.py
    in_controlled_vocab: SkipJsonSchema[bool] = False
    phase: Phase = Field(alias="ph", description=PHASE_DESC)
    role: Role = Field(alias="r")
    # from the group (SoluteGroup) -- or, in older recordings, from the entry itself
    set_label: SkipJsonSchema[Optional[str]] = None
    sample_label: SkipJsonSchema[Optional[str]] = None
    concentration_value: Optional[float] = Field(None, alias="v", description="Numeric value in the ORIGINAL reported "
                                                                        "unit; null if the paper gives none.")
    concentration_unit_raw: Optional[str] = Field(None, alias="u", description="Unit exactly as stated, e.g. 'mol dm-3', "
                                                                         "'%'.")
    # a range ('5-10 mM'; the user, 2026-10-31): v = the low end, hi = the high end; kept as 'low:high'
    concentration_high: float = Field(default=0.0, alias="hi",
                                      description="Only for a value printed as a range ('5-10 mM'): its upper end "
                                                  "(v = the lower end, same unit); leave out otherwise.")
    # uncertainty (the user, 2026-11-03): '29.18 ± 2.40' -> ep 2.40, em -2.40 in the value's unit; 0 = none given
    err_plus: float = Field(default=0.0, alias="ep",
                            description="Only when the paper gives an uncertainty: the upper one, positive, in the "
                                        "value's unit ('29.18 ± 2.40' -> 2.40; error bars, s.d.).")
    err_minus: float = Field(default=0.0, alias="em",
                             description="Only with an uncertainty: the lower one, negative ('± 2.40' -> -2.40).")
    # an upper or lower limit ('<0.2', '>5'; the user, 2026-11-21): the bound is the value, `limit` says which -> a
    # '<column>_lim' column, 1 upper / -1 lower (the exoplanet pack's convention)
    limit: Literal["", "upper", "lower"] = Field(
        default="", alias="lim",
        description="Only for a value printed as a limit: 'upper' for '<0.2' (v = 0.2), 'lower' for '>5'; leave out "
                    "otherwise.")
    concentration_basis: ConcentrationBasis = Field(
        default="mixture", alias="b",
        description="Leave out for the concentration in the reaction mixture itself; 'stock' for a solution "
                    "BEFORE it was combined with others ('5 µL of a 15 mM solution was added'). Never convert a "
                    "stock value yourself -- the pipeline does it from `added_solutions`.")
    stock_solution: str = Field(default="", alias="stk", description="For a 'stock' value: the `solution` label "
                                                                     "(in added_solutions) it was added in.")
    concentration_mM: Optional[float] = Field(
        default=None, alias="mM",
        description="Only for a mass per volume (g/L, mg/mL, % w/v): converted to mM with the molecular weight. "
                    "Leave out for molar units (the app converts them) and when the weight isn't certain (say why "
                    "in `cn`).")
    conversion_note: Optional[str] = Field(default=None, alias="cn", description="Why there's no mM value; "
                                                                                 "at most 15 words.")
    quote: str = Field("", alias="q", description=QUOTE_DESC)
    source: str = Field("", alias="src", description=SOURCE_DESC)
    confidence: Literal["high", "medium", "low"] = Field("low", alias="c")
    # how the species was identified when the quote doesn't name it (Chen2007, 2026-10-23: Table 2
    # gives acids and amines only as structure drawings -- the quote can't show which one it was)
    identified_by: str = Field(default="", alias="how",
                               description="Only when the quoted words don't name the species: how you "
                                           "identified it, at most 15 words -- e.g. 'structure drawing, "
                                           "Table 2 entry 3', 'compound 7 = ...', 'abbreviation FF'.")
    # a result named without an amount (the user, 2026-10-23): 'detected' is written as the text
    # "detected", 'not detected' as 0 (calculators/amounts.py)
    # what a sampled % means (the user, 2026-10-29): a product's yield, or how much of a starting material was
    # recovered -> sampled_<name>_%recovered
    # values the PAPER calculated or modelled, not measured (the user, 2026-11-12: Cleaves2008's Table 1 'Calculated
    # equilibrium concentrations' had gone into sampled_ columns) -> calculated_<name>_<phase>_<measure>
    calculated: bool = Field(
        default=False, alias="calc",
        description="True when the paper CALCULATED or MODELLED this value instead of measuring it (a table of "
                    "'calculated equilibrium concentrations', a simulation, a thermodynamic or kinetic model's "
                    "prediction); leave out for measured values and for the inputs the paper chose.")
    average: bool = Field(
        default=False, alias="avg",
        description="True when the value is an AVERAGE over several runs or replicates (mean, avg., 'averaged "
                    "across triplicate experiments'); leave out otherwise.")
    measure: Literal["yield", "recovered", "ratio", "rate"] = Field(
        default="yield", alias="meas",
        description="For a sampled value only: 'recovered' when it is the % of a STARTING material left "
                    "unreacted or recovered (e.g. 'Recovered nicotinamide (%)'); 'ratio' when it is a ratio "
                    "between products (e.g. 'ribo : arabino', name the species 'II : III'); 'rate' when it is the "
                    "rate of change of the species' concentration (e.g. 'DAP (mM/h)', negative for consumption; "
                    "`u` its unit as printed); leave out for a product yield or concentration.")
    detection: Literal["", "detected", "not detected"] = Field(
        default="", alias="det",
        description="Only for a 'sampled' species with no amount (v null): 'detected' when the paper lists "
                    "it as observed / formed, 'not detected' when it says it was looked for and not found "
                    "('no product was detected'). Set `u` to the unit the paper's other results of that kind "
                    "use (e.g. '%' in a yield table).")
    # set by calculators/mixing.py / amounts.py, never by the model (hidden from its schema)
    derived: SkipJsonSchema[bool] = False
    concentration_range: SkipJsonSchema[str] = ""   # 'low:high' in the column's unit (normalize.py), for ranges
    calculated_from: SkipJsonSchema[str] = ""  # "amount": mM = amount / reaction volume (amounts.py)
    exact_mM: SkipJsonSchema[float] = 0.0      # a derived value before rounding, for chained calculations

    @property
    def mM_for_calculation(self) -> Optional[float]:
        return self.exact_mM or self.concentration_mM
    # set by ingestion/normalize.py from PubChem (pubchem.py); 0 / "" = not looked up or not found
    pubchem_cid: SkipJsonSchema[int] = 0
    pubchem_title: SkipJsonSchema[str] = ""
    pubchem_synonyms: SkipJsonSchema[List[str]] = Field(default_factory=list)   # pubchem.useful_synonyms

    @property
    def variable(self) -> str:
        """Which variable this value is, among entries for the same set/sample: the
        species name, or 'stock <name>' for a stock-solution concentration (both
        can exist for one species, in different columns)."""
        name = f"stock {self.name}" if self.concentration_basis == "stock" else self.name
        return name + (" calc" if self.calculated else "") + (" avg" if self.average else "") + \
            (" range" if self.concentration_high else "")


class SoluteGroup(BaseModel):
    """The model's grouping: one entry per set (and sample) with its species."""
    model_config = ConfigDict(populate_by_name=True, json_schema_extra=_required(["set", "species"]))
    set_label: str = Field(alias="set", description="Exact structure-plan set_label; '' if these values are "
                                                    "constant across the whole paper (a fixed background "
                                                    "reagent in every condition).")
    sample_label: str = Field(default="", alias="sample",
                              description="Exact structure-plan sample_label within the set: required for "
                                          "'sampled' values, and for initial values that differ between the "
                                          "set's samples; leave out for values of the whole set.")
    species: List[SoluteEntry]


# a trailing '%' is the column's unit printed in the cell (pulletikurti2022's '88%', '19%a'): 45 of 60 values
# were dropped before it was allowed
_CELL = re.compile(r"^\s*([-+]?\d+(?:\.\d+)?|[-+]?\.\d+)\s*(?:[x×*·]\s*10\s*\^?\s*([-+]?\d+))?\s*%?"
                   r"\s*[a-zA-Z*†‡§#]{0,2}\s*(?:(?:±|\+/-|\+-)\s*\d+(?:\.\d+)?\s*%?\s*[a-zA-Z*]{0,2})?\s*$")


_CELL_ERROR = re.compile(r"(?:±|\+/-|\+-)\s*(\d+(?:\.\d+)?)")


def _cell_error(text: str) -> float:
    """The '± x' of a table cell ('29.18 ± 2.40' -> 2.40), else 0."""
    m = _CELL_ERROR.search(text.replace("\u2212", "-"))
    return float(m.group(1)) if m else 0.0


def _cell_range(text: str):
    """A table cell printed as a range -> (low, high): '5-10', '5–10%', '0.1 to 0.5'; None otherwise
    (also for '10-4', an OCR-lost exponent: low must be below high)."""
    from parameter_extractor.units import parse_range
    t = re.sub(r"(?<=\d)\s*[a-z*†‡]$", "", text.strip())        # a footnote mark after the number
    found = parse_range(t)
    if found is None or found[2] not in ("", "%"):
        return None
    return found[0], found[1]


def _cell_number(text: str):
    """A table cell as printed -> its number: '2.77', '2.77a' (footnote mark), '1.2 × 10−3', '−0.5'.
    None for anything else -- never guessed: ranges, limits ('<0.1'), OCR-lost exponents ('10−4')."""
    t = text.replace("\u2212", "-").replace("\u2013", "-").replace(",", "").replace("\u00a0", " ")
    # a power written out ('10^-4', '10⁻⁴', '1e-4'): unambiguous, unlike a bare '10-4' (truman2024's Table 2)
    sup = str.maketrans("⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹", "-+0123456789")
    power = re.fullmatch(r"\s*(?:([\d.]+)\s*[x×*·]\s*)?10\s*(?:\^\s*([-+]?\d+)|([⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+))\s*", t)
    if power:
        exponent = int((power.group(2) or power.group(3)).translate(sup))
        return float(power.group(1) or 1) * 10 ** exponent
    if re.fullmatch(r"\s*\d+(?:\.\d+)?[eE][-+]?\d+\s*", t):
        return float(t)
    m = _CELL.match(t)
    if not m:
        return None
    if re.fullmatch(r"10-\d+", t.strip()):              # '10−4': an exponent whose superscript was lost
        return None
    value = float(m.group(1))
    return value * 10 ** int(m.group(2)) if m.group(2) else value


_REFUSED = re.compile(r"table cell '(.+)' isn't a single number -- not read")


def _cell_with_aside(text: str):
    """A number with a bracketed quantity in another unit beside it -> (number, note): '0.20 (106 h)' (Eder1992's
    Table 1, 2026-11-29: the yield and the time it was reached -- the yields were never read). Only a bracket
    holding a number WITH a unit: a bare one ('2.3 (0.4)') may be an uncertainty, and stays unread."""
    m = re.fullmatch(r"\s*(.+?)\s*\(\s*([^()]+?)\s*\)\s*", text)
    if not m:
        return None
    number = _cell_number(m.group(1))
    if number is None:
        return None
    from parameter_extractor.units import dimension_of, parse_quantity
    aside = parse_quantity(m.group(2))
    if aside is None or not aside[1] or not dimension_of(aside[1]):
        return None
    return number, f"table cell '{text}': read as {m.group(1).strip()}; '({m.group(2)})' beside it is not part of it"


_LIMIT = re.compile(r"^\s*(<=|>=|≤|≥|<|>|&lt;|&gt;)\s*(.+?)\s*$")


def _cell_limit(text: str):
    """A table cell printed as a limit -> (bound, 'upper' | 'lower'): '<0.2', '≤ 5', '>1.0a'; None otherwise."""
    m = _LIMIT.match(text.replace("\u2264", "≤").replace("\u2265", "≥"))
    if not m:
        return None
    bound = _cell_number(m.group(2))
    return None if bound is None else (bound, "upper" if m.group(1) in ("<", "<=", "≤", "&lt;") else "lower")


class TableColumn(BaseModel):
    """One species column of a results table (TableResults)."""
    model_config = ConfigDict(populate_by_name=True, json_schema_extra=_required(["nm", "r", "ph", "u", "lbl"]))
    name: str = Field(alias="nm", description="Species name, as for a species entry's `nm`.")
    role: Role = Field(alias="r")
    phase: Phase = Field(alias="ph", description=PHASE_DESC)
    unit: str = Field(alias="u", description="The column's unit exactly as printed, e.g. '%', 'mmol/L'.")
    label: str = Field(alias="lbl", description="The column header as printed, e.g. '% (Gly)2'.")
    grid_col: int = Field(default=-1, alias="gc", description="With a grid: the column number [n] holding this "
                                                              "species' values; leave out otherwise.")
    identified_by: str = Field(default="", alias="how",
                               description="Only when the header doesn't name the species: how you identified "
                                           "it, at most 15 words.")
    # values the PAPER calculated or modelled, not measured (the user, 2026-11-12: Cleaves2008's Table 1 'Calculated
    # equilibrium concentrations' had gone into sampled_ columns) -> calculated_<name>_<phase>_<measure>
    calculated: bool = Field(
        default=False, alias="calc",
        description="True when the paper CALCULATED or MODELLED this value instead of measuring it (a table of "
                    "'calculated equilibrium concentrations', a simulation, a thermodynamic or kinetic model's "
                    "prediction); leave out for measured values and for the inputs the paper chose.")
    average: bool = Field(
        default=False, alias="avg",
        description="True when the value is an AVERAGE over several runs or replicates (mean, avg., 'averaged "
                    "across triplicate experiments'); leave out otherwise.")
    measure: Literal["yield", "recovered", "ratio", "rate"] = Field(
        default="yield", alias="meas",
        description="For a sampled value only: 'recovered' when it is the % of a STARTING material left "
                    "unreacted or recovered (e.g. 'Recovered nicotinamide (%)'); 'ratio' when it is a ratio "
                    "between products (e.g. 'ribo : arabino', name the species 'II : III'); 'rate' when it is the "
                    "rate of change of the species' concentration (e.g. 'DAP (mM/h)', negative for consumption; "
                    "`u` its unit as printed); leave out for a product yield or concentration.")


class TableRow(BaseModel):
    model_config = ConfigDict(populate_by_name=True, json_schema_extra=_required(["set", "sample", "row"]))
    set_label: str = Field(alias="set", description="Exact structure-plan set_label of this row.")
    sample_label: str = Field(alias="sample", description="Exact structure-plan sample_label of this row.")
    label: str = Field(alias="row", description="The row's label as printed, e.g. '97.3' (a time), 'Entry 3'.")
    grid_row: int = Field(default=-1, alias="gr", description="With a grid: the row number r of this row; then "
                                                              "leave out `v` (the app reads the cells).")
    values: List[str] = Field(default_factory=list, alias="v",
                              description="Without a grid: one per column, in column order, exactly as printed "
                                          "('2.77'); 'nd' where the paper reports the product as not detected, "
                                          "'detected' where it's present without an amount, '' for an empty or "
                                          "not-measured cell.")


class TableResults(BaseModel):
    """A table's values in its own layout (2026-10-27): the columns once, then one row per sample with
    just its values -- not one species entry per cell repeating the name, role, unit, quote and source
    (most of the chemistry answer: faisal2005's 225 cells were 27K output tokens). Expanded into the
    same species entries (`ChemistryExtraction.solutes`) with a quote from the row label and value and
    the source table, row and column."""
    model_config = ConfigDict(populate_by_name=True, json_schema_extra=_required(["src", "cols", "rows", "c"]))
    source: str = Field(alias="src", description="The table, e.g. 'Table 1' (or 'Table 2, upper part').")
    grid: str = Field(default="", alias="grid", description="The TABLE GRIDS id ('G2') when this table is one; "
                                                            "leave out otherwise.")
    columns: List[TableColumn] = Field(alias="cols")
    rows: List[TableRow]
    confidence: Literal["high", "medium", "low"] = Field(alias="c")

    _ND = {"nd", "n.d.", "n.d", "not detected", "<lod", "bdl", "b.d.l."}
    _DETECTED = {"detected", "+", "present", "yes"}

    @property
    def needs_grid(self) -> bool:
        """Mapped onto a grid and not yet filled from it (the app reads the cells: fill_from_grid)."""
        return bool(self.grid) and any(r.grid_row >= 0 and not r.values for r in self.rows)

    def fill_from_grid(self, grid) -> List[str]:
        """Each row's values read from the grid's cells (rows mapped with `gr`, columns with `gc`); problems."""
        problems = []
        for row in self.rows:
            if row.values or row.grid_row < 0:
                continue
            from parameter_extractor.ingestion.table_grid import plain
            row.values = [plain(grid.cell(row.grid_row, col.grid_col)) if col.grid_col >= 0 else ""
                          for col in self.columns]
        bad = [c.label or c.name for c in self.columns if c.grid_col >= grid.n_cols]
        if bad:
            problems.append(f"{self.source}: column(s) {', '.join(bad)} point past {grid.grid_id}'s last column")
        return problems

    def entries(self) -> List["SoluteEntry"]:
        out = []
        for row in self.rows:
            for col, raw in zip(self.columns, row.values):
                text = (raw or "").strip()
                if not text or text in ("-", "\u2013", "\u2014", "n.m.", "nm") or re.fullmatch(r"[-\u2013\u2014]\s*[a-z*†‡]?", text):
                    continue                             # empty, or a dash with a footnote mark ('-b')
                low = text.lower()
                detection = "not detected" if low in self._ND else "detected" if low in self._DETECTED else ""
                number, note, high, limit = None, None, 0.0, ""
                if not detection:
                    number = _cell_number(text)
                    if number is None and (bound := _cell_limit(text)):
                        number, limit = bound            # '<0.2': the bound, with its limit column
                    elif number is None and (rng := _cell_range(text)):
                        number, high = rng               # '5-10': a range, kept as 'low:high'
                    elif number is None and (aside := _cell_with_aside(text)):
                        number, note = aside             # '0.20 (106 h)': the value, its bracket as a note
                    elif number is None:                 # '10-4', '~0.02': kept, flagged, never guessed
                        note = f"table cell '{text}' isn't a single number -- not read"
                out.append(SoluteEntry(
                    name=col.name, role=col.role, phase=col.phase, set_label=row.set_label or None,
                    sample_label=row.sample_label or None, concentration_value=number, conversion_note=note, limit=limit,
                    concentration_high=high,
                    concentration_unit_raw=col.unit or None, detection=detection if col.role == "sampled" else "",
                    err_plus=_cell_error(text) if number is not None and not high else 0.0,
                    err_minus=-_cell_error(text) if number is not None and not high else 0.0,
                    quote=f"{row.label} {text}".strip(),
                    source=f"{self.source}, row {row.label}, column {col.label}",
                    confidence=self.confidence, identified_by=col.identified_by, measure=col.measure,
                    average=col.average, calculated=col.calculated))
        return out


class ChemistryExtraction(BaseModel):
    model_config = ConfigDict(populate_by_name=True,
                              json_schema_extra=_required(["tables", "groups", "unmapped_species",
                                                           "added_solutions", "molar_ratios", "mixture_totals"]))
    paper_id: SkipJsonSchema[str] = ""
    grid_problems: SkipJsonSchema[List[str]] = Field(default_factory=list)
    tables: List[TableResults] = Field(default_factory=list,
                                       description="Every table of values, in its own layout: columns once, "
                                                   "one row per sample.")
    groups: List[SoluteGroup] = Field(default_factory=list,
                                      description="Species grouped by set (and sample): one entry per set/sample "
                                                  "that has species.")
    # the flat list the code works with: groups flattened (below), or an older recording's "solutes"
    solutes: SkipJsonSchema[List[SoluteEntry]] = Field(default_factory=list)
    unmapped_species: List[str] = Field(
        default_factory=list,
        description="Species names encountered that don't match the controlled vocabulary "
                    "-- surfaced for human review / ontology extension, never silently dropped.",
    )
    added_solutions: List[AddedSolution] = Field(
        default_factory=list,
        description="When the paper says how a reaction mixture was made by combining volumes of "
                    "solutions: EVERY solution and solvent combined, with its volume, so the mixture "
                    "concentrations can be calculated. Empty if the paper doesn't say.",
    )

    molar_ratios: List[MolarRatio] = Field(
        default_factory=list,
        description="Molar ratios between species, per set, when the paper states them (e.g. 'ribose "
                    "phosphate : cytosine = 1:2'). Record them even when the concentrations are also given.",
    )

    mixture_totals: List[MixtureTotal] = Field(
        default_factory=list,
        description="A total amount or concentration the paper gives for several species together, with their "
                    "ratio ('1:1 ratio of each component, total 1 mmol'), per set/sample. The pipeline splits it.",
    )

    @model_validator(mode="after")
    def _flatten(self):
        for group in self.groups:
            for entry in group.species:
                entry.set_label = group.set_label or None
                entry.sample_label = group.sample_label or None
                self.solutes.append(entry)
        waiting = []
        for table in self.tables:
            if table.needs_grid:              # filled from the app's reading of the table (fill_grids)
                waiting.append(table)
            else:
                self.solutes.extend(table.entries())
        self.groups, self.tables = [], waiting    # kept once, in `solutes` (what's saved and replayed)
        # a cell an earlier version refused ('0.20 (106 h)', saved with its text in the note): read by today's rules,
        # so a rebuild or a replay gains what a rule learned since (2026-11-29: Eder1992's Asp-Asp yields)
        for entry in self.solutes:
            refused = _REFUSED.fullmatch(entry.conversion_note or "")
            if entry.concentration_value is None and refused and (aside := _cell_with_aside(refused.group(1))):
                entry.concentration_value, entry.conversion_note = aside
        return self

    def fill_grids(self, grids) -> List[str]:
        """Tables the model mapped onto grids (table_grid.py): their cells read from the grids and expanded into
        `solutes` like any table. Returns problems (an unknown grid id, columns past the grid)."""
        by_id = {g.grid_id: g for g in grids or []}
        problems = []
        for table in self.tables:
            grid = by_id.get(table.grid)
            if grid is None:
                problems.append(f"{table.source}: mapped onto {table.grid}, which isn't one of the table grids "
                                f"-- its values were not read")
                continue
            problems += table.fill_from_grid(grid)
            self.solutes.extend(table.entries())
        self.tables = []
        self.grid_problems = problems
        return problems

    def conflicting_set_species(self) -> set:
        """(set_label, name) pairs with several DIFFERENT initial values for the same
        set and no sample_label to tell them apart (seen in truman2024's Table 2
        before the prompt asked for sample labels). Writing any one of them would
        put wrong values on most rows, so they're left out and flagged."""
        values: dict = {}
        for s in self.solutes:
            if s.role == "initial" and s.set_label is not None and not s.sample_label:
                values.setdefault((s.set_label, s.variable), set()).add(s.concentration_mM)
        return {k for k, v in values.items() if len(v) > 1}

    def ambiguous_paper_wide_species(self) -> set:
        """Initial species given BOTH as paper-wide (set_label null) and for a
        specific set somewhere else. A genuinely paper-wide background reagent
        never also varies by set, so the null-labelled entry is most likely a
        set-specific value missing its set_label -- applying it to every set
        would put it on rows where it doesn't belong (seen with NaCl in one
        eder1994 run)."""
        paper_wide = {s.variable for s in self.solutes if s.role == "initial" and s.set_label is None}
        per_set = {s.variable for s in self.solutes if s.role == "initial" and s.set_label is not None}
        return paper_wide & per_set
