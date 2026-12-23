"""Start the local mode MCP server the way an MCP client does, and talk to it.

The server is started with the documented client command,
"uv --directory apps/engine run sleepwalker_mcp.py", through the official MCP
SDK stdio client. Provider keys and settings reach it only through its
environment, never on the command line. Its standard error goes to a file;
when a scenario fails, the masked end of that file is printed so it shows up
in the test report.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult, InitializeResult, Tool

from e2e_support import redaction
from e2e_support.settings import ENGINE_DIR

# The 15 tools local mode offers (docs: apps/docs/src/content/docs/mcp/local.md).
LOCAL_TOOLS = frozenset(
    {
        "serialize_sleepwalker_page_content",
        "suggest_sleepwalker_visibility_prompts",
        "list_sleepwalker_visibility_models",
        "create_sleepwalker_visibility_run",
        "list_sleepwalker_visibility_runs",
        "get_sleepwalker_visibility_run_status",
        "cancel_sleepwalker_visibility_run",
        "get_sleepwalker_prompt_response",
        "discover_sleepwalker_content_trends",
        "score_sleepwalker_content",
        "create_sleepwalker_content_run",
        "list_sleepwalker_content_runs",
        "get_sleepwalker_content_run_status",
        "get_sleepwalker_summaries",
        "get_sleepwalker_reports_by_url",
    }
)
# What MCP_ENABLE_WRITE_TOOLS=false leaves in local mode: every tool that only
# reads stored runs, so the status tools that responses point to stay there.
LOCAL_READ_ONLY_TOOLS = frozenset(
    {
        "list_sleepwalker_visibility_models",
        "list_sleepwalker_visibility_runs",
        "get_sleepwalker_visibility_run_status",
        "get_sleepwalker_prompt_response",
        "list_sleepwalker_content_runs",
        "get_sleepwalker_content_run_status",
        "get_sleepwalker_summaries",
        "get_sleepwalker_reports_by_url",
    }
)
# The saved test tools only the full app offers.
SAVED_TEST_TOOLS = frozenset(
    {
        "list_sleepwalker_tests",
        "create_sleepwalker_test",
        "update_sleepwalker_test",
        "delete_sleepwalker_test",
        "get_sleepwalker_test_results",
        "get_sleepwalker_run_result",
        "get_sleepwalker_consistent_recommendations",
    }
)
ALL_TOOLS = LOCAL_TOOLS | SAVED_TEST_TOOLS

VISIBILITY_TERMINAL = frozenset({"completed", "partially_completed", "failed", "cancelled"})
VISIBILITY_ACTIVE = frozenset({"queued", "running", "partially_queued"})
CONTENT_TERMINAL = frozenset({"completed", "failed", "cancelled"})

# Passed through to the server so the spawned uv uses the same Python, cache
# and network settings as the suite. A client passes what its user configured;
# none of these carry provider keys.
_PASSTHROUGH_PREFIXES = ("UV_",)
_PASSTHROUGH_NAMES = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "no_proxy",
    "all_proxy",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
    "TMPDIR",
)
# uv counts nested "uv run" calls with this; the server is not nested.
_PASSTHROUGH_EXCLUDED = frozenset({"UV_RUN_RECURSION_DEPTH"})


class ToolCallFailed(AssertionError):
    """A tool call returned an error result. The message is masked."""

    def __init__(self, name: str, message: str) -> None:
        super().__init__(f"{name} failed: {redaction.mask(message)}")
        self.tool = name
        self.message = redaction.mask(message)


def result_text(result: CallToolResult) -> str:
    return "\n".join(getattr(block, "text", "") or "" for block in result.content)


def result_data(name: str, result: CallToolResult) -> dict[str, Any]:
    if result.isError:
        raise ToolCallFailed(name, result_text(result))
    data = result.structuredContent
    if data is None:
        try:
            data = json.loads(result_text(result))
        except ValueError:
            raise AssertionError(f"{name} returned no JSON object: {redaction.mask(result_text(result))[:500]}") from None
    if not isinstance(data, dict):
        raise AssertionError(f"{name} returned {type(data).__name__} instead of an object")
    return data


def server_environment(
    *,
    data_dir: Path,
    keys: Mapping[str, str],
    log_level: str,
    extra: Mapping[str, str] | None = None,
    environ: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """The env block a client would pass, plus the suite's uv and network settings."""

    source = os.environ if environ is None else environ
    env: dict[str, str] = {}
    for name, value in source.items():
        if name in _PASSTHROUGH_EXCLUDED:
            continue
        if name.startswith(_PASSTHROUGH_PREFIXES) or name in _PASSTHROUGH_NAMES:
            env[name] = value
    env["SLEEPWALKER_DATA_DIR"] = str(data_dir)
    env["LOG_LEVEL"] = log_level
    env.update({name: value for name, value in keys.items() if value})
    env.update(extra or {})
    return env


