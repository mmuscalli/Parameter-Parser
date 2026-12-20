"""
Papers from a Zotero library (read only): the libraries, their collections, the papers in them, and each paper's
PDF. Two ways in, chosen in Settings > Zotero:

- "local": the Zotero desktop app on this computer, through its local API (http://localhost:23119/api/, Zotero 7 and
  later; switched on in Zotero's Settings > Advanced: "Allow other applications on this computer to communicate with
  Zotero"). No key. A PDF is the attachment's own file on disk (stored or linked), found with `/file/view/url`.
- "web": the zotero.org Web API v3 with an API key (zotero.org/settings/keys); its user ID comes with the key. Group
  libraries too. A PDF stored in Zotero's storage is downloaded once into the app's data folder (`cache_dir`).

Nothing is written to the library. Keys are passed in (`Connection.api_key`); they never go into files or logs.
"""
from __future__ import annotations

import json
import re
import time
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

def _request(conn: Connection, path: str, params: Optional[dict] = None, raw: bool = False, tries: int = 4):
    """(body, headers): JSON (or bytes when `raw`). Waits as the Web API asks (Backoff / Retry-After)."""
    url = conn.url + path + ("?" + urllib.parse.urlencode(params) if params else "")
    headers = {"Zotero-API-Version": "3", "User-Agent": "RUMMAGED (Zotero reader)"}
    if conn.mode == "web" and conn.api_key:
        headers["Zotero-API-Key"] = conn.api_key
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=TIMEOUT) as r:
                body, got = r.read(), dict(r.headers)
            backoff = got.get("Backoff")
            if backoff and backoff.isdigit():
                time.sleep(min(int(backoff), 10))
            if raw:
                return body, got
            return (json.loads(body) if body.strip() else None), got
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace")[:300]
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
    if conn.mode == "web" and code == 403:
        return "zotero.org refused the API key, or it has no access to this library (zotero.org/settings/keys)."
    if code == 404:
        return "Not found in the Zotero library (removed, or another library)."
    return f"Zotero answered {code}: {text.strip() or 'no details'}"


def _all(conn: Connection, path: str, params: Optional[dict] = None,
         progress: Optional[Callable[[int, int], None]] = None) -> list:
    """Every object of a multi-object request, page by page (Total-Results)."""
    out, start = [], 0
    while True:
        page, headers = _request(conn, path, dict(params or {}, limit=PAGE, start=start))
        page = page or []
        out += page
        total = int(headers.get("Total-Results", len(out)) or 0)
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
    best = obj.get("links", {}).get("attachment") or {}
    if best.get("attachmentType") in PDF_TYPES:
        item.pdf_key = best.get("href", "").rstrip("/").rsplit("/", 1)[-1]
    return item


def items(conn: Connection, lib: Library, collection: str = "", query: str = "",
          progress: Optional[Callable[[int, int], None]] = None) -> List[Item]:
    """The papers (top-level items) of a library or one of its collections, with their PDF attachment. `query`:
    Zotero's quick search (title, creator, year)."""
    path = f"{lib.prefix(conn)}/collections/{collection}/items/top" if collection else f"{lib.prefix(conn)}/items/top"
    params = {"include": "data"}
    if query:
        params["q"] = query
    objs = [o for o in _all(conn, path, params, progress) if o.get("data", {}).get("itemType") not in SKIPPED_TYPES]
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
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / f"{lib.kind}-{lib.id}-{item.pdf_key}.pdf"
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
