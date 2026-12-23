"""The results' Figures, Tables, Equations and Summary tabs: framed images and the same text formatting on every tab.

- `CardList`: a scrolling column of cards, one per figure / table / equation. A card: the name, chips (its state) and
  its page on one line; the image centred on a tinted mat, scaled to the window (never enlarged; double-click opens
  it full size); the caption; then the facts that belong to that kind (how a figure was read, how many dataset values
  cite a table, an equation's LaTeX with Copy). Images are decoded when first drawn, at the size shown.
- `SummaryView`: the run at a glance -- the paper, a row of numbers, the files, the figures, the variables beyond the
  data pack, and what each step cost and took.
Both have `toPlainText()` (what they say, for tests and copying). Colours come from the palette and themes.MARKS, so
the cards follow the theme.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QRectF, QSize, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QGuiApplication, QImageReader, QPainter, QPixmap, QTextDocumentFragment
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QLabel, QPushButton, QScrollArea,
                               QSizePolicy, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from parameter_extractor.gui import widgets  # noqa: E402
from parameter_extractor.gui import themes
from parameter_extractor.gui.run_progress import clock

CARD_MAX = 1120             # a card's widest (wider windows centre the column)
IMAGE_MAX_H = 760           # a tall image is scaled to this height
MAT_PAD = 14


def _plain(text: str) -> str:
    return QTextDocumentFragment.fromHtml(text).toPlainText() if "<" in text or "&" in text else text


def _label(text: str = "", size: float = 0, weight: int = 0, muted: bool = False, wrap: bool = True,
           selectable: bool = False, rich: bool = False) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(wrap)
    label.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
    style = []
    if size:
        style.append(f"font-size: {size}px;")
    if weight:
        style.append(f"font-weight: {weight};")
    if muted:
        style.append("color: palette(placeholder-text);")
    if style:
        from parameter_extractor.gui.widgets import style_own
        style_own(label, " ".join(style))
    if selectable:
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


def chip(text: str, mark: str = "muted") -> QLabel:
    """A small rounded label in a MARKS colour (a figure's state, a page)."""
    c = themes.MARKS[mark]
    label = QLabel(text)
    label.setStyleSheet(f"color: {c.name()}; border: 1px solid {c.name()}; border-radius: 8px; padding: 1px 8px; "
                        f"font-size: 11px; font-weight: 600;")
    label.setFixedHeight(18)                       # a radius over half the height is ignored: square corners
    label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return label


# ---- an image, framed ---------------------------------------------------------------------------------------------

class ImageView(QWidget):
    """An image file shown at most at its own size, scaled to `fit(width)`; decoded when first drawn, at the size
    shown (a supplement can have dozens of figures). Double-click opens it full size."""

    def __init__(self, path: str, parent=None):
        super().__init__(parent)
        self.path = path
        reader = QImageReader(path)
        self.natural = reader.size() if reader.size().isValid() else QSize(600, 400)
        self._pixmap: Optional[QPixmap] = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Double-click to open the image full size.")
        self.fit(self.natural.width())

    def fit(self, width: int) -> None:
        w = max(40, min(self.natural.width(), width))
        h = self.natural.height() * w / max(1, self.natural.width())
        if h > IMAGE_MAX_H:
            w, h = w * IMAGE_MAX_H / h, IMAGE_MAX_H
        size = QSize(int(w), int(h))
        if size != self.size():
            self._pixmap = None
            self.setFixedSize(size)

    def paintEvent(self, _event) -> None:
        if self._pixmap is None:
            ratio = self.devicePixelRatioF()
            reader = QImageReader(self.path)
            reader.setScaledSize(QSize(int(self.width() * ratio), int(self.height() * ratio)))
            image = reader.read()
            self._pixmap = QPixmap.fromImage(image) if not image.isNull() else QPixmap()
            self._pixmap.setDevicePixelRatio(ratio)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if not self._pixmap.isNull():
            p.drawPixmap(QRectF(0, 0, self.width(), self.height()), self._pixmap, QRectF(self._pixmap.rect()))

    def mouseDoubleClickEvent(self, _event) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.path))


