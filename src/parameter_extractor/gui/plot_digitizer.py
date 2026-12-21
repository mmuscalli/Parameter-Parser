"""
File > Digitize figures from PDFs…: the digitizer on its own, for values read off a plot or two without a run. No
model, no cost: papers dropped on the window (or added with Add papers…) have their figures found locally
(ingestion/figure_finder.find_figures, as a run does), and each figure becomes a card on the figure review's
overview (gui/figure_dialog.FigureReviewDialog in its `plain` mode: no Skip, no suggestions, axes named
instead of assigned to dataset columns).

Each figure is written as it is saved, into a folder per paper under the results folder's "Digitized figures"
(digitizing/plot_export.py: a CSV of its series' points per coordinate system, the figure with the points drawn on
it, and the editor's state). A paper added again later finds its saved figures there and opens them as they were.
The pages rendered to find the figures are kept in a temporary folder while the window is open.
"""
from __future__ import annotations

import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, Iterable, List

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QPushButton

from parameter_extractor.digitizing import plot_export
from parameter_extractor.gui.figure_dialog import FigureReviewDialog
from parameter_extractor.gui.widgets import mute, style_own

FOLDER_NAME = "Digitized figures"


def output_root(results_dir: Path) -> Path:
    return Path(results_dir).expanduser() / FOLDER_NAME


