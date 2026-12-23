"""Small reusable widgets."""
from __future__ import annotations
import html
import sys

from PySide6.QtCore import QEvent, QObject, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import (QAbstractItemView, QAbstractScrollArea, QAbstractSpinBox, QApplication, QComboBox, QDialog, QDialogButtonBox,
                               QLabel, QLayout, QLineEdit, QPlainTextEdit, QStyle,
                               QStyledItemDelegate, QTabBar, QTableWidget, QToolButton,
                               QToolTip, QVBoxLayout, QWidget)


# the modifier key's name in instructions ("Cmd + scroll" on macOS, "Ctrl + scroll" elsewhere; Qt maps both to
# ControlModifier)
MOD_KEY = "Cmd" if sys.platform == "darwin" else "Ctrl"


def documents_dir():
    """The user's Documents folder: ~/Documents on macOS; on Windows the one Windows names (often moved into OneDrive)."""
    from pathlib import Path
    if sys.platform == "win32":
        from PySide6.QtCore import QStandardPaths
        found = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        if found:
            return Path(found)
    return Path.home() / "Documents"


def mono_family() -> str:
    """A monospaced font family this system has (for code, paths and prompt text)."""
    if sys.platform == "darwin":
        return "Menlo"
    if sys.platform == "win32":
        return "Consolas"
    from PySide6.QtGui import QFontDatabase
    return QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()


class ExpandingLineEdit(QLineEdit):
    """A one-line text field for text that's often too long to fit: hovering shows
    the full text wrapped, and the button at its right end opens a pop-out editor.
    Same API as QLineEdit (text, setText, editingFinished, ...)."""

    def __init__(self, title: str, hint: str = "", parent=None):
        super().__init__(parent)
        self._title, self._hint = title, hint
        icon = self.style().standardIcon(QStyle.StandardPixmap.SP_FileDialogContentsView)
        self.expand_action = self.addAction(icon, QLineEdit.ActionPosition.TrailingPosition)
        self.expand_action.setToolTip("Show the full text")
        self.expand_action.triggered.connect(self.open_editor)
        self.textChanged.connect(self._update_tooltip)
        self._update_tooltip(self.text())

    def _update_tooltip(self, text: str) -> None:
        parts = []
        if text:
            parts.append(f"<p style='white-space: pre-wrap;'>{html.escape(text)}</p>")
        if self._hint:
            parts.append(f"<p><i>{html.escape(self._hint)}</i></p>")
        # rich text so Qt wraps it instead of showing one very long line
        self.setToolTip(f"<qt>{''.join(parts)}</qt>" if parts else "")

    def open_editor(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(self._title)
        dialog.resize(560, 300)
        layout = QVBoxLayout(dialog)
        if self._hint:
            hint = QLabel(self._hint, wordWrap=True)
            mute(hint)
            layout.addWidget(hint)
        editor = QPlainTextEdit(self.text())
        editor.setReadOnly(self.isReadOnly() or not self.isEnabled())
        layout.addWidget(editor, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        self._editor = editor                    # for tests
        if dialog.exec() == QDialog.DialogCode.Accepted and not editor.isReadOnly():
            new = " ".join(editor.toPlainText().split())     # one line: newlines become spaces
            if new != self.text():
                self.setText(new)
                self.editingFinished.emit()



class ColumnGroupBand(QWidget):
    """A strip above a table naming each block of columns once, centred over the block (the Rows tab's
    categories: Row, Metadata, Experimental Methodology, ...). Its own widget rather than part of the
    header, so the platform's header drawing can't repeat or clip it; it follows scrolling and column
    resizing. `set_groups([(label, first column, last column)])`."""

    def __init__(self, table, parent=None):
        super().__init__(parent)
        self.table = table
        self.groups: list = []
        header = table.horizontalHeader()
        header.sectionResized.connect(lambda *_: self.update())
        header.sectionMoved.connect(lambda *_: self.update())
        header.geometriesChanged.connect(self.update)
        table.horizontalScrollBar().valueChanged.connect(lambda *_: self.update())
        self.setFixedHeight(self.fontMetrics().height() + 10)
        self.setHidden(True)

    def set_groups(self, groups: list) -> None:
        self.groups = list(groups)
        self.setHidden(not self.groups)
        self.update()

    def _span(self, first: int, last: int) -> tuple:
        header = self.table.horizontalHeader()
        left = self.table.frameWidth() + (self.table.verticalHeader().width()
                                          if self.table.verticalHeader().isVisible() else 0)
        return (left + header.sectionViewportPosition(first),
                left + header.sectionViewportPosition(last) + header.sectionSize(last))

    def event(self, e) -> bool:
        if e.type() == QEvent.Type.ToolTip:          # a block's full name (narrow blocks are shortened)
            x = e.position().x() if hasattr(e, "position") else e.pos().x()
            label = next((g[0] for g in self.groups if self._span(g[1], g[2])[0] <= x < self._span(g[1], g[2])[1]), "")
            if label:
                QToolTip.showText(e.globalPos(), label, self)
            else:
                QToolTip.hideText()
            return True
        return super().event(e)

    def paintEvent(self, event) -> None:
        if not self.groups:
            return
        painter = QPainter(self)
        header = self.table.horizontalHeader()
        # the table's columns start after its frame and its row-number column
        left = self.table.frameWidth() + (self.table.verticalHeader().width()
                                          if self.table.verticalHeader().isVisible() else 0)
        right = left + header.viewport().width()
        pal = self.palette()
        base, alt = pal.color(QPalette.ColorRole.Button), pal.color(QPalette.ColorRole.Midlight)
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        for n, (label, first, last) in enumerate(self.groups):
            x0 = left + header.sectionViewportPosition(first)
            x1 = left + header.sectionViewportPosition(last) + header.sectionSize(last)
            x0, x1 = max(x0, left), min(x1, right)
            if x1 <= x0:
                continue
            rect = QRect(x0, 0, x1 - x0, self.height())
            painter.fillRect(rect, alt if n % 2 else base)
            painter.setPen(pal.color(QPalette.ColorRole.Mid))
            painter.drawLine(rect.topRight(), rect.bottomRight())
            painter.drawLine(rect.bottomLeft(), rect.bottomRight())
            painter.setPen(pal.color(QPalette.ColorRole.ButtonText))
            text = painter.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, max(rect.width() - 8, 0))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)     # once, centred over the visible part
        painter.end()


