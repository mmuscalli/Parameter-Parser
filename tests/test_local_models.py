"""
Locally hosted models (local_models.py): a fake Ollama / OpenAI-compatible server answers with eder1994's
recorded answers; the run must reproduce the reference CSV byte for byte, with no API key, prompt caching or batches,
and with the requests in the server's format (schema constraint, context length, images only for vision models).
Also: profiles -> models, settings file, refusing a paper that won't fit, an unreachable server, one request at a time.
No network beyond 127.0.0.1, no API.
"""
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

from PySide6.QtWidgets import QCheckBox

os.environ.setdefault("PARAMETER_EXTRACTOR_NO_KEYCHAIN", "1")      # never the real keychain (macOS asks)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pack_facts as pf  # noqa: E402
from parameter_extractor import errors, local_models, packs
from parameter_extractor.config.run_config import RunConfig

REF = ROOT / "runs" / "reference" / "eder1994"
PDF = ROOT.parent / "Paper Files" / "Paper Lists" / "Initial Easy Papers" / "Eder1994" / "eder1994.pdf"


class FakeServer:
    """Answers each step with the reference run's recorded output (by the X-Parameter-Extractor-Step header)."""

    def __init__(self, kind: str, delay: float = 0.0):
        self.kind, self.delay, self.requests, self.active, self.most_at_once = kind, delay, [], 0, 0
        self.ps = []                     # what /api/ps reports as loaded (the spill check, E3)
        self.cut_once = {}               # step -> how many of its answers break off at the output cap (done_reason length)
        self.stall, self.stall_sec = {}, 0   # step -> how many of its requests get no answer within the time limit
        server = self
        lock = threading.Lock()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = ({"models": [{"name": "fake:12b"}]} if self.path == "/api/tags"
                        else {"models": server.ps} if self.path == "/api/ps"
                        else {"data": [{"id": "fake-model"}]})
                self._send(json.dumps(body).encode())

            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/api/show":
                    self._send(json.dumps({"capabilities": ["completion", "vision"],
                                           "model_info": {"gemma3.context_length": 131072}}).encode())
                    return
                stage = self.headers.get("X-Parameter-Extractor-Step", "")
                with lock:
                    server.requests.append((self.path, stage, req))
                    server.active += 1
                    server.most_at_once = max(server.most_at_once, server.active)
                time.sleep(server.delay)
                out = REF / f"{stage}.output.json"
                answer = out.read_text() if out.is_file() else "{}"     # steps the reference run didn't have
                with lock:
                    cut = server.cut_once.get(stage, 0) > 0
                    if cut:
                        server.cut_once[stage] -= 1
                    stalled = server.stall.get(stage, 0) > 0
                    if stalled:
                        server.stall[stage] -= 1
                if stalled:                      # nothing sent until the client has given up
                    time.sleep(server.stall_sec)
                    with lock:
                        server.active -= 1
                    return
                if server.kind == "ollama":
                    lines = [{"message": {"content": answer[:10]}, "done": False},
                             {"message": {"content": answer[10:]}, "done": True,
                              "done_reason": "length" if cut else "stop",
                              "prompt_eval_count": 1234, "eval_count": 56}]
                    payload = b"".join(json.dumps(x).encode() + b"\n" for x in lines)
                else:
                    events = [{"choices": [{"delta": {"content": answer}, "finish_reason": "stop"}]},
                              {"choices": [], "usage": {"prompt_tokens": 1234, "completion_tokens": 56}}]
                    payload = b"".join(b"data: " + json.dumps(x).encode() + b"\n\n" for x in events) \
                        + b"data: [DONE]\n\n"
                with lock:
                    server.active -= 1
                self._send(payload)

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


def _local(server: FakeServer, model: str, vision: bool, parallel: int = 1, thinking: str = "model",
           reasoning: dict = None, caps: dict = None, timeout: int = 30, temperatures: dict = None) -> dict:
    return local_models.LocalSettings(
        kind=server.kind, url=server.url, parallel=parallel, timeout_sec=timeout, reasoning=dict(reasoning or {}),
        output_caps=dict(caps or {}), temperatures=dict(temperatures or {}),
        models={model: local_models.LocalModel(context=131072, vision=vision, thinking=thinking)},
        profiles={"Local standard": {"structure_planner": model, "*": model, "figure_planner": model}}).to_dict()


