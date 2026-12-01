import json,glob,os
NAMES=["Eder1994","Schwendinger1991","Rabinowitz1978","Cleaves2008","FerrisErtem1993","Huber1998","Bujdak1994","Rishpon1982","Nooner1977","faisal2005"]
def answers(n):
    """{distinct chemistry answer: (folder, model)} -- the newest folder of each."""
    out={}
    for d in sorted(glob.glob(os.path.expanduser(f"~/Documents/Parameter Extractor/**/{n}_2026*"),recursive=True),key=os.path.getmtime):
        f=d+"/chemistry.output.json"
        if not os.path.exists(f): continue
        raw=open(f).read()
        try: m=str(json.load(open(d+"/chemistry.audit.json")).get("model"))
        except Exception: m="?"
        out[raw]=(d,m)
    return [(d,m,json.loads(r)) for r,(d,m) in out.items()]
