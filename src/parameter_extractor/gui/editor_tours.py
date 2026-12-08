"""Walkthroughs of the data pack editor's pages (the user, 2026-12-08: "optional walkthroughs ... for each of the sections
in the data pack editing window ... only cover one tab at a time ... activated for the currently selected tab by
clicking a button in the bottom left of the edit window").

Never started by themselves: the button under the editor's sidebar (PackEditor.start_page_tour) starts the one for the
page shown. Each is a GuidedTour (gui/tour.py) on the editor window: the step's controls highlighted and usable, the
rest dimmed; leaving the page or closing the editor ends it. `page_steps(editor, name)` gives a page's steps; every
page in the editor has some (tests/test_editor_tours.py)."""
from __future__ import annotations

from typing import Callable, Dict, List

from parameter_extractor.gui.tour import Step


def _actions_on(e, page: str) -> list:
    """The pack-wide action buttons (Suggest additions…, Remembered…) placed on that page."""
    holder = e.tab(page)
    return [b for buttons in e._actions.values() for b in buttons if holder.isAncestorOf(b)]


def _map(e) -> List[Step]:
    return [
        Step("The map", "Your data pack as one picture, as saved (Save updates it). From the left: the paper; the "
             "<b>steps</b> that read it -- one request to the AI model each, coloured by where they come from -- with "
             "the calculations done on your computer below them; then the <b>levels</b> (the paper, a group of rows, "
             "a row) as lanes, each holding the kinds of value recorded for it.",
             lambda: [e.map_canvas]),
        Step("Follow a part", "Hover over a step to light up the kinds of value it fills, or over a kind of value to "
             "see the steps that fill it. Click one to open it in place with everything about it. Double-click one "
             "to go to the page where it's edited (that ends this walkthrough); right-click lists every place it's "
             "edited.", lambda: [e.map_canvas]),
        Step("Zoom, move, export", "Pinch or Ctrl+scroll to zoom, drag to move; <b>Fit to window</b> shows it whole "
             "again. <b>Hide sidebar</b> gives the map the window's width. <b>Export image…</b> saves it as a PNG or "
             "SVG, for a figure or a slide.", lambda: [e.map_bar]),
    ]


def _overview(e) -> List[Step]:
    return [
        Step("What happens to each paper", "Every request this data pack sends to the AI model for a paper, in the "
             "order they run, with where each comes from (the app, this data pack or one of its modules), then every "
             "calculation done on your computer. It shows the data pack as saved: Save updates it.",
             lambda: [e.overview]),
        Step("Improving the data pack", "<b>Suggest additions from papers…</b> surveys a few new sample papers with "
             "the AI model (cheap) for what this data pack lacks -- columns, steps, rules, compounds -- and you choose "
             "what's added. <b>Remembered from your reviews…</b> lists what you accepted while reviewing runs "
             "(columns, synonyms, compound names): it's kept apart from the data pack and applies on top of it.",
             lambda: _actions_on(e, "Overview")),
    ]


def _general(e) -> List[Step]:
    return [
        Step("Name and description", "The data pack's name in the app's lists, and a description of the research "
             "area it's for. The ID (under the name) is fixed: it names the data pack's folder.",
             lambda: [e.label_edit, e.desc_edit]),
        Step("Improve this data pack", "<b>Suggest additions from papers…</b> surveys a few new sample papers for "
             "what this data pack lacks; you choose what's added. <b>Remembered from your reviews…</b>: what you "
             "accepted while reviewing runs, kept apart from the data pack.", lambda: [e.general_improve]),
        Step("Row options", "What a group of rows and one row are called in this research area -- e.g. an "
             "experiment and a time point, or a host star and a planet. The same words are on the Structure page.",
             lambda: [e.general_rows]),
        Step("Optimization and Focused Search", "Two settings that trade cost against accuracy: focused searches can "
             "plan each paper's rows first, and the paper's text can be sent with long runs of spaces collapsed "
             "(about 20% cheaper on table-heavy papers). Click to show them.", lambda: [e.optimization_btn]),
        Step("Built-in steps", "Steps written in the app's code, switched on here. Most new data packs use none: their "
             "values come from configurable steps (the Steps page) and from the modules they link.",
             lambda: [e.general_steps]),
        Step("Calculations", "Calculations done on your computer on the rows, after the model's answers, in this "
             "order: tick to use one, Move up / Move down to reorder. Formulas (their own page) cover calculations "
             "within a row without code.", lambda: [e.general_calcs]),
    ]


