"""Figures in the style of Mickey's poster (2026-12-01): its RUMMAGED column is 13.13 in wide (12.3 in inside), body
text Arial 29.3 pt. Text here is 22-30 pt AT PRINT SIZE, so place each figure at its own size (W wide); backgrounds
are transparent. PNG (300 dpi), SVG (PowerPoint: Graphics Format > Convert to Shape; text stays text) and PDF.

    <a python with matplotlib> eval/poster_2026-11/make_poster_set.py

The poster's own colour code for kinds of value is kept: blue metadata, green methods, red concentrations. Sources of
every number: README.md.
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import FancyBboxPatch, Polygon, Rectangle

OUT = Path(__file__).parent / "poster_set"
OUT.mkdir(exist_ok=True)
for f in ("Arial", "Arial Bold", "Arial Italic"):
    font_manager.fontManager.addfont(f"/System/Library/Fonts/Supplemental/{f}.ttf")
plt.rcParams.update({"font.family": "Arial", "pdf.fonttype": 42, "svg.fonttype": "none"})

W = 12.3
INK, SLATE, EDGE = "#000000", "#4e5664", "#3a3838"                 # sampled from the poster
ARROW, ARROW_EDGE, BAR = "#4f71be", "#2f528f", "#51b1d4"
BLUE, GREEN, RED, TAN = "#4fadea", "#4fad5b", "#ea3323", "#f7e4d8"
GRID, MUTED = "#b9b4b4", "#404040"


def canvas(h):
    fig = plt.figure(figsize=(W, h))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set(xlim=(0, W), ylim=(0, h))
    ax.axis("off")
    return fig, ax


def save(fig, name):
    for ext in ("png", "svg", "pdf"):
        fig.savefig(OUT / f"{name}.{ext}", dpi=300, transparent=True)
    plt.close(fig)


def rbox(ax, x, y, w, h, fill="white", edge=EDGE, lw=2.0, r=.12, z=2, ls="-"):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}", facecolor=fill,
                                edgecolor=edge, linewidth=lw, zorder=z, linestyle=ls))


def text(ax, x, y, s, size=24, weight="normal", color=INK, ha="left", va="center", z=5, **kw):
    return ax.text(x, y, s, fontsize=size, fontweight=weight, color=color, ha=ha, va=va, zorder=z, **kw)


def block_arrow(ax, x1, y1, x2, y2, body=.2, head=.42, length=.36, z=3):
    """The poster's thick arrow, horizontal or vertical."""
    horizontal = y1 == y2
    d = 1 if (x2 > x1 if horizontal else y2 > y1) else -1
    a, b, c = (x1, x2, y1) if horizontal else (y1, y2, x1)
    n = b - d * length
    pts = [(a, c + body / 2), (n, c + body / 2), (n, c + head / 2), (b, c), (n, c - head / 2), (n, c - body / 2),
           (a, c - body / 2)]
    ax.add_patch(Polygon(pts if horizontal else [(q, p) for p, q in pts], closed=True, facecolor=ARROW,
                         edgecolor=ARROW_EDGE, linewidth=1.5, zorder=z))


def document(ax, x, y, w, h, label, size=24):
    """The poster's 'Published Research' page with its folded corner."""
    f = w * .3
    ax.add_patch(Polygon([(x, y), (x + w, y), (x + w, y + h - f), (x + w - f, y + h), (x, y + h)], closed=True,
                         facecolor="white", edgecolor=ARROW, linewidth=3.5, zorder=3, joinstyle="round"))
    ax.add_patch(Polygon([(x + w - f, y + h), (x + w - f, y + h - f), (x + w, y + h - f)], closed=True,
                         facecolor="#dce6f5", edgecolor=ARROW, linewidth=3, zorder=4, joinstyle="round"))
    text(ax, x + w / 2, y + h * .42, label, size, "bold", ha="center", linespacing=1.15)


