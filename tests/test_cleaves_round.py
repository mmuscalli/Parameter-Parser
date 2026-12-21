"""
Offline tests from a Cleaves2008 run: values the paper calculated (calculated_ columns), rows with
products but no starting composition, scientific notation on table images, "Replace whole column with value" and
Ctrl+Z in the Flagged values window, a row's table / figure for any of its cells, and "Find similar points" clicked
outside a plot frame (it crashed).

Run with: python tests/test_cleaves_round.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from parameter_extractor import api_client, corrections as corr, flag_targets as ft, packs, run_folder  # noqa: E402
from parameter_extractor.pipeline import run_pipeline, starting_composition_flags  # noqa: E402
from test_pipeline_offline import PDF, _config, _have_inputs, _replay_send  # noqa: E402

RIGGI = Path(__file__).resolve().parents[2] / "Paper Files" / "Test Paper List" / "Riggi2023.pdf"
CLEAVES = Path(__file__).resolve().parents[2] / "Paper Files" / "Paper Lists" / "cleaves2008.pdf"


def test_values_the_paper_calculated():
    """Cleaves2008 Table 1 'Calculated equilibrium concentrations': `calc` puts a value in calculated_<name>_<phase>_
    <measure>, known wherever the measured / starting column is, in its own block, out of the peptide totals."""
    from parameter_extractor import variable_categories as vc
    from parameter_extractor.column_order import ColumnOrder
    from parameter_extractor.ingestion.flatten_to_template import column_for_solute, species_alias_name
    from parameter_extractor.registry import VariableRegistry
    from parameter_extractor.schemas.chemistry import ChemistryExtraction, SoluteEntry
    packs.activate("prebiotic_chemistry")
    reg = VariableRegistry(None, pack="prebiotic_chemistry")
    e = SoluteEntry.model_validate({"nm": "Gly-Gly", "r": "sampled", "ph": "aq", "v": 7e-14, "u": "M", "mM": 7e-11,
                                    "calc": True, "q": "", "src": "", "c": "high"})
    assert column_for_solute(e, reg) == "calculated_Gly-Gly_aq_mM" and e.variable == "Gly-Gly calc"
    assert species_alias_name(e) == "calculated Gly-Gly"
    assert reg.is_known_column("calculated_Gly_aq_mM") and not reg.is_known_column("calculated_Zz9_aq_mM")
    assert vc.for_source("species", "calculated") == "calculated_values"
    assert ColumnOrder(packs.current()).category_of("calculated_Gly-Gly_aq_mM") == "calculated_values"
    # a table column marked calc: every cell of it
    chem = ChemistryExtraction.model_validate({"paper_id": "x", "tables": [{"src": "Table 1", "c": "high", "cols": [
        {"nm": "Gly-Gly", "r": "sampled", "ph": "aq", "u": "M", "lbl": "Gly2", "calc": True}],
        "rows": [{"set": "S", "sample": "a", "row": "25 C", "v": ["7e-14"]}]}]})
    assert [s.calculated for s in chem.solutes] == [True]
    from parameter_extractor.calculators.peptide_totals import fill_total_peptide_yield
    from parameter_extractor.schemas.row_schema import ExtractedRow
    row = ExtractedRow(full_id="001001001", set_id="001001", sample_id="001", set_type="Independent", entry_number=1,
                       paper_title="t", authors=[], year_published=2008, journal_published="j", experiment_type="Batch",
                       solution_type="Wet", extra={"calculated_Gly-Gly_aq_%yield": 5.0})
    fill_total_peptide_yield([row])
    assert "total_sampled_peptides_yield" not in row.extra                    # calculated values aren't measured totals


def test_products_without_a_starting_composition():
    from parameter_extractor.schemas.row_schema import ExtractedRow
    base = dict(set_type="Independent", paper_title="t", authors=[], year_published=2008, journal_published="j",
                experiment_type="Batch", solution_type="Wet")
    rows = [ExtractedRow(full_id=f"00100{s}00{i}", set_id=f"00100{s}", sample_id=f"00{i}", entry_number=i, **base,
                         extra={"data_location": loc, "sampled_Gly-Gly_aq_%yield": 1.0, **extra})
            for s, loc, extra in (("1", "Figure. 2", {}), ("2", "Table. 1", {"initial_Gly_aq_mM": 100.0}))
            for i in (1, 2)]
    flags = starting_composition_flags(rows)
    assert len(flags) == 1 and flags[0].message.startswith("Figure 2: 2 row(s)") and "001001001" in flags[0].message
    obs = [{"full_id": r.full_id, "set_id": r.set_id, "column": "sampled_Gly-Gly_aq_%yield", "value": "1.0"}
           for r in rows]
    cells, precise = ft.located(flags[0], ft.Index(obs))                     # placed on the rows it lists
    assert precise and {f for f, _c in cells} == {"001001001", "001001002"}


def test_scientific_notation_on_table_images():
    from parameter_extractor.ingestion.table_locate import Word, locate, numbers_in
    values = numbers_in("25°C, 3×10-4 M 3e-4")                              # one number each, not 3, 10, -4
    assert len(values) == 3 and all(abs(v - 3e-4) < 1e-12 for v in values[:2]) and values[2] == 25.0
    assert numbers_in("10-9 M")[0] == 1e-9 and numbers_in("1.2 x 10^-3") == [0.0012]
    # a subscript after a bracket isn't a number, and 0 isn't 'equal' to a tiny value (every Table 1 cell was boxed
    # for '[Gly]0 3×10-4 M' -- 2026-11-12)
    from parameter_extractor.ingestion.table_locate import _same
    assert numbers_in("[Gly]0 3×10-4 M") == [numbers_in("3e-4")[0]] and not _same(0.0, 7e-14)
    w = lambda t, x, y=100: Word(t, (x, y, x + 30, y + 20))                    # noqa: E731
    words = [w("3×10", 60), w("−4", 92, 95), w("M", 130), w("7×10−14", 300),       # a raised exponent; one word
             w("3", 500, 200), w("×", 512, 200), w("10−4", 524, 200), w("5×10−14", 300, 200)]
    boxes, _ = locate(words, "7e-11", "25°C, 3×10-4 M 7e-14")
    assert set(boxes) == {(300, 100, 330, 120), (60, 95, 122, 120)}          # the value and its row label
    boxes, _ = locate(words, "5e-11", "25°C, 3×10-4 M 5e-14")
    assert boxes == [(300, 200, 330, 220)]


def test_log_valued_axes_get_their_own_column():
    """Cleaves2008 Fig. 2 ('Log % yield'): plotted logarithms go in '<name>_log10_<unit>' as plotted (their own
    column; converting is left to the user) -- from the plan's `log_values`, the axis title, or the digitizer's box;
    a unit multiplier becomes an offset; not counted as yields; known with the yield column; unit 'log10(%)'."""
    from types import SimpleNamespace as N
    from parameter_extractor.ingestion.figure_rows import build_figure_rows
    from parameter_extractor.ingestion.flatten_to_template import log_base, row_to_template_dict, with_log
    from parameter_extractor.ingestion.observations import observed_unit, unit_for_column
    from parameter_extractor.registry import VariableRegistry
    from parameter_extractor.schemas.figures import (AxisCalibration, AxisVariable, CalibrationPoint, DigitizedFigure,
                                                     DigitizedPanel, DigitizedPoint, DigitizedSeries)
    from parameter_extractor.schemas.methodology import empty_methodology
    from parameter_extractor.schemas.paper_metadata import PaperMetadata
    title = lambda label, **k: N(label=label, log_values=k.get("plan", False), log_values_set=k.get("user"))  # noqa
    assert log_base(title("Log % yield or log % recovery")) == "log10" and log_base(title("ln k")) == "ln"
    assert log_base(title("Yield (%) (log scale)")) == "" and log_base(title("% yield")) == ""
    assert log_base(title("Q", plan=True)) == "log10" and log_base(title("Log % yield", user=False)) == ""
    assert with_log("sampled_Gly-Gly_aq_%yield") == "sampled_Gly-Gly_aq_log10_%yield"
    packs.activate("prebiotic_chemistry")
    reg = VariableRegistry(None, pack="prebiotic_chemistry")
    assert reg.is_known_column("sampled_Gly-Gly_aq_log10_%yield")
    assert unit_for_column("sampled_Gly-Gly_aq_log10_%yield") == "%"           # conversions: the column's unit
    assert observed_unit("sampled_Gly-Gly_aq_log10_%yield") == "log10(%)"      # the observations file says what it is
    cal = lambda a, b, lo, hi: AxisCalibration(p1=CalibrationPoint(px=a[0], py=a[1], value=lo),  # noqa: E731
                                               p2=CalibrationPoint(px=b[0], py=b[1], value=hi))
    panel = DigitizedPanel(x_cal=cal((0, 100), (100, 100), 0, 10), y_cal=cal((0, 100), (0, 0), -3, 2),
                           x=AxisVariable(label="time (h)", column="duration_hr"),
                           y=AxisVariable(label="Log % yield", column="sampled_Gly-Gly_aq_%yield"))
    conc = DigitizedPanel(x_cal=cal((0, 100), (100, 100), 0, 10), y_cal=cal((0, 100), (0, 0), -3, 2),
                          x=AxisVariable(label="time (h)", column="duration_hr"),
                          y=AxisVariable(label="Gly2 (M)", column="sampled_Gly-Gly_aq_mM", multiplier=1000,
                                         log_values=True))
    fig = DigitizedFigure(figure_id="Fig. 2", number=2, page=5, caption="c", render_scale=1.0, page_image="",
                          panels=[panel, conc], series=[
                              DigitizedSeries(label="gly2", points=[DigitizedPoint(px=20, py=20)]),
                              DigitizedSeries(label="gly2 conc", panel=1, points=[DigitizedPoint(px=20, py=20)])])
    meta = PaperMetadata(paper_id="p", paper_title="t", authors=["A"], year_published=2008, journal_published="j")
    rows, problems, _ = build_figure_rows([fig], meta, empty_methodology("p"), "001", 1, 1, registry=reg)
    a, b = (row_to_template_dict(r) for r in rows)
    assert a.get("sampled_Gly-Gly_aq_log10_%yield") == 1.0 and "sampled_Gly-Gly_aq_%yield" not in a
    assert b.get("sampled_Gly-Gly_aq_log10_mM") == 4.0                         # log10 of M + 3 = log10 of mM
    from parameter_extractor.calculators.peptide_totals import fill_total_peptide_yield
    fill_total_peptide_yield(rows)
    assert "total_sampled_peptides_yield" not in row_to_template_dict(rows[0])


def _fig(rows_by_x, series):
    from parameter_extractor.schemas.figures import (AxisCalibration, AxisVariable, CalibrationPoint, DigitizedFigure,
                                                     DigitizedPanel, DigitizedPoint, DigitizedSeries)
    cal = lambda a, b, lo, hi: AxisCalibration(p1=CalibrationPoint(px=a[0], py=a[1], value=lo),  # noqa: E731
                                               p2=CalibrationPoint(px=b[0], py=b[1], value=hi))
    panel = DigitizedPanel(name="(A)", x_cal=cal((0, 100), (300, 100), 0, 300), y_cal=cal((0, 100), (0, 0), 0, 10),
                           x=AxisVariable(label="T (°C)", column="initial_temperature_C"),
                           y=AxisVariable(label="% yield", column="sampled_Gly-Gly_aq_%yield"))
    return DigitizedFigure(figure_id="Fig. 2", number=2, page=5, caption="c", render_scale=1.0, page_image="",
                           rows_by_x=rows_by_x, panels=[panel], series=[
                               DigitizedSeries(label=label, y_column=col, points=[DigitizedPoint(px=x, py=y) for x, y in pts])
                               for label, col, pts in series])


def test_one_row_per_x_value():
    """Cleaves2008 Fig. 2: each temperature its own experiment, the series its products -- one row per x value with
    each series in its own column (points a few pixels apart in x are the same experiment); off: one row per point.
    A value waiting in the review moves to the merged row; two points of one series at one x are reported."""
    from parameter_extractor.ingestion.figure_rows import build_figure_rows
    from parameter_extractor.ingestion.flatten_to_template import row_to_template_dict
    from parameter_extractor.registry import VariableRegistry
    from parameter_extractor.schemas.methodology import empty_methodology
    from parameter_extractor.schemas.paper_metadata import PaperMetadata
    packs.activate("prebiotic_chemistry")
    meta = PaperMetadata(paper_id="p", paper_title="t", authors=["A"], year_published=2008, journal_published="j")
    series = [("DKP", "sampled_cyclo_Gly-Gly_aq_%yield", [(150, 80), (201, 60)]),
              ("gly2", "sampled_Gly-Gly_aq_%yield", [(148, 90), (200, 70), (250, 50)]),
              ("zz new", "sampled_Zz9_aq_%yield", [(152, 95)])]                     # a new compound: reviewed
    build = lambda fig: build_figure_rows([fig], meta, empty_methodology("p"), "001", 4, 10,  # noqa: E731
                                          registry=VariableRegistry(None, pack="prebiotic_chemistry"))
    rows, problems, new_vars = build(_fig(False, series))
    assert len(rows) == 6 and not problems
    rows, problems, new_vars = build(_fig(True, series))
    assert [r.full_id for r in rows] == ["001004001", "001004002", "001004003"] and not problems
    first = row_to_template_dict(rows[0])
    assert first["sampled_cyclo_Gly-Gly_aq_%yield"] == 2.0 and first["sampled_Gly-Gly_aq_%yield"] == 1.0
    assert abs(first["initial_temperature_C"] - 150.0) < 0.01                    # the points' average x
    assert [r.entry_number for r in rows] == [10, 11, 12] and all(r.set_type == "Independent" for r in rows)
    assert "one row per x value" in rows[0].source_notes and "series 'DKP'" in rows[0].source_notes
    assert [v.row_ids for v in new_vars if v.kind == "figure_axis"] == [["001004001"]]   # moved to the merged row
    _rows, problems, _nv = build(_fig(True, [("gly2", "sampled_Gly-Gly_aq_%yield", [(148, 90), (150, 40)])]))
    assert len(problems) == 1 and "series 'gly2' has two points here" in problems[0]


def test_a_failure_while_building_the_dataset_ends_the_run():
    """A run stayed on 'Step 10 of 10' until force-closed: an unexpected error while building the dataset now
    ends the run (recorded, figures kept, the window usable again)."""
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from parameter_extractor.gui import main_window
    with tempfile.TemporaryDirectory() as tmp:
        w = main_window.MainWindow()
        failed = []
        ex = SimpleNamespace(ctx=SimpleNamespace(run_dir=Path(tmp), on_progress=None))

        def boom(*a, **k):
            raise RuntimeError("something unexpected")
        with patch.object(main_window, "finish", boom), patch.object(w, "_on_failed", failed.append):
            w._finish(ex, [], [])                                                   # no exception escapes
        assert failed and "bug in the app" in failed[0] and "something unexpected" in failed[0]
        assert QApplication.overrideCursor() is None                                # the busy cursor is gone
        w.close()


def _window(tmp):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui.flagged_values import FlaggedValuesWindow
    with patch.object(api_client, "_send", _replay_send):
        result = run_pipeline(PDF, _config(Path(tmp)))
    return app, result, FlaggedValuesWindow(run_folder.load_result(result.run_dir))


def test_replace_a_whole_column_and_undo():
    if not _have_inputs():
        return
    with tempfile.TemporaryDirectory() as tmp:
        app, result, w = _window(tmp)
        column = "vessel_material"
        before = {r["full_id"]: r.get(column, "") for r in w.rows}
        n = w.replace_column(column, "glass flask")
        assert n == sum(v != "glass flask" for v in before.values())
        assert all(r.get(column) == "glass flask" for r in w.rows)
        assert len(corr.load(result.run_dir)) == n and "Ctrl+Z" in w.note_label.text()
        assert w.replace_column(column, "glass flask") == 0                  # nothing left to change
        assert w.undo() and not corr.load(result.run_dir)                    # back as extracted
        assert {r["full_id"]: r.get(column, "") for r in w.rows} == before
        # undo after several steps goes back one step at a time
        fid = w.rows[0]["full_id"]
        w.change_cells([(fid, "initial_temperature_C", w.rows[0]["initial_temperature_C"])], "70")
        w.change_cells([(fid, "initial_temperature_C", "70.0")], "75")
        assert corr.load(result.run_dir)[(fid, "initial_temperature_C")].value == "75.0"
        w.undo()
        assert corr.load(result.run_dir)[(fid, "initial_temperature_C")].value == "70.0"
        w.undo()
        assert not corr.load(result.run_dir) and not w.undo()
        w.close()
        app.processEvents()


def test_any_cell_of_a_row_shows_its_table():
    if not _have_inputs():
        return
    with tempfile.TemporaryDirectory() as tmp:
        app, result, w = _window(tmp)
        fid = next(f for f, _c in w.cell_flags if w._row_place(f)[0])          # a row with a flagged value from a table
        path, caption, entry = w._image_for(None, (fid, "full_id"))           # its id cell: no value, no location
        assert path and "this row's source" in caption
        w.close()
        app.processEvents()


def test_find_similar_points_outside_a_frame():
    """'Find similar points' clicked where no plot frame was found used a method that no longer existed."""
    if not RIGGI.is_file():
        print(f"SKIP: needs {RIGGI}")
        return
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from test_auto_points import _editor
    with tempfile.TemporaryDirectory() as tmp:
        ed = _editor(RIGGI, "3", tmp)
        ed.add_series()
        assert isinstance(ed.find_points_like(3.0, 3.0), int)                  # the page corner: outside every frame
        # a plan saying each x value is one experiment ticks 'One row per x value'
        from parameter_extractor.schemas.figures import AxisVariable, FigurePlan, PlannedPanel
        assert not ed.rows_by_x_box.isChecked()
        ed.apply_plan(FigurePlan(figure_id="Fig. 3", is_data_plot=True, plot_kind="scatter", rows_by_x=True,
                                 duplicates_tabulated_data=False, panels=[PlannedPanel(
                                     name="main", x=AxisVariable(label="T", column=None),
                                     y=AxisVariable(label="y", column=None), series=[])]))
        assert ed.fig.rows_by_x and ed.rows_by_x_box.isChecked()


def test_cleaves_figure_2_markers_in_their_series():
    """Cleaves2008 Fig. 2: 8-px filled diamonds with error bars were taken for filled circles
    (gly2 got the glycine points) and two were missed (a 3-px error bar kept them 'a line'); the gly4 square on top
    of a gly2 circle was a circle; panel C's x axis ('1' '00') didn't calibrate. Now every marker in its series."""
    if not CLEAVES.is_file():
        print(f"SKIP: needs {CLEAVES}")
        return
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from test_auto_points import _editor
    from parameter_extractor.schemas.figures import AxisVariable, FigurePlan, PlannedPanel, PlannedSeries
    T = [100.0, 150.0, 200.0, 250.0]
    log_y = [-3.0, -2.0, -1.0, 0.0, 1.0, 2.0]
    s = lambda label, marker: PlannedSeries(label=label, marker=marker)               # noqa: E731
    panel = lambda name, y, series: PlannedPanel(                                       # noqa: E731
        name=name, x=AxisVariable(label="T (°C)", column="initial_temperature_C", tick_labels=T),
        y=AxisVariable(label=y[0], column=None, tick_labels=y[1]), series=series)
    plan = FigurePlan(figure_id="Fig. 2", is_data_plot=True, plot_kind="scatter", duplicates_tabulated_data=False,
                      rows_by_x=True, panels=[
                          panel("(A)", ("log (% yield / recovery)", log_y), [
                              s("glycine", "filled diamond with error bars"), s("DKP", "open circle"),
                              s("gly2", "filled circle"), s("gly3", "filled triangle"), s("gly4", "filled square")]),
                          panel("(B)", ("log (% yield / recovery)", log_y), [
                              s("glycine", "filled diamond with error bars"), s("DKP", "open circle"),
                              s("gly2", "filled circle")]),
                          panel("(C)", ("% Recovery", [0.0, 20.0, 40.0, 60.0, 80.0, 100.0]), [
                              s("glycine", "filled diamond with error bars")])])
    with tempfile.TemporaryDirectory() as tmp:
        ed = _editor(CLEAVES, "2", tmp)
        ed.auto_axes_box.setChecked(True)
        ed.auto_points_box.setChecked(True)
        try:
            ed.apply_plan(plan)
        finally:
            ed.auto_axes_box.setChecked(False)
            ed.auto_points_box.setChecked(False)
        assert all(p.x_cal.complete() and p.y_cal.complete() for p in ed.fig.panels), ed.auto_status.text()
        # (labels repeated across panels carry their panel: 'DKP (A)', 'DKP (B)')
        counts = {(ed.fig.panels[x.panel].name, x.label.split(" [")[0].replace(f" {ed.fig.panels[x.panel].name}", "")):
                  len(x.points) for x in ed.fig.series}
        assert counts == {("(A)", "glycine"): 4, ("(A)", "DKP"): 3, ("(A)", "gly2"): 2, ("(A)", "gly3"): 1,
                          ("(A)", "gly4"): 1, ("(B)", "glycine"): 4, ("(B)", "DKP"): 2, ("(B)", "gly2"): 3,
                          ("(C)", "glycine"): 4}, (counts, ed.points_status.text())
        assert ed.fig.rows_by_x


def test_cleaves_figure_3_legend_in_the_caption():
    """Cleaves2008 Fig. 3 in the plot digitizer: its x axis calibrated from its numbers (no column named: it was taken
    for categories), the legend written in its caption ('♦=glycine; ○=DKP; ●=gly2; ▲=gly3 ...', the symbols off the
    text's line) read into series with the markers each symbol describes (open circles drawn as rings over a white
    disc are open), entries sharing a symbol left without points, and the Legend tool on a caption entry."""
    if not CLEAVES.is_file():
        print(f"SKIP: needs {CLEAVES}"); return
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from parameter_extractor.digitizing.auto_figure import figure_for
    from parameter_extractor.digitizing.calibration import read_values
    from parameter_extractor.gui.digitizer import DigitizerWidget
    from parameter_extractor.ingestion.figure_finder import find_figures
    with tempfile.TemporaryDirectory() as tmp:
        cand = next(c for c in find_figures(str(CLEAVES), Path(tmp)) if c.tag == "3")
        assert [(d, n) for *_b, d, n in cand.legend] == [
            ("filled diamond", "glycine"), ("open circle", "DKP"), ("filled circle", "gly2"),
            ("filled triangle", "gly3"), ("filled square", "gly4"), ("filled triangle", "gly5"),
            ("filled square", "gly6")], cand.legend
        ed = DigitizerWidget(figure_for(cand), [], plain=True)
        ed.auto_calibrate(use_view=False)
        p = ed.panel
        assert p.x_cal.complete() and {p.x_cal.p1.value, p.x_cal.p2.value} == {0.0, 50.0}, ed.auto_status.text()
        assert ed.caption_list.count() == 7 and "same symbol as gly5" in ed.caption_list.item(3).text()
        assert ed.add_caption_series() == 7
        got = {s.label: len(s.points) for s in ed.fig.series}
        assert got == {"glycine": 4, "DKP": 4, "gly2": 4, "gly3": 0, "gly4": 0, "gly5": 0, "gly6": 0}, got
        times = sorted(round(read_values(p, q.px, q.py)[0]) for q in ed.fig.series[1].points)
        assert times == [15, 20, 30, 50], times
        ed.undo()
        assert not ed.fig.series
        # the Legend tool on the caption's 'DKP' entry; elsewhere in the caption it names nothing
        x0, top, x1, bottom = next(e[:4] for e in ed.fig.legend if e[5] == "DKP")
        ed.set_mode("legend")
        ed._on_canvas_click((x0 + x1) / 2, (top + bottom) / 2, Qt.MouseButton.LeftButton)
        assert ed.series.label == "DKP" and len(ed.preview["found"]) == 4
        assert ed.accept_preview() == 4
        ed._on_canvas_click(x0 - 200, bottom + 40, Qt.MouseButton.LeftButton)
        assert len(ed.fig.series) == 1
        # the strip above the figure: the selected series, how its markers look -- from the legend, else read at its
        # points in the drawing
        assert ed.strip_name.text() == "DKP" and "open circles" in ed.strip_details.text(), ed.strip_details.text()
        ed.series_marker_text.clear()
        ed.redraw()
        assert "open circles, black" in ed.strip_details.text(), ed.strip_details.text()
        # a long name doesn't widen the editor: the strip cuts it
        wide = ed.minimumSizeHint().width()
        ed.add_series("a series name long enough to push the window off the screen " * 4)
        assert ed.minimumSizeHint().width() == wide
        ed._remove_series()
        # Tab / Shift+Tab move through the series wherever the focus is in the editor, not while a cell is edited
        from PySide6.QtGui import QKeyEvent
        ed.add_series("second")
        ed.show()
        ed.similarity_spin.setFocus()
        for _ in range(5):
            QApplication.processEvents()
        tab = lambda: QApplication.sendEvent(QApplication.focusWidget() or ed, QKeyEvent(  # noqa: E731
            QKeyEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier))
        assert QApplication.focusWidget() is not None
        tab()
        assert ed.series_idx == 0 and ed.strip_name.text() == "DKP"
        tab()
        assert ed.series_idx == 1
        assert ed._editing_cell(ed.similarity_spin) is False
        ed.series_list.editItem(ed.series_list.item(1))
        assert ed._editing_cell(ed.series_list.focusWidget() or ed.series_list) is True
        ed.series_list.closePersistentEditor(ed.series_list.item(1))
        ed.select_next_series(-1)
        # 'Like an example' on an open circle: the open ones only (without the page image: the filled ones too)
        from parameter_extractor.digitizing import vectors
        q = ed.fig.series[0].points[0]
        assert len(vectors.similar_markers(ed._image.vectors, q.px, q.py, rgb=ed._image.rgb)) == 4
        assert len(vectors.similar_markers(ed._image.vectors, q.px, q.py)) == 8
        ed.close()


def test_cleaves_find_all_points_makes_the_series():
    """'Find all points' by hand in the plot digitizer, where series have no names describing their markers: each
    kind of marker goes to an empty plainly named series (renamed), then to new ones named from the caption's legend
    where one entry fits, else by their look -- single markers too (gly4-6 at 15 min); one undo step."""
    if not CLEAVES.is_file():
        print(f"SKIP: needs {CLEAVES}"); return
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from parameter_extractor.digitizing.auto_figure import figure_for
    from parameter_extractor.gui.digitizer import DigitizerWidget
    from parameter_extractor.ingestion.figure_finder import find_figures
    with tempfile.TemporaryDirectory() as tmp:
        figs = {c.tag: c for c in find_figures(str(CLEAVES), Path(tmp))}
        ed = DigitizerWidget(figure_for(figs["2"]), [], plain=True)
        ed.auto_calibrate(use_view=False)
        ed.add_series()
        ed.auto_find_points(make_series=True)
        got = {s.label: len(s.points) for s in ed.fig.series}
        assert got["glycine"] == 4 and got["DKP"] == 3 and "Series 1" not in got, got
        assert "Found" in ed.mode_hint.text()
        ed.undo()
        assert [(s.label, len(s.points)) for s in ed.fig.series] == [("Series 1", 0)]
        ed.close()
        ed = DigitizerWidget(figure_for(figs["3"]), [], plain=True)
        ed.auto_calibrate(use_view=False)
        ed.auto_find_points(make_series=True)
        got = {s.label: len(s.points) for s in ed.fig.series}
        assert got.get("gly2") == 4 and sum(got.values()) >= 9 and len(got) >= 4, got
        ed.close()


def test_axis_titles_read_from_the_figure():
    """The plot digitizer names its axes from the titles printed beside them: automatically when the axes are
    calibrated (only names still empty), from the Find tab's 'Read the axis titles', or by clicking each title (the
    y title turned on its side); one undo step each. In a run's digitizer the titles go to the printed titles."""
    if not CLEAVES.is_file():
        print(f"SKIP: needs {CLEAVES}"); return
    from parameter_extractor.digitizing import axis_titles
    if not axis_titles.available():
        print("SKIP: no text recognition"); return
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from parameter_extractor.digitizing.auto_figure import FigureImage, figure_for
    from parameter_extractor.gui.digitizer import DigitizerWidget
    from parameter_extractor.ingestion.figure_finder import find_figures
    left = Qt.MouseButton.LeftButton
    with tempfile.TemporaryDirectory() as tmp:
        figs = {c.tag: c for c in find_figures(str(CLEAVES), Path(tmp))}
        fig3 = figure_for(figs["3"])
        frame = min(FigureImage(fig3).frames, key=lambda f: f.left)
        assert axis_titles.find_titles(fig3, frame) == {"x": "Time (mins)", "y": "log (% yield / recovery)"}
        # Windows' text recognition doesn't read Fig. 2's short x title 'T (°C)' at any enlargement (the axis is
        # then left unnamed, for the user to fill in); the system's reader on macOS does
        x2 = None if sys.platform == "win32" else "T (°C)"
        ed = DigitizerWidget(figure_for(figs["2"]), [], plain=True)
        assert "Axis titles read" in ed.auto_calibrate(use_view=False)
        assert (ed.panel.x.column, ed.panel.y.column) == (x2, "log (% yield / recovery)")
        assert ed.var_widgets["y"][0].currentText() == "log (% yield / recovery)"
        ed.undo()
        assert (ed.panel.x.column, ed.panel.y.column) == (None, None)
        ed.var_widgets["x"][0].setCurrentText("Temperature")      # a name typed is kept by the automatic reading
        ed.read_axis_titles(use_view=False, only_empty=True)
        assert (ed.panel.x.column, ed.panel.y.column) == ("Temperature", "log (% yield / recovery)")
        ed.undo()
        # clicked: the x title's words, then the y title's (running up the side)
        ed.start_click_titles()
        assert ed.canvas.mode == "title_x"
        ed._on_canvas_click(354, 1592, left)
        if x2 is not None:
            assert ed.panel.x.column == x2 and ed.canvas.mode == "title_y", ed.mode_hint.text()
        else:                                          # nothing read there: said so, still waiting for the x title
            assert ed.canvas.mode == "title_x" and "No words read" in ed.mode_hint.text(), ed.mode_hint.text()
            ed.set_mode("title_y")
        ed._on_canvas_click(163, 1400, left)
        assert ed.panel.y.column == "log (% yield / recovery)" and not ed.canvas.mode.startswith("title_")
        ed.start_click_titles()
        ed._on_escape()
        assert not ed.canvas.mode.startswith("title_")
        ed.close()
        ed = DigitizerWidget(figure_for(figs["2"]), [], plain=False)
        ed.auto_calibrate(use_view=False)
        assert ed.panel.y.column is None                 # a run's digitizer: nothing automatic, no column
        assert "Axis titles read" in ed.read_axis_titles(use_view=False)
        assert ed.panel.y.label == "log (% yield / recovery)" and ed.panel.y.column is None
        ed.close()


