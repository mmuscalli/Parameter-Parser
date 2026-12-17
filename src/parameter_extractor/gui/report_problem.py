"""
Help > Report a problem… (the user, 2026-12-17, for internal testing): what happened in the user's words, a run's folder
(the last run by default) and whether to include its results, saved as one .zip (problem_report.py) to send to the
developer. Nothing is sent from the app; the window never opens another (the save dialog is a file dialog).
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QVBoxLayout)

from parameter_extractor import problem_report
from parameter_extractor.gui.widgets import fit_to_screen, mute


class ReportProblemDialog(QDialog):
    def __init__(self, parent=None, run_dir: Optional[Path] = None, info: Optional[dict] = None):
        super().__init__(parent)
        self.setWindowTitle("Report a problem")
        fit_to_screen(self, 640, 560)
        self.info = info or {}
        self.report: Optional[problem_report.Report] = None
        v = QVBoxLayout(self)
        intro = QLabel("This saves one .zip file to send to the developer: what happened, the app's version and "
                       "settings, its error log and, if you choose a run, that run's settings. Nothing is sent from "
                       "the app, and the file never holds your API key or the papers' text.", wordWrap=True)
        v.addWidget(intro)
        v.addWidget(QLabel("What happened? What did you expect instead?"))
        self.what = QPlainTextEdit()
        self.what.setPlaceholderText("e.g. I ran a queue of 5 papers with the Prebiotic chemistry pack; the third "
                                     "stopped with an error and the window stopped responding.")
        v.addWidget(self.what, 1)
        v.addWidget(QLabel("The run it happened in (optional):"))
        row = QHBoxLayout()
        self.run_edit = QLineEdit(str(run_dir) if run_dir else "")
        self.run_edit.setPlaceholderText("a run's or a queue's results folder")
        row.addWidget(self.run_edit, 1)
        row.addWidget(QPushButton("Choose…", clicked=self._choose_run))
        v.addLayout(row)
        self.results_box = QCheckBox("Include the run's results and the model's answers")
        v.addWidget(self.results_box)
        note = QLabel("Results help find wrong values, but they hold short quotes from the paper. Without them the "
                      "report has the run's settings and summary only.", wordWrap=True)
        mute(note)
        v.addWidget(note)
        self.done_label = QLabel(wordWrap=True)
        self.done_label.setVisible(False)
        v.addWidget(self.done_label)
        buttons = QDialogButtonBox()
        self.save_btn = buttons.addButton("Save report…", QDialogButtonBox.ButtonRole.AcceptRole)
        self.save_btn.clicked.connect(lambda: self.save())
        self.show_btn = buttons.addButton("Show in Finder", QDialogButtonBox.ButtonRole.ActionRole)
        self.show_btn.clicked.connect(self._reveal)
        self.show_btn.setVisible(False)
        self.close_btn = buttons.addButton(QDialogButtonBox.StandardButton.Close)
        self.close_btn.clicked.connect(self.reject)
        v.addWidget(buttons)

    def _choose_run(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "The run's results folder", self.run_edit.text() or
                                                  str(Path.home()))
        if folder:
            self.run_edit.setText(folder)

    def save(self, dest: Optional[Path] = None) -> Optional[Path]:
        if dest is None:
            start = Path.home() / "Desktop"
            name, _ = QFileDialog.getSaveFileName(self, "Save the report", str((start if start.is_dir() else
                                                                                 Path.home()) /
                                                                                problem_report.default_name()),
                                                  "Zip file (*.zip)")
            if not name:
                return None
            dest = Path(name if name.endswith(".zip") else name + ".zip")
        run = Path(self.run_edit.text().strip()).expanduser() if self.run_edit.text().strip() else None
        self.report = problem_report.build(dest, self.what.toPlainText(), run if run and run.is_dir() else None,
                                           self.results_box.isChecked(), self.info)
        missing = run is not None and not run.is_dir()
        self.done_label.setText(f"Saved: {dest}\nSend this file to the developer (by email, or however you were "
                                f"given the app)." + ("\nThe run folder wasn't found, so it isn't in the report."
                                                       if missing else ""))
        self.done_label.setVisible(True)
        self.show_btn.setVisible(True)
        return dest

    def _reveal(self) -> None:
        if self.report is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.report.path.parent)))
