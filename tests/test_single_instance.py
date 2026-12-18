"""One running app on Windows (gui/single_instance.py): a later launch hands its files to the running one and exits;
with none running it starts normally. Elsewhere the pipe is replaced by a Unix socket, so the test runs on every system;
the window side (bring_to_front) on an offscreen window. On Windows the test uses real named pipes."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from parameter_extractor.gui import single_instance as si  # noqa: E402

app = QApplication.instance() or QApplication([])


def pump(until, seconds=5.0):
    end = time.time() + seconds
    while time.time() < end and not until():
        app.processEvents()
        time.sleep(0.02)
    return until()


def with_socket(fn):
    def wrapped():
        folder = tempfile.mkdtemp(prefix="si-")
        saved = si.enabled, si.address
        si.enabled = lambda: True
        unique = os.path.basename(folder)
        if sys.platform == "win32":          # a real named pipe, one per test
            si.address = lambda tag="": rf"\\.\pipe\rummaged-test-{unique}-{tag or 'app'}"
        else:                                # a Unix socket in its place
            si.address = lambda tag="": os.path.join(folder, f"pipe-{tag or 'app'}")
        try:
            fn()
        finally:
            si.enabled, si.address = saved
    wrapped.__name__ = fn.__name__
    return wrapped


@with_socket
def test_no_running_app_means_start_normally():
    assert si.hand_over(["a.rummagedpack"]) is False


@with_socket
def test_files_reach_the_running_app():
    receiver = si.Receiver()
    got = []
    receiver.received.connect(got.append)
    try:
        # the later launch runs in another process in real use; its call blocks until the running app answers
        import threading
        answer = []
        threading.Thread(target=lambda: answer.append(si.hand_over([r"C:\x\lab.rummagedpack"])), daemon=True).start()
        assert pump(lambda: got and answer), "the running app never received the files"
        assert got == [[r"C:\x\lab.rummagedpack"]] and answer == [True]
        # a launch with no files: the running app just comes to the front
        threading.Thread(target=lambda: si.hand_over([]), daemon=True).start()
        assert pump(lambda: len(got) == 2) and got[1] == []
    finally:
        receiver.close()
    # the developer build has its own pipe: the public app's isn't asked
    assert si.hand_over(["b.rummagedflags"], tag="dev") is False


@with_socket
def test_a_second_listener_does_not_break_start_up():
    first, second = si.Receiver(), si.Receiver()
    try:
        assert first.listener is not None
    finally:
        first.close()
        second.close()


def test_off_on_other_systems():
    if sys.platform == "win32":
        return
    assert si.enabled() is False and si.hand_over(["a.rummagedpack"]) is False
    assert si.Receiver().listener is None


def test_bring_to_front_restores_a_minimised_window():
    w = QWidget()
    w.showMinimized()
    app.processEvents()
    si.bring_to_front(w)
    app.processEvents()
    assert w.isVisible() and not w.isMinimized()
    w.close()


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(f"{len(tests)} passed")
