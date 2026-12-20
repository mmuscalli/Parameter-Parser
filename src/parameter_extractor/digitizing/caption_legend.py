"""A legend written in a figure's caption: "♦=glycine; ○=DKP; ●=gly2", "glycine (filled circles)".

Read from the PDF's characters when the figure is found (`from_chars`: symbols are often set in another font, raised or
lowered off the text's line, so each is tied to the character right after it), else from the caption's text
(`from_text`, for figures found before captions were read this way; the symbols' order there can be off). Each entry
is a marker description (`auto_detect.describe` reads it) and a series name.
"""
from __future__ import annotations

import re
from typing import List, Optional, Sequence, Tuple

# marker symbols a caption writes as characters -> what they describe
SYMBOLS = {"○": "open circle", "◯": "open circle", "⚪": "open circle", "●": "filled circle", "⬤": "filled circle",
           "⚫": "filled circle", "□": "open square", "▫": "open square", "◻": "open square", "⬜": "open square",
           "■": "filled square", "▪": "filled square", "◼": "filled square", "⬛": "filled square",
           "△": "open triangle", "▵": "open triangle", "▲": "filled triangle", "▴": "filled triangle",
           "▽": "open down triangle", "▿": "open down triangle", "▼": "filled down triangle",
           "▾": "filled down triangle", "◇": "open diamond", "◊": "open diamond", "◆": "filled diamond",
           "♦": "filled diamond", "☆": "open star", "★": "filled star"}
_STOP = set(";,.|")
_LEADING = "=:–—-~ "
SHAPE_WORDS = r"circles?|squares?|triangles?|diamonds?|stars?|crosses|pluses|dots?"
_DESC = (r"(?:(?:open|filled|solid|closed|hollow|empty|half-filled)\s+)?(?:(?:red|blue|green|black|grey|gray|"
         r"orange|purple|violet|brown|pink|cyan|magenta|yellow|white)\s+)?(?:" + SHAPE_WORDS + r")")

Entry = Tuple[float, float, float, float, str, str]       # x0, top, x1, bottom, description, name


def _name_after(chars: Sequence[dict], first: dict, wrap: bool = True) -> Tuple[str, List[dict]]:
    """The name written from `first` on along its line: subscripts kept, up to a separator, the next symbol or a wide
    gap; on the next line's start when the line ends before it ('♦=' at a line's end, 'glycine' below)."""
    size = first.get("size") or (first["bottom"] - first["top"])
    text, used = _read_on(chars, first, size)
    if not text and wrap:
        below = [c for c in chars if first["bottom"] - 1 <= c["top"] <= first["bottom"] + 0.8 * size
                 and c["text"].strip()]
        if below:
            start = min(below, key=lambda c: c["x0"])
            text, more = _name_after(chars, start, wrap=False)
            used = used + more
    return text, used


def _read_on(chars: Sequence[dict], first: dict, size: float) -> Tuple[str, List[dict]]:
    line = [c for c in chars if c["x0"] >= first["x0"] - 0.5
            and (abs(c["bottom"] - first["bottom"]) <= 0.25 * size
                 or (c["top"] >= first["top"] - 0.5 and c["bottom"] <= first["bottom"] + 0.5 * size
                     and (c.get("size") or 99) < 0.85 * size))]          # raised or lowered: sub- and superscripts
    line.sort(key=lambda c: c["x0"])
    text, used, prev = "", [], None
    for c in line:
        t = c["text"]
        if prev is not None and c["x0"] - prev["x1"] > 1.5 * size:
            break
        if t in SYMBOLS or (t in _STOP and text.strip()) or t in "()[]":
            break
        if prev is not None and c["x0"] - prev["x1"] > 0.2 * size and text:
            text += " "
        if not text.strip() and t in _LEADING:
            prev = c
            continue
        text += t
        used.append(c)
        prev = c
        if len(text) > 40:
            break
    return text.strip(" :=;,."), used


def _name_before(chars: Sequence[dict], opening: dict) -> Tuple[str, List[dict]]:
    """'glycine (♦)': the words before the bracket, back to a separator (at most four words)."""
    size = opening.get("size") or (opening["bottom"] - opening["top"])
    line = sorted((c for c in chars if c["x1"] <= opening["x0"] + 0.5 and abs(c["bottom"] - opening["bottom"])
                   <= 0.25 * size), key=lambda c: -c["x0"])
    text, used, prev = "", [], opening
    for c in line:
        if c["text"] in _STOP or c["text"] in SYMBOLS or prev["x0"] - c["x1"] > 1.5 * size:
            break
        if prev is not opening and prev["x0"] - c["x1"] > 0.2 * size:
            text = " " + text
        text = c["text"] + text
        used.append(c)
        prev = c
    words = text.split()[-4:]
    return " ".join(words).strip(), used