class PlotDigitizer(FigureReviewDialog):
    found = Signal(str, object, str)          # (pdf path, [FigureCandidate], error): from the reading thread

    def __init__(self, out_root: Path, parent=None):
        self._keys: Dict[int, str] = {}       # id(figure shown) -> its key: '<paper>/<figure id>'
        super().__init__([], [], plan_bridge=None, parent=parent, key=self._key, plain=True)
        self.setWindowTitle("Digitize figures")
        self.out_root = Path(out_root)
        self.pages_dir = Path(tempfile.mkdtemp(prefix="rummaged-figures-"))
        self._folders: Dict[str, Path] = {}  # figure key -> its paper's output folder
        self._added: List[str] = []          # PDFs added (each once)
        self._reading: List[str] = []
        self._notes: List[str] = []          # papers without figures, papers that couldn't be read
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="figure-finder")
        self.found.connect(self._on_found)
        self.figure_saved_as.connect(self._write)
        self.setAcceptDrops(True)

        self.open_when_ready.hide()           # no suggestions to wait for
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.drop_hint = QLabel("Drop PDF files on this window, or")
        mute(self.drop_hint)
        self.add_btn = QPushButton("Add papers…", clicked=self.choose_papers)
        self.files_btn = QPushButton("Show the files", clicked=self.show_files)
        self.files_btn.setToolTip(f"The folder each paper's digitized figures are saved in: {self.out_root}")
        bar.addWidget(self.drop_hint)
        bar.addWidget(self.add_btn)
        bar.addStretch(1)
        bar.addWidget(self.files_btn)
        self.overview_page.layout().insertLayout(0, bar)
        # while there are no papers: where to drop them, in the cards' place
        self.drop_zone = QLabel("Drop PDF files here", alignment=Qt.AlignmentFlag.AlignCenter)
        style_own(self.drop_zone, "border: 2px dashed palette(mid); border-radius: 12px; font-size: 16px; "
                                  "color: palette(placeholder-text);")
        self.drop_zone.setMinimumHeight(220)
        layout = self.overview_page.layout()
        layout.insertWidget(layout.indexOf(self.cards_scroll), self.drop_zone, 1)
        self.finish_btn.setText("Close")
        self.show_overview()

    def _key(self, figure) -> str:
        return self._keys.get(id(figure), figure.figure_id)

    # ---- papers ------------------------------------------------------------------------------------------------
    def choose_papers(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Add papers", "", "PDF files (*.pdf)")
        self.add_papers(paths)

    def add_papers(self, paths: Iterable) -> int:
        """Starts finding the figures of each PDF not added yet; how many were added."""
        n = 0
        for path in paths:
            path = str(Path(path).expanduser().resolve())
            if not path.lower().endswith(".pdf") or path in self._added or not Path(path).is_file():
                continue
            self._added.append(path)
            self._reading.append(path)
            pages = self.pages_dir / f"{len(self._added)}"
            self._pool.submit(self._find, path, pages)
            n += 1
        if n:
            self._status()
        return n

    def _find(self, path: str, pages: Path) -> None:
        """On the reading thread."""
        from parameter_extractor.ingestion.figure_finder import find_figures
        try:
            figures = find_figures(path, pages)
        except Exception as e:                # a damaged or protected PDF: said, the others go on
            self.found.emit(path, [], str(e) or type(e).__name__)
            return
        self.found.emit(path, figures, "")

    def _paper_folder(self, path: str) -> Path:
        """The paper's output folder: its file name; a different PDF of the same name gets a number."""
        from parameter_extractor.file_names import safe_component
        stem = safe_component(Path(path).stem)            # short: Windows' path limit (file_names.py)
        others = [p for p in self._added if safe_component(Path(p).stem) == stem]
        n = others.index(path) if path in others else 0
        return self.out_root / (stem if n == 0 else f"{stem} ({n + 1})")

    def _on_found(self, path: str, figures: list, error: str) -> None:
        if path in self._reading:
            self._reading.remove(path)
        name = Path(path).name
        if error:
            self._notes.append(f"{name}: couldn't be read ({error}).")
        elif not figures:
            self._notes.append(f"{name}: no figures found (they are found by their captions, 'Fig. 1 …').")
        folder = self._paper_folder(path)
        paper = folder.name
        for fig in figures:
            key = f"{paper}/{fig.figure_id}"
            self._keys[id(fig)] = key
            self.papers[key] = paper
            self._folders[key] = folder
            earlier = plot_export.saved(folder, fig.tag)
            if earlier is not None:           # saved in an earlier session: opens as it was
                earlier.page_image = fig.page_image
                self._saved[key] = earlier
            self.figures.append(fig)
            self.chosen.append(fig)
        self._status()
        if self.current is None:              # on the overview: its cards now; else when it's shown again
            self.show_overview()

    def _status(self) -> None:
        reading = (f"Finding figures in {len(self._reading)} paper(s)…" if self._reading else "")
        self.set_background_status(reading)

    # ---- saving ------------------------------------------------------------------------------------------------
    def _write(self, key: str, fig) -> None:
        try:
            plot_export.save(fig, self._folders[key])
        except Exception as e:
            from parameter_extractor.gui.error_log import record
            record(f"Couldn't save {fig.figure_id}'s files: {e}")
            self._notes.append(f"{fig.figure_id} ({self.papers.get(key, '')}): couldn't be saved ({e}).")

    def show_files(self) -> None:
        self.out_root.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.out_root)))

    # ---- the overview's words ----------------------------------------------------------------------------------
    def undecided(self) -> list:
        return []

    def show_overview(self) -> None:
        super().show_overview()
        if not hasattr(self, "out_root"):     # the base class shows it while being made
            return
        n_done = sum(self.state(f) in ("done", "auto") for f in self.chosen)
        papers = len(set(self.papers.values()))
        self.header.setText("Digitize figures" + (f" -- {n_done} of {len(self.chosen)} digitized" if self.chosen
                                                  else ""))
        self.overview_summary.setText(f"{len(self.chosen)} figure(s) in {papers} paper(s)" if self.chosen else "")
        self.overview_text.setText(
            "Open a figure to digitize it: calibrate the axes, name them, and click its series' points. No model "
            "reads the paper and nothing is sent." if self.chosen or self._reading else
            "Add the PDFs whose figures you want to read. Their figures are found here, on this computer; open one "
            "to digitize it.")
        lines = list(self._notes)
        lines.append("Each figure is saved as you save it, in a folder per paper: a CSV of its points and the "
                     "figure with them drawn on it (Show the files).")
        self.finish_note.setText("\n".join(lines))
        self.finish_btn.setDefault(False)
        self.drop_zone.setVisible(not self.chosen)
        self.cards_scroll.setVisible(bool(self.chosen))

    # ---- drops and closing ---------------------------------------------------------------------------------------
    @staticmethod
    def _pdfs(event) -> List[str]:
        if not event.mimeData().hasUrls():
            return []
        return [u.toLocalFile() for u in event.mimeData().urls()
                if u.isLocalFile() and u.toLocalFile().lower().endswith(".pdf")]

    def dragEnterEvent(self, event) -> None:
        if self._pdfs(event):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if self._pdfs(event):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        paths = self._pdfs(event)
        if paths:
            self.add_papers(paths)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)

    def done(self, result: int) -> None:
        super().done(result)
        self._pool.shutdown(wait=False, cancel_futures=True)
        shutil.rmtree(self.pages_dir, ignore_errors=True)
