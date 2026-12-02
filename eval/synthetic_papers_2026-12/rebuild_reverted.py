"""Rebuild a run from its saved answers with one of this week's local fixes turned off (README) -- free, no requests.
Usage: rebuild_reverted.py FIX RUN_FOLDER OUT_FOLDER   (FIX: none, R1, R2)
R1 0.6.45: a row label's quantity written even when another column holds it or the plan names it otherwise
R2 0.6.47: one value on every row of a set whose labels differ left as it is"""
import sys
from pathlib import Path

from parameter_extractor.calculators import label_values as lv
from parameter_extractor.config.run_config import RunConfig
from parameter_extractor import resume

fix, run, out = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
if fix == "R1":
    lv._named_otherwise = lambda *a, **k: ""
    agrees = lv._agrees
    real_columns_of = lv._columns_of

    def columns_of(record, q, conditions=None):        # the 'already in another column' check sees nothing
        return real_columns_of(record, q, conditions) if conditions is not None else []
    lv._columns_of = columns_of
elif fix == "R2":
    lv.replace_uniform_values = lambda *a, **k: []
elif fix != "none":
    sys.exit(f"unknown fix {fix}")
out.mkdir(parents=True, exist_ok=True)
result = resume.resume_run(run, RunConfig(api_key="", output_dir=out), rebuild=True)
print(result.run_dir)
