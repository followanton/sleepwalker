from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


MCP_TOKEN_PREFIX = "sw_mcp_live_"
# Tokens that apps get through OAuth. The stored hash covers the whole token, so an
# app cannot take the mark off.
MCP_APP_TOKEN_PREFIX = MCP_TOKEN_PREFIX + "app_"
DEFAULT_MCP_SCOPES = ("tests:read", "runs:read")
MCP_TESTS_WRITE_SCOPE = "tests:write"
MCP_PAGES_CONTENT_SERIALIZE_SCOPE = "pages:content:serialize"
MCP_VISIBILITY_PROMPTS_SUGGEST_SCOPE = "visibility:prompts:suggest"
MCP_VISIBILITY_RUNS_CREATE_SCOPE = "visibility:runs:create"
MCP_CONTENT_TRENDS_DISCOVER_SCOPE = "content_intelligence:trends:discover"
MCP_CONTENT_SCORE_SCOPE = "content_intelligence:content:score"
MCP_CONTENT_RUNS_CREATE_SCOPE = "content_intelligence:runs:create"
MCP_ACTION_SCOPES = (
    MCP_TESTS_WRITE_SCOPE,
    MCP_PAGES_CONTENT_SERIALIZE_SCOPE,
    MCP_VISIBILITY_PROMPTS_SUGGEST_SCOPE,
    MCP_VISIBILITY_RUNS_CREATE_SCOPE,
    MCP_CONTENT_TRENDS_DISCOVER_SCOPE,
    MCP_CONTENT_SCORE_SCOPE,
    MCP_CONTENT_RUNS_CREATE_SCOPE,
)
SUPPORTED_MCP_SCOPES = tuple(sorted((*DEFAULT_MCP_SCOPES, *MCP_ACTION_SCOPES)))


class McpAuthError(Exception):
    """Authentication/authorization failure safe to expose to an MCP client."""

    def __init__(self, message: str, status_code: int = 401):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class McpScopeError(McpAuthError):
    """The token is fine, but it does not have the access that the work needs."""

    def __init__(self):
        super().__init__("MCP token is missing required scope", status_code=403)


@dataclass(frozen=True)
class McpTokenRecord:
    token_id: str
    user_id: str
    name: str
    scopes: tuple[str, ...]
    expires_at: Optional[str] = None


def generate_mcp_token(prefix: str = MCP_TOKEN_PREFIX) -> str:
    """Generate a high-entropy opaque token. Show it once; never store raw."""

    return prefix + secrets.token_urlsafe(32)


def hash_mcp_token(token: str) -> str:
    """Return the storage hash for a raw MCP token."""

    return "sha256:" + hashlib.sha256(token.encode("utf-8")).hexdigest()


def token_display_prefix(token: str) -> str:
    """The first characters, which lists may show."""

    return token[: min(len(token), len(MCP_TOKEN_PREFIX) + 8)]


def is_plausible_mcp_token(token: str) -> bool:
    return bool(token and token.startswith(MCP_TOKEN_PREFIX) and len(token) >= len(MCP_TOKEN_PREFIX) + 32)


def normalize_scopes(scopes: Optional[Iterable[str]]) -> tuple[str, ...]:
    if not scopes:
        return DEFAULT_MCP_SCOPES
    normalized = tuple(sorted({str(scope).strip() for scope in scopes if str(scope).strip()}))
    return normalized or DEFAULT_MCP_SCOPES


