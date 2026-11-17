#!/usr/bin/env python3
"""Smoke-test a running Sleepwalker MCP server's OAuth readiness without credentials.

Usage:
    MCP_OAUTH_SMOKE_BASE_URL=http://localhost:8002 python mcp_oauth_smoke.py

This checks public metadata, CORS preflight, the unauthenticated /mcp challenge,
and (when MCP_OAUTH_SMOKE_REDIRECT_URI is set to one of the server's
MCP_OAUTH_REDIRECT_URIS) the authorize-page shape. It does not perform a user
login or exchange an authorization code.

By default it expects the server defaults: action tools visible at the MCP root
and OAuth advertising the action scopes needed to call them. For a server with
MCP_ENABLE_WRITE_TOOLS=false, set MCP_OAUTH_SMOKE_EXPECT_WRITE_TOOLS=false and
MCP_OAUTH_SMOKE_EXPECT_WRITE_SCOPES=false.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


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
LEGACY_WRITE_SCOPES = {"runs:write"}
ACTION_SCOPES = {
    "pages:content:serialize",
    "visibility:prompts:suggest",
    "visibility:runs:create",
    "content_intelligence:trends:discover",
    "content_intelligence:content:score",
    "content_intelligence:runs:create",
}
WRITE_SCOPES = ACTION_SCOPES | LEGACY_WRITE_SCOPES
if EXPECT_WRITE_TOOLS:
    EXPECTED_TOOLS.update(WRITE_TOOL_NAMES)
if EXPECT_WRITE_SCOPES:
    EXPECTED_SCOPES.update(ACTION_SCOPES)
DEFAULT_CODE_CHALLENGE = "KxmIAJqEorYQO156PWswKSFRQ_A47d7s8U9AZzD77kU"


@dataclass(frozen=True)
class HttpResult:
    status: int
    headers: dict[str, str]
    body: bytes


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _request(url: str, *, method: str = "GET", headers: dict[str, str] | None = None, data: bytes | None = None) -> HttpResult:
    request = Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urlopen(request, timeout=20) as response:
            return HttpResult(response.status, dict(response.headers.items()), response.read())
    except HTTPError as exc:
        return HttpResult(exc.code, dict(exc.headers.items()), exc.read())
    except URLError as exc:
        raise RuntimeError(f"request failed: {url}: {exc}") from exc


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


def _authorize_url(base_url: str, resource_url: str, redirect_uri: str, client_id: str) -> str:
    requested_scopes = " ".join(sorted(EXPECTED_SCOPES))
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "resource": resource_url,
            "scope": requested_scopes,
            "state": "oauth-smoke",
            "code_challenge": DEFAULT_CODE_CHALLENGE,
            "code_challenge_method": "S256",
        }
    )
    return f"{base_url}/oauth/authorize?{query}"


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
    _assert(root.get("excluded_test_types") == ["technical_monitoring"], "technical_monitoring exclusion is missing")

    auth_metadata = _json(_request(f"{base_url}/.well-known/oauth-authorization-server"), "authorization metadata")
    auth_scopes = set(auth_metadata.get("scopes_supported") or [])
    _assert(auth_metadata.get("issuer") == base_url, "issuer does not match base URL")
    _assert(auth_metadata.get("authorization_endpoint") == f"{base_url}/oauth/authorize", "authorization endpoint mismatch")
    _assert(auth_metadata.get("token_endpoint") == f"{base_url}/oauth/token", "token endpoint mismatch")
    _assert("authorization_code" in set(auth_metadata.get("grant_types_supported") or []), "authorization_code grant missing")
    _assert("S256" in set(auth_metadata.get("code_challenge_methods_supported") or []), "S256 PKCE support missing")
    _assert_exact_scopes(auth_scopes, "authorization metadata")
    if EXPECT_WRITE_SCOPES:
        unexpected_legacy_scopes = auth_scopes & LEGACY_WRITE_SCOPES
        _assert(not unexpected_legacy_scopes, f"legacy write scopes should not be advertised in OAuth metadata: {sorted(unexpected_legacy_scopes)}")
    if not EXPECT_WRITE_SCOPES:
        unexpected_write_scopes = auth_scopes & WRITE_SCOPES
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
    if EXPECT_WRITE_SCOPES:
        unexpected_resource_legacy_scopes = resource_scopes & LEGACY_WRITE_SCOPES
        _assert(
            not unexpected_resource_legacy_scopes,
            f"legacy write scopes should not be advertised in protected resource metadata: {sorted(unexpected_resource_legacy_scopes)}",
        )
    if not EXPECT_WRITE_SCOPES:
        unexpected_resource_write_scopes = resource_scopes & WRITE_SCOPES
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

    authorize = _request(_authorize_url(base_url, resource_url, redirect_uri, client_id))
    authorize_html = authorize.body.decode("utf-8", errors="replace")
    _assert(authorize.status == 200, "authorize page did not return 200")
    _assert("<title>Connect Sleepwalker</title>" in authorize_html, "authorize page title missing")
    _assert("frame-ancestors 'none'" in _header(authorize, "content-security-policy"), "authorize page can be framed")
    if EXPECT_WRITE_SCOPES:
        _assert("requesting access to your Sleepwalker workspace" in authorize_html, "action authorization copy missing")
        _assert("Run page analysis, prompt suggestions, AI Visibility, and Content Intelligence actions." in authorize_html, "action scope explanation missing")
        _assert("Use your credit balance when actions run." in authorize_html, "credit usage explanation missing")
        _assert("This connection cannot create runs" not in authorize_html, "read-only limitation is shown for action scopes")
    else:
        _assert("requesting read-only access to your Sleepwalker workspace" in authorize_html, "read-only authorization copy missing")
        _assert("This connection cannot create runs, spend credits, or change account settings." in authorize_html, "read-only limitation copy missing")
    _assert("Paste a Sleepwalker MCP token" not in authorize_html, "legacy token-paste UI is visible")

    print(f"PASS: OAuth metadata, CORS, challenge, and authorize page are ready at {base_url}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1)
