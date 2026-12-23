"""
Themes (Settings > Theme): the window's colours and the highlight colours the app paints itself
(flagged values, corrections, archive rows, boxes on table images, problem levels).

- Every theme draws with Qt's Fusion style, so the controls have one shape, size and spacing whichever theme is on
  (Default used the native macOS style, laid out slightly differently from the others).
- `Default` keeps the platform's own colours (light or dark as the system is set, following a change) and the
  highlight colours below (MARKS' defaults). Off macOS the system's selection, link and accent colours (Windows takes
  them from the user's accent colour: bright on a dark window) and its alternate row colour (an accent tint) are
  replaced by macOS's (`macos_like`), so the window looks the same on every system.
- Other themes set a full palette (the native macOS style would ignore most palette colours) and their own highlight
  colours.

The highlight colours are shared QColor objects (`MARKS`) that the windows import (main_window.FLAG...COLOR is
MARKS["flagged_row"]); `apply` changes them IN PLACE, so code reading them at paint / fill time follows the theme --
the open results are refilled after a change (MainWindow._set_theme). Colours in style sheets (`css(name)`) are read
when a window is built: windows opened after the change follow it.

Choosing colours for a theme: text on its background at a contrast of at least 4.5:1 (WCAG AA), highlight cells
drawn with `mark_text` on them -- `contrast()` checks it (tests/test_themes.py).
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Dict

from PySide6.QtGui import QColor, QPalette

THEME_KEY = "theme"                     # QSettings
DEFAULT = "default"

# highlight colours: name -> the app's default (Default theme)
_DEFAULT_MARKS = {
    "flagged_row": (255, 243, 205),      # a row with a flag (soft amber)
    "archive_row": (212, 237, 218),      # the fit the Exoplanet Archive took (soft green)
    "archive_diff": (255, 196, 140),     # a value that differs from the archive's (orange)
    "ref_not_in": (140, 180, 240),       # Reference data comparisons: a value the reference doesn't have (blue)
    "ref_not_found": (180, 160, 220),    #   a reference value the run didn't find (lavender)
    "corrected": (196, 222, 255),        # a value you corrected (light blue)
    "free_group": (206, 236, 214),       # Models window: the free models' heading (green)
    "paid_group": (255, 224, 190),       #   the paid ones' (apricot)
    "unset_group": (226, 226, 230),      #   models without prices (grey)
    "tab_data": (64, 120, 214),          # the results' tabs, by group (a faint tint + a line under each):
    "tab_check": (222, 140, 20),         #   the data, what to check, the paper's figures / tables / equations,
    "tab_paper": (40, 160, 110),         #   and the run
    "tab_run": (140, 100, 200),
    "must_answer": (228, 216, 255),      # a column runs must answer for (data pack Columns tab; soft violet)
    "flag": (255, 150, 70),              # a flagged value (Flagged values window)
    "flag_checked": (230, 230, 230),     # a flagged value whose flags are all checked
    "group_tint": (110, 140, 210, 28),   # every other block of columns
    "mark_text": (0, 0, 0),              # text on all of the above
    "mark_pen": (255, 110, 0),           # a value boxed on a table image: outline
    "mark_fill": (255, 214, 0, 90),      #   and fill
    "error": (190, 40, 40),              # problem levels (data pack check, warnings)
    "ok": (46, 150, 80),                 # all is well (Models window: a server that answers)
    "warning": (176, 110, 0),
    "note": (110, 110, 110),
    "muted": (128, 128, 128),            # secondary text drawn by the app
    # the guided tours (gui/tour.py; the highlights and the explanation card both took the window's
    # colours, so they were hard to tell apart): the spotlight around what a step is about -- amber, never the
    # window's own highlight colour -- and the card, one look on every theme (it isn't part of the window)
    "tour_spot": (255, 179, 48),         # the ring around a highlighted control (a faint glow outside it)
    "tour_accent": (58, 92, 204),        # the card's border, its 'Guide' line and its Next button
    "tour_card": (250, 249, 246),        # the card's background
    "tour_text": (30, 32, 36),           # its text
    "tour_muted": (96, 100, 108),        # its secondary text
}
MARKS: Dict[str, QColor] = {name: QColor(*rgb) for name, rgb in _DEFAULT_MARKS.items()}


@dataclass
class Theme:
    id: str
    label: str
    description: str = ""
    palette: Dict[str, str] = field(default_factory=dict)     # QPalette role name -> colour; {} = the platform's
    marks: Dict[str, str] = field(default_factory=dict)       # MARKS name -> colour (missing: the default)


# Art Deco: from a sample palette (charcoal grey 30373E, deep burgundy 7A2038, burnished gold C49B4C, dark teal
# 0A4F54, antique beige E2D2B4) -- a dark theme. Adjusted for readability: the charcoal darkened for text fields and
# lifted for buttons; beige as the text colour (11:1 on the fields); gold and teal brightened where they carry text or
# selection; burgundy (too dark for text on charcoal) only as a fill under light text and, lightened, for errors.
ART_DECO = Theme(
    "art_deco", "Art Deco",
    "Charcoal, burgundy, gold, teal and beige -- a dark theme.",
    palette={
        "Window": "#30373E", "WindowText": "#E8DCC2",
        "Base": "#252B31", "AlternateBase": "#2C3339", "Text": "#E2D2B4",
        "Button": "#3B434B", "ButtonText": "#EADFC8",
        "Highlight": "#167A80", "HighlightedText": "#FBF4E6",
        "ToolTipBase": "#E2D2B4", "ToolTipText": "#252B31",
        "Link": "#D9B565", "LinkVisited": "#C49B4C",
        "PlaceholderText": "#A99F8B", "BrightText": "#FFFFFF",
        "Light": "#4A535C", "Midlight": "#414951", "Mid": "#2A3036", "Dark": "#1E2328", "Shadow": "#14181B",
        "Accent": "#C49B4C",
    },
    marks={
        "flagged_row": "#E9D5A6",    # light gold
        "archive_row": "#A9D3CB",    # light teal
        "archive_diff": "#E3A27A",   # copper
        "corrected": "#9CC6E0",      # light blue (corrections stay blue in every theme)
        "flag": "#D9AE57",           # burnished gold, brightened
        "flag_checked": "#A8A396",   # greyed beige
        "group_tint": "#22C49B4C",   # gold, faint (#AARRGGBB)
        "mark_text": "#1E2328",
        "mark_pen": "#9E2A47",       # burgundy on the white table images
        "mark_fill": "#5AC49B4C",
        "error": "#EC97A3",          # burgundy lightened to read on charcoal (5.5:1)
        "warning": "#D9B565",
        "note": "#A99F8B",
        "muted": "#A99F8B",
    })

# Orchid: from a palette (coolors.co: pale lavender E8D7F1, mauve D3BCCC, orchid A167A5, deep purple 4A306D,
# dark navy 0E273C) -- a light theme. Lavender window, near-white fields, navy text (14:1); mauve buttons; deep purple
# for selection and links; orchid tints for flags. Flags stay obvious against lavender (a stronger orchid), corrections
# stay blue, and problem colours are darkened to read on lavender.
ORCHID = Theme(
    "orchid", "Orchid",
    "Lavender, mauve, orchid, deep purple and navy -- a light theme.",
    palette={
        "Window": "#E8D7F1", "WindowText": "#0E273C",
        "Base": "#F7F0FA", "AlternateBase": "#EFE3F4", "Text": "#0E273C",
        "Button": "#D3BCCC", "ButtonText": "#0E273C",
        "Highlight": "#4A306D", "HighlightedText": "#F7F0FA",
        "ToolTipBase": "#0E273C", "ToolTipText": "#E8D7F1",
        "Link": "#4A306D", "LinkVisited": "#7A3F80",
        "PlaceholderText": "#65546E", "BrightText": "#FFFFFF",
        "Light": "#FBF7FD", "Midlight": "#F1E6F5", "Mid": "#BFA6BA", "Dark": "#8E7491", "Shadow": "#4A306D",
        "Accent": "#A167A5",
    },
    marks={
        "flagged_row": "#E6BEDD",    # orchid tint: stands out from the lavender
        "archive_row": "#CDE3D8",    # pale green-grey
        "archive_diff": "#E9B48C",   # apricot
        "corrected": "#B9D3EE",      # light blue (corrections stay blue in every theme)
        "flag": "#C58ACA",           # orchid, lifted
        "flag_checked": "#D3BCCC",   # mauve
        "group_tint": "#1E4A306D",   # deep purple, faint (#AARRGGBB)
        "mark_text": "#0E273C",
        "mark_pen": "#8E3F96",       # orchid, darkened, on the white table images
        "mark_fill": "#50A167A5",
        "error": "#A12A4A",
        "warning": "#7A4E00",
        "note": "#5E4E66",
        "muted": "#65546E",
    })

# Enchanted Night: from a palette (coolors.co: pink lilac FAA6FF, purple 7353BA, deep indigo 2F195F, near
# black 0F1020, pale pink EFC3F5) -- a dark theme. Near-black fields under an indigo-black window, pale pink text, indigo
# buttons, purple selection, lilac links and flags.
ENCHANTED_NIGHT = Theme(
    "enchanted_night", "Enchanted Night",
    "Near black, indigo, purple, lilac and pale pink -- a dark theme.",
    palette={
        "Window": "#17142D", "WindowText": "#F3D6F7",
        "Base": "#0F1020", "AlternateBase": "#191731", "Text": "#EFC3F5",
        "Button": "#2F195F", "ButtonText": "#F3D6F7",
        "Highlight": "#7353BA", "HighlightedText": "#FFFFFF",
        "ToolTipBase": "#EFC3F5", "ToolTipText": "#0F1020",
        "Link": "#FAA6FF", "LinkVisited": "#D9A6F2",
        "PlaceholderText": "#A894C2", "BrightText": "#FFFFFF",
        "Light": "#45307F", "Midlight": "#3A2670", "Mid": "#221642", "Dark": "#0A0B17", "Shadow": "#050510",
        "Accent": "#FAA6FF",
    },
    marks={
        "flagged_row": "#E4BCF0",    # pale lilac
        "archive_row": "#B9D9CB",    # pale green
        "archive_diff": "#F2B38A",   # apricot
        "corrected": "#A9C8F0",      # light blue (corrections stay blue in every theme)
        "flag": "#FAA6FF",           # pink lilac
        "flag_checked": "#B9AFC4",   # greyed lilac
        "group_tint": "#22FAA6FF",   # lilac, faint (#AARRGGBB)
        "mark_text": "#0F1020",
        "mark_pen": "#7353BA",       # purple on the white table images
        "mark_fill": "#5AFAA6FF",
        "error": "#FF93A8",
        "warning": "#F2C46D",
        "note": "#A894C2",
        "muted": "#A894C2",
    })

# Forest Whispers: from a palette (coolors.co: sage B5CA8D, leaf green 8BB174, grey teal 426B69, navy 222E50,
# dark teal 2A4849) -- a muted dark theme. Dark teal window, deeper teal fields, pale sage text, grey-teal buttons,
# navy selection, sage links and flags.
FOREST_WHISPERS = Theme(
    "forest_whispers", "Forest Whispers",
    "Dark teal, grey teal, navy, leaf green and sage -- a muted dark theme.",
    palette={
        "Window": "#2A4849", "WindowText": "#E6EED8",
        "Base": "#203738", "AlternateBase": "#264042", "Text": "#E4EDD5",
        "Button": "#426B69", "ButtonText": "#F1F5E8",
        "Highlight": "#222E50", "HighlightedText": "#E6EED8",
        "ToolTipBase": "#B5CA8D", "ToolTipText": "#222E50",
        "Link": "#C2D69C", "LinkVisited": "#A9C78F",
        "PlaceholderText": "#A9BDA0", "BrightText": "#FFFFFF",
        "Light": "#527F7C", "Midlight": "#4A7572", "Mid": "#1D3132", "Dark": "#162627", "Shadow": "#0D1718",
        "Accent": "#8BB174",
    },
    marks={
        "flagged_row": "#D9E5BC",    # pale sage
        "archive_row": "#BFD9D0",    # pale teal
        "archive_diff": "#E8B98C",   # apricot
        "corrected": "#B3CBEB",      # light blue (corrections stay blue in every theme)
        "flag": "#B5CA8D",           # sage
        "flag_checked": "#A6B3AA",   # greyed sage
        "group_tint": "#228BB174",   # leaf green, faint (#AARRGGBB)
        "mark_text": "#14201F",
        "mark_pen": "#3D7A2C",       # leaf green, darkened, on the white table images
        "mark_fill": "#5A8BB174",
        "error": "#F4A6A6",
        "warning": "#E9CC80",
        "note": "#B4C6AB",
        "muted": "#B4C6AB",
    })

# Vintage: from a palette (coolors.co: champagne F1DAC4, lilac grey A69CAC, dusk indigo 474973, navy 161B33,
# near black 0D0C1D) -- a dark theme. Navy window, near-black fields, champagne text, indigo buttons and selection,
# lilac-grey secondary text, champagne flags.
VINTAGE = Theme(
    "vintage", "Vintage",
    "Navy, near black, dusk indigo, lilac grey and champagne -- a dark theme.",
    palette={
        "Window": "#161B33", "WindowText": "#F1DAC4",
        "Base": "#0D0C1D", "AlternateBase": "#15152B", "Text": "#F1DAC4",
        "Button": "#474973", "ButtonText": "#F7E9DA",
        "Highlight": "#5D6096", "HighlightedText": "#FFFFFF",
        "ToolTipBase": "#F1DAC4", "ToolTipText": "#161B33",
        "Link": "#D9CDE2", "LinkVisited": "#BDB2C6",
        "PlaceholderText": "#A69CAC", "BrightText": "#FFFFFF",
        "Light": "#5A5C88", "Midlight": "#4F517D", "Mid": "#1E2340", "Dark": "#0A0A17", "Shadow": "#050510",
        "Accent": "#A69CAC",
    },
    marks={
        "flagged_row": "#EBCFB2",    # champagne, deepened
        "archive_row": "#C5D6C8",    # pale green
        "archive_diff": "#E8AE8A",   # apricot
        "corrected": "#AFC6EA",      # light blue (corrections stay blue in every theme)
        "flag": "#E3B98F",           # champagne-amber
        "flag_checked": "#B4ABB9",   # lilac grey
        "group_tint": "#22F1DAC4",   # champagne, faint (#AARRGGBB)
        "mark_text": "#0D0C1D",
        "mark_pen": "#474973",       # dusk indigo on the white table images
        "mark_fill": "#5AE3B98F",
        "error": "#F4A0A8",
        "warning": "#E9C27E",
        "note": "#A69CAC",
        "muted": "#A69CAC",
    })

# Woodland Fungi: from a palette (coolors.co: rose pink EDAFB8, pale peach F7E1D7, stone DEDBD2, sage B0C4B1,
# slate 4A5759) -- a light theme. Stone window, near-white peach fields (every other row pale stone: peach read as a
# flagged row), slate text (darkened for reading), sage
# buttons, slate selection, rose flags; links a rose darkened to read on stone.
WOODLAND_FUNGI = Theme(
    "woodland_fungi", "Woodland Fungi",
    "Stone, pale peach, rose pink, sage and slate -- a light theme.",
    palette={
        "Window": "#DEDBD2", "WindowText": "#2F3A3C",
        "Base": "#FCF6F2", "AlternateBase": "#F2EEE6", "Text": "#2F3A3C",
        "Button": "#B0C4B1", "ButtonText": "#253032",
        "Highlight": "#4A5759", "HighlightedText": "#F7E1D7",
        "ToolTipBase": "#4A5759", "ToolTipText": "#F7E1D7",
        "Link": "#8E3445", "LinkVisited": "#6F4656",
        "PlaceholderText": "#5F6A6B", "BrightText": "#FFFFFF",
        "Light": "#F4F2EC", "Midlight": "#E9E6DE", "Mid": "#B3AFA4", "Dark": "#848C8B", "Shadow": "#4A5759",
        "Accent": "#EDAFB8",
    },
    marks={
        "flagged_row": "#F2C4CB",    # rose tint: stands out from the stone
        "archive_row": "#C8D8C9",    # sage, light
        "archive_diff": "#EDB892",   # apricot
        "corrected": "#BCD3EC",      # light blue (corrections stay blue in every theme)
        "flag": "#E592A0",           # rose, stronger
        "flag_checked": "#CFCBC1",   # stone, deeper
        "group_tint": "#1E4A5759",   # slate, faint (#AARRGGBB)
        "mark_text": "#253032",
        "mark_pen": "#B03A52",       # rose, darkened, on the white table images
        "mark_fill": "#50EDAFB8",
        "error": "#9A2E3D",
        "warning": "#6E4A00",
        "note": "#4F5B5D",
        "muted": "#56625F",
    })

# Autumn Leaves: from a palette (coolors.co: maroon 5E0B15, brick red 90323D, parchment D9CAB3, amber BC8034,
# taupe 8C7A6B) -- a dark theme. A dark brown from the taupe for the window and fields (maroon is too red to read on
# for long), parchment text, buttons and headings a browner maroon (the palette's maroon was too red over a whole
# window), brick-red selection, amber links and flags.
AUTUMN_LEAVES = Theme(
    "autumn_leaves", "Autumn Leaves",
    "Dark brown, brown maroon, brick red, amber, taupe and parchment -- a dark theme.",
    palette={
        "Window": "#2E2220", "WindowText": "#E6DACA",
        "Base": "#241A18", "AlternateBase": "#2B201E", "Text": "#E3D6C2",
        "Button": "#58302B", "ButtonText": "#F2E8DA",
        "Highlight": "#90323D", "HighlightedText": "#FFF6EA",
        "ToolTipBase": "#D9CAB3", "ToolTipText": "#241A18",
        "Link": "#DDA055", "LinkVisited": "#C98A3D",
        "PlaceholderText": "#AC9B8D", "BrightText": "#FFFFFF",
        "Light": "#6A403A", "Midlight": "#5F3832", "Mid": "#231917", "Dark": "#1A1210", "Shadow": "#0F0A09",
        "Accent": "#BC8034",
    },
    marks={
        "flagged_row": "#E7C99A",    # amber, light
        "archive_row": "#C2D1B8",    # pale green
        "archive_diff": "#E0A27E",   # copper
        "corrected": "#A9C4E6",      # light blue (corrections stay blue in every theme)
        "flag": "#D9984A",           # amber, lifted
        "flag_checked": "#B3A699",   # greyed taupe
        "group_tint": "#22BC8034",   # amber, faint (#AARRGGBB)
        "mark_text": "#241A18",
        "mark_pen": "#90323D",       # brick red on the white table images
        "mark_fill": "#5ABC8034",
        "error": "#F29A9F",
        "warning": "#E3B66A",
        "note": "#AC9B8D",
        "muted": "#AC9B8D",
    })

THEMES: Dict[str, Theme] = {t.id: t for t in (Theme(DEFAULT, "Default", "The app's usual look (follows macOS light "
                                                                         "or dark)."), ART_DECO, ORCHID,
                                                ENCHANTED_NIGHT, FOREST_WHISPERS, VINTAGE, WOODLAND_FUNGI,
                                                AUTUMN_LEAVES)}

_current = DEFAULT


def current() -> str:
    return _current


def css(name: str) -> str:
    """A highlight colour for a style sheet ('#rrggbb')."""
    return MARKS[name].name()


def _color(text: str) -> QColor:
    return QColor(text)


def build_palette(theme: Theme) -> QPalette:
    pal = QPalette()
    for role_name, value in theme.palette.items():
        role = getattr(QPalette.ColorRole, role_name, None)
        if role is None:
            continue
        color = _color(value)
        pal.setColor(QPalette.ColorGroup.All, role, color)
        if role_name in ("WindowText", "Text", "ButtonText"):        # disabled text: dimmed
            dim = QColor(color)
            dim.setAlphaF(0.45)
            pal.setColor(QPalette.ColorGroup.Disabled, role, dim)
    return pal


# macOS's Default colours for what other systems take from their accent colour (dark window / light window)
MACOS_ROLES = {
    True: {"Highlight": "#314f78", "HighlightedText": "#ffffff", "Link": "#3586ff", "Accent": "#0a60ff"},
    False: {"Highlight": "#b3d7ff", "HighlightedText": "#000000", "Link": "#0068da", "Accent": "#007aff"},
}
ALTERNATE_SHARE = 0.05          # every other row: the base colour this much toward the text colour (macOS: 5 % white)
PLACEHOLDER_SHARE = 0.55        # secondary text: the window colour this much toward the text colour


def macos_like(pal: QPalette) -> QPalette:
    """The system palette `pal` with macOS's selection, link and accent colours, its every-other-row colour and its
    dimmed secondary text."""
    out = QPalette(pal)
    window = pal.color(QPalette.ColorRole.Window)
    dark = window.lightness() < 128
    for role_name, value in MACOS_ROLES[dark].items():
        role = getattr(QPalette.ColorRole, role_name, None)
        if role is not None:
            out.setColor(QPalette.ColorGroup.All, role, QColor(value))
    base, text = pal.color(QPalette.ColorRole.Base), pal.color(QPalette.ColorRole.Text)
    mix = lambda a, b: round(a + (b - a) * ALTERNATE_SHARE)
    out.setColor(QPalette.ColorGroup.All, QPalette.ColorRole.AlternateBase,
                 QColor(mix(base.red(), text.red()), mix(base.green(), text.green()), mix(base.blue(), text.blue())))
    # secondary text (hints, muted labels): between the window and the text colour, as macOS dims it (Windows gives
    # the text colour itself, so muted labels didn't stand back)
    wtext = pal.color(QPalette.ColorRole.WindowText)
    half = lambda a, b: round(a + (b - a) * PLACEHOLDER_SHARE)
    out.setColor(QPalette.ColorGroup.All, QPalette.ColorRole.PlaceholderText,
                 QColor(half(window.red(), wtext.red()), half(window.green(), wtext.green()),
                        half(window.blue(), wtext.blue())))
    return out


_scheme_hooked = False


def _follow_scheme(app) -> None:
    """Off macOS the Default palette is set explicitly, so a change of the system's light / dark is applied again."""
    global _scheme_hooked
    if _scheme_hooked:
        return
    hints = app.styleHints()
    signal = getattr(hints, "colorSchemeChanged", None)
    if signal is not None:
        signal.connect(lambda *_a: apply(app, DEFAULT) if _current == DEFAULT else None)
        _scheme_hooked = True


