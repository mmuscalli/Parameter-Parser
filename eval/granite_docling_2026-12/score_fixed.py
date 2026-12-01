"""Recall of each page's table numbers, right value in the right row and order; extras in the matched rows."""
import re,sys,json
from pathlib import Path
from collections import Counter
sys.path.insert(0,"truth")
from truth import T
def clean(s):
    s=re.sub(r"<!\[CDATA\[(.*?)\]\]>",lambda m:m[1].replace("<"," "),s,flags=re.S)
    s=re.sub(r"<location[^>]*/>|<loc_\d+>","",s)
    for a,b in (("−","-"),("–","-"),("—","-"),("×","x"),("\\times","x"),("·",".")): s=s.replace(a,b)
    s=re.sub(r"dm\s*(<superscript>\s*)?\^?\{?-\s*3","dm",s)
    s=re.sub(r"10\s*<superscript>\s*(-?\s*[\d.]+)\s*</superscript>",lambda m:"10e"+m[1].replace(" ",""),s)
    s=re.sub(r"10\s*\^\s*\{?\s*(-?\s*[\d.]+)\s*\}?",lambda m:"10e"+m[1].replace(" ",""),s)
    s=re.sub(r"(\d+)\s*x\s*10e",r"\1e",s); s=re.sub(r"(?<![\d.])10e(-\d+)\b",r"1e\1",s)
    s=re.sub(r"(\d+)\s*x\s*10\s*-\s*(\d+)",r"\1e-\2",s); s=re.sub(r"(?<![\d.])10\s*-\s*(\d+)\s*M",r"1e-\1",s)
    s=re.sub(r"(?<=\d)\s*(?:[a-c]\)?|\*)(?![A-Za-z\d])"," ",s)
    s=re.sub(r"<superscript>\s*[a-z*]\s*</superscript>","",s)
    return s
NUM=re.compile(r"(?<![A-Za-z_\d.])-?\d+(?:\.\d+)?(?:e-?\d+(?:\.\d+)?)?(?![A-Za-z])")
def cell(c):
    c=clean(c)
    up=re.search(r"(?:\^\s*\{?|<superscript>)\s*\+\s*([\d.]+)",c); lo=re.search(r"(?:_\s*\{?|<subscript>)\s*-\s*([\d.]+)",c)
    if up and lo:
        v=re.search(r"-?\s*\d[\d.]*",c)
        return [v[0].replace(" ",""),up[1],lo[1]]
    flat=re.sub(r"<[^>]+>"," ",c)
    m=re.fullmatch(r"\s*\$?(-?\s*\d[\d.]*)\s*\+\s*([\d.]+)\s*-\s*([\d.]+)\$?\s*",flat)
    if m: return [m[1].replace(" ",""),m[2],m[3]]
    flat=re.sub(r"(?<=\d)-(?=\d)"," ",re.sub(r"e-","E~",flat)).replace("E~","e-")
    return NUM.findall(flat)
def rows(d):
    out=[]
    for t in re.findall(r"<table.*?(?:</table>|$)",d,re.S):
        t=re.sub(r"<caption>.*?</caption>","",t,flags=re.S)
        for r in re.split(r"<nl\s*/>",t):
            cells=re.split(r"<(?:ched|fcel|rhed|ecel|lcel|ucel|xcel|srow|corn)\s*/>",r)
            out.append([n for c in cells for n in cell(c)])
    return [r for r in out if r]
def lcs(a,b):
    L=[[0]*(len(b)+1) for _ in range(len(a)+1)]
    for i in range(len(a)):
        for j in range(len(b)): L[i+1][j+1]=L[i][j]+1 if a[i]==b[j] else max(L[i][j+1],L[i+1][j])
    return L[-1][-1]
def score(name,d):
    R=rows(d); used=set(); hit=0; n=0; bad=[]; last=-1
    for t in T[name]:
        best=max(((lcs(t,r),-abs(len(r)-len(t)),-i) for i,r in enumerate(R) if i not in used),default=(0,0,0))
        n+=len(t); hit+=best[0]
        if best[0]: used.add(-best[2])
        if best[0]<len(t): bad.append((t,R[-best[2]] if best[0] else None))
    return hit,n,bad,len(R)
if __name__=="__main__":
    o=Path(sys.argv[1]); H=N=0
    for f in sorted(o.glob("*.dclg")):
        k=f.stem.removesuffix("_up")
        if k not in T: continue
        h,n,bad,nr=score(k,f.read_text()); j=json.load(open(f.with_suffix(".json"))); H+=h; N+=n
        print(f"{f.stem:22} {h:4}/{n:4} {h/n:6.1%} rows {nr:3} {j['sec']:6}s in {j['in_tok']} out {j['out_tok']} {j['mem_gb']}GB")
        if "-v" in sys.argv:
            for t,r in bad[:6]: print("     want",*t,"\n     got ",*(r or ["-"]))
    print("TOTAL",H,N,f"{H/N:.2%}" if N else "")
