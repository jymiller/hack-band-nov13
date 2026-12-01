"""§1, §4 evidence, §8 builds, §9 cost, Appendix A (black box through the service)."""
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

import appendix
import cases
from conftest import EXTRA, FIELDS
from fakeweb import SAMPLE

PRICES = {"nimble": {"lite": 1, "fast": 5, "deep": 15},
          "tavily": {"lite": 8, "fast": 16, "deep": 16}}
SAMPLE_DOMAINS = sorted(p.name[:-5] for p in SAMPLE.glob("*.test.json"))
KEY = json.loads((SAMPLE / "key.json").read_text())


def prose_of(served_text):
    """The part of a served text after its header lines, if it has any."""
    if re.match(r"[A-Z][A-Za-z]*(-[A-Z][A-Za-z]*)*: ", served_text):
        return served_text.partition("\n\n")[2]
    return served_text


def check_citations(d, web):
    served = {}
    for c in web.log():
        for s in c.get("served") or []:
            served.setdefault((c["provider"], s["url"]), []).append(
                appendix.collapse(prose_of(s["text"])))
    for name, field in d["fields"].items():
        for cit in field["citations"]:
            x = cit["excerpt"]
            assert 1 <= len(x) <= 500, (name, len(x))
            texts = served.get((cit["provider"], cit["url"]), [])
            assert any(appendix.collapse(x) in t for t in texts), \
                f"{name}: excerpt not in prose served by {cit['provider']} for {cit['url']}: {x!r}"
            assert appendix.supports(x, name, field["value"], d["domain"]), \
                f"{name}={field['value']!r} not supported by {x!r}"


def check_cost(d, web, domain):
    log = web.log()
    total = sum(c["cost"] for c in log)
    assert d["spent_units"] == total, (d["spent_units"], total, [
        (c["provider"], c["method"], c["depth"], c["cost"], c["status"]) for c in log])
    assert total <= 80
    ok = [c for c in log if c["method"] == "search" and c["status"] == 200
          and c["query"] == domain]
    assert len(ok) == 1, f"{len(ok)} successful searches for exactly {domain!r}: " \
        f"{[c['query'] for c in log if c['method'] == 'search']}"
    for c in log:
        if c["method"] == "extract":
            assert c["cost"] in (0, len(c["urls"]) * (1 if c["provider"] == "nimble" else 2)), \
                ("render set?", c)
        if c["method"] == "research" and c["status"] < 400:
            assert set(c["fields"] or []) >= set(FIELDS) and domain in c["query"], c


def expected_for(domain, epoch):
    exp = KEY.get(domain, {}).get("expected", {}).get("1", {}).get(str(epoch))
    return exp


@pytest.mark.parametrize("domain", SAMPLE_DOMAINS)
def test_sample_company(api, web, domain):
    started = time.time()
    d = api.build(domain)
    assert d["state"] == "ready" and time.time() - started < 10
    check_citations(d, web)
    check_cost(d, web, domain)
    exp = expected_for(domain, 0)
    if exp:
        for f in FIELDS:
            want = exp.get(f)
            got = d["fields"][f]["value"]
            assert got in want if isinstance(want, list) else got == want, (f, got, want)


@pytest.mark.parametrize("domain", [d for d in SAMPLE_DOMAINS if expected_for(d, 1)])
def test_refresh_sees_new_epoch(api, web, domain):
    first = api.build(domain)
    web.reset(epoch=1)
    api.clock("2026-06-01T00:00:00+00:00")
    assert api.refresh(domain).status_code == 202
    d = api.wait(domain)
    assert d["state"] == "ready" and d["researched_at"] != first["researched_at"]
    check_citations(d, web)
    assert d["spent_units"] - first["spent_units"] == sum(c["cost"] for c in web.log()) <= 80
    assert len([c for c in web.log() if c["query"] == domain and c["status"] == 200
                and c["method"] == "search"]) == 1
    for f in FIELDS:
        want, got = expected_for(domain, 1).get(f), d["fields"][f]["value"]
        assert got in want if isinstance(want, list) else got == want, (f, got, want)


