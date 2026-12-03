"""Synthetic answers (the user, 2026-12-02): the three synthetic trap papers' saved answers (tests/fixtures/synthetic, made
by eval/synthetic_papers_2026-12/make_fixtures.py), each case planting one mistake a step really makes and rebuilding
the run -- free, deterministic, nothing from a real paper. Each case says which of the app's defences it checks; the
dataset is scored against the papers' known values (papers/truth.json). Add a case when a new kind of mistake turns up:
a patch of the saved answers and what the app should do with it. No API calls."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import csv
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

FIXTURES = Path(__file__).parent / "fixtures" / "synthetic"
TRUTH = json.loads((FIXTURES / "papers" / "truth.json").read_text())


# ---- running a case ---------------------------------------------------------------------------------------------------

def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _same(a, b):
    return abs(a - b) <= max(0.01 * max(abs(a), abs(b)), 0.005)


class Result:
    def __init__(self, run_dir: Path):
        self.rows = list(csv.DictReader(open(next(run_dir.glob("*_extracted.csv")), newline="", encoding="utf-8")))
        flags = json.loads((run_dir / "plausibility_flags.json").read_text())
        self.flags = flags["paper_level"] + [f for fs in flags.get("rows", {}).values() for f in fs]

    def values(self, column):
        out = {}
        for r in self.rows:
            v = _num(r.get(column))
            if v is not None:
                out[v] = out.get(v, 0) + 1
        return out

    def matches(self, column, want: dict) -> bool:
        got = self.values(column)
        if sum(got.values()) != sum(want.values()):
            return False
        left = dict(want)
        for v, n in got.items():
            k = next((k for k in left if _same(v, float(k))), None)
            if k is None or left[k] < n:
                return False
            left[k] -= n
        return True

    def has(self, column, value) -> bool:
        return any(_same(v, value) for v in self.values(column))

    def flagged(self, kind, words) -> bool:
        return any(f["kind"] == kind and words in f["message"] for f in self.flags)

    def truth_ok(self, paper, skip_never=()) -> list:
        """Problems against the paper's truth: an expected column's values wrong, a value of another kind present."""
        t = TRUTH[paper]
        bad = [c for c, want in t["values"].items() if not self.matches(c, want)]
        bad += [f"{c}={b}" for c, values in t["never"].items() if c not in skip_never for b in values if self.has(c, b)]
        return bad


def run_case(paper: str, patch=None) -> Result:
    from parameter_extractor import resume
    from parameter_extractor.config.run_config import RunConfig
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        old = tmp / f"{paper}_saved"
        shutil.copytree(FIXTURES / paper, old)
        pdf = tmp / f"{paper}.pdf"
        shutil.copy(FIXTURES / "papers" / f"{paper}.pdf", pdf)
        for name, key in (("source.json", "pdf"), ("run_config.json", "item")):
            data = json.loads((old / name).read_text())
            data[key] = str(pdf)
            (old / name).write_text(json.dumps(data))
        if patch:
            patch(old)
        # a step the pack gained since the fixtures were recorded (check_test_robustness's probe module, a module
        # linked later) answers nothing, as the reference replays do
        result = resume.resume_run(old, RunConfig(api_key="", output_dir=tmp / "out", rebuild_missing_empty=True),
                                   rebuild=True)
        return Result(Path(result.run_dir))


def _edit(folder: Path, step: str, fn) -> None:
    path = folder / f"{step}.output.json"
    data = json.loads(path.read_text())
    fn(data)
    path.write_text(json.dumps(data))


def _drop(column, keep_paper_wide=False):
    """Every value of `column` taken out of a conditions answer (a step that left it out)."""
    def fn(data):
        for row in data["rows"]:
            if keep_paper_wide and not row["set_label"] and not row["sample_label"]:
                continue
            row["values"] = [v for v in row["values"] if v["parameter"] != column]
    return fn


def _paper_wide(column, value, unit, quote):
    """One value of `column` for the whole paper (a step that stated it once)."""
    def fn(data):
        entry = {"set_label": "", "sample_label": "", "parameter": column, "value": value, "unit": unit, "high": 0.0,
                 "text": "", "method": "", "err_plus": 0.0, "err_minus": 0.0, "limit": "", "basis": "stated",
                 "quote": quote, "source": "Methods", "confidence": "high", "note": ""}
        paper = next((r for r in data["rows"] if not r["set_label"] and not r["sample_label"]), None)
        if paper is None:
            paper = {"set_label": "", "sample_label": "", "for_solution": "", "values": []}
            data["rows"].insert(0, paper)
        paper["values"].append(entry)
    return fn


def _both(*fns):
    def fn(data):
        for f in fns:
            f(data)
    return fn


# ---- the cases --------------------------------------------------------------------------------------------------------

def test_the_saved_answers_give_the_known_values():
    """As answered (no mistake planted): S1 and S2 exactly as their truth; S3 too except sampled_temperature_C, where
    its answer has the shots' peak temperatures (test_a_peak_temperature_as_the_sampled_temperature)."""
    for paper in ("S1", "S2"):
        assert run_case(paper).truth_ok(paper) == [], paper
    assert run_case("S3").truth_ok("S3", skip_never=("sampled_temperature_C",)) == []


