"""Local backend for the Sleepwalker MCP server.

In local mode the MCP server runs on the user's machine (an MCP client starts
it over stdio) with no engine, database server, account or credits. The MCP
tools still call the same internal paths they call on the engine; this module
answers them directly:

    backend = LocalBackend()
    backend.call("/v1/internal/mcp/visibility/runs", payload)

Each supported path takes the payload keys the tools send and returns the
response shape the engine returns, so the tools and their next-action hints
behave the same in both modes. user_id and token_id in a payload are ignored:
local mode has one user.

Work uses the same library functions as the engine (query_citations,
generate_prompts, discover_trends, score_content, the serializer and
process_url). Created runs return at once with status queued; a bounded
thread pool in this process runs their probes and Content Intelligence runs,
and status, list and result calls read the SQLite database in the data
directory (~/.sleepwalker unless SLEEPWALKER_DATA_DIR says otherwise).

Provider keys come from the environment, under the engine's names:
OPENAI_API_KEY, PERPLEXITY_API_KEY, XAI_API_KEY and GEMINI_API_KEY.
SLEEPWALKER_MAX_WORKERS (1 to 16, default 4) sets the size of that pool, so
how many probes and Content Intelligence runs are worked on at the same
time; the one-off actions call providers directly in the tool call. Nothing
here contacts a service other than those AI providers and the pages the user
asks about.

A background result that cannot be written (the database is locked for longer
than the busy timeout, the disk is full, an I/O error) is written again with
backoff and kept in memory until it is; a later request retries it. Error
text from providers and storage is stripped of anything that looks like a key
before it is stored or returned.

Saved tests do not exist in local mode, so the paths that only serve saved
tests are not supported (see UNSUPPORTED_PATH_REASONS).
"""

from __future__ import annotations

import concurrent.futures
import functools
import logging
import os
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple, TypeVar
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit

from pydantic import BaseModel, Field, ValidationError

from sleepwalker.ac_models import (
    visibility_model_catalog_payload,
    visibility_model_roles_payload,
)
from sleepwalker.ac_prompts import generate_prompts as generate_ac_prompts
from sleepwalker.ac_query import query_citations
from sleepwalker.actions import (
    CONTENT_INTELLIGENCE_RUNS_CREATE,
    DEFAULT_ACTION_LIMITS,
    VISIBILITY_PLATFORM_ALIASES,
    VISIBILITY_RUNS_CREATE_SCOPE,
    ActionActor,
    VisibilityProbeRequest,
    VisibilityRunRequest,
    authorize_visibility_run,
    build_visibility_requested_work,
    expand_visibility_probes,
)
from sleepwalker.ca_compare import compare_ca_results
from sleepwalker.ca_prompt_satisfaction import analyze_prompt_satisfaction
from sleepwalker.ca_recommendations import synthesize_recommendation_items
from sleepwalker.ca_scoring import score_content
from sleepwalker.ca_serializer import content_view_has_substance, serialize_for_content_analysis
from sleepwalker.ca_trends import discover_trends
from sleepwalker.core import process_url
from sleepwalker.url_safety import UnsafeURL, validate_public_http_url

import local_views as views
from local_store import (
    CursorNotFound,
    InstanceLock,
    LocalStore,
    LostClaim,
    SchemaTooNew,
    StoreClosed,
    UnsafeDataPath,
    instance_is_alive,
    remove_stale_locks,
    utc_now,
)


logger = logging.getLogger(__name__)

__all__ = [
    "LocalBackend",
    "LocalBackendError",
    "SUPPORTED_PATHS",
    "UNSUPPORTED_PATH_REASONS",
    "provider_key_values",
    "redact_secrets",
]


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_VISIBILITY_MODELS = "/v1/internal/mcp/visibility/models"
_VISIBILITY_RUNS = "/v1/internal/mcp/visibility/runs"
_VISIBILITY_RUNS_LIST = "/v1/internal/mcp/visibility/runs/list"
_VISIBILITY_RUN_STATUS = "/v1/internal/mcp/visibility/runs/{run_id}/status"
_VISIBILITY_RUN_CANCEL = "/v1/internal/mcp/visibility/runs/{run_id}/cancel"
_PAGES_SERIALIZE = "/v1/internal/mcp/pages/content/serialize"
_PROMPTS_SUGGEST = "/v1/internal/mcp/visibility/prompts/suggest"
_TRENDS_DISCOVER = "/v1/internal/mcp/content-intelligence/trends/discover"
_CONTENT_SCORE = "/v1/internal/mcp/content-intelligence/content/score"
_CONTENT_RUNS = "/v1/internal/mcp/content-intelligence/runs"
_CONTENT_RUNS_LIST = "/v1/internal/mcp/content-intelligence/runs/list"
_CONTENT_RUN_STATUS = "/v1/internal/mcp/content-intelligence/runs/{run_id}/status"
_PROMPT_RESPONSE = "/v1/internal/mcp/runs/{run_id}/prompt-response"
_RUN_SUMMARIES = "/v1/internal/mcp/runs/summaries"
_REPORTS_BY_URL = "/v1/internal/mcp/reports/by-url"

_ROUTES: Tuple[Tuple[str, str], ...] = (
    (_VISIBILITY_MODELS, "_visibility_models"),
    (_VISIBILITY_RUNS, "_create_visibility_run"),
    (_VISIBILITY_RUNS_LIST, "_list_visibility_runs"),
    (_VISIBILITY_RUN_STATUS, "_visibility_run_status"),
    (_VISIBILITY_RUN_CANCEL, "_cancel_visibility_run"),
    (_PAGES_SERIALIZE, "_serialize_page_content"),
    (_PROMPTS_SUGGEST, "_suggest_visibility_prompts"),
    (_TRENDS_DISCOVER, "_discover_content_trends"),
    (_CONTENT_SCORE, "_score_content"),
    (_CONTENT_RUNS, "_create_content_run"),
    (_CONTENT_RUNS_LIST, "_list_content_runs"),
    (_CONTENT_RUN_STATUS, "_content_run_status"),
    (_PROMPT_RESPONSE, "_prompt_response"),
    (_RUN_SUMMARIES, "_run_summaries"),
    (_REPORTS_BY_URL, "_reports_by_url"),
)

SUPPORTED_PATHS: frozenset[str] = frozenset(template for template, _handler in _ROUTES)

_SAVED_TESTS_REASON = (
    "Saved tests are monitors created and scheduled in the web console, so local mode has none."
)
UNSUPPORTED_PATH_REASONS: Mapping[str, str] = {
    "/v1/internal/mcp/tests/list": (
        f"{_SAVED_TESTS_REASON} List local runs with list_sleepwalker_visibility_runs "
        "and list_sleepwalker_content_runs instead."
    ),
    "/v1/internal/mcp/tests/{test_id}/results": (
        f"{_SAVED_TESTS_REASON} Use get_sleepwalker_reports_by_url or "
        "get_sleepwalker_summaries to compare local runs on the same URL."
    ),
    "/v1/internal/mcp/runs/by-id/{run_id}": (
        f"{_SAVED_TESTS_REASON} Local runs are read with get_sleepwalker_visibility_run_status "
        "or get_sleepwalker_content_run_status."
    ),
    "/v1/internal/mcp/recommendations/consistent": (
        f"{_SAVED_TESTS_REASON} Recurring recommendations are tracked per saved "
        "Content Intelligence test."
    ),
}


def _compile_template(template: str) -> "re.Pattern[str]":
    pattern = re.escape(template)
    pattern = re.sub(r"\\\{(\w+)\\\}", lambda match: f"(?P<{match.group(1)}>[^/]+)", pattern)
    return re.compile(f"^{pattern}$")


_COMPILED_ROUTES = tuple((_compile_template(template), handler) for template, handler in _ROUTES)
_COMPILED_UNSUPPORTED = tuple(
    (_compile_template(template), reason) for template, reason in UNSUPPORTED_PATH_REASONS.items()
)


# ---------------------------------------------------------------------------
# Errors, settings and messages
# ---------------------------------------------------------------------------


