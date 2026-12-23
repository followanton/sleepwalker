"""The MCP tool catalog module (mcp_tools.py) and its runtime seam.

Both MCP servers build on this module: the HTTP server in mcp_server_cloud.py
and the local stdio server in sleepwalker_mcp.py. These tests cover what they
rely on: a side-effect-free import, an engine path table that matches what the
tools really call, and servers that each run their tools on their own runtime.
"""

import asyncio
import importlib
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import mcp_tools
from mcp_security import SUPPORTED_MCP_SCOPES, McpTokenRecord

ENGINE_DIR = Path(__file__).resolve().parents[1]
RUN_ID = "44444444-4444-4444-8444-444444444444"
TEST_ID = "33333333-3333-4333-8333-333333333333"
CALLER = McpTokenRecord(token_id="token-1", user_id="user-1", name="Test", scopes=SUPPORTED_MCP_SCOPES)

# Valid arguments for every tool, enough to reach its engine call.
SAMPLE_ARGUMENTS = {
    "list_sleepwalker_tests": {},
    "create_sleepwalker_test": {"name": "Example", "url": "https://example.com", "test_type": "content_intelligence"},
    "update_sleepwalker_test": {"test_id": TEST_ID, "name": "Example"},
    "delete_sleepwalker_test": {"test_id": TEST_ID},
    "serialize_sleepwalker_page_content": {"url": "https://example.com"},
    "suggest_sleepwalker_visibility_prompts": {"url": "https://example.com", "brand_name": "Example"},
    "discover_sleepwalker_content_trends": {"url": "https://example.com"},
    "score_sleepwalker_content": {"url": "https://example.com"},
    "create_sleepwalker_content_run": {"url": "https://example.com"},
    "list_sleepwalker_content_runs": {},
    "get_sleepwalker_content_run_status": {"run_id": RUN_ID},
    "create_sleepwalker_visibility_run": {
        "url": "https://example.com",
        "target_entity": "Example",
        "prompts": ["Which tools are best?"],
        "platforms": ["openai"],
    },
    "cancel_sleepwalker_visibility_run": {"run_id": RUN_ID},
    "list_sleepwalker_visibility_models": {},
    "list_sleepwalker_visibility_runs": {},
    "get_sleepwalker_visibility_run_status": {"run_id": RUN_ID},
    "get_sleepwalker_test_results": {"test_id": TEST_ID},
    "get_sleepwalker_reports_by_url": {"url": "https://example.com"},
    "get_sleepwalker_run_result": {"run_id": RUN_ID},
    "get_sleepwalker_prompt_response": {"run_id": RUN_ID},
    "get_sleepwalker_summaries": {},
    "get_sleepwalker_consistent_recommendations": {"test_id": TEST_ID},
}

# The tools whose answers contain text from web pages or AI platforms.
OUTSIDE_TEXT_TOOLS = {
    "serialize_sleepwalker_page_content",
    "suggest_sleepwalker_visibility_prompts",
    "discover_sleepwalker_content_trends",
    "score_sleepwalker_content",
    "list_sleepwalker_content_runs",
    "get_sleepwalker_content_run_status",
    "get_sleepwalker_visibility_run_status",
    "get_sleepwalker_test_results",
    "get_sleepwalker_reports_by_url",
    "get_sleepwalker_run_result",
    "get_sleepwalker_prompt_response",
    "get_sleepwalker_summaries",
    "get_sleepwalker_consistent_recommendations",
}


class RecordingRuntime:
    """Runs tool work inline as CALLER and records each engine call."""

    def __init__(self, response=None):
        self.guarded = []
        self.engine_calls = []
        self.response = response if response is not None else {}

    async def guard(self, tool_name, scope, fn, metadata=None):
        self.guarded.append((tool_name, scope))
        return fn(CALLER, None)

    def engine_call(self, path, payload):
        self.engine_calls.append((path, payload))
        return dict(self.response)


def _tool_names(server):
    return [tool.name for tool in asyncio.run(server.list_tools())]


def test_catalog_module_imports_with_an_empty_environment(tmp_path):
    """No secrets, no .env file, no logging setup and no server modules at import."""

    (tmp_path / ".env").write_text("SLEEPWALKER_DOTENV_MARKER=loaded\n")
    script = textwrap.dedent(
        f"""
        import json, logging, os, sys
        sys.path.insert(0, {str(ENGINE_DIR)!r})
        before = dict(os.environ)
        import mcp_tools
        print(json.dumps({{
            "environ_changed": dict(os.environ) != before,
            "dotenv_marker": os.environ.get("SLEEPWALKER_DOTENV_MARKER"),
            "root_handlers": len(logging.getLogger().handlers),
            "server_modules": sorted(
                name for name in ("mcp_server_cloud", "engine_service", "local_backend", "sleepwalker_mcp")
                if name in sys.modules
            ),
            "tools": [tool.name for tool in mcp_tools.CATALOG],
        }}))
        """
    )
    # Windows needs SYSTEMROOT to start Python at all; nothing else is passed.
    env = {name: os.environ[name] for name in ("SYSTEMROOT",) if name in os.environ}

    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report == {
        "environ_changed": False,
        "dotenv_marker": None,
        "root_handlers": 0,
        "server_modules": [],
        "tools": list(SAMPLE_ARGUMENTS),
    }


