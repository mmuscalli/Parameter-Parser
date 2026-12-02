"""Claude reading the pilot's table pages alone (README, last section). Batch; writes <out>/<model>/<page>.dclg + .json
in the Granite output format so score_fixed.py scores them unchanged. --dry: build the requests, send nothing."""
import base64, json, re, subprocess, sys, time
from pathlib import Path
PILOT = Path(__file__).resolve().parents[3] / "granite_docling_pilot"
PAGES = sorted(p.stem for p in (PILOT / "out/2b_table").glob("*.dclg")) + ["Teng2023_p5_up"]
MODELS = {"sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5"}
PROMPT = ("Write out every table on this page image, and nothing else. Start each table with a line 'TABLE: ' and its "
          "caption. Then one line per table row, header rows included, cells separated by ' | ', an empty cell left "
          "empty. Write every number exactly as printed: signs, decimals, powers of ten as 3x10^-4, an uncertainty "
          "printed above and below a value as 1.23^{+0.04}_{-0.05}, a +/- uncertainty as 1.23 ± 0.04. No other text.")
CAP = 8000
def request(page, model):
    img = base64.b64encode((PILOT / "pages" / f"{page}.png").read_bytes()).decode()
    return {"custom_id": f"{model}__{page}", "params": {"model": MODELS[model], "max_tokens": CAP, "messages": [
        {"role": "user", "content": [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img}},
                                     {"type": "text", "text": PROMPT}]}]}}
def to_dclg(text):
    out, rows = [], None
    for line in text.splitlines():
        if line.startswith("TABLE:"):
            if rows is not None: out.append(rows + "</table>")
            rows = "<table><caption>" + line[6:].strip() + "</caption>"
        elif "|" in line and rows is not None:
            rows += "".join("<fcel/>" + c.strip() for c in line.strip().strip("|").split("|")) + "<nl/>"
    if rows is not None: out.append(rows + "</table>")
    return "<doclang>" + "".join(out) + "</doclang>"
PRICE = {"sonnet": (2.0, 10.0), "haiku": (0.5, 2.5)}       # $ per M tokens; batch is half
if __name__ == "__main__":
    if "--teng" in sys.argv:          # second try of the four teng2023 requests cut at 8,000 (README): a larger cap only
        PAGES, CAP = ["Teng2023_p5_up", "Teng2023_p9_up"], 32000
        for m in MODELS:
            d, keep = PILOT / "out" / f"claude_{m}", PILOT / "out" / f"claude_{m}_cut8000"; keep.mkdir(exist_ok=True)
            for p in PAGES:
                for ext in (".txt", ".dclg", ".json"):
                    if (d / (p + ext)).exists(): (d / (p + ext)).rename(keep / (p + ext))
    reqs = [request(p, m) for m in MODELS for p in PAGES]
    if "--dry" in sys.argv:
        print(len(reqs), "requests", sum(len(json.dumps(r)) for r in reqs) // 1000, "KB"); sys.exit()
    from anthropic import Anthropic
    key = subprocess.run(["security", "find-generic-password", "-s", "parameter-extractor", "-a", "anthropic-api-key",
                          "-w"], capture_output=True, text=True).stdout.strip()
    assert key, "no key"
    client = Anthropic(api_key=key)
    t0 = time.time(); b = client.messages.batches.create(requests=reqs); print("batch", b.id, flush=True)
    while b.processing_status != "ended":
        time.sleep(20); b = client.messages.batches.retrieve(b.id)
    cost = 0.0
    for r in client.messages.batches.results(b.id):
        model, page = r.custom_id.split("__")
        d = PILOT / "out" / f"claude_{model}"; d.mkdir(exist_ok=True)
        if r.result.type != "succeeded": print(r.custom_id, r.result.type); continue
        m = r.result.message; text = "".join(c.text for c in m.content if c.type == "text")
        u = m.usage; c = (u.input_tokens * PRICE[model][0] + u.output_tokens * PRICE[model][1]) / 2e6; cost += c
        (d / f"{page}.txt").write_text(text); (d / f"{page}.dclg").write_text(to_dclg(text))
        (d / f"{page}.json").write_text(json.dumps({"sec": "batch", "in_tok": u.input_tokens, "out_tok": u.output_tokens,
                                                    "mem_gb": "-", "cost_usd": round(c, 5), "stop": m.stop_reason}))
    print("done in %.0f s, $%.4f" % (time.time() - t0, cost))
