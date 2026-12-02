"""The synthetic-answers fixtures (tests/fixtures/synthetic/, README): for each synthetic paper one run's saved answers
from the 2026-12-02 runs, audits trimmed to what a rebuild reads (no prompts or raw responses), settings without paths
(the test puts its own), and the papers and their truth. Rerun after re-recording a run; tests/test_synthetic_answers.py
reads them."""
import json
import shutil
from pathlib import Path

HERE = Path(__file__).parent
RUNS = Path.home() / "Documents/Parameter Extractor/synthetic_20261202"
OUT = HERE.parents[1] / "tests" / "fixtures" / "synthetic"
BASE = {"S1": "A1", "S2": "A1", "S3": "A3"}      # S3 from A3: its row plan labels the shots with their peak values
DROP_AUDIT = ("system_prompt", "user_content", "cached_prefix", "raw_response", "batch_id", "message_id")
PATHS = ("item", "output_dir", "registry_path", "pubchem_cache_path", "arxiv_cache_dir", "handoff_dir")

if OUT.exists():
    shutil.rmtree(OUT)
(OUT / "papers").mkdir(parents=True)
for paper, rep in BASE.items():
    run = next((RUNS / rep).glob(f"queue_*/{paper}_*"))
    dest = OUT / paper
    dest.mkdir()
    for f in run.glob("*.output.json"):
        shutil.copy(f, dest / f.name)
    for f in run.glob("*.audit.json"):
        audit = json.loads(f.read_text())
        for k in DROP_AUDIT:
            audit.pop(k, None)
        if audit.get("images_attached"):          # paths of the run's page images: names only
            audit["images_attached"] = [Path(i).name for i in audit["images_attached"]]
        (dest / f.name).write_text(json.dumps(audit, indent=1))
    config = json.loads((run / "run_config.json").read_text())
    for section in (config, config.get("config", {})):
        for k in PATHS:
            if k in section:
                section[k] = f"{paper}.pdf" if k == "item" else ""
    (dest / "run_config.json").write_text(json.dumps(config, indent=1))
    source = json.loads((run / "source.json").read_text())
    source["pdf"] = f"{paper}.pdf"
    (dest / "source.json").write_text(json.dumps(source, indent=1))
    shutil.copy(HERE / "papers" / f"{paper}.pdf", OUT / "papers" / f"{paper}.pdf")
shutil.copy(HERE / "papers" / "truth.json", OUT / "papers" / "truth.json")
text = "\n".join(p.read_text() for p in OUT.rglob("*.json"))
assert "/Users/" not in text and "mickey" not in text.lower(), "a personal path is left in the fixtures"
print("fixtures in", OUT, sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file()) // 1024, "KB")
