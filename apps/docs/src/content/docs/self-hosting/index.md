---
title: Self-hosting
description: Run Sleepwalker on your own machine or server with Docker Compose, a local Supabase stack and your own AI provider keys.
---

Sleepwalker is open source under the GNU Affero General Public License v3.0
(AGPL-3.0). You run it on your own
machine or server and bring your own AI provider keys. The providers bill you
directly for the model calls Sleepwalker makes. Sleepwalker itself charges
nothing: it counts usage in credits so you can see what each run did.

If you only want to use Sleepwalker from an MCP client on your own computer,
[local mode](../mcp/local.md) needs no Docker, database or account.

This page explains what you run and gets a local instance working with Docker
Compose. The other pages in this section cover
[configuration](configuration.md), [Supabase](supabase.md),
[security](security.md) and [credits](credits.md).

## What you run

| Part | What it does | Default address |
|---|---|---|
| Engine | FastAPI service with the HTTP API, auth checks, actions and the credit ledger. | `http://localhost:8000` |
| Worker | Runs queued AI Visibility probes and Content Intelligence runs. It calls internal engine routes with a shared secret. | none |
| Scheduler | Anything that calls `POST /v1/scheduler/tick` every 10 minutes, so saved tests run on their schedule. Compose runs a small `curl` loop. | none |
| Console | The web app for signing up, running checks, reading reports and creating API keys and MCP tokens. | `http://localhost:3000` |
| MCP server (optional) | Lets agents use Sleepwalker through the Model Context Protocol. Compose starts it with `--profile mcp`. | `http://localhost:8002/mcp` |
| Supabase | Postgres for all data and Supabase Auth for accounts and sign-in emails. | API `http://127.0.0.1:54321` |
| Docs (optional) | This site. Run `npm run dev` in `apps/docs`. | `http://localhost:4321` |

The engine, worker and MCP server use one Python image; only the start command
differs. The console has its own image. The images are not published to a
registry yet. Docker Compose builds them on your machine and tags them
`ghcr.io/followanton/sleepwalker-engine` and
`ghcr.io/followanton/sleepwalker-console`.

```text
browser ---> console (3000) ---> engine API (8000) ---> AI providers, target pages
   |                                 |  ^
   +---> Supabase Auth (54321)       |  +--- worker (internal routes)
                                     |  +--- scheduler (POST /v1/scheduler/tick)
                                     |  +--- MCP server (8002) <--- MCP clients
                                     v
                           Supabase Postgres (54322)
```

## Requirements