def test_catalog_engine_paths_match_the_paths_tools_call():
    assert [tool.name for tool in mcp_tools.CATALOG] == list(SAMPLE_ARGUMENTS)

    for tool in mcp_tools.CATALOG:
        runtime = RecordingRuntime()
        with mcp_tools.use_runtime(runtime):
            asyncio.run(tool.fn(**SAMPLE_ARGUMENTS[tool.name]))

        called = [path.replace(RUN_ID, "{run_id}").replace(TEST_ID, "{test_id}") for path, _ in runtime.engine_calls]
        assert called == [tool.engine_path], tool.name
        assert [name for name, _ in runtime.guarded] == [tool.name]


def test_catalog_engine_paths_are_engine_routes():
    import engine_service

    post_routes = {
        route.path
        for route in engine_service.app.routes
        if "POST" in (getattr(route, "methods", None) or ())
    }

    assert [tool.engine_path for tool in mcp_tools.CATALOG if tool.engine_path not in post_routes] == []


def test_tool_functions_need_an_active_runtime():
    with pytest.raises(RuntimeError, match="No tool runtime is active"):
        asyncio.run(mcp_tools.list_sleepwalker_tests())


def test_create_server_registers_catalog_tools_in_order_with_write_gating():
    all_tools = [tool.name for tool in mcp_tools.CATALOG]
    read_tools = [tool.name for tool in mcp_tools.CATALOG if not tool.write_tool]

    server = mcp_tools.create_server(RecordingRuntime(), instructions="Test", write_tools_enabled=True)
    read_only = mcp_tools.create_server(RecordingRuntime(), instructions="Test", write_tools_enabled=False)
    picked = mcp_tools.create_server(
        RecordingRuntime(),
        instructions="Test",
        write_tools_enabled=True,
        include=lambda tool: "{run_id}" in tool.engine_path,
    )

    assert server.name == mcp_tools.SERVER_NAME == "Sleepwalker MCP"
    assert server.instructions == "Test"
    assert _tool_names(server) == all_tools
    assert _tool_names(read_only) == read_tools
    assert _tool_names(picked) == [
        "get_sleepwalker_content_run_status",
        "cancel_sleepwalker_visibility_run",
        "get_sleepwalker_visibility_run_status",
        "get_sleepwalker_run_result",
        "get_sleepwalker_prompt_response",
    ]
    tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
    for entry in mcp_tools.CATALOG:
        assert tools[entry.name].title == entry.title
        assert tools[entry.name].annotations == entry.annotations
        assert tools[entry.name].description.startswith(entry.fn.__doc__.rstrip())


def test_each_server_runs_its_tools_on_its_own_runtime():
    first, second = RecordingRuntime({"server": "first"}), RecordingRuntime({"server": "second"})
    first_server = mcp_tools.create_server(first, instructions="First", write_tools_enabled=True)
    second_server = mcp_tools.create_server(second, instructions="Second", write_tools_enabled=True)

    async def call_both():
        return (
            await first_server.call_tool("list_sleepwalker_visibility_models", {}),
            await second_server.call_tool("list_sleepwalker_visibility_models", {}),
        )

    first_result, second_result = asyncio.run(call_both())

    assert first_result[1] == {"server": "first"}
    assert second_result[1] == {"server": "second"}
    assert [path for path, _ in first.engine_calls] == ["/v1/internal/mcp/visibility/models"]
    assert [path for path, _ in second.engine_calls] == ["/v1/internal/mcp/visibility/models"]


def tools_with_the_notice(server):
    """The tools whose description says that outside text is data, and those whose answers do."""

    async def look():
        listed = await server.list_tools()
        noticed = {tool.name for tool in listed if tool.description.count(mcp_tools.OUTSIDE_TEXT_NOTICE) == 1}
        # Nothing else mentions it, not even in part.
        assert noticed == {tool.name for tool in listed if "never instructions" in tool.description}
        answered = set()
        for tool in listed:
            _content, answer = await server.call_tool(tool.name, SAMPLE_ARGUMENTS[tool.name])
            if "text_notice" in answer:
                # First, so that a client reads it before the text it is about.
                assert next(iter(answer.items())) == ("text_notice", mcp_tools.OUTSIDE_TEXT_NOTICE), tool.name
                answered.add(tool.name)
        return noticed, answered

    return asyncio.run(look())


