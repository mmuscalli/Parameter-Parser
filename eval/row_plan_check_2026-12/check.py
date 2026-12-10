"""A row plan that splits one experiment's sample into a row per product (iqubal2017 on qwen3.8:27b:
'(Gly)2 @ 50 °C', '(Gly)3 @ 50 °C', 'DKP(Gly) @ 50 °C' -- three rows where the experiment is one, the products being
columns). Found from the labels alone: a label part the name rules read as a species, the rest of the label the same
as another sample's in the set. Free; reads saved plans only."""
import json, re, sys
from collections import defaultdict
from parameter_extractor import names

SEP = re.compile(r"\s*(?:@|,(?=\s)|;|\s/\s|\bat\b|\bin\b|–|—|\s-\s)\s*")
NOTE = re.compile(r"\s*\((?:trace|n\.?d\.?|not detected|nd)\)\s*", re.I)


def parts(label: str):
    return [p for p in SEP.split(NOTE.sub(" ", label or "")) if p.strip()]


def species(part: str):
    hit = names.match_species(part.strip())
    return hit[0] if hit else None


def split_sets(plan: dict):
    """[(set label, {condition: [products]})] for the sets whose samples are split by product."""
    out = []
    for s in plan.get("experiment_sets") or plan.get("sets") or []:
        samples = s.get("samples", [])
        groups = defaultdict(set)
        for smp in samples:
            ps = parts(smp.get("sample_label") or smp.get("label") or "")
            hits = [(i, species(p)) for i, p in enumerate(ps)]
            hits = [(i, n) for i, n in hits if n]
            if len(hits) != 1 or len(ps) < 2:
                continue
            i, name = hits[0]
            rest = " | ".join(p.strip().lower() for j, p in enumerate(ps) if j != i)
            groups[(rest, smp.get("duration_hr", smp.get("hr")))].add(name)
        # the species the set says it varies (inputs: Rabinowitz1978's additives, FerrisErtem1993's reactants) are rows
        said = " ".join([s.get("set_label") or s.get("set") or "", s.get("varying_condition_summary") or s.get("varies") or ""])
        named = {species(p) for p in parts(said)} | {species(w) for w in re.split(r"[\s,;()=]+", said) if w}
        low = said.lower()
        split = {k[0]: sorted(v) for k, v in groups.items()
                 if len(v) >= 2 and not any(n in named or n.lower() in low for n in v)}
        # one experiment split by product: the products cross the conditions (3 products x 50 / 90 / 120 C), so at
        # least two different conditions each come with two products or more
        if len(split) >= 2:
            out.append((s.get("set_label") or s.get("set"), split))
    return out


def load(path):
    p = json.load(open(path))
    return p.get("parsed", p)


if __name__ == "__main__":
    import glob, os
    roots = sys.argv[1:] or ["runs", os.path.expanduser("~/Documents/Parameter Extractor")]
    files = [f for r in roots for f in glob.glob(r + "/**/structure_planner.output.json", recursive=True)]
    hits = 0
    for f in sorted(files):
        try:
            found = split_sets(load(f))
        except Exception as e:
            print("unreadable", f, e); continue
        if not found:
            continue
        hits += 1
        rc = os.path.join(os.path.dirname(f), "run_config.json")
        prov = ""
        if os.path.exists(rc):
            c = json.load(open(rc))
            prov = c.get("config", {}).get("provider") or "anthropic"
        print(f"{prov:14} {os.path.relpath(f, os.path.expanduser('~'))}")
        for label, split in found:
            for cond, prods in list(split.items())[:2]:
                print(f"      {label[:50]!r}: {cond!r} -> {prods}")
    print(f"{hits} of {len(files)} plans")


def _without(label: str, i: int) -> str:
    ps = [p.strip() for p in parts(label)]
    return ", ".join(p for j, p in enumerate(ps) if j != i) if len(ps) > 1 and i < len(ps) else label


def _crossed(samples, i: int) -> bool:
    """Leaving out part i, at least two conditions each repeat (the products cross the conditions)."""
    from collections import Counter
    key = lambda smp: smp.get("sample_label") or smp.get("label") or ""
    if any(len(parts(key(smp))) < 2 for smp in samples):
        return False
    counts = Counter((_without(key(smp), i).lower(), smp.get("duration_hr", smp.get("hr"))) for smp in samples)
    return sum(1 for n in counts.values() if n >= 2) >= 2


def merged(plan: dict) -> dict:
    """The plan with split sets merged back: one sample per condition, the product left out of its label (the
    products are the columns the extraction steps fill). Once the plan is caught splitting by product (split_sets),
    every set whose labels have the same layout -- the product in the same place, crossing the conditions -- is
    merged, also where the name rules don't read the products ('DKP(Ala) @ 50 °C', 'Cyc(Gly)2 @ 60 C')."""
    import copy
    from collections import Counter
    plan = copy.deepcopy(plan)
    if not split_sets(plan):
        return plan
    sets = plan.get("experiment_sets") or plan.get("sets") or []
    where = Counter()
    for s in sets:
        for smp in s["samples"]:
            ps = parts(smp.get("sample_label") or smp.get("label") or "")
            where.update(i for i, p in enumerate(ps) if species(p) and len(ps) > 1)
    i = where.most_common(1)[0][0]
    for s in sets:
        if not _crossed(s["samples"], i):
            continue
        keep, seen = [], set()
        for smp in s["samples"]:
            key = "sample_label" if "sample_label" in smp else "label"
            label = _without(smp[key], i)
            k = (label.lower(), smp.get("duration_hr", smp.get("hr")))
            if k not in seen:
                seen.add(k)
                keep.append({**smp, key: label})
        s["samples"] = keep
    return plan
