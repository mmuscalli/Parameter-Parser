"""Is there a newer version?

One request to GitHub's public API for the repository's latest RELEASE (not its tags: a release is what has the
downloads; drafts and pre-releases are skipped by GitHub):

    GET https://api.github.com/repos/<REPO>/releases/latest

No login, no key and nothing about the user is sent (a plain User-Agent with the app's name and version; GitHub sees
the computer's IP address, as for any web page). Unauthenticated calls are limited to 60 an hour per address; the
window checks at most once a day on its own. The download for this computer is chosen from the release's files by
name (the DMG is `RUMMAGED-<version>-macOS-<arch>.dmg`: arm64 / x86_64; Windows files say 'windows'); the app opens
it in the browser -- nothing is installed by the app.
"""
from __future__ import annotations

import json
import platform
import re
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

REPO = "mmuscalli/Parameter-Parser"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
TIMEOUT_SEC = 8
DAY_SEC = 24 * 3600

# this computer -> words a release file's name holds, and the file endings that install
PLATFORMS = {
    "mac-apple-silicon": (("arm64", "apple-silicon", "aarch64"), (".dmg",)),
    "mac-intel": (("x86_64", "intel", "x64"), (".dmg",)),
    "windows": (("windows", "win64", "win"), (".exe", ".msi", ".zip")),
}
PLATFORM_WORDS = {"mac-apple-silicon": "Mac with Apple silicon", "mac-intel": "Mac with an Intel processor",
                  "windows": "Windows"}


@dataclass
class Asset:
    name: str
    url: str
    size: int = 0
    digest: str = ""                     # 'sha256:<hex>' when GitHub gives it


@dataclass
class Release:
    version: str                         # '0.7.40' (the tag without its 'v')
    page: str                            # the release's page (its notes)
    notes: str = ""
    published: str = ""
    assets: List[Asset] = field(default_factory=list)


@dataclass
class Check:
    status: str                          # 'newer' | 'current' | 'none' (no release yet) | 'failed'
    current: str
    release: Optional[Release] = None
    asset: Optional[Asset] = None        # the download for this computer, when the release has one
    message: str = ""

    @property
    def download_url(self) -> str:
        return self.asset.url if self.asset else (self.release.page if self.release else RELEASES_PAGE)


def version_key(text: str) -> Tuple[int, ...]:
    """'v0.7.36' -> (0, 7, 36); anything after the numbers ('-beta') is ignored; no numbers -> ()."""
    m = re.match(r"\s*v?(\d+(?:\.\d+)*)", text or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def is_newer(latest: str, current: str) -> bool:
    a, b = version_key(latest), version_key(current)
    if not a or not b:
        return False
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) > b + (0,) * (width - len(b))


def this_platform() -> str:
    """'mac-apple-silicon', 'mac-intel', 'windows' or '' (another system). On a Mac the processor is asked directly:
    an Intel build running under Rosetta on Apple silicon still says Apple silicon."""
    if sys.platform == "darwin":
        try:
            out = subprocess.run(["sysctl", "-n", "hw.optional.arm64"], capture_output=True, text=True, timeout=3)
            if out.stdout.strip() == "1":
                return "mac-apple-silicon"
            if out.returncode == 0:
                return "mac-intel"
        except (OSError, subprocess.SubprocessError):
            pass
        return "mac-apple-silicon" if platform.machine() == "arm64" else "mac-intel"
    if sys.platform.startswith("win"):
        return "windows"
    return ""


def asset_for(release: Release, where: str) -> Optional[Asset]:
    """The release's file for `where` (a PLATFORMS key), chosen by its name; None when it has none."""
    if where not in PLATFORMS:
        return None
    words, endings = PLATFORMS[where]
    for asset in release.assets:
        name = asset.name.lower()
        if not name.endswith(endings):
            continue
        # another platform's words count only for its own kind of file ('x64' is in a Windows installer's name too)
        others = [w for p, (ws, es) in PLATFORMS.items() if p != where and name.endswith(es) for w in ws]
        parts = set(re.split(r"[-_. ]+", name))
        mine = any(w in parts or (len(w) > 3 and w in name) for w in words)
        if mine and not any(w in parts for w in others if w not in words):
            return asset
    return None


def parse(data: dict) -> Release:
    assets = [Asset(str(a.get("name") or ""), str(a.get("browser_download_url") or ""), int(a.get("size") or 0),
                    str(a.get("digest") or ""))
              for a in data.get("assets") or [] if isinstance(a, dict) and a.get("browser_download_url")]
    return Release(version=str(data.get("tag_name") or "").lstrip("vV"), page=str(data.get("html_url") or
                                                                                    RELEASES_PAGE),
                   notes=str(data.get("body") or "").strip(), published=str(data.get("published_at") or "")[:10],
                   assets=assets)


def fetch(timeout: float = TIMEOUT_SEC, url: str = API) -> Optional[Release]:
    """The latest release, or None when the repository has none yet. Raises OSError / ValueError when it can't ask."""
    from parameter_extractor import __version__
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                                   "X-GitHub-Api-Version": "2022-11-28",
                                                   "User-Agent": f"RUMMAGED/{__version__}"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as r:
            data = json.loads(r.read(1_000_000).decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:                                   # no release published yet
            return None
        if e.code in (403, 429):
            raise OSError("GitHub asks to wait before checking again (too many checks from this address)")
        raise OSError(f"GitHub answered {e.code}")
    if not isinstance(data, dict):
        raise ValueError("an answer that isn't a release")
    return parse(data)


def check(current: str = "", where: Optional[str] = None, fetcher=fetch) -> Check:
    """Is a newer release out than `current` (default: this app's version)? Never raises."""
    from parameter_extractor import __version__
    current = current or __version__
    try:
        release = fetcher()
    except (OSError, ValueError) as e:
        return Check("failed", current, message=f"Couldn't check for a new version ({e}).")
    if release is None or not version_key(release.version):
        return Check("none", current, message="No version has been published for download yet.")
    asset = asset_for(release, this_platform() if where is None else where)
    if is_newer(release.version, current):
        return Check("newer", current, release, asset,
                     f"Version {release.version} is available (this is {current}).")
    return Check("current", current, release, asset, f"This is the newest version ({current}).")
