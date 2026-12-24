---
title: Security
description: Secrets, what to expose, HTTPS, API keys, MCP tokens and MCP OAuth for a self-hosted Sleepwalker server.
---

A Sleepwalker server holds your AI provider keys and all your results. Anyone
who can use it can spend money on your provider accounts. This page lists what
to protect and what to expose.

After the [quickstart](index.md#quickstart-with-docker-compose), only your own
computer can reach the server: both ports listen on `127.0.0.1`, and the
database has no open port. Read this page before you change that.

## Checklist

- Keep every secret out of git, images, logs and chats.
- When other machines need the server, put a reverse proxy with [HTTPS](#https)
  in front of it. Do not open the ports.
- Block the engine's internal routes at the proxy.
- Give each program its own API key or MCP token, with no more access than it
  needs.
- Set a spending limit with each AI provider, and a [credit
  balance](#spending-limits) that fits.
- Only let people you trust use Docker or a shell on the server. They can read
  every secret and run `manage.py`.

## Secrets

| Secret | Who needs it | What it is for |
|---|---|---|
| `DATABASE_URL` | Engine, MCP server | Full access to Sleepwalker's data. |
| `POSTGRES_PASSWORD` | The database in the stack | The same password as in `DATABASE_URL`. |
| `OPENAI_API_KEY`, `PERPLEXITY_API_KEY`, `XAI_API_KEY`, `GEMINI_API_KEY` | Engine | The providers bill you for whatever these keys are used for. |
| `ENGINE_INTERNAL_MCP_SECRET` | Engine, MCP server | Lets the MCP server act for every account. Treat it like the database password. |
| `VISIBILITY_WORKER_SECRET` | Engine, worker | Lets the worker start queued work. |
| `SCHEDULER_SECRET` | Engine, scheduler | Lets the scheduler start the saved tests that are due. |
| `MCP_OAUTH_CLIENT_SECRET` | MCP server, your MCP client | Only with [MCP OAuth](#mcp-oauth). |
| `SMTP_PASSWORD` | Engine | Only with [email alerts](configuration.md#email-alerts). |

`deploy/compose/.env` holds all of them, or `apps/engine/.env` when you run
Sleepwalker without Docker. Git ignores both files, and the setup steps make
them readable for you only. Do not copy them into images, tickets or chats.

Docker Compose hands each container only what it needs:

- The engine gets the whole file, except the MCP OAuth client secret.
- The MCP server gets the database address, `ENGINE_INTERNAL_MCP_SECRET` and its
  own settings. It never gets a provider key.
- The worker and the scheduler each get the one secret they share with the
  engine. They get no database address and no provider key.

The shared secrets must have at least 32 random characters, and each one needs a
value of its own. The engine, the worker and the MCP server refuse to start with
a weak one.

### Replace a secret

| What leaked | What to do |
|---|---|
| An API key or MCP token | Revoke it with `manage.py` and create a new one. See [Administration](administration.md#api-keys). |
| A provider key | Create a new one with the provider, put it into the settings file and delete the old one at the provider. |
| A shared secret or the OAuth client secret | Put a new value from `openssl rand -hex 32` into the settings file. |
| The database password | Change it in the database first, then in the settings file. See [Database](database.md#the-server-in-the-stack). |

Then run `docker compose -f deploy/compose/docker-compose.yml up -d --wait`,
which restarts the services that use the changed setting.

## What to expose

| Part | Who needs to reach it |
|---|---|
| MCP server, port 8002 | MCP clients on other machines. |
| Engine, port 8000 | The CLI, scripts and other API clients on other machines. |
| Database | Only the engine and the MCP server. |
| Worker, scheduler | Nobody. They only call the engine. |

Expose only what you use. If only agents connect, the MCP server is enough.

Leave the port lines in `docker-compose.yml` on `127.0.0.1`. A port opened to
the network carries keys and tokens unencrypted, and on Linux, ports that Docker
opens bypass `ufw` and similar firewalls.

The engine serves its internal routes on the same port as the public API:

- `/v1/internal/...` for the worker and the MCP server;
- `/v1/scheduler/tick` for the scheduler.

The shared secrets protect them. Block them at the proxy as well. The services
in the stack reach the engine directly.

## HTTPS

Put a reverse proxy with TLS in front of the parts you expose. With
[Caddy](https://caddyserver.com/docs/), which gets the certificates by itself,
this is the whole configuration:

```text
api.sleepwalker.example.com {
	@internal path /v1/internal/* /v1/scheduler/*
	respond @internal 404
	reverse_proxy 127.0.0.1:8000
}

mcp.sleepwalker.example.com {
	reverse_proxy 127.0.0.1:8002
}
```

Another proxy has to do the same:

- pass on the `Host` header, which the MCP server checks;
- set `X-Forwarded-For` to the address of the client;
- wait several minutes for an answer, because some requests return only when a
  run is finished.

Then tell the MCP server its public address in `deploy/compose/.env`:

```bash
MCP_PUBLIC_BASE_URL=https://mcp.sleepwalker.example.com
MCP_ALLOWED_HOSTS=mcp.sleepwalker.example.com
FORWARDED_ALLOW_IPS=172.18.0.1
```

`MCP_ALLOWED_HOSTS` names the addresses that the MCP server answers to. It
replaces the default, so add `localhost:*` to it, after a comma, if clients on
the server itself should keep working.

`FORWARDED_ALLOW_IPS` is the address of the proxy as the MCP server sees it. The
[limit on approval attempts](#mcp-oauth) then counts each client on its own. For
a proxy on the same Linux machine, it is the gateway of the Docker network,
which this command prints:

```bash
docker network inspect sleepwalker_default \
  --format '{{range .IPAM.Config}}{{.Gateway}}{{end}}'
```

Never set it to `*` when clients can reach the server without the proxy: they
could then claim any address.

Run `docker compose -f deploy/compose/docker-compose.yml up -d --wait` to apply
the settings. MCP clients now connect to
`https://mcp.sleepwalker.example.com/mcp`, and the [CLI](../cli/index.md) and
API clients use `https://api.sleepwalker.example.com`. The CLI accepts a plain
`http://` address only for your own computer.

No web page can call the API from a browser unless you add its origin to
`ENGINE_CORS_ORIGINS`. MCP clients, the CLI and scripts do not need that
setting.

## API keys and MCP tokens

The API accepts API keys and the MCP server accepts MCP tokens. You create both
with the [admin command](administration.md#api-keys). There are no user names or
passwords.

- A key or token is shown once. The database keeps only its hash and its first
  characters.
- It belongs to one account and reaches only the data of that account.
- `--read-only` creates one that can read tests, runs and results but cannot
  start or change anything. `--scopes` allows single actions, and
  `--expires-days` sets an end date.
- With `tests:write`, a program can put a test on a schedule. The test then uses
  credits on every run, without anyone asking for it.
- `keys list` and `tokens list` show when each one was last used. Revoke those
  you no longer need. That works from the next request on.
- Send a key or token in the `Authorization` header, never in a URL.

Each API key can send a limited number of [requests per
hour](../reference/limits.md#rate-limits), and each account can make a limited
number of [MCP tool calls](../mcp/reference/limits.md#rate-limits).

## MCP OAuth

An MCP client can connect in two ways:

| Method | Works with | Needs |
|---|---|---|
| Bearer token | Clients on your own computer, such as Claude Code, Claude Desktop and Cursor, and your own programs | An MCP token. |
| OAuth | Hosted connectors, such as Claude on the web or ChatGPT | The MCP server on a public HTTPS address, and the client's callback URL in `MCP_OAUTH_REDIRECT_URIS`. |

The sign-in of version 0.2.0 was tested with the official MCP client library
behind an HTTPS proxy, but not yet with the Claude and ChatGPT websites. If a
connector does not work, please [open an
issue](https://github.com/followanton/sleepwalker/issues/new/choose).

OAuth is off until you set `MCP_OAUTH_REDIRECT_URIS`. To turn it on:

1. Serve the MCP server over [HTTPS](#https), with the settings from there.
2. Add these settings to `deploy/compose/.env`. The callback URL is in the
   documentation of your client. This one belongs to Claude's custom connectors.
   Take the client secret from `openssl rand -hex 32`:

   ```bash
   MCP_OAUTH_REDIRECT_URIS=https://claude.ai/api/mcp/auth_callback
   MCP_OAUTH_CLIENT_DISPLAY_NAME=Claude
   MCP_OAUTH_CLIENT_SECRET=
   ```

3. Apply them with
   `docker compose -f deploy/compose/docker-compose.yml up -d --wait`.
4. In the client, add a connector with the address
   `https://mcp.sleepwalker.example.com/mcp`, the client ID `sleepwalker-local`
   and the client secret.
5. The client opens the approval page of your server. Check the name of the app
   and what it asks for. Then paste one of your MCP tokens and select
   **Authorize**.

The token you paste shows that the server is yours. The app never sees it. It
gets a token of its own:

- It has the scopes that the app asked for and your token has too, never more.
  To let an app only read, paste a read-only token.
- It starts with `sw_mcp_live_app_` and works for 30 days, but never longer than
  the token you paste. Then you approve the app again.
  `MCP_OAUTH_ACCESS_TOKEN_TTL_SECONDS` sets another time.
- It cannot approve other apps. The approval page accepts only tokens that you
  made with `manage.py`.
- To take access away from an app, revoke the app's token:
  `manage.py tokens list` shows it with the name of the app, and
  `manage.py tokens revoke <id>` ends it. Revoking the token you pasted ends
  the access of every app it approved.

The approval page allows 30 attempts per client address in 15 minutes. The
counts are kept in the memory of the MCP server, so a restart clears them.

While the database cannot be reached, the approval page stays open with a
message, and the MCP server answers `503`. Tokens stay valid, so the client only
has to try again.

Leave `MCP_OAUTH_ALLOW_PUBLIC_CLIENT` and `MCP_OAUTH_ALLOW_CIMD_CLIENTS` off
unless a client you trust needs them.
[Configuration](configuration.md#mcp-oauth) lists every OAuth setting.

## Spending limits

Two limits protect you from a surprising bill:

- **Credits.** Every action has a price in credits, and work that the balance of
  an account cannot cover is refused before any provider is called. A new
  account starts with 1,000,000 credits, which is practically no limit. Give a
  smaller number to an account that other people or programs use, for example
  `manage.py accounts create --credits 500`. Leave both credit [enforcement
  settings](credits.md#enforcement) on.
- **The provider's own limit.** Credits are not money, and they do not help when
  a provider key leaks. Set a monthly limit in the billing settings of each
  provider.

## Pages the engine fetches

Page serialization, Content Intelligence and prompt suggestions fetch the
addresses that people and agents submit. The engine fetches only public
addresses. It refuses `localhost`, private and link-local networks, cloud
metadata addresses and addresses with a password in them, and checks again after
every redirect. Still, do not run it in a network where it could reach something
that nobody should probe.

A slow or very large page cannot hold the engine up:

- One fetch may take 25 seconds in total, with all redirects.
- The engine reads at most 5 MiB of a page, also after unpacking it, and at most
  100,000 tags. It analyzes that part and ignores the rest.
- At most 60,000 characters of a page go to an AI provider in one call.
- One account can have three page actions in progress at the same time.
  `MAX_ACTIVE_PAGE_ACTIONS_PER_USER` changes that.

Text from web pages and AI answers can contain instructions that are meant for
an agent. Sleepwalker marks such text in its MCP answers as data, but the agent
decides what it does with it. Keep the confirmation for tools that start work or
change saved tests switched on in your MCP client.

## Updates

New versions bring security fixes for Sleepwalker, its libraries and the images
in the stack. All of them are pinned, so they change only when you
[update](index.md#stop-change-and-update). To hear about new versions, watch the
releases of the [repository](https://github.com/followanton/sleepwalker). If you
use a PostgreSQL server of your own, you or your provider update it.

## Report a vulnerability

Please report security problems privately, as the repository's [security
policy](https://github.com/followanton/sleepwalker/blob/main/SECURITY.md)
describes.