@pytest.mark.parametrize("i", range(len(cases.CASES)), ids=[c[0] for c in cases.CASES])
def test_appendix(api, web, i):
    cid, field, want, _ = cases.CASES[i]
    domain = cases.domain_for(i, cid)
    web.reset("gen")
    d = api.build(domain)
    assert d["state"] == "ready", d
    if isinstance(want, str):
        want = want.replace("{N}", cases.company_name(domain)).replace("{D}", domain)
    assert d["fields"][field]["value"] == want, d["fields"][field]
    check_citations(d, web)
    check_cost(d, web, domain)


def test_header_is_not_citable(api, web):
    web.reset("gen")
    d = api.build("headerco.test")
    assert d["fields"]["founded_year"]["value"] is None, d["fields"]["founded_year"]
    assert d["fields"]["hq_city"]["value"] is None, d["fields"]["hq_city"]


def test_research_claims_judged(api, web):
    web.reset("gen")
    d = api.build("vexmoor.test")
    assert d["fields"]["hq_city"]["value"] is None
    assert d["fields"]["ceo"]["value"] is None
    assert d["fields"]["founded_year"]["value"] == 2011, \
        "a supported research claim is evidence: " + str(d["fields"]["founded_year"])
    check_citations(d, web)
    check_cost(d, web, "vexmoor.test")


def test_conflict_picks_one_deterministically(api, web):
    web.reset("gen")
    seen = set()
    for _ in range(3):
        web.reset("gen")
        api.reset()
        d = api.build("twofold.test")
        assert d["fields"]["hq_city"]["value"] in ("Lisbon", "Porto")
        assert d["fields"]["founded_year"]["value"] in (2001, 2002)
        check_citations(d, web)
        seen.add((d["fields"]["hq_city"]["value"], d["fields"]["founded_year"]["value"]))
    assert len(seen) == 1, f"not deterministic: {seen}"


def test_reads_make_no_calls(api, web):
    api.build("quillmate.test")
    web.reset()
    for path in ("/health", "/dossiers", "/dossiers/quillmate.test", "/dossiers/nope.test"):
        api.req("GET", path)
    body = api.export()
    assert api.import_(body).status_code == 204
    time.sleep(1)
    assert web.log() == []


def test_unknown_company(api, web):
    d = api.build("nobody-here.test")
    assert d["state"] == "ready", d
    assert all(f["value"] is None for f in d["fields"].values())
    check_cost(d, web, "nobody-here.test")


def test_refresh_spend_accumulates(api, web):
    d = api.build("windrush-bakery.test")
    for _ in range(3):
        assert api.refresh("windrush-bakery.test").status_code == 202
        e = api.wait("windrush-bakery.test")
        assert d["spent_units"] < e["spent_units"] <= d["spent_units"] + 80
        d = e
    assert d["spent_units"] == sum(c["cost"] for c in web.log())


@pytest.mark.parametrize("mode", ["error"])
def test_all_providers_refuse(api, web, mode):
    good = api.build("windrush-bakery.test")
    web.reset()
    web.fault(["search", "extract", "research"], mode)
    api.clock("2026-06-01T00:00:00+00:00")
    assert api.refresh("windrush-bakery.test").status_code == 202
    d = api.wait("windrush-bakery.test", 15)
    assert d["state"] == "failed", d
    assert d["fields"] == good["fields"] and d["researched_at"] == good["researched_at"]
    assert d["spent_units"] == good["spent_units"], "refused calls are free"
    assert sum(c["cost"] for c in web.log()) == 0
    assert api.create("windrush-bakery.test").json()["state"] == "failed"
    r = api.create("quillmate.test")
    assert r.status_code == 202
    e = api.wait("quillmate.test", 15)
    assert e["state"] == "failed" and e["researched_at"] is None and e["spent_units"] == 0
    web.reset()
    assert api.refresh("quillmate.test").status_code == 202
    assert api.wait("quillmate.test")["state"] == "ready"


