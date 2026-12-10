"""One paper: its tables' grids (from the PDF text layer) and each arm's planned samples per table."""
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
from plans import runs
from parameter_extractor.ingestion.table_grid import pdf_grids

def pdf_of(d):
    rc = json.load(open(os.path.join(d, "run_config.json")))
    for k in ("pdf_path", "pdf", "paper", "source"):
        v = rc.get(k) or (rc.get("paper") or {}).get(k) if isinstance(rc.get("paper"), dict) else rc.get(k)
        if isinstance(v, str) and v.endswith(".pdf"): return v
    s = json.dumps(rc); i = s.find(".pdf"); j = s.rfind('"', 0, i)
    return s[j + 1:i + 4]

if __name__ == "__main__":
    paper = sys.argv[1]
    R = {a: runs(a) for a in ("MS", "A", "L")}
    d = R["L"][paper]
    grids = pdf_grids(pdf_of(d), json.load(open(os.path.join(d, "tables.json"))))
    for g in grids:
        print(g.render()[:3000]); print()
    for a in ("MS", "L"):
        p = json.load(open(os.path.join(R[a][paper], "structure_planner.output.json")))
        p = p.get("parsed", p)
        print("###", a)
        for s in p.get("experiment_sets") or p.get("sets"):
            print("  SET", s.get("set_label") or s.get("set"), "|", s.get("source_table_or_section") or s.get("src"), "|",
                  [x.get("sample_label") or x.get("label") for x in s["samples"]])