class LocalBackendError(Exception):
    """A request the local backend cannot serve. detail is safe to show to the user."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail

    def __str__(self) -> str:
        return self.detail


# Provider API key per visibility platform, as the engine names them.
PLATFORM_KEY_ENV: Mapping[str, str] = {
    "openai": "OPENAI_API_KEY",
    "perplexity": "PERPLEXITY_API_KEY",
    "grok": "XAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
}
OPENAI_KEY_ENV = PLATFORM_KEY_ENV["openai"]
PERPLEXITY_KEY_ENV = PLATFORM_KEY_ENV["perplexity"]

DATA_DIR_ENV = "SLEEPWALKER_DATA_DIR"
MAX_WORKERS_ENV = "SLEEPWALKER_MAX_WORKERS"
DEFAULT_MAX_WORKERS = 4
MAX_WORKERS_LIMIT = 16
# How long close() lets running work wind down after it marked its runs stopped.
# MCP clients usually send SIGTERM two seconds after they close stdin.
CLOSE_GRACE_SECONDS = 1.0
# How often a call checks for runs left behind by a stopped process, and for
# this process's work that lost its worker (for example after a failed write).
RECOVERY_INTERVAL_SECONDS = 5.0
# Waits between tries when the database cannot be written: locked for longer
# than the busy timeout, full, or failing with an I/O error.
STORAGE_RETRY_DELAYS: Tuple[float, ...] = (0.1, 0.25, 0.5, 1.0, 2.0, 4.0)
# Longest error text that is stored or returned.
MAX_ERROR_CHARS = 1000

ACTOR_SOURCE = "mcp"
HOSTED_MCP_TEST_TYPES = {"content_intelligence", "ai_citations"}
_EXCLUDED_TEST_TYPES = ["technical_monitoring"]

PROCESS_STOPPED_CODE = "process_stopped"
PROCESS_STOPPED_MESSAGE = (
    "Sleepwalker stopped before this run finished, so the rest of it did not run. "
    "Results that finished before the stop are kept. To try again, start a new run; "
    "if you set an idempotency key, use a new one, because the same key returns this run."
)
STORAGE_ERROR_CODE = "storage_error"
STORAGE_ERROR_MESSAGE = (
    "Sleepwalker could not save the result of this work, so it was marked failed. "
    "Start a new run to try again."
)
# Storage errors worth another try. Others (a row the database rejects, a
# closed connection) fail the same way every time.
_RETRYABLE_STORAGE_ERRORS = (sqlite3.OperationalError, OSError)
_ENV_HINT = (
    "in the environment that starts the Sleepwalker MCP server (for example the "
    "env section of your MCP client configuration)"
)

_VISIBILITY_REQUEST_ERRORS: Mapping[str, str] = {
    "prompts_and_platforms_required": "Send prompts and platforms, or an explicit probes list.",
    "choose_probes_or_prompt_platform_matrix": "Send either probes or prompts with platforms, not both.",
    "models_map_requires_prompt_platform_matrix": (
        "The models map works with prompts and platforms. For explicit probes, set model on each probe."
    ),
    "too_many_probes": f"A run can have at most {DEFAULT_ACTION_LIMITS.max_probes} probes.",
    "too_many_prompts": f"A run can have at most {DEFAULT_ACTION_LIMITS.max_prompts} prompts.",
    "too_many_platforms": f"A run can use at most {DEFAULT_ACTION_LIMITS.max_platforms} platforms.",
    "too_many_competitors": f"A run can track at most {DEFAULT_ACTION_LIMITS.max_competitors} competitors.",
    "prompt_too_long": f"Each prompt can be at most {DEFAULT_ACTION_LIMITS.max_prompt_chars} characters.",
    "unsupported_platform": "Use perplexity, openai, grok, or gemini as platforms.",
    "unsupported_model": (
        "Use a model id from list_sleepwalker_visibility_models, or latest, prior, or default."
    ),
    "duplicate_model_platform": "The models map names the same platform twice.",
    "model_platform_not_requested": "The models map names a platform that is not in platforms.",
    "model_required": "Each models map entry needs a model.",
    "prompt_required": "Every prompt needs text.",
    "platform_required": "Every probe needs a platform.",
    "target_entity_required": "target_entity is required.",
    "url_required": "url is required.",
}


_REDACTED = "[redacted]"
# Provider key formats (OpenAI, including project keys, Perplexity, xAI and
# Google) and bearer tokens, wherever error text quotes them.
_KEY_PATTERNS = (
    re.compile(r"(?<![A-Za-z0-9])(?:sk|pplx|xai)-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"(?<![A-Za-z0-9])AIza[0-9A-Za-z_\-]{20,}"),
)
_BEARER_PATTERN = re.compile(r"\b(Bearer)\s+[A-Za-z0-9._~+/=\-]+", re.IGNORECASE)
# Response and result fields that can carry error text from providers or storage.
_ERROR_TEXT_KEYS = frozenset({"error", "error_message", "issue_message", "explanation"})


def redact_secrets(text: Any, secrets: Iterable[str] = (), *, max_chars: int = MAX_ERROR_CHARS) -> str:
    """Error text that is safe to store or show: no key-like values, at most max_chars long.

    secrets are exact values to remove, such as the provider keys this server
    runs with. Anything shaped like a provider key or a bearer token goes too.
    """

    value = views._mcp_text(text)
    for secret in sorted({item for item in secrets if item and len(item) >= 8}, key=len, reverse=True):
        value = value.replace(secret, _REDACTED)
    value = _BEARER_PATTERN.sub(lambda match: f"{match.group(1)} {_REDACTED}", value)
    for pattern in _KEY_PATTERNS:
        value = pattern.sub(_REDACTED, value)
    if len(value) > max_chars:
        value = value[: max_chars - 1].rstrip() + "…"
    return value


def provider_key_values(environ: Mapping[str, str]) -> List[str]:
    """The provider keys set in environ, for redact_secrets."""

    return [(environ.get(name) or "").strip() for name in PLATFORM_KEY_ENV.values()]


class _RunStopped(Exception):
    """The backend is stopping, so a background run ends between two steps."""


def _stop_if_requested(should_stop: Optional[Callable[[], bool]]) -> None:
    if should_stop is not None and should_stop():
        raise _RunStopped()


_T = TypeVar("_T")


def _visibility_request_error(code: str) -> LocalBackendError:
    explanation = _VISIBILITY_REQUEST_ERRORS.get(code, "Check the run request and try again.")
    return LocalBackendError(f"The visibility run request is not valid ({code}): {explanation}")


def _validation_error(exc: ValidationError) -> LocalBackendError:
    problems = []
    for error in exc.errors()[:5]:
        location = ".".join(str(part) for part in error.get("loc") or ()) or "request"
        problems.append(f"{location}: {error.get('msg')}")
    return LocalBackendError("Invalid request: " + "; ".join(problems))


def _require_uuid(value: Any, *, not_found: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError, AttributeError):
        raise LocalBackendError(not_found) from None


def _normalize_url(url: str) -> str:
    """Validate a user-provided URL before any fetch, as the engine does."""

    try:
        return validate_public_http_url(url)
    except UnsafeURL as exc:
        raise LocalBackendError(f"Unsafe or unsupported URL: {exc}") from exc


def _normalize_ci_analysis_depth(analysis_depth: Optional[str]) -> str:
    depth = str(analysis_depth or views.CI_ANALYSIS_DEPTH_FULL).strip().lower()
    if depth not in views.SUPPORTED_CI_ANALYSIS_DEPTHS:
        raise LocalBackendError("analysis_depth must be score or full")
    return depth


def _canonical_visibility_platform(value: Any) -> str:
    raw = views._mcp_text(value).strip().lower().replace("_", " ").replace("-", " ")
    normalized = " ".join(raw.split())
    return VISIBILITY_PLATFORM_ALIASES.get(normalized, normalized)


def _days_ago_iso(days: int) -> str:
    """A cutoff in the same text format as stored timestamps, so they compare as text."""

    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="microseconds")


def _is_tracking_parameter(name: str) -> bool:
    lowered = name.lower()
    return lowered.startswith("utm_") or lowered in {"gclid", "fbclid", "msclkid"}


def _canonical_url_key(url: Any) -> str:
    """One key per page, for grouping runs into series.

    It ignores the scheme, a www. prefix, the host's letter case, a trailing
    slash, the order of query parameters and tracking parameters (utm_*,
    gclid, fbclid, msclkid). The path keeps its case and the other query
    parameters stay, because servers treat /Docs and /docs, or ?id=1 and
    ?id=2, as different pages.
    """

    raw = views._mcp_text(url).strip()
    candidate = raw if "://" in raw else f"https://{raw}"
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return raw.rstrip("/")
    host = (parsed.netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = (parsed.path or "/").rstrip("/") or "/"
    parameters = sorted(
        (name, value)
        for name, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not _is_tracking_parameter(name)
    )
    query = urlencode(parameters)
    return f"{host}{path}?{query}" if query else f"{host}{path}"


# ---------------------------------------------------------------------------
# Request models (the same fields and limits as the engine's)
# ---------------------------------------------------------------------------

MAX_URL_CHARS = 2048
MAX_NAME_CHARS = 200
MAX_ID_CHARS = 64
MAX_SHORT_TEXT_CHARS = 40
MAX_PROMPT_CHARS = 2000
MAX_LIST_ITEMS = 200

_NameText = Annotated[str, Field(max_length=MAX_NAME_CHARS)]
_ShortText = Annotated[str, Field(max_length=MAX_SHORT_TEXT_CHARS)]
_PromptText = Annotated[str, Field(max_length=MAX_PROMPT_CHARS)]
_ModelId = Annotated[str, Field(max_length=120)]


class _ProbeInput(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=2000)
    platform: str = Field(..., min_length=1, max_length=40)
    model: Optional[str] = Field(None, max_length=120)
    language: Optional[str] = Field(None, max_length=20)
    country: Optional[str] = Field(None, max_length=20)
    target_entity: Optional[str] = Field(None, max_length=200)


class _Request(BaseModel):
    """The payload the MCP tools send. user_id and token_id are accepted and ignored."""

    user_id: Optional[Any] = None
    token_id: Optional[Any] = None
    test_id: Optional[str] = Field(None, max_length=MAX_ID_CHARS)
    url: Optional[str] = Field(None, max_length=MAX_URL_CHARS)
    test_type: Optional[str] = Field(None, max_length=MAX_SHORT_TEXT_CHARS)
    brand_name: Optional[str] = Field(None, max_length=MAX_NAME_CHARS)
    result_index: Optional[int] = None
    platform: Optional[str] = Field(None, max_length=MAX_SHORT_TEXT_CHARS)
    prompt_index: Optional[int] = None
    include_citations: Optional[bool] = None
    max_chars: Optional[int] = None
    offset: Optional[int] = None
    min_frequency: Optional[int] = None
    limit: Optional[int] = None
    days: Optional[int] = None
    starting_after: Optional[str] = Field(None, max_length=MAX_ID_CHARS)
    target_entity: Optional[str] = Field(None, max_length=MAX_NAME_CHARS)
    extraction_mode: Optional[str] = Field(None, max_length=20)
    analysis_depth: Optional[str] = Field(None, max_length=20)
    industry: Optional[str] = Field(None, max_length=MAX_NAME_CHARS)
    trends: List[Dict[str, Any]] = Field(default_factory=list, max_length=20)
    prompts: List[_PromptText] = Field(default_factory=list, max_length=MAX_LIST_ITEMS)
    platforms: List[_ShortText] = Field(default_factory=list, max_length=20)
    probes: List[_ProbeInput] = Field(default_factory=list, max_length=1000)
    models: Optional[Dict[_ShortText, _ModelId]] = Field(None, max_length=20)
    results_offset: Optional[int] = None
    results_limit: Optional[int] = None
    competitors: List[_NameText] = Field(default_factory=list, max_length=50)
    language: Optional[str] = Field(None, max_length=20)
    country: Optional[str] = Field(None, max_length=20)
    idempotency_key: Optional[str] = Field(None, max_length=160)
    include_probes: Optional[bool] = None
    include_results: Optional[bool] = None
    status: Optional[str] = Field(None, max_length=MAX_SHORT_TEXT_CHARS)


class _VisibilityRunCreateBody(BaseModel):
    url: str = Field(..., max_length=MAX_URL_CHARS)
    target_entity: str = Field(..., min_length=1, max_length=200)
    prompts: List[_PromptText] = Field(default_factory=list, max_length=MAX_LIST_ITEMS)
    platforms: List[_ShortText] = Field(default_factory=list, max_length=20)
    probes: List[_ProbeInput] = Field(default_factory=list, max_length=1000)
    competitors: List[_NameText] = Field(default_factory=list, max_length=50)
    language: str = Field("en", max_length=20)
    country: str = Field("US", max_length=20)
    idempotency_key: Optional[str] = Field(None, max_length=160)
    models: Optional[Dict[_ShortText, _ModelId]] = Field(None, max_length=20)


class _ContentRunCreateBody(BaseModel):
    url: str = Field(..., max_length=MAX_URL_CHARS)
    language: str = Field("en", max_length=20)
    country: str = Field("US", max_length=20)
    analysis_depth: str = Field(views.CI_ANALYSIS_DEPTH_FULL, max_length=20)
    idempotency_key: Optional[str] = Field(None, max_length=160)


# ---------------------------------------------------------------------------
# Library calls (module level, so tests can replace the provider functions)
# ---------------------------------------------------------------------------


def _execute_visibility_probe(probe: Dict[str, Any]) -> Dict[str, Any]:
    """Run one probe through query_citations and map it to a result row, as the engine does."""

    prompt = views._mcp_text(probe.get("prompt")).strip()
    platform = views._mcp_text(probe.get("platform")).strip()
    target_entity = views._mcp_text(probe.get("target_entity")).strip()
    target_url = views._mcp_text(probe.get("target_url")).strip()

    missing = [
        name
        for name, value in (
            ("prompt", prompt),
            ("platform", platform),
            ("target_entity", target_entity),
            ("target_url", target_url),
        )
        if not value
    ]
    if missing:
        return views._visibility_probe_execution_error(
            probe,
            code="probe_invalid",
            message=f"Visibility probe is missing: {', '.join(missing)}",
        )

    competitors = views._mcp_string_list(probe.get("competitors"))
    probe_model = views._mcp_text(probe.get("model")).strip()
    try:
        ac_result = query_citations(
            prompts=[prompt],
            brand_name=target_entity,
            url=target_url,
            platform=platform,
            competitors=competitors,
            language=views._mcp_text(probe.get("language") or "en"),
            country=views._mcp_text(probe.get("country") or "US"),
            models={platform.lower(): probe_model} if probe_model else None,
        )
    except Exception as exc:
        logger.exception(
            "Visibility probe execution failed: probe_id=%s run_id=%s platform=%s",
            probe.get("id"),
            probe.get("run_id"),
            platform,
        )
        return views._visibility_probe_execution_error(
            probe,
            code="provider_exception",
            message=str(exc),
        )
    return views._visibility_probe_execution_from_ac_result(
        probe,
        ac_result,
        platform=platform,
        prompt=prompt,
    )


def _run_ci_analysis_from_extraction(
    *,
    url: str,
    extraction: Dict[str, Any],
    prev_scores: Optional[Dict[str, Any]],
    prev_ca_result: Optional[Dict[str, Any]],
    language: Optional[str],
    country: Optional[str],
    analysis_depth: str,
    include_delta: bool,
    log_context: str,
    extraction_engine: str = "static",
    should_stop: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """Run the Content Intelligence analysis on an extraction, as the engine does.

    should_stop, when given, is checked between steps and before every
    provider call; when it returns true the run ends with _RunStopped.
    """

    status = "fail"
    explanation = ""
    ca_result: Dict[str, Any] = {}
    overall_score: Optional[int] = None
    overall_band: Optional[str] = None

    prev_engine = (prev_ca_result or {}).get("extraction_engine")
    engine_changed = bool(prev_ca_result) and prev_engine != extraction_engine
    if engine_changed:
        prev_scores = None

    try:
        if not extraction:
            raise ValueError("Extraction returned no SSR data")

        http_status = extraction.get("http_status")
        challenge_detected = bool(extraction.get("challenge_detected")) and not bool(
            extraction.get("challenge_resolved")
        )
        if challenge_detected:
            vendor = extraction.get("challenge_vendor")
            status = "denied"
            explanation = (
                "Page served a bot challenge"
                + (f" ({vendor})" if vendor else "")
                + " instead of content. AI crawlers see the same wall."
            )
            overall_band = "denied"
            return {
                "url": url,
                "status": status,
                "explanation": explanation,
                "overall_score": overall_score,
                "overall_band": overall_band,
                "ca_result": ca_result,
            }
        if http_status and http_status in (401, 403, 429):
            status = "denied"
            explanation = f"Page returned HTTP {http_status}: access denied"
            overall_band = "denied"
            return {
                "url": url,
                "status": status,
                "explanation": explanation,
                "overall_score": overall_score,
                "overall_band": overall_band,
                "ca_result": ca_result,
            }
        if http_status and http_status >= 500:
            status = "site_error"
            explanation = f"Page returned HTTP {http_status}: site error"
            overall_band = "site_error"
            return {
                "url": url,
                "status": status,
                "explanation": explanation,
                "overall_score": overall_score,
                "overall_band": overall_band,
                "ca_result": ca_result,
            }

        _stop_if_requested(should_stop)
        content_view = serialize_for_content_analysis(extraction, url=url)
        if not content_view_has_substance(content_view):
            raise ValueError("Serialization produced no meaningful page content")

        _stop_if_requested(should_stop)
        trends = discover_trends(content_view, url=url, language=language, country=country)
        _stop_if_requested(should_stop)
        scores = score_content(content_view, trends, url=url, prev_scores=prev_scores, language=language)

        ca_result = {
            "analysis_depth": analysis_depth,
            "extraction_engine": extraction_engine,
            "trends": trends,
            "scores": scores,
        }

        if analysis_depth == views.CI_ANALYSIS_DEPTH_FULL:
            _stop_if_requested(should_stop)
            prompts_result = generate_ac_prompts(content_view, brand_name="", url=url, language=language)
            suggested_prompts = prompts_result.get("prompts", [])

            prompt_satisfaction = None
            if suggested_prompts:
                _stop_if_requested(should_stop)
                satisfaction_result = analyze_prompt_satisfaction(
                    content_view, suggested_prompts, url=url, language=language
                )
                if not satisfaction_result.get("error"):
                    prompt_satisfaction = satisfaction_result.get("prompt_analysis", [])

            _stop_if_requested(should_stop)
            final_rec_items = synthesize_recommendation_items(scores, prompt_satisfaction, url=url, language=language)
            if final_rec_items:
                scores["top_recommendations"] = [item["recommendation"] for item in final_rec_items]
                scores["top_recommendation_labels"] = [item.get("label", "") for item in final_rec_items]

            ca_result["suggested_prompts"] = suggested_prompts
            ca_result["prompt_satisfaction"] = prompt_satisfaction

        if include_delta:
            ca_result["delta"] = compare_ca_results(prev_ca_result, ca_result)

        overall_score = scores.get("overall_score")
        overall_band = scores.get("overall_band")
        status = overall_band.lower() if overall_band else "completed"
        explanation = views._format_ci_explanation(
            overall_band,
            overall_score,
            ca_result,
            previous_score=(prev_scores or {}).get("overall_score"),
        )
    except _RunStopped:
        raise
    except Exception as e:
        logger.exception("%s failed for %s: %s", log_context, url, e)
        if status not in ("denied", "site_error"):
            explanation = f"CI pipeline failed: {e}"

    return {
        "url": url,
        "status": status,
        "explanation": explanation,
        "overall_score": overall_score,
        "overall_band": overall_band,
        "ca_result": ca_result,
    }


def _execute_ci_run(
    url: str,
    *,
    language: Optional[str],
    country: Optional[str],
    analysis_depth: Optional[str],
    referer: Optional[str],
    should_stop: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """Fetch a page statically and run Content Intelligence on it, as the engine does.

    Local runs keep no extraction artifacts on disk, so no run directory is
    passed. should_stop is checked before the fetch and between the steps
    after it (see _run_ci_analysis_from_extraction).
    """

    url = _normalize_url(url)
    analysis_depth = _normalize_ci_analysis_depth(analysis_depth)
    _stop_if_requested(should_stop)
    try:
        result = process_url(
            url,
            {"rulesets": []},
            False,
            ssr_profile="viewsource",
            resource_policy="full",
            extraction_mode="ssr_only",
            allow_browser=False,
            csr_timeout_ms=40000,
            csr_wait_ms=800,
            handshake=True,
            test_id=None,
            run_dir=None,
            referer=referer,
        )
    except Exception as e:
        logger.exception("CI extraction failed for %s: %s", url, e)
        return {
            "url": url,
            "status": "fail",
            "explanation": f"CI pipeline failed: {e}",
            "overall_score": None,
            "overall_band": None,
            "ca_result": {},
        }

    return _run_ci_analysis_from_extraction(
        url=url,
        extraction=result.get("ssr") or {},
        prev_scores=None,
        prev_ca_result=None,
        language=language,
        country=country,
        analysis_depth=analysis_depth,
        include_delta=False,
        log_context="CI run",
        should_stop=should_stop,
    )


def _fetch_page(url: str, referer: Optional[str]) -> Dict[str, Any]:
    """Static page fetch used by the one-off actions."""

    try:
        return process_url(
            url,
            {"rulesets": []},
            False,
            ssr_profile="viewsource",
            resource_policy="full",
            extraction_mode="ssr_only",
            allow_browser=False,
            csr_timeout_ms=40000,
            csr_wait_ms=800,
            handshake=True,
            test_id=None,
            run_dir=None,
            referer=referer,
        )
    except Exception as exc:
        logger.exception("Page extraction failed for %s: %s", url, exc)
        raise LocalBackendError(f"Page extraction failed: {exc}") from exc


# ---------------------------------------------------------------------------
# Backend
# ---------------------------------------------------------------------------


def _resolve_data_dir(data_dir: Optional[Path], environ: Mapping[str, str]) -> Path:
    if data_dir is not None:
        return Path(data_dir).expanduser().absolute()
    configured = (environ.get(DATA_DIR_ENV) or "").strip()
    if configured:
        return Path(configured).expanduser().absolute()
    return Path.home() / ".sleepwalker"


def _max_workers(environ: Mapping[str, str]) -> int:
    raw = (environ.get(MAX_WORKERS_ENV) or "").strip()
    if not raw:
        return DEFAULT_MAX_WORKERS
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if not 1 <= value <= MAX_WORKERS_LIMIT:
        raise LocalBackendError(
            f"{MAX_WORKERS_ENV} must be a whole number from 1 to {MAX_WORKERS_LIMIT}."
        )
    return value


class LocalBackend:
    """Serves the MCP tools' internal paths from this machine.

    call() is blocking and thread-safe. Created runs are executed by a bounded
    thread pool in this process. stop() starts no new work and marks this
    process's unfinished runs stopped; close() does that and then closes the
    database.
    """

    def __init__(
        self,
        data_dir: Optional[Path] = None,
        environ: Optional[Mapping[str, str]] = None,
    ) -> None:
        # Provider calls inside the library read the process environment, so
        # pass os.environ (the default) outside tests.
        self._environ: Mapping[str, str] = environ if environ is not None else os.environ
        max_workers = _max_workers(self._environ)
        self.data_dir = _resolve_data_dir(data_dir, self._environ)
        try:
            self._store = LocalStore(self.data_dir)
        except (SchemaTooNew, UnsafeDataPath) as exc:
            raise LocalBackendError(str(exc)) from exc
        except Exception as exc:
            raise LocalBackendError(
                f"Could not open the local Sleepwalker database in {self.data_dir}: {exc}"
            ) from exc

        self.instance_id = uuid.uuid4().hex
        self._worker_id = f"local:{self.instance_id}"
        try:
            self._instance_lock = InstanceLock(self._store.locks_dir, self.instance_id)
        except UnsafeDataPath as exc:
            self._store.close()
            raise LocalBackendError(str(exc)) from exc
        except Exception as exc:
            self._store.close()
            raise LocalBackendError(
                f"Could not create a lock file in {self._store.locks_dir}: {exc}"
            ) from exc

        self._closed = False
        self._close_lock = threading.Lock()
        self._closing = threading.Event()
        self._stopped = False
        self._stop_lock = threading.Lock()
        # Background work by key, ("probe", probe_id) or ("content", run_id):
        # how many submitted workers have not returned yet, and their futures.
        self._inflight_lock = threading.Lock()
        self._live: Dict[Tuple[str, str], int] = {}
        self._futures: set[concurrent.futures.Future] = set()
        # Finished work whose outcome could not be written yet, by the same key.
        self._unsaved_lock = threading.Lock()
        self._unsaved: Dict[Tuple[str, str], Any] = {}
        self._last_recovery = 0.0
        self._recovery_lock = threading.Lock()
        try:
            self._recover_abandoned_runs()
        except Exception:
            self._instance_lock.release()
            self._store.close()
            raise
        try:
            remove_stale_locks(self._store.locks_dir, keep=self.instance_id)
        except Exception:  # tidying only; never blocks startup
            logger.warning("Could not remove old lock files in %s", self._store.locks_dir)
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="sleepwalker-local",
        )

    # -- public interface --------------------------------------------------

    def call(self, path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Serve one internal MCP path. Raises LocalBackendError for anything the user can fix.

        Error text in the response and in a LocalBackendError never carries
        anything that looks like a key, and is at most MAX_ERROR_CHARS long.
        """

        try:
            return self._redact_errors(self._call(path, payload))
        except LocalBackendError as exc:
            safe = self._safe_error(exc.detail)
            if safe == exc.detail:
                raise
            raise LocalBackendError(safe) from None

    def stop(self) -> None:
        """Start no new work and mark this process's unfinished runs stopped.

        Runs still queued or running end with the error code process_stopped:
        queued probes are cancelled, running ones errored, and an AI Visibility
        run with successful probes ends partially_completed. Outcomes still
        waiting to be written are written first. Provider calls already
        running are not interrupted, but nothing starts after them. Safe to
        call more than once and from any thread; close() calls it first.
        """

        with self._inflight_lock:
            self._closing.set()
        with self._stop_lock:
            if self._stopped:
                return
            self._stopped = True
        self._executor.shutdown(wait=False, cancel_futures=True)
        try:
            self._save_unsaved_outcomes()
            stopped = self._store.fail_unfinished_runs(
                should_fail=lambda owner: owner == self.instance_id,
                error_code=PROCESS_STOPPED_CODE,
                message=PROCESS_STOPPED_MESSAGE,
            )
        except StoreClosed:
            return
        except Exception:
            logger.exception("Could not mark this server's unfinished runs stopped")
            return
        total = len(stopped["visibility_runs"]) + len(stopped["content_runs"])
        if total:
            logger.warning(
                "Marked %d unfinished %s stopped (error code %s)",
                total,
                "run" if total == 1 else "runs",
                PROCESS_STOPPED_CODE,
            )

    def close(self) -> None:
        """Stop background work (see stop()), then close the database."""

        with self._close_lock:
            if self._closed:
                return
            self._closed = True
        try:
            self.stop()
            with self._inflight_lock:
                pending = list(self._futures)
            if pending:
                # Their runs are marked already; this only lets threads that are
                # inside a provider call wind down before the database closes.
                logger.info("Giving %d background %s a moment to finish", len(pending), "task" if len(pending) == 1 else "tasks")
                concurrent.futures.wait(pending, timeout=CLOSE_GRACE_SECONDS)
        finally:
            self._instance_lock.release()
            self._store.close()

    # -- routing and helpers ---------------------------------------------------

    def _call(self, path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        if self._closed:
            raise LocalBackendError("The local Sleepwalker backend is closed.")
        handler_name, params = self._route(path)
        if payload is None:
            payload = {}
        if not isinstance(payload, dict):
            raise LocalBackendError("Invalid request: the payload must be an object.")
        try:
            request = _Request.model_validate(payload)
        except ValidationError as exc:
            raise _validation_error(exc) from None
        try:
            self._maybe_recover()
            handler: Callable[..., Dict[str, Any]] = getattr(self, handler_name)
            return handler(request, **params)
        except StoreClosed:
            raise LocalBackendError("The local Sleepwalker backend is closed.") from None
        except sqlite3.Error as exc:
            logger.warning("%s could not use the local database: %s", path, exc)
            raise LocalBackendError(
                f"The local Sleepwalker database could not be used ({exc}). Try again in a moment."
            ) from None

    def _route(self, path: Any) -> Tuple[str, Dict[str, str]]:
        if not isinstance(path, str):
            raise LocalBackendError("Unknown Sleepwalker action.")
        clean_path = path.split("?", 1)[0]
        for pattern, handler_name in _COMPILED_ROUTES:
            match = pattern.match(clean_path)
            if match:
                return handler_name, {name: unquote(value) for name, value in match.groupdict().items()}
        for pattern, reason in _COMPILED_UNSUPPORTED:
            if pattern.match(clean_path):
                raise LocalBackendError(f"This action is not available in local mode. {reason}")
        raise LocalBackendError(f"Unknown Sleepwalker action: {clean_path}")

    def _env(self, name: str) -> str:
        return (self._environ.get(name) or "").strip()

    def _referer(self) -> Optional[str]:
        return self._env("SLEEPWALKER_REFERER") or None

    def _safe_error(self, text: Any) -> str:
        """Error text without the provider keys this server runs with or anything key-like."""

        return redact_secrets(text, provider_key_values(self._environ))

    def _redact_errors(self, value: Any) -> Any:
        """value with every error text field passed through _safe_error."""

        if isinstance(value, dict):
            return {
                key: self._safe_error(item)
                if key in _ERROR_TEXT_KEYS and isinstance(item, str)
                else self._redact_errors(item)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [self._redact_errors(item) for item in value]
        return value

    def _configured_platforms(self) -> frozenset[str]:
        return frozenset(platform for platform, env_name in PLATFORM_KEY_ENV.items() if self._env(env_name))

    def _require_provider_keys(self, action: str, *env_names: str) -> None:
        missing = [name for name in env_names if not self._env(name)]
        if not missing:
            return
        names = " and ".join(missing)
        pronoun = "them" if len(missing) > 1 else "it"
        raise LocalBackendError(f"{action} needs {names}. Set {pronoun} {_ENV_HINT}, then restart the server.")

    def _require_configured_visibility_platforms(self, platforms: List[Any]) -> None:
        requested = {_canonical_visibility_platform(platform) for platform in platforms}
        known = requested & set(PLATFORM_KEY_ENV)
        configured = self._configured_platforms()
        missing = sorted(known - configured)
        if not missing:
            return
        env_names = " and ".join(PLATFORM_KEY_ENV[platform] for platform in missing)
        raise LocalBackendError(
            f"No API key is configured for: {', '.join(missing)}. Choose another platform, "
            f"or set {env_names} {_ENV_HINT} and restart the server."
        )

    def _refuse_new_work_while_stopping(self) -> None:
        if self._closing.is_set():
            raise LocalBackendError("The local Sleepwalker backend is shutting down.")

    # -- background work bookkeeping --------------------------------------------

    @staticmethod
    def _describe(key: Tuple[str, str]) -> str:
        kind, item_id = key
        return f"visibility probe {item_id}" if kind == "probe" else f"Content Intelligence run {item_id}"

    def _submit(self, kind: str, item_id: str) -> None:
        """Queue background work: a visibility probe ("probe") or a Content Intelligence run ("content")."""

        work = self._run_probe if kind == "probe" else self._run_content
        key = (kind, item_id)
        with self._inflight_lock:
            if self._closing.is_set():
                raise LocalBackendError("The local Sleepwalker backend is shutting down.")
            future = self._executor.submit(work, item_id)
            self._futures.add(future)
            self._live[key] = self._live.get(key, 0) + 1
        future.add_done_callback(functools.partial(self._work_done, key))

    def _work_done(self, key: Tuple[str, str], future: concurrent.futures.Future) -> None:
        with self._inflight_lock:
            self._futures.discard(future)
            remaining = self._live.get(key, 0) - 1
            if remaining > 0:
                self._live[key] = remaining
            else:
                self._live.pop(key, None)

    def _live_keys(self) -> set[Tuple[str, str]]:
        """Work that has a worker submitted and not returned yet."""

        with self._inflight_lock:
            return set(self._live)

    def _unsaved_keys(self) -> set[Tuple[str, str]]:
        with self._unsaved_lock:
            return set(self._unsaved)

    def _keep_unsaved(self, key: Tuple[str, str], outcome: Any) -> None:
        with self._unsaved_lock:
            self._unsaved[key] = outcome
        logger.warning(
            "Could not save the result of %s; keeping it in memory and trying again on the next request",
            self._describe(key),
        )

    def _with_storage_retries(self, operation: Callable[[], _T], what: str) -> _T:
        """Run a store operation, trying again with backoff while the database cannot be written."""

        delays = list(STORAGE_RETRY_DELAYS)
        while True:
            try:
                return operation()
            except _RETRYABLE_STORAGE_ERRORS as exc:
                if not delays or self._closing.is_set():
                    raise
                delay = delays.pop(0)
                logger.warning("Could not %s (%s); trying again in %s seconds", what, exc, delay)
                if self._closing.wait(delay):
                    raise

    def _write_outcome(self, key: Tuple[str, str], outcome: Any) -> None:
        kind, item_id = key
        if kind == "probe":
            status, result = outcome
            self._store.complete_probe(item_id, self._worker_id, status, result)
        else:
            self._store.complete_content_run(item_id, self._worker_id, outcome)

    def _save_outcome(self, key: Tuple[str, str], outcome: Any, fallback: Callable[[Exception], Any]) -> None:
        """Write a finished outcome, trying again while the database cannot be written.

        An outcome that still cannot be written stays in memory, and a later
        request writes it. When the database rejects the outcome itself,
        fallback(error) is written in its place.
        """

        what = f"save the result of {self._describe(key)}"
        for attempt in ("outcome", "fallback"):
            try:
                self._with_storage_retries(lambda: self._write_outcome(key, outcome), what)
                return
            except (StoreClosed, LostClaim):
                return
            except _RETRYABLE_STORAGE_ERRORS:
                self._keep_unsaved(key, outcome)
                return
            except Exception as exc:
                logger.exception("Could not %s", what)
                if attempt == "fallback":
                    # A later request marks the work failed (see _recover_own_work).
                    return
                outcome = fallback(exc)

    def _save_unsaved_outcomes(self) -> None:
        """Write the outcomes that could not be written before."""

        with self._unsaved_lock:
            pending = list(self._unsaved.items())
        for key, outcome in pending:
            try:
                self._write_outcome(key, outcome)
            except StoreClosed:
                raise
            except LostClaim:
                pass  # the work ended another way, for example its run was stopped
            except _RETRYABLE_STORAGE_ERRORS as exc:
                logger.warning("Could not save the result of %s yet: %s", self._describe(key), exc)
                continue
            except Exception:
                logger.exception("Could not save the result of %s", self._describe(key))
            else:
                logger.info("Saved the result of %s", self._describe(key))
            with self._unsaved_lock:
                self._unsaved.pop(key, None)

    def _maybe_recover(self) -> None:
        now = time.monotonic()
        if now - self._last_recovery < RECOVERY_INTERVAL_SECONDS:
            return
        if not self._recovery_lock.acquire(blocking=False):
            return
        try:
            for sweep, what in (
                (self._recover_abandoned_runs, "runs left by stopped processes"),
                (self._recover_own_work, "this server's unfinished work"),
            ):
                try:
                    sweep()
                except StoreClosed:
                    raise
                except Exception:
                    # Housekeeping; the request itself can still be served.
                    logger.exception("Could not check %s", what)
        finally:
            self._recovery_lock.release()

    def _recover_abandoned_runs(self) -> None:
        """Mark runs stopped whose process stopped: nothing else will finish them."""

        self._last_recovery = time.monotonic()
        locks_dir = self._store.locks_dir

        def owner_stopped(owner: Optional[str]) -> bool:
            return owner != self.instance_id and not instance_is_alive(locks_dir, owner)

        failed = self._store.fail_unfinished_runs(
            should_fail=owner_stopped,
            error_code=PROCESS_STOPPED_CODE,
            message=PROCESS_STOPPED_MESSAGE,
        )
        total = len(failed["visibility_runs"]) + len(failed["content_runs"])
        if total:
            logger.warning("Marked %d local runs stopped because the process running them stopped", total)

    def _recover_own_work(self) -> None:
        """Finish this process's work that lost its worker.

        A worker gives up when the database stays unwritable through every
        retry. Outcomes it kept in memory are written now. A queued probe or
        run without a worker is queued again; a running one whose worker
        returned without an outcome is marked failed with storage_error.
        """

        if self._closing.is_set():
            return
        self._save_unsaved_outcomes()
        # The database first, then the workers: work that was live when it was
        # read and has no worker now has really lost it.
        work = self._store.list_unfinished_work(self.instance_id)
        live = self._live_keys()
        unsaved = self._unsaved_keys()
        for kind, rows in (("probe", work["probes"]), ("content", work["content_runs"])):
            for row in rows:
                key = (kind, row["id"])
                if key in live or key in unsaved:
                    continue
                if row["status"] == "queued":
                    logger.warning("Queueing %s again: its worker stopped before it started", self._describe(key))
                    try:
                        self._submit(kind, row["id"])
                    except LocalBackendError:
                        return  # stopping
                elif row.get("worker_id") == self._worker_id:
                    self._fail_lost_work(key)

    def _fail_lost_work(self, key: Tuple[str, str]) -> None:
        kind, item_id = key
        logger.warning("Marking %s failed: its worker stopped without saving a result", self._describe(key))
        try:
            if kind == "probe":
                self._store.complete_probe(
                    item_id,
                    self._worker_id,
                    "errored",
                    {"error_code": STORAGE_ERROR_CODE, "error_message": STORAGE_ERROR_MESSAGE},
                )
            else:
                row = self._store.get_content_run(item_id) or {}
                self._store.complete_content_run(
                    item_id,
                    self._worker_id,
                    self._content_run_failure(row, STORAGE_ERROR_MESSAGE, error_code=STORAGE_ERROR_CODE),
                )
        except LostClaim:
            return
        except StoreClosed:
            raise
        except Exception:
            # Tried again on the next request.
            logger.exception("Could not mark %s failed", self._describe(key))

    def _stuck_probe_ids(self, run_id: str) -> List[str]:
        """Running probes of a run that this process claimed and no worker will finish."""

        running = self._store.running_probe_ids(run_id, self._worker_id)
        if not running:
            return []
        live = self._live_keys()
        unsaved = self._unsaved_keys()
        return [
            probe_id for probe_id in running
            if ("probe", probe_id) not in live and ("probe", probe_id) not in unsaved
        ]

    # -- background work -------------------------------------------------------

    def _run_probe(self, probe_id: str) -> None:
        if self._closing.is_set():
            return
        try:
            probe = self._with_storage_retries(
                lambda: self._store.claim_probe(probe_id, self._worker_id),
                f"start visibility probe {probe_id}",
            )
        except StoreClosed:
            return
        except Exception:
            logger.exception("Could not start visibility probe %s; a later request queues it again", probe_id)
            return
        if not probe:
            return
        if self._closing.is_set():
            # Stopping: no provider call starts now. stop() marks the probe and its run.
            return
        try:
            execution = _execute_visibility_probe(probe)
        except Exception as exc:  # defensive: the executor already maps provider errors
            logger.exception("Visibility probe %s failed", probe_id)
            execution = views._visibility_probe_execution_error(probe, code="probe_error", message=str(exc))
        status = views._mcp_text(execution.get("status")) or "errored"
        result = self._redact_errors(execution.get("result") or {})

        def fallback(exc: Exception) -> Tuple[str, Dict[str, Any]]:
            return "errored", {
                "error_code": STORAGE_ERROR_CODE,
                "error_message": self._safe_error(f"Could not save this probe result: {exc}"),
            }

        self._save_outcome(("probe", probe_id), (status, result), fallback)

    def _run_content(self, run_id: str) -> None:
        if self._closing.is_set():
            return
        try:
            row = self._with_storage_retries(
                lambda: self._store.claim_content_run(run_id, self._worker_id),
                f"start Content Intelligence run {run_id}",
            )
        except StoreClosed:
            return
        except Exception:
            logger.exception("Could not start Content Intelligence run %s; a later request queues it again", run_id)
            return
        if not row:
            return
        try:
            payload = self._content_run_outcome(row)
        except _RunStopped:
            # Stopping: stop() marks the run, and no further provider call starts.
            return
        except Exception as exc:
            logger.exception("Content Intelligence run %s failed", run_id)
            payload = self._content_run_failure(row, f"Content Intelligence worker failed: {exc}")

        def fallback(exc: Exception) -> Dict[str, Any]:
            return self._content_run_failure(
                row,
                f"Could not save this run's result: {exc}",
                error_code=STORAGE_ERROR_CODE,
            )

        self._save_outcome(("content", run_id), payload, fallback)

    def _content_run_outcome(self, row: Dict[str, Any]) -> Dict[str, Any]:
        """Execute one claimed direct-URL run, like the engine's standalone content worker."""

        language = views._mcp_text(row.get("language") or "en").strip() or "en"
        country = views._mcp_text(row.get("country") or "US").strip() or "US"
        analysis_depth = _normalize_ci_analysis_depth(row.get("analysis_depth"))
        result = _execute_ci_run(
            views._mcp_text(row.get("url")),
            language=language,
            country=country,
            analysis_depth=analysis_depth,
            referer=self._referer(),
            should_stop=self._closing.is_set,
        )
        ca_result = result.get("ca_result") if isinstance(result.get("ca_result"), dict) else {}
        now_iso = utc_now()
        ci_status = views._mcp_text(result.get("status") or "").strip().lower()
        run_terminal_status = "failed" if ci_status == "fail" else "completed"
        explanation = None if result.get("explanation") is None else self._safe_error(result.get("explanation"))
        metadata = dict(row.get("metadata") if isinstance(row.get("metadata"), dict) else {})
        metadata.update({
            "source": metadata.get("source") or row.get("source") or ACTOR_SOURCE,
            "action": CONTENT_INTELLIGENCE_RUNS_CREATE,
            "analysis_depth": analysis_depth,
            "ci_status": ci_status or run_terminal_status,
            "worker_id": self._worker_id,
            "completed_at": now_iso,
        })
        return {
            "status": run_terminal_status,
            "completed_at": now_iso,
            "url": result.get("url") or row.get("url"),
            "ca_result": self._redact_errors(dict(ca_result or {})),
            "overall_score": result.get("overall_score"),
            "overall_band": result.get("overall_band"),
            "explanation": explanation,
            "metadata": metadata,
            "error_code": "ci_pipeline_failed" if run_terminal_status == "failed" else None,
            "error_message": explanation if run_terminal_status == "failed" else None,
        }

    def _content_run_failure(
        self,
        row: Dict[str, Any],
        message: str,
        *,
        error_code: str = "worker_failed",
    ) -> Dict[str, Any]:
        message = self._safe_error(message)
        now_iso = utc_now()
        metadata = dict(row.get("metadata") if isinstance(row.get("metadata"), dict) else {})
        metadata.update({"worker_id": self._worker_id, "completed_at": now_iso, "error": message[:500]})
        return {
            "status": "failed",
            "completed_at": now_iso,
            "error_code": error_code,
            "error_message": message,
            "explanation": message,
            "metadata": metadata,
        }

    # -- AI Visibility -----------------------------------------------------------

    def _visibility_models(self, request: _Request) -> Dict[str, Any]:
        configured = self._configured_platforms()
        platforms = {
            platform: [{**option, "credits_per_probe": views._credit_text()} for option in options]
            for platform, options in visibility_model_catalog_payload().items()
            if platform in configured
        }
        roles = {
            platform: role_models
            for platform, role_models in visibility_model_roles_payload().items()
            if platform in configured
        }
        unconfigured = {
            platform: PLATFORM_KEY_ENV[platform]
            for platform in visibility_model_catalog_payload()
            if platform in PLATFORM_KEY_ENV and platform not in configured
        }
        return {
            "visibility_models": {
                "platforms": platforms,
                "roles": roles,
                "unconfigured_platforms": unconfigured,
            }
        }

    def _create_visibility_run(self, request: _Request) -> Dict[str, Any]:
        self._refuse_new_work_while_stopping()
        if not views._mcp_text(request.url).strip():
            raise LocalBackendError("url is required")
        if not views._mcp_text(request.target_entity).strip():
            raise LocalBackendError("target_entity is required")
        try:
            body = _VisibilityRunCreateBody(
                url=views._mcp_text(request.url).strip(),
                target_entity=views._mcp_text(request.target_entity).strip(),
                prompts=request.prompts or [],
                platforms=request.platforms or [],
                probes=request.probes or [],
                competitors=request.competitors or [],
                language=request.language or "en",
                country=request.country or "US",
                idempotency_key=request.idempotency_key,
                models=request.models,
            )
        except ValidationError as exc:
            raise _validation_error(exc) from None

        normalized_url = _normalize_url(body.url)
        run_request = VisibilityRunRequest(
            url=normalized_url,
            target_entity=body.target_entity,
            prompts=tuple(body.prompts or ()),
            platforms=tuple(body.platforms or ()),
            probes=tuple(
                VisibilityProbeRequest(
                    prompt=probe.prompt,
                    platform=probe.platform,
                    model=probe.model,
                    language=probe.language,
                    country=probe.country,
                    target_entity=probe.target_entity,
                )
                for probe in (body.probes or ())
            ),
            competitors=tuple(body.competitors or ()),
            language=body.language,
            country=body.country,
            # Blank keys become None, so keyless requests never collide.
            idempotency_key=(body.idempotency_key or "").strip() or None,
            models=dict(body.models) if body.models else None,
        )
        existing = self._store.find_visibility_run_by_idempotency(ACTOR_SOURCE, run_request.idempotency_key)
        if existing:
            return {"visibility_run": views._existing_visibility_response(existing).model_dump()}

        self._require_configured_visibility_platforms(
            [*(body.platforms or ()), *(probe.platform for probe in (body.probes or ()))]
        )

        actor = ActionActor(
            actor_type="mcp_token",
            actor_id="local",
            user_id="local",
            scopes=(VISIBILITY_RUNS_CREATE_SCOPE,),
            source=ACTOR_SOURCE,
        )
        # Local mode has no credit balance, so every probe is queued.
        decision = authorize_visibility_run(actor, run_request, available_credits=None)
        if not decision.allowed:
            errors = list(decision.errors or ())
            raise _visibility_request_error(errors[0] if errors else decision.reason)
        probes = expand_visibility_probes(run_request)
        requested_work = build_visibility_requested_work(run_request, probes)

        run_id = str(uuid.uuid4())
        now = utc_now()
        prompt_count = len({probe.prompt.casefold() for probe in probes})
        platform_count = len({probe.platform for probe in probes})
        run_row = {
            "id": run_id,
            "created_at": now,
            "updated_at": now,
            "source": ACTOR_SOURCE,
            "status": "queued",
            "url": run_request.url,
            "target_entity": run_request.target_entity,
            "competitors": list(run_request.competitors or ()),
            "language": run_request.language,
            "country": run_request.country,
            "requested_probe_count": len(probes),
            "queued_probe_count": len(probes),
            "cancelled_probe_count": 0,
            "idempotency_key": run_request.idempotency_key,
            "summary": {},
            "metadata": {
                "action_name": decision.action_name,
                "prompt_count": prompt_count,
                "platform_count": platform_count,
                "requested_probe_count": len(probes),
                "queued_probe_count": len(probes),
                "skipped_probe_count": 0,
                "skipped_reason": None,
                "platforms": requested_work.get("platforms") or [],
                "models": requested_work.get("models") or [],
            },
            "owner_instance_id": self.instance_id,
        }
        probe_rows = [
            {
                "id": str(uuid.uuid4()),
                "run_id": run_id,
                "created_at": now,
                "updated_at": now,
                "ordinal": probe.ordinal,
                "prompt": probe.prompt,
                "platform": probe.platform,
                "model": probe.model,
                "language": probe.language,
                "country": probe.country,
                "target_entity": probe.target_entity,
                "target_url": probe.target_url,
                "status": "queued",
                "metadata": {"not_run_reason": None},
            }
            for probe in probes
        ]
        stored, created = self._store.create_visibility_run(run_row, probe_rows)
        if not created:
            return {"visibility_run": views._existing_visibility_response(stored).model_dump()}
        for probe_row in probe_rows:
            self._submit("probe", probe_row["id"])
        response = views.VisibilityRunCreateResponse(
            action_decision_id="",
            run_id=run_id,
            status="queued",
            estimated_credits=views._credit_text(),
            reserved_credits=views._credit_text(),
            probe_count=decision.probe_count,
            queued_probe_count=decision.queued_probe_count,
            skipped_probe_count=0,
            skipped_reason=None,
            prompt_count=decision.prompt_count,
            platform_count=decision.platform_count,
        )
        return {"visibility_run": response.model_dump()}

    @staticmethod
    def _with_run_error(response: Dict[str, Any], run: Dict[str, Any]) -> Dict[str, Any]:
        """Add the run-level reason when a run ended with one, such as process_stopped on shutdown.

        The engine's shapes have no such fields; the tools pass extra fields through.
        """

        if run.get("error_code"):
            response["error_code"] = run.get("error_code")
            response["error_message"] = run.get("error_message")
        return response

    def _list_visibility_runs(self, request: _Request) -> Dict[str, Any]:
        safe_limit = max(1, min(int(request.limit or 20), 100))
        try:
            rows = self._store.list_visibility_runs(
                status=views._mcp_text(request.status).strip() or None,
                limit=safe_limit,
                starting_after=views._mcp_text(request.starting_after).strip() or None,
            )
        except CursorNotFound:
            raise LocalBackendError("starting_after does not match a visible run") from None
        has_more = len(rows) > safe_limit
        visible_rows = rows[:safe_limit]
        next_starting_after = views._mcp_text(visible_rows[-1].get("id")) if has_more and visible_rows else None
        response = views.VisibilityRunListResponse(
            runs=[views._visibility_run_list_item(row) for row in visible_rows],
            limit=safe_limit,
            has_more=has_more,
            next_starting_after=next_starting_after,
        ).model_dump()
        for item, row in zip(response["runs"], visible_rows):
            self._with_run_error(item, row)
        return response

    def _visibility_run_status(self, request: _Request, *, run_id: str) -> Dict[str, Any]:
        run_id = _require_uuid(run_id, not_found="Visibility run not found")
        include_probes = bool(request.include_probes)
        include_results = bool(request.include_results)
        results_offset = max(0, int(request.results_offset or 0))
        results_limit = (
            max(1, min(int(request.results_limit), 400))
            if request.results_limit is not None
            else None
        )
        run, probes, results = self._store.get_visibility_run_bundle(
            run_id,
            include_probes=include_probes or include_results,
            include_results=include_results,
        )
        if run is None:
            raise LocalBackendError("Visibility run not found")
        view_run = dict(run)
        if include_results and (results_offset or results_limit is not None):
            # The stored result payload is the full run; paging builds a page from the rows.
            view_run.pop("compatibility_ca_result", None)
        response = views._visibility_run_status_response(
            view_run,
            probes=probes,
            results=results,
            include_results=include_results,
            results_offset=results_offset,
            results_limit=results_limit,
        ).model_dump()
        return self._with_run_error(response, run)

    def _cancel_visibility_run(self, request: _Request, *, run_id: str) -> Dict[str, Any]:
        run_id = _require_uuid(run_id, not_found="Visibility run not found")
        # Outcomes waiting in memory are written first, so they are kept. Probes
        # this process claimed but no worker will finish are cancelled too.
        self._save_unsaved_outcomes()
        data = self._store.cancel_visibility_run(
            run_id,
            stuck_probe_ids=self._stuck_probe_ids(run_id),
            worker_id=self._worker_id,
        )
        if data.get("not_found"):
            raise LocalBackendError("Visibility run not found")
        return views.VisibilityRunCancelResponse(
            run_id=str(data.get("run_id") or run_id),
            status=views._mcp_text(data.get("run_status") or "unknown"),
            already_terminal=bool(data.get("already_terminal")),
            cancelled_now=views._visibility_int(data.get("newly_cancelled_count")),
            queued_probe_count=views._visibility_int(data.get("queued_probe_count")),
            running_probe_count=views._visibility_int(data.get("running_probe_count")),
            succeeded_probe_count=views._visibility_int(data.get("succeeded_probe_count")),
            errored_probe_count=views._visibility_int(data.get("errored_probe_count")),
            cancelled_probe_count=views._visibility_int(data.get("cancelled_probe_count")),
            settled_credits=views._credit_text(),
            released_credits=views._credit_text(),
            # Nothing is billed locally. Probes still running finish on their
            # own; the status field says running until they do.
            billing_pending=False,
        ).model_dump()

    def _prompt_response(self, request: _Request, *, run_id: str) -> Dict[str, Any]:
        run_id = _require_uuid(run_id, not_found="Run not found")
        run, probes, results = self._store.get_visibility_run_bundle(run_id)
        if run is None:
            if self._store.get_content_run(run_id):
                raise LocalBackendError(
                    f"Run {run_id} is a Content Intelligence run, which has no prompt responses. "
                    "Read it with get_sleepwalker_content_run_status instead."
                )
            raise LocalBackendError("Run not found")
        merged = views._merge_visibility_result_probe_metadata(probes, results)
        rows = sorted(merged, key=views._visibility_result_sort_key)
        ac_results = [views._visibility_result_to_ac_result(row) for row in rows]
        run_summary = {
            "id": run.get("id"),
            "status": run.get("status"),
            "url": run.get("url"),
            "target_entity": run.get("target_entity"),
            "created_at": run.get("created_at"),
        }
        try:
            return views._prompt_response_payload(ac_results, request, run=run_summary, test=None)
        except views.PromptResultNotFound as exc:
            raise LocalBackendError(str(exc)) from None

    # -- One-off actions -----------------------------------------------------------

    @staticmethod
    def _extraction_mode(extraction_mode: Optional[str]) -> str:
        mode_ui = (extraction_mode or "ssr").strip().lower() or "ssr"
        if mode_ui not in {"ssr", "csr", "full"}:
            raise LocalBackendError("extraction_mode must be ssr, csr, or full")
        return mode_ui

    @staticmethod
    def _blocked_details(extraction: Dict[str, Any]) -> Tuple[bool, bool, Any]:
        http_status = extraction.get("http_status")
        challenge_detected = bool(extraction.get("challenge_detected")) and not bool(
            extraction.get("challenge_resolved")
        )
        blocked = challenge_detected or bool(http_status and http_status in (401, 403, 429))
        return blocked, challenge_detected, http_status

    def _serialize_page_content(self, request: _Request) -> Dict[str, Any]:
        url = views._mcp_text(request.url).strip()
        if not url:
            raise LocalBackendError("url is required")
        normalized_url = _normalize_url(url)
        mode_ui = self._extraction_mode(request.extraction_mode)
        # Pages are always fetched statically; csr and full are accepted for compatibility.
        engine_mode = "ssr_only"
        safe_max_chars = max(1, min(int(request.max_chars or 12000), 25000))
        safe_offset = max(0, int(request.offset or 0))
        payload_limits = {"raw_extraction_returned": False, "max_chars": safe_max_chars}

        envelope = _fetch_page(normalized_url, self._referer())
        extraction = envelope.get("ssr") or envelope.get("csr") or {}
        if not extraction:
            return {"serialization": {
                "url": normalized_url,
                "extraction_mode": mode_ui,
                "engine_mode": engine_mode,
                "serialization_issue": True,
                "issue_kind": "empty_extraction",
                "issue_message": "Sleepwalker could not extract content for this page.",
                "payload_limits": payload_limits,
            }}
        blocked, challenge_detected, http_status = self._blocked_details(extraction)
        if blocked:
            if challenge_detected:
                vendor = extraction.get("challenge_vendor")
                blocked_reason = "bot_challenge"
                blocked_message = (
                    "The page served a bot challenge"
                    + (f" ({vendor})" if vendor else "")
                    + " instead of content. AI crawlers see the same wall."
                )
            else:
                blocked_reason = "blocked_before_serialization"
                blocked_message = f"The page returned HTTP {http_status}."
            return {"serialization": {
                "url": normalized_url,
                "extraction_mode": mode_ui,
                "engine_mode": engine_mode,
                "http_status": http_status,
                "blocked": True,
                "blocked_reason": blocked_reason,
                "blocked_message": blocked_message,
                "challenge_vendor": extraction.get("challenge_vendor") if challenge_detected else None,
                "payload_limits": payload_limits,
            }}

        content_view = serialize_for_content_analysis(extraction, url=normalized_url)
        if not content_view_has_substance(content_view):
            return {"serialization": {
                "url": normalized_url,
                "extraction_mode": mode_ui,
                "engine_mode": engine_mode,
                "serialization_issue": True,
                "issue_kind": "empty_content_view",
                "issue_message": "Sleepwalker could not serialize meaningful content for this page.",
                "payload_limits": payload_limits,
            }}

        sliced = views._slice_content_view(content_view, offset=safe_offset, max_chars=safe_max_chars)
        return {"serialization": {
            "url": normalized_url,
            "extraction_mode": mode_ui,
            "engine_mode": engine_mode,
            "http_status": http_status,
            **sliced,
            "payload_limits": payload_limits,
        }}

    def _suggest_visibility_prompts(self, request: _Request) -> Dict[str, Any]:
        url = views._mcp_text(request.url).strip()
        if not url:
            raise LocalBackendError("url is required")
        brand_name = views._mcp_text(request.brand_name or request.target_entity).strip()
        if not brand_name:
            raise LocalBackendError("brand_name is required")
        language = request.language
        country = request.country
        url = _normalize_url(url)
        self._require_provider_keys("Prompt suggestion", OPENAI_KEY_ENV)
        payload_limits = {
            "content_view_returned": False,
            "raw_llm_response_returned": False,
            "max_prompt_count": 5,
        }

        envelope = _fetch_page(url, self._referer())
        extraction = envelope.get("ssr") or envelope.get("csr") or {}
        blocked, challenge_detected, http_status = self._blocked_details(extraction)
        if blocked:
            if challenge_detected:
                vendor = extraction.get("challenge_vendor")
                blocked_message = (
                    "The page served a bot challenge"
                    + (f" ({vendor})" if vendor else "")
                    + " instead of content. AI crawlers see the same wall. You can write prompts yourself."
                )
            else:
                blocked_message = (
                    f"The page returned HTTP {http_status}. The site may be blocking automated "
                    "requests. You can write prompts yourself."
                )
            logger.warning(
                "AI Visibility prompt suggestion blocked for %s (status=%s, challenge=%s)",
                url,
                http_status,
                challenge_detected,
            )
            return {"prompt_suggestion": {
                "url": url,
                "brand_name": brand_name,
                "prompts": [],
                "prompt_count": 0,
                "blocked": True,
                "blocked_status": http_status,
                "blocked_reason": "bot_challenge" if challenge_detected else "blocked_http_status",
                "blocked_message": blocked_message,
                "challenge_vendor": extraction.get("challenge_vendor") if challenge_detected else None,
                "payload_limits": payload_limits,
            }}

        content_view = serialize_for_content_analysis(extraction, url=url)
        if not content_view_has_substance(content_view, min_chars=50):
            logger.warning("AI Visibility prompt suggestion had insufficient extracted content for %s", url)
            return {"prompt_suggestion": {
                "url": url,
                "brand_name": brand_name,
                "prompts": [],
                "prompt_count": 0,
                "prompt_generation_issue": True,
                "issue_kind": "insufficient_content",
                "issue_title": "Prompts could not be generated automatically",
                "issue_message": (
                    "Sleepwalker could not extract enough content to suggest prompts. "
                    "You can still write your own prompts."
                ),
                "payload_limits": payload_limits,
            }}

        result = generate_ac_prompts(
            content_view=content_view,
            brand_name=brand_name,
            url=url,
            language=language,
        )
        if result.get("error"):
            raise LocalBackendError(f"Prompt generation failed: {result['error']}")

        prompts = [
            str(prompt).strip()
            for prompt in (result.get("prompts") or [])
            if isinstance(prompt, str) and str(prompt).strip()
        ][:5]
        return {"prompt_suggestion": {
            "url": url,
            "brand_name": brand_name,
            "language": language,
            "country": country,
            "prompts": prompts,
            "prompt_count": len(prompts),
            "model": result.get("model"),
            "payload_limits": payload_limits,
        }}

    def _discover_content_trends(self, request: _Request) -> Dict[str, Any]:
        url = views._mcp_text(request.url).strip()
        if not url:
            raise LocalBackendError("url is required")
        language = request.language
        country = request.country
        normalized_url = _normalize_url(url)
        mode_ui = self._extraction_mode(request.extraction_mode)
        engine_mode = "ssr_only"
        self._require_provider_keys("Trend discovery", PERPLEXITY_KEY_ENV)
        payload_limits = {
            "content_view_returned": False,
            "raw_extraction_returned": False,
            "raw_llm_response_returned": False,
            "max_trend_count": 5,
            "max_citation_count": 10,
        }
        base = {"url": normalized_url, "extraction_mode": mode_ui, "engine_mode": engine_mode}

        envelope = _fetch_page(normalized_url, self._referer())
        extraction = envelope.get("ssr") or envelope.get("csr") or {}
        if not extraction:
            return {"trend_discovery": {
                **base,
                "trend_discovery_issue": True,
                "issue_kind": "empty_extraction",
                "issue_message": "Sleepwalker could not extract content for this page.",
                "payload_limits": payload_limits,
            }}
        blocked, challenge_detected, http_status = self._blocked_details(extraction)
        if blocked:
            if challenge_detected:
                vendor = extraction.get("challenge_vendor")
                blocked_reason = "bot_challenge"
                blocked_message = (
                    "The page served a bot challenge"
                    + (f" ({vendor})" if vendor else "")
                    + " instead of content. AI crawlers see the same wall."
                )
            else:
                blocked_reason = "blocked_before_trend_discovery"
                blocked_message = f"The page returned HTTP {http_status}."
            return {"trend_discovery": {
                **base,
                "http_status": http_status,
                "blocked": True,
                "blocked_reason": blocked_reason,
                "blocked_message": blocked_message,
                "challenge_vendor": extraction.get("challenge_vendor") if challenge_detected else None,
                "payload_limits": payload_limits,
            }}
        if http_status and http_status >= 500:
            return {"trend_discovery": {
                **base,
                "http_status": http_status,
                "site_error": True,
                "site_error_message": f"The page returned HTTP {http_status}.",
                "payload_limits": payload_limits,
            }}

        content_view = serialize_for_content_analysis(extraction, url=normalized_url)
        if not content_view_has_substance(content_view, min_chars=50):
            return {"trend_discovery": {
                **base,
                "http_status": http_status,
                "trend_discovery_issue": True,
                "issue_kind": "insufficient_content",
                "issue_message": "Sleepwalker could not serialize enough content for trend discovery.",
                "payload_limits": payload_limits,
            }}

        trends_result = discover_trends(
            content_view,
            url=normalized_url,
            language=language,
            country=country,
        )
        compact_result = views._compact_trend_discovery_payload(trends_result)
        response = {
            **base,
            "http_status": http_status,
            "language": language,
            "country": country,
            **compact_result,
        }
        if compact_result.get("error"):
            response.update({
                "trend_discovery_issue": True,
                "issue_kind": "trend_discovery_error",
                "issue_message": compact_result["error"],
            })
        response["payload_limits"] = payload_limits
        return {"trend_discovery": response}

    def _score_content(self, request: _Request) -> Dict[str, Any]:
        url = views._mcp_text(request.url).strip()
        if not url:
            raise LocalBackendError("url is required")
        language = request.language
        country = request.country
        industry = request.industry
        normalized_url = _normalize_url(url)
        mode_ui = self._extraction_mode(request.extraction_mode)
        engine_mode = "ssr_only"
        supplied_trends = views._normalize_supplied_ci_trends(request.trends)
        trend_source = "provided" if supplied_trends else "discovered"
        if supplied_trends:
            self._require_provider_keys("Content scoring", OPENAI_KEY_ENV)
        else:
            self._require_provider_keys(
                "Content scoring without supplied trends",
                PERPLEXITY_KEY_ENV,
                OPENAI_KEY_ENV,
            )
        payload_limits = {
            "content_view_returned": False,
            "raw_extraction_returned": False,
            "raw_llm_response_returned": False,
            "max_trend_count": 5,
            "max_trend_score_count": 5,
            "max_recommendation_count": 3,
        }
        base = {"url": normalized_url, "extraction_mode": mode_ui, "engine_mode": engine_mode}

        envelope = _fetch_page(normalized_url, self._referer())
        extraction = envelope.get("ssr") or envelope.get("csr") or {}
        if not extraction:
            return {"content_score": {
                **base,
                "content_score_issue": True,
                "issue_kind": "empty_extraction",
                "issue_message": "Sleepwalker could not extract content for this page.",
                "trend_source": trend_source,
                "payload_limits": payload_limits,
            }}
        blocked, challenge_detected, http_status = self._blocked_details(extraction)
        if blocked:
            if challenge_detected:
                vendor = extraction.get("challenge_vendor")
                blocked_reason = "bot_challenge"
                blocked_message = (
                    "The page served a bot challenge"
                    + (f" ({vendor})" if vendor else "")
                    + " instead of content. AI crawlers see the same wall."
                )
            else:
                blocked_reason = "blocked_before_content_scoring"
                blocked_message = f"The page returned HTTP {http_status}."
            return {"content_score": {
                **base,
                "http_status": http_status,
                "blocked": True,
                "blocked_reason": blocked_reason,
                "blocked_message": blocked_message,
                "challenge_vendor": extraction.get("challenge_vendor") if challenge_detected else None,
                "trend_source": trend_source,
                "payload_limits": payload_limits,
            }}
        if http_status and http_status >= 500:
            return {"content_score": {
                **base,
                "http_status": http_status,
                "site_error": True,
                "site_error_message": f"The page returned HTTP {http_status}.",
                "trend_source": trend_source,
                "payload_limits": payload_limits,
            }}

        content_view = serialize_for_content_analysis(extraction, url=normalized_url)
        if not content_view_has_substance(content_view, min_chars=50):
            return {"content_score": {
                **base,
                "http_status": http_status,
                "content_score_issue": True,
                "issue_kind": "insufficient_content",
                "issue_message": "Sleepwalker could not serialize enough content for scoring.",
                "trend_source": trend_source,
                "payload_limits": payload_limits,
            }}

        if supplied_trends:
            trends_result = {
                "industry": views._mcp_text(industry).strip() or "unknown",
                "trends": supplied_trends,
                "citations": [],
                "error": None,
            }
        else:
            trends_result = discover_trends(
                content_view,
                url=normalized_url,
                language=language,
                country=country,
            )
            compact_trends = views._compact_trend_discovery_payload(trends_result)
            if compact_trends.get("error"):
                return {"content_score": {
                    **base,
                    "http_status": http_status,
                    "language": language,
                    "country": country,
                    "industry": compact_trends.get("industry"),
                    "trends": compact_trends.get("trends"),
                    "trend_count": compact_trends.get("trend_count"),
                    "content_score_issue": True,
                    "issue_kind": "trend_discovery_error",
                    "issue_message": compact_trends["error"],
                    "trend_source": trend_source,
                    "payload_limits": payload_limits,
                }}

        scores_result = score_content(
            content_view,
            trends_result,
            url=normalized_url,
            prev_scores=None,
            language=language,
        )
        compact_scores = views._compact_content_score_payload(scores_result)
        compact_trends = views._compact_trend_discovery_payload(trends_result)
        response = {
            **base,
            "http_status": http_status,
            "language": language,
            "country": country,
            "industry": compact_trends.get("industry"),
            "trends": compact_trends.get("trends"),
            "trend_count": compact_trends.get("trend_count"),
            "trend_source": trend_source,
            **compact_scores,
        }
        if compact_scores.get("error"):
            response.update({
                "content_score_issue": True,
                "issue_kind": "content_scoring_error",
                "issue_message": compact_scores["error"],
            })
        response["payload_limits"] = payload_limits
        return {"content_score": response}

    # -- Content Intelligence runs ---------------------------------------------

    def _create_content_run(self, request: _Request) -> Dict[str, Any]:
        self._refuse_new_work_while_stopping()
        safe_url = views._mcp_text(request.url).strip()
        safe_test_id = views._mcp_text(request.test_id).strip()
        if safe_test_id:
            raise LocalBackendError(
                f"{_SAVED_TESTS_REASON} Send url to start a direct Content Intelligence run."
            )
        if not safe_url:
            raise LocalBackendError("url is required")
        try:
            body = _ContentRunCreateBody(
                url=safe_url,
                language=request.language or "en",
                country=request.country or "US",
                analysis_depth=request.analysis_depth or views.CI_ANALYSIS_DEPTH_FULL,
                idempotency_key=request.idempotency_key,
            )
        except ValidationError as exc:
            raise _validation_error(exc) from None

        normalized_url = _normalize_url(body.url)
        depth = _normalize_ci_analysis_depth(body.analysis_depth)
        idempotency_key = views._mcp_text(body.idempotency_key).strip() or None
        existing = self._store.find_content_run_by_idempotency(ACTOR_SOURCE, idempotency_key)
        if existing:
            return {"content_run": views._content_run_create_response(existing).model_dump()}

        self._require_provider_keys(
            "A Content Intelligence run",
            PERPLEXITY_KEY_ENV,
            OPENAI_KEY_ENV,
        )
        now = utc_now()
        run_row = {
            "id": str(uuid.uuid4()),
            "created_at": now,
            "updated_at": now,
            "source": ACTOR_SOURCE,
            "status": "queued",
            "url": normalized_url,
            "language": views._mcp_text(body.language or "en").strip() or "en",
            "country": views._mcp_text(body.country or "US").strip() or "US",
            "analysis_depth": depth,
            "extraction_mode": "ssr",
            "ca_result": {},
            "idempotency_key": idempotency_key,
            "metadata": {"action_name": CONTENT_INTELLIGENCE_RUNS_CREATE},
            "owner_instance_id": self.instance_id,
        }
        stored, created = self._store.create_content_run(run_row)
        if created:
            self._submit("content", run_row["id"])
        return {"content_run": views._content_run_create_response(stored).model_dump()}

    def _list_content_runs(self, request: _Request) -> Dict[str, Any]:
        safe_limit = max(1, min(int(request.limit or 20), 100))
        try:
            rows = self._store.list_content_runs(
                status=views._mcp_text(request.status).strip() or None,
                limit=safe_limit,
                starting_after=views._mcp_text(request.starting_after).strip() or None,
            )
        except CursorNotFound:
            raise LocalBackendError("starting_after does not match a visible run") from None
        has_more = len(rows) > safe_limit
        visible_rows = rows[:safe_limit]
        next_starting_after = views._mcp_text(visible_rows[-1].get("id")) if has_more and visible_rows else None
        response = views.ContentRunListResponse(
            runs=[views._content_run_list_item(row) for row in visible_rows],
            limit=safe_limit,
            has_more=has_more,
            next_starting_after=next_starting_after,
        ).model_dump()
        for item, row in zip(response["runs"], visible_rows):
            self._with_run_error(item, row)
        return response

    def _content_run_status(self, request: _Request, *, run_id: str) -> Dict[str, Any]:
        run_id = _require_uuid(run_id, not_found="Content run not found")
        row = self._store.get_content_run(run_id)
        if row is None:
            raise LocalBackendError("Content run not found")
        response = views._content_run_status_response(
            row,
            include_result=bool(request.include_results),
        ).model_dump()
        return self._with_run_error(response, row)

    # -- Summaries and reports across local runs ------------------------------
    #
    # Local mode has no saved tests. Runs of the same kind on the same page
    # (see _canonical_url_key), language and country, and for AI Visibility
    # the same target entity, form a series. Within a series a run is compared
    # with the latest earlier run that finished with results, the way the
    # engine compares runs of one saved test. A run that has not finished, or
    # finished without a successful probe, is not compared and shows no rates.

    @staticmethod
    def _series_key(kind: str, row: Dict[str, Any]) -> Tuple[str, ...]:
        url_key = _canonical_url_key(row.get("url"))
        language = views._mcp_text(row.get("language") or "en").strip().lower()
        country = views._mcp_text(row.get("country") or "US").strip().upper()
        if kind == "ai_citations":
            entity = views._mcp_text(row.get("target_entity")).strip().casefold()
            return (kind, url_key, entity, language, country)
        return (kind, url_key, language, country)

    def _run_entries(self, test_type: Optional[str]) -> List[Dict[str, Any]]:
        """Light rows of every local run, newest first, tagged with kind and series."""

        entries: List[Dict[str, Any]] = []
        if test_type in (None, "ai_citations"):
            for row in self._store.list_runs_since("visibility_runs"):
                entries.append({"kind": "ai_citations", "row": row, "series": self._series_key("ai_citations", row)})
        if test_type in (None, "content_intelligence"):
            for row in self._store.list_runs_since("content_runs"):
                entries.append({
                    "kind": "content_intelligence",
                    "row": row,
                    "series": self._series_key("content_intelligence", row),
                })
        entries.sort(
            key=lambda entry: (
                views._mcp_text(entry["row"].get("created_at")),
                views._mcp_text(entry["row"].get("id")),
            ),
            reverse=True,
        )
        return entries

    @staticmethod
    def _pseudo_test(kind: str, row: Dict[str, Any]) -> Dict[str, Any]:
        """The saved-test fields a run summary reads, taken from the run itself."""

        metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        platforms = [views._mcp_text(item) for item in (metadata.get("platforms") or []) if item]
        if kind == "ai_citations":
            return {
                "id": None,
                "name": None,
                "url": row.get("url"),
                "test_type": kind,
                "brand_name": row.get("target_entity"),
                "ai_platforms": ",".join(platforms) or None,
                "competitors": views._mcp_string_list(row.get("competitors")),
                "language": row.get("language"),
                "country": row.get("country"),
            }
        return {
            "id": None,
            "name": None,
            "url": row.get("url"),
            "test_type": kind,
            "brand_name": None,
            "ai_platforms": None,
            "competitors": [],
            "language": row.get("language"),
            "country": row.get("country"),
        }

    def _summary_rows(self, entries: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        """Full run data, keyed by run id, in the shape run summaries read."""

        rows: Dict[str, Dict[str, Any]] = {}
        content_ids = [entry["row"]["id"] for entry in entries if entry["kind"] == "content_intelligence"]
        for run_id, run in self._store.get_content_runs(content_ids).items():
            rows[run_id] = {
                "id": run_id,
                "test_id": None,
                "status": run.get("status"),
                "explanation": run.get("explanation"),
                "url": run.get("url"),
                "ca_result": run.get("ca_result") if isinstance(run.get("ca_result"), dict) else {},
                "overall_score": run.get("overall_score"),
                "overall_band": run.get("overall_band"),
                "created_at": run.get("created_at"),
            }
        for entry in entries:
            if entry["kind"] != "ai_citations":
                continue
            run_id = entry["row"]["id"]
            if run_id in rows:
                continue
            run = self._store.get_visibility_run(run_id)
            if run is None:
                continue
            ca_result = run.get("compatibility_ca_result")
            if not isinstance(ca_result, dict):
                # Still in progress: build the result from the rows stored so far.
                run, probes, results = self._store.get_visibility_run_bundle(run_id)
                if run is None:
                    continue
                ca_result = views._build_visibility_ca_result(
                    run,
                    views._merge_visibility_result_probe_metadata(probes, results),
                )
            summary = views._visibility_summary_with_rollup(run, ca_result=ca_result)
            rows[run_id] = {
                "id": run_id,
                "test_id": None,
                "status": run.get("status"),
                "explanation": run.get("error_message"),
                "url": run.get("url"),
                "ca_result": ca_result,
                "overall_score": summary.get("overall_score"),
                "overall_band": summary.get("overall_band"),
                "created_at": run.get("created_at"),
            }
        return rows

    @staticmethod
    def _detail_tool(kind: str) -> str:
        if kind == "ai_citations":
            return "get_sleepwalker_visibility_run_status"
        return "get_sleepwalker_content_run_status"

    @staticmethod
    def _finished_with_results(entry: Dict[str, Any]) -> bool:
        """Whether a run can be compared: finished, with at least one successful probe."""

        row = entry["row"]
        status = views._mcp_text(row.get("status"))
        if entry["kind"] == "ai_citations":
            return (
                status in ("completed", "partially_completed")
                and views._visibility_int(row.get("succeeded_probe_count")) > 0
            )
        return status == "completed"

    def _previous_runs(self, entries: List[Dict[str, Any]]) -> Dict[str, Optional[Dict[str, Any]]]:
        """For each run (entries newest first), the latest earlier run in its series with results."""

        latest: Dict[Tuple[str, ...], Dict[str, Any]] = {}
        previous: Dict[str, Optional[Dict[str, Any]]] = {}
        for entry in reversed(entries):
            previous[entry["row"]["id"]] = latest.get(entry["series"])
            if self._finished_with_results(entry):
                latest[entry["series"]] = entry
        return previous

    @staticmethod
    def _without_comparison(kind: str, summary: Dict[str, Any]) -> None:
        """No rates, deltas or change reasons for a run that is unfinished or has no results.

        Its counts stay. Without this, a cancelled or still running run would
        read as 0% visibility and as a meaningful drop.
        """

        if kind == "ai_citations":
            summary.update({
                "mention_rate": None,
                "overall_score": None,
                "overall_band": None,
                "platform_rates": {},
                "delta_mention_rate": None,
                "platform_deltas": {},
            })
            metrics = summary.get("visibility_metrics")
            if isinstance(metrics, dict):
                summary["visibility_metrics"] = {
                    **metrics,
                    "mention_rate": None,
                    "overall_score": None,
                    "overall_band": None,
                }
        else:
            summary.update({
                "overall_score": None,
                "overall_band": None,
                "delta_overall_score": None,
                "band_changed": False,
            })
        summary["meaningful_change"] = False
        summary["meaningful_change_reasons"] = []

    def _summaries(
        self,
        entries: List[Dict[str, Any]],
        previous: Mapping[str, Optional[Dict[str, Any]]],
    ) -> List[Dict[str, Any]]:
        """Run summaries for entries, each compared with its previous run when it can be."""

        needed = list(entries)
        for entry in entries:
            earlier = previous.get(entry["row"]["id"])
            if earlier is not None and self._finished_with_results(entry):
                needed.append(earlier)
        rows = self._summary_rows(needed)
        summaries = []
        for entry in entries:
            run = rows.get(entry["row"]["id"])
            if run is None:
                continue
            kind = entry["kind"]
            test = self._pseudo_test(kind, entry["row"])
            earlier = previous.get(entry["row"]["id"])
            if self._finished_with_results(entry):
                previous_run = rows.get(earlier["row"]["id"]) if earlier else None
                summary = views._build_mcp_run_summary(run, test, previous_run)
            else:
                summary = views._build_mcp_run_summary(run, test, None)
                self._without_comparison(kind, summary)
                summary["previous_run_id"] = earlier["row"]["id"] if earlier else None
            summary["detail_tool"] = self._detail_tool(kind)
            summaries.append(summary)
        return summaries

    def _run_summaries(self, request: _Request) -> Dict[str, Any]:
        safe_days = max(1, min(int(request.days or 30), 30))
        safe_limit = max(1, min(int(request.limit or 50), 100))
        since_iso = _days_ago_iso(safe_days)
        if views._mcp_text(request.test_id).strip():
            raise LocalBackendError(
                f"{_SAVED_TESTS_REASON} Leave test_id out to scan local runs."
            )
        test_type = views._mcp_text(request.test_type).strip() or None
        if test_type and test_type not in HOSTED_MCP_TEST_TYPES:
            raise LocalBackendError("test_type must be content_intelligence or ai_citations")
        brand_name = views._mcp_text(request.brand_name).strip().lower() or None

        entries = self._run_entries(test_type)
        previous = self._previous_runs(entries)
        if brand_name:
            entries = [
                entry for entry in entries
                if entry["kind"] == "ai_citations"
                and views._mcp_text(entry["row"].get("target_entity")).strip().lower() == brand_name
            ]
        visible = [
            entry for entry in entries
            if views._mcp_text(entry["row"].get("created_at")) >= since_iso
        ][:safe_limit]
        return {
            "days": safe_days,
            "limit": safe_limit,
            "test_id": None,
            "summaries": self._summaries(visible, previous),
            "excluded_test_types": list(_EXCLUDED_TEST_TYPES),
        }

    def _reports_by_url(self, request: _Request) -> Dict[str, Any]:
        lookup_url = views._mcp_text(request.url).strip()
        if not lookup_url:
            raise LocalBackendError("url is required")
        lookup_keys = views._mcp_url_lookup_keys(lookup_url)
        if not lookup_keys:
            raise LocalBackendError("url is invalid")
        safe_days = max(1, min(int(request.days or 90), 365))
        safe_limit = max(1, min(int(request.limit or 5), 20))
        test_type = views._mcp_text(request.test_type).strip() or None
        if test_type and test_type not in HOSTED_MCP_TEST_TYPES:
            raise LocalBackendError("test_type must be content_intelligence or ai_citations")

        # The lookup itself ignores letter case and the query, like the
        # engine's; each series it finds is listed on its own.
        entries = self._run_entries(test_type)
        previous = self._previous_runs(entries)
        series_entries: Dict[Tuple[str, ...], List[Dict[str, Any]]] = {}
        for entry in entries:
            if lookup_keys & views._mcp_url_lookup_keys(entry["row"].get("url")):
                series_entries.setdefault(entry["series"], []).append(entry)

        since_iso = _days_ago_iso(safe_days)
        matches = []
        for group in series_entries.values():
            latest = group[0]
            kind = latest["kind"]
            finished = [
                entry for entry in group
                if views._mcp_text(entry["row"].get("status")) not in ("queued", "running")
            ]
            test = {
                **self._pseudo_test(kind, latest["row"]),
                "status": latest["row"].get("status"),
                "last_run": finished[0]["row"].get("created_at") if finished else None,
                "created_at": group[-1]["row"].get("created_at"),
                "updated_at": latest["row"].get("created_at"),
                "match_type": "normalized_url",
            }
            window = [
                entry for entry in group
                if views._mcp_text(entry["row"].get("created_at")) >= since_iso
            ][:safe_limit]
            matches.append({"test": test, "runs": self._summaries(window, previous)})
        return {
            "url": lookup_url,
            "test_type": test_type,
            "days": safe_days,
            "limit": safe_limit,
            "match_count": len(matches),
            "matches": matches,
            "excluded_test_types": list(_EXCLUDED_TEST_TYPES),
        }
