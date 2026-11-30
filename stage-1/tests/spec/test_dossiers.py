"""§4 domains, §7 idempotency, §8 API, §11 concurrency."""
import json
import random
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import FIELDS

D = "quillmate.test"
JSON = {"Content-Type": "application/json"}


def code(r, status, name):
    assert (r.status_code, r.json()["error"]["code"]) == (status, name), r.text


def slow(web, seconds=1.5):
    web.fault(["search", "extract", "research"], "delay", seconds=seconds)


def post(api, body, key, path="/dossiers", who="ada"):
    return api.req("POST", path, who, key, json=body)


@pytest.mark.parametrize("raw", ["Quillmate.TEST.", "www.quillmate.test", "  quillmate.test \n",
                                 "WWW.Quillmate.test."])
def test_domain_normalised(api, raw):
    r = api.create(raw)
    assert r.status_code == 202 and r.json()["domain"] == D, r.text
    assert api.create(D).status_code == 200
    api.wait(D)
    assert api.get("WWW.QUILLMATE.TEST.")["domain"] == D
    assert api.refresh("Www.Quillmate.Test").status_code == 202
    api.wait(D)


@pytest.mark.parametrize("bad", [
    "", " ", "localhost", "https://quillmate.test", "quillmate.test/about", "quill mate.test",
    "-a.test", "a-.test", "a..test", ".a.test", "a.test..", "a_b.test", "a.test:80", "müller.test",
    "a" * 64 + ".test", ".".join(["a" * 63] * 4), "www.test", "user@a.test", "a.test?x=1"])
def test_domain_invalid(api, bad):
    code(api.create(bad), 422, "validation_failed")
    assert api.req("GET", "/dossiers").json()["dossiers"] == []


@pytest.mark.parametrize("ok", ["a" * 63 + ".test", ".".join(["a" * 63] * 3 + ["b" * 61]),
                                "a.b", "1.2.test", "www.www.test"])
def test_domain_valid_limits(api, ok):
    r = api.create(ok)
    assert r.status_code == 202, r.text


@pytest.mark.parametrize("body,status", [({}, 422), ({"domain": 5}, 400), ({"domain": None}, 400),
                                         ({"domain": ["a.test"]}, 400)])
def test_create_validation(api, body, status):
    r = post(api, body, "v")
    if body == {"domain": None} and r.status_code == 422:
        status = 422  # null may be read as a missing field (422) or a wrong type (400)
    code(r, status, "malformed_request" if status == 400 else "validation_failed")
    assert post(api, {"domain": D}, "v").status_code == 202, "a 4xx must not claim the key"


def test_get_and_refresh_unknown(api):
    code(api.req("GET", f"/dossiers/{D}"), 404, "not_found")
    code(api.refresh(D, key="r"), 404, "not_found")
    api.build(D)
    assert api.refresh(D, key="r").status_code == 202, "404 must not claim the key"
    api.wait(D)


def test_key_header_rules(api):
    for path in ("/dossiers", f"/dossiers/{D}/refresh"):
        code(api.req("POST", path, json={"domain": D}), 400, "missing_idempotency_key")
        code(post(api, {"domain": D}, "", path), 400, "missing_idempotency_key")
        code(post(api, {"domain": D}, "k" * 256, path), 422, "validation_failed")
    assert post(api, {"domain": D}, "k" * 255).status_code == 202
    api.wait(D)


def test_create_existing_is_200_no_build(api, web):
    api.build(D)
    web.reset()
    r = api.create(D, who="bob")
    d = api.get(D)
    assert r.status_code == 200 and r.json() == {
        "dossier_id": d["dossier_id"], "domain": D, "state": "ready"}, r.text
    time.sleep(0.5)
    assert web.log() == []


def test_replay(api, web):
    first = post(api, {"domain": D}, "k")
    assert first.status_code == 202 and first.json()["state"] == "building"
    api.wait(D)
    web.reset()
    for body in ({"domain": D}, {"domain": D, "unknown": 1}):
        r = post(api, body, "k")
        assert r.status_code == 200 and r.json() == first.json(), r.text
    r = api.req("POST", "/dossiers", key="k", headers=JSON,
                content=b'  {"zz": {"a": 1} , "domain" :  "quillmate.test"} ')
    assert r.status_code == 200 and r.json() == first.json()
    time.sleep(0.5)
    assert web.log() == []


