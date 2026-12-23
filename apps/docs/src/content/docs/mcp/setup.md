---
title: MCP setup
description: Connect Claude Code, Cursor, Claude Desktop, hosted connectors and other MCP clients to your Sleepwalker server.
---

This page connects MCP clients to the full app. To run the MCP server only on
your own computer, without Docker, see [Local mode](local.md).

## Before you start

You need the [full app](../self-hosting/index.md) and an MCP token. Its MCP
server is up when `http://localhost:8002/health` answers.

`manage.py setup` printed your first token. Create another one for each further
client, so that you can revoke them one by one:

```bash
docker compose -f deploy/compose/docker-compose.yml exec engine \
  python manage.py tokens create --name "Cursor on my laptop"
```

Add `--read-only` for a client that should read results and not start anything.
The token is shown once. If you lose it, revoke it and create a new one.
[Administration](../self-hosting/administration.md#mcp-tokens) has all options.

The examples below use the address of a server on your own computer,
`http://localhost:8002/mcp`. For a server elsewhere, use its public HTTPS
address followed by `/mcp`.

## Claude Code

```bash
claude mcp add --transport http sleepwalker http://localhost:8002/mcp \
  --header "Authorization: Bearer sw_mcp_live_..."
```

This adds the server to the current project. Add `--scope user` for all your
projects. `claude mcp list` checks the connection.

## Cursor

Add the server to `~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "sleepwalker": {
      "url": "http://localhost:8002/mcp",
      "headers": {
        "Authorization": "Bearer <your MCP token>"
      }
    }
  }
}
```

## Claude Desktop

Claude Desktop starts local programs from its configuration file. The program
`mcp-remote` connects it to your server and sends the token. It needs Node.js.
Add this to `claude_desktop_config.json`, which is in
`~/Library/Application Support/Claude/` on macOS and in `%APPDATA%\Claude\` on
Windows:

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

Restart Claude Desktop after you save the file. Other clients that only start
local servers work the same way.

## Other clients

Any client that supports the Streamable HTTP transport and custom headers can
connect. It needs the endpoint and this header:

```http
Authorization: Bearer $SLEEPWALKER_MCP_TOKEN
```

Keep the token in the client's settings, an environment variable or a password
manager. Do not put it into URLs, screenshots, issues or shared files.

## OAuth connection

Connectors that run in the cloud, such as those of Claude on the web and
ChatGPT, connect with OAuth. They cannot reach `localhost`, so the MCP server
needs a public HTTPS address. Set that up first, as
[Security](../self-hosting/security.md#mcp-oauth) describes. Then:

1. Open the connector settings of your client and add a connector with your
   endpoint, for example `https://mcp.sleepwalker.example.com/mcp`.
2. Enter the client ID and the client secret from your settings.
3. Connect. Your browser opens the approval page of your server. It shows which
   app asks and what it asks for.
4. Paste one of your MCP tokens and select **Authorize**.

The app never sees the token you paste. It gets a token of its own, with the
access it asked for and at most the access of yours. Paste a read-only token to
let it only read. The app's token works for 30 days, but never longer than the
token you paste. Then you approve the app again.

## First test

Ask your client:

```text
Use Sleepwalker to list my saved tests.
```

It calls `list_sleepwalker_tests`. A new account has no saved tests yet, so an
empty list means that the connection works. If it does not,
[Troubleshooting](reference/troubleshooting.md) explains the messages.

## Take access away

List the tokens and revoke the one that belongs to the client:

```bash
docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py tokens list
docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py tokens revoke <id>
```

An app that connected with OAuth has its own token in this list. It starts with
`sw_mcp_live_app_` and shows the name of the app. Revoke that one to stop this
app. If you revoke the token you pasted on the approval page, every app it
approved stops. The next call of the client fails.
