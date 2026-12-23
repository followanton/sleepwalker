from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Optional


API_KEY_PREFIX = "sw_api_live_"

API_RUNS_READ_SCOPE = "runs:read"
API_TESTS_READ_SCOPE = "tests:read"
API_TESTS_WRITE_SCOPE = "tests:write"
API_TESTS_RUN_SCOPE = "tests:run"
API_PAGES_CONTENT_SERIALIZE_SCOPE = "pages:content:serialize"
API_VISIBILITY_PROMPTS_SUGGEST_SCOPE = "visibility:prompts:suggest"
API_VISIBILITY_RUNS_CREATE_SCOPE = "visibility:runs:create"
API_CONTENT_TRENDS_DISCOVER_SCOPE = "content_intelligence:trends:discover"
API_CONTENT_SCORE_SCOPE = "content_intelligence:content:score"
API_CONTENT_RUNS_CREATE_SCOPE = "content_intelligence:runs:create"

API_READ_SCOPES = (API_RUNS_READ_SCOPE, API_TESTS_READ_SCOPE)
API_WRITE_SCOPES = (
    API_TESTS_WRITE_SCOPE,
    API_TESTS_RUN_SCOPE,
    API_PAGES_CONTENT_SERIALIZE_SCOPE,
    API_VISIBILITY_PROMPTS_SUGGEST_SCOPE,
    API_VISIBILITY_RUNS_CREATE_SCOPE,
    API_CONTENT_TRENDS_DISCOVER_SCOPE,
    API_CONTENT_SCORE_SCOPE,
    API_CONTENT_RUNS_CREATE_SCOPE,
)
DEFAULT_API_SCOPES = tuple(sorted((*API_READ_SCOPES, *API_WRITE_SCOPES)))
SUPPORTED_API_SCOPES = DEFAULT_API_SCOPES

# Upper bounds for what one audit row may store.
AUDIT_ENDPOINT_MAX_CHARS = 200
AUDIT_METHOD_MAX_CHARS = 16
AUDIT_ERROR_CODE_MAX_CHARS = 100
AUDIT_METADATA_MAX_CHARS = 2000


class ApiAuthError(Exception):
    """Authentication/authorization failure safe to expose to an API client.

    ``key_id`` and ``user_id`` are set only when the key exists but cannot be
    used (revoked, expired, missing a scope). They stay None for unknown keys.
    """

    def __init__(
        self,
        message: str,
        status_code: int = 401,
        *,
        key_id: Optional[str] = None,
        user_id: Optional[str] = None,
    ):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.key_id = key_id
        self.user_id = user_id


@dataclass(frozen=True)
class ApiKeyRecord:
    key_id: str
    user_id: str
    name: str
    scopes: tuple[str, ...]
    expires_at: Optional[str] = None


def generate_api_key() -> str:
    """Generate a high-entropy opaque API key. Show it once; never store raw."""

    return API_KEY_PREFIX + secrets.token_urlsafe(32)


def hash_api_key(key: str) -> str:
    """Return the storage hash for a raw API key."""

    return "sha256:" + hashlib.sha256(key.encode("utf-8")).hexdigest()


def api_key_display_prefix(key: str) -> str:
    """The first characters, which lists may show."""

    return key[: min(len(key), len(API_KEY_PREFIX) + 8)]


def is_plausible_api_key(key: str) -> bool:
    return bool(key and key.startswith(API_KEY_PREFIX) and len(key) >= len(API_KEY_PREFIX) + 32)


def normalize_api_scopes(scopes: Optional[Iterable[str]]) -> tuple[str, ...]:
    """Return the sorted, de-duplicated scopes of a key.

    A missing or empty scope list means read-only, never every scope: a key
    whose stored scopes are empty must not gain action scopes.
    """

    if not scopes:
        return API_READ_SCOPES
    normalized = tuple(sorted({str(scope).strip() for scope in scopes if str(scope).strip()}))
    return normalized or API_READ_SCOPES


def api_scope_grants(actual: Iterable[str], required_scope: str) -> bool:
    return required_scope in set(actual)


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


def _require_api_scopes(
    actual: Iterable[str],
    required: Iterable[str],
    *,
    key_id: Optional[str] = None,
    user_id: Optional[str] = None,
) -> None:
    missing = [scope for scope in required if not api_scope_grants(actual, scope)]
    if missing:
        raise ApiAuthError(
            "API key is missing required scope",
            status_code=403,
            key_id=key_id,
            user_id=user_id,
        )


