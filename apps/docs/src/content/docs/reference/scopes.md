---
title: Scopes
description: Scopes of Sleepwalker API keys and MCP tokens, and what each one allows.
---

Scopes say what an API key or an MCP token may do. The server checks them on
every request.

You choose the scopes when you create a key or a token with the
[admin command](../self-hosting/administration.md#api-keys):

| Option | Scopes |
|---|---|
| no option | Every scope on this page. |
| `--read-only` | The two read scopes. |
| `--scopes <list>` | Exactly the scopes in the list, separated by commas. |

For example, this key can run saved tests and read their results, and nothing
else:

```bash
docker compose -f deploy/compose/docker-compose.yml exec engine \
  python manage.py keys create --name "Nightly report" \
  --scopes tests:read,tests:run,runs:read
```

The scopes of a key or token do not change. If you need others, create a new
one and revoke the old one.

## Read scopes

| Scope | Allows |
|---|---|
| `tests:read` | List and read saved tests. |
| `runs:read` | Read run summaries, statuses, results, usage and activity. |

## Action scopes

| Scope | Allows |
|---|---|
| `tests:write` | Create, change and delete saved tests. |
| `tests:run` | Run a saved test now and wait for the result. API keys only. |
| `pages:content:serialize` | Serialize page content. |
| `visibility:prompts:suggest` | Generate AI Visibility prompt ideas. |
| `visibility:runs:create` | Queue and cancel AI Visibility runs. |
| `content_intelligence:trends:discover` | Discover content trends. |
| `content_intelligence:content:score` | Score content. |
| `content_intelligence:runs:create` | Queue Content Intelligence runs. |

Every action scope can use credits. That includes `tests:write`, because a
scheduled test uses credits on every run. For a program that only reads
results, create the key with `--read-only`.

A program that creates a run and polls for its result needs `runs:read` as
well.

## MCP server

MCP tokens have the same scopes as API keys, except `tests:run`.

An app that connects through OAuth gets the scopes of the MCP token that you
paste on the approval page, no more. See
[Connect to the MCP server](../mcp/setup.md#oauth-connection).

With `MCP_ENABLE_WRITE_TOOLS=false`, the MCP server offers only its read tools,
whatever the scopes of the token are.

## Scope errors

An API request without the required scope fails with `403`:

```json
{
  "detail": "API key is missing required scope"
}
```

An MCP tool call fails with the message `MCP token is missing required scope`.
The page of each [API endpoint](../api/index.md) names the scope it needs.
