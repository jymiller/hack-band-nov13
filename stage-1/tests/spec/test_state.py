"""§3.3 reset during a build, §10 export and import."""
import copy
import json
import time

import httpx
import pytest

D = "windrush-bakery.test"


def slow(web, seconds=1.0):
    web.fault(["search", "extract", "research"], "delay", seconds=seconds)


def code(r, status, name):
    assert (r.status_code, r.json()["error"]["code"]) == (status, name), r.text


def test_reset_during_build(api, web):
    slow(web)
    api.create(D)
    time.sleep(0.3)
    api.reset()
    time.sleep(8)
    assert api.req("GET", "/dossiers").json()["dossiers"] == []


def test_reset_during_build_then_recreate(api, web):
    slow(web, 3)
    api.create(D)
    time.sleep(0.3)
    api.reset()
    web.reset()
    api.clock("2026-07-01T00:00:00+00:00")
    d = api.build(D)
    time.sleep(10)
    assert api.get(D) == d, "the old build changed the new state"


def test_import_during_build(api, web):
    empty = api.export()
    slow(web)
    api.create(D)
    time.sleep(0.3)
    assert api.import_(empty).status_code == 204
    time.sleep(8)
    assert api.req("GET", "/dossiers").json()["dossiers"] == []


def test_roundtrip(api, web):
    r = api.req("POST", "/auth/signup", None, json={
        "email": "z@example.com", "password": "password1", "display_name": "Zed"})
    z = r.json()
    first = api.create(D, key="k1")
    api.wait(D)
    refresh = api.refresh(D, key="k2")
    api.wait(D)
    d = api.get(D)
    listing = api.req("GET", "/dossiers").json()
    snap = api.export()
    assert snap["track"] == "dossier" and snap["format_version"] == 1
    assert isinstance(snap["state"], dict)
    api.create("quillmate.test")
    api.wait("quillmate.test")
    assert api.import_(snap).status_code == 204
    other = copy.deepcopy(snap)
    api.reset(users=[{"id": "u_c", "email": "c@example.com", "password": "correct horse",
                      "display_name": "C"}])
    c_token = api.tokens["c"]
    api.clock("2027-01-01T00:00:00+00:00")
    web.reset()
    for _ in range(2):
        assert api.import_(other).status_code == 204
    assert api.get(D) == d
    assert api.req("GET", "/dossiers").json() == listing
    assert api.req("GET", "/dossiers", z["token"]).status_code == 200
    code(api.req("GET", "/dossiers", c_token), 401, "unauthenticated")
    for email, pw, uid in (("z@example.com", "password1", z["user_id"]),
                           ("ada@example.com", "correct horse", "u_ada")):
        got = api.req("POST", "/auth/login", None, json={"email": email, "password": pw})
        assert got.json()["user_id"] == uid
    a = api.create(D, key="k1")
    assert a.status_code == 200 and a.json() == first.json()
    b = api.refresh(D, key="k2")
    assert b.status_code == 200 and b.json() == refresh.json()
    code(api.create("quillmate.test", key="k1"), 409, "idempotency_key_reuse")
    assert web.log() == []
    # the clock is not changed by import
    code(api.req("POST", "/_test/clock", None, json={"now": "2026-12-31T00:00:00+00:00"}),
         422, "validation_failed")
    new = api.build("quillmate.test")
    assert new["dossier_id"] != d["dossier_id"]
    s = api.req("POST", "/auth/signup", None, json={
        "email": "y@example.com", "password": "password1", "display_name": "Y"}).json()
    assert s["user_id"] not in (z["user_id"], "u_ada", "u_bob")
    api.reset()
    assert api.req("GET", "/dossiers").json()["dossiers"] == []


def test_new_ids_after_import_into_fresh_state(api):
    ids = {api.build(n)["dossier_id"] for n in (D, "quillmate.test", "mosaic-freight.test")}
    users = {api.req("POST", "/auth/signup", None, json={
        "email": f"{i}@example.com", "password": "password1",
        "display_name": "n"}).json()["user_id"] for i in range(3)}
    snap = api.export()
    tokens = dict(api.tokens)  # tokens that the snapshot holds
    api.reset()
    assert api.import_(snap).status_code == 204
    api.tokens = tokens
    assert api.build("ashgrove-solar.test")["dossier_id"] not in ids
    new = api.req("POST", "/auth/signup", None, json={
        "email": "new@example.com", "password": "password1", "display_name": "n"}).json()
    assert new["user_id"] not in users | {"u_ada", "u_bob"}


def mutate(snap, kind):
    s = copy.deepcopy(snap)
    if kind in ("track", "format_version", "state"):
        del s[kind]
    elif kind == "bad_track":
        s["track"] = "other"
    elif kind == "bad_version":
        s["format_version"] = 2
    elif kind == "state_empty":
        s["state"] = {}
    elif kind == "state_junk":
        s["state"] = {"junk": [1, 2]}
    elif kind == "state_list":
        s["state"] = []
    elif kind == "state_broken":
        s["state"] = {k: "broken" for k in s["state"]}
    elif kind == "state_nulls":
        s["state"] = {k: None for k in s["state"]}
    return s


