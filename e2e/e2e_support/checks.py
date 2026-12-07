"""Small assertion helpers shared by the local mode and full app tests."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from e2e_support import redaction

AI_VISIBILITY_BANDS = frozenset({"Strong", "Good", "Average", "Weak", "Critical"})


def assert_uuid(value: Any, what: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError, AttributeError):
        raise AssertionError(f"{what} is not a UUID: {redaction.mask(value)!r}") from None


def assert_keys(data: Mapping[str, Any], keys: Iterable[str], what: str) -> None:
    missing = [key for key in keys if key not in data]
    assert not missing, f"{what} is missing {', '.join(missing)}; it has {', '.join(sorted(data))}"


def is_http_url(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    parts = urlsplit(value)
    return parts.scheme in {"http", "https"} and bool(parts.netloc)


def credit_amount(value: Any, what: str) -> Decimal:
    """A credit field ("12.00") as a Decimal."""

    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise AssertionError(f"{what} is not a credit amount: {value!r}") from None
    assert amount.is_finite() and amount >= 0, f"{what} is not a credit amount: {value!r}"
    return amount


def url_variant(url: str) -> str:
    """The same page written differently: www. added or removed, trailing slash flipped."""

    parts = urlsplit(url)
    host = parts.netloc
    host = host[4:] if host.startswith("www.") else f"www.{host}"
    path = parts.path
    if path in {"", "/"}:
        path = ""
    elif path.endswith("/"):
        path = path.rstrip("/")
    else:
        path = f"{path}/"
    return urlunsplit((parts.scheme, host, path, "", ""))


def probe_problems(probes: Iterable[Mapping[str, Any]]) -> str:
    """One line per probe that did not succeed, for failure messages."""

    lines = []
    for probe in probes:
        if probe.get("status") == "succeeded":
            continue
        lines.append(
            f"{probe.get('platform')}: {probe.get('status')} "
            f"{probe.get('error_code') or ''} {redaction.mask(probe.get('error_message') or '')[:300]}".rstrip()
        )
    return "; ".join(lines) or "no failed probes"


def result_problems(results: Iterable[Mapping[str, Any]]) -> str:
    lines = [
        f"{item.get('platform')}: {redaction.mask(item.get('error'))[:300]}"
        for item in results
        if item.get("error") or not item.get("response_text")
    ]
    return "; ".join(lines) or "no failed results"


def check_visibility_result(item: Mapping[str, Any], *, prompt: str, platforms: Iterable[str]) -> None:
    """One AI Visibility answer: text, citations, mention data and the model that answered."""

    platform = item.get("platform")
    where = f"result for {platform}"
    assert platform in set(platforms), f"{where}: unexpected platform"
    assert item.get("prompt") == prompt, f"{where}: wrong prompt"
    assert item.get("error") in (None, ""), f"{where}: {redaction.mask(item.get('error'))[:300]}"
    assert isinstance(item.get("response_text"), str) and item["response_text"].strip(), f"{where}: no answer text"
    assert isinstance(item.get("model"), str) and item["model"].strip(), f"{where}: no model recorded"
    citations = item.get("citations")
    assert isinstance(citations, list), f"{where}: citations is not a list"
    bad = [value for value in citations if not is_http_url(value)]
    assert not bad, f"{where}: citations that are not URLs: {bad[:3]}"
    for key in ("body_mentions", "citation_mentions", "competitor_mentions"):
        assert isinstance(item.get(key), dict), f"{where}: {key} is not an object"
    body = item["body_mentions"]
    assert isinstance(body.get("brand_mentioned"), bool), f"{where}: body_mentions.brand_mentioned is not a boolean"
    assert isinstance(item.get("mentioned"), bool), f"{where}: mentioned is not a boolean"
    assert isinstance(item.get("tokens_used"), int) and item["tokens_used"] >= 0, f"{where}: tokens_used"
    assert isinstance(item.get("elapsed_seconds"), (int, float)) and item["elapsed_seconds"] >= 0, f"{where}: elapsed_seconds"
    if body.get("brand_mentioned"):
        assert item["mentioned"] is True, f"{where}: brand in the answer but mentioned is false"
    check_search_trace(item.get("search_trace"), platform=platform)


SEARCH_TRACE_STATUSES = {"reported", "no_searches", "not_reported", "off"}
# Sleepwalker makes these platforms search before they answer, so their
# answers always report searches. Grok decides on its own, and Gemini's trace
# is off unless GEMINI_SEARCH_TRACE is set.
PLATFORMS_THAT_ALWAYS_SEARCH = {"openai", "perplexity"}


def check_search_trace(trace: Any, *, platform: str) -> None:
    """The web searches the platform reported: shape, limits and safe addresses."""

    where = f"search_trace for {platform}"
    assert isinstance(trace, Mapping), f"{where}: missing"
    assert trace.get("version") == 1, f"{where}: version {trace.get('version')!r}"
    status = trace.get("status")
    assert status in SEARCH_TRACE_STATUSES, f"{where}: status {status!r}"
    if platform in PLATFORMS_THAT_ALWAYS_SEARCH:
        assert status == "reported", f"{where}: status {status!r}"
    if platform == "grok":
        assert status in {"reported", "no_searches"}, f"{where}: status {status!r}"
    searches = trace.get("searches")
    assert isinstance(searches, list) and len(searches) <= 20, f"{where}: searches"
    if status == "reported":
        assert searches or trace.get("opened_pages"), f"{where}: reported without searches"
    else:
        assert not searches, f"{where}: {status} with searches"
    queries = [query for search in searches for query in search.get("queries") or []]
    urls = [source.get("url") for search in searches for source in search.get("sources") or []]
    assert all(isinstance(query, str) and query.strip() and len(query) <= 400 for query in queries), f"{where}: queries"
    assert len(queries) <= 50 and len(urls) <= 100, f"{where}: lists over the limits"
    bad = [url for url in urls + list(trace.get("opened_pages") or []) if not is_http_url(url)]
    assert not bad, f"{where}: addresses that are not http(s) URLs: {bad[:3]}"
    assert isinstance(trace.get("search_count"), int) and trace["search_count"] >= len(searches), f"{where}: search_count"
    assert isinstance(trace.get("query_count"), int) and trace["query_count"] >= len(queries), f"{where}: query_count"
    # Pages are distinct within a search, so the count of distinct pages is at
    # least the longest search's list.
    longest = max((len(search.get("sources") or []) for search in searches), default=0)
    assert isinstance(trace.get("source_count"), int) and trace["source_count"] >= longest, f"{where}: source_count"
    opened = trace.get("opened_pages") or []
    assert len(opened) <= 20, f"{where}: opened pages over the limit"
    assert isinstance(trace.get("opened_page_count"), int) and trace["opened_page_count"] >= len(opened), f"{where}: opened_page_count"
    assert isinstance(trace.get("sources_reported"), bool) and isinstance(trace.get("truncated"), bool), f"{where}: flags"
    if platform in PLATFORMS_THAT_ALWAYS_SEARCH:
        # Sleepwalker asks OpenAI for each search's pages, and Perplexity always sends them.
        assert trace["sources_reported"] is True and urls, f"{where}: no pages reported"


def check_visibility_summary(summary: Mapping[str, Any], *, attempted: int, what: str) -> None:
    """The run summary: counts add up and the rate and band match them."""

    assert_keys(
        summary,
        ("attempted_count", "errored_count", "total_prompts", "mentioned_count", "mention_rate"),
        what,
    )
    assert summary["attempted_count"] == attempted, f"{what}: attempted_count {summary['attempted_count']} != {attempted}"
    assert summary["errored_count"] == 0, f"{what}: errored_count is {summary['errored_count']}"
    assert summary["total_prompts"] == attempted, f"{what}: total_prompts"
    assert 0 <= summary["mentioned_count"] <= attempted, f"{what}: mentioned_count"
    rate = summary["mention_rate"]
    assert isinstance(rate, int) and 0 <= rate <= 100, f"{what}: mention_rate {rate!r}"
    if summary.get("overall_score") is not None:
        assert summary["overall_band"] in AI_VISIBILITY_BANDS, f"{what}: overall_band {summary.get('overall_band')!r}"
