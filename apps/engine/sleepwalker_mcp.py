#!/usr/bin/env python3
"""Run Sleepwalker as a local MCP server over stdio.

An MCP client starts this process and talks MCP over its standard input and
output. One entry in the client's configuration is enough, for example:

    {
      "command": "uv",
      "args": ["--directory", "/path/to/sleepwalker/apps/engine", "run", "sleepwalker_mcp.py"],
      "env": {"OPENAI_API_KEY": "...", "PERPLEXITY_API_KEY": "..."}
    }

There is one user and no sign-in, token or credits. Tools use the AI provider
keys in the environment, and results are stored in SQLite under ~/.sleepwalker
(SLEEPWALKER_DATA_DIR sets another folder). MCP_ENABLE_WRITE_TOOLS=false makes
the server read-only: it offers only the tools that read stored runs.

No .env file is read: the client passes the environment. Engine modules would
load one when they are imported, and FastMCP's own settings class would read
FASTMCP_ values from a .env file in the working directory; the server turns
both off before either can happen.

Standard output carries MCP messages only. Logs go to standard error, which
MCP clients keep as the server log: warnings and errors by default, more with
LOG_LEVEL=INFO. Anything in a log line that looks like a provider key is
masked, tracebacks included.

The server stops when the client closes stdin, or on Ctrl-C or SIGTERM. Tool
calls already running finish first (it logs how many it waits for); then
unfinished background runs are marked stopped and the process exits, without
waiting for provider calls still running in the background. A second signal,
or a signal after the client closed stdin, stops it at once.
"""

from __future__ import annotations

import contextlib
import io
import logging
import os
import signal
import sys
import threading
import warnings
from collections.abc import Callable, Collection, Mapping
from types import ModuleType
from typing import Any, NoReturn, Protocol, TextIO

import anyio
import anyio.from_thread
import anyio.lowlevel
from anyio.streams.memory import MemoryObjectReceiveStream
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.stdio import stdio_server

import mcp_tools
from mcp_security import SUPPORTED_MCP_SCOPES, McpTokenRecord

logger = logging.getLogger("sleepwalker-mcp")

# The one local user. The local backend ignores the id; it is a fixed UUID
# only to keep payloads in the shape the engine's routes accept.
LOCAL_USER_ID = "00000000-0000-4000-8000-000000000000"
LOCAL_USER = McpTokenRecord(
    token_id=None,  # no token: starting the process is the sign-in
    user_id=LOCAL_USER_ID,
    name="Local user",
    scopes=SUPPORTED_MCP_SCOPES,
)

LOCAL_INSTRUCTIONS = (
    "Sleepwalker runs on this computer, and the runs it creates and their results are stored here. "
    "Choose the narrowest useful action: serialize pages for clean content, discover trends for market context, "
    "score content for quick recommendations, and create runs when the user needs saved AI Visibility or "
    "Content Intelligence results. Created runs are queued jobs, not instant answers: keep the returned run_id, "
    "poll the matching status tool every 10 to 30 seconds, and do not create duplicate runs while one is queued "
    "or running. Ask for full result payloads only after completion or when the user needs detailed evidence. "
    "Actions that query AI platforms use the provider API keys this server was started with. If the server "
    "stops before a run finishes, the run ends with the error code process_stopped and keeps the results it "
    "has; to run it again, start a new run, with a new idempotency key if you set one."
)
LOCAL_READ_ONLY_INSTRUCTIONS = (
    "Sleepwalker runs on this computer in read-only mode: it reads the Content Intelligence and AI Visibility "
    "runs stored here and their results, and cannot start runs, read pages or query AI platforms. Use the list "
    "tools to find runs, the status tools to read a run and its results, get_sleepwalker_prompt_response to "
    "read one AI answer, and the summaries and reports tools to compare runs of the same page. A run that is "
    "still queued or running is being worked on by another Sleepwalker server on this computer: poll its status "
    "tool every 10 to 30 seconds until it finishes."
)

# How local runs group for comparison: the role a saved test plays on the
# HTTP server, without one.
_SERIES = (
    "Runs of the same kind on the same page, language and country (and, for AI Visibility, "
    "the same target entity) form a series. Pages are compared without the scheme, www., a trailing "
    "slash or tracking parameters such as utm_source; the path's letter case and the other query "
    "parameters count."
)
_COMPARISON = (
    "A run that finished with results is compared with the latest earlier run in its series that did too. "
    "A run that is still in progress, or finished without a successful result, shows no rates, deltas or "
    "change reasons."
)

