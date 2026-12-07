from __future__ import annotations

# Load .env file BEFORE any other imports that read os.environ
from dotenv import load_dotenv
load_dotenv()

import functools
import hashlib
import logging
import math
import os
import hmac
import re
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from typing import Annotated, Any, Dict, Iterable, List, Optional
from urllib.parse import urlsplit
from contextvars import ContextVar
from contextlib import asynccontextmanager, contextmanager
from uuid import UUID, uuid4

import jwt
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import BaseModel, Field

from sleepwalker.core import process_url
from sleepwalker.ca_serializer import (
    serialize_for_content_analysis,
    content_view_has_substance,
)
from sleepwalker.ca_trends import discover_trends
from sleepwalker.ca_scoring import score_content
from sleepwalker.ca_compare import compare_ca_results
from sleepwalker.ca_prompt_satisfaction import analyze_prompt_satisfaction
from sleepwalker.ac_prompts import generate_prompts as generate_ac_prompts
from sleepwalker.ac_query import query_citations, _is_errored_result, _build_summary, _parse_platforms
from sleepwalker.search_trace import normalize_search_trace, without_search_trace, without_source_lists
from sleepwalker.storable import storable_json
from sleepwalker.actions import (
    ActionActor,
    ActionDecision,
    CONTENT_INTELLIGENCE_RUNS_CREATE,
    CONTENT_INTELLIGENCE_RUNS_CREATE_SCOPE,
    DEFAULT_ACTION_LIMITS,
    VISIBILITY_PLATFORM_ALIASES,
    VISIBILITY_RUNS_CREATE,
    VISIBILITY_RUNS_CREATE_SCOPE,
    VisibilityProbe,
    VisibilityProbeRequest,
    VisibilityRunRequest,
    authorize_visibility_run,
    build_visibility_requested_work,
    expand_visibility_probes,
    probe_credit_units,
    sanitize_models_map,
    validate_saved_visibility_test,
)
from sleepwalker.ac_models import (
    VISIBILITY_MODEL_CATALOG,
    default_model_for_platform,
    model_credit_units,
    visibility_model_catalog_payload,
    visibility_model_roles_payload,
)
from sleepwalker.provider_health import (
    PLATFORMS as _PROVIDER_PLATFORMS,
    RUNS_PER_PLATFORM as _PROVIDER_HEALTH_RUNS_PER_PLATFORM,
    TERMINAL_VISIBILITY_PROBE_STATUSES as _PROVIDER_HEALTH_TERMINAL_PROBE_STATUSES,
    compute_provider_health,
)
from sleepwalker.url_safety import UnsafeURL, validate_public_http_url
from notifications import notify_test_result, smtp_config_problem
from secret_policy import optional_strong_secret
from mcp_security import (
    DEFAULT_MCP_SCOPES,
    MCP_WRITE_SCOPES,
    SUPPORTED_MCP_SCOPES,
    generate_mcp_token,
    hash_mcp_token,
    normalize_scopes,
    token_display_prefix,
)
from api_security import (
    API_READ_SCOPES,
    API_CONTENT_SCORE_SCOPE,
    API_CONTENT_RUNS_CREATE_SCOPE,
    API_CONTENT_TRENDS_DISCOVER_SCOPE,
    API_PAGES_CONTENT_SERIALIZE_SCOPE,
    API_RUNS_READ_SCOPE,
    API_TESTS_READ_SCOPE,
    API_VISIBILITY_PROMPTS_SUGGEST_SCOPE,
    API_VISIBILITY_RUNS_CREATE_SCOPE,
    API_WRITE_SCOPES,
    SUPPORTED_API_SCOPES,
    ApiAuthError,
    ApiKeyRecord,
    api_key_display_prefix,
    bounded_audit_metadata,
    generate_api_key,
    hash_api_key,
    is_plausible_api_key,
    normalize_api_scopes,
    record_api_audit_event,
    validate_api_key,
)

logger = logging.getLogger(__name__)


_CI_ALERT_BAND_THRESHOLDS = [85, 70, 55, 40]
HOSTED_MCP_TEST_TYPES = {"content_intelligence", "ai_citations"}
CI_ANALYSIS_DEPTH_SCORE = "score"
CI_ANALYSIS_DEPTH_FULL = "full"
SUPPORTED_CI_ANALYSIS_DEPTHS = {CI_ANALYSIS_DEPTH_SCORE, CI_ANALYSIS_DEPTH_FULL}

CREDIT_ESTIMATE_PAGE_CONTENT_SERIALIZE = Decimal("1.00")
CREDIT_ESTIMATE_VISIBILITY_PROMPTS_SUGGEST = Decimal("1.00")
CREDIT_ESTIMATE_CONTENT_TRENDS_DISCOVER = Decimal("1.00")
CREDIT_ESTIMATE_CONTENT_SCORE_WITH_TRENDS = Decimal("2.00")
CREDIT_ESTIMATE_CONTENT_SCORE_WITH_DISCOVERY = Decimal("3.00")
CREDIT_ESTIMATE_CONTENT_RUN_SCORE = Decimal("3.00")
CREDIT_ESTIMATE_CONTENT_RUN_FULL = Decimal("6.00")


def _env_text(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _env_flag(name: str, default: bool) -> bool:
    """Read an on/off switch. Unset or blank keeps the default."""

    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer") from exc


def _env_list(name: str, default: str) -> List[str]:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        raw = default
    return [item.strip() for item in raw.split(",") if item.strip()]


# --- Supabase ---
# The service role key bypasses RLS. The engine uses it to read and write
# tests, runs and queues on behalf of the authenticated user.
SUPABASE_URL = _env_text("SUPABASE_URL").rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = _env_text("SUPABASE_SERVICE_ROLE_KEY")

# Optional HS256 verification of Supabase access tokens, for the Supabase CLI
# local stack and projects without asymmetric signing keys. When unset, only
# ES256/RS256 tokens verified through the project's JWKS are accepted.
SUPABASE_JWT_SECRET = _env_text("SUPABASE_JWT_SECRET")
# Optional: when set, a token's iss claim must equal this value.
SUPABASE_JWT_ISSUER = _env_text("SUPABASE_JWT_ISSUER")
_MIN_JWT_SECRET_LENGTH = 32
if SUPABASE_JWT_SECRET and len(SUPABASE_JWT_SECRET) < _MIN_JWT_SECRET_LENGTH:
    raise RuntimeError(
        f"SUPABASE_JWT_SECRET must be at least {_MIN_JWT_SECRET_LENGTH} characters"
    )
# SHA-256 of the JWT secret that the Supabase CLI gives every local stack. The
# value is published in the CLI's source, so anyone can sign access tokens with
# it. Only the hash is kept here, so the value never appears in code or logs.
_SUPABASE_CLI_DEFAULT_JWT_SECRET_SHA256 = "a064b502e61d27e94b8717290e5e1b32e36720e9fbdf952ec81a84c07128cb37"  # gitleaks:allow


def _is_well_known_jwt_secret(secret: str) -> bool:
    if not secret:
        return False
    digest = hashlib.sha256(secret.encode("utf-8")).hexdigest()
    return hmac.compare_digest(digest, _SUPABASE_CLI_DEFAULT_JWT_SECRET_SHA256)

# --- Shared secrets for internal callers ---
# Each one is optional: when unset, its routes stay closed. When set, it must
# be long and random (see secret_policy.py) or the engine refuses to start.
SCHEDULER_SECRET = optional_strong_secret("SCHEDULER_SECRET") or ""
# Lets the MCP server act for the user its token belongs to. Treat it like the
# service role key.
ENGINE_INTERNAL_MCP_SECRET = optional_strong_secret("ENGINE_INTERNAL_MCP_SECRET") or ""
VISIBILITY_WORKER_SECRET = optional_strong_secret("VISIBILITY_WORKER_SECRET") or ""

# Max tests to process per scheduler tick (prevents timeout on large backlogs)
SCHEDULER_BATCH_SIZE = _env_int("SCHEDULER_BATCH_SIZE", 5)

# API and MCP audit rows older than this many days are deleted by the
# scheduler tick, at most once a day. Zero or less turns pruning off.
AUDIT_RETENTION_DAYS = _env_int("AUDIT_RETENTION_DAYS", 90)

# Larger request bodies are refused with 413 before any handler runs.
MAX_REQUEST_BODY_BYTES = _env_int("MAX_REQUEST_BODY_BYTES", 2 * 1024 * 1024)

# Per-user guard for backend-owned manual runs. This protects the engine from one
# account opening multiple tabs or bypassing the UI and starting too many runs at
# once. The count is per process; move it to a database lease before running
# several engine instances.
_MAX_ACTIVE_MANAGED_RUNS_PER_USER = _env_int("MAX_ACTIVE_MANAGED_RUNS_PER_USER", 3)
_active_managed_runs_by_user: Dict[str, int] = {}
_active_managed_runs_lock = threading.Lock()

# The same kind of guard for one-off actions that fetch a page while the
# request waits (serialization, prompt suggestions, trend discovery, content
# scoring). It applies to every caller: console sessions, API keys and MCP
# tokens. Zero or less turns it off. Also counted per process.
_MAX_ACTIVE_PAGE_ACTIONS_PER_USER = _env_int("MAX_ACTIVE_PAGE_ACTIONS_PER_USER", 3)
_active_page_actions_by_user: Dict[str, int] = {}
_active_page_actions_lock = threading.Lock()

# Non-reentrant guard so two overlapping scheduler ticks cannot process the same
# due test concurrently (which would double-reserve/settle its credits, duplicate
# the run row, and double-send its alert). See scheduler_tick.
_scheduler_tick_lock = threading.Lock()

# --- Feature gates ---
ENABLE_API_DOCS = _env_flag("ENABLE_API_DOCS", False)
# Queued AI Visibility runs and the model catalog (API and MCP).
ENABLE_VISIBILITY_ACTION_ENDPOINTS = _env_flag("ENABLE_VISIBILITY_ACTION_ENDPOINTS", True)
# Queued Content Intelligence runs and the four toolbox actions (API and MCP).
ENABLE_TOOLBOX_ACTION_ENDPOINTS = _env_flag("ENABLE_TOOLBOX_ACTION_ENDPOINTS", True)
# Both internal worker routes.
ENABLE_VISIBILITY_PROBE_WORKER = _env_flag("ENABLE_VISIBILITY_PROBE_WORKER", True)
# Credit enforcement. On by default: work the user's balance cannot cover is
# refused, and credits are reserved before work starts and settled after it.
# Turning a switch off removes the balance check for that kind of work, so any
# account could spend on your provider keys without limit.
ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT = _env_flag("ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT", True)
ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT = _env_flag("ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT", True)
# Write scopes for new MCP tokens and API keys. Set to false to issue only
# read-only credentials.
ENABLE_MCP_WRITE_TOKEN_SCOPES = _env_flag("ENABLE_MCP_WRITE_TOKEN_SCOPES", True)
ENABLE_API_KEY_WRITE_SCOPES = _env_flag("ENABLE_API_KEY_WRITE_SCOPES", True)
API_KEY_RATE_LIMIT_PER_HOUR = _env_int("API_KEY_RATE_LIMIT_PER_HOUR", 300)

# Browser origins allowed to call the engine (the console).
ENGINE_CORS_ORIGINS = _env_list(
    "ENGINE_CORS_ORIGINS",
    "http://localhost:3000,http://127.0.0.1:3000",
)

# Fail fast on configuration that cannot work. Tests import the module without
# Supabase credentials and replace the client.
_RUNNING_UNDER_PYTEST = "pytest" in sys.modules
if not _RUNNING_UNDER_PYTEST:
    _missing_required = [
        name
        for name, value in (
            ("SUPABASE_URL", SUPABASE_URL),
            ("SUPABASE_SERVICE_ROLE_KEY", SUPABASE_SERVICE_ROLE_KEY),
        )
        if not value
    ]
    if _missing_required:
        raise RuntimeError(
            "Missing required configuration: " + ", ".join(_missing_required)
        )
_smtp_problem = smtp_config_problem()
if _smtp_problem:
    raise RuntimeError(_smtp_problem)

# Context variable to store authenticated user info for the current request
_current_user: ContextVar[Optional[Dict[str, Any]]] = ContextVar("current_user", default=None)


class _RequestBodyTooLarge(HTTPException):
    def __init__(self) -> None:
        super().__init__(status_code=413, detail="Request body too large")


async def _send_request_body_too_large(send) -> None:
    body = b'{"detail":"Request body too large"}'
    await send({
        "type": "http.response.start",
        "status": 413,
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
            (b"connection", b"close"),
        ],
    })
    await send({"type": "http.response.body", "body": body})


class _RequestBodyLimitMiddleware:
    """Refuse request bodies larger than ``max_bytes`` with 413.

    Content-Length is checked before the request reaches a handler. Bodies
    sent without it are counted while they stream in, so chunked uploads hit
    the same limit.
    """

    def __init__(self, app, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http" or self.max_bytes <= 0:
            await self.app(scope, receive, send)
            return

        for name, value in scope.get("headers") or ():
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    break
                if declared > self.max_bytes:
                    await _send_request_body_too_large(send)
                    return
                break

        received = 0
        response_started = False

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message.get("type") == "http.request":
                received += len(message.get("body") or b"")
                if received > self.max_bytes:
                    raise _RequestBodyTooLarge()
            return message

        async def tracking_send(message) -> None:
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _RequestBodyTooLarge:
            if response_started:
                raise
            await _send_request_body_too_large(send)


@asynccontextmanager
async def _lifespan(_app):
    _init_engine()
    yield


class _StorableJSONResponse(JSONResponse):
    """JSON response that does not fail on a character it cannot encode.

    A lone surrogate from a provider (see sleepwalker/storable.py) would make
    encoding the response raise after the work, and any credits, already
    happened. Only then is the body cleaned and encoded again.
    """

    def render(self, content: Any) -> bytes:
        try:
            return super().render(content)
        except UnicodeEncodeError:
            return super().render(storable_json(content))


app = FastAPI(
    title="Sleepwalker Engine API",
    default_response_class=_StorableJSONResponse,
    version="0.1.0",
    docs_url="/docs" if ENABLE_API_DOCS else None,
    redoc_url="/redoc" if ENABLE_API_DOCS else None,
    openapi_url="/openapi.json" if ENABLE_API_DOCS else None,
    lifespan=_lifespan,
)



@app.exception_handler(StarletteHTTPException)
async def _storable_http_exception_handler(request: Request, exc: StarletteHTTPException):
    """FastAPI's error response, cleaned when its text cannot be encoded.

    Error details can quote provider or page text. A lone surrogate in it would
    turn the intended error into a 500.
    """

    try:
        return await http_exception_handler(request, exc)
    except UnicodeEncodeError:
        return _StorableJSONResponse(
            {"detail": exc.detail},
            status_code=exc.status_code,
            headers=getattr(exc, "headers", None),
        )


@app.exception_handler(RequestValidationError)
async def _storable_validation_exception_handler(request: Request, exc: RequestValidationError):
    """FastAPI's 422 response, cleaned when the rejected input cannot be encoded."""

    try:
        return await request_validation_exception_handler(request, exc)
    except UnicodeEncodeError:
        return _StorableJSONResponse({"detail": jsonable_encoder(exc.errors())}, status_code=422)


# Added before CORS so CORS wraps it and 413 responses carry CORS headers.
app.add_middleware(_RequestBodyLimitMiddleware, max_bytes=MAX_REQUEST_BODY_BYTES)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ENGINE_CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> Dict[str, Any]:
    """Public liveness endpoint for health checks and smoke tests."""

    return {
        "status": "healthy",
        "service": "sleepwalker-engine",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }




# Size caps for request fields that end up stored in the database. They sit
# above the action limits in sleepwalker/actions.py, so ordinary oversize
# requests still get the specific validation error from there.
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


class ContentRunCreateRequest(BaseModel):
    """Create a standalone queued Content Intelligence run for a direct URL."""

    url: str = Field(..., max_length=MAX_URL_CHARS, description="Target URL to analyse")
    language: str = Field("en", max_length=20)
    country: str = Field("US", max_length=20)
    analysis_depth: str = Field(
        CI_ANALYSIS_DEPTH_FULL,
        max_length=20,
        description="Content Intelligence depth: score|full",
    )
    idempotency_key: Optional[str] = Field(None, max_length=160)


class ContentRunCreateResponse(BaseModel):
    """Queued standalone Content Intelligence run handle."""

    action_decision_id: str
    run_id: str
    status: str
    estimated_credits: str
    analysis_depth: str


class ContentRunListItem(BaseModel):
    """Compact standalone CI run record for list views and polling."""

    run_id: str
    status: str
    source: Optional[str] = None
    created_at: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    url: str
    language: str
    country: str
    analysis_depth: str
    overall_score: Optional[int] = None
    overall_band: Optional[str] = None
    estimated_credits: str
    settled_credits: str
    explanation: Optional[str] = None


class ContentRunListResponse(BaseModel):
    runs: List[ContentRunListItem] = Field(default_factory=list)
    limit: int
    has_more: bool = False
    next_starting_after: Optional[str] = None


class ContentRunStatusResponse(ContentRunListItem):
    """Status and optional result view for a standalone CI run."""

    action_decision_id: Optional[str] = None
    test_id: Optional[str] = None
    ca_result: Optional[Dict[str, Any]] = None


class ManagedTestRunResponse(BaseModel):
    """Canonical response for a backend-owned manual test run."""

    test_id: str
    test_type: str
    status: str
    explanation: str
    url: str
    timestamp: str
    rule: Optional[str] = None
    run_id: Optional[str] = None
    run_dir: Optional[str] = None
    engine_mode: Optional[str] = None
    overall_score: Optional[int] = None
    overall_band: Optional[str] = None
    ca_result: Dict[str, Any] = Field(default_factory=dict)
    billing: Optional[Dict[str, Any]] = None


class VisibilityProbeInput(BaseModel):
    """Explicit AI Visibility probe request."""

    prompt: str = Field(..., min_length=1, max_length=2000)
    platform: str = Field(..., min_length=1, max_length=40)
    model: Optional[str] = Field(None, max_length=120)
    language: Optional[str] = Field(None, max_length=20)
    country: Optional[str] = Field(None, max_length=20)
    target_entity: Optional[str] = Field(None, max_length=200)


class VisibilityRunCreateRequest(BaseModel):
    """Create a governed AI Visibility run from a matrix or explicit probes."""

    url: str = Field(..., max_length=MAX_URL_CHARS, description="Target URL to test")
    target_entity: str = Field(..., min_length=1, max_length=200)
    prompts: List[_PromptText] = Field(default_factory=list, max_length=MAX_LIST_ITEMS)
    platforms: List[_ShortText] = Field(default_factory=list, max_length=20)
    probes: List[VisibilityProbeInput] = Field(default_factory=list, max_length=1000)
    competitors: List[_NameText] = Field(default_factory=list, max_length=50)
    language: str = Field("en", max_length=20)
    country: str = Field("US", max_length=20)
    idempotency_key: Optional[str] = Field(None, max_length=160)
    # Matrix-mode per-platform model overrides, e.g. {"openai": "gpt-6.1-sol"}.
    # Validated against the visibility model catalog in actions.py; explicit
    # probes use probes[].model instead. GET /v1/visibility/models lists ids.
    models: Optional[Dict[_ShortText, _ModelId]] = Field(None, max_length=20)


class VisibilityRunCreateResponse(BaseModel):
    """Queued visibility run persisted through the governed action boundary."""

    action_decision_id: str
    run_id: str
    status: str
    estimated_credits: str
    reserved_credits: str = "0.00"
    probe_count: int
    queued_probe_count: int = 0
    skipped_probe_count: int = 0
    skipped_reason: Optional[str] = None
    prompt_count: int
    platform_count: int


class VisibilityModelCatalogResponse(BaseModel):
    """Selectable AI models per visibility platform, from the model catalog.

    ``roles`` is the total {platform: {default|latest|prior: model_id}} table:
    every listed platform fills every role (slots may share a model), so
    clients and agents can select by role keyword without per-platform gap
    handling. Only platforms with a configured provider API key are listed.
    """

    platforms: Dict[str, List[Dict[str, Any]]]
    roles: Dict[str, Dict[str, str]]


class VisibilityRunStatusResponse(BaseModel):
    """Status and optional result view for a queued visibility run."""

    run_id: str
    action_decision_id: Optional[str] = None
    status: str
    source: Optional[str] = None
    created_at: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    url: str
    target_entity: str
    language: str
    country: str
    requested_probe_count: int
    queued_probe_count: int
    running_probe_count: int
    succeeded_probe_count: int
    errored_probe_count: int
    cancelled_probe_count: int
    estimated_credits: str
    reserved_credits: str
    settled_credits: str
    summary: Dict[str, Any] = Field(default_factory=dict)
    ca_result: Optional[Dict[str, Any]] = None
    probes: List[Dict[str, Any]] = Field(default_factory=list)


class VisibilityRunCancelResponse(BaseModel):
    """Result of cancelling the queued remainder of a visibility run.

    ``cancelled_now`` counts probes this call flipped to cancelled.
    ``released_credits`` is what the run reservation released in this call.
    When ``billing_pending`` is true, probes a worker is still executing must
    finish first; the release normally happens on the last probe completion,
    and a repeat cancel forces out anything a crashed worker stranded. Poll
    the run status endpoint until terminal; released equals reserved minus
    settled.
    """

    run_id: str
    status: str
    already_terminal: bool = False
    cancelled_now: int = 0
    queued_probe_count: int = 0
    running_probe_count: int = 0
    succeeded_probe_count: int = 0
    errored_probe_count: int = 0
    cancelled_probe_count: int = 0
    settled_credits: str = "0.00"
    released_credits: str = "0.00"
    billing_pending: bool = False


class VisibilityRunListItem(BaseModel):
    """Compact visibility run record for list views and polling clients."""

    run_id: str
    status: str
    source: Optional[str] = None
    created_at: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    url: str
    target_entity: str
    language: str
    country: str
    requested_probe_count: int
    queued_probe_count: int
    running_probe_count: int
    succeeded_probe_count: int
    errored_probe_count: int
    cancelled_probe_count: int
    estimated_credits: str
    settled_credits: str
    summary: Dict[str, Any] = Field(default_factory=dict)


class VisibilityRunListResponse(BaseModel):
    runs: List[VisibilityRunListItem] = Field(default_factory=list)
    limit: int
    has_more: bool = False
    next_starting_after: Optional[str] = None


class VisibilityProbeWorkerRequest(BaseModel):
    """Claim and process one bounded batch of queued visibility probes."""

    worker_id: str = Field(..., min_length=1, max_length=120)
    platform: Optional[str] = Field(None, max_length=40)
    limit: int = Field(20, ge=1, le=50)
    lease_seconds: int = Field(300, ge=30, le=1800)
    max_attempts: int = Field(3, ge=1, le=10)


class VisibilityProbeWorkerResponse(BaseModel):
    claimed_count: int
    completed_count: int
    errored_count: int
    completion_error_count: int
    compatibility_error_count: int
    completed_probe_ids: List[Any] = Field(default_factory=list)
    refreshed_run_ids: List[Any] = Field(default_factory=list)


class ContentRunWorkerRequest(BaseModel):
    """Claim and process one bounded batch of queued MCP Content Intelligence runs."""

    worker_id: str = Field(..., min_length=1, max_length=120)
    limit: int = Field(5, ge=1, le=20)
    lease_seconds: int = Field(900, ge=60, le=3600)


class ContentRunWorkerResponse(BaseModel):
    claimed_count: int
    completed_count: int
    errored_count: int
    skipped_count: int
    completed_run_ids: List[Any] = Field(default_factory=list)
    errored_run_ids: List[Any] = Field(default_factory=list)


class MCPTokenCreateRequest(BaseModel):
    """Create a per-user MCP token. Raw token is returned once."""

    name: str = Field("Claude", min_length=1, max_length=80)
    expires_at: Optional[str] = Field(
        None,
        max_length=64,
        description="Optional ISO timestamp when the token expires",
    )
    scopes: Optional[List[_NameText]] = Field(
        None,
        max_length=50,
        description="Optional MCP scopes. Defaults to read-only tests:read and runs:read.",
    )


class MCPTokenListResponse(BaseModel):
    tokens: List[Dict[str, Any]] = Field(default_factory=list)


class ACGeneratePromptsRequest(BaseModel):
    """Request to generate AI Citations prompts for a URL."""
    url: str = Field(..., max_length=MAX_URL_CHARS, description="Target URL to extract content from")
    brand_name: str = Field(..., max_length=MAX_NAME_CHARS, description="Brand/company name to track")
    language: Optional[str] = Field(None, max_length=20, description="ISO 639-1 language code (e.g., 'nl', 'ja', 'de') for prompt language")
    country: Optional[str] = Field(None, max_length=20, description="ISO 3166-1 country code (e.g., 'NL', 'JP', 'EE') for market context")


class MCPTokenCreateResponse(BaseModel):
    token: str
    token_record: Dict[str, Any]


class APIKeyCreateRequest(BaseModel):
    """Create a per-user public API key. Raw key is returned once."""

    name: str = Field("API key", min_length=1, max_length=80)
    expires_at: Optional[str] = Field(
        None,
        max_length=64,
        description="Optional ISO timestamp when the key expires",
    )
    scopes: Optional[List[_NameText]] = Field(
        None,
        max_length=50,
        description="Optional API scopes. Defaults to the full Sleepwalker API action surface.",
    )


class APIKeyListResponse(BaseModel):
    keys: List[Dict[str, Any]] = Field(default_factory=list)


class APIKeyCreateResponse(BaseModel):
    key: str
    key_record: Dict[str, Any]


class PageContentSerializeRequest(BaseModel):
    """Serialize one page into Sleepwalker's normalized content view."""

    url: str = Field(..., min_length=1, max_length=MAX_URL_CHARS)
    extraction_mode: Optional[str] = Field("ssr", max_length=20, description="ssr, csr, or full")
    max_chars: Optional[int] = Field(12000, ge=1, le=25000)
    offset: Optional[int] = Field(0, ge=0)


class ContentTrendDiscoveryRequest(BaseModel):
    """Discover compact Content Intelligence trends for one URL."""

    url: str = Field(..., min_length=1, max_length=MAX_URL_CHARS)
    extraction_mode: Optional[str] = Field("ssr", max_length=20, description="ssr, csr, or full")
    language: Optional[str] = Field("en", max_length=20)
    country: Optional[str] = Field("US", max_length=20)


class ContentScoreRequest(BaseModel):
    """Score one URL with Content Intelligence without saving a run."""

    url: str = Field(..., min_length=1, max_length=MAX_URL_CHARS)
    extraction_mode: Optional[str] = Field("ssr", max_length=20, description="ssr, csr, or full")
    industry: Optional[str] = Field(None, max_length=MAX_NAME_CHARS)
    trends: Optional[List[Dict[str, Any]]] = Field(None, max_length=20)
    language: Optional[str] = Field("en", max_length=20)
    country: Optional[str] = Field("US", max_length=20)


class InternalMCPRequest(BaseModel):
    """Internal request from the MCP server after MCP token validation."""

    user_id: str = Field(..., min_length=1, max_length=MAX_ID_CHARS)
    token_id: Optional[str] = Field(None, max_length=MAX_ID_CHARS)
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
    probes: List[VisibilityProbeInput] = Field(default_factory=list, max_length=1000)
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


def _sanitize_mcp_ca_result(ca_result: Any) -> Any:
    """Return the UI-visible CI/AC payload for MCP callers.

    MCP is authenticated per user and should expose the same owned run-result
    content the user can see in Sleepwalker, including AI response text,
    recommended prompts, gaps, trend explanations, citations, and scoring
    details. Backend-only artifacts are stripped elsewhere.
    """

    if not isinstance(ca_result, dict):
        return ca_result
    return dict(ca_result)


def _mcp_text(value: Any) -> str:
    return "" if value is None else str(value)


def _mcp_test_type_label(test_type: Any) -> str:
    value = _mcp_text(test_type)
    if value == "ai_citations":
        return "AI Visibility"
    if value == "content_intelligence":
        return "Content Intelligence"
    return value or "Unknown"


def _mcp_string_list(value: Any) -> List[str]:
    return [_mcp_text(item) for item in value] if isinstance(value, list) else []


def _mcp_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _mcp_is_errored_ac_result(result: Dict[str, Any]) -> bool:
    return bool(str(result.get("error") or "").strip()) or not bool(str(result.get("response_text") or ""))


def _mcp_ac_summary(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    successful = [item for item in results if not _mcp_is_errored_ac_result(item)]
    total = len(successful)
    mentioned = sum(1 for item in successful if item.get("mentioned") or _mcp_mention_types(item))
    return {
        "total_prompts": total,
        "mentioned_count": mentioned,
        "mention_rate": int(math.ceil((mentioned / total) * 100)) if total else 0,
        "errored_count": len(results) - total,
        "attempted_count": len(results),
        "brand_in_body_count": sum(1 for item in successful if _mcp_dict(item.get("body_mentions")).get("brand_mentioned")),
        "brand_in_citations_count": sum(1 for item in successful if _mcp_dict(item.get("citation_mentions")).get("brand_mentioned")),
        "url_in_citations_count": sum(1 for item in successful if _mcp_dict(item.get("citation_mentions")).get("url_mentioned")),
        "domain_in_citations_count": sum(1 for item in successful if _mcp_dict(item.get("citation_mentions")).get("domain_mentioned")),
    }


def _classify_ac_visibility_band(score: int) -> str:
    """Map an AI Visibility mention-rate score to the shared band vocabulary."""
    if score >= 75:
        return "Strong"
    if score >= 50:
        return "Good"
    if score >= 25:
        return "Average"
    if score >= 10:
        return "Weak"
    return "Critical"


def _derive_ac_rollup(ca_result: Dict[str, Any]) -> tuple[Optional[int], Optional[str]]:
    """Return the generic score/band rollup for an AI Visibility result.

    For AC, the top-level score is the mention rate across successful probes.
    All-errored runs are intentionally left unscored so platform/provider
    failures do not look like 0% brand visibility.
    """
    if not isinstance(ca_result, dict):
        return None, None

    results = [item for item in (ca_result.get("results") or []) if isinstance(item, dict)]
    if results:
        summary = _build_summary(results, [])
    else:
        summary = _mcp_dict(ca_result.get("summary"))

    try:
        successful_count = int(summary.get("total_prompts") or 0)
    except (TypeError, ValueError):
        return None, None

    if successful_count <= 0:
        return None, None

    try:
        score = int(summary.get("mention_rate"))
    except (TypeError, ValueError):
        return None, None
    score = max(0, min(100, score))
    return score, _classify_ac_visibility_band(score)


def _ac_summary_with_rollup(
    results: List[Dict[str, Any]],
    competitors: Optional[List[str]] = None,
) -> Dict[str, Any]:
    summary = _build_summary(results, competitors or [])
    score, band = _derive_ac_rollup({"results": results, "summary": summary})
    if score is not None:
        summary["overall_score"] = score
        summary["overall_band"] = band
    return summary


def _mcp_mention_types(result: Dict[str, Any]) -> List[str]:
    body = _mcp_dict(result.get("body_mentions"))
    citation = _mcp_dict(result.get("citation_mentions"))
    labels: List[str] = []
    if body.get("brand_mentioned"):
        labels.append("Brand in body")
    if citation.get("brand_mentioned"):
        labels.append("Brand in citations")
    if body.get("url_mentioned"):
        labels.append("URL in body")
    if citation.get("url_mentioned"):
        labels.append("Exact URL in citations")
    if body.get("domain_mentioned"):
        labels.append("Domain in body")
    if citation.get("domain_mentioned"):
        labels.append("Domain in citations")
    return labels


def _mcp_domain_counts(results: List[Dict[str, Any]], *, max_items: int = 10) -> List[Dict[str, Any]]:
    counts: Dict[str, int] = {}
    for result in results:
        for citation in _mcp_string_list(result.get("citations")):
            try:
                domain = urlsplit(str(citation)).hostname or ""
            except Exception:
                domain = ""
            domain = domain.removeprefix("www.")
            if domain:
                counts[domain] = counts.get(domain, 0) + 1
    return [
        {"domain": domain, "count": count}
        for domain, count in sorted(counts.items(), key=lambda item: item[1], reverse=True)[:max_items]
    ]


def _mcp_competitor_mentions(results: List[Dict[str, Any]], competitors: List[str]) -> List[Dict[str, Any]]:
    stats = {name: {"name": name, "total_mentions": 0, "in_body": 0, "in_citations": 0} for name in competitors}
    for result in results:
        mentions = _mcp_dict(result.get("competitor_mentions"))
        in_body = _mcp_string_list(mentions.get("in_body"))
        in_citations = _mcp_string_list(mentions.get("in_citations"))
        for name in in_body:
            if name in stats:
                stats[name]["in_body"] += 1
                stats[name]["total_mentions"] += 1
        for name in in_citations:
            if name in stats:
                stats[name]["in_citations"] += 1
                if name not in in_body:
                    stats[name]["total_mentions"] += 1
    return sorted(stats.values(), key=lambda item: item["total_mentions"], reverse=True)


def _mcp_excerpt(value: Any, *, max_chars: int = 600) -> str:
    text = _mcp_text(value).strip()
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip() + "…"


def _mcp_score_number(value: Any) -> Any:
    if isinstance(value, dict):
        return value.get("score")
    return value


def _mcp_score_verdict(value: Any) -> Optional[str]:
    if isinstance(value, dict):
        return value.get("verdict")
    return None


def _mcp_compact_prompt_result(item: Dict[str, Any], index: int) -> Dict[str, Any]:
    citations = _mcp_string_list(item.get("citations"))
    response_text = _mcp_text(item.get("response_text"))
    return {
        "result_index": index,
        "platform": _mcp_text(item.get("platform") or "unknown"),
        "prompt": _mcp_text(item.get("prompt")),
        "mentioned": bool(item.get("mentioned") or _mcp_mention_types(item)),
        "mention_types": _mcp_mention_types(item),
        "citation_count": len(citations),
        "response_excerpt": _mcp_excerpt(response_text),
        "response_text_chars": len(response_text),
        "has_response_text": bool(response_text),
        "fetch_response_with": {"tool": "get_sleepwalker_prompt_response", "result_index": index},
        "error": item.get("error"),
        "body_mentions": _mcp_dict(item.get("body_mentions")),
        "citation_mentions": _mcp_dict(item.get("citation_mentions")),
        "competitor_mentions": _mcp_dict(item.get("competitor_mentions")),
    }


def _mcp_slice_text(value: Any, *, offset: int, max_chars: int) -> Dict[str, Any]:
    text = _mcp_text(value)
    safe_offset = max(0, min(offset, len(text)))
    safe_max = max(1, min(max_chars, 25000))
    end = min(len(text), safe_offset + safe_max)
    return {
        "response_text": text[safe_offset:end],
        "response_text_offset": safe_offset,
        "response_text_chars": len(text),
        "response_text_truncated": end < len(text),
        "next_offset": end if end < len(text) else None,
    }


def _mcp_score_delta(current: Any, previous: Any) -> Optional[int]:
    try:
        if current is None or previous is None:
            return None
        return int(current) - int(previous)
    except (TypeError, ValueError):
        return None


def _mcp_url_lookup_keys(url: Any) -> set[str]:
    """Return conservative URL keys for exact/trailing-slash/www lookup."""

    raw = _mcp_text(url).strip()
    if not raw:
        return set()
    candidate = raw if "://" in raw else f"https://{raw}"
    try:
        parsed = urlsplit(candidate)
    except Exception:
        return {raw.rstrip("/").lower()}
    host = (parsed.netloc or "").lower()
    path = (parsed.path or "/").rstrip("/") or "/"
    key = f"{host}{path}".lower()
    keys = {key}
    if host.startswith("www."):
        keys.add(f"{host[4:]}{path}".lower())
    elif host:
        keys.add(f"www.{host}{path}".lower())
    return keys


def _mcp_normalize_group_key(value: Any) -> str:
    text = re.sub(r"[^a-z0-9]+", " ", _mcp_text(value).lower()).strip()
    return re.sub(r"\s+", " ", text)


def _mcp_is_not_found_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(token in text for token in ("pgrst116", "0 rows", "no rows", "json object requested"))


def _mcp_platform_rates(results: List[Dict[str, Any]]) -> Dict[str, int]:
    rates: Dict[str, int] = {}
    for platform in sorted({_mcp_text(item.get("platform") or "unknown") for item in results}):
        platform_results = [item for item in results if _mcp_text(item.get("platform") or "unknown") == platform]
        rates[platform] = int(_ac_summary_with_rollup(platform_results).get("mention_rate") or 0)
    return rates


def _mcp_visibility_metrics(summary: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "mention_rate": summary.get("mention_rate"),
        "overall_score": summary.get("overall_score"),
        "overall_band": summary.get("overall_band"),
        "mentioned_count": summary.get("mentioned_count"),
        "total_prompts": summary.get("total_prompts"),
        "attempted_count": summary.get("attempted_count"),
        "errored_count": summary.get("errored_count"),
        "brand_in_body_count": summary.get("brand_in_body_count"),
        "brand_in_citations_count": summary.get("brand_in_citations_count"),
        "exact_url_in_citations_count": summary.get("url_in_citations_count"),
        "domain_in_citations_count": summary.get("domain_in_citations_count"),
    }


def _mcp_ci_summary_values(run: Dict[str, Any]) -> Dict[str, Any]:
    ca_result = _mcp_dict(run.get("ca_result"))
    scores = _mcp_dict(ca_result.get("scores"))
    trends_data = _mcp_dict(ca_result.get("trends"))
    prompt_gaps = [
        _mcp_text(item.get("gap"))
        for item in (ca_result.get("prompt_satisfaction") or [])
        if isinstance(item, dict) and item.get("gap")
    ]
    trend_gaps = [
        _mcp_text(item.get("gap"))
        for item in (scores.get("trend_scores") or [])
        if isinstance(item, dict) and item.get("gap")
    ]
    new_trends = [
        item for item in (_mcp_dict(ca_result.get("delta")).get("new_meaningful_trends") or [])
        if isinstance(item, dict)
    ]
    return {
        "overall_score": run.get("overall_score") if run.get("overall_score") is not None else scores.get("overall_score"),
        "overall_band": run.get("overall_band") or scores.get("overall_band"),
        "page_type": scores.get("page_type"),
        "industry": trends_data.get("industry"),
        "content_depth_score": _mcp_score_number(scores.get("sufficiency")),
        "content_depth_verdict": _mcp_score_verdict(scores.get("sufficiency")),
        "freshness_score": _mcp_score_number(scores.get("freshness")),
        "top_recommendations": _mcp_string_list(scores.get("top_recommendations"))[:3],
        "top_gaps": (prompt_gaps + trend_gaps)[:3],
        "new_meaningful_trends_count": len(new_trends),
    }


def _mcp_ac_summary_values(run: Dict[str, Any], test: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    ca_result = _mcp_dict(run.get("ca_result"))
    results = [item for item in (ca_result.get("results") or []) if isinstance(item, dict)]
    summary = _ac_summary_with_rollup(results) if results else _mcp_dict(ca_result.get("summary"))
    derived_score, derived_band = _derive_ac_rollup(ca_result)
    overall_score = run.get("overall_score") if run.get("overall_score") is not None else derived_score
    overall_band = run.get("overall_band") or derived_band
    test_competitors = _mcp_string_list((test or {}).get("competitors"))
    competitors = _mcp_string_list(
        ca_result.get("competitors") or _mcp_dict(ca_result.get("summary")).get("competitors_tracked") or test_competitors
    )
    top_domains = _mcp_domain_counts(results, max_items=10)
    competitor_mentions = _mcp_competitor_mentions(results, competitors)
    return {
        "competitors": competitors,
        "mention_rate": summary.get("mention_rate"),
        "overall_score": overall_score,
        "overall_band": overall_band,
        "platform_rates": _mcp_platform_rates(results),
        "errored_count": summary.get("errored_count"),
        "attempted_count": summary.get("attempted_count"),
        "mentioned_count": summary.get("mentioned_count"),
        "total_prompts": summary.get("total_prompts"),
        "brand_in_body_count": summary.get("brand_in_body_count"),
        "brand_in_citations_count": summary.get("brand_in_citations_count"),
        "exact_url_in_citations_count": summary.get("url_in_citations_count"),
        "domain_in_citations_count": summary.get("domain_in_citations_count"),
        "visibility_metrics": _mcp_visibility_metrics(summary),
        "top_competitor": _mcp_text(competitor_mentions[0].get("name")) if competitor_mentions and competitor_mentions[0].get("total_mentions") else None,
        "competitor_mentions_top_10": competitor_mentions[:10],
        "top_cited_domains": top_domains,
    }


def _build_mcp_run_summary(run: Dict[str, Any], test: Dict[str, Any], previous_run: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    test_type = _mcp_text(test.get("test_type"))
    base = {
        "run_id": run.get("id"),
        "test_id": run.get("test_id"),
        "test_name": test.get("name"),
        "test_type": test_type,
        "test_type_label": _mcp_test_type_label(test_type),
        "brand_name": test.get("brand_name"),
        "ai_platforms": test.get("ai_platforms"),
        "competitors": _mcp_string_list(test.get("competitors")),
        "language": test.get("language"),
        "country": test.get("country"),
        "url": run.get("url") or test.get("url"),
        "status": run.get("status"),
        "created_at": run.get("created_at"),
        "previous_run_id": previous_run.get("id") if previous_run else None,
        "has_full_result": isinstance(run.get("ca_result"), dict) and bool(run.get("ca_result")),
        "meaningful_change": False,
        "meaningful_change_reasons": [],
    }

    reasons: List[str] = []
    if test_type == "ai_citations":
        current = _mcp_ac_summary_values(run, test)
        previous = _mcp_ac_summary_values(previous_run, test) if previous_run else {}
        delta = _mcp_score_delta(current.get("mention_rate"), previous.get("mention_rate"))
        platform_deltas: Dict[str, int] = {}
        previous_platforms = previous.get("platform_rates") if isinstance(previous.get("platform_rates"), dict) else {}
        for platform, rate in current.get("platform_rates", {}).items():
            if platform in previous_platforms:
                platform_delta = _mcp_score_delta(rate, previous_platforms.get(platform))
                if platform_delta is not None:
                    platform_deltas[platform] = platform_delta
                    if previous_platforms.get(platform) and rate == 0:
                        reasons.append(f"{platform} visibility dropped to 0")
                    if previous_platforms.get(platform) == 0 and rate > 0:
                        reasons.append(f"{platform} visibility recovered from 0")
        if delta is not None and abs(delta) >= 10:
            reasons.append(f"mention rate changed by {delta:+d} points")
        if previous and current.get("top_competitor") != previous.get("top_competitor"):
            reasons.append("top competitor changed")
        attempted = int(current.get("attempted_count") or 0)
        errored = int(current.get("errored_count") or 0)
        if attempted and errored >= max(2, attempted // 2):
            reasons.append("high provider error count")
        base.update(current)
        base.update({"delta_mention_rate": delta, "platform_deltas": platform_deltas})

    elif test_type == "content_intelligence":
        current = _mcp_ci_summary_values(run)
        # Runs scored by different extraction engines are not comparable
        # (browser-era rows have no extraction_engine stamp). Mirror the
        # engine-aware baseline reset in compare_ca_results: suppress the
        # cross-engine comparison instead of reporting it as a change.
        comparable_previous = previous_run
        if previous_run:
            curr_engine = _mcp_dict(run.get("ca_result")).get("extraction_engine")
            prev_engine = _mcp_dict(previous_run.get("ca_result")).get("extraction_engine")
            if curr_engine and prev_engine != curr_engine:
                comparable_previous = None
                base["baseline_reset"] = True
        previous = _mcp_ci_summary_values(comparable_previous) if comparable_previous else {}
        delta = _mcp_score_delta(current.get("overall_score"), previous.get("overall_score"))
        if delta is not None and abs(delta) >= 10:
            reasons.append(f"overall score changed by {delta:+d} points")
        if previous and current.get("overall_band") != previous.get("overall_band"):
            reasons.append("overall band changed")
        if int(current.get("new_meaningful_trends_count") or 0) > 0:
            reasons.append("new meaningful trends detected")
        if _mcp_text(current.get("overall_band")).lower() in {"weak", "critical", "poor"}:
            reasons.append("overall band needs attention")
        base.update(current)
        base.update({
            "delta_overall_score": delta,
            "band_changed": bool(previous and current.get("overall_band") != previous.get("overall_band")),
        })

    base["meaningful_change"] = bool(reasons)
    base["meaningful_change_reasons"] = reasons
    return base


def _build_ci_mcp_view(run: Dict[str, Any], test: Dict[str, Any], ca_result: Dict[str, Any]) -> Dict[str, Any]:
    scores = _mcp_dict(ca_result.get("scores"))
    trends_data = _mcp_dict(ca_result.get("trends"))
    trend_descriptions = {
        _mcp_text(item.get("topic")): _mcp_text(item.get("description"))
        for item in (trends_data.get("trends") or [])
        if isinstance(item, dict) and item.get("topic")
    }
    new_trend_ids = {
        _mcp_text(item.get("canonical_id"))
        for item in (_mcp_dict(ca_result.get("delta")).get("new_meaningful_trends") or [])
        if isinstance(item, dict) and item.get("canonical_id")
    }
    prompt_items = []
    for item in ca_result.get("prompt_satisfaction") or []:
        if isinstance(item, dict):
            prompt_items.append({
                "prompt": _mcp_text(item.get("prompt")),
                "match_reason": _mcp_text(item.get("match_reason")),
                "gap": _mcp_text(item.get("gap")),
                "action": _mcp_text(item.get("action")),
            })
    trend_items = []
    for item in scores.get("trend_scores") or []:
        if isinstance(item, dict):
            topic = _mcp_text(item.get("topic"))
            canonical_id = _mcp_text(item.get("canonical_id"))
            trend_items.append({
                "topic": topic,
                "label": _mcp_text(item.get("topic_label")),
                "canonical_id": canonical_id,
                "description": trend_descriptions.get(topic, ""),
                "relevance": item.get("relevance"),
                "coverage": item.get("coverage"),
                "gap": _mcp_text(item.get("gap")),
                "action": _mcp_text(item.get("recommendation")),
                "action_label": _mcp_text(item.get("recommendation_label")),
                "is_new_meaningful_trend": bool(canonical_id and canonical_id in new_trend_ids),
            })
    recommendations = []
    labels = scores.get("top_recommendation_labels") or []
    for idx, recommendation in enumerate(scores.get("top_recommendations") or []):
        recommendations.append({
            "label": _mcp_text(labels[idx]) if idx < len(labels) else "",
            "recommendation": _mcp_text(recommendation),
        })
    return {
        "type": "content_intelligence",
        "type_label": _mcp_test_type_label("content_intelligence"),
        "test": {
            "id": test.get("id"),
            "name": test.get("name"),
            "url": test.get("url"),
            "language": test.get("language"),
            "country": test.get("country"),
            "type_label": _mcp_test_type_label("content_intelligence"),
        },
        "run": {"id": run.get("id"), "created_at": run.get("created_at"), "status": run.get("status")},
        "score_summary": {
            "overall_score": run.get("overall_score") if run.get("overall_score") is not None else scores.get("overall_score"),
            "overall_band": run.get("overall_band") or scores.get("overall_band"),
            "overall_score_note": scores.get("overall_score_note"),
            "explanation": run.get("explanation"),
            "page_type": scores.get("page_type"),
            "industry": trends_data.get("industry"),
            "content_depth": scores.get("sufficiency"),
            "content_freshness": scores.get("freshness"),
        },
        "matching_ai_prompts": prompt_items,
        "content_trends": trend_items,
        "recommendations": recommendations,
    }


def _build_ac_mcp_view(run: Dict[str, Any], test: Dict[str, Any], ca_result: Dict[str, Any]) -> Dict[str, Any]:
    results = [item for item in (ca_result.get("results") or []) if isinstance(item, dict)]
    summary = _mcp_dict(ca_result.get("summary"))
    competitors = _mcp_string_list(ca_result.get("competitors") or summary.get("competitors_tracked") or test.get("competitors"))
    platform_order = ["perplexity", "openai", "grok", "gemini"]
    platform_keys = sorted(
        {_mcp_text(item.get("platform") or "unknown") for item in results},
        key=lambda key: (platform_order.index(key) if key in platform_order else 999, key),
    )
    prompt_results = []
    for idx, item in enumerate(results):
        prompt_results.append(_mcp_compact_prompt_result(item, idx))
    platform_sections = []
    for platform in platform_keys:
        section_results = [item for item in results if _mcp_text(item.get("platform") or "unknown") == platform]
        section_summary = _ac_summary_with_rollup(section_results, competitors)
        platform_sections.append({
            "platform": platform,
            "summary": section_summary,
            "visibility_metrics": _mcp_visibility_metrics(section_summary),
            "top_cited_domains": _mcp_domain_counts(section_results),
            "competitor_mentions": _mcp_competitor_mentions(section_results, competitors),
        })
    effective_summary = summary or _ac_summary_with_rollup(results, competitors)
    return {
        "type": "ai_citations",
        "type_label": _mcp_test_type_label("ai_citations"),
        "test": {
            "id": test.get("id"),
            "name": test.get("name"),
            "url": test.get("url"),
            "brand_name": test.get("brand_name"),
            "ai_platforms": test.get("ai_platforms"),
            "competitors": _mcp_string_list(test.get("competitors") or competitors),
            "language": test.get("language"),
            "country": test.get("country"),
            "type_label": _mcp_test_type_label("ai_citations"),
        },
        "run": {"id": run.get("id"), "created_at": run.get("created_at"), "status": run.get("status")},
        "summary": effective_summary,
        "visibility_metrics": _mcp_visibility_metrics(effective_summary),
        "prompt_results": prompt_results,
        "platform_sections": platform_sections,
        "top_cited_domains": _mcp_domain_counts(results),
        "competitor_mentions": _mcp_competitor_mentions(results, competitors),
    }


def _visibility_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _visibility_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _visibility_elapsed_seconds(row: Dict[str, Any]) -> float:
    metadata = _mcp_dict(row.get("provider_metadata"))
    if metadata.get("elapsed_seconds") is not None:
        return _visibility_float(metadata.get("elapsed_seconds"))
    latency_ms = row.get("latency_ms")
    if latency_ms is not None:
        return round(_visibility_float(latency_ms) / 1000, 3)
    return 0.0


def _visibility_domain(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").removeprefix("www.")
    except Exception:
        return ""


def _visibility_result_sort_key(row: Dict[str, Any]) -> tuple:
    ordinal = row.get("ordinal")
    return (
        _visibility_int(ordinal, 999999) if ordinal is not None else 999999,
        _mcp_text(row.get("platform") or "unknown"),
        _mcp_text(row.get("prompt")),
        _mcp_text(row.get("probe_id") or row.get("id")),
    )


def _visibility_result_to_ac_result(row: Dict[str, Any]) -> Dict[str, Any]:
    error = _mcp_text(row.get("error_message") or row.get("error")).strip()
    response_text = _mcp_text(row.get("response_text"))
    result = {
        "prompt": _mcp_text(row.get("prompt")),
        "response_text": response_text,
        "citations": _mcp_string_list(row.get("citations")),
        "body_mentions": _mcp_dict(row.get("body_mentions")),
        "citation_mentions": _mcp_dict(row.get("citation_mentions")),
        "competitor_mentions": _mcp_dict(row.get("competitor_mentions")),
        "mentioned": bool(row.get("mentioned")),
        "tokens_used": _visibility_int(row.get("tokens_used")),
        "elapsed_seconds": _visibility_elapsed_seconds(row),
        "error": error or None,
        "platform": _mcp_text(row.get("platform") or "unknown"),
    }
    if row.get("model"):
        result["model"] = row.get("model")
    if row.get("probe_id"):
        result["visibility_probe_id"] = row.get("probe_id")
    search_trace = normalize_search_trace(_mcp_dict(row.get("provider_metadata")).get("search_trace"))
    if search_trace is not None:
        result["search_trace"] = search_trace
    return result


def _visibility_platform_result(
    *,
    platform: str,
    results: List[Dict[str, Any]],
    run: Dict[str, Any],
    competitors: List[str],
    analysis_date: str,
) -> Dict[str, Any]:
    models = sorted({_mcp_text(item.get("model")) for item in results if item.get("model")})
    errors = [
        _mcp_text(item.get("error")).strip()
        for item in results
        if _mcp_text(item.get("error")).strip()
    ]
    all_errored = bool(results) and all(_is_errored_result(item) for item in results)
    return {
        "results": results,
        "summary": _ac_summary_with_rollup(results, competitors),
        "brand_name": _mcp_text(run.get("target_entity")),
        "url": _mcp_text(run.get("url")),
        "domain": _visibility_domain(_mcp_text(run.get("url"))),
        "model": models[0] if len(models) == 1 else ("multiple" if models else ""),
        "platform": platform,
        "total_tokens": sum(_visibility_int(item.get("tokens_used")) for item in results),
        "elapsed_seconds": round(sum(_visibility_float(item.get("elapsed_seconds")) for item in results), 3),
        "analysis_date": analysis_date,
        "error": "; ".join(errors) if all_errored and errors else None,
    }


def _build_visibility_ca_result(
    run: Dict[str, Any],
    probe_result_rows: List[Dict[str, Any]],
    *,
    results_offset: int = 0,
    results_limit: Optional[int] = None,
) -> Dict[str, Any]:
    """Build today's AC ca_result shape from normalized visibility probe rows.

    results_offset/results_limit page the results and platform_results lists
    for large runs (a 50-probe run serializes to hundreds of kB); the summary,
    totals, and error rollup always describe the FULL run so a paged view
    never misreports mention rates. results_total/results_offset/
    results_returned make the paging state explicit to clients.
    """

    rows = sorted(
        [row for row in probe_result_rows if isinstance(row, dict)],
        key=_visibility_result_sort_key,
    )
    all_results = [_visibility_result_to_ac_result(row) for row in rows]
    competitors = _mcp_string_list(run.get("competitors"))
    analysis_date = _mcp_text(
        run.get("completed_at")
        or run.get("updated_at")
        or run.get("created_at")
        or datetime.now(timezone.utc).isoformat()
    )
    safe_offset = max(0, int(results_offset or 0))
    results = all_results[safe_offset:]
    if results_limit is not None:
        results = results[: max(1, int(results_limit))]

    platforms: List[str] = []
    for result in results:
        platform = _mcp_text(result.get("platform") or "unknown")
        if platform not in platforms:
            platforms.append(platform)

    # Each platform's block repeats its answers. The search trace is kept once,
    # on the answer in ``results``.
    platform_results = {
        platform: _visibility_platform_result(
            platform=platform,
            results=[
                without_search_trace(item)
                for item in results
                if _mcp_text(item.get("platform") or "unknown") == platform
            ],
            run=run,
            competitors=competitors,
            analysis_date=analysis_date,
        )
        for platform in platforms
    }
    errors = [
        _mcp_text(item.get("error")).strip()
        for item in all_results
        if _mcp_text(item.get("error")).strip()
    ]
    all_errored = bool(all_results) and all(_is_errored_result(item) for item in all_results)
    model_values = sorted({_mcp_text(item.get("model")) for item in all_results if item.get("model")})
    summary = _ac_summary_with_rollup(all_results, competitors)
    all_platforms: List[str] = []
    for result in all_results:
        platform = _mcp_text(result.get("platform") or "unknown")
        if platform not in all_platforms:
            all_platforms.append(platform)
    return {
        "results": results,
        "results_total": len(all_results),
        "results_offset": safe_offset,
        "results_returned": len(results),
        "summary": summary,
        "brand_name": _mcp_text(run.get("target_entity")),
        "url": _mcp_text(run.get("url")),
        "domain": _visibility_domain(_mcp_text(run.get("url"))),
        "model": model_values[0] if len(model_values) == 1 else ("multiple" if model_values else ""),
        "platform": ",".join(all_platforms),
        "total_tokens": sum(_visibility_int(item.get("tokens_used")) for item in all_results),
        "elapsed_seconds": round(sum(_visibility_float(item.get("elapsed_seconds")) for item in all_results), 3),
        "analysis_date": analysis_date,
        "error": "; ".join(errors) if all_errored and errors else None,
        "platform_results": platform_results,
        "competitors": competitors,
        "visibility_run_id": run.get("id"),
    }


def _as_rows(value: Any) -> List[Dict[str, Any]]:
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if isinstance(value, dict):
        return [value]
    return []


def _merge_visibility_result_probe_metadata(
    probe_rows: List[Dict[str, Any]],
    result_rows: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    probe_meta = {
        row.get("id"): row
        for row in probe_rows
        if isinstance(row, dict) and row.get("id")
    }
    merged: List[Dict[str, Any]] = []
    for row in _as_rows(result_rows):
        copied = dict(row)
        probe = probe_meta.get(copied.get("probe_id")) or {}
        copied.setdefault("ordinal", probe.get("ordinal"))
        copied.setdefault("prompt", probe.get("prompt"))
        copied.setdefault("platform", probe.get("platform"))
        copied.setdefault("model", probe.get("model"))
        copied.setdefault("language", probe.get("language"))
        copied.setdefault("country", probe.get("country"))
        copied.setdefault("target_entity", probe.get("target_entity"))
        copied.setdefault("target_url", probe.get("target_url"))
        merged.append(copied)
    return merged


def _build_and_store_visibility_ca_result(
    supabase_client,
    run_id: str,
) -> Dict[str, Any]:
    """Persist current-dashboard-compatible AC output for a visibility run."""

    run_resp = (
        supabase_client.table("visibility_runs")
        .select("*")
        .eq("id", run_id)
        .single()
        .execute()
    )
    run = run_resp.data if isinstance(run_resp.data, dict) else None
    if not run:
        raise ValueError(f"visibility run not found: {run_id}")

    probes_resp = (
        supabase_client.table("visibility_probes")
        .select("*")
        .eq("run_id", run_id)
        .execute()
    )
    probe_rows = _as_rows(probes_resp.data)

    results_resp = (
        supabase_client.table("visibility_probe_results")
        .select("*")
        .eq("run_id", run_id)
        .execute()
    )
    result_rows = _merge_visibility_result_probe_metadata(
        probe_rows,
        _as_rows(results_resp.data),
    )

    ca_result = _build_visibility_ca_result(run, result_rows)
    (
        supabase_client.table("visibility_runs")
        .update(
            {
                "compatibility_ca_result": ca_result,
                "summary": ca_result.get("summary") or {},
            }
        )
        .eq("id", run_id)
        .execute()
    )
    return ca_result


def _build_mcp_view(run: Dict[str, Any], test: Dict[str, Any]) -> Dict[str, Any]:
    ca_result = run.get("ca_result") if isinstance(run.get("ca_result"), dict) else {}
    test_type = test.get("test_type")
    if test_type == "content_intelligence":
        return _build_ci_mcp_view(run, test, ca_result)
    if test_type == "ai_citations":
        return _build_ac_mcp_view(run, test, ca_result)
    return {"type": test_type or "unknown"}


_QUIET_LOGGERS = ("httpx", "httpcore", "hpack")


def _configure_logging() -> None:
    """Log to stdout, and also to SW_LOG_FILE when it is set.

    httpx and httpcore stay at WARNING: at INFO they log every Supabase REST
    URL, including user ids and key-hash lookups.
    """

    level_name = (os.environ.get("LOG_LEVEL") or "INFO").strip().upper()
    level = logging.getLevelName(level_name)
    if not isinstance(level, int):
        level = logging.INFO
    handlers: List[logging.Handler] = [logging.StreamHandler()]
    log_file = (os.environ.get("SW_LOG_FILE") or "").strip()
    if log_file:
        log_dir = os.path.dirname(log_file)
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(
        level=level,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=handlers,
    )
    _quiet_http_client_loggers()


def _quiet_http_client_loggers() -> None:
    for name in _QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


# Set at import too, so request logging stays quiet even when the startup
# hook does not run (tests, embedding).
_quiet_http_client_loggers()


def _warn_if_jwt_secret_is_well_known() -> None:
    """Warn loudly at startup when tokens are verified with the CLI's public secret."""

    if not _is_well_known_jwt_secret(SUPABASE_JWT_SECRET):
        return
    logger.warning(
        "Security warning: SUPABASE_JWT_SECRET is the default JWT secret of the "
        "Supabase CLI's local stack. It is published, so anyone who can reach this "
        "engine can create access tokens for any user. Use this setup only on your "
        "own computer. For an instance that other machines can reach, use your own "
        "Supabase project with its own keys (docs: self-hosting/supabase, "
        "\"Your own Supabase project\")."
    )


def _init_engine() -> None:
    """Best-effort one-time engine initialisation: logging and boot diagnostics."""

    try:
        _configure_logging()
    except Exception:  # pragma: no cover - logging failures must not break the API
        logger.exception("Failed to initialise logging")
    _warn_if_jwt_secret_is_well_known()
    try:
        _log_visibility_model_resolution()
    except Exception:  # pragma: no cover - a logging aid must never block boot
        logger.exception("Failed to log visibility model resolution")


_VISIBILITY_MODEL_ENV_VARS = {
    "perplexity": "PERPLEXITY_MODEL",
    "openai": "OPENAI_WEB_SEARCH_MODEL",
    "grok": "XAI_GROK_MODEL",
    "gemini": "GEMINI_MODEL",
}

# Provider API key that each visibility platform needs. The model catalog and
# run creation only offer platforms whose key is set.
VISIBILITY_PLATFORM_KEY_ENV = {
    "openai": "OPENAI_API_KEY",
    "perplexity": "PERPLEXITY_API_KEY",
    "grok": "XAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
}


def _platforms_with_api_keys() -> frozenset[str]:
    """Return the visibility platforms whose provider API key is set."""

    return frozenset(
        platform
        for platform, env_name in VISIBILITY_PLATFORM_KEY_ENV.items()
        if (os.environ.get(env_name) or "").strip()
    )


def _configured_visibility_platforms() -> frozenset[str]:
    """Platforms this instance can query. Tests replace this to skip env setup."""

    return _platforms_with_api_keys()


def _filtered_visibility_model_catalog() -> Dict[str, Any]:
    """Model catalog and role table limited to platforms with an API key."""

    configured = _configured_visibility_platforms()
    platforms = {
        platform: options
        for platform, options in visibility_model_catalog_payload().items()
        if platform in configured
    }
    roles = {
        platform: role_models
        for platform, role_models in visibility_model_roles_payload().items()
        if platform in configured
    }
    return {"platforms": platforms, "roles": roles}


def _canonical_visibility_platform(value: Any) -> str:
    """Map a platform name or alias to its catalog id, as actions.py does."""

    raw = _mcp_text(value).strip().lower().replace("_", " ").replace("-", " ")
    normalized = " ".join(raw.split())
    return VISIBILITY_PLATFORM_ALIASES.get(normalized, normalized)


def _require_configured_visibility_platforms(platforms: Iterable[Any]) -> None:
    """Reject a run that names a platform whose provider API key is not set.

    Unknown names are left to the request validation in actions.py.
    """

    requested = {_canonical_visibility_platform(platform) for platform in platforms}
    known = requested & set(VISIBILITY_PLATFORM_KEY_ENV)
    configured = _configured_visibility_platforms()
    missing = sorted(known - configured)
    if not missing:
        return
    env_names = ", ".join(VISIBILITY_PLATFORM_KEY_ENV[platform] for platform in missing)
    raise HTTPException(
        status_code=400,
        detail={
            "reason": "platform_not_configured",
            "message": (
                f"No API key is configured for: {', '.join(missing)}. "
                f"Set {env_names} on the engine, or choose another platform."
            ),
            "platforms": missing,
            "configured_platforms": sorted(configured),
        },
    )


def _log_visibility_model_resolution() -> None:
    """Log which default model each visibility platform resolves to at boot.

    The catalog (sleepwalker/ac_models.py) is the source of truth clients see
    via GET /v1/visibility/models; a *_MODEL env var silently overrides it at
    query time. Warn loudly on drift so a stale env var can never quietly
    diverge from what the catalog reports.
    """

    configured = _configured_visibility_platforms()
    unconfigured = sorted(set(VISIBILITY_MODEL_CATALOG) - set(configured))
    if unconfigured:
        logger.info(
            "Visibility platforms without an API key (hidden from the model catalog): %s",
            ", ".join(unconfigured),
        )
    for platform in sorted(VISIBILITY_MODEL_CATALOG):
        catalog_default = default_model_for_platform(platform)
        env_var = _VISIBILITY_MODEL_ENV_VARS.get(platform, "")
        env_value = os.getenv(env_var, "") if env_var else ""
        resolved = env_value or catalog_default
        if env_value and env_value != catalog_default:
            logger.warning(
                "Visibility default model drift: %s resolves to %r from env %s, "
                "but the catalog default is %r. GET /v1/visibility/models reports "
                "the catalog value; unset the env var or update the catalog.",
                platform, resolved, env_var, catalog_default,
            )
        else:
            logger.info(
                "Visibility default model: %s -> %s (%s)",
                platform, resolved,
                "env" if env_value else "catalog",
            )


_RUN_DIR_SEGMENT_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
# Fixed first level of the run directory layout (output/<tenant>/<host>/<run>).
_RUN_DIR_TENANT = "default"


def _run_output_base() -> str:
    """Directory for temporary extraction artifacts (SW_OUTPUT_BASE)."""

    base_output = (os.environ.get("SW_OUTPUT_BASE") or "").strip()
    if base_output:
        return base_output
    return os.path.join(tempfile.gettempdir(), "sleepwalker-output")


def _safe_run_dir_segment(value: str, fallback: str) -> str:
    """Reduce a value to one safe path segment (no separators, no dot names)."""

    cleaned = _RUN_DIR_SEGMENT_UNSAFE.sub("_", value).strip("._")[:100]
    return cleaned or fallback


def _build_run_dir(url: str, test_id: Optional[str]) -> str:
    """Create and return a fresh artifact directory for one extraction run."""

    from pathlib import Path

    netloc = urlsplit(url).netloc
    folder_domain = _safe_run_dir_segment(netloc.split(":")[0], "unknown")
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    safe_test_id = _safe_run_dir_segment(str(test_id), "") if test_id else ""
    dir_name = f"{ts}_{safe_test_id}" if safe_test_id else ts

    run_dir = Path(_run_output_base()) / _RUN_DIR_TENANT / folder_domain / dir_name
    run_dir.mkdir(parents=True, exist_ok=True)
    return str(run_dir)




_ASYMMETRIC_JWT_ALGORITHMS = frozenset({"ES256", "RS256"})
# A token with an unknown key id forces at most one JWKS refetch per this many
# seconds, so made-up key ids cannot turn into a stream of outbound fetches.
_JWKS_UNKNOWN_KID_REFETCH_SECONDS = 60.0
_jwks_client: Any = None
_jwks_client_url = ""
_jwks_lock = threading.Lock()
_jwks_last_forced_refetch: Optional[float] = None


def _get_jwks_client():
    """Return the process-wide JWKS client for SUPABASE_URL, creating it once."""

    global _jwks_client, _jwks_client_url
    jwks_url = f"{SUPABASE_URL}/auth/v1/.well-known/jwks.json"
    with _jwks_lock:
        if _jwks_client is None or _jwks_client_url != jwks_url:
            _jwks_client = jwt.PyJWKClient(
                jwks_url,
                cache_keys=True,
                lifespan=600,
                timeout=10,
            )
            _jwks_client_url = jwks_url
        return _jwks_client


def _jwks_signing_key(kid: str):
    """Return the JWKS signing key for ``kid``, or None when it is unknown."""

    global _jwks_last_forced_refetch
    client = _get_jwks_client()
    key = client.match_kid(client.get_signing_keys(), kid)
    if key is not None:
        return key
    now = time.monotonic()
    with _jwks_lock:
        last = _jwks_last_forced_refetch
        if last is not None and now - last < _JWKS_UNKNOWN_KID_REFETCH_SECONDS:
            return None
        _jwks_last_forced_refetch = now
    # The project may have rotated its keys since the cached set was fetched.
    return client.match_kid(client.get_signing_keys(refresh=True), kid)


def _validate_supabase_jwt(token: str) -> Optional[Dict[str, Any]]:
    """Verify a Supabase access token. Return its claims, or None when invalid.

    The algorithm in the token header picks the verification path:

    - ES256 or RS256: the signature is checked against the project's JWKS.
    - HS256: accepted only when SUPABASE_JWT_SECRET is set, and checked with it.
    - Anything else, including "none", is rejected.

    The audience must be "authenticated", exp and sub must be present, and
    when SUPABASE_JWT_ISSUER is set the iss claim must equal it.
    """

    try:
        header = jwt.get_unverified_header(token)
    except jwt.InvalidTokenError:
        return None
    algorithm = header.get("alg") if isinstance(header, dict) else None

    try:
        if algorithm == "HS256":
            if not SUPABASE_JWT_SECRET:
                logger.warning("Rejected an HS256 token: SUPABASE_JWT_SECRET is not set")
                return None
            key: Any = SUPABASE_JWT_SECRET
        elif algorithm in _ASYMMETRIC_JWT_ALGORITHMS:
            if not SUPABASE_URL:
                return None
            kid = header.get("kid")
            if not isinstance(kid, str) or not kid:
                logger.warning("Rejected a token without a key id")
                return None
            signing_key = _jwks_signing_key(kid)
            if signing_key is None:
                logger.warning("Rejected a token with an unknown key id")
                return None
            key = signing_key.key
        else:
            logger.warning("Rejected a token with unsupported algorithm %r", str(algorithm)[:20])
            return None

        required_claims = ["exp", "sub", "aud"]
        decode_kwargs: Dict[str, Any] = {}
        if SUPABASE_JWT_ISSUER:
            required_claims.append("iss")
            decode_kwargs["issuer"] = SUPABASE_JWT_ISSUER
        payload = jwt.decode(
            token,
            key,
            algorithms=[algorithm],
            audience="authenticated",
            options={"require": required_claims},
            **decode_kwargs,
        )
    except jwt.ExpiredSignatureError:
        logger.warning("JWT expired")
        return None
    except jwt.InvalidAudienceError:
        logger.warning("JWT invalid audience")
        return None
    except jwt.InvalidIssuerError:
        logger.warning("JWT invalid issuer")
        return None
    except jwt.InvalidTokenError as e:
        logger.warning("JWT validation failed: %s", e)
        return None
    except Exception as e:
        logger.warning("JWT validation error: %s", e)
        return None
    return payload if isinstance(payload, dict) else None


def _bearer_token(request: Request) -> str:
    auth_header = request.headers.get("authorization", "")
    if not auth_header.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header")

    token = auth_header.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Empty bearer token")
    return token


def _require_supabase_user_auth(request: Request) -> Dict[str, Any]:
    """Require a valid Supabase user access token and return the user."""

    if not SUPABASE_URL and not SUPABASE_JWT_SECRET:
        raise HTTPException(status_code=500, detail="Supabase auth not configured")

    token = _bearer_token(request)
    payload = _validate_supabase_jwt(token)
    if not payload or not payload.get("sub"):
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    user_info = {
        "user_id": payload.get("sub"),
        "email": payload.get("email"),
        "role": payload.get("role"),
    }
    _current_user.set(user_info)
    logger.info("Authenticated Supabase user: %s", user_info.get("user_id"))
    return user_info


def _audit_endpoint(request: Request) -> str:
    """Route template for audit rows, never the raw caller-controlled path."""

    route = request.scope.get("route") if hasattr(request, "scope") else None
    path = getattr(route, "path", None)
    if isinstance(path, str) and path:
        return path[:200]
    return "unmatched"


def _require_public_api_auth(
    request: Request,
    *,
    required_scopes: Iterable[str] = (),
) -> Dict[str, Any]:
    """Require either a Supabase user JWT or a scoped Sleepwalker API key.

    Supabase JWTs keep the console compatible with public API routes.
    Opaque `sw_api_live_...` keys are the external API auth path and must carry
    the exact scope required by the endpoint.
    """

    token = _bearer_token(request)

    if is_plausible_api_key(token):
        supabase_client = _get_supabase_client()
        endpoint = _audit_endpoint(request)
        try:
            api_key = validate_api_key(
                supabase_client,
                token,
                required_scopes=required_scopes,
            )
        except ApiAuthError as exc:
            if exc.key_id:
                # A real key that cannot be used here (revoked, expired or
                # missing a scope). Unknown keys are only logged: anyone can
                # send those, and storing them would let them fill the database.
                record_api_audit_event(
                    supabase_client,
                    key_id=exc.key_id,
                    user_id=exc.user_id,
                    endpoint=endpoint,
                    method=request.method,
                    success=False,
                    error_code=exc.message,
                    metadata={"required_scopes": list(required_scopes)},
                )
            else:
                logger.info("Rejected an unknown API key on %s", endpoint)
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        _enforce_api_key_rate_limit(
            supabase_client,
            api_key,
            request,
            required_scopes=required_scopes,
        )

        user_info = {
            "user_id": api_key.user_id,
            "api_key_id": api_key.key_id,
            "api_key_name": api_key.name,
            "api_scopes": list(api_key.scopes),
            "actor_type": "api_key",
        }
        _current_user.set(user_info)
        record_api_audit_event(
            supabase_client,
            key_id=api_key.key_id,
            user_id=api_key.user_id,
            endpoint=endpoint,
            method=request.method,
            success=True,
            metadata={"required_scopes": list(required_scopes)},
        )
        return user_info

    return _require_supabase_user_auth(request)


def _enforce_api_key_rate_limit(
    supabase_client,
    api_key: ApiKeyRecord,
    request: Request,
    *,
    required_scopes: Iterable[str] = (),
) -> None:
    if API_KEY_RATE_LIMIT_PER_HOUR <= 0:
        return

    cutoff = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    try:
        resp = (
            supabase_client.table("api_audit_events")
            .select("id")
            .eq("key_id", api_key.key_id)
            .or_("error_code.is.null,error_code.neq.rate_limited")
            .gte("created_at", cutoff)
            .limit(API_KEY_RATE_LIMIT_PER_HOUR)
            .execute()
        )
        if len(resp.data or []) >= API_KEY_RATE_LIMIT_PER_HOUR:
            record_api_audit_event(
                supabase_client,
                key_id=api_key.key_id,
                user_id=api_key.user_id,
                endpoint=_audit_endpoint(request),
                method=request.method,
                success=False,
                error_code="rate_limited",
                metadata={
                    "limit_per_hour": API_KEY_RATE_LIMIT_PER_HOUR,
                    "required_scopes": list(required_scopes),
                },
            )
            raise HTTPException(
                status_code=429,
                detail={
                    "error": "rate_limited",
                    "limit_per_hour": API_KEY_RATE_LIMIT_PER_HOUR,
                },
            )
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("API key rate limit check failed; allowing request: %s", exc)


def _require_visibility_action_endpoints_enabled() -> None:
    """Reject AI Visibility action endpoints when ENABLE_VISIBILITY_ACTION_ENDPOINTS is false."""
    if not ENABLE_VISIBILITY_ACTION_ENDPOINTS:
        raise HTTPException(
            status_code=403,
            detail="Visibility action endpoints are disabled",
        )


def _toolbox_action_endpoints_enabled() -> bool:
    return ENABLE_TOOLBOX_ACTION_ENDPOINTS


def _require_toolbox_action_endpoints_enabled() -> None:
    """Reject toolbox micro-actions when ENABLE_TOOLBOX_ACTION_ENDPOINTS is false."""
    if not _toolbox_action_endpoints_enabled():
        raise HTTPException(
            status_code=403,
            detail="Toolbox action endpoints are disabled",
        )


def _require_visibility_probe_worker_enabled() -> None:
    """Reject visibility probe worker calls when ENABLE_VISIBILITY_PROBE_WORKER is false."""
    if not ENABLE_VISIBILITY_PROBE_WORKER:
        raise HTTPException(
            status_code=403,
            detail="Visibility probe worker is disabled",
        )


def _require_content_run_worker_enabled() -> None:
    """Reject queued Content Intelligence worker calls when ENABLE_VISIBILITY_PROBE_WORKER is false."""
    if not ENABLE_VISIBILITY_PROBE_WORKER:
        raise HTTPException(
            status_code=403,
            detail="Content Intelligence run worker is disabled",
        )


def _secret_matches(supplied: Optional[str], expected: str) -> bool:
    """Compare a supplied shared secret with the configured one in constant time."""

    if not expected or not supplied:
        return False
    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


def _require_visibility_worker_auth(request: Request) -> None:
    """Authenticate internal visibility worker calls with a dedicated secret."""

    if not VISIBILITY_WORKER_SECRET:
        raise HTTPException(
            status_code=500,
            detail="Visibility worker is not configured",
        )
    supplied_secret = request.headers.get("x-visibility-worker-secret", "")
    if not _secret_matches(supplied_secret, VISIBILITY_WORKER_SECRET):
        raise HTTPException(status_code=401, detail="Invalid visibility worker secret")


def get_current_user() -> Optional[Dict[str, Any]]:
    """Get the authenticated user info for the current request.

    Returns None if no user is authenticated.
    """
    return _current_user.get()


def _require_uuid(value: Any, *, not_found: str) -> str:
    """Return ``value`` as a canonical UUID string, or raise 404.

    Every id in a route path is a UUID. Anything else can never match a row,
    so it is refused before it reaches storage or an audit record.
    """

    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError, AttributeError):
        raise HTTPException(status_code=404, detail=not_found) from None


def _request_ip(request: Optional[Request]) -> Optional[str]:
    """Client address as seen by the server.

    A raw X-Forwarded-For header is not trusted: any caller can set it. Behind
    a reverse proxy, start uvicorn with --forwarded-allow-ips set to the proxy
    address so this is the real client address.
    """

    if not request or not request.client:
        return None
    return (request.client.host or "")[:64] or None


def _truncate_text(value: Optional[str], limit: int) -> Optional[str]:
    if value is None:
        return None
    text = str(value)
    return text if len(text) <= limit else text[:limit]


def _audit_security_event(
    supabase_client,
    event_type: str,
    *,
    severity: str = "warning",
    user_id: Optional[str] = None,
    email: Optional[str] = None,
    test_id: Optional[str] = None,
    url: Optional[str] = None,
    request: Optional[Request] = None,
    reason: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    """Best-effort incident audit. Never block request handling on audit writes."""
    try:
        supabase_client.table("security_events").insert({
            "event_type": event_type,
            "severity": severity,
            "user_id": user_id,
            "email": _truncate_text(email, 254),
            "test_id": _truncate_text(test_id, MAX_ID_CHARS),
            "url": _truncate_text(url, MAX_URL_CHARS),
            "ip_address": _request_ip(request),
            "user_agent": _truncate_text(request.headers.get("user-agent"), 256) if request else None,
            "reason": _truncate_text(reason, 500),
            "metadata": bounded_audit_metadata(metadata),
        }).execute()
    except Exception as exc:
        logger.warning("security event audit failed (%s): %s", event_type, exc)


def _enforce_profile_not_suspended(supabase_client, user_id: str, request: Optional[Request] = None) -> None:
    """Require a successful account-status lookup before permitting work."""
    try:
        resp = supabase_client.table("profiles").select(
            "id,email,suspended_at,suspended_reason"
        ).eq("id", user_id).single().execute()
    except Exception as exc:
        logger.warning("Could not check suspension for user %s: %s", user_id, exc)
        raise HTTPException(status_code=503, detail="Account status is temporarily unavailable") from exc
    profile = resp.data
    if not isinstance(profile, dict) or profile.get("id") != user_id:
        raise HTTPException(status_code=503, detail="Account status is temporarily unavailable")
    if profile.get("suspended_at"):
        email = profile.get("email")
        reason = profile.get("suspended_reason") or "account_suspended"
        logger.warning("Suspended user attempted engine access: user_id=%s", user_id)
        _audit_security_event(
            supabase_client,
            "blocked_suspended_user",
            severity="critical",
            user_id=user_id,
            email=email,
            request=request,
            reason=reason,
        )
        raise HTTPException(status_code=403, detail="Account suspended")


def _normalize_url(url: str) -> str:
    """Normalize and validate user-provided URLs before backend fetching."""

    try:
        return validate_public_http_url(url)
    except UnsafeURL as exc:
        raise HTTPException(status_code=400, detail=f"Unsafe or unsupported URL: {exc}") from exc


def _get_referer_header() -> Optional[str]:
    """Referer header for page fetches (SLEEPWALKER_REFERER). Unset sends none."""

    value = (os.environ.get("SLEEPWALKER_REFERER") or "").strip()
    return value or None


def _fetch_previous_ca_result(
    supabase_client,
    test_id: str,
) -> Optional[Dict[str, Any]]:
    """Fetch the most recent successful ca_result for a test.

    Returns the ca_result dict, or None if no previous run exists.
    """
    try:
        resp = (
            supabase_client.table("runs")
            .select("ca_result")
            .eq("test_id", test_id)
            .not_.is_("ca_result", "null")
            .order("created_at", desc=True)
            .limit(10)
            .execute()
        )
        rows = resp.data or []
        for row in rows:
            ca_result = row.get("ca_result")
            if isinstance(ca_result, dict) and (ca_result.get("scores") or ca_result.get("trends")):
                return ca_result
    except Exception as e:
        logger.warning("Failed to fetch previous CA result for test %s: %s", test_id, e)
    return None


def _format_ci_explanation(
    overall_band: Optional[str],
    overall_score: Optional[int],
    ca_result: Optional[Dict[str, Any]] = None,
    previous_score: Optional[int] = None,
) -> str:
    """Return a user-facing CI explanation with optional sufficiency reasoning.

    Format: "Content Intelligence score dropped to 'Weak'. <sufficiency reasoning>"
    with the verb picked against the previous run's score (improved/dropped/held);
    a run with no history gets the neutral "Content Intelligence score: 'Weak'."
    """
    if not overall_band:
        if overall_score is not None:
            return "Content Intelligence analysis completed."
        return "Analysis completed. Score unavailable."

    label = overall_band.replace("_", " ").title()
    if previous_score is not None and overall_score is not None:
        if overall_score > previous_score:
            base = f"Content Intelligence score improved to '{label}'."
        elif overall_score < previous_score:
            base = f"Content Intelligence score dropped to '{label}'."
        else:
            base = f"Content Intelligence score held at '{label}'."
    else:
        base = f"Content Intelligence score: '{label}'."

    # Extract sufficiency reasoning if available
    if ca_result:
        scores = ca_result.get("scores", {})
        sufficiency = scores.get("sufficiency", {})
        reasoning = sufficiency.get("reasoning", "")
        if reasoning:
            # Take first sentence or full reasoning if short
            first_sentence = reasoning.split(". ")[0].strip()
            if first_sentence and not first_sentence.endswith("."):
                first_sentence += "."
            return f"{base} {first_sentence}"

    return base


def _canonical_ci_alert_threshold(alert_threshold: Optional[int]) -> Optional[int]:
    """Map any legacy numeric CI threshold to the nearest valid alert band floor.

    Alert configuration is band-based in the product (`Strong`, `Good`, `Average`, `Weak`).
    Older records may still contain raw numeric thresholds like 75 or 20. Normalize them
    so backend enforcement matches the band shown in the UI.
    """
    if alert_threshold is None:
        return None

    try:
        threshold = int(alert_threshold)
    except (TypeError, ValueError):
        return None

    for lower_bound in _CI_ALERT_BAND_THRESHOLDS:
        if threshold >= lower_bound:
            return lower_bound

    return _CI_ALERT_BAND_THRESHOLDS[-1]


def _ci_score_crossed_alert_threshold(
    alert_threshold: Optional[int],
    overall_score: Optional[int],
    is_first_run: bool = False,
) -> bool:
    """Notify only when a score drops below the selected band threshold.

    Never fires on the first run (no baseline to compare against).
    """
    if is_first_run:
        return False
    canonical_threshold = _canonical_ci_alert_threshold(alert_threshold)
    return (
        canonical_threshold is not None
        and overall_score is not None
        and overall_score < canonical_threshold
    )


# AC alert thresholds: Moderate (20), Significant (30), Critical (50)
_AC_ALERT_THRESHOLDS = [20, 30, 50]


def _canonical_ac_alert_threshold(alert_threshold: Optional[int]) -> Optional[int]:
    """Normalize AC alert threshold to valid values (20, 30, 50).

    Returns the threshold if valid, or default (20 = Moderate) if invalid.
    """
    if alert_threshold is None:
        return None
    try:
        threshold = int(alert_threshold)
    except (TypeError, ValueError):
        return None

    if threshold in _AC_ALERT_THRESHOLDS:
        return threshold
    # Default to Moderate (20) if invalid
    return 20


def _ac_drop_crossed_alert_threshold(
    alert_threshold: Optional[int],
    previous_rate: Optional[float],
    current_rate: Optional[float],
) -> bool:
    """Check if mention rate dropped by at least the threshold (absolute percentage points).

    Never fires on first run (when previous_rate is None).

    Example: previous=30%, current=10%, threshold=20 → drop=20 → triggers alert
    Example: previous=30%, current=20%, threshold=20 → drop=10 → no alert
    """
    canonical_threshold = _canonical_ac_alert_threshold(alert_threshold)

    # No alert if: no threshold set, no previous rate (first run), or no current rate
    if canonical_threshold is None or previous_rate is None or current_rate is None:
        return False

    # Calculate absolute drop in percentage points
    drop = previous_rate - current_rate

    # Alert if drop >= threshold
    return drop >= canonical_threshold


def _derive_ac_mention_rate(results: List[Dict[str, Any]]) -> Optional[float]:
    """Re-derive mention rate from the per-prompt results array.

    Mirrors `_build_summary` in ac_query.py and `deriveAcRate` on the frontend:
    errored prompts are excluded from the denominator and the rate uses
    `math.ceil` (so a single mention in many prompts never rounds to 0%).

    Returns None if no successful prompts exist (so callers can distinguish
    "all-errored run" from "0% mention rate" and skip alert comparisons).
    """
    if not results:
        return None
    successful = [r for r in results if not _is_errored_result(r)]
    if not successful:
        return None
    mentioned = sum(1 for r in successful if r.get("mentioned"))
    return float(math.ceil(mentioned / len(successful) * 100))


def _fetch_previous_ac_mention_rate(
    supabase_client,
    test_id: str,
) -> Optional[float]:
    """Fetch the mention rate from the most recent AC run for a test.

    Returns the mention_rate (0-100), or None if no previous run exists.

    NOTE: Re-derives from `ca_result.results` instead of trusting the persisted
    `summary.mention_rate` because runs predating the "honest math" fix have a
    buggy summary (errored prompts in the denominator). Trusting the stored
    value would produce false alert comparisons until the table churns over.
    """
    try:
        resp = (
            supabase_client.table("runs")
            .select("ca_result")
            .eq("test_id", test_id)
            .not_.is_("ca_result", "null")
            .order("created_at", desc=True)
            .limit(1)
            .execute()
        )
        rows = resp.data or []
        if rows:
            ca_result = rows[0].get("ca_result") or {}
            results = ca_result.get("results") or []
            derived = _derive_ac_mention_rate(results)
            if derived is not None:
                return derived
            # Fallback: if results array is missing (unlikely; very old rows),
            # fall back to the persisted summary value.
            return (ca_result.get("summary") or {}).get("mention_rate")
    except Exception as e:
        logger.warning("Failed to fetch previous AC mention rate for test %s: %s", test_id, e)
    return None


def _normalize_ci_analysis_depth(analysis_depth: Optional[str]) -> str:
    depth = str(analysis_depth or CI_ANALYSIS_DEPTH_FULL).strip().lower()
    if depth not in SUPPORTED_CI_ANALYSIS_DEPTHS:
        raise HTTPException(status_code=400, detail="analysis_depth must be score or full")
    return depth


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
) -> Dict[str, Any]:
    """Run the shared post-extraction Content Intelligence analysis pipeline."""

    status = "fail"
    explanation = ""
    ca_result: Dict[str, Any] = {}
    overall_score: Optional[int] = None
    overall_band: Optional[str] = None

    # Runs scored before the browserless switch have no extraction_engine
    # stamp (browser-rendered era). Comparing scores across engines reports
    # regressions the page owner never caused, so reset the baseline instead.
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

        content_view = serialize_for_content_analysis(extraction, url=url)
        if not content_view_has_substance(content_view):
            raise ValueError("Serialization produced no meaningful page content")

        trends = discover_trends(content_view, url=url, language=language, country=country)
        scores = score_content(content_view, trends, url=url, prev_scores=prev_scores, language=language)

        ca_result = {
            "analysis_depth": analysis_depth,
            "extraction_engine": extraction_engine,
            "trends": trends,
            "scores": scores,
        }

        if analysis_depth == CI_ANALYSIS_DEPTH_FULL:
            prompts_result = generate_ac_prompts(content_view, brand_name="", url=url, language=language)
            suggested_prompts = prompts_result.get("prompts", [])

            prompt_satisfaction = None
            if suggested_prompts:
                satisfaction_result = analyze_prompt_satisfaction(
                    content_view, suggested_prompts, url=url, language=language
                )
                if not satisfaction_result.get("error"):
                    prompt_satisfaction = satisfaction_result.get("prompt_analysis", [])

            from sleepwalker.ca_recommendations import synthesize_recommendation_items
            final_rec_items = synthesize_recommendation_items(scores, prompt_satisfaction, url=url, language=language)
            if final_rec_items:
                scores["top_recommendations"] = [item["recommendation"] for item in final_rec_items]
                scores["top_recommendation_labels"] = [item.get("label", "") for item in final_rec_items]

            ca_result["suggested_prompts"] = suggested_prompts
            ca_result["prompt_satisfaction"] = prompt_satisfaction

        if include_delta:
            # compare_ca_results is engine-aware: a cross-engine comparison
            # comes back as a first-run delta with a baseline_reset marker.
            ca_result["delta"] = compare_ca_results(prev_ca_result, ca_result)

        overall_score = scores.get("overall_score")
        overall_band = scores.get("overall_band")
        status = overall_band.lower() if overall_band else "completed"
        explanation = _format_ci_explanation(
            overall_band,
            overall_score,
            ca_result,
            previous_score=(prev_scores or {}).get("overall_score"),
        )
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
    test_id: Optional[str] = None,
    prev_scores: Optional[Dict[str, Any]] = None,
    language: Optional[str] = None,
    country: Optional[str] = None,
    analysis_depth: Optional[str] = CI_ANALYSIS_DEPTH_FULL,
    prev_ca_result: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Execute a Content Intelligence run and return canonical result fields.

    Args:
        url:         Target URL
        test_id:     Optional test ID for logging
        prev_scores: Previous run scores for comparison
        language:    ISO 639-1 language code (e.g., "en", "nl", "de")
        country:     ISO 3166-1 alpha-2 country code (e.g., "US", "NL", "DE")
        analysis_depth: "score" for trend scoring only; "full" for prompt
                        satisfaction and final recommendation synthesis.
    """

    url = _normalize_url(url)
    analysis_depth = _normalize_ci_analysis_depth(analysis_depth)
    status = "fail"
    explanation = ""
    ca_result: Dict[str, Any] = {}
    overall_score: Optional[int] = None
    overall_band: Optional[str] = None

    # Content Intelligence extracts statically (no browser), so there is no
    # Chromium to gate and no OOM/leak surface on this path.
    try:
        result = process_url(
            url,
            {"rulesets": []},
            True,
            ssr_profile="viewsource",
            resource_policy="full",
            extraction_mode="ssr_only",
            allow_browser=False,
            csr_timeout_ms=40000,
            csr_wait_ms=800,
            handshake=True,
            test_id=test_id,
            run_dir=_build_run_dir(url, test_id),
            referer=_get_referer_header(),
        )
    except Exception as e:
        logger.exception("CI extraction failed for %s: %s", url, e)
        explanation = f"CI pipeline failed: {e}"
        return {
            "url": url,
            "status": status,
            "explanation": explanation,
            "overall_score": overall_score,
            "overall_band": overall_band,
            "ca_result": ca_result,
        }

    return _run_ci_analysis_from_extraction(
        url=url,
        extraction=result.get("ssr") or {},
        prev_scores=prev_scores,
        prev_ca_result=prev_ca_result,
        language=language,
        country=country,
        analysis_depth=analysis_depth,
        include_delta=False,
        log_context="CI run",
    )


def _sanitize_test_ai_models(value: Any, test_id: Optional[str] = None) -> Optional[Dict[str, str]]:
    """Coerce a tests.ai_models JSONB value into a catalog-valid override map.

    Delegates to actions.sanitize_models_map (alias-aware, same validators as
    run creation) and logs what it dropped: a saved test whose model has since
    left the catalog degrades to the platform default instead of failing every
    future scheduled run.
    """

    cleaned = sanitize_models_map(value)
    if isinstance(value, dict):
        kept = cleaned or {}

        def _survived(raw_platform: Any, raw_model: Any) -> bool:
            solo = sanitize_models_map({raw_platform: raw_model})
            if not solo:
                return False
            # Alias collisions ({"openai": ..., "chatgpt": ...}) validate solo
            # but are dropped from the combined map; report those too.
            ((platform, model),) = solo.items()
            return kept.get(platform) == model

        dropped = sorted(
            f"{platform}:{model}"
            for platform, model in value.items()
            if not _survived(platform, model)
        )
        if dropped:
            logger.warning(
                "Ignoring invalid ai_models entries %s for test %s",
                dropped, test_id,
            )
    return cleaned


def _execute_ac_run(
    url: str,
    brand_name: str,
    prompts: List[str],
    test_id: Optional[str] = None,
    platform: str = "perplexity",
    competitors: Optional[List[str]] = None,
    language: Optional[str] = None,
    country: Optional[str] = None,
    models: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Execute an AI Citations run: query AI platform(s) with prompts and analyse.

    Args:
        url:        Target URL (for domain extraction)
        brand_name: Brand/company name to track
        prompts:    List of search prompts to query
        test_id:    Optional test ID for logging
        platform:   "perplexity", "openai", or "all"
        competitors: Optional list of competitor names to track
        language:   ISO 639-1 language code (e.g., "en", "nl", "de")
        country:    ISO 3166-1 alpha-2 country code (e.g., "US", "NL", "DE")
        models:     Optional per-platform model overrides (catalog-valid ids),
                    e.g. {"openai": "gpt-6.1-sol"}
    """

    url = _normalize_url(url)

    if not prompts:
        return {
            "url": url,
            "status": "fail",
            "explanation": "No prompts provided for AI Citations run",
            "ca_result": {},
        }

    logger.info("AC run (%s): querying %d prompts for brand=%s url=%s competitors=%s lang=%s country=%s",
                platform, len(prompts), brand_name, url, competitors, language, country)

    try:
        ac_result = query_citations(
            prompts=prompts, brand_name=brand_name, url=url, platform=platform,
            competitors=competitors, language=language, country=country,
            models=models,
        )
    except Exception as e:
        logger.exception("AC run failed for %s: %s", url, e)
        return {
            "url": url,
            "status": "fail",
            "explanation": f"AI Citations query failed: {e}",
            "ca_result": {},
        }

    if ac_result.get("error"):
        return {
            "url": url,
            "status": "fail",
            "explanation": f"AI Citations error: {ac_result['error']}",
            "ca_result": ac_result,
        }

    results = [item for item in (ac_result.get("results") or []) if isinstance(item, dict)]
    if results:
        ac_result["summary"] = _ac_summary_with_rollup(results, competitors)
    summary = ac_result.get("summary", {})
    mention_rate = summary.get("mention_rate", 0)
    mentioned = summary.get("mentioned_count", 0)
    total = summary.get("total_prompts", 0)
    errored = summary.get("errored_count", 0)
    overall_score, overall_band = _derive_ac_rollup(ac_result)

    status = "completed"
    platform_label = platform.upper() if platform != "all" else "All platforms"
    # Surface errored prompts in the explanation so reviewers can tell
    # "low rate" apart from "platform reliability issues this run."
    error_suffix = f", {errored} platform error(s) excluded" if errored else ""
    explanation = (
        f"Brand mentioned in {mentioned}/{total} responses "
        f"({mention_rate}% mention rate{error_suffix}) [{platform_label}]"
    )

    return {
        "url": url,
        "status": status,
        "explanation": explanation,
        "overall_score": overall_score,
        "overall_band": overall_band,
        "ca_result": ac_result,
    }


def _persist_managed_run(
    supabase_client,
    test: Dict[str, Any],
    user_id: str,
    result: Dict[str, Any],
    now_iso: str,
) -> None:
    """Persist a completed backend-owned manual run."""

    run_record: Dict[str, Any] = {
        "test_id": test["id"],
        "user_id": user_id,
        "status": result["status"],
        "explanation": result["explanation"],
        "url": result["url"],
    }
    if test.get("test_type") not in {"content_intelligence", "ai_citations"}:
        raise HTTPException(status_code=410, detail="Test type is not supported")
    run_record.update({
        "ca_result": result.get("ca_result") or None,
        "overall_score": result.get("overall_score"),
        "overall_band": result.get("overall_band"),
    })

    supabase_client.table("runs").insert(run_record).execute()
    supabase_client.table("tests").update({
        "status": result["status"],
        "last_run": now_iso,
        "updated_at": now_iso,
    }).eq("id", test["id"]).execute()




def _acquire_managed_run_slot(user_id: str) -> None:
    """Reserve one active manual-run slot for a user or raise 429."""

    with _active_managed_runs_lock:
        active_count = _active_managed_runs_by_user.get(user_id, 0)
        if active_count >= _MAX_ACTIVE_MANAGED_RUNS_PER_USER:
            raise HTTPException(
                status_code=429,
                detail={
                    "message": "Please wait for one of your runs to finish.",
                    "reason": "too_many_active_runs",
                    "active": active_count,
                    "limit": _MAX_ACTIVE_MANAGED_RUNS_PER_USER,
                },
            )
        _active_managed_runs_by_user[user_id] = active_count + 1


def _release_managed_run_slot(user_id: str) -> None:
    """Release one active manual-run slot for a user."""

    with _active_managed_runs_lock:
        active_count = _active_managed_runs_by_user.get(user_id, 0)
        if active_count <= 1:
            _active_managed_runs_by_user.pop(user_id, None)
        else:
            _active_managed_runs_by_user[user_id] = active_count - 1


@contextmanager
def _page_action_slot(user_id: str):
    """Hold one of the user's slots for a one-off action that fetches a page, or raise 429."""

    limit = _MAX_ACTIVE_PAGE_ACTIONS_PER_USER
    if limit <= 0:
        yield
        return
    with _active_page_actions_lock:
        active_count = _active_page_actions_by_user.get(user_id, 0)
        if active_count >= limit:
            raise HTTPException(
                status_code=429,
                detail={
                    "message": "Please wait for one of your page actions to finish.",
                    "reason": "too_many_active_actions",
                    "active": active_count,
                    "limit": limit,
                },
            )
        _active_page_actions_by_user[user_id] = active_count + 1
    try:
        yield
    finally:
        with _active_page_actions_lock:
            active_count = _active_page_actions_by_user.get(user_id, 0)
            if active_count <= 1:
                _active_page_actions_by_user.pop(user_id, None)
            else:
                _active_page_actions_by_user[user_id] = active_count - 1


def _limit_active_page_actions(action):
    """Run a one-off page action inside one of its user's page action slots.

    The wrapped helpers take (supabase_client, user_info, ...) and serve the
    console, API keys and the MCP server alike, so the limit covers them all.
    """

    @functools.wraps(action)
    def run(supabase_client, user_info, *args, **kwargs):
        user_id = str((user_info or {}).get("user_id") or "")
        if not user_id:
            # The helper refuses the request itself.
            return action(supabase_client, user_info, *args, **kwargs)
        with _page_action_slot(user_id):
            return action(supabase_client, user_info, *args, **kwargs)

    return run


def _managed_prompt_list(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    prompts: List[str] = []
    for item in value:
        prompt = _mcp_text(item).strip()
        if prompt:
            prompts.append(prompt)
    return prompts


def _managed_competitor_list(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    return [name for name in (_mcp_text(item).strip() for item in value if item is not None) if name]


def _saved_test_limit_problem(test: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Return why a saved AI Visibility test breaks the action limits, or None.

    Saved tests are rows users write through the database API, so they are
    checked against the same limits as runs created through the API
    (sleepwalker/actions.py) before any credit or provider work starts.
    """

    if test.get("test_type") != "ai_citations":
        return None
    limits = DEFAULT_ACTION_LIMITS
    prompts = _managed_prompt_list(test.get("prompts"))
    platforms = _parse_platforms(_mcp_text(test.get("ai_platforms") or "perplexity"))
    competitors = _managed_competitor_list(test.get("competitors"))
    try:
        validate_saved_visibility_test(prompts, platforms, competitors, limits)
    except ValueError as exc:
        reason = str(exc)
    else:
        return None
    messages = {
        "too_many_prompts": (
            f"This saved test has {len(prompts)} prompts, more than the limit of "
            f"{limits.max_prompts} per run."
        ),
        "prompt_too_long": (
            f"A prompt in this saved test is longer than the limit of "
            f"{limits.max_prompt_chars} characters."
        ),
        "too_many_platforms": (
            f"This saved test uses {len(platforms)} platforms, more than the limit of "
            f"{limits.max_platforms} per run."
        ),
        "too_many_probes": (
            f"This saved test needs {len(prompts) * len(platforms)} probes "
            f"({len(prompts)} prompts on {len(platforms)} platforms), more than the "
            f"limit of {limits.max_probes} per run."
        ),
        "too_many_competitors": (
            f"This saved test tracks {len(competitors)} competitors, more than the "
            f"limit of {limits.max_competitors}."
        ),
    }
    message = messages.get(reason, "This saved test is outside the run limits.")
    return {
        "reason": "saved_test_over_limits",
        "errors": [reason],
        "message": f"{message} Create a saved test within the limits instead.",
    }


def _managed_run_credit_plan(test: Dict[str, Any], test_type: str) -> Optional[Dict[str, Any]]:
    """Return credit reservation metadata for saved dashboard runs.

    Technical Monitoring remains outside the paid credit model while that
    surface is parked; AI Visibility and Content Intelligence are metered.
    """

    if test_type == "content_intelligence":
        estimated_credits = CREDIT_ESTIMATE_CONTENT_RUN_FULL
        return {
            "action_name": CONTENT_INTELLIGENCE_RUNS_CREATE,
            "required_scope": CONTENT_INTELLIGENCE_RUNS_CREATE_SCOPE,
            "estimated_credits": estimated_credits,
            "requested_work": {
                "test_id": test.get("id"),
                "test_type": test_type,
                "url": test.get("url"),
                "analysis_depth": CI_ANALYSIS_DEPTH_FULL,
            },
        }

    if test_type == "ai_citations":
        prompts = _managed_prompt_list(test.get("prompts"))
        platforms = _parse_platforms(_mcp_text(test.get("ai_platforms") or "perplexity"))
        # Saved tests can pin per-platform models (tests.ai_models, including
        # role keywords) and execution honors them, so the reservation must be
        # priced per model too; otherwise a direct column write would run a
        # premium model at the flat default rate.
        overrides = _sanitize_test_ai_models(test.get("ai_models"), test.get("id")) or {}
        flat = DEFAULT_ACTION_LIMITS.credit_units_per_visibility_probe
        per_prompt_credits = sum(
            (
                model_credit_units(platform, overrides.get(platform)) or flat
                for platform in platforms
            ),
            Decimal("0.00"),
        )
        estimated_credits = Decimal(len(prompts)) * per_prompt_credits
        requested_work = {
            "test_id": test.get("id"),
            "test_type": test_type,
            "url": test.get("url"),
            "prompt_count": len(prompts),
            "platform_count": len(platforms),
        }
        if overrides:
            requested_work["models"] = overrides
        return {
            "action_name": VISIBILITY_RUNS_CREATE,
            "required_scope": VISIBILITY_RUNS_CREATE_SCOPE,
            "estimated_credits": estimated_credits,
            "requested_work": requested_work,
        }

    return None


def _reserve_managed_run_credits(
    supabase_client,
    user_info: Dict[str, Any],
    *,
    test: Dict[str, Any],
    test_type: str,
    actor_source: str = "dashboard",
) -> Optional[Dict[str, Any]]:
    credit_plan = _managed_run_credit_plan(test, test_type)
    if not credit_plan:
        return None
    if actor_source == "scheduler" and test_type == "content_intelligence":
        credit_plan["estimated_credits"] = CREDIT_ESTIMATE_CONTENT_RUN_SCORE
        credit_plan["requested_work"]["analysis_depth"] = CI_ANALYSIS_DEPTH_SCORE
    estimated_credits = credit_plan["estimated_credits"]
    if estimated_credits <= 0:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "This run has no billable probes configured.",
                "reason": "empty_billable_work",
            },
        )
    return _reserve_one_off_action_credits(
        supabase_client,
        user_info,
        action_name=credit_plan["action_name"],
        required_scope=credit_plan["required_scope"],
        estimated_credits=estimated_credits,
        requested_work=credit_plan["requested_work"],
        actor_source=actor_source,
    )


def _run_managed_test_for_user(
    test_id: str,
    user_info: Dict[str, Any],
    request: Optional[Request] = None,
    *,
    allowed_test_types: Optional[set[str]] = None,
) -> ManagedTestRunResponse:
    """Run an owned saved test while preserving persistence and usage accounting."""

    user_id = user_info.get("user_id") if user_info else None
    user_email = user_info.get("email") if user_info else None
    if not user_id:
        raise HTTPException(status_code=401, detail="Managed test runs require Supabase user authentication")

    logger.info("Managed run requested by user %s for test %s", user_id, test_id)

    supabase_client = _get_supabase_client()
    _enforce_profile_not_suspended(supabase_client, user_id, request)
    try:
        test_resp = supabase_client.table("tests").select("*").eq("id", test_id).eq("user_id", user_id).single().execute()
    except Exception as e:
        logger.exception("Failed to load managed test %s for user %s: %s", test_id, user_id, e)
        raise HTTPException(status_code=500, detail="Failed to load test")

    test = test_resp.data or None
    if not test:
        raise HTTPException(status_code=404, detail="Test not found")

    test_type = test.get("test_type")
    if test_type not in {"content_intelligence", "ai_citations"}:
        raise HTTPException(status_code=410, detail="Test type is not supported")
    if allowed_test_types is not None and test_type not in allowed_test_types:
        raise HTTPException(status_code=403, detail="This test type is not available over MCP")

    # Validate the stored target before usage checks or any extraction work.
    # Unsafe URLs are rejected without incrementing usage or inserting a run.
    try:
        test["url"] = _normalize_url(test.get("url") or "")
    except HTTPException as exc:
        _audit_security_event(
            supabase_client,
            "unsafe_url_rejected",
            severity="critical",
            user_id=user_id,
            email=user_email,
            test_id=test_id,
            url=test.get("url"),
            request=request,
            reason=str(exc.detail),
            metadata={"endpoint": "run_managed_test"},
        )
        raise

    if test_type == "ai_citations":
        prompts = _managed_prompt_list(test.get("prompts"))
        brand_name = _mcp_text(test.get("brand_name") or "").strip()
        platforms = _parse_platforms(_mcp_text(test.get("ai_platforms") or "perplexity"))
        if not prompts:
            raise HTTPException(status_code=400, detail="No prompts configured for this AI Citations test. Generate prompts first.")
        if not brand_name:
            raise HTTPException(status_code=400, detail="No brand name configured for this AI Citations test.")
        if not platforms:
            raise HTTPException(status_code=400, detail="No supported AI platforms configured for this AI Citations test.")
        # The same action limits as API runs, before any credit or provider work.
        limit_problem = _saved_test_limit_problem(test)
        if limit_problem:
            raise HTTPException(status_code=400, detail=limit_problem)
        _require_configured_visibility_platforms(platforms)
        test["prompts"] = prompts
        test["brand_name"] = brand_name
        test["competitors"] = _managed_competitor_list(test.get("competitors"))

    _acquire_managed_run_slot(user_id)
    try:
        now_iso = datetime.now(timezone.utc).isoformat()
        billing_context = _reserve_managed_run_credits(
            supabase_client,
            user_info,
            test=test,
            test_type=test_type,
        )
        billing_guard = _OneOffBillingGuard(supabase_client, billing_context)
        # Extract i18n params (default to English/US)
        i18n_language = test.get("language") or "en"
        i18n_country = test.get("country") or "US"
        logger.info("Managed test %s i18n: raw_lang=%s raw_country=%s → using lang=%s country=%s",
                    test_id, test.get("language"), test.get("country"), i18n_language, i18n_country)
        with billing_guard:
            if test_type == "content_intelligence":
                # Fetch previous run for sequential comparison
                prev_ca_result = _fetch_previous_ca_result(supabase_client, test_id)
                prev_scores = (prev_ca_result or {}).get("scores") if prev_ca_result else None
                result = _execute_ci_run(
                    url=test["url"], test_id=test_id, prev_scores=prev_scores,
                    language=i18n_language, country=i18n_country,
                    analysis_depth=CI_ANALYSIS_DEPTH_FULL,
                    prev_ca_result=prev_ca_result,
                )
                # Attach deterministic delta to ca_result (engine-aware:
                # cross-engine comparisons come back as a baseline reset)
                ca_result = result.get("ca_result") or {}
                if ca_result:
                    ca_result["delta"] = compare_ca_results(prev_ca_result, ca_result)
                    result["ca_result"] = ca_result
            elif test_type == "ai_citations":
                prompts = test.get("prompts") or []
                brand_name = test.get("brand_name") or ""
                ai_platforms = test.get("ai_platforms") or "perplexity"  # Default to perplexity for backwards compat
                competitors = test.get("competitors") or []
                result = _execute_ac_run(
                    url=test["url"],
                    brand_name=brand_name,
                    prompts=prompts,
                    test_id=test_id,
                    platform=ai_platforms,
                    competitors=competitors,
                    language=i18n_language,
                    country=i18n_country,
                    models=_sanitize_test_ai_models(test.get("ai_models"), test_id),
                )
            try:
                _persist_managed_run(supabase_client, test, user_id, result, now_iso)
            except Exception as e:
                logger.exception("Failed to persist managed run for test %s: %s", test_id, e)
                raise HTTPException(status_code=500, detail="Failed to persist run")

            response_payload = {
                "test_id": test_id,
                "test_type": test_type,
                "status": result["status"],
                "explanation": result["explanation"],
                "url": result["url"],
                "timestamp": now_iso,
                "rule": test.get("rule"),
                "run_id": result.get("run_id"),
                "run_dir": result.get("run_dir"),
                "engine_mode": result.get("engine_mode"),
                "overall_score": result.get("overall_score"),
                "overall_band": result.get("overall_band"),
                "ca_result": result.get("ca_result") or {},
            }
            billable = _mcp_text(result.get("status")).strip().lower() not in {"fail", "denied", "site_error"}
            response_payload = billing_guard.finalize(
                response_payload,
                billable=billable,
                reason="managed_run_completed" if billable else "managed_run_not_billable",
            )
            return ManagedTestRunResponse(**response_payload)
    finally:
        _release_managed_run_slot(user_id)


@app.post("/v1/tests/{test_id}/run", response_model=ManagedTestRunResponse)
def run_managed_test(test_id: str, request: Request) -> ManagedTestRunResponse:
    """Run a saved test with backend-owned persistence and usage accounting."""

    user_info = _require_supabase_user_auth(request)
    test_id = _require_uuid(test_id, not_found="Test not found")
    return _run_managed_test_for_user(test_id, user_info, request)


def _visibility_run_request_from_body(
    body: VisibilityRunCreateRequest,
    normalized_url: str,
) -> VisibilityRunRequest:
    """Convert the API model into the pure action-governance request shape."""

    return VisibilityRunRequest(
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
        # Blank keys must become None: clients (the CLI shipped this way) send
        # "" when no key was given, and storing "" collides on the
        # (user_id, source, idempotency_key) unique index for every later
        # keyless create, while NULLs never collide.
        idempotency_key=(body.idempotency_key or "").strip() or None,
        models=dict(body.models) if body.models else None,
    )


def _parse_credit_expiry(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _get_available_credit_units(
    supabase_client,
    user_id: str,
    *,
    now: Optional[datetime] = None,
) -> Decimal:
    """Return active remaining credits for a user."""

    now_dt = now or datetime.now(timezone.utc)
    resp = (
        supabase_client.table("credit_grants")
        .select("remaining_credit_units,expires_at")
        .eq("user_id", user_id)
        .execute()
    )
    rows = resp.data or []
    if isinstance(rows, dict):
        rows = [rows]

    total = Decimal("0.00")
    for row in rows:
        try:
            remaining = Decimal(str(row.get("remaining_credit_units") or "0"))
        except Exception:
            continue
        if remaining <= 0:
            continue
        expiry_value = row.get("expires_at")
        expires_at = _parse_credit_expiry(expiry_value)
        if expiry_value and expires_at is None:
            continue
        if expires_at is not None and expires_at <= now_dt:
            continue
        total += remaining
    return total


def _visibility_requested_work_payload(
    run_request: VisibilityRunRequest,
    probes: tuple[VisibilityProbe, ...],
) -> Dict[str, Any]:
    if probes:
        return build_visibility_requested_work(run_request, probes)
    return {
        "url": run_request.url,
        "target_entity": run_request.target_entity,
        "language": run_request.language,
        "country": run_request.country,
        "competitors": list(run_request.competitors or ()),
        "prompt_count": len(run_request.prompts or ()),
        "platform_count": len(run_request.platforms or ()),
        "probe_count": len(run_request.probes or ()),
        "platforms": list(run_request.platforms or ()),
        "idempotency_key": run_request.idempotency_key,
    }


def _visibility_probe_latency_ms(*values: Any) -> Optional[int]:
    for value in values:
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            continue
        if seconds >= 0:
            return int(round(seconds * 1000))
    return None


def _visibility_probe_execution_error(
    probe: Dict[str, Any],
    *,
    message: str,
    code: str = "probe_error",
) -> Dict[str, Any]:
    prompt = _mcp_text(probe.get("prompt"))
    platform = _mcp_text(probe.get("platform") or "unknown")
    return {
        "probe_id": probe.get("id"),
        "run_id": probe.get("run_id"),
        "user_id": probe.get("user_id"),
        "status": "errored",
        "result": {
            "user_id": probe.get("user_id"),
            "run_id": probe.get("run_id"),
            "probe_id": probe.get("id"),
            "platform": platform,
            "model": probe.get("model"),
            "prompt": prompt,
            "response_text": "",
            "response_excerpt": "",
            "citations": [],
            "body_mentions": {},
            "citation_mentions": {},
            "competitor_mentions": {},
            "mentioned": False,
            "tokens_used": 0,
            "latency_ms": None,
            "error_code": code,
            "error_message": message,
            "provider_metadata": {"source": "visibility_probe_worker"},
        },
    }


def _execute_visibility_probe(probe: Dict[str, Any]) -> Dict[str, Any]:
    """Execute one normalized visibility probe and map it to a result row.

    This is intentionally persistence-free. Queue claiming and result settlement
    stay separate so API/MCP/CLI writes cannot bypass authorization, metering, or
    worker leasing.
    """

    prompt = _mcp_text(probe.get("prompt")).strip()
    platform = _mcp_text(probe.get("platform")).strip()
    target_entity = _mcp_text(probe.get("target_entity")).strip()
    target_url = _mcp_text(probe.get("target_url")).strip()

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
        return _visibility_probe_execution_error(
            probe,
            code="probe_invalid",
            message=f"Visibility probe is missing: {', '.join(missing)}",
        )

    competitors = _mcp_string_list(probe.get("competitors"))
    probe_model = _mcp_text(probe.get("model")).strip()
    # Key by the lowercased platform: ac_query parses platform specs to
    # lowercase ids, so a case-mismatched stored row must not silently
    # drop its model override.
    try:
        ac_result = query_citations(
            prompts=[prompt],
            brand_name=target_entity,
            url=target_url,
            platform=platform,
            competitors=competitors,
            language=_mcp_text(probe.get("language") or "en"),
            country=_mcp_text(probe.get("country") or "US"),
            models={platform.lower(): probe_model} if probe_model else None,
        )
    except Exception as exc:
        logger.exception(
            "Visibility probe execution failed: probe_id=%s run_id=%s platform=%s",
            probe.get("id"),
            probe.get("run_id"),
            platform,
        )
        return _visibility_probe_execution_error(
            probe,
            code="provider_exception",
            message=str(exc),
        )

    ac_payload = ac_result if isinstance(ac_result, dict) else {}
    results = ac_payload.get("results") if isinstance(ac_payload.get("results"), list) else []
    first_result = results[0] if isinstance(results, list) and results else {}
    if not isinstance(first_result, dict) or not first_result:
        return _visibility_probe_execution_error(
            probe,
            code="provider_error",
            message=_mcp_text(ac_payload.get("error") or "No provider result returned"),
        )

    error_message = _mcp_text(first_result.get("error") or ac_payload.get("error"))
    errored = _is_errored_result(first_result)
    if errored and not error_message:
        error_message = "Empty provider response"

    response_text = _mcp_text(first_result.get("response_text"))
    latency_ms = _visibility_probe_latency_ms(
        first_result.get("elapsed_seconds"),
        ac_payload.get("elapsed_seconds"),
    )
    prompt_provider_metadata = _mcp_dict(first_result.get("provider_metadata"))
    provider_metadata = {
        "source": "visibility_probe_worker",
        "analysis_date": ac_payload.get("analysis_date"),
        "summary": _mcp_dict(ac_payload.get("summary")),
        "provider_platform": ac_payload.get("platform"),
        "total_tokens": ac_payload.get("total_tokens"),
        "elapsed_seconds": ac_payload.get("elapsed_seconds"),
    }
    if prompt_provider_metadata:
        provider_metadata["provider_response"] = prompt_provider_metadata
    search_trace = normalize_search_trace(first_result.get("search_trace"))
    if search_trace is not None:
        provider_metadata["search_trace"] = search_trace
    result_row = {
        "user_id": probe.get("user_id"),
        "run_id": probe.get("run_id"),
        "probe_id": probe.get("id"),
        "platform": _mcp_text(first_result.get("platform") or platform),
        "model": probe.get("model") or ac_payload.get("model"),
        "prompt": _mcp_text(first_result.get("prompt") or prompt),
        "response_text": response_text,
        "response_excerpt": _mcp_excerpt(response_text),
        "citations": _mcp_string_list(first_result.get("citations")),
        "body_mentions": _mcp_dict(first_result.get("body_mentions")),
        "citation_mentions": _mcp_dict(first_result.get("citation_mentions")),
        "competitor_mentions": _mcp_dict(first_result.get("competitor_mentions")),
        "mentioned": bool(first_result.get("mentioned")),
        "tokens_used": int(first_result.get("tokens_used") or 0),
        "latency_ms": latency_ms,
        "error_code": "provider_error" if errored else None,
        "error_message": error_message if errored else None,
        "provider_metadata": provider_metadata,
    }
    return {
        "probe_id": probe.get("id"),
        "run_id": probe.get("run_id"),
        "user_id": probe.get("user_id"),
        "status": "errored" if errored else "succeeded",
        "result": result_row,
    }


def _visibility_probe_execution_is_billable(execution: Dict[str, Any]) -> bool:
    """Return whether a completed probe produced user-inspectable work."""

    status = _mcp_text(execution.get("status")).strip()
    if status == "succeeded":
        return True
    if status != "errored":
        return False

    result = _mcp_dict(execution.get("result"))
    if _mcp_text(result.get("response_text")).strip():
        return True
    if _mcp_text(result.get("response_excerpt")).strip():
        return True
    return bool(_mcp_string_list(result.get("citations")))


def _visibility_probe_execution_settled_credits(
    probe: Dict[str, Any],
    execution: Dict[str, Any],
) -> Decimal:
    if not _visibility_probe_execution_is_billable(execution):
        return Decimal("0.00")
    try:
        reserved = Decimal(str(probe.get("reserved_credits") or "0"))
    except Exception:
        return Decimal("0.00")
    if reserved < 0:
        return Decimal("0.00")
    return reserved.quantize(Decimal("0.01"))


def _complete_visibility_probe(
    supabase_client,
    execution: Dict[str, Any],
    *,
    worker_id: str,
    settled_credits: Optional[Decimal] = None,
) -> Dict[str, Any]:
    """Persist one visibility probe execution through the DB settlement RPC."""

    probe_id = execution.get("probe_id")
    status = _mcp_text(execution.get("status")).strip()
    worker = _mcp_text(worker_id).strip()
    if not probe_id:
        raise ValueError("visibility probe completion requires probe_id")
    if not worker:
        raise ValueError("visibility probe completion requires worker_id")
    if status not in {"succeeded", "errored", "timed_out", "cancelled"}:
        raise ValueError(f"invalid visibility probe completion status: {status}")

    params: Dict[str, Any] = {
        "p_probe_id": probe_id,
        "p_worker_id": worker,
        "p_status": status,
        "p_result": execution.get("result") or {},
        "p_settled_credits": (
            _credit_number(settled_credits)
            if settled_credits is not None
            else None
        ),
    }
    resp = supabase_client.rpc("complete_visibility_probe", params).execute()
    return resp.data or {}


def _claim_visibility_probes(
    supabase_client,
    *,
    worker_id: str,
    platform: Optional[str] = None,
    limit: int = 20,
    lease_seconds: int = 300,
    max_attempts: int = 3,
) -> List[Dict[str, Any]]:
    """Claim a batch of normalized visibility probes for one worker."""

    worker = _mcp_text(worker_id).strip()
    if not worker:
        raise ValueError("visibility probe claiming requires worker_id")
    params = {
        "p_limit": limit,
        "p_platform": platform,
        "p_worker_id": worker,
        "p_lease_seconds": lease_seconds,
        "p_max_attempts": max_attempts,
    }
    resp = supabase_client.rpc("claim_visibility_probes", params).execute()
    data = resp.data or {}
    probes = data.get("probes") if isinstance(data, dict) else []
    return [probe for probe in probes if isinstance(probe, dict)]


def _extend_visibility_probe_leases(
    supabase_client,
    probe_ids: List[Any],
    *,
    worker_id: str,
    lease_seconds: int,
) -> None:
    """Push out the lease on probes this worker still holds and is still running.

    A batch is processed serially and a single provider call can take tens of
    seconds, so a large batch can outlast its original claim lease. Without
    renewal the still-``running`` tail becomes eligible for re-claim by another
    worker and gets executed a second time, which wastes paid provider
    calls. Renewing while this worker is alive keeps the
    lease valid; if the worker dies mid-batch no renewal happens, the lease
    lapses, and re-claim still recovers the work. The ``worker_id`` +
    ``status='running'`` filters guarantee we only ever extend probes we still
    own and that are not yet terminal. Best-effort: a failed renewal is logged,
    not raised, so it can never fail an otherwise-successful batch.
    """
    ids = [pid for pid in probe_ids if pid]
    if not ids:
        return
    new_deadline = (
        datetime.now(timezone.utc) + timedelta(seconds=lease_seconds)
    ).isoformat()
    try:
        (
            supabase_client.table("visibility_probes")
            .update({"lease_expires_at": new_deadline})
            .in_("id", ids)
            .eq("worker_id", worker_id)
            .eq("status", "running")
            .execute()
        )
    except Exception as exc:
        logger.warning("Failed to renew visibility probe leases (non-fatal): %s", exc)


@contextmanager
def _lease_heartbeat(renew, lease_seconds):
    stop = threading.Event()
    def heartbeat():
        while not stop.wait(max(15, lease_seconds // 3)):
            try:
                renew()
            except Exception:
                logger.exception("Worker lease renewal failed")
    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def _process_visibility_probe_batch(
    supabase_client,
    *,
    worker_id: str,
    platform: Optional[str] = None,
    limit: int = 20,
    lease_seconds: int = 300,
    max_attempts: int = 3,
) -> Dict[str, Any]:
    """Claim, execute, and complete one batch of visibility probes.

    This is called by a disabled-by-default internal route so future worker
    scheduling can reuse the same queue and settlement boundary.
    """

    worker_id = f"{worker_id}:{uuid4()}"
    recovery = supabase_client.rpc("expire_exhausted_visibility_probes", {
        "p_limit": limit, "p_max_attempts": max_attempts, "p_platform": platform,
    }).execute()
    recovered_runs = (recovery.data or {}).get("terminal_run_ids") or []
    probes = _claim_visibility_probes(
        supabase_client,
        worker_id=worker_id,
        platform=platform,
        limit=limit,
        lease_seconds=lease_seconds,
        max_attempts=max_attempts,
    )
    completed = 0
    errored = 0
    completion_errors = 0
    completed_probe_ids: List[Any] = []
    terminal_run_ids: set[Any] = set(recovered_runs)
    compatibility_errors = 0
    claimed_probe_ids = [probe.get("id") for probe in probes]
    # Renew the lease roughly twice per lease window (min every 30s) so a slow
    # serial batch keeps its claim fresh instead of letting the tail expire.
    lease_renew_interval = max(30, lease_seconds // 2)
    last_lease_renew = datetime.now(timezone.utc)
    with _lease_heartbeat(lambda: _extend_visibility_probe_leases(
        supabase_client, claimed_probe_ids, worker_id=worker_id, lease_seconds=lease_seconds,
    ), lease_seconds):
        for probe in probes:
            now_ts = datetime.now(timezone.utc)
            if (now_ts - last_lease_renew).total_seconds() >= lease_renew_interval:
                _extend_visibility_probe_leases(
                    supabase_client,
                    claimed_probe_ids,
                    worker_id=worker_id,
                    lease_seconds=lease_seconds,
                )
                last_lease_renew = now_ts
            execution = _execute_visibility_probe(probe)
            if execution.get("status") == "errored":
                errored += 1
            try:
                settled_credits = _visibility_probe_execution_settled_credits(
                    probe,
                    execution,
                )
                completion = _complete_visibility_probe(
                    supabase_client,
                    execution,
                    worker_id=worker_id,
                    settled_credits=settled_credits,
                )
                completed += 1
                completed_probe_ids.append(execution.get("probe_id"))
                if completion.get("remaining_probe_count") == 0:
                    terminal_run_ids.add(completion.get("run_id") or execution.get("run_id"))
            except Exception:
                completion_errors += 1
                logger.exception(
                    "Failed to complete visibility probe: probe_id=%s run_id=%s",
                    execution.get("probe_id"),
                    execution.get("run_id"),
                )
    refreshed_run_ids: List[Any] = []
    for run_id in sorted(run_id for run_id in terminal_run_ids if run_id):
        try:
            _build_and_store_visibility_ca_result(supabase_client, str(run_id))
            refreshed_run_ids.append(run_id)
        except Exception:
            compatibility_errors += 1
            logger.exception("Failed to refresh visibility ca_result: run_id=%s", run_id)
    return {
        "claimed_count": len(probes),
        "completed_count": completed,
        "errored_count": errored,
        "completion_error_count": completion_errors,
        "compatibility_error_count": compatibility_errors,
        "completed_probe_ids": completed_probe_ids,
        "refreshed_run_ids": refreshed_run_ids,
    }


def _credit_number(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01")))


def _visibility_action_decision_payload(
    action_decision_id: str,
    actor: ActionActor,
    decision: ActionDecision,
    requested_work: Dict[str, Any],
    idempotency_key: Optional[str],
    *,
    resource_id: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "id": action_decision_id,
        "action_name": decision.action_name,
        "actor_type": actor.actor_type,
        "actor_id": actor.actor_id,
        "source": actor.source,
        "user_id": actor.user_id,
        "allowed": decision.allowed,
        "reason": decision.reason,
        "required_scope": decision.required_scope,
        "estimated_credits": _credit_number(decision.estimated_credits),
        "limits_applied": dict(decision.limits_applied or {}),
        "requested_work": requested_work,
        "resource_type": "visibility_run",
        "resource_id": resource_id,
        "idempotency_key": idempotency_key,
        "metadata": {
            "errors": list(decision.errors or ()),
            "reserved_credits": _credit_number(decision.reserved_credits),
            "queued_probe_count": decision.queued_probe_count,
            "skipped_probe_count": decision.skipped_probe_count,
            "skipped_reason": "insufficient_credits" if decision.skipped_probe_count else None,
        },
    }


def _insert_visibility_action_decision(
    supabase_client,
    actor: ActionActor,
    decision: ActionDecision,
    requested_work: Dict[str, Any],
    idempotency_key: Optional[str],
) -> str:
    decision_id = str(uuid4())
    payload = _visibility_action_decision_payload(
        decision_id,
        actor,
        decision,
        requested_work,
        idempotency_key,
    )
    try:
        supabase_client.table("action_decisions").insert(payload).execute()
    except Exception as exc:
        logger.exception("Failed to persist visibility action decision: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="Visibility action storage is unavailable",
        ) from exc
    return decision_id


def _find_existing_visibility_run(
    supabase_client,
    *,
    user_id: str,
    source: str,
    idempotency_key: Optional[str],
) -> Optional[Dict[str, Any]]:
    if not idempotency_key:
        return None
    try:
        resp = (
            supabase_client.table("visibility_runs")
            .select(
                "id,action_decision_id,status,estimated_credits,"
                "reserved_credits,requested_probe_count,queued_probe_count,"
                "cancelled_probe_count,metadata"
            )
            .eq("user_id", user_id)
            .eq("source", source)
            .eq("idempotency_key", idempotency_key)
            .limit(1)
            .execute()
        )
    except Exception as exc:
        logger.exception("Failed to check visibility idempotency: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="Visibility action storage is unavailable",
        ) from exc
    rows = resp.data or []
    if isinstance(rows, dict):
        return rows
    return rows[0] if rows else None


def _existing_visibility_response(row: Dict[str, Any]) -> VisibilityRunCreateResponse:
    metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    skipped_probe_count = int(row.get("cancelled_probe_count") or metadata.get("skipped_probe_count") or 0)
    return VisibilityRunCreateResponse(
        action_decision_id=str(row.get("action_decision_id") or ""),
        run_id=str(row.get("id")),
        status=str(row.get("status") or "queued"),
        estimated_credits=str(row.get("estimated_credits") or "0.00"),
        reserved_credits=_visibility_credit_text(row.get("reserved_credits")),
        probe_count=int(row.get("requested_probe_count") or 0),
        queued_probe_count=int(row.get("queued_probe_count") or 0),
        skipped_probe_count=skipped_probe_count,
        skipped_reason="insufficient_credits" if skipped_probe_count else None,
        prompt_count=int(metadata.get("prompt_count") or 0),
        platform_count=int(metadata.get("platform_count") or 0),
    )


def _visibility_credit_text(value: Any) -> str:
    try:
        return str(Decimal(str(value or "0")).quantize(Decimal("0.01")))
    except Exception:
        return "0.00"


def _visibility_probe_status_payload(
    probe: Dict[str, Any],
    result_by_probe_id: Dict[Any, Dict[str, Any]],
) -> Dict[str, Any]:
    result = result_by_probe_id.get(probe.get("id")) or {}
    payload = {
        "id": probe.get("id"),
        "ordinal": _visibility_int(probe.get("ordinal")),
        "prompt": _mcp_text(probe.get("prompt")),
        "platform": _mcp_text(probe.get("platform") or "unknown"),
        "model": probe.get("model"),
        "status": _mcp_text(probe.get("status") or "queued"),
        "language": _mcp_text(probe.get("language") or "en"),
        "country": _mcp_text(probe.get("country") or "US"),
        "target_entity": _mcp_text(probe.get("target_entity")),
        "target_url": _mcp_text(probe.get("target_url")),
        "attempt_count": _visibility_int(probe.get("attempt_count")),
        "worker_id": probe.get("worker_id"),
        "lease_expires_at": probe.get("lease_expires_at"),
        "started_at": probe.get("started_at"),
        "completed_at": probe.get("completed_at"),
        "reserved_credits": _visibility_credit_text(probe.get("reserved_credits")),
        "settled_credits": _visibility_credit_text(probe.get("settled_credits")),
        "error_code": probe.get("error_code") or result.get("error_code"),
        "error_message": probe.get("error_message") or result.get("error_message"),
    }
    if result:
        payload["result"] = {
            "mentioned": bool(result.get("mentioned")),
            "citation_count": len(_mcp_string_list(result.get("citations"))),
            "tokens_used": _visibility_int(result.get("tokens_used")),
            "latency_ms": result.get("latency_ms"),
            "response_excerpt": _mcp_excerpt(result.get("response_excerpt") or result.get("response_text")),
        }
    return payload


def _visibility_run_status_response(
    run: Dict[str, Any],
    *,
    probes: Optional[List[Dict[str, Any]]] = None,
    results: Optional[List[Dict[str, Any]]] = None,
    include_results: bool = False,
    results_offset: int = 0,
    results_limit: Optional[int] = None,
) -> VisibilityRunStatusResponse:
    result_by_probe_id = {
        row.get("probe_id"): row
        for row in (results or [])
        if isinstance(row, dict) and row.get("probe_id")
    }
    compact_probes = [
        _visibility_probe_status_payload(probe, result_by_probe_id)
        for probe in sorted((probes or []), key=_visibility_result_sort_key)
    ]
    ca_result = run.get("compatibility_ca_result") if include_results else None
    if include_results and not isinstance(ca_result, dict):
        merged_results = _merge_visibility_result_probe_metadata(
            probes or [],
            results or [],
        )
        ca_result = _build_visibility_ca_result(
            run,
            merged_results,
            results_offset=results_offset,
            results_limit=results_limit,
        )
    summary = _visibility_summary_with_rollup(run, ca_result=ca_result)
    if isinstance(ca_result, dict):
        ca_summary = _mcp_dict(ca_result.get("summary"))
        score = summary.get("overall_score")
        band = summary.get("overall_band")
        if score is not None:
            ca_result["summary"] = {
                **ca_summary,
                "overall_score": ca_summary.get("overall_score") if ca_summary.get("overall_score") is not None else score,
                "overall_band": ca_summary.get("overall_band") or band,
            }
    return VisibilityRunStatusResponse(
        run_id=_mcp_text(run.get("id")),
        action_decision_id=run.get("action_decision_id"),
        status=_mcp_text(run.get("status") or "queued"),
        source=run.get("source"),
        created_at=run.get("created_at"),
        started_at=run.get("started_at"),
        completed_at=run.get("completed_at"),
        url=_mcp_text(run.get("url")),
        target_entity=_mcp_text(run.get("target_entity")),
        language=_mcp_text(run.get("language") or "en"),
        country=_mcp_text(run.get("country") or "US"),
        requested_probe_count=_visibility_int(run.get("requested_probe_count")),
        queued_probe_count=_visibility_int(run.get("queued_probe_count")),
        running_probe_count=_visibility_int(run.get("running_probe_count")),
        succeeded_probe_count=_visibility_int(run.get("succeeded_probe_count")),
        errored_probe_count=_visibility_int(run.get("errored_probe_count")),
        cancelled_probe_count=_visibility_int(run.get("cancelled_probe_count")),
        estimated_credits=_visibility_credit_text(run.get("estimated_credits")),
        reserved_credits=_visibility_credit_text(run.get("reserved_credits")),
        settled_credits=_visibility_credit_text(run.get("settled_credits")),
        summary=summary,
        ca_result=ca_result if isinstance(ca_result, dict) else None,
        probes=compact_probes,
    )


def _visibility_summary_with_rollup(
    row: Dict[str, Any],
    *,
    ca_result: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    summary = dict(_mcp_dict(row.get("summary")))
    if summary.get("overall_score") is not None and summary.get("overall_band"):
        return summary

    score = None
    band = None
    if isinstance(ca_result, dict):
        score, band = _derive_ac_rollup(ca_result)
    if score is None:
        score, band = _derive_ac_rollup({"summary": summary})
    if score is None and summary.get("mention_rate") is not None:
        # Older direct visibility rows may have a compact summary without
        # total_prompts. If the row reports successful probes, mention_rate is
        # still safe to expose as the generic visibility score.
        succeeded = _visibility_int(row.get("succeeded_probe_count"))
        if succeeded > 0:
            try:
                score = max(0, min(100, int(summary.get("mention_rate"))))
                band = _classify_ac_visibility_band(score)
            except (TypeError, ValueError):
                score = None
                band = None
    if score is not None:
        summary["overall_score"] = summary.get("overall_score") if summary.get("overall_score") is not None else score
        summary["overall_band"] = summary.get("overall_band") or band
    return summary


def _visibility_run_list_item(row: Dict[str, Any]) -> VisibilityRunListItem:
    return VisibilityRunListItem(
        run_id=_mcp_text(row.get("id")),
        status=_mcp_text(row.get("status") or "queued"),
        source=row.get("source"),
        created_at=row.get("created_at"),
        started_at=row.get("started_at"),
        completed_at=row.get("completed_at"),
        url=_mcp_text(row.get("url")),
        target_entity=_mcp_text(row.get("target_entity")),
        language=_mcp_text(row.get("language") or "en"),
        country=_mcp_text(row.get("country") or "US"),
        requested_probe_count=_visibility_int(row.get("requested_probe_count")),
        queued_probe_count=_visibility_int(row.get("queued_probe_count")),
        running_probe_count=_visibility_int(row.get("running_probe_count")),
        succeeded_probe_count=_visibility_int(row.get("succeeded_probe_count")),
        errored_probe_count=_visibility_int(row.get("errored_probe_count")),
        cancelled_probe_count=_visibility_int(row.get("cancelled_probe_count")),
        estimated_credits=_visibility_credit_text(row.get("estimated_credits")),
        settled_credits=_visibility_credit_text(row.get("settled_credits")),
        summary=_visibility_summary_with_rollup(row),
    )


def _list_visibility_runs_for_user(
    supabase_client,
    *,
    user_id: str,
    status: Optional[str] = None,
    limit: int = 20,
    starting_after: Optional[str] = None,
) -> VisibilityRunListResponse:
    safe_limit = max(1, min(int(limit or 20), 100))
    cursor_created_at: Optional[str] = None
    try:
        if starting_after:
            cursor_resp = (
                supabase_client.table("visibility_runs")
                .select("id,created_at")
                .eq("user_id", user_id)
                .eq("id", starting_after)
                .single()
                .execute()
            )
            cursor_row = cursor_resp.data if isinstance(cursor_resp.data, dict) else None
            cursor_created_at = str(cursor_row.get("created_at") or "") if cursor_row else ""
            if not cursor_created_at:
                raise HTTPException(
                    status_code=400,
                    detail={
                        "error": "invalid_cursor",
                        "message": "starting_after does not match a visible run",
                    },
                )
        query = (
            supabase_client.table("visibility_runs")
            .select(
                "id,status,source,created_at,started_at,completed_at,url,"
                "target_entity,language,country,requested_probe_count,"
                "queued_probe_count,running_probe_count,succeeded_probe_count,"
                "errored_probe_count,cancelled_probe_count,estimated_credits,"
                "settled_credits,summary"
            )
            .eq("user_id", user_id)
        )
        if status:
            query = query.eq("status", status)
        if cursor_created_at:
            query = query.lt("created_at", cursor_created_at)
        resp = query.order("created_at", desc=True).limit(safe_limit + 1).execute()
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to list visibility runs for user %s: %s", user_id, exc)
        raise HTTPException(
            status_code=503,
            detail="Visibility run storage is unavailable",
        ) from exc
    rows = _as_rows(resp.data)
    has_more = len(rows) > safe_limit
    visible_rows = rows[:safe_limit]
    next_starting_after = _mcp_text(visible_rows[-1].get("id")) if has_more and visible_rows else None
    return VisibilityRunListResponse(
        runs=[_visibility_run_list_item(row) for row in visible_rows],
        limit=safe_limit,
        has_more=has_more,
        next_starting_after=next_starting_after,
    )


def _get_visibility_run_status_for_user(
    supabase_client,
    *,
    user_id: str,
    run_id: str,
    include_probes: bool = False,
    include_results: bool = False,
    results_offset: int = 0,
    results_limit: Optional[int] = None,
) -> VisibilityRunStatusResponse:
    try:
        run_resp = (
            supabase_client.table("visibility_runs")
            .select("*")
            .eq("id", run_id)
            .eq("user_id", user_id)
            .single()
            .execute()
        )
    except Exception as exc:
        if _mcp_is_not_found_error(exc):
            raise HTTPException(status_code=404, detail="Visibility run not found") from exc
        logger.exception("Failed to read visibility run %s: %s", run_id, exc)
        raise HTTPException(
            status_code=503,
            detail="Visibility run storage is unavailable",
        ) from exc
    run = run_resp.data if isinstance(run_resp.data, dict) else None
    if not run:
        raise HTTPException(status_code=404, detail="Visibility run not found")

    probes: List[Dict[str, Any]] = []
    results: List[Dict[str, Any]] = []
    should_fetch_probes = include_probes or include_results
    if should_fetch_probes:
        probes_resp = (
            supabase_client.table("visibility_probes")
            .select("*")
            .eq("run_id", run_id)
            .eq("user_id", user_id)
            .execute()
        )
        probes = _as_rows(probes_resp.data)
    if include_results:
        results_resp = (
            supabase_client.table("visibility_probe_results")
            .select("*")
            .eq("run_id", run_id)
            .eq("user_id", user_id)
            .execute()
        )
        results = _as_rows(results_resp.data)
    return _visibility_run_status_response(
        run,
        probes=probes,
        results=results,
        include_results=include_results,
        results_offset=results_offset,
        results_limit=results_limit,
    )


def _insert_visibility_run_and_probes(
    supabase_client,
    actor: ActionActor,
    run_request: VisibilityRunRequest,
    decision: ActionDecision,
    action_decision_id: str,
    probes: tuple[VisibilityProbe, ...],
    requested_work: Dict[str, Any],
) -> str:
    run_id = str(uuid4())
    prompt_count = len({probe.prompt.casefold() for probe in probes})
    platform_count = len({probe.platform for probe in probes})
    queued_probe_count = max(0, min(decision.queued_probe_count, len(probes)))
    skipped_probe_count = max(0, len(probes) - queued_probe_count)
    run_metadata = {
        "action_name": decision.action_name,
        "prompt_count": prompt_count,
        "platform_count": platform_count,
        "requested_probe_count": len(probes),
        "queued_probe_count": queued_probe_count,
        "skipped_probe_count": skipped_probe_count,
        "skipped_reason": "insufficient_credits" if skipped_probe_count else None,
    }
    run_payload = {
        "id": run_id,
        "user_id": actor.user_id,
        "action_decision_id": action_decision_id,
        "source": actor.source,
        "created_by_actor_type": actor.actor_type,
        "created_by_actor_id": actor.actor_id,
        "status": "queued",
        "url": run_request.url,
        "target_entity": run_request.target_entity,
        "competitors": list(run_request.competitors or ()),
        "language": run_request.language,
        "country": run_request.country,
        "requested_probe_count": len(probes),
        "queued_probe_count": queued_probe_count,
        "cancelled_probe_count": skipped_probe_count,
        "estimated_credits": _credit_number(decision.estimated_credits),
        "reserved_credits": _credit_number(decision.reserved_credits),
        "idempotency_key": run_request.idempotency_key,
        "metadata": run_metadata,
    }
    action_payload = _visibility_action_decision_payload(
        action_decision_id,
        actor,
        decision,
        requested_work,
        run_request.idempotency_key,
        resource_id=run_id,
    )
    probe_rows = []
    for index, probe in enumerate(probes):
        will_run = index < queued_probe_count
        # Each probe reserves its resolved model price (an explicit catalog
        # price, including for priced defaults, or the flat fallback); funding
        # order in authorize_visibility_run matches this index order, so the
        # queued prices sum to decision.reserved_credits.
        probe_rows.append({
            "id": str(uuid4()),
            "user_id": actor.user_id,
            "run_id": run_id,
            "ordinal": probe.ordinal,
            "prompt": probe.prompt,
            "platform": probe.platform,
            "model": probe.model,
            "language": probe.language,
            "country": probe.country,
            "target_entity": probe.target_entity,
            "target_url": probe.target_url,
            "status": "queued" if will_run else "cancelled",
            "reserved_credits": _credit_number(probe_credit_units(probe)) if will_run else 0.0,
            "completed_at": None if will_run else datetime.now(timezone.utc).isoformat(),
            "error_code": None if will_run else "insufficient_credits",
            "error_message": None if will_run else "Not run because the account did not have enough credits for every requested probe.",
            "metadata": {
                "not_run_reason": None if will_run else "insufficient_credits",
            },
        })
    usage_payload = {
        "id": str(uuid4()),
        "user_id": actor.user_id,
        "source": actor.source,
        "actor_type": actor.actor_type,
        "actor_token_id": actor.actor_id,
        "action_name": decision.action_name,
        "resource_type": "visibility_run",
        "resource_id": run_id,
        "action_decision_id": action_decision_id,
        "run_id": run_id,
        "event_type": "reservation",
        "raw_units": len(probes),
        "credit_units": _credit_number(decision.reserved_credits),
        "prompt_count": prompt_count,
        "probe_count": queued_probe_count,
        "status": "reserved",
        "idempotency_key": run_request.idempotency_key,
        "metadata": {
            "queued_only": True,
            "reservation": True,
            "estimated_credits": _credit_number(decision.estimated_credits),
            "reserved_credits": _credit_number(decision.reserved_credits),
            "requested_probe_count": len(probes),
            "queued_probe_count": queued_probe_count,
            "skipped_probe_count": skipped_probe_count,
            "skipped_reason": "insufficient_credits" if skipped_probe_count else None,
        },
    }
    try:
        supabase_client.rpc(
            "create_visibility_run_queue",
            {
                "p_action_decision": action_payload,
                "p_visibility_run": run_payload,
                "p_visibility_probes": probe_rows,
                "p_usage_event": usage_payload,
            },
        ).execute()
    except Exception as exc:
        logger.exception("Failed to persist visibility run %s: %s", run_id, exc)
        raise HTTPException(
            status_code=503,
            detail="Visibility run storage is unavailable",
        ) from exc
    return run_id


def _raise_visibility_decision_denied(
    decision: ActionDecision,
    action_decision_id: str,
) -> None:
    status_by_reason = {
        "missing_user": 401,
        "missing_scope": 403,
        "user_suspended": 403,
        "invalid_actor_type": 403,
        "invalid_source": 403,
        "invalid_request": 400,
        "insufficient_credits": 402,
    }
    raise HTTPException(
        status_code=status_by_reason.get(decision.reason, 403),
        detail={
            "reason": decision.reason,
            "action_decision_id": action_decision_id,
            "required_scope": decision.required_scope,
            "estimated_credits": str(decision.estimated_credits),
            "probe_count": decision.probe_count,
            "errors": list(decision.errors or ()),
        },
    )


def _create_visibility_run_for_user(
    supabase_client,
    user_info: Dict[str, Any],
    body: VisibilityRunCreateRequest,
    request: Optional[Request] = None,
    *,
    actor_source: str = "api",
) -> VisibilityRunCreateResponse:
    user_id = user_info.get("user_id") if user_info else None
    if not user_id:
        raise HTTPException(
            status_code=401,
            detail="Supabase user authentication required",
        )

    _enforce_profile_not_suspended(supabase_client, user_id, request)
    try:
        normalized_url = _normalize_url(body.url)
    except HTTPException as exc:
        _audit_security_event(
            supabase_client,
            "unsafe_url_rejected",
            severity="critical",
            user_id=user_id,
            email=user_info.get("email"),
            url=body.url,
            request=request,
            reason=str(exc.detail),
            metadata={"endpoint": "visibility_runs_create"},
        )
        raise

    run_request = _visibility_run_request_from_body(body, normalized_url)
    existing = _find_existing_visibility_run(
        supabase_client,
        user_id=user_id,
        source=actor_source,
        idempotency_key=run_request.idempotency_key,
    )
    if existing:
        return _existing_visibility_response(existing)

    _require_configured_visibility_platforms(
        [*(body.platforms or ()), *(probe.platform for probe in (body.probes or ()))]
    )

    actor_type = user_info.get("actor_type") or ("mcp_token" if actor_source == "mcp" else "dashboard_user")
    actor_id = user_info.get("api_key_id") or user_info.get("mcp_token_id") or user_id
    actor = ActionActor(
        actor_type=actor_type,
        actor_id=actor_id,
        user_id=user_id,
        scopes=(VISIBILITY_RUNS_CREATE_SCOPE,),
        source=actor_source,
    )
    try:
        available_credits = _get_available_credit_units(supabase_client, user_id)
    except Exception as exc:
        logger.exception(
            "Failed to read visibility credits for user %s: %s",
            user_id,
            exc,
        )
        raise HTTPException(
            status_code=503,
            detail="Credit ledger is unavailable",
        ) from exc

    decision = authorize_visibility_run(
        actor,
        run_request,
        available_credits=available_credits,
    )
    probes: tuple[VisibilityProbe, ...] = ()
    if decision.allowed:
        probes = expand_visibility_probes(run_request)
    requested_work = _visibility_requested_work_payload(run_request, probes)
    if not decision.allowed:
        action_decision_id = _insert_visibility_action_decision(
            supabase_client,
            actor,
            decision,
            requested_work,
            run_request.idempotency_key,
        )
        _raise_visibility_decision_denied(decision, action_decision_id)

    action_decision_id = str(uuid4())
    run_id = _insert_visibility_run_and_probes(
        supabase_client,
        actor,
        run_request,
        decision,
        action_decision_id,
        probes,
        requested_work,
    )
    return VisibilityRunCreateResponse(
        action_decision_id=action_decision_id,
        run_id=run_id,
        status="partially_queued" if decision.skipped_probe_count else "queued",
        estimated_credits=str(decision.estimated_credits),
        reserved_credits=str(decision.reserved_credits),
        probe_count=decision.probe_count,
        queued_probe_count=decision.queued_probe_count,
        skipped_probe_count=decision.skipped_probe_count,
        skipped_reason="insufficient_credits" if decision.skipped_probe_count else None,
        prompt_count=decision.prompt_count,
        platform_count=decision.platform_count,
    )


@app.post("/v1/visibility/runs", response_model=VisibilityRunCreateResponse)
def create_visibility_run(
    body: VisibilityRunCreateRequest,
    request: Request,
) -> VisibilityRunCreateResponse:
    """Create a queued AI Visibility run.

    The run is queued and the worker executes its probes in the background.
    Set ENABLE_VISIBILITY_ACTION_ENDPOINTS=false to turn this endpoint off.
    """

    _require_visibility_action_endpoints_enabled()
    user_info = _require_public_api_auth(
        request,
        required_scopes=(API_VISIBILITY_RUNS_CREATE_SCOPE,),
    )
    supabase_client = _get_supabase_client()
    return _create_visibility_run_for_user(
        supabase_client,
        user_info,
        body,
        request,
        actor_source="api",
    )


@app.get("/v1/visibility/models", response_model=VisibilityModelCatalogResponse)
def list_visibility_models(request: Request) -> VisibilityModelCatalogResponse:
    """List selectable AI models per platform for visibility runs.

    Clients (dashboard wizard, CLI, MCP) render pickers from this instead of
    hardcoding model ids. Entries with default=true are what runs use when no
    override is given. Only platforms with a configured provider API key are
    listed.
    """

    _require_visibility_action_endpoints_enabled()
    _require_public_api_auth(
        request,
        required_scopes=(API_RUNS_READ_SCOPE,),
    )
    return VisibilityModelCatalogResponse(**_filtered_visibility_model_catalog())


@app.get("/v1/visibility/runs", response_model=VisibilityRunListResponse)
def list_visibility_runs(
    request: Request,
    status: Optional[str] = None,
    limit: int = 20,
    starting_after: Optional[str] = None,
) -> VisibilityRunListResponse:
    """List governed AI Visibility runs for the authenticated user."""

    _require_visibility_action_endpoints_enabled()
    user_info = _require_public_api_auth(
        request,
        required_scopes=(API_RUNS_READ_SCOPE,),
    )
    supabase_client = _get_supabase_client()
    return _list_visibility_runs_for_user(
        supabase_client,
        user_id=str(user_info.get("user_id")),
        status=status,
        limit=limit,
        starting_after=starting_after,
    )


@app.get("/v1/visibility/runs/{run_id}", response_model=VisibilityRunStatusResponse)
def get_visibility_run_status(
    run_id: str,
    request: Request,
    include_probes: bool = False,
    include_results: bool = False,
    results_offset: int = 0,
    results_limit: Optional[int] = None,
) -> VisibilityRunStatusResponse:
    """Read a governed AI Visibility run status and optional compact results.

    results_offset/results_limit page ca_result.results for large runs;
    summary and totals always describe the full run, and results_total /
    results_returned report the paging state.
    """

    _require_visibility_action_endpoints_enabled()
    user_info = _require_public_api_auth(
        request,
        required_scopes=(API_RUNS_READ_SCOPE,),
    )
    run_id = _require_uuid(run_id, not_found="Visibility run not found")
    supabase_client = _get_supabase_client()
    return _get_visibility_run_status_for_user(
        supabase_client,
        user_id=str(user_info.get("user_id")),
        run_id=run_id,
        include_probes=include_probes,
        include_results=include_results,
        results_offset=max(0, int(results_offset or 0)),
        results_limit=(
            max(1, min(int(results_limit), 400)) if results_limit is not None else None
        ),
    )


def _cancel_visibility_run_for_user(
    supabase_client,
    *,
    user_id: str,
    run_id: str,
) -> VisibilityRunCancelResponse:
    """Cancel a governed AI Visibility run's queued remainder for its owner.

    Delegates to the cancel_visibility_run DB RPC: queued probes (plus running
    probes whose worker lease has expired) flip to cancelled in one
    transaction, run counters and status recompute, and when nothing is left
    in flight the run's credit reservation settles, releasing unspent credits
    back to the account. Probes a live worker is executing finish and settle
    normally; the last of them triggers the same run-level release, so
    cancelling is safe at any point and idempotent.
    """

    try:
        UUID(str(run_id))
    except (TypeError, ValueError):
        # A non-UUID run id can never exist; 404 like any other missing run
        # instead of letting the uuid cast surface as a storage 503.
        raise HTTPException(status_code=404, detail="Visibility run not found")
    try:
        resp = supabase_client.rpc(
            "cancel_visibility_run",
            {"p_run_id": run_id, "p_user_id": user_id},
        ).execute()
    except Exception as exc:
        logger.exception("Failed to cancel visibility run %s: %s", run_id, exc)
        raise HTTPException(
            status_code=503,
            detail="Visibility run storage is unavailable",
        ) from exc
    data = resp.data if isinstance(resp.data, dict) else None
    if not data or data.get("not_found"):
        raise HTTPException(status_code=404, detail="Visibility run not found")
    return VisibilityRunCancelResponse(
        run_id=str(data.get("run_id") or run_id),
        status=_mcp_text(data.get("run_status") or "unknown"),
        already_terminal=bool(data.get("already_terminal")),
        cancelled_now=_visibility_int(data.get("newly_cancelled_count")),
        queued_probe_count=_visibility_int(data.get("queued_probe_count")),
        running_probe_count=_visibility_int(data.get("running_probe_count")),
        succeeded_probe_count=_visibility_int(data.get("succeeded_probe_count")),
        errored_probe_count=_visibility_int(data.get("errored_probe_count")),
        cancelled_probe_count=_visibility_int(data.get("cancelled_probe_count")),
        settled_credits=_visibility_credit_text(data.get("run_settled_credits")),
        released_credits=_visibility_credit_text(data.get("released_credits")),
        billing_pending=bool(data.get("billing_pending")),
    )


@app.post("/v1/visibility/runs/{run_id}/cancel", response_model=VisibilityRunCancelResponse)
def cancel_visibility_run(run_id: str, request: Request) -> VisibilityRunCancelResponse:
    """Cancel the queued remainder of a governed AI Visibility run.

    Probes no worker has claimed never run and their reserved credits are
    released; claimed probes finish and settle normally (when any are in
    flight the response reports billing_pending and the release normally
    happens on the last completion; a repeat cancel forces out anything a
    crashed worker stranded). Direct-URL queue runs only. Idempotent:
    cancelling a finished run, or cancelling twice, changes nothing and
    reports the current state.
    """

    _require_visibility_action_endpoints_enabled()
    user_info = _require_public_api_auth(
        request,
        required_scopes=(API_VISIBILITY_RUNS_CREATE_SCOPE,),
    )
    run_id = _require_uuid(run_id, not_found="Visibility run not found")
    supabase_client = _get_supabase_client()
    user_id = str(user_info.get("user_id"))
    _enforce_profile_not_suspended(supabase_client, user_id, request)
    return _cancel_visibility_run_for_user(
        supabase_client,
        user_id=user_id,
        run_id=run_id,
    )


@app.post("/v1/content-intelligence/runs", response_model=ContentRunCreateResponse)
def create_content_intelligence_run(
    body: ContentRunCreateRequest,
    request: Request,
) -> ContentRunCreateResponse:
    """Create a queued direct-URL Content Intelligence infrastructure run."""

    _require_toolbox_action_endpoints_enabled()
    user_info = _require_public_api_auth(
        request,
        required_scopes=(API_CONTENT_RUNS_CREATE_SCOPE,),
    )
    supabase_client = _get_supabase_client()
    return _create_standalone_content_run_for_user(
        supabase_client,
        user_info,
        body,
        request,
        actor_source="api",
    )


@app.get("/v1/content-intelligence/runs", response_model=ContentRunListResponse)
def list_content_intelligence_runs(
    request: Request,
    status: Optional[str] = None,
    limit: int = 20,
    starting_after: Optional[str] = None,
) -> ContentRunListResponse:
    """List direct-URL Content Intelligence infrastructure runs for the user."""

    _require_toolbox_action_endpoints_enabled()
    user_info = _require_public_api_auth(
        request,
        required_scopes=(API_RUNS_READ_SCOPE,),
    )
    supabase_client = _get_supabase_client()
    return _list_content_runs_for_user(
        supabase_client,
        user_id=str(user_info.get("user_id")),
        status=status,
        limit=limit,
        starting_after=starting_after,
    )


@app.get("/v1/content-intelligence/runs/{run_id}", response_model=ContentRunStatusResponse)
def get_content_intelligence_run_status(
    run_id: str,
    request: Request,
    include_result: bool = False,
) -> ContentRunStatusResponse:
    """Read a direct-URL Content Intelligence run status and optional result."""

    _require_toolbox_action_endpoints_enabled()
    user_info = _require_public_api_auth(
        request,
        required_scopes=(API_RUNS_READ_SCOPE,),
    )
    run_id = _require_uuid(run_id, not_found="Content run not found")
    supabase_client = _get_supabase_client()
    return _get_content_run_status_for_user(
        supabase_client,
        user_id=str(user_info.get("user_id")),
        run_id=run_id,
        include_result=include_result,
    )


def _list_saved_tests_for_user(
    supabase_client,
    *,
    user_id: str,
    request: Request,
    limit: int = 50,
    test_type: Optional[str] = None,
    brand_name: Optional[str] = None,
) -> Dict[str, Any]:
    """List launch-surface saved tests for one user."""

    safe_limit = max(1, min(int(limit or 50), 50))
    safe_test_type = _mcp_text(test_type).strip() or None
    if safe_test_type and safe_test_type not in HOSTED_MCP_TEST_TYPES:
        raise HTTPException(status_code=400, detail="test_type must be content_intelligence or ai_citations")
    safe_brand_name = _mcp_text(brand_name).strip().lower() or None

    _enforce_profile_not_suspended(supabase_client, user_id, request)
    query = (
        supabase_client.table("tests")
        .select("id,name,url,test_type,status,last_run,brand_name,ai_platforms,competitors,language,country,created_at,updated_at")
        .eq("user_id", user_id)
        .in_("test_type", list(HOSTED_MCP_TEST_TYPES))
        .order("created_at", desc=True)
        .limit(1000 if safe_brand_name else safe_limit)
    )
    if safe_test_type:
        query = query.eq("test_type", safe_test_type)
    resp = query.execute()
    rows = resp.data or []
    if isinstance(rows, dict):
        rows = [rows]
    if safe_brand_name:
        rows = [
            row for row in rows
            if _mcp_text(row.get("brand_name")).strip().lower() == safe_brand_name
        ]
    return {"tests": rows[:safe_limit], "excluded_test_types": ["technical_monitoring"]}


def _get_saved_test_for_user(
    supabase_client,
    *,
    user_id: str,
    test_id: str,
    request: Request,
) -> Dict[str, Any]:
    """Return one owned launch-surface saved test."""

    safe_test_id = _mcp_text(test_id).strip()
    if not safe_test_id:
        raise HTTPException(status_code=400, detail="test_id is required")

    _enforce_profile_not_suspended(supabase_client, user_id, request)
    resp = (
        supabase_client.table("tests")
        .select("id,name,url,test_type,status,last_run,brand_name,ai_platforms,competitors,language,country,created_at,updated_at")
        .eq("id", safe_test_id)
        .eq("user_id", user_id)
        .single()
        .execute()
    )
    test = resp.data if isinstance(resp.data, dict) else None
    if not test:
        raise HTTPException(status_code=404, detail="Test not found")
    if test.get("test_type") not in HOSTED_MCP_TEST_TYPES:
        raise HTTPException(status_code=403, detail="This test type is not available over the public API")
    return {"test": test, "excluded_test_types": ["technical_monitoring"]}


def _get_reports_by_url_for_user(
    supabase_client,
    *,
    user_id: str,
    url: str,
    request: Request,
    test_type: Optional[str] = None,
    days: int = 90,
    limit: int = 5,
) -> Dict[str, Any]:
    """Find owned CI/AC tests by URL and return their latest UI-visible runs."""

    lookup_url = _mcp_text(url).strip()
    if not lookup_url:
        raise HTTPException(status_code=400, detail="url is required")
    lookup_keys = _mcp_url_lookup_keys(lookup_url)
    if not lookup_keys:
        raise HTTPException(status_code=400, detail="url is invalid")
    safe_days = max(1, min(int(days or 90), 365))
    safe_limit = max(1, min(int(limit or 5), 20))
    safe_test_type = _mcp_text(test_type).strip() or None
    if safe_test_type and safe_test_type not in HOSTED_MCP_TEST_TYPES:
        raise HTTPException(status_code=400, detail="test_type must be content_intelligence or ai_citations")

    _enforce_profile_not_suspended(supabase_client, user_id, request)
    tests_query = (
        supabase_client.table("tests")
        .select("id,name,url,test_type,status,last_run,brand_name,ai_platforms,competitors,language,country,created_at,updated_at")
        .eq("user_id", user_id)
        .in_("test_type", list(HOSTED_MCP_TEST_TYPES))
        .order("created_at", desc=True)
        .limit(1000)
    )
    if safe_test_type:
        tests_query = tests_query.eq("test_type", safe_test_type)
    tests_resp = tests_query.execute()
    tests = tests_resp.data or []
    if isinstance(tests, dict):
        tests = [tests]

    matches = []
    for test in tests:
        stored_keys = _mcp_url_lookup_keys(test.get("url"))
        if lookup_keys & stored_keys:
            copied = dict(test)
            copied["match_type"] = "normalized_url"
            matches.append(copied)

    if not matches:
        return {
            "url": lookup_url,
            "test_type": safe_test_type,
            "days": safe_days,
            "limit": safe_limit,
            "match_count": 0,
            "matches": [],
            "excluded_test_types": ["technical_monitoring"],
        }

    since = datetime.now(timezone.utc) - timedelta(days=safe_days)
    test_by_id = {test.get("id"): test for test in matches if test.get("id")}
    run_limit = min(max(len(test_by_id) * safe_limit, safe_limit), 200)
    runs_resp = (
        supabase_client.table("runs")
        .select("id,test_id,status,explanation,url,ca_result,overall_score,overall_band,created_at")
        .eq("user_id", user_id)
        .in_("test_id", list(test_by_id.keys()))
        .gte("created_at", since.isoformat())
        .order("created_at", desc=True)
        .limit(run_limit)
        .execute()
    )
    runs_by_test: Dict[str, List[Dict[str, Any]]] = {test_id: [] for test_id in test_by_id}
    raw_runs_by_test: Dict[str, List[Dict[str, Any]]] = {test_id: [] for test_id in test_by_id}
    for run in runs_resp.data or []:
        test_id = run.get("test_id")
        if test_id not in raw_runs_by_test:
            continue
        raw_runs_by_test[test_id].append(dict(run))

    for test_id, raw_runs in raw_runs_by_test.items():
        test = test_by_id.get(test_id) or {}
        for idx, run in enumerate(raw_runs[:safe_limit]):
            previous = raw_runs[idx + 1] if idx + 1 < len(raw_runs) else None
            runs_by_test[test_id].append(_build_mcp_run_summary(run, test, previous))

    return {
        "url": lookup_url,
        "test_type": safe_test_type,
        "days": safe_days,
        "limit": safe_limit,
        "match_count": len(matches),
        "matches": [{"test": test, "runs": runs_by_test.get(test.get("id"), [])} for test in matches],
        "excluded_test_types": ["technical_monitoring"],
    }


ACTIVITY_KINDS = {"all", "saved_test_run", "visibility_run", "content_run"}


def _activity_summary_for_saved_run(summary: Dict[str, Any]) -> Dict[str, Any]:
    test_type = _mcp_text(summary.get("test_type"))
    if test_type == "ai_citations":
        return {
            "mention_rate": summary.get("mention_rate"),
            "overall_score": summary.get("overall_score"),
            "overall_band": summary.get("overall_band"),
            "attempted_count": summary.get("attempted_count"),
            "mentioned_count": summary.get("mentioned_count"),
            "total_prompts": summary.get("total_prompts"),
            "errored_count": summary.get("errored_count"),
        }
    if test_type == "content_intelligence":
        return {
            "overall_score": summary.get("overall_score"),
            "overall_band": summary.get("overall_band"),
            "industry": summary.get("industry"),
            "content_depth_score": summary.get("content_depth_score"),
            "freshness_score": summary.get("freshness_score"),
        }
    return {}


def _activity_saved_run_item(run: Dict[str, Any], test: Dict[str, Any]) -> Dict[str, Any]:
    summary = _build_mcp_run_summary(run, test, None)
    test_id = _mcp_text(run.get("test_id") or test.get("id"))
    return {
        "activity_id": f"saved_test_run:{_mcp_text(run.get('id'))}",
        "kind": "saved_test_run",
        "run_id": run.get("id"),
        "status": run.get("status"),
        "source": run.get("source") or "saved_test",
        "created_at": run.get("created_at"),
        "started_at": None,
        "completed_at": None,
        "url": summary.get("url"),
        "test_id": test_id,
        "test_name": summary.get("test_name"),
        "test_type": summary.get("test_type"),
        "test_type_label": summary.get("test_type_label"),
        "brand_name": summary.get("brand_name"),
        "summary": _activity_summary_for_saved_run(summary),
        "detail_endpoint": f"/v1/tests/{test_id}" if test_id else None,
        "result_endpoint": None,
    }


def _activity_visibility_run_item(row: Dict[str, Any]) -> Dict[str, Any]:
    summary = _visibility_summary_with_rollup(row)
    run_id = _mcp_text(row.get("id"))
    return {
        "activity_id": f"visibility_run:{run_id}",
        "kind": "visibility_run",
        "run_id": run_id,
        "status": row.get("status") or "queued",
        "source": row.get("source"),
        "created_at": row.get("created_at"),
        "started_at": row.get("started_at"),
        "completed_at": row.get("completed_at"),
        "url": row.get("url"),
        "test_id": row.get("test_id"),
        "test_name": None,
        "test_type": "ai_citations",
        "test_type_label": "AI Visibility",
        "brand_name": row.get("target_entity"),
        "summary": {
            "target_entity": row.get("target_entity"),
            "requested_probe_count": _visibility_int(row.get("requested_probe_count")),
            "queued_probe_count": _visibility_int(row.get("queued_probe_count")),
            "running_probe_count": _visibility_int(row.get("running_probe_count")),
            "succeeded_probe_count": _visibility_int(row.get("succeeded_probe_count")),
            "errored_probe_count": _visibility_int(row.get("errored_probe_count")),
            "cancelled_probe_count": _visibility_int(row.get("cancelled_probe_count")),
            "mention_rate": summary.get("mention_rate"),
            "overall_score": summary.get("overall_score"),
            "overall_band": summary.get("overall_band"),
            "estimated_credits": _visibility_credit_text(row.get("estimated_credits")),
            "settled_credits": _visibility_credit_text(row.get("settled_credits")),
        },
        "detail_endpoint": f"/v1/visibility/runs/{run_id}" if run_id else None,
        "result_endpoint": f"/v1/visibility/runs/{run_id}?include_probes=true&include_results=true" if run_id else None,
    }


def _activity_content_run_item(row: Dict[str, Any]) -> Dict[str, Any]:
    run_id = _mcp_text(row.get("id"))
    return {
        "activity_id": f"content_run:{run_id}",
        "kind": "content_run",
        "run_id": run_id,
        "status": row.get("status") or "queued",
        "source": row.get("source"),
        "created_at": row.get("created_at"),
        "started_at": row.get("started_at"),
        "completed_at": row.get("completed_at"),
        "url": row.get("url"),
        "test_id": row.get("test_id"),
        "test_name": None,
        "test_type": "content_intelligence",
        "test_type_label": "Content Intelligence",
        "brand_name": None,
        "summary": {
            "analysis_depth": row.get("analysis_depth"),
            "overall_score": row.get("overall_score"),
            "overall_band": row.get("overall_band"),
            "estimated_credits": _content_run_credit_text(row.get("estimated_credits")),
            "settled_credits": _content_run_credit_text(row.get("settled_credits")),
        },
        "detail_endpoint": f"/v1/content-intelligence/runs/{run_id}" if run_id else None,
        "result_endpoint": f"/v1/content-intelligence/runs/{run_id}?include_result=true" if run_id else None,
    }


def _list_activity_for_user(
    supabase_client,
    *,
    user_id: str,
    request: Request,
    limit: int = 20,
    kind: str = "all",
) -> Dict[str, Any]:
    """Return a unified compact activity feed across saved and infrastructure runs."""

    safe_limit = max(1, min(int(limit or 20), 100))
    safe_kind = _mcp_text(kind or "all").strip() or "all"
    if safe_kind not in ACTIVITY_KINDS:
        raise HTTPException(status_code=400, detail="kind must be all, saved_test_run, visibility_run, or content_run")

    _enforce_profile_not_suspended(supabase_client, user_id, request)
    items: List[Dict[str, Any]] = []
    query_limit = min(max(safe_limit * 2, safe_limit), 200)

    try:
        if safe_kind in {"all", "saved_test_run"}:
            tests_resp = (
                supabase_client.table("tests")
                .select("id,name,url,test_type,status,last_run,brand_name,ai_platforms,competitors,language,country,created_at,updated_at")
                .eq("user_id", user_id)
                .in_("test_type", list(HOSTED_MCP_TEST_TYPES))
                .order("created_at", desc=True)
                .limit(1000)
                .execute()
            )
            tests = _as_rows(tests_resp.data)
            test_by_id = {test.get("id"): test for test in tests if test.get("id")}
            if test_by_id:
                runs_resp = (
                    supabase_client.table("runs")
                    .select("id,test_id,status,explanation,url,ca_result,overall_score,overall_band,created_at")
                    .eq("user_id", user_id)
                    .in_("test_id", list(test_by_id.keys()))
                    .order("created_at", desc=True)
                    .limit(query_limit)
                    .execute()
                )
                for run in _as_rows(runs_resp.data):
                    test = test_by_id.get(run.get("test_id"))
                    if test:
                        items.append(_activity_saved_run_item(run, test))

        if safe_kind in {"all", "visibility_run"}:
            visibility_resp = (
                supabase_client.table("visibility_runs")
                .select(
                    "id,test_id,status,source,created_at,started_at,completed_at,url,"
                    "target_entity,requested_probe_count,queued_probe_count,"
                    "running_probe_count,succeeded_probe_count,errored_probe_count,"
                    "cancelled_probe_count,estimated_credits,settled_credits,summary"
                )
                .eq("user_id", user_id)
                .order("created_at", desc=True)
                .limit(query_limit)
                .execute()
            )
            items.extend(_activity_visibility_run_item(row) for row in _as_rows(visibility_resp.data))

        if safe_kind in {"all", "content_run"}:
            content_resp = (
                supabase_client.table("content_runs")
                .select(
                    "id,test_id,status,source,created_at,started_at,completed_at,url,"
                    "analysis_depth,overall_score,overall_band,estimated_credits,settled_credits"
                )
                .eq("user_id", user_id)
                .order("created_at", desc=True)
                .limit(query_limit)
                .execute()
            )
            items.extend(_activity_content_run_item(row) for row in _as_rows(content_resp.data))
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to list activity for user %s: %s", user_id, exc)
        raise HTTPException(status_code=503, detail="Activity storage is unavailable") from exc

    items.sort(key=lambda item: _mcp_text(item.get("created_at")), reverse=True)
    return {
        "items": items[:safe_limit],
        "limit": safe_limit,
        "kind": safe_kind,
        "available_kinds": sorted(ACTIVITY_KINDS),
    }


@app.get("/v1/tests")
def list_saved_tests(
    request: Request,
    limit: int = 50,
    test_type: Optional[str] = None,
    brand_name: Optional[str] = None,
) -> Dict[str, Any]:
    """List launch-surface saved CI/AI Visibility tests for the user."""

    user_info = _require_public_api_auth(
        request,
        required_scopes=(API_TESTS_READ_SCOPE,),
    )
    supabase_client = _get_supabase_client()
    return _list_saved_tests_for_user(
        supabase_client,
        user_id=str(user_info.get("user_id")),
        request=request,
        limit=limit,
        test_type=test_type,
        brand_name=brand_name,
    )


@app.get("/v1/tests/{test_id}")
def get_saved_test(test_id: str, request: Request) -> Dict[str, Any]:
    """Read one launch-surface saved CI/AI Visibility test."""

    user_info = _require_public_api_auth(
        request,
        required_scopes=(API_TESTS_READ_SCOPE,),
    )
    test_id = _require_uuid(test_id, not_found="Test not found")
    supabase_client = _get_supabase_client()
    return _get_saved_test_for_user(
        supabase_client,
        user_id=str(user_info.get("user_id")),
        test_id=test_id,
        request=request,
    )


@app.get("/v1/reports/by-url")
def get_reports_by_url(
    request: Request,
    url: str,
    test_type: Optional[str] = None,
    days: int = 90,
    limit: int = 5,
) -> Dict[str, Any]:
    """Find owned saved tests by URL and return compact recent run summaries."""

    user_info = _require_public_api_auth(
        request,
        required_scopes=(API_RUNS_READ_SCOPE,),
    )
    supabase_client = _get_supabase_client()
    return _get_reports_by_url_for_user(
        supabase_client,
        user_id=str(user_info.get("user_id")),
        url=url,
        request=request,
        test_type=test_type,
        days=days,
        limit=limit,
    )


@app.get("/v1/usage")
def get_public_usage(
    request: Request,
    recent_limit: int = 20,
) -> Dict[str, Any]:
    """Read legacy usage, credit balance, and recent usage telemetry."""

    user_info = _require_public_api_auth(
        request,
        required_scopes=(API_RUNS_READ_SCOPE,),
    )
    supabase_client = _get_supabase_client()
    return _get_usage_summary_for_user(
        supabase_client,
        user_id=str(user_info.get("user_id")),
        request=request,
        recent_limit=recent_limit,
    )


@app.get("/v1/activity")
def list_public_activity(
    request: Request,
    limit: int = 20,
    kind: str = "all",
) -> Dict[str, Any]:
    """List recent compact activity across saved and infrastructure runs."""

    user_info = _require_public_api_auth(
        request,
        required_scopes=(API_RUNS_READ_SCOPE,),
    )
    supabase_client = _get_supabase_client()
    return _list_activity_for_user(
        supabase_client,
        user_id=str(user_info.get("user_id")),
        request=request,
        limit=limit,
        kind=kind,
    )


@app.post("/v1/internal/visibility/probes/process", response_model=VisibilityProbeWorkerResponse)
def process_visibility_probe_batch(
    body: VisibilityProbeWorkerRequest,
    request: Request,
) -> VisibilityProbeWorkerResponse:
    """Internal worker endpoint for bounded AI Visibility probe execution."""

    _require_visibility_probe_worker_enabled()
    _require_visibility_worker_auth(request)
    platform = _mcp_text(body.platform).strip() or None
    supabase_client = _get_supabase_client()
    summary = _process_visibility_probe_batch(
        supabase_client,
        worker_id=body.worker_id,
        platform=platform,
        limit=body.limit,
        lease_seconds=body.lease_seconds,
        max_attempts=body.max_attempts,
    )
    return VisibilityProbeWorkerResponse(**summary)


@app.post("/v1/internal/content-intelligence/runs/process", response_model=ContentRunWorkerResponse)
def process_content_run_worker_batch(
    body: ContentRunWorkerRequest,
    request: Request,
) -> ContentRunWorkerResponse:
    """Internal worker endpoint for bounded queued CI saved-run execution."""

    _require_content_run_worker_enabled()
    _require_visibility_worker_auth(request)
    supabase_client = _get_supabase_client()
    summary = _process_content_run_batch(
        supabase_client,
        worker_id=body.worker_id,
        limit=body.limit,
        lease_seconds=body.lease_seconds,
    )
    return ContentRunWorkerResponse(**summary)


def _require_internal_mcp_auth(request: Request) -> None:
    """Require the private MCP-to-engine shared secret."""

    if not ENGINE_INTERNAL_MCP_SECRET:
        raise HTTPException(status_code=500, detail="Internal MCP delegation is not configured")
    supplied_secret = request.headers.get("x-internal-mcp-secret", "")
    if not _secret_matches(supplied_secret, ENGINE_INTERNAL_MCP_SECRET):
        raise HTTPException(status_code=401, detail="Invalid internal MCP secret")


@app.middleware("http")
async def internal_mcp_auth_middleware(request: Request, call_next):
    """Authenticate internal MCP delegation and prevent caching of private API data."""

    if request.url.path.startswith("/v1/internal/mcp/"):
        try:
            _require_internal_mcp_auth(request)
        except HTTPException as exc:
            response = JSONResponse(
                status_code=exc.status_code,
                content={"detail": exc.detail},
                headers=exc.headers,
            )
        else:
            response = await call_next(request)
    else:
        response = await call_next(request)

    if request.url.path.startswith("/v1/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    return response


def _internal_mcp_user_info(payload: InternalMCPRequest) -> Dict[str, Any]:
    return {"user_id": payload.user_id, "email": None, "role": "mcp", "mcp_token_id": payload.token_id}


def _response_model_dict(value: Any) -> Dict[str, Any]:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if hasattr(value, "dict"):
        return value.dict()
    return dict(value)


def _mcp_action_billing_metadata(
    *,
    action: str,
    billable: bool,
    reason: str,
    estimated_credits: Optional[str],
    credits_enforced: bool = False,
    status: Optional[str] = None,
    action_decision_id: Optional[str] = None,
    reserved_credits: Optional[str] = None,
    settled_credits: Optional[str] = None,
    released_credits: Optional[str] = None,
) -> Dict[str, Any]:
    payload = {
        "billable": billable,
        "credit_action": action,
        "estimated_credits": estimated_credits,
        "credits_enforced": credits_enforced,
        "reason": reason,
    }
    if status:
        payload["status"] = status
    if action_decision_id:
        payload["action_decision_id"] = action_decision_id
    if reserved_credits is not None:
        payload["reserved_credits"] = reserved_credits
    if settled_credits is not None:
        payload["settled_credits"] = settled_credits
    if released_credits is not None:
        payload["released_credits"] = released_credits
    return payload


def _one_off_action_actor(
    user_info: Dict[str, Any],
    *,
    actor_source: str,
    required_scope: str,
) -> ActionActor:
    user_id = str(user_info.get("user_id") or "")
    default_actor_type = {
        "api": "api_key",
        "cli": "cli_key",
        "mcp": "mcp_token",
        "scheduler": "scheduler",
        "dashboard": "dashboard_user",
    }.get(actor_source, "dashboard_user")
    actor_type = user_info.get("actor_type") or default_actor_type
    actor_id = (
        user_info.get("api_key_id")
        or user_info.get("mcp_token_id")
        or user_info.get("actor_id")
        or user_id
    )
    return ActionActor(
        actor_type=actor_type,
        actor_id=actor_id,
        user_id=user_id,
        scopes=(required_scope,),
        source=actor_source,
    )


def _one_off_credit_text(value: Any) -> str:
    try:
        return str(Decimal(str(value or "0")).quantize(Decimal("0.01")))
    except Exception:
        return "0.00"


def _reserve_one_off_action_credits(
    supabase_client,
    user_info: Dict[str, Any],
    *,
    action_name: str,
    required_scope: str,
    estimated_credits: Decimal,
    requested_work: Dict[str, Any],
    actor_source: str,
) -> Optional[Dict[str, Any]]:
    """Reserve credits for a synchronous one-off action when enforcement is enabled."""

    if not ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT:
        return None

    user_id = str(user_info.get("user_id") or "")
    if not user_id:
        raise HTTPException(status_code=401, detail="Supabase user authentication required")

    try:
        available_credits = _get_available_credit_units(supabase_client, user_id)
    except Exception as exc:
        logger.exception("Failed to read available credits for one-off action: %s", exc)
        raise HTTPException(status_code=503, detail="Credit storage is unavailable") from exc

    if available_credits < estimated_credits:
        raise HTTPException(
            status_code=402,
            detail={
                "error": "insufficient_credits",
                "required_credits": _credit_number(estimated_credits),
                "available_credits": _credit_number(available_credits),
            },
        )

    actor = _one_off_action_actor(
        user_info,
        actor_source=actor_source,
        required_scope=required_scope,
    )
    action_decision_id = str(uuid4())
    usage_event_id = str(uuid4())
    action_payload = {
        "id": action_decision_id,
        "action_name": action_name,
        "actor_type": actor.actor_type,
        "actor_id": actor.actor_id,
        "source": actor.source,
        "user_id": actor.user_id,
        "allowed": True,
        "reason": "allowed",
        "required_scope": required_scope,
        "estimated_credits": _credit_number(estimated_credits),
        "limits_applied": {},
        "requested_work": requested_work,
        "resource_type": "one_off_action",
        "resource_id": action_decision_id,
        "idempotency_key": None,
        "metadata": {
            "credits_enforced": True,
            "reserved_credits": _credit_number(estimated_credits),
        },
    }
    usage_payload = {
        "id": usage_event_id,
        "user_id": actor.user_id,
        "source": actor.source,
        "actor_type": actor.actor_type,
        "actor_token_id": actor.actor_id,
        "action_name": action_name,
        "resource_type": "one_off_action",
        "resource_id": action_decision_id,
        "action_decision_id": action_decision_id,
        "event_type": "reservation",
        "raw_units": 1,
        "credit_units": _credit_number(estimated_credits),
        "prompt_count": 0,
        "probe_count": 0,
        "status": "reserved",
        "idempotency_key": None,
        "metadata": {
            "credits_enforced": True,
            "reserved_credits": _credit_number(estimated_credits),
            "requested_work": requested_work,
        },
    }
    try:
        rpc_name = "reserve_one_off_action_credits"
        rpc_args = {"p_action_decision": action_payload, "p_usage_event": usage_payload}
        if actor_source == "scheduler":
            rpc_name = "start_scheduled_test_claim"
            rpc_args.update({"p_test_id": requested_work.get("test_id"),
                             "p_claim_token": user_info.get("schedule_claim")})
        resp = supabase_client.rpc(rpc_name, rpc_args).execute()
        if actor_source == "scheduler" and (resp.data or {}).get("started") is not True:
            raise ValueError("Scheduled reservation did not confirm claim ownership")
    except Exception as exc:
        message = str(exc)
        logger.exception("Failed to reserve one-off action credits: %s", exc)
        if "insufficient credit" in message.lower():
            raise HTTPException(
                status_code=402,
                detail={
                    "error": "insufficient_credits",
                    "required_credits": _credit_number(estimated_credits),
                    "available_credits": _credit_number(available_credits),
                },
            ) from exc
        raise HTTPException(status_code=503, detail="Credit storage is unavailable") from exc

    rpc_payload = resp.data if isinstance(resp.data, dict) else {}
    return {
        "action_name": action_name,
        "action_decision_id": action_decision_id,
        "usage_event_id": usage_event_id,
        "estimated_credits": estimated_credits,
        "reserved_credits": estimated_credits,
        "reserved_credit_ledger_id": rpc_payload.get("reserved_credit_ledger_id"),
    }


def _settle_one_off_action_credits(
    supabase_client,
    billing_context: Optional[Dict[str, Any]],
    *,
    terminal_status: str,
    settled_credits: Decimal,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if not billing_context:
        return {}

    action_decision_id = billing_context.get("action_decision_id")
    try:
        return _record_and_apply_credit_settlement(
            supabase_client, resource_type="one_off_action", resource_id=action_decision_id,
            terminal_status=terminal_status, settled_credits=settled_credits, metadata=metadata,
        )
    except Exception as exc:
        logger.exception("Failed to settle one-off action credits %s: %s", action_decision_id, exc)
        raise HTTPException(status_code=503, detail="Credit settlement is unavailable") from exc


def _record_and_apply_credit_settlement(
    supabase_client, *, resource_type: str, resource_id: str,
    terminal_status: str, settled_credits: Decimal,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    supabase_client.rpc("record_credit_settlement", {
        "p_resource_type": resource_type, "p_resource_id": resource_id,
        "p_terminal_status": "completed" if settled_credits > 0 else "released",
        "p_settled_credits": _credit_number(settled_credits),
        "p_metadata": metadata or {},
    }).execute()
    try:
        response = supabase_client.rpc("apply_credit_settlement", {
            "p_resource_type": resource_type, "p_resource_id": resource_id,
        }).execute()
        result = response.data if isinstance(response.data, dict) else {}
        if result.get("status") not in {"settled", "released"}:
            raise ValueError("credit settlement did not return a confirmed outcome")
        return result
    except Exception:
        logger.exception("Credit settlement queued for retry: %s %s", resource_type, resource_id)
        return {"status": "pending", "settled_credits": 0, "released_credits": 0}


def _reconcile_credit_settlements(supabase_client) -> None:
    try:
        response = supabase_client.rpc("reconcile_credit_settlements", {"p_limit": 20}).execute()
        if (response.data or {}).get("pending_count"):
            logger.warning("Credit settlements still pending: %s", response.data)
    except Exception:
        logger.exception("Credit settlement recovery is unavailable")


def _release_one_off_action_credits(
    supabase_client,
    billing_context: Optional[Dict[str, Any]],
    *,
    reason: str,
    error: Optional[str] = None,
) -> Dict[str, Any]:
    if not billing_context:
        return {}
    metadata = {"release_reason": reason}
    if error:
        metadata["error"] = error[:500]
    return _settle_one_off_action_credits(
        supabase_client,
        billing_context,
        terminal_status="released",
        settled_credits=Decimal("0.00"),
        metadata=metadata,
    )


def _release_one_off_action_credits_safely(
    supabase_client,
    billing_context: Optional[Dict[str, Any]],
    *,
    reason: str,
    error: Optional[str] = None,
) -> None:
    try:
        _release_one_off_action_credits(
            supabase_client,
            billing_context,
            reason=reason,
            error=error,
        )
    except Exception:
        logger.exception(
            "Failed to release one-off credit reservation after %s: %s",
            reason,
            billing_context.get("action_decision_id") if billing_context else None,
        )


def _one_off_billing_context_from_metadata(metadata: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    billing = metadata.get("billing") if isinstance(metadata, dict) else None
    if not isinstance(billing, dict):
        return None
    if not billing.get("credits_enforced"):
        return None
    action_decision_id = _mcp_text(billing.get("action_decision_id")).strip()
    if not action_decision_id:
        return None
    try:
        estimated_credits = Decimal(str(billing.get("estimated_credits") or "0"))
    except Exception:
        estimated_credits = Decimal("0.00")
    if estimated_credits <= 0:
        return None
    return {
        "action_decision_id": action_decision_id,
        "estimated_credits": estimated_credits,
        "reserved_credits": estimated_credits,
    }


def _one_off_billing_metadata_from_context(
    billing_context: Optional[Dict[str, Any]],
    *,
    estimated_credits: Decimal,
    status: str = "reserved",
) -> Dict[str, Any]:
    return {
        "credits_enforced": bool(billing_context),
        "status": status if billing_context else "estimated",
        "action_decision_id": billing_context.get("action_decision_id") if billing_context else None,
        "estimated_credits": _one_off_credit_text(estimated_credits),
        "reserved_credits": _one_off_credit_text(
            billing_context.get("reserved_credits") if billing_context else "0.00"
        ),
    }


def _finalize_one_off_action_billing(
    supabase_client,
    response: Dict[str, Any],
    billing_context: Optional[Dict[str, Any]],
    *,
    billable: bool,
    reason: str,
) -> Dict[str, Any]:
    if not billing_context:
        return response

    estimated_credits = billing_context["estimated_credits"]
    if billable:
        result = _settle_one_off_action_credits(
            supabase_client,
            billing_context,
            terminal_status="completed",
            settled_credits=estimated_credits,
            metadata={"settlement_reason": reason},
        )
    else:
        result = _release_one_off_action_credits(
            supabase_client,
            billing_context,
            reason=reason,
        )

    billing = dict(response.get("billing") or {})
    billing.update({
        "credits_enforced": True,
        "status": result["status"],
        "action_decision_id": billing_context.get("action_decision_id"),
        "reserved_credits": _one_off_credit_text(result.get("reserved_credits") or estimated_credits),
        "settled_credits": _one_off_credit_text(result.get("settled_credits")),
        "released_credits": _one_off_credit_text(result.get("released_credits")),
    })
    response["billing"] = billing
    return response


class _OneOffBillingGuard:
    """Release a one-off credit reservation if the synchronous action raises."""

    def __init__(self, supabase_client, billing_context: Optional[Dict[str, Any]]):
        self.supabase_client = supabase_client
        self.billing_context = billing_context
        self.finalized = False

    def __enter__(self) -> "_OneOffBillingGuard":
        return self

    def __exit__(self, exc_type, exc, _traceback) -> bool:
        if exc_type is not None and self.billing_context and not self.finalized:
            _release_one_off_action_credits_safely(
                self.supabase_client,
                self.billing_context,
                reason="action_failed",
                error=str(exc),
            )
        return False

    def finalize(
        self,
        response: Dict[str, Any],
        *,
        billable: bool,
        reason: str,
    ) -> Dict[str, Any]:
        # Analysis has an outcome. A storage failure must not turn it into a refund.
        self.finalized = True
        response = _finalize_one_off_action_billing(
            self.supabase_client,
            response,
            self.billing_context,
            billable=billable,
            reason=reason,
        )
        return response


def _visibility_prompt_suggestion_billing_metadata(*, billable: bool, reason: str) -> Dict[str, Any]:
    return _mcp_action_billing_metadata(
        action="visibility.prompts.suggest",
        billable=billable,
        estimated_credits=str(CREDIT_ESTIMATE_VISIBILITY_PROMPTS_SUGGEST) if billable else "0.00",
        credits_enforced=False,
        reason=reason,
    )


def _content_serialization_billing_metadata(*, billable: bool, reason: str) -> Dict[str, Any]:
    return _mcp_action_billing_metadata(
        action="pages.content.serialize",
        billable=billable,
        estimated_credits=str(CREDIT_ESTIMATE_PAGE_CONTENT_SERIALIZE) if billable else "0.00",
        credits_enforced=False,
        reason=reason,
    )


def _content_trend_discovery_billing_metadata(*, billable: bool, reason: str) -> Dict[str, Any]:
    return _mcp_action_billing_metadata(
        action="content_intelligence.trends.discover",
        billable=billable,
        estimated_credits=str(CREDIT_ESTIMATE_CONTENT_TRENDS_DISCOVER) if billable else "0.00",
        credits_enforced=False,
        reason=reason,
    )


def _content_scoring_billing_metadata(
    *,
    billable: bool,
    reason: str,
    included_trend_discovery: bool,
) -> Dict[str, Any]:
    return _mcp_action_billing_metadata(
        action="content_intelligence.content.score",
        billable=billable,
        estimated_credits=str(
            CREDIT_ESTIMATE_CONTENT_SCORE_WITH_DISCOVERY
            if included_trend_discovery
            else CREDIT_ESTIMATE_CONTENT_SCORE_WITH_TRENDS
        ) if billable else "0.00",
        credits_enforced=False,
        reason=reason,
    )


def _content_run_create_billing_metadata(
    *,
    analysis_depth: str,
    billable: bool,
    reason: str,
    credits_enforced: bool = False,
) -> Dict[str, Any]:
    estimated = CREDIT_ESTIMATE_CONTENT_RUN_FULL if analysis_depth == CI_ANALYSIS_DEPTH_FULL else CREDIT_ESTIMATE_CONTENT_RUN_SCORE
    return _mcp_action_billing_metadata(
        action="content_intelligence.runs.create",
        billable=billable,
        estimated_credits=str(estimated) if billable else "0.00",
        credits_enforced=credits_enforced,
        reason=reason,
    )


def _slice_content_view(content_view: str, *, offset: int, max_chars: int) -> Dict[str, Any]:
    safe_offset = max(0, min(offset, len(content_view)))
    safe_max = max(1, min(max_chars, 25000))
    end = min(len(content_view), safe_offset + safe_max)
    return {
        "content_view": content_view[safe_offset:end],
        "content_view_offset": safe_offset,
        "content_view_chars": len(content_view),
        "content_view_truncated": end < len(content_view),
        "next_offset": end if end < len(content_view) else None,
    }


@_limit_active_page_actions
def _serialize_page_content_for_user(
    supabase_client,
    user_info: Dict[str, Any],
    *,
    url: str,
    extraction_mode: Optional[str],
    max_chars: Optional[int],
    offset: Optional[int],
    request: Request,
    audit_endpoint: str,
    actor_source: str = "api",
) -> Dict[str, Any]:
    """Return a bounded content-view serialization for a known user."""

    user_id = user_info.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Supabase user authentication required")
    _enforce_profile_not_suspended(supabase_client, str(user_id), request)

    try:
        normalized_url = _normalize_url(url)
    except HTTPException as exc:
        _audit_security_event(
            supabase_client,
            "unsafe_url_rejected",
            severity="critical",
            user_id=str(user_id),
            email=user_info.get("email"),
            url=url,
            request=request,
            reason=str(exc.detail),
            metadata={"endpoint": audit_endpoint},
        )
        raise

    mode_ui = (extraction_mode or "ssr").strip().lower() or "ssr"
    mode_map = {"ssr": "ssr_only", "csr": "csr_only", "full": "full"}
    if mode_ui not in mode_map:
        raise HTTPException(status_code=400, detail="extraction_mode must be ssr, csr, or full")
    # Content serialization is static-only (no browser). Accept csr/full for
    # back-compat, but always extract via the static SSR path.
    engine_mode = "ssr_only"
    safe_max_chars = max(1, min(int(max_chars or 12000), 25000))
    safe_offset = max(0, int(offset or 0))

    billing_context = _reserve_one_off_action_credits(
        supabase_client,
        user_info,
        action_name="pages.content.serialize",
        required_scope=API_PAGES_CONTENT_SERIALIZE_SCOPE,
        estimated_credits=CREDIT_ESTIMATE_PAGE_CONTENT_SERIALIZE,
        requested_work={
            "url": normalized_url,
            "extraction_mode": mode_ui,
            "max_chars": safe_max_chars,
            "offset": safe_offset,
        },
        actor_source=actor_source,
    )
    billing_guard = _OneOffBillingGuard(supabase_client, billing_context)

    try:
        envelope = process_url(
            normalized_url,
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
            referer=_get_referer_header(),
        )
    except Exception as exc:
        _release_one_off_action_credits_safely(
            supabase_client,
            billing_context,
            reason="page_extraction_failed",
            error=str(exc),
        )
        billing_guard.finalized = True
        logger.exception("MCP content serialization extraction failed for %s: %s", normalized_url, exc)
        raise HTTPException(status_code=500, detail=f"Page extraction failed: {exc}")

    extraction = envelope.get("ssr") or envelope.get("csr")
    extraction = extraction or {}
    if not extraction:
        return billing_guard.finalize({
            "url": normalized_url,
            "extraction_mode": mode_ui,
            "engine_mode": engine_mode,
            "serialization_issue": True,
            "issue_kind": "empty_extraction",
            "issue_message": "Sleepwalker could not extract content for this page.",
            "billing": _content_serialization_billing_metadata(
                billable=False,
                reason="empty_extraction",
            ),
            "payload_limits": {
                "raw_extraction_returned": False,
                "max_chars": safe_max_chars,
            },
        }, billable=False, reason="empty_extraction")
    http_status = extraction.get("http_status")
    challenge_detected = bool(extraction.get("challenge_detected")) and not bool(
        extraction.get("challenge_resolved")
    )
    if challenge_detected or (http_status and http_status in (401, 403, 429)):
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
        return billing_guard.finalize({
            "url": normalized_url,
            "extraction_mode": mode_ui,
            "engine_mode": engine_mode,
            "http_status": http_status,
            "blocked": True,
            "blocked_reason": blocked_reason,
            "blocked_message": blocked_message,
            "challenge_vendor": extraction.get("challenge_vendor") if challenge_detected else None,
            "billing": _content_serialization_billing_metadata(
                billable=False,
                reason=blocked_reason,
            ),
            "payload_limits": {
                "raw_extraction_returned": False,
                "max_chars": safe_max_chars,
            },
        }, billable=False, reason=blocked_reason)

    try:
        content_view = serialize_for_content_analysis(extraction, url=normalized_url)
    except Exception as exc:
        _release_one_off_action_credits_safely(
            supabase_client,
            billing_context,
            reason="content_serialization_error",
            error=str(exc),
        )
        billing_guard.finalized = True
        raise
    if not content_view_has_substance(content_view):
        return billing_guard.finalize({
            "url": normalized_url,
            "extraction_mode": mode_ui,
            "engine_mode": engine_mode,
            "serialization_issue": True,
            "issue_kind": "empty_content_view",
            "issue_message": "Sleepwalker could not serialize meaningful content for this page.",
            "billing": _content_serialization_billing_metadata(
                billable=False,
                reason="empty_content_view",
            ),
            "payload_limits": {
                "raw_extraction_returned": False,
                "max_chars": safe_max_chars,
            },
        }, billable=False, reason="empty_content_view")

    sliced = _slice_content_view(content_view, offset=safe_offset, max_chars=safe_max_chars)
    return billing_guard.finalize({
        "url": normalized_url,
        "extraction_mode": mode_ui,
        "engine_mode": engine_mode,
        "http_status": http_status,
        **sliced,
        "billing": _content_serialization_billing_metadata(
            billable=True,
            reason="content_serialization_completed",
        ),
        "payload_limits": {
            "raw_extraction_returned": False,
            "max_chars": safe_max_chars,
        },
    }, billable=True, reason="content_serialization_completed")


@_limit_active_page_actions
def _suggest_visibility_prompts_for_user(
    supabase_client,
    user_info: Dict[str, Any],
    body: ACGeneratePromptsRequest,
    request: Request,
    *,
    audit_endpoint: str,
    actor_source: str = "api",
) -> Dict[str, Any]:
    """Generate compact AI Visibility prompt suggestions for a known user.

    The return shape intentionally excludes serialized page content and raw LLM
    responses so MCP/API callers cannot accidentally exceed protocol payload
    limits or receive internal prompt-generation artifacts.
    """

    user_id = user_info.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Supabase user authentication required")
    _enforce_profile_not_suspended(supabase_client, str(user_id), request)
    logger.info("AI Visibility prompt suggestion requested by user %s", user_id)

    try:
        url = _normalize_url(body.url)
    except HTTPException as exc:
        _audit_security_event(
            supabase_client,
            "unsafe_url_rejected",
            severity="critical",
            user_id=str(user_id),
            email=user_info.get("email"),
            url=body.url,
            request=request,
            reason=str(exc.detail),
            metadata={"endpoint": audit_endpoint},
        )
        raise

    brand_name = body.brand_name.strip()
    if not brand_name:
        raise HTTPException(status_code=400, detail="brand_name is required")

    billing_context = _reserve_one_off_action_credits(
        supabase_client,
        user_info,
        action_name="visibility.prompts.suggest",
        required_scope=API_VISIBILITY_PROMPTS_SUGGEST_SCOPE,
        estimated_credits=CREDIT_ESTIMATE_VISIBILITY_PROMPTS_SUGGEST,
        requested_work={
            "url": url,
            "brand_name": brand_name,
            "language": body.language,
            "country": body.country,
        },
        actor_source=actor_source,
    )
    billing_guard = _OneOffBillingGuard(supabase_client, billing_context)

    try:
        envelope = process_url(url, rules={}, extraction_mode="ssr_only", allow_browser=False)
    except Exception as e:
        _release_one_off_action_credits_safely(
            supabase_client,
            billing_context,
            reason="page_extraction_failed",
            error=str(e),
        )
        billing_guard.finalized = True
        logger.exception("AI Visibility prompt suggestion extraction failed for %s: %s", url, e)
        raise HTTPException(status_code=500, detail=f"Page extraction failed: {e}")

    extraction = envelope.get("ssr") or envelope.get("csr") or {}
    http_status = extraction.get("http_status")
    challenge_detected = bool(extraction.get("challenge_detected")) and not bool(
        extraction.get("challenge_resolved")
    )
    if challenge_detected or (http_status and http_status in (401, 403, 429)):
        if challenge_detected:
            vendor = extraction.get("challenge_vendor")
            blocked_message = (
                "The page served a bot challenge"
                + (f" ({vendor})" if vendor else "")
                + " instead of content. AI crawlers see the same wall. You can add prompts manually, or whitelist our crawler."
            )
        else:
            blocked_message = f"The page returned HTTP {http_status}. Your website may be blocking Sleepwalker. You can add prompts manually, or whitelist our crawler."
        logger.warning(
            "AI Visibility prompt suggestion blocked for %s (status=%s, challenge=%s)",
            url,
            http_status,
            challenge_detected,
        )
        return billing_guard.finalize({
            "url": url,
            "brand_name": brand_name,
            "prompts": [],
            "prompt_count": 0,
            "blocked": True,
            "blocked_status": http_status,
            "blocked_reason": "bot_challenge" if challenge_detected else "blocked_http_status",
            "blocked_message": blocked_message,
            "challenge_vendor": extraction.get("challenge_vendor") if challenge_detected else None,
            "billing": _visibility_prompt_suggestion_billing_metadata(
                billable=False,
                reason="blocked_before_prompt_generation",
            ),
            "payload_limits": {
                "content_view_returned": False,
                "raw_llm_response_returned": False,
                "max_prompt_count": 5,
            },
        }, billable=False, reason="blocked_before_prompt_generation")

    try:
        content_view = serialize_for_content_analysis(extraction, url=url)
    except Exception as exc:
        _release_one_off_action_credits_safely(
            supabase_client,
            billing_context,
            reason="content_serialization_error",
            error=str(exc),
        )
        billing_guard.finalized = True
        raise
    if not content_view_has_substance(content_view, min_chars=50):
        logger.warning("AI Visibility prompt suggestion had insufficient extracted content for %s", url)
        return billing_guard.finalize({
            "url": url,
            "brand_name": brand_name,
            "prompts": [],
            "prompt_count": 0,
            "prompt_generation_issue": True,
            "issue_kind": "insufficient_content",
            "issue_title": "Prompts couldn’t be generated automatically",
            "issue_message": "Sleepwalker couldn’t extract enough content to generate prompts automatically. You can still add your own prompts below and continue.",
            "billing": _visibility_prompt_suggestion_billing_metadata(
                billable=False,
                reason="insufficient_content_before_prompt_generation",
            ),
            "payload_limits": {
                "content_view_returned": False,
                "raw_llm_response_returned": False,
                "max_prompt_count": 5,
            },
        }, billable=False, reason="insufficient_content_before_prompt_generation")

    try:
        result = generate_ac_prompts(
            content_view=content_view,
            brand_name=brand_name,
            url=url,
            language=body.language,
        )
    except Exception as exc:
        _release_one_off_action_credits_safely(
            supabase_client,
            billing_context,
            reason="prompt_generation_error",
            error=str(exc),
        )
        billing_guard.finalized = True
        raise
    if result.get("error"):
        _release_one_off_action_credits_safely(
            supabase_client,
            billing_context,
            reason="prompt_generation_error",
            error=str(result["error"]),
        )
        billing_guard.finalized = True
        raise HTTPException(status_code=500, detail=f"Prompt generation failed: {result['error']}")

    prompts = [
        str(prompt).strip()
        for prompt in (result.get("prompts") or [])
        if isinstance(prompt, str) and str(prompt).strip()
    ][:5]
    return billing_guard.finalize({
        "url": url,
        "brand_name": brand_name,
        "language": body.language,
        "country": body.country,
        "prompts": prompts,
        "prompt_count": len(prompts),
        "model": result.get("model"),
        "billing": _visibility_prompt_suggestion_billing_metadata(
            billable=True,
            reason="prompt_generation_completed",
        ),
        "payload_limits": {
            "content_view_returned": False,
            "raw_llm_response_returned": False,
            "max_prompt_count": 5,
        },
    }, billable=True, reason="prompt_generation_completed")


def _compact_trend_discovery_payload(trends_result: Dict[str, Any]) -> Dict[str, Any]:
    """Return trend discovery output without raw LLM/debug artifacts."""

    compact_trends = []
    for trend in (trends_result.get("trends") or [])[:5]:
        if not isinstance(trend, dict):
            continue
        compact_trends.append({
            "topic": _mcp_text(trend.get("topic")).strip(),
            "description": _mcp_text(trend.get("description")).strip(),
            "relevance": _mcp_text(trend.get("relevance")).strip(),
            "opportunity": _mcp_text(trend.get("opportunity")).strip(),
        })

    citations = [
        _mcp_text(citation).strip()
        for citation in (trends_result.get("citations") or [])
        if _mcp_text(citation).strip()
    ][:10]

    return {
        "industry": trends_result.get("industry"),
        "trends": compact_trends,
        "trend_count": len(compact_trends),
        "citations": citations,
        "citation_count": len(citations),
        "model": trends_result.get("model"),
        "tokens_used": trends_result.get("tokens_used"),
        "elapsed_seconds": trends_result.get("elapsed_seconds"),
        "analysis_date": trends_result.get("analysis_date"),
        "error": trends_result.get("error"),
    }


def _normalize_supplied_ci_trends(trends: Any) -> List[Dict[str, Any]]:
    """Normalize caller-supplied trend objects before passing them to scoring."""

    normalized: List[Dict[str, Any]] = []
    if not isinstance(trends, list):
        return normalized
    for trend in trends[:5]:
        if not isinstance(trend, dict):
            continue
        topic = _mcp_text(trend.get("topic")).strip()
        if not topic:
            continue
        normalized.append({
            "topic": topic,
            "description": _mcp_text(trend.get("description")).strip(),
            "relevance": _mcp_text(trend.get("relevance")).strip(),
            "opportunity": _mcp_text(trend.get("opportunity")).strip(),
        })
    return normalized


def _compact_content_score_payload(scores_result: Dict[str, Any]) -> Dict[str, Any]:
    """Return scoring output without raw LLM/debug artifacts."""

    trend_scores = []
    for item in (scores_result.get("trend_scores") or [])[:5]:
        if not isinstance(item, dict):
            continue
        trend_scores.append({
            "topic": _mcp_text(item.get("topic")).strip(),
            "topic_label": _mcp_text(item.get("topic_label")).strip(),
            "canonical_id": _mcp_text(item.get("canonical_id")).strip(),
            "relevance": item.get("relevance"),
            "coverage": item.get("coverage"),
            "gap": _mcp_text(item.get("gap")).strip(),
            "recommendation_label": _mcp_text(item.get("recommendation_label")).strip(),
            "recommendation": _mcp_text(item.get("recommendation")).strip(),
        })

    return {
        "page_type": scores_result.get("page_type"),
        "scope": scores_result.get("scope"),
        "sufficiency": scores_result.get("sufficiency") or {},
        "freshness": scores_result.get("freshness") or {},
        "trend_scores": trend_scores,
        "trend_score_count": len(trend_scores),
        "overall_score": scores_result.get("overall_score"),
        "overall_band": scores_result.get("overall_band"),
        "overall_score_note": scores_result.get("overall_score_note"),
        "top_recommendations": _mcp_string_list(scores_result.get("top_recommendations"))[:3],
        "top_recommendation_labels": _mcp_string_list(scores_result.get("top_recommendation_labels"))[:3],
        "model": scores_result.get("model"),
        "tokens_used": scores_result.get("tokens_used"),
        "elapsed_seconds": scores_result.get("elapsed_seconds"),
        "analysis_date": scores_result.get("analysis_date"),
        "error": scores_result.get("error"),
    }


@_limit_active_page_actions
def _discover_content_trends_for_user(
    supabase_client,
    user_info: Dict[str, Any],
    *,
    url: str,
    extraction_mode: Optional[str],
    language: Optional[str],
    country: Optional[str],
    request: Request,
    audit_endpoint: str,
    actor_source: str = "api",
) -> Dict[str, Any]:
    """Discover compact Content Intelligence trends for a known user."""

    user_id = user_info.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Supabase user authentication required")
    _enforce_profile_not_suspended(supabase_client, str(user_id), request)

    try:
        normalized_url = _normalize_url(url)
    except HTTPException as exc:
        _audit_security_event(
            supabase_client,
            "unsafe_url_rejected",
            severity="critical",
            user_id=str(user_id),
            email=user_info.get("email"),
            url=url,
            request=request,
            reason=str(exc.detail),
            metadata={"endpoint": audit_endpoint},
        )
        raise

    mode_ui = (extraction_mode or "ssr").strip().lower() or "ssr"
    mode_map = {"ssr": "ssr_only", "csr": "csr_only", "full": "full"}
    if mode_ui not in mode_map:
        raise HTTPException(status_code=400, detail="extraction_mode must be ssr, csr, or full")
    # Trend discovery is static-only (no browser). Accept csr/full for
    # back-compat, but always extract via the static SSR path.
    engine_mode = "ssr_only"

    billing_context = _reserve_one_off_action_credits(
        supabase_client,
        user_info,
        action_name="content_intelligence.trends.discover",
        required_scope=API_CONTENT_TRENDS_DISCOVER_SCOPE,
        estimated_credits=CREDIT_ESTIMATE_CONTENT_TRENDS_DISCOVER,
        requested_work={
            "url": normalized_url,
            "extraction_mode": mode_ui,
            "language": language,
            "country": country,
        },
        actor_source=actor_source,
    )
    billing_guard = _OneOffBillingGuard(supabase_client, billing_context)

    try:
        envelope = process_url(
            normalized_url,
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
            referer=_get_referer_header(),
        )
    except Exception as exc:
        _release_one_off_action_credits_safely(
            supabase_client,
            billing_context,
            reason="page_extraction_failed",
            error=str(exc),
        )
        billing_guard.finalized = True
        logger.exception("MCP trend discovery extraction failed for %s: %s", normalized_url, exc)
        raise HTTPException(status_code=500, detail=f"Page extraction failed: {exc}")

    extraction = envelope.get("ssr") or envelope.get("csr")
    extraction = extraction or {}
    payload_limits = {
        "content_view_returned": False,
        "raw_extraction_returned": False,
        "raw_llm_response_returned": False,
        "max_trend_count": 5,
        "max_citation_count": 10,
    }

    if not extraction:
        return billing_guard.finalize({
            "url": normalized_url,
            "extraction_mode": mode_ui,
            "engine_mode": engine_mode,
            "trend_discovery_issue": True,
            "issue_kind": "empty_extraction",
            "issue_message": "Sleepwalker could not extract content for this page.",
            "billing": _content_trend_discovery_billing_metadata(
                billable=False,
                reason="empty_extraction",
            ),
            "payload_limits": payload_limits,
        }, billable=False, reason="empty_extraction")

    http_status = extraction.get("http_status")
    challenge_detected = bool(extraction.get("challenge_detected")) and not bool(
        extraction.get("challenge_resolved")
    )
    if challenge_detected or (http_status and http_status in (401, 403, 429)):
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
        return billing_guard.finalize({
            "url": normalized_url,
            "extraction_mode": mode_ui,
            "engine_mode": engine_mode,
            "http_status": http_status,
            "blocked": True,
            "blocked_reason": blocked_reason,
            "blocked_message": blocked_message,
            "challenge_vendor": extraction.get("challenge_vendor") if challenge_detected else None,
            "billing": _content_trend_discovery_billing_metadata(
                billable=False,
                reason=blocked_reason,
            ),
            "payload_limits": payload_limits,
        }, billable=False, reason=blocked_reason)
    if http_status and http_status >= 500:
        return billing_guard.finalize({
            "url": normalized_url,
            "extraction_mode": mode_ui,
            "engine_mode": engine_mode,
            "http_status": http_status,
            "site_error": True,
            "site_error_message": f"The page returned HTTP {http_status}.",
            "billing": _content_trend_discovery_billing_metadata(
                billable=False,
                reason="site_error_before_trend_discovery",
            ),
            "payload_limits": payload_limits,
        }, billable=False, reason="site_error_before_trend_discovery")

    try:
        content_view = serialize_for_content_analysis(extraction, url=normalized_url)
    except Exception as exc:
        _release_one_off_action_credits_safely(
            supabase_client,
            billing_context,
            reason="content_serialization_error",
            error=str(exc),
        )
        billing_guard.finalized = True
        raise
    if not content_view_has_substance(content_view, min_chars=50):
        return billing_guard.finalize({
            "url": normalized_url,
            "extraction_mode": mode_ui,
            "engine_mode": engine_mode,
            "http_status": http_status,
            "trend_discovery_issue": True,
            "issue_kind": "insufficient_content",
            "issue_message": "Sleepwalker could not serialize enough content for trend discovery.",
            "billing": _content_trend_discovery_billing_metadata(
                billable=False,
                reason="insufficient_content_before_trend_discovery",
            ),
            "payload_limits": payload_limits,
        }, billable=False, reason="insufficient_content_before_trend_discovery")

    try:
        trends_result = discover_trends(
            content_view,
            url=normalized_url,
            language=language,
            country=country,
        )
    except Exception as exc:
        _release_one_off_action_credits_safely(
            supabase_client,
            billing_context,
            reason="trend_discovery_error",
            error=str(exc),
        )
        billing_guard.finalized = True
        raise
    compact_result = _compact_trend_discovery_payload(trends_result)
    if compact_result.get("error"):
        return billing_guard.finalize({
            "url": normalized_url,
            "extraction_mode": mode_ui,
            "engine_mode": engine_mode,
            "http_status": http_status,
            "language": language,
            "country": country,
            **compact_result,
            "trend_discovery_issue": True,
            "issue_kind": "trend_discovery_error",
            "issue_message": compact_result["error"],
            "billing": _content_trend_discovery_billing_metadata(
                billable=False,
                reason="trend_discovery_error",
            ),
            "payload_limits": payload_limits,
        }, billable=False, reason="trend_discovery_error")

    return billing_guard.finalize({
        "url": normalized_url,
        "extraction_mode": mode_ui,
        "engine_mode": engine_mode,
        "http_status": http_status,
        "language": language,
        "country": country,
        **compact_result,
        "billing": _content_trend_discovery_billing_metadata(
            billable=True,
            reason="trend_discovery_completed",
        ),
        "payload_limits": payload_limits,
    }, billable=True, reason="trend_discovery_completed")


@_limit_active_page_actions
def _score_content_for_user(
    supabase_client,
    user_info: Dict[str, Any],
    *,
    url: str,
    extraction_mode: Optional[str],
    industry: Optional[str],
    trends: Any,
    language: Optional[str],
    country: Optional[str],
    request: Request,
    audit_endpoint: str,
    actor_source: str = "api",
) -> Dict[str, Any]:
    """Score Content Intelligence content for a known user without saving a run."""

    user_id = user_info.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Supabase user authentication required")
    _enforce_profile_not_suspended(supabase_client, str(user_id), request)

    try:
        normalized_url = _normalize_url(url)
    except HTTPException as exc:
        _audit_security_event(
            supabase_client,
            "unsafe_url_rejected",
            severity="critical",
            user_id=str(user_id),
            email=user_info.get("email"),
            url=url,
            request=request,
            reason=str(exc.detail),
            metadata={"endpoint": audit_endpoint},
        )
        raise

    mode_ui = (extraction_mode or "ssr").strip().lower() or "ssr"
    mode_map = {"ssr": "ssr_only", "csr": "csr_only", "full": "full"}
    if mode_ui not in mode_map:
        raise HTTPException(status_code=400, detail="extraction_mode must be ssr, csr, or full")
    # Content scoring is static-only (no browser). Accept csr/full for
    # back-compat, but always extract via the static SSR path.
    engine_mode = "ssr_only"
    supplied_trends = _normalize_supplied_ci_trends(trends)
    included_trend_discovery = not bool(supplied_trends)
    estimated_credits = (
        CREDIT_ESTIMATE_CONTENT_SCORE_WITH_DISCOVERY
        if included_trend_discovery
        else CREDIT_ESTIMATE_CONTENT_SCORE_WITH_TRENDS
    )

    billing_context = _reserve_one_off_action_credits(
        supabase_client,
        user_info,
        action_name="content_intelligence.content.score",
        required_scope=API_CONTENT_SCORE_SCOPE,
        estimated_credits=estimated_credits,
        requested_work={
            "url": normalized_url,
            "extraction_mode": mode_ui,
            "language": language,
            "country": country,
            "industry": _mcp_text(industry).strip() or None,
            "trend_source": "provided" if supplied_trends else "discovered",
            "supplied_trend_count": len(supplied_trends),
        },
        actor_source=actor_source,
    )
    billing_guard = _OneOffBillingGuard(supabase_client, billing_context)

    try:
        envelope = process_url(
            normalized_url,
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
            referer=_get_referer_header(),
        )
    except Exception as exc:
        _release_one_off_action_credits_safely(
            supabase_client,
            billing_context,
            reason="page_extraction_failed",
            error=str(exc),
        )
        billing_guard.finalized = True
        logger.exception("MCP content scoring extraction failed for %s: %s", normalized_url, exc)
        raise HTTPException(status_code=500, detail=f"Page extraction failed: {exc}")

    extraction = envelope.get("ssr") or envelope.get("csr")
    extraction = extraction or {}
    payload_limits = {
        "content_view_returned": False,
        "raw_extraction_returned": False,
        "raw_llm_response_returned": False,
        "max_trend_count": 5,
        "max_trend_score_count": 5,
        "max_recommendation_count": 3,
    }

    if not extraction:
        return billing_guard.finalize({
            "url": normalized_url,
            "extraction_mode": mode_ui,
            "engine_mode": engine_mode,
            "content_score_issue": True,
            "issue_kind": "empty_extraction",
            "issue_message": "Sleepwalker could not extract content for this page.",
            "trend_source": "provided" if supplied_trends else "discovered",
            "billing": _content_scoring_billing_metadata(
                billable=False,
                reason="empty_extraction",
                included_trend_discovery=included_trend_discovery,
            ),
            "payload_limits": payload_limits,
        }, billable=False, reason="empty_extraction")

    http_status = extraction.get("http_status")
    challenge_detected = bool(extraction.get("challenge_detected")) and not bool(
        extraction.get("challenge_resolved")
    )
    if challenge_detected or (http_status and http_status in (401, 403, 429)):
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
        return billing_guard.finalize({
            "url": normalized_url,
            "extraction_mode": mode_ui,
            "engine_mode": engine_mode,
            "http_status": http_status,
            "blocked": True,
            "blocked_reason": blocked_reason,
            "blocked_message": blocked_message,
            "challenge_vendor": extraction.get("challenge_vendor") if challenge_detected else None,
            "trend_source": "provided" if supplied_trends else "discovered",
            "billing": _content_scoring_billing_metadata(
                billable=False,
                reason=blocked_reason,
                included_trend_discovery=included_trend_discovery,
            ),
            "payload_limits": payload_limits,
        }, billable=False, reason=blocked_reason)
    if http_status and http_status >= 500:
        return billing_guard.finalize({
            "url": normalized_url,
            "extraction_mode": mode_ui,
            "engine_mode": engine_mode,
            "http_status": http_status,
            "site_error": True,
            "site_error_message": f"The page returned HTTP {http_status}.",
            "trend_source": "provided" if supplied_trends else "discovered",
            "billing": _content_scoring_billing_metadata(
                billable=False,
                reason="site_error_before_content_scoring",
                included_trend_discovery=included_trend_discovery,
            ),
            "payload_limits": payload_limits,
        }, billable=False, reason="site_error_before_content_scoring")

    try:
        content_view = serialize_for_content_analysis(extraction, url=normalized_url)
    except Exception as exc:
        _release_one_off_action_credits_safely(
            supabase_client,
            billing_context,
            reason="content_serialization_error",
            error=str(exc),
        )
        billing_guard.finalized = True
        raise
    if not content_view_has_substance(content_view, min_chars=50):
        return billing_guard.finalize({
            "url": normalized_url,
            "extraction_mode": mode_ui,
            "engine_mode": engine_mode,
            "http_status": http_status,
            "content_score_issue": True,
            "issue_kind": "insufficient_content",
            "issue_message": "Sleepwalker could not serialize enough content for scoring.",
            "trend_source": "provided" if supplied_trends else "discovered",
            "billing": _content_scoring_billing_metadata(
                billable=False,
                reason="insufficient_content_before_content_scoring",
                included_trend_discovery=included_trend_discovery,
            ),
            "payload_limits": payload_limits,
        }, billable=False, reason="insufficient_content_before_content_scoring")

    if supplied_trends:
        trends_result = {
            "industry": _mcp_text(industry).strip() or "unknown",
            "trends": supplied_trends,
            "citations": [],
            "error": None,
        }
        trend_source = "provided"
    else:
        try:
            trends_result = discover_trends(
                content_view,
                url=normalized_url,
                language=language,
                country=country,
            )
        except Exception as exc:
            _release_one_off_action_credits_safely(
                supabase_client,
                billing_context,
                reason="trend_discovery_error",
                error=str(exc),
            )
            billing_guard.finalized = True
            raise
        trend_source = "discovered"
        compact_trends = _compact_trend_discovery_payload(trends_result)
        if compact_trends.get("error"):
            return billing_guard.finalize({
                "url": normalized_url,
                "extraction_mode": mode_ui,
                "engine_mode": engine_mode,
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
                "billing": _content_scoring_billing_metadata(
                    billable=False,
                    reason="trend_discovery_error",
                    included_trend_discovery=included_trend_discovery,
                ),
                "payload_limits": payload_limits,
            }, billable=False, reason="trend_discovery_error")

    try:
        scores_result = score_content(
            content_view,
            trends_result,
            url=normalized_url,
            prev_scores=None,
            language=language,
        )
    except Exception as exc:
        _release_one_off_action_credits_safely(
            supabase_client,
            billing_context,
            reason="content_scoring_error",
            error=str(exc),
        )
        billing_guard.finalized = True
        raise
    compact_scores = _compact_content_score_payload(scores_result)
    compact_trends = _compact_trend_discovery_payload(trends_result)
    if compact_scores.get("error"):
        return billing_guard.finalize({
            "url": normalized_url,
            "extraction_mode": mode_ui,
            "engine_mode": engine_mode,
            "http_status": http_status,
            "language": language,
            "country": country,
            "industry": compact_trends.get("industry"),
            "trends": compact_trends.get("trends"),
            "trend_count": compact_trends.get("trend_count"),
            **compact_scores,
            "content_score_issue": True,
            "issue_kind": "content_scoring_error",
            "issue_message": compact_scores["error"],
            "trend_source": trend_source,
            "billing": _content_scoring_billing_metadata(
                billable=False,
                reason="content_scoring_error",
                included_trend_discovery=included_trend_discovery,
            ),
            "payload_limits": payload_limits,
        }, billable=False, reason="content_scoring_error")

    return billing_guard.finalize({
        "url": normalized_url,
        "extraction_mode": mode_ui,
        "engine_mode": engine_mode,
        "http_status": http_status,
        "language": language,
        "country": country,
        "industry": compact_trends.get("industry"),
        "trends": compact_trends.get("trends"),
        "trend_count": compact_trends.get("trend_count"),
        "trend_source": trend_source,
        **compact_scores,
        "billing": _content_scoring_billing_metadata(
            billable=True,
            reason="content_scoring_completed",
            included_trend_discovery=included_trend_discovery,
        ),
        "payload_limits": payload_limits,
    }, billable=True, reason="content_scoring_completed")


@app.post("/v1/pages/content/serialize")
def serialize_page_content(body: PageContentSerializeRequest, request: Request) -> Dict[str, Any]:
    """Serialize one page into a bounded normalized content view."""

    _require_toolbox_action_endpoints_enabled()
    user_info = _require_public_api_auth(
        request,
        required_scopes=(API_PAGES_CONTENT_SERIALIZE_SCOPE,),
    )
    supabase_client = _get_supabase_client()
    response = _serialize_page_content_for_user(
        supabase_client,
        user_info,
        url=body.url,
        extraction_mode=body.extraction_mode,
        max_chars=body.max_chars,
        offset=body.offset,
        request=request,
        audit_endpoint="api_pages_content_serialize",
    )
    return {"serialization": response}


@app.post("/v1/visibility/prompts/suggest")
def suggest_visibility_prompts(body: ACGeneratePromptsRequest, request: Request) -> Dict[str, Any]:
    """Suggest compact AI Visibility prompts for one URL."""

    _require_toolbox_action_endpoints_enabled()
    user_info = _require_public_api_auth(
        request,
        required_scopes=(API_VISIBILITY_PROMPTS_SUGGEST_SCOPE,),
    )
    supabase_client = _get_supabase_client()
    response = _suggest_visibility_prompts_for_user(
        supabase_client,
        user_info,
        body,
        request,
        audit_endpoint="api_visibility_prompts_suggest",
    )
    return {"prompt_suggestion": response}


@app.post("/v1/content-intelligence/trends/discover")
def discover_content_trends(body: ContentTrendDiscoveryRequest, request: Request) -> Dict[str, Any]:
    """Discover compact Content Intelligence trends for one URL."""

    _require_toolbox_action_endpoints_enabled()
    user_info = _require_public_api_auth(
        request,
        required_scopes=(API_CONTENT_TRENDS_DISCOVER_SCOPE,),
    )
    supabase_client = _get_supabase_client()
    response = _discover_content_trends_for_user(
        supabase_client,
        user_info,
        url=body.url,
        extraction_mode=body.extraction_mode,
        language=body.language,
        country=body.country,
        request=request,
        audit_endpoint="api_content_intelligence_trends_discover",
    )
    return {"trend_discovery": response}


@app.post("/v1/content-intelligence/content/score")
def score_content_endpoint(body: ContentScoreRequest, request: Request) -> Dict[str, Any]:
    """Score one URL with Content Intelligence without saving a run."""

    _require_toolbox_action_endpoints_enabled()
    user_info = _require_public_api_auth(
        request,
        required_scopes=(API_CONTENT_SCORE_SCOPE,),
    )
    supabase_client = _get_supabase_client()
    response = _score_content_for_user(
        supabase_client,
        user_info,
        url=body.url,
        extraction_mode=body.extraction_mode,
        industry=body.industry,
        trends=body.trends,
        language=body.language,
        country=body.country,
        request=request,
        audit_endpoint="api_content_intelligence_content_score",
    )
    return {"content_score": response}


def _content_run_estimated_credits(analysis_depth: str) -> Decimal:
    return CREDIT_ESTIMATE_CONTENT_RUN_FULL if analysis_depth == CI_ANALYSIS_DEPTH_FULL else CREDIT_ESTIMATE_CONTENT_RUN_SCORE


def _content_run_result_is_billable(status: Any) -> bool:
    return _mcp_text(status).strip().lower() not in {"fail", "denied", "site_error"}


def _scheduled_run_result_is_billable(status: Any) -> bool:
    return _mcp_text(status).strip().lower() not in {
        "",
        "cancelled",
        "denied",
        "error",
        "fail",
        "failed",
        "site_error",
        "skipped",
    }


def _content_run_credit_text(value: Any) -> str:
    try:
        return str(Decimal(str(value or "0")).quantize(Decimal("0.01")))
    except Exception:
        return "0.00"


def _content_run_action_decision_payload(
    *,
    action_decision_id: str,
    actor: ActionActor,
    url: str,
    language: str,
    country: str,
    analysis_depth: str,
    estimated_credits: Decimal,
    idempotency_key: Optional[str],
    credits_enforced: bool = False,
    run_id: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "id": action_decision_id,
        "action_name": CONTENT_INTELLIGENCE_RUNS_CREATE,
        "actor_type": actor.actor_type,
        "actor_id": actor.actor_id,
        "source": actor.source,
        "user_id": actor.user_id,
        "allowed": True,
        "reason": "allowed",
        "required_scope": CONTENT_INTELLIGENCE_RUNS_CREATE_SCOPE,
        "estimated_credits": _credit_number(estimated_credits),
        "limits_applied": {"analysis_depths": sorted(SUPPORTED_CI_ANALYSIS_DEPTHS)},
        "requested_work": {
            "url": url,
            "language": language,
            "country": country,
            "analysis_depth": analysis_depth,
            "idempotency_key": idempotency_key,
        },
        "resource_type": "content_run",
        "resource_id": run_id,
        "idempotency_key": idempotency_key,
        "metadata": {
            "credits_enforced": credits_enforced,
            "reserved_credits": _credit_number(estimated_credits) if credits_enforced else 0.0,
        },
    }


def _find_existing_standalone_content_run(
    supabase_client,
    *,
    user_id: str,
    source: str,
    idempotency_key: Optional[str],
) -> Optional[Dict[str, Any]]:
    if not idempotency_key:
        return None
    try:
        resp = (
            supabase_client.table("content_runs")
            .select("*")
            .eq("user_id", user_id)
            .eq("source", source)
            .eq("idempotency_key", idempotency_key)
            .limit(1)
            .execute()
        )
    except Exception as exc:
        logger.exception("Failed to check content run idempotency: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="Content run storage is unavailable",
        ) from exc
    rows = _as_rows(resp.data)
    return rows[0] if rows else None


def _content_run_create_response(row: Dict[str, Any]) -> ContentRunCreateResponse:
    return ContentRunCreateResponse(
        action_decision_id=str(row.get("action_decision_id") or ""),
        run_id=str(row.get("id")),
        status=str(row.get("status") or "queued"),
        estimated_credits=_content_run_credit_text(row.get("estimated_credits")),
        analysis_depth=str(row.get("analysis_depth") or CI_ANALYSIS_DEPTH_FULL),
    )


def _content_run_list_item(row: Dict[str, Any]) -> ContentRunListItem:
    return ContentRunListItem(
        run_id=_mcp_text(row.get("id")),
        status=_mcp_text(row.get("status") or "queued"),
        source=row.get("source"),
        created_at=row.get("created_at"),
        started_at=row.get("started_at"),
        completed_at=row.get("completed_at"),
        url=_mcp_text(row.get("url")),
        language=_mcp_text(row.get("language") or "en"),
        country=_mcp_text(row.get("country") or "US"),
        analysis_depth=_mcp_text(row.get("analysis_depth") or CI_ANALYSIS_DEPTH_FULL),
        overall_score=row.get("overall_score"),
        overall_band=row.get("overall_band"),
        estimated_credits=_content_run_credit_text(row.get("estimated_credits")),
        settled_credits=_content_run_credit_text(row.get("settled_credits")),
        explanation=row.get("explanation"),
    )


def _content_run_status_response(
    row: Dict[str, Any],
    *,
    include_result: bool = False,
) -> ContentRunStatusResponse:
    base = _response_model_dict(_content_run_list_item(row))
    return ContentRunStatusResponse(
        **base,
        action_decision_id=row.get("action_decision_id"),
        test_id=row.get("test_id"),
        ca_result=row.get("ca_result") if include_result and isinstance(row.get("ca_result"), dict) else None,
    )


def _create_standalone_content_run_for_user(
    supabase_client,
    user_info: Dict[str, Any],
    body: ContentRunCreateRequest,
    request: Optional[Request] = None,
    *,
    actor_source: str = "api",
) -> ContentRunCreateResponse:
    user_id = user_info.get("user_id") if user_info else None
    if not user_id:
        raise HTTPException(status_code=401, detail="Supabase user authentication required")

    _enforce_profile_not_suspended(supabase_client, user_id, request)
    try:
        normalized_url = _normalize_url(body.url)
    except HTTPException as exc:
        _audit_security_event(
            supabase_client,
            "unsafe_url_rejected",
            severity="critical",
            user_id=user_id,
            email=user_info.get("email"),
            url=body.url,
            request=request,
            reason=str(exc.detail),
            metadata={"endpoint": "content_runs_create"},
        )
        raise

    depth = _normalize_ci_analysis_depth(body.analysis_depth)
    safe_idempotency_key = _mcp_text(body.idempotency_key).strip() or None
    existing = _find_existing_standalone_content_run(
        supabase_client,
        user_id=user_id,
        source=actor_source,
        idempotency_key=safe_idempotency_key,
    )
    if existing:
        return _content_run_create_response(existing)

    actor_type = user_info.get("actor_type") or ("mcp_token" if actor_source == "mcp" else "dashboard_user")
    actor_id = user_info.get("api_key_id") or user_info.get("mcp_token_id") or user_id
    actor = ActionActor(
        actor_type=actor_type,
        actor_id=actor_id,
        user_id=user_id,
        scopes=(CONTENT_INTELLIGENCE_RUNS_CREATE_SCOPE,),
        source=actor_source,
    )
    estimated_credits = _content_run_estimated_credits(depth)
    if ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT:
        try:
            available_credits = _get_available_credit_units(supabase_client, user_id)
        except Exception as exc:
            logger.exception("Failed to read available credits for content run: %s", exc)
            raise HTTPException(status_code=503, detail="Credit storage is unavailable") from exc
        if available_credits < estimated_credits:
            raise HTTPException(
                status_code=402,
                detail={
                    "error": "insufficient_credits",
                    "required_credits": _credit_number(estimated_credits),
                    "available_credits": _credit_number(available_credits),
                },
            )
    action_decision_id = str(uuid4())
    run_id = str(uuid4())
    language = _mcp_text(body.language or "en").strip() or "en"
    country = _mcp_text(body.country or "US").strip() or "US"
    action_payload = _content_run_action_decision_payload(
        action_decision_id=action_decision_id,
        actor=actor,
        url=normalized_url,
        language=language,
        country=country,
        analysis_depth=depth,
        estimated_credits=estimated_credits,
        idempotency_key=safe_idempotency_key,
        credits_enforced=ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT,
        run_id=run_id,
    )
    run_payload = {
        "id": run_id,
        "user_id": user_id,
        "test_id": None,
        "action_decision_id": action_decision_id,
        "source": actor.source,
        "created_by_actor_type": actor.actor_type,
        "created_by_actor_id": actor.actor_id,
        "status": "queued",
        "url": normalized_url,
        "language": language,
        "country": country,
        "analysis_depth": depth,
        "extraction_mode": "ssr",
        "estimated_credits": _credit_number(estimated_credits),
        "reserved_credits": _credit_number(estimated_credits) if ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT else 0.0,
        "idempotency_key": safe_idempotency_key,
        "metadata": {
            "action_name": CONTENT_INTELLIGENCE_RUNS_CREATE,
            "credits_enforced": ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT,
        },
    }
    usage_payload = {
        "id": str(uuid4()),
        "user_id": user_id,
        "source": actor.source,
        "actor_type": actor.actor_type,
        "actor_token_id": actor.actor_id,
        "action_name": CONTENT_INTELLIGENCE_RUNS_CREATE,
        "resource_type": "content_run",
        "resource_id": run_id,
        "action_decision_id": action_decision_id,
        "event_type": "reservation" if ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT else "estimated",
        "raw_units": 1,
        "credit_units": _credit_number(estimated_credits),
        "prompt_count": 0,
        "probe_count": 0,
        "status": "reserved" if ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT else "estimated",
        "idempotency_key": safe_idempotency_key,
        "metadata": {
            "credits_enforced": ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT,
            "analysis_depth": depth,
            "reserved_credits": _credit_number(estimated_credits) if ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT else 0.0,
        },
    }
    try:
        supabase_client.rpc(
            "create_content_run_queue",
            {
                "p_action_decision": action_payload,
                "p_content_run": run_payload,
                "p_usage_event": usage_payload,
            },
        ).execute()
    except Exception as exc:
        logger.exception("Failed to persist content run %s: %s", run_id, exc)
        raise HTTPException(status_code=503, detail="Content run storage is unavailable") from exc

    return _content_run_create_response(run_payload)


def _list_content_runs_for_user(
    supabase_client,
    *,
    user_id: str,
    status: Optional[str] = None,
    limit: int = 20,
    starting_after: Optional[str] = None,
) -> ContentRunListResponse:
    safe_limit = max(1, min(int(limit or 20), 100))
    cursor_created_at: Optional[str] = None
    try:
        if starting_after:
            cursor_resp = (
                supabase_client.table("content_runs")
                .select("id,created_at")
                .eq("user_id", user_id)
                .eq("id", starting_after)
                .single()
                .execute()
            )
            cursor_row = cursor_resp.data if isinstance(cursor_resp.data, dict) else None
            cursor_created_at = str(cursor_row.get("created_at") or "") if cursor_row else ""
            if not cursor_created_at:
                raise HTTPException(
                    status_code=400,
                    detail={
                        "error": "invalid_cursor",
                        "message": "starting_after does not match a visible run",
                    },
                )
        query = (
            supabase_client.table("content_runs")
            .select(
                "id,status,source,created_at,started_at,completed_at,url,"
                "language,country,analysis_depth,overall_score,overall_band,"
                "estimated_credits,settled_credits,explanation"
            )
            .eq("user_id", user_id)
        )
        if status:
            query = query.eq("status", status)
        if cursor_created_at:
            query = query.lt("created_at", cursor_created_at)
        resp = query.order("created_at", desc=True).limit(safe_limit + 1).execute()
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to list content runs for user %s: %s", user_id, exc)
        raise HTTPException(status_code=503, detail="Content run storage is unavailable") from exc
    rows = _as_rows(resp.data)
    has_more = len(rows) > safe_limit
    visible_rows = rows[:safe_limit]
    next_starting_after = _mcp_text(visible_rows[-1].get("id")) if has_more and visible_rows else None
    return ContentRunListResponse(
        runs=[_content_run_list_item(row) for row in visible_rows],
        limit=safe_limit,
        has_more=has_more,
        next_starting_after=next_starting_after,
    )


def _get_content_run_status_for_user(
    supabase_client,
    *,
    user_id: str,
    run_id: str,
    include_result: bool = False,
) -> Dict[str, Any]:
    try:
        resp = (
            supabase_client.table("content_runs")
            .select("*")
            .eq("id", run_id)
            .eq("user_id", user_id)
            .single()
            .execute()
        )
    except Exception as exc:
        if _mcp_is_not_found_error(exc):
            return _get_saved_content_run_status_for_user(
                supabase_client,
                user_id=user_id,
                run_id=run_id,
                include_result=include_result,
            )
        logger.exception("Failed to read content run %s: %s", run_id, exc)
        raise HTTPException(status_code=503, detail="Content run storage is unavailable") from exc
    row = resp.data if isinstance(resp.data, dict) else None
    if not row:
        return _get_saved_content_run_status_for_user(
            supabase_client,
            user_id=user_id,
            run_id=run_id,
            include_result=include_result,
        )
    return _content_run_status_response(row, include_result=include_result)


def _get_saved_content_run_status_for_user(
    supabase_client,
    *,
    user_id: str,
    run_id: str,
    include_result: bool = False,
) -> Dict[str, Any]:
    try:
        run_resp = (
            supabase_client.table("runs")
            .select("id,test_id,user_id,status,explanation,url,ca_result,overall_score,overall_band,created_at")
            .eq("id", run_id)
            .eq("user_id", user_id)
            .single()
            .execute()
        )
    except Exception as exc:
        if _mcp_is_not_found_error(exc):
            raise HTTPException(status_code=404, detail="Content run not found") from exc
        logger.exception("Failed to read saved content run %s: %s", run_id, exc)
        raise HTTPException(status_code=503, detail="Content run storage is unavailable") from exc

    run = run_resp.data or None
    if isinstance(run, list):
        run = run[0] if run else None
    if not isinstance(run, dict):
        raise HTTPException(status_code=404, detail="Content run not found")

    test_id = _mcp_text(run.get("test_id")).strip()
    if not test_id:
        raise HTTPException(status_code=404, detail="Content run not found")
    try:
        test_resp = (
            supabase_client.table("tests")
            .select("id,name,url,test_type,status,last_run,language,country,created_at,updated_at")
            .eq("id", test_id)
            .eq("user_id", user_id)
            .single()
            .execute()
        )
    except Exception as exc:
        if _mcp_is_not_found_error(exc):
            raise HTTPException(status_code=404, detail="Content test not found") from exc
        logger.exception("Failed to read saved content test %s: %s", test_id, exc)
        raise HTTPException(status_code=503, detail="Content run storage is unavailable") from exc

    test = test_resp.data or None
    if isinstance(test, list):
        test = test[0] if test else None
    if not isinstance(test, dict):
        raise HTTPException(status_code=404, detail="Content test not found")
    if test.get("test_type") != "content_intelligence":
        raise HTTPException(status_code=404, detail="Content run not found")

    metadata = _content_run_mcp_metadata(run)
    analysis_depth = (
        _mcp_text(metadata.get("analysis_depth") or CI_ANALYSIS_DEPTH_FULL).strip()
        or CI_ANALYSIS_DEPTH_FULL
    )
    source = _mcp_text(metadata.get("source") or "mcp").strip() or "mcp"
    response = _compact_content_run_response(
        run_row=run,
        test=test,
        analysis_depth=analysis_depth,
        source=source,
        billing_reason="content_run_queued",
        billable=True,
        idempotency_key=_mcp_text(metadata.get("idempotency_key")).strip() or None,
    )
    if include_result:
        copied = dict(run)
        copied["ca_result"] = _sanitize_mcp_ca_result(copied.get("ca_result"))
        response["mcp_view"] = _build_mcp_view(copied, test)
        response["payload_limits"] = {
            **(response.get("payload_limits") or {}),
            "ca_result_returned": True,
        }
    return response


def _compact_content_run_response(
    *,
    run_row: Dict[str, Any],
    test: Dict[str, Any],
    analysis_depth: str,
    source: str,
    billing_reason: str,
    billable: bool,
    idempotency_key: Optional[str],
    idempotent_replay: bool = False,
) -> Dict[str, Any]:
    status = _mcp_text(run_row.get("status")).strip().lower()
    result_available = status not in {"queued", "running"}
    metadata = _content_run_mcp_metadata(run_row)
    billing_metadata = metadata.get("billing") if isinstance(metadata.get("billing"), dict) else {}
    credits_enforced = bool(billing_metadata.get("credits_enforced"))
    billing = _content_run_create_billing_metadata(
        analysis_depth=analysis_depth,
        billable=billable,
        reason=billing_reason,
        credits_enforced=credits_enforced,
    )
    if credits_enforced:
        billing.update({
            "status": billing_metadata.get("status"),
            "action_decision_id": billing_metadata.get("action_decision_id"),
            "reserved_credits": billing_metadata.get("reserved_credits"),
        })
    return {
        "run_id": run_row.get("id"),
        "test_id": test.get("id"),
        "test_name": test.get("name"),
        "status": run_row.get("status"),
        "source": source,
        "analysis_depth": analysis_depth,
        "url": run_row.get("url"),
        "language": test.get("language") or "en",
        "country": test.get("country") or "US",
        "overall_score": run_row.get("overall_score"),
        "overall_band": run_row.get("overall_band"),
        "estimated_credits": billing.get("estimated_credits") or "0.00",
        "settled_credits": _content_run_credit_text(
            billing_metadata.get("settled_credits") or run_row.get("settled_credits")
        ),
        "explanation": run_row.get("explanation"),
        "created_at": run_row.get("created_at"),
        "idempotency_key": idempotency_key,
        "idempotent_replay": idempotent_replay,
        "result_available": result_available,
        "followup_tool": "get_sleepwalker_run_result",
        "billing": billing,
        "payload_limits": {
            "ca_result_returned": False,
            "raw_extraction_returned": False,
            "raw_llm_response_returned": False,
        },
    }


def _find_existing_content_run_by_idempotency(
    supabase_client,
    *,
    user_id: str,
    test_id: str,
    idempotency_key: Optional[str],
) -> Optional[Dict[str, Any]]:
    if not idempotency_key:
        return None
    try:
        resp = (
            supabase_client.table("runs")
            .select("id,test_id,user_id,status,explanation,url,ca_result,overall_score,overall_band,created_at")
            .eq("test_id", test_id)
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .limit(20)
            .execute()
        )
    except Exception as exc:
        logger.warning("Content run idempotency lookup failed for test %s: %s", test_id, exc)
        return None

    rows = resp.data or []
    if isinstance(rows, dict):
        rows = [rows]
    for row in rows:
        ca_result = row.get("ca_result") or {}
        if not isinstance(ca_result, dict):
            continue
        metadata = ca_result.get("mcp") or ca_result.get("action_metadata") or {}
        if isinstance(metadata, dict) and metadata.get("idempotency_key") == idempotency_key:
            return dict(row)
    return None


def _create_content_run_for_user(
    supabase_client,
    user_info: Dict[str, Any],
    *,
    test_id: str,
    analysis_depth: Optional[str],
    idempotency_key: Optional[str],
    request: Optional[Request],
    actor_source: str,
) -> Dict[str, Any]:
    """Queue an owned saved CI test run and return a compact MCP/API-compatible handle."""

    user_id = user_info.get("user_id") if user_info else None
    if not user_id:
        raise HTTPException(status_code=401, detail="Supabase user authentication required")
    _enforce_profile_not_suspended(supabase_client, user_id, request)

    depth = _normalize_ci_analysis_depth(analysis_depth)
    safe_idempotency_key = _mcp_text(idempotency_key).strip() or None

    try:
        test_resp = (
            supabase_client.table("tests")
            .select("*")
            .eq("id", test_id)
            .eq("user_id", user_id)
            .single()
            .execute()
        )
    except Exception as exc:
        logger.exception("Failed to load CI test %s for user %s: %s", test_id, user_id, exc)
        raise HTTPException(status_code=500, detail="Failed to load test")

    test = test_resp.data or None
    if not test:
        raise HTTPException(status_code=404, detail="Test not found")
    if test.get("test_type") != "content_intelligence":
        raise HTTPException(status_code=400, detail="test_id must belong to a Content Intelligence test")

    try:
        test["url"] = _normalize_url(test.get("url") or "")
    except HTTPException as exc:
        _audit_security_event(
            supabase_client,
            "unsafe_url_rejected",
            severity="critical",
            user_id=user_id,
            email=user_info.get("email"),
            test_id=test_id,
            url=test.get("url"),
            request=request,
            reason=str(exc.detail),
            metadata={"endpoint": "content_intelligence_runs_create"},
        )
        raise

    existing_run = _find_existing_content_run_by_idempotency(
        supabase_client,
        user_id=user_id,
        test_id=test_id,
        idempotency_key=safe_idempotency_key,
    )
    if existing_run:
        return _compact_content_run_response(
            run_row=existing_run,
            test=test,
            analysis_depth=depth,
            source=actor_source,
            billing_reason="idempotency_replay",
            billable=False,
            idempotency_key=safe_idempotency_key,
            idempotent_replay=True,
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    run_id = str(uuid4())
    estimated_credits = _content_run_estimated_credits(depth)
    billing_context = _reserve_one_off_action_credits(
        supabase_client,
        user_info,
        action_name=CONTENT_INTELLIGENCE_RUNS_CREATE,
        required_scope=CONTENT_INTELLIGENCE_RUNS_CREATE_SCOPE,
        estimated_credits=estimated_credits,
        requested_work={
            "test_id": test_id,
            "url": test["url"],
            "analysis_depth": depth,
            "idempotency_key": safe_idempotency_key,
        },
        actor_source=actor_source,
    )
    queued_metadata = {
        "source": actor_source,
        "action": "content_intelligence.runs.create",
        "analysis_depth": depth,
        "token_id": user_info.get("mcp_token_id"),
        "idempotency_key": safe_idempotency_key,
        "queued_at": now_iso,
        "queued_by": actor_source,
    }
    if billing_context:
        queued_metadata["billing"] = _one_off_billing_metadata_from_context(
            billing_context,
            estimated_credits=estimated_credits,
        )
    queued_ca_result = {"mcp": queued_metadata}
    run_row = {
        "id": run_id,
        "test_id": test_id,
        "user_id": user_id,
        "status": "running",
        "explanation": "Content Intelligence run queued.",
        "url": test["url"],
        "ca_result": queued_ca_result,
        "overall_score": None,
        "overall_band": None,
        "created_at": now_iso,
    }
    try:
        insert_resp = supabase_client.table("runs").insert(run_row).execute()
    except Exception as exc:
        _release_one_off_action_credits_safely(
            supabase_client,
            billing_context,
            reason="content_run_queue_failed",
            error=str(exc),
        )
        logger.exception("Failed to queue saved CI run %s: %s", run_id, exc)
        raise HTTPException(status_code=503, detail="Content run storage is unavailable") from exc
    inserted = insert_resp.data or run_row
    if isinstance(inserted, list):
        inserted = inserted[0] if inserted else run_row
    if not isinstance(inserted, dict):
        inserted = run_row

    supabase_client.rpc("refresh_saved_test_summary", {"p_test_id": test_id}).execute()

    return _compact_content_run_response(
        run_row=inserted,
        test=test,
        analysis_depth=depth,
        source=actor_source,
        billing_reason="content_run_queued",
        billable=True,
        idempotency_key=safe_idempotency_key,
    )


def _parse_iso_datetime(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _content_run_mcp_metadata(run_row: Dict[str, Any]) -> Dict[str, Any]:
    ca_result = run_row.get("ca_result") or {}
    if not isinstance(ca_result, dict):
        return {}
    metadata = ca_result.get("mcp") or ca_result.get("action_metadata") or {}
    return metadata if isinstance(metadata, dict) else {}


def _normalize_supabase_rows(data: Any) -> List[Dict[str, Any]]:
    if isinstance(data, list):
        return [dict(row) for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        return [dict(data)]
    return []


class _LostContentClaim(RuntimeError):
    pass


def _update_owned_content_run(supabase_client, table, run_row, worker_id, payload):
    if payload.get("status") not in {None, "running"}:
        result = supabase_client.rpc("complete_owned_content_run", {
            "p_table": table, "p_run_id": run_row["id"], "p_worker_id": worker_id, "p_payload": payload,
        }).execute()
        if result.data is not True:
            raise _LostContentClaim("Content run is no longer owned by this worker")
        return
    query = supabase_client.table(table).update(payload).eq("id", run_row["id"]).eq("status", "running")
    if table == "content_runs":
        query = query.eq("worker_id", worker_id)
    else:
        query = query.contains("ca_result", {"mcp": {"worker_id": worker_id}})
    if not _as_rows(query.execute().data):
        raise _LostContentClaim("Content run is no longer owned by this worker")


class _ContentRunLease:
    def __init__(self, supabase_client, table, run_row, worker_id, lease_seconds):
        self.client, self.table, self.row = supabase_client, table, run_row
        self.worker_id, self.seconds = worker_id, lease_seconds
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._renew, daemon=True)

    def _renew(self):
        while not self.stop.wait(max(15, self.seconds // 3)):
            now = datetime.now(timezone.utc)
            if self.table == "content_runs":
                payload = {"lease_expires_at": (now + timedelta(seconds=self.seconds)).isoformat()}
            else:
                metadata = dict(_content_run_mcp_metadata(self.row))
                metadata["started_at"] = now.isoformat()
                payload = {"ca_result": {**(self.row.get("ca_result") or {}), "mcp": metadata}}
            try:
                _update_owned_content_run(self.client, self.table, self.row, self.worker_id, payload)
            except _LostContentClaim:
                return
            except Exception:
                logger.exception("Failed to renew content lease: %s", self.row.get("id"))

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_args):
        self.stop.set()
        self.thread.join()


def _fail_content_run(
    supabase_client,
    run_row: Dict[str, Any],
    *,
    worker_id: str,
    message: str,
) -> None:
    now_iso = datetime.now(timezone.utc).isoformat()
    ca_result = run_row.get("ca_result") if isinstance(run_row.get("ca_result"), dict) else {}
    ca_result = dict(ca_result or {})
    metadata = dict(ca_result.get("mcp") or {})
    billing_context = _one_off_billing_context_from_metadata(metadata)
    if billing_context:
        billing = metadata.get("billing") if isinstance(metadata.get("billing"), dict) else {}
        billing = dict(billing or {})
        billing.update({
            "status": "pending",
            "settlement_target_credits": 0,
        })
        metadata["billing"] = billing
    metadata.update({
        "worker_id": worker_id,
        "completed_at": now_iso,
        "error": message[:500],
    })
    ca_result["mcp"] = metadata
    _update_owned_content_run(supabase_client, "runs", run_row, worker_id, {
        "status": "fail",
        "explanation": message,
        "ca_result": ca_result,
        "overall_score": None,
        "overall_band": None,
    })
    if billing_context:
        _release_one_off_action_credits_safely(
            supabase_client, billing_context, reason="content_run_worker_failed", error=message,
        )


def _process_claimed_content_run(
    supabase_client,
    run_row: Dict[str, Any],
    *,
    worker_id: str,
) -> Dict[str, Any]:
    """Execute one claimed queued CI run and persist its terminal result."""

    run_id = _mcp_text(run_row.get("id")).strip()
    test_id = _mcp_text(run_row.get("test_id")).strip()
    user_id = _mcp_text(run_row.get("user_id")).strip()
    metadata = dict(_content_run_mcp_metadata(run_row))
    analysis_depth = _normalize_ci_analysis_depth(metadata.get("analysis_depth"))
    if not run_id or not test_id or not user_id:
        raise ValueError("queued CI run is missing id, test_id, or user_id")

    test_resp = (
        supabase_client.table("tests")
        .select("*")
        .eq("id", test_id)
        .eq("user_id", user_id)
        .single()
        .execute()
    )
    test = test_resp.data or None
    if not test:
        raise ValueError("Content Intelligence test not found")
    if test.get("test_type") != "content_intelligence":
        raise ValueError("queued CI run test is not a Content Intelligence test")

    language = test.get("language") or "en"
    country = test.get("country") or "US"
    normalized_url = _normalize_url(test.get("url") or run_row.get("url") or "")
    prev_ca_result = _fetch_previous_ca_result(supabase_client, test_id)
    prev_scores = (prev_ca_result or {}).get("scores") if prev_ca_result else None

    _acquire_managed_run_slot(user_id)
    try:
        result = _execute_ci_run(
            url=normalized_url,
            test_id=test_id,
            prev_scores=prev_scores,
            language=language,
            country=country,
            analysis_depth=analysis_depth,
            prev_ca_result=prev_ca_result,
        )
    finally:
        _release_managed_run_slot(user_id)

    ca_result = result.get("ca_result") if isinstance(result.get("ca_result"), dict) else {}
    ca_result = dict(ca_result or {})
    if ca_result:
        ca_result["delta"] = compare_ca_results(prev_ca_result, ca_result)
    metadata.update({
        "source": metadata.get("source") or "mcp",
        "action": "content_intelligence.runs.create",
        "analysis_depth": analysis_depth,
        "worker_id": worker_id,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    })
    ca_result["mcp"] = metadata

    billing_context = _one_off_billing_context_from_metadata(metadata)
    if billing_context:
        metadata["billing"] = {**metadata["billing"], "status": "pending",
            "settlement_target_credits": _credit_number(billing_context["estimated_credits"])
                if _content_run_result_is_billable(result.get("status")) else 0}

    update_payload = {
        "status": result["status"],
        "explanation": result["explanation"],
        "url": result["url"],
        "ca_result": ca_result,
        "overall_score": result.get("overall_score"),
        "overall_band": result.get("overall_band"),
    }
    _update_owned_content_run(supabase_client, "runs", run_row, worker_id, update_payload)

    billing_context = _one_off_billing_context_from_metadata(metadata)
    if billing_context:
        try:
            billable = _content_run_result_is_billable(result.get("status"))
            estimated_credits = billing_context["estimated_credits"]
            if billable:
                _settle_one_off_action_credits(
                    supabase_client,
                    billing_context,
                    terminal_status="completed",
                    settled_credits=estimated_credits,
                    metadata={"settlement_reason": "content_run_completed", "run_id": run_id},
                )
            else:
                _release_one_off_action_credits(
                    supabase_client,
                    billing_context,
                    reason="content_run_not_billable",
                    error=_mcp_text(result.get("explanation")),
                )
        except Exception as exc:
            logger.exception("Failed to settle saved CI run credits for %s: %s", run_id, exc)

    return {"run_id": run_id, "status": result["status"]}


def _claim_standalone_content_runs(
    supabase_client,
    *,
    worker_id: str,
    limit: int,
    lease_seconds: int,
) -> List[Dict[str, Any]]:
    resp = supabase_client.rpc(
        "claim_content_runs",
        {
            "p_limit": limit,
            "p_worker_id": worker_id,
            "p_lease_seconds": lease_seconds,
        },
    ).execute()
    data = resp.data if isinstance(resp.data, dict) else {}
    return _normalize_supabase_rows(data.get("runs"))


def _fail_standalone_content_run(
    supabase_client,
    run_row: Dict[str, Any],
    *,
    worker_id: str,
    message: str,
) -> None:
    run_id = _mcp_text(run_row.get("id")).strip()
    if not run_id:
        return

    now_iso = datetime.now(timezone.utc).isoformat()
    metadata = run_row.get("metadata") if isinstance(run_row.get("metadata"), dict) else {}
    metadata = dict(metadata or {})
    metadata.update({
        "worker_id": worker_id,
        "completed_at": now_iso,
        "error": message[:500],
    })
    credits_enforced = bool(metadata.get("credits_enforced"))
    if credits_enforced:
        metadata.update({"billing_status": "pending", "settlement_target_credits": 0})
    _update_owned_content_run(supabase_client, "content_runs", run_row, worker_id, {
        "status": "failed",
        "completed_at": now_iso,
        "lease_expires_at": None,
        "worker_id": worker_id,
        "settled_credits": _credit_number(Decimal("0.00")),
        "error_code": "worker_failed",
        "error_message": message[:1000],
        "explanation": message,
        "metadata": metadata,
    })

    if credits_enforced:
        _settle_standalone_content_run_credits(
            supabase_client,
            run_id=run_id,
            terminal_status="failed",
            settled_credits=Decimal("0.00"),
            metadata={"error": message[:500]},
        )
    else:
        try:
            supabase_client.table("usage_events").update({
                "status": "failed",
                "metadata": {"credits_enforced": False, "error": message[:500]},
            }).eq("resource_type", "content_run").eq("resource_id", run_id).execute()
        except Exception as exc:
            logger.warning("Failed to mark content run usage event failed for %s: %s", run_id, exc)


def _settle_standalone_content_run_credits(
    supabase_client,
    *,
    run_id: str,
    terminal_status: str,
    settled_credits: Decimal,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    try:
        return _record_and_apply_credit_settlement(
            supabase_client, resource_type="content_run", resource_id=run_id,
            terminal_status=terminal_status, settled_credits=settled_credits, metadata=metadata,
        )
    except Exception as exc:
        logger.warning("Failed to settle content run credits for %s: %s", run_id, exc)
        return {"status": "pending", "settled_credits": 0, "released_credits": 0}


def _process_claimed_standalone_content_run(
    supabase_client,
    run_row: Dict[str, Any],
    *,
    worker_id: str,
) -> Dict[str, Any]:
    """Execute one claimed direct-URL CI infrastructure run."""

    run_id = _mcp_text(run_row.get("id")).strip()
    user_id = _mcp_text(run_row.get("user_id")).strip()
    if not run_id or not user_id:
        raise ValueError("queued standalone CI run is missing id or user_id")

    normalized_url = _normalize_url(run_row.get("url") or "")
    language = _mcp_text(run_row.get("language") or "en").strip() or "en"
    country = _mcp_text(run_row.get("country") or "US").strip() or "US"
    analysis_depth = _normalize_ci_analysis_depth(run_row.get("analysis_depth"))
    test_id = _mcp_text(run_row.get("test_id")).strip() or None

    prev_ca_result = _fetch_previous_ca_result(supabase_client, test_id) if test_id else None
    prev_scores = (prev_ca_result or {}).get("scores") if prev_ca_result else None

    _acquire_managed_run_slot(user_id)
    try:
        result = _execute_ci_run(
            url=normalized_url,
            test_id=test_id,
            prev_scores=prev_scores,
            language=language,
            country=country,
            analysis_depth=analysis_depth,
            prev_ca_result=prev_ca_result,
        )
    finally:
        _release_managed_run_slot(user_id)

    ca_result = result.get("ca_result") if isinstance(result.get("ca_result"), dict) else {}
    ca_result = dict(ca_result or {})
    if test_id and ca_result:
        ca_result["delta"] = compare_ca_results(prev_ca_result, ca_result)

    now_iso = datetime.now(timezone.utc).isoformat()
    ci_status = _mcp_text(result.get("status") or "").strip().lower()
    run_terminal_status = "failed" if ci_status == "fail" else "completed"
    billable = _content_run_result_is_billable(ci_status)
    billing_terminal_status = "completed" if billable else "released"
    try:
        estimated_credits = Decimal(str(run_row.get("estimated_credits") or "0"))
    except Exception:
        estimated_credits = Decimal("0.00")
    if estimated_credits <= 0:
        try:
            stored_resp = (
                supabase_client.table("content_runs")
                .select("estimated_credits")
                .eq("id", run_id)
                .limit(1)
                .execute()
            )
            stored_rows = _as_rows(stored_resp.data)
            if stored_rows:
                estimated_credits = Decimal(str(stored_rows[0].get("estimated_credits") or "0"))
        except Exception as exc:
            logger.warning("Failed to read stored content run estimate for %s: %s", run_id, exc)
    if estimated_credits <= 0:
        estimated_credits = _content_run_estimated_credits(analysis_depth)
    settled_credits = estimated_credits if billable else Decimal("0.00")
    metadata = run_row.get("metadata") if isinstance(run_row.get("metadata"), dict) else {}
    metadata = dict(metadata or {})
    credits_enforced = bool(metadata.get("credits_enforced"))
    metadata.update({
        "source": metadata.get("source") or run_row.get("source") or "mcp",
        "action": CONTENT_INTELLIGENCE_RUNS_CREATE,
        "analysis_depth": analysis_depth,
        "ci_status": ci_status or run_terminal_status,
        "billing_status": "pending" if credits_enforced else "estimated",
        "worker_id": worker_id,
        "completed_at": now_iso,
        "credits_enforced": credits_enforced,
        "settlement_target_credits": _credit_number(settled_credits),
        "settled_credits": 0,
        "released_credits": 0,
    })

    update_payload = {
        "status": run_terminal_status,
        "completed_at": now_iso,
        "lease_expires_at": None,
        "worker_id": worker_id,
        "url": result.get("url") or normalized_url,
        "ca_result": ca_result,
        "overall_score": result.get("overall_score"),
        "overall_band": result.get("overall_band"),
        "settled_credits": 0,
        "explanation": result.get("explanation"),
        "metadata": metadata,
        "error_code": "ci_pipeline_failed" if run_terminal_status == "failed" else None,
        "error_message": result.get("explanation") if run_terminal_status == "failed" else None,
    }
    _update_owned_content_run(supabase_client, "content_runs", run_row, worker_id, update_payload)

    if credits_enforced:
        _settle_standalone_content_run_credits(
            supabase_client,
            run_id=run_id,
            terminal_status=billing_terminal_status,
            settled_credits=settled_credits,
            metadata={
                "analysis_depth": analysis_depth,
                "ci_status": ci_status,
                "billing_status": "settled" if billable else "released",
            },
        )
    else:
        try:
            supabase_client.table("usage_events").update({
                "status": "settled" if billable else "released",
                "metadata": {
                    "credits_enforced": False,
                    "analysis_depth": analysis_depth,
                    "ci_status": ci_status,
                    "billing_status": "settled" if billable else "released",
                    "settled_credits": _credit_number(settled_credits),
                    "released_credits": _credit_number(estimated_credits - settled_credits),
                },
            }).eq("resource_type", "content_run").eq("resource_id", run_id).execute()
        except Exception as exc:
            logger.warning("Failed to update content run usage event for %s: %s", run_id, exc)

    return {"run_id": run_id, "status": run_terminal_status}


def _process_standalone_content_run_batch(
    supabase_client,
    *,
    worker_id: str,
    limit: int,
    lease_seconds: int,
) -> Dict[str, Any]:
    summary = {
        "claimed_count": 0,
        "completed_count": 0,
        "errored_count": 0,
        "skipped_count": 0,
        "completed_run_ids": [],
        "errored_run_ids": [],
    }

    # Claim immediately before execution, not a serial batch whose tail can expire.
    for _ in range(limit):
        claim_worker = f"{worker_id}:{uuid4()}"
        try:
            claimed_runs = _claim_standalone_content_runs(
                supabase_client, worker_id=claim_worker, limit=1, lease_seconds=lease_seconds,
            )
        except Exception as exc:
            logger.warning("Standalone CI run claiming is unavailable or failed: %s", exc)
            break
        if not claimed_runs:
            break
        claimed = claimed_runs[0]
        summary["claimed_count"] += 1
        run_id = claimed.get("id")
        try:
            with _ContentRunLease(supabase_client, "content_runs", claimed, claim_worker, lease_seconds):
                result = _process_claimed_standalone_content_run(
                    supabase_client, claimed, worker_id=claim_worker,
                )
            summary["completed_count"] += 1
            summary["completed_run_ids"].append(result.get("run_id") or run_id)
        except _LostContentClaim:
            summary["skipped_count"] += 1
        except Exception as exc:
            logger.exception("Standalone CI run worker failed for run %s: %s", run_id, exc)
            summary["errored_count"] += 1
            summary["errored_run_ids"].append(run_id)
            try:
                _fail_standalone_content_run(
                    supabase_client, claimed, worker_id=claim_worker,
                    message=f"Content Intelligence worker failed: {exc}",
                )
            except _LostContentClaim:
                logger.info("Content run already completed or reclaimed: %s", run_id)
    return summary


def _process_saved_content_run_batch(
    supabase_client,
    *,
    worker_id: str,
    limit: int,
    lease_seconds: int,
) -> Dict[str, Any]:
    """Claim and process a bounded batch of queued MCP Content Intelligence runs."""

    safe_limit = max(1, min(int(limit or 5), 20))
    safe_lease_seconds = max(60, min(int(lease_seconds or 900), 3600))
    summary = {
        "claimed_count": 0,
        "completed_count": 0,
        "errored_count": 0,
        "skipped_count": 0,
        "completed_run_ids": [],
        "errored_run_ids": [],
    }
    for _ in range(safe_limit):
        claim_worker = f"{worker_id}:{uuid4()}"
        response = supabase_client.rpc("claim_saved_content_run", {
            "p_worker_id": claim_worker, "p_lease_seconds": safe_lease_seconds,
        }).execute()
        claimed = response.data
        if not claimed:
            break
        if not isinstance(claimed, dict) or _content_run_mcp_metadata(claimed).get("worker_id") != claim_worker:
            raise RuntimeError("Saved content claim was not confirmed")
        summary["claimed_count"] += 1
        run_id = claimed.get("id")
        try:
            with _ContentRunLease(supabase_client, "runs", claimed, claim_worker, safe_lease_seconds):
                result = _process_claimed_content_run(
                    supabase_client, claimed, worker_id=claim_worker,
                )
            summary["completed_count"] += 1
            summary["completed_run_ids"].append(result.get("run_id") or run_id)
        except _LostContentClaim:
            summary["skipped_count"] += 1
        except Exception as exc:
            logger.exception("Queued CI run worker failed for run %s: %s", run_id, exc)
            summary["errored_count"] += 1
            summary["errored_run_ids"].append(run_id)
            try:
                _fail_content_run(
                    supabase_client, claimed, worker_id=claim_worker,
                    message=f"Content Intelligence worker failed: {exc}",
                )
            except _LostContentClaim:
                logger.info("Content run already completed or reclaimed: %s", run_id)
    return summary


def _process_content_run_batch(
    supabase_client,
    *,
    worker_id: str,
    limit: int,
    lease_seconds: int,
) -> Dict[str, Any]:
    """Claim and process direct-URL CI runs first, then legacy saved CI reruns."""

    safe_limit = max(1, min(int(limit or 5), 20))
    safe_lease_seconds = max(60, min(int(lease_seconds or 900), 3600))
    _reconcile_credit_settlements(supabase_client)
    standalone = _process_standalone_content_run_batch(
        supabase_client,
        worker_id=worker_id,
        limit=safe_limit,
        lease_seconds=safe_lease_seconds,
    )
    remaining = max(0, safe_limit - int(standalone.get("claimed_count") or 0))
    saved = {
        "claimed_count": 0,
        "completed_count": 0,
        "errored_count": 0,
        "skipped_count": 0,
        "completed_run_ids": [],
        "errored_run_ids": [],
    }
    if remaining:
        saved = _process_saved_content_run_batch(
            supabase_client,
            worker_id=worker_id,
            limit=remaining,
            lease_seconds=safe_lease_seconds,
        )

    return {
        "claimed_count": int(standalone.get("claimed_count") or 0) + int(saved.get("claimed_count") or 0),
        "completed_count": int(standalone.get("completed_count") or 0) + int(saved.get("completed_count") or 0),
        "errored_count": int(standalone.get("errored_count") or 0) + int(saved.get("errored_count") or 0),
        "skipped_count": int(standalone.get("skipped_count") or 0) + int(saved.get("skipped_count") or 0),
        "completed_run_ids": list(standalone.get("completed_run_ids") or []) + list(saved.get("completed_run_ids") or []),
        "errored_run_ids": list(standalone.get("errored_run_ids") or []) + list(saved.get("errored_run_ids") or []),
    }




@app.post("/v1/internal/mcp/visibility/models")
def internal_mcp_list_visibility_models(payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """Return the visibility model catalog and role table for MCP clients.

    Read-only and unbilled; the catalog is global, but the endpoint keeps the
    internal-MCP auth shape so the adapter treats it like every other call.
    """

    _require_internal_mcp_auth(request)
    _require_visibility_action_endpoints_enabled()
    return {"visibility_models": _filtered_visibility_model_catalog()}


@app.post("/v1/internal/mcp/visibility/runs")
def internal_mcp_create_visibility_run(payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """Create a governed AI Visibility run for a validated MCP user."""

    _require_internal_mcp_auth(request)
    _require_visibility_action_endpoints_enabled()
    if not _mcp_text(payload.url).strip():
        raise HTTPException(status_code=400, detail="url is required")
    if not _mcp_text(payload.target_entity).strip():
        raise HTTPException(status_code=400, detail="target_entity is required")
    try:
        body = VisibilityRunCreateRequest(
            url=_mcp_text(payload.url).strip(),
            target_entity=_mcp_text(payload.target_entity).strip(),
            prompts=payload.prompts or [],
            platforms=payload.platforms or [],
            probes=payload.probes or [],
            competitors=payload.competitors or [],
            language=payload.language or "en",
            country=payload.country or "US",
            idempotency_key=payload.idempotency_key,
            models=payload.models,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    supabase_client = _get_supabase_client()
    response = _create_visibility_run_for_user(
        supabase_client,
        _internal_mcp_user_info(payload),
        body,
        request,
        actor_source="mcp",
    )
    return {"visibility_run": _response_model_dict(response)}


@app.post("/v1/internal/mcp/pages/content/serialize")
def internal_mcp_serialize_page_content(payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """Serialize one page into a bounded content view for a validated MCP user."""

    _require_internal_mcp_auth(request)
    _require_toolbox_action_endpoints_enabled()
    if not _mcp_text(payload.url).strip():
        raise HTTPException(status_code=400, detail="url is required")

    supabase_client = _get_supabase_client()
    response = _serialize_page_content_for_user(
        supabase_client,
        _internal_mcp_user_info(payload),
        url=_mcp_text(payload.url).strip(),
        extraction_mode=payload.extraction_mode,
        max_chars=payload.max_chars,
        offset=payload.offset,
        request=request,
        audit_endpoint="internal_mcp_pages_content_serialize",
        actor_source="mcp",
    )
    return {"serialization": response}


@app.post("/v1/internal/mcp/visibility/prompts/suggest")
def internal_mcp_suggest_visibility_prompts(payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """Suggest compact AI Visibility prompts for a validated MCP user."""

    _require_internal_mcp_auth(request)
    _require_toolbox_action_endpoints_enabled()
    if not _mcp_text(payload.url).strip():
        raise HTTPException(status_code=400, detail="url is required")
    if not _mcp_text(payload.brand_name or payload.target_entity).strip():
        raise HTTPException(status_code=400, detail="brand_name is required")

    supabase_client = _get_supabase_client()
    body = ACGeneratePromptsRequest(
        url=_mcp_text(payload.url).strip(),
        brand_name=_mcp_text(payload.brand_name or payload.target_entity).strip(),
        language=payload.language,
        country=payload.country,
    )
    response = _suggest_visibility_prompts_for_user(
        supabase_client,
        _internal_mcp_user_info(payload),
        body,
        request,
        audit_endpoint="internal_mcp_visibility_prompts_suggest",
        actor_source="mcp",
    )
    return {"prompt_suggestion": response}


@app.post("/v1/internal/mcp/content-intelligence/trends/discover")
def internal_mcp_discover_content_trends(payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """Discover compact Content Intelligence trends for a validated MCP user."""

    _require_internal_mcp_auth(request)
    _require_toolbox_action_endpoints_enabled()
    if not _mcp_text(payload.url).strip():
        raise HTTPException(status_code=400, detail="url is required")

    supabase_client = _get_supabase_client()
    response = _discover_content_trends_for_user(
        supabase_client,
        _internal_mcp_user_info(payload),
        url=_mcp_text(payload.url).strip(),
        extraction_mode=payload.extraction_mode,
        language=payload.language,
        country=payload.country,
        request=request,
        audit_endpoint="internal_mcp_content_intelligence_trends_discover",
        actor_source="mcp",
    )
    return {"trend_discovery": response}


@app.post("/v1/internal/mcp/content-intelligence/content/score")
def internal_mcp_score_content(payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """Score compact Content Intelligence content for a validated MCP user."""

    _require_internal_mcp_auth(request)
    _require_toolbox_action_endpoints_enabled()
    if not _mcp_text(payload.url).strip():
        raise HTTPException(status_code=400, detail="url is required")

    supabase_client = _get_supabase_client()
    response = _score_content_for_user(
        supabase_client,
        _internal_mcp_user_info(payload),
        url=_mcp_text(payload.url).strip(),
        extraction_mode=payload.extraction_mode,
        industry=payload.industry,
        trends=payload.trends,
        language=payload.language,
        country=payload.country,
        request=request,
        audit_endpoint="internal_mcp_content_intelligence_content_score",
        actor_source="mcp",
    )
    return {"content_score": response}


@app.post("/v1/internal/mcp/content-intelligence/runs")
def internal_mcp_create_content_run(payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """Queue a direct-URL or saved-test Content Intelligence run for a validated MCP user."""

    _require_internal_mcp_auth(request)
    _require_toolbox_action_endpoints_enabled()
    safe_url = _mcp_text(payload.url).strip()
    safe_test_id = _mcp_text(payload.test_id).strip()
    if bool(safe_url) == bool(safe_test_id):
        raise HTTPException(status_code=400, detail="Send exactly one of url or test_id")

    supabase_client = _get_supabase_client()
    if safe_url:
        try:
            body = ContentRunCreateRequest(
                url=safe_url,
                language=payload.language or "en",
                country=payload.country or "US",
                analysis_depth=payload.analysis_depth or CI_ANALYSIS_DEPTH_FULL,
                idempotency_key=payload.idempotency_key,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        response = _create_standalone_content_run_for_user(
            supabase_client,
            _internal_mcp_user_info(payload),
            body,
            request,
            actor_source="mcp",
        )
        return {"content_run": _response_model_dict(response)}

    response = _create_content_run_for_user(
        supabase_client,
        _internal_mcp_user_info(payload),
        test_id=safe_test_id,
        analysis_depth=payload.analysis_depth,
        idempotency_key=payload.idempotency_key,
        request=request,
        actor_source="mcp",
    )
    return {"content_run": response}


@app.post("/v1/internal/mcp/content-intelligence/runs/list")
def internal_mcp_list_content_runs(payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """List direct-URL Content Intelligence runs for a validated MCP user."""

    _require_internal_mcp_auth(request)
    _require_toolbox_action_endpoints_enabled()
    supabase_client = _get_supabase_client()
    _enforce_profile_not_suspended(supabase_client, payload.user_id, request)
    response = _list_content_runs_for_user(
        supabase_client,
        user_id=payload.user_id,
        status=_mcp_text(payload.status).strip() or None,
        limit=payload.limit or 20,
        starting_after=_mcp_text(payload.starting_after).strip() or None,
    )
    return _response_model_dict(response)


@app.post("/v1/internal/mcp/content-intelligence/runs/{run_id}/status")
def internal_mcp_get_content_run_status(run_id: str, payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """Read one direct-URL Content Intelligence run status for a validated MCP user."""

    _require_internal_mcp_auth(request)
    _require_toolbox_action_endpoints_enabled()
    run_id = _require_uuid(run_id, not_found="Content run not found")
    supabase_client = _get_supabase_client()
    _enforce_profile_not_suspended(supabase_client, payload.user_id, request)
    response = _get_content_run_status_for_user(
        supabase_client,
        user_id=payload.user_id,
        run_id=run_id,
        include_result=bool(payload.include_results),
    )
    return _response_model_dict(response)


@app.post("/v1/internal/mcp/visibility/runs/list")
def internal_mcp_list_visibility_runs(payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """List governed AI Visibility runs for a validated MCP user."""

    _require_internal_mcp_auth(request)
    _require_visibility_action_endpoints_enabled()
    supabase_client = _get_supabase_client()
    _enforce_profile_not_suspended(supabase_client, payload.user_id, request)
    response = _list_visibility_runs_for_user(
        supabase_client,
        user_id=payload.user_id,
        status=_mcp_text(payload.status).strip() or None,
        limit=payload.limit or 20,
        starting_after=_mcp_text(payload.starting_after).strip() or None,
    )
    return _response_model_dict(response)


@app.post("/v1/internal/mcp/visibility/runs/{run_id}/status")
def internal_mcp_get_visibility_run_status(run_id: str, payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """Read one governed AI Visibility run status for a validated MCP user."""

    _require_internal_mcp_auth(request)
    _require_visibility_action_endpoints_enabled()
    run_id = _require_uuid(run_id, not_found="Visibility run not found")
    supabase_client = _get_supabase_client()
    _enforce_profile_not_suspended(supabase_client, payload.user_id, request)
    response = _get_visibility_run_status_for_user(
        supabase_client,
        user_id=payload.user_id,
        run_id=run_id,
        include_probes=bool(payload.include_probes),
        include_results=bool(payload.include_results),
        results_offset=max(0, int(payload.results_offset or 0)),
        results_limit=(
            max(1, min(int(payload.results_limit), 400))
            if payload.results_limit is not None
            else None
        ),
    )
    return _response_model_dict(response)


@app.post("/v1/internal/mcp/visibility/runs/{run_id}/cancel")
def internal_mcp_cancel_visibility_run(run_id: str, payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """Cancel one governed AI Visibility run's queued remainder for a validated MCP user."""

    _require_internal_mcp_auth(request)
    _require_visibility_action_endpoints_enabled()
    run_id = _require_uuid(run_id, not_found="Visibility run not found")
    supabase_client = _get_supabase_client()
    _enforce_profile_not_suspended(supabase_client, payload.user_id, request)
    response = _cancel_visibility_run_for_user(
        supabase_client,
        user_id=payload.user_id,
        run_id=run_id,
    )
    return _response_model_dict(response)


@app.post("/v1/internal/mcp/tests/list")
def internal_mcp_list_tests(payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """List CI/AC tests for a validated MCP user. Internal MCP adapter only."""

    _require_internal_mcp_auth(request)
    supabase_client = _get_supabase_client()
    return _list_saved_tests_for_user(
        supabase_client,
        user_id=payload.user_id,
        request=request,
        limit=payload.limit or 50,
        test_type=payload.test_type,
        brand_name=payload.brand_name,
    )


@app.post("/v1/internal/mcp/reports/by-url")
def internal_mcp_get_reports_by_url(payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """Find owned CI/AC tests by URL and return their latest UI-visible runs."""

    _require_internal_mcp_auth(request)
    supabase_client = _get_supabase_client()
    return _get_reports_by_url_for_user(
        supabase_client,
        user_id=payload.user_id,
        url=_mcp_text(payload.url).strip(),
        request=request,
        test_type=payload.test_type,
        days=payload.days or 90,
        limit=payload.limit or 5,
    )


@app.post("/v1/internal/mcp/tests/{test_id}/results")
def internal_mcp_get_test_results(test_id: str, payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """Return UI-visible recent CI/AC results for a validated MCP user."""

    _require_internal_mcp_auth(request)
    test_id = _require_uuid(test_id, not_found="Test not found")
    safe_limit = max(1, min(int(payload.limit or 5), 5))
    since = datetime.now(timezone.utc) - timedelta(days=30)
    supabase_client = _get_supabase_client()
    _enforce_profile_not_suspended(supabase_client, payload.user_id, request)
    test_resp = (
        supabase_client.table("tests")
        .select("id,name,url,test_type,status,last_run,brand_name,ai_platforms,competitors,language,country,created_at,updated_at")
        .eq("id", test_id)
        .eq("user_id", payload.user_id)
        .single()
        .execute()
    )
    test = test_resp.data or None
    if not test:
        raise HTTPException(status_code=404, detail="Test not found")
    if test.get("test_type") not in HOSTED_MCP_TEST_TYPES:
        raise HTTPException(status_code=403, detail="This test type is not available over MCP")

    run_resp = (
        supabase_client.table("runs")
        .select("id,test_id,status,explanation,url,ca_result,overall_score,overall_band,created_at")
        .eq("test_id", test_id)
        .eq("user_id", payload.user_id)
        .gte("created_at", since.isoformat())
        .order("created_at", desc=True)
        .limit(safe_limit)
        .execute()
    )
    runs = []
    raw_runs = [dict(run) for run in (run_resp.data or [])]
    for idx, run in enumerate(raw_runs):
        previous = raw_runs[idx + 1] if idx + 1 < len(raw_runs) else None
        runs.append(_build_mcp_run_summary(run, test, previous))
    return {"test": test, "runs": runs, "days": 30, "limit": safe_limit}


def _mcp_saved_run_not_found_detail(supabase_client, run_id: str, user_id: str) -> str:
    """Point the caller at the right status tool when the id is a direct-URL run."""

    probes = (
        ("content_runs", "get_sleepwalker_content_run_status"),
        ("visibility_runs", "get_sleepwalker_visibility_run_status"),
    )
    for table, status_tool in probes:
        try:
            resp = (
                supabase_client.table(table)
                .select("id")
                .eq("id", run_id)
                .eq("user_id", user_id)
                .limit(1)
                .execute()
            )
        except Exception:
            continue
        if resp.data:
            return (
                f"Run {run_id} is a direct-URL run, not a saved-test run. "
                f"Read it with {status_tool} instead."
            )
    return "Run not found"


@app.post("/v1/internal/mcp/runs/by-id/{run_id}")
def internal_mcp_get_run_result(run_id: str, payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """Return one full UI-visible CI/AC run result for a validated MCP user."""

    _require_internal_mcp_auth(request)
    run_id = _require_uuid(run_id, not_found="Run not found")
    supabase_client = _get_supabase_client()
    _enforce_profile_not_suspended(supabase_client, payload.user_id, request)

    try:
        run_resp = (
            supabase_client.table("runs")
            .select("id,test_id,status,explanation,url,ca_result,overall_score,overall_band,created_at")
            .eq("id", run_id)
            .eq("user_id", payload.user_id)
            .single()
            .execute()
        )
    except Exception as exc:
        if _mcp_is_not_found_error(exc):
            raise HTTPException(
                status_code=404,
                detail=_mcp_saved_run_not_found_detail(supabase_client, run_id, payload.user_id),
            ) from exc
        raise
    run = run_resp.data or None
    if isinstance(run, list):
        run = run[0] if run else None
    if not run:
        raise HTTPException(
            status_code=404,
            detail=_mcp_saved_run_not_found_detail(supabase_client, run_id, payload.user_id),
        )

    test_resp = (
        supabase_client.table("tests")
        .select("id,name,url,test_type,status,last_run,brand_name,ai_platforms,competitors,language,country,created_at,updated_at")
        .eq("id", run.get("test_id"))
        .eq("user_id", payload.user_id)
        .single()
        .execute()
    )
    test = test_resp.data or None
    if not test:
        raise HTTPException(status_code=404, detail="Test not found")
    if test.get("test_type") not in HOSTED_MCP_TEST_TYPES:
        raise HTTPException(status_code=403, detail="This test type is not available over MCP")

    copied = dict(run)
    copied["ca_result"] = _sanitize_mcp_ca_result(copied.get("ca_result"))
    mcp_view = _build_mcp_view(copied, test)
    public_run = {
        "id": copied.get("id"),
        "test_id": copied.get("test_id"),
        "status": copied.get("status"),
        "explanation": copied.get("explanation"),
        "url": copied.get("url"),
        "overall_score": copied.get("overall_score"),
        "overall_band": copied.get("overall_band"),
        "created_at": copied.get("created_at"),
        "mcp_view": mcp_view,
    }
    return {"test": test, "run": public_run}


@app.post("/v1/internal/mcp/runs/{run_id}/prompt-response")
def internal_mcp_get_prompt_response(run_id: str, payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """Return one capped prompt response for MCP drill-down.

    Serves saved-test runs from their stored ca_result and direct-URL
    visibility runs from probe rows, so large governed runs are readable one
    response at a time instead of only through the full status payload.
    """

    _require_internal_mcp_auth(request)
    run_id = _require_uuid(run_id, not_found="Run not found")
    supabase_client = _get_supabase_client()
    _enforce_profile_not_suspended(supabase_client, payload.user_id, request)
    try:
        run_resp = (
            supabase_client.table("runs")
            .select("id,test_id,status,url,ca_result,created_at")
            .eq("id", run_id)
            .eq("user_id", payload.user_id)
            .single()
            .execute()
        )
    except Exception as exc:
        if _mcp_is_not_found_error(exc):
            direct = _direct_visibility_prompt_response(supabase_client, run_id, payload)
            if direct is not None:
                return direct
            raise HTTPException(
                status_code=404,
                detail=_mcp_saved_run_not_found_detail(supabase_client, run_id, payload.user_id),
            ) from exc
        raise
    run = run_resp.data or None
    if isinstance(run, list):
        run = run[0] if run else None
    if not run:
        direct = _direct_visibility_prompt_response(supabase_client, run_id, payload)
        if direct is not None:
            return direct
        raise HTTPException(
            status_code=404,
            detail=_mcp_saved_run_not_found_detail(supabase_client, run_id, payload.user_id),
        )
    test_resp = (
        supabase_client.table("tests")
        .select("id,name,url,test_type,brand_name,ai_platforms,competitors,language,country,created_at,updated_at")
        .eq("id", run.get("test_id"))
        .eq("user_id", payload.user_id)
        .in_("test_type", list(HOSTED_MCP_TEST_TYPES))
        .single()
        .execute()
    )
    test = test_resp.data or None
    if not test:
        raise HTTPException(status_code=404, detail="Test not found")
    if test.get("test_type") != "ai_citations":
        raise HTTPException(status_code=400, detail="Prompt response drill-down is currently available for ai_citations runs")

    ca_result = _mcp_dict(run.get("ca_result"))
    results = [item for item in (ca_result.get("results") or []) if isinstance(item, dict)]
    run_summary = {
        "id": run.get("id"),
        "test_id": run.get("test_id"),
        "status": run.get("status"),
        "url": run.get("url"),
        "created_at": run.get("created_at"),
    }
    return _prompt_response_payload(results, payload, run=run_summary, test=test)


def _prompt_response_payload(
    results: List[Dict[str, Any]],
    payload: InternalMCPRequest,
    *,
    run: Dict[str, Any],
    test: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Select one result and shape the capped prompt-response payload.

    Shared by saved-test runs (results from stored ca_result) and direct-URL
    visibility runs (results rebuilt from probe rows in ca_result order, so
    result_index means the same thing in both the status view and here).
    """

    selected_index = payload.result_index
    if selected_index is None and payload.platform:
        platform = _mcp_text(payload.platform).strip().lower()
        platform_matches = [idx for idx, item in enumerate(results) if _mcp_text(item.get("platform")).strip().lower() == platform]
        prompt_index = max(0, int(payload.prompt_index or 0))
        if prompt_index < len(platform_matches):
            selected_index = platform_matches[prompt_index]
    if selected_index is None:
        selected_index = max(0, int(payload.prompt_index or 0))
    if selected_index is None or selected_index < 0 or selected_index >= len(results):
        raise HTTPException(
            status_code=404,
            detail=(
                f"Prompt result not found (results available: {len(results)}, "
                f"run status: {_mcp_text(run.get('status') or 'unknown')})"
            ),
        )

    item = results[selected_index]
    text_slice = _mcp_slice_text(
        item.get("response_text"),
        offset=max(0, int(payload.offset or 0)),
        max_chars=max(1, min(int(payload.max_chars or 12000), 25000)),
    )
    response: Dict[str, Any] = {}
    if test is not None:
        response["test"] = test
    response.update({
        "run": run,
        "result_index": selected_index,
        "platform": _mcp_text(item.get("platform") or "unknown"),
        "prompt": _mcp_text(item.get("prompt")),
        "mentioned": bool(item.get("mentioned") or _mcp_mention_types(item)),
        "mention_types": _mcp_mention_types(item),
        "body_mentions": _mcp_dict(item.get("body_mentions")),
        "citation_mentions": _mcp_dict(item.get("citation_mentions")),
        "competitor_mentions": _mcp_dict(item.get("competitor_mentions")),
        **text_slice,
    })
    if item.get("model"):
        response["model"] = item.get("model")
    search_trace = normalize_search_trace(item.get("search_trace"))
    if payload.include_citations is not False:
        response["citations"] = _mcp_string_list(item.get("citations"))
    else:
        response["citation_count"] = len(_mcp_string_list(item.get("citations")))
        search_trace = without_source_lists(search_trace)
    # None means the answer has no recorded trace: it failed, or it was
    # stored before Sleepwalker recorded searches.
    response["search_trace"] = search_trace
    return response


def _direct_visibility_prompt_response(
    supabase_client,
    run_id: str,
    payload: InternalMCPRequest,
) -> Optional[Dict[str, Any]]:
    """Serve one capped prompt response from a direct-URL visibility run.

    Returns None when run_id is not one of the caller's visibility runs so
    the saved-test 404 path can handle content runs and unknown ids. Results
    are rebuilt from probe rows in the exact order the status endpoint's
    ca_result uses, keeping result_index stable across both tools.
    """

    try:
        run_resp = (
            supabase_client.table("visibility_runs")
            .select("*")
            .eq("id", run_id)
            .eq("user_id", payload.user_id)
            .single()
            .execute()
        )
    except Exception:
        return None
    run = run_resp.data if isinstance(run_resp.data, dict) else None
    if isinstance(run_resp.data, list):
        run = run_resp.data[0] if run_resp.data else None
    if not run:
        return None

    probes_resp = (
        supabase_client.table("visibility_probes")
        .select("*")
        .eq("run_id", run_id)
        .eq("user_id", payload.user_id)
        .execute()
    )
    results_resp = (
        supabase_client.table("visibility_probe_results")
        .select("*")
        .eq("run_id", run_id)
        .eq("user_id", payload.user_id)
        .execute()
    )
    merged = _merge_visibility_result_probe_metadata(
        _as_rows(probes_resp.data),
        _as_rows(results_resp.data),
    )
    rows = sorted(merged, key=_visibility_result_sort_key)
    results = [_visibility_result_to_ac_result(row) for row in rows]
    run_summary = {
        "id": run.get("id"),
        "status": run.get("status"),
        "url": run.get("url"),
        "target_entity": run.get("target_entity"),
        "created_at": run.get("created_at"),
    }
    return _prompt_response_payload(results, payload, run=run_summary, test=None)


@app.post("/v1/internal/mcp/recommendations/consistent")
def internal_mcp_get_consistent_recommendations(payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """Return recurring CI recommendations/gaps across recent runs for content planning."""

    _require_internal_mcp_auth(request)
    test_id = str(payload.test_id or "").strip()
    if not test_id:
        raise HTTPException(status_code=400, detail="test_id is required")
    safe_runs = max(1, min(int(payload.limit or 5), 10))
    min_frequency = max(1, min(int(payload.min_frequency or 2), safe_runs))
    supabase_client = _get_supabase_client()
    _enforce_profile_not_suspended(supabase_client, payload.user_id, request)
    test_resp = (
        supabase_client.table("tests")
        .select("id,name,url,test_type,status,last_run,language,country,created_at,updated_at")
        .eq("id", test_id)
        .eq("user_id", payload.user_id)
        .single()
        .execute()
    )
    test = test_resp.data or None
    if not test:
        raise HTTPException(status_code=404, detail="Test not found")
    if test.get("test_type") != "content_intelligence":
        raise HTTPException(status_code=400, detail="Consistent recommendations are currently available for content_intelligence tests")

    run_resp = (
        supabase_client.table("runs")
        .select("id,test_id,status,url,ca_result,overall_score,overall_band,created_at")
        .eq("test_id", test_id)
        .eq("user_id", payload.user_id)
        .order("created_at", desc=True)
        .limit(safe_runs)
        .execute()
    )
    runs = [dict(run) for run in (run_resp.data or [])]
    groups: Dict[str, Dict[str, Any]] = {}
    for run in runs:
        ca_result = _mcp_dict(run.get("ca_result"))
        scores = _mcp_dict(ca_result.get("scores"))
        trend_scores = [item for item in (scores.get("trend_scores") or []) if isinstance(item, dict)]
        for trend in trend_scores:
            topic = _mcp_text(trend.get("topic"))
            recommendation = _mcp_text(trend.get("recommendation") or trend.get("action") or trend.get("suggested_action"))
            key = _mcp_normalize_group_key(trend.get("canonical_id") or topic or recommendation)
            if not key:
                continue
            group = groups.setdefault(key, {"key": key, "topic": topic, "recommendations": [], "run_ids": set(), "scores": [], "first_seen": run.get("created_at"), "last_seen": run.get("created_at")})
            if recommendation:
                group["recommendations"].append(recommendation)
            group["run_ids"].add(run.get("id"))
            group["scores"].append({"coverage": trend.get("coverage_score"), "relevance": trend.get("relevance_score")})
            group["last_seen"] = max(group["last_seen"] or "", run.get("created_at") or "")
            group["first_seen"] = min(group["first_seen"] or run.get("created_at") or "", run.get("created_at") or "")
        for recommendation in _mcp_string_list(scores.get("top_recommendations")):
            key = _mcp_normalize_group_key(recommendation)
            if not key:
                continue
            group = groups.setdefault(key, {"key": key, "topic": recommendation, "recommendations": [], "run_ids": set(), "scores": [], "first_seen": run.get("created_at"), "last_seen": run.get("created_at")})
            group["recommendations"].append(recommendation)
            group["run_ids"].add(run.get("id"))

    repeated = []
    for group in groups.values():
        frequency = len(group["run_ids"])
        if frequency < min_frequency:
            continue
        scores = group.get("scores") or []
        coverage = [float(item["coverage"]) for item in scores if item.get("coverage") is not None]
        relevance = [float(item["relevance"]) for item in scores if item.get("relevance") is not None]
        recommendations = _mcp_string_list(group.get("recommendations"))
        repeated.append({
            "key": group["key"],
            "topic": group.get("topic"),
            "frequency": frequency,
            "run_ids": sorted(group["run_ids"]),
            "latest_recommendation": recommendations[0] if recommendations else None,
            "recommendations": recommendations[:5],
            "first_seen": group.get("first_seen"),
            "last_seen": group.get("last_seen"),
            "average_coverage": round(sum(coverage) / len(coverage), 2) if coverage else None,
            "average_relevance": round(sum(relevance) / len(relevance), 2) if relevance else None,
        })
    repeated.sort(key=lambda item: (item["frequency"], item.get("average_relevance") or 0), reverse=True)
    enough_history = len(runs) >= min_frequency
    if not enough_history:
        message = f"Only {len(runs)} run{'s' if len(runs) != 1 else ''} available. At least {min_frequency} runs are needed to detect recurring recommendations."
    elif not repeated:
        message = f"No recommendations repeated across at least {min_frequency} runs."
    else:
        message = f"Found {len(repeated)} recurring recommendation{'s' if len(repeated) != 1 else ''} across {len(runs)} runs."
    return {
        "test": test,
        "runs_analyzed": len(runs),
        "min_frequency": min_frequency,
        "enough_history": enough_history,
        "message": message,
        "consistent_recommendations": repeated,
    }


@app.post("/v1/internal/mcp/runs/summaries")
def internal_mcp_get_summaries(payload: InternalMCPRequest, request: Request) -> Dict[str, Any]:
    """Return compact CI/AC run summaries for agent scan-then-drill workflows."""

    _require_internal_mcp_auth(request)
    safe_days = max(1, min(int(payload.days or 30), 30))
    safe_limit = max(1, min(int(payload.limit or 50), 100))
    since = datetime.now(timezone.utc) - timedelta(days=safe_days)
    test_id = str(payload.test_id or "").strip() or None
    test_type = _mcp_text(payload.test_type).strip() or None
    if test_type and test_type not in HOSTED_MCP_TEST_TYPES:
        raise HTTPException(status_code=400, detail="test_type must be content_intelligence or ai_citations")
    brand_name = _mcp_text(payload.brand_name).strip().lower() or None
    supabase_client = _get_supabase_client()
    _enforce_profile_not_suspended(supabase_client, payload.user_id, request)

    tests_query = (
        supabase_client.table("tests")
        .select("id,name,url,test_type,brand_name,ai_platforms,competitors,language,country")
        .eq("user_id", payload.user_id)
        .in_("test_type", list(HOSTED_MCP_TEST_TYPES))
    )
    if test_id:
        tests_query = tests_query.eq("id", test_id)
    if test_type:
        tests_query = tests_query.eq("test_type", test_type)
    tests_resp = tests_query.execute()
    tests = tests_resp.data or []
    if isinstance(tests, dict):
        tests = [tests]
    if brand_name:
        tests = [test for test in tests if _mcp_text(test.get("brand_name")).strip().lower() == brand_name]
    test_by_id = {test.get("id"): test for test in tests if test.get("id")}
    if not test_by_id:
        if test_id:
            raise HTTPException(status_code=404, detail="Test not found")
        return {"days": safe_days, "limit": safe_limit, "test_id": test_id, "summaries": [], "excluded_test_types": ["technical_monitoring"]}

    candidate_limit = max(safe_limit * 2, safe_limit + len(test_by_id))
    candidate_limit = min(max(candidate_limit, 25), 200)
    runs_resp = (
        supabase_client.table("runs")
        .select("id,test_id,status,explanation,url,ca_result,overall_score,overall_band,created_at")
        .eq("user_id", payload.user_id)
        .in_("test_id", list(test_by_id.keys()))
        .order("created_at", desc=True)
        .limit(candidate_limit)
        .execute()
    )
    candidates = [dict(run) for run in (runs_resp.data or [])]
    visible_runs = [run for run in candidates if _mcp_text(run.get("created_at")) >= since.isoformat()][:safe_limit]
    summaries = []
    for run in visible_runs:
        test = test_by_id.get(run.get("test_id")) or {}
        previous = None
        for candidate in candidates:
            if candidate.get("test_id") == run.get("test_id") and _mcp_text(candidate.get("created_at")) < _mcp_text(run.get("created_at")):
                previous = candidate
                break
        summaries.append(_build_mcp_run_summary(run, test, previous))
    return {"days": safe_days, "limit": safe_limit, "test_id": test_id, "summaries": summaries, "excluded_test_types": ["technical_monitoring"]}


def _public_mcp_token_row(row: Dict[str, Any]) -> Dict[str, Any]:
    """Return token metadata that is safe for logged-in users to see."""

    return {
        "id": row.get("id"),
        "name": row.get("name"),
        "token_prefix": row.get("token_prefix"),
        "scopes": row.get("scopes") or [],
        "status": row.get("status"),
        "created_at": row.get("created_at"),
        "last_used_at": row.get("last_used_at"),
        "expires_at": row.get("expires_at"),
        "revoked_at": row.get("revoked_at"),
    }


def _normalize_mcp_token_create_scopes(scopes: Optional[List[str]]) -> List[str]:
    normalized = list(normalize_scopes(scopes or DEFAULT_MCP_SCOPES))
    unsupported = [scope for scope in normalized if scope not in SUPPORTED_MCP_SCOPES]
    if unsupported:
        raise HTTPException(
            status_code=400,
            detail={
                "reason": "unsupported_mcp_scope",
                "unsupported_scopes": unsupported,
                "supported_scopes": list(SUPPORTED_MCP_SCOPES),
            },
        )
    write_scopes = [scope for scope in normalized if scope in MCP_WRITE_SCOPES]
    if write_scopes and not ENABLE_MCP_WRITE_TOKEN_SCOPES:
        raise HTTPException(
            status_code=400,
            detail={
                "reason": "mcp_write_tokens_disabled",
                "unsupported_scopes": write_scopes,
                "supported_scopes": list(DEFAULT_MCP_SCOPES),
            },
        )
    return normalized


def _public_api_key_row(row: Dict[str, Any]) -> Dict[str, Any]:
    """Return API key metadata safe for dashboard/API responses."""

    return {
        "id": row.get("id"),
        "name": row.get("name"),
        "key_prefix": row.get("key_prefix"),
        "scopes": row.get("scopes") or [],
        "status": row.get("status"),
        "created_at": row.get("created_at"),
        "last_used_at": row.get("last_used_at"),
        "expires_at": row.get("expires_at"),
        "revoked_at": row.get("revoked_at"),
    }


def _normalize_api_key_create_scopes(scopes: Optional[List[str]]) -> List[str]:
    # No scopes, or an empty list, creates a read-only key. Action scopes are
    # granted only when the caller names them.
    normalized = list(normalize_api_scopes(scopes))
    unsupported = [scope for scope in normalized if scope not in SUPPORTED_API_SCOPES]
    if unsupported:
        raise HTTPException(
            status_code=400,
            detail={
                "reason": "unsupported_api_scope",
                "unsupported_scopes": unsupported,
                "supported_scopes": list(SUPPORTED_API_SCOPES),
            },
        )
    write_scopes = [scope for scope in normalized if scope in API_WRITE_SCOPES]
    if write_scopes and not ENABLE_API_KEY_WRITE_SCOPES:
        raise HTTPException(
            status_code=400,
            detail={
                "reason": "api_write_keys_disabled",
                "unsupported_scopes": write_scopes,
                "supported_scopes": list(API_READ_SCOPES),
            },
        )
    return normalized


@app.get("/v1/api/keys", response_model=APIKeyListResponse)
def list_api_keys(request: Request) -> APIKeyListResponse:
    """List public API key metadata for the authenticated user."""

    user_info = _require_supabase_user_auth(request)
    user_id = user_info.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Supabase user authentication required")

    supabase_client = _get_supabase_client()
    _enforce_profile_not_suspended(supabase_client, user_id, request)
    resp = (
        supabase_client.table("api_keys")
        .select("id,name,key_prefix,scopes,status,created_at,last_used_at,expires_at,revoked_at")
        .eq("user_id", user_id)
        .eq("status", "active")
        .order("created_at", desc=True)
        .execute()
    )
    return APIKeyListResponse(keys=[_public_api_key_row(row) for row in (resp.data or [])])


@app.post("/v1/api/keys", response_model=APIKeyCreateResponse)
def create_api_key(payload: APIKeyCreateRequest, request: Request) -> APIKeyCreateResponse:
    """Create a scoped public API key. The raw key is returned once and not stored."""

    user_info = _require_supabase_user_auth(request)
    user_id = user_info.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Supabase user authentication required")

    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="API key name is required")

    supabase_client = _get_supabase_client()
    _enforce_profile_not_suspended(supabase_client, user_id, request)

    raw_key = generate_api_key()
    row = {
        "user_id": user_id,
        "name": name,
        "key_prefix": api_key_display_prefix(raw_key),
        "key_hash": hash_api_key(raw_key),
        "scopes": _normalize_api_key_create_scopes(payload.scopes),
        "expires_at": payload.expires_at,
    }
    resp = supabase_client.table("api_keys").insert(row).execute()
    inserted = resp.data[0] if isinstance(resp.data, list) and resp.data else (resp.data or row)
    return APIKeyCreateResponse(key=raw_key, key_record=_public_api_key_row(inserted))


@app.post("/v1/api/keys/{key_id}/revoke", response_model=APIKeyListResponse)
def revoke_api_key(key_id: str, request: Request) -> APIKeyListResponse:
    """Revoke one public API key owned by the authenticated user."""

    user_info = _require_supabase_user_auth(request)
    user_id = user_info.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Supabase user authentication required")
    key_id = _require_uuid(key_id, not_found="API key not found")

    supabase_client = _get_supabase_client()
    _enforce_profile_not_suspended(supabase_client, user_id, request)
    now_iso = datetime.now(timezone.utc).isoformat()
    resp = (
        supabase_client.table("api_keys")
        .update({"status": "revoked", "revoked_at": now_iso})
        .eq("id", key_id)
        .eq("user_id", user_id)
        .execute()
    )
    rows = resp.data or []
    if isinstance(rows, list) and not rows:
        raise HTTPException(status_code=404, detail="API key not found")
    if isinstance(rows, dict) and not rows.get("id"):
        raise HTTPException(status_code=404, detail="API key not found")
    return APIKeyListResponse(keys=[_public_api_key_row(row) for row in (rows if isinstance(rows, list) else [rows])])


@app.get("/v1/mcp/tokens", response_model=MCPTokenListResponse)
def list_mcp_tokens(request: Request) -> MCPTokenListResponse:
    """List MCP token metadata for the authenticated user."""

    user_info = _require_supabase_user_auth(request)
    user_id = user_info.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Supabase user authentication required")

    supabase_client = _get_supabase_client()
    _enforce_profile_not_suspended(supabase_client, user_id, request)
    resp = (
        supabase_client.table("mcp_tokens")
        .select("id,name,token_prefix,scopes,status,created_at,last_used_at,expires_at,revoked_at")
        .eq("user_id", user_id)
        .eq("status", "active")
        .order("created_at", desc=True)
        .execute()
    )
    return MCPTokenListResponse(tokens=[_public_mcp_token_row(row) for row in (resp.data or [])])


@app.post("/v1/mcp/tokens", response_model=MCPTokenCreateResponse)
def create_mcp_token(payload: MCPTokenCreateRequest, request: Request) -> MCPTokenCreateResponse:
    """Create a scoped MCP token. The raw token is returned once and not stored."""

    user_info = _require_supabase_user_auth(request)
    user_id = user_info.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Supabase user authentication required")

    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Token name is required")

    supabase_client = _get_supabase_client()
    _enforce_profile_not_suspended(supabase_client, user_id, request)

    raw_token = generate_mcp_token()
    row = {
        "user_id": user_id,
        "name": name,
        "token_prefix": token_display_prefix(raw_token),
        "token_hash": hash_mcp_token(raw_token),
        "scopes": _normalize_mcp_token_create_scopes(payload.scopes),
        "expires_at": payload.expires_at,
    }
    resp = supabase_client.table("mcp_tokens").insert(row).execute()
    inserted = resp.data[0] if isinstance(resp.data, list) and resp.data else (resp.data or row)
    return MCPTokenCreateResponse(token=raw_token, token_record=_public_mcp_token_row(inserted))


@app.post("/v1/mcp/tokens/{token_id}/revoke", response_model=MCPTokenListResponse)
def revoke_mcp_token(token_id: str, request: Request) -> MCPTokenListResponse:
    """Revoke one MCP token owned by the authenticated user."""

    user_info = _require_supabase_user_auth(request)
    user_id = user_info.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Supabase user authentication required")
    token_id = _require_uuid(token_id, not_found="MCP token not found")

    supabase_client = _get_supabase_client()
    _enforce_profile_not_suspended(supabase_client, user_id, request)
    now_iso = datetime.now(timezone.utc).isoformat()
    resp = (
        supabase_client.table("mcp_tokens")
        .update({"status": "revoked", "revoked_at": now_iso})
        .eq("id", token_id)
        .eq("user_id", user_id)
        .execute()
    )
    rows = resp.data or []
    if isinstance(rows, list) and not rows:
        raise HTTPException(status_code=404, detail="MCP token not found")
    if isinstance(rows, dict) and not rows.get("id"):
        raise HTTPException(status_code=404, detail="MCP token not found")
    return MCPTokenListResponse(tokens=[_public_mcp_token_row(row) for row in (rows if isinstance(rows, list) else [rows])])


@app.post("/v1/ac/generate-prompts")
def ac_generate_prompts(body: ACGeneratePromptsRequest, request: Request):
    """Generate suggested search prompts for an AI Citations test.

    Extracts the page content, serializes it, then asks an LLM to produce
    5 realistic user prompts that might surface the brand in AI answers.

    Requires a real Supabase user JWT. This path performs page extraction and
    LLM prompt generation, so it must not be public even if global engine auth
    is accidentally disabled.
    """

    user_info = _require_supabase_user_auth(request)
    supabase_client = _get_supabase_client()
    result = _suggest_visibility_prompts_for_user(
        supabase_client,
        user_info,
        body,
        request,
        audit_endpoint="ac_generate_prompts",
        actor_source="dashboard",
    )
    # Keep the dashboard endpoint focused on the existing UX contract. The
    # helper also returns billing/payload metadata for MCP/API consumers.
    return {
        "url": result.get("url"),
        "brand_name": result.get("brand_name"),
        "prompts": result.get("prompts", []),
        "model": result.get("model"),
        **{
            key: value
            for key, value in result.items()
            if key
            in {
                "blocked",
                "blocked_status",
                "blocked_message",
                "prompt_generation_issue",
                "issue_kind",
                "issue_title",
                "issue_message",
            }
        },
    }


# --- Provider Health (account-wide AI provider status) ---
# In-process cache shared across requests on the same worker. Polling clients
# hit this endpoint every ~60s, so without a cache we'd issue a fresh Supabase
# query per page-load per user. TTL matches the polling cadence.
_PROVIDER_HEALTH_CACHE_TTL_SECONDS = 60
_PROVIDER_HEALTH_PROBE_PAGE_SIZE = 1000
_PROVIDER_HEALTH_PROBE_LIMIT_PER_PLATFORM = (
    _PROVIDER_HEALTH_RUNS_PER_PLATFORM * DEFAULT_ACTION_LIMITS.max_probes
)
_provider_health_cache: Dict[str, Any] = {"computed_at": 0.0, "payload": None}
_provider_health_cache_lock = threading.Lock()


def _empty_provider_health_payload() -> Dict[str, Any]:
    """Fallback payload when Supabase is unconfigured or query fails.

    Returns 'unknown' for every platform so the UI degrades to no-signal
    rather than raising a 500. Status endpoints should never break the app.
    """
    providers = {
        p: {
            "status": "unknown",
            "error_rate": None,
            "sample_size": 0,
            "runs_considered": 0,
            "last_seen_at": None,
        }
        for p in _PROVIDER_PLATFORMS
    }
    return {
        "providers": providers,
        "computed_at": datetime.now(timezone.utc).isoformat(),
    }


def _load_recent_provider_health_probes(
    supabase_client,
    *,
    cutoff_iso: str,
) -> List[Dict[str, Any]]:
    """Load enough terminal probes to cover five maximum-size runs per platform."""

    rows: List[Dict[str, Any]] = []
    for platform in _PROVIDER_PLATFORMS:
        for offset in range(
            0,
            _PROVIDER_HEALTH_PROBE_LIMIT_PER_PLATFORM,
            _PROVIDER_HEALTH_PROBE_PAGE_SIZE,
        ):
            page_end = (
                min(
                    offset + _PROVIDER_HEALTH_PROBE_PAGE_SIZE,
                    _PROVIDER_HEALTH_PROBE_LIMIT_PER_PLATFORM,
                )
                - 1
            )
            resp = (
                supabase_client.table("visibility_probes")
                .select("run_id,completed_at,user_id,platform,status")
                .eq("platform", platform)
                .in_("status", list(_PROVIDER_HEALTH_TERMINAL_PROBE_STATUSES))
                .gte("completed_at", cutoff_iso)
                .order("completed_at", desc=True)
                .range(offset, page_end)
                .execute()
            )
            page = [row for row in (resp.data or []) if isinstance(row, dict)]
            rows.extend(page)
            if len(page) < (page_end - offset + 1):
                break
    return rows


@app.get("/api/provider_health")
def provider_health() -> Dict[str, Any]:
    """Return account-wide AI provider status derived from recent runs.

    Public endpoint (no auth): provider uptime is not personal data and
    the response is shared across every user. 60s in-process cache.

    See sleepwalker.provider_health for the threshold logic.
    """
    import time

    now_monotonic = time.monotonic()
    with _provider_health_cache_lock:
        cached_at = _provider_health_cache.get("computed_at", 0.0)
        cached_payload = _provider_health_cache.get("payload")
        if cached_payload is not None and (now_monotonic - cached_at) < _PROVIDER_HEALTH_CACHE_TTL_SECONDS:
            return cached_payload

    # Cache miss: recompute. If Supabase isn't configured (e.g. local dev
    # without service-role key) return the empty payload so the frontend
    # still gets a well-shaped response.
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        payload = _empty_provider_health_payload()
        with _provider_health_cache_lock:
            _provider_health_cache["computed_at"] = now_monotonic
            _provider_health_cache["payload"] = payload
        return payload

    try:
        client = _get_supabase_client()
        # Fetch runs with ca_result from the last 24h. We over-fetch slightly
        # (200 rows) and let compute_provider_health pick the per-platform
        # last-5. Account-wide, 24h is rarely more than this on any plan.
        cutoff_iso = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
        resp = (
            client.table("runs")
            .select("created_at, ca_result, user_id")
            .gte("created_at", cutoff_iso)
            .not_.is_("ca_result", "null")
            .order("created_at", desc=True)
            .limit(200)
            .execute()
        )
        rows = resp.data or []
        visibility_probes: List[Dict[str, Any]] = []
        try:
            visibility_probes = _load_recent_provider_health_probes(
                client,
                cutoff_iso=cutoff_iso,
            )
        except Exception as probe_exc:
            # Keep legacy health available if the infrastructure source has a
            # transient read failure. The public endpoint must remain advisory.
            logger.warning(
                "provider_health: could not load visibility probes: %s",
                probe_exc,
            )
        excluded_user_ids: set[str] = set()
        try:
            suspended_resp = (
                client.table("profiles")
                .select("id")
                .not_.is_("suspended_at", "null")
                .execute()
            )
            excluded_user_ids.update(
                str(row.get("id")).lower() for row in _as_rows(suspended_resp.data) if row.get("id")
            )
        except Exception as profile_exc:
            logger.warning("provider_health: could not load suspended users: %s", profile_exc)
        rows = [row for row in rows if str(row.get("user_id") or "").lower() not in excluded_user_ids]
        visibility_probes = [
            row
            for row in visibility_probes
            if str(row.get("user_id") or "").lower() not in excluded_user_ids
        ]
        providers = compute_provider_health(
            rows,
            visibility_probes=visibility_probes,
        )
        payload = {
            "providers": providers,
            "computed_at": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as e:
        # Never let a status endpoint 500: log and serve an empty payload.
        logger.warning("provider_health: query failed, serving empty payload: %s", e)
        payload = _empty_provider_health_payload()

    with _provider_health_cache_lock:
        _provider_health_cache["computed_at"] = now_monotonic
        _provider_health_cache["payload"] = payload
    return payload


class SchedulerTickResponse(BaseModel):
    """Response from scheduler tick endpoint."""
    tests_checked: int
    tests_run: int
    results: List[Dict[str, Any]]


def _storable_arguments(args: tuple, kwargs: Dict[str, Any], name: str) -> tuple:
    """Make the payload argument storable, whether it is passed by position or by name."""

    if args:
        return (storable_json(args[0]),) + tuple(args[1:]), kwargs
    if name in kwargs:
        return args, {**kwargs, name: storable_json(kwargs[name])}
    return args, kwargs


class _StorableTable:
    """Query builder whose insert, update and upsert payloads are made storable."""

    def __init__(self, builder: Any) -> None:
        self._builder = builder

    def insert(self, *args: Any, **kwargs: Any) -> Any:
        args, kwargs = _storable_arguments(args, kwargs, "json")
        return self._builder.insert(*args, **kwargs)

    def update(self, *args: Any, **kwargs: Any) -> Any:
        args, kwargs = _storable_arguments(args, kwargs, "json")
        return self._builder.update(*args, **kwargs)

    def upsert(self, *args: Any, **kwargs: Any) -> Any:
        args, kwargs = _storable_arguments(args, kwargs, "json")
        return self._builder.upsert(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._builder, name)


class _StorableSupabaseClient:
    """Supabase client that makes every value it writes storable.

    AI answers, citations and error messages come from outside. A NUL or a
    lone surrogate in them makes Postgres or the request encoding fail, which
    used to re-run a paid probe or lose a saved-test run (see
    sleepwalker/storable.py). Reads and every other attribute pass through.
    """

    def __init__(self, client: Any) -> None:
        self._client = client

    def table(self, *args: Any, **kwargs: Any) -> _StorableTable:
        return _StorableTable(self._client.table(*args, **kwargs))

    def from_(self, *args: Any, **kwargs: Any) -> _StorableTable:
        return _StorableTable(self._client.from_(*args, **kwargs))

    def rpc(self, fn: str, *args: Any, **kwargs: Any) -> Any:
        args, kwargs = _storable_arguments(args, kwargs, "params")
        return self._client.rpc(fn, *args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


def _get_supabase_client():
    """Get Supabase client with service role key (bypasses RLS)."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        raise HTTPException(
            status_code=500,
            detail="Supabase is not configured: SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY required"
        )

    try:
        from supabase import create_client
        return _StorableSupabaseClient(create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY))
    except Exception as e:
        logger.exception("Failed to create Supabase client: %s", e)
        raise HTTPException(status_code=500, detail="Failed to connect to database")


def _usage_credit_text(value: Any) -> str:
    try:
        return str(Decimal(str(value or "0")).quantize(Decimal("0.01")))
    except Exception:
        return "0.00"


def _settled_usage_credit_units(row: Dict[str, Any]) -> Decimal:
    if row.get("status") != "settled":
        return Decimal("0.00")
    metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    amount = metadata.get("settled_credits")
    if amount is None:
        amount = row.get("credit_units") or "0"
    value = Decimal(str(amount))
    if not value.is_finite() or value < 0:
        raise ValueError("Invalid settled credit amount")
    return value


def _active_credit_grant_rows(rows: List[Dict[str, Any]], now_dt: datetime) -> List[Dict[str, Any]]:
    active: List[Dict[str, Any]] = []
    for row in rows:
        try:
            remaining = Decimal(str(row.get("remaining_credit_units") or "0"))
        except Exception:
            continue
        if remaining <= 0:
            continue
        expiry_value = row.get("expires_at")
        expires_at = _parse_credit_expiry(expiry_value)
        if expiry_value and expires_at is None:
            continue
        if expires_at is not None and expires_at <= now_dt:
            continue
        active.append(row)
    return active


def _get_usage_summary_for_user(
    supabase_client,
    *,
    user_id: str,
    request: Optional[Request] = None,
    recent_limit: int = 20,
) -> Dict[str, Any]:
    """Return a compact read-only view of credit balance and usage telemetry."""

    _enforce_profile_not_suspended(supabase_client, user_id, request)
    safe_limit = max(1, min(int(recent_limit or 20), 100))
    now_dt = datetime.now(timezone.utc)

    try:
        credit_grants_resp = (
            supabase_client.table("credit_grants")
            .select(
                "id,source,credit_units,remaining_credit_units,expires_at,created_at"
            )
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .limit(100)
            .execute()
        )
        credit_ledger_resp = (
            supabase_client.table("credit_ledger")
            .select(
                "id,created_at,action_name,entry_type,credit_units,status,run_id,reservation_id"
            )
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .limit(safe_limit)
            .execute()
        )
        usage_events_resp = (
            supabase_client.table("usage_events")
            .select(
                "id,created_at,source,actor_type,action_name,resource_type,resource_id,"
                "event_type,raw_units,credit_units,provider,platform,model,"
                "prompt_count,probe_count,status,metadata"
            )
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .limit(safe_limit)
            .execute()
        )
        since = (now_dt - timedelta(days=29)).replace(hour=0, minute=0, second=0, microsecond=0)
        aggregate_resp = supabase_client.rpc("get_usage_credit_summary", {
            "p_user_id": user_id, "p_since": since.isoformat(),
        }).execute()
        aggregates = aggregate_resp.data
        if not isinstance(aggregates, dict) or "used_credit_units" not in aggregates:
            raise ValueError("Usage aggregate response is unavailable")
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to read usage summary for user %s: %s", user_id, exc)
        raise HTTPException(status_code=503, detail="Usage storage is unavailable") from exc

    grant_rows = _as_rows(credit_grants_resp.data)
    active_grants = _active_credit_grant_rows(grant_rows, now_dt)
    available_credits = _get_available_credit_units(supabase_client, user_id, now=now_dt)
    used_credits = Decimal(str(aggregates["used_credit_units"]))

    return {
        "profile": {
            "user_id": user_id,
        },
        "credits": {
            "available_credit_units": _usage_credit_text(available_credits),
            "used_credit_units": _usage_credit_text(used_credits),
            "active_grant_count": len(active_grants),
            "active_grants": [
                {
                    "id": row.get("id"),
                    "source": row.get("source"),
                    "credit_units": _usage_credit_text(row.get("credit_units")),
                    "remaining_credit_units": _usage_credit_text(row.get("remaining_credit_units")),
                    "expires_at": row.get("expires_at"),
                    "created_at": row.get("created_at"),
                }
                for row in active_grants[:safe_limit]
            ],
        },
        "usage_period": {
            "since": aggregates["since"],
            "timezone": aggregates["timezone"],
            "daily_usage": aggregates["daily_usage"],
        },
        "recent_credit_ledger": [
            {
                "id": row.get("id"),
                "created_at": row.get("created_at"),
                "action_name": row.get("action_name"),
                "entry_type": row.get("entry_type"),
                "credit_units": _usage_credit_text(row.get("credit_units")),
                "status": row.get("status"),
                "run_id": row.get("run_id"),
                "reservation_id": row.get("reservation_id"),
            }
            for row in _as_rows(credit_ledger_resp.data)
        ],
        "recent_usage_events": [
            {
                "id": row.get("id"),
                "created_at": row.get("created_at"),
                "source": row.get("source"),
                "actor_type": row.get("actor_type"),
                "action_name": row.get("action_name"),
                "resource_type": row.get("resource_type"),
                "resource_id": row.get("resource_id"),
                "event_type": row.get("event_type"),
                "raw_units": row.get("raw_units"),
                "credit_units": _usage_credit_text(row.get("credit_units")),
                "settled_credit_units": _usage_credit_text(_settled_usage_credit_units(row)),
                "provider": row.get("provider"),
                "platform": row.get("platform"),
                "model": row.get("model"),
                "prompt_count": row.get("prompt_count"),
                "probe_count": row.get("probe_count"),
                "status": row.get("status"),
            }
            for row in _as_rows(usage_events_resp.data)
        ],
        "billing_state": {
            "credit_metering": "usage_meter",
            "read_endpoint_metered": False,
            "notes": [
                _credit_enforcement_note(),
                "Read-only usage calls are not charged.",
            ],
        },
    }


def _credit_enforcement_note() -> str:
    """Describe this instance's credit enforcement for the usage response."""

    if ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT and ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT:
        return "Credits meter usage, and work the balance cannot cover is refused."
    if ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT or ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT:
        return (
            "Credits meter usage. AI Visibility runs and some other actions are refused "
            "for a low balance; this instance runs the rest without a balance check."
        )
    return (
        "Credits meter usage. Only AI Visibility runs are refused for a low balance; "
        "this instance runs other actions without a balance check."
    )


def _usage_month(now: Optional[datetime] = None) -> str:
    """Calendar month label passed to complete_scheduled_test_claim.

    The database ignores it; the argument stays for a stable RPC signature.
    """

    current = now or datetime.now(timezone.utc)
    return f"{current.year}-{current.month:02d}"


def _persist_scheduled_run(supabase_client, test, run_record):
    claim = test.get("_schedule_claim")
    if not claim:
        raise RuntimeError("Scheduled work requires a database claim")
    billing_context = test.get("_schedule_billing")
    target = (billing_context["estimated_credits"]
              if billing_context and _scheduled_run_result_is_billable(run_record["status"])
              else Decimal("0"))
    ca_result = dict(run_record.get("ca_result") or {})
    ca_result["mcp"] = {
        "source": "scheduler", "action": "scheduled_test.run",
        "billing": _one_off_billing_metadata_from_context(
            billing_context, estimated_credits=billing_context["estimated_credits"] if billing_context else Decimal("0"),
            status="pending"),
    }
    response = supabase_client.rpc("complete_scheduled_test_claim", {
        "p_test_id": test["id"], "p_claim_token": claim,
        "p_run": {**run_record, "ca_result": ca_result},
        "p_usage_month": _usage_month(), "p_settled_credits": _credit_number(target),
    }).execute()
    payload = response.data
    if not isinstance(payload, dict) or not isinstance(payload.get("already_completed"), bool):
        raise RuntimeError("Scheduled completion was not confirmed")
    return not payload["already_completed"]


def _run_scheduled_ci_test(
    supabase_client,
    test: Dict[str, Any],
    test_id: str,
    user_id: str,
    url: str,
    referer_hdr: Optional[str],
    now_iso: str,
) -> Dict[str, Any]:
    """Run a Content Intelligence pipeline for a scheduled test."""

    ca_result: Dict[str, Any] = {}
    overall_score: Optional[int] = None
    overall_band: Optional[str] = None
    status = "fail"
    explanation = ""

    # Extract i18n params (default to English/US)
    i18n_language = test.get("language") or "en"
    i18n_country = test.get("country") or "US"

    # Fetch previous run for sequential comparison
    prev_ca_result = _fetch_previous_ca_result(supabase_client, test_id)
    prev_scores = (prev_ca_result or {}).get("scores") if prev_ca_result else None

    # Content Intelligence extracts statically (no browser), so there is no
    # Chromium to gate and no OOM/leak surface on this path.
    try:
        result = process_url(
            url,
            {"rulesets": []},
            True,
            ssr_profile="viewsource",
            resource_policy="full",
            extraction_mode="ssr_only",
            allow_browser=False,
            csr_timeout_ms=40000,
            csr_wait_ms=800,
            handshake=True,
            test_id=test_id,
            run_dir=_build_run_dir(url, test_id),
            referer=referer_hdr,
        )
    except Exception as e:
        logger.exception("Scheduled CI extraction %s failed: %s", test_id, e)
        explanation = f"CI pipeline failed: {e}"
        result = None

    # Post-extraction processing (no browser needed)
    if result is not None:
        analysis = _run_ci_analysis_from_extraction(
            url=url,
            extraction=result.get("ssr") or {},
            prev_scores=prev_scores,
            prev_ca_result=prev_ca_result,
            language=i18n_language,
            country=i18n_country,
            analysis_depth=CI_ANALYSIS_DEPTH_SCORE,
            include_delta=True,
            log_context=f"Scheduled CI test {test_id}",
        )
        ca_result = analysis.get("ca_result") or {}
        overall_score = analysis.get("overall_score")
        overall_band = analysis.get("overall_band")
        status = analysis.get("status") or status
        explanation = analysis.get("explanation") or explanation

    committed = _persist_scheduled_run(supabase_client, test, {
        "status": status, "explanation": explanation, "url": url,
        "ca_result": ca_result, "overall_score": overall_score, "overall_band": overall_band,
    })

    logger.info("Scheduled CI test %s completed: score=%s band=%s",
                test_id, overall_score, overall_band)

    # Send notifications when the score drops below the selected alert band.
    # Never fire on first run (no baseline to compare against), including
    # the first run after an extraction-engine switch, whose score movement
    # is caused by the engine change, not the page content.
    alert_threshold = test.get("alert_threshold")
    baseline_reset = bool(((ca_result or {}).get("delta") or {}).get("baseline_reset"))
    is_first_run = prev_ca_result is None or baseline_reset
    should_notify = committed and _ci_score_crossed_alert_threshold(alert_threshold, overall_score, is_first_run)

    if should_notify:
        try:
            profile_resp = supabase_client.table("profiles").select(
                "email, notify_email"
            ).eq("id", user_id).single().execute()
            user_profile = profile_resp.data or {}

            notif_result = notify_test_result(
                user_profile=user_profile,
                test=test,
                status=status,
                explanation=explanation,
            )
            if notif_result.get("email_sent"):
                logger.info(
                    "CI email notification sent for test %s", test_id,
                )
        except Exception as e:
            logger.error("Failed to send CI notifications for test %s: %s", test_id, e)

    return {
        "test_id": test_id,
        "status": status,
        "overall_score": overall_score,
        "overall_band": overall_band,
    }


def _run_scheduled_ac_test(
    supabase_client, test: Dict[str, Any],
    test_id: str, user_id: str, url: str,
    now_iso: str,
) -> Dict[str, Any]:
    """Run a scheduled AI Citations test."""

    # The same cleaned lists the action limit check counted.
    prompts = _managed_prompt_list(test.get("prompts"))
    brand_name = test.get("brand_name") or ""
    ai_platforms = test.get("ai_platforms") or "perplexity"  # Default to perplexity
    competitors = _managed_competitor_list(test.get("competitors"))
    # Extract i18n params (default to English/US)
    i18n_language = test.get("language") or "en"
    i18n_country = test.get("country") or "US"

    if not prompts or not brand_name:
        logger.warning("Scheduled AC test %s missing prompts or brand_name, skipping", test_id)
        return {"test_id": test_id, "status": "skipped", "reason": "missing_prompts_or_brand"}

    # Fetch previous mention rate BEFORE running (for alert comparison)
    previous_rate = _fetch_previous_ac_mention_rate(supabase_client, test_id)

    result = _execute_ac_run(
        url=url, brand_name=brand_name, prompts=prompts, test_id=test_id,
        platform=ai_platforms, competitors=competitors,
        language=i18n_language, country=i18n_country,
        models=_sanitize_test_ai_models(test.get("ai_models"), test_id),
    )

    # Extract current mention rate from result
    ca_result = result.get("ca_result") or {}
    ac_results = [item for item in (ca_result.get("results") or []) if isinstance(item, dict)]
    if ac_results:
        ca_result["summary"] = _ac_summary_with_rollup(ac_results, competitors)
    summary = ca_result.get("summary") or {}
    current_rate = summary.get("mention_rate")
    # If the run was 100% errored (no successful prompts) we don't actually know
    # the rate. Treat as None so alert plumbing skips the comparison instead of
    # interpreting "0 successful" as "0% mention rate" and firing a false drop alert.
    if (summary.get("total_prompts", 0) or 0) == 0 and (summary.get("errored_count", 0) or 0) > 0:
        current_rate = None
    status = result["status"]
    explanation = result["explanation"]
    overall_score, overall_band = _derive_ac_rollup(ca_result)

    # Persist
    run_record = {
        "test_id": test_id,
        "user_id": user_id,
        "status": status,
        "explanation": explanation,
        "url": result["url"],
        "ca_result": ca_result if ca_result else None,
        "overall_score": overall_score,
        "overall_band": overall_band,
    }
    committed = _persist_scheduled_run(supabase_client, test, run_record)

    logger.info("Scheduled AC test %s completed: status=%s rate=%s prev_rate=%s",
                test_id, status, current_rate, previous_rate)

    # Send notifications when mention rate drops by the alert threshold.
    # Never fires on first run (previous_rate is None).
    alert_threshold = test.get("alert_threshold")
    should_notify = committed and _ac_drop_crossed_alert_threshold(alert_threshold, previous_rate, current_rate)

    if should_notify:
        drop = (previous_rate or 0) - (current_rate or 0)
        drop_explanation = (
            f"AI visibility dropped by {drop:.0f} percentage points "
            f"(from {previous_rate:.0f}% to {current_rate:.0f}%)."
        )
        # Use current rate as the status label (e.g., "40%")
        current_rate_label = f"{current_rate:.0f}%"
        try:
            profile_resp = supabase_client.table("profiles").select(
                "email, notify_email"
            ).eq("id", user_id).single().execute()
            user_profile = profile_resp.data or {}

            notif_result = notify_test_result(
                user_profile=user_profile,
                test=test,
                status=current_rate_label,  # Use percentage as status label
                explanation=drop_explanation,
            )
            if notif_result.get("email_sent"):
                logger.info(
                    "AC email notification sent for test %s", test_id,
                )
        except Exception as e:
            logger.error("Failed to send AC notifications for test %s: %s", test_id, e)

    return {"test_id": test_id, "status": status}


def _record_scheduled_limit_failure(
    supabase_client,
    test: Dict[str, Any],
    url: str,
    problem: Dict[str, Any],
) -> Dict[str, Any]:
    """Record a failed scheduled run for a saved test over the action limits.

    Nothing is reserved and no provider is called. The claim starts without
    billing and completes with a failed run whose explanation says which
    limit the test breaks, so the scheduler moves on to the next test.
    """

    test_id = test["id"]
    logger.warning(
        "Scheduled test %s for user %s is over the action limits: %s",
        test_id, test.get("user_id"), ", ".join(problem.get("errors") or []),
    )
    started = supabase_client.rpc("start_scheduled_test_claim", {
        "p_test_id": test_id, "p_claim_token": test.get("_schedule_claim"),
    }).execute().data
    if not isinstance(started, dict) or started.get("started") is not True:
        raise RuntimeError("Scheduled claim did not start")
    test["_schedule_billing"] = None
    _persist_scheduled_run(supabase_client, test, {
        "status": "fail",
        "explanation": problem["message"],
        "url": url,
        "ca_result": {},
        "overall_score": None,
        "overall_band": None,
    })
    return {
        "test_id": test_id,
        "status": "fail",
        "reason": problem["reason"],
        "errors": list(problem.get("errors") or []),
    }


def _run_scheduled_test(supabase_client, test: Dict[str, Any]) -> Dict[str, Any]:
    """Run a single scheduled test and update the database."""
    test_id = test["id"]
    user_id = test["user_id"]
    url = test["url"]
    test_type = test.get("test_type")
    if test_type not in {"content_intelligence", "ai_citations"}:
        return {"test_id": test_id, "status": "skipped", "reason": "unsupported_test_type"}
    if test_type == "ai_citations" and (not _managed_prompt_list(test.get("prompts")) or not test.get("brand_name")):
        return {"test_id": test_id, "status": "skipped", "reason": "missing_prompts_or_brand"}

    logger.info("Running scheduled %s test %s for user %s: %s",
                test_type, test_id, user_id, url)

    now_iso = datetime.now(timezone.utc).isoformat()

    try:
        _enforce_profile_not_suspended(supabase_client, user_id)
    except HTTPException as exc:
        if exc.status_code != 403:
            return {"test_id": test_id, "status": "skipped", "reason": "account_status_unavailable"}
        logger.warning("Skipping scheduled test %s for suspended user %s", test_id, user_id)
        try:
            supabase_client.table("tests").update({
                "schedule": None,
                "status": "denied",
                "updated_at": now_iso,
            }).eq("id", test_id).execute()
        except Exception as update_exc:
            logger.error("Failed to disable suspended user's scheduled test %s: %s", test_id, update_exc)
        return {"test_id": test_id, "status": "skipped", "reason": "user_suspended"}

    try:
        url = _normalize_url(url)
        test["url"] = url
    except HTTPException as exc:
        logger.warning("Skipping scheduled test %s with unsafe URL: %s", test_id, url)
        _audit_security_event(
            supabase_client,
            "unsafe_scheduled_url_disabled",
            severity="critical",
            user_id=user_id,
            test_id=test_id,
            url=url,
            reason=str(exc.detail),
            metadata={"test_type": test_type},
        )
        try:
            supabase_client.table("tests").update({
                "schedule": None,
                "status": "denied",
                "updated_at": now_iso,
            }).eq("id", test_id).execute()
        except Exception as update_exc:
            logger.error("Failed to disable unsafe scheduled test %s: %s", test_id, update_exc)
        return {"test_id": test_id, "status": "skipped", "reason": "unsafe_url", "detail": exc.detail}

    # A test over the action limits never reaches credits or providers: the
    # user sees a failed run that says why, and the next occurrence checks again.
    limit_problem = _saved_test_limit_problem(test)
    if limit_problem:
        return _record_scheduled_limit_failure(supabase_client, test, url, limit_problem)

    billing_context: Optional[Dict[str, Any]] = None
    if test_type in {"content_intelligence", "ai_citations"}:
        scheduler_user_info = {
            "user_id": user_id,
            "actor_type": "scheduler",
            "actor_id": f"scheduler:{test_id}",
            "schedule_claim": test.get("_schedule_claim"),
        }
        try:
            if not ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT:
                available_credits = _get_available_credit_units(supabase_client, user_id)
                if available_credits <= 0:
                    logger.info("Scheduled test %s skipped because user %s has no credits", test_id, user_id)
                    return {
                        "test_id": test_id,
                        "status": "skipped",
                        "reason": "insufficient_credits",
                        "available_credits": _credit_number(available_credits),
                    }

            billing_context = _reserve_managed_run_credits(
                supabase_client,
                scheduler_user_info,
                test=test,
                test_type=test_type,
                actor_source="scheduler",
            )
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, dict) else {}
            if exc.status_code == 402:
                logger.info("Scheduled test %s skipped because user %s has insufficient credits", test_id, user_id)
                return {
                    "test_id": test_id,
                    "status": "skipped",
                    "reason": "insufficient_credits",
                    "required_credits": detail.get("required_credits"),
                    "available_credits": detail.get("available_credits"),
                }
            if exc.status_code == 503:
                logger.warning("Scheduled test %s skipped because credit storage is unavailable: %s", test_id, exc.detail)
                return {
                    "test_id": test_id,
                    "status": "skipped",
                    "reason": "credit_storage_unavailable",
                }
            if exc.status_code == 400 and detail.get("reason") == "empty_billable_work":
                logger.info("Scheduled test %s skipped because no billable work is configured", test_id)
                return {
                    "test_id": test_id,
                    "status": "skipped",
                    "reason": "empty_billable_work",
                }
            raise
        except Exception as exc:
            logger.warning("Scheduled test %s skipped because credit reservation failed: %s", test_id, exc)
            return {
                "test_id": test_id,
                "status": "skipped",
                "reason": "credit_storage_unavailable",
            }

    if not billing_context:
        started = supabase_client.rpc("start_scheduled_test_claim", {
            "p_test_id": test_id, "p_claim_token": test.get("_schedule_claim"),
        }).execute().data
        if not isinstance(started, dict) or started.get("started") is not True:
            raise RuntimeError("Scheduled claim did not start")
    test["_schedule_billing"] = billing_context

    referer_hdr = _get_referer_header()

    # --- Content Intelligence branch ---
    if test_type == "content_intelligence":
        result = _run_scheduled_ci_test(
            supabase_client, test, test_id, user_id, url,
            referer_hdr, now_iso,
        )

    # --- AI Citations branch ---
    if test_type == "ai_citations":
        result = _run_scheduled_ac_test(
            supabase_client, test, test_id, user_id, url, now_iso,
        )
    return _finalize_one_off_action_billing(
        supabase_client, result, billing_context,
        billable=_scheduled_run_result_is_billable(result.get("status")),
        reason="scheduled_run_completed",
    )




# Current CI extraction still creates temporary run artifacts.
_RUN_DIR_RETENTION_DAYS = int(os.environ.get("RUN_DIR_RETENTION_DAYS", "7"))


def _cleanup_old_run_dirs() -> None:
    """Remove run artifact directories older than the retention period.

    CI comparisons read from the database. Extraction directories older than
    _RUN_DIR_RETENTION_DAYS are deleted to prevent unbounded disk growth.
    """
    import shutil
    from pathlib import Path

    base_path = Path(_run_output_base())
    if not base_path.exists():
        return

    cutoff = datetime.now(timezone.utc) - timedelta(days=_RUN_DIR_RETENTION_DAYS)
    removed = 0

    # Walk the tenant/host/run_dir structure: run dirs are 3 levels deep
    for tenant_dir in base_path.iterdir():
        if not tenant_dir.is_dir():
            continue
        for host_dir in tenant_dir.iterdir():
            if not host_dir.is_dir():
                continue
            for run_dir in host_dir.iterdir():
                if not run_dir.is_dir():
                    continue
                # Run dir names start with YYYYMMDD_HHMMSS
                dir_name = run_dir.name
                try:
                    ts_str = dir_name[:15]  # "20240115_143022"
                    dir_time = datetime.strptime(ts_str, "%Y%m%d_%H%M%S").replace(
                        tzinfo=timezone.utc
                    )
                    if dir_time < cutoff:
                        shutil.rmtree(run_dir, ignore_errors=True)
                        removed += 1
                except (ValueError, IndexError):
                    continue  # Skip dirs with unexpected naming

    if removed:
        logger.info("Disk cleanup: removed %d run directories older than %d days",
                     removed, _RUN_DIR_RETENTION_DAYS)


@app.post("/v1/scheduler/tick", response_model=SchedulerTickResponse)
def scheduler_tick(request: Request) -> SchedulerTickResponse:
    """Process scheduled tests that are due to run.

    Call it every 10 minutes from any scheduler (cron, a systemd timer, a
    container loop). It claims tests with schedule='daily' or 'weekly' that
    are due, runs them, and updates the database.

    Authentication: requires the SCHEDULER_SECRET value in the
    x-scheduler-secret header.
    """

    # Authenticate scheduler request
    auth_header = request.headers.get("x-scheduler-secret", "")
    if not SCHEDULER_SECRET:
        raise HTTPException(status_code=500, detail="Scheduler not configured: SCHEDULER_SECRET required")
    if not _secret_matches(auth_header, SCHEDULER_SECRET):
        raise HTTPException(status_code=401, detail="Invalid scheduler secret")

    # Local admission limit only. SQL owns each scheduled occurrence across instances.
    if not _scheduler_tick_lock.acquire(blocking=False):
        logger.info("Scheduler tick skipped: a previous tick is still running")
        return SchedulerTickResponse(tests_checked=0, tests_run=0, results=[])
    try:
        return _scheduler_tick_locked()
    finally:
        _scheduler_tick_lock.release()


def _scheduler_tick_locked() -> SchedulerTickResponse:
    """Body of scheduler_tick; runs while holding _scheduler_tick_lock."""
    logger.info("Scheduler tick started")

    supabase_client = _get_supabase_client()

    _reconcile_credit_settlements(supabase_client)
    results = []
    # Claim just before execution so queued work does not age inside a serial batch.
    for _ in range(SCHEDULER_BATCH_SIZE):
        try:
            test = supabase_client.rpc("claim_due_scheduled_test", {}).execute().data
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Schedule claim storage is unavailable") from exc
        if test is None:
            break
        if not isinstance(test, dict) or not test.get("_schedule_claim"):
            raise HTTPException(status_code=503, detail="Schedule claim was not confirmed")
        try:
            result = _run_scheduled_test(supabase_client, test)
        except Exception as e:
            logger.exception("Failed to run scheduled test %s: %s", test.get("id"), e)
            result = {
                "test_id": test.get("id"),
                "status": "error", "reason": "scheduled_work_interrupted",
            }
        results.append(result)
        try:
            supabase_client.rpc("finish_scheduled_test_claim", {
                "p_test_id": test["id"], "p_claim_token": test["_schedule_claim"],
                "p_reason": result.get("reason") or result.get("status"),
            }).execute()
        except Exception:
            # A retained active claim prevents buying the same work again.
            logger.exception("Scheduled claim remains held for review: %s", test["id"])

    # Best-effort disk cleanup of old run artifact directories
    try:
        _cleanup_old_run_dirs()
    except Exception as e:
        logger.warning("Disk cleanup failed (non-fatal): %s", e)

    _maybe_prune_audit_events(supabase_client)

    return SchedulerTickResponse(
        tests_checked=len(results),
        tests_run=len(results),
        results=results
    )


# Time of the last audit prune attempt in this process (monotonic seconds).
_last_audit_prune_at: Optional[float] = None
_audit_prune_lock = threading.Lock()
_AUDIT_PRUNE_INTERVAL_SECONDS = 24 * 60 * 60


def _maybe_prune_audit_events(supabase_client) -> None:
    """Delete API and MCP audit rows past AUDIT_RETENTION_DAYS, at most once a day.

    Best effort: a failure is logged and the next attempt waits for the next
    day, so a broken prune never blocks or slows scheduled work.
    """

    global _last_audit_prune_at
    if AUDIT_RETENTION_DAYS <= 0:
        return
    now = time.monotonic()
    with _audit_prune_lock:
        if (
            _last_audit_prune_at is not None
            and now - _last_audit_prune_at < _AUDIT_PRUNE_INTERVAL_SECONDS
        ):
            return
        _last_audit_prune_at = now
    try:
        response = supabase_client.rpc(
            "prune_audit_events",
            {"p_keep_days": AUDIT_RETENTION_DAYS},
        ).execute()
        logger.info(
            "Audit pruning removed %s rows older than %d days",
            response.data,
            AUDIT_RETENTION_DAYS,
        )
    except Exception as exc:
        logger.warning("Audit pruning failed (non-fatal): %s", exc)
