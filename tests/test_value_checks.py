"""Value checks against the paper's own structure (calculators/value_checks.py; the user, 2026-12-03): for any chemistry
data pack -- labels naming a compound first, a result repeated on every row of a set, a figure's axis against its
tick labels, a series stored under another compound. (Tables and labels end to end: tests/test_synthetic_answers.py.)
No API calls."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from parameter_extractor import packs  # noqa: E402

packs.activate("prebiotic_chemistry")


def _rows(values):
    from parameter_extractor.ingestion.flatten_to_template import set_row_value
    from parameter_extractor.schemas.row_schema import ExtractedRow
    base = dict(set_type="Time Series", paper_title="t", authors=[], year_published=2020, journal_published="j",
                experiment_type="Batch", solution_type="Wet")
    out = []
    for k, v in enumerate(values, 1):
        r = ExtractedRow(full_id=f"00100100{k}", set_id="001001", sample_id=f"00{k}", entry_number=k, **base)
        for column, value in v.items():
            set_row_value(r, column, value)
        out.append(r)
    return out


def test_labels_naming_a_compound_first():
    from parameter_extractor.calculators.value_checks import label_compound_quantities
    read = lambda label: [(c, q.text) for c, q in label_compound_quantities(label)]  # noqa: E731
    assert read("CaCl2 0.50 M, 225 C") == [("CaCl2", "0.50 M")]
    assert read("[Gly]0 = 3x10-4 M") == [("Gly", "3x10-4 M")]
    assert read("Gly-Gly 240 °C, 20 MPa") == [] and read("0.1 M glycine") == [] and read("T = 150 C") == []


def test_a_result_repeated_on_every_row():
    from parameter_extractor.calculators.value_checks import repeated_results
    same = _rows([{"sampled_Gly-Gly_aq_%yield": 2.5}] * 4)
    flags = repeated_results(same)
    assert [f.kind for f in flags] == ["repeated_result"] and "set 001001 (4 rows) = 2.5" in flags[0].message
    assert repeated_results(_rows([{"sampled_Gly-Gly_aq_%yield": v} for v in (2.5, 2.6, 2.5, 2.5)])) == []
    assert repeated_results(_rows([{"sampled_Gly-Gly_aq_%yield": 0.0}] * 4)) == []          # 'not detected' repeats
    assert repeated_results(_rows([{"sampled_Gly-Gly_aq_%yield": 2.5}] * 2)) == []          # too few rows to tell
    assert repeated_results(_rows([{"initial_Gly_aq_mM": 100.0}] * 4)) == []                # a starting value may


def _figure(p2_value: float, ticks, series):
    from parameter_extractor.schemas.figures import DigitizedFigure
    return DigitizedFigure.model_validate({
        "figure_id": "Fig. 2", "number": 2, "page": 5, "caption": "", "render_scale": 1.0, "page_image": "",
        "figure_bbox": [0, 0, 500, 500], "tick_numbers": ticks,
        "panels": [{"name": "(A)", "x_cal": {"p1": {"px": 100, "py": 400, "value": 0.0},
                                            "p2": {"px": 400, "py": 400, "value": 30.0}},
                    "y_cal": {"p1": {"px": 100, "py": 400, "value": 0.0}, "p2": {"px": 100, "py": 100, "value": p2_value}}}],
        "series": series})


def test_a_y_axis_that_disagrees_with_its_tick_labels():
    from parameter_extractor.calculators.value_checks import figure_checks
    ticks = [[80, 400, 0.0], [80, 300, 1.0], [80, 200, 2.0], [80, 100, 3.0], [250, 420, 15.0]]   # last: an x tick
    series = [{"label": "Gly-Gly", "panel": 0, "y_column": "sampled_Gly-Gly_aq_%yield", "points": [{"px": 200, "py": 250}]}]
    assert figure_checks([_figure(3.0, ticks, series)]) == []                       # calibrated as printed
    flags = figure_checks([_figure(6.0, ticks, series)])                           # '3' read as '6'
    assert [f.kind for f in flags] == ["figure_axis"] and "the label 1 where the calibration gives 2" in flags[0].message


def test_a_series_stored_under_another_compound():
    from parameter_extractor.calculators.value_checks import figure_checks
    swapped = [{"label": "gly2 (A, 0.1 M) [filled circle]", "panel": 0, "y_column": "sampled_cyclo_Gly-Gly_aq_%yield",
                "points": [{"px": 200, "py": 250}]},
               {"label": "DKP (A, 0.1 M) [open circle]", "panel": 0, "y_column": "sampled_Gly-Gly_aq_%yield",
                "points": [{"px": 210, "py": 260}]}]
    flags = figure_checks([_figure(3.0, [], swapped)])
    assert [f.kind for f in flags] == ["figure_series"] and "names Gly-Gly" in flags[0].message   # 'DKP' names nothing


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All value-check tests passed.")
