"""
Papers from a Zotero library (read only): the libraries, their collections, the papers in them, and each paper's
PDF. Two ways in, chosen in Settings > Zotero:

- "local": the Zotero desktop app on this computer, through its local API (http://localhost:23119/api/, Zotero 7 and
  later; switched on in Zotero's Settings > Advanced: "Allow other applications on this computer to communicate with
  Zotero"). No key. A PDF is the attachment's own file on disk (stored or linked), found with `/file/view/url`.
- "web": the zotero.org Web API v3 with an API key (zotero.org/settings/keys); its user ID comes with the key. Group
  libraries too. A PDF stored in Zotero's storage is downloaded once into the app's data folder (`cache_dir`).

Reading changes nothing. Writing is only `Tagger` (tags added to / removed from papers after a run, and each
paper's data file attached to it, `attach`: the user's choices in Settings): through the web key (it needs write access), or locally with a key Zotero 10+ gives after the
user allows it in a Zotero dialog (`POST /local/authorize`; "Allow" = one write, "Always Allow" = kept). The tags
are merged with the item's own (re-read just before, its version checked), many papers in one request. A data file
is a child attachment named `data_file_name` (RUMMAGED_eder1994_Prebiotic-Chemistry.csv): a new one created, an
existing one of that name given the new file (Zotero's upload steps: authorize, send, register; locally the file goes
to Zotero itself). Each step is a write, so locally attaching needs a key the user allowed always. Keys are passed
in; they never go into files or logs.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from parameter_extractor.errors import PipelineError

LOCAL_URL = "http://localhost:23119/api"
WEB_URL = "https://api.zotero.org"
PAGE = 100                         # the Web API's largest page
TIMEOUT = 30
ENABLE_HELP = ("Zotero's local API is switched off. In Zotero: Settings › Advanced, tick 'Allow other applications "
               "on this computer to communicate with Zotero'.")
NOT_RUNNING = "Zotero isn't running on this computer (or is older than Zotero 7). Open Zotero and try again."
PDF_TYPES = ("application/pdf",)


class ZoteroError(PipelineError):
    pass


class ZoteroAuthError(ZoteroError):
    """401: no write key, or one Zotero no longer accepts (used, or cleared in Zotero's settings)."""


DATA_PREFIX = "RUMMAGED_"          # the data files' names (data_file_name)
DATA_TAG = "RUMMAGED: data"       # on each data file's attachment: how they're found (data_files)
TAG_DONE = "RUMMAGED: extracted"
TAG_FAILED = "RUMMAGED: failed"
PACK_TAG = "RUMMAGED: {}"          # with the data pack's name, when chosen
APP_NAME = "RUMMAGED"
AUTHORIZE_TIMEOUT = 300            # the user answers Zotero's dialog


@dataclass
class Connection:
    mode: str = "local"            # 'local' or 'web'
    api_key: str = ""              # web only
    user_id: str = ""              # web only (found from the key when empty)
    base: str = ""                 # another address (tests)

    @property
    def url(self) -> str:
        return (self.base or (LOCAL_URL if self.mode == "local" else WEB_URL)).rstrip("/")


@dataclass
class Library:
    kind: str                      # 'user' or 'group'
    id: str
    name: str

    def prefix(self, conn: Connection) -> str:
        if self.kind == "group":
            return f"/groups/{self.id}"
        return "/users/0" if conn.mode == "local" else f"/users/{self.id}"


@dataclass
class Collection:
    key: str
    name: str
    parent: str = ""               # the parent collection's key ('' at the top)
    count: int = 0                 # its items (as Zotero counts them)


@dataclass
class Item:
    key: str
    title: str
    item_type: str = ""
    creators: List[str] = field(default_factory=list)
    year: str = ""
    doi: str = ""
    arxiv: str = ""
    journal: str = ""
    url: str = ""
    pdf_key: str = ""              # its PDF attachment ('' none)
    tags: List[str] = field(default_factory=list)
    data_files: List[str] = field(default_factory=list)     # its RUMMAGED data files in Zotero (data_files)

    @property
    def authors(self) -> str:
        if not self.creators:
            return ""
        return self.creators[0] + (" et al." if len(self.creators) > 2 else
                                   f" and {self.creators[1]}" if len(self.creators) == 2 else "")

    @property
    def identifier(self) -> str:
        """What the app can read the paper by when there's no PDF: its arXiv ID, else its DOI."""
        return self.arxiv or self.doi


# ---- requests ------------------------------------------------------------------------------------------------------

def _request(conn: Connection, path: str, params: Optional[dict] = None, raw: bool = False, tries: int = 4,
             method: str = "GET", body=None, headers: Optional[dict] = None, timeout: float = TIMEOUT,
             form: Optional[dict] = None):
    """(body, headers): JSON (or bytes when `raw`). Waits as the Web API asks (Backoff / Retry-After). `body`: sent
    as JSON (writes)."""
    url = conn.url + path + ("?" + urllib.parse.urlencode(params) if params else "")
    sent = {"Zotero-API-Version": "3", "User-Agent": "RUMMAGED (Zotero reader)", "Accept-Encoding": "gzip"}
    if conn.mode == "web" and conn.api_key:
        sent["Zotero-API-Key"] = conn.api_key
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        sent["Content-Type"] = "application/json"
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        sent["Content-Type"] = "application/x-www-form-urlencoded"
    sent.update(headers or {})
    for attempt in range(tries):
        try:
            request = urllib.request.Request(url, data=data, headers=sent, method=method)
            with urllib.request.urlopen(request, timeout=timeout) as r:
                body, got = r.read(), dict(r.headers)
            if _header(got, "Content-Encoding").lower() == "gzip":
                body = gzip.decompress(body)
            backoff = got.get("Backoff")
            if backoff and backoff.isdigit():
                time.sleep(min(int(backoff), 10))
            if raw:
                return body, got
            return (json.loads(body) if body.strip() else None), got
        except urllib.error.HTTPError as e:
            if e.code == 304:                 # If-Modified-Since-Version: nothing changed
                return None, dict(e.headers)
            text = e.read().decode("utf-8", "replace")[:300]
            if e.code == 401:
                raise ZoteroAuthError(text or "401") from None
            if e.code in (429, 503) and attempt + 1 < tries:
                wait = e.headers.get("Retry-After", "")
                time.sleep(min(int(wait), 20) if wait.isdigit() else 2 ** attempt)
                continue
            raise ZoteroError(_explain(conn, e.code, text)) from None
        except (urllib.error.URLError, OSError) as e:
            if conn.mode == "local":
                raise ZoteroError(NOT_RUNNING) from None
            raise ZoteroError(f"zotero.org couldn't be reached ({getattr(e, 'reason', e)}).") from None
    raise ZoteroError("Zotero asked to wait several times; try again in a minute.")


def _explain(conn: Connection, code: int, text: str) -> str:
    if conn.mode == "local" and code == 403 and "not enabled" in text.lower():
        return ENABLE_HELP
    if conn.mode == "local" and code == 403 and "denied" in text.lower():
        return "Writing to Zotero wasn't allowed (Deny in Zotero's dialog): nothing was changed."
    if conn.mode == "web" and code == 403:
        return "zotero.org refused the API key, or it has no access to this library (zotero.org/settings/keys)."
    if code == 404:
        return "Not found in the Zotero library (removed, or another library)."
    return f"Zotero answered {code}: {text.strip() or 'no details'}"


def _all(conn: Connection, path: str, params: Optional[dict] = None,
         progress: Optional[Callable[[int, int], None]] = None, parallel: int = 1,
         first_headers: Optional[dict] = None) -> list:
    """Every object of a multi-object request, page by page (Total-Results). `parallel` > 1: the pages after the
    first asked that many at a time (in order in the result). `first_headers`: filled with the first page's."""
    page, headers = _request(conn, path, dict(params or {}, limit=PAGE, start=0))
    if first_headers is not None:
        first_headers.update(headers)
    out = list(page or [])
    total = int(_header(headers, "Total-Results") or len(out) or 0)
    if progress:
        progress(len(out), total)
    if not page or len(out) >= total:
        return out
    if parallel > 1:
        from concurrent.futures import ThreadPoolExecutor
        step = len(page)
        with ThreadPoolExecutor(parallel) as pool:
            pages = pool.map(lambda start: _request(conn, path, dict(params or {}, limit=PAGE, start=start))[0],
                             range(step, total, step))
            for more in pages:
                out += more or []
                if progress:
                    progress(min(len(out), total), total)
        return out
    start = len(out)
    while True:
        page, headers = _request(conn, path, dict(params or {}, limit=PAGE, start=start))
        page = page or []
        out += page
        total = int(_header(headers, "Total-Results") or len(out) or 0)
        if progress:
            progress(len(out), total)
        if not page or len(out) >= total:
            return out
        start += len(page)


# ---- what's there --------------------------------------------------------------------------------------------------

def check(conn: Connection) -> Tuple[str, Connection]:
    """A short line on the connection, and the connection with its user ID filled in (web)."""
    if conn.mode == "local":
        _, headers = _request(conn, "/users/0/items", {"limit": 1})
        version = headers.get("X-Zotero-Version", "")
        return f"Connected to Zotero{' ' + version if version else ''} on this computer.", conn
    if not conn.api_key:
        raise ZoteroError("Enter a Zotero API key (zotero.org/settings/keys).")
    key, _ = _request(conn, "/keys/current")
    user_id = str(key.get("userID", "")) or conn.user_id
    who = key.get("username") or key.get("displayName") or f"user {user_id}"
    access = key.get("access", {})
    groups = access.get("groups", {})
    if not access.get("user", {}).get("library") and not groups:
        raise ZoteroError("This API key can't read any library: allow library access when creating it.")
    conn = Connection(mode="web", api_key=conn.api_key, user_id=user_id, base=conn.base)
    return f"Connected to zotero.org as {who}.", conn


def libraries(conn: Connection) -> List[Library]:
    """My Library, then the groups the user (or key) can read."""
    user = conn.user_id if conn.mode == "web" else "0"
    out = [Library("user", user or "0", "My Library")]
    try:
        groups = _all(conn, f"/users/{user or 0}/groups")
    except ZoteroError:
        groups = []
    for g in groups:
        out.append(Library("group", str(g.get("id") or g.get("data", {}).get("id")),
                           g.get("data", {}).get("name", f"Group {g.get('id')}")))
    return out


def collections(conn: Connection, lib: Library) -> List[Collection]:
    out = []
    for c in _all(conn, f"{lib.prefix(conn)}/collections"):
        d = c.get("data", {})
        out.append(Collection(key=c.get("key", d.get("key", "")), name=d.get("name", ""),
                              parent=d.get("parentCollection") or "", count=c.get("meta", {}).get("numItems", 0)))
    return sorted(out, key=lambda c: c.name.lower())


_ARXIV = re.compile(r"(?:arxiv\.org/(?:abs|pdf)/|arXiv:\s*)(\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})", re.I)
_DOI = re.compile(r"\b(10\.\d{4,9}/\S+)", re.I)
SKIPPED_TYPES = ("attachment", "note", "annotation")


def _surname(creator: dict) -> str:
    """A creator's family name; a one-field name ("Ana Lopez", "Lopez, Ana") by its last word or before its comma."""
    if creator.get("lastName"):
        return creator["lastName"]
    name = (creator.get("name") or "").strip()
    if "," in name:
        return name.split(",")[0].strip()
    return name.split()[-1] if name else ""


def _item(obj: dict) -> Item:
    d = obj.get("data", {})
    creators = [_surname(c) for c in d.get("creators", [])
                if c.get("creatorType", "author") in ("author", "editor", "contributor")]
    year = re.search(r"\b(1[5-9]\d\d|20\d\d)\b", d.get("date", "") or "")
    extra = d.get("extra", "") or ""
    arxiv = _ARXIV.search(" ".join([d.get("url", "") or "", extra, d.get("archiveID", "") or ""]))
    doi = (d.get("DOI") or "").strip()
    if not doi:
        m = _DOI.search(extra)
        doi = m.group(1).rstrip(".") if m else ""
    item = Item(key=obj.get("key", d.get("key", "")), title=d.get("title", "") or "(no title)",
                item_type=d.get("itemType", ""), creators=[c for c in creators if c], year=year.group(1) if year else "",
                doi=doi, arxiv=arxiv.group(1) if arxiv else "", url=d.get("url", "") or "",
                journal=d.get("publicationTitle", "") or d.get("proceedingsTitle", "") or "")
    item.tags = [t.get("tag", "") for t in d.get("tags", []) if t.get("tag")]
    best = obj.get("links", {}).get("attachment") or {}
    if best.get("attachmentType") in PDF_TYPES:
        item.pdf_key = best.get("href", "").rstrip("/").rsplit("/", 1)[-1]
    return item


def items(conn: Connection, lib: Library, collection: str = "", query: str = "",
          progress: Optional[Callable[[int, int], None]] = None, kept: Optional[Path] = None) -> List[Item]:
    """The papers (top-level items) of a library or one of its collections, with their PDF attachment. `query`:
    Zotero's quick search (title, creator, year). On zotero.org the library is read from the copy kept by
    `library_items` (only what changed is asked for; `kept`: that copy's file, default `library_file`), and the
    collection and the search are applied to it here."""
    if conn.mode == "web":
        objs = library_items(conn, lib, progress, kept)
        if collection:
            objs = [o for o in objs if collection in (o.get("data", {}).get("collections") or [])]
        if query:
            objs = [o for o in objs if _matches(o, query)]
    else:
        path = f"{lib.prefix(conn)}/collections/{collection}/items/top" if collection else f"{lib.prefix(conn)}/items/top"
        params = {"include": "data"}
        if query:
            params["q"] = query
        objs = _all(conn, path, params, progress)
    objs = [o for o in objs if o.get("data", {}).get("itemType") not in SKIPPED_TYPES]
    found = [_item(o) for o in objs]
    # each item's best attachment comes with it (links.attachment); only when none does, though some items have
    # attachments, are the library's attachments read to find the PDFs
    if not any(i.pdf_key for i in found) and any(o.get("meta", {}).get("numChildren") for o in objs):
        attachments = {}
        for o in _all(conn, f"{lib.prefix(conn)}/items", {"itemType": "attachment", "include": "data"}):
            d = o.get("data", {})
            if d.get("contentType") in PDF_TYPES and d.get("parentItem"):
                attachments.setdefault(d["parentItem"], o.get("key", ""))
        for item in found:
            item.pdf_key = attachments.get(item.key, "")
    return found


def _matches(obj: dict, query: str) -> bool:
    """Zotero's quick search ("Title, Creator, Year"): every word of `query` in the title, a creator's name or the
    date (case ignored)."""
    d = obj.get("data", {})
    names = " ".join(" ".join(str(c.get(k, "")) for k in ("lastName", "firstName", "name"))
                     for c in d.get("creators") or [])
    text = " ".join([d.get("title", "") or "", names, d.get("date", "") or ""]).lower()
    return all(word in text for word in query.lower().split())


# ---- a library kept between openings (zotero.org) --------------------------------------------------------------------
# A large library on zotero.org is ~8 KB a paper (abstracts and all), so reading it whole each time the window opens,
# a collection is chosen or a search typed took minutes. Its papers are kept (only the fields read here) with the
# library's version; later only what changed since is asked for (the Web API's syncing: If-Modified-Since-Version,
# ?since=&format=versions, /deleted), and collections and searches are applied to the copy.

SYNC_PARALLEL = 4                  # pages asked at once when a library is read whole
KEY_CHUNK = 50                     # the Web API's limit of itemKey= per request
REREAD_ABOVE = 1000                # more changed items than this: the library read whole again
_KEPT_FIELDS = ("key", "version", "itemType", "title", "creators", "date", "DOI", "url", "extra", "archiveID",
                "publicationTitle", "proceedingsTitle", "tags", "collections")


def library_file(conn: Connection, lib: Library) -> Path:
    from parameter_extractor.registry import default_registry_path
    return default_registry_path().parent / "zotero_libraries" / f"{conn.mode}-{lib.kind}-{lib.id}.json"


def _kept(obj: dict) -> dict:
    d = obj.get("data", {})
    out = {"key": obj.get("key", d.get("key", "")), "data": {k: d[k] for k in _KEPT_FIELDS if k in d},
           "meta": {"numChildren": obj.get("meta", {}).get("numChildren", 0)}, "links": {}}
    if obj.get("links", {}).get("attachment"):
        out["links"]["attachment"] = {k: obj["links"]["attachment"].get(k) for k in ("href", "attachmentType")}
    return out


def _version(headers: dict) -> int:
    v = _header(headers, "Last-Modified-Version")
    return int(v) if v.isdigit() else 0


def library_items(conn: Connection, lib: Library, progress: Optional[Callable[[int, int], None]] = None,
                  path: Optional[Path] = None) -> List[dict]:
    """The library's top-level items (only the fields `_item` and the searches read), newest changes first: read
    whole the first time, then brought up to date from what changed since. Kept in `path` (`library_file`)."""
    path = path or library_file(conn, lib)
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(kept.get("version"), int) and isinstance(kept.get("items"), dict)
    except (OSError, ValueError, AssertionError, AttributeError):
        kept = None
    if kept is not None:
        kept = _brought_up_to_date(conn, lib.prefix(conn), kept, progress)
    if kept is None:
        headers: dict = {}
        objs = _all(conn, f"{lib.prefix(conn)}/items/top", {"include": "data"}, progress, SYNC_PARALLEL, headers)
        kept = {"version": _version(headers), "items": {o["key"]: _kept(o) for o in objs if o.get("key")}}
    if kept["version"]:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".part")
            tmp.write_text(json.dumps(kept), encoding="utf-8")
            tmp.replace(path)
        except OSError:
            pass                                       # read again next time
    return list(kept["items"].values())