@pytest.mark.parametrize("methods,providers", [
    (["extract"], ("nimble", "tavily")), (["research"], ("nimble",)),
    (["search"], ("tavily",)), (["extract", "research"], ("nimble", "tavily")),
    (["search"], ("nimble",)), (["search", "extract", "research"], ("tavily",))])
@pytest.mark.parametrize("mode", ["error", "rate_limit", "throttle"])
def test_partial_faults(api, web, methods, providers, mode):
    web.fault(methods, mode, providers)
    api.create("windrush-bakery.test")
    d = api.wait("windrush-bakery.test", 20)
    check_citations(d, web)
    log = web.log()
    assert d["spent_units"] == sum(c["cost"] for c in log) <= 80
    ok = [c for c in log if c["method"] == "search" and c["status"] == 200
          and c["query"] == "windrush-bakery.test"]
    domain_search_possible = not ("search" in methods and mode != "throttle"
                                  and len(providers) == 2)
    if d["state"] == "ready" and domain_search_possible and mode != "rate_limit":
        assert len(ok) == 1, [(c["provider"], c["query"], c["status"]) for c in log]
    assert len(ok) <= 1
    if any(c["status"] < 400 for c in log):
        assert d["state"] == "ready", d["state"]


def test_always_rate_limited(api, web):
    """The mock answers 429, 429, 429, then once normally: refusals stay free, spend matches."""
    web.fault(["search", "extract", "research"], "rate_limit")
    api.create("windrush-bakery.test")
    d = api.wait("windrush-bakery.test", 30)
    check_citations(d, web)
    log = web.log()
    assert d["spent_units"] == sum(c["cost"] for c in log) <= 80
    assert d["state"] == ("ready" if any(c["status"] < 400 for c in log) else "failed")


def test_domain_search_falls_back_to_tavily(api, web):
    domain = "windrush-bakery.test"
    web.fault(["search"], "error", ("nimble",))
    d = api.build(domain)
    assert d["state"] == "ready"
    check_cost(d, web, domain)  # exactly one successful domain search
    tavily = [c for c in web.log() if c["provider"] == "tavily"]
    assert [(c["method"], c["query"], c["status"]) for c in tavily] == [
        ("search", domain, 200)], tavily
    assert tavily[0]["cost"] == PRICES["tavily"][tavily[0]["depth"]], tavily  # any depth, §9 price
    assert d["spent_units"] == sum(c["cost"] for c in web.log())
    nimble_domain = [c["seq"] for c in web.log() if c["provider"] == "nimble"
                     and c["method"] == "search" and c["query"] == domain]
    assert nimble_domain and max(nimble_domain) < tavily[0]["seq"], "Nimble is tried first"
    check_citations(d, web)


def test_tavily_text_is_evidence(api, web):
    """With every other Nimble route refused, what Tavily served is cited as tavily."""
    web.reset("gen")
    web.fault(["search", "extract", "research"], "error", ("nimble",))
    i = [c[0] for c in cases.CASES].index("y_plain")
    domain = cases.domain_for(i, "y_plain")
    d = api.build(domain)
    check_cost(d, web, domain)
    field = d["fields"]["founded_year"]
    assert d["state"] == "ready" and field["value"] == 2014, d
    assert {c["provider"] for c in field["citations"]} == {"tavily"}
    check_citations(d, web)


def test_both_domain_searches_refused(api, web):
    web.fault(["search"], "error")
    d = api.build("windrush-bakery.test")
    assert d["state"] == "ready"  # research still answers
    assert d["spent_units"] == sum(c["cost"] for c in web.log()) <= 80


