"""
Runs a reference paper on a local model server and compares the result with the reference (W6, 2026-11-11; replaces
the one-off scripts in runs/local_models/). The checklist in docs/local_model_notes.md uses it.

    python scripts/check_local_model.py qwen3.8:27b                          # eder1994, context 131072
    python scripts/check_local_model.py gemma4:31b --context 81920 --paper teng2023
    python scripts/check_local_model.py --score RUN_DIR                      # compare a finished run, no server
    python scripts/check_local_model.py gemma3:12b --retry RUN_DIR --step chemistry --context 32768
                                     # ask one step of a finished run again (this model / settings), reuse the rest

--retry: the run is resumed (resume.py) from a copy of its folder without that step's saved answer, so only that step
is asked -- minutes instead of a whole run -- with the old run's settings for everything else; the new run is scored.

Papers:
  eder1994  prebiotic pack (~5-7 min on a 27B model): scored against runs/reference/eder1994/expected_extracted.csv
            (share of the reference's cells reproduced, as scripts/eval_references.py --score).
  teng2023  exoplanets (~35 min): the archive check runs against the archive snapshot saved with the Claude run
            (runs/teng2023_auto/archive_rows.json), so no network is needed; prints matches / differs / missing.

The server address and kind come from the app's own local model settings (Settings > Model provider), unless --url /
--kind are given. One model does every step. No PubChem, no remembered variables (like the references). Output goes to
runs/local_models/ (local, never pushed) unless --out says otherwise. Runs cost nothing, but need the server running.
"""
import argparse
import json
import os
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("PARAMETER_EXTRACTOR_NO_KEYCHAIN", "1")

PAPERS_DIR = ROOT.parent / "Paper Files"
PAPERS = {
    "eder1994": {"pack": "prebiotic_chemistry", "pdf": PAPERS_DIR / "Paper Lists/Initial Easy Papers/Eder1994/eder1994.pdf",
                 "online_checks": False},
    "teng2023": {"pack": "exoplanets", "pdf": PAPERS_DIR / "Paper Lists/Teng2023/teng2023.pdf", "online_checks": True},
}
EXPECTED_EDER = ROOT / "runs" / "reference" / "eder1994" / "expected_extracted.csv"
ARCHIVE_SNAPSHOT = ROOT / "runs" / "teng2023_auto" / "archive_rows.json"


def archive_totals(validation_json: Path) -> Counter:
    """Totals of an archive_validation.json, split by whether the row is the solution the archive took."""
    c = Counter()
    for r in json.loads(validation_json.read_text()):
        if r.get("status") != "compared":
            c["rows not compared"] += 1
            continue
        side = "other-solution rows" if r.get("archive_solution") else "adopted rows"
        c[side] += 1
        for k in ("matches", "differs", "minor", "not_extracted"):
            v = r.get(k)
            c[f"{side}: {k}"] += len(v) if isinstance(v, (list, dict)) else (v or 0)
    return c


def _timing(run_dir: Path, stage: str) -> dict:
    """The server's own timings of a step (load / prompt_eval = reading / eval = writing, seconds), from its audit."""
    try:
        return json.loads((run_dir / f"{stage}.audit.json").read_text()).get("server_timing") or {}
    except (OSError, ValueError):
        return {}


def _steps(run_dir: Path) -> str:
    s = json.loads((run_dir / "run_summary.json").read_text())
    lines = [f"  {'step':28} {'in':>8} {'out':>7} {'seconds':>8} {'reading':>8} {'writing':>8} {'loading':>8} "
             f"{'priming':>8}"]
    for u in s.get("usage", []):
        t = _timing(run_dir, u["stage"])
        extra = (f" {t.get('prompt_eval', 0):8.0f} {t.get('eval', 0):8.0f} {t.get('load', 0):8.1f}"
                 + (f" {t['priming']:8.1f}" if t.get("priming") is not None else "") if t else "")
        lines.append(f"  {u['stage']:28} {u.get('input_tokens', 0):8,} {u.get('output_tokens', 0):7,} "
                     f"{u.get('elapsed_sec', 0):8.0f}{extra}")
    lines.append(f"  {'total':28} {s.get('input_tokens', 0):8,} {s.get('output_tokens', 0):7,}")
    try:
        took = datetime.fromisoformat(s["finished"]) - datetime.fromisoformat(s["started"])
        lines.append(f"  whole paper: {took.total_seconds() / 60:.1f} min")
    except (KeyError, ValueError, TypeError):
        pass
    return "\n".join(lines)


