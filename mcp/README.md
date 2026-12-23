# Sleepwalker MCP server

The Sleepwalker MCP server lets MCP clients and agents use Sleepwalker. They can
check how AI platforms talk about a brand, score a page, find trends, read a
page as plain text, set up tests that run every day or week, and read the
results.

It runs in two ways:

- **Local mode** (`apps/engine/sleepwalker_mcp.py`): your MCP client starts the
  server on your computer and talks to it over stdio. There is no Docker,
  database, account or token, and the results stay in a local SQLite file.
- **Full app** (`apps/engine/mcp_server_cloud.py`): the server runs next to the
  engine, from the same image, and speaks Streamable HTTP. It forwards every
  tool call to the engine, which has the AI provider keys.

## Run it on your computer

Local mode offers 15 of the 22 tools. The other seven work with saved tests and
need the full app. Install once, then add the server to your client. With Claude
Code:

```bash
git clone https://github.com/followanton/sleepwalker.git
cd sleepwalker
uv --directory apps/engine sync --frozen
claude mcp add sleepwalker --scope user \
  -e OPENAI_API_KEY=your-openai-key \
  -e PERPLEXITY_API_KEY=your-perplexity-key \
  -- uv --directory "$PWD/apps/engine" run sleepwalker_mcp.py
```

See [Local mode](../apps/docs/src/content/docs/mcp/local.md) for Claude Desktop,
Cursor, the settings and the limits.

## Run it with the full app

The [full app quickstart](../README.md#full-app-quickstart) starts the MCP
server with everything else. It listens on `http://localhost:8002/mcp`.

The most important settings are in `deploy/compose/.env`:

| Setting | Purpose |
|---|---|
| `DATABASE_URL` | The database, the same one that the engine uses. |
| `ENGINE_INTERNAL_MCP_SECRET` | Shared with the engine. `scripts/setup-local-env.sh` creates it. |
| `MCP_PUBLIC_BASE_URL` | The address that clients use, `http://localhost:8002` by default. |
| `MCP_ALLOWED_HOSTS` | Host names that the server answers to. Set it together with a public address. |
| `MCP_ENABLE_WRITE_TOOLS` | `true` by default. With `false`, the server offers only `list_sleepwalker_tests` and the six report tools. |

The [configuration
reference](../apps/docs/src/content/docs/self-hosting/configuration.md#mcp-server)
describes all of them.

## Connect a client

**Bearer token.** The setup command prints an MCP token. This creates another
one, here for a client that only reads:

```bash
docker compose -f deploy/compose/docker-compose.yml exec engine \
  python manage.py tokens create --name "Reports in Cursor" --read-only
```

Clients send it as `Authorization: Bearer <token>`. With Claude Code:

```bash
claude mcp add --transport http sleepwalker http://localhost:8002/mcp \
  --header "Authorization: Bearer sw_mcp_live_..."
```

Keep tokens out of shared files and source control. [MCP
setup](../apps/docs/src/content/docs/mcp/setup.md) covers Cursor, Claude Desktop
and other clients.

**OAuth.** Hosted connectors, such as Claude on the web or ChatGPT, need a
public HTTPS address for the MCP server and an entry for their callback URL in
`MCP_OAUTH_REDIRECT_URIS`. OAuth is off while that setting is empty. To approve
an app, you paste one of your MCP tokens on the approval page. The app gets a
token of its own, which starts with `sw_mcp_live_app_`, with the access it asked
for and at most the access of yours. It works for 30 days and cannot approve
other apps. See [MCP
OAuth](../apps/docs/src/content/docs/self-hosting/security.md#mcp-oauth).

To take access away from a client or an app, revoke its token:

```bash
docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py tokens list
docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py tokens revoke <id>
```

## Notes for client developers

- A `401` means that the token is missing, wrong, revoked or expired. Only then
  should a client drop its token.
- A `503` means that the server cannot reach its database. The approval page and
  the token endpoint answer the same way. The token stays valid, so try again.
- A `500` is a fault of the server, not of the token.
- A tool call outside the scopes of the token fails with
  `MCP token is missing required scope`. The tool list is the same for every
  token.

[Troubleshooting](../apps/docs/src/content/docs/mcp/reference/troubleshooting.md)
has the other messages.

## Tools and credits

[`tools.json`](tools.json) lists every tool with its required scope and credit
behavior. Reading, and creating or changing saved tests, uses no credits. Tools
that read a page or ask AI providers do, and so does every run of a saved test.
By default, work that the balance of the account cannot cover is refused. See
[Credits](../apps/docs/src/content/docs/self-hosting/credits.md).

## Files in this folder

- [`tools.json`](tools.json): the tool catalog, written by
  `scripts/generate-mcp-tools.mjs`. CI fails when the file is out of date, and
  the engine tests check that its tools match the ones the server registers.
- [`server.json`](server.json): the entry for the MCP registry
  (`ai.sleepwalker/sleepwalker`). It describes the self-hosted server and lists
  no hosted endpoint.

```bash
node scripts/generate-mcp-tools.mjs          # write mcp/tools.json
node scripts/generate-mcp-tools.mjs --check  # fail when it is out of date
```

Report security problems as described in [SECURITY.md](../SECURITY.md).