def validate_api_key(
    db: Any,
    key: str,
    *,
    required_scopes: Iterable[str] = (),
) -> ApiKeyRecord:
    """Validate a Sleepwalker API key against the stored hashes."""

    if not is_plausible_api_key(key):
        raise ApiAuthError("Invalid API key")

    candidate_hash = hash_api_key(key)
    response = (
        db.table("api_keys")
        .select("id,user_id,name,key_hash,scopes,status,expires_at,revoked_at")
        .eq("key_hash", candidate_hash)
        .limit(1)
        .execute()
    )
    rows = response.data or []
    if not rows:
        raise ApiAuthError("Invalid API key")

    row = rows[0]
    stored_hash = str(row.get("key_hash") or "")
    if not hmac.compare_digest(stored_hash.encode("utf-8"), candidate_hash.encode("utf-8")):
        raise ApiAuthError("Invalid API key")

    key_id = str(row.get("id") or "")
    user_id = str(row.get("user_id") or "")
    if not key_id or not user_id:
        raise ApiAuthError("Invalid API key record", status_code=403)
    if row.get("status") != "active" or row.get("revoked_at"):
        raise ApiAuthError("API key has been revoked", status_code=403, key_id=key_id, user_id=user_id)

    expires_at = row.get("expires_at")
    expires_dt = _parse_timestamptz(expires_at)
    if expires_dt and expires_dt <= datetime.now(timezone.utc):
        raise ApiAuthError("API key has expired", status_code=403, key_id=key_id, user_id=user_id)

    scopes = normalize_api_scopes(row.get("scopes"))
    _require_api_scopes(scopes, required_scopes, key_id=key_id, user_id=user_id)

    try:
        db.table("api_keys").update({
            "last_used_at": datetime.now(timezone.utc).isoformat(),
        }).eq("id", key_id).execute()
    except Exception:
        pass

    return ApiKeyRecord(
        key_id=key_id,
        user_id=user_id,
        name=str(row.get("name") or "API key"),
        scopes=scopes,
        expires_at=expires_at,
    )


def _truncate(value: Optional[str], limit: int) -> Optional[str]:
    if value is None:
        return None
    text = str(value)
    return text if len(text) <= limit else text[:limit]


def bounded_audit_metadata(
    metadata: Optional[dict[str, Any]],
    max_chars: int = AUDIT_METADATA_MAX_CHARS,
) -> dict[str, Any]:
    """Return metadata small enough to store, or a marker when it is too big."""

    payload = metadata or {}
    try:
        encoded = json.dumps(payload, default=str)
    except (TypeError, ValueError):
        return {"truncated": True}
    if len(encoded) <= max_chars:
        return payload
    return {"truncated": True, "original_chars": len(encoded)}


# A client whose calls are refused, for example over its rate limit or with a revoked
# key, is written down once per key, reason and minute, so it cannot fill the audit table.
_REJECTION_AUDIT_SECONDS = 60.0
_rejection_audited_at: dict[tuple[str, str], float] = {}


def should_audit_rejection(credential_id: str, reason: str) -> bool:
    now = time.monotonic()
    key = (credential_id, reason)
    last = _rejection_audited_at.get(key)
    if last is not None and now - last < _REJECTION_AUDIT_SECONDS:
        return False
    if len(_rejection_audited_at) >= 1000:
        _rejection_audited_at.clear()
    _rejection_audited_at[key] = now
    return True


def record_api_audit_event(
    db: Any,
    *,
    key_id: Optional[str],
    user_id: Optional[str],
    endpoint: str,
    method: Optional[str] = None,
    success: bool,
    error_code: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> None:
    """Best-effort audit write. Never include raw keys or response bodies.

    Text fields and metadata are capped so one row stays small whatever the
    caller sends.
    """

    try:
        db.table("api_audit_events").insert({
            "key_id": key_id,
            "user_id": user_id,
            "endpoint": _truncate(endpoint, AUDIT_ENDPOINT_MAX_CHARS),
            "method": _truncate(method, AUDIT_METHOD_MAX_CHARS),
            "success": success,
            "error_code": _truncate(error_code, AUDIT_ERROR_CODE_MAX_CHARS),
            "metadata": bounded_audit_metadata(metadata),
        }).execute()
    except Exception:
        pass
