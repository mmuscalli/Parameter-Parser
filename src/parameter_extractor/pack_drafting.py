"""
Draft a data pack from sample papers: instead of starting a new data pack from the template
or a copy, the user gives a name, a short description and a few typical papers; the app

1. SURVEYS each paper (one cheap request per paper -- Claude Haiku 5.5 by default, the paper's text plus its table
   images): the variables its experiments report, with unit, kind, role, the level they vary at, whether
   uncertainties are given and one example -- a survey of what kinds of values exist, not an extraction;
2. MERGES the surveys in one request (Claude Sonnet 5.5): the words for a set / a row, 3-7 variable categories,
   1-4 extraction stages with their parameters (descriptions the extraction model will read, choices, uncertainty
   flags), and rules for planning the rows;
3. WRITES a new pack in the usual format (packs.create_pack from the template, then pack_editing.PackDraft): column
   names get the app's unit suffixes locally (`column_for`: '°C' -> _C, '%' -> _pct, K stored as °C, ...), duplicate
   columns across stages are dropped, the template's examples are removed, and pack_editing.check runs on the result.

No row planning, figure suggestions or values are extracted. The pack opens in the editor for fine-tuning; a report
(drafted_from.md in the pack folder) lists each parameter with the papers that reported it and example values. Costs
are a few cents a paper (survey) plus one Sonnet request; with a local model server (RunConfig.provider == "local")
both steps use the profile's extraction model.
"""
from __future__ import annotations
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Literal, Optional, Sequence

from pydantic import BaseModel, Field

from parameter_extractor import packs
from parameter_extractor.config import settings
from parameter_extractor.config.run_config import RunConfig
from parameter_extractor.errors import AnswersNeededError, PipelineError, RunCancelledError

PROMPTS = Path(__file__).parent / "prompts"
SURVEY_MODEL = "claude-haiku-5-5"          # cheap: a survey of variable kinds, not an extraction
SYNTHESIS_MODEL = "claude-sonnet-5-5"      # one request; the design decisions are made here
MAX_PAPER_CHARS = 200_000
SURVEY_BUDGET, SYNTHESIS_BUDGET = 8000, 16000
RESERVED_CATEGORIES = {"metadata", "methodology", "other"}       # the app's shared categories


# ---- answers -------------------------------------------------------------------------------------------------------

class SurveyVariable(BaseModel):
    name: str = Field(description="The variable as the paper calls it.")
    column: str = Field(description="Short snake_case column name WITHOUT a unit, e.g. 'reaction_temperature'.")
    unit: str = Field(description="Unit the values are given in ('°C', 'mM', 'h', '%'); '' for text or unitless.")
    kind: Literal["number", "integer", "text"]
    role: Literal["condition", "material", "composition", "result", "method", "other"]
    description: str = Field(description="What it is, at most 20 words.")
    level: Literal["row", "set", "paper"] = Field(description="Where values differ: between rows, between groups "
                                                              "of rows, or one value for the paper.")
    uncertainty: bool = Field(description="The paper gives uncertainties / error bars for it.")
    where: Literal["table", "text", "figure"]
    example: str = Field(description="One value as printed, with its unit.")


class SurveyCompound(BaseModel):
    name: str = Field(description="As the paper writes it: formula or abbreviation ('MgCl2', 'ImpA', 'Gly-Gly').")
    full_name: str = Field(description="The full chemical name when the paper gives or implies one ('adenosine "
                                       "5'-phosphorimidazolide'); '' when the name is already the full name.")
    role: Literal["starting", "product", "reagent", "analysis", "other"] = Field(
        description="starting: a reactant or other substance in the starting solution; product: formed or measured "
                    "at the end; reagent: buffer, salt, activating agent, catalyst in the reaction solution; analysis: "
                    "used only to analyse the samples (mobile phase, eluent, ion-pair reagent, MALDI matrix, "
                    "calibration standard); other.")
    example: str = Field(description="One amount or concentration as printed ('10 mM'), or ''.")


class PaperSurvey(BaseModel):
    field: str = Field(description="What the paper studies, at most 15 words.")
    row_unit: str = Field(description="What one row of results is, e.g. 'one time point of one reaction'.")
    set_unit: str = Field(description="What groups rows, e.g. 'one reaction condition'.")
    variables: List[SurveyVariable]
    compounds: List[SurveyCompound] = Field(description=(
        "EVERY chemical compound the experiments use or form -- reactants, salts (each salt separately, by its "
        "formula as written: MgCl2, NaCl, KCl), buffers, activating agents, products (each product separately) -- "
        "from the tables, the methods and the text; not instruments, minerals or materials. [] for no chemistry."))
    notes: str = Field(description="Anything unusual about how the results are reported, at most 20 words; or ''.")


class ProposedCategory(BaseModel):
    id: str = Field(description="snake_case id, not 'metadata', 'methodology' or 'other'.")
    label: str
    description: str = Field(description="What belongs in it, one sentence.")
    value_type: Literal["number", "text", "any"]


class ProposedParameter(BaseModel):
    column: str = Field(description="snake_case WITHOUT a unit; the app adds the unit suffix.")
    unit: str = Field(description="The unit values are stored in; '' for text or unitless.")
    kind: Literal["number", "integer", "text"]
    description: str = Field(description="One sentence: exactly what belongs in the column (the extraction model "
                                         "reads it).")
    category: str = Field(description="One of the category ids.")
    choices: List[str] = Field(description="Allowed words for a text parameter with few values; else [].")
    uncertainties: bool
    papers: int = Field(description="How many of the sample papers report it.")


class ProposedStage(BaseModel):
    name: str = Field(description="snake_case, e.g. 'conditions'.")
    label: str
    description: str = Field(description="What the stage extracts, one sentence.")
    per: Literal["sample", "set"]
    keywords: List[str] = Field(description="[] when every paper needs the stage; else words that trigger it.")
    parameters: List[ProposedParameter]
    rules: List[str]
    other_hint: str


class PackProposal(BaseModel):
    description: str
    set_word: str
    sample_word: str
    categories: List[ProposedCategory]
    stages: List[ProposedStage]
    row_rules: List[str]
    notes: str


# ---- result --------------------------------------------------------------------------------------------------------

@dataclass
class SurveyedPaper:
    item: str
    name: str
    survey: Optional[PaperSurvey] = None
    error: str = ""
    cost_usd: float = 0.0


@dataclass
class DraftResult:
    pack: packs.Pack
    proposal: PackProposal
    papers: List[SurveyedPaper]
    problems: list                         # pack_editing.Problem
    work_dir: Path
    cost_usd: float = 0.0
    dropped: List[str] = field(default_factory=list)      # duplicate columns left out
    compound_lines: List[str] = field(default_factory=list)   # compound_setup, when asked for with the draft
    tidied: List[str] = field(default_factory=list)           # names changed to the conventions (conventions.py)
    modules: Dict[str, List[str]] = field(default_factory=dict)   # pack_modules added: {module: lines done}
    module_evidence: Dict[str, Dict[str, List[str]]] = field(default_factory=dict)   # {module: {paper: why}}
    left_to_modules: List[str] = field(default_factory=list)    # proposed parameters / steps a linked module covers
    by_column: Dict[str, ProposedParameter] = field(default_factory=dict)   # the pack's column -> what was proposed


# ---- column names --------------------------------------------------------------------------------------------------

