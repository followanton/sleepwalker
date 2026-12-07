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
- On an instance that others can reach, turn off open sign-up, lower the
  credit grant and leave credit enforcement on (the default).
- Use the local Supabase stack only on your own computer, on a network you
  trust. It uses published keys and passwords, and other machines on your
  network may be able to reach it. See
  [The local Supabase stack](#the-local-supabase-stack).

## Secrets

| Secret | Who needs it | Notes |
|---|---|---|
| `SUPABASE_SERVICE_ROLE_KEY` | Engine, MCP server | Full database access. It bypasses row level security. |
| `SUPABASE_JWT_SECRET` | Engine | Only for HS256 projects and the local stack. Anyone with it can mint tokens for any user. The local stack's default is published, and the engine logs a warning at startup when it uses it. |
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
- Docker Compose gives each container only the secrets in the table above:
  the worker, scheduler, MCP server and console get an explicit list of
  variables from `deploy/compose/.env`, and the engine gets the file without
  the MCP OAuth client secret.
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

### The local Supabase stack

The quickstart's local Supabase stack is for your own computer. Every local
stack uses the same published credentials: the database password `postgres`,
a fixed JWT secret with the anon and service role keys made from it, and a
Studio without sign-in. The Supabase CLI 2.x publishes the stack's ports on
every network interface of your computer: the API (54321), the database
(54322), Studio (54323) and the mail catcher (54324 and 54325). Anyone on the
same network can then read and change the whole database and sign in as any
user.

To check, run `docker ps` after `supabase start`. A port shown as
`0.0.0.0:54322->5432/tcp` is reachable from your network; one shown as
`127.0.0.1:54322->5432/tcp` only from your computer.

To keep other machines out:

- Use it only on a network you trust, and block incoming connections to ports
  54320 to 54329 in your firewall. On Linux, Docker's published ports bypass
  `ufw` and similar tools, so add the rule to Docker's `DOCKER-USER` chain.
- Or start the stack on a Docker network that publishes ports on 127.0.0.1
  only, as the Supabase CLI docs describe:

  ```bash
  docker network create -o 'com.docker.network.bridge.host_binding_ipv4=127.0.0.1' sleepwalker-local
  supabase start --network-id sleepwalker-local
  ```

  On Linux, the Compose containers reach Supabase through the Docker bridge
  address (`host.docker.internal`), which a port published on 127.0.0.1 does
  not accept, so use the firewall rule there instead.

For an instance that other machines reach, use
[your own Supabase project](supabase.md#your-own-supabase-project) with its
own keys instead of the local stack.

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
keys until that grant runs out. Pick at least one:

- Turn off new sign-ups after you have created your accounts. Set
  `enable_signup = false` in `supabase/config.toml` for the local stack, or
  turn off sign-ups in your Supabase project's Auth settings.
- Lower the grant. Credit enforcement is on by default, so the grant is all a
  new account can spend. Leave `ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT` and
  `ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT` on: with them off, an account can
  run those actions without any balance. See [Credits](credits.md).
- Keep the console and the engine on a private network or behind your own
  sign-in proxy.

The MCP server's OAuth sign-in page offers sign-up only when
`MCP_OAUTH_ALLOW_SIGNUP` is on, which it is not by default, so a public MCP
server does not let strangers create accounts. Anyone who can reach Supabase
Auth can still sign up while sign-ups are on there.

## API keys and MCP tokens

- The console shows a new API key or MCP token once. The database only stores
  a hash of it.
- Keys and tokens belong to one user and only reach that user's data.
- Turn off **Allow actions** for keys and tokens that only need to read
  reports. Read-only keys cannot start runs or use credits. A key or token
  with an empty scope list is read-only too.
- Revoke unused or exposed keys on the **API** screen and tokens on the
  **MCP** screen. Revocation applies to the next request.
- Pass keys in the `Authorization` header, never in URLs.

## Pages the engine fetches

Serialization, Content Intelligence and prompt suggestions fetch the URLs that
users submit. The engine only fetches public addresses: it rejects
`localhost`, private and link-local networks and cloud metadata addresses.
Still, run the engine on a network where it cannot reach services you would
not want a user to probe.

A slow or hostile page cannot tie the engine up for long:

- One time limit of 25 seconds covers the whole fetch: connecting, every
  redirect, the headers and the body. A server that sends one byte at a time
  is cut off when the time is up.
- The engine reads at most 8 MiB from the network and decodes at most 24 MiB.
- Only common web charsets are used to decode a page. Any other charset a
  server names decodes as UTF-8.
- Each account can have only a few page actions in progress at the same time
  (`MAX_ACTIVE_PAGE_ACTIONS_PER_USER`, 3 by default), whether they come from
  the console, an API key or MCP.

## Privacy

Two things to know when other people use your instance:

- **Site icons.** The console shows site icons by loading them from Google's
  favicon service, `https://www.google.com/s2/favicons`. The browser of each
  console user sends Google the domains of your saved tests and the domains
  that AI answers cite, which can include your competitors' sites. Each
  request also carries the console's address as its referrer. The console has
  no setting to turn this off.
- **Sign-up form.** The console's sign-up form tells the user when an email
  address already has an account. While sign-up is open to others, anyone can
  use the form to check whether an address is registered. If that matters on
  your instance, turn off sign-ups once your accounts exist. See
  [Accounts and sign-up](#accounts-and-sign-up).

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

Leave `MCP_OAUTH_ALLOW_PUBLIC_CLIENT`, `MCP_OAUTH_ALLOW_CIMD_CLIENTS`,
`MCP_OAUTH_ALLOW_TOKEN_PASTE` and `MCP_OAUTH_ALLOW_SIGNUP` off unless a client
you trust needs them. See [Configuration](configuration.md#mcp-oauth) for
every OAuth setting.

The sign-in page limits attempts per client address, and wrong passwords and
email codes per account. The counts are kept in the memory of the MCP server
process. They key on the address that connects to the MCP server, never on
headers a client can set. Behind a reverse proxy, set uvicorn's
`FORWARDED_ALLOW_IPS` to the proxy's address as the MCP server sees it, so the
limits see each client's own address. Never set it to `*` when clients can
reach the MCP server without going through the proxy.

## Report a vulnerability

Please report security problems privately as described in the repository's
[security policy](https://github.com/followanton/sleepwalker/blob/main/SECURITY.md).
