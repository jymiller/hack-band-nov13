"""§3, §5, §6: health, reset, clock, errors, auth."""
import pytest

from conftest import T0, USERS

JSON = {"Content-Type": "application/json"}


def code(r, status, name):
    assert (r.status_code, r.json()["error"]["code"]) == (status, name), r.text


def test_health(api):
    r = api.req("GET", "/health", None)
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_reset_replaces_everything(api):
    api.build("quillmate.test")
    r = api.req("POST", "/auth/signup", None, json={
        "email": "x@example.com", "password": "password1", "display_name": "X"})
    old = r.json()["token"]
    first = api.create("windrush-bakery.test", key="k1")
    api.wait("windrush-bakery.test")
    api.reset(users=USERS[:1])
    assert api.req("GET", "/dossiers").json() == {"dossiers": [], "has_more": False}
    code(api.req("GET", "/dossiers", old), 401, "unauthenticated")
    code(api.req("POST", "/auth/login", None, json={
        "email": "bob@example.com", "password": "correct horse"}), 401, "unauthenticated")
    again = api.create("windrush-bakery.test", key="k1")
    assert again.status_code == 202, "idempotency record survived reset"
    assert first.status_code == 202
    api.wait("windrush-bakery.test")
    api.reset()
    api.reset()


def test_reset_duplicate_email_changes_nothing(api):
    api.build("quillmate.test")
    before = api.get("quillmate.test")
    dup = [USERS[0], {**USERS[1], "email": USERS[0]["email"]}]
    r = api.req("POST", "/_test/reset", None, json={"now": "2027-01-01T00:00:00+00:00",
                                                    "users": dup}, timeout=10)
    code(r, 422, "validation_failed")
    assert api.get("quillmate.test") == before
    api.clock("2026-03-01T09:00:01+00:00")  # clock untouched by the failed reset


@pytest.mark.parametrize("body", [b"{", b"", b"[1]", b'"x"', b"null"])
@pytest.mark.parametrize("path", ["/_test/reset", "/_test/clock", "/_test/import",
                                  "/auth/signup", "/auth/login", "/dossiers"])
def test_malformed_bodies(api, path, body):
    r = api.req("POST", path, "ada" if path == "/dossiers" else None,
                key="m" if path == "/dossiers" else None, content=body, headers=JSON, timeout=10)
    code(r, 400, "malformed_request")


@pytest.mark.parametrize("body,status", [
    ({"users": []}, 422), ({"now": 5, "users": []}, 400), ({"now": T0, "users": {}}, 400),
    ({"now": "yesterday", "users": []}, 422), ({"now": "2026-03-01T09:00:00", "users": []}, 422)])
def test_reset_validation(api, body, status):
    r = api.req("POST", "/_test/reset", None, json=body, timeout=10)
    code(r, status, "malformed_request" if status == 400 else "validation_failed")


@pytest.mark.parametrize("body,status", [
    ({}, 422), ({"now": 12}, 400), ({"now": "2027-01-01T00:00:00"}, 422), ({"now": "x"}, 422),
    ({"now": "2027-13-01T00:00:00+00:00"}, 422), ({"now": "2027-01-01"}, 422),
    ({"now": "2026-03-01T08:59:59+00:00"}, 422), ({"now": "2026-03-01T09:30:00+02:00"}, 422)])
def test_clock_validation(api, body, status):
    r = api.req("POST", "/_test/clock", None, json=body)
    code(r, status, "malformed_request" if status == 400 else "validation_failed")
    api.clock("2026-03-01T09:00:00+00:00")  # equal is not earlier; rejected calls changed nothing


def test_clock_drives_researched_at_and_is_frozen(api):
    api.clock("2026-04-01T12:00:00+02:00")
    d = api.build("quillmate.test")
    from conftest import ts
    assert ts(d["researched_at"]) == ts("2026-04-01T10:00:00+00:00")
    api.clock("2026-04-02T00:00:00Z")
    assert api.get("quillmate.test")["researched_at"] == d["researched_at"]
    # reset may move the clock backwards
    api.reset(now="2020-01-01T00:00:00+00:00")
    assert ts(api.build("quillmate.test")["researched_at"]) == ts("2020-01-01T00:00:00+00:00")


def test_researched_at_is_request_time(api, web):
    from conftest import ts
    web.fault(["search", "extract", "research"], "delay", seconds=0.8)
    assert api.create("quillmate.test").status_code == 202
    api.clock("2026-05-01T00:00:00+00:00")
    d = api.wait("quillmate.test")
    assert d["state"] == "ready" and ts(d["researched_at"]) == ts(T0)


def signup(api, **kw):
    body = {"email": "new@example.com", "password": "password1", "display_name": "New", **kw}
    return api.req("POST", "/auth/signup", None,
                   json={k: v for k, v in body.items() if v is not ...})