def _structure(e) -> List[Step]:
    s = e.structure_page
    return [
        Step("Levels", "A paper is divided into groups of rows, and each group holds rows -- the dataset's rows. "
             "Name them for your research area here (the same words as on the General page); the picture beside "
             "them shows the levels in your words.", lambda: [s.group_word, s.row_word, s.picture]),
        Step("What each kind of value is recorded for", "One line per kind of value. <b>Recorded for</b>: the paper, "
             "each group or each row -- this arranges results by group and in the nested record (JSON); the dataset "
             "table holds the same values either way. <b>If only some rows give it</b>: leave the others empty, or "
             "fill them in from their group or the whole paper (filled values are marked as assumed and listed under "
             "Things to check; never filled when the rows that give it disagree).", lambda: [s.table]),
        Step("Single values with their own setting", "A column that shouldn't follow its kind's setting -- e.g. a "
             "duration, which differs from row to row and should never be filled in. Type its name, click Add, then "
             "choose its setting in the list.",
             lambda: [s.columns, s.new_column, s.add_column_btn, s.remove_column_btn]),
        Step("Advanced", "How many levels a paper's record may have: four by default (the paper, its groups, a run "
             "where a group holds several experiments each sampled over time, and the rows). Raise it only for a "
             "research area that needs more.", lambda: [s.advanced_btn]),
    ]


def _modules(e) -> List[Step]:
    return [
        Step("The modules", "Shared parts -- steps, calculations, columns, rules, vocabularies -- that several data "
             "packs link. Tick one to link it, untick to unlink. They're linked, not copied: an improvement to a "
             "module reaches every data pack that links it. The core modules at the top are part of every data "
             "pack.", lambda: [e.module_table]),
        Step("The selected module", "What the module is for and what it brings (steps, calculations, columns). For a "
             "linked one, also this data pack's own settings for it: switch parts off, store a value in another unit, "
             "change trigger words, add rules. Only your changes are kept (the list says <i>changed</i>); the rest "
             "follows the module.", lambda: [e.module_scroll]),
    ]


def _columns(e) -> List[Step]:
    return [
        Step("The columns", "The dataset's columns, grouped by kind of value in the order the dataset writes them. "
             "<b>Unit</b>: the end of the name (temperature_C, pressure_bar); values are converted into it. <b>Filled "
             "by</b>: the step or calculation that fills it. Double-click a column to rename it; drag it to reorder, "
             "or onto another kind of value to move it there. The columns every dataset has (paper, authors, DOI, "
             "...) are added automatically.", lambda: [e.column_tree]),
        Step("Adding columns", "<b>Add…</b>: a column you name yourself. <b>Build columns…</b>: columns in the app's "
             "formats -- compounds identified on PubChem, or a value with its unit and the step that asks for it. "
             "<b>Find compounds / tidy names…</b> identifies the compounds already named in the columns (you review "
             "everything before it's changed).",
             lambda: [e.column_add_btn, e.column_remove_btn, e.build_values_btn, e.column_compounds_btn]),
        Step("Must answer", "Select columns and click <b>Must answer</b>: every run with this data pack then has to "
             "say whether each paper reports them (reported / not reported / unclear), in parameter_checks.csv. For a "
             "step's values and compound columns. Kept in your app data -- this works on the app's own data packs "
             "too -- and saved at once.", lambda: [e.require_btn, e.unrequire_btn]),
        Step("A kind of value's settings", "Click a column or a kind of value to see its settings here: its name and "
             "description, the type of value, the level it's recorded for and how missing values are filled in (as "
             "on the Structure page). <b>Add a kind of value…</b> makes a new one.",
             lambda: [e.category_panel, e.add_kind_btn]),
    ]


def _compounds(e) -> List[Step]:
    return [
        Step("The compound vocabulary", "The compounds this data pack knows, used by the chemistry step: the model is "
             "asked to use these names, and their columns are written without a review. A PubChem CID identifies a "
             "compound, so a paper's other names for it are matched to it. Compounds you accept while reviewing runs "
             "are remembered for you, not added here. Type in the filter to find one.",
             lambda: [e.compound_filter, e.compound_table]),
        Step("Adding compounds", "<b>Add compound…</b> adds one by hand. <b>Add compounds from PubChem…</b>: type "
             "names or formulas and they're identified and get their columns. <b>Look up missing CIDs on PubChem</b> "
             "fills in the ones without -- check the titles it finds: a first hit can be the wrong compound.",
             lambda: [e.compound_add_btn, e.build_compounds_btn, e.lookup_btn]),
    ]