class _Mat(QFrame):
    """The tinted frame an image sits on, centred."""

    def __init__(self, image: ImageView):
        super().__init__()
        self.setObjectName("mat")
        self.setStyleSheet("#mat { background: palette(window); border-radius: 8px; }")
        h = QHBoxLayout(self)
        h.setContentsMargins(MAT_PAD, MAT_PAD, MAT_PAD, MAT_PAD)
        h.addStretch(1)
        h.addWidget(image)
        h.addStretch(1)


# ---- a card -------------------------------------------------------------------------------------------------------

@dataclass
class CardSpec:
    title: str
    chips: List[Tuple[str, str]] = field(default_factory=list)     # (text, MARKS name)
    page: str = ""
    image: str = ""
    image_note: str = ""                    # instead of an image: why there is none
    caption: str = ""
    facts: List[str] = field(default_factory=list)                 # short lines, muted
    warning: str = ""                       # one line in the warning colour
    code: str = ""                          # LaTeX: a block with Copy
    code_label: str = "LaTeX"


class Card(QFrame):
    def __init__(self, spec: CardSpec):
        super().__init__()
        self.spec = spec
        self.setObjectName("card")
        self.setStyleSheet("#card { background: palette(base); border: 1px solid palette(midlight); "
                           "border-radius: 10px; }")
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 14, 18, 16)
        v.setSpacing(10)
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(_label(spec.title, size=16, weight=600, wrap=False))
        for text, mark in spec.chips:
            top.addWidget(chip(text, mark))
        top.addStretch(1)
        if spec.page:
            top.addWidget(_label(spec.page, size=12, muted=True, wrap=False))
        v.addLayout(top)
        self.image: Optional[ImageView] = None
        if spec.image and Path(spec.image).is_file():
            self.image = ImageView(spec.image)
            v.addWidget(_Mat(self.image))
        elif spec.image_note:
            v.addWidget(_label(spec.image_note, size=12, muted=True))
        if spec.warning:
            warn = _label(spec.warning, size=12)
            warn.setStyleSheet(f"font-size: 12px; color: {themes.css('warning')};")
            v.addWidget(warn)
        if spec.caption:                        # a long one scrolls after a few lines
            from parameter_extractor.gui.widgets import ClampedText
            caption = ClampedText(spec.caption, lines=4)
            caption.setStyleSheet("font-size: 13px;")
            v.addWidget(caption)
        if spec.code:
            v.addWidget(self._code(spec))
        if spec.facts:
            v.addWidget(_label("  ·  ".join(spec.facts), size=12, muted=True))

    @staticmethod
    def _code(spec: CardSpec) -> QWidget:
        box = QFrame()
        box.setObjectName("code")
        box.setStyleSheet("#code { background: palette(window); border-radius: 6px; }")
        h = QHBoxLayout(box)
        h.setContentsMargins(10, 8, 8, 8)
        text = _label(spec.code, selectable=True)
        mono = QFont(widgets.mono_family())
        mono.setStyleHint(QFont.StyleHint.Monospace)
        text.setFont(mono)
        h.addWidget(_label(spec.code_label, size=11, weight=600, muted=True, wrap=False), 0, Qt.AlignmentFlag.AlignTop)
        h.addWidget(text, 1)
        copy = QPushButton("Copy")
        copy.setToolTip(f"Copy the {spec.code_label}")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(spec.code))
        h.addWidget(copy, 0, Qt.AlignmentFlag.AlignTop)
        return box

    def fit(self, width: int) -> None:
        if self.image is not None:
            self.image.fit(width - 2 * 18 - 2 * MAT_PAD - 4)

    def text(self) -> str:
        s = self.spec
        parts = [s.title] + [t for t, _m in s.chips] + [s.page, s.image_note if not self.image else "", s.warning,
                                                         s.caption, s.code] + s.facts
        return "\n".join(p for p in parts if p)


# ---- a column of cards ---------------------------------------------------------------------------------------------

