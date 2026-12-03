#!/usr/bin/env python3
"""Sleepwalker MCP server.

Security model:
- MCP streamable HTTP transport at /mcp
- Authorization: Bearer sw_mcp_live_... required on every MCP request
- tokens are per-user, hashed in Supabase, scoped, revocable, and auditable
- tools expose Content Intelligence and AI Visibility only; the tool catalog
  lives in mcp_tools.py, and this module supplies its runtime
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
import http.client
import json
import re
import secrets
import socket
import ssl
import threading
import time
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, AsyncIterator, Optional
from urllib.parse import parse_qs, parse_qsl, urlencode, unquote, urlsplit, urlunsplit

import anyio
import requests
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from mcp.server.transport_security import TransportSecuritySettings
from starlette.middleware.base import BaseHTTPMiddleware

from secret_policy import optional_strong_secret, require_strong_secret
from sleepwalker.http_transport import _PublicHTTPSConnection
from mcp_tools import create_server, write_tools_enabled_from_env
from mcp_security import (
    DEFAULT_MCP_SCOPES,
    MCP_ACTION_SCOPES,
    MCP_RUNS_WRITE_SCOPE,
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


def _env_int(name: str, default: int) -> int:
    """Integer setting. Unset or empty means the default, like the text settings."""

    raw = (os.environ.get(name) or "").strip()
    return int(raw) if raw else default


def _env_flag(name: str) -> bool:
    """On/off setting that is off unless set to 1, true, yes or on."""

    return (os.environ.get(name) or "false").strip().lower() in {"1", "true", "yes", "on"}


MCP_RATE_LIMIT_PER_HOUR = _env_int("MCP_RATE_LIMIT_PER_HOUR", 60)
# Status polls follow the server's own polling guidance (10-30s, up to 360/hour
# per active run), so they get their own budget instead of consuming the main
# one. The default absorbs three concurrent runs polled at the fastest cadence.
MCP_STATUS_RATE_LIMIT_PER_HOUR = _env_int("MCP_STATUS_RATE_LIMIT_PER_HOUR", 1200)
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
ENGINE_INTERNAL_TIMEOUT_SECONDS = _env_int("ENGINE_INTERNAL_TIMEOUT_SECONDS", 180)
_current_mcp_token: ContextVar[Optional[McpTokenRecord]] = ContextVar("current_mcp_token", default=None)

MCP_PUBLIC_BASE_URL = (os.environ.get("MCP_PUBLIC_BASE_URL") or "http://localhost:8002").strip().rstrip("/")
MCP_RESOURCE_URL = (os.environ.get("MCP_RESOURCE_URL") or f"{MCP_PUBLIC_BASE_URL}/mcp").strip().rstrip("/")
MCP_OAUTH_ISSUER_URL = (os.environ.get("MCP_OAUTH_ISSUER_URL") or MCP_PUBLIC_BASE_URL).strip().rstrip("/")
MCP_OAUTH_CLIENT_ID = (os.environ.get("MCP_OAUTH_CLIENT_ID") or "sleepwalker-local").strip()
MCP_OAUTH_CLIENT_DISPLAY_NAME = (os.environ.get("MCP_OAUTH_CLIENT_DISPLAY_NAME") or "").strip()
# Optional; a value that is set must be strong (checked at startup).
MCP_OAUTH_CLIENT_SECRET = optional_strong_secret("MCP_OAUTH_CLIENT_SECRET") or ""
MCP_OAUTH_CODE_STORE = (os.environ.get("MCP_OAUTH_CODE_STORE") or "database").strip().lower()
MCP_OAUTH_CODE_TTL_SECONDS = _env_int("MCP_OAUTH_CODE_TTL_SECONDS", 300)
MCP_OAUTH_ACCESS_TOKEN_TTL_SECONDS = _env_int("MCP_OAUTH_ACCESS_TOKEN_TTL_SECONDS", 30 * 24 * 60 * 60)
MCP_OAUTH_CIMD_METADATA_MAX_BYTES = _env_int("MCP_OAUTH_CIMD_METADATA_MAX_BYTES", 32768)
MCP_OAUTH_CIMD_PREAUTH_LIMIT_PER_MINUTE = _env_int("MCP_OAUTH_CIMD_PREAUTH_LIMIT_PER_MINUTE", 30)
MCP_OAUTH_ALLOW_PUBLIC_CLIENT = _env_flag("MCP_OAUTH_ALLOW_PUBLIC_CLIENT")
MCP_OAUTH_ALLOW_TOKEN_PASTE = _env_flag("MCP_OAUTH_ALLOW_TOKEN_PASTE")
# Off by default: the sign-in page only signs in existing accounts. When on, it
# also offers a sign-up form that creates accounts through Supabase Auth.
MCP_OAUTH_ALLOW_SIGNUP = _env_flag("MCP_OAUTH_ALLOW_SIGNUP")
# Attempt limits for the sign-in page, kept in this process's memory. Every
# sign-in, sign-up and code check counts against the client address; failed
# password and code checks also count against the account. 0 turns a limit off.
MCP_OAUTH_LOGIN_ATTEMPTS_PER_ADDRESS = _env_int("MCP_OAUTH_LOGIN_ATTEMPTS_PER_ADDRESS", 30)
MCP_OAUTH_LOGIN_FAILURES_PER_ACCOUNT = _env_int("MCP_OAUTH_LOGIN_FAILURES_PER_ACCOUNT", 10)
MCP_OAUTH_LOGIN_WINDOW_SECONDS = max(1, _env_int("MCP_OAUTH_LOGIN_WINDOW_SECONDS", 15 * 60))
MCP_ENABLE_WRITE_TOOLS = write_tools_enabled_from_env(os.environ)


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
# Client ID metadata documents are fetched over HTTPS on port 443 only, from
# public addresses, without proxies or redirects, within this many seconds.
_CIMD_FETCH_TIMEOUT_SECONDS = 10.0
# Sign-in attempt counts, keyed by client address and by a hash of the account
# email. Values are monotonic timestamps. Requests run in worker threads, so the
# tables share one lock, and each table keeps at most this many keys.
_oauth_login_address_attempts: dict[str, list[float]] = {}
_oauth_login_account_failures: dict[str, list[float]] = {}
_oauth_login_lock = threading.Lock()
_OAUTH_LOGIN_MAX_TRACKED_KEYS = 10000
# Supabase answers that mean a wrong password or a wrong email code.
_OAUTH_CREDENTIAL_FAILURES = frozenset({"invalid_login", "invalid_verification_code"})
_OAUTH_SIGNUP_INTENTS = frozenset({"signup_start", "signup_verify"})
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
    return _env_flag("MCP_OAUTH_ALLOW_CIMD_CLIENTS")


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
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme != "https" or not parsed.hostname or "@" in parsed.netloc:
        return None
    # Only the standard HTTPS port, so a client ID cannot point the server at
    # another service on an allowed host.
    if port not in (None, 443):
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
    """Client address for per-client limits: the direct peer of this server.

    Forwarded headers are never read here, because any client can send them.
    Behind a reverse proxy, uvicorn replaces the peer address with the address
    from X-Forwarded-For only when the peer is listed in FORWARDED_ALLOW_IPS
    (127.0.0.1 and ::1 by default).
    """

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


@dataclass
class _SignInAttempt:
    account_key: Optional[str]
    counted_at: Optional[float]


def _oauth_login_account_key(email: str) -> Optional[str]:
    """Account key for attempt counts: a hash of the normalized email, never the email itself."""

    normalized = (email or "").strip().lower()
    if not normalized:
        return None
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _store_login_times(table: dict[str, list[float]], key: str, times: list[float], cutoff: float) -> None:
    """Save the recent times for key as the newest entry and keep the table bounded."""

    table.pop(key, None)
    if not times:
        return
    if len(table) >= _OAUTH_LOGIN_MAX_TRACKED_KEYS:
        for other_key, other_times in list(table.items()):
            recent = [seen_at for seen_at in other_times if seen_at > cutoff]
            if recent:
                table[other_key] = recent
            else:
                del table[other_key]
        # Still full of live entries: forget the least recently used keys.
        while len(table) >= _OAUTH_LOGIN_MAX_TRACKED_KEYS * 9 // 10:
            del table[next(iter(table))]
    table[key] = times


def _start_sign_in_attempt(source_key: str, account_key: Optional[str]) -> _SignInAttempt:
    """Refuse an attempt over a limit, or count it before Supabase Auth is called.

    Every attempt counts against the client address. An attempt with an
    account counts as a failure of that account until it succeeds, so
    concurrent guesses cannot pass the limit together.
    """

    now = time.monotonic()
    cutoff = now - MCP_OAUTH_LOGIN_WINDOW_SECONDS
    address_limit = MCP_OAUTH_LOGIN_ATTEMPTS_PER_ADDRESS
    account_limit = MCP_OAUTH_LOGIN_FAILURES_PER_ACCOUNT if account_key else 0
    with _oauth_login_lock:
        address_times = [seen_at for seen_at in _oauth_login_address_attempts.get(source_key, ()) if seen_at > cutoff]
        account_times = [
            seen_at for seen_at in _oauth_login_account_failures.get(account_key or "", ()) if seen_at > cutoff
        ]
        if (address_limit > 0 and len(address_times) >= address_limit) or (
            account_limit > 0 and len(account_times) >= account_limit
        ):
            raise McpAuthError("too_many_attempts", status_code=429)
        if address_limit > 0:
            _store_login_times(_oauth_login_address_attempts, source_key, [*address_times, now], cutoff)
        if account_limit > 0:
            _store_login_times(_oauth_login_account_failures, account_key, [*account_times, now], cutoff)
            return _SignInAttempt(account_key=account_key, counted_at=now)
    return _SignInAttempt(account_key=None, counted_at=None)


def _finish_sign_in_attempt(attempt: _SignInAttempt, *, succeeded: bool, wrong_credentials: bool = False) -> None:
    """Clear an account's failures after a success; drop the count when nothing was checked."""

    if not attempt.account_key:
        return
    with _oauth_login_lock:
        if succeeded:
            _oauth_login_account_failures.pop(attempt.account_key, None)
            return
        if wrong_credentials:
            return
        times = _oauth_login_account_failures.get(attempt.account_key)
        if times and attempt.counted_at in times:
            times.remove(attempt.counted_at)
            if not times:
                _oauth_login_account_failures.pop(attempt.account_key, None)


