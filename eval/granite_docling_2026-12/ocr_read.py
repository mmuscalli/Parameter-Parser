"""The app's text recognition (ingestion/table_ocr.words, macOS Vision) on the pilot's page images: words grouped into rows
by height (a new row when a word's middle is more than half a line from the row's), left to right; written in the Granite
output format for score_fixed.py. Whole pages, as Granite and Claude got them; free and local."""
import json, statistics, sys, time
from pathlib import Path
from parameter_extractor.ingestion import table_ocr
PILOT = Path(__file__).resolve().parents[3] / "granite_docling_pilot"
PAGES = sorted(p.stem for p in (PILOT / "out/2b_table").glob("*.dclg")) + ["Teng2023_p5_up"]
out = PILOT / "out/vision_ocr"; out.mkdir(exist_ok=True)
for page in PAGES:
    t0 = time.time(); ws = table_ocr.words(PILOT / "pages" / f"{page}.png")
    mid = lambda w: (w.box[1] + w.box[3]) / 2
    h = statistics.median(w.box[3] - w.box[1] for w in ws)
    rows = []
    for w in sorted(ws, key=mid):
        if rows and abs(mid(w) - statistics.mean(mid(x) for x in rows[-1])) <= h / 2: rows[-1].append(w)
        else: rows.append([w])
    d = "<doclang><table>" + "".join("".join("<fcel/>" + w.text for w in sorted(r, key=lambda w: w.box[0])) + "<nl/>"
                                       for r in rows) + "</table></doclang>"
    (out / f"{page}.dclg").write_text(d)
    (out / f"{page}.json").write_text(json.dumps({"sec": round(time.time() - t0, 1), "in_tok": "-", "out_tok": "-", "mem_gb": "-"}))
    print(page, len(ws), "words", len(rows), "rows", flush=True)