def _slug(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", text or "").strip("_").lower()
    return ("v_" + s) if s[:1].isdigit() else (s or "value")


def _unit_token(unit: str) -> str:
    t = re.sub(r"([A-Za-zµμ°]+)\s*\^?[-−]1\b", r"per_\1", unit)          # 'h-1' -> 'per_h'
    t = t.replace("%", "pct").replace("µ", "u").replace("μ", "u").replace("°", "").replace("/", "_per_")
    return re.sub(r"[^A-Za-z0-9]+", "_", t).strip("_")


def column_for(base: str, unit: str, kind: str = "number", system: str = "lab") -> tuple:
    """(column, stored unit): the app's unit suffix for the unit when it has one ('°C' -> 'temperature_C', K values
    stored as °C, '%' -> '_pct'), else the unit itself as a suffix ('energy_eV'); text: no unit. `system`
    'astronomy' (conventions.unit_system): an astronomy unit stays the field's own ('orbital_period_d',
    'effective_temperature_K', 'planet_mass_M_E'); other units as for any pack."""
    from parameter_extractor.ingestion.observations import unit_for_column
    from parameter_extractor.units import canonical_unit
    from parameter_extractor.variable_categories import unit_suffix
    from parameter_extractor.conventions import strip_unit_words
    base = re.sub(r"(^|_)ph(?=_|$)", r"\1pH", strip_unit_words(_slug(base)))   # 'pH' columns are read as pH values
    unit = (unit or "").strip()
    if kind == "text" or not unit or unit.lower() in ("none", "unitless", "dimensionless", "-"):
        return base, ""
    if unit.lower() == "ph":
        return (base if re.search(r"(^|_)pH($|_)", base) else base + "_pH"), ""
    if system == "astronomy":
        from parameter_extractor.conventions import astronomy_column
        found = astronomy_column(base, unit)
        if found:
            return found
    canon = canonical_unit(unit)
    suffix = unit_suffix(canon) if canon else ""
    if not suffix:
        suffix = "_" + _unit_token(canon or unit) if _unit_token(canon or unit) else ""
    if suffix and base.lower().endswith(suffix.lower()):
        base = base[: -len(suffix)]                          # the model put the unit in the name anyway
    column = base + suffix
    named = unit_for_column(column)
    if not canon and named and named != unit:
        # a unit the app doesn't convert whose token ends like one it does ('% h-1' -> '..._per_h' reads as hours):
        # no suffix, the unit stays on the parameter
        return base, unit
    return column, (named or canon or unit)


# ---- the two steps -------------------------------------------------------------------------------------------------

def _prompt(name: str, **slots) -> str:
    text = (PROMPTS / f"{name}.md").read_text()
    for key, value in slots.items():
        text = text.replace("{{" + key + "}}", str(value))
    return text


def _config(config: RunConfig) -> RunConfig:
    """The drafting steps' models: Haiku surveys, Sonnet merges (a local server: the profile's models)."""
    if config.is_local or config.handoff_dir:
        return config
    models = {**config.models, "pack_survey": config.models.get("pack_survey", SURVEY_MODEL),
              "pack_synthesis": config.models.get("pack_synthesis", SYNTHESIS_MODEL),
              "module_synthesis": config.models.get("module_synthesis", SYNTHESIS_MODEL)}
    return replace(config, models=models, model_profile="standard", batch_mode=False, passes=1)


def merge_surveys(surveys: List[PaperSurvey]) -> PaperSurvey:
    """Several passes over one paper -> one survey: every variable and compound any pass found (first wins)."""
    first = surveys[0]
    variables, seen = [], set()
    compounds, names = [], set()
    for s in surveys:
        for v in s.variables:
            key = _slug(v.column)
            if key not in seen:
                seen.add(key)
                variables.append(v)
        for c in s.compounds:
            key = c.name.strip().lower()
            if key and key not in names:
                names.add(key)
                compounds.append(c)
    return PaperSurvey(field=first.field, row_unit=first.row_unit, set_unit=first.set_unit, variables=variables,
                       compounds=compounds, notes=first.notes)


def _survey_key(item, passes: int, prompt: str, config: RunConfig) -> str:
    """A survey's cache key: the paper (path + size + modified time, or its identifier), the passes, the survey
    prompt and the model -- any change asks again."""
    import hashlib
    p = Path(str(item))
    stamp = f"{p.resolve()}|{p.stat().st_size}|{p.stat().st_mtime_ns}" if p.is_file() else str(item)
    model = config.model_for("pack_survey") if hasattr(config, "model_for") else ""
    return hashlib.sha1(f"{stamp}|{passes}|{model}|{prompt}".encode()).hexdigest()[:20]


def survey_paper(item, config: RunConfig, work_dir: Path, area: str, description: str,
                 cancel_event: Optional[threading.Event] = None, passes: int = 1,
                 cache_dir: Optional[Path] = None) -> SurveyedPaper:
    """One paper's survey (merged over `passes`); with `cache_dir`, a survey made before for the same paper, passes,
    prompt and model is reused at no cost (module drafting surveys many papers, round after round)."""
    from parameter_extractor.api_client import call_structured
    from parameter_extractor.focused_search import _paper_text
    from parameter_extractor.paper_source import resolve_paper, run_name
    from parameter_extractor.run_context import RunContext, total_cost
    out = SurveyedPaper(item=str(item), name=run_name(item))
    run_dir = work_dir / "papers" / out.name
    run_dir.mkdir(parents=True, exist_ok=True)
    ctx = RunContext(config=config, run_dir=run_dir, total_steps=1, cancel_event=cancel_event)
    _handoff_folder(ctx, f"survey_{out.name}")
    try:
        ctx.check_cancelled()
        from parameter_extractor.ingestion.arxiv_source import LookupCache
        source = resolve_paper(item, run_dir, prefer_arxiv=config.prefer_arxiv, ads_token=config.ads_token,
                               cache=LookupCache(config.arxiv_cache_dir) if config.arxiv_cache_dir else None)
        prompt = _prompt("pack_survey", AREA=area, AREA_DESCRIPTION=description)
        cached = Path(cache_dir) / f"{_survey_key(item, passes, prompt, config)}.json" if cache_dir else None
        if cached is not None and cached.is_file():
            out.survey = PaperSurvey.model_validate_json(cached.read_text())
            return out
        text, images = _paper_text(source, run_dir, True, config.rasterize_table_pages, config.table_raster_dpi,
                                   config.include_supplements)
        answers = []
        for n in range(1, max(1, passes) + 1):          # extra passes catch what one cheap pass misses; merged
            ctx.check_cancelled()
            answers.append(call_structured(
                ctx, stage="pack_survey", system_prompt="Survey which variables a research paper reports. Report "
                "only what the paper states.", user_content=f"{prompt}\n\nPAPER TEXT:\n\n{text[:MAX_PAPER_CHARS]}",
                response_model=PaperSurvey, image_paths=images or None, max_tokens=SURVEY_BUDGET,
                audit_name="pack_survey" if n == 1 else f"pack_survey.pass{n}"))
        out.survey = merge_surveys(answers)
        if cached is not None:
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_text(out.survey.model_dump_json(indent=1))
    except (RunCancelledError, AnswersNeededError):
        raise                              # handoff: the request is written; collected by the caller
    except PipelineError as e:
        out.error = str(e)
    except Exception as e:                 # one unreadable paper doesn't stop the rest
        out.error = f"{type(e).__name__}: {e}"
    out.cost_usd = total_cost(ctx.usage) or 0.0
    return out


def _handoff_folder(ctx, name: str) -> None:
    """Developer handoff mode (handoff.py): each request of a draft / suggestions run gets its own folder."""
    if ctx.config.handoff_dir:
        from parameter_extractor import dev_features
        if not dev_features.enabled():
            raise PipelineError("Answering steps in Claude Code (handoff) is a developer-only option.")
        from parameter_extractor.handoff import paper_dir
        ctx.handoff_paper_dir = paper_dir(ctx.config.handoff_dir, name)


# One paper's survey on Claude takes well under a minute a pass. One that hasn't ended this long after it started is
# given up (said so, the others go on): a stalled request ends by itself (api_client.STREAM_SILENCE_SEC), but only
# after its tries. Local servers have their own time limit per request (local_models).
SURVEY_LIMIT_SEC = 300            # a pass


def _survey_all(items, config, work_dir, area, description, cancel_event, passes, workers, report, total,
                cache_dir: Optional[Path] = None):
    """Every paper's survey; in handoff mode every paper's request is written before the run stops. A paper whose
    survey runs past its time limit is reported as not surveyed (its thread is left to end by itself)."""
    import time
    from concurrent.futures import FIRST_COMPLETED, wait
    papers: List[SurveyedPaper] = []
    waiting = None
    limit = None if config.is_local else SURVEY_LIMIT_SEC * max(1, passes)
    started: dict = {}

    def one(item):
        started[str(item)] = time.monotonic()
        return survey_paper(item, config, work_dir, area, description, cancel_event, passes, cache_dir)

    def add(p: SurveyedPaper) -> None:
        papers.append(p)
        report(len(papers), total, f"{p.name}: " + (f"{len(p.survey.variables)} variables" if p.survey
                                                    else f"not surveyed ({p.error})"))

    pool = ThreadPoolExecutor(max_workers=max(1, min(workers, len(items))), thread_name_prefix="survey")
    try:
        pending = {pool.submit(one, item): item for item in items}
        while pending:
            done, _ = wait(list(pending), timeout=1.0, return_when=FIRST_COMPLETED)
            for f in done:
                pending.pop(f)
                try:
                    add(f.result())
                except AnswersNeededError as e:
                    waiting = e if waiting is None else waiting.merge(e)
            if cancel_event is not None and cancel_event.is_set():
                raise RunCancelledError()
            if limit is None:
                continue
            now = time.monotonic()
            for f, item in list(pending.items()):
                since = started.get(str(item))
                if since is not None and now - since > limit:
                    pending.pop(f)
                    from parameter_extractor.paper_source import run_name
                    add(SurveyedPaper(item=str(item), name=run_name(item), error=(
                        f"no answer after {limit // 60} minutes -- the connection or the service may have stalled; "
                        f"try this paper again later")))
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    if waiting is not None:
        raise waiting
    return papers


# Drafting from many papers (a pack drafted from 3-5 papers has no column for a third of what the
# rest of a batch reports -- survey the batch itself, or 10-30 typical papers; a survey pass is ~$0.0035 a paper).
# Up to DIGEST_PAPERS the design request reads every survey as it is; beyond, one line per quantity over all papers
# (how many report it, names, units, examples), so the request stays a size the model reads well.
DIGEST_PAPERS = 8
# what the design does with a variable only one paper reports. Sample papers (up to DIGEST_PAPERS): a one-off that
# won't recur is left out -- the request exactly as before. Many papers (merged): they are the papers the dataset is
# built from, so every one of their variables gets a column; measured 2026-11-30 (REPORT.md: the merged design
# otherwise kept 1 single-paper parameter of 19 on P2 against 15 of 19 from 5 papers, and found less).
SINGLE_PAPER_RULE = "Leave out variables that only one paper has AND that are unlikely to recur in the field."
SINGLE_PAPER_RULE_BATCH = ("These papers are the ones the dataset will be built from: give a parameter to every "
                           "condition, material, composition and result variable they report, ALSO one that only "
                           "one paper reports (`papers`: 1) -- only bibliographic details and remarks that are not "
                           "values of the experiments stay out.")
SURVEY_PASS_USD = 0.0035          # median of 351 survey passes (Claude Haiku 5.5), 2026-11-29
DESIGN_USD = (0.07, 0.35)         # the design request (Claude Sonnet 5.5): 14 drafts, $0.07-0.32


def draft_cost(n_papers: int, passes: int) -> tuple:
    """(low, high) US dollars for drafting from `n_papers` with `passes` survey passes each (Claude models)."""
    surveys = n_papers * max(1, passes) * SURVEY_PASS_USD
    return round(surveys * 0.6 + DESIGN_USD[0], 2), round(surveys * 2.0 + DESIGN_USD[1], 2)


def _survey_digest(papers: List[SurveyedPaper]) -> str:
    """The surveys for the merge request: every survey as compact JSON lines, or -- from more than DIGEST_PAPERS
    papers -- each quantity once over all papers (_merged_digest)."""
    if len(papers) > DIGEST_PAPERS:
        return _merged_digest(papers)
    lines = []
    for i, p in enumerate(papers, 1):
        s = p.survey
        lines.append(f"PAPER {i} ({p.name}): field: {s.field}; one row: {s.row_unit}; rows grouped by: {s.set_unit}"
                     + (f"; notes: {s.notes}" if s.notes else ""))
        if s.compounds:
            lines.append("  compounds: " + "; ".join(c.name + (f" ({c.full_name})" if c.full_name else "") + f" [{c.role}]"
                                                   for c in s.compounds))
        for v in s.variables:
            lines.append("  " + json.dumps({"column": v.column, "name": v.name, "unit": v.unit, "kind": v.kind,
                                            "role": v.role, "level": v.level, "unc": v.uncertainty,
                                            "where": v.where, "example": v.example, "what": v.description},
                                           ensure_ascii=False))
    return "\n".join(lines)


def _merged_digest(papers: List[SurveyedPaper]) -> str:
    """Many surveys as one list: the papers in a line each (field, what a row is), then every variable once -- by its
    column name -- with how many papers report it, the names and units they use, a few examples, and the most
    frequent kind / role / level; then the compounds with their papers. Most reported first."""
    lines = [f"{len(papers)} PAPERS (field; one row; rows grouped by):"]
    for i, p in enumerate(papers, 1):
        s = p.survey
        lines.append(f"  {i}. {p.name}: {s.field}; {s.row_unit}; {s.set_unit}")
    merged: Dict[str, dict] = {}
    for p in papers:
        for v in p.survey.variables:
            m = merged.setdefault(_slug(v.column), {"column": _slug(v.column), "papers": set(), "names": {},
                                                    "units": {}, "kind": {}, "role": {}, "level": {}, "where": {},
                                                    "unc": False, "examples": [], "what": v.description})
            m["papers"].add(p.name)
            for key, value in (("names", v.name), ("units", v.unit), ("kind", v.kind), ("role", v.role),
                               ("level", v.level), ("where", v.where)):
                if value:
                    m[key][value] = m[key].get(value, 0) + 1
            m["unc"] = m["unc"] or v.uncertainty
            if v.example and len(m["examples"]) < 3:
                m["examples"].append(f"{v.example} ({p.name})")
    top = lambda d, n=1: [k for k, _ in sorted(d.items(), key=lambda kv: -kv[1])][:n]
    lines.append("VARIABLES over all papers (most reported first; `papers` = how many report it):")
    for m in sorted(merged.values(), key=lambda m: (-len(m["papers"]), m["column"])):
        lines.append("  " + json.dumps({"column": m["column"], "papers": len(m["papers"]), "names": top(m["names"], 3),
                                        "units": top(m["units"], 3), "kind": (top(m["kind"]) or [""])[0],
                                        "role": (top(m["role"]) or [""])[0], "level": (top(m["level"]) or [""])[0],
                                        "where": (top(m["where"]) or [""])[0], "unc": m["unc"],
                                        "examples": m["examples"], "what": m["what"]}, ensure_ascii=False))
    compounds: Dict[str, dict] = {}
    for p in papers:
        for c in p.survey.compounds:
            e = compounds.setdefault(c.name.strip().lower(), {"name": c.name, "full": c.full_name, "papers": set(),
                                                              "roles": set()})
            e["papers"].add(p.name)
            e["roles"].add(c.role)
            e["full"] = e["full"] or c.full_name
    if compounds:
        lines.append("COMPOUNDS over all papers: " + "; ".join(
            f"{e['name']}" + (f" ({e['full']})" if e["full"] else "") + f" [{'/'.join(sorted(e['roles']))}; "
            f"{len(e['papers'])} paper(s)]"
            for e in sorted(compounds.values(), key=lambda e: (-len(e["papers"]), e["name"].lower()))))
    return "\n".join(lines)


def modules_brief(module_ids: Sequence[str]) -> str:
    """The design request's MODULES section: what each linked module already records (module.json `covers`)."""
    from parameter_extractor import modules as module_store
    mods = module_store.resolve(list(module_ids))
    if not mods:
        return ""
    return ("SHARED MODULES. This research area links these shared modules; each one already records what is "
            "listed. Don't propose stages, parameters, categories or row rules for what they record -- design only "
            "for the rest:\n" + "\n".join(f"- {m.label}: {m.manifest.covers or m.manifest.description}" for m in mods)
            + "\n")


def synthesize(papers: List[SurveyedPaper], config: RunConfig, work_dir: Path, area: str, description: str,
               cancel_event: Optional[threading.Event] = None, modules: Sequence[str] = ()) -> tuple:
    from parameter_extractor.api_client import call_structured
    from parameter_extractor.run_context import RunContext, total_cost
    ctx = RunContext(config=config, run_dir=work_dir, total_steps=1, cancel_event=cancel_event)
    _handoff_folder(ctx, f"design_{_slug(area)}")
    prompt = _prompt("pack_synthesis", AREA=area, AREA_DESCRIPTION=description, N_PAPERS=len(papers),
                     MODULES=modules_brief(modules),
                     SINGLE_PAPER_RULE=SINGLE_PAPER_RULE if len(papers) <= DIGEST_PAPERS else SINGLE_PAPER_RULE_BATCH)
    # (up to DIGEST_PAPERS papers the request is exactly as before; beyond, the surveys come merged)
    header = "SURVEYS:" if len(papers) <= DIGEST_PAPERS else ("SURVEYS, merged over all papers (each variable once, "
                                                              "with how many papers report it):")
    proposal = call_structured(ctx, stage="pack_synthesis", system_prompt="Design a dataset's extraction setup from "
                               "surveys of sample papers.", user_content=f"{prompt}\n\n{header}\n{_survey_digest(papers)}",
                               response_model=PackProposal, max_tokens=SYNTHESIS_BUDGET)
    return proposal, total_cost(ctx.usage) or 0.0


# ---- writing the pack ------------------------------------------------------------------------------------------------

def tidy_parameter(column: str, unit: str, kind: str, description: str = "", system: str = "lab"):
    """(column, unit, kind, integer, note) after the naming conventions (conventions.py); column '' = drop it. The
    conventions are the lab datasets' (initial_temperature_C, duration_hr, ...): an astronomy pack keeps its names."""
    from parameter_extractor.conventions import ASTRONOMY, canonical
    if system == ASTRONOMY:
        return column, unit, kind, False, ""
    conv = canonical(column, unit, kind, description)
    if conv is None:
        return column, unit, kind, False, ""
    return conv.column, conv.unit if conv.column else "", conv.kind or kind, conv.integer, \
        f"{column} -> {conv.column or '(dropped)'}: {conv.reason}"


MAX_ALWAYS_STAGES = 2

# what each module records, read from a proposed column's words (a safety net under the design prompt's MODULES
# section: a proposal that still asks for those again would cost a second request for the same values)
_SUBSTANCE = {"product", "products", "starting", "reactant", "reactants", "substrate", "salt", "salts", "additive",
              "additives", "reagent", "reagents", "species", "compound", "compounds", "solute", "monomer", "monomers"}
_AMOUNT = {"name", "names", "material", "concentration", "conc", "yield", "amount", "recovered", "identity"}
_ANALYSIS = {"detector", "detection", "instrument", "wavelength", "eluent", "mobile", "chromatography", "hplc", "nmr",
             "maldi", "spectrometry", "spectrometer", "column_type", "retention", "ionization", "settings"}


def covered_by_module(column: str, kind: str, module_ids: Sequence[str], module_columns: Sequence[str]) -> str:
    """The linked module that already records this proposed column ('' = none)."""
    from parameter_extractor import modules as module_store
    linked = {m.id: m.label for m in module_store.resolve(list(module_ids))}
    words = set(column.lower().split("_"))
    if column in module_columns:
        owner = next((m.label for m in module_store.resolve(list(module_ids))
                      if column in _module_own_columns(m)), "")
        return owner or "a linked module"
    if "kinetics" in linked and ({"rate", "constant"} <= words or {"half", "life"} <= words
                                 or {"activation", "energy"} <= words or "kinetic" in words):
        return linked["kinetics"]
    if "wet_dry" in linked and (column.startswith(("cycle_", "wet_phase", "dry_phase")) or "cycles" in words):
        return linked["wet_dry"]
    if "peptides_oligomers" in linked and (column.startswith("total_") and "yield" in words
                                       or column.startswith("max_") and ("length" in words or "oligomer" in words)):
        return linked["peptides_oligomers"]
    if "analysis" in linked and column != "analysis_method" and (column.startswith("analysis_") or words & _ANALYSIS):
        return linked["analysis"]
    if "solution_chemistry" in linked and words & _SUBSTANCE and (words & _AMOUNT or kind == "text"):
        return linked["solution_chemistry"]
    return ""


def _module_own_columns(mod) -> List[str]:
    from parameter_extractor.stages.optional import _specs_in
    cols = [p.column for s in (_specs_in(mod.stages_dir).values() if mod.stages_dir.is_dir() else []) for p in s.parameters]
    return cols + [e["column"] for e in mod.manifest.standard_columns] + [p["column"] for p in mod.manifest.pack_parameters]


def _disciplined_stages(stages: List[ProposedStage], notes: List[str]) -> List[ProposedStage]:
    """A stage costs a request on every paper it runs for: a stage with fewer than three
    parameters joins the stage closest to it, and at most two stages (the ones with the most parameters) run on every
    paper -- the others get trigger words (the model's, else derived from their parameters)."""
    stages = [s.model_copy(deep=True) for s in stages]
    if len(stages) > 1:
        for st in sorted([s for s in stages if len(s.parameters) < MIN_NEW_STAGE_PARAMETERS],
                         key=lambda s: len(s.parameters)):
            others = [o for o in stages if o is not st]
            if not others or st not in stages:
                continue
            want = set(_words(" ".join([st.label, st.description] + [p.column + " " + p.description
                                                                     for p in st.parameters])))
            target = max(others, key=lambda o: len(want & set(_words(" ".join(
                [o.label, o.description] + [p.column + " " + p.description for p in o.parameters])))))
            target.parameters.extend(st.parameters)
            stages.remove(st)
            notes.append(f"stage {st.name} ({len(st.parameters)} parameter(s)) merged into stage {target.name}")
    always = sorted([s for s in stages if not any(k.strip() for k in s.keywords)], key=lambda s: -len(s.parameters))
    for st in always[MAX_ALWAYS_STAGES:]:
        st.keywords = _derived_keywords(st, st.parameters)
        notes.append(f"stage {st.name} runs only for papers mentioning {', '.join(st.keywords)} (edit in the Steps "
                     f"tab)")
    return stages


def structure_from_surveys(params: Sequence[tuple], papers) -> tuple:
    """(category levels, category fills, columns never filled) for a drafted pack (branch levels-and-facets): from what
    the surveys say of each variable -- where its values differ (between rows, between groups, one for the paper) and
    its role. `params`: [(column, category id, survey column)]. A category whose variables are mostly one value per
    paper sits at the paper, mostly per group (or paper) at the set, else at the rows; a paper- or set-level category
    that isn't mostly results is filled in where only some rows give a value (from its set, or across the paper), its
    columns that vary row by row or are results never."""
    from collections import Counter, defaultdict
    by: Dict[str, list] = {}
    for p in papers:
        for v in (p.survey.variables if getattr(p, "survey", None) else []):
            by.setdefault(_slug(v.column), []).append((v.level, v.role))
    per_cat: Dict[str, list] = defaultdict(list)
    for column, cat, key in params:
        votes = by.get(key, [])
        if votes:
            per_cat[cat].append((Counter(lv for lv, _ in votes).most_common(1)[0][0],
                                 Counter(r for _, r in votes).most_common(1)[0][0], column))
    levels, fills, never = {}, {}, []
    for cat, items in per_cat.items():
        n = len(items)
        paper = sum(1 for lv, _, _ in items if lv == "paper")
        grouped = sum(1 for lv, _, _ in items if lv == "set") + paper
        results = sum(1 for _, r, _ in items if r == "result")
        level = "paper" if paper / n >= 0.6 else "set" if grouped / n >= 0.5 else ""
        if level:
            levels[cat] = level
            if results / n < 0.5:
                fills[cat] = level
                never += [col for lv, r, col in items if lv == "row" or r == "result"]
    return levels, fills, never


LAB_MODULE = "lab_experiment"
TIME_MODULE = "sample_time"
BASE_SHARE = 0.4         # the share of a design's numeric parameters a built-in pack must record to be drafted on


def built_in_base(proposal: PackProposal, system: str) -> tuple:
    """(the built-in pack to draft on, {proposed column: the pack's column for it}) -- (None, {}) when none fits. An
    astronomy design whose parameters are mostly the Exoplanet Archive's quantities (conventions.archive_column; at
    least 6, and BASE_SHARE of its numeric ones) is drafted on the exoplanet pack: its steps, fit models, archive check
    and fill, and Earth / Jupiter masses come with it (the accuracy test's drafted exoplanet pack had none of them)."""
    from parameter_extractor.conventions import ASTRONOMY, archive_column
    if system != ASTRONOMY or "exoplanets" not in packs.available():
        return None, {}
    base = packs.available()["exoplanets"]
    own = set(_stage_columns(base))
    covered, numeric = {}, 0
    for st in proposal.stages:
        for p in st.parameters:
            column = column_for(p.column, p.unit, p.kind, system)[0]
            numeric += p.kind != "text"
            archive = archive_column(column)
            if archive and archive in own:
                covered[column] = archive
    if len(covered) >= 6 and len(covered) >= BASE_SHARE * max(numeric, 1):
        return base, covered
    return None, {}


def _stage_columns(pack) -> List[str]:
    """Every column a pack's steps record (its parameters' columns)."""
    cols = []
    for path in sorted((pack.folder / "stages").glob("*.json")):
        try:
            cols += [p["column"] for p in json.loads(path.read_text()).get("parameters", [])]
        except (ValueError, OSError):
            pass
    return cols


def write_pack(proposal: PackProposal, pack_id: str, label: str, description: str = "",
               base: Optional[Path] = None, tidy: bool = True, modules: Sequence[str] = (),
               surveys: Sequence = (), lab_module: bool = True, on_built_in: bool = True) -> tuple:
    """A new pack from the proposal (packs.create_pack from the template, examples replaced), linking `modules`;
    proposed parameters / steps / categories a linked module already covers are left out. (pack, dropped duplicate
    columns, {column: proposed parameter}); by_column["__tidied__"] / ["__left_to_modules__"] carry the notes."""
    from parameter_extractor import modules as module_store
    from parameter_extractor.pack_editing import PackDraft, items_to_rules
    # the field's units: astronomy keeps its own (conventions.unit_system), from the design's and the surveys' units
    from parameter_extractor.conventions import ASTRONOMY, unit_system
    system = unit_system([pp.unit for st in proposal.stages for pp in st.parameters if pp.kind != "text"]
                         + [v.unit for sp in surveys if getattr(sp, "survey", None) for v in sp.survey.variables
                            if v.kind != "text"])
    # a design that is mostly what a built-in pack records is drafted ON that pack: its steps, prompts and
    # calculations kept, the design's other parameters added (exoplanets)
    on, covered = built_in_base(proposal, system) if on_built_in else (None, {})
    pack = packs.create_pack(pack_id, label, description or proposal.description, base=base, source=on,
                             units={"set": proposal.set_word, "sample": proposal.sample_word})
    draft = PackDraft.load(pack.folder)
    if on is None:
        for file in list(draft.stages):                   # the template's example stage
            draft.remove_stage(file)
    m = draft.manifest
    if on is None:
        m["formulas"] = []
    left: List[str] = []
    if system == ASTRONOMY:
        m["unit_system"] = system
    elif lab_module:  # every lab pack gets the general experiment conditions and their rules (accuracy test, 2026-11-21:
        # drafted packs had none of them, so the sealed-vessel start, the sampled / starting pairs and the paper-wide
        # fills never switched on either)
        modules = [LAB_MODULE, *[x for x in modules if x != LAB_MODULE]]
    if system != ASTRONOMY:     # a lab sample's time (duration_hr, in hours) comes from the Sample time module (0.6.8)
        modules = [TIME_MODULE, *[x for x in modules if x != TIME_MODULE]]
    if modules:
        m["modules"] = list(dict.fromkeys(modules))
    elif system == ASTRONOMY:   # an astronomy row (a planet) has no time: not the template's Sample time module
        m["modules"] = [x for x in m.get("modules", []) if x != TIME_MODULE]
    mods = module_store.resolve(list(modules))
    module_cols = draft.module_columns() if mods else []
    module_steps = {p.stem: x.label for x in mods for p in x.stage_files()}
    module_steps.update({json.loads(p.read_text()).get("name", p.stem): x.label for x in mods for p in x.stage_files()})
    module_cats = {c["id"]: x.label for x in mods for c in x.manifest.variable_categories}
    module_cats.update({c["label"].lower(): x.label for x in mods for c in x.manifest.variable_categories})
    categories, renamed = [], {}
    for i, c in enumerate(proposal.categories):
        cid = _slug(c.id)
        if cid in module_cats or c.label.strip().lower() in module_cats:
            left.append(f"category '{c.label}' -- the {module_cats.get(cid) or module_cats[c.label.strip().lower()]} "
                        f"module brings its own")
            continue
        if cid in RESERVED_CATEGORIES:
            renamed[c.id] = cid = f"{cid}_area"
        renamed.setdefault(c.id, cid)
        categories.append({"id": cid, "table_order": 30 + 10 * i, "label": c.label, "value_type": c.value_type,
                           "model_assigns": True, "description": c.description})
    kept_categories = [c for c in (m.get("variable_categories") or []) if on is not None]
    m["variable_categories"] = kept_categories + [c for c in categories
                                                  if c["id"] not in {k.get("id") for k in kept_categories}]
    category_columns: Dict[str, Dict[str, List[str]]] = (json.loads(json.dumps(m.get("category_columns") or {}))
                                                          if on is not None else {"methodology": {"columns": ["set_type"]}})
    first = categories[0]["id"] if categories else "methodology"
    # a sample's time in hours (lab experiments only) is the Sample time module's column: not one of the pack's own,
    # and a proposed parameter of that name is left to the module
    row_time = [] if system == ASTRONOMY else ["duration_hr"]
    category_columns.setdefault(first, {"columns": []})["columns"].extend(row_time)    # placed with the conditions
    columns = list(draft.columns) if on is not None else ["set_type"]
    seen, dropped, by_column, tidied = set(columns), [], {}, []
    proposed, placed = [], []
    for st in proposal.stages:                  # what the linked modules record is theirs (before merging stages)
        st = st.model_copy(deep=True)
        kept = []
        for p in st.parameters:
            column, unit = column_for(p.column, p.unit, p.kind, system)
            if tidy:
                tidied_column = tidy_parameter(column, unit, p.kind, p.description, system)[0]
                column = tidied_column or column
            owner = covered_by_module(column, p.kind, modules, module_cols) if mods else ""
            if not owner and on is not None and covered.get(column):
                owner = f"built-in {on.label} pack's {covered[column]}"
            if owner:
                left.append(f"`{column}` (step {st.name}) -- recorded by the {owner} module")
            else:
                kept.append(p)
        if not kept and st.parameters:
            left.append(f"step '{st.label}' -- everything it asked for is recorded by the linked modules")
            continue
        st.parameters = kept
        if _slug(st.name) in module_steps:              # a step of the same name would replace the module's
            st.name = f"{_slug(st.name)}_{_slug(pack_id)}"
        proposed.append(st)
    stages = _disciplined_stages(proposed, tidied)
    for st in stages:
        name = _slug(st.name)
        try:
            file = draft.new_stage(name, st.label)
        except ValueError:
            file = draft.new_stage(f"{name}_{len(draft.stages) + 1}", st.label)
        spec = draft.stages[file]
        spec.update(description=st.description, per=st.per,
                    trigger={"keywords": [k for k in st.keywords if k.strip()]} if any(k.strip() for k in st.keywords)
                    else {"always": True},
                    rules=[r for r in st.rules if r.strip()], open_ended=True,
                    open_ended_hint=st.other_hint or "other values of the experiments that have no column. Not the "
                                                     "values of the parameters above.")
        params = []
        for p in st.parameters:
            column, unit = column_for(p.column, p.unit, p.kind, system)
            kind, integer = p.kind, p.kind == "integer"
            if tidy:
                column, unit, kind, tidied_integer, note = tidy_parameter(column, unit, p.kind, p.description,
                                                                          system)
                integer = integer or tidied_integer
                if note:
                    tidied.append(note)
                if not column:
                    continue
            if column in seen or column in ("set_type", *row_time):
                dropped.append(f"{column} (stage {name})")
                continue
            seen.add(column)
            entry = {"column": column, "description": p.description}
            if unit:
                entry["unit"] = unit
            if kind == "text":
                entry["kind"] = "text"
            if integer:
                entry["integer"] = True
            if p.choices and kind == "text":
                entry["choices"] = [c for c in p.choices if c.strip()]
            if p.uncertainties and kind != "text":
                entry["uncertainties"] = True
            params.append(entry)
            columns.append(column)
            by_column[column] = p
            cat = renamed.get(p.category, _slug(p.category))
            if cat not in {c["id"] for c in categories}:
                cat = first
            category_columns.setdefault(cat, {"columns": []})["columns"].append(column)
            placed.append((column, cat, _slug(p.column)))
        spec["parameters"] = params
    m["category_columns"] = category_columns
    if surveys:                     # each category's level and fill setting, from what the surveys say (Structure tab)
        levels, fills, never = structure_from_surveys(placed, surveys)
        for c in categories:
            if c["id"] in levels:
                c["level"] = levels[c["id"]]
            if c["id"] in fills:
                c["fill"] = fills[c["id"]]
        if never:
            m["fill_columns"] = {**(m.get("fill_columns") or {}), **{col: "none" for col in never}}
    draft.columns = columns
    draft.species = []
    draft.rules["structure_planner"] = items_to_rules([r for r in proposal.row_rules if r.strip()])
    fill_in_settings(draft, modules or [])
    draft.save()
    by_column["__tidied__"] = tidied                 # read by draft_pack for the report
    by_column["__left_to_modules__"] = left
    return packs.Pack(pack.folder), dropped, by_column


def add_modules(folder: Path, papers: List[SurveyedPaper]) -> tuple:
    """The shared modules the sample papers call for (pack_modules.evidence_for: analytical techniques -> analysis;
    rate constants / half-lives -> kinetics; wet-dry cycles -> wet_dry; peptides / oligomers -> peptides_oligomers, which
    brings the chemistry step), added to the drafted pack. ({module: lines}, {module: {paper: why}})."""
    from parameter_extractor import pack_modules
    evidence = pack_modules.evidence_for(papers)
    if not evidence:
        return {}, {}
    return pack_modules.add_modules(Path(folder), list(evidence)), evidence


def _write_surveys(folder: Path, papers: List[SurveyedPaper]) -> bool:
    """drafted_surveys.json in the pack folder: the survey examples compound_setup reads."""
    (Path(folder) / "drafted_surveys.json").write_text(json.dumps(
        [{"paper": p.name, "item": p.item, "error": p.error, "survey": p.survey.model_dump() if p.survey else None}
         for p in papers], indent=2, ensure_ascii=False))
    return True


def _examples(papers: List[SurveyedPaper]) -> Dict[str, List[tuple]]:
    """survey column base -> [(paper, example)] (matched to the proposal's columns by base name)."""
    out: Dict[str, List[tuple]] = {}
    for p in papers:
        for v in (p.survey.variables if p.survey else []):
            out.setdefault(_slug(v.column), []).append((p.name, v.example))
    return out


def write_report(result: DraftResult, by_column: Dict[str, ProposedParameter], area: str) -> str:
    examples = _examples(result.papers)
    lines = [f"# {area}: drafted from sample papers", "",
             f"Drafted {datetime.now():%Y-%m-%d %H:%M} from {sum(1 for p in result.papers if p.survey)} paper(s); "
             f"cost ${result.cost_usd:.3f}. Everything below is a starting point to edit (Data Packs > Edit "
             f"data pack).", "", "## Papers", ""]
    for p in result.papers:
        lines.append(f"- {p.name}: " + (f"{len(p.survey.variables)} variables; one row = {p.survey.row_unit}"
                                         if p.survey else f"not surveyed ({p.error})"))
    from parameter_extractor.pack_editing import PackDraft
    draft = PackDraft.load(result.pack.folder)
    lines += ["", "## The data pack's own steps (one model request per paper each runs for)", ""]
    for spec in draft.stages.values():
        trig = spec.get("trigger") or {}
        lines.append(f"### {spec.get('label', spec.get('name'))}" + (
            f" (runs for papers mentioning: {', '.join(trig.get('keywords', []))})" if trig.get("keywords")
            else " (every paper)"))
        for entry in spec.get("parameters", []):
            column, p = entry["column"], by_column.get(entry["column"])
            seen = examples.get(_slug(p.column), []) if p else []
            ex = "; ".join(f"{e} ({name})" for name, e in seen[:3])
            lines.append(f"- `{column}`" + (f" [{entry['unit']}]" if entry.get("unit") else "")
                         + f" -- {entry.get('description', '')}"
                         + (f" (in {p.papers} paper(s)" + (f"; e.g. {ex}" if ex else "") + ")" if p else ""))
        lines.append("")
    if result.tidied:
        lines += ["## Names changed to the app's conventions", ""] + [f"- {t}" for t in result.tidied] + [""]
    if result.modules:
        lines += ["## Shared modules linked (chosen from the surveys before the design, which left their parts to "
                  "them)", ""]
        for module, done in result.modules.items():
            why = "; ".join(f"{p}: {', '.join(t)}" for p, t in result.module_evidence.get(module, {}).items())
            lines += [f"### {module}" + (f" (the papers show: {why})" if why else "")] + [f"- {d}" for d in done] + [""]
    if result.left_to_modules:
        lines += ["## Left to the modules (proposed, but a linked module records it)", ""] \
            + [f"- {d}" for d in result.left_to_modules] + [""]
    if result.compound_lines:
        lines += ["## Compound vocabulary (for the chemistry step)", ""] + [f"- {d}" for d in result.compound_lines] + [""]
    compounds = {}
    for p in result.papers:
        for c in (p.survey.compounds if p.survey else []):
            compounds.setdefault(c.name, (c.full_name, []))[1].append(p.name)
    if compounds:
        lines += ["## Compounds the papers name" + ("" if result.compound_lines else
                                                     " (Data Packs > Edit > Find compounds… sets them up)"), ""] + [
            f"- {n}" + (f" ({full})" if full else "") + f" -- {', '.join(names)}"
            for n, (full, names) in sorted(compounds.items(), key=lambda kv: kv[0].lower())] + [""]
    if result.dropped:
        lines += ["## Left out (a column already used by an earlier stage)", ""] + [f"- {d}" for d in result.dropped] \
            + [""]
    if result.proposal.notes:
        lines += ["## Notes", "", result.proposal.notes, ""]
    return "\n".join(lines)


# The fill-in settings a drafted pack gets for the app's standard columns (the pack drafting study
# found drafted packs got only the template's empty ones -- duration filled on ~25% fewer rows than the curated pack).
# Derived from the columns the draft and its modules have, so a pack gets exactly the settings its columns support.
LABEL_KINDS = {"temperature": "initial_temperature_C", "time": "duration_hr", "pressure": "initial_pressure_bar",
               "pH": "initial_pH"}
COLUMN_PAIRS = [("sampled_temperature_C", "initial_temperature_C"), ("sampled_pressure_bar", "initial_pressure_bar"),
                ("residence_time_hr", "duration_hr")]


def fill_in_settings(draft, module_ids: Sequence[str] = ()) -> dict:
    """Set the draft's label_columns (a row label's '150 C, 20 min' read into the standard condition columns),
    column_pairs (related columns filled from each other when every row giving both agrees) and the general
    post-processing calculations its columns support -- 'ambient' conditions, the sealed-vessel start pressure, the
    no-results check. Settings already in the draft are kept. Returns what was added (for tests and the report)."""
    m = draft.manifest
    columns = set(draft.all_columns())
    added = {}
    labels = {kind: col for kind, col in LABEL_KINDS.items() if col in columns}
    if labels and not m.get("label_columns"):
        m["label_columns"] = added["label_columns"] = labels
    pairs = [list(p) for p in COLUMN_PAIRS if set(p) <= columns]
    if pairs and not m.get("column_pairs"):
        m["column_pairs"] = added["column_pairs"] = pairs
    wanted = []
    if columns & {"initial_temperature_C", "sampled_temperature_C", "initial_pressure_bar"}:
        wanted.append("ambient_conditions")
    if {"experiment_type", "vessel_sealed", "initial_pressure_bar"} <= columns:
        wanted.append("atmospheric_start")
    if "solution_chemistry" in module_ids or "chemistry" in (m.get("builtin_stages") or []):
        wanted.append("results_check")             # its result columns are the chemistry step's sampled_ ones
    post = list(m.get("postprocess") or [])
    new = [c for c in wanted if c not in post]
    if new:
        m["postprocess"] = post + new
        added["postprocess"] = new
    return added


def check_new_id(pack_id: str, label: str) -> None:
    """The checks packs.create_pack makes, without creating anything (ValueError)."""
    if not packs.PACK_ID.fullmatch(pack_id or ""):
        raise ValueError(f"'{pack_id}' isn't a usable id: lower-case letters, digits and '_', starting with a letter "
                         f"(2-41 characters).")
    if pack_id in packs.available(include_template=True) or (packs.user_packs_dir() / pack_id).exists():
        raise ValueError(f"A data pack with the id '{pack_id}' already exists.")
    if not (label or "").strip():
        raise ValueError("Give the data pack a name.")


# ---- suggestions for an existing research area -------------------------------------------------------------------

class SuggestedParameter(ProposedParameter):
    stage: str = Field(description="An existing stage's name, or a name from new_stages.")
    reason: str = Field(description="Why it's needed, a few words.")


class SuggestedStage(BaseModel):
    name: str
    label: str
    description: str
    per: Literal["sample", "set"]
    keywords: List[str] = Field(description="REQUIRED, 3-8 words or short phrases found in the papers that need this "
                                            "stage; it runs only for papers containing one of them.")


class SuggestedRule(BaseModel):
    target: str = Field(description="'rows' (planning the rows) or a stage name.")
    rule: str
    reason: str


class SuggestedCompound(BaseModel):
    name: str = Field(description="The compound's usual short name or abbreviation as the papers write it.")
    role: Literal["initial", "sampled"] = Field(description="initial: a starting substance; sampled: a product.")
    papers: int
    reason: str


class PackAdditions(BaseModel):
    parameters: List[SuggestedParameter]
    new_stages: List[SuggestedStage]
    categories: List[ProposedCategory]
    rules: List[SuggestedRule]
    compounds: List[SuggestedCompound]
    notes: str


@dataclass
class Suggestion:
    """One addition, as the review lists it (`include` = ticked)."""
    kind: str                  # parameter / stage / category / rule / compound
    title: str
    detail: str
    reason: str = ""
    papers: int = 0
    payload: object = None
    include: bool = True


@dataclass
class AdditionsResult:
    suggestions: List[Suggestion]
    papers: List[SurveyedPaper]
    work_dir: Path
    cost_usd: float = 0.0
    left_out: List[str] = field(default_factory=list)       # suggested but already covered
    notes: str = ""


def _pack_summary(draft) -> tuple:
    """(summary text, uses chemistry) of an existing pack for the additions request."""
    m = draft.manifest
    lines = ["CATEGORIES (the app also has metadata, methodology and other):"]
    for c in m.get("variable_categories", []):
        lines.append(f"- {c.get('id')}: {c.get('label')} -- {c.get('description', '')}")
    lines.append("STAGES:")
    for spec in draft.stages.values():
        lines.append(f"- stage `{spec.get('name')}` ({spec.get('label')}): {spec.get('description', '')}")
        for p in spec.get("parameters", []):
            lines.append(f"    - {p['column']}" + (f" [{p['unit']}]" if p.get("unit") else "")
                         + f": {p.get('description', '')[:110]}")
    from parameter_extractor.pack_editing import BUILTIN_STAGES
    steps = [f"{n} ({BUILTIN_STAGES.get(n, '')})" for n in draft.effective_steps()]        # incl. linked modules'
    if draft.linked_modules():
        lines.append("SHARED MODULES LINKED (their steps, stages and columns are already covered): "
                     + "; ".join(f"{x.label} ({x.manifest.description})" for x in draft.linked_modules()))
    if steps:
        lines.append("BUILT-IN STEPS (they fill their own columns -- suggest nothing they already record): "
                     + "; ".join(steps))
    others = [c for c in draft.columns + draft.module_columns() if c not in draft.stage_columns()]
    lines.append("OTHER COLUMNS (filled by built-in steps): " + ", ".join(others[:250]))
    rules_file = draft.folder / "prompts" / "structure_planner.md"
    if draft.rules.get("structure_planner"):
        lines.append("ROW RULES:\n" + draft.rules["structure_planner"].strip())
    elif rules_file.is_file():
        lines.append("ROW PLANNING PROMPT (excerpt):\n" + rules_file.read_text()[:3500])
    chemistry = "chemistry" in draft.effective_steps()
    if chemistry:
        lines.append("COMPOUND VOCABULARY (the chemistry step records dissolved compounds per compound): "
                     + ", ".join(draft.species[:300]))
    return "\n".join(lines), chemistry


MIN_NEW_STAGE_PARAMETERS = 3
_STOP = set("""the and for with from that this into each per value values number amount concentration ratio measured
total initial final sample samples paper papers experiment experiments stage parameter parameters data result results
used given other their than when which also only about""".split())


def _words(text: str) -> List[str]:
    return [w for w in re.findall(r"[a-z][a-z\-]{3,}", (text or "").lower()) if w not in _STOP]


def _derived_keywords(stage, params) -> List[str]:
    """Trigger words for a suggested stage that came without any: the most frequent content words of its name, label,
    description and parameters' names -- the user can edit them in the Stages tab."""
    counts: Dict[str, int] = {}
    for text in [stage.name.replace("_", " "), stage.label, stage.description] + \
            [p.column.replace("_", " ") + " " + p.description for p in params]:
        for w in _words(text):
            counts[w] = counts.get(w, 0) + 1
    return [w for w, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:6]] or [_slug(stage.name)]


