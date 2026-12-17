"""Sharing flag profiles (flag_sharing.py; the user, 2026-12-17): one .rummagedflags file each way, or a profile
bundled in a data pack file; everything checked before it's added (unknown kinds, conditions and rule types left out
and named; a newer format refused); a profile of the same name gets '(imported)'; the one in use only changes when
asked. The Flags window's Import… / Export…, the Flags menu, drop and the Finder. No API calls."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from parameter_extractor import flag_rules, flag_settings as fs, flag_sharing as share  # noqa: E402
from parameter_extractor import pack_sharing as ps, packs  # noqa: E402

PACK = "exoplanets"


def _sender() -> fs.Profile:
    """A profile of the user's own: a hidden kind with its own words, a group, a condition and a rule."""
    rule = flag_rules.blank("range")
    rule.update(id="hot", name="Too hot", columns="temperature_C", high=300.0)
    kind = next(iter(fs.CATALOGUE))
    p = fs.Profile("lab_a", "Lab A flags", kinds={kind: {"shown": "hidden", "label": "Ours", "group": "mine"},
                                                  "rule.hot": {"shown": "note"}},
                   conditions={"set_gap.min_rows": 5}, groups={"mine": "Our group"}, rules=[rule])
    fs.save([p], fs.BUILT_IN)
    return p


def _reset() -> None:
    fs.save([], fs.BUILT_IN)


def test_round_trip():
    p = _sender()
    with tempfile.TemporaryDirectory() as tmp:
        out = share.export_profile("lab_a", Path(tmp) / "lab")
        assert out.suffix == share.SUFFIX and out.is_file()
        data = json.loads(out.read_text())
        assert data["kind"] == "flag_profile" and "id" not in data["profile"]
        shared = share.read_file(out)
        assert not shared.left_out and not shared.unusable_rules
        assert "1 rule(s) of its own" in shared.summary()
        done = share.import_file(out)
        assert done.name == "Lab A flags (imported)" and done.id != "lab_a"        # the name was taken
        got = fs.get(done.id)
        assert got.kinds == p.kinds and got.conditions == p.conditions and got.groups == p.groups
        assert [r["id"] for r in got.rules] == ["hot"]
        assert fs.active_id() == fs.BUILT_IN                                     # not used unless asked
        again = share.import_file(out, name="Used", use=True)
        assert fs.active_id() == again.id
        # replacing one of the user's own: the old one kept
        replaced = share.import_file(out, name="Lab A", replace="lab_a")
        assert replaced.id == "lab_a" and replaced.replaced_backup.is_file()
        assert fs.get("lab_a").name == "Lab A"
        try:
            share.export_profile(fs.BUILT_IN, Path(tmp) / "x")
            raise AssertionError("the built-in profile exported")
        except share.FlagShareError as e:
            assert "every copy of the app" in str(e)
    _reset()


def test_what_this_version_cant_use_is_left_out():
    kind = next(iter(fs.CATALOGUE))
    good = flag_rules.blank("range")
    good.update(id="ok", columns="x", low=1.0)
    unfinished = flag_rules.blank("range")
    unfinished.update(id="todo", name="Not done")
    data = {"format": 1, "kind": "flag_profile", "app_version": "9.9", "profile": {
        "name": "  Theirs  ", "groups": {"g": "G", "": "no id"},
        "kinds": {kind: {"shown": "loud", "label": "L", "group": "nowhere"}, "from_the_future": {"shown": "hidden"},
                  "rule.ok": {"shown": "note"}, "rule.gone": {"shown": "note"}},
        "conditions": {"set_gap.min_rows": "4", "set_gap.nope": 2, "out_of_range.temperature_max": 1e9,
                       "low_confidence.below": "low", "figure_axis.tolerance": True},
        "rules": [good, unfinished, {"id": "weird", "type": "telepathy"}, {"no": "id"}]}}
    s = share.check(data)
    assert s.name == "Theirs" and s.groups == {"g": "G"}
    assert s.kinds == {kind: {"label": "L"}, "rule.ok": {"shown": "note"}}      # bad shown / group dropped
    assert s.conditions == {"set_gap.min_rows": 4}
    words = " ".join(s.left_out)
    for left in ("from_the_future", "rule.gone", "set_gap.nope", "telepathy", "temperature_max",
                 "figure_axis.tolerance"):
        assert left in words or left == "telepathy" and "weird" in words, left
    assert [r["id"] for r in s.rules] == ["ok", "todo"] and s.unusable_rules and "Not done" in s.unusable_rules[0]
    for bad in ([], {"kind": "data_pack"}, {"kind": "flag_profile", "profile": "x"}):
        try:
            share.check(bad)
            raise AssertionError(f"accepted {bad}")
        except share.FlagShareError:
            pass
    try:
        share.check({"format": 99, "kind": "flag_profile", "profile": {}, "app_version": "9.0"})
        raise AssertionError("a newer format accepted")
    except share.FlagShareError as e:
        assert "newer version" in str(e)
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "x.rummagedflags"
        f.write_text("not json")
        try:
            share.read_file(f)
            raise AssertionError("not JSON accepted")
        except share.FlagShareError as e:
            assert "not JSON" in str(e)


