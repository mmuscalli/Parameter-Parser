"""Walkthroughs of the data pack editor's pages: optional, one page at a time, started for the page shown by the
button at the bottom left of the editor.

Never started by themselves: the button under the editor's sidebar (PackEditor.start_page_tour) starts the one for the
page shown. Each is a GuidedTour (gui/tour.py) on the editor window: the step's controls highlighted and usable, the
rest dimmed; leaving the page or closing the editor ends it. `page_steps(editor, name)` gives a page's steps; every
page in the editor has some (tests/test_editor_tours.py)."""
from __future__ import annotations

from typing import Callable, Dict, List

from parameter_extractor.gui.tour import Step, rich


def _actions_on(e, page: str) -> list:
    """The pack-wide action buttons (Suggest additions…, Remembered…) placed on that page."""
    holder = e.tab(page)
    return [b for buttons in e._actions.values() for b in buttons if holder.isAncestorOf(b)]


SUGGEST = ("Suggest additions from papers…", "Surveys a few new sample papers with the AI model (cheap) for what this "
           "data pack lacks: columns, steps, rules, compounds. You choose what's added.")
REMEMBERED = ("Remembered from your reviews…", "What you accepted while reviewing runs: columns, synonyms, compound "
              "names. Kept apart from the data pack, it applies on top of it.")


def _map(e) -> List[Step]:
    return [
        Step("The map", rich("Your data pack as one picture, read from left to right.", [
            ("The paper", "What every request reads: its text, tables and figures."),
            ("Steps", "One request to the AI model per paper each, coloured by where they come from. The calculations "
                      "done on your computer are listed below them."),
            ("Levels", "The paper, a group of rows and a row, as lanes. Each card in a lane is a kind of value "
                       "recorded at that level.")],
            "It shows the data pack as saved: Save updates it."), lambda: [e.map_canvas]),
        Step("Follow a part", rich("The lines show which step fills which kind of value.", [
            ("Hover", "Over a step to light up what it fills, or over a kind of value to see what fills it."),
            ("Click", "Opens a part in place, with everything about it."),
            ("Double-click", "Goes to the page where it's edited (that ends this walkthrough)."),
            ("Right-click", "Lists every place it's edited.")]), lambda: [e.map_canvas]),
        Step("Zoom, move, export", rich("", [
            ("Zoom and move", "Pinch or Ctrl+scroll to zoom, drag to move."),
            ("Fit to window", "Shows the whole map again."),
            ("Hide sidebar", "Gives the map the window's full width."),
            ("Export image…", "Saves the map as a PNG or SVG, for a figure or a slide.")]), lambda: [e.map_bar]),
    ]


def _overview(e) -> List[Step]:
    return [
        Step("What happens to each paper", rich("Everything done with a paper, in the order it happens.", [
            ("Requests", "Every request to the AI model, and where it comes from: the app, this data pack or one of "
                         "its modules."),
            ("Calculations", "What's done afterwards on your computer (free).")],
            "It shows the data pack as saved: Save updates it."), lambda: [e.overview]),
        Step("Improving the data pack", rich("", [SUGGEST, REMEMBERED]), lambda: _actions_on(e, "Overview")),
    ]


def _general(e) -> List[Step]:
    return [
        Step("Name and description", rich("", [
            ("Name", "How the data pack is listed in the app."),
            ("ID", "Fixed: it names the data pack's folder."),
            ("Description", "The research area it's for."),
            ("Open folder", "Shows the data pack's files.")]),
             lambda: [e.label_edit, e.id_label, e.desc_edit, e.open_folder_btn]),
        Step("Improve this data pack", rich("The same two tools as on the Overview page.", [SUGGEST, REMEMBERED]),
             lambda: [e.general_improve]),
        Step("Row options", rich("What a group of rows and one row are called in this research area. For example:", [
            ("Prebiotic chemistry", "An experiment set, and a sample (one time point)."),
            ("Exoplanets", "A host star, and a planet.")],
            "The same words are on the Structure page: changing one changes the other."), lambda: [e.general_rows]),
        Step("Units for suggested new columns", rich("When a paper reports a value this data pack has no column for, "
                                                     "the review suggests a new column named with its unit (e.g. "
                                                     "added_buffer_volume_mL).", [
            ("One unit per kind of quantity", "Concentration, volume, time, temperature, ...: the unit its suggested "
                                              "columns get. Values are converted to it."),
            ("As usual", "The app's own choice, shown in brackets.")],
            "Columns that already exist keep their units."), lambda: [e.general_units]),
        Step("Optimization and Focused Search", rich("Two settings that trade cost against accuracy. Click to show "
                                                     "them.", [
            ("Focused searches plan rows first", "More accurate rows, a little more cost."),
            ("Collapsed spaces", "The paper's text is sent with long runs of spaces collapsed: about 20% cheaper on "
                                 "table-heavy papers.")]), lambda: [e.optimization_btn]),
        Step("Built-in steps", rich("Steps written in the app's code, switched on here.", [],
                                    "Most new data packs use none: their values come from configurable steps (the "
                                    "Steps page) and from the modules they link."), lambda: [e.general_steps]),
        Step("Calculations", rich("Done on your computer on the rows, after the model's answers, from top to bottom.", [
            ("Tick", "To use a calculation."),
            ("Move up / Move down", "To change the order.")],
            "Formulas (their own page) cover calculations within a row, without code."), lambda: [e.general_calcs]),
    ]


