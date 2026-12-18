"""
Help > Report a problem… (problem_report.py, gui/report_problem.py; for internal testing): one zip
with what happened, the app and setup, the error log and a run's settings -- never keys, never the paper. No API calls.
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import json
import os
import sys
import tempfile
import time
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from parameter_extractor import problem_report as pr  # noqa: E402

KEY = "sk-ant-api03-" + "x" * 40


def _run(folder: Path, name: str) -> Path:
    run = folder / name
    (run / "figures").mkdir(parents=True)
    (run / "run_config.json").write_text(json.dumps({"paper": str(Path.home() / "Papers" / "a.pdf"),
                                                      "api_key": KEY, "model_profile": "standard"}))
    (run / "run_summary.json").write_text(json.dumps({"cost_usd": 0.12}))
    (run / "chemistry.audit.json").write_text("the paper's whole text")
    (run / "parsed_paper.json").write_text("the paper's whole text")
    (run / "chemistry.output.json").write_text('{"quote": "a quote from the paper"}')
    (run / "a_extracted.csv").write_text("full_id,initial_temperature_C\n001,25\n")
    (run / "figures" / "Fig1.png").write_bytes(b"\x89PNG")
    return run


def test_scrub():
    text = (f'key {KEY} and {{"Authorization": "Bearer abcdefghijklmnop", "server_token": "t0k3n"}} at '
            f'{Path.home()}/Documents')
    out = pr.scrub(text)
    assert KEY not in out and "abcdefghijklmnop" not in out and "t0k3n" not in out
    assert "~/Documents" in out and str(Path.home()) not in out


def test_scrub_a_windows_home_folder():
    """On Windows the home folder is C:\\Users\\name, and JSON files write it with doubled backslashes."""
    from unittest.mock import patch
    home = "C:\\Users\\ana"
    text = json.dumps({"pdf": home + "\\Papers\\a.pdf"}) + f" log: {home}\\x.txt and C:/Users/ana/y.txt"
    with patch.object(pr.Path, "home", return_value=pr.Path(home)):
        out = pr.scrub(text)
    assert "ana" not in out and out.count("~") == 3, out


def test_a_report_of_a_run_and_a_queue():
    from parameter_extractor.gui.error_log import record
    record(f"Traceback: something failed with key {KEY}")
    with tempfile.TemporaryDirectory() as d:
        run = _run(Path(d), "a_20261217-120000")
        dest = Path(d) / "out" / "report.zip"
        report = pr.build(dest, "It stopped.", run, include_results=False, info={"Data pack": "prebiotic_chemistry"})
        with zipfile.ZipFile(dest) as z:
            names = set(z.namelist())
            text = "".join(z.read(n).decode() for n in names)
        assert {"what_happened.txt", "about.txt", "errors.log", "manifest.txt",
                "runs/a_20261217-120000/run_config.json", "runs/a_20261217-120000/run_summary.json",
                "runs/a_20261217-120000/files.txt"} <= names
        assert not any(n.endswith((".audit.json", "parsed_paper.json", ".png", ".output.json", ".csv"))
                       for n in names)                                   # no paper, no results unless asked
        assert KEY not in text and "the paper's whole text" not in text and "Data pack: prebiotic_chemistry" in text
        assert "a.pdf" in text and "Fig1.png" in text                    # the folder's files listed by name
        home = str(Path.home())
        assert home not in text and json.dumps(home)[1:-1] not in text    # the home folder as '~', also in JSON
        assert any("results not included" in why for _f, why in report.left_out)
        # with results; a queue: its papers' folders too
        queue = Path(d) / "queue_20261217"
        queue.mkdir()
        (queue / "queue.json").write_text("{}")
        _run(queue, "b_20261217-120100")
        pr.build(dest, "", queue, include_results=True)
        with zipfile.ZipFile(dest) as z:
            names = set(z.namelist())
            text = "".join(z.read(n).decode() for n in names)
        assert {"runs/queue_20261217/queue.json", "runs/queue_20261217/b_20261217-120100/run_config.json",
                "runs/queue_20261217/b_20261217-120100/chemistry.output.json",
                "runs/queue_20261217/b_20261217-120100/a_extracted.csv"} <= names
        assert not any(n.endswith((".audit.json", "parsed_paper.json")) for n in names) and KEY not in text


def test_the_dialog():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui.report_problem import ReportProblemDialog
    with tempfile.TemporaryDirectory() as d:
        run = _run(Path(d), "c_20261217-130000")
        w = ReportProblemDialog(None, run, {"Data pack": "exoplanets"})
        w.show()
        app.processEvents()
        time.sleep(0.05)
        assert w.run_edit.text() == str(run) and not w.results_box.isChecked() and not w.show_btn.isVisible()
        w.what.setPlainText("Wrong temperature on row 2.")
        dest = w.save(Path(d) / "r.zip")
        assert dest.is_file() and w.show_btn.isVisible() and str(dest) in w.done_label.text()
        with zipfile.ZipFile(dest) as z:
            assert z.read("what_happened.txt").decode().startswith("Wrong temperature")
        w.reject()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All problem report tests passed.")
