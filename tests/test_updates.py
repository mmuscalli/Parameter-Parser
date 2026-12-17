"""The new-version check (updates.py, gui/update_check.py; the user, 2026-12-17): versions compared, the download for
this computer chosen from a release's files by name, every answer of the check (newer, current, no release yet,
failed) and the window's line and menu. No network: GitHub's answers are made up here."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from parameter_extractor import updates as u  # noqa: E402

RELEASE = {"tag_name": "v0.9.2", "html_url": "https://github.com/x/y/releases/tag/v0.9.2", "body": "What's new.",
           "published_at": "2027-01-05T10:00:00Z", "assets": [
               {"name": "RUMMAGED-0.9.2-macOS-arm64.dmg", "browser_download_url": "https://dl/arm.dmg", "size": 9,
                "digest": "sha256:ab"},
               {"name": "RUMMAGED-0.9.2-macOS-x86_64.dmg", "browser_download_url": "https://dl/intel.dmg"},
               {"name": "RUMMAGED-0.9.2-windows-setup.exe", "browser_download_url": "https://dl/win.exe"},
               {"name": "checksums.txt", "browser_download_url": "https://dl/sums.txt"},
               {"name": "no url"}]}


def test_versions():
    assert u.version_key("v0.7.36") == (0, 7, 36) and u.version_key("0.8") == (0, 8)
    assert u.version_key("1.0.0-beta") == (1, 0, 0) and u.version_key("latest") == ()
    assert u.is_newer("v0.7.37", "0.7.36") and u.is_newer("0.8", "0.7.99") and u.is_newer("1.0.1", "1.0")
    assert not u.is_newer("0.7.36", "0.7.36") and not u.is_newer("0.8.0", "0.8")
    assert not u.is_newer("0.7.9", "0.7.10") and not u.is_newer("", "0.7.1")


def test_the_download_for_this_computer():
    r = u.parse(RELEASE)
    assert r.version == "0.9.2" and r.published == "2027-01-05" and len(r.assets) == 4
    assert u.asset_for(r, "mac-apple-silicon").url == "https://dl/arm.dmg"
    assert u.asset_for(r, "mac-apple-silicon").digest == "sha256:ab"
    assert u.asset_for(r, "mac-intel").url == "https://dl/intel.dmg"
    assert u.asset_for(r, "windows").url == "https://dl/win.exe"
    assert u.asset_for(r, "") is None
    only_arm = u.Release("1", "p", assets=[u.Asset("RUMMAGED-1-macOS-arm64.dmg", "a")])
    assert u.asset_for(only_arm, "mac-intel") is None                  # never the other processor's
    assert u.this_platform() in ("mac-apple-silicon", "mac-intel", "windows", "")


def test_every_answer_of_the_check():
    newer = u.check("0.7.36", "mac-intel", fetcher=lambda: u.parse(RELEASE))
    assert newer.status == "newer" and newer.asset.url == "https://dl/intel.dmg" and "0.9.2" in newer.message
    assert newer.download_url == "https://dl/intel.dmg"
    none_here = u.check("0.7.36", "", fetcher=lambda: u.parse(RELEASE))
    assert none_here.asset is None and none_here.download_url == RELEASE["html_url"]
    assert u.check("0.9.2", fetcher=lambda: u.parse(RELEASE)).status == "current"
    assert u.check("1.0", fetcher=lambda: u.parse(RELEASE)).status == "current"      # a build ahead of the release
    nothing = u.check("0.7.36", fetcher=lambda: None)
    assert nothing.status == "none" and nothing.download_url == u.RELEASES_PAGE

    def offline():
        raise OSError("no network")
    failed = u.check("0.7.36", fetcher=offline)
    assert failed.status == "failed" and "no network" in failed.message


def _pump(app, t=0.3):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def test_the_window():
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QMessageBox
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui import update_check as uc
    opened = []
    uc.open_url = opened.append
    assert not uc.automatic_allowed()                     # never from a test or a source checkout on its own
    result = u.check("0.7.36", "mac-apple-silicon", fetcher=lambda: u.parse(RELEASE))
    banner = uc.UpdateBanner()
    assert banner.show_result(result) and not banner.isHidden()
    assert "0.9.2" in banner.label.text() and "Download for" in banner.label.text()
    banner._link("download")
    banner._link("notes")
    assert opened[-2:] == ["https://dl/arm.dmg", RELEASE["html_url"]]
    banner._link("skip")
    assert banner.isHidden() and QSettings().value(uc.SKIPPED_KEY) == "0.9.2"
    assert not uc.UpdateBanner().show_result(result)      # a skipped version isn't shown again on its own
    assert not uc.UpdateBanner().show_result(u.check("0.9.2", fetcher=lambda: u.parse(RELEASE)))
    QSettings().remove(uc.SKIPPED_KEY)

    checker = uc.Checker(check=lambda: result)
    got = []
    checker.done.connect(got.append)
    checker.start()
    end = time.time() + 5
    while not got and time.time() < end:
        _pump(app, 0.05)
    assert got and got[0] is result and float(QSettings().value(uc.LAST_KEY)) > 0

    shown = []
    QMessageBox.exec = lambda self: shown.append((self.text(), [b.text() for b in self.buttons()])) or 0
    uc.show_result(None, result)
    assert "0.9.2" in shown[-1][0] and "Skip this version" in shown[-1][1]
    uc.show_result(None, u.check("0.7.36", fetcher=lambda: None))
    assert "No version" in shown[-1][0]

    from parameter_extractor.gui import main_window
    w = main_window.MainWindow()
    assert w.update_action.text() == "Check for updates…" and w.update_banner.isHidden()
    assert w.settings_dialog.update_box.isChecked()
    w.update_checker._check = lambda: result
    w.check_for_updates()
    end = time.time() + 5
    while len(shown) < 3 and time.time() < end:
        _pump(app, 0.05)
    assert len(shown) == 3 and "0.9.2" in shown[-1][0] and w.update_banner.isHidden()   # asked: a message
    w._update_checked(result)                              # on its own at launch: the line
    assert not w.update_banner.isHidden()
    w.close()
    assert "check_for_updates_quietly" in (ROOT / "src/parameter_extractor/gui/app.py").read_text()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All update check tests passed.")