def test_no_fallback_after_a_lost_nimble_search(api, web):
    """A lost call may have been answered, so another success could be the second."""
    web.drop = {"nimble:search"}
    api.create("windrush-bakery.test")
    d = api.wait("windrush-bakery.test", 60)
    assert web.dropped and all(p == "nimble" for p, _, _ in web.dropped)
    tavily = [c for c in web.log() if c["provider"] == "tavily"]
    assert tavily == [], tavily
    assert d["spent_units"] == sum(c["cost"] for c in web.log()) + dropped_cost(web) <= 80


def test_research_excerpt_cut_from_a_denial(api, web):
    web.reset("gen")
    d = api.build("cutclaim.test")
    assert d["fields"]["funding_total"]["value"] is None, d["fields"]["funding_total"]
    assert d["fields"]["hq_city"]["value"] is None, d["fields"]["hq_city"]


def test_tavily_unused_while_nimble_answers(api, web):
    api.build("windrush-bakery.test")
    assert [c for c in web.log() if c["provider"] == "tavily"] == []


def test_nimble_alone(api, web):
    web.fault(["search", "extract"], "error", ("tavily",))
    d = api.build("windrush-bakery.test")
    assert d["state"] == "ready"
    exp = expected_for("windrush-bakery.test", 0)
    assert d["fields"]["ceo"]["value"] == exp["ceo"]


@pytest.mark.parametrize("seconds", [0.9])
def test_slow_providers_within_ten_seconds(api, web, seconds):
    web.fault(["search", "extract", "research"], "delay", seconds=seconds)
    start = time.time()
    api.create("windrush-bakery.test")
    d = api.wait("windrush-bakery.test", 10)
    assert d["state"] == "ready" and time.time() - start <= 10
    check_cost(d, web, "windrush-bakery.test")


def dropped_cost(web):
    total = 0
    for provider, method, body in web.dropped:
        if method == "research":
            total += 25
        elif method == "extract":
            total += len(body.get("urls") or [body.get("url")]) * (1 if provider == "nimble" else 2)
        else:
            if provider == "nimble":
                depth = "deep" if body.get("full_content") else (
                    "fast" if body.get("search_depth") == "standard" else "lite")
            else:
                depth = "fast" if body.get("search_depth") == "advanced" else "lite"
            total += PRICES[provider][depth]
    return total


@pytest.mark.parametrize("methods", [["search", "extract", "research"], ["extract"],
                                     ["research"], ["search"]])
def test_connection_failures_are_charged(api, web, methods):
    web.drop = set(methods)
    api.create("windrush-bakery.test")
    d = api.wait("windrush-bakery.test", 60)
    answered = sum(c["cost"] for c in web.log())
    assert web.dropped or answered, "no calls made"
    lost = dropped_cost(web)
    detail = (d["spent_units"], answered, lost, [(p, m) for p, m, _ in web.dropped])
    assert d["spent_units"] <= 80, detail
    assert answered + lost <= 80, "attempts (including SDK retries) exceed the budget: %s" % (detail,)
    assert d["spent_units"] == answered + lost, detail
    if len(methods) == 3:
        assert d["state"] == "failed", d


@pytest.mark.parametrize("delay", [None, 0.9])
def test_fifty_builds_at_once(api, web, delay):
    web.reset("gen")
    if delay:
        web.fault(["search", "extract", "research"], "delay", seconds=delay)
    chosen = [(i, cases.domain_for(i, c[0])) for i, c in enumerate(cases.CASES)][:50]
    start = time.time()
    with ThreadPoolExecutor(50) as pool:
        rs = list(pool.map(lambda x: api.create(x[1]), chosen))
    assert all(r.status_code == 202 for r in rs)
    for i, domain in chosen:
        d = api.wait(domain, max(0.1, start + 10 - time.time()))
        assert d["state"] == "ready" and d["spent_units"] <= 80, d
        cid, field, want, _ = cases.CASES[i]
        if isinstance(want, str):
            want = want.replace("{N}", cases.company_name(domain)).replace("{D}", domain)
        assert d["fields"][field]["value"] == want, (cid, d["fields"][field])
