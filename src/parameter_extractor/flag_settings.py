"""
Flag settings and flag profiles (the user, 2026-12-14: "flagging logic should be restructured so that it can be easily
edited in its own tab / window ... adjust individual flags (or groups of flags), their conditions, and any relevant
grouping or descriptive characteristics ... flagging logic is shared across models and data packs; it should likely
stay that way, but [it] could usefully employ profiles like we currently have in the Models window").

CATALOGUE: every kind of flag the app raises -- its words, the group Things to check lists it under, and what raises
it. GROUPS: those groups, in the order Things to check shows them (flags about one row are listed under the row).
CONDITIONS: the thresholds that decide whether some flags are raised, with their defaults; the checks read them through
`condition()`.

A PROFILE changes any of that: per kind how it's shown -- 'check' (listed), 'note' (listed; the Flagged values window
shows notes only on request, like 'medium' confidence) or 'hidden' (not shown, but KEPT in the run's
plausibility_flags.json with "hidden": true -- nothing is lost: another profile, or a rebuild, shows it again) --, its
label and its group (a group of the profile's own too), and the conditions. Profiles are shared by every data pack and
model, in <app data>/flag_profiles.json with the one in use; the built-in 'Cautious' (every flag, the defaults) can't
be changed. Unchanged settings: every run as before (replays byte-identical).

Shown / label / group apply to what's on screen at once, earlier runs included; conditions apply to new runs and
rebuilds (the checks run then).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BUILT_IN = "cautious"
SHOWN = ("check", "note", "hidden")
SHOWN_WORDS = {"check": "Listed", "note": "Listed as a note", "hidden": "Hidden (kept on file)"}
PAPER_GROUP = "paper"              # flags no other group takes
ROW_GROUP = "row"                  # flags about one row: listed under the row


@dataclass(frozen=True)
class Kind:
    id: str
    label: str
    group: str
    description: str              # what raises it, in words


@dataclass(frozen=True)
class Condition:
    key: str                      # '<kind>.<name>'
    kind: str
    label: str
    default: object
    minimum: float = 0.0
    maximum: float = 0.0
    step: float = 1.0
    unit: str = ""
    choices: Tuple[str, ...] = ()  # a choice instead of a number
    help: str = ""


# ---- the groups, in Things to check's order ------------------------------------------------------------------------
GROUPS: List[Tuple[str, str]] = [
    ("reuse", "Reused from an earlier run"),
    ("table_check", "Table values a second reading disagrees with"),
    ("quotes", "Quotes that don't contain their value"),
    ("table_not_found", "Table values not found in their row of a second reading"),
    ("scope", "Scope of this run (compounds / instrument families)"),
    ("source", "Where the text came from"),
    ("cited", "Data reproduced from other publications"),
    ("new_variables", "New variables not added to the CSV"),
    ("derived", "Calculated by the app (not stated in the paper)"),
    ("composition", "Products without a starting composition"),
    ("shared", "Filled in from the other experiments (assumed shared)"),
    ("differs", "Differs between experiments (not filled in)"),
    ("set_gap", "Starting compounds missing on some rows of a set"),
    ("for_solution", "Conditions given for a starting solution"),
    ("plan", "Tables probably read incompletely"),
    ("structure", "Values that don't fit the paper's labels, tables or figures"),
    ("summary", "One row for the whole paper (no table or figure rows)"),
    ("archive", "Checked against the NASA Exoplanet Archive"),
    ("identity", "Species identified without being named in the quote"),
    ("fits", "How the values were obtained (fitting models)"),
    ("analysis", "Analysis methods (techniques and instrument settings)"),
    ("repeats", "Left out as repeats of the solution chemistry"),
    ("votes", "Passes disagreed (value kept by vote)"),
    ("auto_figures", "Figures digitized automatically (check their points)"),
    (PAPER_GROUP, "Whole paper"),
]

_K = Kind
CATALOGUE: Dict[str, Kind] = {k.id: k for k in [
    # values and their quotes
    _K("low_confidence", "The model wasn't sure", PAPER_GROUP,
       "A value the model gave with less confidence than the level set below ('medium' or 'low')."),
    _K("out_of_range", "Outside the usual range", PAPER_GROUP,
       "A temperature outside the plausible range, a negative pressure, duration or concentration, a % yield outside "
       "0-100, or a concentration in water above the highest possible (conditions below)."),
    _K("value_not_read", "A value that couldn't be read", PAPER_GROUP,
       "A value the model gave that the app couldn't read as a number in its column's unit."),
    _K("unit_conversion", "Unit or format problem", PAPER_GROUP,
       "A unit the app doesn't know, a lost exponent ('10-4 M'), or a value repaired while converting it."),
    _K("value_range", "A range, not one value", PAPER_GROUP,
       "Values printed as ranges, written as 'low:high' in a _range_ column."),
    _K("conflicting_values", "The paper gives different values", PAPER_GROUP,
       "Two different values for the same cell (a set's starting concentration given twice, a calculation that "
       "disagrees with the stated value); neither is written."),
    _K("quote_unrelated", "The quote doesn't contain the value", "quotes",
       "A text value whose quote shares none of its distinctive words: the quote is in the paper, but not where the "
       "value is said."),
    _K("identity_not_quoted", "Which compound it is was inferred", "identity",
       "A compound whose name isn't in its quote: the model inferred which one it is."),
    _K("ambiguous_paper_wide_species", "Paper-wide and per set", PAPER_GROUP,
       "A starting compound given for the whole paper AND for some sets: probably a set's value missing its set; "
       "not applied."),
    _K("ambiguous_name", "A name that could be several compounds", PAPER_GROUP,
       "A compound name the app never matches by itself (TMP, p2A, ...)."),
    _K("not_a_compound", "Not a compound", PAPER_GROUP,
       "Something the chemistry step listed as a compound that isn't one (a mixture, a material, a buffer name)."),
    _K("concentration_not_stated", "Concentration not stated", PAPER_GROUP,
       "A starting compound the paper names without a concentration."),
    _K("pass_disagreement", "The passes disagreed", "votes",
       "With several passes, a value they didn't all agree on (a majority's value kept: a note)."),
    # assumed and calculated values
    _K("assumed_value", "Assumed, not stated in the paper", PAPER_GROUP,
       "A value the model assumed; offered in the review, never written by itself."),
    _K("assumed_default", "Filled in by a convention", PAPER_GROUP,
       "A value set by one of the app's conventions: room temperature = 25 °C, a sealed batch at 1 bar, bare "
       "'water' = distilled water."),
    _K("assumed_shared", "Assumed the same as the other experiments", "shared",
       "A value filled in from the other rows of its set or paper (the Structure tab's 'If only some rows give it')."),
    _K("method_differs", "Differs between experiments (not filled)", "differs",
       "A value some rows give and the others don't, not filled in because the rows that give it disagree."),
    _K("derived_value", "Calculated by the app", "derived",
       "A value the app calculated (mixing, amounts, ratios, formulas) rather than read from the paper."),
    _K("not_calculated", "Couldn't be calculated", "derived",
       "A calculation the app couldn't make (a missing input, units that don't combine)."),
    _K("for_solution", "Given for a starting solution", "for_solution",
       "A condition the paper gives for a starting solution, applied to every row with that composition."),
    _K("duplicate_removed", "Left out as a repeat", "repeats",
       "A value another step already gave (the solution chemistry), left out."),
    _K("lookup_unavailable", "A lookup couldn't be reached", PAPER_GROUP,
       "PubChem, CrossRef or the exoplanet archive couldn't be reached: names or values weren't checked."),
    # rows and their plan
    _K("plan_mismatch", "Rows lack what their row plan says varies", "plan",
       "A set whose rows don't have the condition the row plan says varies along it: a table probably read "
       "incompletely."),
    _K("plan_merged", "Rows per product merged into one per experiment", "plan",
       "A row plan with a row per product, merged back into one row per experiment."),
    _K("set_no_values", "Sets with no values of their own", "plan",
       "Sets whose rows got no value of their own from any step."),
    _K("set_gap", "Missing on some rows of its set", "set_gap",
       "A starting compound given on most rows of a set but missing on a few (sets of at least the size below)."),
    _K("no_starting_composition", "Products without a starting composition", "composition",
       "Rows with products but no starting compounds."),
    _K("paper_summary", "One row for the whole paper", "summary",
       "No table or figure rows: one 'Paper summary' row of the values stated for the whole paper."),
    _K("summary_mixed", "Probably from different experiments", "summary",
       "A Paper summary row holding starting compounds of different experiments."),
    _K("possible_duplicate", "Possibly the same data twice", PAPER_GROUP,
       "A digitized figure that may plot the same data as a table."),
    _K("cited_data", "Data reproduced from another publication", "cited",
       "Rows whose data the paper reproduces from another publication (a review, a redrawn figure)."),
    _K("no_results", "No results found", PAPER_GROUP,
       "A paper (or a step) that gave no results."),
    # the paper's tables and figures
    _K("table_check", "A second reading of the table disagrees", "table_check",
       "A table value that a second reading (arXiv text, the PDF's text layer) gives differently."),
    _K("table_not_found", "Not found in its row of the table's text", "table_not_found",
       "A table value the second reading doesn't have in its row."),
    _K("label_compound", "The row's label names a compound it lacks", "structure",
       "A row whose label names a compound the row has no value for."),
    _K("repeated_result", "The same result on every row of a set", "structure",
       "A result identical on every row of a set (sets of at least the size below): probably copied."),
    _K("table_compound", "A compound in the table has no values", "structure",
       "A compound a table's header names that got no values."),
    _K("figure_axis", "A figure's axis disagrees with its tick labels", "structure",
       "A digitized figure whose axis calibration is off from the tick labels read on it (tolerances below)."),
    _K("figure_series", "A figure series under another compound", "structure",
       "A digitized series stored under another compound than its legend names."),
    _K("figure_problem", "A figure problem", PAPER_GROUP,
       "A figure that couldn't be digitized or read automatically, or whose rows couldn't be made."),
    _K("auto_digitized", "Digitized automatically", "auto_figures",
       "A figure read automatically from its suggestions: check its points."),
    # new variables and scope
    _K("new_variable", "New variables not added", "new_variables",
       "Values for columns outside the data pack's vocabulary, left out until accepted in the review."),
    _K("term_not_found", "A searched term wasn't found", PAPER_GROUP,
       "A focus term of the run the paper doesn't mention."),
    _K("scope", "Scope of this run", "scope",
       "What the run was limited to (compounds, instrument families)."),
    _K("parameter_check", "An answer for a parameter disagrees with its values", PAPER_GROUP,
       "'Answer for every value': the model said a parameter is reported (or not), and the values say otherwise."),
    # where the answers came from
    _K("paper_source", "Where the text came from", "source",
       "The paper's text came from somewhere other than its PDF's text layer (arXiv, recognised scanned pages)."),
    _K("reused_answer", "Reused from an earlier run", "reuse",
       "Answers reused from an earlier run (resume / rebuild)."),
    _K("local_model", "Answered by a local model", PAPER_GROUP,
       "The run used a model server: its answers are unvalidated."),
    _K("other_assistant", "Answered by another assistant", PAPER_GROUP,
       "The answers were imported from another assistant."),
    _K("analysis", "Analysis methods", "analysis",
       "Notes about the analysis techniques and their instrument settings."),
    # exoplanets
    _K("archive_check", "Differs from the NASA Exoplanet Archive", "archive",
       "A value that differs from the NASA Exoplanet Archive's."),
    _K("archive_match", "Matches the NASA Exoplanet Archive", "archive",
       "A planet found in the archive with the same values."),
    _K("fit_model", "How the values were fitted", "fits",
       "The fitting model behind a planet's values."),
    _K("multimodal", "Several modes reported", "fits",
       "A posterior with several modes, each kept as a row."),
    _K("other_estimates", "Other estimates reported", "fits",
       "Estimates by another method, each kept."),
]}

# ---- the Flag settings window's sections: kinds of flag by what they are about (the user, 2026-12-14: the window
# listed each Things to check group with its flags under it -- most groups hold one flag of nearly the same words, so
# every line came twice). A group is where Things to check lists a flag; a section is only the window's order.
SECTIONS: List[Tuple[str, str, Tuple[str, ...]]] = [
    ("values", "Values and their quotes",
     ("low_confidence", "out_of_range", "value_not_read", "unit_conversion", "value_range", "conflicting_values",
      "quote_unrelated", "identity_not_quoted", "ambiguous_paper_wide_species", "ambiguous_name", "not_a_compound",
      "concentration_not_stated", "pass_disagreement")),
    ("assumed", "Assumed and calculated values",
     ("assumed_value", "assumed_default", "assumed_shared", "method_differs", "derived_value", "not_calculated",
      "for_solution", "duplicate_removed", "lookup_unavailable")),
    ("rows", "Rows and the row plan",
     ("plan_mismatch", "plan_merged", "set_no_values", "set_gap", "no_starting_composition", "paper_summary",
      "summary_mixed", "possible_duplicate", "cited_data", "no_results")),
    ("tables_figures", "The paper's tables and figures",
     ("table_check", "table_not_found", "label_compound", "repeated_result", "table_compound", "figure_axis",
      "figure_series", "figure_problem", "auto_digitized")),
    ("scope", "New variables and the run's scope",
     ("new_variable", "term_not_found", "scope", "parameter_check")),
    ("source", "Where the answers came from",
     ("paper_source", "reused_answer", "local_model", "other_assistant", "analysis")),
    ("exoplanets", "Exoplanets",
     ("archive_check", "archive_match", "fit_model", "multimodal", "other_estimates")),
]


CONDITIONS: Dict[str, Condition] = {c.key: c for c in [
    Condition("low_confidence.below", "low_confidence", "Flag values whose confidence is below", "high",
              choices=("high", "medium"), help="'high': values the model gave 'medium' or 'low' confidence are "
              "flagged ('medium' ones as notes); 'medium': only 'low' ones."),
    Condition("out_of_range.temperature_min", "out_of_range", "Lowest plausible temperature", -20.0,
              -273.0, 5000.0, 5.0, "°C"),
    Condition("out_of_range.temperature_max", "out_of_range", "Highest plausible temperature", 400.0,
              -273.0, 5000.0, 10.0, "°C"),
    Condition("out_of_range.max_aqueous_mM", "out_of_range", "Highest concentration in water", 55500.0,
              1.0, 1e7, 500.0, "mM", help="Pure water is 55.5 M: no compound dissolved in water is more "
              "concentrated."),
    Condition("set_gap.min_rows", "set_gap", "Smallest set checked", 3, 2, 100, 1, "rows"),
    Condition("repeated_result.min_rows", "repeated_result", "Smallest set checked", 3, 2, 100, 1, "rows"),
    Condition("figure_axis.tolerance", "figure_axis", "Tolerance on a linear axis", 0.05, 0.0, 1.0, 0.01,
              "of the axis span"),
    Condition("figure_axis.log_tolerance", "figure_axis", "Tolerance on a log axis", 0.15, 0.0, 5.0, 0.05,
              "of the value"),
]}


def group_titles() -> Dict[str, str]:
    return dict(GROUPS)


def kind(kind_id: str) -> Kind:
    """A kind's entry; one the catalogue doesn't list (a newer or a step's own) in the Whole paper group."""
    return CATALOGUE.get(kind_id) or Kind(kind_id, (kind_id or "flag").replace("_", " ").capitalize(), PAPER_GROUP, "")


# ---- profiles -----------------------------------------------------------------------------------------------------

@dataclass
class Profile:
    id: str
    name: str
    kinds: Dict[str, dict] = field(default_factory=dict)        # {kind: {shown, label, group}} -- only changes
    conditions: Dict[str, object] = field(default_factory=dict)  # {key: value} -- only changes
    groups: Dict[str, str] = field(default_factory=dict)        # the profile's own groups {id: title}
    built_in: bool = False

    # what a flag of a kind looks like under this profile
    def shown(self, kind_id: str) -> str:
        value = (self.kinds.get(kind_id) or {}).get("shown", "check")
        return value if value in SHOWN else "check"

    def label(self, kind_id: str) -> str:
        return (self.kinds.get(kind_id) or {}).get("label") or kind(kind_id).label

    def group(self, kind_id: str) -> str:
        chosen = (self.kinds.get(kind_id) or {}).get("group")
        return chosen if chosen and chosen in self.all_groups() else kind(kind_id).group

    def all_groups(self) -> Dict[str, str]:
        """{id: title}, Things to check's order: the app's, the profile's own before Whole paper."""
        out = {gid: title for gid, title in GROUPS if gid != PAPER_GROUP}
        out.update(self.groups)
        out[PAPER_GROUP] = dict(GROUPS)[PAPER_GROUP]
        return out

    def condition(self, key: str):
        c = CONDITIONS[key]
        value = self.conditions.get(key, c.default)
        if c.choices:
            return value if value in c.choices else c.default
        try:
            return type(c.default)(value)
        except (TypeError, ValueError):
            return c.default

    def changed(self) -> bool:
        return bool(self.kinds or self.conditions or self.groups)

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "kinds": self.kinds, "conditions": self.conditions,
                "groups": self.groups}


