"""
Offline tests for values printed as ranges ('<name>_range_<unit>' = 'low:high'), table crops
(ingestion/table_finder.py, the Tables tab), figures in supplementary information, and which images a
run keeps (RunConfig.save_images / save_all_figure_images). No API calls.

Run with: python tests/test_ranges_tables_images.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "src"))

import pack_facts as pf  # noqa: E402
from parameter_extractor import packs
from parameter_extractor.units import format_range, parse_range, range_to_column_unit

EDER = ROOT.parent / "Paper Files" / "Paper Lists" / "Initial Easy Papers" / "eder1994" / "eder1994.pdf"
EDER_REF = ROOT / "runs" / "reference" / "eder1994"


def test_ranges_are_parsed_only_when_unambiguous():
    assert parse_range("5-6 mg") == (5.0, 6.0, "mg") and parse_range("5 mg – 6 mg") == (5.0, 6.0, "mg")
    assert parse_range("10 to 200 s") == (10.0, 200.0, "s") and parse_range("0.1–0.5 M")[:2] == (0.1, 0.5)
    for not_a_range in ("10-4 M", "1 × 10-3 M", "6-5 mg", "2.77", "5 mg - 6 g"):
        assert parse_range(not_a_range) is None, not_a_range          # OCR-lost exponent, reversed, one value
    assert format_range(5, 6) == "5:6" and range_to_column_unit(5, 6, "mg", "g")[0] == "0.005:0.006"


def test_range_columns_and_where_ranges_come_from():
    packs.activate("prebiotic_chemistry")
    from parameter_extractor.ingestion.figure_rows import convert_condition
    from parameter_extractor.ingestion.flatten_to_template import (_solute_value, column_for_solute, with_range,
                                                                    without_range)
    from parameter_extractor.ingestion.new_variables import _categorised, stored_value
    from parameter_extractor.ingestion.normalize import normalize_chemistry
    from parameter_extractor.registry import VariableRegistry
    from parameter_extractor.schemas.chemistry import ChemistryExtraction
    from parameter_extractor.schemas.figures import SeriesCondition
    from parameter_extractor.schemas.variables import NewVariable
    assert with_range("solid_material_mass_g") == "solid_material_mass_range_g"
    assert with_range("sampled_Gly-Gly_aq_%yield") == "sampled_Gly-Gly_aq_range_%yield"
    assert with_range("initial_pH") == "initial_pH_range" and without_range("initial_pH_range") == "initial_pH"
    registry = VariableRegistry(None)
    assert registry.is_known_column("solid_material_mass_range_g")          # the range of a known quantity
    assert not registry.is_known_column("made_up_range_g")
    # a digitized series' condition (Riggi2023's '5-6 mg' of mineral)
    cond = lambda col, v: convert_condition(SeriesCondition(column=col, value=v, source=""))
    assert cond("solid_material_mass_g", "5-6 mg") == ("solid_material_mass_range_g", "0.005:0.006", "")
    assert cond("initial_pH", "6-7") == ("initial_pH_range", "6:7", "")
    # chemistry: a range in the text (v + hi) and a range table cell ('2-4a')
    chem = ChemistryExtraction.model_validate({
        "tables": [{"src": "Table 1", "c": "high", "cols": [{"nm": "Gly-Gly", "r": "sampled", "ph": "aq", "u": "%",
                                                            "lbl": "% GlyGly"}],
                    "rows": [{"set": "A", "sample": "a", "row": "1", "v": ["2-4a"]}]}],
        "groups": [{"set": "A", "species": [{"nm": "NaCl", "r": "initial", "ph": "aq", "v": 0.1, "hi": 0.5, "u": "M",
                                             "q": "0.1-0.5 M NaCl", "src": "Methods", "c": "high"}]}]})
    normalize_chemistry(chem)
    got = {column_for_solute(s): _solute_value(s) for s in chem.solutes}
    assert got == {"initial_NaCl_aq_range_mM": "100:500", "sampled_Gly-Gly_aq_range_%yield": "2:4"}
    assert all(s.concentration_mM is None for s in chem.solutes)           # never used in calculations
    # a suggested variable's value ('10-200 s')
    v = _categorised(NewVariable(kind="parameter", name="residence time", alias_name="residence time",
                                 proposed_column="residence_time", value_text="10-200 s", origin="t"), "conditions")
    assert v.proposed_column == "residence_time_range_hr" and not v.format_note
    assert stored_value(v, v.proposed_column)[0] == "0.00277778:0.0555556"


def test_stage_values_with_hi_and_negative_values():
    """`hi` makes a range; a negative value with no `hi` (st_radv -27.8) is not one."""
    packs.activate("prebiotic_chemistry")
    from parameter_extractor.stages.optional import load_specs, stage_values
    spec = load_specs()["experimental_conditions"]
    Item, _ = spec.models()
    base = dict(u="°C", q="q", src="s", c="high")
    ranged, _ = stage_values(spec, Item.model_validate(dict(col="initial_temperature_C", v=80, hi=90, **base)))
    assert {k: v.value for k, v in ranged.items()} == {"initial_temperature_range_C": "80:90"}
    single, _ = stage_values(spec, Item.model_validate(dict(col="initial_temperature_C", v=-5, **base)))
    assert {k: v.value for k, v in single.items()} == {"initial_temperature_C": -5}


def test_limits_kept_with_a_limit_column():
    """'<0.2' (Mukhin1989's Table 1, 2026-11-21): the bound is the value and '<column>_lim' says which limit, 1 upper /
    -1 lower, as the exoplanet pack's lim columns; dropped before. A limit isn't added up in a formula's total."""
    packs.activate("prebiotic_chemistry")
    import ast
    from parameter_extractor import formulas
    from parameter_extractor.ingestion.flatten_to_template import error_cells
    from parameter_extractor.registry import VariableRegistry
    from parameter_extractor.schemas.chemistry import TableResults
    from parameter_extractor.stages.optional import load_specs, stage_values
    table = TableResults.model_validate({"src": "Table 1", "c": "high", "cols": [
        {"nm": "Gly-Gly", "r": "sampled", "ph": "aq", "u": "%", "lbl": "% (Gly)2"}],
        "rows": [{"set": "S1", "sample": "S1.1", "row": "a", "v": ["<0.2"]}, {"set": "S1", "sample": "S1.2", "row": "b",
                 "v": ["\u2265 5a"]}, {"set": "S1", "sample": "S1.3", "row": "c", "v": ["~0.02"]}]})
    lo, hi, approx = table.entries()
    assert (lo.concentration_value, lo.limit, hi.concentration_value, hi.limit) == (0.2, "upper", 5.0, "lower")
    assert approx.concentration_value is None and "not read" in approx.conversion_note
    col = "sampled_Gly-Gly_aq_%yield"
    assert error_cells(lo, col) == {col + "_lim": 1} and error_cells(hi, col) == {col + "_lim": -1}
    assert VariableRegistry().is_known_column(col + "_lim")
    rows = [{col: 0.2, col + "_lim": 1, "sampled_Gly-Gly-Gly_aq_%yield": 1.5}]
    expr = ast.parse('sum_of("^sampled_.*_aq_%yield$")', mode="eval").body
    assert formulas._eval(expr, rows[0]) == 1.5                       # the '<0.2' is left out of the sum
    spec = load_specs()["experimental_conditions"]
    Item, _ = spec.models()
    out, flags = stage_values(spec, Item.model_validate(dict(col="initial_temperature_C", v=25, lim="upper", u="°C",
                                                             q="q", src="s", c="high")))
    assert {k: v.value for k, v in out.items()} == {"initial_temperature_C": 25, "initial_temperature_C_lim": 1}
    assert not flags


def test_number_parameter_answered_in_its_text():
    """Huber1998 (2026-11-17): pH came back as v 0 with txt '7.5-9.9 (varies by run, see sample)' and was written as
    pH 0.0 on 12 rows. The text is read: a range, a number or a quantity; anything else is left out and said."""
    packs.activate("prebiotic_chemistry")
    from parameter_extractor.stages.optional import load_specs, stage_values
    spec = load_specs()["experimental_conditions"]
    Item, _ = spec.models()
    base = dict(q="pH 7 to 10", src="Table 1", c="low")

    def values(**kw):
        out, problems = stage_values(spec, Item.model_validate({**base, **kw}))
        return {k: v.value for k, v in out.items()}, problems

    assert values(col="initial_pH", v=0, txt="7.5-9.9 (varies by run, see sample)")[0] == {"initial_pH_range": "7.5:9.9"}
    assert values(col="initial_pH", v=0, txt="9.8")[0] == {"initial_pH": 9.8}
    assert values(col="initial_temperature_C", v=0, txt="100 °C")[0] == {"initial_temperature_C": 100}
    left, problems = values(col="initial_pH", v=0, txt="varies by run")
    assert left == {} and "given as text" in problems[0], problems
    assert values(col="initial_pH", v=0)[0] == {"initial_pH": 0}            # a real 0 with no text is kept
    # a table cell with a quantity in brackets beside its value (Eder1992's '0.20 (106 h)', 2026-11-29): the value is
    # read; a bare bracket ('2.3 (0.4)', maybe an uncertainty) stays unread
    from parameter_extractor.schemas.chemistry import _cell_with_aside
    assert _cell_with_aside("0.20 (106 h)")[0] == 0.2 and _cell_with_aside("12 (25 °C)")[0] == 12
    assert _cell_with_aside("2.3 (0.4)") is None and _cell_with_aside("n.d. (5 h)") is None
    from parameter_extractor.schemas.chemistry import ChemistryExtraction           # a saved answer from before the
    saved = {"solutes": [{"name": "Asp-Asp", "role": "sampled", "phase": "aq", "concentration_value": None,  # rule:
                          "concentration_unit_raw": "%", "quote": "q", "source": "Table 1", "confidence": "high",
                          "conversion_note": "table cell '0.20 (106 h)' isn't a single number -- not read"}]}
    assert ChemistryExtraction.model_validate(saved).solutes[0].concentration_value == 0.2      # read when loaded
    empty, problems = stage_values(spec, Item.model_validate(dict(col="initial_pH", v=0, q="", src="", c="low")))
    assert empty == {} and "an empty answer" in problems[0]          # 0 with no quote, source or note (2026-11-25)
    assert values(col="initial_pH", v=7.1, txt="7.1")[0] == {"initial_pH": 7.1}


def test_tables_are_cropped():
    if not EDER.is_file():
        print("SKIP: needs eder1994.pdf"); return
    from parameter_extractor.ingestion.pdf_parser import parse_pdf
    from parameter_extractor.ingestion.table_finder import find_tables
    parsed = parse_pdf(str(EDER))
    with tempfile.TemporaryDirectory() as tmp:
        tables = find_tables(str(EDER), sorted(parsed.table_pages), Path(tmp), captions=parsed.table_pages)
        assert [(t["table_id"], t["page"]) for t in tables] == [("Table 1", 3), ("Table 2", 4), ("Table 3", 4)]
        from PIL import Image
        sizes = [Image.open(t["image"]).size for t in tables]
        assert all(w > 1000 for w, h in sizes) and all(h < 450 for w, h in sizes), sizes   # full width, table only


def test_tables_cropped_under_their_own_caption():
    """A sentence citing a table ('Table 1, a big difference ...') isn't its caption (Islam2003: its taller block won
    over the real Table 1), and a block hanging under another table's caption isn't this table's (iqubal2017 p. 11:
    a second text layer prints each caption twice, and 'Table 3' took Table 2). 2026-11-21."""
    from parameter_extractor.ingestion.pdf_parser import parse_pdf
    from parameter_extractor.ingestion.table_finder import find_tables
    papers = ROOT.parent / "Paper Files" / "Paper Lists" / "Initial Easy Papers"
    expect = {"Islam2003/islam2003.pdf": ("Table 1", 3, 63, 126), "iqubal2017/iqubal2017.pdf": ("Table 3", 11, 596, 763)}
    for rel, (table, page, top, bottom) in expect.items():
        pdf = papers / rel
        if not pdf.is_file():
            print(f"SKIP: needs {rel}"); return
        parsed = parse_pdf(str(pdf))
        with tempfile.TemporaryDirectory() as tmp:
            found = {t["table_id"]: t for t in find_tables(str(pdf), sorted(parsed.table_pages), Path(tmp),
                                                          captions=parsed.table_pages)}
        box = found[table]["box"]
        assert found[table]["page"] == page and abs(box[1] - top) < 3 and abs(box[3] - bottom) < 3, (rel, box)


def test_supplement_figures_are_offered():
    from test_supplements_averages import _pdf
    from parameter_extractor.ingestion.figure_finder import find_figures
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        _pdf(d / "paper_SI.pdf", ["Methods in more detail", "Figure S1. 1H NMR spectrum of the product"])
        _pdf(d / "paper.pdf", ["Figure S1. shows the spectrum (cited from the SI)"])
        [fig] = find_figures(str(d / "paper_SI.pdf"), d / "figures", supplement=True, page_offset=5)
        assert (fig.figure_id, fig.page, fig.page_label, fig.tag) == ("Fig. S1", 7, "S2", "S1")
        assert Path(fig.crop_image).name == "fig-S1.png"
        assert find_figures(str(d / "paper.pdf"), d / "main") == []          # 'Figure S1' isn't the paper's Fig. 1
        from parameter_extractor.stages.figure_planner import figure_passages
        text = ["Spectra are in Figure S1 and Fig. 1.", "Unrelated"]
        assert "Figure S1" in figure_passages(text, 1, supplement=True)


def test_images_kept_by_the_options():
    if not (EDER.is_file() and EDER_REF.is_dir()):
        print("SKIP: needs eder1994.pdf and runs/reference/eder1994"); return
    from test_pipeline_offline import make_replay
    from parameter_extractor import api_client
    from parameter_extractor.config.run_config import RunConfig
    from parameter_extractor.pipeline import run_pipeline
    for options, figures_kept, tables_kept in (({}, 0, 3), ({"save_all_figure_images": True}, 5, 3),
                                               ({"save_images": False}, 0, 0)):
        with tempfile.TemporaryDirectory() as tmp, patch.object(api_client, "_send", make_replay(EDER_REF)):
            result = run_pipeline(EDER, RunConfig.from_settings(api_key="x", output_dir=Path(tmp),
                                                                registry_path=None, **options))
            crops = list((result.run_dir / "figures").glob("fig-*.png"))
            assert len(crops) == figures_kept, (options, crops)
            assert len(list((result.run_dir / "tables").glob("*.png"))) == tables_kept, options
            assert len(result.tables) == tables_kept and result.csv_path.read_text() == \
                (EDER_REF / "expected_extracted.csv").read_text(), pf.why_replay_differs()


def test_appendix_figures_and_overprinted_text():
    """Riggi2023's 'Figure A1' / 'Figure A2' (appendices): letter-numbered captions, and text drawn in several
    overlapping copies ('Figure FigureA1.X-ray... Figure A1') reduced to one."""
    from parameter_extractor.ingestion.figure_finder import CAPTION_RE, drop_overprinted
    assert CAPTION_RE.match("FigureA1.X-ray").groups() == ("A", "1") and CAPTION_RE.match("Fig.12Plots").groups() == ("", "12")
    assert CAPTION_RE.match("FigureS1.shows") is None                   # left to supplements
    w = lambda t, x0, top=100.0: {"text": t, "x0": x0, "x1": x0 + 6 * len(t), "top": top, "bottom": top + 9}
    words = [w("Figure", 156), w("A1.", 185), w("X-ray", 201), w("FigureA1.X-ray", 166, 98.2),
             w("Figure", 167, 97.3), w("A1.", 196, 97.3), w("FFiigguurree", 157, 99), w("11", 300)]
    assert [x["text"] for x in drop_overprinted(words)] == ["Figure", "A1.", "X-ray", "11"]
    riggi = ROOT.parent / "Paper Files" / "Test Paper List" / "Riggi2023.pdf"
    if not riggi.is_file():
        print("SKIP: needs Riggi2023.pdf"); return
    from parameter_extractor.ingestion.figure_finder import find_figures
    with tempfile.TemporaryDirectory() as tmp:
        figs = find_figures(str(riggi), Path(tmp))
        assert [f.figure_id for f in figs] == ["Fig. 1", "Fig. 2", "Fig. 3", "Fig. A1", "Fig. A2"]
        a1 = figs[3]
        assert (a1.page, a1.tag, Path(a1.crop_image).name) == (12, "A1", "fig-A1.png")
        assert a1.caption.startswith("Figure A1. X-ray diffraction spectrum")
    from parameter_extractor.ingestion.data_location import location
    from parameter_extractor.stages.figure_planner import figure_passages
    assert location("Fig. A2") == "Figure. A2" and location("Table A1, row 2") == "Table. A1"
    assert "Figure A2" in figure_passages(["... see Figure A2 ...", "Figure 2 here"], 2, prefix="A")
    assert "Figure 2" not in figure_passages(["Figure 2 here"], 2, prefix="A")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All range / table / image tests passed.")