# The catalog's wording describes the HTTP server: accounts, credits and saved
# tests. These replace it where it does not hold on this computer.
LOCAL_TOOL_TEXT: dict[str, mcp_tools.ToolText] = {
    "create_sleepwalker_content_run": mcp_tools.ToolText(
        description=(
            "Queue a Content Intelligence run for a public page URL; the run and its result are stored on "
            "this computer. Use only after explicit user confirmation. This starts queued work and returns "
            "quickly with a run_id; poll get_sleepwalker_content_run_status until the run is terminal "
            "instead of creating duplicate runs."
        ),
        schema_descriptions={("properties", "url"): "Public page URL to analyze."},
        hidden_parameters=frozenset({"test_id"}),
        required_parameters=frozenset({"url"}),
    ),
    "list_sleepwalker_content_runs": mcp_tools.ToolText(
        description=(
            "List the Content Intelligence runs stored on this computer. When has_more is true, pass "
            "next_starting_after as starting_after to fetch the next page."
        ),
    ),
    "create_sleepwalker_visibility_run": mcp_tools.ToolText(
        description=(
            "Queue an AI Visibility run from prompts x platforms or explicit probes; the run and its results "
            "are stored on this computer. Use this when the user wants reportable probe results, not just "
            "prompt ideas. This starts queued work and returns quickly with a run_id; poll "
            "get_sleepwalker_visibility_run_status until the run is terminal instead of creating duplicate "
            "runs. Platforms accept canonical slugs or common labels: perplexity, openai/ChatGPT, grok, "
            "gemini. A platform needs its provider API key in this server's environment; "
            "list_sleepwalker_visibility_models shows which ones have one. To pin AI models, pass the models "
            "map with matrix mode (per platform) or set model on explicit probes (per probe); values are "
            "model ids from list_sleepwalker_visibility_models or the keywords latest / prior / default. "
            "Results record the exact model that answered each probe. Each probe is one request to its "
            "provider on the user's own API key."
        ),
        schema_descriptions={
            ("properties", "models"): (
                'Per-platform model overrides for matrix mode, e.g. {"openai": "latest", "gemini": '
                '"gemini-4-argon"}. Values are model ids from list_sleepwalker_visibility_models or the '
                "keywords latest / prior / default. Platforms not listed run their default model."
            ),
            ("$defs", "McpProbeInput", "properties", "model"): (
                "Pin the AI model for this probe: a model id from list_sleepwalker_visibility_models, or a "
                "role keyword: latest (current flagship), prior (previous generation), default. Omit for the "
                "platform default."
            ),
        },
    ),
    "cancel_sleepwalker_visibility_run": mcp_tools.ToolText(
        description=(
            "Cancel the queued remainder of an AI Visibility run (the killswitch). Use when the user wants to "
            "stop a run created by create_sleepwalker_visibility_run that is queued or running. Probes that "
            "have not started never run; probes already running finish, and completed results stay "
            "available. Idempotent: cancelling a finished run, or cancelling twice, changes nothing and "
            "reports the current state. Poll get_sleepwalker_visibility_run_status for the final counts."
        ),
    ),
    "list_sleepwalker_visibility_models": mcp_tools.ToolText(
        description=(
            "List the AI models selectable for visibility runs, per platform. Returns the options of every "
            "platform whose provider API key is set (id, label, default flag, tier), a roles table mapping "
            "default / latest / prior to a concrete model id, and the platforms without a key with the "
            "environment variable each one needs. Use the ids or role keywords in the models map or in "
            "probes[].model when creating a run. Read-only."
        ),
    ),
    "list_sleepwalker_visibility_runs": mcp_tools.ToolText(
        description=(
            "List the AI Visibility runs stored on this computer. When has_more is true, pass "
            "next_starting_after as starting_after to fetch the next page."
        ),
    ),
    "get_sleepwalker_visibility_run_status": mcp_tools.ToolText(
        description=(
            "Read status, probe progress, and optional results for an AI Visibility run. Poll compact status "
            "while queued or running. Set include_results only after completion or when the user explicitly "
            "needs full response and citation data. For large runs, page with results_offset/results_limit "
            "(ca_result reports results_total), or fetch one answer at a time with "
            "get_sleepwalker_prompt_response; the summary always covers the full run."
        ),
    ),
    "get_sleepwalker_reports_by_url": mcp_tools.ToolText(
        description=(
            f"Find the runs stored on this computer for a URL. {_SERIES} The lookup ignores letter case and the "
            "query, so it can find several series; each match is one series with its latest runs, newest first. "
            f"{_COMPARISON} A match's test object only describes its series: its id and name are null."
        ),
        schema_descriptions={("properties", "url"): "URL to look up among the runs stored on this computer."},
    ),
    "get_sleepwalker_prompt_response": mcp_tools.ToolText(
        description=(
            "Fetch one capped AI Visibility prompt response from a run stored on this computer. Use "
            "result_index or prompt_index for the flattened result list (same order as the status "
            "ca_result), or platform + prompt_index for the Nth prompt on a platform. "
            f"{mcp_tools.SEARCH_TRACE_TOOL_TEXT} Preferred over full include_results for reading large runs."
        ),
    ),
    "get_sleepwalker_summaries": mcp_tools.ToolText(
        description=(
            "Scan compact summaries of the Content Intelligence and AI Visibility runs stored on this "
            f"computer from the last 1-30 days before drilling into full runs. {_SERIES} {_COMPARISON}"
        ),
        hidden_parameters=frozenset({"test_id"}),
    ),
}