def _structure(e) -> List[Step]:
    s = e.structure_page
    return [
        Step("Levels", rich("A paper is divided into groups of rows; each group holds rows, the dataset's rows.", [
            ("The words", "What a group and a row are called in your research area (the same as on the General "
                          "page)."),
            ("The picture", "The levels in your words, each with the kinds of value recorded for it.")]),
             lambda: [s.group_word, s.row_word, s.picture]),
        Step("Kinds of row", rich("Most research areas have one kind of row. Add another when papers report two kinds "
                                  "of thing as rows, e.g. experiments' samples and materials characterised without "
                                  "results; each kind gets groups of its own.", [
            ("Add a kind of row / Remove", "Above the list; select a kind to edit it."),
            ("Its name", "Written in every row's <i>row_type</i> column."),
            ("Its words and what one row is", "What its groups and rows are called, and a definition the row plan "
                                              "is given when there is more than one kind.")],
            "The first kind's words are the data pack's own (the General page's)."),
             lambda: [s.types_list, s.add_type_btn, s.remove_type_btn, s.type_name, s.group_word, s.row_word,
                      s.type_description]),
        Step("What each kind of value is recorded for", rich("One line per kind of value.", [
            ("Recorded for", "The paper, each group or each row. This arranges results by group and in the nested "
                             "record (JSON); the dataset table holds the same values either way."),
            ("If only some rows give it", "Leave the others empty, or fill them in from their group or from the "
                                          "whole paper.")],
            "Filled values are marked as assumed and listed under Things to check. Nothing is filled when the rows "
            "that give it disagree."), lambda: [s.table]),
        Step("Single values with their own setting", rich(
            "For a column that shouldn't follow its kind's setting: e.g. a duration, which differs from row to row "
            "and should never be filled in.", [
                ("To add one", "Type its name, click Add, then choose its setting in the list.")]),
             lambda: [s.columns, s.new_column, s.add_column_btn, s.remove_column_btn]),
        Step("Advanced", rich("How many levels a paper's record may have.", [
            ("Four by default", "The paper, its groups, a run (where a group holds several experiments, each sampled "
                                "over time) and the rows.")],
            "Raise it only for a research area that needs more."), lambda: [s.advanced_btn]),
    ]


def _modules(e) -> List[Step]:
    return [
        Step("The modules", rich("Shared parts that several data packs link: steps, calculations, columns, rules, "
                                 "vocabularies.", [
            ("Tick / untick", "Links or unlinks a module."),
            ("Linked, not copied", "An improvement to a module reaches every data pack that links it."),
            ("Core modules", "The ones at the top: part of every data pack.")]), lambda: [e.module_table]),
        Step("The selected module", rich("", [
            ("What it brings", "Its steps, calculations and columns."),
            ("This data pack's settings for it", "For a linked module: switch parts off, store a value in another "
                                                 "unit, change trigger words, add rules.")],
            "Only your changes are kept (the list says <i>changed</i>); the rest follows the module."),
             lambda: [e.module_scroll]),
    ]


