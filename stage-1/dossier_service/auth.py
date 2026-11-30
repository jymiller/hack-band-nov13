"""Authentication (§6): signup, login and bearer tokens."""
from __future__ import annotations

import asyncio
import re
import secrets

from starlette.requests import Request
from starlette.responses import Response

from .errors import ApiError, invalid, json_response, malformed
from .passwords import hash_password, verify_password
from .state import State, User

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+$")
# A hash of a random password, verified against on unknown emails so that a login
# takes the same time whether or not the email exists.
_DUMMY_HASH: str | None = None


def email_key(email: str) -> str:
    return email.lower()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def new_user_id(state: State) -> str:
    while True:
        uid = "u_" + secrets.token_hex(8)
        if uid not in state.data.users:
            return uid


def unauthenticated() -> ApiError:
    return ApiError(401, "unauthenticated", "missing, malformed or unknown bearer token")


def authenticate(request: Request, state: State) -> str:
    """The id of the user whose bearer token the request carries, or 401.

    Call it while holding state.lock, or accept that a concurrent reset may follow.
    """
    header = request.headers.get("authorization")
    if not header:
        raise unauthenticated()
    parts = header.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise unauthenticated()
    user_id = state.data.tokens.get(parts[1].strip())
    if user_id is None or user_id not in state.data.users:
        raise unauthenticated()
    return user_id


def _field(body: dict, name: str) -> str:
    if name not in body or body[name] is None:
        raise invalid(f"{name} is required")
    value = body[name]
    if not isinstance(value, str):
        raise malformed(f"{name} must be a string")
    return value


def _session(user: User, token: str) -> dict:
    return {"user_id": user.id, "display_name": user.display_name, "token": token}


async def signup(state: State, body: dict) -> Response:
    email = _field(body, "email")
    password = _field(body, "password")
    display_name = _field(body, "display_name")
    if not _EMAIL.match(email):
        raise invalid("email must be of the form local@domain")
    if len(password) < 8:
        raise invalid("password must be at least 8 characters")
    if len(display_name) == 0 or len(display_name) > 100:
        raise invalid("display_name must be 1 to 100 characters")
    async with state.lock:
        if email_key(email) in state.data.users_by_email:
            raise ApiError(409, "email_taken", "email already registered")
    password_hash = await asyncio.to_thread(hash_password, password)
    async with state.lock:
        data = state.data
        if email_key(email) in data.users_by_email:
            raise ApiError(409, "email_taken", "email already registered")
        user = User(id=new_user_id(state), email=email, password_hash=password_hash,
                    display_name=display_name)
        data.users[user.id] = user
        data.users_by_email[email_key(email)] = user.id
        token = new_token()
        data.tokens[token] = user.id
        return json_response(201, _session(user, token))


async def login(state: State, body: dict) -> Response:
    email = _field(body, "email")
    password = _field(body, "password")
    while True:
        async with state.lock:
            uid = state.data.users_by_email.get(email_key(email))
            user = state.data.users.get(uid) if uid else None
            generation = state.generation
        if user is None:
            await asyncio.to_thread(verify_password, password, await _dummy_hash())
            raise ApiError(401, "unauthenticated", "wrong email or password")
        ok = await asyncio.to_thread(verify_password, password, user.password_hash)
        async with state.lock:
            if state.generation != generation:
                continue  # a reset or import replaced the accounts meanwhile: check again
            if not ok:
                raise ApiError(401, "unauthenticated", "wrong email or password")
            token = new_token()
            state.data.tokens[token] = user.id
            return json_response(200, _session(user, token))


async def _dummy_hash() -> str:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = await asyncio.to_thread(hash_password, secrets.token_hex(16))
    return _DUMMY_HASH
