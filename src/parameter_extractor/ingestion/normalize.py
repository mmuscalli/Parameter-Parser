"""
Deterministic clean-up of the chemistry step's output before rows are built:

  - species names matched onto the controlled vocabulary (names.py):
    "sodium chloride" -> NaCl, "diglycine" -> Gly-Gly, "Ca2+" -> Ca+2
  - names the rules don't know looked up on PubChem (pubchem.py, optional):
    the same compound (same CID) as a template species, as a species the user
    accepted in an earlier review, or as another name used in this paper gets
    that name -- "2'-CMP" and "cytidine 2'-monophosphate" become one variable.
    Underscored names ("ribose_1,2-cyclic_phosphate") are written with spaces.
  - every concentration recomputed from the value and unit AS PRINTED
    (units.py): a missing mM value is filled in when the unit is unambiguous,
    and if the model's own mM disagrees with the arithmetic, the recomputed
    value is used and the discrepancy flagged.

Each change is written into the entry's conversion_note, which ends up in the
value's provenance (hover text / observations.csv). Running it twice is
harmless.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import List, Optional

from parameter_extractor.names import match_species, vocabulary
from parameter_extractor.pubchem import query_name, template_species_cids
from parameter_extractor.schemas.chemistry import ChemistryExtraction
from parameter_extractor.units import canonical_unit, convert

RELATIVE_TOLERANCE = 0.01


@dataclass
class NormalizationNote:
    kind: str          # "name_matched", "unit_filled", "unit_corrected"
    message: str
    quote: str = ""
    source: str = ""


def _append_note(entry, text: str) -> None:
    entry.conversion_note = f"{entry.conversion_note}; {text}" if entry.conversion_note else text


def _rename(s, canonical: str, how: str, notes: List[NormalizationNote]) -> None:
    original = s.name
    s.name = canonical
    _append_note(s, f"name matched: '{original}' -> {canonical} ({how})")
    notes.append(NormalizationNote("name_matched", f"'{original}' -> {canonical} ({how})",
                                   s.quote or "", s.source or ""))


def _identify(chemistry: ChemistryExtraction, pubchem, registry, notes: List[NormalizationNote],
              rule_matched: set) -> None:
    """PubChem pass over the names the rules didn't match (`rule_matched`: ids of entries they did)."""
    vocab = set(vocabulary())
    template_cids = template_species_cids()
    seen_in_paper = {}                            # CID -> first name used for it in this paper
    from parameter_extractor.compound_names import CompoundNames
    names = CompoundNames(registry)               # PubChem synonyms kept offline (bundled + accepted compounds)
    from parameter_extractor.compound_setup import is_abbreviation
    pending = []
    for s in chemistry.solutes:
        if s.name in vocab or id(s) in rule_matched:     # the rules' names (e.g. (Gly)14) stand
            continue
        cleaned = query_name(s.name)
        if cleaned != s.name:
            s.name = cleaned                      # cosmetic: no note needed
        from parameter_extractor.names import AMBIGUOUS
        if s.name in AMBIGUOUS:                   # 'TMP': trimetaphosphate or thymidine monophosphate -- never guessed
            notes.append(NormalizationNote("ambiguous_name", f"'{s.name}' names different compounds in different "
                                           f"papers (e.g. TMP: trimetaphosphate or thymidine monophosphate); kept as "
                                           f"written, not looked up -- check which one this paper means",
                                           quote=s.quote or "", source=s.source or ""))
            continue
        known = names.default_for(s.name)
        if known:
            if known != s.name:
                _rename(s, known, f"a PubChem synonym of {known}", notes)
            continue
        pending.append((s, pubchem.lookup(s.name) if pubchem else None))
    # a CODE's hit ('ImpA', 'RCP' -- often another compound on PubChem: ImpA -> isopropyl methylphosphonate) counts only
    # when something corroborates it: the vocabulary's or an accepted compound's CID, another (non-code) name in this
    # paper with the same CID, or PubChem listing the code among the compound's names (2026-11-08 audit)
    full_name_cids = {f.cid for s, f in pending if f is not None and not is_abbreviation(s.name)}
    for s, found in pending:
        if found is None:
            continue
        if is_abbreviation(s.name) and not (
                found.cid in template_cids or found.cid in full_name_cids
                or (registry is not None and registry.species_for_cid(found.cid))
                or s.name in pubchem.synonyms(found.cid) or s.name == found.title):
            _append_note(s, f"PubChem's match for the code '{s.name}' ({found.title}, CID {found.cid}) not used: "
                            f"nothing confirms it")
            continue
        s.pubchem_cid, s.pubchem_title = found.cid, found.title
        how = f"same compound on PubChem, CID {found.cid}"
        if found.cid not in template_cids:        # the vocabulary's synonyms are bundled
            s.pubchem_synonyms = pubchem.synonyms(found.cid)
        if found.cid in template_cids:
            _rename(s, template_cids[found.cid], how, notes)
        elif registry is not None and (known := registry.species_for_cid(found.cid)) and known != s.name:
            _rename(s, known, how + ", accepted in an earlier review", notes)
        elif seen_in_paper.setdefault(found.cid, s.name) != s.name:
            _rename(s, seen_in_paper[found.cid], how, notes)