def test_one_temperature_for_the_whole_paper():
    """shanker2012: 'heated at 50, 90 and 120 C' answered as 50 for every row. Defence: replace_uniform_values (0.6.47,
    narrowed in 0.6.48) gives each row its label's value, flagged."""
    r = run_case("S2", lambda d: _edit(d, "experimental_conditions", _both(
        _drop("initial_temperature_C"), _drop("sampled_temperature_C"),
        _paper_wide("initial_temperature_C", 50.0, "°C", "heated at three different temperatures of 50, 90 and 120 °C"))))
    assert r.matches("initial_temperature_C", {50: 6, 90: 6, 120: 6}), r.values("initial_temperature_C")
    assert r.flagged("conflicting_values", "initial_temperature_C was 50 on every row")


def test_temperatures_left_out():
    """A step that skipped the per-row temperatures ('omitted for brevity'). Defence: fill_from_labels writes each row's
    temperature from its label, flagged."""
    r = run_case("S2", lambda d: _edit(d, "experimental_conditions", _both(
        _drop("initial_temperature_C"), _drop("sampled_temperature_C"))))
    assert r.matches("initial_temperature_C", {50: 6, 90: 6, 120: 6}), r.values("initial_temperature_C")
    assert r.flagged("derived_value", "taken from the rows' own labels")


def test_a_quench_temperature_as_the_reaction_temperature():
    """faisal2005: the 5 C quench bath given as the reaction temperature for the whole paper. Defence: flagged against
    every row's label (label_mismatches) -- not replaced, since 5 C is no label's value (a shared condition looks the
    same; synthetic S3)."""
    r = run_case("S1", lambda d: _edit(d, "experimental_conditions", _both(
        _drop("initial_temperature_C"), _drop("sampled_temperature_C"),
        _paper_wide("initial_temperature_C", 5.0, "°C", "a cooling coil immersed in a 5 °C water bath"))))
    assert r.has("initial_temperature_C", 5.0)
    assert r.flagged("conflicting_values", "but initial_temperature_C = 5")


def test_starting_conditions_left_out_with_peak_values_in_the_labels():
    """tingle1991: shots labelled 'Shot 801 (12.0 GPa, 640 K)' and no starting temperature or pressure in the answer.
    Defence: the row plan describes them as peak pressure / peak temperature, which name impact_shock's columns
    (by name, or by the column's description in its step), so the labels' values don't go into the starting columns."""
    r = run_case("S3", lambda d: _edit(d, "experimental_conditions", _both(       # sampled ones too: with a sampled
        _drop("initial_temperature_C"), _drop("initial_pressure_bar"),           # value equal to the label's, an older
        _drop("sampled_temperature_C"), _drop("sampled_pressure_bar"))))         # check stops it first
    peaks = [(c, v) for c, values in (("initial_temperature_C", (366.85, 636.85, 986.85)),
                                      ("initial_pressure_bar", (120000, 195000, 310000))) for v in values if r.has(c, v)]
    assert peaks == [], peaks