def underlined(ax, x, y, s, size=26, ha="left"):
    t = text(ax, x, y, s, size, "bold", ha=ha)
    ax.figure.canvas.draw()
    b = t.get_window_extent().transformed(ax.transData.inverted())
    ax.plot([b.x0, b.x1], [b.y0 - .04] * 2, color=INK, lw=2, zorder=5)


# ---- A. the data pack map ---------------------------------------------------------------------------------------
def data_pack_map():
    """gui/structure_canvas.structure_of(prebiotic pack), simplified: each step's main kind of value only; the local
    calculations, the optional 'run' level, kinds without columns and two of its modules (flow reactor, oligomer
    linkage) are left out."""
    H = 9.75
    fig, ax = canvas(H)
    sx, sw, sh, pitch = 2.5, 4.35, .6, .72                 # steps
    rx, rw = 8.45, 3.75                                     # levels
    cx, cw, ch = rx + .28, rw - .56, .6                     # kinds of value
    underlined(ax, sx + sw / 2, H - .35, "Extraction steps", 28, "center")
    underlined(ax, rx + rw / 2, H - .35, "Dataset levels", 28, "center")

    groups = [("In every data pack", "#dfe2e8", [("Paper details", BLUE), ("Plan the rows", SLATE)]),
              ("This pack's own", TAN, [("Experimental conditions", GREEN)]),
              ("Shared modules (examples)", "#ffffff", [("Wet-dry cycling", GREEN), ("Mineral surfaces", GREEN),
                                                        ("Analysis methods", GREEN), ("Kinetics", RED),
                                                        ("Compounds & amounts", RED)])]
    y, at = H - .85, {}
    for title, fill, steps in groups:
        h = .62 + pitch * len(steps)
        rbox(ax, sx - .2, y - h, sw + .4, h, fill, SLATE, 1.8, .16, 1)
        text(ax, sx + sw / 2, y - .33, title, 24, "bold", ha="center")
        yy = y - .62
        for name, color in steps:
            rbox(ax, sx, yy - sh, sw, sh, "white", color, 2.6, .1)
            ax.add_patch(Rectangle((sx, yy - sh + .06), .2, sh - .12, facecolor=color, edgecolor="none", zorder=4))
            text(ax, sx + .38, yy - sh / 2, name, 25)
            at[name] = yy - sh / 2
            yy -= pitch
        y -= h + .24
    bottom = y + .24

    # levels: the paper holds sets, a set holds samples
    top = H - .85
    rbox(ax, rx, bottom, rw, top - bottom, "#ffffff", SLATE, 2.2, .16, 1)
    text(ax, rx + rw / 2, top - .36, "Paper", 26, "bold", ha="center")
    kinds = {"Title, authors, DOI": (top - .96, BLUE)}
    s_top = top - 1.45
    rbox(ax, rx + .13, bottom + .13, rw - .26, s_top - bottom - .13, "#eef1f8", SLATE, 2.0, .16, 1.2)
    text(ax, rx + rw / 2, s_top - .36, "Experiment set", 26, "bold", ha="center")
    for i, (k, c) in enumerate((("Reaction conditions", GREEN), ("Mineral surfaces", GREEN),
                                ("Analysis methods", GREEN), ("Kinetics", RED), ("Starting compounds", RED))):
        kinds[k + " "] = (s_top - 1.06 - .745 * i, c)
    m_top = bottom + 1.72
    rbox(ax, rx + .26, bottom + .26, rw - .52, m_top - bottom - .26, "#dce2f4", SLATE, 2.0, .14, 1.4)
    text(ax, rx + rw / 2, m_top - .34, "Sample (one row)", 25, "bold", ha="center")
    kinds["Products & yields"] = (bottom + .78, RED)
    for k, (ky, c) in kinds.items():
        inset = .12 if k.startswith("Products") else 0
        rbox(ax, cx + inset, ky - ch / 2, cw - 2 * inset, ch, "white", c, 3.4, .29)
        text(ax, rx + rw / 2, ky, k.strip(), 23, ha="center")

    def link(step, kind):
        ky, c = kinds[kind]
        x0, x1 = sx + sw + .02, cx + (.12 if kind.startswith("Products") else 0)
        mid = (x0 + x1) / 2
        path = matplotlib.path.Path([(x0, at[step]), (mid, at[step]), (mid, ky), (x1, ky)], [1, 4, 4, 4])
        ax.add_patch(matplotlib.patches.PathPatch(path, facecolor="none", edgecolor=c, linewidth=3.2, zorder=2.5))
        ax.plot([x1], [ky], "o", ms=9, color=c, mec="white", mew=1.2, zorder=6)
    link("Paper details", "Title, authors, DOI")
    for s, k in (("Experimental conditions", "Reaction conditions "), ("Wet-dry cycling", "Reaction conditions "),
                 ("Mineral surfaces", "Mineral surfaces "),
                 ("Analysis methods", "Analysis methods "), ("Kinetics", "Kinetics "),
                 ("Compounds & amounts", "Starting compounds "), ("Compounds & amounts", "Products & yields")):
        link(s, k)
    # the row plan decides the sets and samples
    block_arrow(ax, sx + sw + .08, at["Plan the rows"], rx + .11, at["Plan the rows"], .2, .42, .34, 4)

    document(ax, .05, (top + bottom) / 2 - 1.1, 1.68, 2.2, "Published\nPaper", 22)
    block_arrow(ax, 1.79, (top + bottom) / 2, sx - .24, (top + bottom) / 2, .24, .5, .34)

    for x, c, s in ((.45, BLUE, "Metadata"), (3.2, GREEN, "Methods & conditions"), (7.55, RED, "Compounds & results")):
        ax.plot([x], [.38], "o", ms=19, color=c, mec="white", mew=1.5)
        text(ax, x + .28, .38, s, 24)
    save(fig, "A_data_pack_map")


