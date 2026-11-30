"""Sharing data packs (pack_sharing.py; the user, 2026-11-29): one .rummagedpack file with the pack, its modules of the
user's own, what reviews remembered for it and its 'Must answer' columns; importing it as a new pack, a copy, or in
place of the user's own; a module of the same id but different content renamed; files that aren't a data pack
refused before anything is written. No API calls."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from parameter_extractor import modules, pack_sharing as ps, packs, parameter_checks  # noqa: E402
from parameter_extractor.registry import STANDARD, VariableRegistry, default_registry_path  # noqa: E402

DATA = Path(os.environ["PARAMETER_EXTRACTOR_DATA_DIR"])


def _module(mid: str, label: str, rule: str) -> Path:
    folder = modules.user_modules_dir() / mid
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "module.json").write_text(json.dumps({"id": mid, "label": label, "row_rules": [rule]}))
    modules.clear_cache()
    return folder


def _remove(pack_id: str) -> None:
    shutil.rmtree(packs.user_packs_dir() / pack_id, ignore_errors=True)


def _sender_pack() -> packs.Pack:
    """A pack of the user's own linking one of their modules and two of the app's, with remembered entries for it
    (and one for every pack, which stays out) and 'Must answer' columns."""
    _module("my_cells", "My cells", "One row per cell line.")
    pack = packs.create_pack("cell_growth", "Cell growth", "Growth of cell lines")
    manifest = json.loads((pack.folder / "pack.json").read_text())
    manifest["modules"] = ["analysis", "my_cells", "kinetics"]
    manifest["module_settings"] = {"my_cells": {"rules": ["Only adherent lines."]}}
    (pack.folder / "pack.json").write_text(json.dumps(manifest, indent=2))
    reg = VariableRegistry(default_registry_path(), "cell_growth")
    reg.add_column("doubling_time_hr", "parameter", note="accepted")
    reg.add_column("plate_coating", "parameter", area=STANDARD)
    reg.add_alias("parameter", "doubling time", "doubling_time_hr")
    reg.remember_compound("HeLa medium", 0, ["DMEM"])
    reg.save()
    parameter_checks.set_marked("cell_growth", ["doubling_time_hr", "duration_hr"])
    return packs.available()["cell_growth"]


def test_export_and_import_round_trip():
    with tempfile.TemporaryDirectory() as tmp:
        _sender_pack()
        out = ps.export_pack("cell_growth", Path(tmp) / "Cell growth")
        assert out.name == "Cell growth.rummagedpack"
        with zipfile.ZipFile(out) as z:
            names = set(z.namelist())
            kept = json.loads(z.read("remembered.json"))
        assert {"manifest.json", "pack/pack.json", "modules/my_cells/module.json", "remembered.json",
                "must_answer.json"} <= names
        assert not any(n.startswith("modules/analysis") for n in names)              # the app's own: not bundled
        assert set(kept["columns"]) == {"doubling_time_hr"} and "plate_coating" not in kept["columns"]
        info = ps.read_package(out)
        assert (info.pack_id, info.label) == ("cell_growth", "Cell growth") and info.modules[0]["id"] == "my_cells"
        assert set(info.app_modules) >= {"analysis", "kinetics"} and info.remembered["columns"] == 1
        assert info.must_answer == ["doubling_time_hr", "duration_hr"]

        # the receiver: nothing of the sender's (another app data folder)
        _remove("cell_growth")
        shutil.rmtree(modules.user_modules_dir())
        default_registry_path().unlink()
        (DATA / "must_answer.json").unlink()
        modules.clear_cache()
        result = ps.import_pack(out)
        assert result.pack_id == "cell_growth" and result.modules_added == ["my_cells"] and not result.problems, \
            result.problems
        pack = packs.available()["cell_growth"]
        assert [m.id for m in pack.modules if m.id == "my_cells"] == ["my_cells"]
        reg = VariableRegistry(default_registry_path(), "cell_growth")
        assert "doubling_time_hr" in reg.added_columns and reg.alias_for("parameter", "doubling time")
        assert "HeLa medium" in reg.compounds()
        assert parameter_checks.marked(pack) == ["doubling_time_hr", "duration_hr"]

        # again: the id is taken -> refused, a copy under a new id, or in place of the user's own (kept first)
        try:
            ps.import_pack(out)
            raise AssertionError("a taken id is refused")
        except ps.PackShareError as e:
            assert "already exists" in str(e)
        copy = ps.import_pack(out, new_id=ps.free_id("cell_growth"), label="Cell growth (imported)")
        assert copy.pack_id == "cell_growth_2" and copy.modules_reused == ["my_cells"] and not copy.modules_added
        reg = VariableRegistry(default_registry_path(), "cell_growth_2")
        assert reg.is_known_column("doubling_time_hr") and reg.column_area("doubling_time_hr") == STANDARD
        again = ps.import_pack(out, replace=True)
        assert again.replaced_backup is not None and (again.replaced_backup / "pack.json").is_file()
        try:
            ps.import_pack(out, new_id="prebiotic_chemistry", replace=True)        # the app's own: never replaced
            raise AssertionError("the app's own pack can't be replaced")
        except ps.PackShareError as e:
            assert "app's own" in str(e)
        _remove("cell_growth"), _remove("cell_growth_2")


def test_a_different_module_of_the_same_id_is_renamed():
    with tempfile.TemporaryDirectory() as tmp:
        _sender_pack()
        out = ps.export_pack("cell_growth", Path(tmp) / "x.rummagedpack")
        _remove("cell_growth")
        _module("my_cells", "Someone else's cells", "Another rule.")              # the receiver's own, different
        result = ps.import_pack(out)
        assert result.modules_renamed == {"my_cells": "my_cells_2"} and result.modules_added == ["my_cells_2"]
        manifest = json.loads((result.folder / "pack.json").read_text())
        assert "my_cells_2" in manifest["modules"] and "my_cells" not in manifest["modules"]
        assert list(manifest["module_settings"]) == ["my_cells_2"]
        assert modules.available()["my_cells"].label == "Someone else's cells"    # theirs untouched
        assert modules.available()["my_cells_2"].manifest.row_rules == ["One row per cell line."]
        _remove("cell_growth")


def _zip(path: Path, files: dict) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return path


def test_files_that_arent_a_data_pack_are_refused():
    manifest = json.dumps({"format": 1, "pack": {"id": "evil", "label": "Evil"}})
    pack_json = json.dumps({"id": "evil", "label": "Evil"})
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        cases = {
            "slip": {"manifest.json": manifest, "pack/pack.json": pack_json, "pack/../../escape.json": "{}"},
            "code": {"manifest.json": manifest, "pack/pack.json": pack_json, "pack/run.py": "import os"},
            "stray": {"manifest.json": manifest, "pack/pack.json": pack_json, "elsewhere/a.json": "{}"},
            "absolute": {"manifest.json": manifest, "pack/pack.json": pack_json, "/etc/x.json": "{}"},
            "empty": {"manifest.json": manifest},
            "newer": {"manifest.json": json.dumps({"format": 99, "app_version": "9.0"}), "pack/pack.json": pack_json},
        }
        for name, files in cases.items():
            path = _zip(tmp / f"{name}.rummagedpack", files)
            try:
                ps.import_pack(path)
                raise AssertionError(f"{name}: imported")
            except ps.PackShareError as e:
                assert str(e), name
        (tmp / "not.rummagedpack").write_text("hello")
        try:
            ps.read_package(tmp / "not.rummagedpack")
            raise AssertionError("not a zip")
        except ps.PackShareError as e:
            assert "isn't a data pack file" in str(e)
        assert not (packs.user_packs_dir() / "evil").exists() and not (tmp.parent / "escape.json").exists()
        # a module the app doesn't have (a newer version's): said plainly, nothing written
        good = json.dumps({"format": 1, "app_version": "9.0", "pack": {"id": "later", "label": "Later"},
                           "app_modules": ["quantum_widgets"]})
        path = _zip(tmp / "later.rummagedpack", {"manifest.json": good, "pack/pack.json": pack_json})
        try:
            ps.import_pack(path)
            raise AssertionError("a missing module is refused")
        except ps.PackShareError as e:
            assert "quantum_widgets" in str(e) and "Update the app" in str(e)


def test_the_command_line():
    with tempfile.TemporaryDirectory() as tmp:
        _sender_pack()
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        cli = [sys.executable, "-m", "parameter_extractor.cli"]
        out = subprocess.run(cli + ["--export-pack", "cell_growth", str(Path(tmp) / "c")], env=env,
                             capture_output=True, text=True)
        assert out.returncode == 0 and "c.rummagedpack" in out.stdout, out.stderr
        back = subprocess.run(cli + ["--import-pack", str(Path(tmp) / "c.rummagedpack")], env=env,
                              capture_output=True, text=True)
        assert back.returncode == 0 and "installed as 'cell_growth_2'" in back.stdout, back.stdout + back.stderr
        bad = subprocess.run(cli + ["--import-pack", str(Path(tmp) / "missing.rummagedpack")], env=env,
                             capture_output=True, text=True)
        assert bad.returncode == 1 and "Error:" in bad.stderr
        _remove("cell_growth"), _remove("cell_growth_2")


def test_the_import_window():
    from PySide6.QtWidgets import QApplication
    from parameter_extractor.gui.pack_share import ImportDialog
    app = QApplication.instance() or QApplication([])  # noqa: F841
    with tempfile.TemporaryDirectory() as tmp:
        _sender_pack()
        out = ps.export_pack("cell_growth", Path(tmp) / "c")
        info = ps.read_package(out)
        d = ImportDialog(info)                                   # its id is taken (the sender's own here)
        assert d.copy_btn.isChecked() and d.pack_id == "cell_growth_2" and d.label_edit.text().endswith("(imported)")
        d.replace_btn.setChecked(True)
        assert d.replace and d.pack_id == "cell_growth" and d.label_edit.text() == "Cell growth"
        _remove("cell_growth")
        d = ImportDialog(info)                                   # free: no choice to make
        assert d.copy_btn is None and d.pack_id == "cell_growth" and not d.replace


def test_menus_buttons_and_the_finder():
    src = (ROOT / "src/parameter_extractor/gui/main_window.py").read_text()
    assert "Import a data pack…" in src and "Export a data pack…" in src and "_dropped_packs" in src
    assert "org.rummaged.datapack" in (ROOT / "packaging/parameter_extractor.spec").read_text()
    assert "QEvent.Type.FileOpen" in (ROOT / "src/parameter_extractor/gui/app.py").read_text()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All data-pack sharing tests passed.")
