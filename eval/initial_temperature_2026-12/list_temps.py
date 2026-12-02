import json, glob, os, collections, sys
home = os.path.expanduser("~/Documents/Parameter Extractor/initial_temperature_20261202")
out = collections.defaultdict(list)
for f in sorted(glob.glob(f"{home}/*/*/experimental_conditions.answer.json")):
    paper = f.split("/")[-3].rsplit("_", 1)[0]; arm = f.split("/")[-2]
    a = json.load(open(f))
    vals = []
    for row in a.get("rows", []):
        for v in row.get("values", []):
            if v.get("parameter") == "initial_temperature_C":
                where = v.get("sample_label") or row.get("sample_label") or v.get("set_label") or row.get("set_label") or "(paper)"
                vals.append((where[:30], v.get("value"), v.get("high"), (v.get("quote") or "")[:70], v.get("note", "")[:40], v.get("method", "")))
    others = [(o.get("name"), o.get("value")) for o in a.get("other", []) if "temp" in (o.get("name") or "").lower()]
    out[paper].append((arm, vals, others))
mode = sys.argv[1] if len(sys.argv) > 1 else "all"
for paper, arms in out.items():
    print("=" * 10, paper)
    for arm, vals, others in arms:
        print(f"  {arm}: {len(vals)} temps; distinct {sorted({(v[1], v[2]) for v in vals})}; other-temps {others}")
        if mode == "all":
            for v in sorted(set((x[1], x[2], x[3], x[5]) for x in vals)): print("      ", v)