# ---- B. the workflow --------------------------------------------------------------------------------------------
def workflow():
    H = 5.5
    fig, ax = canvas(H)
    bw, bh, gap = 3.55, 2.0, .74
    xs = [.06, .06 + bw + gap, .06 + 2 * (bw + gap)]
    yt, yb = H - bh - .06, .82
    LLM, LOCAL, YOU = "#d5e6f7", "#e4e6ea", "#dcefdc"
    cells = [(0, yt, LOCAL, "1. Read", "text, tables, figures\nof each paper"),
             (1, yt, LLM, "2. Plan the rows", "which results become\nsets and samples"),
             (2, yt, LLM, "3. Extract", "one request per step,\na quote per value"),
             (2, yb, LOCAL, "4. Check", "units, formulas,\nquotes, flags"),
             (1, yb, YOU, "5. Review", "accept new variables,\ncorrect values"),
             (0, yb, "#ffffff", "6. Dataset", "one row per sample\n(.csv), all traceable")]
    for i, y, fill, title, body in cells:
        rbox(ax, xs[i], y, bw, bh, fill, EDGE, 2.2, .16)
        text(ax, xs[i] + bw / 2, y + bh - .42, title, 28, "bold", ha="center")
        text(ax, xs[i] + bw / 2, y + .72, body, 24, ha="center", linespacing=1.2)
    for a, b, y in ((0, 1, yt), (1, 2, yt)):
        block_arrow(ax, xs[a] + bw + .07, y + bh / 2, xs[b] - .07, y + bh / 2, .26, .56, .36)
    block_arrow(ax, xs[2] + bw / 2, yt - .06, xs[2] + bw / 2, yb + bh + .06, .26, .56, .36)
    for a, b in ((2, 1), (1, 0)):
        block_arrow(ax, xs[a] - .07, yb + bh / 2, xs[b] + bw + .07, yb + bh / 2, .26, .56, .36)
    for x, c, s in ((.25, LLM, "Language model"), (4.5, LOCAL, "Local computer"), (8.75, YOU, "Researcher")):
        rbox(ax, x, .14, .4, .4, c, EDGE, 1.8, .06)
        text(ax, x + .56, .34, s, 24)
    save(fig, "B_workflow")