_UNEXPECTED_ERROR = "Sleepwalker hit an unexpected error. The MCP server log has the details."
# After a second signal: how long marking this server's unfinished runs
# stopped may take before the process ends anyway. MCP clients send SIGKILL
# two seconds after SIGTERM.
STOP_AT_ONCE_SECONDS = 1.5


class Backend(Protocol):
    """What the server uses of local_backend.LocalBackend."""

    def call(self, path: str, payload: dict[str, Any]) -> dict[str, Any]: ...

    def stop(self) -> None: ...

    def close(self) -> None: ...


class LocalToolRuntime:
    """Runs catalog tools for the local user against the local backend."""

    def __init__(self, backend: Backend, backend_error: type[Exception]) -> None:
        self._backend = backend
        self._backend_error = backend_error
        # Tool calls whose backend work is running; read when the server stops.
        self.calls_in_flight = 0

    async def guard(self, tool_name: str, scope: str, fn: mcp_tools.ToolWork, metadata: dict[str, Any] | None = None) -> Any:
        # One user holding every scope: no sign-in, rate limit or audit row.
        # The backend blocks, so the work runs off the event loop. A stopping
        # server waits for it rather than closing the backend under it.
        self.calls_in_flight += 1
        try:
            return await anyio.to_thread.run_sync(fn, LOCAL_USER, None)
        finally:
            self.calls_in_flight -= 1

    def engine_call(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self._backend.call(path, payload)
        except self._backend_error as exc:
            detail = str(getattr(exc, "detail", None) or exc).strip() or "The request failed."
            logger.warning("%s failed: %s", path, detail)
            raise ToolError(detail) from exc
        except Exception as exc:
            # The message could carry internals such as provider URLs, and tool
            # results go to the AI client, so it stays in the log.
            logger.exception("%s failed unexpectedly", path)
            raise ToolError(_UNEXPECTED_ERROR) from exc
        if not isinstance(response, dict):
            logger.error("%s returned %s instead of an object", path, type(response).__name__)
            raise ToolError(_UNEXPECTED_ERROR)
        return response


def create_local_server(
    backend: Backend,
    *,
    supported_paths: Collection[str],
    backend_error: type[Exception],
    write_tools_enabled: bool = True,
) -> mcp_tools.CatalogServer:
    """Build the local server: the catalog tools whose engine path the backend supports.

    With write tools off it offers only the tools whose hints say they only
    read: the model list, the run lists and status tools, prompt responses,
    summaries and reports. Runs stay readable, and every tool a response or
    next_action points to is there, while nothing can start work. (The HTTP
    server gates on the catalog's write_tool flag instead.)
    """

    supported = frozenset(supported_paths)
    unknown = supported - {tool.engine_path for tool in mcp_tools.CATALOG}
    if unknown:
        logger.warning("No tool calls these backend paths: %s", ", ".join(sorted(unknown)))

    def include(tool: mcp_tools.CatalogTool) -> bool:
        if tool.engine_path not in supported:
            return False
        return write_tools_enabled or tool.annotations.readOnlyHint is True

    return mcp_tools.create_server(
        LocalToolRuntime(backend, backend_error),
        instructions=LOCAL_INSTRUCTIONS if write_tools_enabled else LOCAL_READ_ONLY_INSTRUCTIONS,
        # include() does the gating for this server.
        write_tools_enabled=True,
        include=include,
        tool_text=LOCAL_TOOL_TEXT,
    )


def serve(load_backend: Callable[[], ModuleType]) -> NoReturn:
    """Serve MCP over stdio until the client disconnects or the user stops it, then exit.

    load_backend returns the backend module: SUPPORTED_PATHS, LocalBackendError
    and LocalBackend, as local_backend.py defines them, and optionally
    redact_secrets and provider_key_values, which mask keys in the log. It is
    called after stdout is reserved for the protocol, so nothing it imports
    can write there. It never returns: it closes the backend, flushes the
    output and ends the process with os._exit, so threads still inside a
    provider call cannot keep the process alive.
    """

    protocol_out = _reserve_stdout_for_protocol()
    _configure_logging(os.environ)
    # The client passes the environment in its configuration. Engine modules
    # load a .env file at import unless this is set.
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    _stop_fastmcp_reading_dotenv()

    try:
        backend_module = load_backend()
        _mask_keys_in_the_log(backend_module, os.environ)
        backend = backend_module.LocalBackend(environ=os.environ)
    except KeyboardInterrupt:
        _exit_process(0)
    except Exception:
        logger.exception("Could not start the Sleepwalker backend")
        _exit_process(1)

    def stop_at_once(code: int) -> None:
        _stop_backend_briefly(backend)
        _exit_process(code)

    code = 1
    try:
        write_tools_enabled = mcp_tools.write_tools_enabled_from_env(os.environ)
        if not write_tools_enabled:
            logger.info("MCP_ENABLE_WRITE_TOOLS is off: serving read-only tools")
        server = create_local_server(
            backend,
            supported_paths=backend_module.SUPPORTED_PATHS,
            backend_error=backend_module.LocalBackendError,
            write_tools_enabled=write_tools_enabled,
        )
        anyio.run(_serve_stdio, server, protocol_out, stop_at_once)
        code = 0
    except KeyboardInterrupt:
        # Ctrl-C where the event loop cannot receive signals (Windows).
        logger.info("Stopped")
        code = 0
    except BaseException:
        logger.exception("The MCP server stopped with an error")
    finally:
        # The session is over. A signal from here on ends the process at once.
        _exit_at_once_on_signal()
        try:
            backend.close()
        except Exception:
            logger.exception("Could not close the Sleepwalker backend")
        _exit_process(code, protocol_out)


def main() -> NoReturn:
    """Serve the local backend to the MCP client that started this process."""

    serve(_load_local_backend)


def _load_local_backend() -> ModuleType:
    import local_backend  # loads the engine library, so only after stdout is reserved

    return local_backend


def _reserve_stdout_for_protocol() -> TextIO:
    """Keep standard output for MCP messages and return the stream to write them to.

    The protocol gets a private duplicate of the original stdout. File
    descriptor 1 and sys.stdout then point at stderr, so a print() or any
    library writing to stdout, from Python or native code, ends up in the log
    instead of corrupting the protocol.
    """

    protocol_fd = os.dup(1)
    os.dup2(2, 1)
    if sys.stdout is not None:
        sys.stdout.flush()  # anything already buffered now goes to stderr
    sys.stdout = sys.stderr
    # The same stream the SDK would build on sys.stdout.
    return io.TextIOWrapper(os.fdopen(protocol_fd, "wb"), encoding="utf-8")


def _configure_logging(environ: Mapping[str, str]) -> None:
    # Quiet unless something goes wrong; LOG_LEVEL=INFO also logs startup and requests.
    level = logging.getLevelName((environ.get("LOG_LEVEL") or "WARNING").strip().upper())
    if not isinstance(level, int):
        level = logging.WARNING
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
        force=True,
    )
    logging.captureWarnings(True)
    # pydantic-settings raises this about FastMCP's own settings class on every
    # start. It is harmless and nothing here can fix it.
    warnings.filterwarnings("ignore", message=r"Field 'lifespan' has an incomplete definition")
    # At INFO these log every request URL, which can carry provider keys.
    for name in ("httpx", "httpcore", "hpack"):
        logging.getLogger(name).setLevel(logging.WARNING)