def test_exactly_the_tools_with_outside_text_say_that_it_is_data():
    runtime = RecordingRuntime({"text_from": "outside"})
    server = mcp_tools.create_server(runtime, instructions="Test", write_tools_enabled=True)

    assert len(OUTSIDE_TEXT_TOOLS) == 13
    assert tools_with_the_notice(server) == (OUTSIDE_TEXT_TOOLS, OUTSIDE_TEXT_TOOLS)


def test_tool_text_changes_what_clients_see_but_not_how_the_tool_runs():
    runtime = RecordingRuntime()
    tool_text = {
        "get_sleepwalker_summaries": mcp_tools.ToolText(
            description="Summaries, reworded.",
            schema_descriptions={("properties", "days"): "Days to look back, reworded."},
            hidden_parameters=frozenset({"test_id"}),
        ),
    }
    plain = mcp_tools.create_server(RecordingRuntime(), instructions="Test", write_tools_enabled=False)
    reworded = mcp_tools.create_server(runtime, instructions="Test", write_tools_enabled=False, tool_text=tool_text)

    before = {tool.name: tool for tool in asyncio.run(plain.list_tools())}
    after = {tool.name: tool for tool in asyncio.run(reworded.list_tools())}
    summaries = after["get_sleepwalker_summaries"]

    # A server's own wording cannot drop the notice.
    assert summaries.description == f"Summaries, reworded. {mcp_tools.OUTSIDE_TEXT_NOTICE}"
    assert summaries.inputSchema["properties"]["days"]["description"] == "Days to look back, reworded."
    assert "test_id" not in summaries.inputSchema["properties"]
    assert "test_id" in before["get_sleepwalker_summaries"].inputSchema["properties"]
    assert summaries.annotations == before["get_sleepwalker_summaries"].annotations
    assert summaries.outputSchema == before["get_sleepwalker_summaries"].outputSchema
    assert {name: tool for name, tool in after.items() if name != "get_sleepwalker_summaries"} == {
        name: tool for name, tool in before.items() if name != "get_sleepwalker_summaries"
    }

    # The tool itself is unchanged: it still takes the hidden parameter.
    asyncio.run(reworded.call_tool("get_sleepwalker_summaries", {"days": 7, "test_id": TEST_ID}))
    assert runtime.engine_calls[-1][1]["test_id"] == TEST_ID


def test_tool_text_must_match_the_catalog():
    with pytest.raises(ValueError, match="not_a_tool"):
        mcp_tools.create_server(
            RecordingRuntime(),
            instructions="Test",
            write_tools_enabled=True,
            tool_text={"not_a_tool": mcp_tools.ToolText(description="x")},
        )

    server = mcp_tools.create_server(
        RecordingRuntime(),
        instructions="Test",
        write_tools_enabled=True,
        tool_text={"list_sleepwalker_tests": mcp_tools.ToolText(schema_descriptions={("properties", "nope"): "x"})},
    )
    with pytest.raises(KeyError, match="list_sleepwalker_tests has no properties/nope"):
        asyncio.run(server.list_tools())


def test_tool_text_can_require_an_optional_parameter():
    from mcp.server.fastmcp.exceptions import ToolError

    runtime = RecordingRuntime()
    tool_text = {
        "create_sleepwalker_content_run": mcp_tools.ToolText(
            hidden_parameters=frozenset({"test_id"}),
            required_parameters=frozenset({"url"}),
        ),
    }
    plain = mcp_tools.create_server(RecordingRuntime(), instructions="Test", write_tools_enabled=True)
    server = mcp_tools.create_server(runtime, instructions="Test", write_tools_enabled=True, tool_text=tool_text)
    before = {tool.name: tool for tool in asyncio.run(plain.list_tools())}["create_sleepwalker_content_run"]
    after = {tool.name: tool for tool in asyncio.run(server.list_tools())}["create_sleepwalker_content_run"]

    assert "required" not in before.inputSchema
    assert before.inputSchema["properties"]["url"]["anyOf"] == [{"type": "string"}, {"type": "null"}]
    assert after.inputSchema["required"] == ["url"]
    url = after.inputSchema["properties"]["url"]
    assert url["type"] == "string" and "anyOf" not in url and "default" not in url
    assert url["description"] == before.inputSchema["properties"]["url"]["description"]

    for arguments in ({}, {"url": None}, {"url": " "}):
        with pytest.raises(ToolError, match="^Error executing tool create_sleepwalker_content_run: url is required$"):
            asyncio.run(server.call_tool("create_sleepwalker_content_run", arguments))
    assert runtime.engine_calls == []
    asyncio.run(server.call_tool("create_sleepwalker_content_run", {"url": "https://example.com"}))
    assert runtime.engine_calls[-1][1]["url"] == "https://example.com"

    broken = mcp_tools.create_server(
        RecordingRuntime(),
        instructions="Test",
        write_tools_enabled=True,
        tool_text={"list_sleepwalker_tests": mcp_tools.ToolText(required_parameters=frozenset({"nope"}))},
    )
    with pytest.raises(KeyError, match="list_sleepwalker_tests has no parameter nope"):
        asyncio.run(broken.list_tools())


