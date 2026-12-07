"""
Perplexity Agent API client helpers  (perplexity_agent.py)

Sonar runs as the ``perplexity/sonar`` model on the Agent API
(POST /v1/agent), which answers with a typed ``output`` array instead of
``choices`` + ``citations``:

- answer text lives in ``message`` items (content parts of type
  ``output_text``); inline ``[n]`` markers point at search results by id
- sources live in ``search_results`` items (one per search call), whose
  ``results`` carry ``id``, ``url``, ``title``, ``snippet``, ``date`` ...

``search_result_urls`` returns the ordered list of search-result URLs, the
same list a Chat Completions ``citations`` array holds, so citation counts
stay comparable across both response shapes.

Catalog ids stay ``sonar``: API callers, stored tests and the
PERPLEXITY_MODEL env var all use that id, and ``agent_model_id`` translates
it at call time. ``sonar-pro`` is not in the catalog, so new runs reject it,
but an env value or an already-queued probe that still names it translates
to ``perplexity/sonar`` too. The Agent API has no Pro tier, and Perplexity's
suggested replacement preset for it runs an OpenAI model, which would
silently stop measuring Perplexity's own answers.

Calls go through the OpenAI SDK's generic ``post`` so transport and HTTP
errors keep the SDK exception types ``ca_utils.call_llm_with_retry`` already
classifies for retries.
"""

from __future__ import annotations

from typing import Any, Dict, Iterator, List, Optional

PERPLEXITY_AGENT_BASE_URL = "https://api.perplexity.ai/v1"
PERPLEXITY_AGENT_PATH = "/agent"
SONAR_AGENT_MODEL = "perplexity/sonar"

_LEGACY_SONAR_IDS = frozenset({"sonar", "sonar-pro", "sonar-reasoning", "sonar-reasoning-pro"})
# Statuses a synchronous (non-background, non-streaming) call can usefully
# return; "incomplete" still carries partial text, like a truncated answer.
_USABLE_STATUSES = frozenset({"completed", "incomplete"})
# Error code/type fragments that mark a failed response as transient, so it
# gets the same single retry as an HTTP 5xx.
_TRANSIENT_ERROR_HINTS = ("rate", "overload", "server", "timeout", "unavailable", "capacity")


class PerplexityAgentError(RuntimeError):
    """A completed HTTP call whose Agent response reports failure.

    ``status_code`` is 503 for failures whose error code reads as transient,
    so ``ca_utils.call_llm_with_retry`` retries them; otherwise it is None and
    the failure is final.
    """

    def __init__(self, message: str, *, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


def agent_model_id(model: Optional[str]) -> str:
    """Translate a catalog or legacy Sonar id to its Agent API model id."""

    value = (model or "").strip()
    if not value or value in _LEGACY_SONAR_IDS:
        return SONAR_AGENT_MODEL
    return value


def create_response(
    client: Any,
    *,
    model: Optional[str],
    prompt: str,
    instructions: Optional[str] = None,
    web_search: bool = True,
    max_output_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
) -> Dict[str, Any]:
    """Run one Agent API request and return the decoded response payload.

    ``web_search=True`` attaches the web_search tool and requires the model to
    use it, so every answer is grounded in a search.
    """

    body: Dict[str, Any] = {
        "model": agent_model_id(model),
        "input": [{"type": "message", "role": "user", "content": prompt}],
    }
    if instructions:
        body["instructions"] = instructions
    if web_search:
        body["tools"] = [{"type": "web_search"}]
        body["tool_choice"] = "required"
    if max_output_tokens:
        body["max_output_tokens"] = max_output_tokens
    if temperature is not None:
        body["temperature"] = temperature

    response = client.post(PERPLEXITY_AGENT_PATH, body=body, cast_to=object)
    if not isinstance(response, dict):
        raise PerplexityAgentError("Perplexity Agent API returned an unexpected payload")
    status = response.get("status")
    if status is not None and status not in _USABLE_STATUSES:
        error = response.get("error") if isinstance(response.get("error"), dict) else {}
        detail = error.get("message") or "no error detail"
        error_kind = f"{error.get('code') or ''} {error.get('type') or ''}".lower()
        transient = status == "failed" and any(hint in error_kind for hint in _TRANSIENT_ERROR_HINTS)
        raise PerplexityAgentError(
            f"Perplexity Agent API response {status}: {detail}",
            status_code=503 if transient else None,
        )
    return response


def _output_items(response: Dict[str, Any], item_type: str) -> Iterator[Dict[str, Any]]:
    for item in response.get("output") or []:
        if isinstance(item, dict) and item.get("type") == item_type:
            yield item


def response_text(response: Dict[str, Any]) -> str:
    """Concatenate the answer text from all message items."""

    parts: List[str] = []
    for item in _output_items(response, "message"):
        content = item.get("content")
        if isinstance(content, str):
            parts.append(content)
            continue
        for part in content or []:
            if isinstance(part, dict) and part.get("type") == "output_text":
                parts.append(part.get("text") or "")
    return "".join(parts)


def search_results(response: Dict[str, Any]) -> List[Dict[str, Any]]:
    """All search results across search calls, in the order returned."""

    results: List[Dict[str, Any]] = []
    for item in _output_items(response, "search_results"):
        for result in item.get("results") or []:
            if isinstance(result, dict):
                results.append(result)
    return results


def search_result_urls(response: Dict[str, Any]) -> List[str]:
    """Unique search-result URLs in first-seen order.

    The Agent API equivalent of a Chat Completions ``citations`` array; a URL
    returned by more than one search call is listed once.
    """

    urls: List[str] = []
    seen: set = set()
    for result in search_results(response):
        url = result.get("url")
        if isinstance(url, str) and url.strip() and url not in seen:
            seen.add(url)
            urls.append(url)
    return urls


def search_queries(response: Dict[str, Any]) -> List[str]:
    queries: List[str] = []
    for item in _output_items(response, "search_results"):
        queries.extend(str(query) for query in (item.get("queries") or []))
    return queries


def total_tokens(response: Dict[str, Any]) -> int:
    usage = response.get("usage") if isinstance(response.get("usage"), dict) else {}
    try:
        return int(usage.get("total_tokens") or 0)
    except (TypeError, ValueError):
        return 0


def usage_metadata(response: Dict[str, Any]) -> Dict[str, Any]:
    """JSON-safe token and cost counters, as the provider reports them."""

    usage = response.get("usage") if isinstance(response.get("usage"), dict) else {}
    cost = usage.get("cost") if isinstance(usage.get("cost"), dict) else {}
    metadata = {
        "input_tokens": usage.get("input_tokens"),
        "output_tokens": usage.get("output_tokens"),
        "total_tokens": usage.get("total_tokens"),
        "cost_usd": cost.get("total_cost"),
        "tool_calls_cost_usd": cost.get("tool_calls_cost"),
    }
    return {key: value for key, value in metadata.items() if value is not None}


__all__ = [
    "PERPLEXITY_AGENT_BASE_URL",
    "PERPLEXITY_AGENT_PATH",
    "SONAR_AGENT_MODEL",
    "PerplexityAgentError",
    "agent_model_id",
    "create_response",
    "response_text",
    "search_queries",
    "search_result_urls",
    "search_results",
    "total_tokens",
    "usage_metadata",
]
