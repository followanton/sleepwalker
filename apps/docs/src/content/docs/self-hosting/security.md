---
title: Security
description: Secrets, what to expose, HTTPS, sign-up and MCP OAuth for a self-hosted Sleepwalker instance.
---

A Sleepwalker instance holds your AI provider keys and the Supabase service
role key. Anyone who can use the instance can spend money on your provider
accounts. This page lists what to protect and what to expose.

## Checklist

- Keep every secret out of git, images, logs and the browser.
- Give the Supabase service role key only to the engine and the MCP server.
- Generate each shared secret with `openssl rand -hex 32`.
- Serve the console, the engine API, the MCP server and Supabase over HTTPS on
  any server that others can reach.
- Keep the database, Supabase Studio, the mail catcher and the engine's
  internal routes off the public internet.
- On a public instance, turn off open sign-up or lower the credit grant.
- Use the local Supabase stack for development only.

## Secrets

| Secret | Who needs it | Notes |
|---|---|---|
| `SUPABASE_SERVICE_ROLE_KEY` | Engine, MCP server | Full database access. It bypasses row level security. |
| `SUPABASE_JWT_SECRET` | Engine | Only for HS256 projects and the local stack. Anyone with it can mint tokens for any user. |
| `OPENAI_API_KEY`, `PERPLEXITY_API_KEY`, `XAI_API_KEY`, `GEMINI_API_KEY` | Engine | Billed by the providers. Set spending limits in each provider's dashboard. |
| `VISIBILITY_WORKER_SECRET` | Engine, worker | Shared secret for the internal worker routes. |
| `SCHEDULER_SECRET` | Engine, scheduler | Shared secret for `POST /v1/scheduler/tick`. |
| `ENGINE_INTERNAL_MCP_SECRET` | Engine, MCP server | Shared secret for the MCP delegation routes. |
| `MCP_OAUTH_CLIENT_SECRET` | MCP server, your MCP client | Only when you use MCP OAuth. |
| `SMTP_PASSWORD` | Engine | Only when you send alert emails. |

Rules:

- Shared secrets must be at least 32 characters, random and not a
  placeholder. The engine, worker and MCP server refuse to start with a weak
  value, so a typo or an example value fails loudly instead of running
  unprotected.
- Use a different value for each shared secret, and a different set for each
  instance.
- `deploy/compose/.env`, `apps/engine/.env` and `apps/console/.env.local` hold
  secrets. Git ignores them. Do not copy them into images, tickets or chat.
- Every `VITE_*` value ends up in the browser. Only the Supabase URL, the anon
  key and public addresses belong there. Never put the service role key or a
  provider key in a `VITE_*` variable.
- If a secret leaks, replace it and restart the services that use it. For
  Supabase keys, roll the keys in your project settings.

### The service role key

The service role key can read and change every row in the database, including
other users' data, API key hashes and the credit ledger. Only server processes
that you control may hold it: the engine and the MCP server. The console, the
CLI, the examples and any browser code use the anon key or a user's own API
key instead.

## What to expose

| Part | Who needs to reach it |
|---|---|
| Console | Browsers. It is a static site. |
| Engine API | Browsers (the console calls it) and API clients such as the CLI. |
| MCP server | MCP clients, only if you use MCP. |
| Supabase API | Browsers, for sign-in. Use your project's HTTPS URL. |
| Supabase database, Studio, mail catcher | Only you, from a private network. |
| Worker, scheduler | Nobody. They make outbound calls only. |

The engine serves two kinds of internal routes on the same port as the public
API:

- `/v1/internal/...` for the worker and the MCP server;
- `/v1/scheduler/tick` for the scheduler.

Shared secrets protect them. When your reverse proxy faces the internet, also
block these paths there and let the worker, scheduler and MCP server reach the
engine on the private network, for example as `http://engine:8000` inside
Docker Compose.

## HTTPS

On any server that others can reach, put a reverse proxy with TLS in front of
the console, the engine API and the MCP server. Then update the addresses:

