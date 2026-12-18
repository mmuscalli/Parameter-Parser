"""
"Review new variables" for a run of several papers: ONE window, the papers listed on the left, each paper's review
(gui/variable_review.VariableReviewDialog, embedded) on the right; ◀ / ▶ or the list move between them, and "Build the
datasets" ends the review for all of them at once.

Each paper's page is made when it is first opened. A choice ticked Remember on a paper is taken over by the same
variable on the papers opened after it (marked "as chosen for paper N"); a page opened before that keeps its own.
Pages never opened add nothing but the choices taken over; their other variables are left out undecided (flagged, as
in a run without a review). The queue builds the papers in order afterwards
(paper_queue.to_review / finish_paper, ingestion.new_variables.carry_decisions), so remembered choices reach the
registry exactly as a paper-by-paper review would.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                               QSplitter, QStackedWidget, QVBoxLayout, QWidget)

from parameter_extractor.gui.widgets import fit_to_screen, mute


@dataclass
class PaperReview:
    """One paper's part of the review."""
    heading: str                      # 'Paper 3 of 39 · label · title'
    short: str                        # its line in the list
    name: str                         # how a page names it ('paper 3 (eder1994)')
    groups: list
    unfound: List[str]
    registry: object
    decisions: list = field(default_factory=list)    # set when the window is accepted


class QueueReviewDialog(QDialog):
    def __init__(self, papers: List[PaperReview], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Review new variables")
        fit_to_screen(self, 1450, 860)
        self.papers = papers
        self.pages: Dict[int, QWidget] = {}
        self.visited: set = set()

        self.list = QListWidget()
        self.list.setWordWrap(True)
        for p in papers:
            n = len(p.groups)
            item = QListWidgetItem(f"{p.short}\n{n} variable{'s' if n != 1 else ''}"
                                   + (f", {len(p.unfound)} not found" if p.unfound else ""))
            item.setToolTip(p.heading)
            self.list.addItem(item)
        self.stack = QStackedWidget()
        intro = QLabel(f"{len(papers)} paper(s) report values with no column yet. Go through them with ◀ / ▶ or the "
                       "list; nothing is built until you click <b>Build the datasets</b>. A choice with Remember "
                       "ticked is taken over by the papers you open after it.", wordWrap=True)
        mute(intro)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(QLabel("Papers"))
        lv.addWidget(self.list, 1)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(left)
        split.addWidget(self.stack)
        split.setStretchFactor(1, 1)
        split.setSizes([280, 1150])

        self.prev_btn = QPushButton("◀  Previous paper", clicked=lambda: self.go(self.current() - 1))
        self.next_btn = QPushButton("Next paper  ▶", clicked=lambda: self.go(self.current() + 1))
        self.where = QLabel()
        mute(self.where)
        self.build_btn = QPushButton("Build the datasets", clicked=self._finish)
        self.build_btn.setDefault(True)
        row = QHBoxLayout()
        row.addWidget(self.prev_btn)
        row.addWidget(self.next_btn)
        row.addSpacing(12)
        row.addWidget(self.where, 1)
        row.addWidget(self.build_btn)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(split, 1)
        layout.addLayout(row)
        self.list.currentRowChanged.connect(self._show)
        if papers:
            self.list.setCurrentRow(0)

    # ---- pages -------------------------------------------------------------------------------------------------------

    def current(self) -> int:
        return self.list.currentRow()

    def go(self, index: int) -> None:
        if 0 <= index < len(self.papers):
            self.list.setCurrentRow(index)

    def page(self, index: int):
        """The paper's review page, made the first time (taking over the choices remembered on the pages made
        before it, earlier papers first)."""
        if index not in self.pages:
            from parameter_extractor.gui.variable_review import VariableReviewDialog
            p = self.papers[index]
            page = VariableReviewDialog(p.groups, p.unfound, p.registry, parent=self, paper=p.heading, embedded=True)
            earlier = {}
            for j in sorted(self.pages):
                if j < index:
                    for d in self.pages[j].decisions():
                        if d.remember and d.action != "ignore":
                            earlier[(d.kind, d.alias_name)] = (d, self.papers[j].name)
            page.carry_over(earlier)
            self.pages[index] = page
            self.stack.addWidget(page)
        return self.pages[index]

    def _show(self, index: int) -> None:
        if not 0 <= index < len(self.papers):
            return
        self.stack.setCurrentWidget(self.page(index))
        self.visited.add(index)
        item = self.list.item(index)
        if not item.text().startswith("✓ "):
            item.setText("✓ " + item.text())
        self.prev_btn.setEnabled(index > 0)
        self.next_btn.setEnabled(index + 1 < len(self.papers))
        self.where.setText(f"Paper {index + 1} of {len(self.papers)} with new variables · {len(self.visited)} opened")

    # ---- result ------------------------------------------------------------------------------------------------------

    def problems(self) -> Optional[tuple]:
        """(index, problems) of the first paper whose choices can't be built, else None."""
        for i in range(len(self.papers)):
            issues = self.page(i).problems()
            if issues:
                return i, issues
        return None

    def _finish(self) -> None:
        unopened = len(self.papers) - len(self.visited)
        if unopened and QMessageBox.question(
                self, "Build the datasets?",
                f"{unopened} paper(s) weren't opened: their new variables aren't added (choices remembered on the "
                f"papers you did open still apply to them). Build anyway?") != QMessageBox.StandardButton.Yes:
            return
        bad = self.problems()
        if bad:
            index, issues = bad
            self.go(index)
            QMessageBox.warning(self, "Check the columns", f"{self.papers[index].heading}\n\n" + "\n".join(issues))
            return
        for i, p in enumerate(self.papers):
            p.groups = self.page(i).groups            # the page's order; the same objects, edits included
            p.decisions = self.page(i).decisions()
            if i not in self.visited:                 # not looked at: only what it took over; the rest stays
                p.decisions = [d for d in p.decisions if d.action != "ignore"]     # undecided (flagged)
        self.accept()

    def reject(self) -> None:
        """Closing adds nothing from any paper (asked first: the choices made so far are lost)."""
        if self.visited and QMessageBox.question(
                self, "Close the review?", "Close without adding any new variables to any paper's dataset? The "
                "datasets are built without them.") != QMessageBox.StandardButton.Yes:
            return
        for p in self.papers:
            p.decisions = []
        super().reject()