def cautious() -> Profile:
    return Profile(BUILT_IN, "Cautious (every flag)", built_in=True)


def _path() -> Path:
    from parameter_extractor.registry import default_registry_path
    return default_registry_path().with_name("flag_profiles.json")


_cache: Tuple[object, dict] = (None, {})


def _read() -> dict:
    """flag_profiles.json (read again only when it changed: labels are looked up for every flag listed)."""
    global _cache
    path = _path()
    try:
        stamp = (str(path), path.stat().st_mtime_ns)
    except OSError:
        return {}
    if _cache[0] == stamp:
        return _cache[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        data = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        data = {}
    _cache = (stamp, data)
    return data


def profiles() -> List[Profile]:
    """The built-in profile, then the user's."""
    out = [cautious()]
    for d in _read().get("profiles", []):
        if isinstance(d, dict) and d.get("id") and d.get("id") != BUILT_IN:
            out.append(Profile(str(d["id"]), str(d.get("name") or d["id"]), dict(d.get("kinds") or {}),
                               dict(d.get("conditions") or {}), dict(d.get("groups") or {})))
    return out


def get(profile_id: str = "") -> Profile:
    """A profile by id; '' = the one in use; an unknown id = the built-in one."""
    wanted = profile_id or active_id()
    return next((p for p in profiles() if p.id == wanted), cautious())


def active_id() -> str:
    return str(_read().get("active") or BUILT_IN)


def save(all_profiles: List[Profile], active: str) -> None:
    """The user's profiles and the one in use."""
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"active": active if any(p.id == active for p in all_profiles) or active == BUILT_IN else BUILT_IN,
            "profiles": [p.to_dict() for p in all_profiles if not p.built_in]}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def new_id(name: str, taken) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "profile"
    out, n = base, 2
    while out in taken:
        out, n = f"{base}_{n}", n + 1
    return out


