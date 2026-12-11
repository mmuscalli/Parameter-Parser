# extraction_pipeline: guide for agents

Read this before touching code here. It describes the current state, the rules that apply to every change and the
decisions that still hold. It is written for you, the agent; people read `README.md`. The full dated record of every
round (what was built, measured and decided, and why) is in `docs/history/` (index: `docs/history/README.md`, one
line per section). **Search it, don't read it whole** (about 240 KB): `grep -n KEYWORD docs/history/*.md`, then read
the section around the hit. Before redoing research or proposing an idea, search there; it was probably measured.

## What the project is

RUMMAGED (Reconfigurable User-defined Modules for the Model-Assisted Gathering of Experimental Data; called
Parameter Extractor until 2026-11-26) reads scientific papers the USER has chosen and extracts the experimental values they report into
dataset rows, with an LLM, for review by a person. It speeds up building a dataset by hand; it does not replace the
review (Mickey Muscalli, the owner and only developer). It started as a tool for the hand-built prebiotic
peptide-synthesis dataset one level up (`../PaperDataTemplate.xlsx`, 50 papers / 1,356 rows) and is now general:
**data packs** define research areas. Paper selection is the user's job; triage (`--triage-only`) is an optional
screening tool, never a gate in the pipeline.

Front ends: a PySide6 window (`parameter-extractor-gui`), a command line (`parameter-extract`), and PyInstaller
builds for macOS (`dist/RUMMAGED.app`, `dist/RUMMAGED Dev.app`; unsigned; signing, notarization and the Windows build are deferred by Mickey; don't start them).
Version: `parameter_extractor.__version__` (0.7.15, tag `v0.7.15`, on `main`), the one place it is set.

## Map of the code (`src/parameter_extractor/`, ~36K lines)

- `pipeline.py`: the library entry points. `run_pipeline(pdf_or_id, RunConfig, on_progress, cancel_event)` =
  `extract` (= `read_paper`, local: parse, table images, figures, equations; then `extract_steps`, the model
  requests: row plan [+ paper details], then the other steps in parallel) + `finish` (local: rows, calculations,
  review of new variables, flags, files). The GUI calls `extract` and `finish` itself so figures can be digitized
  in between. No prints: progress via `run_context.ProgressEvent`, cancellation checked between steps.
- `config/run_config.py` `RunConfig`: everything one run needs (key, models, pack, options), passed explicitly.
  `config/settings.py` + `config/.env` are CLI defaults only; never read `settings.ANTHROPIC_API_KEY` elsewhere.
- `run_context.py` (per run: config, run folder, client, usage), `errors.py` (every user-facing failure is a
  `PipelineError` subclass with a plain message), `api_client.py` (the only place that talks to Anthropic:
  `call_structured`, caching, batch mode, retries; local servers via `local_models.py`; developer handoff via
  `handoff.py`).
- `stages/`: one module per built-in step; `stages/optional.py` runs **configurable steps** declared as JSON
  (`stages/specs`, pack and module `stages/*.json`); `stages/prompt_loader.py` assembles prompts (pack's own, else
  module's, else `prompts/`; slots `{{PACK_RULES}}`, `{{MODULE_RULES}}`, `{{RESEARCH_AREA}}`, ...).
- `schemas/`: pydantic answer formats (compact, short aliases), `prompts/`: shared prompts.
- `packs/` (`prebiotic_chemistry`, `exoplanets`, hidden `_template`; users' own in `<app data>/packs/`) and
  `modules/` (shared parts linked by reference: analysis, solution_chemistry, kinetics, wet_dry, peptides_oligomers,
  mineral_surfaces, impact_shock, heat_flow_chamber, flow_reactor, fluid_inclusions, lab_experiment (general lab
  conditions, linked to every drafted lab pack; its conditions join the pack's first step, `joins_first_step`),
  sample_time (each row's time point `duration_hr` as a module `row_values` entry + `is_last_sample`; new packs and
  lab packs link it; modules can carry `row_values` and `formulas`); and two CORE modules every pack has, not linked
  in pack.json: rows (the row plan, identifiers, row columns, the set_variables calculation) and paper_details (the paper's details request and its
  columns) -- `modules.core()`, the columns every pack gets are their standard_columns (`packs.common_columns()`);
  peptides_oligomers and solution_chemistry also carry compound vocabularies (`compounds.json`, from the prebiotic
  pack's; `scripts/build_module_compounds.py`); `modules/README.md`).
  Loader `packs/__init__.py` (merged manifest = pack + linked modules + `module_settings.py`).
- `ingestion/`: PDF parsing (`pdf_parser.py`: pdfplumber text, pypdfium2 renders; no poppler), table / figure /
  equation finders, supplements, arXiv and CrossRef sources, rows (`flatten_to_template.py`, `figure_rows.py`),
  `normalize.py`, `new_variables.py`, `observations.py`, `table_check.py` (table values vs a second reading:
  arXiv text, else the PDF's text layer; flags only). `calculators/`: local calculations (mixing, amounts, totals,
  exoplanet masses, ...). `validation/`: plausibility flags, quote checks, exoplanet archive check, gold standard (off).
- Shared logic at the top level: `units.py`, `names.py` (species matching), `registry.py` (columns, synonyms,
  compounds per data pack), `column_order.py`, `value_types.py`, `variable_categories.py`, `formulas.py`, `voting.py`
  (passes), `scopes.py`, `compound_names.py`, `pubchem.py`, `pricing.py`.
- Multi-paper: `paper_queue.py` (full extraction queue), `focused_search.py` (a few values across many papers;
  `check_every` / `--check-every-parameter` / the window's "Answer for every value": a required answer per parameter,
  parameter_checks.csv -- for controlled tests; compound columns are parameters too, described and screened by the
  compound's PubChem title / synonyms, chosen under each compound in the Parameters panel).
  Earlier runs: `unread_figures.py` + `gui/unread_review.py` (a finished run's or queue's figures it didn't digitize,
  read by hand afterwards -- File > Review a run's unread figures…, and a link at the end of a queue with figures
  read automatically; saved in `<app data>/figures_added/`, then a rebuild adds them: `RunConfig.added_figures`),
  `run_folder.py` (a run folder read back into a RunResult: File > Open a results folder…, listed by data pack in
  `gui/open_results.py`),
  `resume.py` (resume / rebuild from a run's or queue's saved answers into a NEW folder; CLI --resume / --rebuild).
  `corrections.py` (the reviewer's corrections -> corrections.json + the dataset files; checked marks ->
  flags_checked.json; carried over by rebuild / resume).
  `flag_targets.py` (which cells a flag is about; flags of different kinds about the same cells merged) and
  `gui/flagged_values.py` (Things to check > Review flagged values…; boxes a value on its saved table image via
  `ingestion/table_locate.py`, from the PDF's text layer).
  Growing a pack from a run: `pack_growth.py` + `gui/pack_growth.py` (a run's / queue's values left out for want of
  a column -- new_variables.json "left_out" -- one line per name over the papers (never merged by column); ticked ones remembered
  in the registry, so a rebuild writes them free, and / or added to the user's pack via
  pack_drafting.apply_additions; Data Packs > Grow a data pack from a run…, a link after a queue).
  New data packs: `gui/pack_assistant.py` (Data Packs > New data pack…, guided: papers -> survey + where to start ->
  the columns as a dataset -> ready; Copy keeps the short NewPackDialog) on `pack_drafting.survey_papers` /
  `draft_pack(surveys=...)` and `pack_start.py` (advice from the surveys: a built-in pack covering 60 % of the
  variables 2+ papers report is offered as is, else a draft; `review_items` / `apply_review`).
  Pack authoring: `variable_builder.py` + `gui/variable_builder.py` (Build columns…: compounds identified by the
  name rules and PubChem -> compound columns; other values -> conventional columns / step parameters),
  `pack_editing.py` (+ `check`), `pack_drafting.py` (an astronomy design that covers the exoplanet
  pack is written on it: `built_in_base`, `conventions.archive_column`), `compound_setup.py`, `conventions.py`,
  `pack_modules.py`, `module_drafting.py`, `pack_overview.py`.
- `gui/`: `main_window.py` (five numbered steps: data pack, papers, what to extract, options, run; results tabs),
  `multi_runs.py`, `digitizer.py` + `figure_dialog.py`, `variable_review.py`, `registry_dialog.py`,
  `pack_windows.py` (the pack editor: pages in a grouped sidebar, `_PageTabs`; reach a page by name with
  `tab_index`) / `packs_window.py` / `pack_assist.py`, `settings_dialog.py` (keys, folder, lookups),
  `models_window.py` (Models menu: profiles and connections), `themes.py` (Settings > Theme: every theme on Qt's Fusion style, Default with the platform's colours; palettes + the
  shared highlight colours `MARKS`, changed in place; new colours go there, not into a window).
- `model_profiles.py`: model profiles (a connection + a model per role + output cap, temperature, caching, steps at
  once, retries, prices) and connections (Anthropic API; Ollama / OpenAI-compatible servers, local or hosted) in
  `<app data>/model_profiles.json`; `apply(config, profile_id)` sets RunConfig (`profile_roles`, `temperature`,
  `max_parallel_stages`, `max_retries`, `prices`, or provider "local" + `local` for a server). On servers a profile
  also sets reasoning and an output cap per role or step, and steps can have a model of their own (`reasoning`,
  `output_caps`, `roles`; resolved by `local_models.for_step`: the step, else its role, else '*'). On a server an
  extraction step whose answer breaks off twice is left out and flagged (`pipeline._collect`); on Claude it still
  stops the run.
- `step_info.py`: what a built-in step (chemistry, analysis, fit_models) reads, records, fills and is told for a pack
  (read-only pages in the pack editor's Steps tab and on module pages). Update its `DOCS` when a step's columns change.
- `diagnostics.py`: `--self-check` (free; verifies an install or a built app).
- `record_tree.py` (from the levels-and-facets work, step 1): the run's observations as a tree of the pack's levels
  (`levels`, category `level`), values grouped by facet -> `<paper>_record.json`; flattens back to the same CSVs
  (tests/test_record_tree.py). Step 2: `gui/record_view.py` (results by set; corrections there),
  `gui/structure_page.py` (pack editor: level words, each kind of value's level; `category_levels`),
  `column_labels.py` (names in words). Step 3: fill settings per kind of value (`fill`, `category_fill`,
  `fill_columns`; `shared_values.selectors`; older packs keep shared_columns / group_columns). Step 4: an optional `run` per sample in the
  row plan (prebiotic prompt) -> a run level in the record; measured 2026-11-18 (docs/history). Pack editor:
  `gui/structure_canvas.py` (the Map tab: the pack as a picture; double-click / right-click opens the tabs) and
  `gui/category_panel.py` (the Columns tab: a kind of value's settings beside its columns), `gui/rules_page.py`
  (the Rules tab: each shared prompt laid out, the pack's rules at its {{PACK_RULES}} slot).
- `pack_sharing.py` + `gui/pack_share.py`: a data pack as one `.rummagedpack` file (zip: the pack, the user's own
  modules it links, optionally its remembered registry entries and Must answer columns) -- Data Packs > Export /
  Import, the Data packs window's buttons, a file dropped on the window or double-clicked (document type in the
  spec; `gui/app.PackFiles`), CLI --export-pack / --import-pack. Import checks before writing (JSON / Markdown /
  text only, no paths outside, size cap, the app's modules present), a taken id -> copy or replace (backup), a
  different module of the same id renamed.
- `gui/tour.py`: the guided tour (a first launch, Help > Guided tour…; `gui/editor_tours.py`: optional walkthroughs of the pack editor's pages, from the button under its sidebar): an overlay that only paints, an event filter
  that leaves only the step's controls usable, a bubble per step with Skip; branch tours in New data pack, Settings and Review new variables (when it opens during the run).
- `gui/notify.py`: Dock bounce + system notification when a run of 45 s or more ends (or waits for a review) while
  the app is in the background (Settings; W5).
- `exchange.py`: requests for another assistant -- a paper's requests exported as a brand-neutral package (nothing
  sent), its answers imported into a normal run (File menu; CLI --export-requests / --import-answers). Public; the
  developer handoff stays developer-only.
- `column_sources.py`: what fills each column (the Columns tab's "Filled by"); `validation/exoplanet_archive.py`
  also fills empty catalogue columns from the archive (calculation `archive_values`).
- `parameter_checks.py`: answering for every parameter: a required `checked` entry per column in a step's answer
  (StageSpec.check_columns, set by for_run, never written to files; the row plan's time / set type and the paper
  details too, through their answer formats). Which columns: the user's "Must answer" columns
  per data pack (the Columns tab, highlighted, usable on the app's own packs too; kept in `<app data>/must_answer.json`,
  `parameter_checks.marked` / `set_marked`; a pack's own `check_columns` from 0.6.6 still count; step parameters and
  compound columns -- the chemistry step answers per compound column), RunConfig.check_columns (CLI --check-column), and with RunConfig.check_every_parameter (the
  reading options' "Answer for every value of the steps", CLI --check-every-parameter) every step parameter. After a
  run: parameter_checks.csv + a `parameter_check` flag where the answers and the values disagree. None asked: every
  request as before.
- `pack_check.py` (CLI --check-pack): a data pack change checked on the user's own runs -- rebuilt with the pack as it
  is now against the saved dataset and their corrections, and step mistakes planted (configurable steps' columns, chemistry compounds, digitized figures; repaired / flagged /
  silent). Free, never writes into the runs. Window: Data Packs > Check a data pack on past runs… (`gui/pack_check.py`).
- `calculators/plan_checks.py`: row-plan checks -- `plan_mismatch` flags, and `merge_product_rows` (a plan with a row
  per product, local models' and Haiku's mistake -- products in the row labels, or rows of an oligomer series alone
  -- merged back before the steps; flag `plan_merged`; the saved answer stays the model's, merged again when read
  back; `relabel_answers` moves old answers to the merged rows; eval/row_plan_check_2026-12).
- `calculators/value_checks.py`: flags values that don't fit the paper's own labels, tables or figures (modules'
  calculations: solution_chemistry's label_compounds / repeated_results / table_compounds, Rows' figure_checks).
- `tests/test_synthetic_answers.py` + `tests/fixtures/synthetic/`: three invented papers' recorded answers with step
  mistakes planted and rebuilt (free; how to add a case in the fixtures' README; open gaps with --gaps). Made by
  `eval/synthetic_papers_2026-12/` (papers.py, make_fixtures.py). Shippable: nothing from a real paper.
- `scripts/figure_bench.py`: a queue's figures re-read with its saved suggestions (free) -- for work on automatic
  figure reading (`digitizing/auto_figure.py`, `auto_axes.py`); compare two outputs for figures gained and lost.
- `estimate.py`: cost and time before a run (under the Run button, `--estimate-only`), from `estimate_data.json`
  (rebuild it with `scripts/build_estimate_data.py` after many new runs; check with `scripts/check_estimates.py`).

## Rules for every change

- **Tests.** `PARAMETER_EXTRACTOR_NO_KEYCHAIN=1 ../.venv/bin/python scripts/run_tests.py` from the repository root
  (~2 min; each `tests/test_*.py` in its own process; no pytest). Gate: "0 failed, 0 skipped". A SKIP is a failure
  (usually a paper's PDF not found after papers were moved). Failing files' output: `tests/.last_failures.log`.
- **Test isolation.** Every test file starts with `import _isolation` (empty data folder via
  `PARAMETER_EXTRACTOR_DATA_DIR`, keychain off, QSettings in a temp ini), uses temp folders only, and takes facts
  about the app's packs from `tests/pack_facts.py` instead of listing their steps or columns. After changing tests
  that touch packs, or the app's packs themselves: `python scripts/check_test_robustness.py` (~6 min).
- **Replays stay byte-identical.** Recorded answers in `runs/reference/<name>/` (eder1994, faisal2005, kim2017,
  kim2019, truman2024, aa57186-25_arxiv) and the older `runs/*_auto/` fixtures are replayed through the real
  pipeline and must reproduce their expected CSVs exactly. A deliberate output change: regenerate by replay with a
  checker proving only the intended cells changed (back up `runs/` first; `scripts/backup_runs.py`).
  `scripts/record_reference.py` records a new reference. Replays don't see requests, so:
- **Requests to Claude must not change by accident.** Prompts and schemas are tuned and measured; a change meant for
  local models must leave Claude's requests identical (there are tests for it).
- **Run folders are an interface**: every run writes `run_config.json` (paper + settings) first, every audit a
  `request_fingerprint`, a queue its `queue.json`; resume / rebuild and Open a results folder read them. Keep them
  (and the files `run_folder.load_result` reads) when changing what a run writes; a run never writes into another
  run's folder.
- **GUI tests**: pump with `processEvents()` + `time.sleep`; never `QTest.qWait` (holds the GIL; the worker never
  runs). Check drawing natively too, not only offscreen. No window opens the next one from its own handlers (it
  records what comes next and closes; the opener opens it): `tests/test_window_chains.py`. Lists of settings use
  `gui/widgets.style_rows`; a window's opening size goes through `gui/widgets.fit_to_screen` (laptop screens). The app raises its top modal window whenever it comes back to the front (`widgets.install_modal_raiser`): a message box can't hide under the window it blocks.
- **Schemas sent to the model**: flat, few `Optional`s (grammar size limit: "compiled grammar is too large"), every
  field required in the sent schema (`optional.ALL_REQUIRED`, `_required`) with Python defaults kept so old
  recordings load. Count with `json.dumps(transform_schema(Model)).count("anyOf")`. `count_tokens` is free; use it
  for audits.
- **Live runs cost money** ($0.01–0.30 a paper, up to ~$1.85 for teng2023 on Standard). Local runs need Mickey's PC
  (Ollama at `http://192.168.1.129:11434`; `parameter-extract --list-local-models`; LAN only, no authentication;
  don't expose it). Ask Mickey before either, with a cost or time estimate.
- **Keys**: only in `RunConfig` and the keychain (`gui/key_store.py`); never in files or logs.
  `PARAMETER_EXTRACTOR_NO_KEYCHAIN=1` in tests and ad-hoc scripts (reading the keychain from the venv prompts).
- **`runs/` is local, never pushed** (audits hold the papers' text). Back it up with `scripts/backup_runs.py`.
- **After a round of code changes:** build both apps (`packaging/build_macos.sh`, `packaging/build_macos.sh --dev`;
  never while Mickey has that app open -- a bundle rebuilt under a running app breaks it; the script refuses),
  run each with `--self-check` (`env -i HOME=$HOME "dist/RUMMAGED.app/Contents/MacOS/RUMMAGED" --self-check`, the same for `RUMMAGED Dev`), write
  the round up (below), commit and push. A docs-only change needs no build.
- **Writing a round up:** append a dated section (`## Title (YYYY-MM-DD, Mickey: why)`) to the current month's
  `docs/history/YYYY-MM.md` (a new month starts a new file) and add its line to `docs/history/README.md`. Change
  THIS file only where a current fact, rule or decision changed; keep it short.

## Decisions that still hold (Mickey's)

Search `docs/history/` for the details and the measurements behind each.

- **Name**: the app is RUMMAGED (`APP_TITLE`, `APP_FULL_NAME` in `parameter_extractor/__init__.py`). Stored names keep
  "Parameter Extractor" so nothing is lost: the data folder (`registry.APP_NAME`), QSettings, keychain entries, the
  signing identity, the bundle id, `~/Documents/Parameter Extractor`, the package and the command-line tools.
  The app icon is `packaging/icons/source/logo_small.png` at every size (the Dock shows it); the full `logo.png` is
  in Help > About. `scripts/make_icons.py` writes all icon files at once, the app icon on Apple's rounded tile (its colour: `BACKGROUND` at the top of the script; None = transparent).
- **Wording**: the user-facing term is "data pack" (code and prompts keep "pack" / "research area"). A *step* is one
  model request per paper (built-in = code; configurable = JSON spec; the code still says "stage"); a *calculation*
  is local and free; a *module* is shared and linked by reference, never copied (`pack_modules.migrate_copies`).
- **Defaults**: the Standard profile (Sonnet 5.5; paper details on Haiku) stays the default. Profiles: standard,
  balanced (Sonnet plans, Haiku extracts; not for exoplanets), economy (Haiku; figure suggestions and equations
  stay on Sonnet). Passes 1–3 with a vote. Pressure unit: bar. The built-ins can be changed in the Models window
  (asks first; stored as changes; Reset): an UNCHANGED built-in must send exactly the requests it always did
  (`profile_roles` empty -> the old `model_for` path; tests/test_model_profiles.py compares the built requests).
- **Review before writing**: a value for a column outside the pack's vocabulary (new variable, new compound of any
  type) is written only after the user accepts it once (remembered in the registry). Vocabulary-defined columns
  (the pack's, its modules', analysis vocabulary) are written directly. Assumed values are flagged and offered,
  never included automatically, never remembered.
- **Flags**: over-flag rather than under-flag; cut noise by grouping or rewording, never by dropping. The Flagged
  values window shows `Flag.minor` notes ('medium' confidence, a majority vote) only on request and lists a flag
  about one value on several rows once; Things to check lists every flag.
- **Columns**: `PaperDataTemplate.xlsx` is frozen (never edited). The prebiotic pack uses its own trimmed copy
  (`template_vocab.json`, generated from the xlsx). One column format for every compound:
  `<role>_<name>_<phase>_<measure>` (role initial / sampled / stock, or calculated for a value the paper calculated
  or modelled; `initial_Gly_aq_mM`, `sampled_Gly-Gly_aq_%yield`, `sampled_(Gly)4_aq_mM`,
  `sampled_4mer_A_aq_mM`); old names convert (`flatten_to_template.current_column_name`). Analysis columns
  `analysis_<technique>_<setting>[_range][_<unit>]`. Ranges `low:high` in `_range_` columns; averages `_avg`;
  limits ('<0.2') a `<column>_lim` column beside the value (1 upper / -1 lower, as the exoplanet pack's `lim`).
  Dataset columns are ordered by variable category (`column_order.py`), all of a pack's columns written.
- **Rows**: set = an experiment condition / host star, sample = a time point / planet (pack words in `units`).
  Rows come from tables and digitized figures (2026-11-12; `RunConfig.rows_from_text` / Options / `--rows-from-text`
  also makes rows from text or captions with complete conditions -- the row-plan prompts' {{#TEXT_ROWS}} sections);
  a review's reproduced data are rows marked with their source (`original_data_reference`, `cited_data` flags); a comparison
  table is one row per entry; field samples and model values only when the paper labels them so (plan `rk`, column
  `result_type`; paper-wide experiment conditions stay off them); a paper with no rows gets a summary row. Exoplanets:
  one row per (planet, fit solution); every posterior mode and estimate by another method is kept.
  Every chemistry dataset has `set_independent_variable` / `set_independent_value` (what a set varies, from the
  rows; calculators/set_variables.py); a condition given for a starting solution reaches every row with that
  composition, figure rows too (`for`, calculators/keyed_conditions.py).
- **Units**: an explicit table (`units.py`, no pint), never guess: ranges, lost exponents ("10-4 M"), unknown units
  are refused and flagged. A plain "u" reads as µ where the µ form is known; lower-case "um" / "mm" / "nm" are read
  as molar or metre by the column they go into. Astronomy has its own table ("m" is molar in chemistry).
- **Names**: species matching is exact rules + synonym tables, never fuzzy. PubChem (exact CID matches, codes only
  when corroborated) only for names the rules don't match; `names.AMBIGUOUS` (TMP, p2A, ...) never matched.
- **Ambient**: "ambient / room temperature" = 25 °C, "ambient / atmospheric pressure" = 1 bar; a sealed batch with no
  stated pressure starts at 1 bar (flagged). Bare "water" = distilled water (flagged).
- **Validation against a curated answer set is OFF** (`settings.USE_GOLD_STANDARD`, `gold_standard_eval.ENABLED`);
  Mickey is building the set. Don't turn it on; `eval/gold_standard/` is empty by design.
- **Deep calculators** (ionic strength, pKa, WORM) are not reimplemented; they exist in R in `../Calculators/`, and
  their columns were removed from the prebiotic pack on 2026-10-22.
- **Developer handoff** (`handoff.py`: Claude Code answers the requests) only with `PARAMETER_EXTRACTOR_DEV=1` or the
  Dev build; excluded from the public build (claude.ai login can't be offered by third-party apps). Handoff answers
  are Claude Code's, so they can't evaluate a model.
- **Local models**: unvalidated, every run flagged. Servers and profiles in the Models window
  (`model_profiles.json`; the old `local_models.json` is brought over once as the connection "Local server"); a
  server's key is in the keychain (account `model-connection:<id>`, the migrated one keeps `local-model-server`).
  A hosted server without prices shows its cost as unknown, a private one as $0. Requests to servers put the paper
  first and, on private servers, prime a checkpoint after it before each step (hybrid models like qwen3.8 only reuse
  back to checkpoints: docs/local_model_notes.md issue 14). Enter the context
  length that fits on the GPU, not the model's reported maximum. `local_models.LOCAL_REQUIRED` makes fields local
  models skip (`txt`, `sample`, `mode`, `meth`) required for local servers only. Pain points and the checklist for a
  new model: `docs/local_model_notes.md`; test tool `scripts/check_local_model.py`.

## Already measured and decided: don't propose again

| Idea | Result | Where |
|---|---|---|
| Table grids (cells read locally, the model maps them) | +6% cost, no accuracy gain; off (`RunConfig.table_grids`) | `eval/table_grids_2026-11-07.md` |
| Pre-parse switching off parameters a paper lacks | −3% cost, accuracy 97.5% → 89.7%; not wired in | `eval/preparse_2026-11-08.md` |
| Figure suggestions on the cached paper | costs more from the 2nd figure on; off | history 2026-11-03 |
| Pooling one paper's parallel steps into one batch | slower than one-request batches | history 2026-10-27 |
| Pooling a queue's papers into shared batches (E4) | 12 papers, Economy: 16.3 min vs 6.3 (a 24-request batch ~7 min vs ~2) | history 2026-11-29 |
| Balanced profile for exoplanets | worse than Economy on cost and matches | history 2026-10-22 |
| Shared cached step instructions for single papers | +6% for one paper; on only in queues | `eval/shared_instructions_2026-11-07.md` |
| Trigger thresholds beyond `min_hits` | a false trigger ~$0.01, a miss loses values | `eval/organics_heldout_2026-11-09.md` |
| pix2tex / pix2text for equations | inaccurate, or 1.8 GB of dependencies | history 2026-10-15 |
| compact text for prebiotic; caching the plan as 2nd breakpoint | 1–3% / < 2% | history 2026-10-27 |
| Granite Docling V2 as a second reading of tables | 97.6% of numbers, up to 196 s a page on the M2; no Claude misreads found to catch; local models on teng2023: no better than the PDF text layer | `eval/granite_docling_2026-12/README.md` |
| TypeSafe's Jev for extraction | text-only, no free-form strings | history 2026-10-22 |

Accuracy evaluation of 0.6.0 (2026-11-20/21; Standard vs Economy x3, built-in vs drafted packs, plots, local model):
`eval/accuracy_2026-11/REPORT.md` (re-score with its `score.py`).

Open suggestions from the 2026-11-11 review (resume / rebuild, corrections in the window, opening old runs, cost
estimates, local-model speed-ups, ...) and their status: `docs/improvement_suggestions_for_agent.md`.

## Environment

- Project venv one level up: `../.venv` (package installed editable, `pip install -e ".[gui,build]"`).
  PySide6-Essentials pinned `>=6.11,<6.12`; PyInstaller 6.22.3. numpy is a dependency (not excluded in the spec);
  pyobjc 12.2.2 (Vision, Quartz; macOS only) reads table images without a text layer (`ingestion/table_ocr.py`),
  scanned pages (`ingestion/page_ocr.py`) and image figures' tick numbers (`figure_finder.recognized_ticks`);
  pandas is excluded; scipy is not used.
- Papers: `../Paper Files/` (PDFs, never in the repository). Reference runs and fixtures: `runs/` (local).
- User data (packs, modules, registry, caches, local model settings): `~/Library/Application Support/Parameter
  Extractor/`; `PARAMETER_EXTRACTOR_DATA_DIR` replaces it (tests).
- Keychain across rebuilds: builds are re-signed with the local identity from `packaging/make_signing_identity.sh`
  when present, so "Always Allow" survives a rebuild.
- Branches: `main` (on GitHub since 2026-11-11) is the working branch. `levels-and-facets` was merged into it on
  2026-11-29 (a fast-forward, 0.6.22) and is kept at the same commit; `flexible-variables` was retired the same day
  (it was at `v0.5.0`, nothing lost). Commit to `main`; move `levels-and-facets` along with it until Mickey retires it. Tags: `v0.2-figure-digitizer`,
  `backup/flexible-variables-before-public`, `v0.3.0`, `v0.4.0`, `v0.5.0`, `v0.6.0`, `v0.6.1`, `v0.6.2`, `v0.6.3`, `v0.6.4`, `v0.6.5`, `v0.6.6`, `v0.6.7`, `v0.6.8`, `v0.6.9`, `v0.6.10`, `v0.6.11`, `v0.6.12`, `v0.6.13`, `v0.6.14`, `v0.6.15`, `v0.6.16`, `v0.6.17`, `v0.6.18`, `v0.6.19`, `v0.6.20`, `v0.6.21`, `v0.6.22`, `v0.6.23`, `v0.6.24`, `v0.6.25`, `v0.6.26`, `v0.6.27`, `v0.6.28`, `v0.6.29`, `v0.6.30`, `v0.6.31`, `v0.6.32`, `v0.6.33`, `v0.6.34`, `v0.6.35`, `v0.6.36`, `v0.6.37`, `v0.6.38`, `v0.6.39`, `v0.6.40`, `v0.6.41`, `v0.6.42`, `v0.6.43`, `v0.6.44`, `v0.6.45`, `v0.6.46`, `v0.6.47`, `v0.6.48`, `v0.6.49`, `v0.6.50`, `v0.6.51`, `v0.6.52`, `v0.6.53`, `v0.6.54`, `v0.6.55`, `v0.7.1`, `v0.7.2`, `v0.7.3`, `v0.7.4`, `v0.7.5`, `v0.7.6`, `v0.7.7`, `v0.7.8`, `v0.7.9`, `v0.7.10`, `v0.7.11`, `v0.7.12`, `v0.7.13`, `v0.7.14`, `v0.7.15`. Tag a state whenever both apps are built for use.
- Backups: full project archive `../Backups/EORE_Data_Project_FULL_BACKUP_20261012_030042.tar` (before this
  pipeline); dated `runs/` archives from `scripts/backup_runs.py` in `../Backups/`.
