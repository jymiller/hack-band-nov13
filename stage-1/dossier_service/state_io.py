"""Export and import (§10).

Export is an atomic snapshot taken under the state lock; its `state` object holds
everything import needs, so an import into a fresh process restores it exactly:

    users        id, email, password hash (never the password), display name
    tokens       every bearer token and its user
    dossiers     id, domain, state, fields with citations, researched_at, spent_units
    idempotency  every completed idempotent request and its original response

A dossier whose build is running is exported as it was before that build: the outcome
of its last completed build ("failed" with no fields when none completed) and the spend
before that build. The clock is not part of the state: export and import leave it alone.

Import validates the whole object first and changes nothing when anything is wrong
(422 validation_failed); then it replaces all state at once.
"""
from __future__ import annotations

from typing import Any

from .clock import parse_rfc3339
from .domains import normalise_domain
from .errors import invalid
from .state import (FIELD_NAMES, Citation, Data, Dossier, FieldValue, IdemRecord, State,
                    User)

TRACK = "dossier"
FORMAT_VERSION = 1
_INT_FIELDS = {"founded_year", "funding_total"}
_PROVIDERS = {"nimble", "tavily"}


# ---------------------------------------------------------------- export

def export_state(state: State) -> dict:
    """Call under State.lock."""
    data = state.data
    users = [{"id": u.id, "email": u.email, "password_hash": u.password_hash,
              "display_name": u.display_name} for u in data.users.values()]
    tokens = [{"token": t, "user_id": uid} for t, uid in data.tokens.items()]
    dossiers = []
    for d in data.dossiers.values():
        building = d.build_id is not None
        dossiers.append({
            "id": d.id,
            "domain": d.domain,
            "state": d.outcome or "failed",
            "fields": {name: {"value": fv.value,
                              "citations": [c.view() for c in fv.citations]}
                       for name, fv in d.fields.items() if fv.value is not None},
            "researched_at": d.researched_at.isoformat() if d.researched_at else None,
            "spent_units": d.spent_before_build if building else d.spent_units,
        })
    idempotency = [{"user_id": k[0], "method": k[1], "path": k[2], "key": k[3],
                    "fingerprint": r.fingerprint, "status": r.status, "body": r.body}
                   for k, r in data.idempotency.items()]
    return {"track": TRACK, "format_version": FORMAT_VERSION,
            "state": {"users": users, "tokens": tokens, "dossiers": dossiers,
                      "idempotency": idempotency}}


# ---------------------------------------------------------------- import

def _obj(value: Any, what: str) -> dict:
    if not isinstance(value, dict):
        raise invalid(f"{what} must be an object")
    return value


def _list(value: Any, what: str) -> list:
    if not isinstance(value, list):
        raise invalid(f"{what} must be an array")
    return value


def _str(value: Any, what: str, *, empty: bool = False) -> str:
    if not isinstance(value, str) or (not empty and value == ""):
        raise invalid(f"{what} must be a non-empty string")
    return value


