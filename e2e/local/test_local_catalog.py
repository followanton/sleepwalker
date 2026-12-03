"""Local mode checks that make no provider call and fetch no page.

They start the real server process the way an MCP client does and check the
handshake, the tool list and its wording, the model list, read-only mode, and
what happens when a tool needs a key that is missing. They need no keys.
"""

from __future__ import annotations

import json
import re

import pytest

from e2e_support.local_mcp import (
    LOCAL_READ_ONLY_TOOLS,
    LOCAL_TOOLS,
    SAVED_TEST_TOOLS,
)
from e2e_support.settings import PLATFORM_COST_ORDER, PLATFORM_KEY_ENV, configured_platforms

pytestmark = [pytest.mark.local, pytest.mark.anyio]

# Wording that only holds in the full app, which has accounts, credits, a web
# console and saved tests. Local mode has none of them.
FULL_APP_WORDING = re.compile(
    r"credit|billing|\baccount|console|administrator|balance|saved[ -]tests?\b|authenticated|"
    r"\bsign(?:ed)?[ -]?(?:in|up)\b|\blog(?:ged)?[ -]?in\b",
    re.IGNORECASE,
)

# Tools that only read stored runs. Everything else asks a provider or fetches a page.
READ_TOOLS = {
    "list_sleepwalker_visibility_models",
    "list_sleepwalker_visibility_runs",
    "get_sleepwalker_visibility_run_status",
    "get_sleepwalker_prompt_response",
    "list_sleepwalker_content_runs",
    "get_sleepwalker_content_run_status",
    "get_sleepwalker_summaries",
    "get_sleepwalker_reports_by_url",
}


def _strings(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, str):
        yield value


def _shown_text(tool) -> list[str]:
    """Everything a client shows or sends to a model about one tool."""

    texts = [tool.name, tool.title or "", tool.description or ""]
    if tool.annotations is not None:
        texts.append(tool.annotations.title or "")
    texts += list(_strings(tool.inputSchema))
    texts += list(_strings(tool.outputSchema or {}))
    return texts


async def test_handshake_lists_the_15_local_tools_in_local_wording(local_server, e2e_settings):
    async with local_server(keys={}) as server:
        initialized = server.initialize_result
        tools = await server.list_tools()

    assert initialized.serverInfo.name == "Sleepwalker MCP"
    assert initialized.capabilities.tools is not None
    instructions = initialized.instructions or ""
    assert "this computer" in instructions
    assert "poll the matching status tool" in instructions

    names = [tool.name for tool in tools]
    assert len(names) == len(set(names)) == 15, names
    assert set(names) == LOCAL_TOOLS
    assert not set(names) & SAVED_TEST_TOOLS

    found = [
        (tool.name, match.group(0))
        for tool in tools
        for text in _shown_text(tool)
        if (match := FULL_APP_WORDING.search(text))
    ]
    if (match := FULL_APP_WORDING.search(instructions)):
        found.append(("instructions", match.group(0)))
    assert found == [], f"full app wording in local mode: {found}"

    for tool in tools:
        assert "test_id" not in tool.inputSchema.get("properties", {}), tool.name
        hints = tool.annotations
        assert hints is not None, tool.name
        if tool.name in READ_TOOLS:
            assert hints.readOnlyHint is True, tool.name
        elif tool.name == "cancel_sleepwalker_visibility_run":
            assert hints.destructiveHint is True and hints.idempotentHint is True
        else:
            assert hints.readOnlyHint is False and hints.openWorldHint is True, tool.name

    # Closing stdin stopped the server cleanly. LOG_LEVEL=INFO also logs the start.
    log = server.stderr_text()
    assert "Traceback" not in log
    if e2e_settings.server_log_level in {"INFO", "DEBUG"}:
        assert "Serving 15 Sleepwalker tools over stdio" in log


async def test_model_list_shows_the_platforms_whose_key_is_set(local_server, e2e_settings):
    available = configured_platforms(e2e_settings.keys)
    async with local_server() as server:
        data = await server.call("list_sleepwalker_visibility_models")

    models = data["visibility_models"]
    assert set(models["platforms"]) == set(available)
    assert set(models["roles"]) == set(available)
    assert models["unconfigured_platforms"] == {
        platform: env_name for platform, env_name in PLATFORM_KEY_ENV.items() if platform not in available
    }
    for platform, options in models["platforms"].items():
        ids = [option["id"] for option in options]
        assert ids and len(ids) == len(set(ids)), platform
        defaults = [option["id"] for option in options if option["default"] is True]
        assert len(defaults) == 1, f"{platform} has {len(defaults)} default models"
        for option in options:
            assert option["label"] and option["tier"], option
            # Local mode keeps the field for the same shape and meters nothing.
            assert option["credits_per_probe"] == "0.00", option
        roles = models["roles"][platform]
        assert {"default", "latest", "prior"} <= set(roles), platform
        assert set(roles.values()) <= set(ids), platform
        assert roles["default"] == defaults[0], platform


