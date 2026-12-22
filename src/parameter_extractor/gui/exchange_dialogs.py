"""
File > Export requests for another assistant (exchange.py): the chosen papers' requests written as one package on a
background thread (the papers read in worker processes), then a message saying where it is and what to do with it.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import List, Optional

from parameter_extractor.gui.widgets import mute  # noqa: E402
from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout


class ExportTask(QObject):
    """The papers' requests written as one package (exchange.export_requests) off the window's thread: the papers read
    in worker processes (the window keeps its turns), then recorded. `progress(done, total, line)` as it goes:
    `done` of `total` parts (each paper read, then its requests written)."""
    progress = Signal(int, int, str)
    finished = Signal(object, list, bool)  # the package folder (or None), [(paper, problem)], cancelled?

    def __init__(self, items, config, folder: Path, parent=None, workers: Optional[int] = None):
        super().__init__(parent)
        from parameter_extractor.reading_workers import DEFAULT_WORKERS
        self.items, self.config, self.folder = list(items), config, Path(folder)
        self.workers = DEFAULT_WORKERS if workers is None else workers
        self.cancel_event = threading.Event()
        self._lock = threading.Lock()
        self._state = {i: "waiting" for i in range(len(self.items))}     # waiting / reading / writing / done
        self._note = ""

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True, name="export-requests").start()

    def cancel(self) -> None:
        self.cancel_event.set()

    def name(self, i: int) -> str:
        item = self.items[i]
        return item.name if isinstance(item, Path) else str(item)

    def _event(self, i: int, event) -> None:
        """A paper's progress (from a reading worker's relay thread or this one)."""
        if getattr(event, "kind", "") == "activity":
            return
        with self._lock:
            writing = getattr(event, "stage", "") == "export"
            for j, state in self._state.items():           # the papers before it are written
                if j < i and state == "writing":
                    self._state[j] = "done"
            self._state[i] = "writing" if writing else ("reading" if self._state[i] == "waiting" else self._state[i])
            self._note = f"{self.name(i)}: {getattr(event, 'message', '')}"
        self._report()

    def _report(self) -> None:
        with self._lock:
            n = len(self.items)
            reading = [self.name(i) for i, s in self._state.items() if s == "reading"]
            writing = [self.name(i) for i, s in self._state.items() if s == "writing"]
            finished = sum(s == "done" for s in self._state.values())
            done = 2 * finished + sum(s == "writing" for s in self._state.values())
            parts = []
            if reading:
                parts.append(f"reading {', '.join(reading)}")
            if writing:
                parts.append(f"writing the requests of {', '.join(writing)}")
            line = ("Preparing the requests for your assistant: " + ("; ".join(parts) or "starting") +
                    (f" — {finished} of {n} papers ready" if n > 1 else "") +
                    (f"<br><span style='color:gray'>{self._note}</span>" if self._note else ""))
        self.progress.emit(done, 2 * n, line)

    def _run(self) -> None:
        from dataclasses import replace
        from parameter_extractor import exchange
        from parameter_extractor.errors import PipelineError, RunCancelledError
        config = replace(self.config, api_key="")              # nothing is sent: no key is used
        self._report()
        try:
            done = exchange.export_requests(self.items, config, self.folder, on_progress=self._event,
                                            workers=self.workers, cancel_event=self.cancel_event)
        except RunCancelledError:
            self.finished.emit(None, [], True)
            return
        except PipelineError as e:
            self.finished.emit(None, [("", str(e))], False)
            return
        except Exception as e:                                 # noqa: BLE001 -- said, never raised on a thread
            self.finished.emit(None, [("", f"{type(e).__name__}: {e}")], False)
            return
        self.finished.emit(done.folder, done.problems, False)


def copy_prompts(folders: List[Path]) -> str:
    """Each package's prompt for the assistant (exchange.agent_prompt), a blank line apart, put on the clipboard."""
    from PySide6.QtWidgets import QApplication
    from parameter_extractor.exchange import agent_prompt
    text = "\n\n".join(agent_prompt(f) for f in folders)
    if text:
        QApplication.clipboard().setText(text)
    return text


