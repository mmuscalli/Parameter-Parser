"""Setting up a local model: the advice for a computer's graphics memory, the download and the fit
check against a fake Ollama, the profile they make, the setup page, the Models window's walkthroughs and the main tour's
branch into it. No network beyond 127.0.0.1, no real Ollama."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from parameter_extractor import errors, hardware, model_profiles as mp, model_setup  # noqa: E402

GB = 1_000_000_000


class FakeOllama:
    """/api/version, /api/tags, /api/pull (streamed), /api/generate (load / unload), /api/ps, /api/show. The model
    fits on the GPU up to `fits_up_to` tokens of context; above that a quarter of it spills to the CPU."""

    def __init__(self, fits_up_to=65536, pull_error=""):
        self.installed, self.loaded, self.posts = ["gemma3:12b"], [], []
        self.fits_up_to, self.pull_error = fits_up_to, pull_error
        self.slow = 0.0                  # seconds before /api/version answers (an address that hangs)
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path == "/api/version":
                    time.sleep(server.slow)
                    body = {"version": "0.99.1"}
                elif self.path == "/api/tags":
                    time.sleep(server.slow)
                    body = {"models": [{"name": n, "size": 8 * GB + i * GB} for i, n in enumerate(server.installed)]}
                elif self.path == "/api/ps":
                    body = {"models": server.loaded}
                else:
                    body = {}
                self._send(json.dumps(body).encode())

            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
                server.posts.append((self.path, req))
                if self.path == "/api/pull":
                    if server.pull_error:
                        lines = [{"status": "pulling manifest"}, {"error": server.pull_error}]
                    else:
                        lines = [{"status": "pulling manifest"},
                                 {"status": "downloading", "digest": "a", "total": 8 * GB, "completed": 4 * GB},
                                 {"status": "downloading", "digest": "b", "total": 2 * GB, "completed": 2 * GB},
                                 {"status": "downloading", "digest": "a", "total": 8 * GB, "completed": 8 * GB},
                                 {"status": "success"}]
                        server.installed.append(req["model"])
                    self._send(b"".join(json.dumps(x).encode() + b"\n" for x in lines))
                    return
                if self.path == "/api/generate":
                    if req.get("keep_alive") == 0:
                        server.loaded = []
                    else:
                        ctx = req["options"]["num_ctx"]
                        size = 18 * GB + ctx * 20_000
                        vram = size if ctx <= server.fits_up_to else int(size * 0.75)
                        server.loaded = [{"name": req["model"], "size": size, "size_vram": vram}]
                    self._send(json.dumps({"response": "OK", "done": True}).encode())
                    return
                if self.path == "/api/show":
                    vision = req.get("model", "").startswith("gemma3")
                    self._send(json.dumps({"capabilities": ["completion"] + (["vision"] if vision else []),
                                           "model_info": {"x.context_length": 131072}}).encode())
                    return
                self._send(b"{}")

            def _send(self, data: bytes):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self):
        self.httpd.shutdown()


def test_advice_for_the_graphics_memory():
    names = [a.name for a in model_setup.ADVICE]
    assert len(names) == len(set(names)) and model_setup.advice("gemma3:27b").vision
    assert model_setup.recommended(24).name == names[0]                     # a 24 GB card: the best
    # the M2 with its limit raised to 21.5 GB: gemma3:27b was 88% on the GPU there -> not "fits"
    assert model_setup.verdict(model_setup.advice("gemma3:27b"), 21.5) == "tight"
    assert model_setup.recommended(21.5).name == "gpt-oss:20b"
    assert model_setup.recommended(18).name == "gpt-oss:20b"                  # the M2's default limit (~18.6 GB)
    assert model_setup.recommended(12).name == "gemma3:12b"
    assert model_setup.recommended(6) is None
    assert model_setup.verdict(model_setup.advice("gemma3:12b"), 6) == "too large"
    assert {v for _a, v in model_setup.recommend(None)} == {"unknown"} and model_setup.recommended(None) is None
    for a in model_setup.ADVICE:                    # what the advice sets is what profiles accept
        assert set(a.reasoning.values()) <= {v for v, _l in mp.REASONING}
        assert a.min_gpu_gb > a.size_gb and a.quality


def test_hardware_described():
    mac = hardware.Hardware("mac", "Apple M2", 24, 24 * hardware.MAC_GPU_SHARE, "apple")
    assert mac.describe() == "Apple M2 · 24 GB memory · about 19 GB of it for models"
    raised = hardware.Hardware("mac", "Apple M2", 24, 21.5, "apple", raised_limit=True)
    assert raised.describe().endswith("(limit raised)")
    card = hardware.Hardware("windows", "NVIDIA GeForce RTX 3090", 64, 24, "nvidia")
    assert card.describe() == "NVIDIA GeForce RTX 3090 · 24 GB of graphics memory"
    assert "CPU" in hardware.Hardware("linux", "", 16).describe()
    found = hardware.detect()                       # never raises; on this machine at least the system is known
    assert found.system in ("mac", "windows", "linux") and isinstance(found.describe(), str)


def test_download_fit_check_and_profile():
    server = FakeOllama(fits_up_to=65536)
    try:
        assert model_setup.server_version(server.url) == "0.99.1"
        assert model_setup.server_version("http://127.0.0.1:9") is None             # nothing there
        assert model_setup.installed(server.url) == ["gemma3:12b"]
        seen = []
        model_setup.pull(server.url, "gemma3:27b", lambda d, t, s: seen.append((d, t, s)))
        assert "gemma3:27b" in model_setup.installed(server.url)
        assert (12 * GB, 10 * GB) not in [(d, t) for d, t, _s in seen]             # parts counted once each
        assert seen[-1][:2] == (10 * GB, 10 * GB) and seen[-1][2] == "success"
        cancel = threading.Event()
        cancel.set()
        try:
            model_setup.pull(server.url, "x:1b", cancel=cancel)
            raise AssertionError("a cancelled download goes on")
        except errors.RunCancelledError:
            pass
        bad = FakeOllama(pull_error="file does not exist")
        try:
            model_setup.pull(bad.url, "nope:1b")
            raise AssertionError("no error")
        except errors.PipelineError as e:
            assert "nope:1b" in str(e) and "file does not exist" in str(e)
        finally:
            bad.close()
        # the fit: 128K spills, 64K fits -> 64K, and the model is unloaded afterwards
        fit = model_setup.check_fit(server.url, "gemma3:27b")
        assert fit.context == 65536 and fit.tried[131072] < 0.8 and fit.tried[65536] == 1.0
        assert "64K" in fit.describe() and server.loaded == []
        loads = [r["options"]["num_ctx"] for p, r in server.posts if p == "/api/generate" and "options" in r]
        assert loads == [131072, 65536]
        server.fits_up_to = 1000
        fit = model_setup.check_fit(server.url, "gemma3:27b")
        assert fit.context is None and "doesn't fit" in fit.describe() and "32K" in fit.describe()
        # the profile: every role on the model, the advice's settings, the server found again by its address
        with tempfile.TemporaryDirectory() as tmp:
            store = mp.ModelStore(Path(tmp) / "model_profiles.json")
            p = model_setup.make_profile(store, server.url, "gemma3:27b", 65536, label="Gemma here",
                                         server_name="This computer")
            conn = store.connection(p.connection)
            assert conn.kind == "ollama" and conn.url == server.url and conn.name == "This computer"
            assert conn.models["gemma3:27b"].context == 65536 and conn.models["gemma3:27b"].vision
            assert set(p.roles) == {r for r, _l in mp.ROLES} and set(p.roles.values()) == {"gemma3:27b"}
            assert p.temperatures == {"metadata": 1.0} and not p.reasoning
            q = model_setup.make_profile(store, server.url + "/", "gpt-oss:20b", 32768)
            assert q.connection == p.connection and q.reasoning["*"] == "medium" and q.output_caps == {"*": 20000}
            r = model_setup.make_profile(store, server.url, "someone:7b", 32768, vision=False)   # no advice for it
            assert not r.reasoning and not r.temperatures and store.connection(r.connection).models["someone:7b"]
            store.save()
            from parameter_extractor.config.run_config import RunConfig
            cfg = RunConfig.from_settings(api_key="", output_dir=Path(tmp))
            cfg = mp.apply(cfg, p.id, store)
            assert cfg.provider == "local" and cfg.local["temperatures"] == {"metadata": 1.0}
    finally:
        server.close()


def test_temperature_by_step():
    from parameter_extractor.local_models import temperature_for
    t = {"metadata": 1.0, "*": 0.2, "chemistry": 0.0, "figure_planner": 0.5}
    assert temperature_for(t, "metadata") == 1.0
    assert temperature_for(t, "chemistry") == 0.0                 # 0 is a setting, not "unset"
    assert temperature_for(t, "kinetics") == 0.2                  # an extraction step: the Extraction steps row
    assert temperature_for(t, "structure_planner") is None        # a role of its own doesn't take '*'
    assert temperature_for(t, "equations") == 0.5                 # equations follow figure suggestions
    assert temperature_for({}, "kinetics") is None and temperature_for(None, "kinetics") is None


def _wait(app, m, limit=10):
    """Until the window's Ollama check has answered (it runs off the window's thread)."""
    end = time.time() + limit
    _pump(app, 0.05)
    while m.checking() and time.time() < end:
        _pump(app, 0.05)
    _pump(app, 0.05)


def _pump(app, t=0.3):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


class _Keys:
    def load_key(self, *a):
        return ""

    def save_key(self, *a):
        pass

    def delete_key(self, *a):
        pass


def test_the_setup_page_and_the_walkthroughs():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui import models_tours
    from parameter_extractor.gui.models_window import ModelsWindow
    server = FakeOllama(fits_up_to=65536)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            store = mp.ModelStore(Path(tmp) / "model_profiles.json")
            hw = hardware.Hardware("mac", "Apple M2", 24, 18.6, "apple")
            with patch.dict(model_setup.local_models.DEFAULT_URLS, {"ollama": server.url}):
                m = ModelsWindow(store=store, keys=_Keys(), tab="setup", hardware=hw)
                m.show()
                _wait(app, m)
                assert m._page == "setup" and "Apple M2" in m.hw_label.text()
                assert "0.99.1" in m.ollama_status.text() and m._installed == ["gemma3:12b"]
                assert m.chosen_advice() == "gpt-oss:20b"                         # the best that fits 18.6 GB
                fits = {m.advice_table.item(r, 0).text(): m.advice_table.item(r, 2).text()
                        for r in range(m.advice_table.rowCount())}
                assert fits["gpt-oss:20b"] == "Fits · recommended" and fits["gemma3:27b"].startswith("Tight")
                assert "installed" in m.advice_table.item(m.advice_table.rowCount() - 1, 1).text()
                # another computer: its address and memory decide
                m.other_radio.setChecked(True)
                m.other_url.setText(server.url.replace("http://", ""))
                assert m.setup_url() == server.url
                m.other_gpu.setValue(24)
                # an address that answers slowly: the window stays usable, the setup waits for the answer
                slow = FakeOllama()
                slow.slow = 2.0
                m.other_url.setText(slow.url)
                started = time.time()
                m._check_ollama()
                assert time.time() - started < 0.5 and m.checking()
                assert "Checking" in m.ollama_status.text() and not m.setup_btn.isEnabled()
                assert not m.ollama_check_btn.isEnabled()
                m.other_url.setText(server.url.replace("http://", ""))
                m._check_ollama()
                _wait(app, m)                               # changed before the slow one answered: this one counts
                assert m._ollama_ok and server.url in m.ollama_status.text() and m.ollama_check_btn.isEnabled()
                assert m.chosen_advice() == "gpt-oss:20b"                         # kept: the user's pick stays
                for r in range(m.advice_table.rowCount()):
                    if m.advice_table.item(r, 0).text() == "gemma3:27b":
                        m.advice_table.selectRow(r)
                m.run_setup()
                end = time.time() + 20
                while m.setup_task.busy and time.time() < end:
                    _pump(app, 0.1)
                assert m.chosen_profile, m.setup_result.text()
                p = m.store.profile(m.chosen_profile)
                assert p.roles["*"] == "gemma3:27b" and "Ready" in m.setup_result.text()
                assert "gemma3:27b" in server.installed and server.loaded == []
                # a download's progress in bytes (beyond a 32-bit int) reaches the window
                from parameter_extractor.gui.models_window import _Task
                got = []
                task = _Task(lambda progress, cancel: progress(9 * GB, 10 * GB, "x"))
                task.progress.connect(lambda d, t, _x: got.append((d, t)))
                task.start()
                end = time.time() + 5
                while not got and time.time() < end:
                    _pump(app, 0.05)
                task.wait()
                assert got == [(9 * GB, 10 * GB)], got
                conn = m.store.connection(p.connection)
                assert conn.models["gemma3:27b"].context == 65536 and conn.name == "Network server"
                # the new profile and server are in the sidebar
                kinds = [m.nav.item(r).text().strip() for r in range(m.nav.count())]
                assert any(t.startswith(p.label) for t in kinds) and "Network server" in kinds
                # each page's walkthrough: its steps point at controls that are on the page shown
                for page, show in (("setup", lambda: m.show_page("setup")),
                                   ("profile", lambda: m.select_profile(p.id)),
                                   ("server", lambda: m.select_server(conn.id))):
                    show()
                    _pump(app, 0.1)
                    steps = models_tours.page_steps(m, page)
                    assert steps, page
                    for s in steps:                     # hidden targets are skipped by the tour; one must show
                        assert any(t.isVisibleTo(m) for t in s.targets()), (page, s.title)
                    m.start_page_tour()
                    _pump(app, 0.1)
                    assert m.page_tour is not None and m.page_tour.active
                    m.show_page("setup" if page != "setup" else "profile")   # leaving the page ends it
                    _pump(app, 0.1)
                    assert m.page_tour is None or not m.page_tour.active
                # Claude's profiles: the walkthrough leaves out the server-only step settings
                m.select_profile("standard")
                assert len(models_tours.page_steps(m, "profile")) < len(models_tours._profile(m)) + 1
                branch = models_tours.setup_branch_steps(m)
                assert branch[-1].title == "Save" and branch[-1].targets()
                m.other_url.setText(slow.url)
                m._check_ollama()                           # closed while a check waits: it ends unheard
                m.save()
                saved = json.loads((Path(tmp) / "model_profiles.json").read_text())
                assert m.chosen_profile in saved["profiles"]
                from parameter_extractor.gui import models_window
                end = time.time() + 5
                while models_window._BACKGROUND and time.time() < end:
                    _pump(app, 0.1)
                assert not models_window._BACKGROUND
                slow.close()
    finally:
        server.close()


def test_test_connection_off_the_windows_thread():
    """Test connection asks the server in the background: the window answers at once; a newer test's answer counts;
    nothing there -> the error in the page."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui.models_window import ModelsWindow
    slow = FakeOllama()
    slow.slow = 1.5
    try:
        with tempfile.TemporaryDirectory() as tmp:
            store = mp.ModelStore(Path(tmp) / "model_profiles.json")
            m = ModelsWindow(store=store, keys=_Keys(), tab="profiles",
                             hardware=hardware.Hardware("mac", "Apple M2", 24, 18.6, "apple"))
            m.show()
            m.add_server("ollama", name="Slow server")
            m.url_edit.setText(slow.url)
            started = time.time()
            assert m.test_connection()
            assert time.time() - started < 0.5 and m.checking() and not m.test_btn.isEnabled()
            _wait(app, m)
            assert "Connected: 1 model" in m.conn_status.text() and "gemma3:12b" in m._conn().models
            m.url_edit.setText("http://127.0.0.1:9")                # nothing there
            m.test_connection()
            _wait(app, m)
            assert m.test_btn.isEnabled() and "Connected" not in m.conn_status.text() and m.conn_status.text()
            m.reject()
    finally:
        slow.close()