def compare(run_dir: Path) -> None:
    """Print the step table and the comparison with the reference for a finished run folder."""
    run_dir = Path(run_dir)
    print(f"\n{run_dir}\n{_steps(run_dir)}\n")
    validation = run_dir / "archive_validation.json"
    if validation.is_file():
        c = archive_totals(validation)
        print(f"  archive (adopted rows): {c['adopted rows: matches']:,} match, {c['adopted rows: differs']:,} differ, "
              f"{c['adopted rows: minor']:,} minor, {c['adopted rows: not_extracted']:,} not extracted "
              f"({c['adopted rows']} rows; Claude Standard: 2,132 match, 0 differ, 27 not extracted)")
        for k in sorted(c):
            print(f"  {c[k]:6,}  {k}")
        return
    from eval_references import score
    got = next((p for p in run_dir.glob("*_extracted.csv")), None)
    r = score(EXPECTED_EDER, got)
    print(f"  {r['rows_got']} / {r['rows_ref']} rows; {r['matched']} / {r['cells']} reference cells "
          f"({100 * r['accuracy']:.1f}%)")
    missed = Counter(col for _, col, _, _ in r["misses"])
    for col, n in missed.most_common(15):
        print(f"  missed {n:4}  {col}")
    if len(missed) > 15:
        print(f"  ... and {len(missed) - 15} more columns")


def run(paper: str, model: str, context: int, vision: bool, out: Path, url: str = None, kind: str = None,
        thinking: str = "model", step_reasoning: dict = None, step_models: dict = None,
        step_caps: dict = None, model_settings: dict = None, temperature: float = None) -> Path:
    from parameter_extractor import local_models
    from parameter_extractor.config.run_config import RunConfig
    from parameter_extractor.pipeline import run_pipeline
    from parameter_extractor.validation import exoplanet_archive

    saved = local_models.load()
    local = {"kind": kind or saved.kind, "url": url or saved.url, "timeout_sec": saved.timeout_sec, "parallel": 1,
             "api_key": saved.api_key,
             "models": {model: {"context": context, "vision": vision, "thinking": thinking}},
             "profiles": {"check": {"structure_planner": model, "*": model, "figure_planner": model,
                                    **(step_models or {})}},
             "reasoning": dict(step_reasoning or {}),
             "output_caps": {k: int(v) for k, v in (step_caps or {}).items()}}
    for other in (step_models or {}).values():
        local["models"].setdefault(other, {"context": context, "vision": vision, "thinking": thinking})
    for name, own in (model_settings or {}).items():       # --model-context / --model-thinking
        local["models"].setdefault(name, {"context": context, "vision": vision, "thinking": thinking}).update(own)
    info = PAPERS[paper]
    cfg = RunConfig.from_settings(output_dir=out, pack=info["pack"], online_checks=info["online_checks"],
                                  use_pubchem=False, registry_path=None, provider="local", local=local,
                                  model_profile="check", temperature=temperature)
    t0 = time.time()

    def progress(e):
        print(f"{time.time() - t0:7.0f} s  {getattr(e, 'stage', '')}: {getattr(e, 'message', '')}", flush=True)

    print(f"{paper} on {model} (context {context:,}, images {'on' if vision else 'off'}, thinking {thinking}) "
          f"at {local['url']}" + (f"; reasoning by step {step_reasoning}" if step_reasoning else "")
          + (f"; models by step {step_models}" if step_models else "")
          + (f"; output caps by step {local['output_caps']}" if step_caps else "")
          + (f"; models {local['models']}" if model_settings else "")
          + (f"; temperature {temperature}" if temperature is not None else ""))
    if paper == "teng2023":
        snapshot = json.loads(ARCHIVE_SNAPSHOT.read_text())
        with patch.object(exoplanet_archive, "fetch_parameter_sets", lambda names, ref: snapshot):
            result = run_pipeline(info["pdf"], cfg, on_progress=progress)
    else:
        result = run_pipeline(info["pdf"], cfg, on_progress=progress)
    print(f"done in {(time.time() - t0) / 60:.1f} min: {len(result.rows)} rows", flush=True)
    return Path(result.run_dir)