def copy_paths(folders: List[Path]) -> str:
    """The package folders' full paths, one a line, put on the clipboard; returns them."""
    from PySide6.QtWidgets import QApplication
    text = "\n".join(str(Path(f).resolve()) for f in folders)
    if text:
        QApplication.clipboard().setText(text)
    return text


class ExportDone(QDialog):
    """The package's prompt for the assistant (copyable; on the clipboard already) and its folder, what to do next,
    what to know; Open folder. One package, whatever the number of papers."""

    def __init__(self, folder: Optional[Path], problems: List[tuple], parent=None):
        from parameter_extractor.exchange import CAVEATS, agent_prompt, is_batch, read_package
        super().__init__(parent)
        self.setWindowTitle("Requests for another assistant")
        self.setMinimumWidth(640)
        v = QVBoxLayout(self)
        self.prompt_edits, self.path_edits = [], []
        if folder is not None:
            copy_prompts([folder])
            try:
                n = len(read_package(folder)["papers"]) if is_batch(folder) else 1
            except Exception:                              # noqa: BLE001 -- the count is only for the words
                n = 1
            head = QLabel(f"The requests for {n} paper{'s' if n != 1 else ''} are in one package. A prompt for your "
                          f"assistant is below -- it is on the clipboard already.", wordWrap=True)
            head.setStyleSheet("font-weight: bold;")
            v.addWidget(head)
            prompt = QPlainTextEdit(agent_prompt(folder), readOnly=True)
            prompt.setFixedHeight(int(prompt.fontMetrics().lineSpacing() * 4.4))
            self.prompt_edits.append(prompt)
            row = QHBoxLayout()
            row.addWidget(prompt, 1)
            row.addWidget(QPushButton("Copy prompt", clicked=lambda _c=False: copy_prompts([folder])),
                          alignment=Qt.AlignmentFlag.AlignTop)
            v.addLayout(row)
            row = QHBoxLayout()
            edit = QLineEdit(str(Path(folder).resolve()), readOnly=True)
            edit.setCursorPosition(0)
            self.path_edits.append(edit)
            row.addWidget(QLabel("Folder:"))
            row.addWidget(edit, 1)
            row.addWidget(QPushButton("Copy path", clicked=lambda _c=False: copy_paths([folder])))
            v.addLayout(row)
            v.addWidget(QLabel("Paste the prompt into the assistant you use (an agent that can read and write files "
                               "works best). It answers the requests in order"
                               + (", one paper after another," if n > 1 else "") +
                               " and writes its answers into the package, with answers/about.json naming the model. "
                               "Nothing was sent anywhere.\n\nThen: File > Import answers from another assistant…, "
                               "and choose this folder" + (": every paper is read with its answers, like a run of "
                                                          "several papers." if n > 1 else "."), wordWrap=True))
            notes = QLabel("<b>Good to know</b><ul style='margin-left: -20px'>" +
                           "".join(f"<li>{c}</li>" for c in CAVEATS) + "</ul>", wordWrap=True,
                           textFormat=Qt.TextFormat.RichText)
            mute(notes)
            v.addWidget(notes)
        if problems:
            v.addWidget(QLabel("Not prepared:\n" + "\n".join(f"  • {n + ': ' if n else ''}{why}" for n, why in problems),
                               wordWrap=True))
        buttons = QHBoxLayout()
        if folder is not None:
            buttons.addWidget(QPushButton("Open folder", clicked=lambda: QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(folder)))))
        buttons.addStretch(1)
        close = QPushButton("Close", clicked=self.accept, default=True)
        buttons.addWidget(close)
        v.addLayout(buttons)


def explain_export(parent, folder: Optional[Path], problems: List[tuple]) -> None:
    ExportDone(folder, problems, parent).exec()