- Docker with Docker Compose v2.
- The [Supabase CLI](https://supabase.com/docs/guides/local-development/cli/getting-started), 2.84 or newer. It runs the local Supabase stack in Docker.
- Git.
- openssl. The setup script uses it to generate the shared secrets.
- macOS, Linux or WSL on Windows. The setup script is a bash script.
- An OpenAI API key and a Perplexity API key. Together they cover Content
  Intelligence and AI Visibility on ChatGPT and Perplexity. Keys for Grok
  (xAI) and Gemini are optional and add those platforms.
- Node.js 22.22 or newer, and below 25, only if you build the docs or run the
  console outside Docker.

## Quickstart with Docker Compose

This quickstart runs everything on your own computer, for you alone. For an
instance that other machines reach, use
[your own Supabase project](supabase.md#your-own-supabase-project) instead of
the local stack, and follow [Security](security.md).

Run every command from the root of the repository.

### 1. Get the code

```bash
git clone https://github.com/followanton/sleepwalker.git
cd sleepwalker
```

### 2. Start Supabase

```bash
supabase start
```

The first start downloads the Supabase images and takes a few minutes. When it
finishes, it prints the local URLs and keys. Run `supabase status` to see them
again.

| Service | Address |
|---|---|
| API | `http://127.0.0.1:54321` |
| Database | `127.0.0.1:54322` |
| Studio | `http://127.0.0.1:54323` |
| Mail catcher | `http://127.0.0.1:54324` |

The local stack uses published keys and passwords, and the Supabase CLI 2.x
makes these ports reachable from other machines on your network too. Use it
only on a network you trust, or restrict it as
[Security](security.md#the-local-supabase-stack) explains.

### 3. Create the database

```bash
supabase db reset
```

This applies the schema in `supabase/migrations` and the seed data in
`supabase/seed.sql`. It deletes all data in the local database, so run it on a
fresh stack or when you want a clean start.

### 4. Create the environment file

```bash
scripts/setup-local-env.sh
```

The script reads the local Supabase URL and keys from `supabase status`,
generates the shared secrets and writes `deploy/compose/.env` from
`deploy/compose/.env.example`. It does not print secret values, and it refuses
to overwrite an existing file unless you pass `--force`. The file holds
secrets. Git ignores it, and you should never commit or share it.

### 5. Add your AI provider keys

Open `deploy/compose/.env` and set at least these two values:

```bash
OPENAI_API_KEY=
PERPLEXITY_API_KEY=
```

Add `XAI_API_KEY` for Grok and `GEMINI_API_KEY` for Gemini if you have them.
The model catalog only lists platforms whose key is set. See
[Configuration](configuration.md#ai-provider-keys) for what each key enables.

### 6. Start Sleepwalker

```bash
docker compose -f deploy/compose/docker-compose.yml up --build
```

This starts the engine, the worker, the scheduler and the console. The first
build takes a few minutes. Containers reach the local Supabase stack at
`http://host.docker.internal:54321`, and your browser reaches it at
`http://127.0.0.1:54321`. Sleepwalker's own ports (3000, 8000 and 8002)
listen on `127.0.0.1` only.

To check that the engine is up, run this in a second terminal:

```bash
curl -s http://localhost:8000/health
```

A running engine answers with JSON in which `status` is `healthy`.

To also run the MCP server on port 8002, add the `mcp` profile:

```bash
docker compose -f deploy/compose/docker-compose.yml --profile mcp up --build
```

### 7. Sign up

Open `http://localhost:3000` and create an account with an email address and a
password. Email confirmation is off on the local stack, so you are signed in
right away. If you turn confirmation on, the confirmation email arrives in the
mail catcher at `http://127.0.0.1:54324`.

Every new account gets the configured credit grant, 1,000,000 credits by
default. Actions that use credits stop when the balance runs out. See
[Credits](credits.md).

### 8. Create an API key

In the console, open **API**, enter a key name and select **Generate**. Copy
the key right away: the console shows it once. API keys start with
`sw_api_live_`.

### 9. Make a first request

```bash
export SLEEPWALKER_API_BASE_URL=http://localhost:8000
export SLEEPWALKER_API_KEY=sw_api_live_...   # the key you copied

curl -s "$SLEEPWALKER_API_BASE_URL/v1/usage" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The response shows your credit balance. Continue with the
[quickstart](../quickstart.md) to run a first AI Visibility check and Content
Intelligence score.

## Stop and restart

- `Ctrl+C` stops the compose services. `docker compose -f deploy/compose/docker-compose.yml down` removes the containers. If you started the stack with `--profile mcp`, run `docker compose -f deploy/compose/docker-compose.yml --profile mcp down` instead, so the MCP server container is removed too.
- `supabase stop` stops the local Supabase stack and keeps its data. The next
  `supabase start` brings it back.
- After you pull a new version, run the compose command with `--build` again.
  If the release adds database migrations, apply them with
  `supabase migration up` so you keep your data.

## Run without Docker for development

You can run each part directly on your machine. The Supabase stack still runs
in Docker through the Supabase CLI.

1. Start Supabase and create the database as in steps 2 and 3.
2. Copy `apps/engine/.env.example` to `apps/engine/.env` and fill in the
   empty values: the keys from `supabase status`, a new shared secret for each
   of `VISIBILITY_WORKER_SECRET`, `SCHEDULER_SECRET` and
   `ENGINE_INTERNAL_MCP_SECRET` (`openssl rand -hex 32`), and your provider
   keys. On your machine, `SUPABASE_URL` is `http://127.0.0.1:54321`. See
   [Configuration](configuration.md) for every setting.
3. Start the engine. It needs Python 3.12 or newer and
   [uv](https://docs.astral.sh/uv/):

   ```bash
   cd apps/engine
   uv sync
   uv run uvicorn engine_service:app --reload --port 8000
   ```

4. Start the worker in a second terminal. Like the engine, it loads
   `apps/engine/.env` itself:

   ```bash
   cd apps/engine
   uv run python visibility_probe_worker.py
   ```

5. Optional: run the scheduler as a loop in a third terminal:

   ```bash
   cd apps/engine
   set -a; source .env; set +a
   while true; do
     curl -s -X POST http://localhost:8000/v1/scheduler/tick \
       -H "x-scheduler-secret: $SCHEDULER_SECRET"
     sleep 600
   done
   ```

6. Optional: start the MCP server:

   ```bash
   cd apps/engine
   uv run uvicorn mcp_server_cloud:app --port 8002
   ```

7. Start the console. Copy `apps/console/.env.local.example` to
   `apps/console/.env.local` and set `VITE_SUPABASE_ANON_KEY` to the anon key
   from `supabase status` (see [Configuration](configuration.md#console)),
   then run:

   ```bash
   cd apps/console
   npm ci
   npm run dev
   ```

   The development server listens on `http://localhost:3000`, the same address
   as the console container, so stop the compose console first.

8. Optional: run this docs site:

   ```bash
   cd apps/docs
   npm ci
   npm run dev
   ```

## Next steps

| Page | Use it for |
|---|---|
| [Configuration](configuration.md) | Every environment variable, with defaults. |
| [Supabase](supabase.md) | Use the local stack or your own Supabase project, JWT verification and auth emails. |
| [Security](security.md) | Secrets, what to expose, HTTPS and MCP OAuth. |
| [Credits](credits.md) | The usage meter, grants and top-ups. |
| [Quickstart](../quickstart.md) | First actions from the console, API, CLI and MCP. |
