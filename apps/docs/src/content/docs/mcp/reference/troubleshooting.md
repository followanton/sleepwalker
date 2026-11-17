---
title: MCP troubleshooting
description: Common Sleepwalker MCP connection and tool call problems and how to fix them.
---

Use this page when a client cannot connect, tools are missing or a tool call
fails.

## Connection fails

Check that:

1. The MCP server runs. With Docker Compose it only starts with
   `--profile mcp`. `http://localhost:8002/health` answers when it is up.
2. The endpoint is correct: `http://localhost:8002/mcp` locally, or your
   public HTTPS address followed by `/mcp`.
3. The client supports remote MCP or uses a compatible proxy such as
   `mcp-remote`.
4. The token or OAuth connection is still active.
5. The `Authorization` header is exactly `Bearer <token>` when you use a bearer
   token.
6. The `Host` the client uses is in `MCP_ALLOWED_HOSTS`, and a browser-based
   client's origin is in `MCP_ALLOWED_ORIGINS`.

If the MCP server does not start, check its log. It refuses to start without a
strong `ENGINE_INTERNAL_MCP_SECRET`, and tool calls fail when that value
differs from the engine's.

## Tools are missing

The available tools depend on scopes and on the server's settings.

| Symptom | Likely cause |
|---|---|
| Only read tools appear. | The token only has read scopes, or `MCP_ENABLE_WRITE_TOOLS` is `false`. |
| Action tools are missing. | The token or OAuth connection has no action scopes. |
| Run status tools appear but create tools do not. | The connection can read runs but cannot create work. |

Check the token's access on the console's **MCP** screen. For OAuth
connections, reconnect from the MCP client so it requests the current scopes.

## Authentication errors

| Error | Meaning |
|---|---|
| Missing Authorization header | Bearer token clients must send `Authorization: Bearer <token>`. |
| Invalid token | The token is wrong, expired or revoked. |
| Missing scope | The token is valid but cannot call that tool. |

If a bearer token was exposed, revoke it and create a new one. If an OAuth
connection should no longer have access, revoke it on the **MCP** screen or
remove the connector in the client.

## OAuth does not start

- OAuth stays off while `MCP_OAUTH_REDIRECT_URIS` is empty.
- The client's callback URL must match an entry in `MCP_OAUTH_REDIRECT_URIS`
  exactly.
- Hosted clients cannot reach `localhost`. The MCP server needs a public HTTPS
  address in `MCP_PUBLIC_BASE_URL`.

See [Security](../../self-hosting/security.md#mcp-oauth).

## Platform not available

A visibility run fails with `platform_not_configured` for a platform whose
provider key is not set on the engine. Call
`list_sleepwalker_visibility_models` to see the platforms your instance offers,
or add the key. See
[Configuration](../../self-hosting/configuration.md#ai-provider-keys).

## Insufficient credits

Action tools can fail when the account does not have enough credits. An
administrator can add credits with `public.grant_admin_credits`. See
[Credits](../../self-hosting/credits.md#top-up-an-account).

For large AI Visibility runs, Sleepwalker may queue only the funded probes and
mark the rest as skipped.

## Long or truncated responses

Fetch data in chunks instead of all at once.

| Data | Tool |
|---|---|
| Long page content | `serialize_sleepwalker_page_content` with `offset`. |
| Long AI Visibility response | `get_sleepwalker_prompt_response` with `offset`. |
| Large run result | Status tools first. Include full results only when needed. |

## Client notes

Some desktop clients need a local proxy for remote MCP servers. When you use a
proxy:

- keep tokens in environment variables;
- do not put tokens in query strings;
- restart the client after you edit its MCP configuration;
- check that the client uses the configuration file you edited.

## Safe first test

Ask the client:

```text
Use Sleepwalker to list my tests.
```

If this works, the connection and read scope are fine. Then try one bounded
action, such as page serialization, before running larger jobs.