def test_axis_title_lines_chosen_without_text_recognition():
    """The choice among the lines read beside an axis: the nearest line of words, not tick numbers or a misread one,
    not tick labels set far apart, not the caption; the panel's letter left out; the words of a clicked title."""
    from parameter_extractor.digitizing.axis_titles import _clicked_line, _title_line
    # beneath an x axis at y = 100, 300 px wide: tick numbers, the title, a row of category labels, a caption line
    words = [(10, 110, 30, 124, "0"), (140, 110, 160, 124, "50"), (280, 110, 300, 124, "100"),
             (120, 135, 160, 151, "Time"), (164, 135, 200, 151, "(min)"),
             (0, 160, 40, 174, "quartz"), (120, 160, 160, 174, "calcite"), (250, 160, 290, 174, "pyrite"),
             (0, 190, 30, 204, "Fig."), (34, 190, 40, 204, "3."), (44, 190, 90, 204, "Yields")]
    assert _title_line(words, False, 100, 300) == "Time (min)"
    assert _title_line(words[5:], False, 100, 300) == ""
    assert _title_line([(120, 135, 140, 151, "co"), (150, 135, 160, 151, "10")], False, 100, 300) == ""
    assert _title_line([(120, 135, 140, 151, "pH")], False, 100, 300) == "pH"
    # up the side of a y axis at x = 100, in reading order (bottom to top); tick numbers nearer the axis
    side = [(80, 290, 94, 300, "0.5"), (80, 190, 94, 200, "1.0"),
            (60, 220, 76, 316, "Concentration"), (60, 180, 76, 216, "(mM)")]
    assert _title_line(side, True, 100, 300) == "Concentration (mM)"
    assert _title_line([(120, 135, 136, 151, "(b)"), (140, 135, 160, 151, "Gly"), (164, 135, 200, 151, "(mM)")],
                       False, 100, 300) == "Gly (mM)"
    assert _clicked_line([(120, 135, 160, 151, "Time"), (164, 135, 200, 151, "(min)"),
                          (400, 135, 440, 151, "far")], 170, 140, vertical=False) == "Time (min)"


