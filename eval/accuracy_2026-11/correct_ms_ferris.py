"""The model standard's FerrisErtem1993 corrected in a copy (2026-12-01): Table I's second '9:1 ImpA, p2A' row is p3A (the PDF's text layer misprints it);
its ImpA is 0.9 x 14.5 mM like the other 9:1 mixtures, its ATP (p3A) 0.1 x 14.5 mM. Nothing else changes."""
import csv,json,shutil,os
from pathlib import Path
B=Path.home()/"Documents/Parameter Extractor/accuracy_20261120/ms_P2"
src=next((B/"runs").glob("FerrisErtem1993_*")); dst=B/"runs_corrected"/(src.name+"-p3A")
assert not dst.exists(), dst
shutil.copytree(src,dst)
def relabel(s): return s.replace("9:1 ImpA, p2A (second)","9:1 ImpA, p3A").replace("9:1 ImpA, p2A (first)","9:1 ImpA, p2A")
for f in list(dst.glob("*.output.json"))+[dst/"new_variables.json"]:
    f.write_text(relabel(f.read_text()))
c=dst/"chemistry.output.json"; j=json.loads(c.read_text())
t=[x for x in j["mixture_totals"] if x["sample_label"]=="9:1 ImpA, p3A"]; assert len(t)==1 and len(t[0]["parts"])==1
t[0]["parts"].append({"name":"ATP","share":0.1}); c.write_text(json.dumps(j,indent=2,ensure_ascii=False))
f=dst/"new_variables.json"; j=json.loads(f.read_text()); e=[v for v in j["left_out"] if v["name"]=="ADP" and v.get("role")=="initial" and v["sample_label"]=="9:1 ImpA, p2A"]; assert len(e)==1
n=json.loads(json.dumps(e[0]).replace("ADP","ATP").replace("9:1 ImpA, p2A","9:1 ImpA, p3A")); n["row_ids"]=["001001006"] if e[0].get("row_ids")==["001001005"] else 1/0
j["left_out"].append(n); f.write_text(json.dumps(j,indent=2,ensure_ascii=False))
def fix(p):
    rows=list(csv.DictReader(open(p,newline="")));
    return rows
hits=0
for p in dst.glob("*_extracted.csv"):
    r=fix(p); h=list(r[0]); 
    for x in r:
        if x["full_id"].endswith("001001006") and x["initial_ImpA_aq_mM"]=="14.5": x["initial_ImpA_aq_mM"]="13.05"; hits+=1
    w=csv.DictWriter(open(p,"w",newline=""),h); w.writeheader(); w.writerows(r)
for p in dst.glob("*_observations.csv"):
    r=fix(p); h=list(r[0])
    for x in r:
        if x["full_id"].endswith("001001006") and x["column"]=="initial_ImpA_aq_mM" and x["value"]=="14.5": x["value"]="13.05"; hits+=1
        for k in x: x[k]=relabel(x[k]) if isinstance(x[k],str) else x[k]
    w=csv.DictWriter(open(p,"w",newline=""),h); w.writeheader(); w.writerows(r)
assert hits==2, hits
(dst/"CORRECTED.md").write_text(__doc__)
print(dst)
