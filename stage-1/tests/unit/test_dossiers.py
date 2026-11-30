"""S3: dossier API, idempotency, build state machine (§4 domains, §7, §8, §11)."""
import asyncio
from collections import Counter

import httpx

from dossier_service.app import create_app
from dossier_service.builds import BuildResult
from dossier_service.domains import normalise_domain
from dossier_service.state import Citation, FieldValue

FIXTURE = {
    "now": "2026-03-01T09:00:00+00:00",
    "users": [
        {"id": "u_ada", "email": "ada@example.com", "password": "correct horse",
         "display_name": "Ada"},
        {"id": "u_bob", "email": "bob@example.com", "password": "correct horse",
         "display_name": "Bob"},
    ],
}


class GateResearcher:
    """Holds every build until `release` is set; counts builds; charges `cost`."""

    def __init__(self, cost=0, succeed=True, fields=None):
        self.release = asyncio.Event()
        self.builds = Counter()
        self.cost = cost
        self.succeed = succeed
        self.fields = fields or {}

    async def research(self, ctx):
        self.builds[ctx.domain] += 1
        if self.cost:
            ctx.charge(self.cost)
        await self.release.wait()
        return BuildResult(succeeded=self.succeed, fields=dict(self.fields))


class Env:
    def __init__(self, researcher):
        self.researcher = researcher
        self.app = create_app(researcher=researcher)
        self.c = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                   base_url="http://t")

    async def setup(self):
        assert (await self.c.post("/_test/reset", json=FIXTURE)).status_code == 204
        self.ada = await self.token("ada@example.com")
        self.bob = await self.token("bob@example.com")

    async def token(self, email):
        r = await self.c.post("/auth/login", json={"email": email, "password": "correct horse"})
        return r.json()["token"]

    def h(self, token, key=None):
        headers = {"Authorization": f"Bearer {token}"}
        if key is not None:
            headers["Idempotency-Key"] = key
        return headers

    async def create(self, domain, key, token=None, **extra):
        body = {"domain": domain, **extra}
        return await self.c.post("/dossiers", json=body, headers=self.h(token or self.ada, key))

    async def refresh(self, domain, key, token=None, **kw):
        return await self.c.post(f"/dossiers/{domain}/refresh",
                                 headers=self.h(token or self.ada, key), **kw)

    async def get(self, domain, token=None):
        return await self.c.get(f"/dossiers/{domain}", headers=self.h(token or self.ada))

    async def tick(self):
        await asyncio.sleep(0.01)

    async def settle(self):
        self.researcher.release.set()
        for _ in range(20):
            await asyncio.sleep(0)
        while self.app.state.service.build_tasks:
            await asyncio.sleep(0.001)


def run(coro_fn, researcher=None):
    async def main():
        env = Env(researcher or GateResearcher())
        await env.setup()
        await coro_fn(env)
    asyncio.run(main())


def err(resp, status, code):
    assert resp.status_code == status, resp.text
    assert resp.json()["error"]["code"] == code, resp.text


# ---- domains ----

def test_normalise_domain():
    for raw in ("Acme-Robotics.TEST.", "www.acme-robotics.test", " acme-robotics.test\n"):
        assert normalise_domain(raw) == "acme-robotics.test"
    assert normalise_domain("www.www.a.test") == "www.a.test"
    for bad in ("acme", "https://acme.test", "acme.test/about", "-a.test", "a-.test",
                "a..test", "a_b.test", "a.test..", "", "   ", "a" * 64 + ".test",
                ".".join(["a" * 63] * 4) + ".tt", "a.test:80", "a.test\n.x", "ex ample.test"):
        assert normalise_domain(bad) is None, bad
    assert normalise_domain("a" * 63 + ".test") == "a" * 63 + ".test"
    assert normalise_domain("1.2") == "1.2"


# ---- create / get ----

