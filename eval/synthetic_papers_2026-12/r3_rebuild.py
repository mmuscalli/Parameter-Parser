"""R3 (README): each current-app run copied, its conditions answer replaced by the old-description answer for the same
row plan (r3_conditions.py), rebuilt with the current code. Free. Prints the rebuilt folders."""
import json
import shutil
import sys
from pathlib import Path

from parameter_extractor import resume
from parameter_extractor.config.run_config import RunConfig

HOME = Path.home() / "Documents/Parameter Extractor/synthetic_20261202"
for rep in ("A1", "A2", "A3"):
    for run in sorted((HOME / rep).glob("queue_*/S*_*")):
        paper = run.name.rsplit("_", 1)[0]
        answers = sorted(HOME.glob(f"R3_answers/{paper}_*/old_{rep}/experimental_conditions.output.json"))
        if not answers:
            print("no old-description answer for", rep, paper)
            continue
        copy = HOME / "R3_copies" / rep / run.name
        if copy.exists():
            shutil.rmtree(copy)
        shutil.copytree(run, copy)
        shutil.copy(answers[-1], copy / "experimental_conditions.output.json")
        out = HOME / "rebuilt" / "R3" / rep
        out.mkdir(parents=True, exist_ok=True)
        result = resume.resume_run(copy, RunConfig(api_key="", output_dir=out), rebuild=True)
        print(result.run_dir)