def test_methods_the_experiments_share_are_filled_in():
    """Cleaves2008: the analysis settings, vessel and solvent were on the text-result rows only. Rows with measured
    results get a shared column's value when every row that states it has the same one -- not rows of calculated
    values, not data from another paper, not when the rows differ; one grouped flag, provenance 'assumed shared'."""
    from parameter_extractor.calculators.shared_values import fill_shared
    from parameter_extractor.column_order import ColumnOrder
    from parameter_extractor.ingestion.flatten_to_template import row_to_template_dict
    from parameter_extractor.schemas.row_schema import CellSource, ExtractedRow
    packs.activate("prebiotic_chemistry")
    base = dict(set_type="Independent", paper_title="t", authors=[], year_published=2008, journal_published="j",
                experiment_type="Flowthrough", solution_type="Wet")
    row = lambda i, extra, **k: ExtractedRow(full_id=f"00100100{i}", set_id="001001", sample_id=f"00{i}",  # noqa
                                             entry_number=i, extra=extra, **base, **k)
    rows = [row(1, {"sampled_Gly-Gly_aq_%yield": 1.0, "analysis_method": "RP-HPLC", "analysis_UV-Vis_cell": "quartz"},
                vessel_material="Hastelloy"),
            row(2, {"sampled_Gly-Gly_aq_%yield": 2.0, "analysis_method": "RP-HPLC", "analysis_UV-Vis_cell": "glass"}),
            row(3, {"sampled_Gly_aq_%yield": 3.0}),                                    # measured, states nothing
            row(4, {"calculated_Gly-Gly_aq_mM": 1e-11}),                               # calculated only
            row(5, {"sampled_Gly_aq_%yield": 4.0}, original_data_reference="Smith 1999")]  # another paper's data
    rows[0].provenance["vessel_material"] = CellSource(origin="experimental conditions", quote="Hastelloy C-22",
                                                       source="Methods")
    from parameter_extractor.calculators.shared_values import selectors
    flags = fill_shared(rows, selectors(packs.current())[0], ColumnOrder(packs.current()))   # the pack's paper-wide fill
    rec = {r.full_id: row_to_template_dict(r) for r in rows}
    assert rec["001001002"]["vessel_material"] == rec["001001003"]["vessel_material"] == "Hastelloy"
    assert rec["001001003"]["analysis_method"] == "RP-HPLC"
    assert not rec["001001003"].get("analysis_UV-Vis_cell")                 # the rows differ: not filled
    assert not rec["001001004"].get("vessel_material") and not rec["001001005"].get("vessel_material")
    assert rows[2].provenance["vessel_material"].confidence == "low"
    assert "assumed shared" in rows[2].provenance["vessel_material"].origin
    assert sum(f.kind == "assumed_shared" for f in flags) == 2                # one per set of rows filled
    assert [f.kind for f in flags if f.kind != "assumed_shared"] == ["method_differs"]   # the cuvettes differ
    assert any("vessel_material = 'Hastelloy'" in f.message and "001001002" in f.message for f in flags)


