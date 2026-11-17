#!/usr/bin/env python3
"""Sleepwalker MCP server.

Security model:
- MCP streamable HTTP transport at /mcp
- Authorization: Bearer sw_mcp_live_... required on every MCP request
- tokens are per-user, hashed in Supabase, scoped, revocable, and auditable
- tools expose Content Intelligence and AI Visibility only
- tool work runs in the engine, reached through its internal routes with the
  shared ENGINE_INTERNAL_MCP_SECRET
"""

from __future__ import annotations

import logging
import os
import base64
import functools
import hashlib
import hmac
import html
import json
import re
import secrets
import uuid
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Annotated, Any, AsyncIterator, Optional
from urllib.parse import parse_qs, parse_qsl, quote, urlencode, unquote, urlsplit, urlunsplit

import anyio
import requests
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from mcp.server import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field
from starlette.middleware.base import BaseHTTPMiddleware

from secret_policy import optional_strong_secret, require_strong_secret
from sleepwalker.actions import VISIBILITY_PLATFORM_ALIASES
from mcp_security import (
    DEFAULT_MCP_SCOPES,
    MCP_ACTION_SCOPES,
    MCP_CONTENT_RUNS_CREATE_SCOPE,
    MCP_CONTENT_SCORE_SCOPE,
    MCP_CONTENT_TRENDS_DISCOVER_SCOPE,
    MCP_PAGES_CONTENT_SERIALIZE_SCOPE,
    MCP_RUNS_WRITE_SCOPE,
    MCP_VISIBILITY_PROMPTS_SUGGEST_SCOPE,
    MCP_VISIBILITY_RUNS_CREATE_SCOPE,
    MCP_WRITE_SCOPES,
    McpAuthError,
    McpTokenRecord,
    generate_mcp_token,
    hash_mcp_token,
    is_plausible_mcp_token,
    mcp_scope_grants,
    normalize_scopes,
    record_mcp_audit_event,
    token_display_prefix,
    validate_mcp_token,
)


load_dotenv(dotenv_path=".env")


logger = logging.getLogger("sleepwalker-mcp")
logging.basicConfig(level=logging.INFO)


def _harden_dependency_logging() -> None:
    """Keep token-hash-bearing dependency request URLs out of MCP logs."""

    # Supabase-py uses httpx/httpcore and may log full REST URLs at INFO. MCP
    # token validation queries by token_hash, and other lookups carry user ids,
    # so those URLs stay out of routine logs. Warnings and errors stay visible.
    for logger_name in ("httpx", "httpcore"):
        logging.getLogger(logger_name).setLevel(logging.WARNING)


_harden_dependency_logging()

HOSTED_MCP_TEST_TYPES = {"content_intelligence", "ai_citations"}
MCP_VISIBILITY_POLL_STATUSES = {"queued", "running", "partially_queued"}
MCP_VISIBILITY_TERMINAL_STATUSES = {"completed", "failed", "cancelled", "partially_completed"}
MCP_CONTENT_POLL_STATUSES = {"queued", "running"}
MCP_CONTENT_TERMINAL_STATUSES = {"completed", "failed", "cancelled"}
MCP_POLL_AFTER_SECONDS = 15
MCP_TEST_TYPE_ALIASES = {
    "content intelligence": "content_intelligence",
    "content_intelligence": "content_intelligence",
    "content-intelligence": "content_intelligence",
    "ci": "content_intelligence",
    "content": "content_intelligence",
    "ai citations": "ai_citations",
    "ai_citations": "ai_citations",
    "ai-citations": "ai_citations",
    "ai visibility": "ai_citations",
    "visibility": "ai_citations",
    "citations": "ai_citations",
    "ac": "ai_citations",
}
MCP_STATUS_ALIASES = {
    "pending": "queued",
    "queue": "queued",
    "queued": "queued",
    "in progress": "running",
    "processing": "running",
    "active": "running",
    "running": "running",
    "done": "completed",
    "complete": "completed",
    "completed": "completed",
    "finished": "completed",
    "success": "completed",
    "successful": "completed",
    "partial": "partially_completed",
    "partially complete": "partially_completed",
    "partially completed": "partially_completed",
    "partially_completed": "partially_completed",
    "cancelled": "cancelled",
    "canceled": "cancelled",
    "failed": "failed",
    "failure": "failed",
    "error": "failed",
    "errored": "failed",
}
MCP_ANALYSIS_DEPTH_ALIASES = {
    "score": "score",
    "score only": "score",
    "quick": "score",
    "compact": "score",
    "light": "score",
    "lite": "score",
    "summary": "score",
    "full": "full",
    "full report": "full",
    "complete": "full",
    "complete report": "full",
    "deep": "full",
    "detailed": "full",
}
MCP_EXTRACTION_MODE_ALIASES = {
    "ssr": "ssr",
    "default": "ssr",
    "fast": "ssr",
    "standard": "ssr",
    "csr": "csr",
    "browser": "csr",
    "rendered": "csr",
    "javascript": "csr",
    "js": "csr",
    "full": "full",
    "complete": "full",
    "deep": "full",
}

McpLanguage = Annotated[
    str,
    Field(description="Language for analysis and generated text. Use ISO language codes such as en, nl, de, or et."),
]
McpCountry = Annotated[
    str,
    Field(description="Market context for analysis. Use ISO country codes such as US, NL, DE, or EE."),
]
McpIdempotencyKey = Annotated[
    Optional[str],
    Field(description="Optional stable key for retries. Reusing it helps avoid duplicate queued runs."),
]
McpUrl = Annotated[str, Field(description="Public page URL to analyze.")]
McpSearchUrl = Annotated[str, Field(description="URL to search for in saved tests and reports.")]
McpOptionalUrl = Annotated[
    Optional[str],
    Field(description="Public URL for a new direct Content Intelligence run. Send either url or test_id, not both."),
]
McpTestId = Annotated[str, Field(description="Saved test ID.")]
McpOptionalTestId = Annotated[
    Optional[str],
    Field(description="Existing saved Content Intelligence test to rerun. Send either test_id or url, not both."),
]
McpTestIdFilter = Annotated[Optional[str], Field(description="Optional saved test ID filter.")]
McpRunId = Annotated[str, Field(description="Sleepwalker run ID returned by a create or list tool.")]
McpLimit = Annotated[int, Field(description="Maximum number of items to return.")]
McpStartingAfter = Annotated[
    Optional[str],
    Field(description="Pagination cursor: pass the previous page's next_starting_after to fetch the next page."),
]
McpStatus = Annotated[
    Optional[str],
    Field(description="Optional status filter. Common values are queued, running, completed, failed, and cancelled."),
]
McpTestType = Annotated[
    Optional[str],
    Field(description="Optional report type filter. Use content_intelligence or ai_visibility."),
]
McpBrandName = Annotated[Optional[str], Field(description="Optional brand or entity filter.")]
McpRequiredBrandName = Annotated[str, Field(description="Brand or entity the prompts should track.")]
McpExtractionMode = Annotated[
    str,
    Field(description="How Sleepwalker retrieves page content. These actions read the page as a fast static fetch (the same content an AI crawler sees); leave the default. Other values are accepted for compatibility but are treated as the static fetch."),
]
McpMaxChars = Annotated[int, Field(description="Maximum number of characters to return.")]
McpOffset = Annotated[int, Field(description="Character offset for paginating long content.")]
McpIncludeResult = Annotated[
    bool,
    Field(description="Include the full result payload. Prefer false while polling queued or running work."),
]
McpIncludeResults = Annotated[
    bool,
    Field(description="Include full AI responses and citations. Prefer false while polling queued or running work."),
]
McpResultsOffset = Annotated[
    int,
    Field(description="With include_results, skip this many results (paging for large runs)."),
]
McpResultsLimit = Annotated[
    Optional[int],
    Field(description="With include_results, return at most this many results. Omit for all. Use with results_offset to page large runs; results_total in ca_result reports the full count."),
]
McpIncludeProbes = Annotated[bool, Field(description="Include probe-level progress for an AI Visibility run.")]
McpTargetEntity = Annotated[
    str,
    Field(description="Brand, product, person, or organization to track in AI answers."),
]
McpPrompts = Annotated[Optional[list[str]], Field(description="Questions to ask across selected AI platforms.")]
McpPlatforms = Annotated[
    Optional[list[str]],
    Field(description="AI platforms to query. Use perplexity, openai or ChatGPT, grok or xAI, and gemini."),
]
class McpProbeInput(BaseModel):
    """One explicit AI Visibility probe: a prompt on a platform, optionally pinned to a model."""

    prompt: str = Field(description="Prompt to execute on the platform.")
    platform: str = Field(description="Platform slug or label: perplexity, openai/ChatGPT, grok/xAI, gemini.")
    model: Optional[str] = Field(
        None,
        description="Pin the AI model for this probe: a model id from list_sleepwalker_visibility_models, or a role keyword: latest (current flagship), prior (previous generation), default. Omit for the platform default. Every model, including a default, uses its own number of credits per probe; read credits_per_probe from list_sleepwalker_visibility_models.",
    )
    language: Optional[str] = Field(None, description="ISO language code; defaults to the run-level language.")
    country: Optional[str] = Field(None, description="ISO country code; defaults to the run-level country.")
    target_entity: Optional[str] = Field(None, description="Overrides the run-level target entity for this probe.")


McpProbes = Annotated[
    Optional[list[McpProbeInput]],
    Field(description="Explicit probe list. Use when prompts, models, or locales differ per platform; otherwise use prompts x platforms, optionally with the models map."),
]
McpModels = Annotated[
    Optional[dict[str, str]],
    Field(description="Per-platform model overrides for matrix mode, e.g. {\"openai\": \"latest\", \"gemini\": \"gemini-4-argon\"}. Values are model ids from list_sleepwalker_visibility_models or the keywords latest / prior / default. Platforms not listed run their default model, which uses its own number of credits per probe; read every model's exact credits_per_probe from list_sleepwalker_visibility_models."),
]
McpCompetitors = Annotated[Optional[list[str]], Field(description="Optional competing brands or entities to track alongside the target.")]
McpAnalysisDepth = Annotated[
    str,
    Field(description="Use score for a faster scoring run or full for the complete Content Intelligence result."),
]
McpIndustry = Annotated[Optional[str], Field(description="Optional industry context for Content Intelligence scoring.")]
McpTrends = Annotated[Optional[list[dict[str, Any]]], Field(description="Optional trends from discover_sleepwalker_content_trends.")]
McpResultIndex = Annotated[Optional[int], Field(description="Index in the flattened AI Visibility result list.")]
McpPlatform = Annotated[Optional[str], Field(description="Platform filter when selecting a response by platform and prompt index.")]
McpPromptIndex = Annotated[int, Field(description="Prompt position within the selected platform.")]
McpIncludeCitations = Annotated[bool, Field(description="Include citation details when available.")]
McpDays = Annotated[int, Field(description="Lookback window in days.")]
McpRuns = Annotated[int, Field(description="Number of recent runs to compare.")]
McpMinFrequency = Annotated[
    int,
    Field(description="Minimum number of appearances required for a recommendation to count as recurring."),
]
MCP_RATE_LIMIT_PER_HOUR = int(os.environ.get("MCP_RATE_LIMIT_PER_HOUR", "60"))
# Status polls follow the server's own polling guidance (10-30s, up to 360/hour
# per active run), so they get their own budget instead of consuming the main
# one. The default absorbs three concurrent runs polled at the fastest cadence.
MCP_STATUS_RATE_LIMIT_PER_HOUR = int(os.environ.get("MCP_STATUS_RATE_LIMIT_PER_HOUR", "1200"))
MCP_STATUS_POLL_TOOLS = frozenset({
    "get_sleepwalker_content_run_status",
    "get_sleepwalker_visibility_run_status",
})
SUPABASE_URL = (os.environ.get("SUPABASE_URL") or "").strip()
SUPABASE_ANON_KEY = (os.environ.get("SUPABASE_ANON_KEY") or "").strip()
SUPABASE_SERVICE_ROLE_KEY = (os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
ENGINE_INTERNAL_BASE_URL = (os.environ.get("ENGINE_INTERNAL_BASE_URL") or "http://localhost:8000").strip().rstrip("/")
# Required and strong: whoever holds it can act as any user on the engine's
# internal MCP routes. A missing or weak value stops the server at startup.
ENGINE_INTERNAL_MCP_SECRET = require_strong_secret("ENGINE_INTERNAL_MCP_SECRET")
ENGINE_INTERNAL_TIMEOUT_SECONDS = int(os.environ.get("ENGINE_INTERNAL_TIMEOUT_SECONDS", "180"))
_current_mcp_token: ContextVar[Optional[McpTokenRecord]] = ContextVar("current_mcp_token", default=None)

MCP_PUBLIC_BASE_URL = (os.environ.get("MCP_PUBLIC_BASE_URL") or "http://localhost:8002").strip().rstrip("/")
MCP_RESOURCE_URL = (os.environ.get("MCP_RESOURCE_URL") or f"{MCP_PUBLIC_BASE_URL}/mcp").strip().rstrip("/")
MCP_OAUTH_ISSUER_URL = (os.environ.get("MCP_OAUTH_ISSUER_URL") or MCP_PUBLIC_BASE_URL).strip().rstrip("/")
MCP_OAUTH_CLIENT_ID = (os.environ.get("MCP_OAUTH_CLIENT_ID") or "sleepwalker-local").strip()
MCP_OAUTH_CLIENT_DISPLAY_NAME = (os.environ.get("MCP_OAUTH_CLIENT_DISPLAY_NAME") or "").strip()
# Optional; a value that is set must be strong (checked at startup).
MCP_OAUTH_CLIENT_SECRET = optional_strong_secret("MCP_OAUTH_CLIENT_SECRET") or ""
MCP_OAUTH_CODE_STORE = (os.environ.get("MCP_OAUTH_CODE_STORE") or "database").strip().lower()
MCP_OAUTH_CODE_TTL_SECONDS = int(os.environ.get("MCP_OAUTH_CODE_TTL_SECONDS", "300"))
MCP_OAUTH_ACCESS_TOKEN_TTL_SECONDS = int(os.environ.get("MCP_OAUTH_ACCESS_TOKEN_TTL_SECONDS", str(30 * 24 * 60 * 60)))
MCP_OAUTH_CIMD_METADATA_MAX_BYTES = int(os.environ.get("MCP_OAUTH_CIMD_METADATA_MAX_BYTES", "32768"))
MCP_OAUTH_CIMD_PREAUTH_LIMIT_PER_MINUTE = int(os.environ.get("MCP_OAUTH_CIMD_PREAUTH_LIMIT_PER_MINUTE", "30"))
MCP_OAUTH_ALLOW_PUBLIC_CLIENT = (os.environ.get("MCP_OAUTH_ALLOW_PUBLIC_CLIENT") or "false").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
MCP_OAUTH_ALLOW_TOKEN_PASTE = (os.environ.get("MCP_OAUTH_ALLOW_TOKEN_PASTE") or "false").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
MCP_ENABLE_WRITE_TOOLS = (os.environ.get("MCP_ENABLE_WRITE_TOOLS") or "true").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}


def _csv_env(name: str, defaults: tuple[str, ...]) -> list[str]:
    values = [item.strip() for item in (os.environ.get(name) or "").split(",") if item.strip()]
    return values or list(defaults)