def test_key_reuse_and_precedence(api):
    assert post(api, {"domain": D}, "k").status_code == 202
    for body in ({"domain": "windrush-bakery.test"}, {"domain": "Quillmate.test"}, {},
                 {"domain": 7}, {"domain": "not a domain"}, {"domain": None}):
        code(post(api, body, "k"), 409, "idempotency_key_reuse")
    code(api.req("POST", "/dossiers", key="k", content=b"{", headers=JSON),
         400, "malformed_request")
    code(api.req("POST", "/dossiers", key="k", content=b"[]", headers=JSON),
         400, "malformed_request")
    code(post(api, {"domain": D}, "k", who=None), 401, "unauthenticated")
    api.wait(D)


def test_key_scoped_per_user(api):
    assert post(api, {"domain": D}, "k").status_code == 202
    r = post(api, {"domain": "windrush-bakery.test"}, "k", who="bob")
    assert r.status_code == 202, r.text
    # the same user's key replays across tokens
    other = api.login("ada@example.com")
    assert post(api, {"domain": D}, "k", who=other).status_code == 200


def test_refresh_replay_and_raw_path(api, web):
    api.build(D)
    path = f"/dossiers/{D}/refresh"
    first = api.refresh(D, key="r")
    assert first.status_code == 202 and set(first.json()) == {"dossier_id", "domain", "state"}
    api.wait(D)
    web.reset()
    for kw in ({}, {"json": {"x": 1}}, {"content": b"not json", "headers": JSON},
               {"content": b"[1]", "headers": JSON}):
        r = api.req("POST", path, key="r", **kw)
        assert r.status_code == 200 and r.json() == first.json(), (kw, r.text)
    time.sleep(0.5)
    assert web.log() == []
    # the same key on a different raw path is a different request
    r = api.refresh("Quillmate.test", key="r")
    assert r.status_code == 202, r.text
    api.wait(D)
    r = api.refresh("www." + D, key="r")
    assert r.status_code == 202, r.text
    api.wait(D)
    # and so is the create endpoint with the same key
    r = post(api, {"domain": D}, "r")
    assert r.status_code == 200 and r.json()["state"] == "ready", r.text


def test_concurrent_same_key(api, web):
    slow(web)
    with ThreadPoolExecutor(30) as pool:
        rs = list(pool.map(lambda _: post(api, {"domain": D}, "same"), range(30)))
    assert sorted(r.status_code for r in rs) == [200] * 29 + [202], [r.text for r in rs][:3]
    assert len({json.dumps(r.json(), sort_keys=True) for r in rs}) == 1
    api.wait(D)
    assert len([c for c in web.log() if c["method"] == "search" and c["query"] == D
                and c["status"] == 200]) == 1


def test_concurrent_same_domain(api, web):
    slow(web)
    with ThreadPoolExecutor(40) as pool:
        rs = list(pool.map(lambda i: api.create(D, who=["ada", "bob"][i % 2]), range(40)))
    assert sorted(r.status_code for r in rs) == [200] * 39 + [202]
    assert len({r.json()["dossier_id"] for r in rs}) == 1
    d = api.wait(D)
    assert len([c for c in web.log() if c["method"] == "search" and c["query"] == D
                and c["status"] == 200]) == 1
    assert d["spent_units"] == sum(c["cost"] for c in web.log()) <= 80


