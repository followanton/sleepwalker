---
title: MCP
description: Let AI agents use Sleepwalker through the Model Context Protocol, in local mode or with your own server.
---

The Sleepwalker MCP server lets AI agents use Sleepwalker through the Model
Context Protocol (MCP). From a client such as Claude Code, Claude or Cursor, an
agent can check how AI platforms talk about a brand, score a page, set up tests
that repeat, and read the results.

## Two ways to run it

| Mode | What runs | Use it when |
|---|---|---|
| [Local mode](local.md) | Your MCP client starts the server on your computer. Results stay in a local file. | You work alone and want to start quickly. No Docker, database, account or token. It has 15 of the 22 tools. |
| [Full app](../self-hosting/index.md) | The MCP server runs next to the engine and a PostgreSQL database, and clients connect over HTTP. | You want saved tests that run on a schedule, email alerts, the API and the CLI, or access for several people and programs. |

The rest of this page describes the full app.

## Endpoint

Docker Compose starts the MCP server with the rest of the stack. On your own
computer, its endpoint is:

```text
http://localhost:8002/mcp
```

For clients on other machines, serve it on a public [HTTPS
address](../self-hosting/security.md#https). The endpoint is then that address
followed by `/mcp`.

## Access

Every client needs access that you give it on the server:

| Method | Use it for |
|---|---|
| Bearer token | Clients on your computer, scripts and your own programs. You create an MCP token with `manage.py`, and the client sends it in the `Authorization` header. Works everywhere, also on `localhost`. |
| OAuth | Hosted connectors, such as Claude on the web or ChatGPT. It needs a public HTTPS address and [some settings](../self-hosting/security.md#mcp-oauth). You approve each app by pasting one of your MCP tokens, and the app gets a token of its own. |

All tokens start with `sw_mcp_live_`. A token belongs to one account, reaches
only the data of that account, and you can revoke it at any time. Treat it like
a password.

[MCP setup](setup.md) shows how to connect each kind of client.

## Tools

| Group | Tools |
|---|---|
| Saved tests | `list_sleepwalker_tests`, `create_sleepwalker_test`, `update_sleepwalker_test`, `delete_sleepwalker_test` |
| Reports | `get_sleepwalker_summaries`, `get_sleepwalker_test_results`, `get_sleepwalker_reports_by_url`, `get_sleepwalker_run_result`, `get_sleepwalker_prompt_response`, `get_sleepwalker_consistent_recommendations` |
| Page serialization | `serialize_sleepwalker_page_content` |
| AI Visibility | `suggest_sleepwalker_visibility_prompts`, `create_sleepwalker_visibility_run`, `cancel_sleepwalker_visibility_run`, `list_sleepwalker_visibility_models`, `list_sleepwalker_visibility_runs`, `get_sleepwalker_visibility_run_status` |
| Content Intelligence | `discover_sleepwalker_content_trends`, `score_sleepwalker_content`, `create_sleepwalker_content_run`, `list_sleepwalker_content_runs`, `get_sleepwalker_content_run_status` |

[MCP tools](tools/index.md) describes each of them.

Every client sees all tools. The [scopes](../reference/scopes.md) of its token
decide which ones it can use: a call outside them fails with
`MCP token is missing required scope`. A read-only token can read tests, runs
and results, and nothing else.

With `MCP_ENABLE_WRITE_TOOLS=false`, the server offers only
`list_sleepwalker_tests` and the six report tools, whatever a token allows.

## Credits

Reading, and creating or changing saved tests, uses no credits. Tools that read
a page or ask AI providers do, and so does every run of a saved test. The
balance belongs to the account, so MCP, the API and the CLI share it. See [MCP
credits](reference/credits.md).

## Response size

MCP clients work best with small responses. Sleepwalker returns compact results
and has tools for the details:

- `get_sleepwalker_prompt_response` for one AI Visibility answer at a time;
- `serialize_sleepwalker_page_content` with `max_chars` and `offset` for long
  pages;
- status tools with `include_result` or `include_results` when you need
  everything.

See [MCP limits](reference/limits.md).

## Common workflow

```text
connect the client
  -> list tests, or create a run
  -> poll the status until the run is finished
  -> read the compact result
  -> fetch single answers or page chunks only when needed
```

The [API](../api/index.md) offers the same actions. A workflow that you tried
with an agent can become a script later.