class _Column(QScrollArea):
    """A scrolling, centred column (at most CARD_MAX wide) for the result pages."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self._inner = QWidget()
        self._inner.setObjectName("column")
        self._inner.setStyleSheet("#column { background: palette(window); }")
        outer = QHBoxLayout(self._inner)
        outer.setContentsMargins(16, 16, 16, 16)
        outer.addStretch(1)
        self._body = QWidget()
        self._body.setMaximumWidth(CARD_MAX)
        self.column = QVBoxLayout(self._body)
        self.column.setContentsMargins(0, 0, 0, 0)
        self.column.setSpacing(14)
        outer.addWidget(self._body, 100)
        outer.addStretch(1)
        self.setWidget(self._inner)

    def clear(self) -> None:
        while self.column.count():
            item = self.column.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()

    def body_width(self) -> int:
        return min(CARD_MAX, self.viewport().width() - 32)


class CardList(_Column):
    """Figures, tables or equations as cards; `set_cards(intro, [CardSpec])`, `set_message(text)` when there are none."""

    def __init__(self, placeholder: str = "", parent=None):
        super().__init__(parent)
        self.cards: List[Card] = []
        self._texts: List[str] = []
        self.set_message(placeholder)

    def set_message(self, text: str) -> None:
        self.clear()
        self.cards, self._texts = [], [_plain(text)]
        label = _label(text, size=13, muted=True, rich=True)
        self.column.addWidget(label)
        self.column.addStretch(1)

    def set_cards(self, intro: str, specs: Sequence[CardSpec]) -> None:
        self.clear()
        self.cards, self._texts = [], []
        if intro:
            self.column.addWidget(_label(intro, size=12, muted=True, rich=True))
            self._texts.append(_plain(intro))
        for spec in specs:
            card = Card(spec)
            self.cards.append(card)
            self.column.addWidget(card)
        self.column.addStretch(1)
        self._fit()

    def _fit(self) -> None:
        width = self.body_width()
        for card in self.cards:
            card.fit(width)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def toPlainText(self) -> str:
        return "\n\n".join(self._texts + [c.text() for c in self.cards])


# ---- what each kind of card says ------------------------------------------------------------------------------------

def values_citing(rows, name: str) -> int:
    """How many of the dataset's values came from `name` ('Fig. 3', 'Table 2'): their origin is it, or their source
    names it."""
    if not name:
        return 0
    pattern = re.compile(r"(?<![\w.])" + re.escape(name) + r"(?![\w])")
    n = 0
    for r in rows or []:
        for src in (getattr(r, "provenance", None) or {}).values():
            if getattr(src, "origin", "") == name or pattern.search(getattr(src, "source", "") or ""):
                n += 1
    return n


def _caption(text: str) -> str:
    text = re.sub(r" ?[(]cid:[0-9]+[)]", "", text or "").strip()   # (cid:N): a PDF glyph with no text
    half = len(text) // 2                          # a caption the PDF holds twice (Riggi2023's Figure 1)
    if len(text) > 20 and text[:half].strip() == text[half:].strip():
        return text[:half].strip()
    return text


STATUS = {"digitized": ("Digitized", "ok"), "digitized automatically": ("Digitized automatically", "ok"),
          "skipped": ("Skipped", "muted"), "not digitized": ("Not digitized", "muted")}


def figure_cards(figures: List[dict], rows=None) -> List[CardSpec]:
    out = []
    for f in figures:
        status = f.get("status", "")
        text, mark = STATUS.get(status, (status.capitalize(), "muted"))
        facts = []
        if status.startswith("digitized"):
            facts.append(f"{f.get('series', 0)} series, {f.get('points', 0)} points"
                         + (" (the points found are marked)" if status != "digitized" else
                            " (the points clicked are marked)"))
        n = values_citing(rows, f.get("figure_id", ""))
        if n:
            facts.append(f"{n:,} value{'s' if n != 1 else ''} in the dataset from it")
        out.append(CardSpec(
            title=f.get("figure_id", ""), chips=[(text, mark)],
            page=f"page {f['page']}" if f.get("page") else "",
            image=f.get("annotated_image") or f.get("image") or "",
            image_note=f"({f['image_note']})" if f.get("image_note") else "",
            caption=_caption(f.get("caption", "")),
            warning=f"Not read automatically: {f['reason']}" if f.get("reason") else "",
            facts=facts))
    return out


def table_cards(tables: List[dict], rows=None) -> List[CardSpec]:
    out = []
    for t in tables:
        n = values_citing(rows, t.get("table_id", ""))
        out.append(CardSpec(
            title=t.get("table_id", ""), page=f"page {t.get('page_label') or t.get('page', '')}",
            image=t.get("image", ""), caption=_caption(t.get("caption", "")),
            facts=[f"{n:,} value{'s' if n != 1 else ''} in the dataset cite it"] if n else []))
    return out


def equation_cards(equations) -> List[CardSpec]:
    out = []
    for e in equations:
        facts = []
        if not e.latex and getattr(e, "text", ""):
            facts.append(f"Text in the PDF: {' '.join(e.text.split())}")
        out.append(CardSpec(
            title=f"Equation ({e.label})", page=f"page {e.page}", image=e.image or "",
            code=e.latex or "", warning=e.latex_note or "", facts=facts))
    return out


def on_server(u) -> bool:
    """A step answered by a model server at no charge (Claude's models are all 'claude-...')."""
    return u.cost_usd == 0 and not str(u.model or "").startswith("claude")


def free_run(r) -> bool:
    """Every step a model server's (or reused from such a run): nothing to pay."""
    asked = [u for u in r.usage if not getattr(u, "reused", False)] or list(r.usage)
    return bool(asked) and r.cost_usd == 0 and all(on_server(u) for u in asked)


# ---- the Summary tab ------------------------------------------------------------------------------------------------

class _Tile(QFrame):
    """A number and what it counts; with `on_click`, a button (it opens where those are listed)."""

    def __init__(self, number: str, label: str, mark: str = "", on_click: Optional[Callable] = None, tip: str = ""):
        super().__init__()
        self.setObjectName("tile")
        self.on_click = on_click
        hover = " #tile:hover { border: 1px solid palette(highlight); }" if on_click else ""
        self.setStyleSheet("#tile { background: palette(base); border: 1px solid palette(midlight); "
                           "border-radius: 10px; }" + hover)
        if on_click:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip(tip)
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 10, 14, 10)
        v.setSpacing(0)
        num = _label(number, size=22, weight=600, wrap=False)
        if mark:
            num.setStyleSheet(f"font-size: 22px; font-weight: 600; color: {themes.css(mark)};")
        v.addWidget(num)
        v.addWidget(_label(label + (" ›" if on_click else ""), size=12, muted=True, wrap=False))
        self.text = f"{number} {label}"

    def mouseReleaseEvent(self, event) -> None:
        if self.on_click and self.rect().contains(event.position().toPoint()):
            self.on_click()


