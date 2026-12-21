"""
Long paper names (reference managers name PDFs "Author et al. - Year - The whole title…") must not push a run's
files past Windows' 260-character path limit: folders and dataset files use a short form of the name
(file_names.py), while the paper keeps its whole name in the results. A reference run replayed from a PDF with a
long name writes short names, the same dataset, and opens again with the whole name.

Run with: python tests/test_file_names.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import json
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "src"))

from parameter_extractor import api_client, packs  # noqa: E402
from parameter_extractor.config.run_config import RunConfig  # noqa: E402
from parameter_extractor.errors import PaperSourceError  # noqa: E402
from parameter_extractor.file_names import LIMIT, safe_component, short_name  # noqa: E402
from parameter_extractor.ingestion import arxiv_source as ax  # noqa: E402
from test_pipeline_offline import make_replay  # noqa: E402

REF = ROOT / "runs" / "reference" / "kim2017"
PAPERS = ROOT.parent / "Paper Files"
LONG = ("Kim and Benner - 2017 - Prebiotic stereoselective synthesis of linear and cyclic peptides "
        "in wet-dry cycles on mineral surfaces, a long title")


def test_short_names():
    assert short_name("kim2017") == "kim2017"
    assert short_name("x" * 40) == "x" * 40
    s = short_name(LONG)
    assert len(s) <= LIMIT and LONG.startswith(s) and not s.endswith((" ", "-", ".")), s
    assert s == "Kim and Benner - 2017 - Prebiotic", s       # cut at a word boundary
    assert short_name("y" * 90) == "y" * LIMIT                   # one long word: cut at the limit
    assert short_name("A title ending in dots....") == "A title ending in dots"   # Windows drops them anyway
    assert short_name("   ") == "paper"
    assert safe_component('a:b/c?d*e"f') == "a_b_c_d_e_f"
    assert len(safe_component(LONG.replace(" ", "_"))) <= LIMIT


def test_a_long_named_paper_writes_short_names():
    from parameter_extractor import run_folder
    from parameter_extractor.pipeline import run_pipeline
    m = json.loads((REF / "reference.json").read_text())
    pdf = PAPERS / m["pdf"]
    assert pdf.is_file(), f"{pdf} not found"
    def offline(*args, **kwargs):
        raise PaperSourceError("a replay doesn't use the network")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        long_pdf = tmp / f"{LONG}.pdf"
        shutil.copy(pdf, long_pdf)
        cfg = RunConfig.from_settings(api_key="replay-not-a-real-key", output_dir=tmp / "out", pack=m["pack"],
                                      online_checks=m["online_checks"], use_pubchem=False, registry_path=None)
        try:
            with patch.object(api_client, "_send", make_replay(REF)), patch.object(ax, "_get", offline):
                result = run_pipeline(long_pdf, cfg)
        finally:
            packs.activate("prebiotic_chemistry")
        short = short_name(LONG)
        assert result.paper_id == LONG
        assert result.run_dir.name.startswith(short + "_") and len(result.run_dir.name) < LIMIT + 20
        for suffix in ("_extracted.csv", "_observations.csv", "_columns.csv", "_record.json"):
            assert (result.run_dir / f"{short}{suffix}").is_file(), suffix
        longest = max(len(str(p.relative_to(result.run_dir))) for p in result.run_dir.rglob("*"))
        assert longest < 100, longest
        assert result.csv_path.read_text() == (REF / "expected_extracted.csv").read_text()
        record = json.loads(result.record_path.read_text())
        assert json.dumps(record).count(LONG) >= 1                # the whole name is kept in the record
        opened = run_folder.load_result(result.run_dir)
        assert opened.paper_id == LONG and opened.observations_path is not None and opened.record_path is not None


def test_unwritable_dataset_is_a_plain_error():
    from parameter_extractor.pipeline import _write_failed
    e = FileNotFoundError(2, "No such file or directory", "C:\\Users\\x\\" + "d" * 240 + "\\a_extracted.csv")
    msg = _write_failed(Path("."), e)
    assert "shorter path" in msg and "Rebuild a run's dataset" in msg, msg
    msg = _write_failed(Path("out"), PermissionError(13, "Permission denied", "out/a_extracted.csv"))
    assert "can be written to" in msg and "Permission denied" in msg, msg


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok {name}")
