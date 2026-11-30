"""The error envelope of §5 and JSON response helpers."""
from __future__ import annotations

import json
from typing import Any

from starlette.responses import Response

JSON_TYPE = "application/json; charset=utf-8"


class ApiError(Exception):
    """Raised anywhere in request handling; rendered as the §5 envelope."""

    def __init__(self, status: int, code: str, message: str | None = None) -> None:
        super().__init__(message or code)
        self.status = status
        self.code = code
        self.message = message or code.replace("_", " ")


def malformed(message: str = "malformed request") -> ApiError:
    return ApiError(400, "malformed_request", message)


def invalid(message: str = "validation failed") -> ApiError:
    return ApiError(422, "validation_failed", message)


def json_response(status: int, payload: Any) -> Response:
    try:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except UnicodeEncodeError:
        # A string that is not valid Unicode: escape it rather than fail the response.
        body = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return Response(body, status_code=status, media_type=JSON_TYPE)


def empty_response(status: int = 204) -> Response:
    return Response(b"", status_code=status)


def error_response(err: ApiError) -> Response:
    return json_response(err.status, {"error": {"code": err.code, "message": err.message}})
