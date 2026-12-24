"""
Flagged values: the review of a run's flagged values in one place. Opened from "Things to check"
(Review flagged values…).

- A table in the format of "Full data table", with only the rows that have a flagged value: the flagged cells in a
  strong colour (corrected ones in the corrections' blue, outlined in the flag colour while their flags are open).
  By default the row ids and the columns with a flag; "Show all columns" for the rest.
- Selecting a cell lists its flags -- issue, quote, where -- each with a checkbox (the same checked marks as the
  Things to check tab, flags_checked.json), and shows the saved table or figure the flag's location names (else the
  rendered page it is on), for direct comparison.
- Double-click a value to correct it, as in the Full data table (corrections.py); several values at once: select them
  (Shift / Cmd-click, or a column's header) and "Change selected values…" (also on right-click). The main window is
  refreshed after.
- Flags about a column on every row, or about ONE value stated for several rows (one column, one value: a method
  'for every experiment set'), are in a collapsed "Same value on several rows" list, checked once; "Add their columns
  to the table" puts their values in the table too (2026-11-11 / 11-12). Flags that question each value on
  its own (flag_targets.PER_VALUE) stay on their cells.
- Minor notes (Flag.minor: 'medium' confidence, a clear majority of passes) only with "Show minor notes"; "Mark all
  flags checked" includes them. Things to check lists every flag (they clogged this window). source_notes is always the last column (it says what the row is).
- The table / figure image zooms: buttons, Cmd + scroll, pinch. The SELECTED value alone decides what is shown (not
  the mouse: hovering had shown another value's table beside this one's flags); on a saved
  table it is boxed where the PDF's text layer has it (ingestion/table_locate.py; local, no model).
- The details panel: this value (column, row, value, quote, where), then each flag on it -- in plain words, only the
  part of a grouped flag about this value ("Show the whole flag" for the rest), its quote only when it is this
  value's.
Which cells a flag is about: flag_targets.py.
"""
from __future__ import annotations

import csv
import re
from html import escape
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from parameter_extractor.gui import widgets  # noqa: E402
from parameter_extractor.gui.widgets import mute, style_own  # noqa: E402
from PySide6.QtCore import QEvent, QItemSelection, QItemSelectionModel, QObject, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QScrollArea,
                               QSplitter, QTableWidget, QTableWidgetItem, QTextBrowser, QToolButton, QVBoxLayout,
                               QWidget)

from parameter_extractor.gui.widgets import fit_to_screen  # noqa: E402

from parameter_extractor import corrections as corr
from parameter_extractor import flag_targets as ft
from parameter_extractor.gui import themes

# highlight colours: shared with gui/themes.py, which changes them in place for a theme
FLAG_COLOR = themes.MARKS["flag"]          # a flagged value: obvious, readable in light and dark themes
CHECKED_COLOR = themes.MARKS["flag_checked"]   # a flagged value whose flags are all checked
CORRECTED_COLOR = themes.MARKS["corrected"]    # (as the main window's)
MARK_PEN = themes.MARKS["mark_pen"]        # a located value on the table image
MARK_FILL = themes.MARKS["mark_fill"]
MARK_TEXT = themes.MARKS["mark_text"]
ROW_ID_COLUMNS = ["full_id", "set_id", "sample_id"]
LAST_COLUMN = "source_notes"               # always shown, last: a short description of the row
ZOOM_STEPS = (0.25, 0.33, 0.5, 0.67, 0.8, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0)


def details_style(muted: str = "gray") -> str:
    """The details panel's style; `muted` is the theme's secondary text colour (labels, row lists, hints)."""
    return f"""<style>
h3 {{ margin: 14px 0 4px 0; font-size: 13pt; }} h4 {{ margin: 12px 0 2px 0; font-size: 12pt; }}
p {{ margin: 2px 0 6px 0; }} td {{ padding: 2px 10px 2px 0; vertical-align: top; }} td.k {{ color: {muted}; }}
p.more {{ color: {muted}; margin-top: 10px; }} p.tail {{ color: {muted}; margin: 4px 0 2px 0; }}
ul {{ margin: 2px 0 6px 0; -qt-list-indent: 1; }} li {{ margin: 0 0 3px 0; }}
.lab {{ color: {muted}; font-size: 10pt; }} .big {{ font-size: 14pt; font-weight: bold; }}
.how {{ color: {muted}; font-size: 10pt; }}
</style>"""


DETAILS_STYLE = details_style()


def kind_label(kind: str) -> str:
    """A kind of flag in words: the flag profile's label when it renames it (flag_settings.py), else the app's."""
    from parameter_extractor import flag_settings
    profile = flag_settings.get()
    if (profile.kinds.get(kind) or {}).get("label") or kind.startswith("rule."):     # renamed, or a rule's own name
        return profile.label(kind)
    return flag_settings.kind(kind).label


# "Calculated by the app" covers several things the app does to values (a temperature from a row's
# label read as calculated); the flag's own words say which -- its title in this window
_DERIVED_TITLES = [("taken from the rows' own labels", "Taken from the row's label"),
                   ("by the research area's formula", "Calculated by a formula"),
                   ("as the sum of", "Calculated as a sum"),
                   ("moved to calculated_ columns", "Moved to a calculated_ column"),
                   ("reports as not detected", "Not detected, written as 0"),
                   ("detected without an amount", "Detected, no amount given")]


def flag_title(flag) -> str:
    if getattr(flag, "kind", "") == "derived_value":
        message = (flag.message or "").split("\n")[0]
        for words, title in _DERIVED_TITLES:
            if words in message:
                return title
    return kind_label(getattr(flag, "kind", ""))


def _table(rows) -> str:
    return "<table>" + "".join(f"<tr><td class='k'>{k}</td><td>{v}</td></tr>" for k, v in rows) + "</table>"


def _html_text(text: str) -> str:
    return escape(text).replace("\n", "<br>")


def _split_merged(message: str) -> Tuple[str, List[Tuple[str, str]]]:
    """(the lead flag's message, [(kind, message)] of the flags merged into it -- flag_targets.consolidate)."""
    head, sep, rest = message.partition("\nAlso flagged for the same value(s):\n")
    if not sep:
        return message, []
    merged = []
    for line in rest.split("\n- "):
        m = re.match(r"-?\s*\(([^)]*)\)\s*(.*)", line.strip(), re.S)
        if m:
            merged.append((m.group(1).replace(" ", "_"), m.group(2)))
    return head, merged


def _outside(text: str):
    """The positions of `text` outside brackets and 'quoted values' (an apostrophe inside a word -- don't, paper's --
    opens nothing)."""
    depth, quoted = 0, False
    for i, ch in enumerate(text):
        if ch == "'":
            before = text[i - 1] if i else " "
            after = text[i + 1] if i + 1 < len(text) else " "
            if not quoted and not before.isalnum() and after != " ":
                quoted = True
            elif quoted and not after.isalnum():
                quoted = False
            continue
        if not quoted:
            depth += ch in "([" and 1 or (ch in ")]" and -1 or 0)
        if depth == 0 and not quoted:
            yield i


def _top_level_items(text: str) -> List[str]:
    """Split on '; ' outside brackets and quoted values ('Ba2+ 2.50 ... (Set labelled Ba2+ in plan; printed table
    row ...)' is one, so is "'Phenomenex C-18(2); Phenomenex C18(2)'")."""
    items, start = [], 0
    for i in _outside(text):
        if text.startswith("; ", i) and i >= start:
            items.append(text[start:i])
            start = i + 2
    items.append(text[start:])
    return [i for i in (x.strip() for x in items) if i]


# closing sentences of a flag's message, shown on their own lines under it (Rows: ..., Check the paper.)
_TAIL = re.compile(r"(?<=[.)\]'\d])\s+(?=Rows?: |Check |Hover |Correct it|Digitized |Resume )")


def _last_outside(text: str, sub: str) -> int:
    """The last place `sub` starts outside brackets and quoted values; -1 if nowhere."""
    found = -1
    for i in _outside(text):
        if text.startswith(sub, i):
            found = i
    return found


def _split_tail(text: str) -> Tuple[str, List[str]]:
    """(the text, [closing sentences]): 'a; b. Rows: 1, 2. Check the paper.' -> ('a; b', ['Rows: 1, 2.',
    'Check the paper.'])."""
    starts = set(_outside(text))
    for m in _TAIL.finditer(text):
        if m.start() in starts:
            rest = text[m.end():].strip()
            tails = [p.strip() for p in re.split(r"(?<=\.)\s+(?=[A-Z])", rest) if p.strip()]
            return text[:m.start()].rstrip(), tails
    return text, []


def _pretty(text: str) -> str:
    """Escaped, '->' as an arrow."""
    return escape(text).replace(" -&gt; ", " → ")


