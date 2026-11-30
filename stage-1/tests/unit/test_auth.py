"""S2: signup, login, tokens (§6)."""
import pytest
from starlette.requests import Request
from starlette.testclient import TestClient

from dossier_service.app import create_app
from dossier_service.auth import authenticate
from dossier_service.errors import ApiError

FIXTURE = {
    "now": "2026-03-01T09:00:00+00:00",
    "users": [{"id": "u_ada", "email": "ada@example.com", "password": "correct horse",
               "display_name": "Ada"}],
}


@pytest.fixture
def env():
    app = create_app()
    c = TestClient(app)
    assert c.post("/_test/reset", json=FIXTURE).status_code == 204
    return app, c


def err(resp, status, code):
    assert resp.status_code == status, resp.text
    assert resp.json()["error"]["code"] == code


def req(headers):
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "method": "GET", "path": "/", "headers": raw})


def test_seeded_user_logs_in_with_fixture_id(env):
    app, c = env
    r = c.post("/auth/login", json={"email": "ada@example.com", "password": "correct horse"})
    assert r.status_code == 200
    body = r.json()
    assert body["user_id"] == "u_ada" and body["display_name"] == "Ada"
    assert isinstance(body["token"], str) and body["token"]


def test_signup_then_login_multiple_tokens(env):
    app, c = env
    r = c.post("/auth/signup", json={"email": "cy@example.com", "password": "12345678",
                                     "display_name": "Cy", "extra": True})
    assert r.status_code == 201
    s = r.json()
    assert s["display_name"] == "Cy" and len(s["user_id"]) <= 64
    t1 = s["token"]
    t2 = c.post("/auth/login", json={"email": "cy@example.com",
                                     "password": "12345678"}).json()["token"]
    t3 = c.post("/auth/login", json={"email": "cy@example.com",
                                     "password": "12345678"}).json()["token"]
    st = app.state.service
    assert len({t1, t2, t3}) == 3
    for t in (t1, t2, t3):
        assert authenticate(req({"Authorization": f"Bearer {t}"}), st) == s["user_id"]


def test_signup_errors(env):
    _, c = env
    ok = {"email": "dee@example.com", "password": "12345678", "display_name": "Dee"}
    err(c.post("/auth/signup", json={**ok, "email": "ADA@example.com"}), 409, "email_taken")
    err(c.post("/auth/signup", json={**ok, "password": "1234567"}), 422, "validation_failed")
    err(c.post("/auth/signup", json={**ok, "email": "nope"}), 422, "validation_failed")
    err(c.post("/auth/signup", json={**ok, "email": "a@b@c"}), 422, "validation_failed")
    err(c.post("/auth/signup", json={**ok, "display_name": ""}), 422, "validation_failed")
    err(c.post("/auth/signup", json={**ok, "display_name": "x" * 101}), 422,
        "validation_failed")
    assert c.post("/auth/signup", json={**ok, "display_name": "x" * 100}).status_code == 201
    err(c.post("/auth/signup", json={"email": "e@x.io", "password": "12345678"}), 422,
        "validation_failed")
    err(c.post("/auth/signup", json={**ok, "password": 12345678}), 400, "malformed_request")
    err(c.post("/auth/signup", content=b"{"), 400, "malformed_request")
    err(c.post("/auth/signup", content=b'"x"'), 400, "malformed_request")


def test_login_errors(env):
    _, c = env
    err(c.post("/auth/login", json={"email": "ada@example.com", "password": "wrong pass"}),
        401, "unauthenticated")
    err(c.post("/auth/login", json={"email": "who@example.com", "password": "correct horse"}),
        401, "unauthenticated")
    err(c.post("/auth/login", json={"email": "ada@example.com", "password": 1}), 400,
        "malformed_request")
    err(c.post("/auth/login", content=b"[1]"), 400, "malformed_request")


def test_password_is_hashed(env):
    app, _ = env
    h = app.state.service.data.users["u_ada"].password_hash
    assert h.startswith("scrypt$") and "correct horse" not in h


def test_authenticate_rejects(env):
    app, c = env
    st = app.state.service
    tok = c.post("/auth/login", json={"email": "ada@example.com",
                                      "password": "correct horse"}).json()["token"]
    for headers in ({}, {"Authorization": tok}, {"Authorization": "Basic " + tok},
                    {"Authorization": "Bearer nope"}, {"Authorization": "Bearer"}):
        with pytest.raises(ApiError) as e:
            authenticate(req(headers), st)
        assert e.value.status == 401 and e.value.code == "unauthenticated"
    assert authenticate(req({"Authorization": "bearer " + tok}), st) == "u_ada"


def test_reset_drops_tokens(env):
    app, c = env
    tok = c.post("/auth/login", json={"email": "ada@example.com",
                                      "password": "correct horse"}).json()["token"]
    c.post("/_test/reset", json=FIXTURE)
    with pytest.raises(ApiError):
        authenticate(req({"Authorization": "Bearer " + tok}), app.state.service)


def test_surrogate_signup_is_400_and_stores_nothing(env):
    app, c = env
    raw = b'{"email":"s@x.com","password":"abcdefgh","display_name":"\\ud800"}'
    err(c.post("/auth/signup", content=raw), 400, "malformed_request")
    raw = b'{"email":"t@x.com","password":"\\ud800aaaaaaaa","display_name":"t"}'
    err(c.post("/auth/signup", content=raw), 400, "malformed_request")
    err(c.post("/auth/signup", content=b'{"email":"u@x.com","password":"abcdefgh",'
                                        b'"display_name":"u","z":NaN}'), 400, "malformed_request")
    assert c.post("/auth/signup", json={"email": "s@x.com", "password": "abcdefgh",
                                        "display_name": "ok"}).status_code == 201
    assert c.post("/auth/signup", json={"email": "u@x.com", "password": "abcdefgh",
                                        "display_name": "u"}).status_code == 201
    err(c.post("/auth/login", content=b'{"email":"s@x.com","password":"\\ud800"}'), 400,
        "malformed_request")
