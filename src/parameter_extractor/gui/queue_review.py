"""
"Review new variables" for a run of several papers: ONE window, the papers listed on the left, each paper's review
(gui/variable_review.VariableReviewDialog, embedded) on the right; ◀ / ▶ or the list move between them, and "Build the
datasets" ends the review for all of them at once (asked first: it builds every paper, reviewed or not).

The list shows each paper as a card (`_PaperCard`, drawn by a delegate): its state -- not opened yet, open now, or
reviewed (opened and moved on from) -- its number and name, how many variables it has, and its title.

Each paper's page is made when it is first opened. A choice ticked Remember on a paper is taken over by the same
variable on the papers opened after it (marked "as chosen for paper N"); a page opened before that keeps its own.
Pages never opened add nothing but the choices taken over; their other variables are left out undecided (flagged, as
in a run without a review). The queue builds the papers in order afterwards
(paper_queue.to_review / finish_paper, ingestion.new_variables.carry_decisions), so remembered choices reach the
registry exactly as a paper-by-paper review would.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPalette, QPen
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                               QSplitter, QStackedWidget, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from parameter_extractor.gui import themes
from parameter_extractor.gui.widgets import fit_to_screen, mute, style_own

NEW, OPEN, REVIEWED = "new", "open", "reviewed"      # a paper's state in the list
CARD_ROLE = Qt.ItemDataRole.UserRole + 1             # the card's paper (its index)


def split_heading(heading: str) -> Tuple[str, str]:
    """'Paper 3 of 39 · kim2017 · Its title' -> ('Paper 3 of 39 · kim2017', 'Its title'); 'kim2017 · Its title' ->
    ('kim2017', 'Its title'); without a title, (heading, '')."""
    parts = heading.split(" · ")
    if parts[0].startswith("Paper ") and len(parts) >= 3:
        return " · ".join(parts[:2]), " · ".join(parts[2:])
    if len(parts) >= 2 and not parts[0].startswith("Paper "):
        return parts[0], " · ".join(parts[1:])
    return heading, ""


@dataclass
class PaperReview:
    """One paper's part of the review."""
    heading: str                      # 'Paper 3 of 39 · label · title'
    short: str                        # its name in the list ('3. label')
    name: str                         # how a page names it ('paper 3 (eder1994)')
    groups: list
    unfound: List[str]
    registry: object
    decisions: list = field(default_factory=list)    # set when the window is accepted


