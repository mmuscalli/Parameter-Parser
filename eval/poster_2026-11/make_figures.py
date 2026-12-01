"""SUPERSEDED (2026-12-01): figures 1-5 carry wrong labels -- see README.md. Use make_poster_set.py.

Poster figures (Mickey, 2026-11-30: a conference poster section on the data parser -- the accuracy results in an
approachable form, and diagrams of how RUMMAGED is built and works). One poster column (44 x 44 in, 3-4 columns):
every figure is 10.5 in wide, text 16-30 pt at that size; written as 300 dpi PNG and vector PDF to figures/.

Needs matplotlib (not an app dependency): any Python with it, e.g.
    python3 -m venv /tmp/figvenv && /tmp/figvenv/bin/pip install matplotlib
    /tmp/figvenv/bin/python eval/poster_2026-11/make_figures.py
The Data Pack Map comes from the app itself: render_map.py (project venv).

Every number is copied from the evaluation reports, the source noted beside it.
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

OUT = Path(__file__).parent / "figures"
OUT.mkdir(exist_ok=True)
for f in ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"):
    if Path(f).is_file():
        font_manager.fontManager.addfont(f)
plt.rcParams.update({"font.family": "Arial", "font.size": 20, "axes.edgecolor": "#B9B2A6", "axes.linewidth": 1.2,
                     "pdf.fonttype": 42, "svg.fonttype": "none"})

# the palette: the RUMMAGED logo's blocks and box, toned for print on white
INK, MUTED, GRID = "#2B2B2B", "#6B665E", "#E6E0D6"
TEAL, ORANGE, PURPLE, GREEN, PINK, TAN = "#1F8FA8", "#E07B39", "#8A5CC2", "#3E9B4F", "#D9506A", "#C8A46A"
LIGHT = {TEAL: "#DCEFF4", ORANGE: "#FBE7DA", PURPLE: "#ECE3F6", GREEN: "#E0F0E3", PINK: "#F9E0E5", TAN: "#F4ECDD"}
W = 10.5                                                      # one poster column, inches


def save(fig, name):
    for ext in ("png", "pdf"):
        fig.savefig(OUT / f"{name}.{ext}", dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("wrote", name)


def clean(ax):
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.tick_params(axis="y", length=0)
    ax.xaxis.grid(True, color=GRID, linewidth=1)
    ax.set_axisbelow(True)


def pct(ax, x):
    ax.set_xlim(0, 1)
    ax.set_xticks([0, .25, .5, .75, 1])
    ax.set_xticklabels(["0", "25", "50", "75", "100 %"], color=MUTED, fontsize=16)


# ---- 1. against the hand-built dataset, version by version ------------------------------------------------------
def hand_dataset():
    # eval/controlled_test_2026-11/README.md, Run 2 and Run 3 (same 39 PDFs, Nov 29 hand data, 991 printed values)
    runs = [("Nov 20 · first full version", .876), ("Nov 25 · required-answer checks", .905),
            ("Nov 29 · fixes from traced misses", .904), ("Nov 29 · + plots read automatically", .921)]
    fig, ax = plt.subplots(figsize=(W, 4.6))
    y = range(len(runs))[::-1]
    ax.barh(list(y), [v for _, v in runs], height=.62, color=[LIGHT[TEAL]] * 3 + [TEAL], edgecolor=TEAL, linewidth=1.5)
    for yi, (label, v) in zip(y, runs):
        ax.text(.015, yi, label, va="center", ha="left", fontsize=19,
                color="white" if v == runs[-1][1] else INK)
        ax.text(v - .015, yi, f"{v * 100:.1f}%", va="center", ha="right", fontsize=22, fontweight="bold",
                color="white" if v == runs[-1][1] else TEAL)
    ax.set_yticks([])
    clean(ax)
    pct(ax, None)
    ax.set_title("Values found in 39 papers, against a hand-built dataset", loc="left", fontsize=24,
                 fontweight="bold", color=INK, pad=14)
    fig.text(0.01, -0.1, "39 prebiotic peptide-synthesis papers · 991 values printed in the papers (hand dataset)\n"
             "Standard profile (Claude Sonnet), about $0.12 a paper", fontsize=15, color=MUTED, ha="left",
             linespacing=1.4)
    save(fig, "1_hand_dataset_recall")


# ---- 2. four fields: found and correct, two model profiles ------------------------------------------------------
def fields():
    # eval/accuracy_2026-11/REPORT.md, Results ('written'), against the checked model standard; cost / papers
    fields_ = [("Prebiotic peptides", 60, (.884, .911, 6.09), (.908, .849, .97)),
               ("Nucleotides, RNA", 16, (.727, .804, 2.29), (.807, .754, .57)),
               ("Impact organics*", 10, (.476, .590, .85), (.569, .362, .11)),
               ("Exoplanets", 32, (.844, .834, 4.55), (.799, .766, .73))]
    fig, axes = plt.subplots(1, 2, figsize=(W - 1.6, 6.2), sharey=True, gridspec_kw={"wspace": .12})
    ys = [3, 2, 1, 0]
    for ax, which, title in ((axes[0], 0, "Found (recall)"), (axes[1], 1, "Correct (precision)")):
        for y, (name, n, std, eco) in zip(ys, fields_):
            ax.barh(y + .19, std[which], height=.36, color=TEAL)
            ax.barh(y - .19, eco[which], height=.36, color=ORANGE)
            ax.text(std[which] + .015, y + .19, f"{std[which]:.0%}", va="center", fontsize=16, color=TEAL,
                    fontweight="bold")
            ax.text(eco[which] + .015, y - .19, f"{eco[which]:.0%}", va="center", fontsize=16, color=ORANGE,
                    fontweight="bold")
        clean(ax)
        ax.set_xlim(0, 1.08)
        ax.set_xticks([0, .5, 1])
        ax.set_xticklabels(["0", "50", "100 %"], color=MUTED, fontsize=16)
        ax.set_title(title, fontsize=20, fontweight="bold", color=INK, loc="left")
    axes[0].set_yticks(ys)
    axes[0].set_yticklabels([f"{name}\n{n} papers" for name, n, *_ in fields_], fontsize=17, color=INK)
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for c in (TEAL, ORANGE)]
    def span(k):
        per = [f[k][2] / f[1] for f in fields_]
        return f"${min(per):.2f}-{max(per):.2f}"
    fig.legend(handles, [f"Standard (Claude Sonnet) · {span(2)} a paper",
                         f"Economy, 3 passes voted (Claude Haiku) · {span(3)} a paper"],
               loc="lower left", bbox_to_anchor=(0.0, -0.14), frameon=False, fontsize=15)
    fig.suptitle("Four fields, two model profiles", x=0.01, ha="left", fontsize=24, fontweight="bold", color=INK)
    fig.text(0.01, -0.21, "Against an expert-checked reference extraction of each paper\n"
             "*Outside the prebiotic data pack's field", fontsize=14, color=MUTED, ha="left", linespacing=1.4)
    save(fig, "2_four_fields")


# ---- 3. data packs drafted from papers vs the hand-built one ----------------------------------------------------
def drafted():
    # eval/accuracy_2026-11/REPORT.md "Scoring the same fact under any column" (recall, any column, written)
    arms = [("Hand-built prebiotic pack", TAN, (.701, .433)), ("Drafted Nov 20, from 5 papers", LIGHT[PURPLE], (.427, .415)),
            ("Drafted Nov 30, from 5 papers", "#B79BDB", (.725, .550)),
            ("Drafted Nov 30, from the whole batch", PURPLE, (.704, .571))]
    batches = ["Nucleotides and RNA\n16 papers", "Impact and meteorite\norganics · 10 papers"]
    fig, ax = plt.subplots(figsize=(W - .4, 5.2))
    width = .19
    for i, (label, color, vals) in enumerate(arms):
        xs = [b + (i - 1.5) * width for b in range(2)]
        ax.bar(xs, vals, width=width * .92, color=color, edgecolor=PURPLE if color != TAN else "#A88A55",
               linewidth=1.2, label=label)
        for x, v in zip(xs, vals):
            ax.text(x, v + .015, f"{v:.0%}", ha="center", fontsize=15, color=INK)
    ax.set_xticks(range(2))
    ax.set_xticklabels(batches, fontsize=18, color=INK)
    ax.set_ylim(0, .85)
    ax.set_yticks([0, .25, .5, .75])
    ax.set_yticklabels(["0", "25", "50", "75 %"], color=MUTED, fontsize=16)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.tick_params(axis="x", length=0)
    ax.yaxis.grid(True, color=GRID)
    ax.set_axisbelow(True)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.2), frameon=False, fontsize=15, ncol=2,
              columnspacing=1.2, handlelength=1.2)
    ax.set_title("Drafted data packs now match the hand-built one", loc="left", fontsize=22, fontweight="bold",
                 color=INK, pad=14)
    fig.text(0.01, -0.36, "Values found (recall) against an expert-checked reference, a value counted under any "
             "column\nStandard profile", fontsize=14, color=MUTED, ha="left", linespacing=1.4)
    save(fig, "3_drafted_packs")


# ---- 4. by the numbers ------------------------------------------------------------------------------------------
def numbers():
    tiles = [("92 %", "of the values printed in 39 papers found", "hand-built dataset, 991 values", TEAL),
             ("91 %", "of the values written are correct", "60 prebiotic papers, checked reference", TEAL),
             ("$0.12", "a paper with the Standard profile", "Economy (3 passes voted): $0.02", ORANGE),
             ("73 / 73", "values read from plots within 5 %", "of the hand-read values (2 papers)", GREEN),
             ("4 fields", "tested: 118 papers", "peptides · nucleotides · impacts · exoplanets", TAN),
             ("5 papers", "to draft a new data pack", "found 72 % vs 70 % for the hand-built pack", PURPLE)]
    fig = plt.figure(figsize=(W, 6.6))
    for i, (big, what, detail, color) in enumerate(tiles):
        col, row = i % 2, i // 2
        x, y = .02 + col * .5, .68 - row * .33
        ax = fig.add_axes([x, y, .46, .29])
        ax.axis("off")
        ax.add_patch(FancyBboxPatch((0, 0), 1, 1, boxstyle="round,pad=0,rounding_size=0.06", facecolor=LIGHT[color],
                                    edgecolor="none", transform=ax.transAxes))
        ax.add_patch(plt.Rectangle((0, 0), .025, 1, color=color, transform=ax.transAxes))
        ax.text(.08, .66, big, fontsize=34, fontweight="bold", color=INK if color == TAN else color,
                transform=ax.transAxes, va="center")
        ax.text(.08, .36, what, fontsize=16.5, color=INK, transform=ax.transAxes, va="center")
        ax.text(.08, .15, detail, fontsize=13.5, color=MUTED, transform=ax.transAxes, va="center")
    save(fig, "4_by_the_numbers")


# ---- diagrams ----------------------------------------------------------------------------------------------------
def box(ax, x, y, w, h, title, body, color, title_size=19, body_size=15, fill=None):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.12",
                                facecolor=fill or LIGHT[color], edgecolor=color, linewidth=2))
    ax.text(x + .22, y + h - .2, title, fontsize=title_size, fontweight="bold", color=INK, va="top")
    if body:
        ax.text(x + .22, y + h - .62, body, fontsize=body_size, color=INK, va="top", linespacing=1.35)


def arrow(ax, x1, y1, x2, y2, color=MUTED, style="-|>", ls="-", rad=0.0, lw=2.2):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle=style, mutation_scale=24, color=color, linewidth=lw,
                                 linestyle=ls, connectionstyle=f"arc3,rad={rad}"))


def workflow():
    """How a paper becomes rows: top to bottom, coloured by who does the work; the data pack beside the steps it
    drives."""
    fig, ax = plt.subplots(figsize=(W, 14.6))
    fig.subplots_adjust(0, 0, 1, 1)
    ax.set_xlim(0, 10.5)
    ax.set_ylim(0, 14.6)
    ax.axis("off")
    ax.text(0, 14.5, "From a paper to dataset rows", fontsize=26, fontweight="bold", color=INK, va="top")
    steps = [  # (title, body: lines of at most ~52 characters, colour)
        ("Papers", "PDFs, arXiv IDs or DOIs, one or hundreds", TAN),
        ("Read the paper", "text, tables as images, figures, equations", GREEN),
        ("Plan the rows", "which results become rows, grouped into sets\n(a row: a sample, a time point, a planet ...)",
         TEAL),
        ("Extract, step by step", "conditions · compounds and amounts · analysis\n"
         "methods · steps of linked modules; each value\nwith the quote it came from", TEAL),
        ("Read plots", "axes from the tick numbers, markers by shape\nand colour; the rest offered to read by hand",
         GREEN),
        ("Calculate and check", "units, totals and formulas, plausibility flags,\nquotes checked against the paper",
         GREEN),
        ("Review", "new variables, flagged values, figures", PINK),
        ("Dataset", "one row per sample (CSV); every value with\nits quote and where it came from", TAN)]
    x, w, gap = .1, 6.9, .26
    y = 13.7
    spans = []
    for title, body, color in steps:
        h = .72 + .38 * (body.count("\n") + 1)
        y -= h
        box(ax, x, y, w, h, title, body, color, title_size=18.5, body_size=15)
        spans.append((y, y + h))
        y -= gap
    for (lo, _), (_, hi) in zip(spans, spans[1:]):
        arrow(ax, x + w / 2, lo - .02, x + w / 2, hi + .02)
    # the data pack, driving the planning, extraction, plots and checks
    px, pw = 7.75, 2.7
    top, bottom = spans[2][1], spans[5][0]
    ax.add_patch(FancyBboxPatch((px, bottom), pw, top - bottom, boxstyle="round,pad=0,rounding_size=0.12",
                                facecolor=LIGHT[PURPLE], edgecolor=PURPLE, linewidth=2))
    ax.text(px + pw / 2, top - .25, "Data pack", fontsize=18.5, fontweight="bold", color=INK, ha="center", va="top")
    ax.text(px + pw / 2, top - .8, "the field's columns,\nsteps, rules and\nformulas, and the\nshared modules\nit links",
            fontsize=14.5, color=INK, ha="center", va="top", linespacing=1.35)
    for lo, hi in spans[2:6]:
        arrow(ax, px - .02, (lo + hi) / 2, x + w + .05, (lo + hi) / 2, color=PURPLE, lw=1.8)
    # values found without a column grow the pack
    gy = (spans[6][0] + spans[6][1]) / 2
    arrow(ax, x + w + .05, gy, px + pw / 2, bottom - .05, color=PURPLE, ls=(0, (4, 3)), rad=.35, lw=1.8)
    ax.text(x + w + .2, gy - .2, "values without a\ncolumn grow the pack", fontsize=13.5, color=PURPLE,
            ha="left", va="top", linespacing=1.25)
    # legend
    for i, (color, label) in enumerate(((TEAL, "AI model: one request a step"), (GREEN, "your computer, free"),
                                        (PINK, "you"))):
        lx = .1 + (0, 4.15, 7.45)[i]
        ax.add_patch(FancyBboxPatch((lx, .15), .34, .34, boxstyle="round,pad=0,rounding_size=0.05",
                                    facecolor=LIGHT[color], edgecolor=color, linewidth=2))
        ax.text(lx + .5, .32, label, fontsize=15, color=INK, va="center")
    save(fig, "5_workflow")


def data_pack():
    """What a data pack is made of, and how one is made and improved."""
    fig, ax = plt.subplots(figsize=(W, 9.6))
    fig.subplots_adjust(0, 0, 1, 1)
    ax.set_xlim(0, 10.5)
    ax.set_ylim(0, 9.6)
    ax.axis("off")
    ax.text(0, 9.5, "A data pack: one field's setup", fontsize=26, fontweight="bold", color=INK, va="top")
    ax.text(0, 8.9, "It sets the dataset's columns, how results become rows, and what is asked.", fontsize=16,
            color=MUTED, va="top")
    side, cx, cw = 2.85, 3.45, 3.6                    # side column width; the pack's x and width
    layers = [("Its own parts", "columns · extraction steps ·\nrules for rows · formulas ·\ncompound names", PURPLE),
              ("Shared modules", "solution chemistry ·\nanalysis methods · kinetics ·\nimpacts · lab conditions ...",
               TEAL),
              ("Core, every pack", "rows and identifiers ·\nthe paper's details", TAN)]
    ax.add_patch(FancyBboxPatch((cx - .15, .95), cw + .3, 7.0, boxstyle="round,pad=0,rounding_size=0.18",
                                facecolor="white", edgecolor=INK, linewidth=2.2))
    ax.text(cx + cw / 2, 7.8, "Data pack", fontsize=20, fontweight="bold", color=INK, ha="center", va="top")
    y = 7.2
    for title, body, color in layers:
        h = .72 + .38 * (body.count("\n") + 1)
        y -= h
        box(ax, cx, y, cw, h, title, body, color, title_size=16.5, body_size=14)
        y -= .18
    columns = [(0, "Made", ORANGE, [("Drafted from papers", "5-10 papers surveyed;\nadvice, then the columns"),
                                    ("Copied", "from a built-in pack"),
                                    ("Imported", "a file a colleague\nshared")]),
               (10.5 - side, "Improved", GREEN, [("Grown from runs", "values found without\na column, in a click"),
                                                 ("Edited", "its map, columns,\nsteps and rules"),
                                                 ("Shared", "exported as one file")])]
    for x0, heading, color, items in columns:
        ax.text(x0, 7.8, heading, fontsize=20, fontweight="bold", color=INK, va="top")
        y = 7.2
        for title, body in items:
            h = .72 + .38 * (body.count("\n") + 1)
            y -= h
            box(ax, x0, y, side, h, title, body, color, title_size=15.5, body_size=13.5)
            y -= .22
        mid = (7.2 + y) / 2
        if x0 == 0:
            arrow(ax, side + .05, mid, cx - .2, mid, color=color, lw=2.4)
        else:
            arrow(ax, x0 - .05, mid, cx + cw + .2, mid, color=color, lw=2.4)
    ax.text(5.25, .6, "Built in: prebiotic chemistry and exoplanets. Any other field: drafted from its papers.",
            fontsize=14.5, color=MUTED, ha="center", va="top")
    save(fig, "6_data_pack")


if __name__ == "__main__":
    hand_dataset()
    fields()
    drafted()
    numbers()
    workflow()
    data_pack()
