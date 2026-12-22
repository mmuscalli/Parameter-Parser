#!/usr/bin/env python3
"""
Command-line front end. A thin wrapper over pipeline.run_pipeline() /
run_triage_only() -- the same calls a GUI makes -- so the CLI and any future
interface can't drift apart in behaviour.

    parameter-extract --pdf "/path/to/paper.pdf"                  # extract a pre-selected paper
    parameter-extract --pdf "/path/to/paper.pdf" --out results/   # choose where results go
    parameter-extract --pdf "/path/to/paper.pdf" --triage-only    # optional screening only
    parameter-extract --pdf paper.pdf --look-for "reaction volume" --look-for "stirring rate"
    parameter-extract --self-check [--pdf paper.pdf]             # check the installation (free)
    parameter-extract --resume RUN_OR_QUEUE_FOLDER               # a stopped run: only the missing steps asked
    parameter-extract --rebuild RUN_OR_QUEUE_FOLDER              # the dataset again from saved answers (free)
    parameter-extract --check-pack RUN_OR_QUEUE_FOLDER [...]     # a data pack change checked on your runs (free)

New variables (no column yet) are left out of the CSV from the command line --
the desktop app's review screen is where they're accepted. Variables accepted
there earlier (the local registry) ARE recognised here.

(From a source checkout without installing: python main.py ... does the same.)

The API key comes from config/.env or the ANTHROPIC_API_KEY environment
variable (see config/.env.example). Each run writes to its own timestamped
folder under --out (default: runs/).
"""
import argparse
import sys
import time
from pathlib import Path

from parameter_extractor.config.run_config import RunConfig
from parameter_extractor.errors import PipelineError
from parameter_extractor.pipeline import run_pipeline, run_triage_only
from parameter_extractor.pricing import format_usd
from parameter_extractor.run_context import ProgressEvent
from parameter_extractor.wording import counted


_shown_total = {"n": 0}


def print_progress(event: ProgressEvent) -> None:
    if event.kind == "activity":               # a request's own progress, once a second: for windows, not the log
        return
    # steps a paper triggers are known once its rows are planned: the total grows then, and says why
    last, _shown_total["n"] = _shown_total["n"], event.total_steps
    if last and event.total_steps > last and event.step > 1:
        added = event.total_steps - last
        print(f"      (this paper calls for {counted(added, 'more step')}: {event.total_steps} in all)", flush=True)
    print(f"[{event.step}/{event.total_steps}] {event.message}...", flush=True)


def _unexpected(e: Exception, run_dir) -> int:
    """An error that is a bug, not the user's: one plain message, the traceback saved for a report."""
    import traceback
    from parameter_extractor.gui.error_log import record
    path = record(traceback.format_exc(), run_dir)
    print(f"\nUnexpected error ({type(e).__name__}): {e}\nThis is a bug in the app; the details were saved to "
          f"{path}.", file=sys.stderr)
    if run_dir:
        print(f"The answers received so far are in {run_dir}: --resume \"{run_dir}\" continues from them.",
              file=sys.stderr)
    return 1


