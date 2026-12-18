"""
A problem report: one .zip a tester sends back. Help > Report a problem… (gui/report_problem.py) writes it; nothing is sent anywhere.

What goes in:
  what_happened.txt   the user's own words
  about.txt           the app's version and build, macOS, the processor, Python / Qt, the data packs and modules, the
                      model / flag profiles and data pack in use (names only)
  errors.log          the app's error log (the last part of it)
  settings/           model_profiles.json and flag_profiles.json (connections' addresses, no keys: keys live in the
                      keychain, never in files)
  runs/<folder>/      for the chosen run (or every paper of a queue): run_config.json, run_summary.json, queue.json,
                      error.txt, and the list of the folder's files with their sizes
                      + with "include the run's results": the dataset CSVs, plausibility_flags.json,
                      new_variables.json and the steps' answers (*.output.json) -- these hold quotes from the paper
  manifest.txt        every file in the report, and what was left out and why

Never included: the paper (PDFs, parsed_paper.json, page images, figures), the requests sent (*.audit.json: they
hold the paper's text), keys. Every text file is scrubbed: anything shaped like an API key or a Bearer token, any JSON
field named like a key / token / secret / password, and the user's home folder (written '~').
"""
from __future__ import annotations

import json
import platform
import re
import sys
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

RUN_FILES = ("run_config.json", "run_summary.json", "queue.json", "error.txt")
RESULT_PATTERNS = ("*_extracted.csv", "*_columns.csv", "plausibility_flags.json", "new_variables.json",
                   "*.output.json", "figures_found.json", "parameter_checks.csv", "corrections.json")
NEVER = ("*.audit.json", "parsed_paper.json", "*.pdf", "*.png", "*.jpg")
MAX_FILE = 5 * 2 ** 20                       # a file larger than this is left out (listed in the manifest)
MAX_LOG = 400 * 2 ** 10                      # the error log's last 400 KB
MAX_PAPERS = 40                              # a queue's papers, at most

_KEYS = re.compile(r"\b(?:sk-ant-[A-Za-z0-9_\-]{8,}|sk-[A-Za-z0-9_\-]{20,})")
_BEARER = re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._\-]{12,}")
_SECRET_FIELD = re.compile(r'(?i)("[^"]*(?:api[_-]?key|token|secret|password|authorization)[^"]*"\s*:\s*)"[^"]*"')


def scrub(text: str) -> str:
    """Keys, tokens and secret fields removed; the home folder written '~'."""
    text = _KEYS.sub("<key removed>", text)
    text = _BEARER.sub(r"\1<token removed>", text)
    text = _SECRET_FIELD.sub(r'\1"<removed>"', text)
    home = str(Path.home())
    if home in ("", "/"):
        return text
    # also as JSON writes it (Windows: C:\\Users\\name) and with forward slashes
    for form in (json.dumps(home)[1:-1], home.replace("\\", "/"), home):
        text = text.replace(form, "~")
    return text


@dataclass
class Report:
    path: Path
    files: List[str] = field(default_factory=list)
    left_out: List[Tuple[str, str]] = field(default_factory=list)       # (file, why)


def about(info: Optional[dict] = None) -> str:
    """The app, the computer and the user's setup, in plain lines (names, no contents)."""
    from parameter_extractor import __version__
    lines = [f"RUMMAGED {__version__}" + (" (built app)" if getattr(sys, "frozen", False) else " (from source)"),
             f"Report made {datetime.now().isoformat(timespec='seconds')}",
             f"macOS {platform.mac_ver()[0] or '?'}" if sys.platform == "darwin" else f"{platform.platform()}",
             f"Processor: {platform.machine()}", f"Python {platform.python_version()}"]
    try:
        import PySide6
        from PySide6.QtCore import qVersion
        lines.append(f"Qt {qVersion()}, PySide6 {PySide6.__version__}")
    except Exception:                        # noqa: BLE001
        pass
    for key, value in (info or {}).items():
        lines.append(f"{key}: {value}")
    try:
        from parameter_extractor import packs
        found = packs.available()
        user = packs.user_packs_dir()
        lines.append("Data packs: " + ", ".join(
            f"{pid}{' (own)' if str(p.folder).startswith(str(user)) else ''}" for pid, p in sorted(found.items())))
    except Exception as e:                   # noqa: BLE001
        lines.append(f"Data packs: couldn't be listed ({type(e).__name__})")
    try:
        from parameter_extractor import flag_settings
        lines.append(f"Flag profile in use: {flag_settings.active_id()}")
    except Exception:                        # noqa: BLE001
        pass
    return scrub("\n".join(lines) + "\n")


