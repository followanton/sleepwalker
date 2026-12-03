---
title: Scopes
description: Scopes for Sleepwalker API keys and MCP tokens.
---

Scopes describe what an API key or MCP token can do.

- **API keys** created on the console's **API** screen include every action
  scope by default. Turn off **Allow actions** when a client should only read
  reports. A key created or stored without any scopes is read-only: it gets
  the two read scopes, never the action scopes.
- **MCP bearer tokens** created on the **MCP** screen get the two read scopes,
  plus the action scopes when **Allow actions** is on. The console shows that
  option while MCP write tools are enabled, and selects it by default.
- **MCP OAuth** connections request the action scopes only while the MCP server
  offers write tools (`MCP_ENABLE_WRITE_TOOLS=true`).

The engine can stop issuing action scopes altogether:
`ENABLE_API_KEY_WRITE_SCOPES=false` for API keys and
`ENABLE_MCP_WRITE_TOKEN_SCOPES=false` for MCP tokens. See
[Configuration](../self-hosting/configuration.md#feature-gates).

## Read scopes

| Scope | Allows |
|---|---|
| `tests:read` | List and inspect the account's saved tests. |
| `runs:read` | Read the account's run summaries, statuses, results, usage and activity. |

## Action scopes

| Scope | Allows |
|---|---|
| `pages:content:serialize` | Serialize page content. |
| `visibility:prompts:suggest` | Generate visibility prompt ideas. |
| `visibility:runs:create` | Queue and cancel AI Visibility runs. |
| `content_intelligence:trends:discover` | Discover content trends. |
| `content_intelligence:content:score` | Score content. |
| `content_intelligence:runs:create` | Queue Content Intelligence runs. |

## Scope errors

A request without the required scope fails with `403` and
`detail.reason = "missing_scope"`. Use this page to understand those errors,
to audit existing keys and to build integrations with narrow scopes.

## Legacy MCP alias

`runs:write` is an MCP-only alias kept for older bearer tokens. It grants the
MCP action scopes above. API keys do not accept it, and new integrations should
use the exact action scopes instead.