def retry(old: Path, step: str, model: str, context: int, vision: bool, out: Path, thinking: str = "model",
          reasoning: str = "", cap: int = 0, url: str = None, kind: str = None, temperature: float = None,
          timeout: int = 0) -> Path:
    """`old`'s step `step` asked again on `model` (its context / images / thinking; `reasoning` and `cap`: the step's
    own reasoning and output cap; `url` / `kind`: another server than the old run's), every other step's saved answer
    reused; returns the new run folder."""
    import shutil
    import tempfile
    from parameter_extractor import local_models
    from parameter_extractor.config.run_config import RunConfig
    from parameter_extractor.resume import config_for, resume_run, saved_settings
    old = Path(old)
    if not (old / "run_config.json").is_file():
        raise SystemExit(f"{old.name} isn't a run folder")      # a step with no saved answer (it failed) is just asked
    settings = saved_settings(old)
    local = dict(settings.get("local") or {})
    if not local:
        raise SystemExit(f"{old.name} wasn't run on a local server")
    local["api_key"] = local_models.load().api_key
    if url:                                          # another server than the old run's
        local["url"] = url
    if kind:
        local["kind"] = kind
    if timeout:                                      # longest wait for the next piece of an answer
        local["timeout_sec"] = timeout
    local["models"] = dict(local.get("models") or {})
    local["models"][model] = {"context": context, "vision": vision, "thinking": thinking}
    profile = settings.get("model_profile") or "check"
    local["profiles"] = {k: dict(v) for k, v in (local.get("profiles") or {}).items()}
    local["profiles"].setdefault(profile, {})[step] = model
    local["reasoning"] = {k: v for k, v in (local.get("reasoning") or {}).items() if k != step}
    local["reasoning"][step] = reasoning or thinking  # the extraction steps' level ('*') isn't this model's
    local["output_caps"] = {k: v for k, v in (local.get("output_caps") or {}).items() if k != step}
    if cap:
        local["output_caps"][step] = cap
    with tempfile.TemporaryDirectory(prefix="retry-") as tmp:
        copy = Path(tmp) / old.name                  # the old folder without the step's answer: resume asks for it
        shutil.copytree(old, copy, ignore=shutil.ignore_patterns(f"{step}.output.json", f"{step}.audit.json",
                                                                  f"{step}.pass*"))
        base = RunConfig.from_settings(output_dir=out, use_pubchem=False, registry_path=None)
        cfg = config_for(copy, base)
        cfg.local, cfg.output_dir = local, out
        if temperature is not None:
            cfg.temperature = temperature
        t0 = time.time()

        def progress(e):
            print(f"{time.time() - t0:7.0f} s  {getattr(e, 'stage', '')}: {getattr(e, 'message', '')}", flush=True)

        print(f"{old.name}: '{step}' asked again on {model} at {local.get('url')} (context {context:,}, images {'on' if vision else 'off'}, "
              f"thinking {thinking}" + (f", reasoning {reasoning}" if reasoning else "")
              + (f", output cap {cap:,}" if cap else "")
              + (f", temperature {temperature}" if temperature is not None else "") + "); the other steps reused")
        from parameter_extractor.resume import extract_again
        from parameter_extractor.pipeline import finish
        ex, digitized, skipped = extract_again(copy, cfg, progress)
        result = finish(ex, digitized, skipped)
    print(f"done in {(time.time() - t0) / 60:.1f} min: {len(result.rows)} rows", flush=True)
    return Path(result.run_dir)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("model", nargs="?", help="model name as the server lists it (e.g. qwen3.8:27b)")
    ap.add_argument("--paper", choices=[*PAPERS, "both"], default="eder1994")
    ap.add_argument("--context", type=int, default=131072, help="context length that fits on the GPU (not the "
                    "model's reported maximum: docs/local_model_notes.md, issue 3)")
    ap.add_argument("--no-vision", action="store_true", help="the model doesn't read images (table images left out)")
    ap.add_argument("--no-thinking", action="store_true", help="Ollama: the model answers without reasoning first")
    ap.add_argument("--reasoning", choices=["low", "medium", "high"], help="a reasoning level (gpt-oss: Ollama's "
                    "think level, which it follows where it ignores --no-thinking; reasoning_effort on OpenAI servers)")
    ap.add_argument("--step-reasoning", action="append", default=[], metavar="STEP=LEVEL",
                    help="a step's or role's own reasoning (model / off / low / medium / high), e.g. "
                         "structure_planner=low, '*=medium' (every extraction step), chemistry=high; repeatable")
    ap.add_argument("--step-model", action="append", default=[], metavar="STEP=MODEL",
                    help="a step's or role's own model, e.g. chemistry=qwen3:30b-a3b; repeatable")
    ap.add_argument("--step-output-cap", action="append", default=[], metavar="STEP=TOKENS",
                    help="the longest answer a step or role may write, reasoning included (asked again once with "
                         "twice as much), e.g. '*=20000', chemistry=16000; repeatable")
    ap.add_argument("--model-context", action="append", default=[], metavar="MODEL=TOKENS",
                    help="another model's own context (a --step-model that fits at less than --context); repeatable")
    ap.add_argument("--model-thinking", action="append", default=[], metavar="MODEL=SETTING",
                    help="another model's own thinking: model / off / low / medium / high; repeatable")
    ap.add_argument("--url", help="server address (default: the app's local model settings)")
    ap.add_argument("--kind", choices=["ollama", "openai"], help="server kind (default: the app's settings)")
    ap.add_argument("--out", type=Path, default=ROOT / "runs" / "local_models")
    ap.add_argument("--retry", type=Path, metavar="RUN_DIR", help="ask one step of a finished local run again on "
                    "MODEL (--step), reusing the run's other answers")
    ap.add_argument("--step", default="chemistry", help="the step --retry asks again (default chemistry)")
    ap.add_argument("--cap", type=int, default=0, help="--retry: the step's output cap in tokens")
    ap.add_argument("--timeout", type=int, default=0, help="--retry: longest wait in seconds for the next piece of an "
                    "answer (default: the old run's)")
    ap.add_argument("--temperature", type=float, help="sampling temperature (default: 0, repeatable answers)")
    ap.add_argument("--score", type=Path, metavar="RUN_DIR", help="only compare a finished run folder")
    a = ap.parse_args()
    if a.score:
        compare(a.score)
        return 0
    if not a.model:
        ap.error("give a model name, or --score RUN_DIR")
    if a.retry:
        compare(retry(a.retry, a.step, a.model, a.context, not a.no_vision, a.out,
                      "off" if a.no_thinking else "model", a.reasoning or "", a.cap, a.url, a.kind, a.temperature, a.timeout))
        return 0
    own = {}
    for x in a.model_context:
        name, value = x.rsplit("=", 1)
        own.setdefault(name, {})["context"] = int(value)
    for x in a.model_thinking:
        name, value = x.rsplit("=", 1)
        own.setdefault(name, {})["thinking"] = value
    for paper in (list(PAPERS) if a.paper == "both" else [a.paper]):
        compare(run(paper, a.model, a.context, not a.no_vision, a.out, a.url, a.kind,
                    a.reasoning or ("off" if a.no_thinking else "model"),
                    dict(x.split("=", 1) for x in a.step_reasoning), dict(x.split("=", 1) for x in a.step_model),
                    dict(x.split("=", 1) for x in a.step_output_cap), own, a.temperature))
    return 0


if __name__ == "__main__":
    sys.exit(main())
