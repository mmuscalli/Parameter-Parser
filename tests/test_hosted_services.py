"""
Hosted services on the model-server path (local_models.py): OpenAI's strict answer formats (every field required,
the optional ones nullable, the nulls removed again), max_completion_tokens and no temperature for its reasoning
models, cached-token prices; NVIDIA's image size limit; rate limits (429 waited out and asked
again, a quota for the day stops the run plainly) and requests a minute; listing a service's models; the ready-made
connections. A fake service on 127.0.0.1 answers with eder1994's recorded answers (the address is mapped to a
service for the test), and the run must reproduce the reference CSV byte for byte. No network, no API.
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import base64
import io
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("PARAMETER_EXTRACTOR_NO_KEYCHAIN", "1")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pack_facts as pf  # noqa: E402
from parameter_extractor import errors, local_models, packs
from parameter_extractor import model_profiles as mp
from parameter_extractor.config.run_config import RunConfig

REF = ROOT / "runs" / "reference" / "eder1994"
PDF = ROOT.parent / "Paper Files" / "Paper Lists" / "Initial Easy Papers" / "Eder1994" / "eder1994.pdf"


def _fill_nulls(value, schema, defs):
    """What a strict model writes: every property present, null for the ones it has nothing for."""
    def resolve(node):
        while isinstance(node, dict) and "$ref" in node:
            node = defs[node["$ref"].rsplit("/", 1)[-1]]
        return node

    def branches(node):
        node = resolve(node)
        return [resolve(b) for b in node["anyOf"]] if "anyOf" in node else [node]
    if isinstance(value, dict):
        obj = next((b for b in branches(schema) if isinstance(b.get("properties"), dict)
                    and set(value) <= set(b["properties"])), None)
        if obj is None:
            return value
        def nullable(p):
            p = resolve(p)
            t = p.get("type")
            return "null" in (t if isinstance(t, list) else [t]) or any(
                resolve(b).get("type") == "null" for b in p.get("anyOf") or [])
        return {k: (_fill_nulls(value[k], p, defs) if k in value else None) for k, p in obj["properties"].items()
                if k in value or nullable(p)}
    if isinstance(value, list):
        items = next((b["items"] for b in branches(schema) if "items" in b), None)
        return [_fill_nulls(v, items, defs) for v in value] if items else value
    return value


def _smallest(node, root, defs):
    """The smallest value a JSON Schema node accepts: required fields only (a null where allowed), empty lists."""
    if "$ref" in node:
        node = defs.get(node["$ref"].rsplit("/", 1)[-1]) or root
    for key in ("anyOf", "oneOf"):
        if key in node:
            branches = node[key]
            if any(b.get("type") == "null" for b in branches):
                return None
            return _smallest(branches[0], root, defs)
    kind = node.get("type")
    if isinstance(kind, list):
        if "null" in kind:
            return None
        kind = kind[0]
    if "enum" in node:
        return node["enum"][0]
    if "const" in node:
        return node["const"]
    if kind == "object" or "properties" in node:
        props = node.get("properties") or {}
        return {k: _smallest(props[k], root, defs) for k in node.get("required", []) if k in props}
    return {"array": [], "string": "", "integer": 0, "number": 0, "boolean": False, "null": None}.get(kind, None)


class FakeService:
    """An OpenAI-style service answering each step with the reference run's output. `strict`: the answer as a
    strict model writes it (nulls for every optional field the reference left out). `refuse`: answers to give
    before the real one, as (status, headers, body)."""

    def __init__(self, strict: bool = False):
        self.strict, self.requests, self.refuse, self.cached, self.nulls = strict, [], [], 0, 0
        self.cost = 0.0                                   # OpenRouter-style: an answer's cost in its usage
        self.models = [{"id": "fake-model"}]
        server = self
        lock = threading.Lock()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self._send(200, json.dumps({"data": server.models}).encode())

            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                stage = self.headers.get("X-Parameter-Extractor-Step", "")
                with lock:
                    server.requests.append((self.path, stage, req))
                    refusal = server.refuse.pop(0) if server.refuse else None
                if refusal:
                    status, headers, body = refusal
                    self._send(status, json.dumps(body).encode(), headers)
                    return
                out = REF / f"{stage}.output.json"
                sent = req.get("response_format", {}).get("json_schema", {}).get("schema") or \
                    (req.get("nvext") or {}).get("guided_json") or {}
                # without the recorded run (a fresh clone): the smallest answer the request's format accepts
                answer = out.read_text() if out.is_file() else json.dumps(_smallest(sent, sent, sent.get("$defs") or {}))
                if server.strict:
                    sent = req.get("response_format", {}).get("json_schema", {}).get("schema") or \
                        (req.get("nvext") or {}).get("guided_json")
                    answer = json.dumps(_fill_nulls(json.loads(answer), sent, sent.get("$defs") or {}))
                    server.nulls += answer.count("null")
                events = [{"choices": [{"delta": {"content": answer}, "finish_reason": "stop"}]},
                          {"choices": [], "usage": {"prompt_tokens": 10000, "completion_tokens": 500,
                                                    "prompt_tokens_details": {"cached_tokens": server.cached},
                                                    **({"cost": server.cost} if server.cost else {})}}]
                payload = b"".join(b"data: " + json.dumps(x).encode() + b"\n\n" for x in events) + b"data: [DONE]\n\n"
                self._send(200, payload)

            def _send(self, status, data: bytes, headers=None):
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    def close(self):
        self.httpd.shutdown()


def _as(service: str):
    """The fake's address taken as `service`'s (the dialect comes from the host)."""
    return patch.dict(local_models.SERVICE_HOSTS, {"127.0.0.1": service})


def _local(server, model, vision=True, per_minute=0, prices=(None, None, None)) -> dict:
    return dict(local_models.LocalSettings(
        kind="openai", url=server.url, parallel=1, timeout_sec=30, per_minute=per_minute, name="Fake service",
        models={model: local_models.LocalModel(context=131072, vision=vision)},
        profiles={"Hosted": {"structure_planner": model, "*": model, "figure_planner": model}}).to_dict(),
        models={model: {"context": 131072, "vision": vision, "price_input": prices[0], "price_output": prices[1],
                        "price_cached": prices[2]}}, private=False)


def _run(server, model, out, **kw):
    from parameter_extractor.pipeline import run_pipeline
    cfg = RunConfig.from_settings(api_key="", output_dir=out, provider="local", model_profile="Hosted",
                                  local=_local(server, model, **kw), use_pubchem=False, registry_path=None)
    try:
        return run_pipeline(PDF, cfg)
    finally:
        packs.activate("prebiotic_chemistry")


def test_strict_formats_and_their_nulls():
    """Every answer format a run sends, made strict: every property required; the nulls a strict model gives for
    the formerly optional fields are removed, so the answer reads exactly as the recorded one."""
    models = {}
    import pkgutil
    import importlib
    import parameter_extractor.schemas as S
    from pydantic import BaseModel
    for m in pkgutil.iter_modules(S.__path__):
        mod = importlib.import_module(f"parameter_extractor.schemas.{m.name}")
        for v in vars(mod).values():
            if isinstance(v, type) and issubclass(v, BaseModel) and v.__module__ == mod.__name__:
                models[v.__name__] = v

    def check(node):
        if isinstance(node, dict):
            props = node.get("properties")
            if isinstance(props, dict):
                assert set(node["required"]) == set(props), node["required"]
                assert node.get("additionalProperties") is False
            for v in node.values():
                check(v)
        elif isinstance(node, list):
            for v in node:
                check(v)
    for name, model in models.items():
        try:
            schema = local_models.answer_schema(model)
        except Exception:
            continue
        check(local_models.strict_schema(schema))
    assert len(models) > 10
    # a nullable enum keeps null among its values; a $ref keeps its description outside the anyOf
    s = local_models.strict_schema({"type": "object", "properties": {
        "a": {"type": "string", "enum": ["x", "y"]}, "b": {"$ref": "#/$defs/B", "description": "d"},
        "c": {"type": "integer"}}, "required": ["c"], "additionalProperties": False,
        "$defs": {"B": {"type": "object", "properties": {"z": {"type": "string"}}, "required": [],
                        "additionalProperties": False}}})
    assert s["properties"]["a"] == {"anyOf": [{"type": "string", "enum": ["x", "y"]}, {"type": "null"}]}
    assert s["properties"]["b"] == {"description": "d", "anyOf": [{"$ref": "#/$defs/B"}, {"type": "null"}]}
    assert s["properties"]["c"] == {"type": "integer"} and s["required"] == ["a", "b", "c"]
    assert s["$defs"]["B"]["required"] == ["z"]
    original = {"type": "object", "properties": s["properties"] | {"a": {"type": "string"}, "b": {"$ref": "#/$defs/B"},
                                                                  "c": {"type": ["integer", "null"]}},
                "required": ["c"], "$defs": {"B": {"type": "object", "properties": {"z": {"type": "string"}},
                                                   "required": []}}}
    assert local_models.prune_nulls({"a": None, "b": {"z": None}, "c": None}, original) == {"b": {}, "c": None}


def test_openai_run_reproduces_the_reference():
    if not PDF.is_file() or not REF.is_dir():
        print(f"SKIP: needs {PDF}")
        return
    server = FakeService(strict=True)
    server.cached = 4000
    try:
        with _as("openai"), tempfile.TemporaryDirectory() as tmp:
            result = _run(server, "gpt-5.4-mini", Path(tmp), prices=(0.75, 4.5, 0.075))
            assert result.csv_path.read_text() == (REF / "expected_extracted.csv").read_text(), pf.why_replay_differs()
            bodies = [r for _, s, r in server.requests]
            assert server.nulls > 20, server.nulls            # the answers had nulls to remove
            assert bodies and all("max_tokens" not in r and r["max_completion_tokens"] > 0 for r in bodies)
            assert all("temperature" not in r for r in bodies)            # GPT-5: the model's own
            assert all(r["response_format"]["json_schema"]["strict"] for r in bodies)
            chem = next(r for _, s, r in server.requests if s == "chemistry")
            schema = chem["response_format"]["json_schema"]["schema"]
            defs = schema.get("$defs") or {}
            for node in [schema] + list(defs.values()):
                assert set(node.get("required") or []) == set(node.get("properties") or {}), node.get("required")
            keys = {r.get("prompt_cache_key") for _, s, r in server.requests if s != "metadata"}
            assert len(keys) == 1 and None not in keys, keys       # one paper, one cache key
            assert not any(s.endswith("-priming") for _, s, _ in server.requests)   # hosted: never primed
            summary = json.loads((result.run_dir / "run_summary.json").read_text())
            n = len(bodies)
            expected = n * (6000 * 0.75 + 4000 * 0.075 + 500 * 4.5) / 1e6
            assert abs(summary["estimated_cost_usd"] - expected) < 1e-3, (summary["estimated_cost_usd"], expected)
        server.requests.clear()
        with _as("openai"), tempfile.TemporaryDirectory() as tmp:     # a model that takes a temperature
            _run(server, "gpt-4.1", Path(tmp))
            assert all("temperature" in r for _, _, r in server.requests)
    finally:
        server.close()


def test_nvidia_guided_decoding_and_image_size():
    if not PDF.is_file() or not REF.is_dir():
        print(f"SKIP: needs {PDF}")
        return
    server = FakeService(strict=False)
    try:
        with _as("nvidia"), tempfile.TemporaryDirectory() as tmp:
            result = _run(server, "meta/llama-4-maverick-17b-128e-instruct", Path(tmp))
            assert result.csv_path.read_text() == (REF / "expected_extracted.csv").read_text(), pf.why_replay_differs()
            for _, _, r in server.requests:
                assert "nvext" not in r and r["response_format"]["json_schema"]["schema"]["type"] == "object"
                assert "max_tokens" in r and "temperature" in r
                for msg in r["messages"]:
                    for part in msg["content"] if isinstance(msg["content"], list) else []:
                        if part["type"] == "image_url":
                            assert len(part["image_url"]["url"]) < local_models.NIM_IMAGE_LIMIT + 100
    finally:
        server.close()
    from PIL import Image
    import random
    random.seed(1)
    img = Image.new("RGB", (1600, 1600))
    img.putdata([(random.randrange(256), random.randrange(256), random.randrange(256)) for _ in range(1600 * 1600)])
    buf = io.BytesIO()
    img.save(buf, "PNG")
    data = base64.b64encode(buf.getvalue()).decode()
    assert len(data) > local_models.NIM_IMAGE_LIMIT
    media, small = local_models._shrink_image("image/png", data, local_models.NIM_IMAGE_LIMIT)
    assert media == "image/jpeg" and len(small) <= local_models.NIM_IMAGE_LIMIT
    assert local_models._shrink_image("image/png", "abc", 10) == ("image/png", "abc")


def _ctx(local: dict):
    cfg = RunConfig.from_settings(api_key="", output_dir=Path("."), provider="local", local=local)
    notes = []
    return type("Ctx", (), {"config": cfg, "cancel_event": None, "note": lambda self, s, m: notes.append(m)})(), notes


def test_rate_limits_waited_out_and_quotas_plain():
    from parameter_extractor.schemas.paper_metadata import PaperMetadata
    from parameter_extractor.api_client import _streamed
    _streamed.max_tokens = 4000
    server = FakeService()
    try:
        with _as("gemini"):
            local = _local(server, "gemini-flash-latest")
            ctx, notes = _ctx(local)
            server.refuse = [(429, {"Retry-After": "1"}, {"error": {"message": "slow down"}}),
                             (503, {}, [{"error": {"message": "overloaded",
                                                   "details": [{"retryDelay": "1s"}]}}])]
            start = time.monotonic()
            msg = local_models.send(ctx, "metadata", "gemini-flash-latest", system_prompt="s", content="c",
                                    response_model=PaperMetadata)
            assert msg.parsed_output is not None and len(server.requests) == 3
            assert time.monotonic() - start >= 1.9                        # both waits honoured
            assert sum("asking again" in n for n in notes) == 2
            assert "temperature" not in server.requests[-1][2]            # Gemini 3 / latest: its own temperature
            assert server.url.endswith("/v1") and server.requests[-1][0] == "/v1/chat/completions"
            server.refuse = [(429, {}, [{"error": {"message": "Quota exceeded for metric: generate_content_free_tier"
                                                              "_requests, quotaId: GenerateRequestsPerDayPerProject"
                                                              "PerModel-FreeTier"}}])]
            try:
                local_models.send(ctx, "metadata", "gemini-flash-latest", system_prompt="s", content="c",
                                  response_model=PaperMetadata)
                raise AssertionError("a day's quota must stop the run")
            except local_models.ServerQuotaError as e:
                assert "used up" in str(e) and "Fake service" in str(e)
            # Google's per-minute limit, worded like a quota: waited out
            server.refuse = [(429, {}, [{"error": {"message": "You exceeded your current quota, please check your "
                                                              "plan and billing details.", "details": [
                {"violations": [{"quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}]},
                {"retryDelay": "1s"}]}}])]
            assert local_models.send(ctx, "metadata", "gemini-flash-latest", system_prompt="s", content="c",
                                     response_model=PaperMetadata).parsed_output is not None
            # a request with images refused by the service's image screening: asked again without them
            server.requests.clear()
            screening = (503, {"Retry-After": "0"}, {"error": {"message": "content safety screening is "
                                                                        "temporarily unavailable"}})
            server.refuse = [screening, screening]
            image = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "iVBORw0KGgo="}}
            assert local_models.send(ctx, "metadata", "gemini-flash-latest", system_prompt="s",
                                     content=[image, {"type": "text", "text": "c"}],
                                     response_model=PaperMetadata).parsed_output is not None
            sent = [[p["type"] for p in r["messages"][-1]["content"]] for _, _, r in server.requests]
            assert sent == [["image_url", "text"], ["image_url", "text"], ["text"]], sent
            assert any("without the 1 table/figure image" in n for n in notes)
            # a service asking for a long wait: out of quota for now, said at once
            server.refuse = [(429, {"Retry-After": "3600"}, {"error": {"message": "rate limit"}})]
            try:
                local_models.send(ctx, "metadata", "gemini-flash-latest", system_prompt="s", content="c",
                                  response_model=PaperMetadata)
                raise AssertionError("a long wait is not waited out")
            except local_models.ServerQuotaError as e:
                assert "rate limit" in str(e)
    finally:
        server.close()


def test_requests_a_minute():
    gate = local_models._Gate(1, per_minute=2)
    gate.pace()
    gate.pace()
    cancel = threading.Event()
    waited = []
    threading.Timer(0.6, cancel.set).start()
    try:
        gate.pace(cancel, on_wait=lambda: waited.append(1))
        raise AssertionError("the third request in a minute waits")
    except errors.RunCancelledError:
        pass
    assert waited == [1]
    local_models._Gate(1).pace()                                  # no limit: at once
    a = local_models.LocalSettings(kind="openai", url="http://127.0.0.1:1", per_minute=5)
    b = local_models.LocalSettings(kind="openai", url="http://127.0.0.1:1", per_minute=0)
    assert local_models._gate(a) is not local_models._gate(b) and local_models._gate(a).per_minute == 5


def test_listing_a_services_models():
    server = FakeService()
    try:
        server.models = [{"id": "gpt-5.4-mini"}, {"id": "gpt-5.4-mini-2026-03-17"}, {"id": "text-embedding-3-large"},
                         {"id": "gpt-image-1"}, {"id": "whisper-1"}, {"id": "gpt-5.4"}, {"id": "o9-unknown"}]
        with _as("openai"):
            listed = {m["name"]: m for m in local_models.list_models(local_models.LocalSettings.from_dict(
                _local(server, "x")))}
        assert set(listed) == {"gpt-5.4-mini", "gpt-5.4-mini-2026-03-17", "gpt-5.4", "o9-unknown"}
        assert listed["gpt-5.4-mini"]["price_input"] == 0.75 and listed["gpt-5.4-mini"]["price_cached"] == 0.075
        assert listed["gpt-5.4-mini-2026-03-17"]["price_output"] == 4.5
        assert listed["gpt-5.4"]["max_context"] == 400_000 and listed["gpt-5.4"]["vision"] is True
        assert "price_input" not in listed["o9-unknown"]
        server.models = [{"id": "models/gemini-flash-latest"}, {"id": "models/text-embedding-004"}]
        with _as("gemini"):
            listed = local_models.list_models(local_models.LocalSettings.from_dict(_local(server, "x")))
        assert [m["name"] for m in listed] == ["gemini-flash-latest"] and listed[0]["vision"] is True
        server.models = [{"id": "nvidia/nv-embedqa-e5-v5"}, {"id": "meta/llama-guard-4-12b"},
                         {"id": "qwen/qwen3-235b-a22b"}]
        with _as("nvidia"):
            listed = local_models.list_models(local_models.LocalSettings.from_dict(_local(server, "x")))
        assert [m["name"] for m in listed] == ["qwen/qwen3-235b-a22b"] and listed[0]["price_input"] == 0
        server.models = [{"id": "openai/gpt-5.4", "context_length": 400000, "pricing": {"prompt": "0.0000025",
                          "completion": "0.000015"}, "architecture": {"input_modalities": ["text", "image"]}},
                         {"id": "meta-llama/llama-3.3-70b-instruct:free", "context_length": 65536,
                          "pricing": {"prompt": "0", "completion": "0"}, "architecture": {"input_modalities": ["text"]}}]
        with _as("openrouter"):
            listed = local_models.list_models(local_models.LocalSettings.from_dict(_local(server, "x")))
        assert listed[0]["name"].endswith(":free") and listed[0]["price_input"] == 0 and listed[0]["vision"] is False
        assert listed[1]["price_input"] == 2.5 and listed[1]["max_context"] == 400000
        # a plain server keeps its old listing
        server.models = [{"id": "text-embedding-3-large"}]
        assert local_models.list_models(local_models.LocalSettings.from_dict(_local(server, "x"))) == \
            [{"name": "text-embedding-3-large", "vision": None, "max_context": None}]
    finally:
        server.close()


def test_ready_made_connections():
    with tempfile.TemporaryDirectory() as tmp:
        store = mp.ModelStore(Path(tmp) / "model_profiles.json")
        for preset, service in (("openai", "openai"), ("nvidia", "nvidia"), ("gemini", "gemini"),
                                ("openrouter", "openrouter")):
            conn = store.add_connection("", preset=preset)
            assert conn.kind == "openai" and conn.service == service and not conn.is_private, preset
            assert conn.name == local_models.PRESETS[preset]["name"]
        paid = store.add_connection("", preset="gemini_paid")
        assert paid.service == "gemini" and not paid.free and paid.per_minute == 150
        assert local_models.preset_of(paid.service, paid.free) == "gemini_paid"
        assert local_models._known_model("gemini", "gemini-3.8-flash")["price_input"] == 0.75
        store.remove_connection(paid.id)
        gem = next(c for c in store.connections.values() if c.service == "gemini")
        assert gem.per_minute == 5 and gem.free and local_models.preset_of("gemini", True) == "gemini"
        gem.models["gemini-flash-latest"] = mp.ServerModel(context=1_048_576, vision=True, price_input=0,
                                                           price_output=0)
        p = store.add_profile("Free", connection=gem.id)
        store.save()
        store = mp.ModelStore(Path(tmp) / "model_profiles.json")
        cfg = mp.apply(RunConfig.from_settings(api_key="", output_dir=Path(tmp)), p.id, store, key="k")
        assert cfg.local["per_minute"] == 5 and cfg.local["private"] is False
        assert local_models.LocalSettings.from_dict(cfg.local).service == "gemini"
        assert local_models._endpoint(local_models.LocalSettings.from_dict(cfg.local), "/chat/completions") == \
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
        # a plain server's address still gets /v1
        assert local_models._endpoint(local_models.LocalSettings(kind="openai", url="http://localhost:1234"),
                                      "/models") == "http://localhost:1234/v1/models"
        # cached tokens priced at the cached price, else at the input price
        cfg2 = type("C", (), {"local": {"models": {"m": {"price_input": 1.0, "price_output": 2.0}}, "private": False}})
        assert local_models.server_cost(cfg2, "m", 1000, 1000, 1000) == (1000 + 1000 + 2000) / 1e6


def test_the_models_window_adds_a_ready_made_service():
    """Add a server > OpenAI: its address, requests at once and a minute set, its note shown; Test connection lists
    the chat models with the prices and context the app knows; the settings reach a run."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui.models_window import ModelsWindow

    class Keys:
        def load_key(self, *a):
            return ""

        def save_key(self, *a):
            pass

        def delete_key(self, *a):
            pass
    server = FakeService()
    server.models = [{"id": "gpt-5.4-mini"}, {"id": "text-embedding-3-small"}]
    try:
        with tempfile.TemporaryDirectory() as tmp, _as("openai"):
            store = mp.ModelStore(Path(tmp) / "model_profiles.json")
            m = ModelsWindow(store=store, keys=Keys(), tab="profiles")
            m.show()
            m.add_server("openai", name="NVIDIA", preset="nvidia")      # a free service: its own limits and note
            conn = m._conn()
            assert conn.url == local_models.PRESETS["nvidia"]["url"] and conn.service == "nvidia" and conn.free
            assert m.per_minute_spin.value() == 35 and m.server_parallel_spin.value() == 2
            assert "build.nvidia.com" in m.service_note.text() and not m.service_note.isHidden()
            assert "API key" in m.conn_status.text()
            m.add_server("openai", name="OpenAI", preset="openai")
            m.url_edit.setText(server.url)                 # the fake, taken as OpenAI's address
            assert "platform.openai.com" in m.service_note.text()
            m.per_minute_spin.setValue(50)
            assert m.test_connection()
            end = time.time() + 10
            while m.checking() and time.time() < end:
                app.processEvents()
                time.sleep(0.02)
            app.processEvents()
            conn = m._conn()
            assert set(conn.models) == {"gpt-5.4-mini"}, conn.models
            spec = conn.models["gpt-5.4-mini"]
            assert spec.context == 400_000 and spec.vision and spec.price_input == 0.75 and spec.price_cached == 0.075
            m._commit_connection()                         # the table keeps the cached price it doesn't show
            assert m._conn().models["gpt-5.4-mini"].price_cached == 0.075 and m._conn().per_minute == 50
            # the suggested model listed: a first profile made with it, once
            made = [q for q in store.user_profiles.values() if q.connection == m._conn().id]
            assert len(made) == 1 and made[0].roles["*"] == "gpt-5.4-mini" == made[0].roles["structure_planner"]
            assert made[0].reasoning == {"*": "medium", "structure_planner": "medium"}
            assert "A profile 'OpenAI' was made" in m.conn_status.text() and m._page == "server"
            assert not store.problems(made[0])
            assert store.suggested_profile(m._conn()) is None          # once
            m.close()
    finally:
        server.close()