def main() -> int:
    if "--self-check" in sys.argv:
        from parameter_extractor.diagnostics import main as self_check
        return self_check(sys.argv[1:])

    parser = argparse.ArgumentParser(description="RUMMAGED (Reconfigurable User-defined Modules for the Model-"
                                     "Assisted Gathering of Experimental Data): extract experimental data from "
                                     "papers.")
    parser.add_argument("--pdf", help="Path to the paper PDF")
    parser.add_argument("--paper", metavar="ID",
                        help="A paper by arXiv ID, DOI or ADS bibcode instead of --pdf: read from arXiv")
    parser.add_argument("--arxiv", action="store_true",
                        help="Read the PDF's arXiv full text instead when arXiv has it (a preprint; ~40%% "
                             "fewer tokens, exact tables)")
    parser.add_argument("--ads-token", default=None,
                        help="NASA ADS API token, for journal ADS bibcodes (default: ADS_API_TOKEN in config/.env)")
    parser.add_argument("--queue", type=Path, metavar="LIST",
                        help="Full extraction of every paper in a list (CSV/text of PDF paths, arXiv IDs, DOIs, ADS "
                             "bibcodes or reference links): figures skipped and new variables left out of the CSV "
                             "(use the app's Paper queue to review them); one combined CSV")
    parser.add_argument("--no-table-check", action="store_true",
                        help="Don't compare table values with a second reading of the tables (the arXiv text, else "
                             "the PDF's text layer)")
    parser.add_argument("--resume", type=Path, metavar="FOLDER",
                        help="Run a stopped run (or paper queue) again from its folder: steps answered before are "
                             "reused at no cost, only the missing ones are asked. Writes a new folder next to it")
    parser.add_argument("--rebuild", type=Path, metavar="FOLDER",
                        help="Build a run's (or paper queue's) dataset again from the answers saved in its folder, "
                             "asking the model nothing -- after changing accepted variables, a data pack's formulas or "
                             "calculations. Writes a new folder next to it")
    parser.add_argument("--parallel", type=int, default=0, metavar="N",
                        help="With --queue: papers extracted at once (default 3, or 12 in batch mode)")
    focused = parser.add_argument_group(
        "focused search", "A few parameters across many papers, cheaply: --focus with --papers and/or --paper/--pdf")
    focused.add_argument("--focus", action="append", default=[], metavar="COLUMN",
                         help="A parameter (column) to search for (repeatable); --list-parameters shows them")
    focused.add_argument("--papers", type=Path, metavar="LIST",
                         help="A CSV or text file of papers: arXiv IDs, DOIs, ADS bibcodes or PDF paths")
    focused.add_argument("--search-word", action="append", default=[], metavar="WORD",
                         help="Screen papers for this word (repeatable), e.g. EXOFAST; default: words from "
                              "the parameters' descriptions")
    focused.add_argument("--whole-paper", action="store_true",
                         help="Send the whole paper, not only the passages around the search words")
    focused.add_argument("--only-failed", action="store_true",
                         help="With --papers pointing at an earlier search's papers.csv: search only the papers "
                              "whose status was 'error' (e.g. arXiv was busy)")
    focused.add_argument("--rows-only", action="store_true",
                         help="In passages mode, send only the table rows near the search words instead of "
                              "whole tables (a little cheaper; misses table values whose rows lack the words)")
    focused.add_argument("--check-every-parameter", action="store_true",
                         help="Make the model answer for every parameter, found or not (reported / not reported / "
                              "unclear, with a note): parameter_checks.csv -- for controlled tests. In a focused "
                              "search the --focus parameters; in a full run every configurable step's parameters "
                              "(about +5-10%% a paper)")
    focused.add_argument("--check-column", action="append", default=[], metavar="COLUMN",
                         help="Full run: answer for this column too, found or not (repeatable), besides the data "
                              "pack's 'Must answer' columns -- a step's parameter or a compound column, e.g. "
                              "initial_Gly_aq_mM")
    plan = focused.add_mutually_exclusive_group()
    plan.add_argument("--plan-rows", dest="plan_rows", action="store_true", default=None,
                      help="Plan each paper's rows like a full extraction first (the pack's row planner, with "
                           "table images): rows match a full run; more tokens. Default: the pack's setting")
    plan.add_argument("--no-plan-rows", dest="plan_rows", action="store_false",
                      help="Let the focused answer name the rows itself (cheapest)")
    focused.add_argument("--list-parameters", action="store_true",
                         help="List the parameters a focused search can look for (with --pack) and exit")
    parser.add_argument("--out", type=Path, help="Folder for run outputs (default: runs/)")
    parser.add_argument("--prefix", default="001", help="3-digit-ish paper prefix for full_id/set_id")
    parser.add_argument("--look-for", action="append", default=[], metavar="TERM",
                        help="A parameter you especially want found (repeatable); each gets an "
                             "explicit found / not-stated answer")
    parser.add_argument("--triage-only", action="store_true",
                        help="Only screen the paper against prompts/triage.md's inclusion "
                             "criteria; skip extraction")
    parser.add_argument("--pack", default="prebiotic_chemistry",
                        help="Domain pack (data pack) to extract with; see --list-packs")
    parser.add_argument("--list-packs", action="store_true", help="List the available domain packs and exit")
    parser.add_argument("--no-pubchem", action="store_true",
                        help="No online lookups: PubChem species names, NASA Exoplanet Archive check "
                             "(only names are sent)")
    parser.add_argument("--equations-latex", action="store_true",
                        help="Convert the paper's labelled equations to LaTeX (one small extra API call); "
                             "they're found and cropped either way")
    parser.add_argument("--flag-profile", default="", metavar="PROFILE",
                        help="The flag profile (Flags > Flag settings… in the window; its id): its conditions decide "
                             "some flags, and it marks kinds as notes or hidden (kept in plausibility_flags.json). "
                             "Default: the one in use in the window, else the built-in 'cautious'.")
    parser.add_argument("--models", default=None, metavar="PROFILE",
                        help="The model profile (Models window; --list-models lists them): standard (Claude Sonnet 5.5, "
                             "the default, most accurate), balanced (Sonnet plans the rows, Claude Haiku 5.5 extracts; "
                             "about half price), economy (Haiku; cheapest, best with --passes 3), or one of your own -- "
                             "on the Anthropic API or a model server")
    parser.add_argument("--list-models", action="store_true",
                        help="List the model profiles and connections (Models window), then exit")
    parser.add_argument("--provider", choices=["anthropic", "local"], default="anthropic",
                        help="anthropic: the Anthropic API (default); local: a model on your own server -- Ollama or "
                             "an OpenAI-compatible server, from the older local_models.json settings (or "
                             "--local-settings). No API key or cost; results aren't validated like the API's")
    parser.add_argument("--local-settings", type=Path, default=None,
                        help="local model settings file (default: the app's local_models.json)")
    parser.add_argument("--draft-pack", metavar="ID", default=None,
                        help="Draft a NEW data pack from sample papers (--papers LIST / --pdf / --paper): a cheap "
                             "survey of each paper's variables, then one request that designs columns, categories, "
                             "stages and row rules; written to your data packs folder (needs --area-name)")
    parser.add_argument("--area-name", default="", help="Name of the data pack to draft (--draft-pack)")
    parser.add_argument("--find-compounds", nargs="?", const="", default=None, metavar="ID",
                        help="Find the compounds named in a data pack's columns and examples (local + PubChem, no "
                             "model) and switch its chemistry step on for them. With --draft-pack: right after "
                             "drafting; else give the id of one of your data packs")
    parser.add_argument("--add-module", nargs=2, metavar=("MODULE", "ID"), default=None,
                        help="Add a shared module to one of your data packs: 'analysis' (the analysis step + a copy "
                             "of the technique vocabulary) or 'solution_chemistry' (the chemistry step + its "
                             "calculations). --draft-pack adds 'analysis' by itself when the papers name techniques")
    parser.add_argument("--no-modules", action="store_true",
                        help="--draft-pack: don't add shared modules (the analysis step) to the drafted pack")
    parser.add_argument("--suggest-additions", metavar="ID", default=None,
                        help="Survey sample papers (--papers / --pdf / --paper) and suggest what one of your research "
                             "areas lacks (parameters, steps, categories, rules, compounds); prints them")
    parser.add_argument("--draft-modules", action="store_true",
                        help="propose shared modules from sample papers (--papers / --pdf): surveys + one design "
                             "request; prints them and writes a report; --write-modules writes the ones that pass "
                             "the checks to your modules folder")
    parser.add_argument("--write-modules", action="store_true", help="with --draft-modules: write the modules")
    parser.add_argument("--modules-out", metavar="DIR", default=None,
                        help="with --write-modules: the folder to write them into (default: your modules folder)")
    parser.add_argument("--survey-cache", metavar="DIR", default=None,
                        help="reuse surveys made before (drafting / --draft-modules): the folder they're kept in "
                             "(default: <app data>/survey_cache)")
    parser.add_argument("--survey-passes", type=int, default=2, choices=[1, 2, 3],
                        help="--draft-pack / --suggest-additions: survey each paper this many times (cheap) and merge "
                             "(default 2)")
    parser.add_argument("--no-tidy", action="store_true",
                        help="--draft-pack / --suggest-additions / --find-compounds: keep the model's column names "
                             "instead of the app's conventions (initial_pH, initial_temperature_C, ...)")
    parser.add_argument("--apply-suggestions", action="store_true",
                        help="With --suggest-additions: write every suggestion into the data pack")
    parser.add_argument("--area-description", default="", help="A sentence on the field (--draft-pack)")
    parser.add_argument("--list-local-models", action="store_true",
                        help="List the local server's models and your local profiles, then exit")
    parser.add_argument("--passes", type=int, default=1, choices=[1, 2, 3],
                        help="Run the extraction steps 2 or 3 times and keep each value by vote (cheap runs: "
                             "use with --models economy); disagreements are flagged")
    parser.add_argument("--batch", action="store_true",
                        help="Batch mode: every request at half price through Anthropic's Message Batches API; "
                             "each step waits in the batch queue (usually minutes, at most 24 h)")
    parser.add_argument("--no-si", action="store_true",
                        help="Don't read a paper's supplementary information ('<paper>_SI.pdf' next to it) with it")
    parser.add_argument("--no-images", action="store_true",
                        help="Don't keep table crops (tables/) or figure images in the run folder")
    parser.add_argument("--all-figure-images", action="store_true",
                        help="Also keep the images of figures that weren't digitized (normally removed)")
    parser.add_argument("--auto-figures", action="store_true",
                        help="Digitize easy figures automatically: request suggestions for every figure and keep "
                             "the bar charts / scatter plots that parse cleanly (flagged for checking). With "
                             "--resume: also for a run made without it -- its answers are reused, only the figures' "
                             "suggestions are asked")
    parser.add_argument("--estimate-only", action="store_true",
                        help="Print the estimated cost and time of the run (or queue) with these settings, and stop "
                             "(nothing is sent)")
    parser.add_argument("--rows-from-text", action="store_true",
                        help="Also make rows from results stated in the body text or a caption (with complete "
                             "conditions); by default rows come only from tables and digitized figures")
    parser.add_argument("--no-suggestions", action="store_true",
                        help="Don't suggest new variables: no open-ended capture of conditions without a column "
                             "(new variables are listed in one flag and new_variables.json, never added)")
    parser.add_argument("--export-requests", metavar="DIR", default=None,
                        help="Don't send the paper's requests: write them as a package in DIR for another assistant "
                             "(any model or agent you use) to answer; import its answers with --import-answers")
    parser.add_argument("--import-answers", metavar="PACKAGE", default=None,
                        help="Finish a paper from a package another assistant answered (made with --export-requests): "
                             "no requests are sent, no API key is needed")
    from parameter_extractor import dev_features
    parser.add_argument("--handoff", metavar="DIR", default=None,
                        help=("Developer only: write the model requests to DIR for answers from a Claude Code "
                              "session instead of calling the API; run again once they're answered")
                        if dev_features.enabled() else argparse.SUPPRESS)
    parser.add_argument("--no-cache", action="store_true",
                        help="Don't share the cached paper between steps (costs more; for comparison)")
    parser.add_argument("--skip-stage", action="append", default=[], metavar="STAGE",
                        help="Don't run this optional extraction stage (repeatable; --list-packs shows each "
                             "pack's stages), e.g. --skip-stage fit_models")
    # sharing data packs (pack_sharing.py): one .rummagedpack file each way
    parser.add_argument("--export-pack", nargs=2, metavar=("PACK", "FILE"), default=None,
                        help="Write a data pack (by id; see --list-packs) to one .rummagedpack file to share, with "
                             "what your reviews remembered for it and its 'Must answer' columns, and exit")
    parser.add_argument("--import-pack", metavar="FILE", default=None,
                        help="Install the data pack in a .rummagedpack file and exit (under a new id when its own is "
                             "taken; --import-as ID chooses one)")
    parser.add_argument("--import-as", metavar="ID", default=None, help="The id for --import-pack")
    parser.add_argument("--with-flag-profile", metavar="PROFILE", default="",
                        help="With --export-pack: include one of your flag profiles (by id; see --flag-profile)")
    # sharing flag profiles (flag_sharing.py): one .rummagedflags file each way
    parser.add_argument("--export-flag-profile", nargs=2, metavar=("PROFILE", "FILE"), default=None,
                        help="Write one of your flag profiles (by id) to one .rummagedflags file to share, and exit")
    parser.add_argument("--import-flag-profile", metavar="FILE", default=None,
                        help="Add the flag profile in a .rummagedflags file beside yours, and exit")
    # checking a data pack's rules on the user's own runs (pack_check.py)
    parser.add_argument("--check-pack", nargs="+", type=Path, metavar="FOLDER", default=None,
                        help="Rebuild these runs (or queues) from their saved answers with the data pack as it is now: "
                             "what changed, which of your corrections the app now finds, and which values are "
                             "repaired, flagged or missed when a step leaves them out or gives one value for every "
                             "row. Free; nothing is written into the runs. Then exit")
    parser.add_argument("--no-planted", action="store_true", help="With --check-pack: only what the change did")
    parser.add_argument("--plant-limit", type=int, default=8, metavar="N",
                        help="With --check-pack: columns a run's planted mistakes are tried in (default 8)")
    args = parser.parse_args()
    if args.check_pack:
        from parameter_extractor import pack_check
        report = pack_check.check_runs(args.check_pack, plant=not args.no_planted, limit=args.plant_limit,
                                       progress=lambda m: print(m, file=sys.stderr))
        print(pack_check.report_text(report))
        return 0 if all(not c.error for c in report.changes) else 1
    from parameter_extractor import packs
    from parameter_extractor.stages.optional import toggleable_stages
    if args.export_flag_profile or args.import_flag_profile:
        from parameter_extractor import flag_sharing
        try:
            if args.export_flag_profile:
                out = flag_sharing.export_profile(args.export_flag_profile[0], Path(args.export_flag_profile[1]))
                print(f"Flag profile '{args.export_flag_profile[0]}' written to {out}")
            else:
                done = flag_sharing.import_file(Path(args.import_flag_profile))
                print(f"Flag profile '{done.name}' added as '{done.id}' (use it with --flag-profile {done.id})")
                for x in done.left_out:
                    print(f"  left out -- {x}")
                for x in done.unusable_rules:
                    print(f"  rule to finish -- {x}")
        except flag_sharing.FlagShareError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
        return 0
    if args.export_pack or args.import_pack:
        from parameter_extractor import pack_sharing
        try:
            if args.export_pack:
                out = pack_sharing.export_pack(args.export_pack[0], Path(args.export_pack[1]),
                                               flag_profile=args.with_flag_profile)
                print(f"Data pack '{args.export_pack[0]}' written to {out}")
            else:
                info = pack_sharing.read_package(Path(args.import_pack))
                result = pack_sharing.import_pack(Path(args.import_pack),
                                                  new_id=args.import_as or pack_sharing.free_id(info.pack_id))
                print(f"Data pack '{result.label}' installed as '{result.pack_id}' in {result.folder}"
                      + (f"; modules added: {', '.join(result.modules_added)}" if result.modules_added else "")
                      + (f"; {result.remembered_added} remembered entries added" if result.remembered_added else "")
                      + (f"; flag profile '{result.flag_profile.name}' added as '{result.flag_profile.id}'"
                         if result.flag_profile else ""))
                for problem in result.problems:
                    print(f"  check -- {problem}")
                print("  Its prompts and rules go with your papers' requests: look them over (Data Packs > Edit).")
        except pack_sharing.PackShareError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
        return 0
    if args.list_packs:
        for pack_id, pack in sorted(packs.available().items()):
            print(f"{pack_id:24} {pack.label} -- {pack.manifest.description}")
            for t in toggleable_stages(pack):
                print(f"    step  {t.name:22} {t.label}" + (" (when the paper calls for it)" if t.conditional else ""))
        return 0
    if args.pack not in packs.available():
        parser.error(f"unknown pack '{args.pack}' (see --list-packs)")
    known = [t.name for t in toggleable_stages(packs.available()[args.pack])]
    for name in args.skip_stage:
        if name not in known:
            parser.error(f"'{name}' isn't an optional stage of {args.pack}: {', '.join(known) or 'none'}")
    if args.list_parameters:
        from parameter_extractor.focused_search import available_parameters
        group = None
        for p in available_parameters(packs.available()[args.pack],
                                      {name: "off" for name in args.skip_stage}):
            if p.group != group:
                print(p.group)
                group = p.group
            print(f"    {p.column:26} {p.description[:90]}" + (f" [{p.unit}]" if p.unit else ""))
        return 0
    if args.list_local_models:
        return _list_local_models(args)
    if args.list_models:
        return _list_models()
    if args.draft_modules:
        return _draft_modules(args, parser)
    if args.draft_pack:
        return _draft_pack(args, parser)
    if args.add_module:
        from parameter_extractor import pack_modules
        module, pack_id = args.add_module
        try:
            for line in pack_modules.add_module(_user_pack(pack_id).folder, module):
                print(line)
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
        return 0
    if args.suggest_additions:
        return _suggest_additions(args, parser)
    if args.find_compounds:
        return _find_compounds(args.find_compounds, args)
    if args.focus:
        return _focused(args, parser)
    if args.resume and args.rebuild:
        parser.error("--resume and --rebuild: choose one")
    if not args.pdf and not args.paper and not args.queue and not args.resume and not args.rebuild \
            and not args.import_answers:
        parser.error("--pdf, --paper, --queue, --resume, --rebuild or --import-answers is required")

    from parameter_extractor.registry import default_arxiv_cache_dir, default_pubchem_cache_path, default_registry_path
    overrides = {"paper_prefix": args.prefix, "registry_path": default_registry_path(),
                 "focus_terms": args.look_for, "use_pubchem": not args.no_pubchem,
                 "equations_to_latex": args.equations_latex, "pack": args.pack,
                 "online_checks": not args.no_pubchem,
                 "optional_stages": {name: "off" for name in args.skip_stage},
                 "prompt_caching": not args.no_cache,
                 "batch_mode": args.batch, "prefer_arxiv": args.arxiv,
                 "suggest_new_variables": not args.no_suggestions, "passes": args.passes,
                 "rows_from_text": args.rows_from_text,
                 "check_every_parameter": args.check_every_parameter, "check_columns": list(args.check_column),
                 "include_supplements": not args.no_si,
                 "save_images": not args.no_images, "save_all_figure_images": args.all_figure_images,
                 "auto_digitize_figures": args.auto_figures, "table_check": not args.no_table_check,
                 "flag_profile": args.flag_profile,
                 "pubchem_cache_path": default_pubchem_cache_path(), "arxiv_cache_dir": default_arxiv_cache_dir()}
    if args.ads_token is not None:
        overrides["ads_token"] = args.ads_token
    if args.out:
        overrides["output_dir"] = args.out
    elif args.resume or args.rebuild:                    # the new folder next to the old one
        overrides["output_dir"] = Path(args.resume or args.rebuild).resolve().parent
    if args.handoff:
        if not dev_features.enabled():
            parser.error("--handoff is a developer-only option (set PARAMETER_EXTRACTOR_DEV=1 when running "
                         "from source)")
        overrides.update(handoff_dir=Path(args.handoff), batch_mode=False)
    overrides.update(_provider_overrides(args, parser))
    config = RunConfig.from_settings(**overrides)

    if args.export_requests or args.import_answers:
        return _exchange(args, config)
    if args.queue:
        return _queue(args, config)
    if args.resume or args.rebuild:
        return _resume(args, config)
    if not args.triage_only:
        print(_estimate(config, [args.paper or args.pdf]))
        if args.estimate_only:
            return 0
    try:
        if args.triage_only:
            triage = run_triage_only(args.pdf, config, on_progress=print_progress)
            print(f"\nTriage recommendation: {triage.recommendation}\n{triage.reasoning}")
            if triage.excluded_experiment_note:
                print(f"Excluded-experiment note: {triage.excluded_experiment_note}")
            return 0

        started = time.time()
        result = run_pipeline(args.paper or args.pdf, config, on_progress=print_progress)
    except PipelineError as e:
        print(f"\nError: {e}", file=sys.stderr)
        run_dir = getattr(e, "run_dir", None)          # e.g. out of credits: say so in the run folder too
        if run_dir and Path(run_dir).is_dir():
            with open(Path(run_dir) / "error.txt", "a") as f:
                f.write(f"{e}\n")
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130
    except Exception as e:                            # noqa: BLE001 -- a bug: say so plainly, keep the details
        from parameter_extractor.gui.error_log import latest_run_dir
        return _unexpected(e, latest_run_dir(config.output_dir, Path(args.paper or args.pdf), started))

    _report(result)
    return 0