def test_the_main_tour_offers_a_local_model():
    """Step 2 of the main tour: "Set up a local model…" opens the Models window on its setup page with the branch;
    a profile made and saved -> the main window uses it and the tour goes on to the data pack."""
    from PySide6.QtCore import QCoreApplication, QSettings, QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    QCoreApplication.setOrganizationName("ParameterExtractorTests")
    from parameter_extractor.gui import main_window
    from test_gui_offline import FakeKeyStore
    server = FakeOllama()
    try:
        with tempfile.TemporaryDirectory() as tmp, \
                patch.dict(model_setup.local_models.DEFAULT_URLS, {"ollama": server.url}), \
                patch.object(main_window, "key_store", FakeKeyStore()):
            QSettings().clear()
            w = main_window.MainWindow()
            w.models_path = Path(tmp) / "model_profiles.json"
            w._refresh_profiles()
            w.resize(1300, 860)
            w.show()
            _pump(app)
            w.start_tour()
            t = w.tour
            t.show_step(4)                                     # AI model selection
            _pump(app)
            w.method_buttons["local"].click()
            _pump(app)
            assert t.bubble.extra.isVisible() and "local model" in t.bubble.extra.text()
            seen = []

            def inside(make: bool):
                dlg = QApplication.activeModalWidget()
                seen.append((type(dlg).__name__, dlg._page, t.branch is not None and t.branch.active,
                             t.branch.bubble.title.text() if t.branch else ""))
                if make:
                    p = model_setup.make_profile(dlg.store, server.url, "gemma3:12b", 32768)
                    dlg.chosen_profile = p.id
                    t.branch.show_step(len(t.branch.steps) - 1)
                    t.branch.bubble.next.click()                   # "Save and go on"
                else:
                    dlg.reject()
            QTimer.singleShot(600, lambda: inside(False))
            t.bubble.extra.click()
            _pump(app)
            assert seen[-1][:3] == ("ModelsWindow", "setup", True), seen
            assert t.active and t.index == 4 and "No local model" in t.bubble.waiting.text()
            QTimer.singleShot(600, lambda: inside(True))
            t.bubble.extra.click()
            _pump(app)
            assert w._profile_provider() == "local" and "gemma3:12b" in w.profile_combo.currentText()
            assert t.active and t.index == 5 and "no API key needed" in t.bubble.waiting.text()
            t.close()
            w.close()
            _pump(app)
    finally:
        server.close()
        QSettings().clear()


