"""Trusted cells {row key: {column: value}} and, per paper, where an answer's value says it comes from (row key, column)."""
import re,sys,os
sys.path.insert(0,os.path.abspath("../../../granite_docling_pilot/truth"))
from truth import T
f=lambda r:[float(x) if x!="10e0.55" else None for x in r]
def num(s,pat):
    m=re.search(pat,s); return float(m[1]) if m else None
C={}
# Eder1994 T1 / T2: (cation, conc, temp, time)
e=T["Eder1994_p3"]; L=[("na",3.33,81)]*3+[("na",5.0,82)]*3+[("k",3.33,85)]*3+[("k",5.0,90)]*3
R=[("nh4",3.0,89)]*4+[("nh4",5.0,87)]*4+[("cs",3.0,80)]*4
C["Eder1994"]={}
for r,a,b in zip(e,L,R):
    r=f(r); C["Eder1994"][a+(r[0],)]={"Gly-Gly":r[1],"Gly-Gly-Gly":r[2]}; C["Eder1994"][b+(r[3],)]={"Gly-Gly":r[4],"Gly-Gly-Gly":r[5]}
e=T["Eder1994_p4"][:9]; L=[("mg",1.67,83)]*3+[("ca",1.67,85)]*3+[("ba",1.67,80)]*3; R=[("ca",1.5,89)]*3+[("ca",2.5,80)]*3+[("ca",2.5,87)]*3
for r,a,b in zip(e,L,R):
    r=f(r); C["Eder1994"][a+(r[0],)]={"Gly-Gly":r[1]}; C["Eder1994"][b+(r[2],)]={"Gly-Gly":r[3]}
def loc_eder(s,t):
    lab=t["label"]; m=re.search(r"\b(na|k|nh4|cs|mg|ca|ba)\s*(?:2?\+|[²]?⁺|cl)",lab); 
    tm=num(t["sample"],r"([\d.]+)\s*h") or num(t["sample"],r"=\s*([\d.]+)") or num(t["src"],r"row ([\d.]+)")
    tp=num(lab,r"(\d\d)\s*°?\s*c\b"); 
    cands=[k for k in C["Eder1994"] if tm is not None and abs(k[3]-tm)<.01 and (not m or k[0]==m[1]) and (tp is None or k[2]==tp)]
    cn=num(lab,r"(\d\.\d+)\s*(?:m\b|mol)"); cands=[k for k in cands if cn is None or abs(k[1]-cn)<.01] or cands
    return cands[0] if len(cands)==1 else None