class _Section(QFrame):
    def __init__(self, title: str):
        super().__init__()
        self.setObjectName("section")
        self.setStyleSheet("#section { background: palette(base); border: 1px solid palette(midlight); "
                           "border-radius: 10px; }")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(18, 12, 18, 14)
        self.body.setSpacing(6)
        self.body.addWidget(_label(title, size=14, weight=600))


def cost_tile(spent: float, total: float, format_usd, what: str = "run") -> tuple:
    """(number, label, mark) of a cost tile: what the results' answers cost -- with what a resumed / rebuilt run
    reused from the earlier one -- and, when that differs, what this run itself spent (a rebuild: nothing)."""
    if total - spent > 0.0005:
        return format_usd(total), f"estimated cost of the answers (this {what} spent {format_usd(spent)})", ""
    return format_usd(spent), "estimated cost", ""


class SummaryView(_Column):
    """The run at a glance. `show_result(result, ...)`; the Open buttons are the main window's (placed in Files)."""

    def __init__(self, buttons: Sequence[QPushButton] = (), parent=None):
        super().__init__(parent)
        self.buttons = list(buttons)
        self.texts: List[str] = []
        self.set_message("What the run did and cost, and where the files were saved, appear here after a run.")

    def clear(self) -> None:
        for b in self.buttons:                      # kept: they belong to the main window
            b.setParent(None)
        super().clear()

    def set_message(self, text: str) -> None:
        self.clear()
        self.texts = [text]
        self.column.addWidget(_label(text, size=13, muted=True))
        self.column.addStretch(1)

    def toPlainText(self) -> str:
        return "\n".join(t for t in self.texts if t)

    def _add(self, widget: QWidget, text: str = "") -> QWidget:
        self.column.addWidget(widget)
        if text:
            self.texts.append(_plain(text))
        return widget

    def show_result(self, r, step_label: Callable[[str], str], format_usd: Callable, version: str,
                    prices_checked: str, opened: str = "", variables: Sequence[Tuple[str, str, str]] = (),
                    open_tab: Optional[Callable[[str], None]] = None) -> None:
        """`opened`: the line about a run opened from its folder; `variables`: (what, name, detail) rows about values
        beyond the data pack and data from other papers; `open_tab("flags" | "rows")`: a tile's click."""

        try:
            saved = json.loads((Path(r.run_dir) / "run_summary.json").read_text())
        except Exception:                       # a run still being written, or an older folder
            saved = {}
        self.clear()
        self.texts = []
        first = r.rows[0] if r.rows else None
        title = getattr(first, "paper_title", "") if first is not None else ""
        where = [x for x in (getattr(first, "journal_published", "") if first is not None else "",
                             str(getattr(first, "year_published", "") or "") if first is not None else "") if x]
        head = QWidget()
        hv = QVBoxLayout(head)
        hv.setContentsMargins(2, 0, 2, 4)
        hv.setSpacing(2)
        hv.addWidget(_label(r.paper_id, size=20, weight=600, selectable=True))
        self.texts.append(r.paper_id)
        if title:
            hv.addWidget(_label(title + (f"  ·  {', '.join(where)}" if where else ""), size=13, selectable=True))
            self.texts.append(title)
        models = sorted({u.model for u in r.usage if u.model})
        line = [f"Models: {', '.join(models)}"] if models else []
        if any(getattr(u, "batch", False) for u in r.usage):
            line.append("batch mode (half price)")
        if line:
            hv.addWidget(_label("  ·  ".join(line), size=12, muted=True))
            self.texts.append("  ·  ".join(line))
        if opened:
            hv.addWidget(_label(opened, size=12, muted=True, rich=True))
            self.texts.append(_plain(opened))
        self._add(head)

        # the numbers
        tiles = QHBoxLayout()
        tiles.setSpacing(10)
        n_sets = len({x.set_id for x in r.rows})
        figs = r.figures or []
        done = sum(1 for f in figs if str(f.get("status", "")).startswith("digitized"))
        from parameter_extractor import flag_review       # Things to check's count: its check tier (hidden aside)
        to_check = flag_review.to_check(r.paper_flags, r.row_flags)
        go = (lambda tab: (lambda: open_tab(tab))) if open_tab else (lambda tab: None)
        items = [(f"{len(r.rows):,}", "rows", "", None, ""),
                 (f"{n_sets:,}", "sets" if n_sets != 1 else "set", "", None, ""),
                 (f"{to_check:,}", "things to check", "warning" if to_check else "", go("flags"),
                  "Open Things to check"),
                 (f"{len(r.row_flags):,}", "rows marked for checking", "warning" if r.row_flags else "", go("rows"),
                  "Open the extracted data (marked rows are highlighted)")]
        if figs:
            items.append((f"{done} of {len(figs)}", "figures digitized", "", None, ""))
        free = saved.get("provider") == "local" or free_run(r) if r.cost_usd == 0 else False
        if free:
            items.append(("Free", "a local model: no charge", "ok", None, ""))
        else:
            from parameter_extractor.run_context import total_cost
            number, label, _mark = cost_tile(r.cost_usd or 0.0, total_cost(r.usage, including_reused=True) or 0.0,
                                             format_usd, "run")
            items.append((number, label, "", None, ""))
        for number, label, mark, click, tip in items:
            tile = _Tile(number, label, mark, click, tip)
            tiles.addWidget(tile, 1)
            self.texts.append(tile.text)
        holder = QWidget()
        holder.setLayout(tiles)
        tiles.setContentsMargins(0, 0, 0, 0)
        self._add(holder)

        # the files
        files = _Section("Files")
        folder = _label(str(r.run_dir), size=12, selectable=True)
        folder.setFont(QFont(widgets.mono_family()))
        files.body.addWidget(folder)
        names = [f"{r.csv_path.name}: the dataset, one row per sample"]
        if r.observations_path:
            names.append(f"{r.observations_path.name}: one value per line, with where each came from")
        for n in names:
            files.body.addWidget(_label(n, size=12, muted=True))
        row = QHBoxLayout()
        for b in self.buttons:
            row.addWidget(b)
        row.addStretch(1)
        files.body.addLayout(row)
        self._add(files, "\n".join([str(r.run_dir)] + names))

        # figures
        if figs:
            sec = _Section("Figures")
            for f in figs:
                status = str(f.get("status", ""))
                text, mark = STATUS.get(status, (status, "muted"))
                line = QHBoxLayout()
                line.addWidget(_label(f.get("figure_id", ""), size=13, wrap=False))
                line.addWidget(chip(text, mark))
                if status.startswith("digitized"):
                    line.addWidget(_label(f"{f.get('series', 0)} series, {f.get('points', 0)} points", size=12,
                                          muted=True, wrap=False))
                line.addStretch(1)
                sec.body.addLayout(line)
                self.texts.append(f"{f.get('figure_id', '')}: {status}")
            self._add(sec)

        # values beyond the data pack, data from other papers
        if variables:
            counts: Dict[str, int] = {}
            for what, _n, _d in variables:
                counts[what] = counts.get(what, 0) + 1
            sec = _Section("Variables and sources")
            sec.body.addWidget(_label("  ·  ".join(f"{n} {what.lower()}" for what, n in counts.items()), size=12,
                                      muted=True))
            table = _table(["", "Name", "Column or note"])
            table.setSortingEnabled(False)
            for what, name, detail in variables:
                n = table.rowCount()
                table.insertRow(n)
                for c, text in enumerate((what, name, detail)):
                    table.setItem(n, c, QTableWidgetItem(text))
                self.texts.append(f"{what}  {name}  {detail}".strip())
            hh = table.horizontalHeader()
            hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
            table.setSortingEnabled(True)          # click a heading to sort
            _fit_height(table, max_rows=10)        # longer: it scrolls
            sec.body.addWidget(table)
            self._add(sec)

        # each step: model, text read and written, cost, time
        sec = _Section("Each step")
        sec.body.addWidget(_label("Text is measured in tokens (about ¾ of a word). Cached text was re-read at a "
                                  "tenth of the price.", size=12, muted=True))
        table = _table(["Step", "Model", "Text read", "of which cached", "Text written", "Est. cost", "Time"])
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        bold = QFont(table.font())
        bold.setBold(True)

        total_fill = QColor(themes.MARKS["group_tint"])
        total_fill.setAlpha(70)

        def add(cells, is_total=False):
            n = table.rowCount()
            table.insertRow(n)
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if c >= 2:
                    item.setTextAlignment(right)
                if is_total:                     # the sum of the rows above: bold, tinted, taller
                    item.setFont(bold)
                    item.setBackground(total_fill)
                table.setItem(n, c, item)
            self.texts.append("  ".join(cells))
        for u in r.usage:
            model = u.model + (" (batch, half price)" if getattr(u, "batch", False) else "") + \
                (" (reused from the earlier run)" if getattr(u, "reused", False) else "")
            add([step_label(u.stage), model, f"{u.prompt_tokens:,}", f"{u.cache_read_tokens:,}",
                 f"{u.output_tokens:,}", "free" if on_server(u) else format_usd(u.cost_usd), clock(u.elapsed_sec)])
        # the Time total is the run's start to finish, as the main window's "Took" line: the steps' own times overlap
        # (side by side, or waiting in turn at a model server), so their sum said more than the run took (
        # 2026-12-14: 24:23 here, "Took 9:05" there)
        steps_sum = sum(u.elapsed_sec for u in r.usage)
        wall = wall_seconds(saved)
        add(["Total", "", f"{r.input_tokens:,}", f"{r.cached_tokens:,}", f"{r.output_tokens:,}",
             "free" if free else format_usd(r.cost_usd), clock(wall if wall else steps_sum)], is_total=True)
        hh = table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        total_row = table.rowCount() - 1
        _fit_height(table, extra={total_row: 10})
        sec.body.addWidget(table)
        if wall:
            line = (f"Total time: the run's {clock(wall)} from start to finish (the figure review included). A step's "
                    f"time counts from when it was asked, its wait included; the steps run side by side, or wait "
                    f"in turn at a model server, so their times add up to more ({clock(steps_sum)}).")
            sec.body.addWidget(_label(line, size=12, muted=True))
            self.texts.append(line)
        self._add(sec)

        notes = ("Run on a model server: nothing to pay. " if free else
                 f"Costs are estimates from Anthropic's list prices as of {prices_checked} (the API reports tokens, "
                 f"not charges); your invoice is the authority. ") + \
            f"RUMMAGED {version}. Check every value against the paper, flagged ones first."
        self._add(_label(notes, size=11, muted=True), notes)
        self.column.addStretch(1)


