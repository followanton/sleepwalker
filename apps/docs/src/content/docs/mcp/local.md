---
title: Local mode
description: Run the Sleepwalker MCP server on your computer with your own AI provider keys, without Docker, a database or an account.
---

In local mode, the Sleepwalker MCP server runs as a program on your computer.
Your MCP client, such as Claude Code, Claude Desktop or Cursor, starts it and
talks to it over stdio (the program's standard input and output). The server
calls the AI providers with your own keys and saves the results in a file on
your computer.

Local mode needs no Docker, database, account or token. It is for one person.
Use the full app when you want tests that run on a schedule, email alerts, the
HTTP API and the CLI, or access for several people and programs. See
[Self-hosting](../self-hosting/index.md). Local mode and the full app keep
separate data.

## What you need

- Git.
- [uv](https://docs.astral.sh/uv/getting-started/installation/). It installs
  Python and the server's dependencies.
- An API key for at least one AI provider. With OpenAI and Perplexity keys,
  every local tool works.

Local mode is tested on Apple silicon Macs and Linux. On an Intel Mac, uv has to
build one dependency from source, which needs a Rust toolchain.

## Install

Clone the repository and install the dependencies once:

```bash
git clone https://github.com/followanton/sleepwalker.git
cd sleepwalker
uv --directory apps/engine sync --frozen
```

The last command downloads the dependencies ahead of time. Without it, the first
start can take longer than your client waits.

Note two full paths for the client settings:

```bash
pwd       # the repository folder, for example /Users/you/sleepwalker
which uv  # the uv program, for example /opt/homebrew/bin/uv
```

## Connect your client

### Claude Code

```bash
claude mcp add sleepwalker --scope user \
  -e OPENAI_API_KEY=your-openai-key \
  -e PERPLEXITY_API_KEY=your-perplexity-key \
  -- uv --directory /path/to/sleepwalker/apps/engine run sleepwalker_mcp.py
```

Replace `/path/to/sleepwalker` with the repository folder. `--scope user` makes
the server available in all your projects. Run `claude mcp list` to check that
it connects.

### Claude Desktop

Add the server to Claude Desktop's configuration file,
`claude_desktop_config.json`. On macOS it is in
`~/Library/Application Support/Claude/`, and on Windows in `%APPDATA%\Claude\`.

```json
{
  "mcpServers": {
    "sleepwalker": {
      "command": "/opt/homebrew/bin/uv",
      "args": [
        "--directory",
        "/path/to/sleepwalker/apps/engine",
        "run",
        "sleepwalker_mcp.py"
      ],
      "env": {
        "OPENAI_API_KEY": "your-openai-key",
        "PERPLEXITY_API_KEY": "your-perplexity-key"
      }
    }
  }
}
```

Set `command` to the full path that `which uv` printed. Claude Desktop does not
use your shell's `PATH`, so a bare `uv` may not start. Restart Claude Desktop
after you save the file.

### Cursor and other clients

Cursor reads the same `mcpServers` format from `~/.cursor/mcp.json`. Any MCP
client that starts local stdio servers works the same way: it runs
`uv --directory /path/to/sleepwalker/apps/engine run sleepwalker_mcp.py` with
your keys in the environment.

## Provider keys

| Key | Enables |
|---|---|
| `OPENAI_API_KEY` | ChatGPT in AI Visibility, prompt suggestions, content scoring and Content Intelligence runs |
| `PERPLEXITY_API_KEY` | Perplexity in AI Visibility, trend discovery, Content Intelligence runs, and content scoring when you don't pass trends |
| `XAI_API_KEY` | Grok in AI Visibility |
| `GEMINI_API_KEY` | Gemini in AI Visibility |

A tool that needs a missing key fails with a message that names the key.
`list_sleepwalker_visibility_models` shows the platforms you can use and the key
that each other platform needs. The model and timeout settings in the
[configuration
reference](../self-hosting/configuration.md#model-and-timeout-overrides), such
as `PERPLEXITY_MODEL`, work in local mode too. Gemini's [search
traces](../workflows/ai-visibility.md#search-traces) are recorded only when you
add `GEMINI_SEARCH_TRACE=true` to the same `env` block.

The providers bill you directly for every call. Local mode has no credits, so
set a spending limit with each provider.

## Tools

Local mode offers 15 of the 22 Sleepwalker tools:

| Group | Tools |
|---|---|
| Page serialization | `serialize_sleepwalker_page_content` |
| AI Visibility | `suggest_sleepwalker_visibility_prompts`, `list_sleepwalker_visibility_models`, `create_sleepwalker_visibility_run`, `list_sleepwalker_visibility_runs`, `get_sleepwalker_visibility_run_status`, `cancel_sleepwalker_visibility_run`, `get_sleepwalker_prompt_response` |
| Content Intelligence | `discover_sleepwalker_content_trends`, `score_sleepwalker_content`, `create_sleepwalker_content_run`, `list_sleepwalker_content_runs`, `get_sleepwalker_content_run_status` |
| Reports | `get_sleepwalker_summaries`, `get_sleepwalker_reports_by_url` |

The other seven tools work with saved tests, which only the full app has:
`list_sleepwalker_tests`, `create_sleepwalker_test`, `update_sleepwalker_test`,
`delete_sleepwalker_test`, `get_sleepwalker_test_results`,
`get_sleepwalker_run_result` and `get_sleepwalker_consistent_recommendations`.

Without saved tests, `get_sleepwalker_summaries` and
`get_sleepwalker_reports_by_url` group your runs into series. Runs of the same
kind form a series when they check the same page, language and country. AI
Visibility runs also need the same brand.

The page address is compared without `https://`, `www.`, a trailing slash, the
order of query parameters, and tracking parameters (`utm_` parameters, `gclid`,
`fbclid` and `msclkid`). The letter case of the path and the other query
parameters count, so `/Docs` and `/docs`, or `/item?id=1` and `/item?id=2`, are
different pages. `get_sleepwalker_reports_by_url` looks an address up without
letter case or query, so it can find several series, and lists each one on its
own.

A run that finished with results is compared with the latest earlier run in its
series that also finished with results. A run that is still in progress, or that
finished without a successful result (for example a cancelled run), shows no
rates and no changes.

## How runs work

`create_sleepwalker_visibility_run` and `create_sleepwalker_content_run` return
a run ID right away. The server then works through the run in the background: up
to four AI Visibility probes or Content Intelligence runs at a time (see
`SLEEPWALKER_MAX_WORKERS`). Your agent checks progress and reads results with
the status tools. The other tools, such as page serialization and content
scoring, call the providers directly while the tool call runs.

A run only makes progress while the server runs. Your client stops the server
when you quit the client or end the session. Any run that is not finished by
then gets the error code `process_stopped`. Results that came back before the
stop are kept: an AI Visibility run with at least one successful probe ends
`partially_completed`, any other run `failed`. To run it again, start a new run.
If you set an idempotency key, use a new one, because the old key returns the
stopped run.

When it stops, the server first lets tool calls that are running finish, then
marks the unfinished runs and exits without waiting for provider calls still in
the background. In a terminal, press Ctrl+C a second time to stop at once.

If the database cannot be written for a while (another program holds it, the
disk is full), the server tries again and keeps finished results in memory until
they are saved. A result that still cannot be saved is marked failed with the
error code `storage_error`.

You can connect several clients at the same time. They share the same data, and
each server only works on the runs it started.

## Your data

Local mode keeps everything in one SQLite database,
`~/.sleepwalker/sleepwalker.db`. The server creates the folder so that only your
user account can read it. If the folder or database already exists with wider
permissions, the server narrows them and logs a warning; if another user owns
it, the server refuses to start. The database holds your runs: prompts, answers,
citations, search traces and page results. It holds no keys: error messages are
stored and shown without anything that looks like a key, and the server log
masks keys too.

- To back up your results, copy the `sleepwalker.db*` files in that folder while
  no client is running. The folder can also hold the CLI's settings and API key,
  so don't share a copy of the whole folder.
- To start over, quit your clients and delete only the database files,
  `~/.sleepwalker/sleepwalker.db*`. Keep the folder: the Sleepwalker CLI stores
  its config there too.

The server only contacts the AI providers and the pages you ask it to read. It
refuses addresses on private and local networks.

## Settings

Put these in the same `env` block as your keys:

| Setting | Default | What it does |
|---|---|---|
| `SLEEPWALKER_DATA_DIR` | `~/.sleepwalker` | Folder for the database. Use an absolute path: a relative path is taken from `apps/engine`, the folder the server runs in. |
| `SLEEPWALKER_MAX_WORKERS` | `4` | How many AI Visibility probes and Content Intelligence runs the server works on at the same time, 1 to 16. The other tools call the providers directly and do not count. |
| `MCP_ENABLE_WRITE_TOOLS` | `true` | Set it to `false` to offer only the eight tools that read stored runs: `list_sleepwalker_visibility_models`, `list_sleepwalker_visibility_runs`, `get_sleepwalker_visibility_run_status`, `get_sleepwalker_prompt_response`, `list_sleepwalker_content_runs`, `get_sleepwalker_content_run_status`, `get_sleepwalker_summaries` and `get_sleepwalker_reports_by_url`. Nothing can start a run, read a page or call a provider. |
| `LOG_LEVEL` | `WARNING` | Set it to `INFO` to log the start and each request. The server logs to stderr, which most clients keep in their MCP logs. |

## Security

Your client's configuration file holds your provider keys. Keep it private and
out of shared folders and source control.

An agent can start runs that cost money on your keys. Most clients ask you
before an agent uses a tool. Keep that check on for the tools that create runs
if you want to approve each one.

## Troubleshooting

| Problem | What to do |
|---|---|
| The client says the server failed to start | Run the command from your client settings in a terminal. The server waits for input and prints nothing on success. Press Ctrl+C to stop it. If it prints an error, fix that first. |
| `uv` is not found | Use the full path from `which uv` as the command. |
| The first start is slow or times out | Run `uv --directory apps/engine sync --frozen` in the repository folder, then restart the client. |
| A tool says a key is missing | Add the key that the message names to the client's `env` settings, then restart the client. |
| A run ended with the error code `process_stopped` | The server stopped before the run finished, usually because the client quit. Start a new run, with a new idempotency key if you set one. |
| The server says another user owns the data folder | Set `SLEEPWALKER_DATA_DIR` to a folder that your user owns, or fix the owner of the folder and its database. |
