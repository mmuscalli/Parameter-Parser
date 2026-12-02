"""R3 of the synthetic-paper test (README): the conditions step with the OLD initial_temperature_C description,
on each current-app run's row plan. Adapted from eval/initial_temperature_2026-12/run.py. The pipeline's own set-up with
each paper's saved row plan; every other step answers nothing. --dry: write the two prompts, send nothing."""
import copy, dataclasses, json, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from parameter_extractor import api_client, pipeline
from parameter_extractor.config.run_config import RunConfig
from parameter_extractor.schemas.structure_plan import StructurePlan
from parameter_extractor.stages import optional
HOME = Path.home() / "Documents/Parameter Extractor"
RUNS = {}                                  # paper -> run folder (absolute), set per repeat below
OLD = "reaction temperature (at the start)."
OUT = HOME / "synthetic_20261202" / "R3_answers"
STEP = "experimental_conditions"
DRY, COSTS, COLLECTOR, JOBS, PAPER = "--dry" in sys.argv, [], [None], {}, threading.local()


class Stop(Exception):
    pass


def with_old(spec):
    spec = copy.deepcopy(spec)
    for p in spec.parameters:
        if p.column == "initial_temperature_C":
            assert p.description.startswith("reaction temperature (at the start): "), p.description
            p.description = OLD
    return spec


def name_of(ctx):
    return Path(ctx.run_dir).name.rsplit("_", 1)[0]


def plan_for(ctx, text, table_images=None):
    return StructurePlan.model_validate_json((Path(RUNS[name_of(ctx)]) / "structure_planner.output.json").read_text())


def only_conditions(*a, **k):
    specs = TRIGGERED(*a, **k)
    keep = [s for s in specs if s.name == STEP]
    assert keep, [s.name for s in specs]
    return keep


def ask(ctx, spec, text, structure, table_images=None, grids=None):
    def one(job):
        tag, old = job
        s = with_old(spec) if old else spec
        d = Path(ctx.run_dir) / tag
        d.mkdir(exist_ok=True)
        if DRY:
            (d / "prompt.txt").write_text(s.prompt(structure, text))
            return
        c = dataclasses.replace(ctx, run_dir=d, usage=[])
        c.batch_collector, c._client = COLLECTOR[0], ctx._client
        result = RUN_STAGE(c, s, text, structure, table_images, grids=grids)
        (d / f"{STEP}.answer.json").write_text(result.model_dump_json(by_alias=False, indent=1))
        COSTS.append(sum(u.cost_usd or 0 for u in c.usage))
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(one, JOBS[name_of(ctx)]))
    raise Stop()


TRIGGERED, RUN_STAGE = pipeline.triggered_specs, pipeline.run_optional_stage
pipeline.triggered_specs = only_conditions
pipeline.run_optional_stage = lambda *a, **k: ask(*a, **k)
pipeline.run_structure_planner = plan_for
pipeline.run_metadata_extraction = lambda *a, **k: None
pipeline.run_methodology_extraction = lambda *a, **k: None
pipeline._chemistry_on = lambda *a, **k: False
READ, READ_LOCK = pipeline.read_paper, threading.Lock()


def read_one_at_a_time(*a, **k):          # pdfium isn't thread-safe
    with READ_LOCK:
        return READ(*a, **k)


pipeline.read_paper = read_one_at_a_time
pipeline._voted = lambda ctx, stage, passes, fn, args, kwargs, vote: fn(*args, **kwargs)


def go(jobs, key):
    def paper(name):
        pdf = json.loads((Path(RUNS[name]) / "source.json").read_text())["pdf"]
        cfg = RunConfig(api_key=key, output_dir=OUT, pack="prebiotic_chemistry", model_profile="standard",
                        batch_mode=True, include_supplements=False, save_images=False, equations_to_latex=False,
                        optional_stages={"analysis": "off", "fit_models": "off"})
        if COLLECTOR[0] is None and not DRY:
            from anthropic import Anthropic
            COLLECTOR[0] = api_client.BatchCollector(Anthropic(api_key=key))
        try:
            pipeline.extract(pdf, cfg)
        except Stop:
            pass
        except Exception as e:
            if not isinstance(e.__cause__, Stop) and "Stop" not in type(e).__name__:
                print(name, type(e).__name__, str(e)[:300], flush=True)
    for name in jobs:
        JOBS[name] = jobs[name]
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(paper, jobs))


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    key = "x" if DRY else subprocess.run(["security", "find-generic-password", "-s", "parameter-extractor", "-a",
                                          "anthropic-api-key", "-w"], capture_output=True, text=True).stdout.strip()
    assert key, "no key"
    for rep in ("A1", "A2", "A3"):           # each current-app run's own row plan, the old description once
        RUNS.clear()
        for folder in sorted((HOME / "synthetic_20261202" / rep).glob("queue_*/S*_*")):
            RUNS[folder.name.rsplit("_", 1)[0]] = str(folder)
        go({p: [(f"old_{rep}", True)] for p in RUNS}, key)
        print(rep, "done", f"${sum(COSTS):.3f} so far", flush=True)
        if sum(COSTS) > 0.40:
            sys.exit("over the approved amount for this part: stopped")
    print(f"total ${sum(COSTS):.3f} over {len(COSTS)} requests")
