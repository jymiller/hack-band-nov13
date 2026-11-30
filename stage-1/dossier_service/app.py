"""HTTP layer: routes, body parsing and the error envelope."""
from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.convertors import Convertor, register_url_convertor
from starlette.routing import Route

from . import auth
from .auth import email_key
from .builds import Researcher
from .research import WebResearcher
from .clock import parse_rfc3339
from .dossiers_api import DossierApi
from .errors import (ApiError, empty_response, error_response, invalid, json_response,
                     malformed)
from .jsonbody import parse_json_object
from .passwords import hash_password
from .state import Data, State, User
from .state_io import export_state, import_state


async def read_json_object(request: Request) -> dict[str, Any]:
    """The request body as a JSON object, or 400 malformed_request (see jsonbody)."""
    return parse_json_object(await request.body())


def require_str(body: dict, name: str) -> str:
    """A required string field: missing is 422, wrong JSON type is 400."""
    if name not in body or body[name] is None:
        raise invalid(f"{name} is required")
    value = body[name]
    if not isinstance(value, str):
        raise malformed(f"{name} must be a string")
    return value


class AnyPathConvertor(Convertor):
    """Like `path`, but also matches line breaks, so a domain written with surrounding
    whitespace such as %0A reaches domain normalisation instead of a 404."""
    regex = "(?s:.*)"

    def convert(self, value: str) -> str:
        return value

    def to_string(self, value: str) -> str:
        return value


register_url_convertor("anypath", AnyPathConvertor())


# ---- /health ----

async def health(request: Request) -> Response:
    return json_response(200, {"status": "ok"})


# ---- /_test/reset ----

def parse_fixture(body: dict) -> tuple[Any, list[dict]]:
    now_text = require_str(body, "now")
    now = parse_rfc3339(now_text)
    if now is None:
        raise invalid("now must be an RFC 3339 timestamp with an offset")
    users = body.get("users", [])
    if users is None:
        users = []
    if not isinstance(users, list):
        raise malformed("users must be an array")
    parsed: list[dict] = []
    seen_ids: set[str] = set()
    seen_emails: set[str] = set()
    for entry in users:
        if not isinstance(entry, dict):
            raise malformed("each user must be an object")
        uid = require_str(entry, "id")
        email = require_str(entry, "email")
        password = require_str(entry, "password")
        display_name = entry.get("display_name")
        if display_name is not None and not isinstance(display_name, str):
            raise malformed("display_name must be a string")
        if not uid or len(uid) > 64:
            raise invalid("user id must be 1 to 64 characters")
        key = email_key(email)
        if uid in seen_ids:
            raise invalid("duplicate user id")
        if key in seen_emails:
            raise invalid("duplicate email")
        seen_ids.add(uid)
        seen_emails.add(key)
        parsed.append({"id": uid, "email": email, "password": password,
                       "display_name": display_name})
    return now, parsed


def make_reset(state: State):
    async def reset(request: Request) -> Response:
        body = await read_json_object(request)
        now, users = parse_fixture(body)
        hashes = await asyncio.gather(
            *(asyncio.to_thread(hash_password, u["password"]) for u in users))
        data = Data()
        for u, h in zip(users, hashes):
            data.users[u["id"]] = User(id=u["id"], email=u["email"], password_hash=h,
                                       display_name=u["display_name"])
            data.users_by_email[email_key(u["email"])] = u["id"]
        async with state.lock:
            state.replace(data)
            state.clock.set(now)
        return empty_response(204)
    return reset


# ---- /_test/clock ----

def make_clock(state: State):
    async def set_clock(request: Request) -> Response:
        body = await read_json_object(request)
        now_text = require_str(body, "now")
        now = parse_rfc3339(now_text)
        if now is None:
            raise invalid("now must be an RFC 3339 timestamp with an offset")
        async with state.lock:
            if now < state.clock.now():
                raise invalid("now is earlier than the current clock")
            state.clock.set(now)
        return empty_response(204)
    return set_clock


# ---- /_test/export and /_test/import ----

def make_export(state: State):
    async def export(request: Request) -> Response:
        async with state.lock:
            return json_response(200, export_state(state))
    return export


def make_import(state: State):
    async def import_(request: Request) -> Response:
        document = await read_json_object(request)
        data = import_state(document)          # 422 before anything changes
        async with state.lock:
            state.replace(data)
        return empty_response(204)
    return import_


# ---- /auth ----

def make_signup(state: State):
    async def signup(request: Request) -> Response:
        return await auth.signup(state, await read_json_object(request))
    return signup


def make_login(state: State):
    async def login(request: Request) -> Response:
        return await auth.login(state, await read_json_object(request))
    return login


# ---- error handling ----

async def handle_api_error(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, ApiError)
    return error_response(exc)


async def handle_http_exception(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, HTTPException)
    if exc.status_code == 404:
        return error_response(ApiError(404, "not_found", "no such resource"))
    if exc.status_code == 405:
        return error_response(ApiError(405, "method_not_allowed", "method not allowed"))
    if exc.status_code < 500:
        return error_response(ApiError(exc.status_code, "malformed_request", str(exc.detail)))
    return error_response(ApiError(exc.status_code, "internal_error", "internal error"))


async def handle_unexpected(request: Request, exc: Exception) -> Response:
    return error_response(ApiError(500, "internal_error", "internal error"))


def _warm_imports() -> None:
    try:
        import web_router  # noqa: F401
    except Exception:  # noqa: BLE001
        pass


def create_app(state: State | None = None, researcher: Researcher | None = None) -> Starlette:
    state = state or State()
    researcher = researcher or WebResearcher()
    dossiers = DossierApi(state, researcher)
    routes = [
        Route("/health", health, methods=["GET"]),
        Route("/_test/reset", make_reset(state), methods=["POST"]),
        Route("/_test/clock", make_clock(state), methods=["POST"]),
        Route("/_test/export", make_export(state), methods=["GET"]),
        Route("/_test/import", make_import(state), methods=["POST"]),
        Route("/auth/signup", make_signup(state), methods=["POST"]),
        Route("/auth/login", make_login(state), methods=["POST"]),
        Route("/dossiers", dossiers.list, methods=["GET"]),
        Route("/dossiers", dossiers.create, methods=["POST"]),
        Route("/dossiers/{rest:anypath}", dossiers.by_path, methods=["GET", "POST"]),
    ]
    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette):
        # Import WebRouter in the background so the first build does not pay for it.
        # Local imports only: no network.
        warm = asyncio.get_running_loop().run_in_executor(None, _warm_imports)
        yield
        warm.cancel()

    app = Starlette(
        lifespan=lifespan,
        routes=routes,
        exception_handlers={
            ApiError: handle_api_error,
            HTTPException: handle_http_exception,
            Exception: handle_unexpected,
        },
    )
    app.router.redirect_slashes = False
    app.state.service = state
    return app