def _closest_stage(draft, params, stage) -> str:
    """The existing stage whose parameters share the most words with the given ones (else the first)."""
    want = set(_words(" ".join([stage.label, stage.description] + [p.column.replace("_", " ") + " " + p.description
                                                                    for p in params])))
    best, score = None, -1
    for spec in draft.stages.values():
        have = set(_words(" ".join([spec.get("label", ""), spec.get("description", "")] +
                                   [q["column"].replace("_", " ") + " " + q.get("description", "")
                                    for q in spec.get("parameters", [])])))
        if len(want & have) > score:
            best, score = spec.get("name"), len(want & have)
    return best or "additions"


def _already(draft, column: str, remembered=()) -> bool:
    """A column the pack has, or one the user accepted for this area in reviews (Remembered from your reviews)."""
    return column in set(draft.all_columns()) or column in remembered


def suggest_additions(folder: Path, items: Sequence, config: RunConfig,
                      on_progress: Optional[Callable[[int, int, str], None]] = None,
                      cancel_event: Optional[threading.Event] = None, workers: int = 4, passes: int = 1,
                      tidy: bool = True) -> AdditionsResult:
    """Survey new sample papers and ask what an existing data pack lacks; nothing is changed (see
    apply_additions)."""
    from parameter_extractor.api_client import call_structured
    from parameter_extractor.errors import ApiKeyMissingError
    from parameter_extractor.names import match_species
    from parameter_extractor.pack_editing import PackDraft
    from parameter_extractor.run_context import RunContext, total_cost
    if config.needs_api_key and not config.api_key:
        raise ApiKeyMissingError()
    draft = PackDraft.load(folder)
    items = list(dict.fromkeys(items))
    if not items:
        raise PipelineError("Add at least one sample paper.")
    config = _config(config)
    report = on_progress or (lambda *a: None)
    pack_id = draft.manifest.get("id", "pack")
    work_dir = Path(config.output_dir) / f"pack_additions_{pack_id}_{datetime.now():%Y%m%d-%H%M%S}"
    work_dir.mkdir(parents=True, exist_ok=True)
    area, description = draft.manifest.get("label", pack_id), draft.manifest.get("description", "")
    total = len(items) + 1
    report(0, total, f"Surveying {len(items)} paper(s) for their variables")
    papers = _survey_all(items, config, work_dir, area, description, cancel_event, passes, workers, report, total)
    good = [p for p in papers if p.survey and p.survey.variables]
    if not good:
        raise PipelineError("None of the papers could be surveyed: " + "; ".join(f"{p.name}: {p.error or 'no variables'}"
                                                                              for p in papers))
    if cancel_event is not None and cancel_event.is_set():
        raise RunCancelledError()
    report(len(items), total, "Comparing the papers with the data pack")
    summary, chemistry = _pack_summary(draft)
    prompt = _prompt("pack_additions", AREA=area, AREA_DESCRIPTION=description, N_PAPERS=len(good),
                     COMPOUND_NOTE=" and its compound vocabulary" if chemistry else "",
                     COMPOUND_INSTRUCTION=("dissolved compounds the papers use or form that the compound vocabulary "
                                           "lacks (the chemistry step records them; don't also add parameters for "
                                           "them); else []." if chemistry else "[] (this data pack has no "
                                                                               "chemistry step)."))
    ctx = RunContext(config=config, run_dir=work_dir, total_steps=1, cancel_event=cancel_event)
    _handoff_folder(ctx, f"additions_{pack_id}")
    answer = call_structured(ctx, stage="pack_additions", system_prompt="Suggest additions to a dataset's extraction "
                             "setup from surveys of new sample papers.",
                             user_content=f"{prompt}\n\nTHE DATA PACK NOW:\n{summary}\n\nSURVEYS:\n"
                                          f"{_survey_digest(good)}",
                             response_model=PackAdditions, max_tokens=SYNTHESIS_BUDGET)
    cost = round(sum(p.cost_usd for p in papers) + (total_cost(ctx.usage) or 0.0), 4)
    # local checks: what's already there is left out -- the pack's columns and the user's accepted ones
    out, left_out = [], []
    remembered = set()
    if config.registry_path:
        try:
            from parameter_extractor.registry import VariableRegistry
            remembered = set(VariableRegistry(config.registry_path, pack=packs.Pack(Path(folder))).added_columns)
        except Exception:
            remembered = set()
    stage_names = {s.get("name") for s in draft.stages.values()}
    new_stage_names = {_slug(s.name) for s in answer.new_stages}
    existing_categories = {c.get("id") for c in draft.manifest.get("variable_categories", [])} | RESERVED_CATEGORIES
    for c in answer.categories:
        if _slug(c.id) in existing_categories:
            continue
        out.append(Suggestion("category", c.label, f"id {_slug(c.id)}: {c.description}", payload=c))
    seen = set()
    param_suggestions = []
    system = draft.manifest.get("unit_system") or "lab"          # the pack's field (conventions.unit_system)
    for p in answer.parameters:
        column, unit = column_for(p.column, p.unit, p.kind, system)
        if tidy:
            new, unit, kind, integer, note = tidy_parameter(column, unit, p.kind, p.description, system)
            if not new:
                left_out.append(f"{column} ({note.split(': ', 1)[-1]})")
                continue
            if new != column:
                p = p.model_copy(update={"column": new, "kind": "integer" if integer else kind, "unit": unit})
                column = new
        if _already(draft, column, remembered) or column in seen:
            left_out.append(f"{column} (already a column)")
            continue
        seen.add(column)
        stage = _slug(p.stage)
        where = stage if stage in stage_names or stage in new_stage_names else next(iter(stage_names), stage)
        param_suggestions.append((where, column, unit, p))
    # a new stage costs a request on every paper it runs for: only with enough parameters of its own (else they join
    # the closest existing stage) and always with trigger words (never run on every paper by default)
    counts = {}
    for where, *_ in param_suggestions:
        counts[where] = counts.get(where, 0) + 1
    moved = {}
    for st in answer.new_stages:
        name = _slug(st.name)
        if name in stage_names:
            continue
        if counts.get(name, 0) < MIN_NEW_STAGE_PARAMETERS:
            target = _closest_stage(draft, [p for w, _, _, p in param_suggestions if w == name], st)
            moved[name] = target
            left_out.append(f"stage {name} ({counts.get(name, 0)} parameter(s): added to stage {target} instead)")
            continue
        keywords = [k for k in st.keywords if k.strip()] or _derived_keywords(
            st, [p for w, _, _, p in param_suggestions if w == name])
        st = st.model_copy(update={"keywords": keywords})
        out.append(Suggestion("stage", st.label, f"`{name}`: {st.description} (runs only for papers mentioning "
                              f"{', '.join(keywords)} -- editable in the Steps tab)", payload=st))
    for where, column, unit, p in param_suggestions:
        note = ""
        if where in moved:
            note, where = f" (suggested for a new stage `{where}`, too small for its own)", moved[where]
        out.append(Suggestion("parameter", column, f"{p.description}" + (f" [{unit}]" if unit else "")
                              + f" -- stage `{where}`{note}, category {p.category}", reason=p.reason, papers=p.papers,
                              payload=(where, p)))
    for r in answer.rules:
        target = "rows" if r.target.strip().lower() in ("rows", "row", "row planning") else _slug(r.target)
        out.append(Suggestion("rule", r.rule, "planning the rows" if target == "rows" else f"stage `{target}`",
                              reason=r.reason, payload=(target, r.rule)))
    from parameter_extractor.compound_setup import is_compound_name
    norm = lambda n: " ".join(n.replace("′", "'").replace("’", "'").split()).lower()   # 2′,3′-cGMP = 2',3'-cGMP
    known = {norm(s) for s in draft.species}
    # the same name filter as Find compounds (a drafted pack had 'ab', 'b', 'A', 'DNA', 'DNase I', 'SYBR Green I')
    answer.compounds = [c for c in answer.compounds if is_compound_name(c.name)]
    model_names = {norm(c.name) for c in answer.compounds}
    if chemistry:                     # every compound the surveys name, not only those the model picked out
        role = {"product": "sampled"}
        for p in good:
            for sc in p.survey.compounds:
                for part in (re.split(r"\s*/\s*", sc.name) if "/" in sc.name else [sc.name]):
                    if sc.role == "other" or not is_compound_name(part) or norm(part) in model_names:
                        continue
                    model_names.add(norm(part))
                    answer.compounds.append(SuggestedCompound(
                        name=part, role=role.get(sc.role, "initial"), papers=1,
                        reason=f"named in {p.name}" + (f" ({sc.full_name})" if sc.full_name and part == sc.name
                                                       else "")))
    full_names = {sc.name.lower(): sc.full_name for p in good for sc in p.survey.compounds if sc.full_name}
    for c in answer.compounds if chemistry else []:
        matched = match_species(c.name, vocab=tuple(draft.species) or ("",))
        if norm(c.name) in known or (matched and norm(matched[0]) in known):
            left_out.append(f"{c.name} (already a compound)")
            continue
        full = full_names.get(c.name.lower(), "")
        out.append(Suggestion("compound", c.name, f"{'starting compound' if c.role == 'initial' else 'product'}"
                              + (f" -- {full}" if full else ""), reason=c.reason, papers=c.papers,
                              payload=(c, full)))
    result = AdditionsResult(suggestions=out, papers=papers, work_dir=work_dir, cost_usd=cost, left_out=left_out,
                             notes=answer.notes)
    (work_dir / "suggestions.json").write_text(json.dumps(answer.model_dump(), indent=2, ensure_ascii=False))
    report(total, total, f"{len(out)} suggestion(s) for '{area}'; ${cost:.3f}")
    return result


