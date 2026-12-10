import re
from pathlib import Path
from functools import lru_cache
from typing import List, Optional, Sequence
from parameter_extractor.api_client import call_structured
from parameter_extractor.run_context import RunContext
from parameter_extractor.schemas.structure_plan import StructurePlan
from .prompt_loader import load_prompt


def prompt_text(paper_text: str, text_rows: bool = False, check: Sequence[str] = ()) -> str:
    """The step's prompt (also the static instructions cached for every paper of a run: api_client). `text_rows`:
    rows from results stated in the body text too, else only from tables (RunConfig.rows_from_text). `check`: the
    plan's columns this run answers for (parameter_checks)."""
    from parameter_extractor.packs import current
    from parameter_extractor.parameter_checks import planner_rule
    units = current().manifest.units      # what the pack calls a set / a row (the shared prompt's slots)
    return load_prompt("structure_planner", sections={"TEXT_ROWS": text_rows}, PAPER_TEXT=paper_text,
                       SET_WORD=units.get("set", "set"), SAMPLE_WORD=units.get("sample", "sample"),
                       **({"CHECK_RULE": planner_rule(check, current())} if check else {}))


def checks(config) -> tuple:
    """The plan's columns this run answers for, found or not (parameter_checks.asked_columns)."""
    from parameter_extractor.packs import current
    from parameter_extractor.parameter_checks import asked_columns, planner_columns
    return asked_columns(config, planner_columns(current()))


@lru_cache(maxsize=None)
def answer_format(check: tuple = ()):
    """StructurePlan, with a `checked` entry per column asked for."""
    if not check:
        return StructurePlan
    from parameter_extractor.parameter_checks import with_checks
    return with_checks(StructurePlan, list(check))


def run_structure_planner(
    ctx: RunContext, paper_text: str, table_images: Optional[List[Path]] = None,
) -> StructurePlan:
    from parameter_extractor.packs import current
    check = checks(ctx.config)
    prompt = prompt_text(paper_text, ctx.config.rows_from_text, check)
    plan = call_structured(
        ctx,
        stage="structure_planner",
        system_prompt="You are planning a database row skeleton from a paper. Precision in "
                      "grouping matters more than speed -- every later extraction step "
                      "depends on getting this right.",
        user_content=prompt,
        response_model=answer_format(check),
        paper_text=paper_text,
        image_paths=table_images,
    )
    fill_durations(plan)
    from parameter_extractor.calculators.plan_checks import merge_product_rows
    plan._merged = merge_product_rows(plan)       # a row per product merged back (local models; 2026-12-10)
    if plan._merged:
        ctx.note("structure_planner", f"The row plan made a row per product: merged, "
                                      f"{sum(m['before'] for m in plan._merged)} rows -> "
                                      f"{sum(m['after'] for m in plan._merged)}")
    if check:
        from parameter_extractor.parameter_checks import record
        record(ctx, "structure_planner", plan, list(check))
    return plan


# 't = 97.3 h', 'time 45 min', 't=2 d': a time point the label states
_TIME_LABEL = re.compile(r"\b(?:t|time)\s*[=:]?\s*(\d+(?:\.\d+)?)\s*(h|hr|hrs|hours?|min|mins|minutes?|d|days?|s|sec)\b",
                         re.IGNORECASE)
_TO_HOURS = {"h": 1, "hr": 1, "hrs": 1, "hour": 1, "hours": 1, "min": 1 / 60, "mins": 1 / 60, "minute": 1 / 60,
             "minutes": 1 / 60, "d": 24, "day": 24, "days": 24, "s": 1 / 3600, "sec": 1 / 3600}


def fill_durations(plan: StructurePlan) -> int:
    """A sample whose label states its time point ('t = 97.3 h') but whose duration_hr was left empty
    gets it from the label (Economy runs on eder1994 left every duration empty, 5 runs of 5, while
    labelling the samples 't = 97.3 h'). Returns how many were filled."""
    n = 0
    for pset in plan.experiment_sets:
        for sample in pset.samples:
            m = _TIME_LABEL.search(sample.sample_label or "")
            if sample.duration_hr is None and m:
                sample.duration_hr = round(float(m.group(1)) * _TO_HOURS[m.group(2).lower()], 6)
                sample.source = (sample.source + " " if sample.source else "") + "[duration read from the sample label]"
                n += 1
    return n
