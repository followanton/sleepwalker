#!/usr/bin/env python3
"""Exercise the MCP server's real Streamable HTTP protocol without external I/O.

This smoke imports the real ASGI application and sends real MCP ``initialize``,
``tools/list``, and ``tools/call`` JSON-RPC requests through the application's
lifespan and Streamable HTTP session manager. Token checks, scopes, the rate limit
and audit rows are the server's own, on the in-memory database of fake_database.py;
the engine is replaced by a recorder.

It never contacts PostgreSQL, the engine, or another network service, and it does
not invoke a provider or use credits.

Run from ``apps/engine`` with ``python -m tests.mcp_protocol_smoke``.
"""

from __future__ import annotations

import json
import os
import secrets
import socket
from importlib.metadata import version
from typing import Any

import requests
from fastapi.testclient import TestClient

EXPECTED_TOOLS = {
    "cancel_sleepwalker_visibility_run",
    "create_sleepwalker_content_run",
    "create_sleepwalker_test",
    "create_sleepwalker_visibility_run",
    "delete_sleepwalker_test",
    "discover_sleepwalker_content_trends",
    "get_sleepwalker_consistent_recommendations",
    "get_sleepwalker_content_run_status",
    "get_sleepwalker_prompt_response",
    "get_sleepwalker_reports_by_url",
    "get_sleepwalker_run_result",
    "get_sleepwalker_summaries",
    "get_sleepwalker_test_results",
    "get_sleepwalker_visibility_run_status",
    "list_sleepwalker_content_runs",
    "list_sleepwalker_tests",
    "list_sleepwalker_visibility_models",
    "list_sleepwalker_visibility_runs",
    "score_sleepwalker_content",
    "serialize_sleepwalker_page_content",
    "suggest_sleepwalker_visibility_prompts",
    "update_sleepwalker_test",
}
PROTOCOL_VERSION = "2025-11-25"
TEST_BASE_URL = "http://localhost:8002"
TEST_TOKEN = "sw_mcp_live_" + ("x" * 40)
READ_ONLY_TOKEN = "sw_mcp_live_" + ("y" * 40)
SAVED_TEST_ID = "33333333-3333-4333-8333-333333333333"


def _fail_external_call(*_args: Any, **_kwargs: Any) -> Any:
    raise AssertionError("protocol smoke attempted an external network or engine call")


def _require(condition: bool, message: Any) -> None:
    """Raise even when Python assertions are optimized out."""

    if not condition:
        raise AssertionError(message)


def _protocol_payload(response: Any) -> dict[str, Any]:
    """Decode one JSON-RPC payload from JSON or an SSE message response."""

    content_type = response.headers.get("content-type", "").lower()
    if content_type.startswith("application/json"):
        payload = response.json()
        if not isinstance(payload, dict):
            raise AssertionError(
                f"expected a JSON object, got {type(payload).__name__}"
            )
        return payload

    payloads = []
    for line in response.text.splitlines():
        if line.startswith("data:"):
            payloads.append(json.loads(line.removeprefix("data:").strip()))
    if len(payloads) != 1 or not isinstance(payloads[0], dict):
        raise AssertionError(
            f"expected one SSE JSON-RPC object, got {len(payloads)} payloads"
        )
    return payloads[0]


def _tool_result_payload(result: dict[str, Any]) -> dict[str, Any]:
    """Decode a structured or text JSON object from a raw tools/call result."""

    _require(result.get("isError") is not True, result)
    for key in ("structuredContent", "structured_content"):
        structured = result.get(key)
        if isinstance(structured, dict):
            return structured

    for item in result.get("content") or []:
        if not isinstance(item, dict) or not item.get("text"):
            continue
        try:
            parsed = json.loads(item["text"])
        except (TypeError, ValueError):
            continue
        if isinstance(parsed, dict):
            return parsed
    raise AssertionError("tools/call did not return a structured or text JSON object")