# Schwendinger T1
g=T["Schwendinger1991_p4"]; cols=["pg","pa","Gly","Gly-Gly","Gly-Ala","Ala","Ala-Gly","Ala-Ala","x"]
C["Schwendinger1991"]={((78,75,85)[i//3],f(r)[0]):dict(zip(cols,f(r)[1:])) for i,r in enumerate(g)}
def loc_schw(s,t):
    tp=num(t["label"],r"(\d\d)\s*°?\s*c\b"); tm=num(t["sample"],r"(\d{3})\s*h") or num(t["sample"],r"(\d{3})") or num(t["src"],r"row (\d{3})\b")
    ks=[k for k in C["Schwendinger1991"] if k[1]==tm and (tp is None or k[0]==tp)]
    if len(ks)>1 and "dl" in t["label"]: ks=[k for k in ks if k[0]==85]
    return ks[0] if len(ks)==1 else None
# Rabinowitz T1
r=T["Rabinowitz1978_p2"]
C["Rabinowitz1978"]={k:{"Gly-Gly":f(x)[-2],"conc":f(x)[-4] if k!="tri" else 0.1,"pp":f(x)[-1]} for k,x in zip(["2","3","5.5","11.5","18","26","tri"],r[:7])}
def loc_rab(s,t):
    if "table 1" not in t["src"]: return "skip"
    z=t["src"].split("row",1)[-1]+" "+t["sample"]
    if re.search("trimeta",z): return "tri"
    m=re.search(r"\b(11\.5|5\.5|18|26|2|3)\b",z.split(", column")[0]); return m[1] if m else None
# Cleaves T1
c=T["Cleaves2008_p10"]; rn=["Gly","Gly-Gly","Gly-Gly-Gly","(Gly)4","(Gly)5","(Gly)6","(Gly)7"]
C["Cleaves2008"]={k:{n:float(c[i][j]) for i,n in enumerate(rn)} for j,k in enumerate([(25,4),(25,9),(300,4),(300,9)])}
def loc_cleaves(s,t):
    z=t["label"]+" "+t["sample"]+" "+t["src"]; z=z.replace("−","-").replace("×","x")
    tp=300 if re.search(r"\b300\s*°?\s*c",z) else 25 if re.search(r"\b25\s*°?\s*c",z) else None
    hi=bool(re.search(r"3\s*x\s*10\s*\^?-?4|3e-4|3x10",z)); lo=bool(re.search(r"(?<![x\d])\s*10\s*\^?-9|1e-9",z))
    return (tp,4) if tp and hi and not lo else (tp,9) if tp and lo and not hi else None
# FerrisErtem I / II: oligomer length -> value
a=T["FerrisErtem1993_p3"]; k1=["ImpA","9:1 pp","4:1 pp","1:1 pp","p2","p3","pipes","water"]
k2=[("na",0),("li",0),("nh4",0),("ca",0),("mg",0),("na",1),("li",1),("nh4",1),("ca",1),("mg",1),("uo2",1)]
C["FerrisErtem1993"]={("I",k):{str(i+1):float(v) for i,v in enumerate(x)} for k,x in zip(k1,a[:8])}
C["FerrisErtem1993"].update({("II",)+k:{str(i+1):float(v) for i,v in enumerate(x)} for k,x in zip(k2,a[8:])})
def loc_fer(s,t):
    m=re.search(r"table (iii|iv|ii|i|v)\b",t["src"])
    if not m or m[1] not in("i","ii"): return "skip"
    z=t["sample"]+" | "+t["src"].split(", column")[0]
    if m[1]=="ii":
        cat=re.search(r"\b(na|li|nh4|ca|mg|uo2)",t["sample"]+" "+z); 
        return ("II",cat[1],1 if re.search(r"9:1",z) else 0) if cat else None
    q=z+" "+t["label"]
    if re.search(r"\bp2a",z): return("I","p2")
    if re.search(r"\bp3a",z): return("I","p3")
    if "4:1" in z: return("I","4:1 pp")
    if "1:1" in z and "9:1" not in z: return("I","1:1 pp")
    if "9:1" in z:
        if re.search(r"pipes|\(b\)|footnote b|ppab|ppa b|ppa\^b",z): return("I","pipes")
        if re.search(r"\bwater|\(c\)|footnote c|ppac|ppa c|ppa\^c",z): return("I","water")
        if re.search(r"pipes",t["label"]): return("I","pipes")
        if re.search(r"in water|water \(table",t["label"]): return("I","water")
        return("I","9:1 pp")
    return("I","ImpA")
# Huber T1
C["Huber1998"]={}
for x in T["Huber1998_p2"]:
    v=f(x); run=int(v[0])
    if run<=12: C["Huber1998"][(run,1)]={"a":v[3],"b":v[4]}
    elif run<=24:
        C["Huber1998"][(run,1)]={"a":v[5],"b":v[7]}; C["Huber1998"][(run,4)]={"a":v[6],"b":v[8]}
    else: C["Huber1998"][(run,1)]={"a":v[3]}
def loc_hub(s,t):
    run=num(t["sample"],r"(?:run|^)\s*(\d+)") or num(t["src"],r"row (\d+)")
    if not run: return None
    run=int(run); z=t["sample"]+" "+t["src"]
    d=4 if run in range(13,25) and re.search(r"\b4\s*-?d|day 4|4 day|parenthes(?!es\))",t["sample"]+" ") else 1
    if run in range(13,25) and not re.search(r"\b[14]\s*-?\s*d|day\s*[14]",z): return None
    return (run,d)
# Bujdak T1 a / b: (part, c, time)
C["Bujdak1994"]={}
b=T["Bujdak1994_p3"]; times=["1d","2d","3d","4d","5d","2w","3w","4w"]
raw={"a":["+/- -/- +/- +/- .005/-","+/- +/- .008/- .006/- .028/+","+/- +/- .014/- .014/- .048/+","+/- +/- .016/- .018/+ .045/.006","+/- .008/- .032/- .029/+ .082/.010",".003/- .015/.002 .034/.003 .094/+ .849/+",".008/- .023/.002 .081/.007 .159/+ 1.499/+",".009/- .022/.002 .040/.004 .212/.009 1.507/+"],
"b":["+/- -/- +/- +/- .001/-","+/- +/- .032/- .013/- .006/+","+/- +/- .054/- .028/- .010/+","+/- +/- .062/- .036/+ .010/.001","+/- .076/- .130/- .057/+ .017/.002",".050/- .153/.032 .134/.020 .188/+ .170/+",".160/- .234/.026 .323/.040 .318/+ .300/+",".180/- .219/.029 .161/.023 .425/.025 .301/+"]}
for part,rows in raw.items():
    for tm,row in zip(times,rows):
        for c0,cell in zip((10,20,50,100,1000),row.split()):
            p,q=cell.split("/"); C["Bujdak1994"][(part,c0,tm)]={"Gly-Gly":p,"Gly-Gly-Gly":q}
flat=[x for p in"ab" for tm in times for c0 in(10,20,50,100,1000) for x in C["Bujdak1994"][(p,c0,tm)].values() if x not in"+-"]
assert [float(x) for x in flat]==[float(x) for i,r0 in enumerate(b) for x in r0[1:]],"Bujdak re-entry disagrees with the first transcription"
def loc_buj(s,t):
    if not re.search(r"table 1\s*[ab(,]|table 1\b",t["src"]) or re.search(r"table [234]",t["src"]): return "skip"
    if re.search(r"digly[ /]|camm|added|resupply|\bfed\b",re.sub(r"digly/trigly|water added","",t["label"])) : return "skip"
    z=t["sample"]; u=s.get("concentration_unit_raw") or ""
    part="b" if "%" in u else "a"
    m=re.search(r"(\d)\s*(d|day|w|week|wk)",z); tm=m and m[1]+m[2][0]
    if not tm:
        m=re.search(r"cycle (\d)",z); tm=m and m[1]+"d"
    lab=t["label"]; c0=None
    m=re.search(r"\b(10|20|50|100|1000)\s*(?:mmol|mm\b|µmol)",lab)
    if m: c0=int(m[1])
    else:
        m=re.search(r"\b(0\.01|0\.02|0\.05|0\.1|1(?:\.0)?)\s*m\b",lab); c0=m and int(round(float(m[1])*1000))
    return (part,c0,tm) if tm and c0 else None
# Rishpon T3
k=[("","") ,("","zn"),("","mg"),("ka",""),("ka","zn"),("ka","mg"),("na-m",""),("zn-m","zn"),("mg-m","mg")]
cols=["adenosine","adenine","AMP","ADP","ATP","Gly-Gly"]
rr=T["Rishpon1982_p5"]; full=[f(x) for x in rr]; full[5]=[None,None]+full[5]; full[6]=full[6]+[None]
C["Rishpon1982"]={a:dict(zip(cols,v)) for a,v in zip(k,full)}
def loc_ris(s,t):
    if "table 3" not in t["src"]: return "skip"
    z=t["sample"].replace("kaolinite","ka").replace("_",""); y=z+" "+t["src"].split("row",1)[-1].split(", column")[0]
    clay="na-m" if "na-m" in y else "zn-m" if "zn-m" in y else "mg-m" if "mg-m" in y else "ka" if re.search(r"\bka\b",y) else ""
    if clay in("na-m",): return (clay,"")
    if clay=="zn-m": return(clay,"zn")
    if clay=="mg-m": return(clay,"mg")
    zz=re.sub(r"no (zn/mg|metal|zn|mg)(/mg)?","",z)
    met="zn" if "zn" in zz else "mg" if "mg" in zz else ""
    return (clay,met)
# Nooner T2
C["Nooner1977"]={"a":{"Phe":73.5,"Phe-Phe":19.5,"Phe-Phe-Phe":3.6,"u":3.5},"b":{"Phe":85.0,"Phe-Phe":8.5,"u":6.5},"c":{"Phe":100.},"d":{"Phe":100.},"e":{"Phe":100.},"f":{"Phe":64.0,"Phe-Phe":22.0,"Phe-Phe-Phe":7.1,"u":16.6}}
def loc_noo(s,t):
    m=re.search(r"reaction ([a-f])\b",t["sample"]) or re.search(r"row (?:reaction )?([a-f])\b",t["src"]); return m[1] if m else None
# faisal T1
fa=[]
cf=["temp","time","Gly-Gly","conv","cyclo(Gly-Gly)","Gly","NH4+","CH3NH3+","formic acid","glycolic acid","acetic acid","carbonic acid","TN","TC","Nb","Cb","pH"]
FTXT=T["faisal2005_p3"]
C["faisal2005"]={(int(float(r[0])),float(r[1])):r for r in FTXT}
def loc_fai(s,t):
    tp=num(t["label"]+" "+t["src"],r"(240|260|280|300)"); tp=tp or num(t["sample"],r"(240|260|280|300)\s*°")
    tm=num(t["sample"],r"([\d.]+)\s*s") or num(t["src"],r"/ ?([\d.]+)")
    return (int(tp),tm) if tp and tm else None
LOC={"Eder1994":loc_eder,"Schwendinger1991":loc_schw,"Rabinowitz1978":loc_rab,"Cleaves2008":loc_cleaves,"FerrisErtem1993":loc_fer,"Huber1998":loc_hub,"Bujdak1994":loc_buj,"Rishpon1982":loc_ris,"Nooner1977":loc_noo,"faisal2005":loc_fai}
