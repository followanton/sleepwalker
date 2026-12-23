#!/usr/bin/env python3
"""Smoke-test a running Sleepwalker MCP server over Streamable HTTP.

Usage:
    MCP_SMOKE_URL=http://localhost:8002/mcp python mcp_cloud_smoke.py

The script prompts for the token with hidden input if MCP_SMOKE_TOKEN is unset.
Prefer the prompt so the token is not stored in shell history.

The token is never printed. On the server, "python manage.py tokens" creates and
revokes tokens. Set MCP_SMOKE_EXPECT_WRITE_TOOLS=false when the server runs with
MCP_ENABLE_WRITE_TOOLS=false.
"""

from __future__ import annotations

import asyncio
import getpass
import json
import os
import sys
from datetime import timedelta
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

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
EXPECT_WRITE_TOOLS = (os.environ.get("MCP_SMOKE_EXPECT_WRITE_TOOLS") or "true").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
EXPECTED_TOOLS = set(READ_ONLY_EXPECTED_TOOLS)
if EXPECT_WRITE_TOOLS:
    EXPECTED_TOOLS.update(WRITE_TOOL_NAMES)
EXPECTED_VISIBILITY_MODELS = {
    "perplexity": (
        ("sonar", True, "standard", "1.00"),
    ),
    "openai": (
        ("gpt-6-luna", True, "standard", "1.00"),
        ("gpt-6.2-sol", False, "latest", "6.00"),
        ("gpt-6.1-sol", False, "prior", "6.00"),
        ("gpt-6.1-terra", False, "standard", "3.00"),
        ("gpt-5.6-terra", False, "prior", "6.00"),
        ("gpt-5.4-mini", False, "prior", "1.00"),
    ),
    "grok": (
        ("grok-4.3", True, "prior", "6.00"),
        ("grok-4.7", False, "latest", "15.00"),
    ),
    "gemini": (
        ("gemini-3.8-flash", True, "standard", "3.00"),
        ("gemini-4-argon", False, "latest", "4.00"),
        ("gemini-3.6-flash", False, "prior", "2.00"),
        ("gemini-3.5-flash-lite", False, "lite", "1.00"),
    ),
}
EXPECTED_VISIBILITY_MODEL_ROLES = {
    "perplexity": {"default": "sonar", "latest": "sonar", "prior": "sonar"},
    "openai": {
        "default": "gpt-6-luna",
        "latest": "gpt-6.2-sol",
        "prior": "gpt-6.1-sol",
    },
    "grok": {
        "default": "grok-4.3",
        "latest": "grok-4.7",
        "prior": "grok-4.3",
    },
    "gemini": {
        "default": "gemini-3.8-flash",
        "latest": "gemini-4-argon",
        "prior": "gemini-3.6-flash",
    },
}


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _tool_payload(result: Any, label: str) -> dict[str, Any]:
    if getattr(result, "isError", False):
        raise RuntimeError(f"{label} returned an MCP error")

    for attr in ("structuredContent", "structured_content"):
        structured = getattr(result, attr, None)
        if isinstance(structured, dict):
            return structured

    for item in getattr(result, "content", []) or []:
        text = getattr(item, "text", None)
        if not text:
            continue
        try:
            parsed = json.loads(text)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            return parsed

    raise RuntimeError(f"{label} did not return a JSON object")


