---
title: Configuration
description: Every environment variable for the Sleepwalker database, engine, worker, scheduler, MCP server and docs, with defaults.
---

Sleepwalker reads its settings from environment variables. Nothing defaults to a
hosted service.

| Where you run it | Where the settings live |
|---|---|
| Docker Compose | `deploy/compose/.env`. `scripts/setup-local-env.sh` creates it. The engine reads the whole file except the MCP OAuth client secret. The other containers get only the settings they use, which `deploy/compose/docker-compose.yml` lists. |
| On your machine, without Docker | `apps/engine/.env`. The engine, the worker, the MCP server and `manage.py` read it when they start. Copy it from `apps/engine/.env.example`. |
| Any other host | The environment or secret manager of the host. |

After a change, run
`docker compose -f deploy/compose/docker-compose.yml up -d --wait` again. It
replaces the containers whose settings changed. `docker compose restart` does
not.

- Settings with `true` or `false` also accept `1`, `yes` and `on` for true.
  Anything else means false.
- An empty value counts as not set, so the default applies.
- Never commit or log a value marked as secret. See [Security](security.md).

## Database

The engine, the MCP server and `manage.py` use these. See
[Database](database.md).

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | required | Secret. The address of a PostgreSQL 14 or newer: `postgresql://user:password@host:5432/database`. Percent-encode special characters in the password. |
| `DATABASE_POOL_SIZE` | `10` | How many connections the engine and the MCP server may each keep open, 1 to 100. |

Two more settings belong to the PostgreSQL server that Docker Compose starts:

| Variable | Default | Meaning |
|---|---|---|
| `COMPOSE_PROFILES` | `db` in `.env.example` | `db` starts the server. Leave it empty when you use your own. |
| `POSTGRES_PASSWORD` | none, the setup script creates it | Secret. The password of the server, used once when its volume is created. `DATABASE_URL` must contain the same one. |

## Ports

With Docker Compose, the API and the MCP server each use a port of your machine.
Both listen on `127.0.0.1` only.

