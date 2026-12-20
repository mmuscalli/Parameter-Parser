"""
Papers added from Zotero, tagged in Zotero when their run ends (Settings > Zotero: "After a run, tag its papers in
Zotero"). The main window remembers where each paper came from (`origins`: the paper as listed -> its library and
item key) and hands the run's outcomes to `ZoteroTagging.tag_run`; the writing runs on a thread of its own (on this
computer Zotero first asks the user to allow it, in its own dialog), and the outcome comes back as one status line.

Read: "RUMMAGED: extracted" (and the failed tag removed); failed: "RUMMAGED: failed"; optionally the data pack's
name as a tag. The paper's other tags are kept (zotero.Tagger).
"""
from __future__ import annotations

import threading
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, Signal

from parameter_extractor import zotero as zt


def changes_for(outcomes: List[Tuple[str, bool]], origins: Dict[str, Tuple[zt.Library, str]],
                pack_label: str = "") -> Dict[Tuple[str, str], Tuple[zt.Library, Dict[str, tuple]]]:
    """(paper as listed, read?) -> {(library kind, id): (library, {item key: (add, remove)})}; papers that didn't
    come from Zotero left out."""
    out: Dict[Tuple[str, str], Tuple[zt.Library, Dict[str, tuple]]] = {}
    for paper, ok in outcomes:
        origin = origins.get(str(paper))
        if origin is None:
            continue
        lib, key = origin
        add = [zt.TAG_DONE] if ok else [zt.TAG_FAILED]
        if ok and pack_label:
            add.append(zt.PACK_TAG.format(pack_label))
        remove = [zt.TAG_FAILED] if ok else []
        out.setdefault((lib.kind, lib.id), (lib, {}))[1][key] = (add, remove)
    return out


class ZoteroTagging(QObject):
    finished = Signal(str)                   # the line for the status bar
    key_kept = Signal(str)                   # a local write key the user allowed always: kept in the keychain
    _done = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._done.connect(self._on_done)
        self.busy = False
        self.thread: Optional[threading.Thread] = None

    def tag_run(self, conn: zt.Connection, outcomes: List[Tuple[str, bool]],
                origins: Dict[str, Tuple[zt.Library, str]], pack_label: str = "", local_key: str = "") -> bool:
        """Starts tagging; False when none of the papers came from Zotero."""
        changes = changes_for(outcomes, origins, pack_label)
        if not changes:
            return False
        self.busy = True
        tagger = zt.Tagger(conn, local_key=local_key, on_key=self.key_kept.emit)

        def work():
            changed = unchanged = 0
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
                    if why == "changed":
                        changed += 1
                    elif why == "unchanged":
                        unchanged += 1
                    else:
                        problems.append(why)
            line = f"Zotero: {changed} paper(s) tagged" + (f", {unchanged} already tagged" if unchanged else "")
            if problems:
                line += f"; not tagged: {'; '.join(dict.fromkeys(problems))[:300]}"
            self._done.emit(line + ".")
        self.thread = threading.Thread(target=work, daemon=True, name="zotero-tags")
        self.thread.start()
        return True

    def _on_done(self, line: str) -> None:
        self.busy = False
        self.finished.emit(line)
