import re,sys,json,os
from collections import Counter,defaultdict
from load import *
import cells
from cells import C,LOC
# faisal with its ND cells, from the PDF's exact text
from parameter_extractor.ingestion import table_grid as tg
P="../../../Paper Files/Accuracy Test 2026-11/P1/faisal2005/faisal2005.pdf"
for t,words in tg._turned_tables(P,2,90):
    x0,top,x1,bot=t["box"]; R=tg.grid_rows([w for w in words if x0-1<=w["x0"] and w["x1"]<=x1+1 and top<=w["top"]<=bot])
    C["faisal2005"]={(int(r[0]),float(r[1])):{c:(float(v) if v!="ND" else None) for c,v in zip(cells.cf,r)} for r in R if len(r)==17 and re.fullmatch("2[468]0|300",r[0] or "")}
assert len(C["faisal2005"])==25, len(C["faisal2005"])
def plan_labels(d):
    try:
        j=json.load(open(d+"/structure_planner.output.json")); out={}
        for i,s in enumerate(j.get("experiment_sets",[])):
            out[s.get("set_label") or ""]=" ".join(str(s.get(k) or "") for k in("varying_condition_summary","source_table_or_section"))
        return out
    except Exception: return {}
def column(n,s,t):
    nm=s["name"]; col=t["col"]
    if n=="Eder1994": return nm
    if n=="Schwendinger1991":
        if "pept_gly" in col or "pept gly" in col: return "pg"       # named as Gly, its own column given
        if "pept_ala" in col or "pept ala" in col: return "pa"
        return nm if nm in("Gly","Ala","Gly-Gly","Gly-Ala","Ala-Gly","Ala-Ala") else "x" if re.search(r"x\+|ratio|fraction|diaster|L-Ala-L-Ala|stereo",nm) else "pg" if re.search(r"(?i)^gly\w* incorp",nm) else "pa" if re.search(r"(?i)^ala\w* incorp",nm) else None
    if n=="Rabinowitz1978": return ("pp" if "p-atom" in col else "Gly-Gly") if nm in("Gly-Gly","diglycine") else None
    if n=="Cleaves2008": return {"(Gly)3":"Gly-Gly-Gly"}.get(nm,nm)
    if n=="FerrisErtem1993":
        m=re.match(r"(\d+)mer_A$",nm); return m[1] if m else None
    if n=="Huber1998":
        if re.search(r"gly|g-g",nm.lower()): return "a"
        if not re.search(r"(phe|tyr|ly|lf)",nm.lower()): return None
        z=col or nm.lower(); z=z.replace(" ","")
        if re.search(r"l[fy]-d[fy]\+|ld\+dl|-dy\+dy-ly|lf-df\+",z) : return "b"
        if re.search(r"l[fy]-l[fy]\+|ll\+dd",z): return "a"
        return None
    if n=="Bujdak1994": return nm if nm in("Gly-Gly","Gly-Gly-Gly") else None
    if n=="Rishpon1982": return nm if nm in("adenosine","adenine","AMP","ADP","ATP","Gly-Gly") else None
    if n=="Nooner1977": return "u" if "nident" in nm else nm
    if n=="faisal2005":
        for k,v in (("cyclo","cyclo(Gly-Gly)"),("dkp","cyclo(Gly-Gly)"),("cyc(","cyclo(Gly-Gly)"),("conv","conv"),("ch3nh3","CH3NH3+"),("methylam","CH3NH3+"),("nh4","NH4+"),("ammonium","NH4+"),("formic","formic acid"),("hcooh","formic acid"),("glycolic","glycolic acid"),("acetic","acetic acid"),("ch3cooh","acetic acid"),("carbonic","carbonic acid"),("t-n","TN"),("total nitrogen","TN"),("t-c","TC"),("total carbon","TC"),("nitrogen balance","Nb"),("carbon balance","Cb"),("2peptide","Gly-Gly"),("gly-gly","Gly-Gly")):
            if k in nm.lower(): return v
        return {"Gly":"Gly","pH":"pH"}.get(nm)
def run():
    res=Counter(); per=defaultdict(Counter); bad=Counter(); un=Counter(); cover=defaultdict(list)
    for n in NAMES:
        for d,m,j in answers(n):
            pl=plan_labels(d); got=set()
            for s in j["solutes"]:
                src=(s.get("source") or ""); v=s.get("concentration_value")
                if v is None or "able" not in src or s.get("role")=="initial": continue
                if re.search(r"(?i)caption|footnote|^text|paragraph|\btext\b",src): continue
                lab=s.get("set_label") or ""; lab=lab+" "+pl.get(lab,"") if re.fullmatch(r"S\d+",lab) else lab
                t=dict(label=lab.lower(),sample=(s.get("sample_label") or "").lower(),src=src.lower(),col=(src.lower().split(", column",1)[1] if ", column" in src.lower() else ""))
                try: k=LOC[n](s,t)
                except Exception as e: k=None
                if k=="skip": continue
                c=column(n,s,t)
                if k is None and n=="Eder1994":           # a (cation, conc, time) the table doesn't have
                    alt=[kk for kk,row in C[n].items() if str(kk[3]) in t["sample"] and row.get(c)==v]
                    if alt: per[(n,m)]["mislabelled set"]+=1; bad[("mislabelled set",n,m[:14],c,str(alt[0]),v,"",t["sample"][:26],lab[:60])]+=1; continue
                if k is None or c is None or k not in C[n]:
                    per[(n,m)]["unplaced"]+=1; un[(n,s["name"][:22],lab[:40],t["sample"][:30],src[:40])]+=1; continue
                want=C[n][k].get(c); want=float(want) if want not in(None,"+","-") else want
                ok=isinstance(want,float) and abs(v-want)<=1e-6*abs(want)+1e-300
                if ok: per[(n,m)]["right"]+=1; got.add((k,c)); continue
                where=[(kk,cc) for kk,row in C[n].items() for cc,x in row.items() if x not in(None,"+","-") and abs(float(x)-v)<=1e-6*abs(float(x))]
                kind="wrong row" if any(cc==c for _,cc in where) else "wrong column" if any(kk==k for kk,_ in where) else "elsewhere" if where else "not in table"
                per[(n,m)][kind]+=1; bad[(kind,n,m[:14],c,str(k),v,str(want),t["sample"][:26],src[:60])]+=1
            if got: cover[(n,m)].append(len(got))
    return per,bad,un,cover
if __name__=="__main__":
    per,bad,un,cover=run()
    tot=defaultdict(Counter)
    for (n,m),c in sorted(per.items()): print(f"{n:18}{m[:22]:24}",dict(c)); tot[m[:14]].update(c)
    print({k:dict(v) for k,v in tot.items()})
    print("--bad"); [print(c,k) for k,c in bad.most_common(45)]
    print("--unplaced"); [print(c,k) for k,c in un.most_common(25)]
