"""The figures a finished run didn't digitize, offered afterwards (an unattended queue's figures
automatic reading couldn't parse were lost; show them for review like a normal run does). Listing them from a run
folder, rendering their images again, the review in the window, and the rebuild adding the figures read by hand
(RunConfig.added_figures). No API calls."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PIL import Image, ImageDraw  # noqa: E402

from parameter_extractor import unread_figures  # noqa: E402
from parameter_extractor.schemas.figures import (  # noqa: E402
    AxisCalibration, AxisVariable, CalibrationPoint as C, DigitizedFigure, DigitizedPanel, DigitizedPoint,
    DigitizedSeries, FigurePlan)

NO_RESULTS = "read, but it plots no result values (no product's yield or concentration) -- not added"


def _candidate(run: Path, number: int, caption: str, page: int = 1, supplement: bool = False) -> dict:
    tag = f"S{number}" if supplement else str(number)
    return dict(figure_id=f"Fig. {tag}", number=number, page=page, caption=caption, supplement=supplement,
                page_label=f"S{page}" if supplement else "", figure_bbox=[50, 60, 300, 260],
                caption_bbox=[50, 262, 300, 280], render_scale=2.0,
                page_image=str(run / "figures" / f"page-{page}.png"),       # not kept by the run
                crop_image=str(run / "figures" / f"fig-{tag}.png"))


def _plan(figure_id: str, data_plot: bool = True) -> str:
    return FigurePlan(figure_id=figure_id, is_data_plot=data_plot, plot_kind="scatter" if data_plot else "other",
                      duplicates_tabulated_data=False).model_dump_json()


def _run_folder(root: Path) -> Path:
    """A finished run: two pages of a PDF, five figures found -- one read automatically, one of the supplement,
    one a picture, one read but without result values, one not read."""
    run = root / "Smith2001_20261129-120000"
    run.mkdir(parents=True)
    pdf = root / "Smith2001.pdf"
    pages = []
    for n in range(2):
        page = Image.new("RGB", (612, 792), "white")
        ImageDraw.Draw(page).rectangle([60, 70, 290, 250], outline="black", width=3)
        pages.append(page)
    pages[0].save(pdf, "PDF", resolution=72, save_all=True, append_images=pages[1:])
    found = [_candidate(run, 1, "Figure 1. Yield of Gly-Gly against time."),
             _candidate(run, 2, "Figure 2. Scheme of the reaction pathways."),
             _candidate(run, 3, "Figure 3. Concentrations against time.", page=2),
             _candidate(run, 4, "Figure 4. pH against temperature.", page=2),
             _candidate(run, 1, "Figure S1. NMR spectrum.", page=3, supplement=True)]
    (run / "figures_found.json").write_text(json.dumps(found))
    (run / "figure_planner.fig1.output.json").write_text(_plan("Fig. 1"))
    (run / "figure_planner.fig4.output.json").write_text(_plan("Fig. 4"))
    (run / "run_summary.json").write_text(json.dumps({"source_pdf": str(pdf), "figures": [
        {"figure_id": "Fig. 1", "status": "skipped", "reason": "(a): 6 marker(s) not matched to a series"},
        {"figure_id": "Fig. 2", "status": "skipped"},
        {"figure_id": "Fig. 3", "status": "digitized automatically", "series": 1, "points": 4},
        {"figure_id": "Fig. 4", "status": "skipped", "reason": NO_RESULTS},
        {"figure_id": "Fig. S1", "status": "skipped"}]}))
    # an older run (before 0.6.28) has the reason only in its flags
    (run / "plausibility_flags.json").write_text(json.dumps({"paper_level": [
        {"kind": "figure_problem", "message": "Not digitized automatically -- Fig. 2: its caption names a scheme -- "
                                              "not a plot of values, so no suggestions were asked"}]}))
    return run


def _digitized(page_image: str, points: int) -> DigitizedFigure:
    panel = DigitizedPanel(
        name="main", x_cal=AxisCalibration(p1=C(px=100, py=500, value=0), p2=C(px=400, py=500, value=30)),
        y_cal=AxisCalibration(p1=C(px=100, py=500, value=0), p2=C(px=100, py=200, value=1.2)),
        x=AxisVariable(label="t/h", column="duration_hr"),
        y=AxisVariable(label="% Gly-Gly", column="sampled_Gly-Gly_aq_%yield"))
    return DigitizedFigure(figure_id="Fig. 1", number=1, page=1, caption="Figure 1.", render_scale=2.0,
                           page_image=page_image, panels=[panel],
                           series=[DigitizedSeries(label="Gly-Gly", points=[DigitizedPoint(px=150 + 20 * i, py=400)
                                                                            for i in range(points)])])


def test_a_runs_unread_figures_plots_first():
    with tempfile.TemporaryDirectory() as tmp:
        run = _run_folder(Path(tmp))
        unread = unread_figures.in_run(run)
        assert [u.figure.figure_id for u in unread] == ["Fig. 1", "Fig. 4", "Fig. 2"]     # no Fig. 3, no Fig. S1
        one, four, two = unread
        assert one.kind == unread_figures.DATA_PLOT and one.plan is not None and "not matched" in one.reason
        assert four.kind == unread_figures.NO_RESULTS
        assert two.picture and two.plan is None and two.reason.startswith("its caption names a scheme")
        assert unread_figures.counts(run) == {"plots": 2, "pictures": 1}
        assert unread_figures.in_run(Path(tmp)) == []                      # not a run's folder


def test_images_rendered_again_from_the_pdf():
    with tempfile.TemporaryDirectory() as tmp:
        run = _run_folder(Path(tmp))
        four = unread_figures.in_run(run)[1]
        shown = unread_figures.with_images(four, Path(tmp) / "images")
        with Image.open(shown.page_image) as page, Image.open(shown.crop_image) as crop:
            assert page.size == (1224, 1584)                               # the run's scale (2.0): positions fit
            assert crop.size == (500, 444)
        assert Path(shown.page_image).name == "page-2.png" and four.figure.page_image != shown.page_image
        assert not (run / "figures").exists()                              # the earlier run's folder untouched


def test_figures_read_afterwards_join_the_rebuild():
    from parameter_extractor.resume import saved_figures
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        run = _run_folder(tmp)
        page = tmp / "page-1.png"
        Image.new("RGB", (1224, 1584), "white").save(page)
        added = unread_figures.new_folder()
        assert Path(os.environ["PARAMETER_EXTRACTOR_DATA_DIR"]) in added.parents
        unread_figures.save([_digitized(str(page), 3)], run, added)
        assert (added / run.name / "fig-1.digitized.json").is_file() and not (run / "figures").exists()
        ids = ["Fig. 1", "Fig. 2", "Fig. 3", "Fig. 4"]
        digitized, skipped = saved_figures(run, tmp / "new_run", ids, str(added))
        assert [f.figure_id for f in digitized] == ["Fig. 1"] and skipped == ["Fig. 2", "Fig. 3", "Fig. 4"]
        assert saved_figures(run, tmp / "new_run", ids) == ([], ids)       # without them: as before
        # one of the same figure the earlier run digitized: the later one wins
        (run / "figures").mkdir()
        (run / "figures" / "fig-1.digitized.json").write_text(_digitized(str(page), 5).model_dump_json())
        digitized, _ = saved_figures(run, tmp / "new_run", ids, str(added))
        assert [len(f.series[0].points) for f in digitized] == [3]


def test_added_figures_are_never_carried_to_a_later_run():
    from parameter_extractor.config.run_config import RunConfig
    from parameter_extractor.resume import config_for
    with tempfile.TemporaryDirectory() as tmp:
        run = Path(tmp) / "run"
        run.mkdir()
        (run / "run_config.json").write_text(json.dumps({"item": "x.pdf", "config": {"added_figures": "/old"}}))
        base = RunConfig(api_key="", output_dir=Path(tmp))
        assert config_for(run, base, rebuild=True).added_figures == ""
        base.added_figures = "/new"
        assert config_for(run, base, rebuild=True).added_figures == "/new"


class _Box:
    """QMessageBox in unread_review: the question answered 'Review them', the rest recorded."""
    said = []
    from PySide6.QtWidgets import QMessageBox as _Q
    Icon, ButtonRole, StandardButton = _Q.Icon, _Q.ButtonRole, _Q.StandardButton

    def __init__(self, *args, **kw):
        self.args, self._clicked = args, None

    def setInformativeText(self, text): self.said.append(text)
    def setCheckBox(self, box): box.setChecked(False)
    def addButton(self, *args):
        if args and args[0] == "Review them":
            self._start = object()
            return self._start
        return None
    def exec(self): self._clicked = self._start
    def clickedButton(self): return self._clicked

    @classmethod
    def information(cls, parent, title, text): cls.said.append(text)
    @classmethod
    def warning(cls, parent, title, text): cls.said.append(text)
    @classmethod
    def question(cls, *args): raise AssertionError("one window for every paper: never asked to go on")


def test_the_review_in_the_window():
    from PySide6.QtWidgets import QApplication
    from parameter_extractor.gui import figure_dialog, unread_review
    app = QApplication.instance() or QApplication([])  # noqa: F841
    shown = {}

    def exec_(dialog):
        first = dialog.cards[dialog.key(dialog.figures[0])]
        shown.update(figures=[f.figure_id for f in dialog.figures], notes=dict(dialog.notes),
                     caption=first.detail.text(), title=dialog.windowTitle())
        assert dialog.stack.currentWidget() is dialog.overview_page              # every figure on its card
        plan = dialog.bridge._plan_fn(dialog.figures[0])                   # the saved suggestions, no request
        assert plan.figure_id == "Fig. 1"
        f = dialog.figures[0]
        dialog.chosen.append(f)
        dialog._saved[dialog.key(f)] = _digitized(f.page_image, 3)
        return dialog.DialogCode.Accepted

    with tempfile.TemporaryDirectory() as tmp:
        run = _run_folder(Path(tmp))
        from PySide6.QtWidgets import QLabel, QWidget
        main = QWidget()
        main.registry_path, main.status = Path(tmp) / "registry.json", QLabel()
        with patch.object(unread_review, "QMessageBox", _Box), \
                patch.object(figure_dialog.FigureReviewDialog, "exec", exec_):
            added = unread_review.review(main, run)
        assert shown["figures"] == ["Fig. 1", "Fig. 4"]                    # pictures left out (box unticked)
        assert shown["caption"].startswith("Not read automatically: (a): 6 marker(s)")
        assert "Smith2001" in shown["title"]
        picture = unread_figures.in_run(run)[2]                            # no suggestions saved: by hand
        try:
            unread_review._plans([picture])(picture.figure)
            raise AssertionError("a figure without suggestions has none to offer")
        except Exception as e:
            assert str(e) == unread_review.NO_SUGGESTIONS
        assert (added / run.name / "fig-1.digitized.json").is_file()
        assert "no cost" in _Box.said[0]


def test_several_papers_in_one_review():
    """A queue's unread figures: every paper's in ONE review -- figures of different papers share ids, they are on
    the overview under each paper's name with their own Skip and the paper's Skip all, and each paper's figures are
    saved for its own folder."""
    from PySide6.QtWidgets import QApplication, QLabel, QWidget
    from parameter_extractor.gui import figure_dialog, unread_review
    app = QApplication.instance() or QApplication([])
    seen = {}

    def exec_(dialog):
        dialog.show()
        ids = [f.figure_id for f in dialog.figures]
        assert ids == ["Fig. 1", "Fig. 4", "Fig. 1", "Fig. 4"], ids               # two papers, the same ids
        assert len({dialog.key(f) for f in dialog.figures}) == 4
        app.processEvents()
        assert dialog.stack.currentWidget() is dialog.overview_page               # every figure on its card
        assert len(dialog.undecided()) == 4
        heads = [h.findChild(QLabel).text() for h in dialog._paper_heads]
        assert [t.split(" · ")[0] for t in heads] == ["Paper 1 of 2", "Paper 2 of 2"], heads
        assert "Smith2001" in heads[0] and "Jones2002" in heads[1]
        assert all(not h.skip_button.isHidden() and h.skip_button.isEnabled() for h in dialog._paper_heads)
        a1, a4, b1, b4 = dialog.figures
        dialog.cards[dialog.key(a4)].skip_button.click()                          # a card's own Skip
        assert dialog.state(a4) == "skipped" and len(dialog.undecided()) == 3
        dialog._paper_heads[1].skip_button.click()                                # all of paper 2
        app.processEvents()
        assert dialog.state(b1) == dialog.state(b4) == "skipped"
        dialog.cards[dialog.key(b1)].button.click()                               # Digitize brings one back
        app.processEvents()
        dialog.show_overview()
        assert dialog.state(b4) == "skipped" and dialog.state(b1) != "skipped", (dialog.state(b4), dialog.state(b1))
        assert dialog.undecided() == [a1]
        dialog.cards[dialog.key(a1)].button.click()
        app.processEvents()
        dialog.show_overview()
        assert not dialog.undecided()
        first, second = a1, b1
        dialog.open_figure(dialog.key(second))                               # the right paper's figure opens
        assert dialog.current is second and dialog.paper_line.text().startswith("Paper 2 of 2")
        for f, n in ((first, 3), (second, 5)):
            dialog._saved[dialog.key(f)] = _digitized(f.page_image, n)
            dialog.figure_saved_as.emit(dialog.key(f), dialog._saved[dialog.key(f)])
        seen["saved"] = [k for k, _f in dialog.saved_items()]
        dialog.finish()
        return dialog.DialogCode.Accepted

    with tempfile.TemporaryDirectory() as tmp:
        a = _run_folder(Path(tmp) / "a")
        b = _run_folder(Path(tmp) / "b")
        b = b.rename(b.with_name("Jones2002_20261129-130000"))
        main = QWidget()
        main.registry_path, main.status = Path(tmp) / "registry.json", QLabel()
        both = unread_figures.in_run(a) + unread_figures.in_run(b)
        with patch.object(unread_review, "QMessageBox", _Box), \
                patch.object(unread_figures, "in_folder", lambda _f: both), \
                patch.object(figure_dialog.FigureReviewDialog, "exec", exec_):
            added = unread_review.review(main, Path(tmp))
        assert len(seen["saved"]) == 2 and seen["saved"][0] != seen["saved"][1]
        for run, n in ((a, 3), (b, 5)):                                       # each paper's in its own folder
            saved = json.loads((added / run.name / "fig-1.digitized.json").read_text())
            assert sum(len(s["points"]) for s in saved["series"]) == n, (run.name, saved)


def test_a_rebuild_counts_what_its_answers_cost():
    """A rebuild spends nothing, but its results cost what the earlier run paid for them -- the figure suggestions too,
    which a rebuild never asks again (their figures come along): carried as reused, shown as the answers' cost with
    what this run spent beside it."""
    from types import SimpleNamespace
    from parameter_extractor.resume import carry_earlier_usage
    from parameter_extractor.run_context import StageUsage, total_cost
    from parameter_extractor.gui.result_pages import cost_tile
    from parameter_extractor.pricing import format_usd
    with tempfile.TemporaryDirectory() as tmp:
        old = Path(tmp) / "old"
        old.mkdir()
        (old / "run_summary.json").write_text(json.dumps({"usage": [
            {"stage": "chemistry", "model": "m", "cost_usd": 0.05},
            {"stage": "figure_planner", "model": "m", "cost_usd": 0.03},
            {"stage": "figure_planner", "model": "m", "cost_usd": 0.0, "reused": True, "earlier_cost_usd": 0.02}]}))
        usage = [StageUsage(stage="chemistry", model="m", input_tokens=0, output_tokens=0, elapsed_sec=0.0,
                            cost_usd=0.0, reused=True, earlier_cost_usd=0.05)]
        ctx = SimpleNamespace(usage=usage, record_usage=usage.append)
        assert carry_earlier_usage(ctx, old) == 2
        assert total_cost(usage) == 0.0 and abs(total_cost(usage, including_reused=True) - 0.10) < 1e-9
        assert carry_earlier_usage(ctx, old) == 0                       # once: suggestions now in this run's usage
    number, label, _ = cost_tile(0.0, 0.10, format_usd, "rebuild")
    assert number == format_usd(0.10) and f"this rebuild spent {format_usd(0.0)}" in label
    assert cost_tile(0.2, 0.2, format_usd)[1] == "estimated cost"          # a new run: just its cost


def test_the_menu_entry_and_the_queue_link():
    src = (Path(__file__).resolve().parents[1] / "src/parameter_extractor/gui/main_window.py").read_text()
    assert "Review a run's unread figures…" in src and "href='unread'" in src
    from parameter_extractor.gui.multi_runs import again_words         # the rebuild after it says it costs nothing
    assert "nothing is sent to the model and it costs nothing" in again_words(3, True)
    assert "only the steps that didn't finish are asked (and billed)" in again_words(3, False)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All unread-figure tests passed.")
