"""Where 'replace_uniform_values' (2026-12-02; narrowed as in 0.6.48) would act in the saved runs: a set whose rows carry one value in a label
column while their own labels give different values. From the saved observations and row plans (values as written,
so after any label filling). Free, local."""
import csv, json, sys, collections
from pathlib import Path
from types import SimpleNamespace as NS
from parameter_extractor.calculators import label_values as lv
from parameter_extractor.schemas.structure_plan import StructurePlan
COLS = {"temperature": "initial_temperature_C", "pressure": "initial_pressure_bar", "pH": "initial_pH", "time": "duration_hr"}
seen, runs_hit, n_runs = collections.Counter(), collections.Counter(), 0
for root in (Path("runs"), Path.home() / "Documents/Parameter Extractor"):
    for f in root.rglob("*_observations.csv"):
        if f.name.startswith("combined"):
            continue
        d = f.parent
        try:
            plan = StructurePlan.model_validate_json((d / "structure_planner.output.json").read_text())
        except Exception:
            continue
        n_runs += 1
        vals = collections.defaultdict(dict)
        for o in csv.DictReader(open(f, encoding="utf-8")):
            vals[o["full_id"]][o["column"]] = o["value"]
        sets = collections.defaultdict(list)
        for fid in vals:
            if len(fid) >= 9 and fid[:9].isdigit():
                sets[fid[:6]].append(fid)
        for sid, fids in sets.items():
            for kind, col in COLS.items():
                lab = []
                for fid in fids:
                    row = NS(set_id=sid, sample_id=fid[6:9])
                    q = next((q for q, _l in lv._row_quantities(row, plan) if q.kind == kind), None)
                    if q is not None and lv._in_column_unit(q, col) is not None:
                        lab.append((fid, round(lv._in_column_unit(q, col), 6)))
                if len(lab) < 2 or len({v for _f, v in lab}) < 2:
                    continue
                got = [lv._number(vals[fid].get(col)) for fid, _v in lab]
                if None in got or len({round(g, 6) for g in got}) != 1:
                    continue
                # 0.6.48: only a value one of the labels gives, and not a quantity the plan names otherwise
                if not any(lv._agrees(got[0], v) for _f, v in lab):
                    continue
                described = lv._set_description(NS(set_id=sid), plan)
                qs = [next((q for q, _l in lv._row_quantities(NS(set_id=sid, sample_id=fid[6:9]), plan)
                            if q.kind == kind), None) for fid, _v in lab]
                if any(q is not None and lv._named_otherwise(q, col, described, vals[fid]) for q, (fid, _v) in zip(qs, lab)):
                    continue
                wrong = sum(not lv._agrees(got[0], v) for _f, v in lab)
                key = (f.name.removesuffix("_observations.csv").lower(), col)
                seen[key] += wrong
                runs_hit[key] += 1
print(f"{n_runs} runs with a plan")
for (paper, col), n in sorted(runs_hit.items()):
    print(f"{paper:24} {col:22} sets {n:3}  values that would change {seen[(paper, col)]}")