def _filter_disabled_write_scopes(scopes: tuple[str, ...]) -> tuple[str, ...]:
    if MCP_ENABLE_WRITE_TOOLS:
        return scopes
    return tuple(scope for scope in scopes if scope not in MCP_WRITE_SCOPES)


def _filter_oauth_scopes(scopes: tuple[str, ...]) -> tuple[str, ...]:
    public_scopes = _filter_disabled_write_scopes(scopes)
    return tuple(scope for scope in public_scopes if scope != MCP_RUNS_WRITE_SCOPE)


def _oauth_default_scope_values() -> tuple[str, ...]:
    if MCP_ENABLE_WRITE_TOOLS:
        return tuple(sorted((*DEFAULT_MCP_SCOPES, *MCP_ACTION_SCOPES)))
    return DEFAULT_MCP_SCOPES


def _oauth_supported_scope_values() -> tuple[str, ...]:
    if MCP_ENABLE_WRITE_TOOLS:
        return tuple(sorted((*DEFAULT_MCP_SCOPES, *MCP_ACTION_SCOPES)))
    return DEFAULT_MCP_SCOPES


# Empty by default: OAuth connectors stay off until redirect URIs are configured.
MCP_OAUTH_REDIRECT_URIS = _csv_env("MCP_OAUTH_REDIRECT_URIS", ())
MCP_OAUTH_DEFAULT_SCOPES = _filter_oauth_scopes(
    tuple(normalize_scopes(_csv_env("MCP_OAUTH_DEFAULT_SCOPES", _oauth_default_scope_values())))
)
if not MCP_OAUTH_DEFAULT_SCOPES:
    MCP_OAUTH_DEFAULT_SCOPES = tuple(normalize_scopes(DEFAULT_MCP_SCOPES))
MCP_OAUTH_SUPPORTED_SCOPES = _filter_oauth_scopes(
    tuple(normalize_scopes(_csv_env("MCP_OAUTH_SUPPORTED_SCOPES", _oauth_supported_scope_values())))
)
if not MCP_OAUTH_SUPPORTED_SCOPES:
    MCP_OAUTH_SUPPORTED_SCOPES = tuple(normalize_scopes(DEFAULT_MCP_SCOPES))
if not set(MCP_OAUTH_DEFAULT_SCOPES).issubset(set(MCP_OAUTH_SUPPORTED_SCOPES)):
    MCP_OAUTH_SUPPORTED_SCOPES = tuple(sorted(set(MCP_OAUTH_DEFAULT_SCOPES) | set(MCP_OAUTH_SUPPORTED_SCOPES)))
MCP_OAUTH_SCOPES = MCP_OAUTH_DEFAULT_SCOPES


MCP_ALLOWED_HOSTS = _csv_env("MCP_ALLOWED_HOSTS", ("localhost:*", "127.0.0.1:*"))
MCP_ALLOWED_ORIGINS = _csv_env("MCP_ALLOWED_ORIGINS", ("http://localhost:*", "http://127.0.0.1:*"))


@dataclass(frozen=True)
class OAuthAuthorizationCode:
    user_id: str
    name: str
    scopes: tuple[str, ...]
    redirect_uri: str
    client_id: str
    resource: str
    code_challenge: str
    expires_at: datetime


@dataclass(frozen=True)
class OAuthUserRecord:
    user_id: str
    email: str


@dataclass(frozen=True)
class OAuthClientInfo:
    client_id: str
    display_name: str
    public_client: bool = False


_oauth_authorization_codes: dict[str, OAuthAuthorizationCode] = {}
_oauth_cimd_preauth_hits: dict[str, list[datetime]] = {}
_OAUTH_CIMD_PREAUTH_MAX_SOURCES = 5000
_OAUTH_INTERNAL_FORM_FIELDS = {
    "auth_mode",
    "intent",
    "email",
    "password",
    "otp_token",
    "mcp_token",
}
_STATIC_DIR = Path(__file__).resolve().parent / "static"
_FAVICON_ICO_PATH = _STATIC_DIR / "favicon.ico"
_FAVICON_SVG_PATH = _STATIC_DIR / "favicon.svg"
_FAVICON_CACHE_HEADERS = {"Cache-Control": "public, max-age=86400"}


def _oauth_metadata_url() -> str:
    return f"{MCP_PUBLIC_BASE_URL}/.well-known/oauth-protected-resource/mcp"


def _oauth_www_authenticate(error: Optional[str] = None, error_description: Optional[str] = None) -> str:
    scopes = " ".join(MCP_OAUTH_SCOPES)
    header = f'Bearer resource_metadata="{_oauth_metadata_url()}", scope="{scopes}"'
    if error:
        header += f', error="{error}"'
        if error_description:
            description = error_description.replace('"', "'")
            header += f', error_description="{description}"'
    return header


def _oauth_server_metadata() -> dict[str, Any]:
    token_endpoint_auth_methods = ["client_secret_post", "client_secret_basic"]
    if MCP_OAUTH_ALLOW_PUBLIC_CLIENT or _cimd_clients_enabled():
        token_endpoint_auth_methods.append("none")
    metadata = {
        "issuer": MCP_OAUTH_ISSUER_URL,
        "authorization_endpoint": f"{MCP_OAUTH_ISSUER_URL}/oauth/authorize",
        "token_endpoint": f"{MCP_OAUTH_ISSUER_URL}/oauth/token",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code"],
        "token_endpoint_auth_methods_supported": token_endpoint_auth_methods,
        "scopes_supported": list(MCP_OAUTH_SUPPORTED_SCOPES),
        "code_challenge_methods_supported": ["S256"],
    }
    if _cimd_clients_enabled():
        metadata["client_id_metadata_document_supported"] = True
    return metadata


def _oauth_protected_resource_metadata() -> dict[str, Any]:
    return {
        "resource": MCP_RESOURCE_URL,
        "authorization_servers": [MCP_OAUTH_ISSUER_URL],
        "scopes_supported": list(MCP_OAUTH_SUPPORTED_SCOPES),
        "bearer_methods_supported": ["header"],
        "resource_name": "Sleepwalker",
    }


def _oauth_error(message: str, status_code: int = 400) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status_code, headers={"Cache-Control": "no-store"})


def _normalize_requested_scopes(scope: str | None) -> tuple[str, ...]:
    if not scope:
        return MCP_OAUTH_DEFAULT_SCOPES
    requested = tuple(sorted({item.strip() for item in scope.split(" ") if item.strip()}))
    unsupported = [item for item in requested if item not in MCP_OAUTH_SUPPORTED_SCOPES]
    if unsupported:
        raise McpAuthError("invalid_scope", status_code=400)
    return requested or MCP_OAUTH_DEFAULT_SCOPES


def _is_loopback_host(hostname: str | None) -> bool:
    return hostname in {"localhost", "127.0.0.1", "::1"}


def _loopback_redirect_uri_matches(allowed_uri: str, redirect_uri: str) -> bool:
    try:
        requested = urlsplit(redirect_uri)
        allowed = urlsplit(allowed_uri)
    except ValueError:
        return False
    if requested.scheme != "http" or allowed.scheme != "http":
        return False
    if not _is_loopback_host(requested.hostname) or not _is_loopback_host(allowed.hostname):
        return False
    if requested.hostname != allowed.hostname:
        return False
    if allowed.netloc.endswith(":*"):
        return not allowed.path or allowed.path == requested.path
    if allowed.port is not None and requested.port != allowed.port:
        return False
    return bool(allowed.path and allowed.path == requested.path)


def _redirect_uri_allowed(redirect_uri: str, allowed_redirect_uris: Optional[list[str]] = None) -> bool:
    # A client's own list (CIMD metadata) never falls back to the server list,
    # even when it is empty.
    allowed_uris = MCP_OAUTH_REDIRECT_URIS if allowed_redirect_uris is None else allowed_redirect_uris
    if redirect_uri in allowed_uris:
        return True

    try:
        requested = urlsplit(redirect_uri)
    except ValueError:
        return False
    if requested.scheme != "http" or not _is_loopback_host(requested.hostname):
        return False

    for allowed_uri in allowed_uris:
        if _loopback_redirect_uri_matches(allowed_uri, redirect_uri):
            return True
    return False


def _cimd_clients_enabled() -> bool:
    return (os.environ.get("MCP_OAUTH_ALLOW_CIMD_CLIENTS") or "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _cimd_allowed_hosts() -> list[str]:
    # Empty by default: no client metadata document is trusted until the
    # operator lists the hosts of the MCP clients they use.
    return _csv_env("MCP_OAUTH_CIMD_ALLOWED_HOSTS", ())


def _host_allowed(hostname: str | None, patterns: list[str]) -> bool:
    if not hostname:
        return False
    safe_host = hostname.lower().rstrip(".")
    for pattern in patterns:
        safe_pattern = pattern.lower().strip().rstrip(".")
        if not safe_pattern:
            continue
        if safe_pattern.startswith("*."):
            suffix = safe_pattern[1:]
            if safe_host.endswith(suffix) and safe_host != safe_pattern[2:]:
                return True
        elif safe_host == safe_pattern:
            return True
    return False


def _cimd_client_host(client_id: str) -> Optional[str]:
    try:
        parsed = urlsplit(client_id)
    except ValueError:
        return None
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return None
    if not _host_allowed(parsed.hostname, _cimd_allowed_hosts()):
        return None
    return parsed.hostname


def _looks_like_cimd_client_id(client_id: str | None) -> bool:
    try:
        parsed = urlsplit(client_id or "")
    except ValueError:
        return False
    return parsed.scheme == "https" and bool(parsed.hostname)


def _request_source_key(request: Request) -> str:
    cf_ip = (request.headers.get("cf-connecting-ip") or "").split(",")[0].strip()
    if cf_ip:
        return cf_ip[:128]
    forwarded_ip = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if forwarded_ip:
        return forwarded_ip[:128]
    if request.client and request.client.host:
        return request.client.host[:128]
    return "unknown"


def _enforce_oauth_cimd_preauth_throttle(request: Request, params: dict[str, str]) -> None:
    if MCP_OAUTH_CIMD_PREAUTH_LIMIT_PER_MINUTE <= 0:
        return
    if not _looks_like_cimd_client_id(params.get("client_id")):
        return
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=1)
    if len(_oauth_cimd_preauth_hits) > _OAUTH_CIMD_PREAUTH_MAX_SOURCES:
        for source_key, seen_times in list(_oauth_cimd_preauth_hits.items()):
            recent_seen_times = [seen_at for seen_at in seen_times if seen_at > cutoff]
            if recent_seen_times:
                _oauth_cimd_preauth_hits[source_key] = recent_seen_times
            else:
                _oauth_cimd_preauth_hits.pop(source_key, None)
    source_key = _request_source_key(request)
    hits = [seen_at for seen_at in _oauth_cimd_preauth_hits.get(source_key, []) if seen_at > cutoff]
    if len(hits) >= MCP_OAUTH_CIMD_PREAUTH_LIMIT_PER_MINUTE:
        _oauth_cimd_preauth_hits[source_key] = hits
        raise McpAuthError("rate_limited", status_code=429)
    hits.append(now)
    _oauth_cimd_preauth_hits[source_key] = hits


def _redirect_uri_same_site_or_loopback(client_id: str, redirect_uri: str) -> bool:
    try:
        client = urlsplit(client_id)
        redirect = urlsplit(redirect_uri)
    except ValueError:
        return False
    if redirect.scheme == "http" and _is_loopback_host(redirect.hostname):
        return True
    return redirect.scheme == "https" and redirect.hostname == client.hostname


def _fetch_cimd_metadata(client_id: str) -> dict[str, Any]:
    if not _cimd_clients_enabled():
        raise McpAuthError("invalid_client", status_code=400)
    if len(client_id) > 2048 or not _cimd_client_host(client_id):
        raise McpAuthError("invalid_client", status_code=400)
    try:
        resp = requests.get(
            client_id,
            headers={"Accept": "application/json"},
            timeout=10,
            allow_redirects=False,
            stream=True,
        )
    except requests.RequestException as exc:
        raise McpAuthError("invalid_client", status_code=400) from exc
    try:
        if 300 <= resp.status_code < 400:
            raise McpAuthError("invalid_client", status_code=400)
        if resp.status_code >= 400:
            raise McpAuthError("invalid_client", status_code=400)
        max_bytes = max(1, MCP_OAUTH_CIMD_METADATA_MAX_BYTES)
        body = b""
        try:
            for chunk in resp.iter_content(chunk_size=8192):
                if not chunk:
                    continue
                body += chunk
                if len(body) > max_bytes:
                    raise McpAuthError("invalid_client", status_code=400)
        except McpAuthError:
            raise
        except requests.RequestException as exc:
            raise McpAuthError("invalid_client", status_code=400) from exc
    finally:
        resp.close()
    try:
        metadata = json.loads(body.decode("utf-8"))
    except ValueError as exc:
        raise McpAuthError("invalid_client", status_code=400) from exc
    if not isinstance(metadata, dict):
        raise McpAuthError("invalid_client", status_code=400)
    return metadata


def _validate_cimd_client(client_id: str, redirect_uri: str) -> OAuthClientInfo:
    metadata = _fetch_cimd_metadata(client_id)
    if metadata.get("client_id") != client_id:
        raise McpAuthError("invalid_client", status_code=400)
    if metadata.get("token_endpoint_auth_method") not in (None, "none"):
        raise McpAuthError("invalid_client", status_code=400)
    response_types = metadata.get("response_types")
    if response_types is not None and "code" not in response_types:
        raise McpAuthError("invalid_client", status_code=400)
    grant_types = metadata.get("grant_types")
    if grant_types is not None and "authorization_code" not in grant_types:
        raise McpAuthError("invalid_client", status_code=400)
    redirect_uris = metadata.get("redirect_uris")
    if not isinstance(redirect_uris, list) or not all(isinstance(uri, str) for uri in redirect_uris):
        raise McpAuthError("invalid_client", status_code=400)
    if not _redirect_uri_allowed(redirect_uri, redirect_uris):
        raise McpAuthError("invalid_redirect_uri", status_code=400)
    if not _redirect_uri_same_site_or_loopback(client_id, redirect_uri):
        raise McpAuthError("invalid_redirect_uri", status_code=400)
    parsed = urlsplit(client_id)
    return OAuthClientInfo(client_id=client_id, display_name=parsed.hostname or "Connected app", public_client=True)


def _normalize_oauth_resource(resource: str | None) -> str:
    """Return the OAuth resource audience, defaulting to Sleepwalker's only MCP resource.

    Some OAuth MCP clients omit RFC 8707's optional `resource` parameter during
    authorization or token exchange. Sleepwalker exposes one MCP resource, so a
    missing value is unambiguous. A supplied but different resource is still
    rejected by callers after normalization.
    """

    normalized = (resource or "").strip().rstrip("/")
    return normalized or MCP_RESOURCE_URL


_PKCE_S256_CHALLENGE_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")


