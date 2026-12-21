"""HTTPS certificates for the app's own web requests (urllib: PubChem, arXiv, Zotero, the update check, the
exoplanet archive, model downloads and hosted model servers).

urllib checks a server's certificate against the system's store. On a fresh Windows installation that store holds
only the root certificates Windows has needed so far (it fetches others when a browser asks for them), so a
request to a site whose root isn't there yet fails with CERTIFICATE_VERIFY_FAILED. The context here trusts the
system's certificates and certifi's bundle (the one the Anthropic client and requests use), and `install()` makes
it the default for every urllib request in the process.
"""
from __future__ import annotations

import http.client
import ssl
import threading
import urllib.request
from typing import Optional

_context: Optional[ssl.SSLContext] = None
_lock = threading.Lock()
_installed = False


def context() -> ssl.SSLContext:
    """The system's certificates plus certifi's (built once; certifi missing: the system's alone)."""
    global _context
    with _lock:
        if _context is None:
            ctx = ssl.create_default_context()
            try:
                import certifi
                ctx.load_verify_locations(certifi.where())
            except (ImportError, OSError, ssl.SSLError):
                pass
            _context = ctx
        return _context


class _HTTPSHandler(urllib.request.HTTPSHandler):
    """urllib's HTTPS handler with `context()`, built at the first HTTPS request (not at import)."""

    def https_open(self, req):
        return self.do_open(http.client.HTTPSConnection, req, context=context())


def install() -> None:
    """Make `context()` the default for urllib's requests in this process (once)."""
    global _installed
    if not _installed:
        urllib.request.install_opener(urllib.request.build_opener(_HTTPSHandler()))
        _installed = True


def ca_count() -> int:
    """How many root certificates the context trusts (the self-check: certifi's bundle alone has over 100)."""
    return context().cert_store_stats().get("x509_ca", 0)