def _counted_sign_in(source_key: str, account_key: Optional[str], authenticate):
    """Run one Supabase Auth step under the sign-in attempt limits."""

    attempt = _start_sign_in_attempt(source_key, account_key)
    try:
        result = authenticate()
    except McpAuthError as exc:
        _finish_sign_in_attempt(
            attempt, succeeded=False, wrong_credentials=exc.message in _OAUTH_CREDENTIAL_FAILURES
        )
        raise
    except Exception:
        _finish_sign_in_attempt(attempt, succeeded=False)
        raise
    _finish_sign_in_attempt(attempt, succeeded=True)
    return result


def _redirect_uri_same_site_or_loopback(client_id: str, redirect_uri: str) -> bool:
    try:
        client = urlsplit(client_id)
        redirect = urlsplit(redirect_uri)
    except ValueError:
        return False
    if redirect.scheme == "http" and _is_loopback_host(redirect.hostname):
        return True
    return redirect.scheme == "https" and redirect.hostname == client.hostname


def _expire_cimd_fetch(sock: socket.socket, expired: threading.Event) -> None:
    expired.set()
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def _download_cimd_metadata(client_id: str, max_bytes: int) -> bytes:
    """Fetch a client ID metadata document and return its body.

    The connection comes from the engine's transport for user-supplied URLs:
    it checks the DNS answers when it connects and never reaches a loopback,
    private or otherwise non-public address. Nothing here reads proxy settings
    or .netrc, redirects are not followed, and the body is capped at max_bytes.
    The whole fetch is limited to _CIMD_FETCH_TIMEOUT_SECONDS: connecting and
    the TLS handshake get half of it, and a watchdog shuts the connection down
    when the rest runs out, so a server that sends a byte at a time cannot hold
    the request open.
    """

    parsed = urlsplit(client_id)
    target = urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
    deadline = time.monotonic() + _CIMD_FETCH_TIMEOUT_SECONDS
    connection = _PublicHTTPSConnection(
        parsed.hostname,
        443,
        timeout=_CIMD_FETCH_TIMEOUT_SECONDS / 2,
        context=ssl.create_default_context(),
    )
    expired = threading.Event()
    watchdog: Optional[threading.Timer] = None
    response: Optional[http.client.HTTPResponse] = None
    try:
        connection.connect()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise McpAuthError("invalid_client", status_code=400)
        watchdog = threading.Timer(remaining, _expire_cimd_fetch, (connection.sock, expired))
        watchdog.daemon = True
        watchdog.start()
        connection.request("GET", target, headers={"Accept": "application/json"})
        response = connection.getresponse()
        if not 200 <= response.status < 300:
            raise McpAuthError("invalid_client", status_code=400)
        declared = (response.getheader("Content-Length") or "").strip()
        if declared.isdigit() and int(declared) > max_bytes:
            raise McpAuthError("invalid_client", status_code=400)
        body = bytearray()
        while True:
            chunk = response.read(min(8192, max_bytes + 1 - len(body)))
            if not chunk:
                break
            body.extend(chunk)
            if len(body) > max_bytes:
                raise McpAuthError("invalid_client", status_code=400)
        if expired.is_set():
            raise McpAuthError("invalid_client", status_code=400)
        return bytes(body)
    finally:
        if watchdog is not None:
            watchdog.cancel()
        if response is not None:
            response.close()
        connection.close()


