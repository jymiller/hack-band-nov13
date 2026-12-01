"""S6: export and import (§10)."""
import asyncio
import json

from dossier_service.state import Citation, FieldValue
from test_dossiers import Env, GateResearcher, err

FIELDS = {"ceo": FieldValue("Dana Ruiz", [Citation("https://a.test/", "x", "nimble")])}


def run(coro_fn, researcher=None):
    async def main():
        env = Env(researcher or GateResearcher(cost=7, fields=dict(FIELDS)))
        await env.setup()
        await coro_fn(env)
    asyncio.run(main())


async def export(env):
    r = await env.c.get("/_test/export")
    assert r.status_code == 200
    return r.json()


def test_round_trip_keeps_everything():
    async def body(env):
        await env.c.post("/auth/signup", json={"email": "cy@x.com", "password": "abcdefgh",
                                               "display_name": "Cy"})
        r1 = await env.create("a.test", "k1")
        await env.settle()
        before = (await env.get("a.test")).json()
        doc = await export(env)
        assert doc["track"] == "dossier" and doc["format_version"] == 1
        assert "correct horse" not in json.dumps(doc) and "abcdefgh" not in json.dumps(doc)
        clock = env.app.state.service.clock.now()
        assert (await env.c.post("/_test/reset", json={"now": "2026-03-01T09:00:00+00:00",
                                                        "users": []})).status_code == 204
        err(await env.get("a.test"), 401, "unauthenticated")
        for _ in range(2):   # repeating restores, never duplicates
            assert (await env.c.post("/_test/import", json=doc)).status_code == 204
        assert env.app.state.service.clock.now() == clock
        assert (await env.get("a.test")).json() == before          # old token still valid
        r = await env.create("a.test", "k1")                           # replay survives
        assert r.status_code == 200 and r.json() == r1.json()
        login = await env.c.post("/auth/login", json={"email": "cy@x.com", "password": "abcdefgh"})
        assert login.status_code == 200
        r = await env.create("b.test", "k2")
        assert r.json()["dossier_id"] != before["dossier_id"]
        lst = (await env.c.get("/dossiers", headers=env.h(env.ada))).json()["dossiers"]
        assert [d["domain"] for d in lst] == ["a.test", "b.test"]
    run(body)


def test_export_during_first_build_is_failed_and_unknown():
    async def body(env):
        await env.create("a.test", "k1")
        await asyncio.sleep(0.01)
        doc = await export(env)
        await env.settle()
        (d,) = doc["state"]["dossiers"]
        assert d["state"] == "failed" and d["fields"] == {} and d["spent_units"] == 0
        assert d["researched_at"] is None
        assert (await env.c.post("/_test/import", json=doc)).status_code == 204
        g = (await env.get("a.test")).json()
        assert g["state"] == "failed" and g["spent_units"] == 0
        assert all(f["status"] == "unknown" for f in g["fields"].values())
    run(body)


def test_export_during_refresh_is_last_completed_build():
    async def body(env):
        await env.create("a.test", "k1")
        await env.settle()
        ready = (await env.get("a.test")).json()
        env.researcher.release.clear()
        env.researcher.fields = {}
        await env.c.post("/_test/clock", json={"now": "2026-03-02T09:00:00+00:00"})
        await env.refresh("a.test", "r1")
        await asyncio.sleep(0.01)
        assert (await env.get("a.test")).json()["spent_units"] == 14   # live spend
        doc = await export(env)
        # Import during the running build: the build must not leak into the new state.
        assert (await env.c.post("/_test/import", json=doc)).status_code == 204
        await env.settle()
        g = (await env.get("a.test")).json()
        assert g == ready
    run(body)


def test_invalid_imports_change_nothing():
    async def body(env):
        await env.create("a.test", "k1")
        await env.settle()
        doc = await export(env)
        before = (await env.get("a.test")).json()
        bad = [
            {**doc, "track": "other"}, {**doc, "format_version": 2},
            {**doc, "format_version": "1"}, {**doc, "format_version": True},
            {k: v for k, v in doc.items() if k != "state"},
            {k: v for k, v in doc.items() if k != "track"},
            {**doc, "state": []}, {**doc, "state": {}},
            {**doc, "state": {**doc["state"], "dossiers": [{"id": "d"}]}},
            {**doc, "state": {**doc["state"], "users": [{**doc["state"]["users"][0],
                                                          "password_hash": "plain"}]}},
            {**doc, "state": {**doc["state"], "tokens": [{"token": "t", "user_id": "nobody"}]}},
        ]
        for b in bad:
            err(await env.c.post("/_test/import", json=b), 422, "validation_failed")
        err(await env.c.post("/_test/import", content=b"{"), 400, "malformed_request")
        err(await env.c.post("/_test/import", content=b"[]"), 400, "malformed_request")
        assert (await env.get("a.test")).json() == before
    run(body)


def test_export_is_a_snapshot():
    async def body(env):
        r = await env.c.get("/_test/export")
        snap = r.json()
        await env.create("a.test", "k1")
        await env.settle()
        assert snap["state"]["dossiers"] == []
    run(body)


def test_wrong_types_deep_in_state_are_422_not_500():
    async def body(env):
        await env.create("a.test", "k1")
        await env.settle()
        doc = await export(env)
        import copy
        for bad_value in ([], {}, 5, None):
            b = copy.deepcopy(doc)
            b["state"]["dossiers"][0]["fields"]["ceo"]["citations"][0]["provider"] = bad_value
            err(await env.c.post("/_test/import", json=b), 422, "validation_failed")
            b = copy.deepcopy(doc)
            b["state"]["dossiers"][0]["state"] = bad_value
            err(await env.c.post("/_test/import", json=b), 422, "validation_failed")
        for key in ("users", "tokens", "dossiers", "idempotency"):
            for bad_value in ([[]], [{}], [5], "x", None, [{"id": []}]):
                b = copy.deepcopy(doc)
                b["state"][key] = bad_value
                r = await env.c.post("/_test/import", json=b)
                assert r.status_code == 422, (key, bad_value, r.text)
    run(body)


def test_service_accepts_its_own_export_after_any_reset():
    async def body(env):
        fixture = {"now": "2026-03-01T09:00:00+00:00",
                   "users": [{"id": "a", "email": "", "password": "abcdefgh"},
                             {"id": "b", "email": " odd ", "password": "x",
                              "display_name": ""}]}
        assert (await env.c.post("/_test/reset", json=fixture)).status_code == 204
        doc = await export(env)
        assert (await env.c.post("/_test/import", json=doc)).status_code == 204
        assert await export(env) == doc
    run(body)


def test_own_export_with_www_domains_and_long_domains_imports():
    long = ".".join(["a" * 63, "b" * 63, "c" * 63, "d" * 56]) + ".test"   # 253 chars, the maximum
    assert len(long) == 253

    async def body(env):
        for i, (raw, stored) in enumerate((("www.www.acme.test", "www.acme.test"),
                                           ("www.www.test", "www.test"),
                                           ("WWW." + long.upper(), long))):
            r = await env.create(raw, f"k{i}")
            assert r.status_code == 202 and r.json()["domain"] == stored, r.text
        await env.settle()
        doc = await export(env)
        assert (await env.c.post("/_test/import", json=doc)).status_code == 204
        assert await export(env) == doc
        import copy
        for bad in ("Acme.test", "acme.test.", " acme.test", "acme", "a_b.test", "www." + "x" * 250 + ".test"):
            b = copy.deepcopy(doc)
            b["state"]["dossiers"][0]["domain"] = bad
            err(await env.c.post("/_test/import", json=b), 422, "validation_failed")
    run(body)