def test_a_peak_temperature_as_the_sampled_temperature():
    """Synthetic S3, as answered: the conditions step gave each shot's peak shock temperature (640 K ...) as its sampled
    temperature. Not corrected, but flagged: the step's own 'medium' confidence, and out of range above about 500 C."""
    r = run_case("S3")
    sampled = [f for f in r.flags if "sampled_temperature_C" in f["message"]]
    assert r.has("sampled_temperature_C", 366.85) and any(f["kind"] == "low_confidence" and "640 K" in f["message"]
                                                          for f in sampled)
    assert {round(v, 2) for v in (636.85, 986.85)} <= {round(float(f["message"].split("=")[1].split()[0]), 2)
                                                       for f in sampled if f["kind"] == "out_of_range"}


def test_a_salt_read_from_the_neighbouring_block():
    """eder1994: a blank cell filled from the block beside it -- the CaCl2 rows answered as KCl. Defence (2026-12-03):
    the rows' labels ('CaCl2 0.50 M, 225 C') name the compound first; value_checks.label_compounds reads that form
    and flags rows that lack it."""
    def fn(data):
        for s in data["solutes"]:
            if s["name"] == "CaCl2":
                s["name"] = "KCl"
    r = run_case("S1", lambda d: _edit(d, "chemistry", fn))
    assert r.flagged("label_compound", "names CaCl2"), [f["message"][:100] for f in r.flags if "CaCl2" in f["message"]]


def test_a_product_left_out_of_a_table():
    """A product's column left out on every row (Cleaves2008's (Gly)4 planted). Defence (2026-12-03):
    value_checks.table_compounds -- S1's Table 1 prints Gly-Gly-Gly, no row from it has a value."""
    def fn(data):
        data["solutes"] = [s for s in data["solutes"] if s["name"] != "Gly-Gly-Gly"]
    r = run_case("S1", lambda d: _edit(d, "chemistry", fn))
    assert r.flagged("table_compound", "Gly-Gly-Gly"), [f["message"][:120] for f in r.flags if f["kind"] == "table_compound"]


def test_one_result_for_every_row():
    """A product's yield given once for the paper (planted): the same value on every row of S2's 6-row sets.
    Defence (2026-12-03): value_checks.repeated_results."""
    def fn(data):
        first = next(s for s in data["solutes"] if s["name"] == "Gly-Gly" and s.get("role") == "sampled")
        data["solutes"] = [s for s in data["solutes"] if not (s["name"] == "Gly-Gly" and s.get("role") == "sampled")]
        data["solutes"].append(dict(first, set_label="", sample_label=None))
    r = run_case("S2", lambda d: _edit(d, "chemistry", fn))
    if r.values("sampled_Gly-Gly_aq_%yield"):          # where the one value reached the rows, it is flagged
        assert r.flagged("repeated_result", "sampled_Gly-Gly_aq_%yield") or \
            r.flagged("table_compound", "Gly-Gly"), [f["kind"] for f in r.flags]


# ---- known gaps: mistakes the app doesn't catch yet. Not run by the suite; `python tests/test_synthetic_answers.py
# --gaps` says whether each is still open. When one is fixed, make it a test_ case above. ------------------------------

GAPS = []


if __name__ == "__main__":
    if "--gaps" in sys.argv:
        for gap in GAPS:
            print(("OPEN:   " if gap() else "CLOSED: ") + gap.__name__.removeprefix("gap_"))
        sys.exit()
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All synthetic-answer tests passed.")