def _exchange(args, config) -> int:
    """--export-requests / --import-answers: a package for another assistant (exchange.py)."""
    from dataclasses import replace
    from parameter_extractor import exchange
    try:
        if args.export_requests:
            folder = exchange.export_package(args.paper or args.pdf, replace(config, api_key=""),
                                             Path(args.export_requests), on_progress=print_progress)
            n = len(exchange.read_package(folder)["requests"])
            print(f"\n{n} request(s) written to {folder}. Give your assistant this prompt:\n\n  "
                  f"{exchange.agent_prompt(folder)}\n\nThen: parameter-extract --import-answers \"{folder}\"")
            return 0
        result = exchange.import_package(Path(args.import_answers), config, on_progress=print_progress)
    except PipelineError as e:
        print(f"\nError: {e}", file=sys.stderr)
        return 1
    for one in result if isinstance(result, list) else [result]:     # a batch: each of its papers
        _report(one)
    return 0


def _report(result) -> None:
    print(f"\nWrote {counted(len(result.rows), 'row')} -> {result.csv_path}")
    if result.flags_path:
        print(f"{len(result.paper_flags)} paper-level flag(s), {len(result.row_flags)} row(s) "
              f"flagged -> {result.flags_path}")
    if result.new_variables:
        names = sorted({v.name for v in result.new_variables})
        print(f"{len(names)} new variable(s) left out of the CSV (accept them in the desktop app's "
              f"review screen): {', '.join(names)}")
    if result.unfound_terms:
        print(f"Not stated in the paper: {'; '.join(result.unfound_terms)}")
    if result.equations:
        print(f"{len(result.equations)} labelled equation(s) -> {result.run_dir / 'equations'} "
              f"(details in equations.json)")
        for e in result.equations:
            if e.latex:
                print(f"  ({e.label})  {e.latex}")
    print(f"Tokens: {result.input_tokens:,} in ({result.cached_tokens:,} from cache) / {result.output_tokens:,} out "
          f"(estimated cost {format_usd(result.cost_usd)})")
    reused = [u.stage for u in result.usage if getattr(u, "reused", False)]
    if reused:
        from parameter_extractor.run_context import total_cost
        print(f"Reused from the earlier run (no cost now): {', '.join(reused)} -- the results' cost with them: "
              f"{format_usd(total_cost(result.usage, True))}")