def flag_body_html(text: str) -> str:
    """A flag's message laid out: its lead-in, the values it lists one per line, its closing sentences on their own
    (a grouped flag read as one block of text). Messages with no list stay a paragraph."""
    text = (text or "").strip()
    if not text:
        return ""
    if "\n" in text:
        return "".join(flag_body_html(part) for part in text.split("\n") if part.strip())
    body, tails = _split_tail(text)
    closing = "".join(f"<p class='tail'>{_pretty(t)}</p>" for t in tails)
    items = _top_level_items(body)
    lead, after = "", ""
    if len(items) >= 2:
        # a list follows a lead-in ending in ': ' or ' -- '; without one, the '; ' joins sentences: a paragraph
        first = items[0]
        cut = max(_last_outside(first, ": "), _last_outside(first, " -- "))
        if cut <= 0:
            return f"<p>{_pretty(body)}</p>" + closing
        sep = 2 if first[cut:cut + 2] == ": " else 4
        lead, items[0] = first[:cut].rstrip() + (":" if sep == 2 else ""), first[cut + sep:]
        # the lead-in's last sentence may run into the first item: '... -- check they hold. a = 1; b = 2'
        stop = max((i for i in _outside(items[0]) if items[0].startswith(". ", i)), default=-1)
        if stop > 0:
            lead, items[0] = f"{lead}{' --' if sep == 4 else ''} {items[0][:stop + 1]}", items[0][stop + 2:]
    else:
        # the list inside brackets: 'name: 38 value(s) ... (001001001 = 50:300; 001001002 = 50:300 ...).'
        m = re.search(r"\(([^()]*;[^()]*)\)", body)
        inner = _top_level_items(m.group(1)) if m else []
        if len(inner) < 2:
            return f"<p>{_pretty(body)}</p>" + closing
        lead, items, after = body[:m.start()].rstrip(), inner, body[m.end():].strip(" .")
    if not items[-1].rstrip().endswith(".."):
        items[-1] = items[-1].rstrip().removesuffix(".")
    html = (f"<p>{_pretty(lead)}</p>" if lead else "") + \
        "<ul>" + "".join(f"<li>{_pretty(i.strip())}</li>" for i in items) + "</ul>"
    if after:
        html += f"<p class='tail'>{_pretty(after)}</p>"
    return html + closing


def flag_message_html(message: str) -> str:
    """A whole flag message (the Things to check tab): its own text and the flags merged into it."""
    main, merged = _split_merged(message or "")
    return flag_body_html(main) + "".join(f"<h4>Also flagged: {escape(kind_label(k))}</h4>{flag_body_html(m)}"
                                          for k, m in merged)


# how a value was printed, from its notes ('mM computed by the pipeline from 7e-14 M', "converted from '45 min'",
# "read from '4 °C'"): (printed, what the app did)
_PRINTED = [(re.compile(r"^(\S+) computed by the pipeline from (.+)$"), lambda m: (m[2], f"converted to {m[1]}")),
            (re.compile(r"^range, converted from '(.+)'$"), lambda m: (m[1], "a range, converted")),
            (re.compile(r"^converted from '?(.+?)'?$"), lambda m: (m[1], "converted to the column's unit")),
            (re.compile(r"^read from '(.+)'$"), lambda m: (m[1], "read as a number"))]


def printed_form(notes: List[str]) -> Tuple[Optional[Tuple[str, str]], List[str]]:
    """((as printed, what the app did) or None, the other notes) -- a value's notes split."""
    found, rest = None, []
    for note in [p.strip() for n in notes for p in n.split("; ") if p.strip()]:
        if found is None:
            for rx, out in _PRINTED:
                m = rx.match(note)
                if m:
                    found = out(m)
                    break
            else:
                rest.append(note)
        else:
            rest.append(note)
    return found, rest


# a value's notes are bracketed at the END of its source ('Table 1, ..., column [Gly]0 [mM computed by the pipeline
# from 0.0003 M]'); brackets inside the location ('[Gly]0', a label's '[Gly]0 = 3x10-4 M') belong to it
_NOTE = re.compile(r"\s*\[([^\[\]]*)\](?=\s*(?:\[|$))")


def source_parts(source: str) -> Tuple[str, List[str]]:
    """(the location, [notes]) of an observation's source."""
    return _NOTE.sub("", source or "").strip(), _NOTE.findall(source or "")


def _lines(items) -> str:
    return "<br>".join(escape(i.strip()) for i in items if i.strip())


def how_made(origin: str, where: str):
    """(what the app did, [(label, html)]) for a value the app wrote rather than read from the paper -- a row label's
    quantity, the row plan's, a calculation (formula, sum); None for a value a step read (these
    showed only 'Value' and a 'Where' that was really a recipe)."""
    origin = (origin or "").split(" -- ")[0].strip()
    if origin == "row label":
        label = re.search(r"label '(.*)'$", where)
        return ("taken from the row's label by the app",
                [("From", "the row's label in the row plan" + (f": <i>{escape(label.group(1))}</i>" if label else "")),
                 ("Why", "No step gave this value for the row, so the app read it from the row's label (the row "
                         "plan writes each row's label from the paper). Check that the label's value is the one "
                         "this column means.")])
    if origin in ("structure", "set structure"):
        return ("from the row plan",
                [("From", "the row plan, which divides the paper's data into sets and rows"
                  + (f": {escape(where)}" if where else ""))])
    if origin != "calculated":
        return None
    m = re.match(r"formula (.+?)(?: with (.+))?$", where)
    if m:
        inputs = re.split(r", (?=[\w%()\-.+]+ = )", m.group(2) or "")
        return "calculated by the app", [("Formula", escape(m.group(1)))] + \
            ([("Inputs", _lines(inputs))] if m.group(2) else [])
    m = re.match(r"(sum of [^:]+): (.+?)(?: \(also detected without an amount, not counted: (.+)\))?$", where)
    if m:
        return f"calculated by the app: the {m.group(1)}", [("Added", _lines(m.group(2).split(" + ")))] + \
            ([("Not counted", escape(m.group(3)) + " (detected, no amount given)")] if m.group(3) else [])
    return "calculated by the app", ([("How", escape(where))] if where else [])


def _yes_no(column: str, value: str) -> str:
    """A 0 / 1 column's value in words beside it."""
    if column.startswith(("is_", "has_")) and value in ("1", "1.0", "0", "0.0"):
        return f" <span class='how'>({'yes' if value.startswith('1') else 'no'})</span>"
    return ""


def source_note_rows(text: str) -> List[Tuple[str, str]]:
    """A row's source_notes as fields ('set: ...; sample source: ...; digitized from Fig. 2 ...'), empty ones left
    out (one block of text)."""
    fields: List[List[str]] = []
    for item in _top_level_items(text):
        m = re.match(r"^([A-Za-z][A-Za-z ]{0,24}):\s*(.*)$", item)
        if m:
            fields.append([m.group(1).capitalize(), m.group(2).strip()])
        elif fields:                                  # no label of its own: the field before it goes on
            fields[-1][1] += ("\n" if fields[-1][1] else "") + item.strip()
        else:
            fields.append(["Source", item.strip()])
    rows = [(escape(k), escape(v).replace("\n", "<br>")) for k, v in fields if v.strip()]
    return rows or [("Value", escape(text))]


def _sci(text: str) -> str:
    """Escaped, '7e-14' as 7×10⁻¹⁴ (as the paper prints it)."""
    return re.sub(r"(?<![\w.])(\d+(?:\.\d+)?)e([-+]?)0*(\d+)\b",
                  lambda m: f"{m[1]}×10<sup>{'−' if m[2] == '-' else ''}{m[3]}</sup>", escape(text))


def _about(message: str, labels: List[str], numbers: List[str]) -> Tuple[str, int]:
    """The part of a grouped flag about one value: its message lists several ('CaCl2: ...: Ca2+ 1.67 mol dm-3, 85 C
    (...); Ca2+ 1.50 mol dm-3, 89 C (...); ...'). Keeps the lead-in, the items naming this value's set label (else all
    its quote's numbers), and a closing 'Check the paper.'; returns (text, how many items were left out)."""
    body, tail = message, ""
    m = re.search(r"(?<=[.)])\s+(Check [^.;]*\.|Correct it[^;]*\.)\s*$", message)
    if m:
        body, tail = message[:m.start()], m.group(1)
    items = _top_level_items(body)
    if len(items) < 2:
        return message, 0
    lead = ""
    first = items[0]
    cut = first.rfind(": ")
    if cut > 0:
        lead, items[0] = first[:cut + 2], first[cut + 2:]

    def names_it(item: str) -> bool:
        text = ft._label_text(item)
        if any(ft._label_text(l) in text for l in labels if l):
            return True
        found = re.findall(r"\d+(?:\.\d+)?", item)
        as_numbers = {f"{float(x):g}" for x in found}
        return bool(numbers) and all(n in as_numbers for n in numbers)

    keep = [i for i in items if names_it(i)]
    if not keep or len(keep) == len(items):
        return message, 0
    text = lead + "; ".join(keep)
    if tail:
        text += ("" if text.rstrip().endswith(".") else ".") + " " + tail
    return text, len(items) - len(keep)


