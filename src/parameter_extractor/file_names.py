"""Short forms of paper names for folders and files.

A run's folder and its dataset files are named after the paper. PDF names from reference managers are long
("Author et al. - 2007 - The whole title of the paper…", up to about 100 characters), and a dataset file inside
a queue's paper folder would then pass Windows' 260-character path limit (and the 218 characters Excel can open).
The paper keeps its full name everywhere it is shown or recorded; only folder and file names use the short form.
"""
from __future__ import annotations

import re

LIMIT = 40           # characters of a paper's name in a folder or file name
_TRIM = " -_.,;:([{'\"–—"


def short_name(name: str, limit: int = LIMIT) -> str:
    """`name` as it may appear in a folder or file name: unchanged when short, else cut at the last word boundary
    within `limit` characters (a single long word: cut at `limit`), without a trailing separator, space or dot
    (Windows drops trailing dots and spaces from names)."""
    name = name.strip()
    if len(name) > limit:
        cut = name[:limit + 1]
        space = max(cut.rfind(" "), cut.rfind("_"))
        name = cut[:space] if space >= limit // 2 else name[:limit]
    name = name.rstrip(_TRIM)
    return name or "paper"


def safe_component(name: str, limit: int = LIMIT) -> str:
    """A short name with characters Windows forbids in file names replaced ('<>:"/\\|?*' and control characters)."""
    return short_name(re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name), limit)
