"""Data Packs > Check a data pack on past runs… (gui/pack_check.py): the results folder's runs listed by data pack, the
check run in the background, both reports filled; Stop. A synthetic run made while a rule was off, one value
corrected. No API calls."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])


def _pump(until, seconds=240):
    end = time.time() + seconds
    while time.time() < end and not until():
        app.processEvents()
        time.sleep(0.05)
    return until()


def test_the_window_checks_the_ticked_runs():
    from parameter_extractor import corrections as corr
    from parameter_extractor import pack_check
    from parameter_extractor.calculators import label_values as lv
    from parameter_extractor.gui.pack_check import PackCheckWindow
    from test_pack_check import _full_run
    from test_synthetic_answers import _both, _drop, _edit, _paper_wide

    def rule_off():
        real = lv.replace_uniform_values
        lv.replace_uniform_values = lambda *a, **k: []
        return lambda: setattr(lv, "replace_uniform_values", real)
    plant = lambda d: _edit(d, "experimental_conditions", _both(  # noqa: E731
        _drop("initial_temperature_C"), _drop("sampled_temperature_C"),
        _paper_wide("initial_temperature_C", 50.0, "°C", "heated at three different temperatures of 50, 90 and 120 °C")))
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        run = _full_run("S2", tmp, plant, rule_off)          # its folder is in tmp/runs, the 'results folder'
        rows = sorted({fid for (fid, col) in pack_check._cells(run) if col == "initial_temperature_C"})
        corr.correct(run, rows[1], "initial_temperature_C", "50.0", "90.0")
        w = PackCheckWindow(run.parent, "prebiotic_chemistry")
        w.show()
        assert w.table.rowCount() == 1 and w.ticked() == [run]               # the pack's latest runs ticked
        assert "Your corrections" in w.table.horizontalHeaderItem(4).text() and w.table.item(0, 4).text() == "1"
        w.limit.setValue(2)
        w.start()
        assert not w.check_btn.isEnabled() and w.stop_btn.isVisible()
        assert _pump(w.done_running) and w.check_btn.isEnabled()
        assert w.report is not None and "1</b> now found by the app" in w.summary.text(), w.summary.text()
        whats = [w.changes.item(i, 6).text() for i in range(w.changes.rowCount())]
        assert "Your correction now found" in whats and "Changed" in whats
        planted = {(w.planted.item(i, 2).text(), w.planted.item(i, 4).text()) for i in range(w.planted.rowCount())}
        # this run's conditions answer gives the temperature once for the paper (as planted), so of its columns only the
        # per-set mineral name differs between rows (both mistakes unnoticed); the chemistry step's compounds are tried
        assert ("solid_material_name", "Not noticed") in planted, planted
        assert any(where.startswith(("Gly", "Ala")) for where, _r in planted), planted
        assert w.planted.horizontalHeaderItem(1).text() == "Step or figure"
        # nothing ticked: nothing starts
        w.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
        w.start()
        assert w.done_running() and "Tick the runs" in w.status.text()
        w.close()


def test_stop_ends_the_check():
    from parameter_extractor.gui.pack_check import PackCheckWindow
    from test_pack_check import _full_run
    with tempfile.TemporaryDirectory() as tmp:
        run = _full_run("S2", Path(tmp))
        w = PackCheckWindow(run.parent, "prebiotic_chemistry")
        w.start()
        w.stop()
        assert _pump(w.done_running) and ("Stopped" in w.status.text() or w.status.text() == "Done")
        w.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All pack-check window tests passed.")