async def test_read_only_mode_offers_only_the_read_tools(local_server, e2e_settings):
    async with local_server(keys={}, extra_env={"MCP_ENABLE_WRITE_TOOLS": "false"}) as server:
        instructions = server.initialize_result.instructions or ""
        tools = await server.list_tools()
        refused = {
            name: await server.call_raw(name, arguments)
            for name, arguments in (
                (
                    "create_sleepwalker_visibility_run",
                    {"url": e2e_settings.page_url, "target_entity": e2e_settings.brand, "prompts": ["x"],
                     "platforms": ["openai"]},
                ),
                ("create_sleepwalker_content_run", {"url": e2e_settings.page_url}),
                ("serialize_sleepwalker_page_content", {"url": e2e_settings.page_url}),
            )
        }
        summaries = await server.call("get_sleepwalker_summaries", {})
        reports = await server.call("get_sleepwalker_reports_by_url", {"url": e2e_settings.page_url})
        visibility_runs = await server.call("list_sleepwalker_visibility_runs", {})
        content_runs = await server.call("list_sleepwalker_content_runs", {})
        models = await server.call("list_sleepwalker_visibility_models")
        unknown_run = await server.call_error(
            "get_sleepwalker_visibility_run_status", {"run_id": "66666666-6666-4666-8666-666666666666"}
        )

    names = [tool.name for tool in tools]
    assert len(names) == len(LOCAL_READ_ONLY_TOOLS) == 8 and set(names) == LOCAL_READ_ONLY_TOOLS, names
    for tool in tools:
        assert tool.annotations is not None and tool.annotations.readOnlyHint is True, tool.name
    # Every tool the instructions name is offered.
    assert set(re.findall(r"\b(?:get|list)_sleepwalker_\w+", instructions)) <= LOCAL_READ_ONLY_TOOLS
    assert "read-only" in instructions
    assert FULL_APP_WORDING.search(instructions) is None
    for name, result in refused.items():
        assert result.isError is True, name
        assert name in json.dumps([block.model_dump() for block in result.content])
    assert summaries["summaries"] == []
    assert reports["match_count"] == 0 and reports["matches"] == []
    assert visibility_runs["runs"] == [] and content_runs["runs"] == []
    assert models["visibility_models"]["unconfigured_platforms"] == PLATFORM_KEY_ENV
    assert "not found" in unknown_run.lower()


async def test_tools_name_the_key_they_are_missing(local_server, e2e_settings):
    """A server without keys refuses work up front and names the variable to set."""

    s = e2e_settings
    run = {"url": s.page_url, "target_entity": s.brand, "prompts": [s.prompt]}
    async with local_server(keys={}) as server:
        models = (await server.call("list_sleepwalker_visibility_models"))["visibility_models"]
        run_errors = {
            platform: await server.call_error("create_sleepwalker_visibility_run", {**run, "platforms": [platform]})
            for platform in PLATFORM_COST_ORDER
        }
        probe_error = await server.call_error(
            "create_sleepwalker_visibility_run",
            {"url": s.page_url, "target_entity": s.brand, "probes": [{"prompt": s.prompt, "platform": "ChatGPT"}]},
        )
        suggest_error = await server.call_error(
            "suggest_sleepwalker_visibility_prompts", {"url": s.page_url, "brand_name": s.brand}
        )
        trends_error = await server.call_error("discover_sleepwalker_content_trends", {"url": s.page_url})
        score_error = await server.call_error("score_sleepwalker_content", {"url": s.page_url})
        content_error = await server.call_error("create_sleepwalker_content_run", {"url": s.page_url})
        visibility_runs = await server.call("list_sleepwalker_visibility_runs", {})
        content_runs = await server.call("list_sleepwalker_content_runs", {})

    assert models["platforms"] == {} and models["roles"] == {}
    assert models["unconfigured_platforms"] == PLATFORM_KEY_ENV
    for platform, error in run_errors.items():
        assert PLATFORM_KEY_ENV[platform] in error, error
        assert platform in error, error
    assert "OPENAI_API_KEY" in probe_error
    assert "OPENAI_API_KEY" in suggest_error
    assert "PERPLEXITY_API_KEY" in trends_error
    assert "OPENAI_API_KEY" in score_error and "PERPLEXITY_API_KEY" in score_error
    assert "OPENAI_API_KEY" in content_error and "PERPLEXITY_API_KEY" in content_error
    # Nothing was stored, so nothing was queued for a provider.
    assert visibility_runs["runs"] == [] and content_runs["runs"] == []


async def test_a_platform_without_its_key_is_refused_next_to_configured_ones(local_server, e2e_settings):
    """With some keys set, the model list and run creation agree about the missing one."""

    keys = dict(e2e_settings.keys)
    configured = configured_platforms(keys)
    if not configured:
        pytest.skip("covered by test_tools_name_the_key_they_are_missing: no provider key is set")
    unconfigured = [platform for platform in PLATFORM_COST_ORDER if platform not in configured]
    if unconfigured:
        missing = unconfigured[-1]
    else:
        # Every key is set: leave the most expensive platform's key out of this server.
        missing = PLATFORM_COST_ORDER[-1]
        keys.pop(PLATFORM_KEY_ENV[missing])
        configured = configured_platforms(keys)
    env_name = PLATFORM_KEY_ENV[missing]
    s = e2e_settings
    run = {"url": s.page_url, "target_entity": s.brand, "prompts": [s.prompt]}

    async with local_server(keys=keys) as server:
        models = (await server.call("list_sleepwalker_visibility_models"))["visibility_models"]
        alone = await server.call_error("create_sleepwalker_visibility_run", {**run, "platforms": [missing]})
        mixed = await server.call_error(
            "create_sleepwalker_visibility_run", {**run, "platforms": [configured[0], missing]}
        )
        runs = await server.call("list_sleepwalker_visibility_runs", {})

    assert models["unconfigured_platforms"].get(missing) == env_name
    assert missing not in models["platforms"]
    assert set(models["platforms"]) == set(configured)
    for error in (alone, mixed):
        assert env_name in error and missing in error, error
    # The mixed request was refused as a whole: no run, so no provider call.
    assert runs["runs"] == []