def test_table_images_without_text_are_read_by_text_recognition():
    """Cleaves2008's Table 1 is drawn as shapes (no text for its values): on macOS and Windows the saved image is read
    by the system's text recognition and the values are boxed from that; '25°C' counts as 25."""
    import sys as _sys
    from PIL import Image, ImageDraw, ImageFont
    from parameter_extractor.ingestion import table_ocr
    from parameter_extractor.ingestion.table_locate import TableWords, Word, locate
    assert Word("25°C", (0, 0, 1, 1)).number == 25.0 and Word("7×10-14", (0, 0, 1, 1)).number == 7e-14
    if not table_ocr.available():
        assert _sys.platform not in ("darwin", "win32"), "the system's text recognition should be available"
        return                                    # other systems: no text recognition, such tables stay unmarked
    with tempfile.TemporaryDirectory() as tmp:
        im = Image.new("RGB", (700, 160), "white")
        font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf" if _sys.platform == "win32"
                                  else "/System/Library/Fonts/Helvetica.ttc", 32)
        d = ImageDraw.Draw(im)
        d.text((20, 20), "25°C", fill="black", font=font)
        d.text((300, 20), "300°C", fill="black", font=font)
        d.text((20, 90), "5×10-34", fill="black", font=font)
        d.text((300, 90), "4×10-46", fill="black", font=font)
        path = Path(tmp) / "table-1.png"
        im.save(path)
        words = TableWords(None, {"table_id": "Table 1", "image": str(path)})   # no PDF, no position: the image
        assert words.how == "text recognition on the image" and not words.problem
        boxes, _how = locate(words.words, "5e-31", "25°C, 3×10-4 M 5e-34")   # the value converted, its quote
        assert any(b[1] > 60 for b in boxes)                                  # the 5×10-34 cell (and its row label)
        assert locate(words.words, "300.0", "300°C")[0]


