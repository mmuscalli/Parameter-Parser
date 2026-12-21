"""Small helpers for the words of user-facing messages."""
from __future__ import annotations


def counted(n: int, word: str, many: str = "") -> str:
    """'1 row', '2 rows', '0 rows' (`many`: the plural when it isn't the word + s)."""
    return f"{n:,} {word if n == 1 else (many or word + 's')}"