def test_the_main_tours_branch_for_a_service():
    """The main tour's 'Use another AI service…' branch in the Models window: Add a server (a ready-made service),
    its key, Test connection (a first profile, chosen for the main window), Save."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui import models_tours
    from parameter_extractor.gui.models_window import ModelsWindow
    from parameter_extractor.gui.tour import GuidedTour

    class Keys:
        def load_key(self, *a):
            return ""

        def save_key(self, *a):
            pass

        def delete_key(self, *a):
            pass
    server = FakeService()
    server.models = [{"id": "qwen/qwen4-35b-a3b"}]
    try:
        with tempfile.TemporaryDirectory() as tmp, _as("nvidia"):
            store = mp.ModelStore(Path(tmp) / "model_profiles.json")
            m = ModelsWindow(store=store, keys=Keys(), tab="profiles")
            m.show()
            tour = GuidedTour(m, models_tours.service_branch_steps(m), persistent=False)
            tour.start()
            app.processEvents()
            assert tour.bubble.title.text() == "Choose Claude or a service" and "Not validated" in tour.bubble.text.text()
            assert tour.bubble.extra.text() == "Use Claude"
            m.add_server("openai", name="NVIDIA", preset="nvidia")
            m.url_edit.setText(server.url)
            end = time.time() + 3
            while tour.index == 0 and time.time() < end:
                app.processEvents()
                time.sleep(0.05)
            assert tour.bubble.title.text() == "Its key", tour.bubble.title.text()
            assert not tour.bubble.next.isEnabled()
            m.conn_key_edit.setText("k")
            app.processEvents()
            time.sleep(0.6)
            app.processEvents()
            assert tour.bubble.next.isEnabled()
            tour.next()
            assert tour.bubble.title.text() == "Test connection" and not tour.bubble.next.isEnabled()
            assert m.test_connection()
            end = time.time() + 10
            while (m.checking() or not tour.bubble.next.isEnabled()) and time.time() < end:
                app.processEvents()
                time.sleep(0.05)
            assert m.chosen_profile and store.profile(m.chosen_profile).roles["*"] == "qwen/qwen4-35b-a3b"
            tour.next()
            assert tour.bubble.title.text() == "Save" and "is ready" in tour.bubble.waiting.text() + \
                tour.bubble.text.text() + "".join(lbl.text() for lbl in tour.bubble.findChildren(type(tour.bubble.title)))
            tour.close(finished=False)
            m.close()
    finally:
        server.close()



def test_claude_in_the_models_window():
    """The Anthropic API is a connection like the others: its page takes the API key (kept under the keychain entry
    it always had), the main tour's branch offers Use Claude (Standard chosen after Save), and the main window
    gets the key back from the window; Settings no longer has a page for it."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui import models_tours
    from parameter_extractor.gui.models_window import ModelsWindow
    from parameter_extractor.gui.settings_dialog import PAGES
    from parameter_extractor.gui.tour import GuidedTour
    assert "anthropic" not in PAGES

    class Keys:
        def __init__(self):
            self.saved = {}

        def load_key(self, account="anthropic-api-key"):
            return self.saved.get(account, "")

        def save_key(self, key, account="anthropic-api-key"):
            self.saved[account] = key
            return True

        def delete_key(self, account="anthropic-api-key"):
            self.saved.pop(account, None)
    with tempfile.TemporaryDirectory() as tmp:
        store = mp.ModelStore(Path(tmp) / "model_profiles.json")
        assert store.anthropic().account == "anthropic-api-key"
        keys = Keys()
        m = ModelsWindow(store=store, keys=keys, tab="profiles", anthropic_key="")
        m.show()
        tour = GuidedTour(m, models_tours.service_branch_steps(m), persistent=False)
        tour.start()
        app.processEvents()
        tour.bubble.extra.click()                                         # Use Claude
        end = time.time() + 3
        while tour.index == 0 and time.time() < end:
            app.processEvents()
            time.sleep(0.05)
        assert tour.bubble.title.text() == "Its key" and m._conn().is_anthropic and m.chosen_profile == "standard"
        assert m.server_box.isVisible() and m.conn_key_edit.isVisible() and not m.url_edit.isVisible()
        assert m.test_btn.isVisible() and not m.remove_server_btn.isVisible()
        m.conn_key_edit.setText("sk-ant-test")
        assert "Key added" in m.key_note.text()
        assert m.anthropic_key() == "sk-ant-test"
        tour.close(finished=False)
        m.save()
        assert keys.saved == {"anthropic-api-key": "sk-ant-test"}
        m2 = ModelsWindow(store=store, keys=keys, tab="connections", select=mp.ANTHROPIC, anthropic_key="sk-ant-held")
        assert m2.conn_key_edit.text() == "sk-ant-held"                   # the key the app holds now
        m2.close()


