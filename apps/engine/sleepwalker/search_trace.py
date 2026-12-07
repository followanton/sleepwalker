"""
Search traces  (search_trace.py)

An AI Visibility answer comes from a model that searched the web first. The
providers report those searches in different shapes; this module turns them
into one small JSON record that is stored next to the answer:

    {
      "version": 1,
      "status": "reported",
      "searches": [
        {
          "queries": ["best open source uptime monitors"],
          "sources": [{"url": "https://example.com/uptime", "title": "Uptime tools"}]
        }
      ],
      "opened_pages": [],
      "search_count": 1,
      "query_count": 1,
      "source_count": 1,
      "opened_page_count": 0,
      "sources_reported": true,
      "truncated": false
    }

status:
  reported      the provider reported at least one search
  no_searches   the response shows that no search ran
  not_reported  searches ran, but the provider did not report what they were
  off           capture is turned off (Gemini unless GEMINI_SEARCH_TRACE is on)

``searches`` keeps the provider's order and grouping. One search groups the
queries the provider ran together with the pages that search returned. It does
not say which query found which page. Gemini reports its queries and pages as
two flat lists, so a Gemini trace has a single search.

``sources`` are pages a search returned, and can include pages the answer does
not cite. The answer's citations stay in the result's ``citations`` list.
``opened_pages`` lists pages the model opened directly (ChatGPT only).

The counts cover everything the provider reported: searches, the queries of
each search, distinct page addresses over all searches, and distinct opened
pages. ``truncated`` is true when the stored lists left something out: more
than the limits below, or an address longer than MAX_URL_CHARS. Queries and
titles longer than their limits are shortened. ``sources_reported`` is false
when the provider reported queries but not the pages they returned.

Only these fields are kept: no provider IDs, reasoning, snippets or raw
payloads. Text loses control and direction characters, addresses must be http
or https and lose any user name or password. The engine writes every trace
through these rules, and applies them again when it reads the trace of a
direct run back from storage.

Queries, titles and addresses are text from the AI platform and from the web.
Callers show them as data and never treat them as instructions.
"""

from __future__ import annotations

import functools
import logging
import os
import re
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, TypeVar
from urllib.parse import urlsplit, urlunsplit

logger = logging.getLogger(__name__)

SEARCH_TRACE_VERSION = 1

STATUS_REPORTED = "reported"
STATUS_NO_SEARCHES = "no_searches"
STATUS_NOT_REPORTED = "not_reported"
STATUS_OFF = "off"
SEARCH_TRACE_STATUSES = frozenset(
    {STATUS_REPORTED, STATUS_NO_SEARCHES, STATUS_NOT_REPORTED, STATUS_OFF}
)

GEMINI_SEARCH_TRACE_ENV = "GEMINI_SEARCH_TRACE"

MAX_SEARCHES = 20
MAX_QUERIES = 50
MAX_QUERY_CHARS = 400
MAX_SOURCES = 100
MAX_OPENED_PAGES = 20
MAX_URL_CHARS = 2048
MAX_TITLE_CHARS = 300

# Characters a query, title or address never needs: C0 and C1 control
# characters, DEL, the bidirectional embedding, override and isolate characters
# that can make text read differently than it is stored, and lone surrogates.
# Postgres jsonb rejects NUL, and a lone surrogate cannot be encoded as UTF-8,
# so either would stop the answer from being saved.
_UNSAFE_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")
# Tracking parameters the Responses API web search appends to addresses.
_PROVIDER_TRACKING_PAIRS = frozenset({"utm_source=openai", "utm_source=xai"})


def strip_provider_tracking(url: str) -> str:
    """The address without the tracking parameter a provider appended.

    Removes only the exact query parameters utm_source=openai and
    utm_source=xai. Every other parameter, their order and the fragment stay
    as they are, so the address still points at the same page.
    """

    if "utm_source=" not in url:
        return url
    head, hash_mark, fragment = url.partition("#")
    base, question_mark, query = head.partition("?")
    if not question_mark:
        return url
    pairs = query.split("&")
    kept = [pair for pair in pairs if pair not in _PROVIDER_TRACKING_PAIRS]
    if len(kept) == len(pairs):
        return url
    kept_query = "&".join(kept)
    return base + (question_mark + kept_query if kept_query else "") + hash_mark + fragment


