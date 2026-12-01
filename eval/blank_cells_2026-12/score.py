import json,glob,re,sys
from pathlib import Path
O=Path.home()/"Documents/Parameter Extractor/blank_cells_20261201"
TRUE={("na",3.33,81):3,("na",5.0,82):3,("k",3.33,85):3,("k",5.0,90):3,("nh4",3.0,89):4,("nh4",5.0,87):4,("cs",3.0,80):4,
      ("mg",1.67,83):3,("ca",1.67,85):3,("ba",1.67,80):3,("ca",1.5,89):3,("ca",2.5,80):3,("ca",2.5,87):3}
def plan(d):
    f=d/"structure_planner.output.json"; return json.loads(f.read_text()) if f.exists() else None
def key(s):
    z=(s["set_label"]+" | "+s.get("varying_condition_summary","")).lower().replace("₄","4").replace("⁺","+").replace("²","2")
    ion=re.search(r"\b(na|k|nh4|cs|mg|ca|ba)\s*(?:2?\+|cl)",z); c=re.search(r"(\d\.\d+)\s*(?:m\b|mol)",z); t=re.search(r"\b(8\d|90)\s*°?\s*c\b",z)
    return (ion and ion[1],c and float(c[1]),t and int(t[1]))
print("Eder1994")
for tag in("base","rule"):
    bad=0;n=0;notes=[];rows=[]
    for d in sorted(O.glob(f"Eder1994*/{tag}_*")):
        p=plan(d)
        if not p: print("no plan",d.name); continue
        n+=1; got={}
        for s in p["experiment_sets"]: got[key(s)]=got.get(key(s),0)+len(s["samples"])
        wrong=[k for k in got if k not in TRUE]; miss=[k for k in TRUE if k not in got]; cnt=[(k,got[k],TRUE[k]) for k in got if k in TRUE and got[k]!=TRUE[k]]
        rows.append(sum(got.values())); bad+=bool(wrong or miss)
        if wrong or miss or cnt: notes.append((d.name,"wrong",wrong,"missing",miss,"rows",cnt))
    print(tag,"plans",n,"with a wrong set",bad,"rows",rows); [print("    ",x) for x in notes]
print("others: sets, rows (base | rule), labels that differ")
for d in sorted(O.glob("*_*")):
    if d.name.startswith("Eder1994"): continue
    b,r=plan(d/"base_0"),plan(d/"rule_0")
    if not b or not r: print(d.name,"missing plan",bool(b),bool(r)); continue
    sh=lambda p:(len(p["experiment_sets"]),sum(len(s["samples"]) for s in p["experiment_sets"]))
    lb=lambda p:[(s["set_label"],[x["sample_label"] for x in s["samples"]]) for s in p["experiment_sets"]]
    print(f"{d.name.split('_')[0]:18}",sh(b),"|",sh(r),"" if sh(b)==sh(r) else "<-- differs")