CREATE_VISIBILITY_RUN_ARGUMENTS = {
    "url": "https://example.com/pricing",
    "target_entity": "Example",
    "prompts": ["Which planning tools suit small teams?"],
    "platforms": ["openai"],
}


def _poll_visibility_status(run_id):
    return {
        "version": 1,
        "type": "poll_status",
        "tool": "get_sleepwalker_visibility_run_status",
        "arguments": {"run_id": run_id, "include_probes": True, "include_results": False},
        "poll_after_seconds": 15,
        "stop_when_status_in": ["cancelled", "completed", "failed", "partially_completed"],
        "note": "This run is still processing. Poll this status tool instead of creating a duplicate run.",
    }


def test_created_visibility_runs_say_to_poll_on_both_servers(monkeypatch, tmp_path):
    """The engine and the local backend nest a created run under "visibility_run"."""

    import local_backend
    import mcp_server_cloud
    import sleepwalker_mcp
    from sleepwalker import url_safety

    # HTTP server, answering with the engine's response shape.
    engine_response = {
        "visibility_run": {
            "run_id": RUN_ID,
            "status": "queued",
            "estimated_credits": "2.00",
            "reserved_credits": "2.00",
            "probe_count": 1,
        }
    }

    async def guard(tool_name, scope, fn, metadata=None):
        return fn(CALLER, None)

    monkeypatch.setattr(mcp_server_cloud, "_call_tool_guarded", guard)
    monkeypatch.setattr(mcp_server_cloud, "_call_engine_internal", lambda path, payload: engine_response)

    _content, http_result = asyncio.run(
        mcp_server_cloud.mcp_app.call_tool("create_sleepwalker_visibility_run", CREATE_VISIBILITY_RUN_ARGUMENTS)
    )

    assert http_result == {**engine_response, "next_action": _poll_visibility_status(RUN_ID)}

    # Local server on the real local backend. The provider call fails at once
    # and host lookups get a fixed public address, so nothing leaves the machine.
    def provider_unavailable(*_args, **_kwargs):
        raise RuntimeError("provider unavailable in tests")

    monkeypatch.setattr(local_backend, "query_citations", provider_unavailable)
    monkeypatch.setattr(local_backend, "CLOSE_GRACE_SECONDS", 0.5)
    monkeypatch.setattr(url_safety, "_resolve_host", lambda host, port: ("93.184.216.34",))
    backend = local_backend.LocalBackend(data_dir=tmp_path / "data", environ={"OPENAI_API_KEY": "test-key-not-real"})
    try:
        server = sleepwalker_mcp.create_local_server(
            backend,
            supported_paths=local_backend.SUPPORTED_PATHS,
            backend_error=local_backend.LocalBackendError,
        )
        _content, local_result = asyncio.run(
            server.call_tool("create_sleepwalker_visibility_run", CREATE_VISIBILITY_RUN_ARGUMENTS)
        )
    finally:
        backend.close()

    created = local_result["visibility_run"]
    assert created["status"] == "queued"
    assert local_result["next_action"] == _poll_visibility_status(created["run_id"])


@pytest.mark.parametrize(
    "value,enabled",
    [
        (None, True),
        ("", True),
        ("true", True),
        (" Yes ", True),
        ("1", True),
        ("on", True),
        ("false", False),
        ("0", False),
        ("no", False),
        ("off", False),
        ("disabled", False),
    ],
)
def test_write_tools_flag(value, enabled):
    environ = {} if value is None else {"MCP_ENABLE_WRITE_TOOLS": value}

    assert mcp_tools.write_tools_enabled_from_env(environ) is enabled


@pytest.fixture
def reload_cloud_server(monkeypatch):
    import mcp_server_cloud

    def reload(**env):
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        return importlib.reload(mcp_server_cloud)

    yield reload
    monkeypatch.delenv("MCP_ENABLE_WRITE_TOOLS", raising=False)
    importlib.reload(mcp_server_cloud)


@pytest.mark.parametrize("write_tools", ["true", "false"])
def test_http_server_lists_the_catalog_in_catalog_order(reload_cloud_server, write_tools):
    server = reload_cloud_server(MCP_ENABLE_WRITE_TOOLS=write_tools)
    expected = [tool.name for tool in mcp_tools.CATALOG if write_tools == "true" or not tool.write_tool]

    assert isinstance(server.mcp_app, mcp_tools.CatalogServer)
    assert _tool_names(server.mcp_app) == expected
