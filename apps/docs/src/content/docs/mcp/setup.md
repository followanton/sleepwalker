---
title: MCP setup
description: Connect an MCP client to your Sleepwalker instance with a bearer token or, when configured, OAuth.
---

## Start the MCP server

The MCP server is optional. Start it in one of two ways:

- With Docker Compose, add the `mcp` profile:

  ```bash
  docker compose -f deploy/compose/docker-compose.yml --profile mcp up --build
  ```

- On your machine, from `apps/engine`:

  ```bash
  uv run uvicorn mcp_server_cloud:app --port 8002
  ```

The server needs `SUPABASE_URL`, `SUPABASE_ANON_KEY`,
`SUPABASE_SERVICE_ROLE_KEY` and the same `ENGINE_INTERNAL_MCP_SECRET` as the
engine. See [Configuration](../self-hosting/configuration.md#mcp-server).

## Endpoint

```text
http://localhost:8002/mcp
```

On a server, use the public HTTPS address you configured in
`MCP_PUBLIC_BASE_URL` followed by `/mcp`. The console's **MCP** screen shows the
endpoint.

## Choose an auth method

| Method | Best for | Notes |
|---|---|---|
| Bearer token | Local clients, proxies, scripts and custom automation. | You create a revocable token in the console and send it as an `Authorization` header. |
| OAuth | Hosted clients that support remote MCP sign-in. | Needs a public HTTPS address and configuration on your instance. |

Bearer tokens work on every instance, including `localhost`. OAuth stays off
until you set it up.

## Bearer token connection

1. Sign in to the console.
2. Open **MCP**.
3. Enter a token name. Keep **Allow actions** on if the agent should start
   runs, or turn it off for a read-only token.
4. Select **Generate** and copy the token right away.
5. Store the token in the client, a password manager or a local secret store.

Tokens start with `sw_mcp_live_`. The console shows the raw token once. If you
lose it, revoke it and create a new one.

Send it as:

```http
Authorization: Bearer $SLEEPWALKER_MCP_TOKEN
```

Do not put MCP tokens in URLs, screenshots, issue trackers or shared logs.

## Desktop clients with mcp-remote

Some desktop MCP clients only start local stdio servers. For those clients, use
the `mcp-remote` proxy and pass the bearer token as a header:

```json
{
  "mcpServers": {
    "sleepwalker": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "http://localhost:8002/mcp",
        "--transport",
        "http-only",
        "--header",
        "Authorization:${SLEEPWALKER_MCP_AUTH_HEADER}",
        "--silent"
      ],
      "env": {
        "SLEEPWALKER_MCP_AUTH_HEADER": "Bearer <your MCP token>"
      }
    }
  }
}
```

Replace the address with your HTTPS endpoint when the server is not on your
machine. Keep the token in the environment block or a local secret store, not
in a file you share.

## OAuth connection

OAuth needs a public HTTPS address for the MCP server and the client's callback
URL in `MCP_OAUTH_REDIRECT_URIS`. Set it up first as described in
[Security](../self-hosting/security.md#mcp-oauth). Then:

1. Open the MCP or connector settings in your client.
2. Add your MCP endpoint, for example `https://mcp.sleepwalker.example.com/mcp`.
3. Enter the client ID and client secret you configured.
4. Start the authorization flow. The client opens your instance's sign-in
   page.
5. Sign in with your Sleepwalker account, review the requested access and
   authorize the connection.

The easiest way to get an account is to sign up in the console first. The
sign-in page only has a sign-up form when the MCP server has
`MCP_OAUTH_ALLOW_SIGNUP` turned on, and it is off by default. With email
confirmation on in Supabase Auth, the form asks for the confirmation code from
the sign-up email, so the confirmation email template must include the code
(`{{ .Token }}`).

After authorization, the client can read reports and run the action tools.
Actions use the account's credits.

## First test

After connecting, ask your client to call:

```text
list_sleepwalker_tests
```

A working connection returns the account's own saved tests. A new account has
none yet, so an empty list is a success.

If the tool list is empty or only shows read tools, check the token's access on
the **MCP** screen, check that `MCP_ENABLE_WRITE_TOOLS` is on, and reconnect
the client.

## Revocation

Revoke bearer tokens on the console's **MCP** screen. Each OAuth connection is
also stored as an MCP token, so it appears on the same screen and you can
revoke it there. You can also remove the connector in the MCP client.

Revocation applies to the next tool call.