def test_rows_say_whether_their_results_are_measured_or_calculated():
    """result_basis per row (Cleaves2008 Table 1 is a model's equilibrium values): 'measured' for sampled_
    results, 'calculated' for calculated_ ones or a set described as calculated -- whose sampled_ values then move to
    calculated_ columns (flagged); nothing on a row without results."""
    from parameter_extractor.calculators.result_basis import apply_result_basis, says_calculated
    from parameter_extractor.ingestion.flatten_to_template import row_to_template_dict
    from parameter_extractor.schemas.row_schema import ExtractedRow
    assert says_calculated("Calculated equilibrium peptide concentrations, 25/300 C")
    assert says_calculated("Table 1 Calculated equilibrium concentrations (M)")
    assert not says_calculated("Yields calculated from the HPLC peak areas")       # a measured yield, worked out
    base = dict(set_type="Independent", paper_title="t", authors=[], year_published=2008, journal_published="j",
                experiment_type="Batch", solution_type="Wet")
    row = lambda sid, i, extra, **k: ExtractedRow(full_id=f"{sid}00{i}", set_id=sid, sample_id=f"00{i}",  # noqa
                                                  entry_number=i, extra=extra, **base, **k)
    rows = [row("001001", 1, {"sampled_Gly-Gly_aq_%yield": 2.0}),
            row("001002", 1, {"calculated_Gly-Gly_aq_mM": 7e-11}),
            row("001003", 1, {"sampled_Gly-Gly_aq_mM": 5e-11, "data_location": "Table. 1"}),
            row("001004", 1, {"initial_Gly_aq_mM": 100.0})]
    flags = apply_result_basis(rows, ["glycine 0.1 M, 20 min", "model", "Gly at 25 C"],
                               {"Table. 1": "Table 1 Calculated equilibrium concentrations (M)"})
    basis = [r.extra.get("result_basis") for r in rows]
    assert basis == ["measured", "calculated", "calculated", None]
    third = row_to_template_dict(rows[2])
    assert third.get("calculated_Gly-Gly_aq_mM") == 5e-11 and "sampled_Gly-Gly_aq_mM" not in third   # moved
    assert len(flags) == 1 and "moved to calculated_ columns" in flags[0].message and "001003001" in flags[0].message
    assert rows[0].provenance["result_basis"].origin == "calculated"