def _columns(e) -> List[Step]:
    return [
        Step("The columns", rich("The dataset's columns, grouped by kind of value, in the order the dataset writes "
                                 "them.", [
            ("Unit", "The end of the name (temperature_C, pressure_bar); values are converted into it."),
            ("Filled by", "The step or calculation that fills it."),
            ("Rename and move", "Double-click to rename; drag to reorder, or onto another kind of value to move it.")],
            "The columns every dataset has (paper, authors, DOI, ...) are added automatically."),
             lambda: [e.column_tree]),
        Step("Adding columns", rich("", [
            ("Add…", "A column you name yourself."),
            ("Build columns…", "Columns in the app's formats: compounds identified on PubChem, or a value with its "
                               "unit and the step that asks for it."),
            ("Find compounds / tidy names…", "Identifies the compounds already named in the columns; you review "
                                             "everything before it's changed.")]),
             lambda: [e.column_add_btn, e.column_remove_btn, e.build_values_btn, e.column_compounds_btn]),
        Step("Must answer", rich("Select columns and click <b>Must answer</b>: every run with this data pack then has "
                                 "to say whether each paper reports them.", [
            ("The answers", "Reported / not reported / unclear, in parameter_checks.csv."),
            ("Which columns", "A step's values and compound columns.")],
            "Kept in your app data and saved at once; works on the app's own data packs too."),
             lambda: [e.require_btn, e.unrequire_btn]),
        Step("A kind of value's settings", rich("Click a column or a kind of value to see its settings here.", [
            ("Settings", "Its name and description, the type of value, the level it's recorded for, and how missing "
                         "values are filled in (as on the Structure page)."),
            ("Change for", "A kind every data pack shares: change it for all of them, or keep a version for this "
                           "data pack only. Reset puts it back."),
            ("Add a kind of value…", "Makes a new one.")],
            "This pack's own kinds are saved with it; the others are kept in your app data at once, so they can be "
            "changed in the app's own data packs too."), lambda: [e.category_panel, e.add_kind_btn]),
    ]


def _shared_kinds(e) -> List[Step]:
    k = e.shared_kinds
    return [
        Step("Shared kinds of value", rich("The kinds of value every data pack has: what a column holds, and where "
                                           "its block sits in the dataset.", [
            ("The list", "Choose one to see its settings. <i>changed</i>: you changed one of the app's; <i>yours</i>: "
                         "one you added."),
            ("Add a kind of value", "One of your own, in every data pack.")]), lambda: [k.list, k.add_btn]),
        Step("Its settings", rich("Changed for every data pack at once, and saved as you change them.", [
            ("Name and description", "The description is what the model is told the kind holds."),
            ("Value format", "One number with a unit, text, or either."),
            ("Table order", "Where its block of columns sits (lower = further left)."),
            ("Reset / Remove", "Reset puts one of the app's back; Remove takes away one of yours.")],
            "A data pack can keep its own version of one: on its Columns tab, 'Change for: This data pack only'."),
             lambda: [k.form, k.reset_btn, k.remove_btn]),
    ]


def _compounds(e) -> List[Step]:
    return [
        Step("The compound vocabulary", rich("The compounds this data pack knows, used by the chemistry step.", [
            ("Names", "The model is asked to use these names; their columns are written without a review."),
            ("PubChem CID", "Identifies the compound, so a paper's other names for it are matched to it."),
            ("Filter", "Type to find one.")],
            "Compounds you accept while reviewing runs are remembered for you, not added here."),
             lambda: [e.compound_filter, e.compound_table]),
        Step("Adding and tidying compounds", rich("", [
            ("Add compound…", "One by hand."),
            ("Add compounds from PubChem…", "Type names or formulas: they're identified and get their columns."),
            ("Remove", "Removes the selected compounds."),
            ("Find compounds / tidy names…", "Identifies the compounds named in the data pack's columns and "
                                             "examples on PubChem (free); you review everything before it's changed."),
            ("Look up missing CIDs on PubChem", "Fills in the ones without a CID.")],
            "Check the titles PubChem finds: a first hit can be the wrong compound."),
             lambda: [e.compound_add_btn, e.build_compounds_btn, e.compound_remove_btn, e.compound_find_btn,
                      e.lookup_btn]),
    ]


def _pick_stage(e) -> None:
    if e.stage_list.count() and e.stage_list.currentRow() < 0:
        e.stage_list.setCurrentRow(0)


