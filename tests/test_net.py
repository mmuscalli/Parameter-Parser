"""
The app's urllib requests trust certifi's root certificates as well as the system's (net.py): on a fresh Windows
installation the system's store lacks roots that PubChem, arXiv or GitHub need. Offline.

Run with: python tests/test_net.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import ssl
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import certifi  # noqa: E402

import parameter_extractor  # noqa: E402,F401 -- importing the package installs the handler
from parameter_extractor import net  # noqa: E402


def test_every_urllib_request_uses_the_context():
    handlers = [h for h in urllib.request._opener.handlers if isinstance(h, urllib.request.HTTPSHandler)]
    assert len(handlers) == 1 and isinstance(handlers[0], net._HTTPSHandler), handlers


def test_the_context_trusts_certifis_roots():
    bare = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)        # what a store without roots gives
    bare.load_verify_locations(certifi.where())
    assert net.ca_count() >= bare.cert_store_stats()["x509_ca"] > 100
    ctx = net.context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
    assert net.context() is ctx                            # built once


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok {name}")