# ---- charts -----------------------------------------------------------------------------------------------------
def hbars(ax, rows, color, height=.62):
    """rows [(label, sub, value)]: horizontal bars, 0-100 %, the value at each bar's end."""
    ys = list(range(len(rows)))[::-1]
    for x in (25, 50, 75, 100):
        ax.axvline(x, color=GRID, lw=1, zorder=0)
    ax.barh(ys, [100 * r[2] for r in rows], height=height, color=color, edgecolor=ARROW_EDGE, linewidth=1.5, zorder=2)
    for y, (label, sub, v) in zip(ys, rows):
        ax.text(100 * v - 1.5, y, f"{100 * v:.0f}%", fontsize=25, fontweight="bold", va="center", ha="right")
    ax.set(xlim=(0, 100), ylim=(-.6, len(rows) - .4))
    ax.set_yticks(ys)
    ax.set_yticklabels([f"{a}\n{b}" for a, b, _ in rows], fontsize=23, linespacing=1.1)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xticklabels(["0", "25", "50", "75", "100%"], fontsize=22)
    ax.tick_params(length=0, pad=8)
    for s in ("top", "right", "bottom"):
        ax.spines[s].set_visible(False)
    ax.patch.set_alpha(0)


def recall_by_kind():
    # controlled test, run_20261129, arm A3 (per_column.csv): printed hand values found / printed hand values
    rows = [("Product yields", "531 values", 499 / 531), ("Conditions", "278 values", 246 / 278),
            ("Starting compounds", "82 values", 72 / 82), ("Paper details", "100 values", 96 / 100),
            ("All", "991 values", 913 / 991)]
    fig = plt.figure(figsize=(W, 5.6))
    ax = fig.add_axes([.27, .1, .69, .76])
    hbars(ax, rows, [BAR] * 4 + [ARROW])
    ax.texts[-1].set_color("white")
    fig.text(.5, .94, "Printed, hand-curated values found by RUMMAGED", fontsize=28, fontweight="bold", ha="center", va="center")
    save(fig, "C_recall_by_kind")


def four_fields():
    # eval/accuracy_2026-11/results/summary.json, written, arm A: mean per paper, over the papers WITH a reference
    data = [("Peptide synthesis", "12 papers", .884, .911), ("Nucleotides, RNA", "16 papers", .727, .804),
            ("Exoplanets", "10 papers", .844, .834), ("Impact organics*", "10 papers", .476, .590)]
    fig = plt.figure(figsize=(W, 5.4))
    for x, k, title, color in ((.255, 2, "Reference values found", BAR), (.645, 3, "Values matching reference", "#8fb0e6")):
        ax = fig.add_axes([x, .11, .33, .74])
        hbars(ax, [(a, b, d[k - 2]) for a, b, *d in data], color)
        ax.set_xticks([0, 50, 100])
        ax.set_xticklabels(["0", "50", "100"], fontsize=22)
        if k == 3:
            ax.set_yticklabels([])
        ax.set_title(title, fontsize=24, fontweight="bold", pad=14)
    save(fig, "D_four_fields")


def key_numbers():
    H = 2.75
    fig, ax = canvas(H)
    tiles = [("92%", "of printed, hand-\ncurated values found", ARROW), ("118", "papers tested\nin four fields", ARROW),
             ("~$0.18", "per paper, with\nplots read", ARROW)]
    w, gap = 3.88, .25
    for i, (big, what, c) in enumerate(tiles):
        x = .04 + i * (w + gap)
        rbox(ax, x, .06, w, H - .12, "white", c, 4, .18)
        text(ax, x + w / 2, H - .78, big, 54, "bold", ha="center")
        text(ax, x + w / 2, .72, what, 26, ha="center", linespacing=1.15)
    save(fig, "E_key_numbers")


if __name__ == "__main__":
    data_pack_map()
    workflow()
    recall_by_kind()
    four_fields()
    key_numbers()