def _rename_ratio_species(chemistry: ChemistryExtraction, original) -> None:
    """Molar ratios name species as the model first wrote them: give them the
    names their solute entries ended up with."""
    final = {}
    for entry, name in original:
        final.setdefault(" ".join(name.lower().split()), entry.name)
    for r in chemistry.molar_ratios:
        for field in ("species", "reference_species"):
            name = getattr(r, field)
            renamed = final.get(" ".join(name.lower().split()))
            if renamed is None:
                matched = match_species(name)
                renamed = matched[0] if matched else query_name(name)
            setattr(r, field, renamed)
    for t in getattr(chemistry, "mixture_totals", []):
        for part in t.parts:
            renamed = final.get(" ".join(part.name.lower().split()))
            if renamed is None:
                matched = match_species(part.name)
                renamed = matched[0] if matched else query_name(part.name)
            part.name = renamed


def _range_text(s) -> None:
    """A value printed as a range: 'low:high' -- as printed for a % or ratio, else in mM (the user, 2026-10-31)."""
    from parameter_extractor.ingestion.flatten_to_template import is_percent
    from parameter_extractor.units import format_range, range_to_column_unit
    lo, hi, unit = s.concentration_value, s.concentration_high, (s.concentration_unit_raw or "").strip()
    printed = f"{lo:g}-{hi:g} {unit}".strip()
    if is_percent(s):
        s.concentration_range = format_range(lo, hi)
    elif (converted := range_to_column_unit(lo, hi, unit, "mM")) is not None:
        s.concentration_range = converted[0]
    else:
        _append_note(s, f"range {printed} -- unit not converted, not written")
        return
    s.concentration_mM = None          # a range has no single value: kept out of calculations
    _append_note(s, f"range printed as {printed}")


def normalize_chemistry(chemistry: ChemistryExtraction, pubchem=None, registry=None,
                        abbreviations: Optional[dict] = None) -> List[NormalizationNote]:
    """`pubchem`: a pubchem.PubChem (None = no lookups); `registry`: for species
    the user accepted earlier; `abbreviations`: {full name: abbreviation} the paper defines
    (names.abbreviations_in) -- one name per species within the paper."""
    notes: List[NormalizationNote] = []
    original = [(s, s.name) for s in chemistry.solutes]
    if abbreviations:
        from parameter_extractor.names import preferred_name
        for s in chemistry.solutes:
            short = preferred_name(s.name, abbreviations)
            if short != s.name:
                _rename(s, short, "the paper's own name for it", notes)
    rule_matched = set()
    for s in chemistry.solutes:
        matched = match_species(s.name)
        if matched:
            rule_matched.add(id(s))
            if matched[0] != s.name:
                _rename(s, matched[0], matched[1], notes)
    from parameter_extractor.names import compact_repeats
    for s in chemistry.solutes:                   # 'TEST-TEST-TEST-TEST' -> '(TEST)4' (any repeated unit)
        short = compact_repeats(s.name)
        if short != s.name:
            _rename(s, short, "repeated units shortened", notes)
    _identify(chemistry, pubchem, registry, notes, rule_matched)
    _rename_ratio_species(chemistry, original)
    from parameter_extractor.units import scaled_unit
    for s in chemistry.solutes:            # 'x10-6 g' -> µg: a power of ten printed in front of the unit
        scaled = scaled_unit(s.concentration_unit_raw)
        if scaled is None:
            continue
        factor, unit = scaled
        printed = s.concentration_unit_raw
        if factor != 1.0:
            for field in ("concentration_value", "concentration_high", "err_plus", "err_minus"):
                if getattr(s, field, None):
                    setattr(s, field, float(f"{getattr(s, field) * factor:.10g}"))
        s.concentration_unit_raw = unit
        _append_note(s, f"unit printed as '{printed}', read as {unit}" + (f" (values x {factor:g})" if factor != 1.0 else ""))
    for s in chemistry.solutes:
        if s.concentration_high and s.concentration_value is not None and s.concentration_high > s.concentration_value:
            _range_text(s)                 # 'low:high', never used in calculations
            continue
        unit = canonical_unit(s.concentration_unit_raw) if s.concentration_unit_raw else None
        if s.concentration_value is None or unit is None:
            continue
        computed = convert(s.concentration_value, unit, "mM")
        if computed is None:                       # not a concentration unit (e.g. %, mass)
            continue
        computed = float(f"{computed:.10g}")
        printed = f"{s.concentration_value:g} {s.concentration_unit_raw}"
        if s.concentration_mM is None:
            s.concentration_mM = computed
            _append_note(s, f"mM computed by the pipeline from {printed}")
            notes.append(NormalizationNote("unit_filled", f"{s.name}: {printed} -> {computed:g} mM",
                                           s.quote or "", s.source or ""))
        elif abs(s.concentration_mM - computed) > RELATIVE_TOLERANCE * max(abs(computed), 1e-12):
            model_value = s.concentration_mM
            s.concentration_mM = computed
            _append_note(s, f"mM corrected by the pipeline: {printed} = {computed:g} mM "
                            f"(the model had {model_value:g} mM)")
            notes.append(NormalizationNote(
                "unit_corrected",
                f"{s.name}{' (set ' + repr(s.set_label) + ')' if s.set_label else ''}: printed as {printed}, "
                f"which is {computed:g} mM -- the extraction had {model_value:g} mM. The recomputed value "
                f"was used; please check.", s.quote or "", s.source or ""))
    return notes
