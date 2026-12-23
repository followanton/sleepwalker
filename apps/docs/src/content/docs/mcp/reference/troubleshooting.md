---
title: MCP troubleshooting
description: Find out why an MCP client does not connect to Sleepwalker, a tool is missing or a call fails.
---

This page is about the MCP server of the full app. For the one that your client
starts on your computer, see [Local mode](../local.md#troubleshooting).

## The client does not connect

1. Open `http://localhost:8002/health` on the machine that runs Sleepwalker. If
   it does not answer, look at the state of the containers and at the log:

   ```bash
   docker compose -f deploy/compose/docker-compose.yml ps
   docker compose -f deploy/compose/docker-compose.yml logs mcp
   ```

2. Check the address in the client. It ends in `/mcp`:
   `http://localhost:8002/mcp` on the same computer, or your public HTTPS
   address followed by `/mcp`. Other machines cannot reach port 8002, because it
   listens on `127.0.0.1` only.
3. Check the header. It is `Authorization: Bearer <token>`, and the token starts
   with `sw_mcp_live_`. An API key does not work here.
4. Check that the client supports the Streamable HTTP transport. If it only
   starts local servers, use [`mcp-remote`](../setup.md#claude-desktop).

This shows what the server says to your token, without a client:

```bash
curl -s -i http://localhost:8002/mcp \
  -H "Authorization: Bearer $SLEEPWALKER_MCP_TOKEN" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}'
```

| Answer | What to do |
|---|---|
| `200` with a list of tools | The server and the token work. The problem is in the client's settings. |
| `401 Missing MCP bearer token` | The `Authorization` header is missing. |
| `401 Invalid MCP bearer token` | The token is mistyped or is an API key. |
| `401 MCP token has been revoked` or `401 MCP token has expired` | [Create a new token](../setup.md#before-you-start), or connect the app again. |
| `403 Account suspended` | [End the suspension](../../self-hosting/administration.md#change-an-account) with `manage.py accounts update --activate`. |
| `403 Invalid Origin header` | The client runs in a web page. Add its origin to `MCP_ALLOWED_ORIGINS`. |
| `421 Invalid Host header` | Add the host name of your address to `MCP_ALLOWED_HOSTS`. |
| `500` | Something went wrong in the server. Its log shows the cause. |
| `503` | The MCP server cannot reach the database. The token stays valid. Try again when the database is back. |

A client should throw its token away only after a `401`.
[Configuration](../../self-hosting/configuration.md#mcp-server) describes the
settings.

## A tool is missing

- After an update of Sleepwalker, many clients still show the old list. Restart
  the client or connect it again.
- With `MCP_ENABLE_WRITE_TOOLS=false`, the server offers 7 of the 22 tools.
- [Local mode](../local.md#tools) has 15 tools.

The scopes of a token do not change the list. They decide which calls succeed.

## A tool call fails

| Message or reason | What to do |
|---|---|
| `MCP token is missing required scope` | Use a token with that [scope](../../reference/scopes.md). A read-only token cannot create or change anything. |
| `MCP rate limit exceeded` | Wait, or raise the [limit](limits.md#rate-limits). |
| `too_many_active_actions` | Wait until one of the other page actions is done. |
| `insufficient_credits` | [Add credits](../../self-hosting/credits.md#top-up-an-account). |
| `platform_not_configured` | The server has no key for that platform. Choose another platform or [add the key](../../self-hosting/configuration.md#ai-provider-keys). |
| `invalid_saved_test` | An input is not allowed. `field` and `message` say which one and why. |
| `Unsafe or unsupported URL` | Use the address of a public page. |
| `Missing OPENAI_API_KEY` or `Missing PERPLEXITY_API_KEY` | Add that key to the engine's settings. |
| `Engine delegation request failed` | The MCP server cannot reach the engine. Check that the engine runs and that `ENGINE_INTERNAL_BASE_URL` is right. |
| `Invalid internal MCP secret` | `ENGINE_INTERNAL_MCP_SECRET` is not the same for the engine and the MCP server. |

## A hosted connector does not connect

OAuth has to be [set up on the server](../../self-hosting/security.md#mcp-oauth)
first. These messages point to a setting:

| Message | What to do |
|---|---|
| `invalid_redirect_uri` | Put the client's callback URL into `MCP_OAUTH_REDIRECT_URIS`, exactly as the client sends it. While the setting is empty, OAuth is off. |
| `invalid_client` | The client ID or the client secret in the connector is not the one from the server's settings. |
| `invalid_resource` | The address in the connector differs from the server's public address. Check `MCP_PUBLIC_BASE_URL`. |

These appear on the approval page:

| Message | What to do |
|---|---|
| `That token is not valid.` | Copy an active token again, or create one with `manage.py tokens create`. |
| `That token belongs to an app` | Paste a token that you made with `manage.py`. |
| `That token does not include the access this app asks for.` | Paste a token with more scopes. |
| `Too many attempts.` | Wait up to 15 minutes. |
| `The database is not available.` | Try again when the database is back. The page stays open. |

An app that worked before and now asks you to connect again has used up the 30
days of its token, or the token that approved it has expired or was revoked.

## A run stays queued

The worker is not running, or it cannot reach the engine. `manage.py status`
shows how long the oldest run has waited, and the log shows errors:

```bash
docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py status
docker compose -f deploy/compose/docker-compose.yml logs worker
```

## An answer is too long

| Data | Read it in pieces with |
|---|---|
| The text of a page | `serialize_sleepwalker_page_content` with `offset` |
| One long AI answer | `get_sleepwalker_prompt_response` with `offset` |
| All answers of a run | `get_sleepwalker_visibility_run_status` with `results_offset` and `results_limit` |