def _table(headers: List[str]) -> QTableWidget:
    """A read-only list in the app's row style (widgets.style_rows)."""
    from parameter_extractor.gui.widgets import style_rows
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
    table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    table.setShowGrid(False)
    table.setWordWrap(False)
    style_rows(table)
    return table


def _fit_height(table: QTableWidget, max_rows: int = 0, extra: Optional[Dict[int, int]] = None) -> None:
    """Its height follows its rows (the page scrolls, not the table); past `max_rows` rows it scrolls itself.
    `extra`: row -> pixels added to that row's height (the total)."""
    table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if max_rows else
                                     Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def fit(*_):
        for row, add in (extra or {}).items():
            if row < table.rowCount():
                want = table.verticalHeader().defaultSectionSize() + add
                if table.rowHeight(row) != want:
                    table.setRowHeight(row, want)
        shown = range(min(table.rowCount(), max_rows) if max_rows else table.rowCount())
        rows = sum(table.rowHeight(r) for r in shown)
        bar = table.horizontalScrollBar().sizeHint().height() if table.horizontalScrollBar().isVisible() else 0
        table.setFixedHeight(rows + table.horizontalHeader().sizeHint().height() + 2 * table.frameWidth() + bar + 2)
    table.verticalHeader().sectionResized.connect(fit)
    if getattr(table, "_refit_timer", None) is not None:
        table._refit_timer.timeout.connect(fit)
    fit()