# ---- the profile a run uses (its checks read the conditions) --------------------------------------------------------

_in_use: Optional[Profile] = None


def use(profile_id: str = "") -> Profile:
    """The profile the checks of this run read (pipeline.finish; RunConfig.flag_profile, '' = the one in use)."""
    global _in_use
    _in_use = get(profile_id)
    return _in_use


def current() -> Profile:
    """The profile of the run under way (read once; `use` sets it at the start of every run)."""
    global _in_use
    if _in_use is None:
        _in_use = get()
    return _in_use


def condition(key: str):
    """A condition's value for the run under way (its default with the built-in profile)."""
    return current().condition(key)


def apply(paper_flags: list, row_flags: Dict[str, list], profile: Optional[Profile] = None) -> None:
    """Mark the run's flags as the profile says: 'note' -> minor, 'hidden' -> hidden (kept, not shown). With the
    built-in profile nothing changes."""
    profile = profile or current()
    if not profile.kinds:
        return
    for f in [*paper_flags, *(f for fs in row_flags.values() for f in fs)]:
        shown = profile.shown(f.kind)
        if shown == "note":
            f.minor = True
        elif shown == "hidden":
            f.hidden = True


def visible(flags: list, profile: Optional[Profile] = None, hidden_too: bool = False) -> list:
    """The flags to list on screen under `profile` (the one in use by default)."""
    if hidden_too:
        return list(flags)
    profile = profile or get()
    return [f for f in flags if profile.shown(getattr(f, "kind", "")) != "hidden"]


def is_note(flag, profile: Optional[Profile] = None) -> bool:
    profile = profile or get()
    return bool(getattr(flag, "minor", False)) or profile.shown(flag.kind) == "note"
