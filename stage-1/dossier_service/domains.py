"""Domain normalisation and validation (§4 Domains)."""
from __future__ import annotations

import re

_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def normalise_domain(raw: str) -> str | None:
    """The normalised domain, or None when it is not a valid host name."""
    text = raw.strip().lower()
    if text.endswith("."):
        text = text[:-1]
    if text.startswith("www."):
        text = text[4:]
    if not text or len(text) > 253:
        return None
    labels = text.split(".")
    if len(labels) < 2:
        return None
    for label in labels:
        if not _LABEL.fullmatch(label):
            return None
    return text


def company_name(domain: str) -> str:
    """The company's name: the first label with each `-` read as a space (Appendix A.2)."""
    return domain.split(".", 1)[0].replace("-", " ")