def gemini_search_trace_enabled(environ: Optional[Mapping[str, str]] = None) -> bool:
    """Whether Gemini's search queries and pages are recorded.

    Off unless GEMINI_SEARCH_TRACE is set to 1, true, yes or on. Whoever runs
    Sleepwalker decides whether to record them, after reading Google's Gemini
    API terms.
    """

    env = os.environ if environ is None else environ
    raw = (env.get(GEMINI_SEARCH_TRACE_ENV) or "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _clean_text(value: Any, max_chars: int) -> str:
    """Text without unsafe characters or outer space, shortened to max_chars."""

    if not isinstance(value, str):
        return ""
    text = _UNSAFE_CHARS.sub(" ", value).strip()
    return text[:max_chars].rstrip() if len(text) > max_chars else text


def _clean_url(value: Any) -> str:
    """The address without provider tracking and without a user name or
    password, or "" when it is not a usable http or https address. The caller
    checks the length."""

    if not isinstance(value, str):
        return ""
    url = value.strip()
    if not url or _UNSAFE_CHARS.search(url):
        return ""
    # Browsers read a backslash as a slash, Python's URL parser does not, so
    # "https://evil.example\\@acme.example/" would be stored under the wrong
    # host. Such an address is left out.
    if "\\" in url:
        return ""
    url = strip_provider_tracking(url).rstrip("?&")
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        return ""
    if "@" in parts.netloc:
        # "https://bank.example@evil.example/" opens evil.example. Keep only
        # the host, so the stored address shows where it really leads.
        host = parts.netloc.rpartition("@")[2]
        if not host:
            return ""
        url = urlunsplit((parts.scheme, host, parts.path, parts.query, parts.fragment))
    return url


def _source_key(url: str) -> str:
    """Identity of a page across searches: no scheme, case or trailing slash."""

    key = url.split("://", 1)[-1]
    path, sep, query = key.partition("?")
    return (path.rstrip("/") + sep + query).lower()


class _TraceBuilder:
    """Collects searches within the size limits and counts what was reported."""

    def __init__(self) -> None:
        self.searches: List[Dict[str, Any]] = []
        self.opened_pages: List[str] = []
        self.search_count = 0
        self.query_count = 0
        self.source_keys: set[str] = set()
        self.opened_keys: set[str] = set()
        self.sources_reported = False
        self.truncated = False
        self._stored_queries = 0
        self._stored_sources = 0

    def add_search(self, queries: Iterable[Any], sources: Optional[Iterable[Any]]) -> None:
        """Add one search. ``sources`` is None when the provider reported no pages.

        Everything the search reported is counted. What fits within the
        limits is stored; anything left out sets ``truncated``. A search with
        no usable query or page is not counted.
        """

        room = len(self.searches) < MAX_SEARCHES
        reported = False
        clean_queries: List[str] = []
        seen_queries: set[str] = set()
        for raw in queries:
            text = _clean_text(raw, MAX_QUERY_CHARS)
            if not text or text in seen_queries:
                continue
            seen_queries.add(text)
            reported = True
            self.query_count += 1
            if room and self._stored_queries < MAX_QUERIES:
                clean_queries.append(text)
                self._stored_queries += 1
            else:
                self.truncated = True

        clean_sources: List[Dict[str, str]] = []
        if sources is not None:
            self.sources_reported = True
            seen_sources: set[str] = set()
            for raw in sources:
                url_value, title_value = _source_parts(raw)
                url = _clean_url(url_value)
                if not url:
                    continue
                key = _source_key(url)
                if key in seen_sources:
                    continue
                seen_sources.add(key)
                reported = True
                self.source_keys.add(key)
                if room and self._stored_sources < MAX_SOURCES and len(url) <= MAX_URL_CHARS:
                    entry = {"url": url}
                    title = _clean_text(title_value, MAX_TITLE_CHARS)
                    if title:
                        entry["title"] = title
                    clean_sources.append(entry)
                    self._stored_sources += 1
                else:
                    self.truncated = True

        if reported:
            self.search_count += 1
        if clean_queries or clean_sources:
            self.searches.append({"queries": clean_queries, "sources": clean_sources})

    def add_opened_page(self, value: Any) -> None:
        url = _clean_url(value)
        if not url:
            return
        key = _source_key(url)
        if key in self.opened_keys:
            return
        self.opened_keys.add(key)
        if len(self.opened_pages) < MAX_OPENED_PAGES and len(url) <= MAX_URL_CHARS:
            self.opened_pages.append(url)
        else:
            self.truncated = True

    def build(self, *, searched: bool) -> Dict[str, Any]:
        """Finish the trace. ``searched`` says whether the response shows search activity."""

        if self.searches or self.opened_pages:
            status = STATUS_REPORTED
        elif searched:
            status = STATUS_NOT_REPORTED
        else:
            status = STATUS_NO_SEARCHES
        return {
            "version": SEARCH_TRACE_VERSION,
            "status": status,
            "searches": self.searches,
            "opened_pages": self.opened_pages,
            "search_count": self.search_count,
            "query_count": self.query_count,
            "source_count": len(self.source_keys),
            "opened_page_count": len(self.opened_keys),
            "sources_reported": self.sources_reported,
            "truncated": self.truncated,
        }


def _get(value: Any, name: str) -> Any:
    """Read a field from an SDK object or a decoded JSON mapping."""

    if isinstance(value, Mapping):
        return value.get(name)
    return getattr(value, name, None)


def _items(value: Any) -> List[Any]:
    if value is None or isinstance(value, (str, bytes, Mapping)):
        return []
    try:
        return list(value)
    except TypeError:
        return []


def _source_parts(value: Any) -> tuple[Any, Any]:
    if isinstance(value, str):
        return value, None
    return _get(value, "url"), _get(value, "title")


def _empty_trace(status: str) -> Dict[str, Any]:
    return {
        "version": SEARCH_TRACE_VERSION,
        "status": status,
        "searches": [],
        "opened_pages": [],
        "search_count": 0,
        "query_count": 0,
        "source_count": 0,
        "opened_page_count": 0,
        "sources_reported": False,
        "truncated": False,
    }


_Builder = TypeVar("_Builder", bound=Callable[..., Dict[str, Any]])


def _never_fails(build: _Builder) -> _Builder:
    """A trace must never cost the answer it belongs to.

    If a provider returns a shape the parser cannot read, the answer keeps a
    ``not_reported`` trace instead of failing.
    """

    @functools.wraps(build)
    def wrapper(*args: Any, **kwargs: Any) -> Dict[str, Any]:
        try:
            return build(*args, **kwargs)
        except Exception:
            logger.warning("Could not read the search details of a response", exc_info=True)
            return _empty_trace(STATUS_NOT_REPORTED)

    return wrapper  # type: ignore[return-value]


def capture_off_trace() -> Dict[str, Any]:
    """Trace for a platform whose capture is turned off."""

    return _empty_trace(STATUS_OFF)


@_never_fails
def responses_api_trace(response: Any) -> Dict[str, Any]:
    """Trace from a Responses API answer (OpenAI and xAI).

    Each ``web_search_call`` output item carries one action. A ``search``
    action lists its queries in ``queries`` (``query`` repeats the first one,
    or is the only one) and its pages in ``sources`` when the request asked
    for them. ``open_page`` and ``find_in_page`` actions name a page the
    model opened.
    """

    builder = _TraceBuilder()
    searched = False
    for item in _items(_get(response, "output")):
        if _get(item, "type") != "web_search_call":
            continue
        searched = True
        action = _get(item, "action")
        if action is None:
            continue
        action_type = _get(action, "type")
        if action_type == "search":
            queries = _items(_get(action, "queries"))
            if not queries and isinstance(_get(action, "query"), str):
                queries = [_get(action, "query")]
            sources = _get(action, "sources")
            builder.add_search(queries, None if sources is None else _items(sources))
        elif action_type in ("open_page", "find_in_page"):
            builder.add_opened_page(_get(action, "url"))
    return builder.build(searched=searched)


@_never_fails
def perplexity_agent_trace(response: Any) -> Dict[str, Any]:
    """Trace from a Perplexity Agent API answer.

    Each ``search_results`` output item is one search: the queries it ran and
    the results it returned.
    """

    builder = _TraceBuilder()
    searched = False
    for item in _items(_get(response, "output")):
        if _get(item, "type") != "search_results":
            continue
        searched = True
        results = _get(item, "results")
        builder.add_search(
            _items(_get(item, "queries")),
            None if results is None else _items(results),
        )
    return builder.build(searched=searched)


@_never_fails
def gemini_trace(candidates: Any, resolved_urls: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
    """Trace from Gemini grounding metadata, as one search.

    ``web_search_queries`` are the queries and ``grounding_chunks`` the pages.
    Chunk addresses are Google redirect links; ``resolved_urls`` maps them to
    the publisher addresses the citations already use.
    """

    resolved = resolved_urls or {}
    queries: List[Any] = []
    sources: List[Dict[str, Any]] = []
    searched = False
    for candidate in _items(candidates):
        metadata = _get(candidate, "grounding_metadata")
        if metadata is None:
            continue
        found_queries = _items(_get(metadata, "web_search_queries"))
        found_chunks = _items(_get(metadata, "grounding_chunks"))
        # Grounding metadata can be present but empty when the model answered
        # without searching. Only queries, pages or a search entry point show
        # that a search ran.
        if found_queries or found_chunks or _get(metadata, "search_entry_point") is not None:
            searched = True
        queries.extend(found_queries)
        for chunk in found_chunks:
            web = _get(chunk, "web")
            uri = _get(web, "uri") if web is not None else None
            if not isinstance(uri, str) or not uri:
                continue
            sources.append({"url": resolved.get(uri, uri), "title": _get(web, "title")})
    builder = _TraceBuilder()
    if searched:
        builder.add_search(queries, sources)
    return builder.build(searched=searched)


def normalize_search_trace(value: Any) -> Optional[Dict[str, Any]]:
    """Re-check a stored trace and return it in the version 1 shape.

    Returns None when there is no trace or the value is not a version 1
    trace, so readers can treat it as not recorded.
    """

    try:
        return _normalize(value)
    except Exception:
        logger.warning("Could not read a stored search trace", exc_info=True)
        return None


def _normalize(value: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(value, Mapping):
        return None
    if value.get("version") != SEARCH_TRACE_VERSION:
        return None
    status = value.get("status")
    if status not in SEARCH_TRACE_STATUSES:
        return None
    if status in (STATUS_NO_SEARCHES, STATUS_OFF):
        return _empty_trace(status)

    builder = _TraceBuilder()
    for search in _items(value.get("searches")):
        if not isinstance(search, Mapping):
            continue
        sources = search.get("sources")
        # A search without reported pages is stored with an empty list, so only
        # a list with pages says pages were reported. The stored flag below
        # covers searches whose page list was reported empty.
        builder.add_search(
            _items(search.get("queries")),
            _items(sources) if isinstance(sources, list) and sources else None,
        )
    for page in _items(value.get("opened_pages")):
        builder.add_opened_page(page)
    trace = builder.build(searched=True)

    # Keep the provider's counts when they are larger than the stored lists
    # (the lists were cut when the trace was recorded).
    for name in ("search_count", "query_count", "source_count", "opened_page_count"):
        stored = value.get(name)
        if isinstance(stored, int) and not isinstance(stored, bool) and stored > trace[name]:
            trace[name] = stored
    if value.get("sources_reported") is True:
        trace["sources_reported"] = True
    if value.get("truncated") is True:
        trace["truncated"] = True
    return trace


def without_source_lists(trace: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Copy of a trace with each search's sources and the opened pages left out.

    The counts stay, so a caller that asked for no citation lists still sees
    how many pages the searches returned and the model opened.
    """

    if trace is None:
        return None
    copy = dict(trace)
    copy["searches"] = [{"queries": list(search.get("queries") or [])} for search in trace.get("searches") or []]
    copy["opened_pages"] = []
    return copy


def without_search_trace(result: Mapping[str, Any]) -> Dict[str, Any]:
    """Copy of one answer without its trace.

    A run's output repeats every answer per platform. The trace is kept once,
    on the answer in ``results``, and left out of those repeats.
    """

    return {key: value for key, value in result.items() if key != "search_trace"}


__all__ = [
    "GEMINI_SEARCH_TRACE_ENV",
    "SEARCH_TRACE_STATUSES",
    "SEARCH_TRACE_VERSION",
    "capture_off_trace",
    "gemini_search_trace_enabled",
    "gemini_trace",
    "normalize_search_trace",
    "perplexity_agent_trace",
    "responses_api_trace",
    "strip_provider_tracking",
    "without_search_trace",
    "without_source_lists",
]