def _by_keys(conn: Connection, prefix: str, keys: List[str]) -> List[dict]:
    out = []
    for i in range(0, len(keys), KEY_CHUNK):
        out += _all(conn, f"{prefix}/items", {"itemKey": ",".join(keys[i:i + KEY_CHUNK]), "include": "data",
                                              "includeTrashed": 1})
    return out


def _brought_up_to_date(conn: Connection, prefix: str, kept: dict,
                        progress: Optional[Callable[[int, int], None]]) -> Optional[dict]:
    """`kept` with what changed since its version (None: read the library whole instead)."""
    since = kept["version"]
    changed, headers = _request(conn, f"{prefix}/items", {"since": since, "format": "versions", "includeTrashed": 1},
                                headers={"If-Modified-Since-Version": str(since)})
    if changed is None:                                # 304: nothing changed
        return kept
    if not isinstance(changed, dict) or len(changed) > REREAD_ABOVE or not _version(headers):
        return None
    items = dict(kept["items"])
    deleted, _ = _request(conn, f"{prefix}/deleted", {"since": since})
    gone = set((deleted or {}).get("items") or [])
    for key in gone:
        items.pop(key, None)
    # a paper whose PDF was removed: read again (its best attachment changes)
    again = {k for k, o in items.items()
             if (o.get("links", {}).get("attachment", {}).get("href") or "").rstrip("/").rsplit("/", 1)[-1] in gone}
    fresh: Dict[str, dict] = {}
    for o in _by_keys(conn, prefix, sorted(changed)):
        d = o.get("data", {})
        if d.get("parentItem"):                        # an attachment or note: its paper's best attachment
            again.add(d["parentItem"])
        elif d.get("deleted"):                         # in the trash
            items.pop(o.get("key"), None)
        else:
            fresh[o["key"]] = _kept(o)
    again -= set(fresh)
    for o in _by_keys(conn, prefix, sorted(again)):
        if not o.get("data", {}).get("parentItem") and not o.get("data", {}).get("deleted"):
            fresh[o["key"]] = _kept(o)
    if progress:
        progress(len(items), len(items))
    for key in fresh:
        items.pop(key, None)
    return {"version": _version(headers), "items": {**fresh, **items}}