def apply_additions(folder: Path, suggestions: Sequence[Suggestion], pubchem=None) -> tuple:
    """Write the ticked suggestions into the pack; (lines done, check problems). Compounds are looked up on PubChem
    (free) and get their columns like compound_setup's."""
    from parameter_extractor.compound_setup import _Resolver, FoundCompound
    from parameter_extractor.pack_editing import PackDraft, check, items_to_rules, rules_to_items
    draft = PackDraft.load(folder)
    m = draft.manifest
    chosen = [s for s in suggestions if s.include]
    done: List[str] = []
    cats = m.setdefault("variable_categories", [])
    order = max([c.get("table_order", 0) for c in cats] + [20])
    for s in (x for x in chosen if x.kind == "category"):
        order += 10
        c = s.payload
        cats.append({"id": _slug(c.id), "table_order": order, "label": c.label, "value_type": c.value_type,
                     "model_assigns": True, "description": c.description})
        done.append(f"category '{c.label}'")
    files = {spec.get("name"): f for f, spec in draft.stages.items()}
    for s in (x for x in chosen if x.kind == "stage"):
        st = s.payload
        file = draft.new_stage(_slug(st.name), st.label)
        keywords = [k for k in st.keywords if k.strip()] or _derived_keywords(st, [])
        draft.stages[file].update(description=st.description, per=st.per, open_ended=True,
                                  trigger={"keywords": keywords},                  # a suggested stage never always runs
                                  open_ended_hint="other values of the experiments that have no column. Not the "
                                                  "values of the parameters above.")
        files[_slug(st.name)] = file
        done.append(f"stage '{st.label}'")
    columns = draft.columns
    cc = m.setdefault("category_columns", {})
    category_ids = {c.get("id") for c in cats}
    for s in (x for x in chosen if x.kind == "parameter"):
        stage, p = s.payload
        file = files.get(stage) or next(iter(files.values()), None)
        if file is None:
            file = draft.new_stage("additions", "Additions")
            files["additions"] = file
        column, unit = column_for(p.column, p.unit, p.kind, m.get("unit_system") or "lab")
        entry = {"column": column, "description": p.description}
        if unit:
            entry["unit"] = unit
        if p.kind == "text":
            entry["kind"] = "text"
        if p.kind == "integer":
            entry["integer"] = True
        if p.choices and p.kind == "text":
            entry["choices"] = [c for c in p.choices if c.strip()]
        if p.uncertainties and p.kind != "text":
            entry["uncertainties"] = True
        draft.stages[file].setdefault("parameters", []).append(entry)
        if column not in columns:
            columns.append(column)
        cat = _slug(p.category)
        if cat in category_ids or cat in RESERVED_CATEGORIES:
            cc.setdefault(cat, {"columns": []})["columns"].append(column)
        done.append(f"parameter {column} (stage {draft.stages[file].get('name')})")
    row_rules = [s.payload[1] for s in chosen if s.kind == "rule" and s.payload[0] == "rows"]
    for s in (x for x in chosen if x.kind == "rule" and x.payload[0] != "rows"):
        target, rule = s.payload
        file = files.get(target)
        if file is not None:
            draft.stages[file].setdefault("rules", []).append(rule)
            done.append(f"rule for stage {target}")
    own_planner = draft.folder / "prompts" / "structure_planner.md"
    to_prompt = []
    if row_rules:
        if own_planner.is_file() and "{{PACK_RULES}}" not in own_planner.read_text():
            to_prompt = row_rules            # the pack's own whole prompt: appended to it after saving
        else:
            draft.rules["structure_planner"] = items_to_rules(
                rules_to_items(draft.rules.get("structure_planner", "")) + row_rules)
        done.append(f"{len(row_rules)} row-planning rule(s)")
    compounds = [s for s in chosen if s.kind == "compound"]
    if compounds:
        resolver = _Resolver(pubchem)
        species = list(draft.species)
        entries = draft.cids_file.setdefault("species", {})
        for s in compounds:
            c, full = s.payload if isinstance(s.payload, tuple) else (s.payload, "")
            hit = resolver.resolve(c.name, full_name=full)
            name, cid, title, synonyms = hit if hit else (c.name, 0, "", [])
            if name not in species:
                species.append(name)
            if cid:
                entries[name] = {"cid": cid, "title": title, "synonyms": list(synonyms)}
            for col in FoundCompound(name=name, roles={c.role}, measures={"mM"}).columns():
                if col not in columns:
                    columns.append(col)
            done.append(f"compound {name}" + (f" (CID {cid})" if cid else " (not found on PubChem)"))
        draft.species = species
        if pubchem is not None:
            pubchem.save()
    draft.columns = columns
    draft.save()
    if to_prompt:
        own_planner.write_text(own_planner.read_text().rstrip() + "\n\nAdditional rules (suggested from sample "
                               "papers):\n" + "\n".join(f"- {r}" for r in to_prompt) + "\n")
    return done, check(PackDraft.load(folder))


