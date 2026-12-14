"""
Row types (the user, 2026-12-14: "Seeing that the figure 1 rows are not considered rows by the Standard Claude run, but
are considered rows by the local model, has convinced me that we should provide a better structure / definition for
what a row is ... allow for multiple types of 'rows' and corresponding 'sets of rows' to be defined for a pack").

A data pack may declare several kinds of row in pack.json, each with its own words for a group of them and for one of
them and a definition the row plan is told:

    "row_types": [
      {"id": "experiment", "name": "sample", "set_word": "experiment set", "row_word": "sample",
       "description": "one time point of an experiment, with its measured results"},
      {"id": "material", "name": "material", "set_word": "material table", "row_word": "material",
       "description": "one material the paper characterises (formula, source, surface area), without results"}
    ]

The first type is the pack's usual one: its words are the pack's `units` (set, sample) and the General tab edits them
too. A pack that declares none has one type made from `units`. Every row of the dataset gets `row_type` -- its type's
name -- right after `sample_id` (column_order.IDENTIFIERS).

Requests: with ONE type nothing changes in what the model is asked (no field, no rule). With two or more, every set
of the row plan gets `rt` (its type's id, required, one of the declared ids) and the row plan's rules list the types
with their definitions (stages/structure_planner.py).
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import List, Optional

COLUMN = "row_type"


@dataclass
class RowType:
    id: str
    name: str                     # the value written in the row_type column
    set_word: str                 # what one group of these rows is called
    row_word: str                 # what one of these rows is called
    description: str = ""         # what counts as one (told to the row plan when the pack has several types)

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v or k in ("id", "name")}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (text or "").strip().lower()).strip("_") or "row"


def from_manifest(manifest) -> List[RowType]:
    """The pack's row types, the usual one first. `manifest`: a PackManifest or the pack.json dict."""
    get = manifest.get if isinstance(manifest, dict) else (lambda k, d=None: getattr(manifest, k, d))
    units = get("units") or {}
    set_word, row_word = units.get("set", "set") or "set", units.get("sample", "sample") or "sample"
    declared = [t for t in (get("row_types") or []) if isinstance(t, dict)]
    out: List[RowType] = []
    for i, t in enumerate(declared):
        words = (set_word, row_word) if i == 0 else (str(t.get("set_word") or "set"), str(t.get("row_word") or "row"))
        name = str(t.get("name") or (words[1] if i else row_word)).strip()
        out.append(RowType(id=str(t.get("id") or slug(name)).strip(), name=name, set_word=words[0],
                           row_word=words[1], description=str(t.get("description") or "").strip()))
    if not out:
        out = [RowType(id=slug(row_word), name=row_word, set_word=set_word, row_word=row_word)]
    return out


def of_pack(pack=None) -> List[RowType]:
    from parameter_extractor import packs
    return from_manifest((pack or packs.current()).manifest)


def check(declared: List[dict]) -> List[str]:
    """Problems with a pack's declared row types (pack_editing.check)."""
    problems = []
    ids = [str(t.get("id", "")).strip() for t in declared]
    names = [str(t.get("name", "")).strip() for t in declared]
    if any(not i for i in ids) or any(not n for n in names):
        problems.append("row types: every type needs an id and a name")
    if len(set(ids)) != len(ids):
        problems.append("row types: two types with the same id")
    if len({n.lower() for n in names}) != len(names):
        problems.append("row types: two types with the same name")
    if len(declared) > 1 and any(not str(t.get("description", "")).strip() for t in declared):
        problems.append("row types: with more than one type, each needs a description (the row plan is told it "
                        "to decide which kind a group of rows is)")
    return problems


def plan_rule(types: List[RowType]) -> str:
    """The row plan's rule listing the types ('' with one type: the request stays as it was)."""
    if len(types) < 2:
        return ""
    lines = [f"Rows of different kinds: this research area has {len(types)} kinds of row. All the rows of one set "
             "are of one kind; give each set's kind in `rt` (its id):"]
    for t in types:
        lines.append(f"  - `{t.id}`: one row is one {t.row_word} (a set is one {t.set_word}) -- {t.description}")
    return "\n".join(lines)


def name_for(type_id: str, types: Optional[List[RowType]] = None) -> str:
    """The name written in row_type for a set's `rt`; the usual type's for '' or an id the pack doesn't have."""
    types = types or of_pack()
    return next((t.name for t in types if t.id == (type_id or "").strip()), types[0].name)
