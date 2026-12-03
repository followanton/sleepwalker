"""HTTP helpers for the full app tests: Supabase Auth and PostgREST, and the engine.

Every endpoint, header and field used here comes from the code that serves it:

- Supabase Auth (GoTrue) behind the local stack's gateway: /auth/v1/admin/users,
  /auth/v1/token?grant_type=password, /auth/v1/signup, /auth/v1/health. The
  gateway wants the key in the apikey header; JWT keys also go in Authorization.
- PostgREST: /rest/v1/<table>, with the user's access token so row level
  security applies, exactly like the console (apps/console/src/App.vue inserts
  saved tests this way).
- The engine: apps/engine/engine_service.py. Signed-in users and API keys both
  authenticate with "Authorization: Bearer ..." (_require_public_api_auth).

Failures raise AssertionError with masked text, so a response body that echoes
a token never reaches the report unmasked.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx

from e2e_support import redaction
from e2e_support.checks import credit_amount


def looks_like_jwt(value: str) -> bool:
    return value.count(".") == 2 and value.startswith("eyJ")


def supabase_headers(key: str, token: str | None = None) -> dict[str, str]:
    """Headers for the Supabase gateway: the project key, plus a bearer token.

    Legacy JWT keys work as the bearer too. The newer sb_publishable_ and
    sb_secret_ keys are not JWTs, so they only go in apikey.
    """

    headers = {"apikey": key}
    bearer = token or (key if looks_like_jwt(key) else None)
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    return headers


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _describe(response: httpx.Response) -> str:
    try:
        body = response.text
    except Exception:  # pragma: no cover - a body that cannot be decoded
        body = "<unreadable body>"
    return redaction.mask(body)[:1200]


class Http:
    """A small JSON client for one base URL."""

    def __init__(self, base_url: str, *, timeout: float = 60.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = httpx.Client(base_url=self.base_url, timeout=timeout, follow_redirects=False)

    def close(self) -> None:
        self._client.close()

    def request(
        self,
        method: str,
        path: str,
        *,
        headers: Mapping[str, str] | None = None,
        json: Any = None,
        params: Mapping[str, Any] | None = None,
        expect: Iterable[int] = (200,),
        timeout: float | None = None,
    ) -> httpx.Response:
        try:
            response = self._client.request(
                method,
                path,
                headers=dict(headers or {}),
                json=json,
                params={key: value for key, value in (params or {}).items() if value is not None},
                timeout=timeout if timeout is not None else httpx.USE_CLIENT_DEFAULT,
            )
        except httpx.HTTPError as exc:
            raise AssertionError(f"{method} {self.base_url}{path} failed: {redaction.mask(exc)}") from None
        allowed = tuple(expect)
        if response.status_code not in allowed:
            raise AssertionError(
                f"{method} {self.base_url}{path} returned {response.status_code}, expected "
                f"{' or '.join(map(str, allowed))}: {_describe(response)}"
            )
        return response

    def json(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self.request(method, path, **kwargs)
        try:
            return response.json()
        except ValueError:
            raise AssertionError(f"{method} {path} did not return JSON: {_describe(response)}") from None


def reachable(url: str, *, timeout: float = 5.0, headers: Mapping[str, str] | None = None) -> tuple[bool, str]:
    """Whether a GET on url answers 2xx, with a short reason when it does not."""

    try:
        response = httpx.get(url, timeout=timeout, headers=dict(headers or {}), follow_redirects=False)
    except httpx.HTTPError as exc:
        return False, type(exc).__name__
    if 200 <= response.status_code < 300:
        return True, ""
    return False, f"HTTP {response.status_code}"


def wait_until(check: Callable[[], Any], *, timeout: float, interval: float, what: str) -> Any:
    """Call check until it returns something truthy, or fail after timeout."""

    deadline = time.monotonic() + timeout
    last: Any = None
    while True:
        last = check()
        if last:
            return last
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out after {timeout:.0f}s waiting for {what}")
        time.sleep(interval)


def poll_run(
    engine: Http,
    path: str,
    *,
    headers: Mapping[str, str],
    terminal: Iterable[str],
    timeout: float,
    interval: float = 5.0,
    params: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Poll a run status endpoint until the run reaches a terminal status."""

    terminal_set = frozenset(terminal)
    deadline = time.monotonic() + timeout
    seen: list[str] = []
    while True:
        data = engine.json("GET", path, headers=headers, params=params)
        status = str(data.get("status") or "")
        if not seen or seen[-1] != status:
            seen.append(status)
        if status in terminal_set:
            return data
        if time.monotonic() > deadline:
            raise AssertionError(f"{path} did not finish within {timeout:.0f}s (statuses seen: {', '.join(seen)})")
        time.sleep(interval)


@dataclass
class Account:
    user_id: str
    email: str
    password: str
    access_token: str
    created_with: str  # "admin" or "signup"


# The scopes the console requests when "Allow actions" is on
# (apps/console/src/components/access/ApiAccessPanel.vue and McpAccessPanel.vue).
READ_SCOPES = ["tests:read", "runs:read"]
ACTION_SCOPES = [
    "visibility:runs:create",
    "content_intelligence:runs:create",
    "pages:content:serialize",
    "visibility:prompts:suggest",
    "content_intelligence:trends:discover",
    "content_intelligence:content:score",
]
API_KEYS_PATH = "/v1/api/keys"
MCP_TOKENS_PATH = "/v1/mcp/tokens"


@dataclass
class Credential:
    id: str
    secret: str
    record: dict[str, Any]


def create_credential(engine: Http, account: Account, path: str, name: str, scopes: list[str]) -> Credential:
    """Create an API key or an MCP token as the signed-in user, like the console does.

    engine_service.py: create_api_key returns {key, key_record} and
    create_mcp_token returns {token, token_record}. The raw value is shown once.
    """

    body: dict[str, Any] = {"name": name, "scopes": scopes}
    if path == API_KEYS_PATH:
        body["expires_at"] = None
    data = engine.json("POST", path, headers=bearer(account.access_token), json=body)
    secret_field, record_field = ("key", "key_record") if path == API_KEYS_PATH else ("token", "token_record")
    secret = str(data.get(secret_field) or "")
    redaction.register(secret)
    record = data.get(record_field) or {}
    return Credential(id=str(record.get("id") or ""), secret=secret, record=record)


def revoke_credential(engine: Http, account: Account, path: str, credential_id: str) -> None:
    """POST /v1/api/keys/{id}/revoke or /v1/mcp/tokens/{id}/revoke as the owner."""

    engine.request("POST", f"{path}/{credential_id}/revoke", headers=bearer(account.access_token))


def available_credits(engine: Http, token: str) -> Decimal:
    """credits.available_credit_units from GET /v1/usage (_get_usage_summary_for_user)."""

    usage = engine.json("GET", "/v1/usage", headers=bearer(token), params={"recent_limit": 1})
    return credit_amount(usage["credits"]["available_credit_units"], "available_credit_units")