def test_figure_concentrations_per_panel_and_lost_superscripts():
    """Cleaves2008 Fig. 2: the caption's '(A) 10 − 1 M, (B) 10 − 2 M, (C) 10 − 3 M' came back as '10-1 M'
    (superscripts lost in the PDF's text) with series labels repeated across panels -- no glycine reached the rows. Now:
    '10-n M' read as 10^-n M (noted), each concentration only in its panel (`panel`, else 'panel (A)' in its source),
    repeated labels get their panel, and a point far outside its axes' range is reported."""
    from parameter_extractor.digitizing.auto_figure import apply_plan, concentration_value
    from parameter_extractor.ingestion.figure_rows import build_figure_rows
    from parameter_extractor.ingestion.flatten_to_template import row_to_template_dict
    from parameter_extractor.registry import VariableRegistry
    from parameter_extractor.schemas.figures import (AxisCalibration, AxisVariable, CalibrationPoint, ConcentrationFound,
                                                     DigitizedFigure, DigitizedPoint, FigurePlan, PlannedPanel,
                                                     PlannedSeries)
    from parameter_extractor.schemas.methodology import empty_methodology
    from parameter_extractor.schemas.paper_metadata import PaperMetadata
    from parameter_extractor.units import parse_quantity
    assert parse_quantity("10^-1 M") == (0.1, "M") and parse_quantity("1e-3 M") == (0.001, "M")
    assert parse_quantity("10-1 M") is None                                  # alone: refused, as ever
    conv, note = concentration_value("10-2 M")
    assert abs(conv.value - 10.0) < 1e-9 and "read as 10^-2" in note
    packs.activate("prebiotic_chemistry")
    x = AxisVariable(label="T", column="initial_temperature_C")
    y = AxisVariable(label="% yield", column="sampled_Gly-Gly_aq_%yield")
    plan = FigurePlan(figure_id="Fig. 2", is_data_plot=True, plot_kind="scatter", duplicates_tabulated_data=False,
                      panels=[PlannedPanel(name="(A)", x=x, y=y, series=[PlannedSeries(label="DKP"), PlannedSeries(label="gly4")]),
                              PlannedPanel(name="(B)", x=x, y=y, series=[PlannedSeries(label="DKP")])],
                      concentrations=[ConcentrationFound(species="Gly", value="10-1 M", series=["DKP", "gly4"],
                                                         source="caption: panel (A) initial glycine"),
                                      ConcentrationFound(species="Gly", value="10^-2 M", panel="(B)")])
    fig = DigitizedFigure(figure_id="Fig. 2", number=2, page=5, caption="c", render_scale=1.0, page_image="")
    assert apply_plan(fig, plan)
    got = {s.label: [(sp.name, sp.concentration_mM) for sp in s.initial_species] for s in fig.series}
    assert got == {"DKP (A)": [("Gly", 100.0)], "gly4": [("Gly", 100.0)], "DKP (B)": [("Gly", 10.0)]}, got
    assert any("read as 10^-1" in n for n in fig.plan_notes)
    cal = lambda a, b, lo, hi: AxisCalibration(p1=CalibrationPoint(px=a[0], py=a[1], value=lo),  # noqa: E731
                                               p2=CalibrationPoint(px=b[0], py=b[1], value=hi))
    for p in fig.panels:
        p.x_cal, p.y_cal = cal((0, 100), (100, 100), 100, 250), cal((0, 100), (0, 0), 0, 10)
    fig.series[0].points = [DigitizedPoint(px=50, py=50)]
    fig.series[2].points = [DigitizedPoint(px=400, py=50)]                   # far beyond its x axis
    meta = PaperMetadata(paper_id="p", paper_title="t", authors=["A"], year_published=2008, journal_published="j")
    rows, problems, _ = build_figure_rows([fig], meta, empty_methodology("p"), "001", 1, 1,
                                          registry=VariableRegistry(None, pack="prebiotic_chemistry"))
    assert [row_to_template_dict(r)["initial_Gly_aq_mM"] for r in rows] == [100.0, 10.0]
    assert any("far outside the x axis range" in p and "DKP (B)" in p for p in problems)
    assert sum("read as 10^-1" in p for p in problems) == 1                   # reported once


def test_fill_in_within_groups_related_columns_and_conflicts():
    """The fill-in rules: within an experiment set / figure when its rows agree; across the paper
    when every row agrees, else a 'differs' flag and nothing filled; related columns (sampled = initial temperature)
    when every row giving both has them equal -- never over a stated value, measured rows only."""
    from parameter_extractor.calculators.shared_values import fill_in
    from parameter_extractor.column_order import ColumnOrder
    from parameter_extractor.ingestion.flatten_to_template import row_to_template_dict
    from parameter_extractor.schemas.row_schema import ExtractedRow
    packs.activate("prebiotic_chemistry")
    base = dict(set_type="Independent", paper_title="t", authors=[], year_published=2008, journal_published="j",
                experiment_type="Batch", solution_type="Wet")
    row = lambda sid, i, extra, **k: ExtractedRow(full_id=f"{sid}00{i}", set_id=sid, sample_id=f"00{i}",  # noqa
                                                  entry_number=i, extra={"sampled_Gly_aq_%yield": 1.0, **extra},
                                                  **base, **k)
    rows = [row("001001", 1, {"data_location": "Figure. 2", "flow_rate_mL_min": 2.0}, vessel_material="glass",
                initial_temperature_C=100.0, sampled_temperature_C=100.0),
            row("001001", 2, {"data_location": "Figure. 2"}, vessel_material="glass", initial_temperature_C=150.0,
                sampled_temperature_C=150.0),
            row("001001", 3, {"data_location": "Figure. 2"}, initial_temperature_C=200.0),       # states neither
            row("001002", 1, {"data_location": "Table. 1", "flow_rate_mL_min": 5.0}, vessel_material="quartz",
                initial_temperature_C=50.0),
            row("001002", 2, {"data_location": "Table. 1"}, initial_temperature_C=60.0,
                sampled_temperature_C=61.0)]                                                     # differs: kept
    m = packs.current().manifest
    from parameter_extractor.calculators.shared_values import selectors
    shared, group = selectors(packs.current())               # the pack's fill settings (Structure tab)
    flags = fill_in(rows, shared, group, m.column_pairs, ColumnOrder(packs.current()))
    rec = [row_to_template_dict(r) for r in rows]
    assert rec[2]["flow_rate_mL_min"] == 2.0 and rec[4]["flow_rate_mL_min"] == 5.0          # within each set
    assert rec[2]["vessel_material"] == "glass" and rec[4]["vessel_material"] == "quartz"   # set, not the paper
    assert rec[4]["sampled_temperature_C"] == 61.0                                         # stated: never replaced
    # related columns: rows 1-2 give both and equal, row 5 gives both and differs -> the pair isn't trusted
    assert rec[2].get("sampled_temperature_C") is None
    rows[4].sampled_temperature_C = None
    rows2 = [r.model_copy(deep=True) for r in rows]
    rows2[4].sampled_temperature_C = None
    fill_in(rows2, None, None, m.column_pairs, ColumnOrder(packs.current()))
    rec2 = [row_to_template_dict(r) for r in rows2]
    assert rec2[2]["sampled_temperature_C"] == 200.0 and rec2[4]["sampled_temperature_C"] == 60.0
    assert "assumed shared (related column)" in rows2[2].provenance["sampled_temperature_C"].origin
    assert any(f.kind == "assumed_shared" and "same experiment set or figure" in f.message for f in flags)
    # across the paper, disagreeing rows: nothing filled, a 'differs' flag naming the rows without a value
    rows3 = [row("001003", 1, {}, vessel_material="glass"), row("001004", 1, {}, vessel_material="quartz"),
             row("001005", 1, {})]
    flags3 = fill_in(rows3, shared, None, (), ColumnOrder(packs.current()))
    assert row_to_template_dict(rows3[2]).get("vessel_material") is None
    assert any(f.kind == "method_differs" and "vessel_material" in f.message and "001005001" in f.message
               for f in flags3)