class _PaperCard(QStyledItemDelegate):
    """A paper in the list as a card: a state mark, its number and name in bold with its variables at the right, its
    title under them (muted, cut to the width)."""
    PAD, GAP, MARK = 9, 6, 16

    def __init__(self, dialog: "QueueReviewDialog"):
        super().__init__(dialog)
        self.dialog = dialog

    def sizeHint(self, option, index) -> QSize:
        fm = QFontMetrics(option.font)
        return QSize(200, int(2 * self.PAD + 2 * fm.height() + 3 + self.GAP))

    def mark_rect(self, rect, font) -> QRectF:
        """Where a card's state mark is drawn (a click there ticks or unticks it)."""
        r = QRectF(rect).adjusted(3, self.GAP / 2, -3, -self.GAP / 2)
        fm = QFontMetrics(font)
        x0, y0 = r.left() + self.PAD, r.top() + self.PAD
        return QRectF(x0, y0 + (fm.height() - self.MARK) / 2, self.MARK, self.MARK)

    def editorEvent(self, event, model, option, index) -> bool:
        """A click on the mark: the paper marked reviewed, or not (the paper shown stays the same)."""
        from PySide6.QtCore import QEvent
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease,
                            QEvent.Type.MouseButtonDblClick) \
                and self.mark_rect(option.rect, option.font).adjusted(-4, -4, 4, 4).contains(event.position()):
            if event.type() == QEvent.Type.MouseButtonRelease:
                self.dialog.toggle_reviewed(index.data(CARD_ROLE))
            return True
        return super().editorEvent(event, model, option, index)

    def paint(self, p: QPainter, option, index) -> None:
        d = self.dialog
        i = index.data(CARD_ROLE)
        paper, state = d.papers[i], d.state(i)
        pal = option.palette
        r = QRectF(option.rect).adjusted(3, self.GAP / 2, -3, -self.GAP / 2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        accent = pal.color(QPalette.ColorRole.Highlight)
        text = pal.color(QPalette.ColorRole.Text)
        muted = pal.color(QPalette.ColorRole.PlaceholderText)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(accent) if selected else QColor(pal.color(QPalette.ColorRole.AlternateBase if hover
                                                                else QPalette.ColorRole.Base))
        if selected:
            fill.setAlphaF(0.22)
        line = QColor(accent) if selected else QColor(muted)
        if not selected:
            line.setAlphaF(0.35)
        p.setPen(QPen(line, 1.5 if selected else 1.0))
        p.setBrush(fill)
        p.drawRoundedRect(r, 7, 7)

        fm = QFontMetrics(option.font)
        x0, y0 = r.left() + self.PAD, r.top() + self.PAD
        # the state mark: an empty ring (not opened), a ring with a dot (open now), a tick (reviewed)
        mark = self.mark_rect(option.rect, option.font)
        if state == REVIEWED:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(themes.MARKS["ok"]))
            p.drawEllipse(mark)
            p.setPen(QPen(QColor("white"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            c = mark.center()
            p.drawPolyline([c + QPointF(-4, 0), c + QPointF(-1, 3), c + QPointF(4, -3)])
        elif state == OPEN:
            p.setPen(QPen(accent, 1.8))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(mark.adjusted(1, 1, -1, -1))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(accent)
            p.drawEllipse(mark.adjusted(5, 5, -5, -5))
        else:
            p.setPen(QPen(muted, 1.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(mark.adjusted(1, 1, -1, -1))

        tx, right = x0 + self.MARK + 8, r.right() - self.PAD
        n = len(paper.groups)
        count = f"{n} variable{'s' if n != 1 else ''}" + (f" · {len(paper.unfound)} not found" if paper.unfound else "")
        small = QFont(option.font)
        small.setPointSizeF(option.font.pointSizeF() * 0.9)
        sfm = QFontMetrics(small)
        cw = sfm.horizontalAdvance(count)
        p.setFont(small)
        p.setPen(muted)
        p.drawText(QRectF(right - cw, y0, cw, fm.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, count)
        bold = QFont(option.font)
        bold.setBold(True)
        p.setFont(bold)
        p.setPen(text)
        room = max(10.0, right - cw - 8 - tx)
        p.drawText(QRectF(tx, y0, room, fm.height()), Qt.AlignmentFlag.AlignVCenter,
                   QFontMetrics(bold).elidedText(paper.short, Qt.TextElideMode.ElideRight, int(room)))
        title = split_heading(paper.heading)[1]
        if title:
            p.setFont(small)
            p.setPen(muted)
            p.drawText(QRectF(tx, y0 + fm.height() + 3, right - tx, sfm.height()), Qt.AlignmentFlag.AlignVCenter,
                       sfm.elidedText(title, Qt.TextElideMode.ElideRight, int(right - tx)))
        p.restore()


class QueueReviewDialog(QDialog):
    def __init__(self, papers: List[PaperReview], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Review new variables")
        fit_to_screen(self, 1450, 860)
        self.papers = papers
        self.pages: Dict[int, QWidget] = {}
        self.visited: set = set()
        self.reviewed: set = set()            # opened, then moved on from
        self._shown = -1

        self.list = QListWidget()
        self.list.setItemDelegate(_PaperCard(self))
        self.list.setMouseTracking(True)
        self.list.setFrameShape(QListWidget.Shape.NoFrame)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        style_own(self.list, "QListWidget { background: transparent; }")
        for i, p in enumerate(papers):
            item = QListWidgetItem()
            item.setData(CARD_ROLE, i)
            item.setToolTip(p.heading)
            self.list.addItem(item)
        self.stack = QStackedWidget()
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 6, 0)
        lv.setSpacing(2)
        head = QLabel("Papers")
        style_own(head, "font-weight: 600; font-size: 14px;")
        self.tally = QLabel()
        mute(self.tally)
        lv.addWidget(head)
        lv.addWidget(self.tally)
        lv.addSpacing(4)
        lv.addWidget(self.list, 1)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(left)
        split.addWidget(self.stack)
        split.setStretchFactor(1, 1)
        split.setSizes([290, 1140])

        self.prev_btn = QPushButton("◀  Previous paper", clicked=self.previous)
        self.next_btn = QPushButton("Next paper  ▶", clicked=self.next)
        self.prev_btn.setToolTip("Shift+Tab")
        self.next_btn.setToolTip("Tab: marks this paper reviewed and opens the next")
        from PySide6.QtGui import QKeySequence, QShortcut
        for key, go in (("Tab", self.next), ("Shift+Tab", self.previous), ("Backtab", self.previous),
                        ("Shift+Backtab", self.previous)):        # Shift+Tab arrives as Backtab on some systems
            QShortcut(QKeySequence(key), self, activated=go, context=Qt.ShortcutContext.WindowShortcut)
        self.where = QLabel()
        mute(self.where)
        self.build_btn = QPushButton("Build the datasets…", clicked=self._finish)
        self.build_btn.setToolTip("Builds every paper's dataset with the choices made here (asked first). Papers "
                                  "not opened add only the choices taken over from the papers you reviewed.")
        self.next_btn.setDefault(True)
        row = QHBoxLayout()
        row.addWidget(self.prev_btn)
        row.addWidget(self.next_btn)
        row.addSpacing(12)
        row.addWidget(self.where, 1)
        row.addWidget(self.build_btn)

        layout = QVBoxLayout(self)
        layout.addWidget(split, 1)
        layout.addLayout(row)
        self.list.currentRowChanged.connect(self._show)
        if papers:
            self.list.setCurrentRow(0)

    # ---- pages -------------------------------------------------------------------------------------------------------

    def current(self) -> int:
        return self.list.currentRow()

    def state(self, index: int) -> str:
        """NEW (not opened yet), OPEN (on screen, or opened and not moved on from) or REVIEWED."""
        if index in self.reviewed:
            return REVIEWED
        return OPEN if index in self.visited else NEW

    def go(self, index: int) -> None:
        if 0 <= index < len(self.papers):
            self.list.setCurrentRow(index)

    def next(self) -> None:
        """This paper marked reviewed, and the next one opened."""
        i = self.current()
        if i >= 0:
            self.reviewed.add(i)
        if i + 1 < len(self.papers):
            self.go(i + 1)
        else:
            self._update()

    def previous(self) -> None:
        self.go(self.current() - 1)

    def toggle_reviewed(self, index: int) -> None:
        """The mark clicked: reviewed, or not any more."""
        if index in self.reviewed:
            self.reviewed.discard(index)
        else:
            self.reviewed.add(index)
            self.visited.add(index)          # ticked by hand: it counts as looked at
        self._update()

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
        self._shown = index
        self.stack.setCurrentWidget(self.page(index))
        self.visited.add(index)
        self._update()

    def _update(self) -> None:
        index = self._shown
        self.prev_btn.setEnabled(index > 0)
        self.next_btn.setEnabled(index + 1 < len(self.papers))
        self.where.setText(f"Paper {index + 1} of {len(self.papers)}")
        n, unopened = len(self.papers), len(self.papers) - len(self.visited)
        self.tally.setText(f"{len(self.reviewed)} of {n} reviewed" + (f" · {unopened} not opened yet"
                                                                      if unopened else ""))
        self.list.viewport().update()

    # ---- result ------------------------------------------------------------------------------------------------------

    def problems(self) -> Optional[tuple]:
        """(index, problems) of the first paper whose choices can't be built, else None."""
        for i in range(len(self.papers)):
            issues = self.page(i).problems()
            if issues:
                return i, issues
        return None

    def confirm_text(self) -> str:
        """What 'Build the datasets' is about to do, in words (asked before it does)."""
        n, opened = len(self.papers), len(self.visited)
        text = f"Build the datasets of all {n} paper(s) with the choices made here?"
        if opened < n:
            text += (f"\n\nYou have opened {opened} of them. The {n - opened} not opened add none of their new "
                     f"variables, except choices remembered on the papers you reviewed; the rest are left out, "
                     f"flagged.")
        return text

    def _ask(self, text: str) -> bool:
        box = QMessageBox(QMessageBox.Icon.Question, "Build the datasets?", text, parent=self)
        build = box.addButton("Build the datasets", QMessageBox.ButtonRole.AcceptRole)
        keep = box.addButton("Keep reviewing", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep)
        box.exec()
        return box.clickedButton() is build

    def _finish(self) -> None:
        if self._ask(self.confirm_text()):
            self.build()

    def build(self) -> bool:
        """The choices handed over (nothing asked); False when a paper's choices can't be built (it is shown)."""
        bad = self.problems()
        if bad:
            index, issues = bad
            self.go(index)
            QMessageBox.warning(self, "Check the columns", f"{self.papers[index].heading}\n\n" + "\n".join(issues))
            return False
        for i, p in enumerate(self.papers):
            p.groups = self.page(i).groups            # the page's order; the same objects, edits included
            p.decisions = self.page(i).decisions()
            if i not in self.visited:                 # not looked at: only what it took over; the rest stays
                p.decisions = [d for d in p.decisions if d.action != "ignore"]     # undecided (flagged)
        self.accept()
        return True

    def reject(self) -> None:
        """Closing adds nothing from any paper (asked first: the choices made so far are lost)."""
        if self.visited and QMessageBox.question(
                self, "Close the review?", "Close without adding any new variables to any paper's dataset? The "
                "datasets are built without them.") != QMessageBox.StandardButton.Yes:
            return
        for p in self.papers:
            p.decisions = []
        super().reject()
