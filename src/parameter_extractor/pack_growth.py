"""Growing a data pack from what a run found (the user, 2026-11-29: drafted packs lose a third of the values by having no
column for them -- 81 of the 135 misses in the accuracy test -- and even the prebiotic pack left 90 quantities out
of 12 papers, 39 of them in two or more).

A run keeps every value it found without a column, with its quote and rows (new_variables.json, "left_out": values
nobody accepted -- a run without a person, or a review that left them out). This module reads them back from a run
or a whole queue, one line per quantity (how many papers and rows report it, examples), and does two things with
the ones the user ticks -- nothing is asked of the model:

- write them into this dataset: remembered as an accepted review would remember them (registry: the column, the
  quantity's name, a compound's identity), so a rebuild (resume.py, free) writes the run's saved values;
- add them to the data pack (the user's own packs): a parameter of the pack's closest step (or a step 'Additions'),
  so later runs ask for it, or a compound of the chemistry step -- pack_drafting.apply_additions.

Assumed values (not stated in the paper) are never offered; values typed for a figure's axis only to this dataset.
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

MIN_PAPERS = 2               # offered ticked from this many papers on; the rest are listed on request


@dataclass
class FoundQuantity:
    """One quantity a run found without a column, over every paper that reported it."""
    kind: str                       # species / parameter / figure_axis
    name: str                       # as extracted ('Na2CO3', 'volume added: water'), the most frequent
    alias_name: str                 # what the registry remembers it by (the most frequent)
    column: str                     # the proposed column (editable in the window), the most frequent
    same_column: List[str] = field(default_factory=list)   # other names the run proposed this column for
    column_papers: int = 0          # papers that report the column under any name (this one's and the others')
    category: str = ""
    origin: str = ""                # the step that found it, most often
    role: str = ""                  # species: initial / sampled
    papers: List[str] = field(default_factory=list)
    rows: int = 0
    values: List[dict] = field(default_factory=list)     # the saved values (NewVariable dicts), for examples
    pubchem_cid: int = 0
    pubchem_synonyms: List[str] = field(default_factory=list)


    @property
    def numeric(self) -> bool:
        return any(v.get("value") is not None for v in self.values)

    @property
    def unit(self) -> str:
        units = Counter(v.get("unit") for v in self.values if v.get("unit"))
        return units.most_common(1)[0][0] if units else ""

    @property
    def uncertainties(self) -> bool:
        return any(v.get("err_plus") or v.get("err_minus") for v in self.values)

    def examples(self, n: int = 3) -> List[str]:
        """'12 mg (Smith2001)', one per paper first."""
        out, seen = [], set()
        for v in self.values:
            paper = v.get("_paper", "")
            if paper in seen:
                continue
            seen.add(paper)
            if v.get("value_text"):                 # as printed (its unit included)
                shown = v["value_text"]
            else:
                shown = (f"{v['value']:g}" if v.get("value") is not None else "") + \
                    (f" {v['unit']}" if v.get("unit") else "")
            out.append(shown + (f" ({paper})" if paper else ""))
            if len(out) >= n:
                break
        return out


def _runs(folder: Path) -> List[Path]:
    from parameter_extractor.unread_figures import run_folders
    return run_folders(folder)


def pack_of(folder: Path) -> str:
    """The data pack a run or queue was run with (its first paper's settings)."""
    from parameter_extractor.resume import saved_settings
    for run in _runs(folder):
        pack = saved_settings(run).get("pack")
        if pack:
            return pack
    return ""


def found_without_column(folder: Path, registry_path: Optional[Path] = None,
                         pack_id: Optional[str] = None) -> List[FoundQuantity]:
    """Every quantity the run (or the queue's papers) left out for want of a column, most papers first -- without
    the ones the registry has learnt since (a later review, an earlier growth)."""
    from parameter_extractor.registry import VariableRegistry, _alias_key, default_registry_path
    pack_id = pack_id or pack_of(folder)
    registry = None
    try:
        registry = VariableRegistry(registry_path or default_registry_path(), pack_id or None)
    except (KeyError, ValueError):
        pass
    found: Dict[tuple, FoundQuantity] = {}
    for run in _runs(folder):
        path = Path(run) / "new_variables.json"
        try:
            saved = json.loads(path.read_text()) if path.is_file() else {}
        except (OSError, ValueError):
            continue
        paper = Path(run).name.rsplit("_", 1)[0]
        for v in saved.get("left_out", []):
            kind = v.get("kind", "")
            if kind == "assumed_value" or not v.get("proposed_column"):
                continue
            alias = v.get("alias_name") or v.get("name", "")
            if registry is not None and registry.alias_for(kind, alias):
                continue                                   # learnt since: a rebuild writes it already
            # one line per name, as in the review: a name sharing the proposed column may be another quantity ('pH
            # drop upon rehydration cycles' and 'number of wet-dry cycles', both cycle_number), so each is accepted
            # on its own (2026-12-01; it was one line per column, remembering every name found under it)
            q = found.setdefault(_alias_key(kind, alias), FoundQuantity(
                kind=kind, name=v.get("name", alias), alias_name=alias, column=v["proposed_column"],
                category=v.get("category", ""), role=v.get("role") or ""))
            if paper not in q.papers:
                q.papers.append(paper)
            q.rows += max(1, len(v.get("row_ids") or []))
            q.values.append(dict(v, _paper=paper))
            q.pubchem_cid = q.pubchem_cid or int(v.get("pubchem_cid") or 0)
            q.pubchem_synonyms = q.pubchem_synonyms or list(v.get("pubchem_synonyms") or [])
    for q in found.values():
        q.origin = Counter(v.get("origin", "") for v in q.values).most_common(1)[0][0]
        q.name = Counter(v.get("name", q.alias_name) for v in q.values).most_common(1)[0][0]
        q.column = Counter(v["proposed_column"] for v in q.values).most_common(1)[0][0]
    by_column: Dict[str, List[FoundQuantity]] = {}
    for q in found.values():
        by_column.setdefault(q.column, []).append(q)
    for same in by_column.values():
        for q in same:
            q.same_column = [o.name for o in same if o is not q]
            q.column_papers = len({p for o in same for p in o.papers})
    return sorted(found.values(), key=lambda q: (-len(q.papers), -q.rows, q.name.lower()))


# ---- this dataset ---------------------------------------------------------------------------------------------

def remember(quantities: Sequence[FoundQuantity], pack_id: str, registry_path: Optional[Path] = None) -> int:
    """Remember the quantities as an accepted review does (new_variables.apply_decisions): the column for this
    data pack, the quantity's name pointing to it, a compound's identity. A rebuild then writes their values."""
    from parameter_extractor.ingestion.new_variables import action_is_species_column
    from parameter_extractor.registry import VariableRegistry, default_registry_path
    registry = VariableRegistry(registry_path or default_registry_path(), pack_id)
    for q in quantities:
        registry.add_column(q.column, q.kind, note=f"accepted for '{q.name}' (found in {len(q.papers)} paper(s) "
                                                   f"of a run)", category=q.category)
        registry.add_alias(q.kind, q.alias_name, q.column)
        if q.kind == "species" and q.pubchem_cid:
            registry.remember_species_id(q.pubchem_cid, q.name)
        if q.kind == "species" and action_is_species_column(q.column):
            registry.remember_compound(q.name, q.pubchem_cid, q.pubchem_synonyms)
    registry.save()
    return len(quantities)


# ---- the data pack --------------------------------------------------------------------------------------------

def can_add(q: FoundQuantity) -> bool:
    """Whether the quantity can become part of a pack: not a figure's hand-typed axis column, nor an analysis
    setting (the analysis module's technique vocabulary records those; remembering it is enough)."""
    return q.kind in ("species", "parameter") and not q.column.startswith("analysis_")


def in_pack(q: FoundQuantity, pack_folder: Path) -> bool:
    """The pack has the column already (a step missed the value, another found it): remembering is enough."""
    from parameter_extractor.pack_editing import PackDraft
    draft = PackDraft.load(pack_folder)
    return q.column in set(draft.all_columns()) or q.column in set(draft.module_columns())


def suggestions(quantities: Sequence[FoundQuantity], pack_folder: Path) -> list:
    """The quantities as pack_drafting suggestions for the pack: a compound of the chemistry step (when the pack has
    it and the quantity is a compound column), else a parameter of the pack's step that found it, or its closest."""
    from parameter_extractor.ingestion.new_variables import action_is_species_column
    from parameter_extractor.ingestion.observations import unit_for_column
    from parameter_extractor.pack_drafting import (ProposedParameter, ProposedStage, Suggestion, SuggestedCompound,
                                                   _closest_stage)
    from parameter_extractor.pack_editing import PackDraft
    draft = PackDraft.load(pack_folder)
    chemistry = "chemistry" in draft.effective_steps()
    own_steps = {spec.get("name") for spec in draft.stages.values()}
    out = []
    have = set(draft.all_columns()) | set(draft.module_columns())
    for q in quantities:
        if not can_add(q) or q.column in have:
            continue
        have.add(q.column)                            # two names ticked for one column: one column
        reason = f"found in {len(q.papers)} paper(s), {q.rows} row(s): {', '.join(q.examples())}"
        if q.kind == "species" and chemistry and action_is_species_column(q.column):
            compound = SuggestedCompound(name=q.name, role="sampled" if q.role == "sampled" else "initial",
                                         papers=len(q.papers), reason=reason)
            out.append(Suggestion("compound", q.name, q.column, reason=reason, papers=len(q.papers),
                                  payload=(compound, "")))
            continue
        kind = "number" if q.numeric else "text"
        unit = (unit_for_column(q.column) or q.unit) if kind == "number" else ""
        param = ProposedParameter(column=q.column, unit=unit, kind=kind, category=q.category or "other",
                                  description=f"{q.name}, as the papers report it (e.g. {'; '.join(q.examples(2))}).",
                                  choices=[], uncertainties=q.uncertainties, papers=len(q.papers))
        stage = q.origin if q.origin in own_steps else _closest_stage(
            draft, [param], ProposedStage(name="additions", label="Additions", description=q.name, per="sample",
                                          keywords=[], parameters=[], rules=[], other_hint=""))
        out.append(Suggestion("parameter", q.column, q.name, reason=reason, papers=len(q.papers),
                              payload=(stage, param)))
    return out


def final_column(q: FoundQuantity, unit_system: str = "lab") -> str:
    """The column a parameter gets in the pack (pack_drafting.column_for, as apply_additions names it)."""
    from parameter_extractor.ingestion.observations import unit_for_column
    from parameter_extractor.pack_drafting import column_for
    if q.kind != "parameter":
        return q.column
    kind = "number" if q.numeric else "text"
    unit = (unit_for_column(q.column) or q.unit) if kind == "number" else ""
    return column_for(q.column, unit, kind, unit_system)[0]


def add_to_pack(quantities: Sequence[FoundQuantity], pack_folder: Path, pubchem=None) -> tuple:
    """Write the quantities into the pack (pack_drafting.apply_additions); (lines done, the pack's check). Their
    columns are first set to the names the pack gives them, so what's remembered and what the pack asks for match."""
    from parameter_extractor.pack_drafting import apply_additions
    from parameter_extractor.pack_editing import PackDraft, check
    system = PackDraft.load(pack_folder).manifest.get("unit_system") or "lab"
    for q in quantities:
        q.column = final_column(q, system)
    done, _ = apply_additions(pack_folder, suggestions(quantities, pack_folder), pubchem=pubchem)
    # a compound's own column (another measure or role than the chemistry step's mM: 'sampled_Gly_aq_%recovered')
    # joins the pack's columns, so the pack writes it directly from now on
    draft = PackDraft.load(pack_folder)
    have = set(draft.all_columns()) | set(draft.module_columns())
    extra = list(dict.fromkeys(q.column for q in quantities
                               if q.kind == "species" and can_add(q) and q.column not in have))
    if extra:
        draft.columns = list(draft.columns) + extra
        draft.save()
        done += [f"column {c}" for c in extra]
    return done, check(PackDraft.load(pack_folder))