def _validate_oauth_authorize_params(params: dict[str, str]) -> tuple[str, str, tuple[str, ...], OAuthClientInfo]:
    if params.get("response_type") != "code":
        raise McpAuthError("unsupported_response_type", status_code=400)
    client_id = params.get("client_id") or ""
    redirect_uri = params.get("redirect_uri") or ""
    if client_id == MCP_OAUTH_CLIENT_ID:
        if not _redirect_uri_allowed(redirect_uri):
            raise McpAuthError("invalid_redirect_uri", status_code=400)
        client_info = OAuthClientInfo(
            client_id=client_id,
            display_name=MCP_OAUTH_CLIENT_DISPLAY_NAME or "",
            public_client=MCP_OAUTH_ALLOW_PUBLIC_CLIENT,
        )
    else:
        client_info = _validate_cimd_client(client_id, redirect_uri)
    if _normalize_oauth_resource(params.get("resource")) != MCP_RESOURCE_URL:
        raise McpAuthError("invalid_resource", status_code=400)
    if params.get("code_challenge_method") != "S256" or not _PKCE_S256_CHALLENGE_RE.match(params.get("code_challenge") or ""):
        raise McpAuthError("invalid_pkce", status_code=400)
    scopes = _normalize_requested_scopes(params.get("scope"))
    return redirect_uri, params["code_challenge"], scopes, client_info


def _oauth_connected_app_label(client_id: str) -> str:
    if client_id == MCP_OAUTH_CLIENT_ID:
        return MCP_OAUTH_CLIENT_DISPLAY_NAME or "Connected app"
    try:
        parsed = urlsplit(client_id)
    except ValueError:
        return "Connected app"
    return parsed.hostname or "Connected app"


def _parse_basic_client_auth(authorization: str | None) -> tuple[str | None, str | None]:
    if not authorization or not authorization.lower().startswith("basic "):
        return None, None
    try:
        raw = base64.b64decode(authorization.split(" ", 1)[1]).decode("utf-8")
    except Exception:
        return None, None
    client_id, sep, client_secret = raw.partition(":")
    if not sep:
        return None, None
    return unquote(client_id), unquote(client_secret)


def _secrets_equal(supplied: str, expected: str) -> bool:
    """Constant-time comparison that also accepts non-ASCII input."""

    return hmac.compare_digest((supplied or "").encode("utf-8"), (expected or "").encode("utf-8"))


def _oauth_client_credentials(form: dict[str, str], authorization: str | None) -> Optional[tuple[str, str]]:
    """Return (client_id, client_secret) from one authentication method.

    Basic auth and form fields must not disagree: a request that names one
    client in the Authorization header and another in the form is rejected.
    """

    basic_id, basic_secret = _parse_basic_client_auth(authorization)
    form_id = form.get("client_id") or ""
    if basic_id is None:
        return form_id, form.get("client_secret") or ""
    if form.get("client_secret"):
        return None
    if form_id and form_id != basic_id:
        return None
    return basic_id, basic_secret or ""


def _validate_oauth_client(form: dict[str, str], authorization: str | None) -> Optional[str]:
    """Authenticate the token-endpoint client and return its client id, or None."""

    credentials = _oauth_client_credentials(form, authorization)
    if credentials is None:
        return None
    client_id, client_secret = credentials
    if _secrets_equal(client_id, MCP_OAUTH_CLIENT_ID):
        if MCP_OAUTH_ALLOW_PUBLIC_CLIENT and not client_secret:
            return client_id
        if not MCP_OAUTH_CLIENT_SECRET:
            return None
        return client_id if _secrets_equal(client_secret, MCP_OAUTH_CLIENT_SECRET) else None
    if client_secret:
        return None
    try:
        _validate_cimd_client(client_id, form.get("redirect_uri") or "")
        return client_id
    except McpAuthError:
        return None


def _authenticate_sleepwalker_user(email: str, password: str) -> OAuthUserRecord:
    """Authenticate a Sleepwalker user through Supabase Auth for OAuth consent."""

    safe_email = (email or "").strip()
    if not safe_email or not password:
        raise McpAuthError("email_and_password_required", status_code=400)
    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise McpAuthError("login_unavailable", status_code=500)

    try:
        resp = requests.post(
            f"{SUPABASE_URL.rstrip('/')}/auth/v1/token?grant_type=password",
            headers={
                "apikey": SUPABASE_ANON_KEY,
                "Authorization": f"Bearer {SUPABASE_ANON_KEY}",
                "Content-Type": "application/json",
            },
            json={"email": safe_email, "password": password},
            timeout=20,
        )
    except requests.RequestException as exc:
        raise McpAuthError("login_unavailable", status_code=503) from exc

    if resp.status_code in {400, 401, 403}:
        raise McpAuthError("invalid_login", status_code=401)
    if resp.status_code >= 400:
        raise McpAuthError("login_unavailable", status_code=502)

    try:
        body = resp.json()
    except ValueError as exc:
        raise McpAuthError("login_unavailable", status_code=502) from exc

    user = body.get("user") if isinstance(body, dict) else None
    if not isinstance(user, dict):
        raise McpAuthError("login_unavailable", status_code=502)
    user_id = str(user.get("id") or "").strip()
    user_email = str(user.get("email") or safe_email).strip()
    if not user_id:
        raise McpAuthError("login_unavailable", status_code=502)
    return OAuthUserRecord(user_id=user_id, email=user_email or safe_email)


def _supabase_auth_headers(unavailable_error: str = "login_unavailable") -> dict[str, str]:
    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise McpAuthError(unavailable_error, status_code=500)
    return {
        "apikey": SUPABASE_ANON_KEY,
        "Authorization": f"Bearer {SUPABASE_ANON_KEY}",
        "Content-Type": "application/json",
    }


def _start_sleepwalker_signup(email: str, password: str) -> tuple[str, Optional[OAuthUserRecord]]:
    """Create a Sleepwalker account through Supabase Auth before OAuth consent.

    Returns the email plus the confirmed user when Supabase already confirmed
    the account (email confirmation off: the response carries a session).
    With confirmation on, the user is None and the caller asks for the code
    from the confirmation email.
    """

    safe_email = (email or "").strip()
    if not safe_email or not password:
        raise McpAuthError("email_and_password_required", status_code=400)
    if len(password) < 8:
        raise McpAuthError("weak_password", status_code=400)

    try:
        resp = requests.post(
            f"{SUPABASE_URL.rstrip('/')}/auth/v1/signup",
            headers=_supabase_auth_headers("signup_unavailable"),
            json={"email": safe_email, "password": password},
            timeout=20,
        )
    except requests.RequestException as exc:
        raise McpAuthError("signup_unavailable", status_code=503) from exc

    if resp.status_code in {400, 401, 403, 422}:
        raise McpAuthError("signup_not_available", status_code=400)
    if resp.status_code >= 400:
        raise McpAuthError("signup_unavailable", status_code=502)

    try:
        body = resp.json()
    except ValueError as exc:
        raise McpAuthError("signup_unavailable", status_code=502) from exc
    if not isinstance(body, dict):
        raise McpAuthError("signup_unavailable", status_code=502)

    # With a session (confirmation off) the user is nested under "user";
    # without one Supabase returns the user object itself.
    user = body.get("user") if isinstance(body.get("user"), dict) else body
    # An existing address comes back as a user without identities.
    if user.get("identities") == []:
        raise McpAuthError("signup_not_available", status_code=400)
    if not body.get("access_token"):
        return safe_email, None
    user_id = str(user.get("id") or "").strip()
    if not user_id:
        raise McpAuthError("signup_unavailable", status_code=502)
    user_email = str(user.get("email") or safe_email).strip()
    return safe_email, OAuthUserRecord(user_id=user_id, email=user_email or safe_email)


def _verify_sleepwalker_signup_otp(email: str, token: str) -> OAuthUserRecord:
    """Verify a Supabase signup OTP and return the confirmed Sleepwalker user."""

    safe_email = (email or "").strip()
    safe_token = (token or "").strip().replace(" ", "")
    if not safe_email or not safe_token:
        raise McpAuthError("verification_code_required", status_code=400)

    try:
        resp = requests.post(
            f"{SUPABASE_URL.rstrip('/')}/auth/v1/verify",
            headers=_supabase_auth_headers("verification_unavailable"),
            json={"email": safe_email, "token": safe_token, "type": "email"},
            timeout=20,
        )
    except requests.RequestException as exc:
        raise McpAuthError("verification_unavailable", status_code=503) from exc

    if resp.status_code in {400, 401, 403, 422}:
        raise McpAuthError("invalid_verification_code", status_code=400)
    if resp.status_code >= 400:
        raise McpAuthError("verification_unavailable", status_code=502)

    try:
        body = resp.json()
    except ValueError as exc:
        raise McpAuthError("verification_unavailable", status_code=502) from exc

    user = body.get("user") if isinstance(body, dict) else None
    if not isinstance(user, dict):
        raise McpAuthError("verification_unavailable", status_code=502)
    user_id = str(user.get("id") or "").strip()
    user_email = str(user.get("email") or safe_email).strip()
    if not user_id:
        raise McpAuthError("verification_unavailable", status_code=502)
    return OAuthUserRecord(user_id=user_id, email=user_email or safe_email)


def _code_storage_key(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def _use_memory_oauth_code_store() -> bool:
    return MCP_OAUTH_CODE_STORE == "memory"


def _parse_oauth_datetime(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _oauth_record_from_row(row: dict[str, Any]) -> Optional[OAuthAuthorizationCode]:
    expires_at = _parse_oauth_datetime(row.get("expires_at"))
    user_id = str(row.get("user_id") or "").strip()
    name = str(row.get("name") or "").strip()
    redirect_uri = str(row.get("redirect_uri") or "").strip()
    client_id = str(row.get("client_id") or "").strip()
    resource = str(row.get("resource") or "").strip()
    code_challenge = str(row.get("code_challenge") or "").strip()
    if not all([expires_at, user_id, name, redirect_uri, client_id, resource, code_challenge]):
        return None
    return OAuthAuthorizationCode(
        user_id=user_id,
        name=name,
        scopes=normalize_scopes(row.get("scopes")),
        redirect_uri=redirect_uri,
        client_id=client_id,
        resource=resource,
        code_challenge=code_challenge,
        expires_at=expires_at,
    )


def _prune_expired_oauth_codes() -> None:
    now = datetime.now(timezone.utc)
    expired = [key for key, record in _oauth_authorization_codes.items() if record.expires_at <= now]
    for key in expired:
        _oauth_authorization_codes.pop(key, None)


def _store_oauth_authorization_code(client: Any, code: str, record: OAuthAuthorizationCode) -> None:
    if _use_memory_oauth_code_store():
        _prune_expired_oauth_codes()
        _oauth_authorization_codes[_code_storage_key(code)] = record
        return

    client.table("mcp_oauth_authorization_codes").insert({
        "code_hash": _code_storage_key(code),
        "user_id": record.user_id,
        "name": record.name,
        "scopes": list(record.scopes),
        "redirect_uri": record.redirect_uri,
        "client_id": record.client_id,
        "resource": record.resource,
        "code_challenge": record.code_challenge,
        "expires_at": record.expires_at.isoformat(),
    }).execute()


def _consume_oauth_authorization_code(client: Any, code: str) -> Optional[OAuthAuthorizationCode]:
    if _use_memory_oauth_code_store():
        _prune_expired_oauth_codes()
        return _oauth_authorization_codes.pop(_code_storage_key(code), None)

    now_iso = datetime.now(timezone.utc).isoformat()
    response = (
        client.table("mcp_oauth_authorization_codes")
        .update({"consumed_at": now_iso})
        .eq("code_hash", _code_storage_key(code))
        .is_("consumed_at", "null")
        .gt("expires_at", now_iso)
        .execute()
    )
    rows = response.data or []
    row = rows[0] if isinstance(rows, list) and rows else (rows if isinstance(rows, dict) else None)
    if not isinstance(row, dict):
        return None
    return _oauth_record_from_row(row)


def _pkce_s256(code_verifier: str) -> str:
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _redirect_with_code(redirect_uri: str, code: str, state: str | None) -> RedirectResponse:
    parsed = urlsplit(redirect_uri)
    query_params = parse_qsl(parsed.query, keep_blank_values=True)
    query_params.append(("code", code))
    if state:
        query_params.append(("state", state))
    target = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query_params), parsed.fragment))
    return RedirectResponse(target, status_code=302)


_MAX_OAUTH_FORM_BYTES = 64 * 1024
_MAX_OAUTH_FORM_FIELDS = 64


async def _form_urlencoded(request: Request) -> dict[str, str]:
    """Read a small urlencoded form; refuse oversized bodies before parsing."""

    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > _MAX_OAUTH_FORM_BYTES:
            raise McpAuthError("request_too_large", status_code=413)
    try:
        parsed = parse_qs(
            body.decode("utf-8", errors="replace"),
            keep_blank_values=True,
            max_num_fields=_MAX_OAUTH_FORM_FIELDS,
        )
    except ValueError as exc:
        raise McpAuthError("invalid_request", status_code=400) from exc
    return {key: values[-1] if values else "" for key, values in parsed.items()}


def _bearer_token(request: Request) -> str:
    auth_header = request.headers.get("authorization", "")
    if not auth_header.lower().startswith("bearer "):
        raise McpAuthError("Missing MCP bearer token")
    token = auth_header.split(" ", 1)[1].strip()
    if not token:
        raise McpAuthError("Empty MCP bearer token")
    return token


def _safe_error(exc: Exception) -> str:
    return getattr(exc, "detail", None) or getattr(exc, "message", None) or exc.__class__.__name__


def _get_supabase_client():
    """Get Supabase service-role client for MCP token validation and audit only."""

    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        raise RuntimeError("MCP server is missing Supabase service-role configuration")
    try:
        from supabase import create_client

        return create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)
    except Exception as exc:
        logger.exception("Failed to create MCP Supabase client")
        raise RuntimeError("Failed to connect to MCP token store") from exc


def _enforce_mcp_profile_not_suspended(client: Any, user_id: str, request: Optional[Request] = None) -> None:
    """Keep suspended accounts from using MCP tokens."""

    resp = (
        client.table("profiles")
        .select("id,suspended_at")
        .eq("id", user_id)
        .limit(1)
        .execute()
    )
    rows = resp.data or []
    row = rows[0] if isinstance(rows, list) and rows else (rows if isinstance(rows, dict) else None)
    if row and row.get("suspended_at"):
        raise McpAuthError("Account suspended", status_code=403)


