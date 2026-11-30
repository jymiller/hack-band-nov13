"""The research pipeline of a build (§1, §4 evidence, §8 builds, §9 cost).

A build, within an 80-unit budget:

1. starts one nimble research run (25 units) whose query names the company by its domain
   and whose output schema has the six field names as properties;
2. makes exactly one successful search whose query is exactly the normalised domain, and
   a few other searches whose queries name the company (domain plus a field keyword);
3. extracts the full text of every page a search returned whose text it does not already
   have in full (a fast result of 1500 characters may have been cut);
4. finds every prose sentence that supports a value (Appendix A, `support.py`), and every
   research claim whose citation supports the claimed value;
5. decides each field from that evidence.

Budget: before every provider call the build reserves the call's full cost and makes the
call only when the reservation keeps it at or under 80. A call the provider refuses with
an error status costs nothing: its reservation is released. A call that times out or whose
connection fails costs its units, like a call that succeeds. The cost is charged to the
dossier (spent_units) when the call's outcome is known.

Choosing among values: when the evidence supports several values for a field, the value
supported by the most distinct URLs wins, then the one with the most excerpts, then the
smallest value in a fixed order (numbers by size, strings by code point). Only excerpts
that support the chosen value are cited.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from urllib.parse import urlparse
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from . import support
from .builds import BuildContext, BuildResult
from .providers import (Hit, Lost, Provider, Refused, ResearchAnswer, TavilySearch,
                        WebRouterProvider)
from .state import Citation, FieldValue

log = logging.getLogger(__name__)

BUDGET = 80
SEARCH_COST = {"lite": 1, "fast": 5, "deep": 15}
TAVILY_SEARCH_COST = {"lite": 8, "fast": 16, "deep": 16}
# Deep: each result carries the page's whole served text (raw_content), so the Tavily
# domain search needs no extract and nothing of its text is cut away.
TAVILY_DEPTH = "deep"
EXTRACT_COST_PER_URL = 1
RESEARCH_COST = 25
SEARCH_DEPTH = "fast"
MAX_RESULTS = 10
# Other searches: the domain plus a keyword for each field, so the query names the company
# and the domain ranks the company's own pages first.
FIELD_KEYWORDS = ("CEO chief executive", "headquarters based in", "founded",
                  "employees headcount", "funding raised", "legal name registered")
_LONE_SURROGATE = re.compile("[\ud800-\udfff]")
REFUSED_RETRY_DELAY = 1.1   # a provider refuses a repeat within a second of a 429
MAX_ATTEMPTS = 4


@dataclass
class Timing:
    call_timeout: float        # give up waiting for one call after this long
    research_timeout: float    # the research run (start, poll, collect)
    deadline: float            # stop starting calls this long after the build began
    hard_end: float            # every call is abandoned by then, so the build ends

    @staticmethod
    def for_provider(live: bool) -> "Timing":
        if live:
            # §8 live: never give up on a call waiting under 30 s, keep gathering for at
            # least 120 s, end within 300 s. A call started before the 240 s deadline
            # still has at least 45 s before the 285 s hard end.
            return Timing(call_timeout=60.0, research_timeout=240.0, deadline=240.0,
                          hard_end=285.0)
        # Other endpoints (the mock web): calls that answer within a second finish a
        # build in a few seconds, and slower providers are not cut off early -- the 10 s
        # bound of §8 is not a deadline for them. The mock may delay an answer by up to
        # 10 s, so a call is never abandoned while its answer is still coming.
        return Timing(call_timeout=15.0, research_timeout=60.0, deadline=60.0, hard_end=90.0)


@dataclass
class Evidence:
    field: str
    value: Any
    url: str
    excerpt: str
    provider: str


@dataclass
class _Page:
    url: str
    text: str
    provider: str
    complete: bool      # text is the page's whole served text
    has_header: bool    # text starts where the served text starts (header lines first)


class _Run:
    def __init__(self, ctx: BuildContext, provider: Provider, timing: Timing,
                 fallback: Provider | None = None) -> None:
        self.ctx = ctx
        self.provider = provider
        self.fallback = fallback
        self.timing = timing
        # Outcome of the attempts at the domain search: whether one was answered, and
        # whether one went unanswered (lost) so the provider may have answered it.
        self.domain_answered = False
        self.domain_lost = False
        self.reserved = 0
        self.succeeded = False
        self.started = time.monotonic()

    # ---- budgeted calls ----

    def _time_left(self) -> float:
        return self.timing.deadline - (time.monotonic() - self.started)

    async def call(self, cost: int, fn: Callable[[], Awaitable[Any]], *,
                   timeout: float, retry_lost: bool = False,
                   on_lost: Callable[[], None] | None = None) -> Any | None:
        """Make one provider call within budget; None when skipped, refused or lost."""
        for attempt in range(MAX_ATTEMPTS):
            if not self.ctx.is_current() or self._time_left() <= 0:
                return None
            if self.reserved + cost > BUDGET:
                return None
            remaining = self.timing.hard_end - (time.monotonic() - self.started)
            if remaining <= 0:
                return None
            self.reserved += cost
            try:
                result = await asyncio.wait_for(fn(), timeout=min(timeout, remaining))
            except Refused:
                self.reserved -= cost
                if attempt + 1 < MAX_ATTEMPTS and self._time_left() > REFUSED_RETRY_DELAY:
                    await asyncio.sleep(REFUSED_RETRY_DELAY)
                    continue
                return None
            except (Lost, asyncio.TimeoutError):
                # Charged in full. Only the domain search is tried again, because the build
                # needs one search for the domain that the provider answers; other calls
                # are not repeated.
                self.ctx.charge(cost)
                if on_lost is not None:
                    on_lost()
                if retry_lost and attempt + 1 < MAX_ATTEMPTS:
                    continue
                return None
            self.ctx.charge(cost)
            self.succeeded = True
            return result
        return None

    # ---- steps ----

    async def search(self, query: str) -> list[Hit]:
        hits = await self.call(
            SEARCH_COST[SEARCH_DEPTH],
            lambda: self.provider.search(query, depth=SEARCH_DEPTH, max_results=MAX_RESULTS),
            timeout=self.timing.call_timeout)
        return hits or []

    async def domain_search(self) -> list[Hit]:
        """The one search whose query is exactly the domain. Nimble first, retried while
        it refuses; when every Nimble attempt was refused (none can have been answered),
        Tavily, if configured, gets the same query."""
        domain = self.ctx.domain

        def lost() -> None:
            self.domain_lost = True

        hits = await self.call(
            SEARCH_COST[SEARCH_DEPTH],
            lambda: self.provider.search(domain, depth=SEARCH_DEPTH, max_results=MAX_RESULTS),
            timeout=self.timing.call_timeout, retry_lost=True, on_lost=lost)
        if hits is not None:
            self.domain_answered = True
            return hits
        if self.fallback is None or self.domain_lost:
            return []
        hits = await self.call(
            TAVILY_SEARCH_COST[TAVILY_DEPTH],
            lambda: self.fallback.search(domain, depth=TAVILY_DEPTH, max_results=MAX_RESULTS),
            timeout=self.timing.call_timeout, retry_lost=False, on_lost=lost)
        if hits is not None:
            self.domain_answered = True
        return hits or []

    async def extract(self, url: str) -> str | None:
        texts = await self.call(EXTRACT_COST_PER_URL, lambda: self.provider.extract([url]),
                                timeout=self.timing.call_timeout)
        if not texts:
            return None
        return texts.get(url)

    async def research(self) -> ResearchAnswer | None:
        domain = self.ctx.domain
        query = (f"Company profile of {domain}: its legal name, headquarters city, chief "
                 f"executive, founding year, headcount range and total equity funding.")
        return await self.call(
            RESEARCH_COST,
            lambda: self.provider.research(query, support.FIELDS,
                                           timeout=self.timing.research_timeout),
            timeout=self.timing.research_timeout + self.timing.call_timeout)

    async def run(self) -> BuildResult:
        domain = self.ctx.domain
        # Reserve in this order: the research run, the domain search, then the others.
        research_task = asyncio.ensure_future(self.research())
        await asyncio.sleep(0)
        domain_task = asyncio.ensure_future(self.domain_search())
        await asyncio.sleep(0)
        other_tasks = []
        for keyword in FIELD_KEYWORDS:
            other_tasks.append(asyncio.ensure_future(self.search(f"{domain} {keyword}")))
            await asyncio.sleep(0)
        try:
            result_lists = [await domain_task] + [await t for t in other_tasks]
            pages = self._merge(result_lists)
            answer = await research_task
            cited = await self._complete(pages, answer)
        finally:
            for task in [research_task, domain_task, *other_tasks]:
                if not task.done():
                    task.cancel()
        evidence = self._page_evidence(pages) + self._research_evidence(answer, pages, cited)
        # Text holding a lone UTF-16 surrogate is not Unicode: it could not be exported and
        # imported again (the body parser refuses it), so it is never stored.
        evidence = [e for e in evidence
                    if not _LONE_SURROGATE.search(e.url + e.excerpt + str(e.value))]
        return BuildResult(succeeded=self.succeeded, fields=decide(evidence))

    def _merge(self, result_lists: list[list[Hit]]) -> list[_Page]:
        pages: dict[str, _Page] = {}
        for hits in result_lists:
            for hit in hits:
                complete = hit.complete
                seen = pages.get(hit.url)
                if seen is None or (complete and not seen.complete):
                    pages[hit.url] = _Page(hit.url, hit.text, hit.provider, complete,
                                           hit.full_text)
        return list(pages.values())

    async def _complete(self, pages: list[_Page],
                        answer: ResearchAnswer | None) -> dict[str, str]:
        """Extract, within budget, every page a search returned whose whole text the
        build does not have, then every page a research claim cites that the build has
        not gathered (to check the claim's excerpt against it). Returns the texts of
        those cited pages by URL."""
        todo = [p for p in pages if not p.complete]
        have = {p.url for p in pages}
        cited_urls: list[str] = []
        for c in (answer.citations if answer else []):
            if c.url not in have and c.url not in cited_urls:
                cited_urls.append(c.url)
        texts = await asyncio.gather(*(self.extract(p.url) for p in todo),
                                     *(self.extract(u) for u in cited_urls))
        for page, text in zip(todo, texts[:len(todo)]):
            if text is not None:
                page.text = text
                page.provider = self.provider.name
                page.complete = True
                page.has_header = True
        return {u: t for u, t in zip(cited_urls, texts[len(todo):]) if t is not None}

    def _page_evidence(self, pages: list[_Page]) -> list[Evidence]:
        out = []
        for page in pages:
            text = page.text
            if not page.complete:
                # The text may stop mid-sentence: keep only whole lines.
                cut = max(text.rfind("\n"), 0)
                text = text[:cut]
            for claim in support.find_claims(text, self.ctx.domain,
                                             has_header=page.has_header):
                out.append(Evidence(claim.field, claim.value, page.url, claim.excerpt,
                                    page.provider))
        return out

    def _research_evidence(self, answer: ResearchAnswer | None, pages: list[_Page],
                           cited_texts: dict[str, str]) -> list[Evidence]:
        """Research claims whose own excerpt supports the claimed value. When the build
        has the cited page's whole text, the excerpt must also be one whole prose
        sentence of that page: a header line, or a fragment cut from a longer sentence
        (which could drop a negation), is not a citation."""
        if answer is None:
            return []
        whole = {p.url: p.text for p in pages if p.complete}
        whole.update(cited_texts)
        sentences: dict[str, set[str]] = {}
        out = []
        for cited in answer.citations:
            if cited.field not in support.FIELDS:
                continue
            claimed = normalise_claim(cited.field, answer.values.get(cited.field))
            if claimed is None:
                continue
            excerpt = support.collapse_ws(cited.snippet).strip()
            if not (1 <= len(excerpt) <= 500):
                continue
            if not support.supports(cited.field, excerpt, claimed, self.ctx.domain):
                continue
            if cited.url in whole:
                if cited.url not in sentences:
                    prose = support.split_page(whole[cited.url])[1]
                    sentences[cited.url] = {support.collapse_ws(x)
                                            for x in support.prose_sentences(prose)}
                if excerpt not in sentences[cited.url]:
                    continue
            out.append(Evidence(cited.field, claimed, cited.url, excerpt, answer.provider))
        return out


def normalise_claim(field_name: str, value: Any) -> Any | None:
    """A research answer's claimed value in the API's form, or None."""
    if value is None or isinstance(value, bool):
        return None
    if field_name in ("founded_year", "funding_total"):
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, str) and value.strip().isdigit():
            return int(value.strip())
        return None
    if field_name == "headcount_range":
        if isinstance(value, int) and value >= 1:
            return support.headcount_range(value)
        if isinstance(value, str):
            text = value.strip()
            labels = {label for _, _, label in support.HEADCOUNT_RANGES} | {"10001+"}
            if text in labels:
                return text
            if text.replace(",", "").isdigit() and int(text.replace(",", "")) >= 1:
                return support.headcount_range(int(text.replace(",", "")))
        return None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _value_order(value: Any) -> tuple:
    if isinstance(value, int):
        return (0, value, "")
    return (1, 0, str(value))


MAX_CITATIONS = 10


def decide(evidence: list[Evidence]) -> dict[str, FieldValue]:
    """Pick one value per field, deterministically, and cite only its support."""
    fields: dict[str, FieldValue] = {}
    for name in support.FIELDS:
        by_value: dict[str, list[Evidence]] = {}
        for ev in evidence:
            if ev.field == name:
                by_value.setdefault(json.dumps(ev.value), []).append(ev)
        if not by_value:
            continue

        def rank(items: list[Evidence]) -> tuple:
            urls = {e.url for e in items}
            return (-len(urls), -len(items), _value_order(items[0].value))

        best = min(by_value.values(), key=rank)
        citations: list[Citation] = []
        seen: set[tuple[str, str]] = set()
        for ev in best:
            key = (ev.url, ev.excerpt)
            if key in seen:
                continue
            seen.add(key)
            citations.append(Citation(url=ev.url, excerpt=ev.excerpt, provider=ev.provider))
            if len(citations) >= MAX_CITATIONS:
                break
        fields[name] = FieldValue(value=best[0].value, citations=citations)
    return fields


def is_live(base_url: str | None) -> bool:
    """The live Nimble endpoint: NIMBLE_BASE_URL unset, or its host sdk.nimbleway.com."""
    if base_url is None:
        return True
    return (urlparse(base_url).hostname or "").lower() == "sdk.nimbleway.com"


class WebResearcher:
    """The researcher a real build uses: nimble through WebRouter."""

    def __init__(self, live: bool | None = None) -> None:
        if live is None:
            live = is_live(os.environ.get("NIMBLE_BASE_URL"))
        self.timing = Timing.for_provider(live)
        self._provider: Provider | None = None
        self._fallback: Provider | None = None

    def provider(self) -> Provider:
        if self._provider is None:
            router = WebRouterProvider.router(self.timing.call_timeout)
            self._provider = WebRouterProvider(router)
            self._fallback = TavilySearch(router) if TavilySearch.available() else None
        return self._provider

    async def research(self, ctx: BuildContext) -> BuildResult:
        if not ctx.is_current():
            return BuildResult(succeeded=False)
        try:
            provider = self.provider()
        except Exception:  # noqa: BLE001 - e.g. no key configured: nothing was sent
            log.exception("cannot create the nimble provider")
            return BuildResult(succeeded=False)
        return await _Run(ctx, provider, self.timing, self._fallback).run()
