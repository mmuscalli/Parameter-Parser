"""
How a run's flags are presented for review: each flag in a TIER, and the same flag on several rows as ONE entry.

Tiers (flag_settings.KIND_TIERS per kind, a flag profile can move a kind to Notes):
- check:   a value that may be wrong (low confidence, a quote that doesn't hold it, out of range, a table disagreeing).
- assumed: a value the app filled in by a convention or from other experiments (25 °C ambient, 1 bar, distilled
           water, the same as the other sets, not detected written as 0).
- note:    what was done, not a doubt (analysis settings recorded, formula columns, answers reused, figures not read
           automatically, minor 'medium' confidence notes).
Only the check tier is counted as "things to check"; the others are listed and counted on their own. Nothing is
dropped: every flag stays in plausibility_flags.json and in its tier.

Entries: flags of the same kind with the same words are one entry, whatever rows they are on (a row's 'medium'
confidence note repeated on 23 rows was 23 entries), ticked once for all of them; the checked marks stay per flag
(corrections.flag_key), so older marks and the Flagged values window agree.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

TIERS: List[Tuple[str, str]] = [("check", "To check"), ("assumed", "Assumed by the app"), ("note", "Notes")]
TIER_HELP = {
    "check": "Values that may be wrong: compare them with the paper.",
    "assumed": "Values the app filled in by a convention or from the other experiments: confirm or correct them.",
    "note": "What was done (settings recorded, columns calculated, answers reused, figures not read) and minor "
            "notes: nothing to fix unless it surprises you.",
}
# a 'Calculated by the app' flag whose value stands in for one the paper doesn't give: assumed, not a note
_ASSUMED_DERIVED = ("reports as not detected", "detected without an amount")


def tier(flag, profile=None) -> str:
    """The tier a flag is listed in."""
    from parameter_extractor import flag_settings
    profile = profile or flag_settings.get()
    kind = getattr(flag, "kind", "") or ""
    if getattr(flag, "minor", False) or profile.shown(kind) == "note":
        return "note"
    if kind == "derived_value" and any(w in (flag.message or "") for w in _ASSUMED_DERIVED):
        return "assumed"
    return flag_settings.kind_tier(kind)


_ITEM = re.compile(r"\s*;\s*")


def compact(message: str) -> str:
    """A message's list of values with each value once ('a = 1; b = 2; a = 1; b = 2' -> 'a = 1; b = 2 (each ×2)')
    -- for showing only; the flag keeps its words."""
    head, sep, tail = (message or "").partition(": ")
    if not sep or ";" not in tail:
        return message or ""
    end = ""
    if tail.endswith("."):
        tail, end = tail[:-1], "."
    items = [x for x in _ITEM.split(tail) if x]
    seen: Dict[str, int] = {}
    for x in items:
        seen[x] = seen.get(x, 0) + 1
    if len(seen) == len(items):
        return message
    times = set(seen.values())
    shown = "; ".join(f"{x} (×{n})" if len(times) > 1 and n > 1 else x for x, n in seen.items())
    suffix = f" (each ×{times.pop()})" if len(times) == 1 else ""
    return f"{head}{sep}{shown}{suffix}{end}"


@dataclass
class Entry:
    """One line of the review: a flag, and the rows (if any) where the same flag was raised."""
    flag: object
    tier: str
    group: str
    members: List[Tuple[str, object]] = field(default_factory=list)     # (row id or '', flag), every one merged

    @property
    def kind(self) -> str:
        return getattr(self.flag, "kind", "") or ""

    @property
    def rows(self) -> List[str]:
        return [r for r, _f in self.members if r]

    def keys(self) -> List[str]:
        from parameter_extractor import corrections as corr
        return [corr.flag_key(f, r) for r, f in self.members]

    def where(self) -> str:
        """The flag's place in the paper; for a flag on rows, the rows."""
        rows = self.rows
        if rows:
            return f"row {rows[0]}" if len(rows) == 1 else f"{len(rows)} rows"
        f = self.flag
        return ", ".join(x for x in (getattr(f, "source", "") or "", f"p. {f.page}" if getattr(f, "page", None)
                                     else "") if x)


def entries(paper_flags: list, row_flags: Dict[str, list], profile=None, hidden_too: bool = False) -> List[Entry]:
    """The run's flags as review entries, in the order they were raised (paper flags first, then rows'); the same
    (kind, words) once, with every row it was on."""
    from parameter_extractor import flag_settings
    profile = profile or flag_settings.get()
    out: List[Entry] = []
    by_words: Dict[Tuple[str, str], Entry] = {}
    pairs = [("", f) for f in paper_flags] + [(r, f) for r, fs in row_flags.items() for f in fs]
    for row_id, f in pairs:
        if not flag_settings.visible([f], profile, hidden_too):
            continue
        words = (getattr(f, "kind", "") or "", f.message or "")
        entry = by_words.get(words)
        if entry is None:
            entry = by_words[words] = Entry(f, tier(f, profile), profile.group(words[0]))
            out.append(entry)
        entry.members.append((row_id, f))
    return out


def counts(listed: List[Entry]) -> Dict[str, int]:
    out = {t: 0 for t, _label in TIERS}
    for e in listed:
        out[e.tier] += 1
    return out


def to_check(paper_flags: list, row_flags: Dict[str, list], profile=None) -> int:
    """How many things to check a run has (its check tier's entries)."""
    return counts(entries(paper_flags, row_flags, profile))["check"]


def summary_line(listed: List[Entry]) -> str:
    """'12 to check · 3 assumed · 40 notes' (the tiers that have entries)."""
    n = counts(listed)
    words = {"check": "to check", "assumed": "assumed", "note": "note" if n["note"] == 1 else "notes"}
    return "  ·  ".join(f"{n[t]:,} {words[t]}" for t, _label in TIERS if n[t]) or "Nothing was flagged"


def subject(flag, columns: Optional[List[str]] = None) -> str:
    """The column a flag is about, by its words (for grouping across papers): the first dataset column it names,
    else ''."""
    if not columns:
        return ""
    from parameter_extractor import flag_targets
    index = flag_targets.Index([], header=columns)
    found = flag_targets._columns(flag, index)
    return found[0] if found else ""
