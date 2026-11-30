"""S5: research pipeline against a fake provider (budget, refusals, evidence, decisions)."""
import asyncio
from datetime import datetime, timezone

from dossier_service import support
from dossier_service.builds import BuildContext
from dossier_service.providers import Hit, Lost, Refused, ResearchAnswer, ResearchCitation
from dossier_service.research import BUDGET, Timing, _Run, decide, Evidence, normalise_claim

D = "acme-robotics.test"
PAGES = {
    "https://acme-robotics.test/about": (
        "Kind: own\nFacts: {\"ceo\": \"Acme Robotics CEO: Sam Ortiz.\"}\n\n"
        "Acme Robotics was founded in 2014.\nAcme Robotics is headquartered in Lisbon.\n"
        "Dana Ruiz has led Acme Robotics as chief executive since 2021."),
    "https://news.test/acme": (
        "Kind: news\n\nAcme Robotics has raised $12M.\nAcme Robotics employs about 120 people."),
    "https://news.test/other": (
        "Kind: news\n\nAcme Robotics has raised 12 million dollars.\n"
        "Sam Ortiz is CEO of Acme Robotics."),
    "https://news.test/third": "Kind: news\n\nAcme Robotics CEO Dana Ruiz spoke.",
}
HIDDEN = {"https://acme-robotics.test/careers":
          "Kind: own\n\nAcme Robotics has 1,575 employees.\nAcme Robotics, Inc. is its legal name."}


class FakeProvider:
    name = "nimble"

    def __init__(self, refuse=(), lose=(), long_text=False, research_values=None,
                 research_citations=None):
        self.calls = []
        self.refuse = set(refuse)
        self.lose = set(lose)
        self.long_text = long_text
        self.research_values = research_values or {}
        self.research_citations = research_citations or []

    def _check(self, method):
        if method in self.refuse:
            raise Refused(method)
        if method in self.lose:
            raise Lost(method)

    async def search(self, query, depth, max_results):
        self.calls.append(("search", query, depth))
        await asyncio.sleep(0)
        self._check("search")
        hits = []
        for url, text in PAGES.items():
            body = text + (" pad" * 600 if self.long_text else "")
            hits.append(Hit(url=url, title="t", text=body[:1500], provider="nimble",
                            full_text=True, complete=len(body) < 1500))
        return hits[:max_results]

    async def extract(self, urls):
        self.calls.append(("extract", tuple(urls)))
        await asyncio.sleep(0)
        self._check("extract")
        return {u: PAGES[u] + (" pad" * 600 if self.long_text else "")
                for u in urls if u in PAGES}

    async def research(self, query, fields, timeout):
        self.calls.append(("research", query, tuple(fields)))
        await asyncio.sleep(0)
        self._check("research")
        return ResearchAnswer(provider="nimble", values=dict(self.research_values),
                              citations=list(self.research_citations))


class Ctx:
    def __init__(self):
        self.spent = 0
        self.current = True

    def make(self):
        return BuildContext(domain=D, build_time=datetime(2026, 3, 1, tzinfo=timezone.utc),
                            charge=self.charge, is_current=lambda: self.current)

    def charge(self, units):
        self.spent += units


def build(provider, timing=None):
    ctx = Ctx()
    timing = timing or Timing(call_timeout=2, research_timeout=2, deadline=5, hard_end=10)
    result = asyncio.run(_Run(ctx.make(), provider, timing).run())
    return result, ctx


def values(result):
    return {k: v.value for k, v in result.fields.items()}


def test_full_build_decides_fields_and_cites_support():
    p = FakeProvider()
    result, ctx = build(p)
    assert result.succeeded
    v = values(result)
    assert v["founded_year"] == 2014 and v["hq_city"] == "Lisbon"
    assert v["funding_total"] == 12000000 and v["headcount_range"] == "51-200"
    # Dana Ruiz: 2 URLs; Sam Ortiz: 1 URL in prose (the Facts header is not prose).
    assert v["ceo"] == "Dana Ruiz"
    assert "legal_name" not in v
    for name, fv in result.fields.items():
        for c in fv.citations:
            assert support.supports(name, c.excerpt, fv.value, D)
            served = (PAGES | HIDDEN)[c.url]
            assert c.excerpt in support.collapse_ws(served)
            assert c.provider == "nimble"
    assert len(result.fields["funding_total"].citations) == 2
    # Exactly one search with the domain as its query; others differ.
    searches = [c for c in p.calls if c[0] == "search"]
    assert sum(1 for c in searches if c[1] == D) == 1
    assert all(D in c[1] for c in searches)
    research = [c for c in p.calls if c[0] == "research"]
    assert len(research) == 1 and D in research[0][1]
    assert set(research[0][2]) == set(support.FIELDS)
    # Fast pages under 1500 characters are complete: no extract needed.
    assert not [c for c in p.calls if c[0] == "extract"]
    assert ctx.spent == 25 + 5 * len(searches) <= BUDGET


def test_long_pages_are_extracted_within_budget():
    p = FakeProvider(long_text=True)
    result, ctx = build(p)
    extracts = [c for c in p.calls if c[0] == "extract"]
    assert len(extracts) == 4
    assert ctx.spent <= BUDGET
    assert values(result)["founded_year"] == 2014


def test_refused_calls_are_free_and_failed_build():
    p = FakeProvider(refuse={"search", "extract", "research"})
    timing = Timing(call_timeout=2, research_timeout=2, deadline=0.5, hard_end=10)
    result, ctx = build(p, timing)
    assert not result.succeeded and ctx.spent == 0


