"""
File > Export requests for another assistant (exchange.py): the chosen papers' requests written as one package on a
background thread (the papers read in worker processes), then a message saying where it is and what to do with it.
"""
from __future__ import annotations

import threading
from html import escape
from pathlib import Path
from typing import List, Optional

from parameter_extractor.gui.widgets import mute, style_own  # noqa: E402
from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFontDatabase
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QLayout, QLineEdit, QPlainTextEdit,
                               QPushButton, QVBoxLayout)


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


# the window's short notes: (lead, one line); the full caveats (exchange.CAVEATS) are on hover
NOTES = [
    ("Each step is answered once", "The app's own runs can read a step several times and vote."),
    ("Your agent's terms apply", "The papers' text and images go to its provider when you share the folder."),
]


def _section(text: str) -> QLabel:
    """A small heading over a part of the window."""
    label = QLabel(text.upper())
    style_own(label, "color: palette(placeholder-text); font-size: 11px; font-weight: 700; letter-spacing: 1px;")
    return label


class ExportDone(QDialog):
    """After an export: what was written (a heading, the number of papers), the prompt for the assistant (on the
    clipboard already; Copy again), three numbered next steps, the package's folder (Copy path, Open folder), a caution
    and a few notes (closed); papers that couldn't be prepared in a box of their own. One package, whatever the number
    of papers."""

    def __init__(self, folder: Optional[Path], problems: List[tuple], parent=None):
        from parameter_extractor.exchange import CAVEATS, agent_prompt, is_batch, read_package
        from parameter_extractor.gui.themes import css
        from parameter_extractor.gui.widgets import CollapsibleSection, fit_to_screen
        super().__init__(parent)
        self.setWindowTitle("Requests for another assistant")
        fit_to_screen(self, 700, 200)                      # as tall as its content (the layout's minimum)
        v = QVBoxLayout(self)
        v.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        v.setContentsMargins(22, 20, 22, 16)
        v.setSpacing(14)
        self.prompt_edits, self.path_edits = [], []
        n = 0
        if folder is not None:
            copy_prompts([folder])
            try:
                n = len(read_package(folder)["papers"]) if is_batch(folder) else 1
            except Exception:                              # noqa: BLE001 -- the count is only for the words
                n = 1
        # the heading: what happened
        head = QHBoxLayout()
        head.setSpacing(12)
        ok = folder is not None
        mark = QLabel("\u2713" if ok else "!", alignment=Qt.AlignmentFlag.AlignCenter)
        mark.setFixedSize(30, 30)
        style_own(mark, f"background: {css('ok' if ok else 'error')}; color: white; border-radius: 15px; "
                        f"font-size: 16px; font-weight: 700;")
        head.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(2)
        self.title = QLabel("Requests ready for your agent" if ok else "No requests were written")
        style_own(self.title, "font-size: 17px; font-weight: 700;")
        words.addWidget(self.title)
        sub = QLabel((f"{n} paper{'s' if n != 1 else ''} in one package  ·  nothing was sent" if ok else
                      "Nothing was sent."))
        mute(sub)
        words.addWidget(sub)
        head.addLayout(words, 1)
        v.addLayout(head)

        if ok:
            # the prompt: the one thing to hand over
            top = QHBoxLayout()
            top.addWidget(_section("Prompt for your agent"))
            top.addStretch(1)
            self.copied = QLabel("\u2713 On the clipboard")
            style_own(self.copied, f"color: {css('ok')}; font-weight: 600;")
            top.addWidget(self.copied)
            v.addLayout(top)
            box = QFrame()
            box.setObjectName("promptBox")
            box.setStyleSheet("QFrame#promptBox { border: 1px solid palette(mid); border-radius: 8px; "
                              "background: palette(base); }")
            bl = QHBoxLayout(box)
            bl.setContentsMargins(12, 10, 10, 10)
            bl.setSpacing(10)
            prompt = QPlainTextEdit(agent_prompt(folder), readOnly=True)
            prompt.setFrameShape(QFrame.Shape.NoFrame)
            prompt.setStyleSheet("QPlainTextEdit { background: transparent; }")
            fixed = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
            fixed.setPointSizeF(max(fixed.pointSizeF(), 11.0))
            prompt.setFont(fixed)
            prompt.setFixedHeight(int(prompt.fontMetrics().lineSpacing() * 4.2))
            self.prompt_edits.append(prompt)
            bl.addWidget(prompt, 1)
            copy = QPushButton("Copy prompt")
            copy.clicked.connect(lambda _c=False: (copy_prompts([folder]), self.copied.setText("\u2713 Copied again")))
            bl.addWidget(copy, 0, Qt.AlignmentFlag.AlignTop)
            v.addWidget(box)

            # what to do next: three numbered steps, as in the main window's agent panel
            v.addWidget(_section("Next"))
            steps = [("Paste the prompt into your agent", "One that can read and write files works best."),
                     ("Let it answer", "It answers the requests in order" + (", paper by paper" if n > 1 else "")
                      + ", into the package's answers folder."),
                     ("Import the answers", "<i>File › Import answers from another assistant…</i>, then this "
                                            "folder.")]
            for i, (title, detail) in enumerate(steps):
                row = QHBoxLayout()
                row.setSpacing(12)
                number = QLabel(str(i + 1), alignment=Qt.AlignmentFlag.AlignCenter)
                number.setFixedSize(22, 22)
                style_own(number, "color: palette(link); border: 1.5px solid palette(link); border-radius: 11px; "
                                  "font-weight: 700;")
                row.addWidget(number, 0, Qt.AlignmentFlag.AlignTop)
                cell = QVBoxLayout()
                cell.setSpacing(1)
                heading = QLabel(title)
                style_own(heading, "font-weight: 700;")
                cell.addWidget(heading)
                line = QLabel(detail, wordWrap=True, textFormat=Qt.TextFormat.RichText)
                mute(line)
                cell.addWidget(line)
                row.addLayout(cell, 1)
                v.addLayout(row)

            # where it is
            v.addWidget(_section("Package"))
            row = QHBoxLayout()
            row.setSpacing(8)
            edit = QLineEdit(str(Path(folder).resolve()), readOnly=True)
            edit.setCursorPosition(len(edit.text()))      # the package's own name in view
            edit.setToolTip(edit.text())
            self.path_edits.append(edit)
            row.addWidget(edit, 1)
            row.addWidget(QPushButton("Copy path", clicked=lambda _c=False: copy_paths([folder])))
            row.addWidget(QPushButton("Open folder", clicked=lambda: QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(folder)))))
            v.addLayout(row)

            # what to know: the caution in view, the rest folded
            caution = QLabel("\u26a0\u00a0 Not validated like Claude: review the values against the papers.",
                             wordWrap=True)
            style_own(caution, f"color: {css('warning')}; font-weight: 600;")
            caution.setToolTip(CAVEATS[1])
            v.addWidget(caution)
            self.notes = CollapsibleSection("Good to know")
            for lead, line in NOTES:
                label = QLabel(f"<b>{lead}.</b> <span style='color: palette(placeholder-text);'>{line}</span>",
                               wordWrap=True, textFormat=Qt.TextFormat.RichText)
                self.notes.body.addWidget(label)
            self.notes.setToolTip("\n\n".join(CAVEATS))
            v.addWidget(self.notes)

        if problems:
            box = QFrame()
            box.setObjectName("problemBox")
            colour = css("error")
            box.setStyleSheet(f"QFrame#problemBox {{ border: 1px solid {colour}; border-radius: 8px; }}")
            pl = QVBoxLayout(box)
            pl.setContentsMargins(12, 10, 12, 10)
            pl.setSpacing(4)
            title = QLabel(f"Not prepared ({len(problems)})")
            style_own(title, f"color: {colour}; font-weight: 700;")
            pl.addWidget(title)
            for name, why in problems:
                pl.addWidget(QLabel((f"<b>{escape(name)}</b>: " if name else "") + escape(why), wordWrap=True,
                                    textFormat=Qt.TextFormat.RichText))
            v.addWidget(box)
        v.addStretch(1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(QPushButton("Close", clicked=self.accept, default=True))
        v.addLayout(buttons)


def explain_export(parent, folder: Optional[Path], problems: List[tuple]) -> None:
    ExportDone(folder, problems, parent).exec()