class _ZoomFilter(QObject):
    """Cmd + scroll and pinch on the image zoom it; plain scrolling still scrolls."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Wheel and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.window.zoom_by(1 if event.angleDelta().y() > 0 else -1)
            return True
        if event.type() == QEvent.Type.NativeGesture and \
                event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
            self.window.set_zoom(self.window.current_zoom() * (1.0 + event.value()))
            return True
        return False


class ChangeValuesDialog(QDialog):
    """One new value for several selected cells."""

    def __init__(self, cells, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Change selected values")
        v = QVBoxLayout(self)
        columns = sorted({col for _fid, col, _before in cells})
        rows = len({fid for fid, _col, _before in cells})
        v.addWidget(QLabel(f"New value for <b>{len(cells)}</b> value(s) in {rows} row(s) -- column(s): "
                           f"{escape(', '.join(columns[:6]))}{' …' if len(columns) > 6 else ''}.<br>"
                           f"Units convert to each column's unit ('45 min' in an _hr column is stored as 0.75). "
                           f"Leave it empty to clear the values.", wordWrap=True))
        self.edit = QLineEdit()
        befores = {before for _f, _c, before in cells}
        if len(befores) == 1:
            self.edit.setText(next(iter(befores)))
            self.edit.selectAll()
        v.addWidget(self.edit)
        self.note = QLineEdit(placeholderText="Note (optional): why, or where in the paper")
        v.addWidget(self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(f"Change {len(cells)} value(s)")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)
        self.resize(560, self.sizeHint().height())
_PLACE = re.compile(r"\b(Table|Fig\.?|Figure)\s*\.?\s*((?:S|[A-Z])?\d+[a-z]?|[IVXLC]+)\b", re.I)


EVERYWHERE_TITLE = "Same value on several rows"


def _one_value(flag, cells, values) -> bool:
    """A flag about ONE value stated for several rows -- one column, one value on 2+ rows (solution_type 'Wet' for
    every set): checked once, not on every row. Flags that question each value on its own stay on their cells."""
    if flag.kind in ft.PER_VALUE or len({col for _fid, col in cells}) != 1:
        return False
    if " calculated for " in (flag.message or "").split("\n")[0]:
        return False                    # worked out row by row: equal results are still each row's own value
    rows = {fid for fid, _col in cells}
    found = {values.get(cell, "") for cell in cells}
    return len(rows) >= 2 and len(found) == 1 and "" not in found


class _StepKeys(QObject):
    """The one-by-one review's keys on the table (when it is on and no cell is being edited): ⏎ checks the flag on
    all its values and moves on, D marks this value alone checked / unchecked, E changes the cell's value, → / S skip,
    ← / B back."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window

    def eventFilter(self, obj, event):
        w = self.window
        if event.type() != QEvent.Type.KeyPress or not w.one_btn.isChecked() or \
                w.table.state() == QAbstractItemView.State.EditingState or event.modifiers() & ~(
                    Qt.KeyboardModifier.KeypadModifier):
            return False
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            w.step_accept()
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_S):
            w.step_next()
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_B):
            w.step_back()
        elif key == Qt.Key.Key_E:
            w.step_correct()
        elif key == Qt.Key.Key_D:
            w.step_toggle_value()
        else:
            return False
        return True


