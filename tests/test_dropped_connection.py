"""
A streamed answer cut off by the server or the network (e.g. httpx
RemoteProtocolError "peer closed connection without sending complete message body" in the structure step,
shown as "a bug in the app"). Now the request is asked again (twice, after a short wait), then a NetworkError
naming the step. No API calls.

Run with: python tests/test_dropped_connection.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import httpx2 as httpx_mod                     # the HTTP stack the installed anthropic SDK uses

from parameter_extractor import api_client, errors


def _ctx():
    notes = []
    return SimpleNamespace(config=SimpleNamespace(handoff_dir=None), cancel_event=threading.Event(), usage=[],
                           note=lambda stage, msg: notes.append((stage, msg)), notes=notes)


def _dropping(times):
    calls = {"n": 0}

    def fake_send(ctx, model, **kwargs):
        calls["n"] += 1
        if calls["n"] <= times:
            raise httpx_mod.RemoteProtocolError("peer closed connection without sending complete message body "
                                                "(incomplete chunked read)")
        return "answer"
    return fake_send, calls


def test_recognised():
    assert api_client._dropped_connection(httpx_mod.RemoteProtocolError("x"))
    assert api_client._dropped_connection(httpx_mod.ReadTimeout("x"))
    assert not api_client._dropped_connection(ValueError("x"))


def test_a_silent_stream_counts_as_dropped():
    """A stream that starts and then sends nothing ends after STREAM_SILENCE_SEC (not the SDK's 10 minutes) with
    an error that is asked again like a dropped connection. A local server; no API calls."""
    import json
    import socket
    import time
    from http.server import BaseHTTPRequestHandler, HTTPServer
    stop = threading.Event()

    class Stalling(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("content-length", 0)))
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            start = {"type": "message_start", "message": {
                "id": "msg_1", "type": "message", "role": "assistant", "model": "m", "content": [],
                "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 0}}}
            self.wfile.write(f"event: message_start\ndata: {json.dumps(start)}\n\n".encode())
            self.wfile.flush()
            stop.wait(10)                      # then silence

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Stalling)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with patch.object(api_client, "STREAM_SILENCE_SEC", 1):
            client = api_client.anthropic_client("sk-test-not-a-key", max_retries=0)
        client = client.with_options(base_url=f"http://127.0.0.1:{server.server_port}")
        began = time.monotonic()
        try:
            with client.messages.stream(model="m", max_tokens=10, messages=[{"role": "user", "content": "x"}]) as st:
                for _ in st:
                    pass
        except Exception as e:                 # noqa: BLE001
            assert api_client._dropped_connection(e), repr(e)
        else:
            raise AssertionError("the silent stream ended without an error")
        assert time.monotonic() - began < 8
    finally:
        stop.set()
        server.shutdown()
    assert api_client.STREAM_SILENCE_SEC >= 120        # far beyond a quiet moment of a working answer


def test_asked_again_then_works():
    fake, calls = _dropping(2)
    ctx = _ctx()
    with patch.object(api_client, "_send", fake), patch.object(api_client, "STREAM_RETRY_WAITS", (0, 0)):
        assert api_client._send_mapping_errors(ctx, "structure_planner", "m") == "answer"
    assert calls["n"] == 3 and len(ctx.notes) == 2


def test_gives_up_with_a_plain_message():
    fake, calls = _dropping(10)
    with patch.object(api_client, "_send", fake), patch.object(api_client, "STREAM_RETRY_WAITS", (0, 0)):
        try:
            api_client._send_mapping_errors(_ctx(), "structure_planner", "m")
        except errors.NetworkError as e:
            assert "structure_planner" in str(e) and "broke off" in str(e)
        else:
            raise AssertionError("no NetworkError")
    assert calls["n"] == 3


def test_cancel_during_the_wait():
    fake, _ = _dropping(10)
    ctx = _ctx()
    ctx.cancel_event.set()
    with patch.object(api_client, "_send", fake):
        try:
            api_client._send_mapping_errors(ctx, "chemistry", "m")
        except errors.RunCancelledError:
            pass
        else:
            raise AssertionError("not cancelled")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS:", name)
    print("All dropped-connection tests passed.")