def _int(value: Any, what: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise invalid(f"{what} must be an integer")
    return value


def _is_hash(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    parts = value.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        bytes.fromhex(parts[4])
        digest = bytes.fromhex(parts[5])
    except ValueError:
        return False
    return n > 1 and (n & (n - 1)) == 0 and r > 0 and p > 0 and len(digest) > 0 \
        and n <= 2**20 and r <= 64 and p <= 16


def import_state(document: dict) -> Data:
    """The Data an export document describes, or ApiError 422 when it is not valid.

    Any value of an unexpected shape that slips past a check below is still a 422, never
    a 5xx."""
    try:
        return _import_state(document)
    except (TypeError, ValueError, KeyError, AttributeError, IndexError, RecursionError):
        raise invalid("state is not a valid export")


def _import_state(document: dict) -> Data:
    if document.get("track") != TRACK:
        raise invalid("track must be \"dossier\"")
    version = document.get("format_version")
    if not isinstance(version, int) or isinstance(version, bool) or version != FORMAT_VERSION:
        raise invalid("format_version must be 1")
    if "state" not in document:
        raise invalid("state is required")
    body = _obj(document["state"], "state")
    data = Data()

    for i, raw in enumerate(_list(body.get("users"), "state.users")):
        u = _obj(raw, f"users[{i}]")
        uid = _str(u.get("id"), "user id")
        if len(uid) > 64 or uid in data.users:
            raise invalid("user ids must be unique and at most 64 characters")
        # Reset accepts any string as a fixture email, so import does too: the service
        # must accept every export it produces.
        email = _str(u.get("email"), "user email", empty=True)
        key = email.lower()
        if key in data.users_by_email:
            raise invalid("user emails must be unique")
        if not _is_hash(u.get("password_hash")):
            raise invalid("password_hash is not a password hash")
        name = u.get("display_name")
        if name is not None and not isinstance(name, str):
            raise invalid("display_name must be a string or null")
        data.users[uid] = User(id=uid, email=email, password_hash=u["password_hash"],
                               display_name=name)
        data.users_by_email[key] = uid

    for i, raw in enumerate(_list(body.get("tokens"), "state.tokens")):
        t = _obj(raw, f"tokens[{i}]")
        token = _str(t.get("token"), "token")
        uid = _str(t.get("user_id"), "token user_id")
        if uid not in data.users or token in data.tokens:
            raise invalid("a token must be unique and belong to a user")
        data.tokens[token] = uid

    for i, raw in enumerate(_list(body.get("dossiers"), "state.dossiers")):
        d = _obj(raw, f"dossiers[{i}]")
        did = _str(d.get("id"), "dossier id")
        if len(did) > 64 or did in data.dossiers:
            raise invalid("dossier ids must be unique and at most 64 characters")
        domain = _str(d.get("domain"), "dossier domain")
        # A stored domain is the result of normalisation, which strips only one leading
        # "www." -- so "www.acme.test" (from "www.www.acme.test") is a valid stored domain.
        # It is valid exactly when normalising "www." + it gives it back.
        if normalise_domain("www." + domain) != domain or domain in data.dossiers_by_domain:
            raise invalid("dossier domains must be normalised and unique")
        outcome = d.get("state")
        if not isinstance(outcome, str) or outcome not in ("ready", "failed"):
            raise invalid("dossier state must be ready or failed")
        fields = {}
        for name, rawf in _obj(d.get("fields"), "dossier fields").items():
            if name not in FIELD_NAMES:
                raise invalid(f"unknown field {name!r}")
            f = _obj(rawf, f"field {name}")
            value = f.get("value")
            if name in _INT_FIELDS:
                _int(value, f"{name} value")
            else:
                _str(value, f"{name} value")
            cites = []
            for j, rawc in enumerate(_list(f.get("citations"), f"{name} citations")):
                c = _obj(rawc, f"{name} citation {j}")
                provider = c.get("provider")
                if not isinstance(provider, str) or provider not in _PROVIDERS:
                    raise invalid("citation provider must be nimble or tavily")
                excerpt = _str(c.get("excerpt"), "citation excerpt")
                if len(excerpt) > 500:
                    raise invalid("citation excerpt is longer than 500 characters")
                cites.append(Citation(url=_str(c.get("url"), "citation url"),
                                      excerpt=excerpt, provider=provider))
            if not cites:
                raise invalid("a known field needs at least one citation")
            fields[name] = FieldValue(value=value, citations=cites)
        researched = d.get("researched_at")
        researched_at = None
        if researched is not None:
            researched_at = parse_rfc3339(researched) if isinstance(researched, str) else None
            if researched_at is None:
                raise invalid("researched_at must be an RFC 3339 timestamp or null")
        spent = _int(d.get("spent_units"), "spent_units")
        if spent < 0:
            raise invalid("spent_units must not be negative")
        dossier = Dossier(id=did, domain=domain, outcome=outcome, fields=fields,
                          researched_at=researched_at, spent_units=spent,
                          spent_before_build=spent)
        data.dossiers[did] = dossier
        data.dossiers_by_domain[domain] = did

    for i, raw in enumerate(_list(body.get("idempotency"), "state.idempotency")):
        r = _obj(raw, f"idempotency[{i}]")
        uid = _str(r.get("user_id"), "idempotency user_id")
        if uid not in data.users:
            raise invalid("an idempotency record must belong to a user")
        method = _str(r.get("method"), "idempotency method")
        path = _str(r.get("path"), "idempotency path")
        key = _str(r.get("key"), "idempotency key")
        if len(key) > 255:
            raise invalid("idempotency key longer than 255 characters")
        fingerprint = _str(r.get("fingerprint"), "idempotency fingerprint")
        status = _int(r.get("status"), "idempotency status")
        if not 200 <= status < 300:
            raise invalid("only completed requests are stored")
        resp = _obj(r.get("body"), "idempotency body")
        ikey = (uid, method, path, key)
        if ikey in data.idempotency:
            raise invalid("duplicate idempotency record")
        data.idempotency[ikey] = IdemRecord(fingerprint=fingerprint, status=status, body=resp)

    return data
