"""Which saved label-filled values the 2026-12-02 rules would no longer write (README): the value already in another
column of its kind, or the row plan naming the quantity as another column ('shock pressure'). Free, local."""
import csv, json, sys, collections
from pathlib import Path
from types import SimpleNamespace as NS
from parameter_extractor.calculators import label_values as lv
from parameter_extractor.schemas.structure_plan import StructurePlan
runs = [x for x in json.load(open(sys.argv[1])) if x["paper"] != "combined" and any(x["label"].values())]
out = collections.Counter(); seen = set()
for x in runs:
    d = Path(x["run"])
    try:
        plan = StructurePlan.model_validate_json((d / "structure_planner.output.json").read_text())
    except Exception as e:
        print("no plan", d.name, type(e).__name__); continue
    obs = list(csv.DictReader(open(d / f"{x['paper']}_observations.csv", encoding="utf-8")))
    records = collections.defaultdict(dict)
    for o in obs:          # values copied from the label afterwards weren't there when it was read
        if not (o.get("origin") or "").startswith("row label"):
            records[o["full_id"]][o["column"]] = o["value"]
    for o in obs:
        if not (o.get("origin") or "").startswith("row label") or not o["column"].startswith("initial_"):
            continue
        fid = o["full_id"]; row = NS(set_id=fid[:6], sample_id=fid[6:])
        label = o["source"].replace("the row plan's label ", "").strip("'")
        qs = [q for q in lv.label_quantities(label)]
        kind = {"initial_temperature_C": "temperature", "initial_pressure_bar": "pressure", "initial_pH": "pH"}.get(o["column"])
        q = next((q for q in qs if q.kind == kind), None)
        if q is None:
            q = next((q for q, _l in lv._row_quantities(row, plan) if q.kind == kind), None)
        if q is None:
            out["quantity not re-read"] += 1; continue
        record = {k: v for k, v in records[fid].items() if k != o["column"]}
        same = [c for c in lv._columns_of(record, q) if c != o["column"] and lv._number(record.get(c)) is not None
                and lv._in_column_unit(q, c) is not None and lv._agrees(lv._number(record[c]), lv._in_column_unit(q, c))]
        named = lv._named_otherwise(q, o["column"], lv._set_description(row, plan), record)
        why = "same value in " + same[0] if same else ("plan names it " + named if named else "kept")
        out[why.split(" ")[0] if why == "kept" else why] += 1
        key = (x["paper"].lower(), label, why)
        if why != "kept" and key not in seen:
            seen.add(key); print(f"{x['paper']:16} {o['column']:22} {label[:45]:45} -> {why}")
print(dict(out))
