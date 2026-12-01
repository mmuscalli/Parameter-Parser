"""Granite's tables as the second reading for the saved local-model runs of teng2023 (scripts/table_crosscheck_proto.py's
check and truth: the Exoplanet Archive comparison), beside the PDF text layer and the arXiv text. Free."""
import re,sys,json,glob
from pathlib import Path
from collections import Counter
R=Path(__file__).resolve().parents[2]; sys.path[:0]=[str(R/"scripts"),str(R/"src")]
import table_crosscheck_proto as X
from parameter_extractor.ingestion.table_grid import Grid
P=R.parent/"granite_docling_pilot/out"
E=re.compile(r"^(-?\d[\d.]*)\s*\+\s*([\d.]+)\s*-\s*([\d.]+)$")
def cell(c):
    c=re.sub(r"<!\[CDATA\[(.*?)\]\]>",r"\1",c,flags=re.S); c=re.sub(r"<[^>]+>","",c).replace("−","-").replace("–","-").strip()
    m=E.match(c); return f"{m[1]}^{{+{m[2]}}}_{{-{m[3]}}}" if m else c
def granite(folder,pages):
    out=[]
    for f in pages:
        for t in re.findall(r"<table.*?(?:</table>|$)",(P/folder/f"{f}.dclg").read_text(),re.S):
            t=re.sub(r"<caption>.*?</caption>","",t,flags=re.S)
            rows=[[cell(c) for c in re.split(r"<(?:ched|fcel|rhed|ecel|lcel|ucel|xcel|srow|corn)\s*/>",r)[1:]] for r in re.split(r"<nl\s*/>",t)]
            n={"Teng2023_p5_up":1,"Teng2023_p7":2,"Teng2023_p9_up":3,"Teng2023_p27":4,"Teng2023_p9__crop220":3}[f]
            out.append(Grid(f"D{len(out)+1}",f"Table {n}","","",[r for r in rows if any(r)]))
    return out
RUNS=[R/p for p in("runs/local_models/teng2023_qwen3.8-27b_20261110-sample","runs/local_models/teng2023_qwen3.8-27b_20261111-modes","runs/local_models/e1_teng/teng2023_20261111-190032","runs/local_models/e2_teng_nothink/teng2023_20261111-193923")]
pdf=R.parent/"Paper Files/Paper Lists/Teng2023/teng2023.pdf"
S={"Granite 2B page":granite("2b_teng",["Teng2023_p5_up","Teng2023_p7","Teng2023_p9_up","Teng2023_p27"]),
   "PDF text layer":X.pdf_second_reading(pdf,X.find_tables_of(pdf)),"arXiv":X.arxiv_second_reading("2308.05343")}
S["Granite, p9 cropped"]=[g for g in S["Granite 2B page"] if g.table_id!="Table 3"]+granite("2b_variants",["Teng2023_p9__crop220"])
S["PDF text layer + Granite (both)"]=None
def verdicts(run,g): return [X.check(g,rl,v,ep,em,(re.match(r"\s*(Table\s+[A-Z]?\d+)",src,re.I) or [None,""])[1].title()) for st,rl,sa,col,v,ep,em,src in X.items(run)]
tot={k:Counter() for k in S}
for run in RUNS:
    t=X.truth(run); it=list(X.items(run)); V={k:verdicts(run,g) for k,g in S.items() if g}
    a,b=V["PDF text layer"],V["Granite 2B page"]
    V["PDF text layer + Granite (both)"]=[("disagree","") if p[0]=="disagree" and q[0]=="disagree" else ("agree","") if "agree" in(p[0],q[0]) else (p[0] or q[0],"") for p,q in zip(a,b)]
    for k in S:
        c=tot[k]
        for (st,rl,sa,col,v,ep,em,src),(vd,_) in zip(it,V[k]):
            cols=[col]+([col+"err1"] if ep else [])+([col+"err2"] if em else [])
            s={t.get((X._norm(sa.split("[")[0]),x)) for x in cols}-{None}; s="wrong" if "wrong" in s else "right" if s=={"right"} else ""
            c["items"]+=1; c["checked"]+=vd is not None
            if s and vd is not None: c[s]+=1; c[s+" flagged"]+=vd=="disagree"; c[s+" notfound"]+=vd=="not found"
for k,c in tot.items(): print(f"{k:34} row found {c['checked']}/{c['items']}  known wrong flagged {c['wrong flagged']}/{c['wrong']}  right flagged {c['right flagged']}/{c['right']} ({c['right flagged']/max(1,c['right']):.1%})  right, value not in row {c['right notfound']}")
# If a local model were given Granite's table instead of reading the images: the row values it would see, against arXiv
def lookup(grids,rl,v,ep,em,table):
    return X.check(grids,rl,v,ep,em,table)
c=Counter()
for run in RUNS:
    for st,rl,sa,col,v,ep,em,src in X.items(run):
        m=re.match(r"\s*(Table\s+[A-Z]?\d+)",src,re.I); tb=m[1].title() if m else ""
        a=X.check(S["arXiv"],rl,v,ep,em,tb)[0]
        if a=="disagree": c["qwen wrong uncertainty (arXiv)"]+=1
        if a=="agree": c["qwen right (arXiv)"]+=1
g3={X._norm(r[0]):r for g in S["Granite, p9 cropped"] if g.table_id=="Table 3" for r in g.rows}
def toks(r): return [x for c0 in r[1:] for x in re.findall(r"-?\d[\d.]*",c0)]
import sys as _s; _s.path.insert(0,str(R.parent/"granite_docling_pilot"))
print(dict(c))
# per cell with an uncertainty, Tables 1 and 3: value and both uncertainties all right, against the arXiv LaTeX
from parameter_extractor.ingestion.table_grid import cell_value
def cv(c):
    v=cell_value(re.sub(r"(?<![_^])\{([-+]?[\d.]+)\}",r"\1",c)); return (v.value,v.err_plus,v.err_minus)
def rowsof(grids,n):
    out={}
    for g in grids:
        if g.table_id!=f"Table {n}": continue
        for r in g.rows:
            if r and r[0].strip(): out.setdefault(X._norm(re.sub(r"\\(?:epsilon|rm|omicron)","",r[0]) if 0 else r[0]),[]).append([cv(t) for c in r[1:] for t in X._tokens(c)])
    return {k:[x for l in v for x in l] for k,v in out.items()}
ax={}
for g in S["arXiv"]:
    for r in g.rows:
        if r and any("^{+" in c for c in r): ax.setdefault(len(r),[]).append(r)
TR=[r for n,rs in ax.items() for r in rs]
for name in("Granite 2B page","Granite, p9 cropped","PDF text layer"):
    for n in(1,3):
        G=rowsof(S[name],n); ok=tot2=miss=0
        for r in TR:
            k=X._norm(r[0])
            if k not in G: 
                continue
            want=[cv(c) for c in r[1:] if "^{+" in c]
            is3=" b" in r[0] or " c" in r[0]
            if (n==3)!=bool(re.search(r" [bc]$",r[0].strip())): continue
            for w in want:
                tot2+=1; ok+=any(all(X._close(a,b) if b else not a for a,b in zip(x,w)) for x in G[k])
        print(f"{name:24} Table {n}: cells right {ok}/{tot2} ({1-ok/max(1,tot2):.1%} wrong)")