def test_signup_login(api):
    r = signup(api, extra="ignored")
    assert r.status_code == 201, r.text
    a = r.json()
    assert a["display_name"] == "New" and a["user_id"] and len(a["user_id"]) <= 64
    b = api.req("POST", "/auth/login", None, json={"email": "new@example.com",
                                                   "password": "password1"})
    assert b.status_code == 200 and b.json()["user_id"] == a["user_id"]
    for t in (a["token"], b.json()["token"]):
        assert api.req("GET", "/dossiers", t).status_code == 200
    code(signup(api), 409, "email_taken")
    code(signup(api, email="ada@example.com"), 409, "email_taken")
    export = str(api.export())
    assert "password1" not in export and "correct horse" not in export, "plaintext password"


def test_seeded_login_ids(api):
    for u in USERS:
        r = api.req("POST", "/auth/login", None,
                    json={"email": u["email"], "password": u["password"]})
        assert r.json()["user_id"] == u["id"] and r.json()["display_name"] == u["display_name"]


@pytest.mark.parametrize("kw,status", [
    ({"password": "1234567"}, 422), ({"email": "nope"}, 422), ({"email": "@x.com"}, 422),
    ({"email": "a@"}, 422), ({"email": ""}, 422), ({"display_name": ""}, 422),
    ({"display_name": "x" * 101}, 422), ({"email": ...}, 422), ({"password": ...}, 422),
    ({"display_name": ...}, 422), ({"password": 12345678}, 400), ({"email": 1}, 400),
    ({"display_name": ["a"]}, 400)])
def test_signup_validation(api, kw, status):
    code(signup(api, **kw), status, "malformed_request" if status == 400 else "validation_failed")


def test_signup_limits_ok(api):
    assert signup(api, password="12345678", display_name="x" * 100).status_code == 201


def test_login_failures(api):
    for email, pw in [("ada@example.com", "wrong horse"), ("who@example.com", "correct horse")]:
        code(api.req("POST", "/auth/login", None, json={"email": email, "password": pw}),
             401, "unauthenticated")
    code(api.req("POST", "/auth/login", None, json={"email": "ada@example.com"}),
         422, "validation_failed")


@pytest.mark.parametrize("method,path", [
    ("GET", "/dossiers"), ("GET", "/dossiers/a.test"), ("POST", "/dossiers"),
    ("POST", "/dossiers/a.test/refresh"), ("GET", "/dossiers?limit=zz")])
@pytest.mark.parametrize("auth", [None, "Bearer nope", "Bearer two words", "Token abc", "Bearer"])
def test_auth_required_and_wins(api, method, path, auth):
    headers = {"Authorization": auth} if auth else {}
    r = api.req(method, path, None, headers=headers)  # no Idempotency-Key either
    code(r, 401, "unauthenticated")


def test_unknown_route_has_envelope(api):
    assert api.req("GET", "/nope").status_code == 404


@pytest.mark.parametrize("q", ["limit=0", "limit=201", "limit=1e2", "limit=4.0", "limit=%2B4",
                               "limit=-1", "limit=", "limit=abc", "offset=-1", "offset=1.0",
                               "offset=%2B1", "offset=", "limit=%204"])
def test_list_query_validation(api, q):
    code(api.req("GET", f"/dossiers?{q}"), 422, "validation_failed")


@pytest.mark.parametrize("q", ["limit=1", "limit=200", "offset=0", "offset=99999999999999999999",
                               "zzz=1", "q=", "limit=007"])
def test_list_query_ok(api, q):
    assert api.req("GET", f"/dossiers?{q}").status_code == 200


@pytest.mark.parametrize("body", [
    b'{"email":"s@example.com","password":"\\ud800aaaaaaaa","display_name":"S"}',
    b'{"email":"s@example.com","password":"password1","display_name":"\\ud800"}',
    b'{"email":"s\\udfff@example.com","password":"password1","display_name":"S"}',
    b'{"email":"s@example.com","password":"password1","display_name":"S","x":NaN}',
    b'{"email":"s@example.com","password":"password1","display_name":"S","x":Infinity}',
    b'\xff\xfe{', b'{"email":' + b"[" * 100000, b'{"x":' + b"1" * 10000 + b'}'])
def test_hostile_bodies_never_5xx(api, body):
    for path, who in (("/auth/signup", None), ("/auth/login", None), ("/dossiers", "ada")):
        r = api.req("POST", path, who, key="h", content=body, headers=JSON, timeout=10)
        assert r.status_code < 500, r.text
    api.export()  # whatever was accepted must still serialise


def test_paired_surrogate_is_a_character(api):
    r = api.req("POST", "/auth/signup", None, headers=JSON, content=(
        b'{"email":"p@example.com","password":"password1","display_name":"\\ud83d\\ude00"}'))
    assert r.status_code == 201 and r.json()["display_name"] == "\U0001F600", r.text


@pytest.mark.parametrize("path", ["/dossiers/%0Aacme.test%0A", "/dossiers/%20acme.test",
                                  "/dossiers/%00", "/dossiers/%FF"])
def test_odd_paths(api, path):
    r = api.req("GET", path)
    assert r.status_code in (404, 422), r.text
    if "acme" in path:  # surrounding whitespace is removed, so this is just an unknown domain
        assert r.json()["error"]["code"] == "not_found", r.text
