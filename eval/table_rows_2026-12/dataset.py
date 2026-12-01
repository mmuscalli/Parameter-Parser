"""Dataset rows: which table row holds the row's value(s), and do the row's conditions match it?"""
import csv,glob,re
from collections import Counter,defaultdict
import check; from load import *; from cells import C,T,f
SALT={"na":"NaCl","k":"KCl","nh4":"NH4Cl","cs":"CsCl","mg":"MgCl2","ca":"CaCl2","ba":"BaCl2"}
def F(r,k):
    try: return float(r.get(k) or "")
    except ValueError: return None
eq=lambda a,b,tol=.011: a is not None and b is not None and abs(a-b)<=tol*abs(b)+1e-12
def eder(r):
    g,g3=F(r,"sampled_Gly-Gly_aq_%yield"),F(r,"sampled_Gly-Gly-Gly_aq_%yield")
    if g is None: return None
    ks=[k for k,v in C["Eder1994"].items() if eq(g,v["Gly-Gly"],1e-6) and (g3 is None or "Gly-Gly-Gly" not in v or eq(g3,v["Gly-Gly-Gly"],1e-6))]
    def ok(k):
        bad=[]
        if not eq(F(r,"duration_hr"),k[3]): bad.append(f"time {r.get('duration_hr')} not {k[3]}")
        if not eq(F(r,"initial_temperature_C"),k[2]): bad.append(f"temp {r.get('initial_temperature_C')} not {k[2]}")
        salts={a:F(r,f"initial_{SALT[a]}_aq_mM") for a in SALT if F(r,f"initial_{SALT[a]}_aq_mM")}
        ion=r.get(f"initial_{k[0].replace('nh4','NH4').capitalize() if k[0]!='nh4' else 'NH4'}+_aq_mM")
        if not salts and not ion: bad.append("no salt recorded")
        elif salts and not (eq(salts.get(k[0]),k[1]*1000)): bad.append(f"salt {salts} not {k[0]} {k[1]}")
        return bad
    return ks,ok
def schw(r):
    v={c:F(r,f"sampled_{c}_aq_%yield") for c in("Gly-Gly","Gly-Ala","Ala-Gly","Ala-Ala")}
    v={c:x for c,x in v.items() if x is not None}
    if len(v)<3: return None
    ks=[k for k,x in C["Schwendinger1991"].items() if all(eq(v[c],x[c],1e-6) for c in v)]
    return ks,lambda k:[b for b in (None if eq(F(r,"duration_hr"),k[1]) else f"time {r.get('duration_hr')} not {k[1]}",None if eq(F(r,"initial_temperature_C"),k[0]) else f"temp {r.get('initial_temperature_C')} not {k[0]}") if b]
def fais(r):
    v={c:F(r,f"sampled_{n}_aq_mM") for c,n in(("Gly","Gly"),("Gly-Gly","Gly-Gly"),("NH4+","NH4+"),("carbonic acid","carbonic_acid"))}
    v={c:x for c,x in v.items() if x is not None and x>0}
    if len(v)<3: return None
    ks=[k for k,x in C["faisal2005"].items() if all(x[c] is not None and eq(v[c],x[c],1e-6) for c in v)]
    def ok(k):
        t=F(r,"residence_time_hr") or F(r,"duration_hr")
        return [b for b in (None if eq(t,k[1]/3600) else f"time {t} h not {k[1]} s",None if eq(F(r,"initial_temperature_C"),k[0]) or eq(F(r,"sampled_temperature_C"),k[0]) else f"temp {r.get('initial_temperature_C')} not {k[0]}") if b]
    return ks,ok
HP={int(float(x[0])):f(x) for x in T["Huber1998_p2"]}
def hub(r):
    v=[F(r,k) for k in r if re.match(r"sampled_(Phe|Tyr|Gly)[^_]*-(Phe|Tyr|Gly)[^_]*_aq_mM$",k) and F(r,k)]
    if not v: return None
    kind="Phe" if F(r,"initial_Phe_aq_mM") or F(r,"sampled_Phe-Phe_aq_mM") else "Gly" if F(r,"sampled_Gly-Gly_aq_mM") else "Tyr"
    rng={"Phe":range(1,13),"Gly":range(25,35),"Tyr":range(13,25)}[kind]
    ks=[k for k,x in C["Huber1998"].items() if k[0] in rng and all(any(eq(y*10,z,1e-4) for z in x.values()) for y in v)]
    def ok(k):
        h=HP[k[0]]; p=h[2] if k[0]<=12 or k[0]>=25 else (h[3] if k[1]==1 else h[4])
        d=h[1] if k[0]<=12 or k[0]>=25 else k[1]; pv=[x for x in(F(r,"sampled_pH"),F(r,"initial_pH")) if x is not None]
        return [b for b in (None if not pv or any(eq(x,p,1e-6) for x in pv) else f"pH {pv} not {p}","no pH" if not pv else None,None if eq(F(r,"duration_hr"),24*d) else f"time {r.get('duration_hr')} not {24*d}") if b]
    return ks,ok
def buj(r):
    v={c:F(r,f"sampled_{c}_aq_%yield") for c in("Gly-Gly","Gly-Gly-Gly")}; v={c:x for c,x in v.items() if x}
    if not v or not F(r,"initial_Gly_aq_mM"): return None
    ks=[k for k,x in C["Bujdak1994"].items() if k[0]=="b" and all(x[c] not in "+-" and eq(v[c],float(x[c]),1e-6) for c in v)]
    if not ks: return None                          # Table 2 rows, other clay
    hrs=lambda t: int(t[0])*(24 if t[1]=="d" else 168)
    return ks,lambda k:[b for b in (None if eq(F(r,"initial_Gly_aq_mM"),k[1]) else f"Gly {r['initial_Gly_aq_mM']} not {k[1]}",None if eq(F(r,"duration_hr"),hrs(k[2])) else f"time {r.get('duration_hr')} not {k[2]}") if b]
FN={"Eder1994":eder,"Schwendinger1991":schw,"faisal2005":fais,"Huber1998":hub,"Bujdak1994":buj}

def kind(b):
    miss=[x for x in b if x in("no salt recorded","no pH") or re.search(r"(time|temp) (None )?(h )?not|(time|temp)  not|Gly  not",x)]
    return "condition missing" if len(miss)==len(b) else "contradicts"
tot=defaultdict(Counter); bad=defaultdict(list); miss=Counter()
for n,fn in FN.items():
    for d,m,j in answers(n):
        fs=glob.glob(d+"/*_extracted.csv")
        if not fs: continue
        for r in csv.DictReader(open(fs[0])):
            x=fn(r)
            if x is None: continue
            ks,ok=x
            if not ks: tot[(n,m[:14])]["values not in the table (figure rows etc.)"]+=1; continue
            b=min((ok(k) for k in ks),key=len); t="ok" if not b else kind(b); tot[(n,m[:14])][t]+=1
            if t=="contradicts": bad[(n,m[:10],d.split("Extractor/")[1][:60])].append((r["full_id"],"; ".join(b)[:100],ks[0]))
            elif b: miss[(n,m[:10],b[0][:24],d.split("Extractor/")[1][:34])]+=1
for k,v in sorted(tot.items()): print(k,dict(v))
print("--contradicting")
for k,v in bad.items(): print(k,len(v)); [print("     ",x) for x in v[:7]]
print("--missing"); [print(c,k) for k,c in miss.most_common(12)]