def test_another_computers_graphics_memory():
    """Check again finds another computer's graphics memory through its Ollama (no hardware
    report there): a loaded model that spills says the GPU's size; else the largest installed model is loaded for a
    moment and unloaded. Never evicts a loaded model; never measures over a value the user entered."""
    server = FakeOllama(fits_up_to=65536)
    try:
        sizes = model_setup.installed_sizes(server.url)
        assert sizes == {"gemma3:12b": 8 * GB}
        r = model_setup.read_gpu(server.url, sizes)             # 18 GB + 131072 * 20 KB, a quarter on the CPU
        expected = (18 * GB + 131072 * 20_000) * 0.75 / 2 ** 30
        assert not r.at_least and abs(r.gb - expected) < 0.01 and r.describe().startswith("About 14 GB"), r
        assert server.loaded == [] and server.posts[-1][1]["keep_alive"] == 0          # unloaded again
        server.fits_up_to = 10 ** 9                                  # all of it fits: a lower bound
        r = model_setup.read_gpu(server.url, sizes)
        assert r.at_least and r.describe().startswith("At least 19 GB"), r.describe()
        assert model_setup.verdict(model_setup.advice("qwen3.8:27b"), r.gb, at_least=True) == "unknown"
        assert model_setup.verdict(model_setup.advice("gpt-oss:20b"), r.gb, at_least=True) == "fits"
        # someone's model loaded there: read, not evicted
        server.posts.clear()
        server.loaded = [{"name": "big:70b", "size": 40 * GB, "size_vram": 23 * 2 ** 30}]
        r = model_setup.read_gpu(server.url, sizes)
        assert r.gb == 23 and not r.at_least and "big:70b" in r.how and server.posts == []
        server.loaded = []
        assert model_setup.read_gpu(server.url, {}).gb is None                # nothing installed: unknown

        # the setup page
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from parameter_extractor.gui.models_window import ModelsWindow
        server.fits_up_to = 65536
        with tempfile.TemporaryDirectory() as tmp:
            store = mp.ModelStore(Path(tmp) / "model_profiles.json")
            hw = hardware.Hardware("mac", "Apple M2", 24, 18.6, "apple")
            m = ModelsWindow(store=store, keys=_Keys(), tab="setup", hardware=hw)
            m.show()
            _wait(app, m)
            m.other_radio.setChecked(True)
            m.other_url.setText(server.url)
            m._check_ollama()
            for _ in range(3):
                _wait(app, m)
            assert m.other_gpu.value() == 14 and m.other_gpu_note.text().startswith("About 14 GB"), \
                m.other_gpu_note.text()
            assert m.chosen_advice() == "gemma3:12b"                     # the one that fits 14 GB
            # entered by the user: kept, never measured over
            m.other_gpu.setValue(24)
            assert m.other_gpu_note.text() == "" and m.chosen_advice() == "gemma3:12b"   # the pick stays
            server.posts.clear()
            m._check_ollama()
            for _ in range(3):
                _wait(app, m)
            assert m.other_gpu.value() == 24 and not [p for p, _b in server.posts if p == "/api/generate"]
            m.close()
    finally:
        server.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All model setup tests passed.")
