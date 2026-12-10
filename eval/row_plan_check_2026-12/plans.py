"""Row plans of the accuracy evaluation's P1 papers, per source table: arms A (Standard), B (Economy x3), L (qwen local)
and the model standard (MS). Free: reads saved runs only."""
import collections, glob, json, os, sys
ARMS = json.load(open("eval/accuracy_2026-11/arms.json"))

def runs(arm):
    out = {}
    folders = ARMS["model_standard"]["P1"] if arm == "MS" else [
        d for q in ARMS["arms"][arm]["batches"]["P1"] for d in glob.glob(q + "/*_2026*") if os.path.isdir(d)]
    for d in folders:
        out[os.path.basename(d).rsplit("_", 1)[0]] = d
    return out

def plan(d):
    p = json.load(open(os.path.join(d, "structure_planner.output.json")))
    p = p.get("parsed", p)
    sets = p.get("experiment_sets") or p.get("sets") or []
    by = collections.Counter()
    for s in sets:
        src = s.get("source_table_or_section") or s.get("src") or ""
        for smp in s.get("samples", []):
            by[(smp.get("source") or smp.get("src") or src).strip()] += 1
    return by, len(sets)

if __name__ == "__main__":
    R = {a: runs(a) for a in ("A", "B", "L", "MS")}
    for paper in sorted(R["L"]):
        print("==", paper)
        for a in ("MS", "A", "B", "L"):
            d = R[a].get(paper)
            if not d: print("  ", a, "-"); continue
            by, n = plan(d)
            print(f"   {a:2} sets {n:3} rows {sum(by.values()):4}", dict(by.most_common(6)))