def from_chars(chars: Sequence[dict]) -> List[Entry]:
    """Entries from a caption's characters (pdfplumber chars: text, x0, x1, top, bottom, size), in PDF points."""
    out: List[Entry] = []
    for s in chars:
        if s["text"] not in SYMBOLS:
            continue
        h = s["bottom"] - s["top"]
        mid = (s["top"] + s["bottom"]) / 2
        near = lambda c: abs((c["top"] + c["bottom"]) / 2 - mid) <= 0.6 * h + 4 and c is not s and c["text"].strip()
        # the closest character beside it: by the gap, and by how far off its height (the next line's letters can sit
        # as close across as the symbol's own line's)
        after = [c for c in chars if near(c) and s["x1"] - 1.5 <= c["x0"] <= s["x1"] + 4.0]
        score = lambda c, gap: abs(gap) + 1.5 * abs((c["top"] + c["bottom"]) / 2 - mid)
        nxt = min(after, key=lambda c: score(c, c["x0"] - s["x1"])) if after else None
        before = [c for c in chars if near(c) and s["x0"] - 3.0 <= c["x1"] <= s["x0"] + 1.5]
        prv = min(before, key=lambda c: score(c, s["x0"] - c["x1"])) if before else None
        if nxt is not None and nxt["text"] == ")" and prv is not None and prv["text"] == "(":
            name, used = _name_before(chars, prv)
        elif nxt is not None:
            name, used = _name_after(chars, nxt)
        else:
            continue
        if not re.search(r"[A-Za-z0-9]", name) or name.lower() in ("and", "or", "the", "for", "are", "is"):
            continue
        box = [s] + used
        out.append((min(c["x0"] for c in box), min(c["top"] for c in box), max(c["x1"] for c in box),
                    max(c["bottom"] for c in box), SYMBOLS[s["text"]], name))
    return out


def from_text(caption: str) -> List[Tuple[str, str]]:
    """(description, name) pairs from a caption's text: symbols ('○=DKP', 'glycine (●)') and words ('open circles:
    DKP', 'glycine (filled circles)')."""
    text = re.sub(r"\s+", " ", caption or "")
    out: List[Tuple[str, str]] = []
    sym = "[" + "".join(SYMBOLS) + "]"
    name = r"([A-Za-z0-9][\w\-+/ ]{0,30}?)"
    for m in re.finditer(rf"({sym})\s*[=:–—-]\s*{name}\s*(?=[;,.)]|$|{sym})", text):
        out.append((SYMBOLS[m.group(1)], m.group(2).strip()))
    for m in re.finditer(rf"{name}\s*\(\s*({sym})\s*\)", text):
        out.append((SYMBOLS[m.group(2)], m.group(1).split(",")[-1].strip()))
    for m in re.finditer(rf"\b({_DESC})\s*(?:=|:|–|—|represent\w*|show\w*|denote\w*|indicate\w*|are)\s+"
                         rf"{name}\s*(?=[;,.)]|$)", text, re.I):
        out.append((m.group(1).lower(), m.group(2).strip()))
    for m in re.finditer(rf"([A-Za-z0-9][\w\-+/]{{0,30}})\s*\(\s*({_DESC})\s*\)", text, re.I):
        out.append((m.group(2).lower(), m.group(1).strip()))
    seen, kept = set(), []
    for d, n in out:
        n = re.sub(r"^(?:and|or|the)\s+", "", n, flags=re.I).strip()
        if n and (d, n) not in seen and n.lower() not in ("and", "or", "the"):
            seen.add((d, n))
            kept.append((d, n))
    return kept


def entries_for(fig) -> List[Tuple[Optional[Tuple[float, float, float, float]], str, str]]:
    """A figure's caption legend: (box in page pixels or None, description, name) -- from the characters read when it
    was found, else from its caption's text."""
    if getattr(fig, "legend", None):
        return [((x0, t, x1, b), d, n) for x0, t, x1, b, d, n in fig.legend]
    return [(None, d, n) for d, n in from_text(fig.caption)]


def shared_symbols(entries) -> dict:
    """{index: [other names]} for entries whose description another entry has too (a caption that gives two series
    the same symbol: their markers can't be told apart by it)."""
    out: dict = {}
    for i, (_b, d, _n) in enumerate(entries):
        others = [n for j, (_b2, d2, n) in enumerate(entries) if j != i and d2 == d]
        if others:
            out[i] = others
    return out
