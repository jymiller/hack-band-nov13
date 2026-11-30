"""The one parser for request bodies.

A body is accepted only when it is UTF-8 JSON whose top level is an object. Anything else
is 400 malformed_request, raised before a handler looks at a field and so before any state
changes. That includes:

- bytes that are not UTF-8, or text that is not JSON;
- the non-JSON constants NaN, Infinity and -Infinity, and numbers too large for a float
  (`1e400`), which Python's json module would otherwise turn into non-finite floats;
- any string, key or value, anywhere in the body (unknown fields too), that holds a lone
  UTF-16 surrogate such as "\\ud800": it is not Unicode text, cannot be stored, hashed or
  echoed back, so the body is treated as unparseable.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any

from .errors import malformed

_SURROGATE = re.compile("[\ud800-\udfff]")


def _reject_constant(name: str) -> Any:
    raise ValueError(f"{name} is not JSON")


def _parse_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("number out of range")
    return value


def _has_surrogate(value: Any) -> bool:
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            if _SURROGATE.search(item):
                return True
        elif isinstance(item, dict):
            for key, val in item.items():
                if _SURROGATE.search(key):
                    return True
                stack.append(val)
        elif isinstance(item, list):
            stack.extend(item)
    return False


def parse_json_object(raw: bytes) -> dict[str, Any]:
    """The body as a JSON object, or ApiError 400 malformed_request."""
    try:
        parsed = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant,
                            parse_float=_parse_float)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise malformed("body is not valid JSON")
    if not isinstance(parsed, dict):
        raise malformed("body must be a JSON object")
    if _has_surrogate(parsed):
        raise malformed("body holds a string that is not valid Unicode")
    return parsed
