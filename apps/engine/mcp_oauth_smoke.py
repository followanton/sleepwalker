#!/usr/bin/env python3
"""Smoke-test the OAuth side of a running Sleepwalker MCP server.

Usage:
    MCP_OAUTH_SMOKE_BASE_URL=http://localhost:8002 python mcp_oauth_smoke.py

Without credentials this checks public metadata, CORS preflight and the
unauthenticated /mcp challenge, and (when MCP_OAUTH_SMOKE_REDIRECT_URI is set to
one of the server's MCP_OAUTH_REDIRECT_URIS) the approval page.

With MCP_OAUTH_SMOKE_TOKEN set to an MCP token of that server too, it goes on the
way an app does: it approves itself with the token, exchanges the code and lists
the tools with the token it was given. Set MCP_OAUTH_SMOKE_CLIENT_SECRET as well,
unless the server has MCP_OAUTH_ALLOW_PUBLIC_CLIENT=true. This leaves one more
token on the server; the last line says how to find and revoke it. Tokens are
never printed, and no redirect is followed.

By default it expects the server defaults: action tools visible at the MCP root
and OAuth advertising the action scopes needed to call them. For a server with
MCP_ENABLE_WRITE_TOOLS=false, set MCP_OAUTH_SMOKE_EXPECT_WRITE_TOOLS=false and
MCP_OAUTH_SMOKE_EXPECT_WRITE_SCOPES=false.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import sys
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


READ_ONLY_EXPECTED_TOOLS = {
    "list_sleepwalker_tests",
    "get_sleepwalker_summaries",
    "get_sleepwalker_test_results",
    "get_sleepwalker_reports_by_url",
    "get_sleepwalker_run_result",
    "get_sleepwalker_prompt_response",
    "get_sleepwalker_consistent_recommendations",
}
WRITE_TOOL_NAMES = {
    "create_sleepwalker_test",
    "update_sleepwalker_test",
    "delete_sleepwalker_test",
    "cancel_sleepwalker_visibility_run",
    "create_sleepwalker_visibility_run",
    "list_sleepwalker_visibility_runs",
    "get_sleepwalker_visibility_run_status",
    "list_sleepwalker_visibility_models",
    "serialize_sleepwalker_page_content",
    "suggest_sleepwalker_visibility_prompts",
    "discover_sleepwalker_content_trends",
    "score_sleepwalker_content",
    "create_sleepwalker_content_run",
    "list_sleepwalker_content_runs",
    "get_sleepwalker_content_run_status",
}
EXPECT_WRITE_TOOLS = (os.environ.get("MCP_OAUTH_SMOKE_EXPECT_WRITE_TOOLS") or "true").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
EXPECT_WRITE_SCOPES = (os.environ.get("MCP_OAUTH_SMOKE_EXPECT_WRITE_SCOPES") or "true").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
EXPECTED_TOOLS = set(READ_ONLY_EXPECTED_TOOLS)
EXPECTED_SCOPES = {"tests:read", "runs:read"}
ACTION_SCOPES = {
    "tests:write",
    "pages:content:serialize",
    "visibility:prompts:suggest",
    "visibility:runs:create",
    "content_intelligence:trends:discover",
    "content_intelligence:content:score",
    "content_intelligence:runs:create",
}
if EXPECT_WRITE_TOOLS:
    EXPECTED_TOOLS.update(WRITE_TOOL_NAMES)
if EXPECT_WRITE_SCOPES:
    EXPECTED_SCOPES.update(ACTION_SCOPES)
MCP_TOKEN_PREFIX = "sw_mcp_live_"


@dataclass(frozen=True)
class HttpResult:
    status: int
    headers: dict[str, str]
    body: bytes


class _NoRedirects(HTTPRedirectHandler):
    """The approval answers with a redirect to the app: read it, never follow it."""

    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None


_opener = build_opener(_NoRedirects())


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _request(url: str, *, method: str = "GET", headers: dict[str, str] | None = None, data: bytes | None = None) -> HttpResult:
    request = Request(url, data=data, headers=headers or {}, method=method)
    try:
        with _opener.open(request, timeout=20) as response:
            return HttpResult(response.status, dict(response.headers.items()), response.read())
    except HTTPError as exc:
        return HttpResult(exc.code, dict(exc.headers.items()), exc.read())
    except URLError as exc:
        raise RuntimeError(f"request failed: {url}: {exc}") from exc


def _post_form(url: str, fields: dict[str, str]) -> HttpResult:
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    return _request(url, method="POST", headers=headers, data=urlencode(fields).encode("ascii"))


def _json(result: HttpResult, label: str) -> dict[str, Any]:
    try:
        parsed = json.loads(result.body.decode("utf-8"))
    except Exception as exc:
        raise RuntimeError(f"{label} did not return valid JSON") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError(f"{label} returned unexpected JSON payload")
    return parsed


def _header(result: HttpResult, name: str) -> str:
    wanted = name.lower()
    for key, value in result.headers.items():
        if key.lower() == wanted:
            return value
    return ""


def _assert(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _assert_exact_scopes(actual: set[str], label: str) -> None:
    missing = EXPECTED_SCOPES - actual
    extra = actual - EXPECTED_SCOPES
    _assert(
        not missing and not extra,
        f"{label} scopes mismatch: missing={sorted(missing)} extra={sorted(extra)}",
    )


def _authorize_params(resource_url: str, redirect_uri: str, client_id: str, verifier: str) -> dict[str, str]:
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii")
    return {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "resource": resource_url,
        "scope": " ".join(sorted(EXPECTED_SCOPES)),
        "state": "oauth-smoke",
        "code_challenge": challenge.rstrip("="),
        "code_challenge_method": "S256",
    }


def _connect_as_an_app(base_url: str, params: dict[str, str], verifier: str, token: str) -> str:
    """Approve this script with token and use the token it gets. Returns how the new token starts."""

    authorize_url = f"{base_url}/oauth/authorize"
    unknown = MCP_TOKEN_PREFIX + secrets.token_urlsafe(32)
    _assert(_post_form(authorize_url, {**params, "mcp_token": unknown}).status == 401, "an unknown token was not refused")
    approved = _post_form(authorize_url, {**params, "mcp_token": token})
    _assert(approved.status == 302, f"the approval page refused the token (HTTP {approved.status})")
    answer = parse_qs(urlsplit(_header(approved, "location")).query)
    _assert(answer.get("state") == [params["state"]] and bool(answer.get("code")), "approval did not return a code")

    exchange = {
        "grant_type": "authorization_code",
        "code": answer["code"][0],
        "redirect_uri": params["redirect_uri"],
        "resource": params["resource"],
        "client_id": params["client_id"],
        "code_verifier": verifier,
    }
    client_secret = _env("MCP_OAUTH_SMOKE_CLIENT_SECRET")
    if client_secret:
        exchange["client_secret"] = client_secret
    result = _post_form(f"{base_url}/oauth/token", exchange)
    _assert(result.status == 200, f"the code exchange failed (HTTP {result.status})")
    issued = str(_json(result, "token response").get("access_token") or "")
    _assert(issued.startswith(MCP_TOKEN_PREFIX) and issued != token, "the exchange did not return a new token")
    _assert(_post_form(f"{base_url}/oauth/token", exchange).status == 400, "a code could be used twice")
    renewed = _post_form(authorize_url, {**params, "mcp_token": issued})
    _assert(renewed.status == 403, "an app could approve itself again with its own token")

    listed = _request(
        params["resource"],
        method="POST",
        headers={
            "Authorization": f"Bearer {issued}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        },
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}).encode("ascii"),
    )
    body = listed.body.decode("utf-8", errors="replace")
    _assert(
        listed.status == 200 and all(f'"{name}"' in body for name in EXPECTED_TOOLS),
        f"the new token cannot list the tools (HTTP {listed.status})",
    )
    return issued[: len(MCP_TOKEN_PREFIX) + 8]


def main() -> int:
    base_url = _env("MCP_OAUTH_SMOKE_BASE_URL", "http://localhost:8002").rstrip("/")
    resource_url = _env("MCP_OAUTH_SMOKE_RESOURCE_URL", f"{base_url}/mcp").rstrip("/")
    redirect_uri = _env("MCP_OAUTH_SMOKE_REDIRECT_URI")
    client_id = _env("MCP_OAUTH_SMOKE_CLIENT_ID", "sleepwalker-local")
    origin = _env("MCP_OAUTH_SMOKE_ORIGIN", "http://localhost:3000")
    expect_cimd = _env("MCP_OAUTH_SMOKE_EXPECT_CIMD").lower() in {"1", "true", "yes", "on"}

    health = _json(_request(f"{base_url}/health"), "health")
    _assert(health.get("status") == "healthy", "health status is not healthy")

    root = _json(_request(f"{base_url}/"), "root")
    tools = set(root.get("tools") or [])
    _assert(tools == EXPECTED_TOOLS, f"unexpected tool surface: missing={sorted(EXPECTED_TOOLS - tools)} extra={sorted(tools - EXPECTED_TOOLS)}")

    auth_metadata = _json(_request(f"{base_url}/.well-known/oauth-authorization-server"), "authorization metadata")
    auth_scopes = set(auth_metadata.get("scopes_supported") or [])
    _assert(auth_metadata.get("issuer") == base_url, "issuer does not match base URL")
    _assert(auth_metadata.get("authorization_endpoint") == f"{base_url}/oauth/authorize", "authorization endpoint mismatch")
    _assert(auth_metadata.get("token_endpoint") == f"{base_url}/oauth/token", "token endpoint mismatch")
    _assert("authorization_code" in set(auth_metadata.get("grant_types_supported") or []), "authorization_code grant missing")
    _assert("S256" in set(auth_metadata.get("code_challenge_methods_supported") or []), "S256 PKCE support missing")
    _assert_exact_scopes(auth_scopes, "authorization metadata")
    if not EXPECT_WRITE_SCOPES:
        unexpected_write_scopes = auth_scopes & ACTION_SCOPES
        _assert(not unexpected_write_scopes, f"write scopes should not be advertised in OAuth metadata: {sorted(unexpected_write_scopes)}")
    if expect_cimd:
        _assert(auth_metadata.get("client_id_metadata_document_supported") is True, "CIMD support is not advertised")
        _assert("none" in set(auth_metadata.get("token_endpoint_auth_methods_supported") or []), "public token auth method missing")

    resource_metadata = _json(_request(f"{base_url}/.well-known/oauth-protected-resource/mcp"), "protected resource metadata")
    resource_scopes = set(resource_metadata.get("scopes_supported") or [])
    _assert(resource_metadata.get("resource") == resource_url, "protected resource URL mismatch")
    _assert(resource_metadata.get("authorization_servers") == [base_url], "authorization server mismatch")
    _assert(resource_metadata.get("resource_name") == "Sleepwalker", "resource_name should be Sleepwalker")
    _assert_exact_scopes(resource_scopes, "protected resource metadata")
    if not EXPECT_WRITE_SCOPES:
        unexpected_resource_write_scopes = resource_scopes & ACTION_SCOPES
        _assert(
            not unexpected_resource_write_scopes,
            f"write scopes should not be advertised in protected resource metadata: {sorted(unexpected_resource_write_scopes)}",
        )

    challenge = _request(resource_url, method="HEAD")
    www_authenticate = _header(challenge, "www-authenticate")
    _assert(challenge.status == 401, "unauthenticated /mcp should return 401")
    _assert("resource_metadata=" in www_authenticate, "WWW-Authenticate resource_metadata missing")
    _assert("/.well-known/oauth-protected-resource/mcp" in www_authenticate, "WWW-Authenticate metadata URL missing")

    cors_headers = {
        "Origin": origin,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type,mcp-protocol-version",
    }
    cors_mcp = _request(resource_url, method="OPTIONS", headers=cors_headers)
    _assert(cors_mcp.status == 200, "/mcp CORS preflight failed")
    _assert(_header(cors_mcp, "access-control-allow-origin") == origin, "/mcp CORS origin mismatch")
    _assert(
        "mcp-protocol-version" in _header(cors_mcp, "access-control-allow-headers").lower(),
        "/mcp CORS protocol header missing",
    )

    cors_authorize = _request(f"{base_url}/oauth/authorize", method="OPTIONS", headers=cors_headers)
    _assert(cors_authorize.status == 200, "/oauth/authorize CORS preflight failed")
    _assert(_header(cors_authorize, "access-control-allow-origin") == origin, "/oauth/authorize CORS origin mismatch")

    if not redirect_uri:
        print(
            "SKIP: authorize page check (set MCP_OAUTH_SMOKE_REDIRECT_URI to one of the "
            "server's MCP_OAUTH_REDIRECT_URIS to include it)"
        )
        print(f"PASS: OAuth metadata, CORS and challenge are ready at {base_url}")
        return 0

    verifier = secrets.token_urlsafe(48)
    params = _authorize_params(resource_url, redirect_uri, client_id, verifier)
    authorize = _request(f"{base_url}/oauth/authorize?{urlencode(params)}")
    authorize_html = authorize.body.decode("utf-8", errors="replace")
    _assert(authorize.status == 200, "approval page did not return 200")
    _assert("<title>Connect Sleepwalker</title>" in authorize_html, "approval page title missing")
    _assert("frame-ancestors 'none'" in _header(authorize, "content-security-policy"), "approval page can be framed")
    _assert('name="mcp_token"' in authorize_html, "the approval page does not ask for an MCP token")
    if EXPECT_WRITE_SCOPES:
        _assert("requesting access to this Sleepwalker server" in authorize_html, "action authorization copy missing")
        _assert("Run page analysis, prompt suggestions, AI Visibility, and Content Intelligence actions." in authorize_html, "action scope explanation missing")
        _assert("Create, change and delete saved tests, also ones that run on a schedule." in authorize_html, "saved test scope explanation missing")
        _assert("Use credits and your AI provider keys when actions run." in authorize_html, "credit usage explanation missing")
        _assert("This connection cannot create runs" not in authorize_html, "read-only limitation is shown for action scopes")
    else:
        _assert("requesting read-only access to this Sleepwalker server" in authorize_html, "read-only authorization copy missing")
        _assert("This connection cannot create runs, spend credits, or change saved tests." in authorize_html, "read-only limitation copy missing")

    token = _env("MCP_OAUTH_SMOKE_TOKEN")
    if not token:
        print("SKIP: approval and code exchange (set MCP_OAUTH_SMOKE_TOKEN to an MCP token to include them)")
        print(f"PASS: OAuth metadata, CORS, challenge, and approval page are ready at {base_url}")
        return 0

    starts_with = _connect_as_an_app(base_url, params, verifier, token)
    print(f"PASS: OAuth metadata, CORS, challenge, approval, and code exchange work at {base_url}")
    print(f"This check left a token on the server that starts with {starts_with}. Find its id and revoke it:")
    print("  python manage.py tokens list")
    print("  python manage.py tokens revoke <id>")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1)
