"""Dossier endpoints (§8) and idempotent writes (§7).

Each handler reads the raw body first, then does all of its work in one critical section
under State.lock with no await inside, so requests are serialisable.

Order of checks on an idempotent write: bearer token (401), Idempotency-Key present
(400) and at most 255 characters (422), body parses as a JSON object (400, POST /dossiers
only), an already claimed key (200 replay or 409), then field validation.
"""
from __future__ import annotations

import json
import re
from typing import Any

from starlette.requests import Request
from starlette.responses import Response

from .auth import authenticate
from .builds import Researcher, start_build
from .domains import normalise_domain
from .errors import ApiError, invalid, json_response, malformed
from .state import Dossier, IdemKey, IdemRecord, State, new_id

_DIGITS = re.compile(r"[0-9]+")


def parse_object(raw: bytes) -> dict[str, Any]:
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise malformed("body is not valid JSON")
    if not isinstance(parsed, dict):
        raise malformed("body must be a JSON object")
    return parsed


def idempotency_key(request: Request) -> str:
    key = request.headers.get("idempotency-key")
    if key is None or key == "":
        raise ApiError(400, "missing_idempotency_key", "Idempotency-Key header is required")
    if len(key) > 255:
        raise invalid("Idempotency-Key must be 1 to 255 characters")
    return key


def raw_path(request: Request) -> str:
    raw = request.scope.get("raw_path")
    if isinstance(raw, (bytes, bytearray)):
        return bytes(raw).split(b"?", 1)[0].decode("latin-1")
    return request.scope.get("path", "")


def fingerprint(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _domain_from(value: Any) -> str:
    if value is None:
        raise invalid("domain is required")
    if not isinstance(value, str):
        raise malformed("domain must be a string")
    domain = normalise_domain(value)
    if domain is None:
        raise invalid("domain is not a valid host name")
    return domain


def _replay(state: State, ikey: IdemKey, fp: str) -> Response | None:
    record = state.data.idempotency.get(ikey)
    if record is None:
        return None
    if record.fingerprint != fp:
        raise ApiError(409, "idempotency_key_reuse",
                       "Idempotency-Key already used with a different request")
    return json_response(200, record.body)


def _remember(state: State, ikey: IdemKey, fp: str, status: int, body: dict) -> Response:
    state.data.idempotency[ikey] = IdemRecord(fingerprint=fp, status=status, body=body)
    return json_response(status, body)


class DossierApi:
    def __init__(self, state: State, researcher: Researcher) -> None:
        self.state = state
        self.researcher = researcher

    # POST /dossiers
    async def create(self, request: Request) -> Response:
        raw = await request.body()
        state = self.state
        async with state.lock:
            user_id = authenticate(request, state)
            key = idempotency_key(request)
            body = parse_object(raw)
            ikey = (user_id, "POST", raw_path(request), key)
            fp = fingerprint({"domain": body["domain"]} if "domain" in body else {})
            replay = _replay(state, ikey, fp)
            if replay is not None:
                return replay
            domain = _domain_from(body.get("domain"))
            data = state.data
            existing_id = data.dossiers_by_domain.get(domain)
            if existing_id is not None:
                return _remember(state, ikey, fp, 200, data.dossiers[existing_id].short_view())
            dossier = Dossier(id=new_id("d", data.dossiers), domain=domain)
            data.dossiers[dossier.id] = dossier
            data.dossiers_by_domain[domain] = dossier.id
            start_build(state, self.researcher, dossier)
            return _remember(state, ikey, fp, 202, dossier.short_view())

    # POST /dossiers/{domain}/refresh
    async def refresh(self, request: Request, domain_text: str) -> Response:
        state = self.state
        async with state.lock:
            user_id = authenticate(request, state)
            key = idempotency_key(request)
            # The body is ignored entirely: it plays no part in deciding a replay.
            ikey = (user_id, "POST", raw_path(request), key)
            fp = fingerprint(None)
            replay = _replay(state, ikey, fp)
            if replay is not None:
                return replay
            domain = _domain_from(domain_text)
            data = state.data
            dossier_id = data.dossiers_by_domain.get(domain)
            if dossier_id is None:
                raise ApiError(404, "not_found", "no dossier for this domain")
            dossier = data.dossiers[dossier_id]
            if dossier.build_id is None:
                start_build(state, self.researcher, dossier)
            return _remember(state, ikey, fp, 202, dossier.short_view())

    # GET /dossiers/{domain}
    async def get(self, request: Request, domain_text: str) -> Response:
        state = self.state
        async with state.lock:
            authenticate(request, state)
            domain = _domain_from(domain_text)
            dossier_id = state.data.dossiers_by_domain.get(domain)
            if dossier_id is None:
                raise ApiError(404, "not_found", "no dossier for this domain")
            return json_response(200, state.data.dossiers[dossier_id].full_view())

    # GET /dossiers
    async def list(self, request: Request) -> Response:
        state = self.state
        async with state.lock:
            authenticate(request, state)
            params = request.query_params
            q = params.getlist("q")[0] if "q" in params else ""
            limit = _int_param(params, "limit", 50, 1, 200)
            offset = _int_param(params, "offset", 0, 0, None)
            needle = q.casefold()
            items = []
            for dossier in state.data.dossiers.values():
                legal = dossier.fields.get("legal_name")
                legal_value = legal.value if legal is not None else None
                if needle and needle not in dossier.domain.casefold() and not (
                        isinstance(legal_value, str) and needle in legal_value.casefold()):
                    continue
                items.append(dossier)
            items.sort(key=lambda d: d.domain)
            page = items[offset:offset + limit]
            return json_response(200, {"dossiers": [d.summary_view() for d in page],
                                       "has_more": offset + limit < len(items)})

    # /dossiers/{rest:path}: GET reads a dossier, POST .../refresh refreshes it.
    async def by_path(self, request: Request) -> Response:
        rest = request.path_params["rest"]
        if request.method == "POST":
            if rest.endswith("/refresh"):
                return await self.refresh(request, rest[: -len("/refresh")])
            raise ApiError(405, "method_not_allowed", "method not allowed")
        return await self.get(request, rest)


def _int_param(params, name: str, default: int, low: int, high: int | None) -> int:
    if name not in params:
        return default
    text = params.getlist(name)[0]
    if not _DIGITS.fullmatch(text):
        raise invalid(f"{name} must be written as plain decimal digits")
    # Plain digits of any length; very long ones are clamped rather than parsed.
    value = int(text) if len(text) <= 18 else 10**18
    if value < low or (high is not None and value > high):
        raise invalid(f"{name} is out of range")
    return value