| Variable | Default | Meaning |
|---|---|---|
| `ENGINE_PORT` | `8000` | Port of the API. The CLI then needs the new address: `sleepwalker config set api-base-url http://localhost:<port>`. |
| `MCP_PORT` | `8002` | Port of the MCP server. Put it into [`MCP_PUBLIC_BASE_URL`](#mcp-server) too. |

Without Docker, the `--port` option of each start command sets the port.

## Shared secrets

The engine, worker, scheduler and MCP server prove to each other who they are
with shared secrets. Each one must have at least 32 random characters. A service
refuses to start when a value is short or a placeholder. The setup script
creates them. To make one yourself:

```bash
openssl rand -hex 32
```

| Variable | On the engine | Who else needs it |
|---|---|---|
| `VISIBILITY_WORKER_SECRET` | Optional. The routes for the worker stay closed while it is empty. | The worker (required). |
| `SCHEDULER_SECRET` | Optional. `POST /v1/scheduler/tick` stays closed while it is empty. | The scheduler, which sends it as the `x-scheduler-secret` header. |
| `ENGINE_INTERNAL_MCP_SECRET` | Optional. The routes for the MCP server stay closed while it is empty. | The MCP server (required). |

Use a different value for each of them.

## Engine

The image starts the engine with `sh serve.sh engine`, which first updates the
database tables with `python manage.py migrate`. Without the image, the command
is `uvicorn engine_service:app --port 8000` in `apps/engine`.

### AI provider keys

All of them are secrets, and you need at least one. The model catalog lists only
the platforms whose key is set. A run on a platform without a key fails with
`400` and the reason `platform_not_configured`.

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

AI Visibility answers keep the web searches the platform reported. See [Search
traces](../workflows/ai-visibility.md#search-traces). ChatGPT, Perplexity and
Grok searches are always recorded.

| Variable | Default | Meaning |
|---|---|---|
| `GEMINI_SEARCH_TRACE` | `false` | Set it to `true` to record Gemini's search queries and pages with each answer. Read Google's [Gemini API terms](https://ai.google.dev/gemini-api/terms) first. |

### Browser and network

| Variable | Default | Meaning |
|---|---|---|
| `ENGINE_CORS_ORIGINS` | empty | Web pages that may call the API from a browser: their origins, separated by commas, for example `https://reports.example.com`. Empty means none. MCP clients, the CLI and scripts do not need it. |
| `SLEEPWALKER_REFERER` | empty | Optional `Referer` header for page fetches. When empty, fetches send no referer. |
| `MAX_REQUEST_BODY_BYTES` | `2097152` | Largest accepted request body (2 MiB). Larger bodies get `413`. `0` turns the limit off. |

### Feature gates

| Variable | Default | Meaning |
|---|---|---|
| `ENABLE_VISIBILITY_ACTION_ENDPOINTS` | `true` | AI Visibility run and model endpoints under `/v1/visibility/`, and their MCP tools. |
| `ENABLE_TOOLBOX_ACTION_ENDPOINTS` | `true` | One-off actions (serialization, prompt suggestions, trend discovery, scoring) and direct Content Intelligence runs, and their MCP tools. |
| `ENABLE_VISIBILITY_PROBE_WORKER` | `true` | The internal routes the worker calls to run probes and Content Intelligence runs. |
| `ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT` | `true` | One-off actions and saved test runs (manual and scheduled) check the balance, reserve credits and settle them. When `false`, they run without a balance check, except that a scheduled run still needs a balance above 0. See [Credits](credits.md#enforcement). |
| `ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT` | `true` | Direct Content Intelligence runs check the balance and reserve credits. When `false`, they run without a balance check. |
| `ENABLE_API_DOCS` | `false` | Serves the generated OpenAPI docs at `/docs`, `/redoc` and `/openapi.json`. |

### Email alerts

The engine can send an email when a scheduled test gets worse. It needs an SMTP
server. While `SMTP_HOST` is empty, it sends none.

| Variable | Default | Meaning |
|---|---|---|
| `SMTP_HOST` | empty | SMTP server host. |
| `SMTP_PORT` | `587` | SMTP server port. |
| `SMTP_USERNAME` | empty | SMTP user name. |
| `SMTP_PASSWORD` | empty | Secret. SMTP password. |
| `SMTP_FROM` | required when `SMTP_HOST` is set | Sender address, for example `alerts@example.com`. Put a name and address in double quotes: `SMTP_FROM="Sleepwalker <alerts@example.com>"`. |
| `SMTP_STARTTLS` | `true` | Upgrade the connection with STARTTLS. |
| `SMTP_SSL` | `false` | Connect with TLS from the start, usually on port 465. |

Alerts go to the email address of the account. Set it with the [admin
command](administration.md#change-an-account):

```bash
docker compose -f deploy/compose/docker-compose.yml exec engine \
  python manage.py accounts update --email you@example.com
```

An alert is plain text. It names the test, its page and the numbers that
changed, and never contains text from web pages or AI answers. [Saved
tests](../workflows/saved-tests.md#get-alerts-by-email) explains when a test
sends one.

### Limits and housekeeping

| Variable | Default | Meaning |
|---|---|---|
| `API_KEY_RATE_LIMIT_PER_HOUR` | `300` | Requests per API key per hour. `0` turns the limit off. |
| `MAX_ACTIVE_MANAGED_RUNS_PER_USER` | `3` | Saved test runs that one account can start by hand and have in progress at the same time. More get `429` with the reason `too_many_active_runs`. `0` turns the limit off. |
| `MAX_ACTIVE_PAGE_ACTIONS_PER_USER` | `3` | One-off actions that fetch a page (serialization, prompt suggestions, trend discovery and content scoring) that one account can have in progress at the same time, from API keys and MCP together. More get `429` with the reason `too_many_active_actions`. `0` turns the limit off. |
| `SCHEDULER_BATCH_SIZE` | `5` | Saved tests that run per scheduler tick, one after the other. |
| `AUDIT_RETENTION_DAYS` | `90` | Days to keep the logs in the database: API requests, MCP tool calls, security events and refused actions. The scheduler tick deletes older entries once a day. `0` keeps them forever. |
| `RUN_DIR_RETENTION_DAYS` | `7` | Days to keep the working files of runs under `SW_OUTPUT_BASE`. |
| `SW_OUTPUT_BASE` | a folder in the system temp directory | Where runs write their working files. |
| `SW_LOG_FILE` | empty | Optional log file. When empty, logs go to standard output only. |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR`. |

The two in-progress limits are counted in each engine process. With several
engine processes, each one allows that many.

### Settings in the database

Two settings are not environment variables. They are columns of the table
`sleepwalker.instance_settings`, which has a single row:

| Column | Default | Meaning |
|---|---|---|
| `max_tests_per_user` | `100` | Saved tests that one account can keep. `NULL` removes the limit. |
| `starting_credits` | `1000000` | Credits of a new account when you give `manage.py` no number. |

Change them with SQL. With the database in the stack, for example:

```bash
docker compose -f deploy/compose/docker-compose.yml exec db \
  psql -U sleepwalker -d sleepwalker \
  -c 'update sleepwalker.instance_settings set max_tests_per_user = 250 where id'
```

The new value applies at once. Existing tests and balances do not change.

## Worker

The worker runs with `python visibility_probe_worker.py` in `apps/engine` and
loops until you stop it. It gets no database address and no provider keys: it
tells the engine what to run, and the engine does the work. AI Visibility probes
and Content Intelligence runs are two queues, which it works on side by side. A
value outside the range in the table keeps the worker from starting.

| Variable | Default | Meaning |
|---|---|---|
| `VISIBILITY_WORKER_SECRET` | required | Secret. Same value as on the engine. |
| `ENGINE_INTERNAL_BASE_URL` | `http://localhost:8000` | Engine address as the worker reaches it. In Compose: `http://engine:8000`. |
| `VISIBILITY_WORKER_INTERVAL_SECONDS` | `30` | Pause between two batches of a queue, 1 to 3,600. |
| `VISIBILITY_WORKER_LIMIT` | `5` | Probes per batch, 1 to 50. |
| `VISIBILITY_WORKER_LEASE_SECONDS` | `300` | How long a probe stays reserved for this worker, 30 to 1,800. |
| `VISIBILITY_WORKER_MAX_ATTEMPTS` | `3` | Attempts per probe before it fails, 1 to 10. |
| `VISIBILITY_WORKER_TIMEOUT_SECONDS` | `600` | Timeout for one batch of probes, 5 to 900. |
| `VISIBILITY_WORKER_PLATFORM` | empty | Work on one platform only, for example `gemini`. |
| `VISIBILITY_WORKER_ONCE` | `false` | Work on one batch of each queue and exit. |
| `VISIBILITY_WORKER_ID` | host name and process ID | Name recorded on the work this worker took. |
| `CONTENT_RUN_WORKER_ENABLED` | `true` | Also work on queued Content Intelligence runs. |
| `CONTENT_RUN_WORKER_LIMIT` | `2` | Content Intelligence runs per batch, 1 to 20. |
| `CONTENT_RUN_WORKER_LEASE_SECONDS` | `900` | How long such a run stays reserved, 60 to 3,600. |
| `CONTENT_RUN_WORKER_TIMEOUT_SECONDS` | `600` | Timeout for one batch of these runs, 5 to 900. |
| `VISIBILITY_WORKER_URL` | `${ENGINE_INTERNAL_BASE_URL}/v1/internal/visibility/probes/process` | Full URL of the route for probes, if you need another one. |
| `CONTENT_RUN_WORKER_URL` | `${ENGINE_INTERNAL_BASE_URL}/v1/internal/content-intelligence/runs/process` | Full URL of the route for Content Intelligence runs. |
| `LOG_LEVEL` | `INFO` | Log level. |

## Scheduler

Anything that sends this request every 10 minutes works as the scheduler. The
secret goes to `curl` on standard input, so it does not show up in the list of
processes:

```bash
printf 'x-scheduler-secret: %s\n' "$SCHEDULER_SECRET" |
  curl -sS -f -X POST -H @- http://localhost:8000/v1/scheduler/tick
```

Each tick runs the saved tests that are due, `SCHEDULER_BATCH_SIZE` at most, and
the rest wait for the next tick. A test is due one day or one week after its
last run. When the balance cannot cover a test, or its account is suspended, it
is tried again on a later tick. A test outside the [run
limits](../reference/limits.md#saved-tests) gets a failed run that names the
limit. That uses no credits and calls no provider.

Without a scheduler, saved tests run only when you start them.

## MCP server

The image starts the MCP server with `sh serve.sh mcp`. Without the image, the
command is `uvicorn mcp_server_cloud:app --port 8002` in `apps/engine`. It also
needs the [database settings](#database).

| Variable | Default | Meaning |
|---|---|---|
| `ENGINE_INTERNAL_BASE_URL` | `http://localhost:8000` | Engine address as the MCP server reaches it. In Compose: `http://engine:8000`. |
| `ENGINE_INTERNAL_MCP_SECRET` | required | Secret. Same value as on the engine. |
| `ENGINE_INTERNAL_TIMEOUT_SECONDS` | `180` | Timeout for calls to the engine. |
| `MCP_PUBLIC_BASE_URL` | `http://localhost:8002` | The address that MCP clients use, without `/mcp`. OAuth and the commands that `manage.py` prints use it. |
| `MCP_ENABLE_WRITE_TOOLS` | `true` | Offer the tools that start work or change saved tests. When `false`, seven tools that read tests and results remain. |
| `MCP_ALLOWED_HOSTS` | `localhost:*,127.0.0.1:*` | `Host` headers the server accepts, separated by commas. For a public address, set its host, for example `mcp.example.com`. Your value replaces the default, so list the local ones again if you still use them. |
| `MCP_ALLOWED_ORIGINS` | `http://localhost:*,http://127.0.0.1:*` | Browser origins the server accepts. Your value replaces the default too. |
| `MCP_RATE_LIMIT_PER_HOUR` | `60` | Tool calls per MCP token per hour, not counting run status checks. `0` turns the limit off. |
| `MCP_STATUS_RATE_LIMIT_PER_HOUR` | `1200` | Run status checks per MCP token per hour. `0` turns the limit off. |
| `MCP_RESOURCE_URL` | `${MCP_PUBLIC_BASE_URL}/mcp` | The URL of the MCP endpoint in the OAuth metadata. |
| `MCP_OAUTH_ISSUER_URL` | `${MCP_PUBLIC_BASE_URL}` | The OAuth issuer. |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1,::1` | A setting of uvicorn: the reverse proxies whose `X-Forwarded-For` header it believes. Behind a proxy, set the proxy's address as the MCP server sees it. Otherwise all clients share one limit on approval attempts. Never use `*` when clients can reach the server without the proxy. |

### MCP OAuth

Hosted connectors, such as those of Claude and ChatGPT, connect with OAuth
instead of a pasted header. OAuth stays off until you set
`MCP_OAUTH_REDIRECT_URIS`, and it needs a public HTTPS address.
[Security](security.md#mcp-oauth) explains the steps.

| Variable | Default | Meaning |
|---|---|---|
| `MCP_OAUTH_REDIRECT_URIS` | empty | Callback URLs of the clients you allow, separated by commas. |
| `MCP_OAUTH_CLIENT_ID` | `sleepwalker-local` | Client ID that you enter in the client. |
| `MCP_OAUTH_CLIENT_SECRET` | empty | Secret. Client secret that you enter in the client, at least 32 random characters. While it is empty, the client cannot connect unless `MCP_OAUTH_ALLOW_PUBLIC_CLIENT` is on. |
| `MCP_OAUTH_CLIENT_DISPLAY_NAME` | empty | Name of the client on the approval page. When empty, the page says "Connected app". |
| `MCP_OAUTH_ALLOW_PUBLIC_CLIENT` | `false` | Let the client connect without a client secret, with PKCE only. |
| `MCP_OAUTH_ALLOW_CIMD_CLIENTS` | `false` | Accept clients whose client ID is the URL of a client ID metadata document. They need no entry in `MCP_OAUTH_REDIRECT_URIS` and no secret. |
| `MCP_OAUTH_CIMD_ALLOWED_HOSTS` | empty | Hosts that may serve such documents, for example `claude.ai` or `*.example.com`. The server fetches them only over HTTPS on port 443 and only from public addresses. It follows no redirects, uses no proxy and gives up after 10 seconds. |
| `MCP_OAUTH_CIMD_METADATA_MAX_BYTES` | `32768` | Largest such document the server reads. |
| `MCP_OAUTH_CIMD_PREAUTH_LIMIT_PER_MINUTE` | `30` | Requests per minute and client address that name such a document. `0` turns the limit off. |
| `MCP_OAUTH_LOGIN_ATTEMPTS_PER_ADDRESS` | `30` | Attempts on the approval page per client address in each window. `0` turns the limit off. |
| `MCP_OAUTH_LOGIN_WINDOW_SECONDS` | `900` | Length of that window (15 minutes). |
| `MCP_OAUTH_ACCESS_TOKEN_TTL_SECONDS` | `2592000` | How long the token of a connected app works (30 days). |
| `MCP_OAUTH_CODE_TTL_SECONDS` | `300` | How long an authorization code works. |
| `MCP_OAUTH_CODE_STORE` | `database` | Where authorization codes are kept. `memory` works only with a single server process. |
| `MCP_OAUTH_DEFAULT_SCOPES` | all scopes, or the read scopes when write tools are off | Scopes for a client that asks for none. |
| `MCP_OAUTH_SUPPORTED_SCOPES` | same as the default scopes | Scopes that a client may ask for. |

The attempts are counted in the memory of one MCP server process. A restart
clears them, and several processes each keep their own count.

## Local mode

[Local mode](../mcp/local.md) runs the MCP server on its own, started by your
MCP client. It reads no `.env` file: the client passes the settings. It uses the
[AI provider keys](#ai-provider-keys), the [model and timeout
overrides](#model-and-timeout-overrides), `GEMINI_SEARCH_TRACE` and
`SLEEPWALKER_REFERER` from above, and these:

| Variable | Default | Meaning |
|---|---|---|
| `SLEEPWALKER_DATA_DIR` | `~/.sleepwalker` | Folder for the local SQLite database. Use an absolute path: a relative path is taken from `apps/engine`, the folder the server runs in. |
| `SLEEPWALKER_MAX_WORKERS` | `4` | How many AI Visibility probes and Content Intelligence runs local mode works on at the same time, 1 to 16. The one-off tools, such as content scoring, call the providers directly and do not count. |
| `MCP_ENABLE_WRITE_TOOLS` | `true` | When `false`, local mode offers only the eight tools that read stored runs. |
| `LOG_LEVEL` | `WARNING` | Set it to `INFO` to log the start and each request to stderr. |

## Docs site

| Variable | Default | Meaning |
|---|---|---|
| `DOCS_SITE_URL` | `http://localhost:4321` | Public address of this docs site. Used for canonical links and the sitemap. |

## CLI and examples

The [CLI](../cli/index.md) and the scripts in `examples/` read:

| Variable | Meaning |
|---|---|
| `SLEEPWALKER_API_BASE_URL` | Engine address. The default is `http://localhost:8000`. |
| `SLEEPWALKER_API_KEY` | Secret. An API key from `manage.py setup` or `manage.py keys create`. |