def pdf(conn: Connection, lib: Library, item: Item, cache_dir: Path) -> Path:
    """The paper's PDF on this computer: Zotero's own file (local), or downloaded once into `cache_dir` (web)."""
    if not item.pdf_key:
        raise ZoteroError(f"'{item.title[:60]}' has no PDF in Zotero.")
    prefix = lib.prefix(conn)
    if conn.mode == "local":
        body, _ = _request(conn, f"{prefix}/items/{item.pdf_key}/file/view/url", raw=True)
        url = body.decode("utf-8", "replace").strip()
        path = Path(urllib.request.url2pathname(urllib.parse.urlparse(url).path)) if url.startswith("file:") \
            else Path(url)
        if not path.is_file():
            raise ZoteroError(f"The PDF of '{item.title[:60]}' isn't on this computer (Zotero has its record only: "
                              f"open it in Zotero to download it).")
        return path
    # named like the app's papers (eder1994.pdf: the run folder and files take the name), one folder per attachment
    folder = cache_dir / f"{lib.kind}-{lib.id}-{item.pdf_key}"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{paper_stem(item)}.pdf"
    if target.is_file():
        return target
    try:
        body, _ = _request(conn, f"{prefix}/items/{item.pdf_key}/file", raw=True)
    except ZoteroError:
        body = b""
    if not body.startswith(b"%PDF"):
        raise ZoteroError(f"The PDF of '{item.title[:60]}' isn't in Zotero's online storage (a linked file, or "
                          f"not synced): use 'Zotero on this computer' on the computer that has it.")
    tmp = target.with_suffix(".part")
    tmp.write_bytes(body)
    tmp.replace(target)
    return target


