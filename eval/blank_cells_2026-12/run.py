import os,sys,json,threading
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from parameter_extractor import pipeline, packs, api_client
from parameter_extractor.config.run_config import RunConfig
from parameter_extractor.run_context import RunContext
from parameter_extractor.stages import structure_planner as sp
RULE = """- Blank cells in a table's condition columns repeat the value ABOVE them in the SAME column of the same block. When
  a table prints two or more blocks side by side, each block is read top to bottom on its own: never fill a blank
  from the block beside it.
"""
ANCHOR = "Guidance:\n"
BASE = sp.prompt_text
def prompt_for(rule):
    def f(paper_text, text_rows=False, check=()):
        s = BASE(paper_text, text_rows, check)
        assert s.count(ANCHOR) == 1
        return s.replace(ANCHOR, ANCHOR + RULE) if rule else s
    return f
B = Path(__file__).resolve().parents[2].parent / "Paper Files/Accuracy Test 2026-11"
EDER = B / "P1/Eder1994/Eder1994.pdf"
OTHERS = ["P1/Schwendinger1991", "P1/Rabinowitz1978", "P1/Huber1998", "P1/Bujdak1994", "P1/Rishpon1982", "P1/Nooner1977",
          "P1/faisal2005", "P1/Chung1971", "P1/Chen2007", "P1/Watanabe1963", "P1/Eder1992", "P1/Bujdak1996",
          "P2/Cleaves2008", "P2/FerrisErtem1993", "P1/Rode1990"]

# ---- the pipeline's own set-up, stopped after the row plan ---------------------------------------------------------
import copy, dataclasses, subprocess, time
LOCAL = threading.local()
sp.prompt_text = lambda *a, **k: prompt_for(getattr(LOCAL, "rule", False))(*a, **k)
class Stop(Exception): pass
PLANNER = pipeline.run_structure_planner
JOBS = {}                                  # paper -> [(tag, rule)]
OUT = Path.home() / "Documents/Parameter Extractor/blank_cells_20261201"
COLLECTOR, DRY, COSTS = [None], "--dry" in sys.argv, []
def planner(ctx, text, table_images=None):
    name = Path(ctx.run_dir).name.split("_")[0]
    def one(job):
        tag, rule = job
        LOCAL.rule = rule
        d = Path(ctx.run_dir) / tag; d.mkdir(exist_ok=True)
        c = dataclasses.replace(ctx, run_dir=d, usage=[]); c.batch_collector = COLLECTOR[0]; c._client = ctx._client
        if DRY:
            t = sp.prompt_text("TEXT", False, ())
            (d / "prompt.txt").write_text(t); return
        PLANNER(c, text, table_images=table_images)
        COSTS.append(sum(u.cost_usd or 0 for u in c.usage))
    with ThreadPoolExecutor(32) as ex: list(ex.map(one, JOBS[name]))
    raise Stop()
pipeline.run_structure_planner = planner
pipeline.run_metadata_extraction = lambda *a, **k: time.sleep(0)      # not part of this test: no request
def go(jobs, key):
    JOBS.clear(); JOBS.update(jobs)
    def paper(n):
        pdf = EDER if n == "Eder1994" else next((B / p / f"{p.split('/')[1]}.pdf") for p in OTHERS if p.endswith("/" + n))
        cfg = RunConfig(api_key=key, output_dir=OUT, model_profile="economy", batch_mode=True, include_supplements=False,
                        save_images=False, equations_to_latex=False)
        if COLLECTOR[0] is None and not DRY:
            from anthropic import Anthropic
            COLLECTOR[0] = api_client.BatchCollector(Anthropic(api_key=key))
        try: pipeline.extract(str(pdf), cfg)
        except Stop: pass
        except Exception as e:
            if not isinstance(e.__cause__, Stop): print(n, type(e).__name__, str(e)[:200], flush=True)
    with ThreadPoolExecutor(1 if len(jobs) < 2 else 6) as ex: list(ex.map(paper, jobs))
if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    key = "x" if DRY else subprocess.run(["security", "find-generic-password", "-s", "parameter-extractor", "-a",
                                          "anthropic-api-key", "-w"], capture_output=True, text=True).stdout.strip()
    assert key, "no key (the keychain prompt wasn't allowed)"
    if "--eder30" in sys.argv:                                     # the larger Eder1994 test (README, second part)
        # base_10 was made by the first try (its guard priced every request like the first, which writes the cache;
        # the rest read it, about 0.4 of the price): the other 59 here
        go({"Eder1994": [("base_11", False)]}, key)
        if not DRY:
            print("first request $%.4f; 58 more about $%.2f" % (COSTS[0], COSTS[0] * 0.4 * 58), flush=True)
            if COSTS[0] * (1 + 0.4 * 58) > 0.20: sys.exit("over the approved amount at this price: stopped")
        go({"Eder1994": [(f"base_{i}", False) for i in range(12, 40)] + [(f"rule_{i}", True) for i in range(10, 40)]}, key)
        print("total $%.4f over %d requests" % (sum(COSTS), len(COSTS))); sys.exit()
    go({"Eder1994": [("base_0", False)]}, key)                    # one request first, to see the cost
    n = 19 + 2 * len(OTHERS)
    if not DRY:
        print("first request $%.4f; %d more at most $%.2f" % (COSTS[0], n, COSTS[0] * n), flush=True)
        if COSTS[0] * n > 0.40: sys.exit("over the approved amount at this price: stopped")
    go({"Eder1994": [(f"base_{i}", False) for i in range(1, 10)] + [(f"rule_{i}", True) for i in range(10)],
        **{p.split("/")[1]: [("base_0", False), ("rule_0", True)] for p in OTHERS}}, key)
    print("total $%.4f over %d requests" % (sum(COSTS), len(COSTS)))
