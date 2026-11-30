"""Provider access. Every provider request goes through WebRouter (`web_router`).

`Provider` is what the research pipeline needs: search, extract and a research run, each
raising `Refused` when the provider answers with an error status (no cost) and `Lost`
when its answer does not arrive (timeout or connection failure: full cost).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, Sequence


class Refused(Exception):
    """The provider answered the call with an error status. It costs nothing."""


class Lost(Exception):
    """The call's answer did not arrive (timeout, connection failure). It costs in full."""


@dataclass
class Hit:
    url: str
    title: str
    text: str
    provider: str
    # True when `text` is the page's served text from its start (possibly cut at a
    # length limit), False when it is a snippet of the prose.
    full_text: bool
    # True when `text` is known to be the page's whole served text.
    complete: bool = False


@dataclass
class ResearchCitation:
    field: str
    url: str
    snippet: str


@dataclass
class ResearchAnswer:
    provider: str
    values: dict[str, Any] = field(default_factory=dict)
    citations: list[ResearchCitation] = field(default_factory=list)


class Provider(Protocol):
    name: str

    async def search(self, query: str, depth: str, max_results: int) -> list[Hit]: ...

    async def extract(self, urls: Sequence[str]) -> dict[str, str]: ...

    async def research(self, query: str, fields: Sequence[str],
                       timeout: float) -> ResearchAnswer: ...


# ---------------------------------------------------------------- WebRouter


def _citation_field(path: Any) -> str | None:
    if not isinstance(path, str):
        return None
    name = path[2:] if path.startswith("$.") else path
    return name or None


def _research_schema(fields: Sequence[str]) -> dict:
    kinds = {"founded_year": ["integer", "null"], "funding_total": ["integer", "null"]}
    return {
        "type": "object",
        "properties": {name: {"type": kinds.get(name, ["string", "null"])}
                       for name in fields},
    }


def _classify(exc: BaseException) -> Exception:
    """Refused (an error status: free) or Lost (no answer: charged) for a failed call."""
    import httpx

    try:
        import nimble_python
    except ImportError:  # pragma: no cover
        nimble_python = None
    try:
        from tavily import errors as tavily_errors
    except ImportError:  # pragma: no cover
        tavily_errors = None

    try:
        from web_router import BudgetExceededError, ConfigurationError
        if isinstance(exc, (BudgetExceededError, ConfigurationError)):
            return Refused(str(exc))   # refused before anything was sent: costs nothing
    except ImportError:  # pragma: no cover
        pass

    seen: set[int] = set()
    cause: BaseException | None = exc
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if nimble_python is not None:
            if isinstance(cause, nimble_python.APITimeoutError):
                return Lost(str(exc))
            if isinstance(cause, nimble_python.APIStatusError):
                return Refused(str(exc))
            if isinstance(cause, nimble_python.APIConnectionError):
                return Lost(str(exc))
        if isinstance(cause, httpx.HTTPStatusError):
            return Refused(str(exc))
        if isinstance(cause, (httpx.TimeoutException, TimeoutError, httpx.TransportError)):
            return Lost(str(exc))
        if tavily_errors is not None and isinstance(cause, (
                tavily_errors.UsageLimitExceededError, tavily_errors.BadRequestError,
                tavily_errors.InvalidAPIKeyError, tavily_errors.ForbiddenError)):
            return Refused(str(exc))
        cause = getattr(cause, "original", None) or cause.__cause__ or cause.__context__
    # Unknown failure: count it as charged, which keeps the budget safe.
    return Lost(str(exc))


# Nimble's fast depth answers with at most this many characters of a page's served text.
NIMBLE_FAST_LIMIT = 1500