def _call_engine_internal(path: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Delegate MCP tool work to the engine; MCP remains protocol/auth adapter."""

    if not ENGINE_INTERNAL_BASE_URL:
        raise RuntimeError("ENGINE_INTERNAL_BASE_URL is not configured")
    if not ENGINE_INTERNAL_MCP_SECRET:
        raise RuntimeError("ENGINE_INTERNAL_MCP_SECRET is not configured")
    url = f"{ENGINE_INTERNAL_BASE_URL}{path}"
    try:
        resp = requests.post(
            url,
            headers={
                "Content-Type": "application/json",
                "x-internal-mcp-secret": ENGINE_INTERNAL_MCP_SECRET,
            },
            json=payload,
            timeout=ENGINE_INTERNAL_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise RuntimeError("Engine delegation request failed") from exc
    if resp.status_code >= 400:
        try:
            body = resp.json()
        except ValueError:
            body = {"detail": resp.text[:200]}
        detail = body.get("detail") if isinstance(body, dict) else None
        raise RuntimeError(detail or f"Engine delegation failed with HTTP {resp.status_code}")
    try:
        data = resp.json()
    except ValueError as exc:
        raise RuntimeError("Engine delegation returned invalid JSON") from exc
    if not isinstance(data, dict):
        raise RuntimeError("Engine delegation returned unexpected payload")
    return data


def _require_mcp_context(required_scope: str) -> McpTokenRecord:
    ctx = _current_mcp_token.get()
    if not ctx:
        raise McpAuthError("MCP authentication context missing")
    if not mcp_scope_grants(ctx.scopes, required_scope):
        raise McpAuthError("MCP token is missing required scope", status_code=403)
    return ctx


class McpRateLimitError(McpAuthError):
    """Rate-limit rejection. Audited under its own error code so rejected
    retries never count toward the budget and extend the lockout."""

    def __init__(self, message: str):
        super().__init__(message, status_code=429)


def _enforce_rate_limit(client: Any, ctx: McpTokenRecord, tool_name: str) -> None:
    is_status_poll = tool_name in MCP_STATUS_POLL_TOOLS
    limit = MCP_STATUS_RATE_LIMIT_PER_HOUR if is_status_poll else MCP_RATE_LIMIT_PER_HOUR
    if limit <= 0:
        return
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    try:
        query = (
            client.table("mcp_audit_events")
            .select("id", count="exact", head=True)
            .eq("user_id", ctx.user_id)
            .gte("created_at", cutoff)
            .or_(f"error_code.is.null,error_code.neq.{McpRateLimitError.__name__}")
        )
        status_tools = sorted(MCP_STATUS_POLL_TOOLS)
        if is_status_poll:
            query = query.in_("tool_name", status_tools)
        else:
            query = query.not_.in_("tool_name", status_tools)
        resp = query.execute()
        if (resp.count or 0) >= limit:
            raise McpRateLimitError("MCP rate limit exceeded")
    except McpAuthError:
        raise
    except Exception:
        logger.warning("MCP rate limit check failed; allowing request")


def _run_tool_blocking(
    ctx: McpTokenRecord,
    tool_name: str,
    scope: str,
    fn,
    metadata: Optional[dict[str, Any]],
):
    client = _get_supabase_client()
    try:
        if not mcp_scope_grants(ctx.scopes, scope):
            raise McpAuthError("MCP token is missing required scope", status_code=403)
        _enforce_rate_limit(client, ctx, tool_name)
        result = fn(ctx, client)
        record_mcp_audit_event(
            client,
            token_id=ctx.token_id,
            user_id=ctx.user_id,
            tool_name=tool_name,
            success=True,
            metadata=metadata,
        )
        return result
    except Exception as exc:
        record_mcp_audit_event(
            client,
            token_id=ctx.token_id,
            user_id=ctx.user_id,
            tool_name=tool_name,
            success=False,
            error_code=exc.__class__.__name__,
            metadata=metadata,
        )
        logger.warning("MCP tool %s failed for user %s: %s", tool_name, ctx.user_id, _safe_error(exc))
        raise


async def _call_tool_guarded(tool_name: str, scope: str, fn, metadata: Optional[dict[str, Any]] = None):
    """Run one authenticated tool call: scope check, rate limit, work, audit row.

    The Supabase and engine calls block (an engine call can take minutes), so
    they run in a worker thread and never stall the event loop that serves
    every other client.
    """

    ctx = _current_mcp_token.get()
    if not ctx:
        raise McpAuthError("MCP authentication context missing")
    return await anyio.to_thread.run_sync(
        functools.partial(_run_tool_blocking, ctx, tool_name, scope, fn, metadata)
    )


def _authenticate_mcp_token_blocking(raw_token: str) -> McpTokenRecord:
    client = _get_supabase_client()
    ctx = validate_mcp_token(client, raw_token)
    _enforce_mcp_profile_not_suspended(client, ctx.user_id)
    return ctx


class McpBearerAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.url.path.rstrip("/") != "/mcp":
            return await call_next(request)
        raw_token = ""
        try:
            raw_token = _bearer_token(request)
            if not is_plausible_mcp_token(raw_token):
                raise McpAuthError("Invalid MCP bearer token")
            # Token lookup and the suspension check are blocking database
            # calls; keep them off the event loop.
            ctx = await anyio.to_thread.run_sync(_authenticate_mcp_token_blocking, raw_token)
        except McpAuthError as exc:
            # RFC 6750: a presented-but-rejected token is invalid_token; a
            # missing token carries no error code.
            rejected_token = bool(raw_token) and exc.status_code == 401
            return JSONResponse(
                {"error": exc.message},
                status_code=exc.status_code,
                headers={
                    "WWW-Authenticate": _oauth_www_authenticate(
                        "invalid_token" if rejected_token else None,
                        exc.message if rejected_token else None,
                    )
                },
            )
        except Exception:
            logger.exception("MCP authentication failed")
            return JSONResponse(
                {"error": "MCP authentication failed"},
                status_code=401,
                headers={"WWW-Authenticate": _oauth_www_authenticate()},
            )
        token = _current_mcp_token.set(ctx)
        try:
            return await call_next(request)
        finally:
            _current_mcp_token.reset(token)


mcp_app = FastMCP(
    "Sleepwalker MCP",
    instructions=(
        "Use Sleepwalker only for the authenticated user's owned data and requested work. "
        "Choose the narrowest useful action: serialize pages for clean content, discover trends for market context, "
        "score content for quick recommendations, and create runs when the user needs saved AI Visibility or "
        "Content Intelligence results. Created runs are queued jobs, not instant answers: keep the returned run_id, "
        "poll the matching status tool every 10 to 30 seconds, and do not create duplicate runs while one is queued "
        "or running. Ask for full result payloads only after completion or when the user needs detailed evidence. "
        "Actions that query AI providers use credits from the account balance; if the balance is too low, "
        "explain that an administrator of this Sleepwalker instance can grant more credits."
        if MCP_ENABLE_WRITE_TOOLS
        else "Use Sleepwalker Content Intelligence and AI Citations tools for the authenticated user's owned saved tests only."
    ),
    streamable_http_path="/mcp",
    stateless_http=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=MCP_ALLOWED_HOSTS,
        allowed_origins=MCP_ALLOWED_ORIGINS,
    ),
)


_MAX_ID_INPUT_CHARS = 64


def _mcp_uuid(value: Any, field: str, *, required: bool = True) -> Optional[str]:
    """Return value as a canonical UUID string, or raise ValueError.

    IDs end up in engine URL paths and audit rows, so only well-formed UUIDs
    pass. The canonical form contains only hex digits and dashes.
    """

    raw = str(value or "").strip()
    if not raw:
        if required:
            raise ValueError(f"{field} is required")
        return None
    if len(raw) > _MAX_ID_INPUT_CHARS:
        raise ValueError(f"{field} must be a UUID")
    try:
        return str(uuid.UUID(raw))
    except ValueError:
        raise ValueError(f"{field} must be a UUID") from None


def _path_id(value: str) -> str:
    """Quote one URL path segment (defense in depth after UUID validation)."""

    return quote(value, safe="")


def _mcp_clean_string_list(values: Optional[list[Any]]) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    return [str(item).strip() for item in values if str(item or "").strip()]


def _mcp_normalized_text(value: Any) -> str:
    return " ".join(str(value or "").replace("_", " ").replace("-", " ").strip().lower().split())


def _mcp_clean_platform_value(value: Any) -> str | None:
    normalized = _mcp_normalized_text(value)
    if not normalized:
        return None
    return VISIBILITY_PLATFORM_ALIASES.get(normalized, normalized)


def _mcp_clean_platform_list(values: Optional[list[Any]]) -> list[str]:
    cleaned = []
    for item in _mcp_clean_string_list(values):
        if "," in item:
            cleaned.extend(
                platform
                for platform in (_mcp_clean_platform_value(part) for part in item.split(","))
                if platform
            )
        else:
            platform = _mcp_clean_platform_value(item)
            if platform:
                cleaned.append(platform)
    return cleaned


def _mcp_clean_test_type(value: Any) -> str | None:
    normalized = _mcp_normalized_text(value)
    if not normalized:
        return None
    return MCP_TEST_TYPE_ALIASES.get(normalized, normalized.replace(" ", "_"))


def _mcp_clean_status(value: Any) -> str | None:
    normalized = _mcp_normalized_text(value)
    if not normalized:
        return None
    return MCP_STATUS_ALIASES.get(normalized, normalized.replace(" ", "_"))


def _mcp_clean_analysis_depth(value: Any) -> str:
    normalized = _mcp_normalized_text(value or "full")
    return MCP_ANALYSIS_DEPTH_ALIASES.get(normalized, normalized.replace(" ", "_")) or "full"


def _mcp_clean_extraction_mode(value: Any) -> str:
    normalized = _mcp_normalized_text(value or "ssr")
    return MCP_EXTRACTION_MODE_ALIASES.get(normalized, normalized.replace(" ", "_")) or "ssr"


def _mcp_clean_bool(value: Any, *, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    normalized = _mcp_normalized_text(value)
    if normalized in {"1", "true", "yes", "y", "on", "include", "included", "with"}:
        return True
    if normalized in {"0", "false", "no", "n", "off", "exclude", "excluded", "without", "none"}:
        return False
    return default


def _mcp_clean_probe_list(values: Optional[list[Any]]) -> list[dict[str, Any]]:
    if not values:
        return []
    cleaned = []
    for item in values:
        if isinstance(item, BaseModel):
            copied = item.model_dump(exclude_none=True)
        elif isinstance(item, dict):
            copied = dict(item)
        else:
            continue
        platform = _mcp_clean_platform_value(copied.get("platform"))
        if platform:
            copied["platform"] = platform
        cleaned.append(copied)
    return cleaned


def _mcp_clean_models_map(values: Optional[dict[str, str]]) -> dict[str, str]:
    """Trim a {platform: model} map without normalizing platform keys.

    Keys pass through as sent: normalizing aliases here would collapse
    {"openai": ..., "chatgpt": ...} into one entry with an arbitrary winner,
    silently defeating the engine's duplicate_model_platform rejection. The
    engine normalizes aliases and validates the map.
    """

    if not isinstance(values, dict):
        return {}
    cleaned: dict[str, str] = {}
    for raw_platform, raw_model in values.items():
        platform = str(raw_platform or "").strip()
        model = str(raw_model or "").strip()
        if platform and model:
            cleaned[platform] = model
    return cleaned


def _mcp_clean_trend_list(values: Optional[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    if not values:
        return []
    cleaned = []
    for item in values[:5]:
        if not isinstance(item, dict):
            continue
        topic = str(item.get("topic") or "").strip()
        if not topic:
            continue
        cleaned.append({
            "topic": topic,
            "description": str(item.get("description") or "").strip(),
            "relevance": str(item.get("relevance") or "").strip(),
            "opportunity": str(item.get("opportunity") or "").strip(),
        })
    return cleaned


def _mcp_nested_dict(payload: dict[str, Any], key: str) -> dict[str, Any]:
    value = payload.get(key)
    return value if isinstance(value, dict) else {}


def _mcp_run_id(payload: dict[str, Any], nested_key: str | None = None) -> str:
    source = _mcp_nested_dict(payload, nested_key) if nested_key else payload
    return str(source.get("run_id") or source.get("id") or "").strip()


def _mcp_run_status(payload: dict[str, Any], nested_key: str | None = None) -> str:
    source = _mcp_nested_dict(payload, nested_key) if nested_key else payload
    return _mcp_clean_status(source.get("status")) or ""


def _mcp_status_next_action(
    *,
    run_id: str,
    status: str,
    status_tool: str,
    status_arguments: dict[str, Any],
    result_arguments: dict[str, Any],
    poll_statuses: set[str],
    terminal_statuses: set[str],
    result_included: bool,
    result_label: str,
    result_tool: str | None = None,
) -> dict[str, Any] | None:
    if not run_id:
        return None
    if status in poll_statuses:
        return {
            "version": 1,
            "type": "poll_status",
            "tool": status_tool,
            "arguments": status_arguments,
            "poll_after_seconds": MCP_POLL_AFTER_SECONDS,
            "stop_when_status_in": sorted(terminal_statuses),
            "note": "This run is still processing. Poll this status tool instead of creating a duplicate run.",
        }
    if status in {"completed", "partially_completed"} and not result_included:
        return {
            "version": 1,
            "type": "fetch_result",
            "tool": result_tool or status_tool,
            "arguments": result_arguments,
            "note": f"The run is complete. Fetch the {result_label} only when the user needs detailed evidence.",
        }
    if status in {"failed", "cancelled"}:
        return {
            "version": 1,
            "type": "explain_terminal_status",
            "note": "The run is terminal and did not complete successfully. Explain the status before retrying.",
        }
    return None


def _mcp_visibility_next_action(
    *,
    run_id: str,
    status: str,
    include_probes: bool = True,
    include_results: bool = False,
) -> dict[str, Any] | None:
    return _mcp_status_next_action(
        run_id=run_id,
        status=status,
        status_tool="get_sleepwalker_visibility_run_status",
        status_arguments={
            "run_id": run_id,
            "include_probes": include_probes,
            "include_results": False,
        },
        result_arguments={
            "run_id": run_id,
            "include_probes": True,
            "include_results": True,
        },
        poll_statuses=MCP_VISIBILITY_POLL_STATUSES,
        terminal_statuses=MCP_VISIBILITY_TERMINAL_STATUSES,
        result_included=include_results,
        result_label="full AI Visibility results",
    )


def _mcp_content_next_action(
    *,
    run_id: str,
    status: str,
    include_result: bool = False,
) -> dict[str, Any] | None:
    return _mcp_status_next_action(
        run_id=run_id,
        status=status,
        status_tool="get_sleepwalker_content_run_status",
        status_arguments={"run_id": run_id, "include_result": False},
        result_arguments={"run_id": run_id, "include_result": True},
        poll_statuses=MCP_CONTENT_POLL_STATUSES,
        terminal_statuses=MCP_CONTENT_TERMINAL_STATUSES,
        result_included=include_result,
        result_label="full Content Intelligence result",
    )


def _mcp_saved_content_next_action(
    *,
    run_id: str,
    status: str,
    result_included: bool = False,
) -> dict[str, Any] | None:
    return _mcp_status_next_action(
        run_id=run_id,
        status=status,
        # Poll via the status tool (it resolves saved runs engine-side and has
        # its own rate-limit budget); fetch the final payload via run_result.
        status_tool="get_sleepwalker_content_run_status",
        status_arguments={"run_id": run_id, "include_result": False},
        result_tool="get_sleepwalker_run_result",
        result_arguments={"run_id": run_id},
        poll_statuses=MCP_CONTENT_POLL_STATUSES,
        terminal_statuses=MCP_CONTENT_TERMINAL_STATUSES,
        result_included=result_included,
        result_label="saved Content Intelligence result",
    )


def _mcp_content_create_next_action(response: dict[str, Any]) -> dict[str, Any] | None:
    content_run = _mcp_nested_dict(response, "content_run")
    followup_tool = str(content_run.get("followup_tool") or "").strip()
    run_id = _mcp_run_id(response, "content_run")
    status = _mcp_run_status(response, "content_run")
    if followup_tool == "get_sleepwalker_run_result":
        return _mcp_saved_content_next_action(
            run_id=run_id,
            status=status,
            result_included=False,
        )
    return _mcp_content_next_action(
        run_id=run_id,
        status=status,
        include_result=False,
    )


def _mcp_content_status_next_action(response: dict[str, Any], *, include_result: bool) -> dict[str, Any] | None:
    followup_tool = str(response.get("followup_tool") or "").strip()
    if followup_tool == "get_sleepwalker_run_result":
        return _mcp_saved_content_next_action(
            run_id=_mcp_run_id(response),
            status=_mcp_run_status(response),
            result_included=include_result,
        )
    return _mcp_content_next_action(
        run_id=_mcp_run_id(response),
        status=_mcp_run_status(response),
        include_result=include_result,
    )


def _mcp_with_next_action(payload: Any, next_action: dict[str, Any] | None) -> Any:
    if not isinstance(payload, dict) or not next_action:
        return payload
    response = dict(payload)
    response.setdefault("next_action", next_action)
    return response


@mcp_app.tool(
    title="List Sleepwalker tests",
    annotations=ToolAnnotations(
        title="List Sleepwalker tests",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
)
async def list_sleepwalker_tests(limit: McpLimit = 50, test_type: McpTestType = None, brand_name: McpBrandName = None) -> dict[str, Any]:
    """List the authenticated user's Content Intelligence and AI Citations tests only."""

    safe_limit = max(1, min(int(limit or 50), 50))
    safe_test_type = _mcp_clean_test_type(test_type)
    if safe_test_type and safe_test_type not in HOSTED_MCP_TEST_TYPES:
        raise ValueError("test_type must be content_intelligence or ai_citations")
    safe_brand_name = str(brand_name or "").strip() or None

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        payload = {"user_id": ctx.user_id, "token_id": ctx.token_id, "limit": safe_limit}
        if safe_test_type:
            payload["test_type"] = safe_test_type
        if safe_brand_name:
            payload["brand_name"] = safe_brand_name
        return _call_engine_internal("/v1/internal/mcp/tests/list", payload)

    metadata = {"limit": safe_limit}
    if safe_test_type:
        metadata["test_type"] = safe_test_type
    if safe_brand_name:
        metadata["brand_name"] = safe_brand_name
    return await _call_tool_guarded("list_sleepwalker_tests", "tests:read", _run, metadata)


async def create_sleepwalker_visibility_run(
    url: McpUrl,
    target_entity: McpTargetEntity,
    prompts: McpPrompts = None,
    platforms: McpPlatforms = None,
    probes: McpProbes = None,
    models: McpModels = None,
    competitors: McpCompetitors = None,
    language: McpLanguage = "en",
    country: McpCountry = "US",
    idempotency_key: McpIdempotencyKey = None,
) -> dict[str, Any]:
    """Queue a saved AI Visibility run from prompts x platforms or explicit probes.

    Use this when the user wants reportable probe results, not just prompt ideas. This
    starts queued work and returns quickly with a run_id; poll
    get_sleepwalker_visibility_run_status until the run is terminal instead of creating
    duplicate runs. Platforms accept canonical slugs or common labels: perplexity,
    openai/ChatGPT, grok, gemini. To pin AI models, pass the models map with matrix
    mode (per platform) or set model on explicit probes (per probe); values are
    model ids from list_sleepwalker_visibility_models or the keywords latest / prior /
    default. Every model uses its own number of credits per probe, defaults
    included; call list_sleepwalker_visibility_models for the exact
    credits_per_probe before estimating usage. Results record the exact model
    that answered each probe. The response includes credit fields when credits
    are reserved.
    """

    safe_url = str(url or "").strip()
    safe_target_entity = str(target_entity or "").strip()
    if not safe_url:
        raise ValueError("url is required")
    if not safe_target_entity:
        raise ValueError("target_entity is required")
    safe_prompts = _mcp_clean_string_list(prompts)
    safe_platforms = _mcp_clean_platform_list(platforms)
    safe_probes = _mcp_clean_probe_list(probes)
    safe_models = _mcp_clean_models_map(models)
    safe_competitors = _mcp_clean_string_list(competitors)
    safe_language = str(language or "en").strip() or "en"
    safe_country = str(country or "US").strip() or "US"
    safe_idempotency_key = str(idempotency_key or "").strip() or None

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        payload = {
            "user_id": ctx.user_id,
            "token_id": ctx.token_id,
            "url": safe_url,
            "target_entity": safe_target_entity,
            "prompts": safe_prompts,
            "platforms": safe_platforms,
            "probes": safe_probes,
            "competitors": safe_competitors,
            "language": safe_language,
            "country": safe_country,
        }
        if safe_models:
            payload["models"] = safe_models
        if safe_idempotency_key:
            payload["idempotency_key"] = safe_idempotency_key
        return _call_engine_internal("/v1/internal/mcp/visibility/runs", payload)

    metadata = {
        "url": safe_url,
        "target_entity": safe_target_entity,
        "prompt_count": len(safe_prompts),
        "platform_count": len(safe_platforms),
        "probe_count": len(safe_probes),
        "competitor_count": len(safe_competitors),
        "language": safe_language,
        "country": safe_country,
        "has_idempotency_key": bool(safe_idempotency_key),
    }
    if safe_models:
        metadata["models"] = safe_models
    response = await _call_tool_guarded(
        "create_sleepwalker_visibility_run",
        MCP_VISIBILITY_RUNS_CREATE_SCOPE,
        _run,
        metadata,
    )
    return _mcp_with_next_action(
        response,
        _mcp_visibility_next_action(
            run_id=_mcp_run_id(response),
            status=_mcp_run_status(response),
            include_probes=True,
            include_results=False,
        ),
    )


async def cancel_sleepwalker_visibility_run(run_id: McpRunId) -> dict[str, Any]:
    """Cancel the queued remainder of an AI Visibility run (the killswitch).

    Use when the user wants to stop a direct-URL run (created by
    create_sleepwalker_visibility_run) that is queued or running. Probes no
    worker has picked up yet never run and their reserved credits return to
    the account; probes a worker already claimed (they are dispatched in
    batches) finish and settle normally, and completed results stay
    available. While work is in flight the response reports billing_pending
    true and the remaining release normally happens when the last probe
    finishes; if a run later looks stuck (still running with nothing
    progressing, for example after a worker crash), call this tool again to
    force the remainder out and release the credits. Idempotent: cancelling
    a finished run, or cancelling twice, changes nothing and reports the
    current state. Poll get_sleepwalker_visibility_run_status for final
    counts; released credits equal reserved minus settled once terminal.
    """

    safe_run_id = _mcp_uuid(run_id, "run_id")

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        return _call_engine_internal(
            f"/v1/internal/mcp/visibility/runs/{_path_id(safe_run_id)}/cancel",
            {"user_id": ctx.user_id, "token_id": ctx.token_id},
        )

    response = await _call_tool_guarded(
        "cancel_sleepwalker_visibility_run",
        MCP_VISIBILITY_RUNS_CREATE_SCOPE,
        _run,
        {"run_id": safe_run_id},
    )
    # Only steer the agent onward while probes are still draining. The
    # generic terminal next_action would frame a deliberate, user-requested
    # cancel as a failed run that needs explaining.
    if bool(response.get("billing_pending")) or _mcp_run_status(response) == "running":
        return _mcp_with_next_action(
            response,
            _mcp_visibility_next_action(
                run_id=_mcp_run_id(response),
                status="running",
                include_probes=False,
                include_results=False,
            ),
        )
    return response


async def list_sleepwalker_visibility_models() -> dict[str, Any]:
    """List the AI models selectable for visibility runs, per platform, with credits per probe.

    Returns every platform's options (id, label, default flag, tier, credits per
    probe) plus a roles table mapping default / latest / prior to a concrete model
    id for every platform. Use the ids or role keywords in the models map or in
    probes[].model when creating a run. Read-only; uses no credits.
    """

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        return _call_engine_internal(
            "/v1/internal/mcp/visibility/models",
            {"user_id": ctx.user_id, "token_id": ctx.token_id},
        )

    return await _call_tool_guarded(
        "list_sleepwalker_visibility_models",
        "runs:read",
        _run,
        {},
    )


async def serialize_sleepwalker_page_content(
    url: McpUrl,
    extraction_mode: McpExtractionMode = "ssr",
    max_chars: McpMaxChars = 12000,
    offset: McpOffset = 0,
) -> dict[str, Any]:
    """Use this only when you need Sleepwalker's normalized page content view. It does not score content, discover trends, suggest prompts, or save a run."""

    safe_url = str(url or "").strip()
    safe_extraction_mode = _mcp_clean_extraction_mode(extraction_mode)
    if safe_extraction_mode not in {"ssr", "csr", "full"}:
        raise ValueError("extraction_mode must be ssr, csr, or full")
    safe_max_chars = max(1, min(int(max_chars or 12000), 25000))
    safe_offset = max(0, int(offset or 0))
    if not safe_url:
        raise ValueError("url is required")

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        return _call_engine_internal(
            "/v1/internal/mcp/pages/content/serialize",
            {
                "user_id": ctx.user_id,
                "token_id": ctx.token_id,
                "url": safe_url,
                "extraction_mode": safe_extraction_mode,
                "max_chars": safe_max_chars,
                "offset": safe_offset,
            },
        )

    return await _call_tool_guarded(
        "serialize_sleepwalker_page_content",
        MCP_PAGES_CONTENT_SERIALIZE_SCOPE,
        _run,
        {
            "url": safe_url,
            "extraction_mode": safe_extraction_mode,
            "max_chars": safe_max_chars,
            "offset": safe_offset,
            "credit_action": "pages.content.serialize",
        },
    )


async def suggest_sleepwalker_visibility_prompts(
    url: McpUrl,
    brand_name: McpRequiredBrandName,
    language: McpLanguage = "en",
    country: McpCountry = "US",
) -> dict[str, Any]:
    """Suggest AI Visibility prompts for a URL. Use this for prompt ideas only; it does not query AI platforms or save a visibility run."""

    safe_url = str(url or "").strip()
    safe_brand_name = str(brand_name or "").strip()
    safe_language = str(language or "en").strip() or "en"
    safe_country = str(country or "US").strip() or "US"
    if not safe_url:
        raise ValueError("url is required")
    if not safe_brand_name:
        raise ValueError("brand_name is required")

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        return _call_engine_internal(
            "/v1/internal/mcp/visibility/prompts/suggest",
            {
                "user_id": ctx.user_id,
                "token_id": ctx.token_id,
                "url": safe_url,
                "brand_name": safe_brand_name,
                "language": safe_language,
                "country": safe_country,
            },
        )

    return await _call_tool_guarded(
        "suggest_sleepwalker_visibility_prompts",
        MCP_VISIBILITY_PROMPTS_SUGGEST_SCOPE,
        _run,
        {
            "url": safe_url,
            "brand_name": safe_brand_name,
            "language": safe_language,
            "country": safe_country,
            "credit_action": "visibility.prompts.suggest",
        },
    )


async def discover_sleepwalker_content_trends(
    url: McpUrl,
    extraction_mode: McpExtractionMode = "ssr",
    language: McpLanguage = "en",
    country: McpCountry = "US",
) -> dict[str, Any]:
    """Find relevant content trends for a URL. This runs extraction and serialization internally and returns compact industry, trend, and citation data only."""

    safe_url = str(url or "").strip()
    safe_extraction_mode = _mcp_clean_extraction_mode(extraction_mode)
    safe_language = str(language or "en").strip() or "en"
    safe_country = str(country or "US").strip() or "US"
    if safe_extraction_mode not in {"ssr", "csr", "full"}:
        raise ValueError("extraction_mode must be ssr, csr, or full")
    if not safe_url:
        raise ValueError("url is required")

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        return _call_engine_internal(
            "/v1/internal/mcp/content-intelligence/trends/discover",
            {
                "user_id": ctx.user_id,
                "token_id": ctx.token_id,
                "url": safe_url,
                "extraction_mode": safe_extraction_mode,
                "language": safe_language,
                "country": safe_country,
            },
        )

    return await _call_tool_guarded(
        "discover_sleepwalker_content_trends",
        MCP_CONTENT_TRENDS_DISCOVER_SCOPE,
        _run,
        {
            "url": safe_url,
            "extraction_mode": safe_extraction_mode,
            "language": safe_language,
            "country": safe_country,
            "credit_action": "content_intelligence.trends.discover",
        },
    )


async def score_sleepwalker_content(
    url: McpUrl,
    extraction_mode: McpExtractionMode = "ssr",
    industry: McpIndustry = None,
    trends: McpTrends = None,
    language: McpLanguage = "en",
    country: McpCountry = "US",
) -> dict[str, Any]:
    """Score a URL with Content Intelligence without saving a run. Prefer passing compact trends from discover_sleepwalker_content_trends; omitting trends makes Sleepwalker discover them first and can be slower."""

    safe_url = str(url or "").strip()
    safe_extraction_mode = _mcp_clean_extraction_mode(extraction_mode)
    safe_industry = str(industry or "").strip() or None
    safe_trends = _mcp_clean_trend_list(trends)
    safe_language = str(language or "en").strip() or "en"
    safe_country = str(country or "US").strip() or "US"
    if safe_extraction_mode not in {"ssr", "csr", "full"}:
        raise ValueError("extraction_mode must be ssr, csr, or full")
    if not safe_url:
        raise ValueError("url is required")

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        payload = {
            "user_id": ctx.user_id,
            "token_id": ctx.token_id,
            "url": safe_url,
            "extraction_mode": safe_extraction_mode,
            "trends": safe_trends,
            "language": safe_language,
            "country": safe_country,
        }
        if safe_industry:
            payload["industry"] = safe_industry
        return _call_engine_internal(
            "/v1/internal/mcp/content-intelligence/content/score",
            payload,
        )

    return await _call_tool_guarded(
        "score_sleepwalker_content",
        MCP_CONTENT_SCORE_SCOPE,
        _run,
        {
            "url": safe_url,
            "extraction_mode": safe_extraction_mode,
            "trend_count": len(safe_trends),
            "trend_source": "provided" if safe_trends else "discovered",
            "language": safe_language,
            "country": safe_country,
            "credit_action": "content_intelligence.content.score",
        },
    )


async def create_sleepwalker_content_run(
    url: McpOptionalUrl = None,
    test_id: McpOptionalTestId = None,
    analysis_depth: McpAnalysisDepth = "full",
    language: McpLanguage = "en",
    country: McpCountry = "US",
    idempotency_key: McpIdempotencyKey = None,
) -> dict[str, Any]:
    """Queue a persisted Content Intelligence run.

    Send url for a new direct-URL run, or test_id to rerun an existing saved CI
    test. Use only after explicit user confirmation. This starts queued work and
    returns quickly with a run_id; poll get_sleepwalker_content_run_status until
    the run is terminal instead of creating duplicate runs. The response includes
    billing fields when credits are reserved.
    """

    safe_url = str(url or "").strip()
    safe_test_id = _mcp_uuid(test_id, "test_id", required=False) or ""
    safe_analysis_depth = _mcp_clean_analysis_depth(analysis_depth)
    safe_language = str(language or "en").strip() or "en"
    safe_country = str(country or "US").strip() or "US"
    safe_idempotency_key = str(idempotency_key or "").strip() or None
    if bool(safe_url) == bool(safe_test_id):
        raise ValueError("send exactly one of url or test_id")
    if safe_analysis_depth not in {"score", "full"}:
        raise ValueError("analysis_depth must be score or full")

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        payload = {
            "user_id": ctx.user_id,
            "token_id": ctx.token_id,
            "analysis_depth": safe_analysis_depth,
            "language": safe_language,
            "country": safe_country,
        }
        if safe_url:
            payload["url"] = safe_url
        else:
            payload["test_id"] = safe_test_id
        if safe_idempotency_key:
            payload["idempotency_key"] = safe_idempotency_key
        return _call_engine_internal(
            "/v1/internal/mcp/content-intelligence/runs",
            payload,
        )

    response = await _call_tool_guarded(
        "create_sleepwalker_content_run",
        MCP_CONTENT_RUNS_CREATE_SCOPE,
        _run,
        {
            "url": safe_url or None,
            "test_id": safe_test_id or None,
            "analysis_depth": safe_analysis_depth,
            "language": safe_language,
            "country": safe_country,
            "has_idempotency_key": bool(safe_idempotency_key),
            "credit_action": "content_intelligence.runs.create",
        },
    )
    return _mcp_with_next_action(
        response,
        _mcp_content_create_next_action(response),
    )


async def list_sleepwalker_content_runs(
    status: McpStatus = None,
    limit: McpLimit = 20,
    starting_after: McpStartingAfter = None,
) -> dict[str, Any]:
    """List persisted direct-URL Content Intelligence runs created through Sleepwalker infrastructure actions. When has_more is true, pass next_starting_after as starting_after to fetch the next page."""

    safe_status = _mcp_clean_status(status)
    safe_limit = max(1, min(int(limit or 20), 100))
    safe_starting_after = _mcp_uuid(starting_after, "starting_after", required=False) or ""

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        payload = {"user_id": ctx.user_id, "token_id": ctx.token_id, "limit": safe_limit}
        if safe_status:
            payload["status"] = safe_status
        if safe_starting_after:
            payload["starting_after"] = safe_starting_after
        return _call_engine_internal("/v1/internal/mcp/content-intelligence/runs/list", payload)

    metadata = {"limit": safe_limit}
    if safe_status:
        metadata["status"] = safe_status
    if safe_starting_after:
        metadata["starting_after"] = safe_starting_after
    return await _call_tool_guarded(
        "list_sleepwalker_content_runs",
        "runs:read",
        _run,
        metadata,
    )


async def get_sleepwalker_content_run_status(
    run_id: McpRunId,
    include_result: McpIncludeResult = False,
) -> dict[str, Any]:
    """Read status and optional full result for a persisted direct-URL Content Intelligence run.

    Poll compact status while queued or running. Set include_result only after
    completion or when the user explicitly needs the full result payload.
    """

    safe_run_id = _mcp_uuid(run_id, "run_id")
    safe_include_result = _mcp_clean_bool(include_result, default=False)

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        return _call_engine_internal(
            f"/v1/internal/mcp/content-intelligence/runs/{_path_id(safe_run_id)}/status",
            {
                "user_id": ctx.user_id,
                "token_id": ctx.token_id,
                "include_results": safe_include_result,
            },
        )

    response = await _call_tool_guarded(
        "get_sleepwalker_content_run_status",
        "runs:read",
        _run,
        {
            "run_id": safe_run_id,
            "include_result": safe_include_result,
        },
    )
    return _mcp_with_next_action(
        response,
        _mcp_content_status_next_action(response, include_result=safe_include_result),
    )


async def list_sleepwalker_visibility_runs(
    status: McpStatus = None,
    limit: McpLimit = 20,
    starting_after: McpStartingAfter = None,
) -> dict[str, Any]:
    """List queued infrastructure AI Visibility runs for the authenticated user. When has_more is true, pass next_starting_after as starting_after to fetch the next page."""

    safe_status = _mcp_clean_status(status)
    safe_limit = max(1, min(int(limit or 20), 100))
    safe_starting_after = _mcp_uuid(starting_after, "starting_after", required=False) or ""

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        payload = {"user_id": ctx.user_id, "token_id": ctx.token_id, "limit": safe_limit}
        if safe_status:
            payload["status"] = safe_status
        if safe_starting_after:
            payload["starting_after"] = safe_starting_after
        return _call_engine_internal("/v1/internal/mcp/visibility/runs/list", payload)

    metadata = {"limit": safe_limit}
    if safe_status:
        metadata["status"] = safe_status
    if safe_starting_after:
        metadata["starting_after"] = safe_starting_after
    return await _call_tool_guarded(
        "list_sleepwalker_visibility_runs",
        "runs:read",
        _run,
        metadata,
    )


async def get_sleepwalker_visibility_run_status(
    run_id: McpRunId,
    include_probes: McpIncludeProbes = True,
    include_results: McpIncludeResults = False,
    results_offset: McpResultsOffset = 0,
    results_limit: McpResultsLimit = None,
) -> dict[str, Any]:
    """Read status, probe progress, and optional results for a queued infrastructure AI Visibility run.

    Poll compact status while queued or running. Set include_results only after
    completion or when the user explicitly needs full response and citation data.
    For large runs, page with results_offset/results_limit (ca_result reports
    results_total), or fetch one answer at a time with
    get_sleepwalker_prompt_response; the summary always covers the full run.
    """

    safe_run_id = _mcp_uuid(run_id, "run_id")
    safe_include_probes = _mcp_clean_bool(include_probes, default=True)
    safe_include_results = _mcp_clean_bool(include_results, default=False)
    safe_results_offset = max(0, int(results_offset or 0))
    safe_results_limit = None
    if results_limit is not None:
        safe_results_limit = max(1, min(int(results_limit), 400))

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        payload = {
            "user_id": ctx.user_id,
            "token_id": ctx.token_id,
            "include_probes": safe_include_probes,
            "include_results": safe_include_results,
        }
        if safe_results_offset:
            payload["results_offset"] = safe_results_offset
        if safe_results_limit is not None:
            payload["results_limit"] = safe_results_limit
        return _call_engine_internal(
            f"/v1/internal/mcp/visibility/runs/{_path_id(safe_run_id)}/status",
            payload,
        )

    response = await _call_tool_guarded(
        "get_sleepwalker_visibility_run_status",
        "runs:read",
        _run,
        {
            "run_id": safe_run_id,
            "include_probes": safe_include_probes,
            "include_results": safe_include_results,
        },
    )
    return _mcp_with_next_action(
        response,
        _mcp_visibility_next_action(
            run_id=_mcp_run_id(response),
            status=_mcp_run_status(response),
            include_probes=safe_include_probes,
            include_results=safe_include_results,
        ),
    )


def _register_write_tools() -> None:
    mcp_app.tool(
        title="Serialize Sleepwalker page content",
        annotations=ToolAnnotations(
            title="Serialize Sleepwalker page content",
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=False,
            openWorldHint=True,
        ),
    )(serialize_sleepwalker_page_content)
    mcp_app.tool(
        title="Suggest Sleepwalker visibility prompts",
        annotations=ToolAnnotations(
            title="Suggest Sleepwalker visibility prompts",
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=False,
            openWorldHint=True,
        ),
    )(suggest_sleepwalker_visibility_prompts)
    mcp_app.tool(
        title="Discover Sleepwalker content trends",
        annotations=ToolAnnotations(
            title="Discover Sleepwalker content trends",
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=False,
            openWorldHint=True,
        ),
    )(discover_sleepwalker_content_trends)
    mcp_app.tool(
        title="Score Sleepwalker content",
        annotations=ToolAnnotations(
            title="Score Sleepwalker content",
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=False,
            openWorldHint=True,
        ),
    )(score_sleepwalker_content)
    mcp_app.tool(
        title="Create Sleepwalker Content Intelligence run",
        annotations=ToolAnnotations(
            title="Create Sleepwalker Content Intelligence run",
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=False,
            openWorldHint=True,
        ),
    )(create_sleepwalker_content_run)
    mcp_app.tool(
        title="List Sleepwalker Content Intelligence runs",
        annotations=ToolAnnotations(
            title="List Sleepwalker Content Intelligence runs",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )(list_sleepwalker_content_runs)
    mcp_app.tool(
        title="Get Sleepwalker Content Intelligence run status",
        annotations=ToolAnnotations(
            title="Get Sleepwalker Content Intelligence run status",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )(get_sleepwalker_content_run_status)
    mcp_app.tool(
        title="Create Sleepwalker visibility run",
        annotations=ToolAnnotations(
            title="Create Sleepwalker visibility run",
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=False,
            openWorldHint=True,
        ),
    )(create_sleepwalker_visibility_run)
    mcp_app.tool(
        title="Cancel Sleepwalker visibility run",
        annotations=ToolAnnotations(
            title="Cancel Sleepwalker visibility run",
            readOnlyHint=False,
            destructiveHint=True,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )(cancel_sleepwalker_visibility_run)
    mcp_app.tool(
        title="List Sleepwalker visibility models",
        annotations=ToolAnnotations(
            title="List Sleepwalker visibility models",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )(list_sleepwalker_visibility_models)
    mcp_app.tool(
        title="List Sleepwalker visibility runs",
        annotations=ToolAnnotations(
            title="List Sleepwalker visibility runs",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )(list_sleepwalker_visibility_runs)
    mcp_app.tool(
        title="Get Sleepwalker visibility run status",
        annotations=ToolAnnotations(
            title="Get Sleepwalker visibility run status",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )(get_sleepwalker_visibility_run_status)


if MCP_ENABLE_WRITE_TOOLS:
    _register_write_tools()


@mcp_app.tool(
    title="Get Sleepwalker test results",
    annotations=ToolAnnotations(
        title="Get Sleepwalker test results",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
)
async def get_sleepwalker_test_results(test_id: McpTestId, limit: McpLimit = 5) -> dict[str, Any]:
    """Fetch compact latest run history for a known test. Use get_sleepwalker_run_result for full details."""

    test_id = _mcp_uuid(test_id, "test_id")
    safe_limit = max(1, min(int(limit or 5), 5))

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        return _call_engine_internal(
            f"/v1/internal/mcp/tests/{_path_id(test_id)}/results",
            {"user_id": ctx.user_id, "token_id": ctx.token_id, "limit": safe_limit},
        )

    return await _call_tool_guarded("get_sleepwalker_test_results", "runs:read", _run, {"test_id": test_id, "limit": safe_limit})


@mcp_app.tool(
    title="Get Sleepwalker reports by URL",
    annotations=ToolAnnotations(
        title="Get Sleepwalker reports by URL",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
)
async def get_sleepwalker_reports_by_url(url: McpSearchUrl, test_type: McpTestType = None, days: McpDays = 90, limit: McpLimit = 5) -> dict[str, Any]:
    """Find owned CI/AC tests by URL and fetch their latest UI-visible runs."""

    safe_url = str(url or "").strip()
    if not safe_url:
        raise ValueError("url is required")
    safe_test_type = _mcp_clean_test_type(test_type)
    if safe_test_type and safe_test_type not in HOSTED_MCP_TEST_TYPES:
        raise ValueError("test_type must be content_intelligence or ai_citations")
    safe_days = max(1, min(int(days or 90), 365))
    safe_limit = max(1, min(int(limit or 5), 20))

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        payload = {"user_id": ctx.user_id, "token_id": ctx.token_id, "url": safe_url, "days": safe_days, "limit": safe_limit}
        if safe_test_type:
            payload["test_type"] = safe_test_type
        return _call_engine_internal("/v1/internal/mcp/reports/by-url", payload)

    metadata = {"url": safe_url, "days": safe_days, "limit": safe_limit}
    if safe_test_type:
        metadata["test_type"] = safe_test_type
    return await _call_tool_guarded("get_sleepwalker_reports_by_url", "runs:read", _run, metadata)


@mcp_app.tool(
    title="Get Sleepwalker run result",
    annotations=ToolAnnotations(
        title="Get Sleepwalker run result",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
)
async def get_sleepwalker_run_result(run_id: McpRunId) -> dict[str, Any]:
    """Fetch one full structured CI/AC run belonging to a saved test. Direct-URL runs created by create_sleepwalker_content_run or create_sleepwalker_visibility_run are read with their run-status tools instead. AC raw responses are fetched separately with get_sleepwalker_prompt_response."""

    run_id = _mcp_uuid(run_id, "run_id")

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        return _call_engine_internal(
            f"/v1/internal/mcp/runs/by-id/{_path_id(run_id)}",
            {"user_id": ctx.user_id, "token_id": ctx.token_id},
        )

    return await _call_tool_guarded("get_sleepwalker_run_result", "runs:read", _run, {"run_id": run_id})


@mcp_app.tool(
    title="Get Sleepwalker prompt response",
    annotations=ToolAnnotations(
        title="Get Sleepwalker prompt response",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
)
async def get_sleepwalker_prompt_response(
    run_id: McpRunId,
    result_index: McpResultIndex = None,
    platform: McpPlatform = None,
    prompt_index: McpPromptIndex = 0,
    include_citations: McpIncludeCitations = True,
    max_chars: McpMaxChars = 12000,
    offset: McpOffset = 0,
) -> dict[str, Any]:
    """Fetch one capped AI Visibility prompt response from any run, saved-test or direct-URL. Use result_index or prompt_index for the flattened result list (same order as the status ca_result), or platform + prompt_index for the Nth prompt on a platform. Preferred over full include_results for reading large runs."""

    safe_run_id = _mcp_uuid(run_id, "run_id")
    safe_max_chars = max(1, min(int(max_chars or 12000), 25000))
    safe_offset = max(0, int(offset or 0))
    safe_prompt_index = max(0, int(prompt_index or 0))
    safe_platform = _mcp_clean_platform_value(platform)
    safe_include_citations = _mcp_clean_bool(include_citations, default=True)

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        payload = {
            "user_id": ctx.user_id,
            "token_id": ctx.token_id,
            "include_citations": safe_include_citations,
            "max_chars": safe_max_chars,
            "offset": safe_offset,
        }
        if result_index is not None:
            payload["result_index"] = int(result_index)
        else:
            payload["prompt_index"] = safe_prompt_index
        if safe_platform:
            payload["platform"] = safe_platform
            payload["prompt_index"] = safe_prompt_index
        return _call_engine_internal(f"/v1/internal/mcp/runs/{_path_id(safe_run_id)}/prompt-response", payload)

    return await _call_tool_guarded("get_sleepwalker_prompt_response", "runs:read", _run, {"run_id": safe_run_id, "result_index": result_index, "platform": safe_platform})


@mcp_app.tool(
    title="Get Sleepwalker summaries",
    annotations=ToolAnnotations(
        title="Get Sleepwalker summaries",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
)
async def get_sleepwalker_summaries(
    days: McpDays = 30,
    limit: McpLimit = 50,
    test_id: McpTestIdFilter = None,
    test_type: McpTestType = None,
    brand_name: McpBrandName = None,
) -> dict[str, Any]:
    """Scan compact CI/AC run summaries from the last 1-30 days before drilling into full runs."""

    safe_days = max(1, min(int(days or 30), 30))
    safe_limit = max(1, min(int(limit or 50), 100))
    safe_test_id = _mcp_uuid(test_id, "test_id", required=False)
    safe_test_type = _mcp_clean_test_type(test_type)
    if safe_test_type and safe_test_type not in HOSTED_MCP_TEST_TYPES:
        raise ValueError("test_type must be content_intelligence or ai_citations")
    safe_brand_name = str(brand_name or "").strip() or None

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        payload = {"user_id": ctx.user_id, "token_id": ctx.token_id, "days": safe_days, "limit": safe_limit}
        if safe_test_id:
            payload["test_id"] = safe_test_id
        if safe_test_type:
            payload["test_type"] = safe_test_type
        if safe_brand_name:
            payload["brand_name"] = safe_brand_name
        return _call_engine_internal(
            "/v1/internal/mcp/runs/summaries",
            payload,
        )

    metadata = {"days": safe_days, "limit": safe_limit}
    if safe_test_id:
        metadata["test_id"] = safe_test_id
    if safe_test_type:
        metadata["test_type"] = safe_test_type
    if safe_brand_name:
        metadata["brand_name"] = safe_brand_name
    return await _call_tool_guarded(
        "get_sleepwalker_summaries",
        "runs:read",
        _run,
        metadata,
    )


@mcp_app.tool(
    title="Get Sleepwalker consistent recommendations",
    annotations=ToolAnnotations(
        title="Get Sleepwalker consistent recommendations",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
)
async def get_sleepwalker_consistent_recommendations(test_id: McpTestId, runs: McpRuns = 5, min_frequency: McpMinFrequency = 2) -> dict[str, Any]:
    """Find recurring Content Intelligence recommendations across recent runs for a known test."""

    safe_test_id = _mcp_uuid(test_id, "test_id")
    safe_runs = max(1, min(int(runs or 5), 10))
    safe_min_frequency = max(1, min(int(min_frequency or 2), safe_runs))

    def _run(ctx: McpTokenRecord, client: Any) -> dict[str, Any]:
        return _call_engine_internal(
            "/v1/internal/mcp/recommendations/consistent",
            {"user_id": ctx.user_id, "token_id": ctx.token_id, "test_id": safe_test_id, "limit": safe_runs, "min_frequency": safe_min_frequency},
        )

    return await _call_tool_guarded("get_sleepwalker_consistent_recommendations", "runs:read", _run, {"test_id": safe_test_id, "runs": safe_runs, "min_frequency": safe_min_frequency})


# FastMCP's streamable_http_app() owns a session-manager lifespan. Mounted
# Starlette app lifespans are not started by the outer FastAPI app, so the
# outer app must run the session manager directly. Without this, authenticated
# /mcp requests fail with: "Task group is not initialized. Make sure to use run()."
mcp_http_app = mcp_app.streamable_http_app()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    async with mcp_app.session_manager.run():
        yield


api = FastAPI(title="Sleepwalker MCP", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
api.add_middleware(McpBearerAuthMiddleware)


def _cors_origin_rules(origins: list[str]) -> tuple[list[str], Optional[str]]:
    """Split allowed origins into exact values and a regex for "host:*" entries.

    MCP_ALLOWED_ORIGINS uses the MCP SDK's notation, where a trailing ":*"
    allows any port. Starlette's CORS middleware matches exact origins, so
    those entries become one anchored pattern.
    """

    exact = [origin for origin in origins if not origin.endswith(":*")]
    patterns = [re.escape(origin[:-2]) + r":[0-9]{1,5}" for origin in origins if origin.endswith(":*")]
    return exact, ("^(?:" + "|".join(patterns) + ")$" if patterns else None)


_CORS_EXACT_ORIGINS, _CORS_ORIGIN_REGEX = _cors_origin_rules(MCP_ALLOWED_ORIGINS)
api.add_middleware(
    CORSMiddleware,
    allow_origins=_CORS_EXACT_ORIGINS,
    allow_origin_regex=_CORS_ORIGIN_REGEX,
    allow_credentials=False,
    allow_methods=["POST", "GET", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "Mcp-Session-Id",
        "Mcp-Protocol-Version",
        "Last-Event-ID",
    ],
)


_HTML_SECURITY_HEADERS = {
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}
_ROOT_PAGE_CSP = "default-src 'none'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
_CSP_HOST_RE = re.compile(r"^[A-Za-z0-9.-]{1,253}$")
_CSP_SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]{0,31}$")


def _html_response(content: str, csp: str, headers: Optional[dict[str, str]] = None) -> HTMLResponse:
    """HTML page that cannot be framed, leaks no referrer and is never cached."""

    return HTMLResponse(
        content,
        headers={**(headers or {}), **_HTML_SECURITY_HEADERS, "Content-Security-Policy": csp},
    )


@api.get("/")
async def root(request: Request):
    tools = [tool.name for tool in await mcp_app.list_tools()]
    payload = {
        "service": "Sleepwalker MCP",
        "status": "operational",
        "transport": "streamable_http",
        "endpoint": "/mcp",
        "tools": tools,
        "write_tools_enabled": MCP_ENABLE_WRITE_TOOLS,
        "excluded_test_types": ["technical_monitoring"],
    }
    icon_url = f"{MCP_PUBLIC_BASE_URL}/favicon.ico"
    headers = {"Link": f'<{icon_url}>; rel="icon"'}
    accept = (request.headers.get("accept") or "").lower()
    if "text/html" in accept and "application/json" not in accept:
        endpoint_url = html.escape(MCP_RESOURCE_URL)
        return _html_response(
            f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Sleepwalker MCP</title>
    <link rel="icon" href="/favicon.ico" sizes="any">
    <link rel="icon" href="/favicon.svg" type="image/svg+xml">
  </head>
  <body>
    <main>
      <h1>Sleepwalker MCP</h1>
      <p>Status: operational</p>
      <p>Endpoint: <code>{endpoint_url}</code></p>
    </main>
  </body>
</html>""",
            _ROOT_PAGE_CSP,
            headers,
        )
    return JSONResponse(payload, headers=headers)


@api.get("/health")
async def health():
    return {"status": "healthy", "transport": "streamable_http"}


@api.head("/favicon.ico", include_in_schema=False)
@api.get("/favicon.ico", include_in_schema=False)
async def favicon_ico():
    return FileResponse(_FAVICON_ICO_PATH, media_type="image/x-icon", headers=_FAVICON_CACHE_HEADERS)


@api.head("/favicon.svg", include_in_schema=False)
@api.get("/favicon.svg", include_in_schema=False)
async def favicon_svg():
    return FileResponse(_FAVICON_SVG_PATH, media_type="image/svg+xml", headers=_FAVICON_CACHE_HEADERS)


@api.get("/.well-known/oauth-authorization-server")
async def oauth_authorization_server_metadata():
    return _oauth_server_metadata()


@api.get("/.well-known/openid-configuration")
async def openid_configuration_metadata():
    # Some MCP clients look here for RFC 8414 authorization-server metadata.
    # Serving the same document improves compatibility without claiming OIDC
    # support.
    return _oauth_server_metadata()


@api.get("/.well-known/oauth-protected-resource")
@api.get("/.well-known/oauth-protected-resource/mcp")
async def oauth_protected_resource_metadata():
    return _oauth_protected_resource_metadata()


def _oauth_form_params(params: dict[str, str]) -> dict[str, str]:
    return {
        str(key): str(value or "")
        for key, value in params.items()
        if key not in _OAUTH_INTERNAL_FORM_FIELDS
    }


def _oauth_hidden_inputs(params: dict[str, str]) -> str:
    return "\n".join(
        f'<input type="hidden" name="{html.escape(key, quote=True)}" value="{html.escape(value, quote=True)}">'
        for key, value in _oauth_form_params(params).items()
    )


def _oauth_authorize_mode_url(params: dict[str, str], mode: str) -> str:
    query_params = {key: value for key, value in _oauth_form_params(params).items() if value}
    query_params["auth_mode"] = mode
    return f"/oauth/authorize?{urlencode(query_params)}"


def _oauth_user_error_copy(code: str) -> str:
    return {
        "email_and_password_required": "Enter your email and password.",
        "invalid_login": "Email or password is incorrect.",
        "login_unavailable": "Sleepwalker login is temporarily unavailable. Try again in a moment.",
        "weak_password": "Use a password with at least 8 characters.",
        "signup_not_available": "We could not create that account. If you already have Sleepwalker, log in instead.",
        "signup_unavailable": "Account creation is temporarily unavailable. Try again in a moment.",
        "verification_code_required": "Enter the code from your email.",
        "invalid_verification_code": "That code is invalid or expired. Check the latest email and try again.",
        "verification_unavailable": "Email verification is temporarily unavailable. Try again in a moment.",
        "authorization_failed": "Authorization failed. Try again in a moment.",
    }.get(code, "Something went wrong. Try again in a moment.")


def _oauth_flash_html(kind: str, message: str | None) -> str:
    if not message:
        return ""
    safe_message = html.escape(message)
    return f'<p class="flash flash-{html.escape(kind)}" role="status">{safe_message}</p>'


def _oauth_access_copy(scopes: tuple[str, ...], client_info: OAuthClientInfo) -> tuple[str, str]:
    safe_client_name = html.escape(client_info.display_name)
    requester_copy = f"{safe_client_name} is requesting" if safe_client_name else "A connected app is requesting"
    has_write_scopes = any(mcp_scope_grants(scopes, scope) for scope in MCP_WRITE_SCOPES)
    if has_write_scopes:
        lede_copy = f"{requester_copy} access to your Sleepwalker workspace."
        access_items = [
            "View saved <strong>Content Intelligence</strong> and <strong>AI Visibility</strong> tests.",
            "Read reports, citations, prompt responses, and recommendations.",
            "Run page analysis, prompt suggestions, AI Visibility, and Content Intelligence actions.",
            "Use your credit balance when actions run.",
        ]
    else:
        lede_copy = f"{requester_copy} read-only access to your Sleepwalker workspace."
        access_items = [
            "View saved <strong>Content Intelligence</strong> and <strong>AI Visibility</strong> tests.",
            "Read completed report summaries, run details, citations, and prompt responses.",
            "This connection cannot create runs, spend credits, or change account settings.",
        ]
    access_list_html = "\n".join(
        f"            <li><span>{item}</span></li>"
        for item in access_items
    )
    return lede_copy, access_list_html


# The login and consent page uses one inline stylesheet and no scripts. Its
# Content-Security-Policy allows exactly this stylesheet by hash.
_OAUTH_PAGE_CSS = '''      :root {
        color-scheme: dark;
        --bg-primary: #000000;
        --bg-secondary: #000000;
        --bg-tertiary: #0a0a0a;
        --text-primary: #f5f3ef;
        --text-secondary: #a0a0a0;
        --text-muted: #707070;
        --border: #222222;
        --surface-4: rgba(255, 255, 255, 0.04);
        --surface-6: rgba(255, 255, 255, 0.06);
        --surface-8: rgba(255, 255, 255, 0.08);
        --surface-12: rgba(255, 255, 255, 0.12);
        --surface-18: rgba(255, 255, 255, 0.18);
        --shadow-color: rgba(0, 0, 0, 0.3);
        --focus-ring: rgba(245, 243, 239, 0.22);
        --success: #22c55e;
        --danger: #f87171;
      }
      * { box-sizing: border-box; }
      body {
        margin: 0;
        min-height: 100vh;
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 16px;
        background:
          radial-gradient(circle at 50% 0%, var(--surface-8) 0%, transparent 42%),
          var(--bg-primary);
        color: var(--text-primary);
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        line-height: 1.5;
        -webkit-font-smoothing: antialiased;
        text-rendering: optimizeLegibility;
      }
      .auth-shell {
        width: 100%;
        max-width: 430px;
      }
      .auth-logo {
        text-align: center;
        margin-bottom: 32px;
        filter: drop-shadow(0 10px 24px var(--shadow-color));
      }
      .auth-logo img {
        height: 32px;
        width: auto;
      }
      .auth-card {
        background:
          linear-gradient(180deg, var(--surface-4) 0%, transparent 100%),
          var(--bg-secondary);
        border: 1px solid var(--surface-12);
        border-radius: 18px;
        padding: 24px;
        box-shadow: 0 24px 70px var(--shadow-color), inset 0 1px 0 var(--surface-8);
      }
      h1 {
        margin: 0;
        font-size: 24px;
        line-height: 1.2;
        font-weight: 650;
        letter-spacing: 0;
      }
      .lede {
        margin: 10px 0 20px;
        color: var(--text-secondary);
        font-size: 15px;
      }
      .authorize-summary {
        margin-bottom: 20px;
        padding: 14px;
        background-color: var(--surface-4);
        border: 1px solid var(--surface-12);
        border-radius: 12px;
      }
      .summary-row {
        display: flex;
        justify-content: space-between;
        gap: 16px;
        padding-bottom: 12px;
        margin-bottom: 12px;
        border-bottom: 1px solid var(--surface-8);
        font-size: 13px;
        color: var(--text-secondary);
      }
      .summary-row strong {
        color: var(--text-primary);
        font-weight: 600;
        text-align: right;
      }
      .access-list {
        display: grid;
        gap: 10px;
        margin: 0;
        padding: 0;
        list-style: none;
      }
      .access-list li {
        display: flex;
        gap: 10px;
        color: var(--text-secondary);
        font-size: 13px;
        line-height: 1.45;
      }
      .access-list li::before {
        content: "";
        width: 6px;
        height: 6px;
        margin-top: 7px;
        flex: 0 0 auto;
        border-radius: 999px;
        background: var(--success);
      }
      .access-list strong {
        color: var(--text-primary);
        font-weight: 600;
      }
      .scope-line {
        margin: 12px 0 0;
        color: var(--text-muted);
        font-size: 12px;
      }
      .scope-line code {
        color: var(--text-secondary);
        font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace;
        font-size: 12px;
      }
      .scope-details {
        margin-top: 12px;
        padding-top: 12px;
        border-top: 1px solid var(--surface-8);
        color: var(--text-muted);
        font-size: 12px;
      }
      .scope-details summary {
        cursor: pointer;
        color: var(--text-secondary);
      }
      form {
        display: grid;
        gap: 16px;
      }
      label {
        display: block;
        margin-bottom: 8px;
        color: var(--text-secondary);
        font-size: 14px;
        font-weight: 500;
      }
      input {
        width: 100%;
        min-height: 46px;
        padding: 13px 16px;
        border: 1px solid var(--surface-12);
        border-radius: 10px;
        background-color: var(--surface-4);
        color: var(--text-primary);
        font-size: 14px;
        font-family: inherit;
        transition: border-color 0.2s, background-color 0.2s, box-shadow 0.2s;
      }
      input:focus {
        outline: none;
        border-color: var(--text-primary);
        background-color: var(--surface-6);
        box-shadow: 0 0 0 3px var(--focus-ring);
      }
      input::placeholder {
        color: var(--text-muted);
      }
      .switch-copy a,
      .fine-print a {
        color: var(--text-primary);
        text-decoration: underline;
        text-decoration-color: var(--surface-18);
        text-underline-offset: 3px;
      }
      .legacy-token {
        color: var(--text-secondary);
        font-size: 13px;
      }
      .legacy-token summary {
        cursor: pointer;
      }
      .legacy-token div {
        margin-top: 12px;
      }
      .fine-print,
      .switch-copy {
        margin: 4px 0 0;
        color: var(--text-secondary);
        font-size: 13px;
        line-height: 1.45;
      }
      .switch-copy {
        text-align: center;
      }
      .flash {
        margin: 0;
        padding: 12px 14px;
        border-radius: 10px;
        font-size: 13px;
        line-height: 1.45;
      }
      .flash-error {
        color: #fecaca;
        background: rgba(248, 113, 113, 0.1);
        border: 1px solid rgba(248, 113, 113, 0.2);
      }
      .flash-notice {
        color: #bbf7d0;
        background: rgba(34, 197, 94, 0.1);
        border: 1px solid rgba(34, 197, 94, 0.2);
      }
      button {
        min-height: 46px;
        padding: 13px 14px;
        border: 0;
        border-radius: 10px;
        background-color: var(--text-primary);
        color: var(--bg-primary);
        font-family: inherit;
        font-size: 14px;
        font-weight: 600;
        cursor: pointer;
        box-shadow: 0 10px 28px var(--shadow-color), inset 0 1px 0 rgba(255, 255, 255, 0.16);
        transition: opacity 0.15s ease, box-shadow 0.15s ease, transform 0.1s ease;
      }
      button:hover {
        opacity: 0.92;
        box-shadow: 0 14px 34px var(--shadow-color), inset 0 1px 0 rgba(255, 255, 255, 0.18);
      }
      button:active {
        transform: scale(0.98);
      }
      @media (max-width: 520px) {
        .auth-card {
          border-radius: 16px;
          padding: 22px;
        }
      }
'''
_OAUTH_PAGE_STYLE_HASH = "sha256-" + base64.b64encode(
    hashlib.sha256(_OAUTH_PAGE_CSS.encode("utf-8")).digest()
).decode("ascii")


def _csp_redirect_source(redirect_uri: str) -> Optional[str]:
    """CSP source for the validated redirect target of the authorization form.

    Browsers apply form-action to the redirect that follows the form post, so
    the client's redirect origin must be allowed or the browser blocks the
    hand-back to the client.
    """

    try:
        parsed = urlsplit(redirect_uri)
        port = parsed.port
    except ValueError:
        return None
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"http", "https"}:
        # Native clients may register a custom scheme (for example app://cb).
        return f"{scheme}:" if _CSP_SCHEME_RE.match(scheme) else None
    host = parsed.hostname or ""
    if host == "::1":
        host = "[::1]"
    elif not _CSP_HOST_RE.match(host):
        return None
    return f"{scheme}://{host}" + (f":{port}" if port else "")


def _oauth_page_csp(redirect_uri: str) -> str:
    directives = [
        "default-src 'none'",
        f"style-src '{_OAUTH_PAGE_STYLE_HASH}'",
        "img-src 'self'",
        "frame-ancestors 'none'",
        "base-uri 'none'",
    ]
    redirect_source = _csp_redirect_source(redirect_uri)
    if redirect_source:
        directives.append(f"form-action 'self' {redirect_source}")
    return "; ".join(directives)


def _render_oauth_authorize_page(
    params: dict[str, str],
    scopes: tuple[str, ...],
    client_info: OAuthClientInfo,
    *,
    mode: str = "login",
    error_code: str | None = None,
    notice: str | None = None,
    email_value: str = "",
) -> HTMLResponse:
    mode = mode if mode in {"login", "signup", "verify"} else "login"
    hidden_inputs = _oauth_hidden_inputs(params)
    safe_scopes = html.escape(" ".join(scopes))
    safe_client_name = html.escape(client_info.display_name)
    safe_app_name = safe_client_name or "Connected app"
    safe_email_value = html.escape(email_value or "")
    lede_copy, access_list_html = _oauth_access_copy(scopes, client_info)
    connected_app_line = f"""
          <div class="summary-row">
            <span>Application</span>
            <strong>{safe_app_name}</strong>
          </div>
"""
    login_url = html.escape(_oauth_authorize_mode_url(params, "login"), quote=True)
    signup_url = html.escape(_oauth_authorize_mode_url(params, "signup"), quote=True)
    error_html = _oauth_flash_html("error", _oauth_user_error_copy(error_code) if error_code else None)
    notice_html = _oauth_flash_html("notice", notice)
    account_required = "" if MCP_OAUTH_ALLOW_TOKEN_PASTE else "required"
    legacy_token_fallback = ""
    if MCP_OAUTH_ALLOW_TOKEN_PASTE and mode == "login":
        legacy_token_fallback = """
      <details class="legacy-token">
        <summary>Use an existing MCP token instead</summary>
        <div>
          <label for="mcp_token">Sleepwalker MCP token</label><br>
          <input id="mcp_token" name="mcp_token" type="password">
        </div>
      </details>
"""
    if mode == "signup":
        form_html = f"""
        <form method="post" action="/oauth/authorize" autocomplete="off">
          {hidden_inputs}
          <input type="hidden" name="intent" value="signup_start">
          {error_html}
          {notice_html}
          <div>
            <label for="email">Email</label>
            <input id="email" name="email" type="email" placeholder="you@example.com" autocomplete="email" value="{safe_email_value}" required>
          </div>
          <div>
            <label for="password">Password</label>
            <input id="password" name="password" type="password" placeholder="At least 8 characters" autocomplete="new-password" minlength="8" required>
          </div>
          <button type="submit">Create account</button>
          <p class="switch-copy">Already have an account? <a href="{login_url}">Log in</a></p>
        </form>
"""
        title = "Create account"
    elif mode == "verify":
        form_html = f"""
        <form method="post" action="/oauth/authorize" autocomplete="off">
          {hidden_inputs}
          <input type="hidden" name="intent" value="signup_verify">
          <input type="hidden" name="email" value="{safe_email_value}">
          {error_html}
          {notice_html}
          <div>
            <label for="otp_token">Verification code</label>
            <input id="otp_token" name="otp_token" type="text" inputmode="numeric" placeholder="Enter the code from your email" autocomplete="one-time-code" required>
          </div>
          <p class="fine-print">After verification, Sleepwalker will finish connecting this app.</p>
          <button type="submit">Verify and authorize</button>
          <p class="switch-copy">Need to use a different email? <a href="{signup_url}">Start over</a></p>
        </form>
"""
        title = "Check your email"
    else:
        form_html = f"""
        <form method="post" action="/oauth/authorize" autocomplete="off">
          {hidden_inputs}
          <input type="hidden" name="intent" value="login">
          {error_html}
          {notice_html}
          <div>
            <label for="email">Email</label>
            <input id="email" name="email" type="email" placeholder="you@example.com" autocomplete="username" value="{safe_email_value}" {account_required}>
          </div>
          <div>
            <label for="password">Password</label>
            <input id="password" name="password" type="password" placeholder="********" autocomplete="current-password" {account_required}>
          </div>
          {legacy_token_fallback}
          <p class="fine-print">You can revoke this access later from MCP Access in Sleepwalker.</p>
          <button type="submit">Authorize</button>
          <p class="switch-copy">Need an account? <a href="{signup_url}">Create one</a></p>
        </form>
"""
        title = "Connect Sleepwalker"

    page_title = title if "Sleepwalker" in title else f"{title} | Sleepwalker"

    return _html_response(
        f"""
<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{html.escape(page_title)}</title>
    <style>{_OAUTH_PAGE_CSS}</style>
  </head>
  <body>
    <main class="auth-shell">
      <div class="auth-logo">
        <img src="/favicon.svg" alt="Sleepwalker">
      </div>
      <section class="auth-card" aria-labelledby="authorize-title">
        <h1 id="authorize-title">{html.escape(title)}</h1>
        <p class="lede">{lede_copy}</p>
        <div class="authorize-summary" aria-label="Authorization summary">
        {connected_app_line}
          <ul class="access-list">
{access_list_html}
          </ul>
          <details class="scope-details">
            <summary>Technical details</summary>
            <p class="scope-line">Access scopes: <code>{safe_scopes}</code></p>
          </details>
        </div>
{form_html}
      </section>
    </main>
  </body>
</html>
""",
        _oauth_page_csp(params.get("redirect_uri") or ""),
    )


@api.get("/oauth/authorize")
async def oauth_authorize(request: Request):
    params = {key: request.query_params.get(key, "") for key in request.query_params.keys()}
    try:
        _enforce_oauth_cimd_preauth_throttle(request, params)
        # Validating a CIMD client fetches its metadata document: a blocking
        # HTTP call, so it runs in a worker thread.
        _, _, scopes, client_info = await anyio.to_thread.run_sync(_validate_oauth_authorize_params, params)
    except McpAuthError as exc:
        return _oauth_error(exc.message, exc.status_code)
    mode = request.query_params.get("auth_mode") or "login"
    return _render_oauth_authorize_page(params, scopes, client_info, mode=mode)


@api.post("/oauth/authorize")
async def oauth_authorize_submit(request: Request):
    try:
        form = await _form_urlencoded(request)
        _enforce_oauth_cimd_preauth_throttle(request, form)
    except McpAuthError as exc:
        return _oauth_error(exc.message, exc.status_code)
    # Supabase Auth, token lookups and code storage are blocking calls.
    return await anyio.to_thread.run_sync(_oauth_authorize_submit_blocking, form)


def _oauth_authorize_submit_blocking(form: dict[str, str]):
    try:
        redirect_uri, code_challenge, scopes, client_info = _validate_oauth_authorize_params(form)
    except McpAuthError as exc:
        return _oauth_error(exc.message, exc.status_code)

    intent = (form.get("intent") or "login").strip()
    email_value = (form.get("email") or "").strip()
    try:
        if intent == "signup_start":
            signup_email, confirmed_user = _start_sleepwalker_signup(email_value, form.get("password") or "")
            if confirmed_user is None:
                return _render_oauth_authorize_page(
                    form,
                    scopes,
                    client_info,
                    mode="verify",
                    notice="We sent a verification code to your email.",
                    email_value=signup_email,
                )
            # Email confirmation is off: Supabase confirmed the new account and
            # returned a session, so there is no code to wait for.
            client = _get_supabase_client()
            _enforce_mcp_profile_not_suspended(client, confirmed_user.user_id)
            user_id = confirmed_user.user_id
            token_name = confirmed_user.email
        else:
            client = _get_supabase_client()
            raw_token = form.get("mcp_token") or ""
            if MCP_OAUTH_ALLOW_TOKEN_PASTE and raw_token:
                if not is_plausible_mcp_token(raw_token):
                    raise McpAuthError("Invalid MCP bearer token")
                ctx = validate_mcp_token(client, raw_token, required_scopes=scopes)
                _enforce_mcp_profile_not_suspended(client, ctx.user_id)
                user_id = ctx.user_id
                token_name = ctx.name
            elif intent == "signup_verify":
                oauth_user = _verify_sleepwalker_signup_otp(email_value, form.get("otp_token") or "")
                _enforce_mcp_profile_not_suspended(client, oauth_user.user_id)
                user_id = oauth_user.user_id
                token_name = oauth_user.email
            else:
                oauth_user = _authenticate_sleepwalker_user(email_value, form.get("password") or "")
                _enforce_mcp_profile_not_suspended(client, oauth_user.user_id)
                user_id = oauth_user.user_id
                token_name = oauth_user.email
    except McpAuthError as exc:
        if intent == "signup_start":
            mode = "signup"
        elif intent == "signup_verify":
            mode = "verify"
        else:
            mode = "login"
        return _render_oauth_authorize_page(
            form,
            scopes,
            client_info,
            mode=mode,
            error_code=exc.message,
            email_value=email_value,
        )
    except Exception:
        logger.exception("OAuth authorization failed")
        return _oauth_error("authorization_failed", 500)

    code = secrets.token_urlsafe(48)
    record = OAuthAuthorizationCode(
        user_id=user_id,
        name=token_name,
        scopes=scopes,
        redirect_uri=redirect_uri,
        client_id=client_info.client_id,
        resource=MCP_RESOURCE_URL,
        code_challenge=code_challenge,
        expires_at=datetime.now(timezone.utc) + timedelta(seconds=MCP_OAUTH_CODE_TTL_SECONDS),
    )
    try:
        _store_oauth_authorization_code(client, code, record)
    except Exception:
        logger.exception("OAuth authorization-code storage failed")
        return _oauth_error("authorization_failed", 500)
    return _redirect_with_code(redirect_uri, code, form.get("state") or None)


# RFC 6749 section 5.1: token responses must not be cached.
_TOKEN_RESPONSE_HEADERS = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def _token_response(payload: dict[str, Any], status_code: int = 200) -> JSONResponse:
    return JSONResponse(payload, status_code=status_code, headers=_TOKEN_RESPONSE_HEADERS)


@api.post("/oauth/token")
async def oauth_token(request: Request):
    try:
        form = await _form_urlencoded(request)
    except McpAuthError as exc:
        return _token_response({"error": exc.message}, exc.status_code)
    authorization = request.headers.get("authorization")
    # Client metadata fetches, code lookup and token storage are blocking calls.
    return await anyio.to_thread.run_sync(_oauth_token_blocking, form, authorization)


def _oauth_token_blocking(form: dict[str, str], authorization: str | None) -> JSONResponse:
    if form.get("grant_type") != "authorization_code":
        return _token_response({"error": "unsupported_grant_type"}, 400)
    client_id = _validate_oauth_client(form, authorization)
    if client_id is None:
        return _token_response({"error": "invalid_client"}, 401)

    code = form.get("code") or ""
    redirect_uri = form.get("redirect_uri") or ""
    resource = _normalize_oauth_resource(form.get("resource"))
    code_verifier = form.get("code_verifier") or ""
    try:
        client = _get_supabase_client()
        record = _consume_oauth_authorization_code(client, code)
    except Exception:
        logger.exception("OAuth authorization-code lookup failed")
        return _token_response({"error": "server_error"}, 500)
    if not record:
        return _token_response({"error": "invalid_grant"}, 400)
    # The code is bound to the client that authenticated here, not to a
    # client_id field the caller could set independently.
    if redirect_uri != record.redirect_uri or resource != record.resource or client_id != record.client_id:
        return _token_response({"error": "invalid_grant"}, 400)
    try:
        verifier_ok = bool(code_verifier) and _secrets_equal(_pkce_s256(code_verifier), record.code_challenge)
    except UnicodeEncodeError:
        verifier_ok = False
    if not verifier_ok:
        return _token_response({"error": "invalid_grant"}, 400)

    raw_access_token = generate_mcp_token()
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=MCP_OAUTH_ACCESS_TOKEN_TTL_SECONDS)
    token_label = _oauth_connected_app_label(record.client_id)
    row = {
        "user_id": record.user_id,
        "name": f"{token_label} ({record.name})"[:80],
        "token_prefix": token_display_prefix(raw_access_token),
        "token_hash": hash_mcp_token(raw_access_token),
        "scopes": list(record.scopes),
        "expires_at": expires_at.isoformat(),
    }
    try:
        client.table("mcp_tokens").insert(row).execute()
    except Exception:
        logger.exception("OAuth token issuance failed")
        return _token_response({"error": "server_error"}, 500)

    return _token_response(
        {
            "access_token": raw_access_token,
            "token_type": "Bearer",
            "expires_in": MCP_OAUTH_ACCESS_TOKEN_TTL_SECONDS,
            "scope": " ".join(record.scopes),
        }
    )


api.mount("/", mcp_http_app)
app = api


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8002"))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="info")
