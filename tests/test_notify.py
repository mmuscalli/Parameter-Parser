"""A notice when a long run ends while the app is in the background (W5, 2026-11-29): not for short runs, not while
the window is in front, not when turned off in Settings; a run waiting for a review keeps its start. No API calls."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

app = QApplication.instance() or QApplication([])

from parameter_extractor.gui import notify  # noqa: E402


def test_when_a_notice_is_given():
    window = QWidget()
    on = [True]
    n = notify.Notifier(window, enabled=lambda: on[0])
    with patch.object(n, "in_front", lambda: False):
        assert not n.notify("Run finished", "never started")                # no run
        n.start()
        assert not n.notify("Run finished", "a short run") and n.started is None
        n.started = time.time() - notify.MIN_SECONDS - 1                    # a long run in the background
        assert n.notify("Waiting for your review", "figures", ended=False) and n.started is not None
        assert n.notify("Run finished", "12 rows") and n.started is None
        assert n.sent == [("Waiting for your review", "figures"), ("Run finished", "12 rows")]
        n.started, on[0] = time.time() - 600, False                         # turned off in Settings
        assert not n.notify("Run finished", "off")
    on[0] = True
    n.started = time.time() - 600
    with patch.object(n, "in_front", lambda: True):                         # watching: nothing
        assert not n.notify("Run finished", "in front")


def test_the_window_uses_it():
    from parameter_extractor.gui import main_window
    w = main_window.MainWindow()
    assert w.settings_dialog.notify_box.isChecked() and w.notifier.enabled()
    w.settings_dialog.notify_box.setChecked(False)
    assert not w.notifier.enabled()
    src = Path(main_window.__file__).read_text()
    assert src.count("self.notifier.start()") >= 4 and "self.notifier.notify(" in src
    w.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All notification tests passed.")
