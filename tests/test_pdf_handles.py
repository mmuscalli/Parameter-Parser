"""No PDF stays open after it is read (ingestion/pdf_parser.open_plumber): Windows can't move, delete or clean up a
file that is still open. Inside shared_layouts() -- a run's reading of its paper -- one document is shared by the
parser and the figure finder, then closed when the block ends; outside one each use closes its own. Uses the
synthetic papers in the repository (eval/synthetic_papers_2026-12/papers)."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from parameter_extractor.ingestion import pdf_parser as pp  # noqa: E402
from parameter_extractor.ingestion.figure_finder import find_figures  # noqa: E402

PAPER = ROOT / "eval" / "synthetic_papers_2026-12" / "papers" / "S1.pdf"


def test_closed_after_each_use_outside_a_run():
    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / "paper.pdf"
        shutil.copy(PAPER, pdf)
        parsed = pp.parse_pdf(str(pdf))
        find_figures(str(pdf), Path(tmp) / "figures")
        assert parsed.page_count and pp._shared.get("doc") is None
        pdf.unlink()                       # on Windows this fails while the file is open


def test_shared_inside_a_run_then_closed():
    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / "paper.pdf"
        shutil.copy(PAPER, pdf)
        with pp.shared_layouts():
            pp.parse_pdf(str(pdf))
            doc = pp._shared.get("doc")
            assert doc is not None                       # kept for the next reader...
            find_figures(str(pdf), Path(tmp) / "figures")
            assert pp._shared.get("doc") is doc          # ...which used the same document
            with pp.shared_layouts():                    # nested: still shared until the outer block ends
                pass
            assert pp._shared.get("doc") is doc
        assert pp._shared.get("doc") is None
        pdf.unlink()


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print("PASS:", t.__name__)
    print(f"{len(tests)} passed")
