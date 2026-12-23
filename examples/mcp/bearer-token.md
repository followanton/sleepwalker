# MCP bearer token setup

Clients on your own computer, and your own programs, connect to the MCP server
with an MCP token. `manage.py setup` prints the first one. This creates another
one:

```bash
docker compose -f deploy/compose/docker-compose.yml exec engine \
  python manage.py tokens create --name "Claude Desktop"
```

The token is shown once. Add `--read-only` for a client that should not start or
change anything.

MCP endpoint of a server on your own computer:

```text
http://localhost:8002/mcp
```

Authorization header:

```http
Authorization: Bearer $SLEEPWALKER_MCP_TOKEN
```

Clients that support Streamable HTTP, such as Claude Code and Cursor, need only
these two. Claude Desktop connects through the `mcp-remote` program:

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

Use the HTTPS address of your MCP server when it does not run on your computer.
Keep tokens out of source control and shared configuration files.

Details: `apps/docs/src/content/docs/mcp/setup.md`.
