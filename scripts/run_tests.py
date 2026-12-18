"""
Runs the test suite in parallel: every tests/test_*.py file in its own process (they're independent:
each writes only to temporary folders; the GUI tests keep their preferences under their own QSettings name), a few
at a time, slowest first. Prints each file's time, then any FAILED (non-zero exit) and SKIPPED files (a SKIP prints
but exits 0 -- e.g. a paper's PDF moved), with the end of their output. Exit code 1 when anything failed or skipped.

Run with:  python scripts/run_tests.py             (all files, one worker per CPU core)
           python scripts/run_tests.py -j 4 pipeline reference   (4 workers; only files whose name contains a word)
           python scripts/run_tests.py --allow-skips   (a fresh clone, e.g. CI: no recorded runs or papers, so the
                                                         files that need them skip; skips listed, not failures)
"""
import argparse
import re
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAILURES = ROOT / "tests" / ".last_failures.log"   # every failing file's full output (gitignored)
TIMES = ROOT / "tests" / ".last_times.json"     # last run's time per file: the slowest start first next time


# a fresh clone has no recorded runs, papers or large fixtures (they stay local): a file that stops on one of those
# needs local data, which --allow-skips counts as a skip, not a failure
LOCAL_DATA = re.compile(r"(FileNotFoundError|PdfNotReadableError|No such file).*(runs[\\/]+|Paper Files|"
                        r"arxiv_nielsen2019)")


def run(path: Path) -> dict:
    start = time.time()
    with tempfile.TemporaryDirectory(prefix="pe-test-data-") as data:      # an empty app-data folder per file: never
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PARAMETER_EXTRACTOR_NO_KEYCHAIN="1",  # the user's packs,
                   PARAMETER_EXTRACTOR_DATA_DIR=data)                     # modules, registry, caches or keychain
        if sys.platform == "win32":     # Qt's offscreen platform looks for fonts in its own folder, not Windows'
            env.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
        proc = subprocess.run([sys.executable, str(path)], cwd=ROOT, env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
    out = proc.stdout + proc.stderr
    local = bool(proc.returncode) and bool(LOCAL_DATA.search("\n".join(out.strip().splitlines()[-3:])))
    return {"file": path.name, "seconds": round(time.time() - start, 1), "code": proc.returncode, "local": local,
            "skipped": "SKIP" in out, "tail": "\n".join(out.strip().splitlines()[-8:]), "out": out}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 4, help="files run at once")
    parser.add_argument("--allow-skips", action="store_true", help="skipped files don't fail the run (a fresh clone)")
    parser.add_argument("words", nargs="*", help="only test files whose name contains one of these")
    args = parser.parse_args()
    files = sorted((ROOT / "tests").glob("test_*.py"))
    if args.words:
        files = [f for f in files if any(w in f.name for w in args.words)]
    last = json.loads(TIMES.read_text()) if TIMES.is_file() else {}
    files.sort(key=lambda f: -last.get(f.name, 60))

    def runner(path: Path) -> dict:
        r = run(path)
        if args.allow_skips and r["local"]:     # missing local data is a skip here (see LOCAL_DATA)
            r["code"], r["skipped"] = 0, True
        return r     # long ones first: the run ends sooner
    start = time.time()
    results = []
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        for future in as_completed([pool.submit(runner, f) for f in files]):
            r = future.result()
            results.append(r)
            mark = "FAIL" if r["code"] else "SKIP" if r["skipped"] else "ok"
            print(f"{mark:>4}  {r['seconds']:6.1f} s  {r['file']}", flush=True)
    if not args.words:
        TIMES.write_text(json.dumps({r["file"]: r["seconds"] for r in results}, indent=1))
    failed = [r for r in results if r["code"]]
    if failed:                  # the whole output of every failure, appended with a time stamp (rare, flaky ones)
        with FAILURES.open("a", encoding="utf-8") as f:
            for r in failed:
                f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} {r['file']} (exit {r['code']})\n{r['out']}\n")
    skipped = [r for r in results if r["skipped"] and not r["code"]]
    for label, group in (("FAILED", failed), ("SKIPPED", skipped)):
        for r in group:
            code = f" (exit {r['code']})" if r["code"] else ""
            print(f"\n== {label}: {r['file']}{code}\n{r['tail']}")
    print(f"\n{len(results)} files in {time.time() - start:.0f} s ({args.jobs} at a time): "
          f"{len(results) - len(failed) - len(skipped)} passed, {len(failed)} failed, {len(skipped)} skipped")
    return 1 if failed or (skipped and not args.allow_skips) else 0


if __name__ == "__main__":
    sys.exit(main())