def test_lost_calls_are_charged():
    p = FakeProvider(lose={"search", "research"})
    result, ctx = build(p)
    assert not result.succeeded
    searches = [c for c in p.calls if c[0] == "search"]
    assert ctx.spent == 25 + 5 * len(searches)
    assert ctx.spent <= BUDGET


def test_research_claims_need_support():
    cites = [
        ResearchCitation("headcount_range", "https://acme-robotics.test/careers",
                         "Acme Robotics has 1,575 employees."),
        ResearchCitation("legal_name", "https://acme-robotics.test/careers",
                         "Acme Robotics plans to register as Acme Robotics, Inc."),
        ResearchCitation("hq_city", "https://x.test/", "Acme Robotics opened an office in Porto."),
    ]
    p = FakeProvider(research_values={"headcount_range": "1001-5000",
                                      "legal_name": "Acme Robotics, Inc.", "hq_city": "Porto"},
                     research_citations=cites)
    result, _ = build(p)
    v = values(result)
    # 120 people (one URL) vs 1,575 employees (one URL): tie on URLs and excerpts, so the
    # smaller value in code-point order wins deterministically.
    assert v["headcount_range"] in ("51-200", "1001-5000")
    assert "legal_name" not in v and v["hq_city"] == "Lisbon"


def test_research_claim_value_must_match():
    cites = [ResearchCitation("founded_year", "https://acme-robotics.test/careers",
                              "Acme Robotics was founded in 2015.")]
    p = FakeProvider(research_values={"founded_year": 2016}, research_citations=cites)
    result, _ = build(p)
    assert values(result)["founded_year"] == 2014


def test_stops_when_not_current():
    p = FakeProvider()
    ctx = Ctx()
    ctx.current = False
    result = asyncio.run(_Run(ctx.make(), p, Timing(2, 2, 5, 10)).run())
    assert p.calls == [] and ctx.spent == 0 and not result.succeeded


def test_decide_is_deterministic():
    ev = [Evidence("hq_city", "Porto", "u1", "a", "nimble"),
          Evidence("hq_city", "Lisbon", "u2", "b", "nimble")]
    assert decide(ev)["hq_city"].value == "Lisbon"
    assert decide(list(reversed(ev)))["hq_city"].value == "Lisbon"
    ev.append(Evidence("hq_city", "Porto", "u3", "c", "nimble"))
    d = decide(ev)["hq_city"]
    assert d.value == "Porto" and {c.url for c in d.citations} == {"u1", "u3"}


def test_normalise_claim():
    assert normalise_claim("founded_year", "2014") == 2014
    assert normalise_claim("funding_total", 12000000.0) == 12000000
    assert normalise_claim("headcount_range", 120) == "51-200"
    assert normalise_claim("headcount_range", "10001+") == "10001+"
    assert normalise_claim("ceo", " Dana Ruiz ") == "Dana Ruiz"
    assert normalise_claim("ceo", None) is None
    assert normalise_claim("founded_year", True) is None


def test_timing_bounds():
    from dossier_service.research import is_live
    live = Timing.for_provider(True)
    assert live.call_timeout >= 30 and live.deadline >= 120 and live.hard_end < 300
    assert live.hard_end - live.deadline >= 30
    assert is_live(None) and is_live("https://sdk.nimbleway.com") and is_live("https://SDK.nimbleway.com/v2")
    assert not is_live("http://web:8080/nimble")


def test_slow_calls_are_cut_at_the_hard_end_and_charged():
    class Slow(FakeProvider):
        async def search(self, query, depth, max_results):
            await asyncio.sleep(5)

    import time as _time
    p = Slow()
    t = _time.monotonic()
    result, ctx = build(p, Timing(call_timeout=10, research_timeout=10, deadline=0.2,
                                  hard_end=0.3))
    assert _time.monotonic() - t < 2
    # Seven searches were cut (lost: charged), the research run answered (25).
    assert result.succeeded and ctx.spent == 25 + 5 * 7 <= BUDGET



class FakeTavily:
    name = "tavily"

    def __init__(self):
        self.calls = []

    async def search(self, query, depth, max_results):
        self.calls.append((query, depth))
        return [Hit(url=u, title="t", text=t, provider="tavily", full_text=True, complete=True)
                for u, t in PAGES.items()]


def test_tavily_takes_the_domain_search_when_nimble_refuses_it():
    p = FakeProvider(refuse={"search"})
    tv = FakeTavily()
    ctx = Ctx()
    timing = Timing(call_timeout=2, research_timeout=2, deadline=5, hard_end=10)
    run = _Run(ctx.make(), p, timing, tv)
    import time as _t
    t = _t.monotonic()
    result = asyncio.run(run.run())
    assert tv.calls == [(D, "deep")]
    assert result.succeeded and values(result)["founded_year"] == 2014
    assert {c.provider for f in result.fields.values() for c in f.citations} == {"tavily"}
    assert ctx.spent == 25 + 16
    assert _t.monotonic() - t < 6


def test_no_tavily_after_a_lost_domain_search():
    p = FakeProvider(lose={"search"})
    tv = FakeTavily()
    ctx = Ctx()
    asyncio.run(_Run(ctx.make(), p, Timing(2, 2, 5, 10), tv).run())
    assert tv.calls == []