# ---- spaced rows: the style of the app's multi-column lists ------------------------------

ROW_GAP = 7       # px above and below each row's content; a faint line in the middle of the space between rows


class RowSeparatorDelegate(QStyledItemDelegate):
    """Taller rows (long texts wrap onto several lines) with a subtle line between them; `gap` = px above and
    below the text (larger for lists of long texts, e.g. the pack editor's rules)."""

    def __init__(self, parent=None, gap: int = ROW_GAP):
        super().__init__(parent)
        self.gap = gap

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        return QSize(size.width(), size.height() + 2 * self.gap)

    def paint(self, painter, option, index):
        g = self.gap
        option.rect.adjust(0, g, 0, -g)          # the text sits inside the gap
        super().paint(painter, option, index)
        option.rect.adjust(0, -g, 0, g)
        if index.row() < index.model().rowCount() - 1:
            line = QColor(option.palette.text().color())
            line.setAlphaF(0.14)
            painter.save()
            painter.setPen(QPen(line, 1))
            y = option.rect.bottom()
            painter.drawLine(option.rect.left(), y, option.rect.right(), y)
            painter.restore()


class SpacedRows(QStyledItemDelegate):
    """Rows `gap` px taller above and below, no lines (trees, where a line under every row is clutter)."""

    def __init__(self, parent=None, gap: int = 4):
        super().__init__(parent)
        self.gap = gap

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        return QSize(size.width(), size.height() + 2 * self.gap)


def in_cell(widget: QWidget) -> QWidget:
    """A cell widget (combo box, spin box) kept at its natural height, centred in the taller row; find it again
    with `table.cellWidget(r, c).findChild(...)`."""
    holder = QWidget()
    v = QVBoxLayout(holder)
    v.setContentsMargins(2, ROW_GAP, 2, ROW_GAP)
    v.addWidget(widget, alignment=Qt.AlignmentFlag.AlignVCenter)
    return holder


def clear_cell_widgets(table) -> None:
    """Take a table's cell widgets away now. Replaced ones are only deleted later, by the event loop they were replaced
    in -- in a window opened with exec() from a handler that is not until it closes, so a refill drew them in their
    old places over the new ones (the Variable categories window after choosing another data pack)."""
    for r in range(table.rowCount()):
        for c in range(table.columnCount()):
            w = table.cellWidget(r, c)
            if w is not None:
                w.hide()
                table.removeCellWidget(r, c)