def test_create_build_ready():
    async def body(env):
        r = await env.create("Acme-Robotics.TEST.", "k1")
        assert r.status_code == 202
        d = r.json()
        assert d["domain"] == "acme-robotics.test" and d["state"] == "building"
        assert set(d) == {"dossier_id", "domain", "state"} and len(d["dossier_id"]) <= 64
        g = (await env.get("www.acme-robotics.test")).json()
        assert g["state"] == "building" and g["researched_at"] is None
        assert all(f == {"value": None, "status": "unknown", "citations": []}
                   for f in g["fields"].values())
        assert list(g["fields"]) == ["legal_name", "hq_city", "ceo", "founded_year",
                                     "headcount_range", "funding_total"]
        await env.c.post("/_test/clock", json={"now": "2026-03-01T10:00:00+00:00"})
        await env.settle()
        g = (await env.get("acme-robotics.test")).json()
        assert g["state"] == "ready"
        assert g["researched_at"] == "2026-03-01T09:00:00+00:00"  # build time, not end time
        # Existing domain: 200, current state, no build.
        r2 = await env.create("www.Acme-Robotics.test", "k2")
        assert r2.status_code == 200
        assert r2.json() == {"dossier_id": d["dossier_id"], "domain": "acme-robotics.test",
                             "state": "ready"}
        assert env.researcher.builds["acme-robotics.test"] == 1
    run(body)


def test_create_errors_and_order():
    async def body(env):
        # 401 beats a missing key
        r = await env.c.post("/dossiers", json={"domain": "a.test"})
        err(r, 401, "unauthenticated")
        r = await env.c.post("/dossiers", json={"domain": "a.test"},
                             headers={"Authorization": "Bearer nope"})
        err(r, 401, "unauthenticated")
        err(await env.c.post("/dossiers", json={"domain": "a.test"}, headers=env.h(env.ada)),
            400, "missing_idempotency_key")
        err(await env.create("a.test", ""), 400, "missing_idempotency_key")
        err(await env.create("a.test", "k" * 256), 422, "validation_failed")
        assert (await env.create("a.test", "k" * 255)).status_code == 202
        err(await env.c.post("/dossiers", content=b"{", headers=env.h(env.ada, "x1")),
            400, "malformed_request")
        err(await env.c.post("/dossiers", content=b"[]", headers=env.h(env.ada, "x1")),
            400, "malformed_request")
        err(await env.c.post("/dossiers", json={}, headers=env.h(env.ada, "x2")),
            422, "validation_failed")
        err(await env.c.post("/dossiers", json={"domain": None}, headers=env.h(env.ada, "x2")),
            422, "validation_failed")
        err(await env.create(5, "x3"), 400, "malformed_request")
        for bad in ("https://b.test", "b.test/x", "nodot", "b_c.test"):
            err(await env.create(bad, "x4"), 422, "validation_failed")
        # 4xx results are not stored: the key is still free.
        assert (await env.create("b.test", "x4")).status_code == 202
    run(body)


def test_get_errors():
    async def body(env):
        err(await env.c.get("/dossiers/a.test"), 401, "unauthenticated")
        err(await env.get("a.test"), 404, "not_found")
        err(await env.get("nodot"), 422, "validation_failed")
        err(await env.get("https:%2F%2Fa.test"), 422, "validation_failed")
    run(body)


# ---- idempotency ----

def test_replay_and_reuse():
    async def body(env):
        r1 = await env.create("acme.test", "k")
        assert r1.status_code == 202
        await env.settle()
        # Replay: 200 with the original (202) body, even though the dossier changed.
        r2 = await env.create("acme.test", "k", extra_unknown={"x": 1})
        assert r2.status_code == 200 and r2.json() == r1.json()
        # Same key, different body (even if it names the same dossier): 409.
        err(await env.create("ACME.test", "k"), 409, "idempotency_key_reuse")
        # Claimed key resolved before validation.
        err(await env.c.post("/dossiers", json={}, headers=env.h(env.ada, "k")),
            409, "idempotency_key_reuse")
        err(await env.create(7, "k"), 409, "idempotency_key_reuse")
        # Another user: no interaction.
        r3 = await env.create("acme.test", "k", token=env.bob)
        assert r3.status_code == 200 and r3.json()["state"] == "ready"
        # Same key on a different path: a different request, succeeds normally.
        r4 = await env.refresh("acme.test", "k")
        assert r4.status_code == 202
        await env.tick()
        assert env.researcher.builds["acme.test"] == 2
    run(body)