def _run(server, model, vision, out, parallel=1, thinking="model", reasoning=None, caps=None, timeout=30,
         temperatures=None, events=None):
    from parameter_extractor.pipeline import run_pipeline
    cfg = RunConfig.from_settings(api_key="", output_dir=out, provider="local", model_profile="Local standard",
                                  local=_local(server, model, vision, parallel, thinking, reasoning, caps, timeout,
                                               temperatures),
                                  use_pubchem=False,
                                  registry_path=None)
    try:
        return run_pipeline(PDF, cfg, on_progress=events.append if events is not None else None)
    finally:
        packs.activate("prebiotic_chemistry")


def test_ollama_run_reproduces_the_reference():
    if not PDF.is_file():
        print(f"SKIP: needs {PDF}")
        return
    server = FakeServer("ollama")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            events = []
            result = _run(server, "fake:12b", vision=True, out=Path(tmp), events=events)
            assert result.csv_path.read_text() == (REF / "expected_extracted.csv").read_text(), pf.why_replay_differs()
            # the requests' own progress (the run display): waiting its turn, the prompt read, the answer streamed
            chem = [e.state for e in events if e.kind == "activity" and e.stage == "chemistry"]
            assert chem[:3] == ["queued", "reading", "writing"] and chem[-1] == "done", chem
            assert any(e.kind == "stages" and "chemistry" in e.stages for e in events)
            assert any(f.kind == "local_model" and "fake:12b" in f.message for f in result.paper_flags)
            summary = json.loads((result.run_dir / "run_summary.json").read_text())
            assert summary["provider"] == "local" and summary["estimated_cost_usd"] == 0
            assert not summary["config"]["prompt_caching"] and not summary["config"]["batch_mode"]
            paths = {p for p, _, _ in server.requests}
            assert paths == {"/api/chat"}
            stages = [s for _, s, _ in server.requests]
            assert {"structure_planner", "chemistry", "experimental_conditions"} <= set(stages)
            chem = next(r for _, s, r in server.requests if s == "chemistry")
            assert chem["options"]["num_ctx"] == 131072 and chem["format"]["type"] == "object"
            assert chem["messages"][-1].get("images"), "a vision model gets the table images"
            assert "JSON Schema" in chem["messages"][-1]["content"] and chem["keep_alive"] == "30m"
            # E1: every step that reads the whole paper starts the same way -- the fixed system line, then
            # the paper alone -- so the server can reuse what it read; the step's own part comes after
            whole = [r for _, s, r in server.requests if s != "metadata" and not s.endswith("-priming")]
            # each of them follows a priming request with the same opening (a checkpoint right after the paper)
            order = [s for _, s, _ in server.requests]
            for _, s, r in server.requests:
                if s != "metadata" and not s.endswith("-priming"):
                    i = order.index(s)
                    assert order[i - 1] == f"{s}-priming", (s, order[i - 1])
                    primer = server.requests[i - 1][2]
                    assert primer["messages"] == r["messages"][:2] and primer["options"]["num_predict"] == 1
                    assert "format" not in primer
            assert len(whole) >= 4
            starts = {json.dumps(r["messages"][:2]) for r in whole}
            assert len(starts) == 1, "steps of one paper must share their opening"
            assert whole[0]["messages"][1]["content"].startswith(local_models.PAPER_HEADING)
            assert all(local_models.PAPER_IN_FIRST_MESSAGE in r["messages"][2]["content"] for r in whole)
            assert all("images" not in r["messages"][1] for r in whole)        # images go with the step's part
            assert server.most_at_once == 1                     # one request at a time by default
    finally:
        server.close()


def test_openai_compatible_run_without_vision():
    if not PDF.is_file():
        print(f"SKIP: needs {PDF}")
        return
    server = FakeServer("openai")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            result = _run(server, "fake-model", vision=False, out=Path(tmp))
            assert result.csv_path.read_text() == (REF / "expected_extracted.csv").read_text(), pf.why_replay_differs()
            chem = next(r for _, s, r in server.requests if s == "chemistry")
            assert chem["response_format"]["type"] == "json_schema"
            assert all("reasoning_effort" not in r for _, _, r in server.requests)
            assert all(part["type"] == "text" for part in chem["messages"][-1]["content"])  # images left out
            assert {p for p, _, _ in server.requests} == {"/v1/chat/completions"}
            server.requests.clear()
            _run(server, "fake-model", vision=False, out=Path(tmp), thinking="medium")   # a reasoning level
            assert server.requests and all(r.get("reasoning_effort") == "medium" for _, _, r in server.requests)
    finally:
        server.close()