def test_values_listed_for_a_set_go_to_the_rows_their_labels_name():
    """Cleaves2008: '99.9% ... from 100°C, 150°C, 200°C and 250°C' came back as four set-wide temperatures,
    so every row got 100 °C. Each value now goes to the row whose label names it (only when each matches exactly one
    row); a row whose label names another temperature than its value is flagged."""
    from parameter_extractor.calculators.label_values import label_mismatches
    from parameter_extractor.schemas.row_schema import ExtractedRow
    from parameter_extractor.schemas.structure_plan import StructurePlan
    from parameter_extractor.stages.optional import load_specs, optional_values
    packs.activate("prebiotic_chemistry")
    spec = load_specs()["experimental_conditions"]
    plan = StructurePlan.model_validate({"paper_id": "p", "n_rows": 4, "experiment_sets": [{
        "set_label": "T series", "set_type": "Independent", "varies": "temperature", "src": "Results",
        "samples": [{"sample_label": f"{t} C, 20 min"} for t in (100, 150, 200, 250)]}]})
    _, Result = spec.models()
    v = lambda t: {"col": "initial_temperature_C", "v": t, "u": "°C", "q": "from 100°C, 150°C, 200°C and 250°C",  # noqa
                   "src": "Results", "c": "high"}
    res = Result.model_validate({"rows": [{"set": "T series", "sample": "", "values": [v(t) for t in (100, 150, 200, 250)]}]})
    got = {k[1]: x.value for k, x in optional_values(spec, res, plan).items() if k[2] == "initial_temperature_C"}
    assert got == {"100 C, 20 min": 100.0, "150 C, 20 min": 150.0, "200 C, 20 min": 200.0, "250 C, 20 min": 250.0}
    # not one row each (two labels name 100): the conflict is reported, the set keeps the first, and each row whose
    # label states one of the values as a temperature takes it (Rode1990: two rows per temperature)
    plan2 = plan.model_copy(deep=True)
    plan2.experiment_sets[0].samples[1].sample_label = "100 C, 40 min"
    conflicts = []
    got2 = {k[1]: x.value for k, x in optional_values(spec, res, plan2, conflicts=conflicts).items()
            if k[2] == "initial_temperature_C"}
    assert got2 == {"": 100.0, "100 C, 20 min": 100.0, "100 C, 40 min": 100.0, "200 C, 20 min": 200.0,
                    "250 C, 20 min": 250.0} and conflicts
    # the check: a row's value against its own label
    base = dict(set_type="Independent", paper_title="t", authors=[], year_published=2008, journal_published="j",
                experiment_type="Flowthrough", solution_type="Wet")
    rows = [ExtractedRow(full_id=f"00100100{k}", set_id="001001", sample_id=f"00{k}", entry_number=k,
                         initial_temperature_C=100.0, **base) for k in (1, 2, 3, 4)]
    flags = label_mismatches(rows, plan)
    assert len(flags) == 1 and "001001002 '150 C, 20 min' says 150 C, but initial_temperature_C = 100" \
        in flags[0].message
    assert "001001001" not in flags[0].message


def test_a_summary_row_with_only_materials_and_methods_is_kept():
    """A paper without a results table gets its 'Paper summary' row whatever it states (Burchell2020:
    a target material and the analyses, no compounds -- no row before); metadata alone is still no row."""
    from parameter_extractor.pipeline import _has_content
    from parameter_extractor.schemas.row_schema import ExtractedRow
    base = dict(full_id="001001001", set_id="001001", sample_id="001", entry_number=1, set_type="Independent",
                paper_title="t", authors=["A"], year_published=2020, journal_published="j", experiment_type="",
                solution_type="")
    assert not _has_content(ExtractedRow(**base, extra={"data_location": "Text"}))
    assert _has_content(ExtractedRow(**base, extra={"solid_material_name": "aluminium target (Al-1080)"}))


def test_a_label_concentration_no_row_has_is_flagged():
    """Eder1994 (Standard, 2026-11-20): the sets are the table's sub-headers ('Na+ 3.33 mol dm-3, 81 C') but the
    chemistry answer gave only the paper-wide glycine -- every set lost its salt, unnoticed. Pointed out per table,
    never filled; a value under any compound's name counts, and so does one held for review in the chemistry answer."""
    from types import SimpleNamespace as N
    from parameter_extractor.calculators.label_values import label_concentrations, label_gaps
    from parameter_extractor.schemas.row_schema import ExtractedRow
    from parameter_extractor.schemas.structure_plan import StructurePlan
    assert label_concentrations("Na+ 3.33 mol dm-3, 81 C") == [("3.33 mol dm-3", 3330.0)]
    assert label_concentrations("0.5 M NaCl, pH 7") == [("0.5 M", 500.0)]
    assert label_concentrations("Added H2PO4- 0.42-0.49 M") == [] and label_concentrations("pH 8, 25 C, 24 h") == []
    plan = StructurePlan.model_validate({"paper_id": "p", "n_rows": 4, "experiment_sets": [
        {"set_label": label, "set_type": "Time Series", "varies": "time", "src": "Table 1",
         "samples": [{"sample_label": "24 h"}, {"sample_label": "48 h"}]}
        for label in ("Na+ 3.33 mol dm-3, 81 C", "K+ 5.00 mol dm-3, 90 C", "Ca2+ 1.67 mol dm-3, 85 C")]})
    base = dict(set_type="Time Series", paper_title="t", authors=[], year_published=1994, journal_published="j",
                experiment_type="Batch", solution_type="Wet")
    rows = [ExtractedRow(full_id=f"00100{s}00{k}", set_id=f"00100{s}", sample_id=f"00{k}", entry_number=k, **base,
                         extra={"initial_Gly_aq_mM": 1000.0, **({"initial_NaCl_aq_mM": 3330.0} if s == 1 else {})})
            for s in (1, 2, 3) for k in (1, 2)]
    flags = label_gaps(rows, plan)
    assert len(flags) == 1 and flags[0].message.startswith("2 set(s) of Table 1")
    assert "set 001002 (K+ 5.00 mol dm-3, 90 C): 5.00 mol dm-3" in flags[0].message and "001001" not in flags[0].message
    held = N(solutes=[N(role="initial", concentration_mM=5000.0, set_label="K+ 5.00 mol dm-3, 90 C")])
    assert "001002" not in label_gaps(rows, plan, held)[0].message


def test_row_labels_checked_and_filled_for_every_kind_of_quantity():
    """One rule for every quantity a row label states, not a temperature-only check. Read with the
    unit table: temperature, time, pressure (any unit), pH, a concentration only with its compound named; two
    quantities of one kind in a label are ambiguous and skipped. Gaps filled into the pack's label_columns."""
    from parameter_extractor.calculators.label_values import fill_from_labels, label_mismatches, label_quantities
    from parameter_extractor.ingestion.flatten_to_template import row_to_template_dict, set_row_value
    from parameter_extractor.schemas.row_schema import ExtractedRow
    from parameter_extractor.schemas.structure_plan import StructurePlan
    packs.activate("prebiotic_chemistry")
    kinds = lambda label: [(q.kind, q.name) for q in label_quantities(label)]  # noqa
    assert kinds("0.1 M glycine, 20 min, 2400 psi") == [("concentration", "Gly"), ("time", ""), ("pressure", "")]
    assert kinds("[Gly]0 = 3e-4 M") == [("concentration", "Gly")]
    assert kinds("t = 15 min") == [("time", "")] and kinds("pH 7") == [("pH", "")]
    assert kinds("25/300 C") == [] and kinds("100 °C and 200 °C") == [] and kinds("T series") == []
    assert kinds("0.1 M") == [("concentration", "")]              # no compound named: matches no column
    assert kinds("Gly 0.0875 M, 130 C, pH 9.8, 24 h wet-dry cycles") == [("temperature", ""), ("pH", "")]  # truman2024
    # a condition after a compound's name (faisal2005's sets); other leading words still skip it
    assert kinds("Gly-Gly 240 °C, 20 MPa") == [("temperature", ""), ("pressure", "")]
    assert kinds("glycine at 240 °C") == [("temperature", "")]
    assert kinds("quench 5 °C") == [] and kinds("dry 80 °C") == [] and kinds("Gly 10 mM") == []
    plan = StructurePlan.model_validate({"paper_id": "p", "n_rows": 3, "experiment_sets": [{
        "set_label": "2400 psi, 150 C", "set_type": "Independent", "varies": "time", "src": "Results",
        "samples": [{"sample_label": "0.1 M glycine, 20 min"}, {"sample_label": "t = 40 min"},
                    {"sample_label": "60 min, 0.1 M glycine"}]}]})
    base = dict(set_type="Independent", paper_title="t", authors=[], year_published=2008, journal_published="j",
                experiment_type="Flowthrough", solution_type="Wet")
    rows = [ExtractedRow(full_id=f"00100100{k}", set_id="001001", sample_id=f"00{k}", entry_number=k, **base)
            for k in (1, 2, 3)]
    for r in rows:
        set_row_value(r, "initial_Gly_aq_mM", 100.0)
    set_row_value(rows[0], "duration_hr", 1 / 3)                 # agrees with '20 min'
    set_row_value(rows[2], "initial_Gly_aq_mM", 10.0)            # '0.1 M glycine' = 100 mM: wrong
    set_row_value(rows[1], "initial_temperature_C", 25.0)        # the set says 150 C: wrong
    m = packs.current().manifest
    set_row_value(rows[0], "quench_temperature_C", 4.0)          # another temperature: not the row's condition
    flags = fill_from_labels(rows, plan, m.label_columns, m.column_pairs)
    got = [row_to_template_dict(r) for r in rows]
    assert abs(got[1]["duration_hr"] - 40 / 60) < 1e-6 and got[2]["duration_hr"] == 1.0
    assert all(abs(g["initial_pressure_bar"] - 165.47) < 0.01 for g in got)   # psi -> bar
    assert got[0]["initial_temperature_C"] == 150.0 and got[1]["initial_temperature_C"] == 25.0   # never over a value
    assert rows[1].provenance["duration_hr"].origin == "row label"
    assert len(flags) == 1 and flags[0].kind == "derived_value" and "001001002 duration_hr = 40 min" in flags[0].message
    bad = label_mismatches(rows, plan, m.label_columns, m.column_pairs)
    assert len(bad) == 1, bad
    msg = bad[0].message
    assert "001001003 '60 min, 0.1 M glycine' says 0.1 M, but initial_Gly_aq_mM = 10" in msg
    assert "001001002 '2400 psi, 150 C' says 150 C, but initial_temperature_C = 25" in msg
    assert "001001001" not in msg
    # a row not in the plan (a digitized figure's) is left alone
    other = ExtractedRow(full_id="001009001", set_id="001009", sample_id="001", entry_number=1, **base)
    assert fill_from_labels([other], plan, m.label_columns) == [] and label_mismatches([other], plan) == []