def _pick_stage(e) -> None:
    if e.stage_list.count() and e.stage_list.currentRow() < 0:
        e.stage_list.setCurrentRow(0)


def _steps(e) -> List[Step]:
    return [
        Step("Configurable steps", "This data pack's own steps: each is one request to the AI model for every paper "
             "it runs for, and several run at once. Steps its modules bring are listed under it and adjusted on the "
             "Modules page. <b>New…</b>, <b>Duplicate</b> and <b>Remove</b> are below.",
             lambda: [e.stage_list, e.module_stages_note] + e.stage_buttons),
        Step("Built-in steps", "Steps written in the app's code that this data pack or its modules switch on. Select "
             "one to see what it reads, records and fills; they can't be edited.", lambda: [e.builtin_list]),
        Step("A step's settings", "<b>Basics</b>: its name, the instruction to the model, whether its values belong "
             "to single rows or whole groups, and which papers it runs for -- every paper, or those with its trigger "
             "words or kinds of experiments. <b>Advanced</b>: the model's role, pictures of tables, collecting values "
             "that have no column, uncertainty columns and extra rules.",
             lambda: [e.stage_scroll], show=lambda: _pick_stage(e)),
        Step("Parameters", "The columns the step fills, one per line: the column (its unit at the end of the name), "
             "its kind, the description the model reads, the only words allowed for a text value, whole numbers, and "
             "± uncertainty columns.", lambda: [e.p_table], show=lambda: _pick_stage(e)),
    ]


def _rules(e) -> List[Step]:
    r = e.rules_page
    return [
        Step("The prompts", "The app's shared prompts this data pack can add rules to -- planning a paper's rows, its "
             "details, ... -- each with what it's for and how many rules it has. Click one to see it.",
             lambda: [r.prompt_list]),
        Step("Its rules", "The chosen prompt laid out in its parts, with this data pack's rules in the outlined box, "
             "at the place they're added. A rule is one short instruction: <b>Add rule</b>, double-click to edit, "
             "<b>Up</b> / <b>Down</b> to order them. Rules the linked modules add are listed under it.",
             lambda: [r.rules_box]),
        Step("The whole prompt", "<b>Show the whole prompt…</b> shows it put together as it's sent, with your rules "
             "(also ones not saved yet).", lambda: [r.show_btn]),
    ]


def _formulas(e) -> List[Step]:
    return [
        Step("Formulas", "Calculations without code: each fills its column on every row where its inputs have "
             "values, after the review, in this order (a formula can use the columns of the ones above it). Convert "
             "units in the formula, e.g. temperature_K = temperature_C + 273.15. The last column says what to do when "
             "the paper already gives the value.", lambda: [e.f_table] + e.formula_buttons),
        Step("Writing one", "Click a column in the list to put it into the formula at the cursor; what a formula can "
             "use (functions, conditions) is listed beside it.", lambda: [e.f_columns_box, e.f_reference]),
        Step("Try it", "Type values for the selected formula's inputs to see its result before you save.",
             lambda: [e.f_trial]),
    ]


def _check(e) -> List[Step]:
    return [
        Step("Problems found", "What the app finds wrong with this data pack. <b>Errors</b>: it won't work as meant. "
             "<b>Warnings</b>: probably not what you want. <b>Notes</b>: worth knowing. <b>Where</b> says which page "
             "or file.", lambda: [e.check_table]),
        Step("Checking again", "The check runs when the editor opens and again on Save (errors ask before saving); "
             "<b>Check again</b> runs it now.", lambda: [e.check_summary, e.check_again_btn]),
    ]


PAGES: Dict[str, Callable] = {"Map": _map, "Overview": _overview, "General": _general, "Structure": _structure,
                              "Modules": _modules, "Columns": _columns, "Compounds": _compounds, "Steps": _steps,
                              "Rules": _rules, "Formulas": _formulas, "Check": _check}


def page_steps(editor, name: str) -> List[Step]:
    """The walkthrough of the editor's page `name`; the last step's button says Done."""
    steps = PAGES[name](editor)
    steps[-1].next_label = "Done"
    return steps