def cache_dir() -> Path:
    """Where PDFs downloaded from zotero.org are kept (the app's data folder)."""
    from parameter_extractor.registry import default_registry_path
    return default_registry_path().parent / "zotero_files"


def tree(cols: List[Collection]) -> Dict[str, List[Collection]]:
    """Collections by parent key ('' = the top), for showing them nested."""
    out: Dict[str, List[Collection]] = {}
    keys = {c.key for c in cols}
    for c in cols:
        out.setdefault(c.parent if c.parent in keys else "", []).append(c)
    return out


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def paper_stem(item: Item) -> str:
    """'eder1994': the first author's family name in lower case and the year (the item key when there's neither)."""
    name = re.sub(r"[^a-z0-9]", "", _plain(item.creators[0]).lower()) if item.creators else ""
    return (name + item.year) or item.key.lower()


def data_file_name(stem: str, pack_label: str, ext: str = "csv") -> str:
    """RUMMAGED_eder1994_Prebiotic-Chemistry.csv"""
    words = [w[:1].upper() + w[1:] for w in re.split(r"[^A-Za-z0-9]+", _plain(pack_label)) if w]
    return f"{DATA_PREFIX}{stem}_{'-'.join(words) or 'Data'}.{ext}"


def data_files(conn: Connection, lib: Library) -> Dict[str, List[str]]:
    """{item key: the names of its RUMMAGED data files}: the library's attachments tagged DATA_TAG (a tag filter is
    exact on both APIs; the local quick search doesn't look at attachment titles)."""
    out: Dict[str, List[str]] = {}
    for o in _all(conn, f"{lib.prefix(conn)}/items", {"itemType": "attachment", "tag": DATA_TAG, "include": "data"}):
        d = o.get("data", {})
        name = d.get("filename") or d.get("title") or ""
        if d.get("parentItem") and name.startswith(DATA_PREFIX):
            out.setdefault(d["parentItem"], []).append(name)
    return {k: sorted(v) for k, v in out.items()}


