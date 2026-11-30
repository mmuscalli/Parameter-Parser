"""Reading figures automatically, second round (2026-11-29, the user: work on the figures that couldn't be read --
misread or missing tick numbers, many coloured series, panels without their own frame). Each rule on a small case;
scripts/figure_bench.py measures them on real figures (P1: 15 -> 24 of 138 data plots read, none lost)."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def test_tick_numbers_matched_by_one_straight_line():
    from parameter_extractor.digitizing.auto_axes import match_labels
    # one number not found: 3 of 4 (0..3), the axis from 100 to 400 px -- which three is settled by the span
    positions, values = match_labels([100, 200, 300], [0, 1, 2, 3], 95, 410)
    assert values == [0, 1, 2, 3] and [round(p) for p in positions] == [100, 200, 300, 400]
    # '10' read as two pieces, 8 px apart
    positions, values = match_labels([100, 196, 204, 300, 400], [0, 10, 20, 30], 95, 405)
    assert [round(p) for p in positions] == [100, 200, 300, 400]
    # centres pulled in at the frame's edges: still one straight line
    assert match_labels([1025, 1092, 1167, 1241, 1316, 1383], [0, 20, 40, 60, 80, 100], 1020, 1390) is not None
    # two placements fit as well (the span allows either): not guessed
    assert match_labels([100, 200], [0, 1, 2], 0, 400) is None


def test_a_legend_box_inside_a_plot_is_not_a_panel():
    from parameter_extractor.digitizing.auto_axes import Frame, without_nested
    box = lambda l, t, r, b: Frame(left=l, top=t, right=r, bottom=b, has_right_axis=True, has_top_axis=True)  # noqa
    plot_a = box(270, 1004, 644, 1496)
    legend = box(371, 1325, 629, 1452)
    plot_b = box(764, 999, 1139, 1494)
    assert without_nested([plot_a, legend, plot_b]) == [plot_a, plot_b]
    inset = box(400, 1050, 600, 1250)                                # an inset plot: numbers along its own axes
    numbers = [(420, 1270, 0.0), (500, 1270, 5.0), (580, 1270, 10.0)]
    assert inset in without_nested([plot_a, inset], numbers)


def test_legend_symbols_and_twice_found_markers():
    from parameter_extractor.digitizing.auto_figure import _one_per_marker, _without_legend_symbols
    data = SimpleNamespace(x=300.0, y=500.0, kind="marker", size=10.0)
    symbol = SimpleNamespace(x=250.0, y=200.0, kind="marker", size=10.0)
    kept, dropped = _without_legend_symbols([data, symbol], [(270.0, 192.0, 330.0, 208.0)])   # 'glycine' beside it
    assert kept == [data] and dropped == 1
    twin = SimpleNamespace(x=302.0, y=512.0, kind="marker", size=10.0)                # an error bar's cap
    other = SimpleNamespace(x=360.0, y=480.0, kind="marker", size=10.0)
    kept, merged = _one_per_marker([data, twin, other])
    assert kept == [data, other] and merged == 1


def test_markers_placed_by_colour_when_the_series_differ():
    from parameter_extractor.digitizing.auto_detect import assign_to_series
    from parameter_extractor.digitizing.auto_detect import Found

    def kind(rgb, n=3, x0=0):
        return [Found(x=x0 + 10 * i, y=50, kind="marker", color=rgb, filled=1.0, fill_ratio=0.79, size=8.0)
                for i in range(n)]
    blue, red = kind((78, 127, 186)), kind((190, 80, 77), x0=100)          # read as circles, loosely named
    series = ["cyc gly2 [blue diamond, solid line]", "gly2 [red square, solid line]"]
    out, note = assign_to_series([blue, red], series)
    assert out == {0: blue, 1: red} and not note
    # purple and magenta are nearly one colour: not told apart by it
    out, note = assign_to_series([kind((130, 60, 170))], ["a [purple diamond]", "b [magenta square]"])
    assert not out and note


def test_a_figure_across_both_columns_and_the_numbers_of_its_caption():
    from parameter_extractor.ingestion.figure_finder import _not_prose, _with_its_image
    page = SimpleNamespace(width=612.0, height=792.0, images=[
        {"x0": 47, "top": 329, "x1": 390, "bottom": 683},                  # Imai1999 Fig. 2: A, B and C
        {"x0": 403, "top": 418, "x1": 567, "bottom": 630}])                # Fig. 3, the other column
    assert _with_its_image((20, 318, 300, 519), page) == (20, 318, 390, 683)
    assert _with_its_image((312, 318, 592, 636), page) == (312, 318, 592, 636)   # not grown into Fig. 2's image
    scan = SimpleNamespace(width=612.0, height=792.0, images=[{"x0": 0, "top": 0, "x1": 612, "bottom": 792}])
    assert _with_its_image((20, 318, 300, 519), scan) == (20, 318, 300, 519)     # a scanned page: left alone
    words = [{"text": t, "top": 600.0, "x0": x} for t, x in (("times", 40), ("of", 70), ("and", 110), ("s.", 150))]
    numbers = [{"text": "34", "top": 600.0, "x0": 90}, {"text": "20", "top": 520.0, "x0": 90}]
    assert _not_prose(numbers, words) == [numbers[1]]


def test_figures_read_automatically_keep_their_images_and_unread_ones_their_reason():
    import json
    import tempfile
    from parameter_extractor.pipeline import _tidy_figure_images
    from parameter_extractor.resume import saved_figure_notes
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        files = {n: tmp / n for n in ("fig-1.png", "fig-2.png", "fig-2.digitized.png", "page-1.png", "page-2.png")}
        for f in files.values():
            f.write_text("x")
        figures = [SimpleNamespace(figure_id="Fig. 1", crop_image=str(files["fig-1.png"]),
                                   page_image=str(files["page-1.png"])),
                   SimpleNamespace(figure_id="Fig. 2", crop_image=str(files["fig-2.png"]),
                                   page_image=str(files["page-2.png"]))]
        config = SimpleNamespace(save_images=True, save_all_figure_images=False)
        ex = SimpleNamespace(ctx=SimpleNamespace(config=config), figures=figures)
        summary = [{"figure_id": "Fig. 1", "status": "skipped", "image": str(files["fig-1.png"])},
                   {"figure_id": "Fig. 2", "status": "digitized automatically", "image": str(files["fig-2.png"]),
                    "annotated_image": str(files["fig-2.digitized.png"])}]
        _tidy_figure_images(ex, summary)
        assert files["fig-2.png"].is_file() and files["fig-2.digitized.png"].is_file() and files["page-2.png"].is_file()
        assert not files["fig-1.png"].is_file() and summary[0]["image_note"] and summary[1]["annotated_image"]
        # a rebuild reads no figure again: the earlier run's reasons, for the figures still unread
        (tmp / "plausibility_flags.json").write_text(json.dumps({"paper_level": [
            {"kind": "figure_problem", "message": "Not digitized automatically -- Fig. 1: no points found"},
            {"kind": "figure_problem", "message": "Not digitized automatically -- Fig. 3: no axes"},
            {"kind": "auto_digitized", "message": "Fig. 2 was digitized automatically"}]}))
        assert saved_figure_notes(tmp, ["Fig. 1"]) == ["Fig. 1: no points found"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All figure-reading round 2 tests passed.")