class FlaggedValuesWindow(QDialog):
    def __init__(self, result, registry=None, parent=None, on_changed=None, focus=None, read_only: bool = False,
                 note: str = "", one_by_one: bool = False):
        """`focus` (row, column): the value to open at -- shown even when it has no flag (Data Packs > Check a data
        pack on past runs: a changed value). `read_only`: no corrections or ticks (a check's rebuild, in
        a scratch folder: they wouldn't be kept); `note` says why, above the table."""
        super().__init__(parent)
        self.setWindowTitle(f"Flagged values — {result.paper_id}" + (" (a check's rebuild)" if read_only else ""))
        fit_to_screen(self, 1300, 860)
        self.result, self.registry, self.on_changed = result, registry, on_changed or (lambda: None)
        self.focus, self.read_only = (tuple(focus) if focus else None), read_only
        self.changed = False
        self._filling = False
        self._undo: list = []                        # [(what, [(row, column, correction before)])]: Ctrl+Z
        from PySide6.QtGui import QKeySequence, QShortcut
        QShortcut(QKeySequence(QKeySequence.StandardKey.Undo), self, activated=self.undo)

        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 12)
        v.setSpacing(8)
        head = QHBoxLayout()
        self.summary = QLabel(wordWrap=True)           # the counts
        self.summary.setStyleSheet("font-size: 15pt;")
        self.legend = QLabel()                         # the colour key
        head.addWidget(self.summary, 1)
        head.addWidget(self.legend, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        v.addLayout(head)
        self.howto = QLabel("Select a value for its flags and the table or figure it came from. Double-click a value "
                            "to correct it, or select several and change them together.", wordWrap=True)
        mute(self.howto)
        v.addWidget(self.howto)
        self.note_label = QLabel(wordWrap=True)      # what the last change / undo did (hidden while empty)
        self.note_label.setStyleSheet("color: palette(link);")
        self.note_label.setVisible(False)
        v.addWidget(self.note_label)
        top = QHBoxLayout()
        self.all_columns_box = QCheckBox("Show all columns")
        self.all_columns_box.toggled.connect(lambda _on: self._fill_table())
        self.open_only_box = QCheckBox("Only values with flags not checked yet")
        self.open_only_box.toggled.connect(lambda _on: self._fill_table())
        self.change_btn = QPushButton("Change selected values…", clicked=self.change_selected)
        self.change_btn.setToolTip(f"Select several values (Shift / {widgets.MOD_KEY}-click, or click a column's header), then "
                                   "give them one new value")
        # notes rather than doubts (Flag.minor: 'medium' confidence, a clear majority of passes): hidden here until
        # asked for -- still in Things to check (they clogged this window)
        self.minor_box = QCheckBox("Show notes")
        self.minor_box.setToolTip("Also show the notes (Things to check's Notes): what was done, values a step gave "
                                  "'medium' confidence, and values the passes disagreed on where most passes "
                                  "agreed. They are always listed under Things to check.")
        self.minor_box.toggled.connect(lambda _on: self._load())
        # one value at a time, from the keyboard: the values to check first, then the assumed ones
        self.one_btn = QPushButton("One at a time", checkable=True)
        self.one_btn.setToolTip("Go through the flagged values one at a time, the things to check first: Enter "
                                "marks the flag checked on all its values and moves on, D marks this value alone as checked or "
                                "unchecked, E changes the cell's value, → skips, ← goes back")
        self.one_btn.toggled.connect(self.set_one_by_one)
        top.addWidget(self.all_columns_box)
        top.addWidget(self.open_only_box)
        top.addWidget(self.minor_box)
        top.addStretch(1)
        top.addWidget(self.one_btn)
        top.addWidget(self.change_btn)
        v.addLayout(top)
        self.step_bar = QFrame()
        self.step_bar.setObjectName("stepBar")
        self.step_bar.setStyleSheet(f"QFrame#stepBar {{ border: 1px solid {FLAG_COLOR.name()}; border-radius: 8px; }}")
        sb = QVBoxLayout(self.step_bar)
        sb.setContentsMargins(14, 10, 12, 10)
        sb.setSpacing(4)
        # header: where the review is; then the flag (what to look at); then the value and what ⏎ covers
        self.step_head = QLabel(textFormat=Qt.TextFormat.RichText)
        style_own(self.step_head, "font-size: 14pt;")
        self.step_flag = QLabel(wordWrap=True)
        style_own(self.step_flag, f"font-size: 15pt; font-weight: 700; color: {FLAG_COLOR.name()};")
        self.step_label = QLabel(textFormat=Qt.TextFormat.RichText, wordWrap=True)
        self.step_also = QLabel(textFormat=Qt.TextFormat.RichText, wordWrap=True)
        for lab in (self.step_head, self.step_flag, self.step_label, self.step_also):
            sb.addWidget(lab)
        sb.addSpacing(4)
        keys = QHBoxLayout()
        keys.setSpacing(8)
        self.back_btn = QPushButton("← Back", clicked=lambda: self.step_back())
        self.skip_btn = QPushButton("Skip →", clicked=lambda: self.step_next())
        self.correct_btn = QPushButton("Change cell value (E)", clicked=lambda: self.step_correct())
        self.value_btn = QPushButton("Mark value as checked (D)", clicked=lambda: self.step_toggle_value())
        self.value_btn.setToolTip("Check or uncheck this value alone. A value marked here keeps its mark when the "
                                  "flag is checked on all its values (⏎).")
        self.accept_btn = QPushButton("Check all values for flag (⏎)", clicked=lambda: self.step_accept())
        self.accept_btn.setToolTip("Mark the flag checked on every value it is about (values checked or unchecked "
                                   "on their own keep their marks), then go to the next value")
        for b in (self.back_btn, self.skip_btn):
            keys.addWidget(b)
        keys.addStretch(1)
        for b in (self.correct_btn, self.value_btn, self.accept_btn):
            keys.addWidget(b)
        for b in (self.back_btn, self.skip_btn, self.correct_btn, self.value_btn, self.accept_btn):
            b.setAutoDefault(False)
            b.setDefault(False)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)          # the keys stay with the table
        sb.addLayout(keys)
        self.step_bar.hide()
        v.addWidget(self.step_bar)
        self._history: List[Tuple[str, str]] = []
        self._keys = _StepKeys(self)
        # flags about a column on every row (e.g. a method's confidence 'for every experiment set'): listed once, in
        # a collapsed list, not as highlights -- they would mark every row and the table would no longer be pared
        # down. "Add their columns to the table" puts their values in the table too.
        self.review_all = False
        every = QHBoxLayout()
        self.everywhere_toggle = QToolButton(checkable=True, checked=False)
        self.everywhere_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.everywhere_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.everywhere_toggle.setStyleSheet("QToolButton { border: none; font-weight: bold; }")
        self.everywhere_toggle.toggled.connect(self._toggle_everywhere)
        # named for what it does to the flags beside it -- not "All columns", which read like "Show all columns"
        self.review_all_btn = QPushButton(self.REVIEW_ALL_OFF, checkable=True)
        self.review_all_btn.setToolTip("Add the columns these flags are about to the table, highlighted like the "
                                       "others, so their values can be checked and changed together; press again "
                                       "to remove them")
        self.review_all_btn.toggled.connect(self._set_review_all)
        every.addWidget(self.everywhere_toggle)
        every.addWidget(self.review_all_btn)
        self.mark_all_btn = QPushButton("Mark all flags checked", clicked=lambda: self.mark_all_checked())
        self.mark_all_btn.setToolTip("Tick every flag in this window not checked yet (e.g. once the whole-paper "
                                     "flags and the remaining values are confirmed); asks first")
        every.addWidget(self.mark_all_btn)
        every.addStretch(1)
        self.everywhere_row = QWidget()
        self.everywhere_row.setLayout(every)
        every.setContentsMargins(0, 0, 0, 0)
        self.everywhere_list = QListWidget()
        self.everywhere_list.setMaximumHeight(130)
        self.everywhere_list.setWordWrap(True)
        self.everywhere_list.setVisible(False)
        self.everywhere_list.itemChanged.connect(self._flag_ticked)
        self.everywhere_list.currentItemChanged.connect(lambda item, _p: self._everywhere_selected(item))
        v.addWidget(self.everywhere_row)
        v.addWidget(self.everywhere_list)

        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                   | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.currentCellChanged.connect(lambda r, c, *_: self._show_cell(r, c))
        self.table.itemChanged.connect(self._edited)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.table.installEventFilter(self._keys)

        self.flag_list = QListWidget()
        self.flag_list.setWordWrap(True)                 # long issues wrap instead of running off sideways
        self.flag_list.itemChanged.connect(self._flag_ticked)
        self.flag_list.currentItemChanged.connect(lambda item, _p: self._show_flag(item))
        self.details = QTextBrowser(placeholderText="Select a flagged (orange) value to see its issues.")
        self.details.setOpenLinks(False)
        self.details.anchorClicked.connect(self._details_link)
        self.details.document().setDocumentMargin(10)
        self._whole_flag = False                     # "Show the whole flag" (a grouped flag's other values too)
        self._shown_flag = None
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(4)
        lv.addWidget(QLabel("<b>Flags on this value</b> &nbsp;<span style='color: palette(placeholder-text)'>tick "
                            "each once dealt with</span>"))
        self.flag_list.setMaximumHeight(110)            # sized to its flags (_fit_flag_list); the details get the room
        lv.addWidget(self.flag_list)
        self._fit_flag_list()
        lv.addWidget(self.details, 1)
        self.image_caption = QLabel(wordWrap=True)
        self.image = QLabel(alignment=Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.image_scroll = QScrollArea(widgetResizable=True)
        self.image_scroll.setWidget(self.image)
        self.image_path = None
        self._flag = None                            # the flag whose location is shown
        self._cell = None                            # the selected value
        self._image_entry = None                     # the tables.json entry shown (None: a figure or page)
        self._boxes: list = []
        self._table_words: dict = {}
        self.zoom: Optional[float] = None            # None = fit the pane's width
        self._zoom_filter = _ZoomFilter(self)
        self.image_scroll.viewport().installEventFilter(self._zoom_filter)
        self.image.installEventFilter(self._zoom_filter)
        zoom_row = QHBoxLayout()
        self.zoom_out_btn = QToolButton(text="−", clicked=lambda: self.zoom_by(-1))
        self.zoom_in_btn = QToolButton(text="+", clicked=lambda: self.zoom_by(1))
        self.fit_btn = QToolButton(text="Fit width", clicked=lambda: self.set_zoom(None))
        self.actual_btn = QToolButton(text="100%", clicked=lambda: self.set_zoom(1.0))
        self.zoom_label = QLabel()
        for wdg in (self.zoom_out_btn, self.zoom_in_btn, self.fit_btn, self.actual_btn):
            zoom_row.addWidget(wdg)
        zoom_row.addWidget(self.zoom_label)
        zoom_row.addStretch(1)
        zoom_row.addWidget(QLabel(f"<span style='color:gray'>{widgets.MOD_KEY} + scroll or pinch to zoom</span>"))
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.addWidget(self.image_caption)
        self.zoom_bar = QWidget()
        self.zoom_bar.setLayout(zoom_row)
        zoom_row.setContentsMargins(0, 0, 0, 0)
        self.zoom_bar.setVisible(False)
        rv.addWidget(self.zoom_bar)
        rv.addWidget(self.image_scroll, 1)
        bottom = QSplitter(Qt.Orientation.Horizontal)
        bottom.addWidget(left)
        bottom.addWidget(right)
        bottom.setSizes([430, 870])
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.table)
        split.addWidget(bottom)
        split.setSizes([300, 560])
        v.addWidget(split, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        v.addWidget(buttons)
        if read_only:
            self.howto.setText("Select a value for its flags and the table or figure it came from. This is a check's "
                               "rebuild: values can't be corrected and flags can't be ticked here.")
            self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            for w in (self.change_btn, self.mark_all_btn, self.review_all_btn, self.one_btn):
                w.setVisible(False)
        self._load()
        if note:
            self.summary_note(note)
        if self.focus:
            self.show_value(*self.focus)
        if one_by_one and not read_only:
            self.one_btn.setChecked(True)

    # ---- one value at a time ---------------------------------------------------------------------------------------
    def review_order(self) -> List[Tuple[str, str]]:
        """The values with flags not checked yet, in the order to review them: those whose flags are to check, then
        the assumed ones, then notes; each in the table's order (row, then column)."""
        from parameter_extractor import flag_review
        rank = {t: n for n, (t, _label) in enumerate(flag_review.TIERS)}
        rows = {row.get("full_id", ""): n for n, row in enumerate(self.rows)}
        cols = {c: n for n, c in enumerate(self.header)}

        def tier(cell) -> int:
            return min((rank.get(flag_review.tier(f), 9) for f, key in self.cell_flags.get(cell, [])
                        if not self._done(key, cell)), default=9)
        cells = [c for c in self.cell_flags if self._open(c)]
        return sorted(cells, key=lambda c: (tier(c), rows.get(c[0], 1 << 30), cols.get(c[1], 1 << 30)))

    def set_one_by_one(self, on: bool) -> None:
        self.step_bar.setVisible(on)
        if not on:
            return
        self._history = []
        order = self.review_order()
        if order and self._cell not in order:
            self.show_value(*order[0])
        self._update_step()
        self.table.setFocus()

    def _update_step(self) -> None:
        from parameter_extractor import flag_review
        order = self.review_order()
        cell = self._cell
        muted = self.palette().color(self.palette().ColorRole.PlaceholderText).name()
        if not order:
            self.step_head.setText("<b>Every flagged value is checked</b>")
            self.step_flag.setText("")
            self.step_flag.setVisible(False)
            self.step_label.setText(f"<span style='color:{muted}'>Untick a flag below, or press D on a value, to "
                                    f"review it again.</span>")
            self.step_also.setVisible(False)
            for b in (self.skip_btn, self.correct_btn, self.accept_btn):
                b.setEnabled(False)
            self._value_button(cell)
            self.back_btn.setEnabled(bool(self._history))
            return
        here = order.index(cell) + 1 if cell in order else 0
        all_here = self.cell_flags.get(cell, []) if cell else []
        flags = [f for f, key in all_here if not self._done(key, cell)]
        tiers = dict(flag_review.TIERS)
        shown = flags or [f for f, _k in all_here]
        tier = tiers[min((flag_review.tier(f) for f in shown), key=lambda t: list(tiers).index(t))] if shown else ""
        count = (f"<b>{here}</b> of {len(order)} to go" if here else f"<b>{len(order)}</b> to go")
        self.step_head.setText(count + (f"&nbsp;&nbsp;<span style='color:{muted}'>·&nbsp;&nbsp;{escape(tier)}</span>"
                                        if tier else ""))
        self.step_flag.setText(" · ".join(dict.fromkeys(flag_title(f) for f in shown)))
        self.step_flag.setVisible(bool(shown))
        state = ""
        if cell and all_here and not flags:
            state = f" &nbsp;<span style='color:{muted}'>(checked)</span>"
        elif cell and any(self._own_mark(k, cell) for _f, k in all_here):
            state = f" &nbsp;<span style='color:{muted}'>(kept open on its own)</span>"
        self.step_label.setText(f"<b>{escape(cell[1])}</b>&nbsp;&nbsp;<span style='color:{muted}'>row</span> "
                                f"{escape(cell[0])}{state}" if cell else "")
        # a flag about several values is checked for all of them at once (but values marked on their own): say so
        keys = {key for _f, key in all_here if not self._done(key, cell)}
        others = sum(1 for c, fs in self.cell_flags.items() if c != cell and self._open(c)
                     and any(key in keys and not self._own_mark(key, c) for _f, key in fs))
        self.step_also.setText(f"<span style='color:{FLAG_COLOR.name()}'>⏎ also checks {others} other value"
                               f"{'s' if others != 1 else ''} with this flag</span>" if others else "")
        self.step_also.setVisible(bool(others))
        self.accept_btn.setEnabled(bool(flags))
        self.correct_btn.setEnabled(cell is not None and cell[1] not in corr.FIXED_COLUMNS)
        self.skip_btn.setEnabled(True)
        self._value_button(cell)
        self.back_btn.setEnabled(bool(self._history))

    def _value_button(self, cell) -> None:
        flagged = bool(cell and self.cell_flags.get(cell))
        self.value_btn.setEnabled(flagged and not self.read_only)
        self.value_btn.setText("Mark value as unchecked (D)" if flagged and not self._open(cell) else
                               "Mark value as checked (D)")

    def step_toggle_value(self) -> None:
        """D: this value alone checked (or, when it is checked, kept open), whatever its flags' own marks say."""
        cell = self._cell
        if self.read_only or not cell or not self.cell_flags.get(cell):
            return
        on = self._open(cell)
        for _f, key in self.cell_flags[cell]:
            self.checked.discard(corr.value_mark(key, *cell, not on))
            self.checked.add(corr.value_mark(key, *cell, on))
        corr.save_checked(self.result.run_dir, self.checked)
        self.changed = True
        self._load()
        self.show_value(*cell)
        self._update_step()
        self.table.setFocus()
        self.on_changed()

    def _go(self, cell, remember: bool = True) -> None:
        if remember and self._cell and self._cell != cell:
            self._history.append(self._cell)
        self.show_value(*cell)
        self._update_step()
        self.table.setFocus()

    def _after(self, order: List[Tuple[str, str]], cell) -> Optional[Tuple[str, str]]:
        """The value after `cell` in `order` (from the start when it isn't there, round to the start at the end)."""
        rest = [c for c in order if c != cell]
        if not rest:
            return None
        if cell in order:
            i = order.index(cell)
            later = [c for c in order[i + 1:] if c != cell]
            return later[0] if later else rest[0]
        return rest[0]

    def step_next(self) -> None:
        """→: the next value to check, this one left as it is."""
        nxt = self._after(self.review_order(), self._cell)
        if nxt is not None:
            self._go(nxt)
        else:
            self._update_step()

    def step_back(self) -> None:
        """←: the value shown before."""
        while self._history:
            cell = self._history.pop()
            if self.show_value(*cell):
                self._update_step()
                self.table.setFocus()
                return
        self._update_step()

    def step_accept(self) -> None:
        """⏎: this value's open flags checked on every value they are about (values marked on their own keep their
        marks), then the next value to check."""
        if self.read_only or not self._cell:
            return
        cell = self._cell
        order = self.review_order()
        keys = [key for _f, key in self.cell_flags.get(cell, []) if not self._done(key, cell)]
        if not keys:
            self.step_next()
            return
        nxt = self._after(order, cell)
        self.checked -= {corr.value_mark(key, *cell, False) for key in keys}     # pressed on this value: it too
        self.tick_keys(keys)                         # refills the table
        self._history.append(cell)
        if nxt is not None and self._open(nxt):
            self.show_value(*nxt)
        elif (order := self.review_order()):
            self.show_value(*order[0])
        else:
            self.show_value(*cell)
        self._update_step()
        self.table.setFocus()

    def step_correct(self) -> None:
        """E: edit the value in its cell (Enter saves it; its flags stay open until ⏎)."""
        item = self.table.currentItem()
        if item is not None and not self.read_only and item.flags() & Qt.ItemFlag.ItemIsEditable:
            self.table.editItem(item)

    def show_value(self, full_id: str, column: str) -> bool:
        """Select this value in the table (and so its details and table image). False when it isn't in the table."""
        for r in range(self.table.rowCount()):
            for c in range(self.table.columnCount()):
                if self._cell_of(r, c) == (full_id, column):
                    self.table.setCurrentCell(r, c)
                    if self._cell != (full_id, column):      # the same place after a refill: no signal
                        self._show_cell(r, c)
                    self.table.scrollToItem(self.table.item(r, c))
                    return True
        return False

    # ---- data ------------------------------------------------------------------------------------------------------
    def _load(self) -> None:
        r = self.result
        with open(r.csv_path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            self.header = list(reader.fieldnames or [])
            self.rows = list(reader)
        obs = []
        if r.observations_path and Path(r.observations_path).is_file():
            with open(r.observations_path, newline="", encoding="utf-8") as f:
                obs = list(csv.DictReader(f))
        index = ft.Index(obs, self.header, set_labels=ft.plan_set_labels(r.run_dir))
        # each cell's own provenance (its value, quote, location): shown above its flags -- a flag's quote can be
        # another cell's (one flag about several values)
        self.cell_info = {(o.get("full_id", ""), o.get("column", "")): o for o in obs}
        self._cell_html = ""
        all_rows = {row.get("full_id", "") for row in self.rows}
        self.cell_flags: Dict[Tuple[str, str], List[Tuple[object, str]]] = {}
        self.everywhere: List[Tuple[object, str, List[str]]] = []
        from parameter_extractor import flag_review, flag_settings   # hidden kinds: not listed (kept on file)
        profile = flag_settings.get()
        entries = [(f, "") for f in flag_settings.visible(r.paper_flags, profile)] + \
                  [(f, rid) for rid, fs in r.row_flags.items() for f in flag_settings.visible(fs, profile)]
        values = {(row.get("full_id", ""), c): row.get(c, "") for row in self.rows for c in self.header}
        self.hidden_minor = set()
        for flag, rid in entries:
            key = corr.flag_key(flag, rid)
            if flag_review.tier(flag, profile) == "note" and not self.minor_box.isChecked():
                self.hidden_minor.add(key)
                continue
            cells = ft.targets(flag, index, rid)
            if len(all_rows) > 1 and ({fid for fid, _ in cells} >= all_rows or _one_value(flag, cells, values)):
                self.everywhere.append((flag, key, sorted({col for _, col in cells}), cells))
                if not self.review_all:
                    continue
            for cell in cells:
                self.cell_flags.setdefault(cell, []).append((flag, key))
        self.checked = corr.load_checked(r.run_dir)
        self.everywhere_list.blockSignals(True)
        self.everywhere_list.clear()
        for flag, key, cols, _cells in self.everywhere:
            item = QListWidgetItem(f"{', '.join(cols)}: {flag.message.splitlines()[0][:150]}")
            item.setData(Qt.ItemDataRole.UserRole, (flag, key))
            if not getattr(self, "read_only", False):
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if key in self.checked else Qt.CheckState.Unchecked)
            self.everywhere_list.addItem(item)
        self.everywhere_list.blockSignals(False)
        for wdg in (self.everywhere_toggle, self.review_all_btn):     # (the row stays: Mark all flags checked)
            wdg.setVisible(bool(self.everywhere))
        self.mark_all_btn.setEnabled(bool(self.all_flag_keys() - self.checked))
        self.everywhere_list.setVisible(bool(self.everywhere) and self.everywhere_toggle.isChecked())
        n_open = sum(key not in self.checked for _f, key, _c, _cells in self.everywhere)
        self.everywhere_toggle.setText(f"{EVERYWHERE_TITLE} ({len(self.everywhere)}, {n_open} not checked yet)")
        n_minor = len(self.hidden_minor - self.checked)
        self.minor_box.setText(f"Show notes ({n_minor} not checked)" if n_minor or self.hidden_minor
                               else "Show notes")
        self.corrected = corr.load(r.run_dir)
        self._fill_table()

    def _done(self, key: str, cell) -> bool:
        """The flag counts as checked for this value (its own mark for the value, else the flag's)."""
        return corr.value_checked(self.checked, key, *cell) if cell else key in self.checked

    def _own_mark(self, key: str, cell) -> bool:
        return bool(cell) and any(corr.value_mark(key, *cell, on) in self.checked for on in (True, False))

    def _open(self, cell) -> bool:
        return any(not self._done(key, cell) for _f, key in self.cell_flags.get(cell, []))

    def _fill_table(self) -> None:
        self._filling = True
        try:
            self._fill_table_now()
        finally:
            self._filling = False

    def _fill_table_now(self) -> None:
        open_only = self.open_only_box.isChecked()
        cells = [c for c in self.cell_flags if not open_only or self._open(c)]
        focus = getattr(self, "focus", None)
        rows = [row for row in self.rows if any((row.get("full_id"), col) in self.cell_flags and
                                                (not open_only or self._open((row.get("full_id"), col)))
                                                for col in self.header) or (focus and row.get("full_id") == focus[0])]
        flagged_cols = {col for _fid, col in cells}
        if self.all_columns_box.isChecked():
            cols = [c for c in self.header if any(r.get(c) for r in rows) or c in flagged_cols]
        else:
            cols = [c for c in ROW_ID_COLUMNS if c in self.header] + [c for c in self.header if c in flagged_cols]
        if focus and focus[1] in self.header and focus[1] not in cols:
            cols.append(focus[1])
            cols = [c for c in self.header if c in cols]               # in the dataset's order
        if LAST_COLUMN in self.header:
            cols = [c for c in cols if c != LAST_COLUMN] + [LAST_COLUMN]
        t = self.table
        t.clear()
        t.setColumnCount(len(cols))
        t.setRowCount(len(rows))
        t.setHorizontalHeaderLabels(cols)
        for r, row in enumerate(rows):
            for c, col in enumerate(cols):
                text = row.get(col, "")
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, (row.get("full_id", ""), col, text))
                cell = (row.get("full_id", ""), col)
                if col in corr.FIXED_COLUMNS:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if cell in self.corrected:
                    item.setBackground(QBrush(CORRECTED_COLOR))
                    item.setForeground(QBrush(MARK_TEXT))
                    item.setToolTip(f"Corrected (extracted: {self.corrected[cell].extracted or 'empty'})")
                if cell in self.cell_flags:
                    item.setBackground(QBrush(FLAG_COLOR if self._open(cell) else CHECKED_COLOR))
                    item.setForeground(QBrush(MARK_TEXT))
                    font = item.font()
                    font.setBold(self._open(cell))
                    item.setFont(font)
                    n = len(self.cell_flags[cell])
                    item.setToolTip(f"{n} flag(s) on this value -- select it to see them"
                                    + (" (all checked)" if not self._open(cell) else ""))
                t.setItem(r, c, item)
        t.resizeColumnsToContents()
        for c in range(t.columnCount()):
            t.setColumnWidth(c, min(t.columnWidth(c), 420 if cols[c] == LAST_COLUMN else 260))
        self._selection_changed()
        n_open = sum(self._open(c) for c in self.cell_flags)
        n_rows = len({fid for fid, _ in self.cell_flags})
        muted = self.palette().color(self.palette().ColorRole.PlaceholderText).name()
        self.summary.setText(
            f"<b>{n_open}</b> of {len(self.cell_flags)} flagged value{'s' if len(self.cell_flags) != 1 else ''} to "
            f"check <span style='color:{muted}; font-size: 12pt'>&nbsp;in {n_rows} row{'s' if n_rows != 1 else ''}"
            f"</span>")

        def key(color, text):
            return (f"<span style='background:{color.name()}'>&nbsp;&nbsp;&nbsp;&nbsp;</span>&nbsp;"
                    f"<span style='color:{muted}'>{text}</span>")
        self.legend.setText("&nbsp;&nbsp;&nbsp;".join((key(FLAG_COLOR, "flagged"), key(CHECKED_COLOR, "checked"),
                                                       key(CORRECTED_COLOR, "corrected"))))

    # ---- a cell ----------------------------------------------------------------------------------------------------
    def _cell_of(self, r: int, c: int):
        item = self.table.item(r, c)
        data = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        return (data[0], data[1]) if data else None

    def _show_cell(self, r: int, c: int) -> None:
        cell = self._cell_of(r, c)
        self._cell = cell
        self._cell_html = self._this_value(cell) if cell else ""
        self.flag_list.blockSignals(True)
        self.flag_list.clear()
        for flag, key in (self.cell_flags.get(cell, []) if cell else []):
            merged = _split_merged(flag.message or "")[1]
            item = QListWidgetItem(flag_title(flag) + (f"  (also: {', '.join(kind_label(k) for k, _m in merged)})"
                                                            if merged else ""))
            item.setToolTip(flag.message.splitlines()[0][:400])
            item.setData(Qt.ItemDataRole.UserRole, (flag, key))
            if not getattr(self, "read_only", False):
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if self._done(key, cell) else Qt.CheckState.Unchecked)
            self.flag_list.addItem(item)
        self.flag_list.blockSignals(False)
        self._fit_flag_list()
        if self.flag_list.count():
            self._shown_flag = None
            self.flag_list.setCurrentRow(0)
        else:
            self._shown_flag = None
            self.details.setHtml(self._style() + self._cell_html
                                 + ("<p class='more'>No flags on this value.</p>" if cell else ""))
            self._show_place(None)
        if getattr(self, "one_btn", None) is not None and self.one_btn.isChecked():
            self._update_step()                      # a value chosen by hand: the bar follows it

    def _fit_flag_list(self) -> None:
        """The flag list as tall as its flags (up to four lines; it scrolls beyond), so the details get the room."""
        n = max(1, min(4, self.flag_list.count()))
        row = self.flag_list.sizeHintForRow(0) if self.flag_list.count() else 0
        row = max(row, self.fontMetrics().height() + 8)
        self.flag_list.setFixedHeight(n * row + 2 * self.flag_list.frameWidth() + 2)

    def _style(self) -> str:
        muted = self.palette().color(self.palette().ColorRole.PlaceholderText).name()
        return details_style(muted)

    def _card(self) -> str:
        """A card's background in the details: the base colour a little toward the text colour (either theme)."""
        pal = self.details.palette()
        a, b = pal.color(pal.ColorRole.Base), pal.color(pal.ColorRole.Text)
        mix = lambda x, y: int(x + (y - x) * 0.09)
        return QColor(mix(a.red(), b.red()), mix(a.green(), b.green()), mix(a.blue(), b.blue())).name()

    def _show_flag(self, item) -> None:
        data = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if not data:
            return
        if data[0] is not self._shown_flag:
            self._whole_flag = False
        self._shown_flag = data[0]
        self._render_details()
        self._show_place(data[0])

    def _details_link(self, url) -> None:
        if url.toString() == "#whole":
            self._whole_flag = not self._whole_flag
            self._render_details()

    def _render_details(self) -> None:
        flag = self._shown_flag
        if flag is None:
            return
        cell = self._cell if self._cell in self.cell_flags and any(
            f is flag for f, _k in self.cell_flags.get(self._cell, [])) else None
        # this value first (what is selected, as the paper prints it and as the dataset has it), then its flags
        self.details.setHtml(self._style() + (self._cell_html + "<hr>" if cell else "") + self._flag_html(flag, cell))

    def _flag_html(self, flag, cell) -> str:
        """A flag in plain words: the part about this value (a grouped flag lists several), the other flags merged
        into it, and its quote and location when they are this value's."""
        main, merged = _split_merged(flag.message or "")
        o = self.cell_info.get(cell) or {} if cell else {}
        hints = self._cell_hints(cell) if cell else ([], [])
        parts, hidden = [], 0
        text, left = (main, 0) if self._whole_flag or not cell else _about(main, *hints)
        hidden = max(hidden, left)
        # the inputs are shown with the value here: the main table's 'Hover a value ...' doesn't apply
        text = re.sub(r"\s*Hover a value to see [^.]*\.", "", text)
        parts.append(f"<h3>{escape(flag_title(flag))}</h3>{flag_body_html(text)}")
        # the flag's quote and location: shown when they add something -- not when they are this value's own (shown
        # above), and another value's only with the whole flag
        quote = flag.quote or flag.table_image_quote or flag.unverified_quote or ""
        where = ", ".join(x for x in (flag.source or "", f"p. {flag.page}" if flag.page else "") if x)
        cell_quote = ft._norm_text(o.get("quote", ""))
        same_quote = bool(cell_quote) and ft._norm_text(quote) == cell_quote
        own = not cell or not cell_quote or ft._quote_matches(cell_quote, ft._norm_text(quote))
        cell_where = ", ".join(x for x in (source_parts(o.get("source", ""))[0],
                                           f"p. {o['page']}" if o.get("page") else "") if x)
        rows = []
        if quote and not same_quote and (own or self._whole_flag):
            label = "Flag's quote" if own else "Flag's quote (another value's)"
            rows.append((label, f"<i>“{escape(quote)}”</i>" + (" -- not found word for word in the paper"
                                                              if quote == flag.unverified_quote else "")))
        if where and ft._norm_text(where) != ft._norm_text(cell_where) and (own or self._whole_flag or not quote):
            rows.append(("Flag's location", escape(where)))
        if rows:
            parts.append(_table(rows))
        for kind, msg in merged:
            text, left = (msg, 0) if self._whole_flag or not cell else _about(msg, *hints)
            hidden = max(hidden, left)
            parts.append(f"<h4>Also flagged: {escape(kind_label(kind))}</h4>{flag_body_html(text)}")
        if hidden or self._whole_flag:
            parts.append("<p class='more'>" + (f"This flag also lists {hidden} other value(s). "
                                               "<a href='#whole'>Show the whole flag</a>" if not self._whole_flag
                                               else "<a href='#whole'>Show only the part about this value</a>")
                         + "</p>")
        return "".join(parts)

    def _cell_hints(self, cell) -> Tuple[List[str], List[str]]:
        """What identifies this value in a flag's text: its set's label, its quote's numbers."""
        from parameter_extractor.ingestion.table_locate import numbers_in
        labels = []
        n = (self.cell_info.get(cell) or {}).get("set_id", "")[-3:]
        plan = ft.plan_set_labels(self.result.run_dir)
        if n.isdigit() and 0 < int(n) <= len(plan):
            labels.append(plan[int(n) - 1])
        quote = (self.cell_info.get(cell) or {}).get("quote", "")
        return labels, [f"{x:g}" for x in numbers_in(quote)]

    def _this_value(self, cell) -> str:
        """The selected cell's own value, quote and location (from the observations file). A value the app converted
        or calculated from what the paper prints shows both side by side (the image boxes the
        paper's value, which was only in a note)."""
        o = self.cell_info.get(cell) or {}
        row = next((r for r in self.rows if r.get("full_id") == cell[0]), {})
        value = row.get(cell[1], "")
        source = o.get("source", "")
        where_text, found = source_parts(source)
        printed, notes = printed_form(found)
        unit = o.get("unit", "")
        shown = (f"<span class='big'>{escape(value)}</span>" + (f" {escape(unit)}" if unit else "")
                 if value else "<i>empty</i>")
        if o.get("extracted_value"):
            shown += f"<br><span class='how'>corrected; extracted as {escape(o['extracted_value'])}</span>"
        place = escape(cell[0]) + (f" &nbsp;·&nbsp; set {escape(row.get('set_id', '')[-3:])}, sample "
                                   f"{escape(row.get('sample_id', '')[-3:])}" if row.get("set_id") else "")
        html = (f"<h3>This value</h3><p><b>{escape(cell[1])}</b><br><span class='how'>row {place}</span></p>")
        made = how_made(o.get("origin", ""), where_text)
        if cell[1] == LAST_COLUMN and value:
            return html + _table(source_note_rows(value))
        if made and value:
            card = self._card()
            html += (f"<table width='100%' cellspacing='0' cellpadding='8' style='margin: 4px 0 8px 0'><tr>"
                     f"<td bgcolor='{card}' style='padding: 8px 10px'><span class='lab'>IN THE DATASET</span><br>{shown}"
                     f"{_yes_no(cell[1], value)}<br><span class='how'>{escape(made[0])}</span></td></tr></table>")
            rows = made[1]
            where_text = ""
        elif printed and value:
            card = self._card()
            html += (f"<table width='100%' cellspacing='0' cellpadding='8' style='margin: 4px 0 8px 0'><tr>"
                     f"<td width='50%' bgcolor='{card}' style='padding: 8px 10px'><span class='lab'>IN THE PAPER</span><br>"
                     f"<span class='big'>{_sci(printed[0])}</span><br><span class='how'>as printed</span></td>"
                     f"<td width='10' style='padding: 0'></td>"
                     f"<td width='50%' bgcolor='{card}' style='padding: 8px 10px'><span class='lab'>IN THE DATASET</span><br>{shown}<br>"
                     f"<span class='how'>{escape(printed[1])} by the app</span></td></tr></table>")
            rows = []
        else:
            rows = [("Value", shown)]
        if o.get("quote"):
            check = {"no": " -- not found word for word in the paper", "table image": " -- read from the table image"}
            rows.append(("Quote", f"<i>“{escape(o['quote'])}”</i>{check.get(o.get('quote_in_paper', ''), '')}"))
        where = ", ".join(x for x in (where_text, f"p. {o['page']}" if o.get("page") else "")
                          if x)
        if where:
            rows.append(("Where", escape(where)))
        for note in notes:
            rows.append(("Note", escape(note)))
        return html + _table(rows)

    def _saved_table(self, text: str):
        """The tables.json entry of the first saved table `text` names."""
        for m in _PLACE.finditer(text or ""):
            if m.group(1).lower().startswith("table"):
                for t in self.result.tables or []:
                    if str(t.get("table_id", "")).lower() == f"table {m.group(2)}".lower() and t.get("image") and \
                            Path(t["image"]).is_file():
                        return t
        return None

    def _saved_figure(self, text: str) -> Tuple[Optional[str], str]:
        """(image, caption) of the first saved figure `text` names ('Fig. 2', 'Figure. 2')."""
        for m in _PLACE.finditer(text or ""):
            if m.group(1).lower().startswith("fig"):
                for f in self.result.figures or []:
                    if str(f.get("figure_id", "")).lower() == f"fig. {m.group(2)}".lower():
                        image = f.get("annotated_image") or f.get("image")
                        if image and Path(image).is_file():
                            return image, f"{f['figure_id']} (as saved with the run)"
        return None, ""

    def _row_place(self, fid: str) -> Tuple[Optional[str], str, Optional[dict]]:
        """The table or figure a ROW comes from (any cell of a row shows it): its flagged
        values' locations first, then the row's data_location ('Table. 1', 'Figure. 2') and source_notes."""
        row = next((r for r in self.rows if r.get("full_id") == fid), {})
        texts = [(self.cell_info.get(c) or {}).get("source", "") for c in self.cell_flags if c[0] == fid]
        texts += [row.get("data_location", ""), row.get("source_notes", "")]
        for text in texts:
            table = self._saved_table(text)
            if table is not None:
                return table["image"], f"{table['table_id']} (as saved with the run; this row's source)", table
            image, caption = self._saved_figure(text)
            if image:
                return image, caption.replace(")", "; this row's source)"), None
        return None, "", None

    def _image_for(self, flag, cell=None) -> Tuple[Optional[str], str, Optional[dict]]:
        """(image path, caption, tables.json entry): the saved table the value's own location names; else the table
        or figure its row comes from; else the saved table / figure the flag's location names; else the flag's page
        render."""
        own = self._saved_table((self.cell_info.get(cell) or {}).get("source", "")) if cell else None
        if own is not None:
            return own["image"], f"{own['table_id']} (as saved with the run)", own
        if cell:
            found = self._row_place(cell[0])
            if found[0]:
                return found
        if flag is None:
            return None, "", None
        text = " ".join(x for x in (flag.source or "", flag.message or "") if x)
        m = _PLACE.search(text)
        if m:
            if m.group(1).lower().startswith("table"):
                t = self._saved_table(text)
                if t is not None:
                    return t["image"], f"{t['table_id']} (as saved with the run)", t
            else:
                image, caption = self._saved_figure(text)
                if image:
                    return image, caption, None
        if flag.page:
            page = Path(self.result.run_dir) / "page_images" / f"page-{flag.page}.jpg"
            pieces = sorted(page.parent.glob(f"page-{flag.page}*.jpg")) if page.parent.is_dir() else []
            if pieces:
                return str(pieces[0]), f"page {flag.page} of the paper", None
        return None, "", None

    def _show_place(self, flag) -> None:
        self._flag = flag
        self._refresh_place()

    def _refresh_place(self) -> None:
        cell = self._cell
        path, caption, entry = self._image_for(self._flag, cell)
        self.zoom_bar.setVisible(bool(path))
        if not path:
            self._pixmap, self.image_path, self._image_entry, self._boxes = None, None, None, []
            self.image.clear()
            self.image_caption.setText("<span style='color:gray'>No saved table or figure for this flag's "
                                       "location.</span>" if self._flag is not None else "")
            return
        if path != self.image_path:
            self.image_path = path
            self._pixmap = QPixmap(path)
        self._image_entry = entry
        self._boxes, note = self._marks(cell, entry) if entry is not None else self._figure_marks(cell, path)
        self.image_caption.setText(f"<b>{escape(caption)}</b>" + (f"<br><span style='color:gray'>{escape(note)}"
                                                                   f"</span>" if note else ""))
        self._render_image(scroll=True)

    def _marks(self, cell, entry) -> Tuple[list, str]:
        """Boxes on the table image for the value `cell` (its own location must be this table), and a note."""
        if cell is None or entry is None:
            return [], ""
        o = self.cell_info.get(cell) or {}
        own = self._saved_table(o.get("source", "")) is entry
        row = next((r for r in self.rows if r.get("full_id") == cell[0]), {})
        value = o.get("extracted_value") or o.get("value", "") or row.get(cell[1], "")
        if not value:
            return [], ""
        words = self._words_of(entry)
        if words.problem:
            return [], f"Not marked: {words.problem}." if own else ""
        from parameter_extractor.ingestion.table_locate import locate
        # a value from elsewhere (another table, the text, a calculation) may still be printed here -- in the table or
        # its caption -- but only the value itself is looked for, not its quote's numbers
        boxes, how = locate(words.words, value, o.get("quote", "") if own else "")
        name = f"{cell[1]} of row {cell[0]}"
        if not boxes:
            return [], (f"{name}: not found in the table's text layer -- look for it by eye." if own else "")
        where = "the table's text" if getattr(words, "how", "") != "text recognition on the image" else \
            "the table's image (read by text recognition)"
        return boxes, f"{name}: boxed where {where} has {how}" + \
            (f" ({len(boxes)} places)" if len(boxes) > 1 else "") + "."

    def _figure_marks(self, cell, path: str) -> Tuple[list, str]:
        """A row digitized from a figure: its series' points boxed on the saved digitized image (the image is cut
        from the page render: its annotated_box, or annotate.figure_area_box for older files)."""
        if cell is None or not str(path).endswith(".digitized.png"):
            return [], ""
        row = next((r for r in self.rows if r.get("full_id") == cell[0]), {})
        m = re.search(r"series '(.+?)'(?:,|$| \()", row.get("source_notes", "") or "")
        if not m:
            return [], ""
        try:
            from parameter_extractor.digitizing.annotate import figure_area_box
            from parameter_extractor.schemas.figures import DigitizedFigure
            fig = DigitizedFigure.model_validate_json(Path(str(path).replace(".png", ".json")).read_text())
        except Exception:                                  # an older or moved figure file: no marks, nothing breaks
            return [], ""
        series = next((s for s in fig.series if s.label == m.group(1)), None)
        if series is None or not series.points:
            return [], ""
        # where the image was cut: saved with it since 2026-12-13; older files were cut around the figure's area
        x0, y0, _x1, _y1 = fig.annotated_box or figure_area_box(fig, 10 ** 6, 10 ** 6)
        boxes = [(p.px - x0 - 12, p.py - y0 - 12, p.px - x0 + 12, p.py - y0 + 12) for p in series.points]
        return boxes, f"This row's series '{series.label}': its {len(boxes)} point(s) boxed."

    def _words_of(self, entry):
        from parameter_extractor.ingestion.table_locate import TableWords
        key = entry.get("table_id", "")
        if key not in self._table_words:
            # no PDF (moved) or no text layer: TableWords reads the saved image by text recognition where it can
            self._table_words[key] = TableWords(self._pdf_for(entry), entry)
        return self._table_words[key]

    def _pdf_for(self, entry) -> Optional[Path]:
        import json
        try:
            pdf = Path(json.loads((Path(self.result.run_dir) / "source.json").read_text()).get("pdf") or "")
        except (OSError, ValueError):
            return None
        if not pdf.is_file():
            return None
        if str(entry.get("page_label", "")).startswith("S"):        # a supplement's table: its own PDF
            from parameter_extractor.ingestion.supplements import find_supplements
            found = find_supplements(pdf)
            return found[0] if found else None
        return pdf

    def current_zoom(self) -> float:
        """The zoom in use: 1.0 = the image's own pixels at the screen's logical size."""
        if self.zoom is not None:
            return self.zoom
        pix = getattr(self, "_pixmap", None)
        if pix is None or pix.isNull() or not pix.width():
            return 1.0
        return max(0.1, (self.image_scroll.viewport().width() - 8) / pix.width())

    def set_zoom(self, zoom: Optional[float]) -> None:
        self.zoom = None if zoom is None else max(0.1, min(6.0, zoom))
        self._render_image()

    def zoom_by(self, step: int) -> None:
        now = self.current_zoom()
        if step > 0:
            self.set_zoom(next((z for z in ZOOM_STEPS if z > now * 1.01), ZOOM_STEPS[-1]))
        else:
            self.set_zoom(next((z for z in reversed(ZOOM_STEPS) if z < now * 0.99), ZOOM_STEPS[0]))

    def _render_image(self, scroll: bool = False) -> None:
        pix = getattr(self, "_pixmap", None)
        if pix is None or pix.isNull():
            return
        if self._boxes:
            pix = QPixmap(pix)                        # the saved image stays as it is
            painter = QPainter(pix)
            painter.setPen(QPen(MARK_PEN, 3))
            painter.setBrush(MARK_FILL)
            for x0, y0, x1, y1 in self._boxes:
                painter.drawRect(int(x0) - 4, int(y0) - 3, int(x1 - x0) + 8, int(y1 - y0) + 6)
            painter.end()
        zoom = self.current_zoom()
        ratio = self.devicePixelRatioF() or 1.0         # sharp on Retina screens: scaled in device pixels
        scaled = pix.scaledToWidth(max(1, int(pix.width() * zoom * ratio)), Qt.TransformationMode.SmoothTransformation)
        scaled.setDevicePixelRatio(ratio)
        self.image.setPixmap(scaled)
        self.zoom_label.setText(f"{zoom:.0%}" + (" (fit width)" if self.zoom is None else ""))
        if scroll and self._boxes:                    # the first mark in view (zoomed in, it can be off-screen)
            x0, y0, x1, y1 = self._boxes[0]
            self.image.adjustSize()
            self.image_scroll.ensureVisible(int((x0 + x1) / 2 * zoom), int((y0 + y1) / 2 * zoom), 120, 80)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.zoom is None:
            self._render_image()

    def _toggle_everywhere(self, on: bool) -> None:
        self.everywhere_toggle.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.everywhere_list.setVisible(on and bool(self.everywhere))

    REVIEW_ALL_OFF, REVIEW_ALL_ON = "Add their columns to the table", "Remove their columns from the table"

    def _set_review_all(self, on: bool) -> None:
        self.review_all = on
        self.review_all_btn.setText(self.REVIEW_ALL_ON if on else self.REVIEW_ALL_OFF)
        self._load()

    def _everywhere_selected(self, item) -> None:
        """A flag on every row: its details; with their columns added, its values selected in the table (to change together)."""
        self._cell_html = ""
        self._show_flag(item)
        data = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if not data or not self.review_all:
            return
        cells = next((c for f, k, _cols, c in self.everywhere if k == data[1]), set())
        self.select_cells(cells)

    def select_cells(self, cells) -> None:
        t = self.table
        model, selection = t.model(), QItemSelection()
        for r in range(t.rowCount()):
            for c in range(t.columnCount()):
                if self._cell_of(r, c) in cells:
                    index = model.index(r, c)
                    selection.select(index, index)
        t.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def selected_cells(self) -> List[Tuple[str, str, str]]:
        """(row, column, value shown) of the selected values that can be changed (not the row ids)."""
        out = []
        for item in self.table.selectedItems():
            data = item.data(Qt.ItemDataRole.UserRole)
            if data and data[1] not in corr.FIXED_COLUMNS:
                out.append(tuple(data))
        return out

    def _selection_changed(self) -> None:
        n = len(self.selected_cells())
        self.change_btn.setEnabled(n > 0)
        self.change_btn.setText(f"Change {n} selected values…" if n > 1 else "Change selected values…")

    def _table_menu(self, pos) -> None:
        if self.read_only:
            return
        cells = self.selected_cells()
        if not cells:
            return
        menu = QMenu(self)
        item = self.table.itemAt(pos)
        here = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if here and here[1] not in corr.FIXED_COLUMNS:
            shown = here[2] if len(here[2]) <= 30 else here[2][:30] + "…"
            menu.addAction(f"Replace whole column with value ('{shown or 'empty'}')",
                           lambda: self.replace_column(here[1], here[2]))
        menu.addAction(f"Change {len(cells)} selected value(s)…", self.change_selected)
        corrected = [c for c in cells if (c[0], c[1]) in self.corrected]
        if corrected:
            menu.addAction(f"Revert {len(corrected)} corrected value(s) to the extracted value",
                           lambda: self.revert_cells(corrected))
        keys = {key for fid, col, _b in cells for _f, key in self.cell_flags.get((fid, col), [])}
        if keys - self.checked:
            menu.addAction(f"Tick the flags of the selected value(s) ({len(keys - self.checked)})",
                           lambda: self.tick_keys(keys))
        if self._undo:
            menu.addSeparator()
            menu.addAction(f"Undo: {self._undo[-1][0]}", self.undo)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    # ---- undo (Ctrl+Z): every change made in this window ---------------------------------------------------------
    def _remember(self, label: str, cells) -> None:
        """Before a change: how the cells are now (their corrections; None = as extracted)."""
        self._undo.append((label, [(fid, col, self.corrected.get((fid, col))) for fid, col in cells]))

    def undo(self) -> bool:
        if not self._undo:
            self.summary_note("Nothing to undo.")
            return False
        label, states = self._undo.pop()
        corr.restore(self.result.run_dir, states)
        self.changed = True
        self._load()
        self.on_changed()
        self.summary_note(f"Undone: {label}.")
        return True

    def summary_note(self, text: str) -> None:
        self.note_label.setText(text)
        self.note_label.setVisible(bool(text))

    def replace_column(self, column: str, value: str) -> int:
        """Give every row of the dataset this value in `column` (a value that holds for the whole paper); undo with
        Ctrl+Z. Returns how many cells changed."""
        cells = [(row.get("full_id", ""), column, row.get(column, "")) for row in self.rows
                 if row.get(column, "") != value]
        if not cells:
            self.summary_note(f"Every row already has {column} = '{value}'.")
            return 0
        self._remember(f"replace {column} on {len(cells)} row(s)", [(f, c) for f, c, _b in cells])
        corr.correct_many(self.result.run_dir, [(f, c, b, value) for f, c, b in cells],
                          note="whole column replaced with one value")
        self.changed = True
        self._load()
        self.on_changed()
        self.summary_note(f"{column}: {len(cells)} value(s) replaced with '{value}' (Ctrl+Z undoes it).")
        return len(cells)

    def change_selected(self) -> None:
        cells = self.selected_cells()
        if not cells:
            return
        dialog = ChangeValuesDialog(cells, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        problems = self.change_cells(cells, dialog.edit.text(), dialog.note.text().strip())
        if problems:
            QMessageBox.warning(self, "Not a valid value",
                                "Nothing was changed:\n" + "\n".join(f"- {p}" for p in problems[:12]))

    def change_cells(self, cells, text: str, note: str = "") -> List[str]:
        """Give every cell `text` (checked against each column first: one bad column changes nothing). Returns the
        problems."""
        stored, problems = {}, []
        for column in sorted({col for _f, col, _b in cells}):
            value, problem = corr.stored_value(column, text, self.registry)
            if problem:
                problems.append(f"{column}: {problem}")
            stored[column] = value
        if problems:
            return problems
        todo = [(f, c, b, stored[c]) for f, c, b in cells if stored[c] != b]
        self._remember(f"change {len(todo)} value(s)", [(f, c) for f, c, _b, _v in todo])
        corr.correct_many(self.result.run_dir, todo, note=note or None)
        self.changed = True
        self._load()
        self.on_changed()
        return []

    def revert_cells(self, cells) -> None:
        self._remember(f"revert {len(cells)} value(s)", [(f, c) for f, c, _b in cells])
        corr.restore(self.result.run_dir, [(f, c, None) for f, c, _b in cells])
        self.changed = True
        self._load()
        self.on_changed()

    def all_flag_keys(self) -> set:
        """Every flag of this window: on values, on several rows, and the minor notes (shown or not)."""
        return ({k for fs in self.cell_flags.values() for _f, k in fs} | {k for _f, k, _c, _cells in self.everywhere}
                | getattr(self, "hidden_minor", set()))

    def mark_all_checked(self, confirm: bool = True) -> int:
        """Tick every flag of this window not checked yet. Returns how many were ticked."""
        left = {k for k in self.all_flag_keys() if k not in self.checked or corr.kept_open(self.checked, k)}
        if not left:
            QMessageBox.information(self, "Mark all flags checked", "Every flag here is checked already.")
            return 0
        if confirm and QMessageBox.question(
                self, "Mark all flags checked",
                f"Mark the {len(left)} flag(s) not checked yet as checked?\n\nThey stay listed (greyed) and in "
                f"the files; untick any of them again at any time.") != QMessageBox.StandardButton.Yes:
            return 0
        self.checked = corr.set_entry(self.checked, left, True)
        self.tick_keys(left)
        return len(left)

    def tick_keys(self, keys) -> None:
        self.checked |= set(keys)
        corr.save_checked(self.result.run_dir, self.checked)
        self.changed = True
        self._load()
        self.on_changed()

    def _flag_ticked(self, item) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data:
            return
        key = data[1]
        if item.checkState() == Qt.CheckState.Checked:
            self.checked.add(key)
        else:
            self.checked.discard(key)
        if item.listWidget() is self.flag_list and self._cell:      # the value's own marks give way
            self.checked -= {corr.value_mark(key, *self._cell, on) for on in (True, False)}
        self.mark_all_btn.setEnabled(bool(self.all_flag_keys() - self.checked))
        corr.save_checked(self.result.run_dir, self.checked)
        self.changed = True
        n_open = sum(k not in self.checked for _f, k, _c, _cells in self.everywhere)
        self.everywhere_toggle.setText(f"{EVERYWHERE_TITLE} ({len(self.everywhere)}, {n_open} not checked yet)")
        current = (self.table.currentRow(), self.table.currentColumn())
        self._fill_table()
        if 0 <= current[0] < self.table.rowCount():
            self.table.blockSignals(True)
            self.table.setCurrentCell(*current)
            self.table.blockSignals(False)
        self.on_changed()

    # ---- correcting ------------------------------------------------------------------------------------------------
    def _edited(self, item) -> None:
        if self.read_only:
            return
        if self._filling:
            return
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data:
            return
        full_id, column, before = data
        if item.text() == before:
            return
        value, problem = corr.stored_value(column, item.text(), self.registry)
        if problem:
            QMessageBox.warning(self, "Not a valid value", f"{column}: {problem}. The value wasn't changed.")
            self._fill_table()
            return
        self._remember(f"change {column} of row {full_id}", [(full_id, column)])
        corr.correct(self.result.run_dir, full_id, column, before, value)
        self.changed = True
        self._load()
        self.show_value(full_id, column)            # stay on the value just corrected
        if self.one_btn.isChecked():
            self._update_step()
            self.table.setFocus()
        self.on_changed()
