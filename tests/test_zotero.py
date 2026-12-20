"""
Papers from Zotero (zotero.py, gui/zotero_dialog.py), against a small Zotero server played in this process: the
local API (no key; switched off until allowed in Zotero), the Web API (a key; its user ID from /keys/current;
PDFs downloaded once), paging, waiting when asked to, the libraries, collections nested, papers with a PDF, an arXiv
ID or a DOI, and the window that adds them to the paper list; tags written after a run (a write key asked of the local Zotero:
allowed once / always / denied; the web key; other tags kept; an item changed meanwhile). Nothing reaches a real
Zotero.

Run with: python tests/test_zotero.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import json
import os
import sys
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from parameter_extractor import zotero as zt  # noqa: E402

PDF_BYTES = b"%PDF-1.4\n% a test file\n"
WORK = Path(tempfile.mkdtemp(prefix="zotero_test_"))
LOCAL_PDF = WORK / "storage" / "Eder and Rode - 1994.pdf"
LOCAL_PDF.parent.mkdir(parents=True)
LOCAL_PDF.write_bytes(PDF_BYTES)
KEY = "test-key"


def _paper(key, title, creators, date="", doi="", url="", extra="", pdf=""):
    obj = {"key": key, "data": {"key": key, "itemType": "journalArticle", "title": title, "creators": creators,
                                "date": date, "DOI": doi, "url": url, "extra": extra},
           "meta": {"numChildren": 1 if pdf else 0}, "links": {}}
    if pdf:
        obj["links"]["attachment"] = {"href": f"http://zotero.test/users/0/items/{pdf}",
                                      "attachmentType": "application/pdf"}
    return obj


EDER = _paper("AAAA1111", "Influence of alkali cations", [{"lastName": "Eder", "firstName": "A."},
                                                          {"lastName": "Rode", "firstName": "B."}],
              "1994-03", doi="10.1039/DT9940001125", pdf="PDF11111")
PREPRINT = _paper("BBBB2222", "A planet around a star", [{"name": "Ana Lopez", "creatorType": "author"},
                                                        {"name": "Ben Kim"}, {"name": "Cy Ode"}],
                  "2023", url="https://arxiv.org/abs/2308.05343")
DOI_ONLY = _paper("CCCC3333", "Only a DOI", [{"lastName": "Ohara"}], "2007",
                  extra="Some note\nDOI: 10.1007/s11084-007-9067-4.")
BARE = _paper("DDDD4444", "Nothing to read it by", [], "")
NOTE = {"key": "NNNN5555", "data": {"key": "NNNN5555", "itemType": "note", "note": "a note"}, "meta": {}}
LIBRARY = [EDER, PREPRINT, DOI_ONLY, BARE, NOTE]
GROUP = [_paper(f"G{n:07d}", f"Group paper {n}", [{"lastName": f"Author{n}"}], "2020") for n in range(230)]
COLLECTIONS = [{"key": "COLTOP01", "data": {"key": "COLTOP01", "name": "Peptides", "parentCollection": False},
                "meta": {"numItems": 1}},
               {"key": "COLSUB02", "data": {"key": "COLSUB02", "name": "Glycine", "parentCollection": "COLTOP01"},
                "meta": {"numItems": 0}}]


class Zotero:
    """What the fake server does: switches and what it was asked."""
    local_enabled = True
    busy_once = False
    asked = []
    answer = "always"            # the user's choice in Zotero's dialog: once / always / deny
    keys = {}                    # local write keys given -> still valid
    prompts = 0
    writes = []                  # (path, objects)
    bump_once = ""               # an item changed in Zotero just before the next write (412 for it)
    attachments = []             # child attachments made: their JSON
    files = {}                   # attachment key -> bytes stored
    uploads = {}                 # upload key -> (attachment key, md5, filename, bytes received)


def _by_key():
    return {o["key"]: o for o in LIBRARY + GROUP + Zotero.attachments}


for _o in LIBRARY + GROUP:
    _o["version"] = 5
    _o["data"]["version"] = 5
    _o["data"].setdefault("tags", [])
EDER["data"]["tags"] = [{"tag": "peptides", "type": 1}, {"tag": "RUMMAGED: failed"}]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, headers=None, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _page(self, objs, q):
        query = (q.get("q") or [""])[0].lower()
        if query:
            objs = [o for o in objs if query in json.dumps(o["data"]).lower()]
        start, limit = int((q.get("start") or ["0"])[0]), int((q.get("limit") or ["25"])[0])
        assert limit <= 100, "the Web API's pages are at most 100"
        self._send(200, objs[start:start + limit], {"Total-Results": str(len(objs)), "X-Zotero-Version": "10.0"})

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        q, path = urllib.parse.parse_qs(url.query), url.path
        Zotero.asked.append((path, self.headers.get("Zotero-API-Key", "")))
        assert self.headers.get("Zotero-API-Version") == "3"
        if path.startswith("/local/"):           # the local API, served under /local/api
            if not Zotero.local_enabled:
                return self._send(403, b"Local API is not enabled", ctype="text/plain")
            path = path[len("/local/api"):]
            web = False
        else:                                    # the Web API, served under /web
            path = path[len("/web"):]
            web = True
            if self.headers.get("Zotero-API-Key") != KEY:
                return self._send(403, b"Invalid key", ctype="text/plain")
            if Zotero.busy_once:
                Zotero.busy_once = False
                return self._send(429, b"Too many requests", {"Retry-After": "0"}, ctype="text/plain")
        user = "/users/123" if web else "/users/0"
        if web and path == "/keys/current":
            return self._send(200, {"userID": 123, "username": "tester", "access": {"user": {"library": True}}})
        if path == f"{user}/groups":
            return self._page([{"id": 77, "data": {"id": 77, "name": "Lab group"}}], q)
        if path == f"{user}/collections":
            return self._page(COLLECTIONS, q)
        if path in (f"{user}/items", "/groups/77/items") and (q.get("itemType") or [""])[0] == "attachment":
            tag = (q.get("tag") or [""])[0]
            return self._page([a for a in Zotero.attachments
                               if not tag or tag in [t["tag"] for t in a["data"]["tags"]]], q)
        if path.endswith("/children"):
            parent = path.split("/")[-2]
            return self._page([a for a in Zotero.attachments if a["data"]["parentItem"] == parent], q)
        if path in (f"{user}/items", "/groups/77/items") and q.get("itemKey"):
            wanted = q["itemKey"][0].split(",")
            return self._page([o for o in LIBRARY + GROUP + Zotero.attachments if o["key"] in wanted], q)
        if path in (f"{user}/items/top", f"{user}/items"):
            return self._page(LIBRARY, q)
        if path == f"{user}/collections/COLTOP01/items/top":
            return self._page([EDER], q)
        if path == f"{user}/collections/COLSUB02/items/top":
            return self._page([], q)
        if path == "/groups/77/items/top":
            return self._page(GROUP, q)
        if not web and path == f"{user}/items/PDF11111/file/view/url":
            return self._send(200, LOCAL_PDF.as_uri().encode(), ctype="text/plain")
        if web and path == f"{user}/items/PDF11111/file":
            return self._send(200, PDF_BYTES, ctype="application/pdf")
        return self._send(404, b"Not found", ctype="text/plain")

    def do_POST(self):
        import hashlib
        path = urllib.parse.urlparse(self.path).path
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if path.startswith(("/local/api/local/uploads/", "/s3/")):      # the file itself: the upload key is enough
            key = path.rsplit("/", 1)[-1]
            att, md5, name, _ = Zotero.uploads[key]
            if path.startswith("/s3/"):
                assert raw.startswith(b"PRE") and raw.endswith(b"SUF") and \
                    self.headers.get("Content-Type") == "multipart/form-data; boundary=x"
                raw = raw[3:-3]
            if hashlib.md5(raw).hexdigest() != md5:
                return self._send(400, b"MD5 mismatch", ctype="text/plain")
            Zotero.uploads[key] = (att, md5, name, raw)
            return self._send(201, b"")
        form = urllib.parse.parse_qs(raw.decode()) \
            if self.headers.get("Content-Type") == "application/x-www-form-urlencoded" else None
        body = None if form is not None else json.loads(raw or b"null")
        if path == "/local/api/local/authorize":
            if self.headers.get("Zotero-Server-ID") != "SERVER1":
                return self._send(428, b"Zotero-Server-ID not provided", ctype="text/plain")
            assert body == {"appName": "RUMMAGED"}, body
            Zotero.prompts += 1
            if Zotero.answer == "deny":
                return self._send(403, {"denied": True})
            key = f"localkey{Zotero.prompts}"
            Zotero.keys[key] = True
            return self._send(200, {"key": key, "remember": Zotero.answer == "always"})
        if path.startswith("/local/api/"):
            if self.headers.get("Zotero-Server-ID") != "SERVER1":
                return self._send(428, b"Zotero-Server-ID not provided", ctype="text/plain")
            key = self.headers.get("Zotero-API-Key", "")
            if not Zotero.keys.get(key):
                return self._send(401, b"Unauthorized", {"WWW-Authenticate": 'Zotero-API-Key realm="Zotero Local API"'},
                                  ctype="text/plain")
            if Zotero.answer == "once":
                Zotero.keys[key] = False             # used up
            path = path[len("/local/api"):]
        else:
            if self.headers.get("Zotero-API-Key") != KEY:
                return self._send(403, b"Write access denied", ctype="text/plain")
            path = path[len("/web"):]
        if path.endswith("/file"):
            return self._file(path, form, local=self.path.startswith("/local/"))
        assert path.endswith("/items") and isinstance(body, list) and len(body) <= 50
        Zotero.writes.append((path, body))
        if all("key" not in o for o in body):         # new child attachments
            out = {"successful": {}, "failed": {}}
            for i, obj in enumerate(body):
                assert obj["itemType"] == "attachment" and obj["linkMode"] == "imported_file" and obj["parentItem"]
                key = f"ATT{len(Zotero.attachments):05d}"
                made = {"key": key, "version": 1, "data": dict(obj, key=key, version=1)}
                Zotero.attachments.append(made)
                out["successful"][str(i)] = made
            return self._send(200, out)
        if Zotero.bump_once:                         # changed in Zotero meanwhile
            _by_key()[Zotero.bump_once]["version"] += 1
            Zotero.bump_once = ""
        items, out = _by_key(), {"successful": {}, "unchanged": {}, "failed": {}}
        for i, obj in enumerate(body):
            item = items[obj["key"]]
            if obj["version"] != item["version"]:
                out["failed"][str(i)] = {"key": obj["key"], "code": 412, "message": "Item has been modified"}
                continue
            item["data"]["tags"] = obj["tags"]
            item["version"] += 1
            item["data"]["version"] = item["version"]
            out["successful"][str(i)] = item
        return self._send(200, out)

    def _file(self, path, form, local):
        key = path.split("/")[-2]
        att = next(a for a in Zotero.attachments if a["key"] == key)["data"]
        if self.headers.get("If-None-Match") == "*":
            if att["md5"]:
                return self._send(412, b"File exists", ctype="text/plain")
        elif self.headers.get("If-Match"):
            if self.headers["If-Match"] != att["md5"]:
                return self._send(412, b"The file has changed remotely", ctype="text/plain")
        else:
            return self._send(428, b"If-Match or If-None-Match was not provided", ctype="text/plain")
        Zotero.writes.append((path, form))
        if "upload" in form:                          # register
            att_key, md5, name, data = Zotero.uploads.pop(form["upload"][0])
            assert att_key == key and data is not None, "registered before the file was sent"
            att.update(md5=md5, filename=name)
            Zotero.files[key] = data
            return self._send(204, b"")
        md5, name = form["md5"][0], form["filename"][0]
        assert int(form["mtime"][0]) > 10 ** 12, "milliseconds"
        if md5 == att["md5"]:
            return self._send(200, {"exists": 1})
        upload = f"UP{len(Zotero.uploads)}{key}"
        Zotero.uploads[upload] = (key, md5, name, None)
        if local:
            return self._send(200, {"url": f"{BASE}/local/api/local/uploads/{upload}", "contentType": "text/csv",
                                    "prefix": "", "suffix": "", "uploadKey": upload})
        return self._send(200, {"url": f"{BASE}/s3/{upload}", "contentType": "multipart/form-data; boundary=x",
                                "prefix": "PRE", "suffix": "SUF", "uploadKey": upload})

    def end_headers(self):
        if self.path.startswith("/local/"):
            self.send_header("Zotero-Server-ID", "SERVER1")
        super().end_headers()


SERVER = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=SERVER.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{SERVER.server_address[1]}"
LOCAL = zt.Connection("local", base=BASE + "/local/api")
WEB = zt.Connection("web", api_key=KEY, base=BASE + "/web")


def test_the_local_api():
    Zotero.local_enabled = False
    try:
        zt.check(LOCAL)
        raise AssertionError("a switched-off local API must say how to switch it on")
    except zt.ZoteroError as e:
        assert str(e) == zt.ENABLE_HELP, e
    Zotero.local_enabled = True
    line, _ = zt.check(LOCAL)
    assert "10.0" in line and "this computer" in line, line
    assert all(not key for _, key in Zotero.asked), "no key is sent to the local API"
    libs = zt.libraries(LOCAL)
    assert [(lib.kind, lib.id, lib.name) for lib in libs] == [("user", "0", "My Library"), ("group", "77", "Lab group")]
    found = zt.items(LOCAL, libs[0])
    assert [i.key for i in found] == ["AAAA1111", "BBBB2222", "CCCC3333", "DDDD4444"], "notes are left out"
    eder, preprint, doi_only, bare = found
    assert (eder.authors, eder.year, eder.doi, eder.pdf_key) == ("Eder and Rode", "1994", "10.1039/DT9940001125",
                                                                 "PDF11111")
    assert preprint.authors == "Lopez et al." and preprint.identifier == "2308.05343", preprint
    assert doi_only.identifier == "10.1007/s11084-007-9067-4", "a DOI in Extra, without its full stop"
    assert bare.identifier == "" and not bare.pdf_key
    assert zt.pdf(LOCAL, libs[0], eder, WORK / "cache") == LOCAL_PDF, "Zotero's own file, not a copy"
    assert not (WORK / "cache").exists()
    try:
        zt.pdf(LOCAL, libs[0], bare, WORK / "cache")
        raise AssertionError("no PDF")
    except zt.ZoteroError:
        pass
    assert [i.key for i in zt.items(LOCAL, libs[0], query="alkali")] == ["AAAA1111"]
    assert [i.key for i in zt.items(LOCAL, libs[0], "COLTOP01")] == ["AAAA1111"]
    nested = zt.tree(zt.collections(LOCAL, libs[0]))
    assert [c.name for c in nested[""]] == ["Peptides"] and [c.name for c in nested["COLTOP01"]] == ["Glycine"]
    pages = []
    group = zt.items(LOCAL, libs[1], progress=lambda got, total: pages.append((got, total)))
    assert len(group) == 230 and pages == [(100, 230), (200, 230), (230, 230)], pages


def test_zotero_not_running():
    try:
        zt.check(zt.Connection("local", base="http://127.0.0.1:9"))
        raise AssertionError("nothing listens there")
    except zt.ZoteroError as e:
        assert str(e) == zt.NOT_RUNNING


def test_the_web_api():
    try:
        zt.check(zt.Connection("web", base=BASE + "/web"))
        raise AssertionError("a key is needed")
    except zt.ZoteroError as e:
        assert "API key" in str(e)
    try:
        zt.check(zt.Connection("web", api_key="wrong", base=BASE + "/web"))
        raise AssertionError("a wrong key is refused")
    except zt.ZoteroError as e:
        assert "refused" in str(e)
    line, conn = zt.check(WEB)
    assert conn.user_id == "123" and "tester" in line, (line, conn)
    Zotero.busy_once = True                      # 429 + Retry-After: asked again
    libs = zt.libraries(conn)
    assert libs[0].id == "123" and libs[0].prefix(conn) == "/users/123"
    eder = zt.items(conn, libs[0])[0]
    cache = WORK / "web_cache"
    path = zt.pdf(conn, libs[0], eder, cache)
    assert path.parent.parent == cache and path.name == "eder1994.pdf" and path.read_bytes() == PDF_BYTES
    Zotero.asked.clear()
    assert zt.pdf(conn, libs[0], eder, cache) == path and not Zotero.asked, "downloaded once"
    assert not list(cache.rglob("*.part"))


def test_tags_after_a_run():
    from parameter_extractor.gui.zotero_tagging import changes_for
    lib, group = zt.libraries(LOCAL)
    origins = {"a.pdf": (lib, "AAAA1111"), "2308.05343": (lib, "BBBB2222"), "g.pdf": (group, "G0000001")}
    changes = changes_for([("a.pdf", True), ("2308.05343", False), ("g.pdf", True), ("other.pdf", True)],
                          origins, "Prebiotic chemistry")
    assert set(changes) == {("user", "0"), ("group", "77")}, "papers not from Zotero are left out"
    assert changes[("user", "0")][1] == {
        "AAAA1111": ([zt.TAG_DONE, "RUMMAGED: Prebiotic chemistry"], [zt.TAG_FAILED]),
        "BBBB2222": ([zt.TAG_FAILED], [])}
    # Zotero on this computer, allowed always: one dialog, the key kept, other tags kept, the failed tag removed
    Zotero.answer, Zotero.prompts, Zotero.writes[:] = "always", 0, []
    kept = []
    tagger = zt.Tagger(LOCAL, on_key=kept.append)
    result = tagger.tag(lib, changes[("user", "0")][1])
    assert result == {"AAAA1111": "changed", "BBBB2222": "changed"}, result
    assert Zotero.prompts == 1 and kept == ["localkey1"] and len(Zotero.writes) == 1, "one write for the library"
    assert [t["tag"] for t in EDER["data"]["tags"]] == ["peptides", zt.TAG_DONE, "RUMMAGED: Prebiotic chemistry"]
    assert EDER["data"]["tags"][0] == {"tag": "peptides", "type": 1}
    assert [t["tag"] for t in PREPRINT["data"]["tags"]] == [zt.TAG_FAILED]
    # the same again: nothing to change, nothing written
    assert set(zt.Tagger(LOCAL, local_key="localkey1").tag(lib, changes[("user", "0")][1]).values()) == {"unchanged"}
    assert len(Zotero.writes) == 1
    # the kept key, the group; and an item changed in Zotero meanwhile: read again and written
    Zotero.bump_once = "G0000001"
    tagger = zt.Tagger(LOCAL, local_key="localkey1")
    assert tagger.tag(group, changes[("group", "77")][1]) == {"G0000001": "changed"}
    assert Zotero.prompts == 1 and len(Zotero.writes) == 3 and Zotero.writes[-1][0] == "/groups/77/items"
    # allowed once: the key is used up by its write; the next write asks again
    Zotero.answer, Zotero.keys = "once", {}
    tagger = zt.Tagger(LOCAL)
    tagger.tag(lib, {"CCCC3333": (["x"], [])})
    tagger.tag(lib, {"CCCC3333": (["y"], [])})
    assert Zotero.prompts == 3 and [t["tag"] for t in DOI_ONLY["data"]["tags"]] == ["x", "y"]
    # a kept key cleared in Zotero (401): asked again once
    Zotero.answer = "always"
    tagger = zt.Tagger(LOCAL, local_key="revoked")
    assert tagger.tag(lib, {"CCCC3333": (["z"], [])}) == {"CCCC3333": "changed"} and Zotero.prompts == 4
    # denied: nothing changed, said so
    Zotero.answer = "deny"
    try:
        zt.Tagger(LOCAL).tag(lib, {"CCCC3333": (["no"], [])})
        raise AssertionError("denied")
    except zt.ZoteroError as e:
        assert "wasn't allowed" in str(e), e
    assert "no" not in [t["tag"] for t in DOI_ONLY["data"]["tags"]]
    # zotero.org: the API key writes; a key without write access is said so
    Zotero.answer = "always"
    _, conn = zt.check(WEB)
    web_lib = zt.libraries(conn)[0]
    assert zt.Tagger(conn).tag(web_lib, {"BBBB2222": ([zt.TAG_DONE], [zt.TAG_FAILED])}) == {"BBBB2222": "changed"}
    assert [t["tag"] for t in PREPRINT["data"]["tags"]] == [zt.TAG_DONE]
    assert Zotero.writes[-1][0] == "/users/123/items"
    bad = zt.Connection("web", api_key="wrong", user_id="123", base=BASE + "/web")
    try:
        zt.Tagger(bad).tag(web_lib, {"BBBB2222": (["q"], [])})
        raise AssertionError("a key without write access")
    except zt.ZoteroError:
        pass
    assert zt.merged_tags([{"tag": "a"}], [], ["b"]) is None


def test_data_files():
    from parameter_extractor.gui.zotero_tagging import paper_csv
    lib = zt.libraries(LOCAL)[0]
    assert zt.paper_stem(zt._item(EDER)) == "eder1994"
    assert zt.paper_stem(zt.Item("K1", "t", creators=["Müller-Schmidt"], year="2001")) == "mullerschmidt2001"
    assert zt.paper_stem(zt.Item("K1ABC", "t")) == "k1abc"
    assert zt.data_file_name("eder1994", "Prebiotic chemistry") == "RUMMAGED_eder1994_Prebiotic-Chemistry.csv"
    assert zt.data_file_name("kim2017", "Exoplanets (transits)") == "RUMMAGED_kim2017_Exoplanets-Transits.csv"
    src = WORK / "paper.csv"
    src.write_text("a,b,c\n1,,x\n2,,\n", encoding="utf-8")
    assert paper_csv(src, WORK / "kept.csv", False).read_text() == src.read_text(), "a single run's file as it is"
    assert paper_csv(src, WORK / "cut.csv", True).read_text().splitlines() == ["a,c", "1,x", "2,"]
    name = zt.data_file_name("eder1994", "Prebiotic chemistry")
    # allowed only once: attaching needs Always Allow (several writes), nothing made
    Zotero.answer, Zotero.keys, Zotero.attachments[:] = "once", {}, []
    try:
        zt.Tagger(LOCAL).attach(lib, "AAAA1111", src, name)
        raise AssertionError("needs Always Allow")
    except zt.ZoteroError as e:
        assert "Always Allow" in str(e)
    assert not Zotero.attachments
    # always: made, sent to Zotero itself, registered
    Zotero.answer = "always"
    tagger = zt.Tagger(LOCAL)
    assert tagger.attach(lib, "AAAA1111", src, name) == "attached"
    (att,) = Zotero.attachments
    assert att["data"]["parentItem"] == "AAAA1111" and att["data"]["title"] == name
    assert Zotero.files[att["key"]] == src.read_bytes() and att["data"]["filename"] == name
    assert zt.data_files(LOCAL, lib) == {"AAAA1111": [name]}
    # an attachment of that name made before it was tagged: tagged when met again, then found
    att["data"]["tags"] = []
    assert zt.data_files(LOCAL, lib) == {}
    assert tagger.attach(lib, "AAAA1111", src, name) == "unchanged"
    assert zt.data_files(LOCAL, lib) == {"AAAA1111": [name]}
    # the same file again: nothing written; a new one: the attachment's file replaced, not a second attachment
    writes = len(Zotero.writes)
    assert tagger.attach(lib, "AAAA1111", src, name) == "unchanged" and len(Zotero.writes) == writes
    src.write_text("a,b,c\n3,,y\n", encoding="utf-8")
    assert tagger.attach(lib, "AAAA1111", src, name) == "replaced"
    assert len(Zotero.attachments) == 1 and Zotero.files[att["key"]] == src.read_bytes()
    # zotero.org: the same steps, the file sent with the prefix and suffix the API gives
    _, conn = zt.check(WEB)
    assert zt.Tagger(conn).attach(zt.libraries(conn)[0], "BBBB2222", src, "RUMMAGED_lopez2023_X.csv") == "attached"
    assert Zotero.files[Zotero.attachments[-1]["key"]] == src.read_bytes()


def test_tagging_from_the_window():
    from PySide6.QtWidgets import QApplication
    from parameter_extractor.gui.zotero_tagging import ZoteroTagging
    app = QApplication.instance() or QApplication([])
    lib = zt.libraries(LOCAL)[0]
    Zotero.answer = "always"
    tagging, lines, kept = ZoteroTagging(), [], []
    tagging.finished.connect(lines.append)
    tagging.key_kept.connect(kept.append)
    assert not tagging.tag_run(LOCAL, [("x.pdf", True)], {}), "nothing from Zotero: nothing to do"
    assert tagging.tag_run(LOCAL, [("d.pdf", True)], {"d.pdf": (lib, "DDDD4444")})
    end = time.time() + 10
    while not lines and time.time() < end:
        app.processEvents()
        time.sleep(0.02)
    assert lines == ["Zotero: 1 paper(s) tagged."], lines
    assert kept and not tagging.busy
    Zotero.answer = "deny"
    lines.clear()
    tagging.tag_run(LOCAL, [("d.pdf", False)], {"d.pdf": (lib, "DDDD4444")})
    end = time.time() + 10
    while not lines and time.time() < end:
        app.processEvents()
        time.sleep(0.02)
    assert "not done" in lines[0] and "wasn't allowed" in lines[0] and ".." not in lines[0], lines
    Zotero.answer = "always"


def test_the_main_windows_hook():
    """MainWindow.tag_in_zotero: off unless ticked in Settings; the pack's name only when chosen; a kept local key
    from the keychain."""
    import types
    from PySide6.QtWidgets import QApplication
    from parameter_extractor import packs
    from parameter_extractor.gui import main_window
    from parameter_extractor.gui.settings_dialog import SettingsDialog
    from parameter_extractor.gui.zotero_tagging import ZoteroTagging
    app = QApplication.instance() or QApplication([])
    lib = zt.libraries(LOCAL)[0]
    d = SettingsDialog()
    d.zotero_connection = lambda: LOCAL
    w = types.SimpleNamespace(settings_dialog=d, zotero_origins={"e.pdf": (lib, "AAAA1111", "eder1994")},
                              zotero_tagging=ZoteroTagging())
    lines = []
    w.zotero_tagging.finished.connect(lines.append)
    hook = main_window.MainWindow.tag_in_zotero
    assert not hook(w, [("e.pdf", True)]), "off until ticked"
    d.zotero_tag_box.setChecked(True)
    d.zotero_pack_tag_box.setChecked(True)
    Zotero.answer, Zotero.keys = "always", {"stored": True}
    stored = types.SimpleNamespace(ZOTERO_LOCAL_ACCOUNT="zotero-local-write",
                                   load_key=lambda account: "stored" if account == "zotero-local-write" else "")
    real, main_window.key_store = main_window.key_store, stored
    prompts = Zotero.prompts
    try:
        assert hook(w, [("e.pdf", True)])
        end = time.time() + 10
        while not lines and time.time() < end:
            app.processEvents()
            time.sleep(0.02)
    finally:
        main_window.key_store = real
    assert lines and "tagged" in lines[0], lines
    assert Zotero.prompts == prompts, "the kept key was used: Zotero didn't ask"
    label = packs.current().manifest.label
    assert zt.PACK_TAG.format(label) in [t["tag"] for t in EDER["data"]["tags"]]
    # data files too: a queue's paper gets its own rows without its empty columns
    data = WORK / "queue_paper.csv"
    data.write_text("sample_id,empty,value\ns1,,5\n", encoding="utf-8")
    d.zotero_tag_box.setChecked(False)
    d.zotero_attach_box.setChecked(True)
    lines.clear()
    real, main_window.key_store = main_window.key_store, stored
    try:
        assert hook(w, [("e.pdf", True)], {Path("e.pdf"): (data, True)})
        end = time.time() + 10
        while not lines and time.time() < end:
            app.processEvents()
            time.sleep(0.02)
    finally:
        main_window.key_store = real
    assert "1 data file(s) attached" in lines[0] and "tagged" not in lines[0], lines
    made = [a for a in Zotero.attachments if a["data"]["parentItem"] == "AAAA1111"][0]
    assert made["data"]["filename"] == zt.data_file_name("eder1994", label)
    assert Zotero.files[made["key"]].decode().splitlines() == ["sample_id,value", "s1,5"]


def test_the_window():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from parameter_extractor.gui.paper_list import PaperListPanel
    from parameter_extractor.gui.zotero_dialog import ZoteroDialog
    from parameter_extractor.ingestion.arxiv_source import PaperRef
    app = QApplication.instance() or QApplication([])
    Zotero.local_enabled = False
    d = ZoteroDialog(LOCAL)
    d.wait()
    assert d.status.text() == zt.ENABLE_HELP and not d.add_btn.isEnabled()
    d.reject()
    Zotero.local_enabled = True
    d = ZoteroDialog(LOCAL)
    d.show()
    d.wait()
    assert d.library_combo.count() == 2 and d.table.rowCount() == 4, d.status.text()
    top = d.tree.topLevelItem(0)
    assert top.text(0) == "All papers" and d.tree.topLevelItem(1).child(0).text(0) == "Glycine"
    d.tick_with_pdf()
    assert [i.key for i in d.ticked()] == ["AAAA1111"] and d.add_btn.text() == "Add 1 paper"
    d.tree.setCurrentItem(d.tree.topLevelItem(1))        # another collection: the ticks are kept
    d.wait()
    assert d.table.rowCount() == 1 and d.table.item(0, 0).checkState() == Qt.CheckState.Checked
    d.tree.setCurrentItem(top)
    d.wait()
    for r in range(4):
        d.table.item(r, 0).setCheckState(Qt.CheckState.Checked)
    assert d.add_btn.text() == "Add 4 papers"
    d._add()
    d.wait()
    assert d.result() == 1
    assert d.chosen[0] == LOCAL_PDF and isinstance(d.chosen[0], Path)
    refs = d.chosen[1:]
    assert all(isinstance(r, PaperRef) for r in refs)
    assert [str(r) for r in refs] == ["2308.05343", "10.1007/s11084-007-9067-4"], refs
    assert refs[0].label == "Lopez et al. 2023"
    assert len(d.problems) == 1 and "Nothing to read it by" in d.problems[0]
    assert d.origins[str(LOCAL_PDF)][1:] == ("AAAA1111", "eder1994") and d.origins["2308.05343"][1] == "BBBB2222"
    again = ZoteroDialog(LOCAL)
    again.wait()
    read = {again.table.item(r, 0).text(): again.table.item(r, 4).text() for r in range(again.table.rowCount())}
    assert read["Influence of alkali cations"] == "Extracted", read
    data = {again.table.item(r, 0).text(): again.table.item(r, 5).text() for r in range(again.table.rowCount())}
    assert data["Influence of alkali cations"].endswith("file") or data["Influence of alkali cations"].endswith(
        "files"), data
    again.hide_read_box.setChecked(True)
    found = again.found
    assert again.table.rowCount() == len(found) - sum(zt.TAG_DONE in i.tags for i in found) < len(found)
    again.reject()
    panel = PaperListPanel()
    asked = []
    panel.zotero_requested.connect(lambda: asked.append(1))
    panel.zotero_btn.click()
    assert asked == [1]
    assert panel.add_items(d.chosen) == 3
    app.processEvents()


def test_the_settings_page():
    from PySide6.QtWidgets import QApplication
    from parameter_extractor.gui.settings_dialog import SettingsDialog
    app = QApplication.instance() or QApplication([])
    d = SettingsDialog()
    assert "zotero" in d.page_ids()
    assert d.zotero_connection().mode == "local" and not d.zotero_web_box.isEnabled()
    d.zotero_web_radio.setChecked(True)
    assert d.zotero_web_box.isEnabled()
    d.zotero_key_edit.setText(f" {KEY} ")
    conn = d.zotero_connection()
    assert (conn.mode, conn.api_key) == ("web", KEY)
    d.zotero_connection = lambda: zt.Connection("web", api_key=KEY, base=BASE + "/web")
    d.test_zotero()
    end = time.time() + 10
    while not d.zotero_test_btn.isEnabled() and time.time() < end:
        app.processEvents()
        time.sleep(0.02)
    assert "tester" in d.zotero_status.text() and d.zotero_user_edit.text() == "123", d.zotero_status.text()
    d.lock(True)
    assert not d.zotero_web_box.isEnabled() and not d.zotero_mode_box.isEnabled()
    d.lock(False)
    from parameter_extractor.gui import key_store
    assert key_store.ZOTERO_ACCOUNT not in (key_store.ACCOUNT, key_store.ADS_ACCOUNT, key_store.LOCAL_ACCOUNT)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    SERVER.shutdown()
    print("All Zotero tests passed.")