def test_refresh():
    async def body(env):
        err(await env.c.post("/dossiers/a.test/refresh"), 401, "unauthenticated")
        err(await env.c.post("/dossiers/a.test/refresh", headers=env.h(env.ada)),
            400, "missing_idempotency_key")
        err(await env.refresh("a.test", "r0"), 404, "not_found")
        r = await env.create("a.test", "c1")
        d = r.json()
        # Refresh while building: 202, same body, no second build.
        r = await env.refresh("a.test", "r1")
        assert r.status_code == 202 and r.json() == d
        await env.tick()
        assert env.researcher.builds["a.test"] == 1
        await env.settle()
        env.researcher.release.clear()
        r = await env.refresh("A.test", "r2", content=b"not json at all")
        assert r.status_code == 202 and r.json() == d
        await env.tick()
        assert env.researcher.builds["a.test"] == 2
        # Replay ignores the body entirely.
        r = await env.refresh("A.test", "r2", json={"anything": 1})
        assert r.status_code == 200 and r.json() == d
        assert env.researcher.builds["a.test"] == 2
        # Different raw path (case) with the same key: a different request.
        r = await env.refresh("a.test", "r2")
        assert r.status_code == 202 and env.researcher.builds["a.test"] == 2
        await env.settle()
        # A refresh 404 is not stored: the key can be used later.
        err(await env.refresh("z.test", "r9"), 404, "not_found")
        await env.create("z.test", "c9")
        await env.settle()
        assert (await env.refresh("z.test", "r9")).status_code == 202
    run(body)


def test_concurrent_same_key_and_same_domain():
    async def body(env):
        rs = await asyncio.gather(*[env.create("acme.test", "same") for _ in range(20)])
        codes = Counter(r.status_code for r in rs)
        assert codes == {202: 1, 200: 19}
        assert all(r.json() == rs[0].json() for r in rs)
        rs = await asyncio.gather(*[env.create("b.test", f"k{i}") for i in range(20)])
        assert Counter(r.status_code for r in rs) == {202: 1, 200: 19}
        assert len({r.json()["dossier_id"] for r in rs}) == 1
        await env.tick()
        assert env.researcher.builds == {"acme.test": 1, "b.test": 1}
        rs = await asyncio.gather(*[env.refresh("b.test", f"r{i}") for i in range(10)])
        assert {r.status_code for r in rs} == {202}
        await env.tick()
        assert env.researcher.builds["b.test"] == 1
    run(body)


# ---- builds ----

def test_reset_during_build_leaks_nothing():
    async def body(env):
        await env.create("a.test", "k")
        assert (await env.c.post("/_test/reset", json=FIXTURE)).status_code == 204
        await env.settle()
        tok = await env.token("ada@example.com")
        err(await env.get("a.test", token=tok), 404, "not_found")
        r = await env.c.get("/dossiers", headers=env.h(tok))
        assert r.json() == {"dossiers": [], "has_more": False}
        # Old key is unused after reset.
        assert (await env.create("a.test", "k", token=tok)).status_code == 202
    run(body, GateResearcher(cost=7))


def test_failed_build_keeps_fields_and_counts_spend():
    fields = {"ceo": FieldValue("Dana Ruiz", [Citation("https://a.test/", "x", "nimble")])}
    researcher = GateResearcher(cost=5, fields=fields)

    async def body(env):
        await env.create("a.test", "k")
        await env.settle()
        g = (await env.get("a.test")).json()
        assert g["state"] == "ready" and g["spent_units"] == 5
        assert g["fields"]["ceo"]["value"] == "Dana Ruiz"
        researcher.succeed = False
        researcher.fields = {}
        researcher.release.clear()
        await env.c.post("/_test/clock", json={"now": "2026-03-02T09:00:00+00:00"})
        await env.refresh("a.test", "r")
        g = (await env.get("a.test")).json()
        assert g["state"] == "building" and g["fields"]["ceo"]["value"] == "Dana Ruiz"
        await env.settle()
        g = (await env.get("a.test")).json()
        assert g["state"] == "failed" and g["spent_units"] == 10
        assert g["fields"]["ceo"]["status"] == "known"
        assert g["researched_at"] == "2026-03-01T09:00:00+00:00"
    run(body, researcher)