def survey_papers(items: Sequence, config: RunConfig, label: str, description: str = "", passes: int = 2,
                  on_progress: Optional[Callable[[int, int, str], None]] = None,
                  cancel_event: Optional[threading.Event] = None, workers: int = 8,
                  work_dir: Optional[Path] = None) -> tuple:
    """Survey the papers only (no design): ([SurveyedPaper] in the papers' order, the work folder). The guided
    New data pack window shows what they report and where to start before designing (draft_pack(surveys=...))."""
    from parameter_extractor.errors import ApiKeyMissingError
    if config.needs_api_key and not config.api_key:
        raise ApiKeyMissingError()
    items = list(dict.fromkeys(items))
    if not items:
        raise PipelineError("Add at least one sample paper.")
    config = _config(config)
    work_dir = Path(work_dir or Path(config.output_dir) / f"pack_draft_{_slug(label) or 'new'}_"
                                                        f"{datetime.now():%Y%m%d-%H%M%S}")
    work_dir.mkdir(parents=True, exist_ok=True)
    report = on_progress or (lambda *a: None)
    report(0, len(items), f"Surveying {len(items)} paper(s) for what they report")
    papers = _survey_all(items, config, work_dir, label.strip(), description, cancel_event, passes, workers, report,
                         len(items))
    order = {str(i): n for n, i in enumerate(items)}
    papers.sort(key=lambda p: order.get(p.item, 0))
    return papers, work_dir