class _KeyMaskingFormatter(logging.Formatter):
    """Formats a record with another formatter, then masks key-like text in the result."""

    def __init__(self, formatter: logging.Formatter, mask: Callable[[str], str]) -> None:
        super().__init__()
        self._formatter = formatter
        self._mask = mask

    def format(self, record: logging.LogRecord) -> str:
        return self._mask(self._formatter.format(record))


def _mask_keys_in_the_log(backend_module: ModuleType, environ: Mapping[str, str]) -> None:
    """Mask the provider keys, and anything shaped like a key, in every log line.

    Provider errors can quote a key (some providers put it in the request URL),
    and the log keeps exception messages and tracebacks.
    """

    redact = getattr(backend_module, "redact_secrets", None)
    key_values = getattr(backend_module, "provider_key_values", None)
    if redact is None:
        return
    secrets = list(key_values(environ)) if key_values is not None else []

    def mask(text: str) -> str:
        return redact(text, secrets, max_chars=sys.maxsize)

    for handler in logging.getLogger().handlers:
        handler.setFormatter(_KeyMaskingFormatter(handler.formatter or logging.Formatter(), mask))


def _stop_fastmcp_reading_dotenv() -> None:
    """Keep FastMCP's settings class from reading a .env file in the working directory.

    It would only take FASTMCP_ values from it, and this server passes every
    FastMCP setting itself, so nothing there could apply; this keeps the file
    from being read at all. It changes the class for this process only, which
    is the local server.
    """

    try:
        from mcp.server.fastmcp import server as fastmcp_server

        fastmcp_server.Settings.model_config["env_file"] = None
    except (ImportError, AttributeError, TypeError):  # pragma: no cover - another SDK layout
        logger.warning("Could not stop FastMCP from reading a .env file")