def _fetch_cimd_metadata(client_id: str) -> dict[str, Any]:
    if not _cimd_clients_enabled():
        raise McpAuthError("invalid_client", status_code=400)
    host = _cimd_client_host(client_id) if len(client_id) <= 2048 else None
    if not host:
        raise McpAuthError("invalid_client", status_code=400)
    try:
        body = _download_cimd_metadata(client_id, max(1, MCP_OAUTH_CIMD_METADATA_MAX_BYTES))
    except McpAuthError:
        logger.info("Client metadata document from %s was refused", host)
        raise
    except Exception as exc:
        logger.info("Client metadata document from %s could not be fetched: %s", host, exc.__class__.__name__)
        raise McpAuthError("invalid_client", status_code=400) from exc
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


class _CloudToolRuntime:
    """Runs catalog tools for the bearer token of the current HTTP request.

    The hooks look up _call_tool_guarded and _call_engine_internal on this
    module at call time, so replacing either (as the tests and the protocol
    smoke do) takes effect without rebuilding the server.
    """

    async def guard(self, tool_name: str, scope: str, fn, metadata: Optional[dict[str, Any]] = None):
        return await _call_tool_guarded(tool_name, scope, fn, metadata)

    def engine_call(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        return _call_engine_internal(path, payload)


mcp_app = create_server(
    _CloudToolRuntime(),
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
    write_tools_enabled=MCP_ENABLE_WRITE_TOOLS,
    streamable_http_path="/mcp",
    stateless_http=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=MCP_ALLOWED_HOSTS,
        allowed_origins=MCP_ALLOWED_ORIGINS,
    ),
)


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


