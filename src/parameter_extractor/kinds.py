"""
The user's changes to kinds of value (variable categories, variable_categories.py), as the pack editor makes them:
kept in the registry file's "categories" ({area: {"added": [...], "changed": {id: {field: value}}}}), saved as they
are made and applied at once (`vc.use_local`).

Areas: STANDARD holds changes to the kinds every data pack shares and the user's own shared kinds; a data pack's id
holds its changes to its own kinds (the pack's, its modules', and -- for that pack only -- the shared ones) and the
user's kinds added to it. A user's own data pack keeps its own kinds in pack.json instead (the pack editor's draft);
this store is for everything a pack's files don't hold.
"""
from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Dict, List, Optional

from parameter_extractor import variable_categories as vc
from parameter_extractor.registry import STANDARD, VariableRegistry

FIELDS = ("label", "description", "value_type", "max_words", "table_order", "model_assigns")
ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
WARNING = ("The app's own kinds of value are part of the instructions the model gets (names, descriptions, formats) "
           "and decide where columns sit. Changing them can make extraction differ from the app's tested behaviour.")


def _fields(kind: vc.VariableCategory) -> dict:
    out = {f: getattr(kind, f) for f in FIELDS}
    out["model_assigns"] = kind.assignable
    return out


class KindStore:
    def __init__(self, registry_path: Optional[Path]):
        self.path = Path(registry_path) if registry_path else None
        self.registry = VariableRegistry(self.path)
        self.edits: Dict[str, dict] = copy.deepcopy(self.registry.local_categories)

    # ---- what there is ---------------------------------------------------------------------------------------------
    def shared(self) -> List[vc.VariableCategory]:
        """The kinds every data pack shares, with the changes for every pack, the user's own shared ones included."""
        return vc.shared_categories(self.edits)

    def of_pack(self, pack) -> List[vc.VariableCategory]:
        """The pack's kinds as its runs get them (every change applied)."""
        return [c for c in vc.categories(pack, self.edits) if c.id not in vc.RESERVED_IDS]

    def shared_ids(self) -> set:
        return {c.id for c in vc.bundled_shared()} | {c["id"] for c in self.added(STANDARD)}

    def added(self, area: str) -> List[dict]:
        return self.edits.get(area, {}).get("added", [])

    def added_in(self, cid: str) -> Optional[str]:
        """The area a kind of the user's own was added to, else None (the app's)."""
        return next((area for area, e in self.edits.items() if any(c.get("id") == cid for c in e.get("added", []))),
                    None)

    def changed(self, cid: str, area: str) -> bool:
        return bool(self.edits.get(area, {}).get("changed", {}).get(cid))

    def kind(self, cid: str, area: str, pack=None) -> Optional[vc.VariableCategory]:
        """The kind as `area` has it: STANDARD -> as every pack gets it; a pack's id -> as that pack's runs get it."""
        kinds = self.shared() if area == STANDARD else self.of_pack(pack)
        return next((c for c in kinds if c.id == cid), None)

    def _base(self, cid: str, area: str, pack=None) -> Optional[vc.VariableCategory]:
        """The kind without `area`'s own change to it (what a change there is measured against)."""
        edits = copy.deepcopy(self.edits)
        edits.get(area, {}).get("changed", {}).pop(cid, None)
        kinds = vc.shared_categories(edits) if area == STANDARD else vc.categories(pack, edits)
        return next((c for c in kinds if c.id == cid), None)

    # ---- changes (saved at once) -------------------------------------------------------------------------------------
    def set(self, cid: str, area: str, values: dict, pack=None) -> None:
        """`values` (any of FIELDS) for `cid` in `area`: the user's own kind is rewritten; an app kind keeps only what
        differs from it."""
        values = {k: v for k, v in values.items() if k in FIELDS}
        own = next((c for c in self.added(area) if c.get("id") == cid), None)
        if own is not None:
            own.update(values)
        else:
            base = self._base(cid, area, pack)
            if base is None:
                raise KeyError(cid)
            before = _fields(base)
            diff = dict(self.edits.get(area, {}).get("changed", {}).get(cid, {}))
            for k, v in values.items():
                if v == before.get(k):
                    diff.pop(k, None)
                else:
                    diff[k] = v
            changed = self.edits.setdefault(area, {}).setdefault("changed", {})
            if diff:
                changed[cid] = diff
            else:
                changed.pop(cid, None)
        self.save()

    def reset(self, cid: str, area: str) -> None:
        self.edits.get(area, {}).get("changed", {}).pop(cid, None)
        self.save()

    def new_id(self, label: str) -> str:
        stem = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:30] or "kind"
        if not stem[0].isalpha():
            stem = "kind_" + stem
        taken = self.taken_ids()
        cid, n = stem, 2
        while cid in taken:
            cid, n = f"{stem}_{n}", n + 1
        return cid

    def taken_ids(self) -> set:
        """Every id a new kind can't take: the app's shared kinds, every data pack's own, the user's, the review's
        groups."""
        from parameter_extractor import packs
        ids = set(vc.RESERVED_IDS) | self.shared_ids()
        for pack in packs.available().values():
            try:
                ids |= {c.id for c in vc.bundled_own(pack)}
            except Exception:              # noqa: BLE001 -- a pack that can't load takes nothing
                pass
        for e in self.edits.values():
            ids |= {c.get("id") for c in e.get("added", [])}
        return ids

    def add(self, area: str, label: str, **values) -> str:
        cid = self.new_id(label)
        entry = {"id": cid, "label": label, "description": "", "value_type": "any", "max_words": 12,
                 "table_order": 500, "model_assigns": False}
        entry.update({k: v for k, v in values.items() if k in FIELDS})
        self.edits.setdefault(area, {}).setdefault("added", []).append(entry)
        self.save()
        return cid

    def rename(self, cid: str, new_id: str) -> Optional[str]:
        """A kind of the user's own gets another id; the problem, or None."""
        area = self.added_in(cid)
        if area is None:
            return "The app's kinds of value keep their id: data packs refer to it."
        if new_id == cid:
            return None
        if not ID_RE.match(new_id):
            return "An id is lower-case letters, digits and _, starting with a letter."
        if new_id in self.taken_ids():
            return f"'{new_id}' is already used."
        next(c for c in self.added(area) if c["id"] == cid)["id"] = new_id
        self.save()
        return None

    def remove(self, cid: str) -> bool:
        area = self.added_in(cid)
        if area is None:
            return False
        self.edits[area]["added"] = [c for c in self.added(area) if c.get("id") != cid]
        self.save()
        return True

    def used_by(self, cid: str) -> List[str]:
        """Remembered columns placed under the kind."""
        return [c for c, info in self.registry.all_columns.items() if info.get("category") == cid]

    def save(self) -> None:
        for area in list(self.edits):
            e = {k: v for k, v in self.edits[area].items() if v}
            if e:
                self.edits[area] = e
            else:
                del self.edits[area]
        # read again first: another window may have saved the registry since (remembered columns, ...)
        self.registry = VariableRegistry(self.path)
        for area in set(self.registry.local_categories) | set(self.edits):
            self.registry.set_local_categories(area, copy.deepcopy(self.edits.get(area, {})))
        self.registry.save()
        vc.use_local(self.registry.local_categories)
