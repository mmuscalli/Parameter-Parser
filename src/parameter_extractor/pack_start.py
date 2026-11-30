"""Where a new data pack should start, from the surveys of its papers (the user, 2026-11-30: the guided New data pack
window -- a new user shouldn't have to know which built-in pack, module or template fits their field). Local and
free: the surveys (pack_drafting.survey_papers) compared with what each of the app's own data packs records.

A surveyed variable counts as covered by a pack when the pack has its column -- as drafted (pack_drafting.column_for),
under the app's conventions (conventions.canonical: a reaction temperature is initial_temperature_C), as one of the
pack's modules records it (pack_drafting.covered_by_module), or, for the exoplanet pack, as an Archive quantity
(conventions.archive_column); a compound the papers name counts when the pack's compound vocabulary has it.

The share is taken over the variables two or more of the papers report (the field's common quantities; a single
paper's own are better left to drafting) -- calibrated 2026-11-30 on the accuracy batches' surveys: the prebiotic pack
covers 0.71-0.78 of P1's and P2's, the exoplanet pack 0.86 of E1's, the prebiotic pack 0.17-0.30 of P3's (impacts);
over every variable those were 0.35-0.48 against 0.08-0.14. With a single paper, every variable (COVERS_WELL_ONE).

The advice: use a built-in pack as it is when it covers COVERS_WELL of what the papers report; else draft one from the
papers (on the shared modules the papers call for -- the accuracy tests: a pack drafted from 5 papers matched the
built-in on its own batch and beat it outside its field). Copying a built-in pack or the empty template are always
offered too.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

COVERS_WELL = 0.6          # of the variables 2+ papers report
WORTH_NAMING = 0.25        # below it, no built-in pack is offered to use as it is
COVERS_WELL_ONE = 0.4      # of every variable, when no variable is reported twice
MIN_COMMON = 5             # common variables needed to judge by them


@dataclass
class StartAdvice:
    papers: int                                   # surveyed
    quantities: int                               # distinct variables over the papers
    row_unit: str                                 # what one row is, most often
    set_unit: str
    system: str                                   # 'lab' / 'astronomy' (conventions.unit_system)
    coverage: Dict[str, float] = field(default_factory=dict)      # built-in pack id -> share of variables covered
    modules: Dict[str, Dict[str, list]] = field(default_factory=dict)   # modules the papers call for (evidence)
    choice: str = "draft"                         # 'draft' or 'use'
    pack_id: str = ""                             # the built-in pack the advice is about (best coverage)
    reason: str = ""

    @property
    def best(self) -> float:
        return self.coverage.get(self.pack_id, 0.0)


def _covered(variable, pack, draft, module_ids, module_columns, system) -> bool:
    from parameter_extractor.conventions import archive_column, canonical
    from parameter_extractor.pack_drafting import _slug, column_for, covered_by_module
    have = set(draft.all_columns()) | set(module_columns)
    column = column_for(variable.column, variable.unit, variable.kind, system)[0]
    names = {column, _slug(variable.column)}
    conv = canonical(variable.column, variable.unit, variable.kind, variable.description)
    if conv is not None:
        if not conv.column:                       # recorded by the app itself (a sample's time: duration_hr)
            return True
        names.add(conv.column)
    if names & have:
        return True
    if pack.id == "exoplanets" and archive_column(column):
        return True
    return bool(covered_by_module(column, variable.kind, module_ids, module_columns))


def advise(papers: Sequence) -> StartAdvice:
    """The advice for surveyed papers (pack_drafting.SurveyedPaper with a survey)."""
    from parameter_extractor import packs, pack_modules
    from parameter_extractor.conventions import unit_system
    from parameter_extractor.pack_editing import PackDraft
    good = [p for p in papers if p.survey and p.survey.variables]
    every = [v for p in good for v in p.survey.variables]
    counts = Counter(k for p in good for k in {v.column.strip().lower() for v in p.survey.variables})
    common = [v for v in every if counts[v.column.strip().lower()] >= 2]
    variables = common if len(common) >= MIN_COMMON else every
    threshold = COVERS_WELL if variables is common else COVERS_WELL_ONE
    distinct = {v.column.strip().lower() for v in every}
    system = unit_system([v.unit for v in every if v.kind != "text"])
    row = Counter(p.survey.row_unit for p in good if p.survey.row_unit).most_common(1)
    sets = Counter(p.survey.set_unit for p in good if p.survey.set_unit).most_common(1)
    advice = StartAdvice(papers=len(good), quantities=len(distinct), row_unit=row[0][0] if row else "",
                         set_unit=sets[0][0] if sets else "", system=system)
    advice.modules = pack_modules.evidence_for(good) if good else {}
    for pack_id, pack in packs.available().items():
        draft = PackDraft.load(pack.folder)
        if not draft.builtin:
            continue
        module_ids = [m.id for m in draft.linked_modules()]
        module_columns = draft.module_columns()
        species = {s.lower() for s in draft.species}
        covered = sum(_covered(v, pack, draft, module_ids, module_columns, system) for v in variables)
        advice.coverage[pack_id] = round(covered / len(variables), 3) if variables else 0.0
    if advice.coverage and max(advice.coverage.values()) > 0:
        advice.pack_id = max(advice.coverage, key=advice.coverage.get)
    label = packs.available()[advice.pack_id].label if advice.pack_id else ""
    from parameter_extractor import modules as module_store
    known = {**module_store.available(), **module_store.core()}
    modules = ", ".join(known[m].label if m in known else m for m in advice.modules)
    if advice.pack_id and advice.best >= threshold:
        advice.choice = "use"
        advice.reason = (f"'{label}' already records {advice.best:.0%} of what these papers commonly report: use it "
                         f"as it is (its rules are tested), or copy it to change it. A pack drafted from the papers "
                         f"would also work (measured: about as accurate).")
    else:
        advice.reason = ((f"The app's own data packs record at most {advice.best:.0%} of what these papers commonly "
                          f"report ('{label}'). " if advice.best >= WORTH_NAMING else
                          "None of the app's own data packs records much of what these papers report. ")
                         + "Draft a data pack from them: its columns come from the papers"
                         + (f", on the shared parts they call for ({modules})" if modules else "") + ".")
    return advice


def most_reported(papers: Sequence, n: int = 8) -> List[tuple]:
    """[(name, papers)] of the variables the most papers report (the window's summary)."""
    counts: Counter = Counter()
    names: Dict[str, str] = {}
    for p in papers:
        if not (p.survey and p.survey.variables):
            continue
        for key in {v.column.strip().lower() for v in p.survey.variables}:
            counts[key] += 1
        for v in p.survey.variables:
            names.setdefault(v.column.strip().lower(), v.name)
    return [(names[k], c) for k, c in counts.most_common(n)]


# ---- reviewing a draft as a dataset (the guided window's third page) ------------------------------------------------

@dataclass
class ReviewItem:
    column: str
    unit: str
    kind: str
    description: str
    category: str                  # the category's label
    step: str                      # the step's label
    papers: int = 0                # how many surveyed papers report it
    examples: List[str] = field(default_factory=list)


def review_items(result) -> List[ReviewItem]:
    """The drafted pack's own columns, as the window lists them (pack_drafting.DraftResult)."""
    from parameter_extractor.pack_drafting import _examples, _slug
    from parameter_extractor.pack_editing import PackDraft
    draft = PackDraft.load(result.pack.folder)
    m = draft.manifest
    labels = {c.get("id"): c.get("label", c.get("id")) for c in m.get("variable_categories", [])}
    category_of = {col: labels.get(cid, cid) for cid, entry in (m.get("category_columns") or {}).items()
                   for col in (entry.get("columns", []) if isinstance(entry, dict) else entry)}
    examples = _examples(result.papers)
    out = []
    for spec in draft.stages.values():
        for e in spec.get("parameters", []):
            proposed = result.by_column.get(e["column"])
            seen = examples.get(_slug(proposed.column), []) if proposed else []
            out.append(ReviewItem(column=e["column"], unit=e.get("unit", ""), kind=e.get("kind", "number"),
                                  description=e.get("description", ""), category=category_of.get(e["column"], ""),
                                  step=spec.get("label") or spec.get("name", ""),
                                  papers=proposed.papers if proposed else 0,
                                  examples=[f"{x} ({name})" for name, x in seen[:3] if x]))
    return out


def apply_review(folder, keep: Dict[str, bool], renames: Dict[str, str], set_word: str = "",
                 sample_word: str = "") -> List[str]:
    """Write what the review changed: columns unticked are taken out of their step (and the pack's columns),
    renamed ones renamed everywhere the pack names them, the words for a set / a row. Lines done."""
    import re as _re
    from parameter_extractor.pack_editing import PackDraft
    draft = PackDraft.load(folder)
    done = []
    gone = {c for c, k in keep.items() if not k}
    renames = {a: b.strip() for a, b in renames.items() if b.strip() and b.strip() != a and a not in gone}
    for a, b in renames.items():
        if not _re.fullmatch(r"[A-Za-z0-9_%()\-.,+']+", b):
            raise ValueError(f"'{b}' can't be a column name: letters, digits and _ % ( ) - . , + ' only.")
    for spec in draft.stages.values():
        params = []
        for e in spec.get("parameters", []):
            if e["column"] in gone:
                done.append(f"left out {e['column']}")
                continue
            if e["column"] in renames:
                done.append(f"{e['column']} -> {renames[e['column']]}")
                e = dict(e, column=renames[e["column"]])
            params.append(e)
        spec["parameters"] = params
    draft.columns = [renames.get(c, c) for c in draft.columns if c not in gone]
    for cid, entry in (draft.manifest.get("category_columns") or {}).items():
        if isinstance(entry, dict) and "columns" in entry:
            entry["columns"] = [renames.get(c, c) for c in entry["columns"] if c not in gone]
    units = draft.manifest.setdefault("units", {})
    for key, word in (("set", set_word), ("sample", sample_word)):
        if word.strip() and units.get(key) != word.strip():
            units[key] = word.strip()
            done.append(f"a {key} is called '{word.strip()}'")
    draft.save()
    return done
