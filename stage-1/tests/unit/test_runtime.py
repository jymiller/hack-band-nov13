"""S1: health, reset, clock, error envelope."""
from starlette.testclient import TestClient

from dossier_service.app import create_app

FIXTURE = {
    "now": "2026-03-01T09:00:00+00:00",
    "users": [
        {"id": "u_ada", "email": "ada@example.com", "password": "correct horse",
         "display_name": "Ada"},
        {"id": "u_bob", "email": "bob@example.com", "password": "correct horse",
         "display_name": "Bob"},
    ],
}


def client():
    return TestClient(create_app())


def assert_error(resp, status, code):
    assert resp.status_code == status, resp.text
    assert resp.headers["content-type"].startswith("application/json")
    assert resp.json()["error"]["code"] == code
    assert isinstance(resp.json()["error"]["message"], str)


def test_health():
    r = client().get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
    assert r.headers["content-type"] == "application/json; charset=utf-8"


def test_reset_ok_and_sets_clock():
    app = create_app()
    c = TestClient(app)
    r = c.post("/_test/reset", json=FIXTURE)
    assert r.status_code == 204 and r.content == b""
    st = app.state.service
    assert st.clock.now().isoformat() == "2026-03-01T09:00:00+00:00"
    assert set(st.data.users) == {"u_ada", "u_bob"}
    assert "correct horse" not in st.data.users["u_ada"].password_hash


def test_reset_duplicate_email_is_422_and_changes_nothing():
    app = create_app()
    c = TestClient(app)
    assert c.post("/_test/reset", json=FIXTURE).status_code == 204
    gen = app.state.service.generation
    bad = {"now": "2026-04-01T00:00:00+00:00", "users": [
        {"id": "u_1", "email": "x@example.com", "password": "p", "display_name": "X"},
        {"id": "u_2", "email": "X@example.com", "password": "p", "display_name": "Y"}]}
    assert_error(c.post("/_test/reset", json=bad), 422, "validation_failed")
    st = app.state.service
    assert st.generation == gen
    assert set(st.data.users) == {"u_ada", "u_bob"}
    assert st.clock.now().isoformat() == "2026-03-01T09:00:00+00:00"


def test_reset_errors():
    c = client()
    assert_error(c.post("/_test/reset", content=b"{nope"), 400, "malformed_request")
    assert_error(c.post("/_test/reset", content=b"[]"), 400, "malformed_request")
    assert_error(c.post("/_test/reset", json={"users": []}), 422, "validation_failed")
    assert_error(c.post("/_test/reset", json={"now": 5}), 400, "malformed_request")
    assert_error(c.post("/_test/reset", json={"now": "yesterday"}), 422, "validation_failed")
    assert_error(c.post("/_test/reset", json={"now": "2026-03-01T09:00:00"}), 422,
                 "validation_failed")


def test_reset_is_repeatable_and_unknown_fields_ignored():
    c = client()
    for _ in range(3):
        assert c.post("/_test/reset", json={**FIXTURE, "extra": 1}).status_code == 204


def test_clock():
    app = create_app()
    c = TestClient(app)
    c.post("/_test/reset", json=FIXTURE)
    assert c.post("/_test/clock", json={"now": "2026-03-01T09:30:00+00:00"}).status_code == 204
    st = app.state.service
    assert st.clock.now().isoformat() == "2026-03-01T09:30:00+00:00"
    # earlier: 422, unchanged
    assert_error(c.post("/_test/clock", json={"now": "2026-03-01T09:29:59+00:00"}), 422,
                 "validation_failed")
    assert st.clock.now().isoformat() == "2026-03-01T09:30:00+00:00"
    # same instant in another offset is not earlier
    assert c.post("/_test/clock", json={"now": "2026-03-01T11:30:00+02:00"}).status_code == 204
    assert st.clock.now().isoformat() == "2026-03-01T11:30:00+02:00"
    assert c.post("/_test/clock", json={"now": "2026-03-02T00:00:00Z"}).status_code == 204
    assert_error(c.post("/_test/clock", json={}), 422, "validation_failed")
    assert_error(c.post("/_test/clock", json={"now": 1}), 400, "malformed_request")
    assert_error(c.post("/_test/clock", json={"now": "2026-03-03"}), 422, "validation_failed")
    assert_error(c.post("/_test/clock", content=b"not json"), 400, "malformed_request")


def test_clock_stands_still():
    app = create_app()
    c = TestClient(app)
    c.post("/_test/reset", json=FIXTURE)
    st = app.state.service
    assert st.clock.now() == st.clock.now()


def test_unknown_route_envelope():
    assert_error(client().get("/nope"), 404, "not_found")


def test_non_json_constants_and_surrogates_are_400_and_change_nothing():
    app = create_app()
    c = TestClient(app)
    assert c.post("/_test/reset", json=FIXTURE).status_code == 204
    st = app.state.service
    for raw in (b'{"now":"2026-03-01T09:00:00+00:00","x":NaN}',
                b'{"now":"2026-03-01T09:00:00+00:00","x":Infinity}',
                b'{"now":"2026-03-01T09:00:00+00:00","x":-Infinity}',
                b'{"now":"2026-03-01T09:00:00+00:00","x":1e400}',
                b'{"now":"2026-04-01T09:00:00+00:00","users":[{"id":"a","email":"a@x.com",'
                b'"password":"\\ud800aaaaaaaa"}]}',
                b'{"now":"2026-04-01T09:00:00+00:00","\\udfff":1}'):
        assert_error(c.post("/_test/reset", content=raw), 400, "malformed_request")
    assert set(st.data.users) == {"u_ada", "u_bob"}
    assert st.clock.now().isoformat() == "2026-03-01T09:00:00+00:00"
    # A properly paired surrogate escape is a real character and is fine.
    ok = b'{"now":"2026-03-01T09:00:00+00:00","users":[{"id":"e","email":"e@x.com",' \
         b'"password":"\\ud83d\\ude00aaaaaaaa"}]}'
    assert c.post("/_test/reset", content=ok).status_code == 204
