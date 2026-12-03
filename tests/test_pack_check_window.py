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
        # a changed value opens in the Flagged values view: the rebuilt run (read-only), or the saved run
        w._open_modal = False
        row = next(i for i in range(w.changes.rowCount()) if w.changes.item(i, 6).text() == "Your correction now found")
        fid, col = w.changes.item(row, 1).text(), w.changes.item(row, 2).text()
        rebuilt = Path(w._change_rows[row][0].rebuilt)
        assert rebuilt.is_dir() and rebuilt != run
        fv = w.open_value(row)
        assert fv.read_only and fv._cell == (fid, col) and "(a check's rebuild)" in fv.windowTitle()
        assert "is now 90.0" in fv.note_label.text() and not fv.change_btn.isVisible()
        assert "can't be corrected" in fv.howto.text()
        assert "This value" in fv.details.toPlainText()
        fv.close()
        fv = w.open_value(row, saved=True)
        assert not fv.read_only and fv._cell == (fid, col) and Path(fv.result.run_dir) == run
        fv.close()
        # nothing ticked: nothing starts
        w.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
        w.start()
        assert w.done_running() and "Tick the runs" in w.status.text()
        w.reject()
        assert not rebuilt.exists()                                    # the rebuilt runs go with the window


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


def test_an_unflagged_value_opens_too():
    """The Flagged values view at a value with no flag: its row and column are shown and it is selected."""
    from parameter_extractor import run_folder
    from parameter_extractor.gui.flagged_values import FlaggedValuesWindow
    from test_pack_check import _full_run
    with tempfile.TemporaryDirectory() as tmp:
        run = _full_run("S2", Path(tmp))
        result = run_folder.load_result(run)
        plain = FlaggedValuesWindow(result)
        flagged = set(plain.cell_flags)
        fid = sorted({fid for fid, _c in flagged})[0] if flagged else "002001001"
        target = next((fid, c) for c in ("initial_pH", "solid_material_name", "initial_Gly_aq_mM")
                      if (fid, c) not in flagged and c in plain.header)
        plain.close()
        w = FlaggedValuesWindow(result, focus=target, read_only=True, note="why")
        assert w._cell == target and "No flags on this value" in w.details.toPlainText()
        assert w.note_label.text() == "why" and w.note_label.isVisibleTo(w)
        w.close()


def test_the_chain_of_windows_hands_input_back():
    """The check window (modal) -> a value's Flagged values view (modal over it) -> closed in turn: no modal window is
    left (the window-chain rule, tests/test_window_chains.py)."""
    from PySide6.QtCore import QTimer
    from parameter_extractor import pack_check
    from parameter_extractor.gui.pack_check import PackCheckWindow
    from test_pack_check import _full_run
    with tempfile.TemporaryDirectory() as tmp:
        run = _full_run("S2", Path(tmp))
        w = PackCheckWindow(run.parent, "prebiotic_chemistry")
        w.plant_box.setChecked(False)
        seen = []

        def step(i):
            active = QApplication.activeModalWidget()
            if i == 0:
                w.start()
                QTimer.singleShot(100, lambda: wait())
            elif i == 1:
                seen.append(type(active).__name__)
                active.close()
                QTimer.singleShot(200, lambda: step(2))
            elif i == 2:
                seen.append(type(active).__name__)
                active.reject()

        def wait():
            if not w.done_running():
                QTimer.singleShot(100, wait)
                return
            # an unchanged run: any of its values stands in for a changed one
            fid = sorted(k[0] for k in pack_check._cells(Path(w.report.changes[0].rebuilt)))[0]
            w._change_rows = [(w.report.changes[0], pack_check.Change(fid, "initial_pH", "", ""))]
            QTimer.singleShot(300, lambda: step(1))
            w.open_value(0)                               # modal: runs until step 1 closes it
        QTimer.singleShot(200, lambda: step(0))
        w.exec()
        _pump(lambda: True, 0.5)
        assert seen == ["FlaggedValuesWindow", "PackCheckWindow"], seen
        assert QApplication.activeModalWidget() is None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All pack-check window tests passed.")