# ---- list ----

def test_list():
    fields = {"legal_name": FieldValue("Zeta Widgets, Inc.", [])}

    async def body(env):
        for dom in ("c.test", "a.test", "zeta.test", "b.test"):
            await env.create(dom, "k" + dom)
        await env.settle()
        h = env.h(env.ada)
        r = (await env.c.get("/dossiers", headers=h)).json()
        assert [d["domain"] for d in r["dossiers"]] == ["a.test", "b.test", "c.test",
                                                        "zeta.test"]
        assert r["has_more"] is False
        item = r["dossiers"][0]
        assert set(item) == {"dossier_id", "domain", "state", "legal_name", "researched_at",
                             "spent_units"}
        r = (await env.c.get("/dossiers?limit=2&offset=1", headers=h)).json()
        assert [d["domain"] for d in r["dossiers"]] == ["b.test", "c.test"]
        assert r["has_more"] is True
        r = (await env.c.get("/dossiers?limit=3&offset=1", headers=h)).json()
        assert r["has_more"] is False
        r = (await env.c.get("/dossiers?q=WIDGETS", headers=h)).json()
        assert len(r["dossiers"]) == 4  # every legal_name is the stub's
        r = (await env.c.get("/dossiers?q=B.T", headers=h)).json()
        assert [d["domain"] for d in r["dossiers"]] == ["b.test"]
        r = (await env.c.get("/dossiers?q=", headers=h)).json()
        assert len(r["dossiers"]) == 4
        r = (await env.c.get("/dossiers?offset=99", headers=h)).json()
        assert r == {"dossiers": [], "has_more": False}
        for bad in ("limit=0", "limit=201", "limit=1e9", "limit=4.0", "limit=%2B4",
                    "limit=", "offset=-1", "offset=1.0", "limit=abc"):
            err(await env.c.get(f"/dossiers?{bad}", headers=h), 422, "validation_failed")
        assert (await env.c.get("/dossiers?limit=200&offset=0&zzz=1", headers=h)).status_code == 200
        err(await env.c.get("/dossiers"), 401, "unauthenticated")
    run(body, GateResearcher(fields=fields))


def test_list_q_filters():
    async def body(env):
        for dom in ("alpha.test", "beta.test"):
            await env.create(dom, "k" + dom)
        await env.settle()
        r = (await env.c.get("/dossiers?q=ALP", headers=env.h(env.ada))).json()
        assert [d["domain"] for d in r["dossiers"]] == ["alpha.test"]
        assert r["dossiers"][0]["legal_name"] is None
    run(body)


def test_body_parser_and_whitespace_paths():
    async def body(env):
        err(await env.c.post("/dossiers", content=b'{"domain":"nan.test","x":NaN}',
                             headers=env.h(env.ada, "n1")), 400, "malformed_request")
        err(await env.c.post("/dossiers", content=b'{"domain":"a\\ud800.test"}',
                             headers=env.h(env.ada, "n2")), 400, "malformed_request")
        assert (await env.create("acme.test", "n3")).status_code == 202
        for path in ("%0Aacme.test", "%20acme.test%0A", "%09ACME.test.", "acme.test%0D%0A"):
            r = await env.c.get(f"/dossiers/{path}", headers=env.h(env.ada))
            assert r.status_code == 200, (path, r.text)
            assert r.json()["domain"] == "acme.test"
        r = await env.refresh("%0Aacme.test", "n4")
        assert r.status_code == 202
        err(await env.get("acme.test%0Ab"), 422, "validation_failed")
    run(body)