def _run_folders(folder: Path) -> List[Path]:
    """A run's folder, or a queue's: itself, then its papers' folders (those with a run_config.json)."""
    out = [folder]
    if (folder / "queue.json").is_file() or not (folder / "run_config.json").is_file():
        out += sorted(p for p in folder.iterdir() if p.is_dir() and (p / "run_config.json").is_file())[:MAX_PAPERS]
    return out


def _wanted(path: Path, results: bool) -> Tuple[bool, str]:
    if any(path.match(p) for p in NEVER):
        return False, "the paper's text or images"
    if path.name in RUN_FILES:
        return True, ""
    if any(path.match(p) for p in RESULT_PATTERNS):
        return (True, "") if results else (False, "results not included (they hold quotes from the paper)")
    return False, ""


def build(dest: Path, what_happened: str = "", run_dir: Optional[Path] = None, include_results: bool = False,
          info: Optional[dict] = None) -> Report:
    """Write the report to `dest` (a .zip). Reads only; nothing is sent."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    report = Report(dest)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        def add_text(name: str, text: str) -> None:
            z.writestr(name, scrub(text))
            report.files.append(name)

        add_text("what_happened.txt", (what_happened.strip() or "(nothing written)") + "\n")
        add_text("about.txt", about(info))
        log = data_folder() / "errors.log"
        if log.is_file():
            data = log.read_bytes()[-MAX_LOG:]
            add_text("errors.log", data.decode("utf-8", "replace"))
        for name in ("model_profiles.json", "flag_profiles.json"):
            path = data_folder() / name
            if path.is_file() and path.stat().st_size <= MAX_FILE:
                add_text(f"settings/{name}", path.read_text(encoding="utf-8", errors="replace"))
        if run_dir is not None and Path(run_dir).is_dir():
            root = Path(run_dir)
            for folder in _run_folders(root):
                prefix = "runs/" + (root.name if folder == root else f"{root.name}/{folder.name}")
                listing = []
                for path in sorted(p for p in folder.rglob("*") if p.is_file()):
                    rel = path.relative_to(folder)
                    if folder == root and len(rel.parts) > 1 and (root / rel.parts[0] / "run_config.json").is_file():
                        continue                                 # a queue's paper: listed in its own folder
                    size = path.stat().st_size
                    listing.append(f"{size:>12,}  {rel}")
                    if len(rel.parts) > 1:                       # figures/, page_images/, equations/ ...
                        continue
                    ok, why = _wanted(path, include_results)
                    if not ok:
                        if why:
                            report.left_out.append((f"{prefix}/{rel}", why))
                        continue
                    if size > MAX_FILE:
                        report.left_out.append((f"{prefix}/{rel}", f"too large ({size:,} bytes)"))
                        continue
                    add_text(f"{prefix}/{rel}", path.read_text(encoding="utf-8", errors="replace"))
                add_text(f"{prefix}/files.txt", "\n".join(listing) + "\n")
        manifest = ["In this report:"] + [f"  {f}" for f in report.files]
        if report.left_out:
            manifest += ["", "Left out:"] + [f"  {f}: {why}" for f, why in report.left_out]
        manifest += ["", "Never included: the papers, their text and images, the requests sent, API keys."]
        z.writestr("manifest.txt", scrub("\n".join(manifest) + "\n"))
    return report


def data_folder() -> Path:
    """<app data>: errors.log, model_profiles.json, flag_profiles.json."""
    from parameter_extractor.registry import default_registry_path
    return default_registry_path().parent


def default_name() -> str:
    return f"RUMMAGED problem report {datetime.now().strftime('%Y-%m-%d %H.%M')}.zip"