def main() -> int:
    # Keep the TestClient host and origin inside the SDK's DNS-rebinding
    # protections. No .env file is read, and the internal secret is a fresh
    # random value because the server refuses to start without a strong one.
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    os.environ["ENGINE_INTERNAL_MCP_SECRET"] = secrets.token_hex(32)
    os.environ["MCP_ENABLE_WRITE_TOOLS"] = "true"
    os.environ["MCP_ALLOWED_HOSTS"] = "localhost:*"
    os.environ["MCP_ALLOWED_ORIGINS"] = "http://localhost:*"

    # Deny outbound socket connections before importing production code. The
    # requests guard gives a clearer failure at the current engine boundary;
    # the socket guard also covers future httpx/urllib/raw-TCP initialization.
    socket.socket.connect = _fail_external_call
    socket.socket.connect_ex = _fail_external_call
    requests.sessions.Session.request = _fail_external_call

    import mcp_server_cloud as server
    from mcp_security import DEFAULT_MCP_SCOPES, hash_mcp_token
    from mcp_tools import OUTSIDE_TEXT_NOTICE
    from sleepwalker.ac_models import (
        visibility_model_catalog_payload,
        visibility_model_roles_payload,
    )
    from tests.fake_database import FakeDatabase

    def _token(name: str, raw_token: str, scopes: tuple[str, ...]) -> dict[str, Any]:
        return {
            "id": name,
            "user_id": "protocol-smoke-user",
            "name": name,
            "token_hash": hash_mcp_token(raw_token),
            "scopes": list(scopes),
            "status": "active",
        }

    database = FakeDatabase(
        profiles=[{"id": "protocol-smoke-user", "suspended_at": None}],
        mcp_tokens=[
            _token("protocol-smoke-token", TEST_TOKEN, server.MCP_OAUTH_SUPPORTED_SCOPES),
            _token("read-only-token", READ_ONLY_TOKEN, DEFAULT_MCP_SCOPES),
        ],
    )
    engine_calls: list[tuple[str, dict[str, Any]]] = []
    expected_model_payload = {
        "visibility_models": {
            "platforms": visibility_model_catalog_payload(),
            "roles": visibility_model_roles_payload(),
        }
    }
    engine_answers = {
        "/v1/internal/mcp/visibility/models": expected_model_payload,
        "/v1/internal/mcp/runs/summaries": {"summaries": []},
    }

    def _call_engine(path: str, payload: dict[str, Any]) -> dict[str, Any]:
        engine_calls.append((path, payload))
        return engine_answers[path]

    server.get_database = lambda: database
    server._call_engine_internal = _call_engine

    headers = {
        "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {TEST_TOKEN}",
        "Content-Type": "application/json",
        "Origin": TEST_BASE_URL,
    }
    initialize_request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "sleepwalker-protocol-smoke", "version": "1"},
        },
    }

    with TestClient(server.app, base_url=TEST_BASE_URL) as client:
        unauthenticated_headers = dict(headers)
        unauthenticated_headers.pop("Authorization")
        unauthenticated_response = client.post(
            "/mcp", headers=unauthenticated_headers, json=initialize_request
        )
        _require(
            unauthenticated_response.status_code == 401,
            unauthenticated_response.text,
        )

        for overrides, expected_status in [
            ({"Host": "attacker.example.test"}, 421),
            ({"Origin": "https://attacker.example.test"}, 403),
        ]:
            rejected = client.post("/mcp", headers={**headers, **overrides}, json=initialize_request)
            _require(rejected.status_code == expected_status, rejected.text)
        _require(engine_calls == [], "Rejected transport reached the engine")

        initialize_response = client.post(
            "/mcp", headers=headers, json=initialize_request
        )
        _require(initialize_response.status_code == 200, initialize_response.text)
        initialize_payload = _protocol_payload(initialize_response)
        _require(initialize_payload.get("jsonrpc") == "2.0", initialize_payload)
        _require(initialize_payload.get("id") == 1, initialize_payload)
        _require("error" not in initialize_payload, initialize_payload)
        initialize_result = initialize_payload.get("result") or {}
        _require(
            initialize_result.get("protocolVersion") == PROTOCOL_VERSION,
            initialize_result,
        )
        _require(
            (initialize_result.get("serverInfo") or {}).get("name")
            == "Sleepwalker MCP",
            initialize_result,
        )

        protocol_headers = dict(headers)
        protocol_headers["Mcp-Protocol-Version"] = PROTOCOL_VERSION
        session_id = initialize_response.headers.get("mcp-session-id")
        if session_id:
            protocol_headers["Mcp-Session-Id"] = session_id

        initialized_response = client.post(
            "/mcp",
            headers=protocol_headers,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        )
        _require(initialized_response.status_code == 202, initialized_response.text)

        tools_response = client.post(
            "/mcp",
            headers=protocol_headers,
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        )
        _require(tools_response.status_code == 200, tools_response.text)
        tools_payload = _protocol_payload(tools_response)
        _require(tools_payload.get("jsonrpc") == "2.0", tools_payload)
        _require(tools_payload.get("id") == 2, tools_payload)
        _require("error" not in tools_payload, tools_payload)
        tools = (tools_payload.get("result") or {}).get("tools") or []
        tool_names = {tool.get("name") for tool in tools}
        _require(
            tool_names == EXPECTED_TOOLS,
            {
                "missing": sorted(EXPECTED_TOOLS - tool_names),
                "extra": sorted(tool_names - EXPECTED_TOOLS),
            },
        )

        def call_tool(request_id: int, name: str, arguments: dict[str, Any], token: str = TEST_TOKEN) -> dict[str, Any]:
            response = client.post(
                "/mcp",
                headers={**protocol_headers, "Authorization": f"Bearer {token}"},
                json={
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "method": "tools/call",
                    "params": {"name": name, "arguments": arguments},
                },
            )
            _require(response.status_code == 200, response.text)
            payload = _protocol_payload(response)
            _require(payload.get("jsonrpc") == "2.0", payload)
            _require(payload.get("id") == request_id, payload)
            _require("error" not in payload, payload)
            return payload.get("result") or {}

        models = call_tool(3, "list_sleepwalker_visibility_models", {})
        _require(_tool_result_payload(models) == expected_model_payload, models)

        # A tool that passes on text from web pages says so in its answer.
        summaries = call_tool(4, "get_sleepwalker_summaries", {"days": 7}, READ_ONLY_TOKEN)
        _require(
            _tool_result_payload(summaries) == {"text_notice": OUTSIDE_TEXT_NOTICE, "summaries": []},
            summaries,
        )

        # A read-only token cannot change saved tests: the engine is never asked.
        refused = call_tool(5, "delete_sleepwalker_test", {"test_id": SAVED_TEST_ID}, READ_ONLY_TOKEN)
        _require(refused.get("isError") is True, refused)
        _require("missing required scope" in refused["content"][0]["text"], refused)

    _require(
        engine_calls
        == [
            (
                "/v1/internal/mcp/visibility/models",
                {
                    "user_id": "protocol-smoke-user",
                    "token_id": "protocol-smoke-token",
                },
            ),
            (
                "/v1/internal/mcp/runs/summaries",
                {
                    "user_id": "protocol-smoke-user",
                    "token_id": "read-only-token",
                    "days": 7,
                    "limit": 50,
                },
            ),
        ],
        engine_calls,
    )
    audit_rows = [
        (row["token_id"], row["tool_name"], row["success"], row["error_code"])
        for row in database.tables["mcp_audit_events"]
    ]
    _require(
        audit_rows
        == [
            ("protocol-smoke-token", "list_sleepwalker_visibility_models", True, None),
            ("read-only-token", "get_sleepwalker_summaries", True, None),
            ("read-only-token", "delete_sleepwalker_test", False, "McpScopeError"),
        ],
        audit_rows,
    )

    print(
        "PASS: MCP server initialized over Streamable HTTP, listed "
        f"{len(EXPECTED_TOOLS)} tools, serialized the model catalog, and refused "
        f"a write with a read-only token, with mcp {version('mcp')}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