def test_bundled_in_a_data_pack():
    _sender()
    with tempfile.TemporaryDirectory() as tmp:
        plain = ps.export_pack(PACK, Path(tmp) / "plain")
        assert "flag_profile.json" not in zipfile.ZipFile(plain).namelist()
        assert ps.read_package(plain).flag_profile == ""
        out = ps.export_pack(PACK, Path(tmp) / "with_flags", flag_profile="lab_a")
        assert "flag_profile.json" in zipfile.ZipFile(out).namelist()
        info = ps.read_package(out)
        assert info.flag_profile == "Lab A flags"
        _reset()
        result = ps.import_pack(out, new_id="flags_bundle_test")
        try:
            assert result.flag_profile is not None and result.flag_profile.name == "Lab A flags"
            assert fs.get(result.flag_profile.id).conditions == {"set_gap.min_rows": 5}
            assert fs.active_id() == fs.BUILT_IN
            result2 = ps.import_pack(out, new_id="flags_bundle_test2", flag_profile=False)
            assert result2.flag_profile is None and len(fs.profiles()) == 2
            result3 = ps.import_pack(out, new_id="flags_bundle_test3", use_flag_profile=True)
            assert fs.active_id() == result3.flag_profile.id
            assert result3.flag_profile.name == "Lab A flags (imported)"
            # a broken profile stops the import before anything is written
            broken = Path(tmp) / "broken.rummagedpack"
            with zipfile.ZipFile(out) as src, zipfile.ZipFile(broken, "w") as dst:
                for item in src.infolist():
                    data = src.read(item)
                    dst.writestr(item, b'{"kind": "nope"}' if item.filename == "flag_profile.json" else data)
            try:
                ps.import_pack(broken, new_id="flags_bundle_broken")
                raise AssertionError("a broken flag profile imported")
            except ps.PackShareError as e:
                assert "flag profile" in str(e)
            assert not (packs.user_packs_dir() / "flags_bundle_broken").exists()
        finally:
            for pid in ("flags_bundle_test", "flags_bundle_test2", "flags_bundle_test3"):
                shutil.rmtree(packs.user_packs_dir() / pid, ignore_errors=True)
            try:
                ps.export_pack(PACK, Path(tmp) / "x", flag_profile="nobody")
                raise AssertionError("an unknown profile exported")
            except ps.PackShareError:
                pass
    _reset()


def test_the_command_line():
    _sender()
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "lab.rummagedflags"
        run = subprocess.run([sys.executable, "-m", "parameter_extractor.cli", "--export-flag-profile", "lab_a",
                              str(out)], capture_output=True, text=True, env=env, cwd=tmp)
        assert run.returncode == 0 and out.is_file(), run.stderr
        run = subprocess.run([sys.executable, "-m", "parameter_extractor.cli", "--import-flag-profile", str(out)],
                             capture_output=True, text=True, env=env, cwd=tmp)
        assert run.returncode == 0 and "(imported)" in run.stdout, run.stdout + run.stderr
    _reset()


def _pump(app, t=0.3):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def test_the_flags_window_and_the_menu():
    from PySide6.QtWidgets import QApplication, QMessageBox
    app = QApplication.instance() or QApplication([])
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
    QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
    _sender()
    from parameter_extractor.gui.flags_window import FlagsWindow
    with tempfile.TemporaryDirectory() as tmp:
        w = FlagsWindow()
        w.show()
        _pump(app)
        w.profile_list.setCurrentRow(0)                       # the built-in profile: nothing to export
        assert not w.export_btn.isEnabled() and w.export_profile(Path(tmp) / "no") is None
        w.profile_list.setCurrentRow(1)
        assert w.export_btn.isEnabled()
        w._renamed("Lab A, edited")                          # exported as it is now, saved or not
        out = w.export_profile(Path(tmp) / "edited")
        assert json.loads(out.read_text())["profile"]["name"] == "Lab A, edited"
        n = len(w.profiles)
        new = w.import_profile(out)
        assert new is not None and len(w.profiles) == n + 1 and w.profile().id == new.id
        assert new.name == "Lab A, edited (imported)"
        assert len(fs.profiles()) == 2                         # nothing saved until Save
        w._save()
        assert len(fs.profiles()) == 3
        from parameter_extractor.gui.flags_window import tour_steps
        assert w.import_btn in tour_steps(w)[1].targets()
        w.close()
    src = (ROOT / "src/parameter_extractor/gui/main_window.py").read_text()
    assert "Import a flag profile…" in src and "_dropped_flags" in src
    assert "org.rummaged.flagprofile" in (ROOT / "packaging/parameter_extractor.spec").read_text()
    assert ".rummagedflags" in (ROOT / "src/parameter_extractor/gui/app.py").read_text()
    from parameter_extractor.gui import flag_share
    _sender()                                                 # the saved profiles as at first
    with tempfile.TemporaryDirectory() as tmp:
        out = share.export_profile("lab_a", Path(tmp) / "x")
        dialog = flag_share.ImportFlagsDialog(share.read_file(out))
        assert dialog.name_edit.text() == "Lab A flags (imported)" and not dialog.use_box.isChecked()
        dialog.close()
    _reset()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All flag-profile sharing tests passed.")
