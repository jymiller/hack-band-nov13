"""The service clock (§3.4).

Before the first reset it follows system time. Reset and POST /_test/clock set it, and it
then stands still: every read between two clock calls returns the same instant, written
with the offset it was given in.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

_RFC3339 = re.compile(
    r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(\.\d+)?([Zz]|[+-]\d{2}:\d{2})", re.ASCII
)


def parse_rfc3339(text: str) -> datetime | None:
    """An aware datetime for an RFC 3339 timestamp with an explicit offset, else None."""
    if not isinstance(text, str) or not _RFC3339.fullmatch(text):
        return None
    norm = text[:10] + "T" + text[11:]
    if norm[-1] in "Zz":
        norm = norm[:-1] + "+00:00"
    try:
        value = datetime.fromisoformat(norm)
    except ValueError:
        return None
    if value.tzinfo is None:
        return None
    return value


def format_rfc3339(value: datetime) -> str:
    return value.isoformat()


class Clock:
    def __init__(self) -> None:
        self._fixed: datetime | None = None

    def now(self) -> datetime:
        if self._fixed is None:
            return datetime.now(timezone.utc)
        return self._fixed

    def set(self, value: datetime) -> None:
        self._fixed = value

    def is_fixed(self) -> bool:
        return self._fixed is not None
