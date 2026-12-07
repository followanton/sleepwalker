---
title: Configuration
description: Every environment variable for the Sleepwalker engine, worker, scheduler, MCP server, console and docs, with defaults.
---

Sleepwalker reads its settings from environment variables. Defaults point at a
local setup or are empty. Nothing defaults to a hosted service.

| Where you run it | Where the settings live |
|---|---|
| Docker Compose | `deploy/compose/.env`. With the local Supabase stack, `scripts/setup-local-env.sh` creates it. With your own Supabase project, copy `deploy/compose/.env.example` and fill it in as [Supabase](supabase.md#your-own-supabase-project) explains. The engine reads the whole file except the MCP OAuth client secret. The worker, scheduler, MCP server and console containers get only the variables their service in `deploy/compose/docker-compose.yml` lists, so a setting for one of them that is not listed there needs a line there too. |
| Engine, worker or MCP server on your machine | `apps/engine/.env`. The engine, the worker and the MCP server load it on start. |
| Console development server | `apps/console/.env.local`. |
| Any other host | The host's environment or secret manager. |

Values marked as secrets must never be committed, logged or sent to a browser.
See [Security](security.md).

## Engine

The engine runs with `uvicorn engine_service:app --host 0.0.0.0 --port 8000`
from `apps/engine` (or `/app` in the image).

### Supabase and sign-in tokens

| Variable | Default | Meaning |
|---|---|---|
| `SUPABASE_URL` | required | Supabase API URL as the engine reaches it. In compose: `http://host.docker.internal:54321`. On your machine: `http://127.0.0.1:54321`. For a hosted project: `https://<project-ref>.supabase.co`. |
| `SUPABASE_SERVICE_ROLE_KEY` | required | Secret. The service role key. It bypasses row level security, so only the engine and the MCP server may hold it. |
| `SUPABASE_JWT_SECRET` | empty | Secret. Turns on HS256 verification of Supabase access tokens, for the local stack and for projects that still use the legacy JWT secret. At least 32 characters. When empty, the engine only accepts ES256 or RS256 tokens verified through the project's JWKS. The engine logs a security warning at startup when this is the local stack's default secret, which is published. See [Supabase](supabase.md#jwt-verification). |
| `SUPABASE_JWT_ISSUER` | empty | When set, the `iss` claim of every access token must equal it, for example `http://127.0.0.1:54321/auth/v1`. The engine does not derive it from `SUPABASE_URL`, because containers and browsers reach Supabase through different hosts. |

### AI provider keys

All provider keys are optional, and all of them are secrets. The model catalog
lists only the platforms whose key is set. A run on a platform without a
key fails with `400` and the reason `platform_not_configured`.

| Variable | Enables |
|---|---|
| `OPENAI_API_KEY` | The ChatGPT platform (`openai`) in AI Visibility, prompt suggestions, and Content Intelligence scoring and recommendations. |
| `PERPLEXITY_API_KEY` | The Perplexity platform (`perplexity`) in AI Visibility, Content Intelligence trend discovery, and the prompt satisfaction step of `full` runs. |
| `XAI_API_KEY` | The Grok platform (`grok`) in AI Visibility. |
| `GEMINI_API_KEY` | The Gemini platform (`gemini`) in AI Visibility. |

The minimum useful set is `OPENAI_API_KEY` and `PERPLEXITY_API_KEY`.

### Model and timeout overrides

You rarely need these. AI Visibility probes record the model they ran on, and
[List visibility models](../api/visibility/list-models.md) shows the catalog.

| Variable | Default | Meaning |
|---|---|---|
| `OPENAI_WEB_SEARCH_MODEL` | catalog default for `openai` | Model for an `openai` probe that does not name one. |
| `PERPLEXITY_MODEL` | `sonar` | Model for a `perplexity` probe that does not name one, and for Content Intelligence trend discovery and prompt satisfaction. |
| `XAI_GROK_MODEL` | catalog default for `grok` | Model for a `grok` probe that does not name one. |
| `GEMINI_MODEL` | catalog default for `gemini` | Model for a `gemini` probe that does not name one. |
| `OPENAI_SCORING_MODEL` | `gpt-5.4-mini` | Model for Content Intelligence scoring and recommendations. |
| `AC_PROMPT_MODEL` | `gpt-6-luna` | Model for AI Visibility prompt suggestions. |
| `AC_TIMEOUT_SECONDS` | `30` | Default timeout for one AI Visibility provider call. Some catalog models have a longer timeout of their own. |
| `AC_PROMPT_TIMEOUT_SECONDS` | `30` | Timeout for prompt suggestions. |
| `OPENAI_SCORING_TIMEOUT_SECONDS` | `60` for scoring, `45` for recommendations | Timeout for Content Intelligence calls to OpenAI. |
| `PERPLEXITY_TIMEOUT_SECONDS` | `30` for trends, `45` for prompt satisfaction | Timeout for Content Intelligence calls to Perplexity. |
| `GEMINI_TIMEOUT_MS` | `45000` | Timeout for Gemini calls in milliseconds, 5,000 to 120,000. |
| `GEMINI_MAX_WORKERS` | `2` | Parallel Gemini calls per run, 1 to 5. |

### Search traces

AI Visibility answers keep the web searches the platform reported. See
[Search traces](../workflows/ai-visibility.md#search-traces). ChatGPT,
Perplexity and Grok searches are always recorded.

| Variable | Default | Meaning |
|---|---|---|
| `GEMINI_SEARCH_TRACE` | `false` | Set it to `true` to record Gemini's search queries and pages with each answer. Read Google's [Gemini API terms](https://ai.google.dev/gemini-api/terms) first. |

### Browser and network

| Variable | Default | Meaning |
|---|---|---|
| `ENGINE_CORS_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | Comma-separated browser origins that may call the API. Add your console's public origin, for example `https://sleepwalker.example.com`. |
| `PUBLIC_APP_URL` | `http://localhost:3000` | Console URL used in links inside alert emails. |
| `SLEEPWALKER_REFERER` | empty | Optional `Referer` header for page fetches. When empty, fetches send no referer. |
| `MAX_REQUEST_BODY_BYTES` | `2097152` | Largest accepted request body (2 MiB). Larger bodies get `413`. |

### Shared secrets

The engine, worker, scheduler and MCP server authenticate to each other with
shared secrets. Every shared secret must be at least 32 characters, random and
not a placeholder. A service refuses to start when a value it uses is weak.
Generate each one with:

```bash
openssl rand -hex 32
```

| Variable | Engine | Used by |
|---|---|---|
| `VISIBILITY_WORKER_SECRET` | Optional. The internal worker routes stay closed while it is empty. | The worker (required). |
| `SCHEDULER_SECRET` | Optional. `POST /v1/scheduler/tick` stays closed while it is empty. | The scheduler, sent as the `x-scheduler-secret` header. |
| `ENGINE_INTERNAL_MCP_SECRET` | Optional. The MCP delegation routes stay closed while it is empty. | The MCP server (required). |

Use the same value on both sides of each pair, and a different value for each
pair.

### Feature gates

| Variable | Default | Meaning |
|---|---|---|
| `ENABLE_VISIBILITY_ACTION_ENDPOINTS` | `true` | AI Visibility run and model endpoints under `/v1/visibility/`, and their MCP tools. |
| `ENABLE_TOOLBOX_ACTION_ENDPOINTS` | `true` | One-off actions (serialization, prompt suggestions, trend discovery, scoring) and direct Content Intelligence runs, and their MCP tools. |
| `ENABLE_VISIBILITY_PROBE_WORKER` | `true` | The internal routes the worker calls to run probes and Content Intelligence runs. |
| `ENABLE_API_KEY_WRITE_SCOPES` | `true` | API keys can carry action scopes. When `false`, keys are read-only. |
| `ENABLE_MCP_WRITE_TOKEN_SCOPES` | `true` | MCP tokens can carry action scopes. |
| `ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT` | `true` | One-off actions and saved test runs (manual and scheduled) check the balance, reserve credits and settle them. When `false`, they run without a balance check, except that a scheduled run still needs a balance above 0. See [Credits](credits.md#enforcement). |
| `ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT` | `true` | Direct Content Intelligence runs check the balance and reserve credits. When `false`, they run without a balance check. |
| `ENABLE_API_DOCS` | `false` | Serves the generated OpenAPI docs at `/docs`, `/redoc` and `/openapi.json`. |

### Email alerts

The engine can email alerts about saved tests over SMTP. Alerts go to the
account's sign-up email when the user has email alerts turned on. When
`SMTP_HOST` is empty, the engine skips alerts.

| Variable | Default | Meaning |
|---|---|---|
| `SMTP_HOST` | empty | SMTP server host. |
| `SMTP_PORT` | `587` | SMTP server port. |
| `SMTP_USERNAME` | empty | SMTP user name. |
| `SMTP_PASSWORD` | empty | Secret. SMTP password. |
| `SMTP_FROM` | required when `SMTP_HOST` is set | Sender address, for example `Sleepwalker <alerts@example.com>`. In an `.env` file, put a value like this in double quotes: `SMTP_FROM="Sleepwalker <alerts@example.com>"`. Without the quotes, a shell that runs `source .env` fails at that line. |
| `SMTP_STARTTLS` | `true` | Upgrade the connection with STARTTLS. |
| `SMTP_SSL` | `false` | Connect with TLS from the start, usually on port 465. |

These settings are for engine alerts only. Sign-up and password emails come
from Supabase Auth, which has its own SMTP settings. See
[Supabase](supabase.md#auth-emails).

### Operations

| Variable | Default | Meaning |
|---|---|---|
| `API_KEY_RATE_LIMIT_PER_HOUR` | `300` | Authenticated requests per API key per hour. |
| `SCHEDULER_BATCH_SIZE` | `5` | Saved tests claimed per scheduler tick. |
| `MAX_ACTIVE_MANAGED_RUNS_PER_USER` | `3` | Saved test runs one user can have in progress at the same time. |
| `MAX_ACTIVE_PAGE_ACTIONS_PER_USER` | `3` | One-off actions that fetch a page (serialization, prompt suggestions, trend discovery and content scoring) one user can have in progress at the same time, from the console, API keys and MCP together. More get `429` with the reason `too_many_active_actions`. `0` turns the limit off. |
| `AUDIT_RETENTION_DAYS` | `90` | Days to keep API and MCP audit events. The scheduler tick prunes older rows at most once a day. |
| `RUN_DIR_RETENTION_DAYS` | `7` | Days to keep run output folders under `SW_OUTPUT_BASE`. |
| `SW_OUTPUT_BASE` | a folder in the system temp directory | Where runs write their working files. |
| `SW_LOG_FILE` | empty | Optional log file. When empty, logs go to standard output only. |
| `LOG_LEVEL` | `INFO` | Log level. |

The two in-progress limits are counted in each engine process. With several
engine processes, each one allows that many.

## Worker

The worker runs with `python visibility_probe_worker.py` from `apps/engine`
and loops until stopped.

| Variable | Default | Meaning |
|---|---|---|
| `VISIBILITY_WORKER_SECRET` | required | Secret. Same value as on the engine. |
| `ENGINE_INTERNAL_BASE_URL` | `http://localhost:8000` | Engine address as the worker reaches it. In compose, the engine's service address. |
| `VISIBILITY_WORKER_URL` | `${ENGINE_INTERNAL_BASE_URL}/v1/internal/visibility/probes/process` | Full URL of the probe route, if you need to override it. |
| `CONTENT_RUN_WORKER_URL` | `${ENGINE_INTERNAL_BASE_URL}/v1/internal/content-intelligence/runs/process` | Full URL of the Content Intelligence route. |
| `VISIBILITY_WORKER_ONCE` | `false` | Process one batch and exit instead of looping. |
| `VISIBILITY_WORKER_INTERVAL_SECONDS` | `30` | Pause between batches. |
| `VISIBILITY_WORKER_LIMIT` | `5` | Probes claimed per batch, 1 to 50. |
| `VISIBILITY_WORKER_LEASE_SECONDS` | `300` | How long a claimed probe stays reserved for this worker. |
| `VISIBILITY_WORKER_MAX_ATTEMPTS` | `3` | Attempts per probe before it fails. |
| `VISIBILITY_WORKER_TIMEOUT_SECONDS` | `120` | Timeout for one call to the probe route. |
| `VISIBILITY_WORKER_PLATFORM` | empty | Process only one platform, for example `gemini`. |
| `VISIBILITY_WORKER_ID` | host name and process ID | Name recorded on claimed work. |
| `CONTENT_RUN_WORKER_ENABLED` | `true` | Also process queued Content Intelligence runs. |
| `CONTENT_RUN_WORKER_LIMIT` | `2` | Content Intelligence runs claimed per batch. |
| `CONTENT_RUN_WORKER_LEASE_SECONDS` | `900` | Lease for a claimed Content Intelligence run. |
| `CONTENT_RUN_WORKER_TIMEOUT_SECONDS` | `600` | Timeout for one call to the Content Intelligence route. |
| `LOG_LEVEL` | `INFO` | Log level. |

The worker needs no Supabase keys or provider keys: the engine does the work
when the worker calls it.

## Scheduler

Any process that sends this request every 10 minutes works as the scheduler:

```bash
curl -s -X POST http://localhost:8000/v1/scheduler/tick \
  -H "x-scheduler-secret: $SCHEDULER_SECRET"
```

Each tick claims due saved tests (`SCHEDULER_BATCH_SIZE` at a time) and prunes
old audit events once a day. Without a scheduler, saved tests only run when you
start them. A saved test whose balance cannot cover its run is skipped and
tried again on a later tick. A saved test outside the
[run limits](../reference/limits.md#saved-tests) gets a failed run that names
the limit, without using credits or calling a provider.

## MCP server

The MCP server runs with `uvicorn mcp_server_cloud:app --host 0.0.0.0 --port 8002`
from `apps/engine`. It is optional.

| Variable | Default | Meaning |
|---|---|---|
| `SUPABASE_URL` | required | Same as the engine. |
| `SUPABASE_ANON_KEY` | required | The anon (publishable) key. The OAuth sign-in page uses it. |
| `SUPABASE_SERVICE_ROLE_KEY` | required | Secret. Same as the engine. |
| `ENGINE_INTERNAL_BASE_URL` | `http://localhost:8000` | Engine address as the MCP server reaches it. |
| `ENGINE_INTERNAL_MCP_SECRET` | required | Secret. Same value as on the engine. |
| `ENGINE_INTERNAL_TIMEOUT_SECONDS` | `180` | Timeout for calls to the engine. |
| `MCP_ENABLE_WRITE_TOOLS` | `true` | Advertise the action tools. When `false`, the server only offers read tools. |
| `MCP_PUBLIC_BASE_URL` | `http://localhost:8002` | Public address of the MCP server. OAuth metadata and redirects use it. |
| `MCP_RESOURCE_URL` | `${MCP_PUBLIC_BASE_URL}/mcp` | Protected resource URL in OAuth metadata. |
| `MCP_OAUTH_ISSUER_URL` | `${MCP_PUBLIC_BASE_URL}` | OAuth issuer. |
| `MCP_ALLOWED_HOSTS` | `localhost:*,127.0.0.1:*` | Accepted `Host` headers. Add your public host, for example `mcp.example.com`. |
| `MCP_ALLOWED_ORIGINS` | `http://localhost:*,http://127.0.0.1:*` | Accepted browser origins. |
| `MCP_RATE_LIMIT_PER_HOUR` | `60` | Tool calls per user per hour, not counting run status polls. `0` turns the limit off. |
| `MCP_STATUS_RATE_LIMIT_PER_HOUR` | `1200` | Run status polls per user per hour. |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1,::1` | A uvicorn setting: the reverse proxies whose `X-Forwarded-For` header uvicorn trusts. The OAuth sign-in limits count per client address. Behind a proxy, list the proxy's address as the MCP server sees it, or every client shares the proxy's count. Never use `*` when clients can reach the MCP server without the proxy. |

For the settings the MCP server reads itself, here and in the next table, an
empty value counts as unset. An empty `FORWARDED_ALLOW_IPS` trusts no proxy.

### MCP OAuth

OAuth lets clients such as Claude connect through a sign-in page instead of a
pasted token. It stays off until you configure it, and it needs a public HTTPS
address. See [Security](security.md#mcp-oauth).

| Variable | Default | Meaning |
|---|---|---|
| `MCP_OAUTH_REDIRECT_URIS` | empty | Comma-separated callback URLs of the clients you allow. While it is empty, OAuth connectors stay off. |
| `MCP_OAUTH_CLIENT_ID` | `sleepwalker-local` | Client ID you enter in the MCP client. |
| `MCP_OAUTH_CLIENT_SECRET` | empty | Secret. Client secret you enter in the MCP client. At least 32 random characters when set. |
| `MCP_OAUTH_CLIENT_DISPLAY_NAME` | empty | Name shown on the sign-in page. When empty, the page uses neutral wording. |
| `MCP_OAUTH_ALLOW_PUBLIC_CLIENT` | `false` | Allow the client to exchange codes without a client secret (PKCE only). |
| `MCP_OAUTH_ALLOW_CIMD_CLIENTS` | `false` | Accept clients that identify themselves with a client ID metadata document URL. |
| `MCP_OAUTH_CIMD_ALLOWED_HOSTS` | empty | Hosts allowed to serve client ID metadata documents, for example `claude.ai`. The server fetches a document only over HTTPS on port 443 and only from a public address, without a proxy, without following redirects, and gives up after 10 seconds. |
| `MCP_OAUTH_CIMD_METADATA_MAX_BYTES` | `32768` | Largest client ID metadata document the server reads. |
| `MCP_OAUTH_CIMD_PREAUTH_LIMIT_PER_MINUTE` | `30` | Authorization requests per minute from one client address for client ID metadata document clients. `0` turns the limit off. |
| `MCP_OAUTH_ALLOW_TOKEN_PASTE` | `false` | Let the sign-in page accept an existing MCP token instead of an account sign-in. |
| `MCP_OAUTH_ALLOW_SIGNUP` | `false` | Show a sign-up form on the sign-in page, so people without an account can create one there. When `false`, the page only signs in existing accounts. This does not change whether Supabase Auth itself accepts sign-ups. |
| `MCP_OAUTH_LOGIN_ATTEMPTS_PER_ADDRESS` | `30` | Sign-in attempts per client address in each window: passwords, email codes, sign-ups and pasted tokens. `0` turns the limit off. |
| `MCP_OAUTH_LOGIN_FAILURES_PER_ACCOUNT` | `10` | Wrong passwords or email codes for one account in each window. After that, the page refuses that account until the window has passed, even with the right password. `0` turns the limit off. |
| `MCP_OAUTH_LOGIN_WINDOW_SECONDS` | `900` | Length of the window for both sign-in limits (15 minutes). |
| `MCP_OAUTH_ACCESS_TOKEN_TTL_SECONDS` | `2592000` | Lifetime of OAuth access tokens (30 days). |
| `MCP_OAUTH_CODE_TTL_SECONDS` | `300` | Lifetime of authorization codes. |
| `MCP_OAUTH_CODE_STORE` | `database` | Where authorization codes live. `memory` only works with a single server process. |
| `MCP_OAUTH_DEFAULT_SCOPES` | read scopes, plus action scopes when write tools are on | Scopes granted when a client asks for none. |
| `MCP_OAUTH_SUPPORTED_SCOPES` | same as the defaults | Scopes a client may request. |

The sign-in limits live in the memory of one MCP server process. A restart
clears them, and several processes each keep their own counts. Supabase Auth
also limits sign-ins per address, but it sees every sign-in from the MCP
server's address, so its limit works as one shared count for all of them.

## Local mode

[Local mode](../mcp/local.md) runs the MCP server on its own, started by your
MCP client with `uv run sleepwalker_mcp.py` from `apps/engine`. It reads the
[AI provider keys](#ai-provider-keys) and the
[model and timeout overrides](#model-and-timeout-overrides) above, plus these
settings. It needs no Supabase, engine or shared secrets.

| Variable | Default | Meaning |
|---|---|---|
| `SLEEPWALKER_DATA_DIR` | `~/.sleepwalker` | Folder for the local SQLite database. Use an absolute path: a relative path is taken from `apps/engine`, the folder the server runs in. |
| `SLEEPWALKER_MAX_WORKERS` | `4` | How many AI Visibility probes and Content Intelligence runs local mode works on at the same time, 1 to 16. The one-off tools, such as content scoring, call the providers directly and do not count. |
| `MCP_ENABLE_WRITE_TOOLS` | `true` | When `false`, local mode only offers the eight tools that read stored runs: the model list, the run lists and status tools, `get_sleepwalker_prompt_response`, `get_sleepwalker_summaries` and `get_sleepwalker_reports_by_url`. |
| `LOG_LEVEL` | `WARNING` | Set it to `INFO` to log the start and each request to stderr. |

## Console

The console reads these values at build time (Vite) and, in the console image,
at container start. The image writes them to `config.js`, so one image works
for any address.

The console runs in the browser, so every URL here must be an address the
browser can reach, such as `http://127.0.0.1:54321` and `http://localhost:8000`.
This is also true in the console container: never use `host.docker.internal`
or a Compose service name like `http://engine:8000` here.

| Variable | Default | Meaning |
|---|---|---|
| `VITE_SUPABASE_URL` | required | Supabase API URL as the browser reaches it, for example `http://127.0.0.1:54321`. |
| `VITE_SUPABASE_ANON_KEY` | required | The anon (publishable) key. It is public by design and protected by row level security. |
| `VITE_ENGINE_API_URL` | required | Engine URL as the browser reaches it, for example `http://localhost:8000`. |
| `VITE_MCP_SERVER_URL` | empty | MCP endpoint shown on the **MCP** screen. With a local engine on port 8000, the console assumes `http://localhost:8002/mcp`. |
| `VITE_MCP_ENABLE_WRITE_TOOLS` | `true` | Show the **Allow actions** option when you create an MCP token. |
| `VITE_DOCS_URL` | the docs folder on GitHub | Where the console's **Docs** links point. Set it to your docs site address when you host the docs. |

The console's content security policy allows connections only to the
Supabase, engine and MCP addresses above.

## Docs site

| Variable | Default | Meaning |
|---|---|---|
| `DOCS_SITE_URL` | `http://localhost:4321` | Public address of this docs site. Used for canonical links and the sitemap. |

## CLI and examples

The [CLI](../cli/index.md) and the scripts in `examples/` read:

| Variable | Meaning |
|---|---|
| `SLEEPWALKER_API_BASE_URL` | Engine address, for example `http://localhost:8000`. The examples and CLI 0.5.0 or newer default to it. |
| `SLEEPWALKER_API_KEY` | Secret. An API key from the console. |