@pytest.mark.parametrize("kind", ["track", "format_version", "state", "bad_track", "bad_version",
                                  "state_empty", "state_junk", "state_list", "state_broken",
                                  "state_nulls"])
def test_import_rejects(api, kind):
    d = api.build(D)
    snap = api.export()
    r = api.import_(mutate(snap, kind))
    # a wrong JSON type may be read as 400 under §5; §10 lists 422
    assert r.status_code == 422 or (kind == "state_list" and r.status_code == 400), r.text
    assert api.get(D) == d
    assert api.req("GET", "/dossiers", who="bob").status_code == 200


def test_export_during_first_build(api, web):
    slow(web)
    created = api.create(D, key="k").json()
    time.sleep(0.3)
    snap = api.export()
    assert api.get(D)["state"] == "building", "export must not disturb the build"
    done = api.wait(D, 25)
    assert api.import_(snap).status_code == 204
    d = api.get(D)
    assert d["state"] == "failed" and d["researched_at"] is None, d
    assert d["dossier_id"] == done["dossier_id"]
    assert all(f["value"] is None for f in d["fields"].values())
    r = api.create(D, key="k")
    assert r.status_code == 200 and r.json() == created
    web.reset()
    assert api.refresh(D).status_code == 202
    assert api.wait(D)["state"] == "ready"


def test_export_during_later_build(api, web):
    before = api.build(D)
    slow(web)
    api.clock("2026-06-01T00:00:00+00:00")
    api.refresh(D)
    time.sleep(0.3)
    assert api.get(D)["state"] == "building"
    snap = api.export()
    api.wait(D, 25)
    assert api.import_(snap).status_code == 204
    d = api.get(D)
    assert d == before, (d, before)
    time.sleep(1)
    assert api.get(D) == before


def test_export_is_snapshot(api):
    snap = api.export()
    api.build(D)
    assert api.import_(snap).status_code == 204
    assert api.req("GET", "/dossiers").json()["dossiers"] == []


def paths(node, at=()):
    yield at
    items = node.items() if isinstance(node, dict) else enumerate(node[:2]) \
        if isinstance(node, list) else ()
    for k, v in items:
        yield from paths(v, at + (k,))


JUNK = [None, True, -1, 1.5, 10**30, "", "x", "\ud800", [], {}, [None], {"a": 1}]
DELETE = object()


def test_import_corrupted_state_never_breaks(api):
    """Every corruption is 204 or 422; a 422 changes nothing; nothing ever answers 5xx."""
    api.build(D)
    api.create("quillmate.test", key="k")
    api.wait("quillmate.test")
    snap = api.export()
    tried = 0
    broke = []  # (path, junk, status, request) that answered 5xx
    for at in list(paths(snap["state"])):
        if not at:
            continue
        for junk in JUNK + [DELETE]:
            bad = copy.deepcopy(snap)
            node = bad["state"]
            for k in at[:-1]:
                node = node[k]
            if junk is DELETE:
                del node[at[-1]]
            else:
                node[at[-1]] = junk
            assert api.import_(snap).status_code == 204
            # a fresh connection: a server may drop the one that carried a 500
            r = httpx.post(api.url + "/_test/import", timeout=10, content=json.dumps(bad),
                           headers={"Content-Type": "application/json"})
            tried += 1
            if r.status_code >= 500:
                broke.append((at, "deleted" if junk is DELETE else junk, r.status_code, "import"))
                api.http.close()
                api.http = httpx.Client(base_url=api.url, timeout=10)
                continue
            assert r.status_code in (204, 400, 422), (at, junk, r.text)
            token = api.tokens["ada"]
            if r.status_code != 204:
                assert api.export() == snap, ("changed by a rejected import", at, junk)
                continue
            # accepted: the service must still answer everything without a 5xx
            api.req("GET", "/dossiers?q=a", token)
            api.req("GET", f"/dossiers/{D}", token)
            api.req("POST", "/dossiers", token, "k", json={"domain": "quillmate.test"})
            api.req("POST", "/auth/login", None,
                    json={"email": "ada@example.com", "password": "correct horse"})
            api.export()
    assert tried > 100
    assert not broke, (len(broke), broke[:25])


def test_own_export_with_awkward_values_is_accepted(api, web):
    """§10: an unchanged export is accepted, whatever the service let in."""
    users = [{"id": "u" * 40, "email": "ada@example.com", "password": "correct horse",
              "display_name": "Ada"}]
    api.reset(users=users)
    domains = ["www.www.quillmate.test", "www.www.test",
               "WWW." + ".".join(["a" * 63] * 3 + ["b" * 61])]
    for i, domain in enumerate(domains):
        r = api.create(domain, key="k" * 255 if i == 0 else f"key {i}")
        assert r.status_code == 202, r.text
        api.wait(domain.strip())  # the path is normalised too, so keep the doubled www.
    api.req("POST", "/auth/signup", None, json={
        "email": "Zoë@exämple.test", "password": "pässword\u0000x",
        "display_name": "\U0001F600" * 100})
    snap = api.export()
    assert api.import_(snap).status_code == 204
    assert api.export() == snap