def wall_seconds(saved) -> float:
    """run_summary.json's start to finish in seconds (0 when unknown); `saved`: its contents, or the run's folder."""
    from datetime import datetime
    try:
        if not isinstance(saved, dict):
            saved = json.loads((Path(saved) / "run_summary.json").read_text())
        seconds = (datetime.fromisoformat(saved["finished"]) - datetime.fromisoformat(saved["started"])).total_seconds()
    except Exception:
        return 0.0
    return max(seconds, 0.0)


class QueueSummaryView(_Column):
    """A run of several papers at a glance (paper_queue.overview): totals as tiles, one line per paper (double-click:
    that paper's results), the kinds of flag raised across the papers and the new columns the review added."""

    STATUS = {"finished": ("Done", "ok"), "failed": ("Failed", "error"), "cancelled": ("Cancelled", "muted"),
              "extracted": ("Not assembled", "warning")}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.texts: List[str] = []
        self.on_paper: Optional[Callable[[int], None]] = None
        self.table: Optional[QTableWidget] = None

    def toPlainText(self) -> str:
        return "\n".join(t for t in self.texts if t)

    def show_queue(self, data: dict, folder: str, format_usd: Callable,
                   on_paper: Optional[Callable[[int], None]] = None) -> None:
        """`on_paper(index)`: a paper's line double-clicked (its index in the queue)."""
        self.clear()
        self.texts, self.on_paper = [], on_paper
        t = data["totals"]
        head = _label(f"{t['papers']} papers", size=20, weight=600)
        self.column.addWidget(head)
        where = _label(folder, size=12, muted=True, selectable=True)
        where.setFont(QFont(widgets.mono_family()))
        self.column.addWidget(where)
        self.texts += [f"{t['papers']} papers", folder]
        tiles = QHBoxLayout()
        tiles.setSpacing(10)
        items = [(f"{t['finished']} of {t['papers']}", "papers done", "error" if t["failed"] else ""),
                 (f"{t['rows']:,}", "rows", ""),
                 (f"{t['to_check']:,}", "things to check", "warning" if t["to_check"] else "")]
        if t["figures"]:
            items.append((f"{t['digitized']} of {t['figures']}", "figures digitized", ""))
        if t["digitizing_active_min"]:
            items.append((f"{t['digitizing_active_min']:g} min", "digitizing by hand (active)", ""))
        items.append(cost_tile(t["cost_usd"], t.get("cost_total_usd", t["cost_usd"]), format_usd, "run"))
        for number, label, mark in items:
            tile = _Tile(number, label, mark)
            tiles.addWidget(tile, 1)
            self.texts.append(tile.text)
        holder = QWidget()
        tiles.setContentsMargins(0, 0, 0, 0)
        holder.setLayout(tiles)
        self.column.addWidget(holder)

        sec = _Section("Papers")
        sec.body.addWidget(_label("Double-click a paper to see its results (or choose it in the Papers list).",
                                  size=12, muted=True))
        headers = ["#", "Paper", "Status", "Rows", "To check", "Figures", "Digitizing", "Cost", "New columns", "Title"]
        table = self.table = _table(headers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        for x in data["papers"]:
            n = table.rowCount()
            table.insertRow(n)
            status, mark = self.STATUS.get(x["status"], (x["status"].capitalize(), "muted"))
            cells = [str(x["n"]), x["label"], status, str(x["rows"]), str(x["to_check"]),
                     f"{x['digitized']} of {x['figures']}" if x["figures"] else "",
                     f"{x['digitizing_active_min']:g} min" if x["digitizing_active_min"] else "",
                     format_usd(x.get("cost_total_usd", x["cost_usd"])), ", ".join(x["added"]), x["title"]]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setToolTip(x["error"] if c == 2 and x["error"] else text)
                if c == 7 and x.get("cost_total_usd", 0) - x["cost_usd"] > 0.0005:
                    item.setToolTip(f"{text}: what its answers cost when they were asked; this run spent "
                                    f"{format_usd(x['cost_usd'])} (answers reused)")
                if c == 2:
                    item.setForeground(QColor(themes.css(mark)))
                table.setItem(n, c, item)
            self.texts.append("  ".join(c for c in cells if c))
        table.resizeColumnsToContents()
        table.horizontalHeader().setStretchLastSection(True)
        table.cellDoubleClicked.connect(lambda row, _c: self.on_paper and self.on_paper(row))
        _fit_height(table, max_rows=20)
        sec.body.addWidget(table)
        self.column.addWidget(sec)

        if data["flag_kinds"]:
            from parameter_extractor import flag_review
            tiers = dict(flag_review.TIERS)
            sec = _Section("Flags across the papers")
            counts = "  ·  ".join(f"{n:,} {word}" for n, word in ((t["to_check"], "to check"),
                                                                  (t.get("assumed", 0), "assumed"),
                                                                  (t.get("notes", 0), "notes")) if n)
            sec.body.addWidget(_label(f"{counts}. One line per kind of flag and the column it is about: the papers "
                                      f"that raised it, its entries in their Things to check (the same flag on several "
                                      f"rows is one entry) and the rows it marks. Only the first tier counts as "
                                      f"things to check.", size=12, muted=True))
            self.texts.append(counts)
            kinds = _table(["Tier", "Kind", "Column", "Papers", "Entries", "Rows"])
            for tier_id, label, column, papers, things, rows in data["flag_kinds"]:
                r = kinds.rowCount()
                kinds.insertRow(r)
                cells = (tiers.get(tier_id, tier_id), label, column, str(papers), str(things),
                         str(rows) if rows else "")
                for c, text in enumerate(cells):
                    item = QTableWidgetItem(text)
                    if c >= 3:
                        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    if c == 0:
                        item.setToolTip(flag_review.TIER_HELP.get(tier_id, ""))
                        if tier_id == "check":
                            item.setForeground(QColor(themes.css("warning")))
                    if tier_id == "note":
                        item.setForeground(QColor(themes.css("muted")))
                    kinds.setItem(r, c, item)
                self.texts.append(f"{tiers.get(tier_id, tier_id)}: {label}" + (f" ({column})" if column else "")
                                  + f": {papers} papers, {things} entries" + (f", {rows} rows" if rows else ""))
            kinds.resizeColumnsToContents()
            kinds.horizontalHeader().setStretchLastSection(True)
            _fit_height(kinds, max_rows=15)
            sec.body.addWidget(kinds)
            self.column.addWidget(sec)

        if t["added"]:
            sec = _Section("New columns added in the review")
            sec.body.addWidget(_label(", ".join(t["added"]), size=12, selectable=True))
            self.texts.append("New columns: " + ", ".join(t["added"]))
            self.column.addWidget(sec)
        self.column.addStretch(1)
