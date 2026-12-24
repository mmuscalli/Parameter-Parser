"""
Flag settings and flag profiles: every kind of flag, its group, its conditions and how it is shown, editable in the
Flags window; the settings are shared by every model and data pack and kept as profiles, like the Models window's.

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
    ("reuse", "Answers reused from an earlier run"),
    ("table_check", "Table values a second reading disagrees with"),
    ("quotes", "Quotes that don't contain their value"),
    ("table_not_found", "Table values missing from a second reading"),
    ("scope", "Scope of this run (compounds, instrument families)"),
    ("source", "Where the paper's text came from"),
    ("cited", "Data reproduced from other publications"),
    ("new_variables", "New variables awaiting review"),
    ("derived", "Calculated by the app (not stated in the paper)"),
    ("composition", "Products without starting compounds"),
    ("shared", "Filled in from the other experiments (assumed shared)"),
    ("differs", "Not filled in: experiments disagree"),
    ("set_gap", "Starting compounds missing on some rows of a set"),
    ("for_solution", "Conditions given for a starting solution"),
    ("plan", "Sets that don't match the row plan"),
    ("structure", "Values that don't fit the paper's labels, tables or figures"),
    ("summary", "One row for the whole paper (no table or figure rows)"),
    ("reference", "Compared with reference data"),
    ("identity", "Compounds not directly named in their quote"),
    ("fits", "How the values were obtained (fitting models)"),
    ("analysis", "Analysis methods (techniques and instrument settings)"),
    ("repeats", "Left out as repeats of the solution chemistry"),
    ("votes", "Values the passes disagreed on (kept by majority)"),
    ("auto_figures", "Figures digitized automatically (check their points)"),
    ("rules", "Your own flag rules"),
    (PAPER_GROUP, "Whole paper"),
]

_K = Kind
CATALOGUE: Dict[str, Kind] = {k.id: k for k in [
    # values and their quotes
    _K("low_confidence", "Low model confidence", PAPER_GROUP,
       "The model rated its confidence in a value below the level set in its condition ('medium' or 'low')."),
    _K("out_of_range", "Value outside the plausible range", PAPER_GROUP,
       "A temperature outside the plausible range, a negative pressure, duration or concentration, a % yield outside "
       "0-100 (above 2 in a log10 column), or a concentration in water above the highest possible (limits below)."),
    _K("value_not_read", "Value not readable in its column's unit", PAPER_GROUP,
       "The model gave a value the app couldn't read as a number in its column's unit."),
    _K("value_pointer", "Value referenced, not given", PAPER_GROUP,
       "The model named where a value is ('see Table 1') instead of giving it: the value is missing."),
    _K("unit_conversion", "Unit unknown or repaired", PAPER_GROUP,
       "A unit the app doesn't know, a lost exponent ('10-4 M'), or a value repaired while converting it."),
    _K("value_range", "Range given instead of one value", PAPER_GROUP,
       "A value printed as a range, written as 'low:high' in a _range_ column."),
    _K("conflicting_values", "Conflicting values in the paper", PAPER_GROUP,
       "The paper gives two different values for the same cell (a set's starting concentration given twice, a "
       "calculation that disagrees with the stated value); neither is written."),
    _K("quote_unrelated", "Quote doesn't contain the value", "quotes",
       "A text value whose quote shares none of its distinctive words: the quote is in the paper, but not where the "
       "value is stated."),
    _K("identity_not_quoted", "Compound not directly named in quote", "identity",
       "The quote holds the value but not the compound's name: which compound the value belongs to was inferred by the "
       "model."),
    _K("ambiguous_paper_wide_species", "Compound given paper-wide and per set", PAPER_GROUP,
       "A starting compound given for the whole paper AND for some sets: probably a set's value missing its set; not "
       "applied."),
    _K("ambiguous_name", "Ambiguous compound name", PAPER_GROUP,
       "A name that could mean several compounds (TMP, p2A, ...); the app never matches it by itself."),
    _K("not_a_compound", "Listed as a compound, but isn't one", PAPER_GROUP,
       "Something the chemistry step listed as a compound that isn't one (a mixture, a material, a buffer name)."),
    _K("concentration_not_stated", "Starting compound without a concentration", PAPER_GROUP,
       "A starting compound the paper names without giving its concentration."),
    _K("pass_disagreement", "Passes gave different values", "votes",
       "With several passes, a value they didn't all give; the majority's value is kept."),
    # assumed and calculated values
    _K("assumed_value", "Value assumed by the model", PAPER_GROUP,
       "A value the model assumed rather than read from the paper; offered in the review, never written by itself."),
    _K("assumed_default", "Filled in by a default convention", PAPER_GROUP,
       "A value set by one of the app's conventions: room temperature = 25 °C, a sealed batch at 1 bar, bare 'water' = "
       "distilled water."),
    _K("assumed_shared", "Copied from the other experiments", "shared",
       "A value missing on some rows, filled in from the other rows of its set or paper (the Structure tab's 'If only "
       "some rows give it')."),
    _K("method_differs", "Not filled in: experiments disagree", "differs",
       "A value some rows give and others don't, left empty because the rows that give it disagree."),
    _K("derived_value", "Calculated by the app", "derived",
       "A value the app calculated (mixing, amounts, ratios, formulas) rather than read from the paper."),
    _K("not_calculated", "Calculation not possible", "derived",
       "A calculation the app couldn't make (a missing input, units that don't combine)."),
    _K("for_solution", "Condition applied from a starting solution", "for_solution",
       "A condition the paper gives for a starting solution, applied to every row with that composition."),
    _K("duplicate_removed", "Left out as a repeat", "repeats",
       "A value another step already gave (the solution chemistry), left out."),
    _K("lookup_unavailable", "Online lookup unavailable", PAPER_GROUP,
       "PubChem, CrossRef or the exoplanet archive couldn't be reached: names or values weren't checked."),
    # rows and their plan
    _K("plan_mismatch", "Set doesn't vary as planned", "plan",
       "A set whose rows don't have the condition the row plan says varies along it: a table was probably read "
       "incompletely."),
    _K("plan_merged", "Per-product rows merged", "plan",
       "A row plan with a row per product, merged back into one row per experiment."),
    _K("set_no_values", "Set with no values of its own", "plan",
       "A set whose rows got no value of their own from any step."),
    _K("set_gap", "Starting compound missing on some rows", "set_gap",
       "A starting compound given on most rows of a set but missing on a few (sets of at least the size below)."),
    _K("no_starting_composition", "Products without starting compounds", "composition",
       "Rows with products but no starting compounds."),
    _K("paper_summary", "One row for the whole paper", "summary",
       "No table or figure rows: one 'Paper summary' row of the values stated for the whole paper."),
    _K("summary_mixed", "Summary row mixes experiments", "summary",
       "A Paper summary row holding starting compounds of different experiments."),
    _K("possible_duplicate", "Figure may repeat a table", PAPER_GROUP,
       "A digitized figure that may plot the same data as a table."),
    _K("cited_data", "Data from another publication", "cited",
       "Rows whose data the paper reproduces from another publication (a review, a redrawn figure)."),
    _K("no_results", "No results found", PAPER_GROUP,
       "A paper (or a step) that gave no results."),
    # the paper's tables and figures
    _K("table_check", "Second reading of the table disagrees", "table_check",
       "A table value that a second reading (arXiv text, the PDF's text layer) gives differently."),
    _K("table_not_found", "Value missing from the table's second reading", "table_not_found",
       "A table value the second reading doesn't have in its row."),
    _K("label_compound", "Compound in the row label has no value", "structure",
       "A row whose label names a compound the row has no value for."),
    _K("repeated_result", "Same result on every row of a set", "structure",
       "A result identical on every row of a set (sets of at least the size below): probably copied."),
    _K("table_compound", "Compound in a table header has no values", "structure",
       "A compound a table's header names that got no values."),
    _K("figure_axis", "Axis calibration off from its tick labels", "structure",
       "A digitized figure whose axis calibration is off from the tick labels read on it (tolerances below)."),
    _K("figure_series", "Series stored under another compound", "structure",
       "A digitized series stored under a different compound than its legend names."),
    _K("figure_problem", "Figure not digitized", PAPER_GROUP,
       "A figure that couldn't be digitized or read automatically, or whose rows couldn't be made."),
    _K("auto_digitized", "Figure digitized automatically", "auto_figures",
       "A figure read automatically from its suggestions: check its points."),
    # new variables and scope
    _K("new_variable", "New variable awaiting review", "new_variables",
       "Values for columns outside the data pack's vocabulary, left out until accepted in the review."),
    _K("term_not_found", "Search term not in the paper", PAPER_GROUP,
       "A focus term of the run the paper doesn't mention."),
    _K("scope", "Scope of this run", "scope",
       "What the run was limited to (compounds, instrument families)."),
    _K("parameter_check", "Parameter answer contradicts the values", PAPER_GROUP,
       "'Answer for every value': the model said a parameter is reported (or not), and the values say otherwise."),
    # where the answers came from
    _K("paper_source", "Text not from the PDF's text layer", "source",
       "The paper's text came from somewhere other than its PDF's text layer (arXiv, recognised scanned pages)."),
    _K("reused_answer", "Answers reused from an earlier run", "reuse",
       "Answers reused from an earlier run (resume / rebuild)."),
    _K("local_model", "Answered by a local model (unvalidated)", PAPER_GROUP,
       "The run used a model server: its answers are unvalidated."),
    _K("other_assistant", "Answered by another assistant (unvalidated)", PAPER_GROUP,
       "The answers were imported from another assistant."),
    _K("analysis", "Analysis method notes", "analysis",
       "Notes about the analysis techniques and their instrument settings."),
    # reference data (reference_data.py: the NASA Exoplanet Archive for exoplanets)
    _K("reference_differs", "Differs from the reference data", "reference",
       "A value that differs from the reference dataset's (e.g. the NASA Exoplanet Archive's) by more than the "
       "paper's rounding."),
    _K("not_in_reference", "Value not in the reference data", "reference",
       "A value the run found that the reference dataset doesn't have (its record leaves it empty, or the row isn't "
       "in the reference at all)."),
    _K("reference_not_extracted", "Reference value not extracted", "reference",
       "A value the reference dataset has for this row that the run didn't find."),
    _K("reference_match", "Matches the reference data", "reference",
       "A row found in the reference dataset: how many of its values match."),
    _K("reference_filled", "Filled from the reference data", "reference",
       "Values filled from the reference dataset (catalogue names, position, brightness), not from the paper."),
    # exoplanets
    _K("fit_model", "Fitting model behind the values", "fits",
       "The fitting model behind a planet's values."),
    _K("multimodal", "Several posterior modes reported", "fits",
       "A posterior with several modes, each kept as a row."),
    _K("other_estimates", "Estimates by other methods kept", "fits",
       "Estimates by another method, each kept as a row."),
]}

# ---- the tier each kind is listed in (flag_review.py): 'check' -- a value that may be wrong; 'assumed' -- a value the app
# filled in; 'note' -- what was done, not a doubt. Only 'check' counts as things to check. Every kind of the catalogue
# is named here (a test fails otherwise); a flag profile's 'Listed as a note' moves a kind to the notes.
KIND_TIERS: Dict[str, str] = {
    **{k: "check" for k in (
        "low_confidence", "out_of_range", "value_not_read", "value_pointer", "unit_conversion", "value_range",
        "conflicting_values", "quote_unrelated", "identity_not_quoted", "ambiguous_paper_wide_species",
        "ambiguous_name", "not_a_compound", "concentration_not_stated", "pass_disagreement", "not_calculated",
        "lookup_unavailable", "plan_mismatch", "set_no_values", "set_gap", "no_starting_composition",
        "paper_summary", "summary_mixed", "possible_duplicate", "no_results", "table_check", "table_not_found",
        "label_compound", "repeated_result", "table_compound", "figure_axis", "figure_series", "auto_digitized",
        "new_variable", "parameter_check", "reference_differs", "not_in_reference")},
    **{k: "assumed" for k in ("assumed_value", "assumed_default", "assumed_shared", "for_solution", "cited_data",
                              "reference_filled")},
    **{k: "note" for k in (
        "method_differs", "derived_value", "duplicate_removed", "plan_merged", "figure_problem", "term_not_found",
        "scope", "paper_source", "reused_answer", "local_model", "other_assistant", "analysis", "reference_match",
        "reference_not_extracted", "fit_model", "multimodal", "other_estimates")},
}


def kind_tier(kind_id: str) -> str:
    """A kind's tier (a rule of the user's own, or a kind not in the catalogue: 'check')."""
    return KIND_TIERS.get(kind_id or "", "check")


# ---- the Flag settings window's sections: kinds of flag by what they are about (the window
# listed each Things to check group with its flags under it -- most groups hold one flag of nearly the same words, so
# every line came twice). A group is where Things to check lists a flag; a section is only the window's order.
SECTIONS: List[Tuple[str, str, Tuple[str, ...]]] = [
    ("values", "Values and their quotes",
     ("low_confidence", "out_of_range", "value_not_read", "value_pointer", "unit_conversion", "value_range",
      "conflicting_values", "quote_unrelated", "identity_not_quoted", "ambiguous_paper_wide_species", "ambiguous_name", "not_a_compound",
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
    ("reference", "Reference data",
     ("reference_differs", "not_in_reference", "reference_not_extracted", "reference_match", "reference_filled")),
    ("exoplanets", "Exoplanets",
     ("fit_model", "multimodal", "other_estimates")),
]


# ---- how each kind is checked, so that kinds without conditions also say what raises them. Per kind: WHEN in a run it is raised, what it LOOKS AT, and the TEST with the numbers it uses. Numbers
# that are conditions are named as such (editable in a profile); the others are fixed in the app -- a rule of the
# user's own (flag_rules.py) can flag the same thing another way. A test fails on a kind missing here.
WHEN_STEPS = "after the model's answers come back, while the rows are built"
WHEN_ROWS = "on the finished rows, before the dataset is written"
WHEN_READ = "while the paper is read, before any model request"
HOW: Dict[str, Tuple[str, str, str]] = {
    "low_confidence": (WHEN_ROWS, "the confidence ('high', 'medium', 'low') each step gave each value",
                       "A row's lowest confidence among its measured values, or a paper-wide method value's, is below "
                       "the condition 'Flag values whose confidence is below' ('high' built in). 'medium' ones are "
                       "notes."),
    "out_of_range": (WHEN_ROWS, "initial_ and sampled_temperature_C, initial_pressure_bar, duration_hr, every "
                     "compound's mM, _%yield and _%recovered column, every '_aq_' concentration",
                     "A temperature outside the conditions' lowest to highest plausible temperature (-20 to 400 °C "
                     "built in); a negative pressure, duration or concentration; a % yield or % recovered outside 0 to "
                     "100, or in a log10 / ln column above the log of 100 % (2 / 4.61; negative logs are fine); a concentration in water above the condition 'Highest "
                     "concentration in water' (55,500 mM built in; water itself skipped)."),
    "value_not_read": (WHEN_STEPS, "each value a step gave, against its column's unit",
                       "The value can't be read as a number in the column's unit (text where a number belongs, "
                       "several numbers in one value)."),
    "value_pointer": (WHEN_STEPS, "each value offered for a new column (ingestion/new_variables.is_pointer)",
                      "The value starts as a pointer ('see', 'listed in', 'per table', 'values in') and has no number "
                      "besides its references (Table 1, Fig. 3b, S2): it isn't offered for a column, and the values "
                      "it points to are missing."),
    "unit_conversion": (WHEN_STEPS, "each value's printed unit, against the unit table (units.py)",
                        "The unit isn't in the table, an exponent was lost ('10-4 M' printed for 10⁻⁴ M), or the value "
                        "was repaired to convert it. Units are never guessed: the value is left out or kept as printed."),
    "value_range": (WHEN_STEPS, "values printed as a range ('20-25 °C')",
                    "Every range: written as 'low:high' in the column's _range_ column instead of the plain column."),
    "conflicting_values": (WHEN_STEPS, "a set's starting concentrations; formulas' results; row labels",
                           "The same cell gets two different values: a starting compound given twice for one set with "
                           "nothing saying which sample each is for; a pack formula's result differs from the paper's "
                           "value by more than 1 % and 0.05 (fixed); a value that disagrees with its row's label by more "
                           "than 2 % (fixed). Neither value is chosen for you."),
    "quote_unrelated": (WHEN_ROWS, "each text value and its quote (numbers aren't checked: they are often converted)",
                        "The value has 2 or more distinctive words (4 letters or more) and its quote contains none of "
                        "them (fixed). Values the app composes, notes, methods and references are skipped."),
    "identity_not_quoted": (WHEN_STEPS, "each compound's name and its quote",
                            "The quote doesn't name the compound (it was drawn as a structure, or called 'the acid'): "
                            "the number is quoted, which compound it is was inferred. One flag per compound."),
    "ambiguous_paper_wide_species": (WHEN_STEPS, "starting compounds given for the whole paper",
                                     "The same compound is also given for particular sets: the paper-wide value is "
                                     "probably a set's value missing its set, and is not applied."),
    "ambiguous_name": (WHEN_STEPS, "compound names, against names.AMBIGUOUS",
                       "The name is on the list of names the app never matches by itself (TMP, p2A, ...)."),
    "not_a_compound": (WHEN_STEPS, "what the chemistry step listed as compounds",
                       "The name rules read it as a mixture, a material or a buffer name rather than a compound."),
    "concentration_not_stated": (WHEN_STEPS, "the chemistry step's starting compounds",
                                 "A starting compound with no concentration or amount given."),
    "pass_disagreement": (WHEN_STEPS, "the answers of each pass (Options: passes 2 or 3)",
                          "Passes gave different values for the same cell, or only some passes found it. The most common "
                          "value among the passes that give one is kept (a tie: the earliest pass's); with a majority, "
                          "a note."),
    "assumed_value": (WHEN_STEPS, "values a step marked as assumed",
                      "The step said the paper doesn't state it. Offered in the review, never written by itself."),
    "assumed_default": (WHEN_STEPS, "temperatures, pressures and solvents given in words",
                        "'room / ambient temperature' became 25 °C, 'atmospheric pressure' 1 bar, a sealed batch with "
                        "no pressure 1 bar, bare 'water' distilled water (fixed conventions)."),
    "assumed_shared": (WHEN_ROWS, "columns some rows of a set (or the paper) give and others don't",
                       "The rows that give it agree, so the others were filled in with that value: the data pack's "
                       "Structure tab, 'If only some rows give it'."),
    "method_differs": (WHEN_ROWS, "the same columns as above", "The rows that give it disagree: nothing is filled in."),
    "derived_value": (WHEN_ROWS, "the app's calculations (mixing, amounts, ratios, labels) and the pack's formulas",
                      "A value the app calculated rather than read. One flag per calculation, not per row."),
    "not_calculated": (WHEN_ROWS, "the pack's formulas", "An input is missing on some rows, a division by zero, or "
                       "the formula can't be read."),
    "for_solution": (WHEN_ROWS, "conditions the steps gave for a named starting solution",
                     "Applied to every row whose starting compounds match that solution."),
    "duplicate_removed": (WHEN_STEPS, "configurable steps' values against the solution chemistry's",
                          "The same compound and value another step already gave: left out."),
    "lookup_unavailable": (WHEN_STEPS, "PubChem, CrossRef, the NASA Exoplanet Archive", "The service couldn't be "
                           "reached (Settings > lookups, or offline)."),
    "plan_mismatch": (WHEN_ROWS, "each set's 'varies' in the row plan, against its rows' values",
                      "The rows don't differ in what the plan says varies along the set: a table probably read "
                      "incompletely."),
    "plan_merged": ("on the row plan, before the other steps", "the row plan's samples",
                    "The plan made a row per product (products in the row labels): merged back into a row per "
                    "experiment."),
    "set_no_values": (WHEN_ROWS, "each set's cells", "No step gave any row of the set a value of its own (values on "
                      "every row of the paper alike don't count when the paper has 2+ sets)."),
    "set_gap": (WHEN_ROWS, "starting compounds on the rows of each set",
                "In a set of at least the condition 'Smallest set checked' (3 built in): most rows give the compound "
                "with one value and a few don't (fixed: the rows with it outnumber those without; a compound swapped "
                "for another isn't a gap). Rows reproduced from another paper are skipped."),
    "no_starting_composition": (WHEN_ROWS, "every row's compound columns",
                                "The row has products (sampled_ columns) but no starting compound (initial_ / stock_)."),
    "paper_summary": (WHEN_ROWS, "the rows made", "No table or figure rows: one 'Paper summary' row holds the values "
                      "stated for the whole paper."),
    "summary_mixed": (WHEN_ROWS, "the Paper summary row's starting compounds",
                      "They come from different experiments of the paper."),
    "possible_duplicate": (WHEN_ROWS, "each digitized figure's plan", "The figure-reading step said the figure may plot "
                           "data a table already gives."),
    "cited_data": (WHEN_STEPS, "row plan sets and figures", "The paper reproduces the data from another publication "
                   "(a review, a redrawn figure): the rows carry original_data_reference."),
    "no_results": (WHEN_STEPS, "each step's answer", "The step (or every step) returned nothing."),
    "table_check": (WHEN_ROWS, "table values, against a second reading (arXiv text, else the PDF's text layer)",
                    "The second reading has the row but a different number (equal to 1 part in a million counts as "
                    "the same; fixed)."),
    "table_not_found": (WHEN_ROWS, "the same", "The second reading doesn't have the value in that row."),
    "label_compound": (WHEN_ROWS, "each row's label and its compound columns",
                       "The label names a compound the row has no value for (or a different one)."),
    "repeated_result": (WHEN_ROWS, "measured results across the rows of each set",
                        "A result identical on every row of a set of at least the condition 'Smallest set checked' "
                        "(3 built in): probably copied."),
    "table_compound": (WHEN_ROWS, "compounds in a saved table's header", "No row from that table has a value for one "
                       "of them."),
    "figure_axis": (WHEN_ROWS, "each digitized figure's axes, against the tick labels read on the image",
                    "A tick label is off from the calibration by more than the conditions' tolerances (5 % of the axis "
                    "span on a linear axis, 15 % of the value on a log axis built in)."),
    "figure_series": (WHEN_ROWS, "each digitized series' compound and the figure's legend",
                      "The series is stored under another compound than its legend names."),
    "figure_problem": ("while figures are digitized", "the chosen figures", "A figure couldn't be digitized or read "
                       "automatically, or its rows couldn't be made."),
    "auto_digitized": ("while figures are digitized", "figures read automatically from their suggestions",
                       "Every one: check its points against the annotated image."),
    "new_variable": ("at the review of new variables", "values for columns outside the data pack's vocabulary",
                     "Left out until accepted in the review (accepted names are remembered)."),
    "term_not_found": (WHEN_READ, "a focused search's terms", "The paper doesn't mention the term."),
    "scope": (WHEN_STEPS, "the run's limits", "The run was limited to some compounds or instrument families."),
    "parameter_check": (WHEN_ROWS, "'Answer for every value': the model's reported / not reported answer per parameter",
                        "The answer and the values disagree (reported but no value, or a value but 'not reported')."),
    "paper_source": (WHEN_READ, "where the paper's text came from", "arXiv's text, text recognised on scanned pages, or "
                     "supplementary information read with the paper."),
    "reused_answer": ("at the start of a resume or rebuild", "the earlier run's saved answers", "Every reused answer."),
    "local_model": ("at the start of a run", "the model profile", "The run used a model server: every run so."),
    "other_assistant": ("at the start of a run", "imported answers", "The answers came from another assistant."),
    "analysis": (WHEN_STEPS, "the analysis step's techniques and settings", "Notes on techniques and instrument "
                 "settings (outside the vocabulary, or given for several sets)."),
    "reference_differs": (WHEN_ROWS, "each row's values, against the reference dataset's record for the same paper "
                          "(the NASA Exoplanet Archive's parameter set from this paper)",
                          "A value differs from the reference's by more than the paper's rounding (0.5 % or half the "
                          "last printed digit, whichever is larger; fixed). Names worded differently and uncertainties "
                          "within 20 % are minor differences, listed with the matches."),
    "not_in_reference": (WHEN_ROWS, "the same", "The row gives a value the reference's record leaves empty (only "
                         "where the record takes such values from this paper), or the row isn't in the reference: "
                         "the planet isn't in the archive, or the archive has no parameter set from this paper."),
    "reference_not_extracted": (WHEN_ROWS, "the same", "The reference's record has a value, of a column the data pack "
                                "has, that the row doesn't give."),
    "reference_match": (WHEN_ROWS, "the same", "The row was found in the reference: how many values match within "
                        "the rounding, the minor differences, and values matched by another recorded estimate."),
    "reference_filled": (WHEN_ROWS, "catalogue columns no step fills", "Empty catalogue columns (names, position, "
                         "brightness, detection flags) filled from the reference's record."),
    "fit_model": (WHEN_STEPS, "each planet's fitting step", "The fitting model behind the values."),
    "multimodal": (WHEN_STEPS, "posteriors", "The paper reports several modes: each is a row."),
    "other_estimates": (WHEN_STEPS, "planet values", "Another method's estimate is reported too: each is kept."),
}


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
    """A kind's entry; one the catalogue doesn't list (a newer or a step's own) in the Whole paper group; a rule's
    (flag_rules.py) under 'Your own flag rules'."""
    if kind_id and kind_id.startswith("rule."):
        return Kind(kind_id, f"Your rule '{kind_id[5:]}'", "rules", "A flag rule of a flag profile.")
    return CATALOGUE.get(kind_id) or Kind(kind_id, (kind_id or "flag").replace("_", " ").capitalize(), PAPER_GROUP, "")


# ---- profiles -----------------------------------------------------------------------------------------------------

@dataclass
class Profile:
    id: str
    name: str
    kinds: Dict[str, dict] = field(default_factory=dict)        # {kind: {shown, label, group}} -- only changes
    conditions: Dict[str, object] = field(default_factory=dict)  # {key: value} -- only changes
    groups: Dict[str, str] = field(default_factory=dict)        # the profile's own groups {id: title}
    rules: List[dict] = field(default_factory=list)             # the user's own flag rules (flag_rules.py)
    built_in: bool = False

    # what a flag of a kind looks like under this profile
    def shown(self, kind_id: str) -> str:
        value = (self.kinds.get(kind_id) or {}).get("shown", "check")
        return value if value in SHOWN else "check"

    def label(self, kind_id: str) -> str:
        rule = self.rule(kind_id)
        return ((self.kinds.get(kind_id) or {}).get("label") or (rule or {}).get("name") or kind(kind_id).label)

    def rule(self, kind_id: str) -> Optional[dict]:
        """The profile's rule a 'rule.<id>' kind is about."""
        if not kind_id.startswith("rule."):
            return None
        return next((r for r in self.rules if r.get("id") == kind_id[5:]), None)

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
        return bool(self.kinds or self.conditions or self.groups or self.rules)

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "kinds": self.kinds, "conditions": self.conditions,
                "groups": self.groups, "rules": self.rules}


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
        st = path.stat()
        stamp = (str(path), st.st_mtime_ns, st.st_size)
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


# kinds renamed since profiles were saved: a profile's setting for the old one applies to the new one
RENAMED = {"archive_check": "reference_differs", "archive_match": "reference_match"}


def renamed(kinds: dict) -> dict:
    """A profile's {kind: setting} with renamed kinds under their new names (a group 'archive' is now 'reference')."""
    out = {}
    for kid, setting in (kinds or {}).items():
        if isinstance(setting, dict) and setting.get("group") == "archive":
            setting = dict(setting, group="reference")
        out.setdefault(RENAMED.get(kid, kid), setting)
    return out


def profiles() -> List[Profile]:
    """The built-in profile, then the user's."""
    out = [cautious()]
    for d in _read().get("profiles", []):
        if isinstance(d, dict) and d.get("id") and d.get("id") != BUILT_IN:
            from parameter_extractor.flag_rules import normal
            out.append(Profile(str(d["id"]), str(d.get("name") or d["id"]), renamed(dict(d.get("kinds") or {})),
                               dict(d.get("conditions") or {}), dict(d.get("groups") or {}),
                               [normal(r) for r in d.get("rules") or [] if isinstance(r, dict) and r.get("id")]))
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
    global _cache
    _cache = (None, {})       # read again: two saves can share a modified time (Windows updates it coarsely)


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