def _queue_progress():
    shown = {}
    def changed(paper):
        line = f"[{paper.prefix}] {paper.label}: {paper.status}" + (f" -- {paper.error}" if paper.error else "")
        if shown.get(paper.prefix) != line:
            shown[paper.prefix] = line
            print(line)
    return changed


def _estimate(config, items) -> str:
    """The estimate before a run (estimate.py), with its notes; a failure to estimate never stops a run."""
    from parameter_extractor.estimate import estimate
    try:
        est = estimate(config, items)
    except Exception as e:                            # noqa: BLE001
        return f"(No estimate: {type(e).__name__}: {e})"
    return est.text() + "".join(f"\n  {n}" for n in est.notes)


def _queue_cost(queue) -> str:
    """The queue's estimated cost (queue_summary.json): this run's, and with the reused answers when they differ."""
    import json
    try:
        s = json.loads((queue.out_dir / "queue_summary.json").read_text())
    except (OSError, ValueError):
        return ""
    line = f"Estimated cost {format_usd(s.get('cost_usd'))}"
    total = s.get("cost_total_usd")
    if total is not None and total - (s.get("cost_usd") or 0) > 0.005:
        line += f" ({format_usd(total)} with the answers reused from the earlier run)"
    return line


def _resume(args, config) -> int:
    """--resume / --rebuild FOLDER (resume.py, W1): a run folder, or a paper queue's folder."""
    from parameter_extractor import resume
    from parameter_extractor.paper_queue import run_queue
    folder, rebuild = Path(args.resume or args.rebuild), bool(args.rebuild)
    what = "Rebuilding" if rebuild else "Resuming"
    # settings the resume turns on although the earlier run had them off (resume.CAN_TURN_ON)
    turn_on = ("auto_digitize_figures",) if args.auto_figures and not rebuild else ()
    if args.auto_figures and rebuild:
        print("Note: --auto-figures is ignored by --rebuild, which asks the model nothing (reading a plot needs its "
              "figure suggestion); use --resume to read the plots.", file=sys.stderr)
    try:
        if resume.is_queue_folder(folder) and not (folder / resume.CONFIG_FILE).is_file():
            print(f"{what} the paper queue in {folder}")
            queue = run_queue([], config, on_change=_queue_progress(), parallel=args.parallel, resume_from=folder,
                              rebuild=rebuild, turn_on=turn_on)
            finished = [p for p in queue.papers if p.result is not None]
            print(f"\n{len(finished)} of {len(queue.papers)} paper(s) assembled -> {queue.out_dir}")
            print(_queue_cost(queue))
            return 0 if finished else 1
        print(f"{what} {folder}")
        result = resume.resume_run(folder, config, rebuild=rebuild, on_progress=print_progress, turn_on=turn_on)
    except PipelineError as e:
        print(f"\nError: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130
    except Exception as e:                            # noqa: BLE001
        return _unexpected(e, None)
    _report(result)
    return 0


def _queue(args, config) -> int:
    from parameter_extractor.focused_search import read_paper_list
    from parameter_extractor.paper_queue import run_queue
    items = read_paper_list(args.queue)
    if not items:
        print(f"No papers found in {args.queue}.", file=sys.stderr)
        return 1
    print(_estimate(config, items))
    if args.estimate_only:
        return 0
    try:
        queue = run_queue(items, config, on_change=_queue_progress(), parallel=args.parallel)
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130
    finished = [p for p in queue.papers if p.result is not None]
    print(f"\n{len(finished)} of {len(queue.papers)} paper(s) assembled, {counted(sum(len(p.result.rows) for p in finished), 'row')} "
          f"-> {queue.out_dir}")
    print(f"Combined CSV: {queue.out_dir / 'combined_extracted.csv'}\nPapers: {queue.out_dir / 'papers.csv'}")
    print(_queue_cost(queue))
    return 0 if finished else 1


def _focused(args, parser) -> int:
    from parameter_extractor.focused_search import read_paper_list, run_focused_search
    items = list(read_paper_list(args.papers, only_failed=args.only_failed)) if args.papers else []
    items += [Path(args.pdf)] if args.pdf else []
    items += [args.paper] if args.paper else []
    if not items:
        parser.error("a focused search needs papers: --papers LIST, --paper ID or --pdf")
    from parameter_extractor.registry import default_arxiv_cache_dir
    overrides = {"pack": args.pack, "batch_mode": args.batch,
                 "include_supplements": not args.no_si,
                 "prefer_arxiv": args.arxiv, "optional_stages": {name: "off" for name in args.skip_stage},
                 "arxiv_cache_dir": default_arxiv_cache_dir()}
    if args.ads_token is not None:
        overrides["ads_token"] = args.ads_token
    if args.out:
        overrides["output_dir"] = args.out
    if args.handoff:
        from parameter_extractor import dev_features
        if not dev_features.enabled():
            parser.error("--handoff is a developer-only option (set PARAMETER_EXTRACTOR_DEV=1 when running "
                         "from source)")
        overrides.update(handoff_dir=Path(args.handoff), batch_mode=False)
    overrides.update(_provider_overrides(args, parser))
    config = RunConfig.from_settings(**overrides)
    try:
        run = run_focused_search(items, args.focus, config, search_words=args.search_word,
                                 whole_paper=args.whole_paper, whole_tables=not args.rows_only,
                                 plan_rows=args.plan_rows, check_every=args.check_every_parameter,
                                 on_progress=lambda done, total, message: print(f"[{done}/{total}] {message}"))
    except PipelineError as e:
        print(f"\nError: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130
    counts = {}
    for o in run.outcomes:
        counts[o.status] = counts.get(o.status, 0) + 1
    print(f"\n{len(run.outcomes)} paper(s): " + ", ".join(f"{n} {s}" for s, n in counts.items()))
    print(f"Values -> {run.results_csv}\nPapers -> {run.papers_csv}")
    print(f"Estimated cost {format_usd(run.cost_usd)}")
    return 0



PROFILE_FIELDS = ("provider", "model_profile", "profile_roles", "local", "max_tokens", "temperature",
                  "max_parallel_stages", "max_retries", "prices", "prompt_caching")


def _provider_overrides(args, parser) -> dict:
    """--models PROFILE -> RunConfig fields (model_profiles.apply: the profile's connection, models and settings).
    --provider local (before profiles named their connection): the saved local_models.json and one of its profiles."""
    if args.provider != "local":
        import os
        from parameter_extractor import model_profiles as mp
        from parameter_extractor.errors import PipelineError
        store = mp.ModelStore()
        profile = args.models or "standard"
        found = store.profile(profile)
        if found is None:
            parser.error(f"--models {profile}: no such profile ({', '.join(p.id for p in store.profiles())}; "
                         f"--list-models describes them)")
        conn = store.connection(found.connection)
        key = os.environ.get("LOCAL_SERVER_API_KEY", "")
        if conn is not None and not conn.is_anthropic and not key:
            try:
                from parameter_extractor.gui import key_store
                key = key_store.load_key(conn.account) or ""
            except Exception:
                key = ""
        try:
            applied = mp.apply(RunConfig(api_key="", output_dir=Path(".")), profile, store, key=key)
        except PipelineError as e:
            parser.error(str(e))
        out = {k: getattr(applied, k) for k in PROFILE_FIELDS}
        out["prompt_caching"] = applied.prompt_caching and not getattr(args, "no_cache", False)
        return out
    import os
    from parameter_extractor import local_models
    local = local_models.load(args.local_settings)
    local.api_key = os.environ.get("LOCAL_SERVER_API_KEY", "")
    if not local.profiles:
        parser.error("no local model profiles yet: set up model servers in the app (Models > Connections) and use --models PROFILE, or write "
                     f"{args.local_settings or local_models.default_path()}")
    profile = args.models or next(iter(local.profiles))
    if profile not in local.profiles:
        parser.error(f"--models {profile}: not a local profile ({', '.join(local.profiles)})")
    return {"provider": "local", "local": local.to_dict(), "model_profile": profile}


def _list_models() -> int:
    from parameter_extractor import model_profiles as mp
    store = mp.ModelStore()
    print("Model profiles (--models PROFILE):")
    for p in store.profiles():
        conn = store.connection(p.connection)
        changed = " (changed from the default)" if store.is_changed(p.id) else ""
        print(f"  {p.id:20} {p.label}{changed} -- on {conn.name if conn else p.connection}")
        for role, label in mp.ROLES:
            print(f"      {label + ':':22} {p.roles.get(role) or '-'}")
        problems = store.problems(p)
        if problems:
            print(f"      can't run: {'; '.join(problems)}")
    print("Connections:")
    for c in store.all_connections():
        kind = "" if c.is_anthropic else f" ({mp.KINDS.get(c.kind, c.kind)}, {c.url})"
        print(f"  {c.name}{kind}: {len(c.models)} model(s)")
    return 0


def _list_local_models(args) -> int:
    from parameter_extractor import local_models
    from parameter_extractor.errors import PipelineError
    local = local_models.load(args.local_settings)
    print(f"{local_models.KINDS.get(local.kind, local.kind)} at {local.url}")
    try:
        for m in local_models.list_models(local):
            saved = local.models.get(m["name"])
            vision = {True: "reads images", False: "text only", None: "images: unknown"}[m["vision"]]
            print(f"    {m['name']:30} {vision:16} max context {m['max_context'] or '?'}"
                  + (f"  (set: {saved.context}, {'images' if saved.vision else 'no images'})" if saved else ""))
    except PipelineError as e:
        print(f"    {e}")
    for name, roles in local.profiles.items():
        print(f"profile {name}: " + "; ".join(f"{dict(local_models.PROFILE_ROLES)[r]}: {m}"
                                              for r, m in roles.items() if m))
    return 0


def _draft_modules(args, parser) -> int:
    from parameter_extractor import module_drafting
    from parameter_extractor.config.run_config import RunConfig
    from parameter_extractor.focused_search import read_paper_list
    from parameter_extractor.registry import default_registry_path
    items = list(read_paper_list(args.papers)) if args.papers else []
    items += [Path(args.pdf)] if args.pdf else []
    if not items:
        parser.error("--draft-modules needs sample papers: --papers LIST or --pdf")
    overrides = {"prefer_arxiv": args.arxiv, "include_supplements": not args.no_si}
    if args.out:
        overrides["output_dir"] = args.out
    overrides.update(_provider_overrides(args, parser))
    config = RunConfig.from_settings(**overrides)
    cache = Path(args.survey_cache) if args.survey_cache else default_registry_path().parent / "survey_cache"
    try:
        result = module_drafting.draft_modules(items, config, area=args.area_name or "the papers' research fields",
                                               on_progress=lambda d, n, m: print(f"[{d}/{n}] {m}"),
                                               passes=args.survey_passes, survey_cache=cache,
                                               write=args.write_modules,
                                               base=Path(args.modules_out) if args.modules_out else None)
    except (PipelineError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print(module_drafting.report_text(result))
    print(f"Report: {result.work_dir / 'module_draft.md'}")
    for path in result.written:
        print(f"Module written: {path}")
    return 0


def _draft_pack(args, parser) -> int:
    from parameter_extractor import pack_drafting
    from parameter_extractor.errors import PipelineError
    from parameter_extractor.focused_search import read_paper_list
    items = list(read_paper_list(args.papers)) if args.papers else []
    items += [Path(args.pdf)] if args.pdf else []
    items += [args.paper] if args.paper else []
    if not items:
        parser.error("--draft-pack needs sample papers: --papers LIST, --pdf or --paper")
    if not args.area_name:
        parser.error("--draft-pack needs --area-name")
    overrides = {"prefer_arxiv": args.arxiv, "include_supplements": not args.no_si}
    if args.out:
        overrides["output_dir"] = args.out
    overrides.update(_provider_overrides(args, parser))
    config = RunConfig.from_settings(**overrides)
    from parameter_extractor.pubchem import PubChem
    from parameter_extractor.registry import default_pubchem_cache_path
    pubchem = None if args.no_pubchem else PubChem(default_pubchem_cache_path())
    try:
        result = pack_drafting.draft_pack(items, args.draft_pack, args.area_name, args.area_description, config,
                                          on_progress=lambda d, n, m: print(f"[{d}/{n}] {m}"),
                                          passes=args.survey_passes, tidy=not args.no_tidy,
                                          modules_on=not args.no_modules,
                                          compounds=True if args.find_compounds is not None else None,
                                          pubchem=pubchem)
        if pubchem is not None:
            pubchem.save()
    except (PipelineError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print(f"Data pack written to {result.pack.folder} (report: drafted_from.md; work files: {result.work_dir})")
    for module, lines in result.modules.items():
        print(f"Module '{module}' added (" + "; ".join(f"{p}: {', '.join(t[:4])}" for p, t in
                                                     result.module_evidence.get(module, {}).items()) + "):")
        for line in lines:
            print(f"  {line}")
    for line in result.left_to_modules:
        print(f"  left to a module: {line}")
    for line in result.compound_lines:
        print(f"  compounds: {line}")
    for p in result.problems:
        print(f"  {p}")
    return 0


def _user_pack(pack_id: str):
    from parameter_extractor import packs
    pack = packs.available().get(pack_id)
    if pack is None or not str(pack.folder).startswith(str(packs.user_packs_dir())):
        raise SystemExit(f"'{pack_id}' isn't one of your data packs (the app's own can't be changed: copy one "
                         f"first). Yours: {', '.join(p for p, x in packs.available().items() if str(x.folder).startswith(str(packs.user_packs_dir()))) or 'none'}")
    return pack


def _find_compounds(pack_id: str, args) -> int:
    from parameter_extractor import compound_setup
    from parameter_extractor.pubchem import PubChem
    from parameter_extractor.registry import default_pubchem_cache_path
    pack = _user_pack(pack_id)
    plan, done, problems = compound_setup.set_up_compounds(
        pack.folder, None if args.no_pubchem else PubChem(default_pubchem_cache_path()), tidy=not args.no_tidy)
    for c in plan.compounds:
        print(f"  {c.name:30} CID {c.cid or '-':<10} {', '.join(c.columns())}   ({'; '.join(c.sources)})")
    for line in done:
        print(line)
    if plan.not_identified:
        print("not identified: " + ", ".join(plan.not_identified))
    for p in problems:
        print(f"  {p}")
    return 0


def _suggest_additions(args, parser) -> int:
    from parameter_extractor import pack_drafting
    from parameter_extractor.errors import PipelineError
    from parameter_extractor.focused_search import read_paper_list
    from parameter_extractor.pubchem import PubChem
    from parameter_extractor.registry import default_pubchem_cache_path
    pack = _user_pack(args.suggest_additions)
    items = list(read_paper_list(args.papers)) if args.papers else []
    items += [Path(args.pdf)] if args.pdf else []
    items += [args.paper] if args.paper else []
    if not items:
        parser.error("--suggest-additions needs sample papers: --papers LIST, --pdf or --paper")
    overrides = {"prefer_arxiv": args.arxiv, "include_supplements": not args.no_si}
    if args.out:
        overrides["output_dir"] = args.out
    overrides.update(_provider_overrides(args, parser))
    try:
        result = pack_drafting.suggest_additions(pack.folder, items, RunConfig.from_settings(**overrides),
                                                 on_progress=lambda d, n, m: print(f"[{d}/{n}] {m}"),
                                                 passes=args.survey_passes, tidy=not args.no_tidy)
    except PipelineError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    for s in result.suggestions:
        print(f"  [{s.kind}] {s.title}: {s.detail}" + (f"  ({s.reason})" if s.reason else ""))
    if result.left_out:
        print("already covered: " + ", ".join(result.left_out))
    if args.apply_suggestions and result.suggestions:
        done, problems = pack_drafting.apply_additions(pack.folder, result.suggestions,
                                                       None if args.no_pubchem else PubChem(default_pubchem_cache_path()))
        print("\n".join(done))
        for p in problems:
            print(f"  {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