def _exit_process(code: int, *streams: TextIO) -> NoReturn:
    """Flush the output and end the process at once.

    os._exit does not wait for other threads, so a background provider call
    (the backend's pool threads are not daemon threads) cannot keep the
    process running after the server is done.
    """

    for stream in (*streams, sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):
            stream.flush()
    for handler in logging.getLogger().handlers:
        with contextlib.suppress(Exception):
            handler.flush()
    os._exit(code)


def _exit_at_once_on_signal() -> None:
    """From now on SIGINT and SIGTERM end the process at once."""

    def handler(signum: int, _frame: Any) -> None:
        logger.warning("Stopping at once on %s", signal.Signals(signum).name)
        _exit_process(128 + signum)

    for signum in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(ValueError, OSError):  # not the main thread, or no such signal
            signal.signal(signum, handler)


def _stop_backend_briefly(backend: Backend) -> None:
    """Mark the backend's unfinished runs stopped, waiting STOP_AT_ONCE_SECONDS at most."""

    stop = getattr(backend, "stop", None)
    if stop is None:
        return

    def run() -> None:
        try:
            stop()
        except Exception:
            logger.exception("Could not mark unfinished runs stopped")

    thread = threading.Thread(target=run, name="sleepwalker-mcp-stop", daemon=True)
    thread.start()
    thread.join(STOP_AT_ONCE_SECONDS)


class _Shutdown:
    """Whether the server was asked to stop: by a signal, or by the client closing stdin."""

    def __init__(self, calls_in_flight: Callable[[], int], stop_at_once: Callable[[int], None]) -> None:
        self.requested = False
        self.calls_in_flight = calls_in_flight
        self.stop_at_once = stop_at_once

    def waiting_note(self) -> str | None:
        waiting = self.calls_in_flight()
        if not waiting:
            return None
        return f"{waiting} tool {'call' if waiting == 1 else 'calls'}"

    def client_left(self) -> None:
        """The client closed stdin. Called from the thread that reads it."""

        self.requested = True
        if (waiting := self.waiting_note()) is not None:
            logger.warning("The client closed the connection; waiting for %s to finish", waiting)