class CollapsibleSection(QWidget):
    """A titled group of settings, closed until its title is clicked (the run options). Add the
    settings to `body` (a QVBoxLayout)."""

    def __init__(self, title: str, expanded: bool = False, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        self.toggle = QToolButton(text=title, checkable=True, checked=expanded)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.toggle.setFont(QApplication.font())       # a heading's size, not a tool button's small text (macOS)
        self.toggle.setStyleSheet("QToolButton { border: none; font-weight: 600; padding-top: 6px; }")
        self.toggle.toggled.connect(self.set_expanded)
        v.addWidget(self.toggle)
        self.content = QWidget(visible=expanded)
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(18, 0, 0, 2)
        self.body.setSpacing(4)
        v.addWidget(self.content)

    def set_expanded(self, on: bool) -> None:
        self.content.setVisible(on)
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        if self.toggle.isChecked() != on:
            self.toggle.setChecked(on)

    def is_expanded(self) -> bool:
        return self.toggle.isChecked()


class WheelGuard(QObject):
    """App-wide: a dropdown or number box changes with the scroll wheel only after the user clicked it, until it loses
    focus. Otherwise the wheel scrolls the nearest scroll area behind it, so scrolling a page past one no longer
    changes its value (the Model dropdown and the digitizer's coordinate system changed while
    scrolling past). Keyboard focus alone (a window giving its first field focus) doesn't count."""

    FIELDS = (QComboBox, QAbstractSpinBox)

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and isinstance(obj, self.FIELDS):
            obj._wheel_armed = True
            obj.setFocus(Qt.FocusReason.MouseFocusReason)   # a click gives focus on macOS too
        elif kind == QEvent.Type.FocusOut and isinstance(obj, self.FIELDS):
            obj._wheel_armed = False
        elif kind == QEvent.Type.Wheel and isinstance(obj, self.FIELDS) \
                and not (getattr(obj, "_wheel_armed", False) and obj.hasFocus()):
            area = obj.parentWidget()
            while area is not None and not isinstance(area, QAbstractScrollArea):
                area = area.parentWidget()
            if area is not None:            # Qt doesn't pass a re-sent wheel event up itself
                QApplication.sendEvent(area.viewport(), event)
            return True
        return False


def install_wheel_guard(app: QApplication) -> WheelGuard:
    """Install WheelGuard on the application (once; kept on the app so it lives as long)."""
    guard = getattr(app, "_wheel_guard", None)
    if guard is None:
        guard = WheelGuard(app)
        app.installEventFilter(guard)
        app._wheel_guard = guard
    return guard


def bring_to_front(window) -> None:
    """A window the app opens without a modal loop of its own (a review, the plot digitizer): shown, in front of the
    others and given the keyboard -- a bare show() can leave it behind the window that opened it."""
    window.showNormal() if window.isMinimized() else window.show()
    window.raise_()
    window.activateWindow()


def raise_modal_window() -> None:
    """Bring the top modal window (a message box, a review) in front of the others and give it the keyboard."""
    w = QApplication.activeModalWidget()
    if w is not None and w.isVisible():
        w.raise_()
        w.activateWindow()


def install_modal_raiser(app: QApplication) -> None:
    """When the app comes back to the front, its top modal window comes too (a message box left
    open while switching to another desktop came back UNDER the review window, which it still blocked -- the app
    looked frozen). Once per app."""
    if getattr(app, "_modal_raiser", False):
        return
    from PySide6.QtCore import QTimer

    def on_state(state) -> None:
        if state == Qt.ApplicationState.ApplicationActive:
            QTimer.singleShot(0, raise_modal_window)        # after the window system has restacked
    app.applicationStateChanged.connect(on_state)
    app._modal_raiser = True


class _KeepOnScreen(QObject):
    """Every window the app opens stays inside the usable part of its screen (above the Dock, under the menu bar): a
    window opened from one that fills the screen came out lower, its bottom under the Dock. On a window's show (and
    each later one) it is moved up / left into the screen's available area, and made shorter or narrower only when it
    is larger than that area. The window system may still move a new window a moment after it shows (macOS offsets a
    dialog from its parent), so moves and resizes in the first SETTLE_SEC after a show are corrected too; later ones
    are the user's own and left alone."""

    SETTLE_SEC = 1.5

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind in (QEvent.Type.Show, QEvent.Type.Move, QEvent.Type.Resize) and isinstance(obj, QWidget) and \
                obj.isWindow() and obj.windowType() in (Qt.WindowType.Window, Qt.WindowType.Dialog):
            import time
            from PySide6.QtCore import QTimer
            now = time.monotonic()
            if kind == QEvent.Type.Show:
                obj._shown_at = now
            elif now - getattr(obj, "_shown_at", -1e9) > self.SETTLE_SEC:
                return False
            QTimer.singleShot(0, lambda w=obj: keep_on_screen(w))   # after the window system has placed it
        return False


def keep_on_screen(window: QWidget) -> None:
    """Moves (and if need be shrinks) `window` so that its frame lies inside its screen's available area."""
    try:
        if not window.isVisible() or window.isFullScreen() or window.isMaximized():
            return
        screen = window.screen()
    except RuntimeError:                       # deleted meanwhile
        return
    if screen is None:
        return
    area = screen.availableGeometry()
    frame = window.frameGeometry()
    extra_w, extra_h = frame.width() - window.width(), frame.height() - window.height()   # title bar, borders
    w, h = window.width(), window.height()
    if frame.width() > area.width():
        w = max(window.minimumWidth(), area.width() - extra_w)
    if frame.height() > area.height():
        h = max(window.minimumHeight(), area.height() - extra_h)
    if (w, h) != (window.width(), window.height()):
        window.resize(w, h)
        frame = window.frameGeometry()
    x = min(max(frame.left(), area.left()), area.right() + 1 - frame.width())
    y = min(max(frame.top(), area.top()), area.bottom() + 1 - frame.height())
    x, y = max(x, area.left()), max(y, area.top())          # a window larger than the area: its top-left shows
    if (x, y) != (frame.left(), frame.top()):
        window.move(x, y)


def install_screen_keeper(app: QApplication) -> None:
    """Keeps every window the app opens inside the usable screen area (_KeepOnScreen). Once per app."""
    if getattr(app, "_screen_keeper", None) is not None:
        return
    app._screen_keeper = _KeepOnScreen(app)
    app.installEventFilter(app._screen_keeper)


class _RefitOnShow(QObject):
    """Refits a styled table's rows when it becomes visible, if changes arrived while it was hidden."""

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show and getattr(obj, "_refit_pending", False):
            obj._refit_pending = False
            obj._refit_timer.start()
        return False


class GroupedTabBar(QTabBar):
    """A tab bar whose tabs carry a group (`setTabData(index, name)`, a themes.MARKS name): each tab gets a faint
    tint of its group's colour and a thin line of it along its lower edge, so related tabs read as one block."""

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        from parameter_extractor.gui.themes import MARKS
        painter = QPainter(self)
        try:
            for index in range(self.count()):
                colour = MARKS.get(self.tabData(index) or "")
                if colour is None or not self.isTabVisible(index):
                    continue
                rect = self.tabRect(index).adjusted(1, 1, -1, 0)
                if not rect.intersects(event.rect()):
                    continue
                tint = QColor(colour)
                selected = index == self.currentIndex()
                tint.setAlpha(46 if selected else 26)
                painter.fillRect(rect, tint)
                line = QColor(colour)
                line.setAlpha(255 if selected else 170)
                painter.fillRect(QRect(rect.left(), rect.bottom() - (3 if selected else 1), rect.width(),
                                       4 if selected else 2), line)
        finally:
            painter.end()


def style_own(widget, rules: str) -> None:
    """A widget's own look (`rules`: 'color: ...; font-size: ...;') that its tooltip doesn't take. A style sheet
    without a selector reaches the tooltip too -- a muted label's tooltip came out in the muted colour, faint on Art
    Deco -- so the rules go to the widgets marked with the `ownStyle` property only."""
    widget.setProperty("ownStyle", True)
    widget.setStyleSheet(f'*[ownStyle="true"] {{ {rules} }}')


def mute(widget) -> None:
    """Secondary text in the palette's placeholder colour (its tooltip as every other)."""
    style_own(widget, "color: palette(placeholder-text);")


def style_rows(table: QTableWidget, delegate: "RowSeparatorDelegate" = None) -> None:
    """The spaced-rows style for a multi-column list: no grid, a faint line between rows, long texts wrapped (no
    '...'), row heights following the column widths (refitted once the layout settles). The default for every
    scrollable multi-column list of settings."""
    table.setShowGrid(False)
    table.setWordWrap(True)
    table.setTextElideMode(Qt.TextElideMode.ElideNone)
    table.setItemDelegate(delegate or RowSeparatorDelegate(table))
    table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    # ONE refit per burst of changes: every inserted row and every cell filled used to queue its own
    # resizeRowsToContents -- filling a 277-compound table queued ~1,100 full passes (1.7M size hints, ~45 s to open
    # the pack editor). A single-shot timer restarted by each change runs once, after the burst; a hidden table
    # (another tab) is refitted when it is shown.
    timer = QTimer(table)
    timer.setSingleShot(True)
    timer.setInterval(0)

    def refit_now():
        if table.isVisible():
            table.resizeRowsToContents()
        else:
            table._refit_pending = True
    timer.timeout.connect(refit_now)
    refit = lambda *_: timer.start()
    table.horizontalHeader().sectionResized.connect(refit)
    table.model().rowsInserted.connect(refit)
    table.model().dataChanged.connect(refit)
    table._refit_timer = timer
    table.installEventFilter(_RefitOnShow(table))


def fit_to_screen(window: QWidget, width: int, height: int, margin: int = 24) -> None:
    """Open `window` at width x height, but never larger than the screen it opens on (its parent's, else the one under
    the mouse), and centred there (the Data packs window opened past the edge of a laptop screen
    until its title bar was double-clicked)."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QCursor, QGuiApplication
    parent = window.parentWidget()
    screen = (parent.screen() if parent is not None else None) or QGuiApplication.screenAt(QCursor.pos()) \
        or QGuiApplication.primaryScreen()
    if screen is None:
        window.resize(width, height)
        return
    area = screen.availableGeometry()
    title = 30                                         # the title bar, outside the size given here
    w = max(min(width, area.width() - 2 * margin), 200)
    h = max(min(height, area.height() - 2 * margin - title), 160)
    window.resize(w, h)
    window.move(area.center() - QPoint(w // 2, (h + title) // 2))


class ClampedText(QWidget):
    """Read-only, selectable text that shows at most `lines` lines and scrolls past them (a
    figure's caption read from the PDF can run on for a page). Short text takes only its own height.
    `setText` / `text` as a QLabel's."""

    def __init__(self, text: str = "", lines: int = 4, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QFrame, QSizePolicy, QTextEdit
        self.lines = lines
        self.view = QTextEdit(readOnly=True)
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.viewport().setAutoFillBackground(False)
        self.view.setStyleSheet("QTextEdit { background: transparent; }")
        self.view.document().setDocumentMargin(0)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.view)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setText(text)

    def setText(self, text: str) -> None:
        self._text = text or ""
        self.view.setPlainText(self._text)
        self._fit()

    def text(self) -> str:
        return self._text

    def setFont(self, font) -> None:
        self.view.setFont(font)
        self._fit()

    def setStyleSheet(self, sheet: str) -> None:
        self.view.setStyleSheet("QTextEdit { background: transparent; " + sheet + " }")
        self._fit()

    def _fit(self) -> None:
        doc = self.view.document()
        width = max(100, self.view.viewport().width() or self.width() or 600)
        doc.setTextWidth(width)
        doc.documentLayout().documentSize()            # laid out at this width
        total = 0                                     # the laid-out lines: their own height, whole lines only
        block = doc.begin()
        while block.isValid():
            total += max(1, block.layout().lineCount())
            block = block.next()
        height = doc.size().height()
        line = height / max(1, total)
        shown = min(total, self.lines)
        self.setFixedHeight(int(round(shown * line)) + (2 if shown == total else 0))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()


class ElidedLabel(QLabel):
    """One line of plain text that ends in '…' where it doesn't fit, its whole text on hover (the
    data pack's description ran off the window's edge mid-word). `setText` / `text` as a QLabel's (`text` whole)."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QSizePolicy
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setText(text)

    def setText(self, text: str) -> None:
        self._full = text or ""
        self._elide()

    def text(self) -> str:
        return self._full

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, max(self.width(), 0))
        super().setText(shown)


class FlowLayout(QLayout):
    """Widgets in a row that wraps onto the next line when the space is too narrow (Qt's flow layout example):
    a row of buttons in a narrow column stays whole instead of forcing the column wider."""

    def __init__(self, parent=None, spacing: int = 6):
        super().__init__(parent)
        self._items: list = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._place(QRect(0, 0, width, 0), move=False)

    def setGeometry(self, rect) -> None:
        super().setGeometry(rect)
        self._place(rect, move=True)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _place(self, rect, move: bool) -> int:
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line = area.x(), area.y(), 0
        gap = self.spacing()
        for item in self._items:
            if item.widget() is not None and item.widget().isHidden():
                continue
            hint = item.sizeHint()
            if x + hint.width() > area.right() + 1 and line > 0:
                x, y, line = area.x(), y + line + gap, 0
            if move:
                item.setGeometry(QRect(x, y, hint.width(), hint.height()))
            x += hint.width() + gap
            line = max(line, hint.height())
        return y + line - rect.y() + m.bottom()