def test_building_state_and_refresh_while_building(api, web):
    slow(web)
    created = api.create(D).json()
    d = api.get(D)
    assert d["state"] == "building" and d["researched_at"] is None
    assert all(f["status"] == "unknown" for f in d["fields"].values())
    with ThreadPoolExecutor(10) as pool:
        rs = list(pool.map(lambda _: api.refresh(D), range(10)))
    assert all(r.status_code == 202 and r.json() == created for r in rs)
    r = api.create(D)
    assert r.status_code == 200 and r.json()["state"] == "building"
    done = api.wait(D, 25)
    assert done["state"] == "ready"
    searches = [c for c in web.log() if c["query"] == D and c["method"] == "search"]
    assert len(searches) == 1, "a second build started"
    # during a later build the previous fields stay visible
    web.reset()
    slow(web)
    assert api.refresh(D).status_code == 202
    mid = api.get(D)
    assert mid["state"] == "building" and mid["fields"] == done["fields"]
    assert mid["researched_at"] == done["researched_at"]
    api.wait(D, 25)


def test_list(api):
    names = ["windrush-bakery.test", D, "ashgrove-solar.test", "mosaic-freight.test"]
    built = {n: api.build(n) for n in names}
    r = api.req("GET", "/dossiers").json()
    assert [x["domain"] for x in r["dossiers"]] == sorted(names) and r["has_more"] is False
    for item in r["dossiers"]:
        d = built[item["domain"]]
        assert item == {"dossier_id": d["dossier_id"], "domain": d["domain"], "state": d["state"],
                        "legal_name": d["fields"]["legal_name"]["value"],
                        "researched_at": d["researched_at"], "spent_units": d["spent_units"]}

    def q(query):
        body = api.req("GET", "/dossiers?" + query, who="bob").json()
        return [x["domain"] for x in body["dossiers"]], body["has_more"]
    s = sorted(names)
    assert q("limit=2") == (s[:2], True)
    assert q("limit=2&offset=2") == (s[2:], False)
    assert q("limit=4") == (s, False)
    assert q("limit=3") == (s[:3], True)
    assert q("offset=4") == ([], False)
    assert q("q=") == (s, False)
    assert q("q=WINDRUSH") == (["windrush-bakery.test"], False)
    assert q("q=Bakery%20Ltd") == (["windrush-bakery.test"], False)  # legal_name only
    assert q("q=nothing-like-it") == ([], False)
    assert q("q=.test&limit=1&offset=1") == (s[1:2], True)


def test_ids_short(api):
    d = api.build(D)
    assert isinstance(d["dossier_id"], str) and 0 < len(d["dossier_id"]) <= 64
    assert set(d) >= {"dossier_id", "domain", "state", "researched_at", "spent_units", "fields"}


def test_fifty_in_flight(api, web):
    domains = [D, "windrush-bakery.test", "ashgrove-solar.test", "mosaic-freight.test",
               "unknown-co.test", "WWW.Quillmate.test", "bad domain"]
    rng = random.Random(7)

    def op(i):
        d = domains[i % len(domains)]
        kind = i % 9
        start = time.time()
        if kind < 3:
            api.req("POST", "/dossiers", key=f"k{rng.randrange(30)}", json={"domain": d})
        elif kind == 3:
            api.req("POST", f"/dossiers/{d}/refresh", key=f"r{i}")
        elif kind == 4:
            api.req("GET", f"/dossiers/{d}")
        elif kind == 5:
            api.req("GET", "/dossiers?q=a")
        elif kind == 6:
            api.req("POST", "/auth/login", None, json={"email": "ada@example.com",
                                                       "password": "correct horse"})
        elif kind == 7:
            api.req("POST", "/auth/signup", None, json={
                "email": f"s{i % 20}@example.com", "password": "password1", "display_name": "S"})
        else:
            api.req("GET", "/health", None)
        return time.time() - start

    web.fault(["extract"], "error")
    with ThreadPoolExecutor(50) as pool:
        times = list(pool.map(op, range(500)))
    assert max(times) < 5, max(times)
    for d in domains[:5]:
        assert api.wait(d, 30)["spent_units"] <= 80 * 60


def test_concurrent_signup_same_email(api):
    body = {"email": "race@example.com", "password": "password1", "display_name": "R"}
    with ThreadPoolExecutor(20) as pool:
        rs = list(pool.map(lambda _: api.req("POST", "/auth/signup", None, json=body), range(20)))
    assert sorted(r.status_code for r in rs) == [201] + [409] * 19