def test_a_label_quantity_recorded_elsewhere_isnt_written_again():
    """tingle1991: 'Shot 40-818, 20.0 GPa' is the shot's PEAK pressure, not its starting pressure. A label's
    quantity isn't written into the label column when another column of its kind already holds it, or when the row
    plan's description of the set names it as another column of that kind ('shock pressure' -> peak_shock_pressure_bar,
    from the app's modules); a description naming the label column itself, or naming nothing, still fills."""
    from parameter_extractor.calculators.label_values import fill_from_labels
    from parameter_extractor.ingestion.flatten_to_template import row_to_template_dict, set_row_value
    from parameter_extractor.schemas.row_schema import ExtractedRow
    from parameter_extractor.schemas.structure_plan import StructurePlan
    packs.activate("prebiotic_chemistry")
    m = packs.current().manifest

    def plan(varies, labels):
        return StructurePlan.model_validate({"paper_id": "p", "n_rows": len(labels), "experiment_sets": [{
            "set_label": "Murchison I", "set_type": "Independent", "varies": varies, "src": "Table 1",
            "samples": [{"sample_label": x} for x in labels]}]})
    base = dict(set_type="Independent", paper_title="t", authors=[], year_published=1991, journal_published="j",
                experiment_type="Impact", solution_type="Dry")

    def rows(n):
        return [ExtractedRow(full_id=f"00100100{k}", set_id="001001", sample_id=f"00{k}", entry_number=k, **base)
                for k in range(1, n + 1)]
    shots = ["Shot 40-818, 20.0 GPa", "Shot 20-1044, 19.0 GPa"]
    r = rows(2)
    assert fill_from_labels(r, plan("shock pressure; starting material I", shots), m.label_columns,
                            m.column_pairs) == []
    assert all("initial_pressure_bar" not in row_to_template_dict(x) or row_to_template_dict(x)["initial_pressure_bar"]
               in (None, "") for x in r)
    r = rows(2)
    set_row_value(r[0], "peak_shock_pressure_bar", 200000.0)       # already recorded (an accepted new variable)
    fill_from_labels(r, plan("starting material I", shots), m.label_columns, m.column_pairs)
    assert row_to_template_dict(r[0]).get("initial_pressure_bar") in (None, "")
    assert row_to_template_dict(r[1])["initial_pressure_bar"] == 190000.0     # nothing says otherwise: filled
    r = rows(1)
    fill_from_labels(r, plan("initial pressure; reaction temperature", ["2400 psi, 150 C"]), m.label_columns,
                     m.column_pairs)
    got = row_to_template_dict(r[0])
    assert abs(got["initial_pressure_bar"] - 165.47) < 0.01 and got["initial_temperature_C"] == 150.0
    # matreux2024: a Soret measurement's mass-centre temperature (heat_flow_chamber's column), not a starting one; the
    # 'C' of '°C' doesn't name initial_temperature_C
    from parameter_extractor.calculators.label_values import LabelQuantity, _named_otherwise
    t = LabelQuantity("temperature", "51 °C", 51.0, "°C")
    assert _named_otherwise(t, "initial_temperature_C", "2-aminoazoles; mass-centre temperature 51 °C", {}) == \
        "mass_centre_temperature_C"
    assert _named_otherwise(t, "initial_temperature_C", "reaction temperature 51 °C", {}) == ""


def test_one_value_for_rows_whose_labels_differ_is_replaced():
    """shanker2012: 'heated at 50, 90 and 120 °C' given once as 50 for the whole paper put 50 on rows
    labelled 'Gly 90 C' and 'Gly 120 C'. One value on every row of a set whose labels give different values: each row
    whose label disagrees gets its label's value, flagged; values that already differ between rows stay."""
    from parameter_extractor.calculators.label_values import fill_from_labels
    from parameter_extractor.ingestion.flatten_to_template import row_to_template_dict, set_row_value
    from parameter_extractor.schemas.row_schema import ExtractedRow
    from parameter_extractor.schemas.structure_plan import StructurePlan
    packs.activate("prebiotic_chemistry")
    m = packs.current().manifest
    plan = StructurePlan.model_validate({"paper_id": "p", "n_rows": 3, "experiment_sets": [{
        "set_label": "No catalyst", "set_type": "Independent", "varies": "temperature", "src": "Table 1",
        "samples": [{"sample_label": f"Gly {t} C"} for t in (50, 90, 120)]}]})
    base = dict(set_type="Independent", paper_title="t", authors=[], year_published=2012, journal_published="j",
                experiment_type="Batch", solution_type="Wet")

    def rows(values):
        out = [ExtractedRow(full_id=f"00100100{k}", set_id="001001", sample_id=f"00{k}", entry_number=k, **base)
               for k in (1, 2, 3)]
        for r, v in zip(out, values):
            set_row_value(r, "initial_temperature_C", v)
        return out
    r = rows([50.0, 50.0, 50.0])
    flags = fill_from_labels(r, plan, m.label_columns, m.column_pairs)
    assert [row_to_template_dict(x)["initial_temperature_C"] for x in r] == [50.0, 90.0, 120.0]
    assert r[1].provenance["initial_temperature_C"].origin == "row label"
    assert [f.kind for f in flags] == ["conflicting_values"] and "001001002 'Gly 90 C' -> 90" in flags[0].message
    r = rows([50.0, 95.0, 120.0])                    # read row by row (one disagrees): left for the mismatch flag
    assert fill_from_labels(r, plan, m.label_columns, m.column_pairs) == []
    assert row_to_template_dict(r[1])["initial_temperature_C"] == 95.0
    # synthetic S3: a value no label gives is a condition the rows share (capsules at 25 C; the shots
    # labelled with their PEAK temperature) -- not replaced
    r = rows([25.0, 25.0, 25.0])
    assert fill_from_labels(r, plan, m.label_columns, m.column_pairs) == []
    assert [row_to_template_dict(x)["initial_temperature_C"] for x in r] == [25.0, 25.0, 25.0]
    shots = StructurePlan.model_validate({"paper_id": "p", "n_rows": 2, "experiment_sets": [{
        "set_label": "Shock experiments", "set_type": "Independent", "src": "Table 1",
        "varies": "shot velocity / peak pressure / peak temperature",
        "samples": [{"sample_label": "Shot 801 (12.0 GPa, 640 K)"}, {"sample_label": "Shot 802 (19.5 GPa, 910 K)"}]}]})
    r = rows([25.0, 25.0, 25.0])[:2]
    for x in r:
        set_row_value(x, "initial_pressure_bar", 1.0)
    fill_from_labels(r, shots, m.label_columns, m.column_pairs)
    assert [row_to_template_dict(x)["initial_pressure_bar"] for x in r] == [1.0, 1.0]

if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All Cleaves-round tests passed.")