def test_parallel_requests_and_listing():
    server = FakeServer("ollama", delay=0.3)
    try:
        local = local_models.LocalSettings.from_dict(_local(server, "fake:12b", True, parallel=2))
        listed = local_models.list_models(local)
        assert listed == [{"name": "fake:12b", "vision": True, "max_context": 131072}]
        ctx = type("Ctx", (), {"config": RunConfig.from_settings(api_key="", output_dir=Path("."), provider="local",
                                                                 local=local.to_dict()),
                               "cancel_event": None, "note": lambda *a: None})()
        from parameter_extractor.schemas.paper_metadata import PaperMetadata
        from parameter_extractor.api_client import _streamed
        _streamed.max_tokens = 4000
        threads = [threading.Thread(target=local_models.send, args=(ctx, "metadata", "fake:12b"),
                                    kwargs=dict(system_prompt="s", content="c", response_model=PaperMetadata))
                   for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert server.most_at_once == 2
    finally:
        server.close()


def test_figure_suggestions_go_first_at_the_server():
    """One request at a time: queued steps go in order, but figure suggestions (the digitizer waits on them) go
    before every step still waiting; a cancelled run stops waiting."""
    import time as _time
    gate = local_models._Gate(1)
    order, started = [], []

    def ask(name, urgent):
        started.append(name)
        gate.acquire(urgent=urgent)
        order.append(name)
        _time.sleep(0.05)
        gate.release()
    gate.acquire()                                             # a step the server is answering
    threads = []
    for name, urgent in (("step1", False), ("step2", False), ("suggestions", True), ("step3", False)):
        threads.append(threading.Thread(target=ask, args=(name, urgent)))
        threads[-1].start()
        while name not in started:
            _time.sleep(0.01)
        _time.sleep(0.05)                                      # queued in this order
    gate.release()
    for t in threads:
        t.join(5)
    assert order == ["suggestions", "step1", "step2", "step3"], order
    assert "figure_planner" in local_models.URGENT_STAGES
    gate.acquire()
    cancel = threading.Event()
    cancel.set()
    try:
        gate.acquire(cancel=cancel)
        raise AssertionError("expected a cancellation")
    except errors.RunCancelledError:
        pass
    gate.release()
    assert gate.free == 1 and not gate._waiting


def test_profiles_settings_and_refusals():
    local = {"profiles": {"Fast": {"*": "small", "structure_planner": "big"}}}
    cfg = RunConfig.from_settings(api_key="", output_dir=Path("."), provider="local", model_profile="Fast", local=local)
    assert cfg.model_for("structure_planner") == "big" and cfg.model_for("chemistry") == "small"
    assert cfg.model_for("figure_planner") == "small" and not cfg.needs_api_key
    assert RunConfig.from_settings(api_key="", output_dir=Path(".")).needs_api_key
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "local_models.json"
        s = local_models.LocalSettings(models={"m": local_models.LocalModel(context=8192, vision=True)},
                                       profiles={"P": {"*": "m"}}, api_key="secret")
        local_models.save(s, path)
        assert "secret" not in path.read_text()
        back = local_models.load(path)
        assert back.models["m"].context == 8192 and back.profiles == {"P": {"*": "m"}}
    pub = RunConfig.from_settings(api_key="", output_dir=Path("."), provider="local",
                                  local={"api_key": "secret", "profiles": {}}).to_public_dict()
    assert "secret" not in json.dumps(pub)
    # a paper too long for the model's context is refused with a clear message, before anything is sent
    ctx = type("Ctx", (), {"config": RunConfig.from_settings(
        api_key="", output_dir=Path("."), provider="local",
        local={"url": "http://127.0.0.1:9", "models": {"m": {"context": 4096}}}), "cancel_event": None})()
    from parameter_extractor.schemas.paper_metadata import PaperMetadata
    try:
        local_models.send(ctx, "metadata", "m", system_prompt="s", content="x" * 40000, response_model=PaperMetadata)
        raise AssertionError("expected a refusal")
    except errors.PipelineError as e:
        assert "context" in str(e)
    ctx.config.local["models"]["m"]["context"] = 65536                 # fits now -- but nothing listens on :9
    try:
        local_models.send(ctx, "metadata", "m", system_prompt="s", content="x", response_model=PaperMetadata)
        raise AssertionError("expected unreachable")
    except errors.PipelineError as e:
        assert "Couldn't reach" in str(e)


def test_models_window_sets_up_a_local_run():
    """Settings > Model provider: Test connection lists the server's models, a profile is added, the main window's
    Models list shows it, a run needs no API key, batch mode is off; the settings file is written on close."""
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    app.setOrganizationName("ParameterExtractorTests")
    QSettings().clear()
    from parameter_extractor.gui import main_window
    from test_gui_offline import FakeKeyStore
    server = FakeServer("ollama")
    keys = FakeKeyStore()
    try:
        with tempfile.TemporaryDirectory() as tmp, patch.object(main_window, "key_store", keys):
            from parameter_extractor.gui.models_window import ModelsWindow
            w = main_window.MainWindow()
            w.out_edit.setText(tmp)
            w.registry_path = Path(tmp) / "registry.json"
            w.models_path = Path(tmp) / "model_profiles.json"
            w._refresh_profiles()
            assert w.profile_combo.currentData() == "standard" and w.batch_box.isEnabled()
            m = ModelsWindow(w, store=w._model_store(), keys=keys, tab="connections")
            m.add_server("ollama", name="Local server")
            m.url_edit.setText(server.url)
            assert m.test_connection() and not m.test_btn.isEnabled() and "Asking" in m.conn_status.text()
            end = time.time() + 10
            while m.checking() and time.time() < end:            # answered off the window's thread
                app.processEvents()
                time.sleep(0.02)
            app.processEvents()
            assert m._conn().models and list(m._conn().models) == ["fake:12b"] and m.test_btn.isEnabled()
            assert "Connected: 1 model" in m.conn_status.text()
            assert m._model_cell(m._model_rows()[0], 2, QCheckBox).isChecked()                     # vision from /api/show
            m.new_profile(m._conn_id, label="Local 1")
            row = m.step_widgets
            assert row("*")["model"].currentText() == "fake:12b"
            assert not m.steps_table.isColumnHidden(2) and not m.steps_table.isColumnHidden(3)
            box = row("structure_planner")["reasoning"]
            box.setCurrentIndex(box.findData("low"))
            for step in ("chemistry", "kinetics", "analysis"):    # the pack's steps have rows; another can be added
                m.add_step_row(step)
            m.add_step_row("my_step")
            assert m.row_of("my_step") > m.row_of("*")
            # every row added by hand stays while still empty, a step of the pack or not
            assert all(m.row_of(s) >= 0 for s in ("chemistry", "kinetics", "analysis", "my_step"))
            box = row("chemistry")["reasoning"]
            box.setCurrentIndex(box.findData("high"))              # a step of its own: reasoning only
            row("kinetics")["model"].setCurrentText("fake:12b")    # a step of its own: model only
            row("analysis")["cap"].setValue(12000)                 # a step of its own: output cap only
            row("metadata")["temperature"].setValue(1.0)           # a role's temperature
            row("my_step")["temperature"].setValue(0.4)            # a step's temperature
            row("*")["cap"].setValue(20480)
            m._commit_profile()
            p = m.store.profile("local-1")
            assert p.reasoning == {"structure_planner": "low", "chemistry": "high"}
            assert p.roles["kinetics"] == "fake:12b" and "chemistry" not in p.roles
            assert p.output_caps == {"*": 20480, "analysis": 12000}
            assert p.temperatures == {"metadata": 1.0, "my_step": 0.4}
            m._load_profile(p)                                    # shown again as stored
            now = m._steps_now()
            assert now["analysis"] == ("", "", None, 12000) and now["chemistry"] == ("", "high", None, 0)
            assert now["kinetics"] == ("fake:12b", "", None, 0) and now["my_step"] == ("", "", 0.4, 0)
            assert now["metadata"][2] == 1.0 and now["*"][3] == 20480
            m.select_profile("standard")                          # Claude: no per-step server settings shown
            assert m.steps_table.isColumnHidden(2) and m.steps_table.isColumnHidden(3)
            m.save()
            w._refresh_profiles()
            assert w.profile_combo.findData("local-1") < 0        # API models list no private server's profiles
            w.batch_box.setChecked(True)                          # chosen on Claude...
            w.set_method("local")
            index = w.profile_combo.findData("local-1")
            assert index >= 0 and w.batch_box.isHidden()          # Local model: its profiles, no batch box
            w.profile_combo.setCurrentIndex(index)
            assert "Local server" in w.profile_models.text(), w.profile_models.text()     # the line under it
            assert not w.batch_box.isEnabled() and not w.batch_box.isChecked()   # ...greyed out, unticked on a server
            w._set_inputs_enabled(False)
            w._set_inputs_enabled(True)                           # after a run: still greyed out
            assert not w.batch_box.isEnabled() and w.batch_mode_wanted()
            w.papers.add_items([PDF])
            assert w.run_btn.isEnabled()                         # no Anthropic key needed
            cfg = w.current_config()
            assert cfg.provider == "local" and cfg.model_for("chemistry") == "fake:12b" and not cfg.batch_mode
            assert cfg.local["url"] == server.url and cfg.temperature == 0.0
            saved = json.loads((Path(tmp) / "model_profiles.json").read_text())
            assert saved["profiles"]["local-1"]["roles"]["*"] == "fake:12b"
            assert saved["profiles"]["local-1"]["reasoning"] == {"structure_planner": "low", "chemistry": "high"}
            assert cfg.local["reasoning"] == {"structure_planner": "low", "chemistry": "high"}
            assert cfg.model_for("kinetics") == "fake:12b"
            assert cfg.local["output_caps"] == {"*": 20480, "analysis": 12000}
            assert cfg.local["temperatures"] == {"metadata": 1.0, "my_step": 0.4}
            from parameter_extractor.local_models import temperature_for
            assert [temperature_for(cfg.local["temperatures"], s) for s in
                    ("metadata", "my_step", "chemistry", "structure_planner")] == [1.0, 0.4, None, None]
            from parameter_extractor.local_models import output_cap_for
            assert [output_cap_for(cfg.local["output_caps"], s) for s in
                    ("analysis", "chemistry", "structure_planner", "metadata")] == [12000, 20480, None, 4096]
            from parameter_extractor.local_models import reasoning_for
            assert [reasoning_for(cfg.local["reasoning"], s, "model") for s in
                    ("structure_planner", "chemistry", "analysis", "metadata")] == ["low", "high", "model", "model"]
            w.profile_combo.setCurrentIndex(w.profile_combo.findData("standard"))
            assert w.batch_box.isEnabled() and not w.run_btn.isEnabled()      # the API needs its key again
            assert w.batch_box.isChecked()                        # the user's choice back
            w.close()
    finally:
        server.close()
        QSettings().clear()


def test_thinking_off_spill_warning_and_calibration():
    """E2: thinking off -> Ollama's think: false (not sent otherwise). E3: a model partly on the CPU (/api/ps size_vram
    below size) is flagged once; the size estimate learns from what the server counted, never from a partial read."""
    if not PDF.is_file():
        print(f"SKIP: needs {PDF}")
        return
    server = FakeServer("ollama")
    server.ps = [{"name": "fake:12b", "size": 20_000_000_000, "size_vram": 12_000_000_000}]
    try:
        with tempfile.TemporaryDirectory() as tmp:
            result = _run(server, "fake:12b", vision=True, out=Path(tmp), thinking="off")
            assert all(r.get("think") is False for _, _, r in server.requests)
            spill = [f.message for f in result.paper_flags if f.kind == "local_model" and "CPU" in f.message]
            assert len(spill) == 1 and "40%" in spill[0] and "131,072" in spill[0]
            assert result.csv_path.read_text() == (REF / "expected_extracted.csv").read_text()
            audit = json.loads((result.run_dir / "chemistry.audit.json").read_text())
            assert "server_timing" in audit and "prompt_eval" in audit["server_timing"]
            server.requests.clear()
            server.ps = [{"name": "fake:12b", "size": 20_000_000_000, "size_vram": 20_000_000_000}]
            result = _run(server, "fake:12b", vision=True, out=Path(tmp))
            assert all("think" not in r for _, _, r in server.requests)           # default: as the model decides
            server.requests.clear()
            _run(server, "fake:12b", vision=True, out=Path(tmp), thinking="low")    # a reasoning level (gpt-oss)
            assert server.requests and all(r.get("think") == "low" for _, _, r in server.requests)
            # a profile's reasoning by role and step: the row plan low, the extraction steps medium, chemistry high;
            # paper details keep the model's setting (off), not the extraction steps'
            server.requests.clear()
            result = _run(server, "fake:12b", vision=True, out=Path(tmp), thinking="off",
                          reasoning={"structure_planner": "low", "*": "medium", "chemistry": "high"})
            sent = {s: r.get("think") for _, s, r in server.requests}
            assert sent["structure_planner"] == "low" and sent["chemistry"] == "high" and sent["metadata"] is False
            assert sent["experimental_conditions"] == "medium", sent
            assert result.csv_path.read_text() == (REF / "expected_extracted.csv").read_text()
            assert json.loads((result.run_dir / "run_config.json").read_text())["config"]["local"]["reasoning"] \
                == {"structure_planner": "low", "*": "medium", "chemistry": "high"}
            assert not any("CPU" in f.message for f in result.paper_flags)
            # output caps by role and step: the extraction steps 20,000, chemistry 4,000 -- its answer breaks off
            # once and is asked again with twice the room; the row plan keeps its own budget, the paper details get
            # their default cap (DEFAULT_OUTPUT_CAPS: a runaway list in a text field stops in seconds)
            server.requests.clear()
            server.cut_once = {"chemistry": 1}
            result = _run(server, "fake:12b", vision=True, out=Path(tmp), caps={"*": 20000, "chemistry": 4000})
            cap = [(s, r["options"]["num_predict"]) for _, s, r in server.requests]
            assert [n for s, n in cap if s == "chemistry"] == [4000, 8000], cap
            # the retry is sampled (at temperature 0 it would repeat the same runaway answer); first tries stay at 0
            temps = [(s, r["options"]["temperature"]) for _, s, r in server.requests]
            assert [x for s, x in temps if s == "chemistry"] == [0, local_models.RETRY_TEMPERATURE], temps
            assert all(x == 0 for s, x in temps if not s.startswith("chemistry")), temps   # its priming too
            assert all(n <= 20000 for s, n in cap if s not in ("structure_planner", "metadata")), cap
            assert dict(cap)["structure_planner"] > 20000 and dict(cap)["metadata"] == 4096, cap
            assert result.csv_path.read_text() == (REF / "expected_extracted.csv").read_text()
            assert json.loads((result.run_dir / "run_config.json").read_text())["config"]["local"]["output_caps"] \
                == {"*": 20000, "chemistry": 4000}
            # temperatures by role and step (the profile's Temperature column): the paper details 1.0, the extraction
            # steps 0.3, chemistry 0 (a setting, not "unset"); the row plan keeps the run's (0); priming follows its step
            server.requests.clear()
            result = _run(server, "fake:12b", vision=True, out=Path(tmp),
                          temperatures={"metadata": 1.0, "*": 0.3, "chemistry": 0.0})
            temps = {s: r["options"]["temperature"] for _, s, r in server.requests}
            assert temps["metadata"] == 1.0 and temps["chemistry"] == 0 and temps["structure_planner"] == 0, temps
            assert temps["experimental_conditions"] == 0.3 and temps["kinetics"] == 0.3, temps
            assert result.csv_path.read_text() == (REF / "expected_extracted.csv").read_text()
            # a step whose answer breaks off twice is left out on a server, flagged; the paper's other steps are kept
            server.requests.clear()
            server.cut_once = {"chemistry": 2, "experimental_conditions": 2}
            result = _run(server, "fake:12b", vision=True, out=Path(tmp))
            left = [f.message for f in result.paper_flags if ": left out --" in f.message]
            assert len(left) == 2 and any(m.startswith("Solution chemistry") for m in left), left
            assert result.rows and not (result.run_dir / "chemistry.output.json").exists()   # Resume asks again
            assert (result.run_dir / "chemistry.failed_output.txt").read_text().startswith("{")  # what it wrote, kept
            assert (result.run_dir / "kinetics.output.json").is_file()
            # a server that sends nothing in time: asked once more (chemistry: then answered); twice -> left out
            server.requests.clear()
            server.stall, server.stall_sec = {"chemistry": 1, "kinetics": 2}, 3
            result = _run(server, "fake:12b", vision=True, out=Path(tmp), timeout=2)
            left = [f.message for f in result.paper_flags if ": left out --" in f.message]
            assert len(left) == 1 and left[0].startswith("Kinetics") and "sent nothing" in left[0], left
            assert (result.run_dir / "chemistry.output.json").is_file()
            assert not (result.run_dir / "kinetics.output.json").exists() and result.rows
            assert [s for _, s, _ in server.requests].count("chemistry") == 2
    finally:
        server.close()
    from types import SimpleNamespace
    ctx = SimpleNamespace(config=None)
    local_models._calibrate(ctx, "m", 10_000, 12_000)            # a full read: 1.2 real tokens per estimated one
    assert local_models._calibration(ctx, "m") == 1.2
    local_models._calibrate(ctx, "m", 12_000, 2_000)             # a partial read (paper reused): not learned from
    assert local_models._calibration(ctx, "m") == 1.2
    local_models._calibrate(ctx, "m", 12_000, 9_000)             # lower than learned: the ratio never shrinks
    assert local_models._calibration(ctx, "m") == 1.2
    assert local_models.spill_of({"size": 10, "size_vram": 10}) == 0 and local_models.spill_of({}) == 0


def test_text_values_a_local_model_must_give():
    """qwen3.8:27b on eder1994 named experiment_type / solution_type but left their text out (v = 0):
    local requests now require `txt`; an empty text value is reported, never skipped; the flag shows no '= 0'."""
    from parameter_extractor.stages.optional import load_specs, stage_values
    spec = pf.pack("prebiotic_chemistry")
    conditions = load_specs(spec)["experimental_conditions"]
    Item, Result = conditions.models()
    schema = local_models.answer_schema(Result)
    found = []

    def walk(node):
        if isinstance(node, dict):
            if "txt" in (node.get("properties") or {}):
                found.append("txt" in (node.get("required") or []))
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(schema)
    assert found and all(found)                                  # required in every configurable step's values
    from parameter_extractor.schemas.analysis import AnalysisResult
    analysis = []
    walk_into = found
    found = analysis
    walk(local_models.answer_schema(AnalysisResult))
    found = walk_into
    assert analysis and all(analysis)          # analysis settings too, with v / hi / u (2026-12-14; numbers as text are read)
    # the sample (planet) of a row: qwen3.8:27b left it out on teng2023 -> every value counted for the whole system
    from parameter_extractor.stages.optional import load_specs as _specs
    _, planet = _specs(pf.pack("exoplanets"))["planet_parameters"].models()
    rows = []

    def rows_of(node):
        if isinstance(node, dict):
            props = node.get("properties") or {}
            if "set" in props and "sample" in props:
                rows.append("sample" in (node.get("required") or []))
            for v in node.values():
                rows_of(v)
        elif isinstance(node, list):
            for v in node:
                rows_of(v)
    rows_of(local_models.answer_schema(planet))
    assert rows and all(rows)
    from anthropic.lib._parse._transform import transform_schema
    from parameter_extractor.api_client import model_facing_schema
    assert "txt" not in json.dumps(model_facing_schema(transform_schema(Result)).get("required", []))  # Claude: as before
    item = Item.model_validate({"col": "experiment_type", "v": 0, "u": "", "q": "heated in a glass flask",
                                "src": "Experimental", "c": "medium", "n": "heated in place = Batch"})
    values, problems = stage_values(conditions, item)
    assert values == {} and problems and "gave no text" in problems[0] and "= Batch" in problems[0]
    ok = Item.model_validate({"col": "experiment_type", "v": 0, "u": "", "txt": "batch", "q": "q", "src": "s",
                              "c": "high"})
    assert stage_values(conditions, ok)[0]["experiment_type"].value == "Batch"
    # the confidence flag says the text is missing instead of '= 0'
    from parameter_extractor.schemas.chemistry import ChemistryExtraction
    from parameter_extractor.schemas.methodology import empty_methodology
    from parameter_extractor.validation.plausibility_checks import check_extraction
    result = Result.model_validate({"rows": [{"set": "", "sample": "", "values": [
        {"col": "experiment_type", "v": 0, "u": "", "q": "q", "src": "s", "c": "medium"}]}], "notes": "", "other": []})
    flags = check_extraction(empty_methodology("p"), ChemistryExtraction(), optional=[(conditions, result)])
    shown = [f.message for f in flags if "experiment_type" in f.message]
    assert shown and "(no text given)" in shown[0] and "= 0 " not in shown[0], shown


def test_analysis_numbers_given_as_text():
    """qwen3.8:27b (with `txt` required) wrote HPLC settings as text: '200', '0.35'. A number setting
    answered with one number (and maybe its unit) in the text is read as that number, in the setting's unit."""
    from types import SimpleNamespace
    from parameter_extractor import analysis_vocab as av
    from parameter_extractor.calculators.analysis_columns import _value
    packs.activate(pf.linked("prebiotic_chemistry", "analysis").id)
    try:
        vocab = av.vocabulary()
        spec = next(st for _, settings in vocab.families.values() for st in settings if st.name == "flow-rate")
        s = lambda text: SimpleNamespace(value=0.0, unit="", high=0.0, text=text)
        value, unit, _, note, problem = _value(s("0.35"), spec)
        assert value == 0.35 and unit == spec.unit and "no unit printed" in note and not problem
        value, unit, _, _, problem = _value(s("350 µL/min"), spec)
        assert abs(value - 0.35) < 1e-9 and not problem
        value, _, _, _, problem = _value(s("fast, about 0.35"), spec)       # not just a number: kept as text
        assert value == "fast, about 0.35" and problem == "given as text"
    finally:
        packs.activate("prebiotic_chemistry")



def test_analysis_settings_left_without_values():
    """qwen3.8:27b on Riggi2023 gave each analysis setting only its name and quote: the value fields
    defaulted to 0, and the whole-number ones were written as 0 ('Shots Per Set 1000' -> 0). Servers are now asked
    for all four value fields; a whole-number setting with no value is flagged as unvalued, never written as 0.
    Claude's schema is unchanged."""
    import json as _json
    from parameter_extractor.calculators.analysis_columns import apply_analysis
    from parameter_extractor.schemas.analysis import AnalysisResult
    from parameter_extractor.api_client import model_facing_schema
    from anthropic.lib._parse._transform import transform_schema
    sent = local_models.answer_schema(AnalysisResult)
    setting = sent["$defs"]["AnalysisSetting"]
    assert {"par", "q", "src", "c", "v", "hi", "u", "txt"} <= set(setting["required"]), setting["required"]
    claude = model_facing_schema(transform_schema(AnalysisResult))
    assert set(claude["$defs"]["AnalysisSetting"]["required"]) == {"par", "q", "src", "c"}
    packs.activate(pf.linked("prebiotic_chemistry", "analysis").id)
    try:
        from parameter_extractor.registry import VariableRegistry
        from parameter_extractor.schemas.row_schema import ExtractedRow
        raw = {"methods": [{"tech": "MALDI-TOF-MS", "nm": "MALDI-TOF MS", "set": "", "settings": [
            {"par": "laser-shots", "q": "Shots Per Set 1000", "src": "Table 2", "c": "high"},
            {"par": "shot-sets", "q": "Sets of Shots Per Sample 5", "src": "Table 2", "c": "high"},
            {"par": "ion-source-1-voltage", "q": "Ion Source 1 19 kV", "src": "Table 2", "c": "high"},
            {"par": "laser-intensity", "v": 75, "hi": 85, "u": "%", "txt": "", "q": "75-85%", "src": "Table 2",
             "c": "high"},
            {"par": "laser-shots", "v": 0, "hi": 0, "u": "", "txt": "1000", "q": "Shots Per Set 1000",
             "src": "Table 2", "c": "high"}]}], "notes": ""}
        result = AnalysisResult.model_validate(_json.loads(_json.dumps(raw)))
        row = ExtractedRow(full_id="001001001", set_id="001001", sample_id="001", entry_number=1,
                           set_type="Independent", paper_title="t", authors=[], year_published=2023,
                           journal_published="j", experiment_type="", solution_type="")
        _, flags = apply_analysis([row], result, VariableRegistry(None), lambda s, p: [row.full_id])
        written = {k: v for k, v in row.extra.items() if k.startswith("analysis_")}
        assert all(v not in (0, "0") for v in written.values()), written
        assert any(v == 1000 for v in written.values()), written          # given as text: read
        assert any("shot-sets" in m and "Shots Per Sample 5" in m for _, m in flags), flags
    finally:
        packs.activate("prebiotic_chemistry")

if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