class WebRouterProvider:
    """nimble through WebRouter, with the SDK's own retries switched off so one call is
    exactly one request, and no automatic provider choice or fallback."""

    name = "nimble"

    def __init__(self, router: Any) -> None:
        self.router = router

    @staticmethod
    def router(call_timeout: float) -> Any:
        import os

        from web_router import AsyncWebRouter

        config: dict[str, Any] = {"nimble": {"max_retries": 0, "timeout": call_timeout}}
        tavily_base = os.environ.get("TAVILY_BASE_URL")
        if tavily_base:
            config["tavily"] = {"api_base_url": tavily_base, "timeout": call_timeout}
        return AsyncWebRouter("nimble", provider_config=config)

    @staticmethod
    def create(call_timeout: float) -> "WebRouterProvider":
        return WebRouterProvider(WebRouterProvider.router(call_timeout))

    async def search(self, query: str, depth: str, max_results: int) -> list[Hit]:
        try:
            response = await self.router.search(query, provider="nimble", search_depth=depth,
                                                max_results=max_results, data_apis=False)
        except Exception as exc:  # noqa: BLE001 - classified below
            raise _classify(exc) from exc
        hits = []
        for result in response.results:
            if not result.url:
                continue
            body = result.content if isinstance(result.content, str) else ""
            if body and depth in ("fast", "deep"):
                # The page's served text from its start, whole at deep depth and at fast
                # depth when it is shorter than the fast limit.
                hits.append(Hit(url=result.url, title=result.title or "", text=body,
                                provider="nimble", full_text=True,
                                complete=depth == "deep" or len(body) < NIMBLE_FAST_LIMIT))
            else:
                # Only a snippet of the prose: never taken as the whole page.
                snippet = body or (result.description if isinstance(result.description, str)
                                   else "")
                hits.append(Hit(url=result.url, title=result.title or "", text=snippet,
                                provider="nimble", full_text=False, complete=False))
        return hits

    async def extract(self, urls: Sequence[str]) -> dict[str, str]:
        from web_router.exceptions_typed import ExtractFailedError

        try:
            response = await self.router.extract(list(urls), provider="nimble",
                                                 format="markdown", data_apis=False)
        except ExtractFailedError as exc:
            # The provider answered, but with no page for any URL: not refused.
            if getattr(exc, "call_errors", None):
                raise _classify(exc) from exc
            return {}
        except Exception as exc:  # noqa: BLE001
            if _no_page(exc):
                return {}
            raise _classify(exc) from exc
        return {doc.url: doc.content for doc in response.documents
                if doc.url and isinstance(doc.content, str)}

    async def research(self, query: str, fields: Sequence[str],
                       timeout: float) -> ResearchAnswer:
        """Start a research run, then collect it. Raises Refused only when the run was
        never started; any failure after it started is Lost (its 25 units are due)."""
        try:
            job = await self.router.submit_research(query, provider="nimble",
                                                    output_schema=_research_schema(fields))
        except Exception as exc:  # noqa: BLE001
            raise _classify(exc) from exc
        try:
            response = await job.aresult(timeout=timeout)
        except Exception as exc:  # noqa: BLE001
            raise Lost(str(exc)) from exc
        values = response.structured if isinstance(response.structured, dict) else {}
        citations = []
        for cite in response.citations or []:
            name = _citation_field(getattr(cite, "field", None))
            if name is None or not getattr(cite, "url", None):
                continue
            excerpts = list((getattr(cite, "extra", None) or {}).get("excerpts") or [])
            if not excerpts and getattr(cite, "snippet", None):
                excerpts = [cite.snippet]
            for excerpt in excerpts:
                if isinstance(excerpt, str) and excerpt.strip():
                    citations.append(ResearchCitation(field=name, url=cite.url, snippet=excerpt))
        return ResearchAnswer(provider="nimble", values=dict(values), citations=citations)


class TavilySearch:
    """Tavily search through WebRouter, used only when Nimble refuses the domain search."""

    name = "tavily"

    def __init__(self, router: Any) -> None:
        self.router = router

    @staticmethod
    def available() -> bool:
        import os

        return bool(os.environ.get("TAVILY_API_KEY")) and bool(os.environ.get("TAVILY_BASE_URL"))

    async def search(self, query: str, depth: str, max_results: int) -> list[Hit]:
        try:
            response = await self.router.search(query, provider="tavily", search_depth=depth,
                                                max_results=max_results, data_apis=False)
        except Exception as exc:  # noqa: BLE001
            raise _classify(exc) from exc
        hits = []
        for result in response.results:
            text = result.content or ""
            if not result.url or not isinstance(text, str) or not text:
                continue
            # lite and fast carry a snippet of the prose; deep adds the whole served text.
            whole = depth == "deep" and text != (result.description or "")
            hits.append(Hit(url=result.url, title=result.title or "", text=text,
                            provider="tavily", full_text=whole, complete=whole))
        return hits


def _no_page(exc: BaseException) -> bool:
    """A ProviderError that reports the target page's own failure, not an HTTP refusal."""
    return getattr(exc, "kind", None) == "target"
