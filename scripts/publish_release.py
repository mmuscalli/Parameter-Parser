"""Publish a GitHub release with a version's notarized DMGs (what the app's update check finds: updates.py).

    ../.venv/bin/python scripts/publish_release.py 0.7.40 notes.md [--replace]

The tag `v<version>` must already be pushed. The release is made as a draft, the files are uploaded
(dist/RUMMAGED-<version>-macOS-arm64.dmg and -x86_64.dmg; a Windows installer named
RUMMAGED-<version>-windows-x64-setup.exe when present), and only then published as the latest, so the update check
never sees a release without its downloads. Re-running finishes a half-done release.

The GitHub login is git's own (the credential git pushes with, from the macOS keychain); it is never printed or
written anywhere. gh isn't needed. Publishing is public: run it only for a release that is ready.

--replace: a release already published gets these files and notes instead of its own (a rebuild of the same version,
e.g. after the tag was moved to a fix); each old file is deleted just before its new one is uploaded.
"""
from __future__ import annotations

import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO = "mmuscalli/Parameter-Parser"
DIST = Path(__file__).resolve().parent.parent / "dist"
TYPES = {".dmg": "application/x-apple-diskimage", ".exe": "application/vnd.microsoft.portable-executable"}


def _token() -> str:
    out = subprocess.run(["git", "credential", "fill"], input="protocol=https\nhost=github.com\n\n",
                         capture_output=True, text=True, check=True).stdout
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)["password"]


def main(version: str, notes: str, replace: bool = False) -> int:
    tag = f"v{version}"
    files = [DIST / f"RUMMAGED-{version}-macOS-{arch}.dmg" for arch in ("arm64", "x86_64")]
    files += [p for p in [DIST / f"RUMMAGED-{version}-windows-x64-setup.exe"] if p.exists()]
    missing = [p.name for p in files if not p.exists()]
    if missing:
        print("missing:", ", ".join(missing))
        return 1
    headers = {"Authorization": f"Bearer {_token()}", "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "RUMMAGED-release"}

    def call(url, data=None, method="GET", ctype="application/json"):
        req = urllib.request.Request(url, data=data, method=method, headers={**headers, "Content-Type": ctype})
        try:
            with urllib.request.urlopen(req, timeout=1800) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, {"error": e.read().decode()[:500]}

    status, rel = call(f"https://api.github.com/repos/{REPO}/releases/tags/{tag}")
    if status != 200:
        body = json.dumps({"tag_name": tag, "name": f"RUMMAGED {version}", "draft": True, "prerelease": False,
                           "body": Path(notes).read_text(encoding="utf-8")}).encode()
        status, rel = call(f"https://api.github.com/repos/{REPO}/releases", body, "POST")
        if status != 201:
            print("could not make the release:", status, rel)
            return 1
    have = {a["name"]: a for a in rel.get("assets", [])}
    if replace:
        status, rel = call(f"https://api.github.com/repos/{REPO}/releases/{rel['id']}",
                           json.dumps({"body": Path(notes).read_text(encoding="utf-8")}).encode(), "PATCH")
        if status != 200:
            print("could not update the notes:", status, rel)
            return 1
    for path in files:
        if replace and path.name in have:
            status, _ = call(f"https://api.github.com/repos/{REPO}/releases/assets/{have.pop(path.name)['id']}",
                             method="DELETE")
            print("deleted the old" if status == 204 else "FAILED to delete the old", path.name, status)
            if status != 204:
                return 1
        if path.name in have:
            print("already there:", path.name)
            continue
        url = rel["upload_url"].split("{")[0] + f"?name={path.name}"
        status, asset = call(url, path.read_bytes(), "POST", TYPES[path.suffix])
        print("uploaded" if status == 201 else "FAILED", path.name, status)
        if status != 201:
            return 1
    status, rel = call(f"https://api.github.com/repos/{REPO}/releases/{rel['id']}",
                       json.dumps({"draft": False, "make_latest": "true"}).encode(), "PATCH")
    print("published:" if status == 200 else "FAILED to publish:", rel.get("html_url", rel))
    return 0 if status == 200 else 1


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--replace"]
    if len(args) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(args[0], args[1], replace="--replace" in sys.argv[1:]))
