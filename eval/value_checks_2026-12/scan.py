import json, os, sys, time, collections
from pathlib import Path
from parameter_extractor import pack_check as pc
KINDS = {"label_compound", "repeated_result", "table_compound", "figure_axis", "figure_series"}
home = Path.home() / "Documents/Parameter Extractor"
latest = {}
for cfg in home.rglob("run_config.json"):
    d = cfg.parent
    if "synthetic" in str(d) or "pack_check" in str(d) or not any(d.glob("*_observations.csv")):
        continue
    s = pc._settings(d)
    if s.get("pack") not in ("prebiotic_chemistry", "controlled_test_prebio_dupe"):
        continue
    paper = pc._paper(d).lower()
    if paper == "combined":
        continue
    if paper not in latest or d.stat().st_mtime > latest[paper].stat().st_mtime:
        latest[paper] = d
print(len(latest), "papers", flush=True)
rb = pc._Rebuilder()
out, failed = [], []
t0 = time.time()
for paper, d in sorted(latest.items()):
    try:
        new = rb.rebuild(rb.copy(d, paper))
        for f in pc._flags(new):
            if f.get("kind") in KINDS:
                out.append((paper, f["kind"], f["message"]))
    except Exception as e:
        failed.append((paper, f"{type(e).__name__}: {str(e)[:80]}"))
rb.close()
json.dump({"flags": out, "failed": failed}, open(sys.argv[1], "w"), indent=1)
print(f"{time.time()-t0:.0f}s; {len(out)} flags in {len({p for p,_,_ in out})} papers; {len(failed)} failed", flush=True)
print(collections.Counter(k for _, k, _ in out))