def apply(app, theme_id: str) -> str:
    """Use a theme (unknown ids: Default). Returns the id used."""
    global _current
    theme = THEMES.get(theme_id) or THEMES[DEFAULT]
    for name, rgb in _DEFAULT_MARKS.items():                         # in place: the windows hold these objects
        MARKS[name].setRgb(*rgb[:3], rgb[3] if len(rgb) > 3 else 255)
    for name, value in theme.marks.items():
        MARKS[name].setRgba(_color(value).rgba())
    if app.style().name().lower() != "fusion":
        app.setStyle("Fusion")                                        # every theme: the same controls
    if theme.palette:
        app.setPalette(build_palette(theme))
    else:
        app.setPalette(QPalette())                    # the platform's own colours, following light / dark
        if sys.platform != "darwin":
            app.setPalette(macos_like(app.palette()))
            _follow_scheme(app)
    _current = theme.id
    _restyle(app)
    return theme.id


def _restyle(app) -> None:
    """Open windows again in the new colours: style sheets and rich text resolve palette colours ('palette(link)',
    links) when they are set, so they are set again."""
    from PySide6.QtWidgets import QLabel
    for widget in app.allWidgets():
        sheet = widget.styleSheet()
        if sheet:
            widget.setStyleSheet("")
            widget.setStyleSheet(sheet)
        if isinstance(widget, QLabel) and "<" in widget.text():
            text = widget.text()
            widget.setText("")                     # (setText ignores an unchanged text)
            widget.setText(text)


def contrast(a: QColor, b: QColor) -> float:
    """WCAG contrast ratio of two opaque colours."""
    def lum(c: QColor) -> float:
        def ch(v: float) -> float:
            return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
        return 0.2126 * ch(c.redF()) + 0.7152 * ch(c.greenF()) + 0.0722 * ch(c.blueF())
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)