def _steps(e) -> List[Step]:
    return [
        Step("Configurable steps", rich("This data pack's own steps.", [
            ("Each step", "One request to the AI model for every paper it runs for; several run at once."),
            ("From linked modules", "Their steps are listed below, and adjusted on the Modules page."),
            ("New… / Duplicate / Remove", "At the bottom of the list.")]),
             lambda: [e.stage_list, e.module_stages_note] + e.stage_buttons),
        Step("Built-in steps", rich("Steps written in the app's code that this data pack or its modules switch on.",
                                    [], "Select one to see what it reads, records and fills. They can't be edited."),
             lambda: [e.builtin_list]),
        Step("A step's settings", rich("", [
            ("Basics", "Its name, the instruction to the model, whether its values belong to single rows or whole "
                       "groups, and which papers it runs for: every paper, or those with its trigger words or kinds "
                       "of experiments."),
            ("Advanced", "The model's role, pictures of tables, collecting values that have no column, uncertainty "
                         "columns and extra rules.")]),
             lambda: [e.stage_scroll], show=lambda: _pick_stage(e)),
        Step("Parameters", rich("The columns the step fills, one per line.", [
            ("Column and unit", "The unit is the end of the column's name."),
            ("Kind and description", "The type of value, and the description the model reads."),
            ("Allowed words, Whole no., ±", "The only words allowed for a text value, whole numbers, and ± "
                                            "uncertainty columns."),
            ("Add parameter, Remove, Up / Down", "Under the list: the order is the order the model is asked in.")]),
             lambda: [e.p_table] + e.param_buttons, show=lambda: _pick_stage(e)),
    ]


def _rules(e) -> List[Step]:
    r = e.rules_page
    return [
        Step("The prompts", rich("The app's shared prompts this data pack can add rules to: planning a paper's rows, "
                                 "its details, ...", [
            ("Click one", "To see it, with what it's for and how many rules it has.")]), lambda: [r.prompt_list]),
        Step("Its parts", rich("The chosen prompt, laid out in its parts, as the model reads them.", [
            ("A part's title", "Click it to open or close the part; it says how many lines the part has.")]),
             lambda: [p.toggle for p in r.findChildren(_part_class()) if p.isVisible()][:4]),
        Step("Its rules", rich("This data pack's rules are in the outlined box, at their place in the prompt.", [
            ("A rule", "One short instruction."),
            ("Add rule, double-click, Up / Down", "Add, edit and order them."),
            ("From linked modules", "Their rules are listed under yours.")]), lambda: [r.rules_box]),
        Step("The whole prompt", rich("<b>Show the whole prompt…</b> shows it put together as it's sent, with your "
                                      "rules (also ones not saved yet)."), lambda: [r.show_btn]),
    ]


def _part_class():
    from parameter_extractor.gui.rules_page import _Part
    return _Part


def _formulas(e) -> List[Step]:
    return [
        Step("Formulas", rich("Calculations without code: each fills its column on every row where its inputs have "
                              "values, after the review.", [
            ("Order", "Top to bottom: a formula can use the columns of the ones above it."),
            ("Units", "Convert in the formula, e.g. <span style='white-space:nowrap'>temperature_K = temperature_C + 273.15</span>."),
            ("If the paper already gives a value", "Keep the paper's and flag a difference, keep the paper's, or "
                                                   "use the formula's.")]),
             lambda: [e.f_table] + e.formula_buttons),
        Step("Writing one", rich("", [
            ("Columns", "Click one to put it into the formula at the cursor."),
            ("What a formula can use", "The functions and conditions, listed beside it.")]),
             lambda: [e.f_columns_box, e.f_reference]),
        Step("Try it", rich("Type values for the selected formula's inputs to see its result before you save."),
             lambda: [e.f_trial]),
    ]


def _check(e) -> List[Step]:
    return [
        Step("Problems found", rich("What the app finds wrong with this data pack.", [
            ("Errors", "It won't work as meant."),
            ("Warnings", "Probably not what you want."),
            ("Notes", "Worth knowing.")], "<b>Where</b> says which page or file."), lambda: [e.check_table]),
        Step("Checking again", rich("The check runs when the editor opens and again on Save; errors ask before "
                                    "saving.", [("Check again", "Runs it now.")]),
             lambda: [e.check_summary, e.check_again_btn]),
    ]


PAGES: Dict[str, Callable] = {"Map": _map, "Overview": _overview, "General": _general, "Structure": _structure,
                              "Modules": _modules, "Columns": _columns, "Compounds": _compounds, "Steps": _steps,
                              "Rules": _rules, "Formulas": _formulas, "Check": _check,
                              "Shared kinds of value": _shared_kinds}


def page_steps(editor, name: str) -> List[Step]:
    """The walkthrough of the editor's page `name`; the last step's button says Done."""
    steps = PAGES[name](editor)
    steps[-1].next_label = "Done"
    return steps