# ---- writing tags ----------------------------------------------------------------------------------------------------

def _header(headers: dict, name: str) -> str:
    return next((v for k, v in headers.items() if k.lower() == name.lower()), "")


def merged_tags(tags: List[dict], add: List[str], remove: List[str]) -> Optional[List[dict]]:
    """The item's tags with `add` added and `remove` taken away (its other tags as they are, with their type);
    None when nothing would change."""
    out = [t for t in tags if t.get("tag") not in remove]
    have = {t.get("tag") for t in out}
    out += [{"tag": t} for t in add if t not in have]
    return None if out == tags else out


class Tagger:
    """Tags written to papers. Local: a write key asked of Zotero (its dialog; `on_key` gets a key the user allowed
    always, to keep). Web: the connection's API key. `tag` changes many papers of one library in few requests."""

    def __init__(self, conn: Connection, local_key: str = "", on_key: Optional[Callable[[str], None]] = None,
                 app_name: str = APP_NAME):
        self.conn, self.local_key, self.on_key, self.app_name = conn, local_key, on_key, app_name
        self._server_id = ""
        self._kept = bool(local_key)           # the key is one Zotero keeps ("Always Allow")

    def _server(self) -> str:
        if not self._server_id:
            _, headers = _request(self.conn, "/users/0/items", {"limit": 1})
            self._server_id = _header(headers, "Zotero-Server-ID")
        return self._server_id

    def authorize(self) -> str:
        """Asks Zotero for a write key: Zotero shows its dialog (Allow / Always Allow / Deny) and answers when the
        user has chosen."""
        answer, _ = _request(self.conn, "/local/authorize", method="POST", body={"appName": self.app_name},
                             headers={"Zotero-Server-ID": self._server()}, timeout=AUTHORIZE_TIMEOUT, tries=2)
        key = (answer or {}).get("key", "")
        if not key:
            raise ZoteroError("Zotero didn't give a write key: nothing was changed.")
        self.local_key, self._kept = key, bool(answer.get("remember"))
        if self._kept and self.on_key:
            self.on_key(key)
        return key

    def _write_headers(self) -> dict:
        if self.conn.mode == "web":
            return {}
        if not self.local_key:
            self.authorize()
        return {"Zotero-Server-ID": self._server(), "Zotero-API-Key": self.local_key}

    def _post(self, prefix: str, objs: List[dict]) -> dict:
        # (a one-time key is used up by its first write: _write forgets it)
        return self._write(lambda h: _request(self.conn, f"{prefix}/items", method="POST", body=objs, headers=h,
                                              tries=2)[0]) or {}

    def _write(self, fn):
        """One write request through `fn(headers)`, the local key renewed once when Zotero no longer takes it."""
        for attempt in range(2):
            try:
                answer = fn(self._write_headers())
                if not self._kept:
                    self.local_key = ""
                return answer
            except ZoteroAuthError:
                if self.conn.mode == "web":
                    raise ZoteroError("zotero.org refused to write: give the API key write access "
                                      "(zotero.org/settings/keys).") from None
                self.local_key, self._kept = "", False
                if attempt:
                    raise ZoteroError("Zotero didn't accept the write key twice: nothing was changed.") from None

    @property
    def can_attach(self) -> bool:
        """Attaching makes several writes: on this computer only with a key the user allowed always."""
        if self.conn.mode == "web":
            return True
        if not self.local_key:
            self.authorize()
        return self._kept

    def attach(self, lib: Library, parent: str, path: Path, name: str) -> str:
        """The file as the paper's child attachment `name`: 'attached' (new), 'replaced' (the file of an existing
        attachment of that name), 'unchanged' (the same file is there)."""
        if not self.can_attach:
            raise ZoteroError("attaching data files needs 'Always Allow' in Zotero's dialog (each file takes "
                              "several writes): nothing was attached.")
        prefix = lib.prefix(self.conn)
        content = Path(path).read_bytes()
        md5 = hashlib.md5(content).hexdigest()
        children, _ = _request(self.conn, f"{prefix}/items/{parent}/children", {"include": "data"})
        old = next((c for c in children or [] if c.get("data", {}).get("itemType") == "attachment"
                    and (c["data"].get("filename") == name or c["data"].get("title") == name)), None)
        if old is not None and DATA_TAG not in [t.get("tag") for t in old["data"].get("tags", [])]:
            self.tag(lib, {old["key"]: ([DATA_TAG], [])})      # found again by the Zotero window (data_files)
        if old is not None and old["data"].get("md5") == md5:
            return "unchanged"
        if old is None:
            obj = {"itemType": "attachment", "parentItem": parent, "linkMode": "imported_file", "title": name,
                   "accessDate": "", "url": "", "note": "", "tags": [{"tag": DATA_TAG}], "relations": {},
                   "contentType": "text/csv" if name.endswith(".csv") else "application/json", "charset": "utf-8",
                   "filename": name, "md5": None, "mtime": None}
            answer = self._write(lambda h: _request(self.conn, f"{prefix}/items", method="POST", body=[obj],
                                                    headers=h, tries=2)[0]) or {}
            made = (answer.get("successful") or {}).get("0") or {}
            key = made.get("key") or (answer.get("success") or {}).get("0", "")
            if not key:
                failed = (answer.get("failed") or {}).get("0") or {}
                raise ZoteroError(f"Zotero didn't make the attachment: {failed.get('message', 'no reason given')}")
            match = {"If-None-Match": "*"}
        else:
            key, match = old["key"], {"If-Match": old["data"].get("md5") or "*"}
        form = {"md5": md5, "filename": name, "filesize": len(content), "mtime": int(time.time() * 1000)}
        auth = self._write(lambda h: _request(self.conn, f"{prefix}/items/{key}/file", method="POST", form=form,
                                              headers={**h, **match}, tries=2)[0]) or {}
        if not auth.get("exists"):
            upload = auth.get("prefix", "").encode() + content + auth.get("suffix", "").encode()
            request = urllib.request.Request(auth["url"], data=upload, method="POST",
                                             headers={"Content-Type": auth.get("contentType")
                                                      or "application/octet-stream"})
            try:
                with urllib.request.urlopen(request, timeout=TIMEOUT):
                    pass
            except urllib.error.HTTPError as e:
                raise ZoteroError(f"Sending the file to Zotero failed ({e.code}).") from None
            except (urllib.error.URLError, OSError) as e:
                raise ZoteroError(f"Sending the file to Zotero failed ({getattr(e, 'reason', e)}).") from None
            self._write(lambda h: _request(self.conn, f"{prefix}/items/{key}/file", method="POST",
                                           form={"upload": auth["uploadKey"]}, headers={**h, **match}, tries=2))
        return "attached" if old is None else "replaced"

    def tag(self, lib: Library, changes: Dict[str, Tuple[List[str], List[str]]]) -> Dict[str, str]:
        """{item key: (tags to add, tags to remove)} -> {item key: 'changed' | 'unchanged' | why it failed}."""
        prefix, out = lib.prefix(self.conn), {}
        todo = dict(changes)
        for _round in range(3):                  # the item changed between reading and writing: read again
            if not todo:
                break
            retry = {}
            keys = list(todo)
            for start in range(0, len(keys), 50):    # 50 objects per write
                chunk = keys[start:start + 50]
                current = _all(self.conn, f"{prefix}/items", {"itemKey": ",".join(chunk), "include": "data"})
                found = {o.get("key"): o for o in current}
                objs = []
                for key in chunk:
                    obj = found.get(key)
                    if obj is None:
                        out[key] = "not found in Zotero"
                        continue
                    add, remove = todo[key]
                    tags = merged_tags(obj.get("data", {}).get("tags", []), add, remove)
                    if tags is None:
                        out[key] = "unchanged"
                        continue
                    objs.append({"key": key, "version": obj.get("version", obj.get("data", {}).get("version", 0)),
                                 "tags": tags})
                if not objs:
                    continue
                answer = self._post(prefix, objs)
                for i, obj in enumerate(objs):
                    failed = (answer.get("failed") or {}).get(str(i))
                    if failed is None:
                        out[obj["key"]] = "changed"
                    elif failed.get("code") == 412:
                        retry[obj["key"]] = todo[obj["key"]]
                    else:
                        out[obj["key"]] = failed.get("message") or f"Zotero answered {failed.get('code')}"
            todo = retry
        for key in todo:
            out[key] = "changed in Zotero while it was being tagged: try again"
        return out