# ---- the whole thing ---------------------------------------------------------------------------------------------------

def draft_pack(items: Sequence, pack_id: str, label: str, description: str, config: RunConfig,
               on_progress: Optional[Callable[[int, int, str], None]] = None,
               cancel_event: Optional[threading.Event] = None, workers: int = 8,
               base: Optional[Path] = None, passes: int = 1, tidy: bool = True, modules_on: bool = True,
               compounds: Optional[bool] = None, pubchem=None, surveys: Optional[List[SurveyedPaper]] = None,
               work_dir: Optional[Path] = None) -> DraftResult:
    """Survey the papers; choose the shared modules they call for (pack_modules.evidence_for) BEFORE the design, so
    it leaves what the modules record to them; design; write the pack linking the modules; when the pack has the
    chemistry step, set up its compound vocabulary from the surveys (compound_setup; `compounds` False: don't, True:
    also without the chemistry step). `pubchem`: a PubChem client for the compound identities (None = offline, names
    only). Raises PipelineError when no paper could be surveyed."""
    from parameter_extractor.errors import ApiKeyMissingError
    from parameter_extractor.pack_editing import check, PackDraft
    if config.needs_api_key and not config.api_key:
        raise ApiKeyMissingError()
    check_new_id(pack_id, label)                           # before paying for anything
    items = list(dict.fromkeys(items))
    if not items:
        raise PipelineError("Add at least one sample paper.")
    config = _config(config)
    report = on_progress or (lambda *a: None)
    work_dir = Path(work_dir or Path(config.output_dir) / f"pack_draft_{pack_id}_{datetime.now():%Y%m%d-%H%M%S}")
    work_dir.mkdir(parents=True, exist_ok=True)
    area = label.strip()
    total = len(items) + 2
    if surveys is not None:                  # surveyed already (the guided window: survey_papers, then this)
        papers = list(surveys)
    else:
        report(0, total, f"Surveying {len(items)} paper(s) for their variables")
        papers = _survey_all(items, config, work_dir, area, description, cancel_event, passes, workers, report, total)
    order = {str(i): n for n, i in enumerate(items)}
    papers.sort(key=lambda p: order.get(p.item, 0))
    good = [p for p in papers if p.survey and p.survey.variables]
    if not good:
        raise PipelineError("None of the papers could be surveyed: " + "; ".join(f"{p.name}: {p.error or 'no variables'}"
                                                                              for p in papers))
    if cancel_event is not None and cancel_event.is_set():
        raise RunCancelledError()
    from parameter_extractor import pack_modules
    evidence = pack_modules.evidence_for(good) if modules_on else {}
    report(len(items), total, "Designing the data pack from the surveys"
           + (f" (shared modules: {', '.join(evidence)})" if evidence else ""))
    proposal, merge_cost = synthesize(good, config, work_dir, area, description, cancel_event, modules=list(evidence))
    report(len(items) + 1, total, "Writing the data pack")
    pack, dropped, by_column = write_pack(proposal, pack_id, label, description, base=base, tidy=tidy, lab_module=modules_on,
                                          modules=list(evidence), surveys=good)
    tidied = by_column.pop("__tidied__", [])
    left = by_column.pop("__left_to_modules__", [])
    linked = PackDraft.load(pack.folder).linked_modules()
    modules = {x.id: [("linked" if x.id in evidence else "brought along by another module") + ": "
                      + "; ".join(pack_modules.describe(x.id))] for x in linked}
    compound_lines: List[str] = []
    if compounds or (compounds is None and "chemistry" in PackDraft.load(pack.folder).effective_steps()):
        from parameter_extractor import compound_setup
        report(len(items) + 1, total, "Setting up the compound vocabulary from the surveys"
               + (" (PubChem)" if pubchem is not None else ""))
        _write_surveys(pack.folder, papers)                       # the survey compounds are its main source
        _, compound_lines, _ = compound_setup.set_up_compounds(pack.folder, pubchem, tidy=tidy)
    result = DraftResult(pack=packs.Pack(pack.folder), proposal=proposal, papers=papers,
                         problems=check(PackDraft.load(pack.folder)), work_dir=work_dir,
                         cost_usd=round(sum(p.cost_usd for p in papers) + merge_cost, 4), dropped=dropped,
                         tidied=tidied, modules=modules, module_evidence=evidence, left_to_modules=left,
                         compound_lines=compound_lines)
    result.by_column = dict(by_column)
    text = write_report(result, by_column, area)
    (pack.folder / "drafted_from.md").write_text(text)
    (work_dir / "drafted_from.md").write_text(text)
    _write_surveys(pack.folder, papers)                              # examples for compound_setup
    (work_dir / "surveys.json").write_text((pack.folder / "drafted_surveys.json").read_text())
    report(total, total, f"Drafted '{label}': {sum(len(s.parameters) for s in proposal.stages)} parameters in "
                         f"{len(proposal.stages)} stage(s); ${result.cost_usd:.3f}")
    return result
