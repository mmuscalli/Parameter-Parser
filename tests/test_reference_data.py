"""
Reference data comparisons (reference_data.py): the archive check's report as a comparison of four types, the flags
split by type (differs / not in the reference / not extracted, and the match note), older runs' archive_check flags
replaced, the CSV export and the Reference data comparisons tab. Invented values; no lookups.

Run with: python tests/test_reference_data.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import csv
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from parameter_extractor import reference_data as ref  # noqa: E402
from parameter_extractor import flag_settings  # noqa: E402
from parameter_extractor.validation import exoplanet_archive as archive  # noqa: E402
from parameter_extractor.validation.plausibility_checks import Flag  # noqa: E402

PAPER = "Doe et al. 2030"
ARCHIVE_ROWS = [
    {"pl_name": "HD 1 b", "pl_refname": PAPER, "st_refname": PAPER, "pl_orbper": "100.0", "pl_orbeccen": "0.20",
     "pl_orbincl": "", "pl_rvamp": "50.0", "st_mass": "1.10", "st_masserr1": "0.13", "pl_controv_flag": "0"},
    {"pl_name": "HD 2 b", "pl_refname": PAPER, "st_refname": PAPER, "pl_orbper": "20.0", "pl_orbeccen": "0.05",
     "pl_orbincl": "", "pl_rvamp": "", "st_mass": "1.10", "st_masserr1": "0.11", "pl_controv_flag": "0"},
]
COLUMNS = {"pl_name", "pl_orbper", "pl_orbeccen", "pl_orbincl", "pl_rvamp", "st_mass", "st_masserr1"}
RECORDS = [
    # differs (period), found but the archive's set is empty (inclination), not extracted (K), minor (err)
    {"full_id": "001001001", "pl_name": "HD 1 b", "pl_orbper": 104.0, "pl_orbeccen": 0.2, "pl_orbincl": 88.0,
     "st_mass": 1.1, "st_masserr1": 0.14},
    {"full_id": "001002001", "pl_name": "HD 2 b", "pl_orbper": 20.0, "pl_orbeccen": 0.05, "st_mass": 1.1,
     "st_masserr1": 0.11, "pl_orbincl": 88.0},
    {"full_id": "001003001", "pl_name": "HD 9 b", "pl_orbper": 5.0, "pl_orbpererr1": 0.0},        # not in the archive
]


def _comparison():
    report = archive.compare(RECORDS, ARCHIVE_ROWS, PAPER, COLUMNS)
    return report, ref.from_archive_report(report, PAPER)


def test_report_has_every_type():
    report, comp = _comparison()
    e1 = next(e for e in report if e["pl_name"] == "HD 1 b")
    assert [d["column"] for d in e1["differs"]] == ["pl_orbper"]
    assert e1["not_in_archive"] == [{"column": "pl_orbincl", "extracted": 88.0}]
    assert e1["not_extracted"] == ["pl_rvamp"] and e1["archived"] == {"pl_rvamp": 50.0}
    assert "pl_controv_flag" not in e1["not_extracted"]                 # the archive's bookkeeping
    absent = next(e for e in report if e["pl_name"] == "HD 9 b")
    assert absent["status"] == "planet not in the archive"
    assert absent["not_in_archive"] == [{"column": "pl_orbper", "extracted": 5.0}]    # a zero uncertainty isn't
    counts = comp.counts()
    assert counts == {ref.DIFFERS: 1, ref.NOT_IN_REFERENCE: 3, ref.NOT_EXTRACTED: 1, ref.MINOR: 1}, counts
    nf = comp.of_type(ref.NOT_EXTRACTED)[0]
    assert (nf.column, nf.found, nf.reference, nf.full_id) == ("pl_rvamp", None, 50.0, "001001001")
    # without the pack's columns the report is as before (no new keys)
    assert "not_in_archive" not in archive.compare(RECORDS, ARCHIVE_ROWS, PAPER)[0]


def test_flags_split_by_type():
    _report, comp = _comparison()
    paper, rows = ref.flags(comp)
    kinds = {fid: sorted(f.kind for f in fs) for fid, fs in rows.items()}
    assert kinds["001001001"] == ["not_in_reference", "reference_differs", "reference_match",
                                  "reference_not_extracted"], kinds
    assert kinds["001002001"] == ["not_in_reference", "reference_match"]
    assert kinds["001003001"] == ["not_in_reference"]
    msg = {f.kind: f.message for f in rows["001001001"]}
    assert "pl_orbper 104 vs 100" in msg["reference_differs"]
    assert "pl_orbincl 88" in msg["not_in_reference"] and "leaves empty" in msg["not_in_reference"]
    assert "minor differences" in msg["reference_match"] and "st_masserr1" in msg["reference_match"]
    assert "planet not in the archive" in rows["001003001"][0].message
    assert not paper
    for k in ("reference_differs", "not_in_reference", "reference_not_extracted", "reference_match",
              "reference_filled"):
        assert k in flag_settings.CATALOGUE and k in flag_settings.KIND_TIERS
    assert flag_settings.kind_tier("reference_differs") == "check"
    assert flag_settings.kind_tier("reference_match") == "note"
    assert flag_settings.kind_tier("reference_not_extracted") == "note"
    assert flag_settings.kind_tier("reference_filled") == "assumed"


def test_rows_missing_the_same_values_share_a_flag():
    records = [{"full_id": f"00100{i}001", "pl_name": f"HD {i} b", "pl_orbper": 100.0, "pl_orbeccen": 0.2,
                "st_mass": 1.1, "st_masserr1": 0.13} for i in (1, 2)]
    rows = [dict(ARCHIVE_ROWS[0], pl_name=f"HD {i} b") for i in (1, 2)]
    comp = ref.from_archive_report(archive.compare(records, rows, PAPER, COLUMNS), PAPER)
    paper, by_row = ref.flags(comp)
    assert [f.kind for f in paper] == ["reference_not_extracted"]
    assert "pl_rvamp" in paper[0].message and "for 2 rows" in paper[0].message and "HD 2 b" in paper[0].message
    assert not any(f.kind == "reference_not_extracted" for fs in by_row.values() for f in fs)
    groups = ref.grouped(comp.of_type(ref.NOT_EXTRACTED))
    assert len(groups) == 1 and groups[0].rows == ["HD 1 b", "HD 2 b"]


def test_saved_and_older_runs():
    report, comp = _comparison()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        assert ref.load(tmp) is None                                   # compared with nothing: no tab
        ref.save(comp, tmp)
        back = ref.load(tmp)
        assert back.counts() == comp.counts() and back.reference == PAPER and back.records[0].full_id
        # a folder saved before the split: rebuilt from the archive's saved sets and the dataset
        old = tmp / "old"
        old.mkdir()
        (old / "archive_rows.json").write_text(json.dumps(ARCHIVE_ROWS))
        (old / "archive_validation.json").write_text(json.dumps(archive.compare(RECORDS, ARCHIVE_ROWS, PAPER)))
        header = ["full_id", "pl_name", "pl_orbper", "pl_orbpererr1", "pl_orbeccen", "pl_orbincl", "pl_rvamp",
                  "st_mass", "st_masserr1", "ra"]
        with open(old / "doe2030_extracted.csv", "w", newline="") as f:
            w = csv.DictWriter(f, header)
            w.writeheader()
            for r in RECORDS:
                w.writerow(dict(r, ra="10.5"))                         # filled from the archive: not compared
        rebuilt = ref.load(old)
        assert rebuilt.counts() == comp.counts(), rebuilt.counts()
        legacy = [Flag("archive_check", "HD 1 b: 4 of 5 values match ..."),
                  Flag("archive_check", "2 value(s) filled from the NASA Exoplanet Archive, not from the paper: ra."),
                  Flag("archive_match", "HD 2 b: ..."), Flag("low_confidence", "x")]
        paper, rows = ref.upgrade_flags(legacy, {}, rebuilt)
        assert sorted(f.kind for f in paper) == ["low_confidence", "reference_filled"]
        assert "reference_differs" in [f.kind for f in rows["001001001"]]
        paper, rows = ref.upgrade_flags(legacy, {}, None)              # nothing to rebuild from: renamed
        assert sorted(f.kind for f in paper) == ["low_confidence", "reference_differs", "reference_filled",
                                                 "reference_match"]
    # a profile's settings for the old kinds apply to the new ones
    assert flag_settings.renamed({"archive_check": {"shown": "minor", "group": "archive"}}) == \
        {"reference_differs": {"shown": "minor", "group": "reference"}}


def test_csv_and_tab():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui.reference_view import ReferenceView
    _report, comp = _comparison()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "c.csv"
        assert ref.write_csv(comp, path, paper="doe2030") == len(comp.items)
        lines = list(csv.DictReader(open(path)))
        assert list(lines[0]) == ref.CSV_COLUMNS
        d = next(l for l in lines if l["parameter"] == "pl_orbper" and l["comparison"].startswith("Differs"))
        assert (d["found"], d["reference_value"], d["difference"], d["difference_%"]) == ("104.0", "100.0", "4", "4")
        assert d["comparison"] == "Differs from the NASA Exoplanet Archive" and d["row"] == "HD 1 b"

        from types import SimpleNamespace
        from parameter_extractor.schemas.row_schema import CellSource
        rows = [SimpleNamespace(full_id="001001001", provenance={
                    "pl_orbper": CellSource(origin="planet parameters", quote="HD 1 b P 104.0", source="Table 2", page=4),
                    "pl_orbincl": CellSource(origin="planet parameters", quote="i = 88 deg", source="Sect. 3")}),
                SimpleNamespace(full_id="001002001", provenance={
                    "pl_orbincl": CellSource(origin="planet parameters", quote="both at i = 88", source="Sect. 3")})]
        evidence = ref.evidence_of(rows)
        ref.write_csv(comp, path, paper="doe2030", evidence=evidence)
        d = next(l for l in csv.DictReader(open(path)) if l["parameter"] == "pl_orbper" and l["found"] == "104.0")
        assert (d["quote"], d["quote_source"]) == ("HD 1 b P 104.0", "Table 2, p. 4"), d
        assert ref.evidence_text(evidence[("001001001", "pl_orbper")]) == "HD 1 b P 104.0 (Table 2, p. 4)"

        view = ReferenceView()
        view.show_comparison(comp, paper="doe2030", run_dir=tmp, evidence=evidence)
        app.processEvents()
        text = view.toPlainText()
        assert "Compared with the NASA Exoplanet Archive" in text
        for heading in ("Differs from the NASA Exoplanet Archive  (1)", "Found, not in the NASA Exoplanet Archive  (3)",
                        "In the NASA Exoplanet Archive, not found  (1)", "Minor differences"):
            assert heading in text, text
        assert "pl_orbper | 104 | 100 | +4 (+4 %) | HD 1 b P 104.0 (Table 2, p. 4) | HD 1 b" in text, text
        # the same on two rows: one line, quoted differently: the first quote and how many others
        assert "pl_orbincl | 88 |  |  | i = 88 deg (Sect. 3)  (+1 other quote) | 2 rows: HD 1 b, …" in text, text
        assert "pl_rvamp |  | 50 |  |  |" in text, text                  # not found: nothing to quote
        view.group_box.setChecked(False)
        assert view.toPlainText().count("pl_orbincl | 88") == 2
        assert view.discrepancies() == 5
        out = Path(tmp) / "export"
        with patch("parameter_extractor.gui.reference_view.QFileDialog.getSaveFileName", return_value=(str(out), "")):
            saved = view.export()
        assert saved == out.with_suffix(".csv") and saved.is_file() and "6 comparisons" in view.saved_label.text()
        view.show_comparison(None)
        assert not view.export_btn.isEnabled()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