def _parse_timestamptz(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _require_scopes(actual: Iterable[str], required: Iterable[str]) -> None:
    if set(required) - set(actual):
        raise McpScopeError()


def _require_usable(row: dict[str, Any]) -> None:
    # Revoked, expired and broken tokens must stay 401 (RFC 6750 invalid_token):
    # MCP clients only restart the OAuth flow on 401, never on 403.
    if row.get("status") != "active" or row.get("revoked_at"):
        raise McpAuthError("MCP token has been revoked")
    expires_at = _parse_timestamptz(row.get("expires_at"))
    if expires_at and expires_at <= datetime.now(timezone.utc):
        raise McpAuthError("MCP token has expired")


def approval_end(db: Any, token_id: Optional[str]) -> Optional[datetime]:
    """When the token that approved an app expires, or None if it never does.

    Refuses a token that was revoked or has expired since it approved the app.
    """

    rows = (
        db.table("mcp_tokens")
        .select("id,status,expires_at,revoked_at")
        .eq("id", token_id)
        .limit(1)
        .execute()
        .data
    )
    if not rows:
        raise McpAuthError("Invalid MCP token record")
    _require_usable(rows[0])
    return _parse_timestamptz(rows[0].get("expires_at"))


def validate_mcp_token(
    db: Any,
    token: str,
    *,
    required_scopes: Iterable[str] = (),
) -> McpTokenRecord:
    """Validate a bearer MCP token against the stored hashes."""

    if not is_plausible_mcp_token(token):
        raise McpAuthError("Invalid MCP bearer token")

    candidate_hash = hash_mcp_token(token)
    response = (
        db.table("mcp_tokens")
        .select("id,user_id,name,token_hash,scopes,status,expires_at,revoked_at")
        .eq("token_hash", candidate_hash)
        .limit(1)
        .execute()
    )
    rows = response.data or []
    if not rows:
        raise McpAuthError("Invalid MCP bearer token")

    row = rows[0]
    stored_hash = str(row.get("token_hash") or "")
    if not hmac.compare_digest(stored_hash, candidate_hash):
        raise McpAuthError("Invalid MCP bearer token")
    _require_usable(row)

    scopes = normalize_scopes(row.get("scopes"))
    _require_scopes(scopes, required_scopes)

    token_id = str(row.get("id") or "")
    user_id = str(row.get("user_id") or "")
    if not token_id or not user_id:
        raise McpAuthError("Invalid MCP token record")

    try:
        db.table("mcp_tokens").update({
            "last_used_at": datetime.now(timezone.utc).isoformat(),
        }).eq("id", token_id).execute()
    except Exception:
        pass

    return McpTokenRecord(
        token_id=token_id,
        user_id=user_id,
        name=str(row.get("name") or "MCP token"),
        scopes=scopes,
        expires_at=row.get("expires_at"),
    )


# Audit rows are written for every tool call, including failed ones, so their
# metadata stays small and never carries credentials: strings are truncated,
# collections are capped, keys that name credentials are redacted, and values
# that look like tokens or URLs with credentials are cleaned.
AUDIT_METADATA_MAX_KEYS = 24
AUDIT_METADATA_MAX_KEY_CHARS = 64
AUDIT_METADATA_MAX_STRING_CHARS = 256
AUDIT_METADATA_MAX_ITEMS = 16
AUDIT_METADATA_MAX_DEPTH = 2
AUDIT_METADATA_MAX_BYTES = 4096
AUDIT_REDACTED = "[redacted]"
_SECRET_NAME_MARKERS = (
    "token",
    "secret",
    "password",
    "passwd",
    "authorization",
    "api_key",
    "apikey",
    "access_key",
    "credential",
    "signature",
    "session",
    "cookie",
    "otp",
    "code_verifier",
)
_SECRET_VALUE_PREFIXES = (MCP_TOKEN_PREFIX, "sw_api_live_", "bearer ", "basic ")


def _looks_secret_name(name: str) -> bool:
    lowered = name.lower()
    return any(marker in lowered for marker in _SECRET_NAME_MARKERS)


def _clean_url_credentials(value: str) -> str:
    try:
        parts = urlsplit(value)
    except ValueError:
        return value
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        return value
    netloc = parts.netloc
    if "@" in netloc:
        netloc = f"{AUDIT_REDACTED}@{netloc.rsplit('@', 1)[1]}"
    query = parts.query
    if query:
        pairs = parse_qsl(query, keep_blank_values=True)
        if any(_looks_secret_name(key) for key, _ in pairs):
            query = urlencode([(key, AUDIT_REDACTED if _looks_secret_name(key) else val) for key, val in pairs])
    return urlunsplit((parts.scheme, netloc, parts.path, query, parts.fragment))


def _sanitize_audit_value(value: Any, depth: int) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        if value.strip().lower().startswith(_SECRET_VALUE_PREFIXES):
            return AUDIT_REDACTED
        return _clean_url_credentials(value)[:AUDIT_METADATA_MAX_STRING_CHARS]
    if depth >= AUDIT_METADATA_MAX_DEPTH:
        return None
    if isinstance(value, dict):
        return _sanitize_audit_mapping(value, depth + 1)
    if isinstance(value, (list, tuple, set)):
        return [_sanitize_audit_value(item, depth + 1) for item in list(value)[:AUDIT_METADATA_MAX_ITEMS]]
    return str(value)[:AUDIT_METADATA_MAX_STRING_CHARS]


def _sanitize_audit_mapping(mapping: dict[Any, Any], depth: int) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    limit = AUDIT_METADATA_MAX_KEYS if depth == 0 else AUDIT_METADATA_MAX_ITEMS
    for raw_key, raw_value in list(mapping.items())[:limit]:
        key = str(raw_key)[:AUDIT_METADATA_MAX_KEY_CHARS]
        clean[key] = AUDIT_REDACTED if _looks_secret_name(key) else _sanitize_audit_value(raw_value, depth)
    return clean


def sanitize_audit_metadata(metadata: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Return audit metadata that is bounded in size and free of credentials."""

    if not isinstance(metadata, dict):
        return {}
    clean = _sanitize_audit_mapping(metadata, 0)
    if len(json.dumps(clean, default=str).encode("utf-8")) <= AUDIT_METADATA_MAX_BYTES:
        return clean
    # Still too large: keep only the small scalar fields.
    scalars = {
        key: value
        for key, value in clean.items()
        if value is None or isinstance(value, (bool, int, float))
    }
    scalars["truncated"] = True
    return scalars


def record_mcp_audit_event(
    db: Any,
    *,
    token_id: Optional[str],
    user_id: Optional[str],
    tool_name: str,
    success: bool,
    error_code: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> None:
    """Best-effort audit write for an authenticated tool call.

    Never include raw tokens or response bodies; metadata is sanitized here so
    every caller gets the same limits.
    """

    try:
        db.table("mcp_audit_events").insert({
            "token_id": token_id,
            "user_id": user_id,
            "tool_name": str(tool_name)[:AUDIT_METADATA_MAX_KEY_CHARS],
            "success": success,
            "error_code": (str(error_code)[:AUDIT_METADATA_MAX_KEY_CHARS] if error_code else None),
            "metadata": sanitize_audit_metadata(metadata),
        }).execute()
    except Exception:
        pass
