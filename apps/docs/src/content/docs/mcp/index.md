---
title: MCP
description: Connect your Sleepwalker instance to MCP clients and agents.
---

The Sleepwalker MCP server lets agents read Sleepwalker reports and run scoped
Sleepwalker actions through the Model Context Protocol.

Use MCP when you want an AI agent to work with Sleepwalker directly from a
client such as Claude, Cursor, a local MCP host or another automation
environment.

## Two ways to run it

| Mode | What runs | Use it when |
|---|---|---|
| [Local mode](local.md) | Your MCP client starts the server on your computer and talks to it over stdio. Results stay in a local file. | You work alone and want to start quickly. No Docker, database, account or token. |
| Full app | The server runs next to the engine and Supabase, and clients connect over HTTP. | You also want the console, the API, saved tests, schedules or several users. |

The rest of this page describes the full app.

## Endpoint

The MCP server is optional. Start it with the compose `mcp` profile (see
[Self-hosting](../self-hosting/index.md#6-start-sleepwalker)) or with
`uv run uvicorn mcp_server_cloud:app --port 8002` from `apps/engine`. Its
endpoint on a local instance is:

```text
http://localhost:8002/mcp
```

The **MCP** screen in the console shows your instance's endpoint.

## Authentication

| Method | Use when |
|---|---|
| Bearer token | The client sends an `Authorization` header, or you use a local proxy, a script or custom automation. Works on every instance. |
| OAuth | The client supports remote MCP sign-in. Only available after you configure OAuth on a public HTTPS address. See [Security](../self-hosting/security.md#mcp-oauth). |

Bearer tokens start with `sw_mcp_live_`. They belong to one user, can be
revoked and are shown once. Store them like passwords.

See [MCP setup](setup.md) for client examples.

## What MCP can do

| Category | Use it for |
|---|---|
| Read tools | Inspect saved tests, reports, summaries, prompt responses and recurring recommendations. |
| Action tools | Serialize pages, suggest prompts, discover trends, score content and queue saved runs. |

A token with only read scopes sees only the read tools. Action tools need
action scopes, and the server only offers them while `MCP_ENABLE_WRITE_TOOLS`
is on (the default).

## Tool groups

| Group | Tools |
|---|---|
| Saved reports | `list_sleepwalker_tests`, `get_sleepwalker_summaries`, `get_sleepwalker_test_results`, `get_sleepwalker_reports_by_url`, `get_sleepwalker_run_result`, `get_sleepwalker_prompt_response`, `get_sleepwalker_consistent_recommendations` |
| Page serialization | `serialize_sleepwalker_page_content` |
| AI Visibility | `suggest_sleepwalker_visibility_prompts`, `create_sleepwalker_visibility_run`, `cancel_sleepwalker_visibility_run`, `list_sleepwalker_visibility_models`, `list_sleepwalker_visibility_runs`, `get_sleepwalker_visibility_run_status` |
| Content Intelligence | `discover_sleepwalker_content_trends`, `score_sleepwalker_content`, `create_sleepwalker_content_run`, `list_sleepwalker_content_runs`, `get_sleepwalker_content_run_status` |

Start with [Read tools](tools/read-tools.md) if you want an agent to inspect
existing data. Start with [AI Visibility runs](tools/visibility-runs.md) or
[Content Intelligence](tools/content-intelligence.md) if you want an agent to
create new work.

## Credits

Read tools do not use credits. Action tools return a compact `billing` block
and share the account's credits with the console and the API:

| Action | Credits |
|---|---:|
| Page content serialization | 1 |
| Prompt suggestion batch | 1 |
| Trend discovery | 1 |
| Content score with supplied trends | 2 |
| Content score without supplied trends | 3 |
| AI Visibility probe | the model's price per probe |
| Content Intelligence run, `score` depth | 3 |
| Content Intelligence run, `full` depth | 6 |

See [MCP credits](reference/credits.md) and [Credits](../self-hosting/credits.md).

## Response size

MCP clients work best with bounded responses. Sleepwalker returns compact
summaries by default and offers drilldown tools for heavier data:

- `get_sleepwalker_prompt_response` for one AI Visibility answer at a time;
- `serialize_sleepwalker_page_content` with `max_chars` and `offset` for long
  pages;
- status tools with `include_result` or `include_results` only when you need
  the full details.

See [MCP limits](reference/limits.md) for payload and polling guidance.

## Common workflow

```text
connect MCP
  -> list tests or create a run
  -> poll status
  -> read the compact result
  -> fetch detailed answers or page chunks only when needed
```

MCP and the API use the same action contract. An automation you build with MCP
first maps directly onto the matching API routes later.