@dataclass
class LocalServer:
    session: ClientSession
    initialize_result: InitializeResult
    data_dir: Path
    stderr_path: Path
    tools: list[Tool] = field(default_factory=list)

    async def list_tools(self) -> list[Tool]:
        with anyio.fail_after(60):
            listed = await self.session.list_tools()
        self.tools = list(listed.tools)
        return self.tools

    async def call_raw(self, name: str, arguments: Mapping[str, Any] | None = None, *, timeout: float = 180) -> CallToolResult:
        with anyio.fail_after(timeout):
            return await self.session.call_tool(name, dict(arguments or {}))

    async def call(self, name: str, arguments: Mapping[str, Any] | None = None, *, timeout: float = 180) -> dict[str, Any]:
        """Call a tool and return its JSON result; fail with the masked error text otherwise."""

        return result_data(name, await self.call_raw(name, arguments, timeout=timeout))

    async def call_error(self, name: str, arguments: Mapping[str, Any] | None = None, *, timeout: float = 180) -> str:
        """Call a tool that must fail and return its error text."""

        result = await self.call_raw(name, arguments, timeout=timeout)
        if not result.isError:
            raise AssertionError(f"{name} succeeded but should have failed: {redaction.mask(result_text(result))[:500]}")
        return result_text(result)

    async def poll(
        self,
        tool: str,
        run_id: str,
        *,
        terminal: Iterable[str],
        timeout: float,
        interval: float = 3.0,
        arguments: Mapping[str, Any] | None = None,
        on_poll: Any = None,
    ) -> dict[str, Any]:
        """Poll a status tool until the run reaches a terminal status."""

        terminal_set = frozenset(terminal)
        deadline = time.monotonic() + timeout
        seen: list[str] = []
        while True:
            data = await self.call(tool, {"run_id": run_id, **dict(arguments or {})})
            status = str(data.get("status") or "")
            if not seen or seen[-1] != status:
                seen.append(status)
            if on_poll is not None:
                on_poll(data)
            if status in terminal_set:
                data.setdefault("_statuses_seen", seen)
                return data
            if time.monotonic() > deadline:
                raise AssertionError(
                    f"run {run_id} did not finish within {timeout:.0f}s (statuses seen: {', '.join(seen)})"
                )
            await anyio.sleep(interval)

    def stderr_text(self) -> str:
        try:
            return self.stderr_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""


def single_exception(group: BaseExceptionGroup) -> BaseException | None:
    """The one real exception inside nested exception groups, if there is exactly one."""

    leaves: list[BaseException] = []

    def walk(error: BaseException) -> None:
        if isinstance(error, BaseExceptionGroup):
            for inner in error.exceptions:
                walk(inner)
        elif not isinstance(error, anyio.get_cancelled_exc_class()):
            leaves.append(error)

    walk(group)
    return leaves[0] if len(leaves) == 1 else None


def uv_command_args() -> list[str]:
    """The arguments of the documented client command, after "uv"."""

    return ["--directory", str(ENGINE_DIR), "run", "sleepwalker_mcp.py"]


@asynccontextmanager
async def start_local_server(
    *,
    uv: str,
    workdir: Path,
    data_dir: Path,
    keys: Mapping[str, str],
    log_level: str = "INFO",
    extra_env: Mapping[str, str] | None = None,
    startup_timeout: float = 180,
    label: str = "server",
) -> AsyncIterator[LocalServer]:
    """Start one local mode server; stop it by closing its stdin when the block ends.

    The stdio client closes the server's stdin on exit, waits two seconds and
    then sends SIGTERM to the process group, as MCP clients do.
    """

    workdir.mkdir(parents=True, exist_ok=True)
    stderr_path = workdir / f"{label}-stderr.log"
    params = StdioServerParameters(
        command=uv,
        args=uv_command_args(),
        env=server_environment(data_dir=data_dir, keys=keys, log_level=log_level, extra=extra_env),
        cwd=str(workdir),
    )
    failed = False
    try:
        with stderr_path.open("w", encoding="utf-8") as errlog:
            async with stdio_client(params, errlog=errlog) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    with anyio.fail_after(startup_timeout):
                        initialized = await session.initialize()
                    yield LocalServer(
                        session=session,
                        initialize_result=initialized,
                        data_dir=data_dir,
                        stderr_path=stderr_path,
                    )
    except BaseExceptionGroup as group:
        failed = True
        # The SDK's task groups wrap the scenario's own failure; show it plainly.
        inner = single_exception(group)
        if inner is None:
            raise
        raise inner from None
    except BaseException:
        failed = True
        raise
    finally:
        if failed:
            try:
                text = stderr_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            # Printed output is captured by pytest and shown with the failure,
            # after conftest.py masks it once more.
            print(f"--- local mode {label} stderr (masked) ---\n{redaction.tail(text) or '(empty)'}")