def _visibility_model_contract(
    payload: dict[str, Any],
) -> tuple[
    dict[str, tuple[tuple[str, bool, str, str], ...]],
    dict[str, dict[str, str]],
]:
    root = payload.get("visibility_models")
    if not isinstance(root, dict):
        raise RuntimeError("model catalog response is missing visibility_models")
    platforms = root.get("platforms")
    roles = root.get("roles")
    if not isinstance(platforms, dict) or not isinstance(roles, dict):
        raise RuntimeError("model catalog response is missing platforms or roles")

    normalized_models: dict[str, tuple[tuple[str, bool, str, str], ...]] = {}
    for platform, options in platforms.items():
        if not isinstance(platform, str) or not isinstance(options, list):
            raise RuntimeError("model catalog contains an invalid platform entry")
        normalized_options = []
        for option in options:
            if not isinstance(option, dict) or not isinstance(
                option.get("default"), bool
            ):
                raise RuntimeError(
                    f"model catalog contains an invalid {platform} option"
                )
            model_id = option.get("id")
            tier = option.get("tier")
            credits = option.get("credits_per_probe")
            if not all(
                isinstance(value, str) and value for value in (model_id, tier, credits)
            ):
                raise RuntimeError(
                    f"model catalog contains incomplete {platform} credits"
                )
            normalized_options.append((model_id, option["default"], tier, credits))
        normalized_models[platform] = tuple(normalized_options)

    normalized_roles: dict[str, dict[str, str]] = {}
    for platform, role_map in roles.items():
        if not isinstance(platform, str) or not isinstance(role_map, dict):
            raise RuntimeError("model catalog contains an invalid role table")
        if not all(
            isinstance(role, str) and isinstance(model_id, str)
            for role, model_id in role_map.items()
        ):
            raise RuntimeError(f"model catalog contains invalid {platform} roles")
        normalized_roles[platform] = dict(role_map)

    return normalized_models, normalized_roles


async def _main() -> int:
    url = _env("MCP_SMOKE_URL", "http://localhost:8002/mcp")
    token = _env("MCP_SMOKE_TOKEN")
    if not token:
        if not sys.stdin.isatty():
            print("SKIP: MCP_SMOKE_TOKEN is not set and no interactive terminal is available.")
            return 2
        token = getpass.getpass("MCP token (hidden): ").strip()
        if not token:
            print("SKIP: no token provided.")
            return 2
    if not token.startswith("sw_mcp_live_"):
        print("FAIL: input does not look like a Sleepwalker MCP token. Expected prefix: sw_mcp_live_")
        return 2

    headers = {"Authorization": f"Bearer {token}"}
    async with streamablehttp_client(url, headers=headers, timeout=30, sse_read_timeout=30) as (read, write, _session_id):
        async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=30)) as session:
            await session.initialize()
            tools_result = await session.list_tools()
            list_result = await session.call_tool(
                "list_sleepwalker_tests",
                {"limit": 5},
                read_timeout_seconds=timedelta(seconds=30),
            )
            model_result = None
            if EXPECT_WRITE_TOOLS:
                model_result = await session.call_tool(
                    "list_sleepwalker_visibility_models",
                    {},
                    read_timeout_seconds=timedelta(seconds=30),
                )

    names = {tool.name for tool in tools_result.tools}
    print(f"Connected to MCP endpoint: {url}")
    print(f"Tools returned: {', '.join(sorted(names))}")

    if names != EXPECTED_TOOLS:
        missing = EXPECTED_TOOLS - names
        extra = names - EXPECTED_TOOLS
        print(f"FAIL: unexpected MCP tools. missing={sorted(missing)} extra={sorted(extra)}")
        return 1

    if getattr(list_result, "isError", False):
        print("FAIL: read-only list_sleepwalker_tests tool call returned an MCP error.")
        return 1

    if model_result is not None:
        try:
            models, roles = _visibility_model_contract(
                _tool_payload(model_result, "list_sleepwalker_visibility_models")
            )
        except RuntimeError as exc:
            print(f"FAIL: {exc}")
            return 1
        # A server lists only the platforms it has a provider key for.
        expected_models = {name: value for name, value in EXPECTED_VISIBILITY_MODELS.items() if name in models}
        expected_roles = {name: value for name, value in EXPECTED_VISIBILITY_MODEL_ROLES.items() if name in models}
        if models != expected_models or roles != expected_roles:
            print(
                "FAIL: visibility model selection or credits per probe changed."
            )
            print(f"Expected models: {expected_models}")
            print(f"Actual models: {models}")
            print(f"Expected roles: {expected_roles}")
            print(f"Actual roles: {roles}")
            return 1

    print("PASS: the MCP server exposes only Content Intelligence and AI Visibility tools.")
    print(
        "PASS: read-only list_sleepwalker_tests tool call succeeded through the engine delegation path."
    )
    if model_result is not None:
        print(
            "PASS: model ids, selection roles, and exact credits_per_probe match the catalog for: "
            f"{', '.join(sorted(models)) or 'no platform, the server has no provider key'}."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