| Setting | Example |
|---|---|
| `ENGINE_CORS_ORIGINS` | `https://sleepwalker.example.com` |
| `PUBLIC_APP_URL` | `https://sleepwalker.example.com` |
| `VITE_ENGINE_API_URL` | `https://api.sleepwalker.example.com` |
| `VITE_SUPABASE_URL` | `https://<project-ref>.supabase.co` |
| `VITE_MCP_SERVER_URL` | `https://mcp.sleepwalker.example.com/mcp` |
| `MCP_PUBLIC_BASE_URL` | `https://mcp.sleepwalker.example.com` |
| `MCP_ALLOWED_HOSTS` | `mcp.sleepwalker.example.com` |
| `MCP_ALLOWED_ORIGINS` | `https://sleepwalker.example.com` |

Also set your Supabase project's site URL and redirect URLs to the console's
HTTPS address. See [Supabase](supabase.md#your-own-supabase-project).

The [CLI](../cli/index.md) only accepts a plain `http://` API address for
`localhost` and loopback addresses. Use `https://` for any remote engine.

## Accounts and sign-up

Sign-up is open by default, and every new account gets the configured credit
grant: 1,000,000 credits unless you change it. On an instance that strangers
can reach, anyone could create an account and run checks on your provider
keys. Pick at least one:

- Turn off new sign-ups after you have created your accounts. Set
  `enable_signup = false` in `supabase/config.toml` for the local stack, or
  turn off sign-ups in your Supabase project's Auth settings.
- Lower the grant and turn on credit enforcement. See
  [Credits](credits.md).
- Keep the console and the engine on a private network or behind your own
  sign-in proxy.

## API keys and MCP tokens

- The console shows a new API key or MCP token once. The database only stores
  a hash of it.
- Keys and tokens belong to one user and only reach that user's data.
- Turn off **Allow actions** for keys and tokens that only need to read
  reports. Read-only keys cannot start runs or use credits.
- Revoke unused or exposed keys on the **API** screen and tokens on the
  **MCP** screen. Revocation applies to the next request.
- Pass keys in the `Authorization` header, never in URLs.

## Pages the engine fetches

Serialization, Content Intelligence and prompt suggestions fetch the URLs that
users submit. The engine only fetches public addresses: it rejects
`localhost`, private and link-local networks and cloud metadata addresses.
Still, run the engine on a network where it cannot reach services you would
not want a user to probe.

## MCP OAuth

MCP clients can connect in two ways:

| Method | Needs |
|---|---|
| Bearer token | An MCP token from the console. Works on `localhost` and anywhere else. |
| OAuth | A public HTTPS address for the MCP server, plus the client's callback URL in `MCP_OAUTH_REDIRECT_URIS`. |

OAuth stays off until you set `MCP_OAUTH_REDIRECT_URIS`. Hosted MCP clients
call your server from the internet and send the user back to a callback URL,
so `http://localhost` does not work for them. To turn OAuth on:

1. Serve the MCP server over HTTPS, for example at
   `https://mcp.sleepwalker.example.com`.
2. Set `MCP_PUBLIC_BASE_URL` to that address and add its host to
   `MCP_ALLOWED_HOSTS`.
3. Set `MCP_OAUTH_REDIRECT_URIS` to the callback URL your MCP client
   documents. For example, Claude custom connectors use
   `https://claude.ai/api/mcp/auth_callback`.
4. Set `MCP_OAUTH_CLIENT_ID` and a random `MCP_OAUTH_CLIENT_SECRET`, and enter
   both in the client.
5. Restart the MCP server and connect the client to
   `https://mcp.sleepwalker.example.com/mcp`.

Leave `MCP_OAUTH_ALLOW_PUBLIC_CLIENT`, `MCP_OAUTH_ALLOW_CIMD_CLIENTS` and
`MCP_OAUTH_ALLOW_TOKEN_PASTE` off unless a client you trust needs them. See
[Configuration](configuration.md#mcp-oauth) for every OAuth setting.

## Report a vulnerability

Please report security problems privately as described in the repository's
[security policy](https://github.com/followanton/sleepwalker/blob/main/SECURITY.md).
