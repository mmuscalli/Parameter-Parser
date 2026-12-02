import csv, json, sys, collections, os
from pathlib import Path
roots = [Path("runs"), Path.home() / "Documents/Parameter Extractor"]
COLS = ("initial_temperature_C", "initial_pressure_bar", "initial_pH")
out = []
for root in roots:
    for f in root.rglob("*_observations.csv"):
        d = f.parent
        try:
            cfg = json.loads((d / "run_config.json").read_text())
        except Exception:
            cfg = {}
        summ = {}
        try: summ = json.loads((d / "run_summary.json").read_text())
        except Exception: pass
        ver = summ.get("version") or summ.get("app_version") or ""
        rows = list(csv.DictReader(open(f, newline="", encoding="utf-8")))
        by = collections.Counter(); lab = collections.Counter()
        rowsets = set(); labrows = set()
        for o in rows:
            col = o.get("column", "")
            if col in COLS and o.get("value", "") != "":
                by[col] += 1
                if (o.get("origin") or "").startswith("row label"):
                    lab[col] += 1; labrows.add(o["full_id"])
        pack = cfg.get("pack") or cfg.get("pack_id") or (cfg.get("config") or {}).get("pack") or ""
        paper = f.name.removesuffix("_observations.csv")
        out.append(dict(run=str(d), paper=paper, version=ver, pack=pack, mtime=os.path.getmtime(f),
                        cells={c: by[c] for c in COLS}, label={c: lab[c] for c in COLS}))
json.dump(out, open(sys.argv[1], "w"))
print(len(out))