def test_models_listed_as_free_are_checked():
    """A model priced 0 on a hosted service: Gemini's key is asked whether it has billing before anything is sent
    (once per key); billed -> NotFreeError, nothing read. OpenRouter: an answer reporting a cost stops the run."""
    from parameter_extractor.schemas.paper_metadata import PaperMetadata
    from parameter_extractor.api_client import _streamed
    _streamed.max_tokens = 4000
    assert local_models.tier_prices("gemini", "gemini-3.8-flash", True) == (0.0, 0.0, 0.0)
    assert local_models.tier_prices("gemini", "gemini-3.1-pro-preview", True)[0] > 0      # paid only
    assert local_models.tier_prices("gemini", "gemini-3.8-flash", False)[0] > 0
    assert local_models.tier_prices("nvidia", "anything", False) == (0.0, 0.0, 0.0)
    assert [local_models.price_group(*a) for a in ((True, None, None), (False, 0, 0), (False, 0.1, 0),
                                                   (False, None, None))] == ["free", "free", "paid", "unset"]
    server = FakeService()
    limit0 = (429, {}, {"error": {"message": "Quota exceeded for metric: generativelanguage.googleapis.com/"
                                             "generate_content_free_tier_requests, limit: 0, model: gemini-3.1-pro"}})

    def ask(ctx, model="gemini-3.8-flash"):
        return local_models.send(ctx, "metadata", model, system_prompt="s", content="c", response_model=PaperMetadata)
    try:
        with _as("gemini"):
            local_models._free_checks.clear()
            local = dict(_local(server, "gemini-3.8-flash", prices=(0.0, 0.0, 0.0)), api_key="free-key")
            ctx, notes = _ctx(local)
            server.refuse = [limit0]
            assert ask(ctx).parsed_output is not None
            assert [st for _, st, _ in server.requests] == ["free-check", "metadata"]
            assert server.requests[0][2]["model"] in local_models.GEMINI_PAID_ONLY
            assert any("free tier" in n for n in notes)
            assert ask(ctx).parsed_output is not None and len(server.requests) == 3       # asked once per key
            # a key with billing: the paid-only model answers -> stopped before the step is sent
            server.requests.clear()
            ctx, notes = _ctx(dict(local, api_key="billed-key"))
            try:
                ask(ctx)
                raise AssertionError("a billed key must stop a model listed as free")
            except local_models.NotFreeError as e:
                assert "billing" in str(e) and "Nothing was sent" in str(e)
            assert [st for _, st, _ in server.requests] == ["free-check"]
            # couldn't tell (both paid-only models gone): the run goes on, with a note
            server.requests.clear()
            gone = (404, {}, {"error": {"message": "models/x is not found for API version v1beta"}})
            server.refuse = [gone, gone]
            ctx, notes = _ctx(dict(local, api_key="other-key"))
            assert ask(ctx).parsed_output is not None and any("couldn't confirm" in n for n in notes)
            # nothing between requests: no timer, however long the app stays open after the last check
            server.requests.clear()
            threads = threading.active_count()
            with patch.object(local_models, "FREE_CHECK_EVERY", 0.2):
                end = time.time() + 1.0
                while time.time() < end:
                    time.sleep(0.05)
                assert server.requests == [] and threading.active_count() <= threads   # the fake's finished handlers may end
                # a run told to stop: a step still starting asks nothing, not even the check that has run out
                ctx, notes = _ctx(dict(local, api_key="free-key"))
                ctx.cancel_event = threading.Event()
                ctx.cancel_event.set()
                try:
                    ask(ctx)
                    raise AssertionError("a cancelled run sends nothing")
                except errors.RunCancelledError:
                    pass
                assert server.requests == []
            # a model with prices: no check
            server.requests.clear()
            ctx, _ = _ctx(dict(_local(server, "gemini-3.8-flash", prices=(0.75, 3.75, 0.075)), api_key="k4"))
            assert ask(ctx).parsed_output is not None and len(server.requests) == 1
        with _as("openrouter"):
            server.requests.clear()
            ctx, _ = _ctx(_local(server, "some/model:free", prices=(0.0, 0.0, 0.0)))
            assert ask(ctx, "some/model:free").parsed_output is not None
            assert server.requests[-1][2]["usage"] == {"include": True}
            server.cost = 0.0021
            try:
                ask(ctx, "some/model:free")
                raise AssertionError("a cost reported for a free model must stop the run")
            except local_models.NotFreeError as e:
                assert "$0.0021" in str(e)
            ctx, _ = _ctx(_local(server, "paid/model", prices=(1.0, 2.0, None)))
            assert ask(ctx, "paid/model").parsed_output is not None       # a priced model: its cost is expected
    finally:
        server.close()


