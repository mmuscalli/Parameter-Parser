import sys; sys.path.insert(0,"../extraction_pipeline/eval/granite_docling_2026-12"); sys.argv=["x"]
import score_fixed as S
from pathlib import Path
for o in ["claude_sonnet","claude_haiku","2b_table","2b_fresh"]:
    for p in ["Teng2023_p5_up","Teng2023_p9_up"]:
        f=Path("out")/o/(p+".dclg")
        if not f.exists(): continue
        k=p.removesuffix("_up"); R=S.rows(f.read_text()); used=set(); hit=n=rows=0; diffs=[]
        for t in S.T[k]:
            best=max(((S.lcs(t,r),-abs(len(r)-len(t)),-i) for i,r in enumerate(R) if i not in used),default=(0,0,0))
            if best[0]>=min(5,len(t)):
                used.add(-best[2]); rows+=1; n+=len(t); hit+=best[0]
                if best[0]<len(t) and len(R[-best[2]])>=len(t): diffs.append((t,R[-best[2]]))
        print(f"{o:14} {k:12} truth rows {len(S.T[k]):3} written {rows:3}  numbers right {hit}/{n} ({hit/max(n,1):.1%})  full rows with a difference {len(diffs)}")
