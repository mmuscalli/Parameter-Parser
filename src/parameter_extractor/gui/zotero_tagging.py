"""
Papers added from Zotero, updated in Zotero when their run ends (Settings > Zotero, "After a run"): tagged, and / or
given their data file. The main window remembers where each paper came from (`origins`: the paper as listed -> its
library, item key and file-name stem) and hands the run's outcomes to `ZoteroTagging.after_run`; the writing runs on
a thread of its own (on this computer Zotero first asks the user to allow it, in its own dialog), and the outcome
comes back as one status line.

Tags: read -> "RUMMAGED: extracted" (and the failed tag removed); failed -> "RUMMAGED: failed"; optionally the data
pack's name. The paper's other tags are kept (zotero.Tagger). Data files: a single run's dataset as it is; in a
queue each paper's own dataset with its empty columns left out (`paper_csv`). Named
RUMMAGED_<author><year>_<Data-Pack>.csv; a file of the same name is replaced.
"""
from __future__ import annotations

import csv
import tempfile
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, Signal

from parameter_extractor import zotero as zt


def changes_for(outcomes: List[Tuple[str, bool]], origins: Dict[str, tuple],
                pack_label: str = "") -> Dict[Tuple[str, str], Tuple[zt.Library, Dict[str, tuple]]]:
    """(paper as listed, read?) -> {(library kind, id): (library, {item key: (add, remove)})}; papers that didn't
    come from Zotero left out."""
    out: Dict[Tuple[str, str], Tuple[zt.Library, Dict[str, tuple]]] = {}
    for paper, ok in outcomes:
        origin = origins.get(str(paper))
        if origin is None:
            continue
        lib, key = origin[0], origin[1]
        add = [zt.TAG_DONE] if ok else [zt.TAG_FAILED]
        if ok and pack_label:
            add.append(zt.PACK_TAG.format(pack_label))
        remove = [zt.TAG_FAILED] if ok else []
        out.setdefault((lib.kind, lib.id), (lib, {}))[1][key] = (add, remove)
    return out


def paper_csv(source: Path, target: Path, drop_empty: bool) -> Path:
    """The paper's dataset for its Zotero entry: as it is, or without the columns it has no value in."""
    if not drop_empty:
        target.write_bytes(Path(source).read_bytes())
        return target
    with open(source, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    if not rows:
        target.write_text("", encoding="utf-8")
        return target
    header, body = rows[0], rows[1:]
    keep = [i for i in range(len(header)) if any(i < len(r) and r[i].strip() for r in body)] if body \
        else list(range(len(header)))
    with open(target, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([header[i] for i in keep])
        for r in body:
            writer.writerow([r[i] if i < len(r) else "" for i in keep])
    return target


class ZoteroTagging(QObject):
    finished = Signal(str)                   # the line for the status bar
    key_kept = Signal(str)                   # a local write key the user allowed always: kept in the keychain
    _done = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._done.connect(self._on_done)
        self.busy = False
        self.thread: Optional[threading.Thread] = None

    def tag_run(self, conn: zt.Connection, outcomes: List[Tuple[str, bool]], origins: Dict[str, tuple],
                pack_label: str = "", local_key: str = "") -> bool:
        """Tags only (pack_label: also the data pack's name as a tag)."""
        return self.after_run(conn, outcomes, origins, local_key=local_key, tag=True, pack_tag=pack_label)

    def after_run(self, conn: zt.Connection, outcomes: List[Tuple[str, bool]], origins: Dict[str, tuple],
                  local_key: str = "", tag: bool = True, pack_tag: str = "",
                  files: Optional[Dict[str, Tuple[Path, bool]]] = None, pack_label: str = "") -> bool:
        """Starts the writing: tags (`tag`; `pack_tag` the pack's name as one more) and data files (`files`: paper as
        listed -> (its dataset, leave out empty columns?), named with `pack_label`). False when none of the papers
        came from Zotero (or there's nothing to do)."""
        changes = changes_for(outcomes, origins, pack_tag) if tag else {}
        attach = [(origins[p], src, drop) for p, (src, drop) in (files or {}).items()
                  if p in origins and src and Path(src).is_file()]
        if not changes and not attach:
            return False
        self.busy = True
        tagger = zt.Tagger(conn, local_key=local_key, on_key=self.key_kept.emit)

        def work():
            counts = {"changed": 0, "unchanged": 0, "attached": 0, "replaced": 0, "same": 0}
            problems = []
            for lib, items in changes.values():
                try:
                    result = tagger.tag(lib, items)
                except zt.ZoteroError as e:
                    problems.append(f"{lib.name}: {e}")
                    continue
                except Exception as e:           # noqa: BLE001 -- said in the status line, never a crash
                    problems.append(f"{lib.name}: {type(e).__name__}: {e}")
                    continue
                for why in result.values():
                    if why in counts:
                        counts[why] += 1
                    else:
                        problems.append(why)
            if attach:
                with tempfile.TemporaryDirectory(prefix="rummaged_zotero_") as tmp:
                    for origin, src, drop in attach:
                        lib, key, stem = origin[0], origin[1], origin[2] if len(origin) > 2 else origin[1].lower()
                        name = zt.data_file_name(stem, pack_label)
                        try:
                            path = paper_csv(Path(src), Path(tmp) / name, drop)
                            done = tagger.attach(lib, key, path, name)
                        except zt.ZoteroError as e:
                            problems.append(str(e))
                            if "Always Allow" in str(e):
                                break            # the same for every other file
                            continue
                        except Exception as e:   # noqa: BLE001
                            problems.append(f"{name}: {type(e).__name__}: {e}")
                            continue
                        counts["same" if done == "unchanged" else done] += 1
            parts = []
            if changes:
                parts.append(f"{counts['changed']} paper(s) tagged"
                             + (f", {counts['unchanged']} already tagged" if counts["unchanged"] else ""))
            if attach:
                files_done = counts["attached"] + counts["replaced"]
                parts.append(f"{files_done} data file(s) attached"
                             + (f" ({counts['replaced']} replacing older ones)" if counts["replaced"] else "")
                             + (f", {counts['same']} already there" if counts["same"] else ""))
            line = "Zotero: " + "; ".join(parts)
            if problems:
                line += f"; not done: {'; '.join(dict.fromkeys(p.rstrip('.') for p in problems))[:300]}"
            self._done.emit(line + ".")
        self.thread = threading.Thread(target=work, daemon=True, name="zotero-tags")
        self.thread.start()
        return True

    def _on_done(self, line: str) -> None:
        self.busy = False
        self.finished.emit(line)