def test_model_selections_grouped_free_and_paid():
    """The server page's 'Model selections': headings Free / Paid (Paid only on a free-tier key) / Price not set,
    the rows under them; the free-tier switch prices the models again; headings are never taken for a model."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui.models_window import GROUP_ROLE, ModelsWindow

    class Keys:
        def load_key(self, *a):
            return ""

        def save_key(self, *a):
            pass

        def delete_key(self, *a):
            pass
    with tempfile.TemporaryDirectory() as tmp:
        store = mp.ModelStore(Path(tmp) / "model_profiles.json")
        m = ModelsWindow(store=store, keys=Keys(), tab="profiles")
        m.show()
        assert m.models_box.title() == "Model selections"
        m.add_server("openai", name="Gemini", preset="gemini")
        conn = m._conn()
        assert conn.free and not m.free_box.isHidden() and m.free_box.isChecked()
        for name in ("gemini-3.8-flash", "gemini-3.1-pro-preview", "someone/else"):
            conn.models[name] = mp.ServerModel(context=1_000_000, vision=True,
                                               price_input=local_models.tier_prices("gemini", name, True)[0],
                                               price_output=local_models.tier_prices("gemini", name, True)[1])
        m._loading = True
        m._fill_models(conn)
        m._loading = False
        t = m.models_table

        def layout():
            return [("# " + t.item(r, 0).text().split("  ·")[0]) if t.item(r, 0).data(GROUP_ROLE) else
                    t.item(r, 0).text() for r in range(t.rowCount())]
        assert layout() == ["# Free", "gemini-3.8-flash", "# Paid only", "gemini-3.1-pro-preview",
                            "# Price not set", "someone/else"], layout()
        assert t.columnSpan(0, 0) == t.columnCount()
        t.setCurrentCell(0, 0)                                  # a heading: no model chosen
        m.remove_model()
        assert len(conn.models) == 3 and set(m._models_from_table()) == set(conn.models)
        m.free_box.setChecked(False)                           # billed: the service's prices
        assert not m._conn().free and m._conn().models["gemini-3.8-flash"].price_input == 0.75
        assert layout() == ["# Paid", "gemini-3.8-flash", "gemini-3.1-pro-preview", "# Price not set",
                            "someone/else"], layout()
        t.setCurrentCell(2, 0)
        m.remove_model()
        assert set(m._conn().models) == {"gemini-3.8-flash", "someone/else"}
        m.add_server("openai", name="OpenAI", preset="openai")
        assert m.free_box.isHidden() or not m._server_form.isRowVisible(m.free_box)
        m.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