async def _serve_stdio(
    server: mcp_tools.CatalogServer,
    protocol_out: TextIO,
    stop_at_once: Callable[[int], None] = _exit_process,
) -> None:
    """Serve one MCP session on stdin and the reserved stdout.

    It ends when the client closes stdin, or on Ctrl-C or SIGTERM, once the
    tool calls already running have finished. A second signal, or a signal
    after the client closed stdin, calls stop_at_once(128 + signal number).
    """

    tools = await server.list_tools()
    logger.info("Serving %d Sleepwalker tools over stdio", len(tools))
    logger.debug("Tools: %s", ", ".join(tool.name for tool in tools))

    runtime = server.tool_runtime
    shutdown = _Shutdown(
        calls_in_flight=lambda: int(getattr(runtime, "calls_in_flight", 0)),
        stop_at_once=stop_at_once,
    )
    # FastMCP.run_stdio_async() always writes to sys.stdout, which now points
    # at stderr. This runs the same session on the reserved stream instead.
    protocol_server = server._mcp_server
    async with anyio.create_task_group() as tasks:
        # A signal cancels only this scope. The signal task stays outside it,
        # so a second signal still arrives while tool calls finish.
        serving = anyio.CancelScope()
        await tasks.start(_stop_on_signal, serving, shutdown)
        with serving:
            with _stdin_lines(shutdown.client_left) as stdin_lines:
                async with stdio_server(
                    stdin=stdin_lines,
                    stdout=anyio.wrap_file(protocol_out),
                ) as (read_stream, write_stream):
                    await protocol_server.run(
                        read_stream,
                        write_stream,
                        protocol_server.create_initialization_options(),
                    )
        tasks.cancel_scope.cancel()


async def _stop_on_signal(
    serving: anyio.CancelScope,
    shutdown: _Shutdown,
    *,
    task_status: anyio.abc.TaskStatus[None] = anyio.TASK_STATUS_IGNORED,
) -> None:
    try:
        with anyio.open_signal_receiver(signal.SIGINT, signal.SIGTERM) as signals:
            task_status.started()
            async for signum in signals:
                name = signal.Signals(signum).name
                if shutdown.requested:
                    logger.warning("Stopping at once on %s", name)
                    shutdown.stop_at_once(128 + signum)
                    return
                shutdown.requested = True
                logger.info("Stopping on %s", name)
                serving.cancel()
                if (waiting := shutdown.waiting_note()) is not None:
                    logger.warning(
                        "Waiting for %s to finish before stopping. Press Ctrl-C again to stop at once.",
                        waiting,
                    )
    except NotImplementedError:
        # No signal support in the event loop (Windows): Ctrl-C arrives as
        # KeyboardInterrupt, which serve() handles.
        task_status.started()
        await anyio.sleep_forever()


def _stdin_lines(on_eof: Callable[[], None] | None = None) -> MemoryObjectReceiveStream[str]:
    """Stream the lines of stdin, read by a daemon thread.

    The SDK reads stdin in an AnyIO worker thread that a stopping session
    waits for, so Ctrl-C would hang until the client sent another line. A
    daemon thread's pending read is simply left behind. It reads the file
    descriptor directly, so it holds no lock that interpreter shutdown needs.
    on_eof is called from that thread when the client closes stdin.
    """

    send_stream, receive_stream = anyio.create_memory_object_stream[str](0)
    token = anyio.lowlevel.current_token()

    def send(line: bytes) -> None:
        text = line.removesuffix(b"\r").decode("utf-8", errors="replace")
        anyio.from_thread.run(send_stream.send, text, token=token)

    def read_lines() -> None:
        buffer = bytearray()
        try:
            while chunk := os.read(0, 65536):
                searched = len(buffer)
                buffer += chunk
                while (end := buffer.find(b"\n", searched)) >= 0:
                    line = bytes(buffer[:end])
                    del buffer[: end + 1]
                    searched = 0
                    send(line)
            if buffer:
                send(bytes(buffer))
            if on_eof is not None:
                on_eof()
        except Exception:
            # The session ended first (or stdin failed): stop reading.
            logger.debug("Stopped reading stdin", exc_info=True)
        finally:
            with contextlib.suppress(Exception):
                anyio.from_thread.run_sync(send_stream.close, token=token)

    threading.Thread(target=read_lines, name="sleepwalker-mcp-stdin", daemon=True).start()
    return receive_stream


if __name__ == "__main__":
    main()