def _html_response(
    content: str,
    csp: str,
    headers: Optional[dict[str, str]] = None,
    status_code: int = 200,
) -> HTMLResponse:
    """HTML page that cannot be framed, leaks no referrer and is never cached."""

    return HTMLResponse(
        content,
        status_code=status_code,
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
        "signup_disabled": "Account creation is turned off on this server. Ask the administrator for an account.",
        "too_many_attempts": "Too many sign-in attempts. Wait a few minutes and try again.",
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
    status_code: int = 200,
) -> HTMLResponse:
    mode = mode if mode in {"login", "signup", "verify"} else "login"
    if not MCP_OAUTH_ALLOW_SIGNUP:
        # Without sign-up, the page only signs in existing accounts.
        mode = "login"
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
        signup_link = (
            f'<p class="switch-copy">Need an account? <a href="{signup_url}">Create one</a></p>'
            if MCP_OAUTH_ALLOW_SIGNUP
            else ""
        )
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
          {signup_link}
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
        status_code=status_code,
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
    source_key = _request_source_key(request)
    # Supabase Auth, token lookups and code storage are blocking calls.
    return await anyio.to_thread.run_sync(_oauth_authorize_submit_blocking, form, source_key)


def _oauth_authorize_submit_blocking(form: dict[str, str], source_key: str = "unknown"):
    try:
        redirect_uri, code_challenge, scopes, client_info = _validate_oauth_authorize_params(form)
    except McpAuthError as exc:
        return _oauth_error(exc.message, exc.status_code)

    intent = (form.get("intent") or "login").strip()
    email_value = (form.get("email") or "").strip()
    if intent in _OAUTH_SIGNUP_INTENTS and not MCP_OAUTH_ALLOW_SIGNUP:
        # Refused before Supabase Auth is called: this server does not create accounts.
        return _render_oauth_authorize_page(
            form,
            scopes,
            client_info,
            mode="login",
            error_code="signup_disabled",
            email_value=email_value,
            status_code=403,
        )
    try:
        if intent == "signup_start":
            signup_email, confirmed_user = _counted_sign_in(
                source_key,
                None,
                lambda: _start_sleepwalker_signup(email_value, form.get("password") or ""),
            )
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

                def check_pasted_token() -> McpTokenRecord:
                    if not is_plausible_mcp_token(raw_token):
                        raise McpAuthError("Invalid MCP bearer token")
                    return validate_mcp_token(client, raw_token, required_scopes=scopes)

                ctx = _counted_sign_in(source_key, None, check_pasted_token)
                _enforce_mcp_profile_not_suspended(client, ctx.user_id)
                user_id = ctx.user_id
                token_name = ctx.name
            elif intent == "signup_verify":
                oauth_user = _counted_sign_in(
                    source_key,
                    _oauth_login_account_key(email_value),
                    lambda: _verify_sleepwalker_signup_otp(email_value, form.get("otp_token") or ""),
                )
                _enforce_mcp_profile_not_suspended(client, oauth_user.user_id)
                user_id = oauth_user.user_id
                token_name = oauth_user.email
            else:
                oauth_user = _counted_sign_in(
                    source_key,
                    _oauth_login_account_key(email_value),
                    lambda: _authenticate_sleepwalker_user(email_value, form.get("password") or ""),
                )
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
            status_code=429 if exc.message == "too_many_attempts" else 200,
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
