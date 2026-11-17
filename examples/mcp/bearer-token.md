# MCP bearer token setup

For custom or local MCP clients, create an MCP bearer token on the **MCP**
screen of your Sleepwalker console. The console shows the token once.

MCP endpoint of a local instance (start the MCP server with
`docker compose -f deploy/compose/docker-compose.yml --profile mcp up`):

```text
http://localhost:8002/mcp
```

Authorization header:

```http
Authorization: Bearer $SLEEPWALKER_MCP_TOKEN
```

Keep bearer tokens private. Do not commit them to source control.

Example MCP client configuration with the `mcp-remote` proxy:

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
        "Authorization:${SLEEPWALKER_MCP_AUTH_HEADER}"
      ],
      "env": {
        "SLEEPWALKER_MCP_AUTH_HEADER": "Bearer <your MCP token>"
      }
    }
  }
}
```

Use your MCP server's HTTPS address instead when it does not run on your
machine. Prefer environment variables or a local secret store to a token in a
shared configuration file.

Details: `apps/docs/src/content/docs/mcp/setup.md`.
