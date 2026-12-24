---
title: Self-hosting
description: Run Sleepwalker on your own computer or server with Docker Compose, a PostgreSQL database and your own AI provider keys.
---

Sleepwalker is open source under the GNU Affero General Public License v3.0
(AGPL-3.0). You run it on your own computer or server and bring your own AI
provider keys. The providers bill you directly for the model calls Sleepwalker
makes. Sleepwalker itself charges nothing. It counts usage in credits, and the
credit balance of an account works as a [spending limit](credits.md).

Sleepwalker has no web interface. You use it from an MCP client such as Claude
Code, over HTTP or with the [CLI](../cli/index.md).

If you only want to use Sleepwalker from an MCP client on your own computer,
[local mode](../mcp/local.md) needs no Docker, database or account.

## What you run

| Part | What it does | Default address |
|---|---|---|
| Engine | The HTTP API. It checks keys, does the work and keeps the credit ledger. | `http://localhost:8000` |
| MCP server | Lets agents use Sleepwalker through the Model Context Protocol. | `http://localhost:8002/mcp` |
| Worker | Tells the engine to run queued AI Visibility probes and Content Intelligence runs. | none |
| Scheduler | Calls the engine every 10 minutes, so saved tests run on their schedule. | none |
| Database | PostgreSQL. It comes with the stack, or you use [your own](database.md). | none |

Docker Compose starts all five. The engine, worker and MCP server share one
image. It is not published to a registry yet: Docker Compose builds it on your
machine.

```text
MCP clients ------> MCP server (8002) ---+
                                         v
CLI and API clients -------------> engine API (8000) ---> AI providers, target pages
                                      |  ^
                                      |  +--- worker (every 30 seconds)
                                      |  +--- scheduler (every 10 minutes)
                                      v
                                  PostgreSQL
```

## Requirements

- Docker with Docker Compose 2.20.2 or newer and the Buildx plugin. Docker
  Desktop includes both. `docker compose version` and `docker buildx version`
  print yours.
- Git, bash and openssl. The setup script needs macOS, Linux or WSL on Windows.
  The quickstart is tested on Linux, with Intel and ARM processors, but not yet
  with Docker Desktop on a Mac or in WSL.
- An OpenAI API key and a Perplexity API key. Together they cover Content
  Intelligence and AI Visibility on ChatGPT and Perplexity. Sleepwalker starts
  with a single key too, but then some actions are missing. Keys for Grok (xAI)
  and Gemini are optional and add those platforms.

## Quickstart with Docker Compose

This quickstart runs everything on your own computer. Before other machines can
reach your instance, follow [Security](security.md).

Run every command from the root of the repository.

### 1. Get the code

```bash
git clone https://github.com/followanton/sleepwalker.git
cd sleepwalker
```

### 2. Create the settings file

```bash
scripts/setup-local-env.sh
```

The script writes `deploy/compose/.env` with a new database password and new
shared secrets. It does not print them, and only you can read the file. Git
ignores it. Never commit or share it.

If the file already exists, the script stops. With `--force` it writes a new
file and keeps only the database password, so note your other values first.

### 3. Add your AI provider keys

Open `deploy/compose/.env` and set at least these two values:

```bash
OPENAI_API_KEY=
PERPLEXITY_API_KEY=
```

Add `XAI_API_KEY` for Grok and `GEMINI_API_KEY` for Gemini if you have them.
[Configuration](configuration.md#ai-provider-keys) lists what each key enables.

To use your own PostgreSQL server instead of the one in the stack, change the
[database settings](database.md#use-your-own-server) now too.

### 4. Start Sleepwalker

```bash
docker compose -f deploy/compose/docker-compose.yml up -d --build --wait
```

The first start builds the image, which takes a few minutes. The engine creates
its database tables when it starts. The command returns when every service is
up.

If a service cannot start, for example because the database refuses the
password, the command ends with an error after about two minutes.
`docker compose -f deploy/compose/docker-compose.yml logs engine` shows why. Put
`mcp`, `worker`, `scheduler` or `db` in place of `engine` for the others. The
service tries again every 10 seconds, so it starts by itself when the reason is
gone. After a change in `.env`, run the start command again.

The ports 8000 and 8002 listen on `127.0.0.1` only, and the database has no open
port. If another program uses one of them, set `ENGINE_PORT` or `MCP_PORT` in
`.env`, as [Configuration](configuration.md#ports) explains.

### 5. Create your account

```bash
docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py setup
```

The command creates your account and prints an MCP token and an API key:

```text
Sleepwalker is set up. Copy these two now: they are not shown again.

  MCP token  sw_mcp_live_...
  API key    sw_api_live_...
```

Below them it prints the commands that connect Claude Code and the CLI. Anyone
with the token or the key can start work on your AI provider accounts, so treat
both like passwords. If you lose one, revoke it and create another with the
[admin command](administration.md).

The account starts with 1,000,000 credits. To start with a lower spending limit,
add `--credits 500` to the command, for example.

### 6. Make a first request

```bash
export SLEEPWALKER_API_KEY=sw_api_live_...   # the key you copied

curl -s http://localhost:8000/v1/usage \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The response shows your credit balance.

To connect Claude Code, run the command that `setup` printed. Other MCP clients
take the same address and token, as [Connect an MCP client](../mcp/setup.md)
explains. [First steps](../quickstart.md) continues with a first AI Visibility
check and a first content score.

## Stop, change and update

| Task | Command |
|---|---|
| Stop and keep the data | `docker compose -f deploy/compose/docker-compose.yml down` |
| Start again | `docker compose -f deploy/compose/docker-compose.yml up -d --wait` |
| Apply a change in `.env` | the same command: it replaces the containers whose settings changed |
| See what is running | `docker compose -f deploy/compose/docker-compose.yml ps` |
| See accounts, tests and the queue | `docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py status` |

`docker compose restart` does not read `.env` again. `down --volumes` deletes
the database, with every result in it.

To update, [back up the database](database.md#back-up), then run:

```bash
git pull
docker compose -f deploy/compose/docker-compose.yml up -d --build --wait
```

The engine brings the database tables up to date when it starts. If you come
from version 0.1.0, read [Moving from 0.1.0](database.md#moving-from-010) first.

When the engine stops, for an update or with `down`, it first finishes the work
in progress. That can take up to three minutes.

## Run without Docker

You can run each part directly on your machine, for example to work on the code.
You need Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and a PostgreSQL
server, version 14 or newer. Run every command in `apps/engine`.

1. Create a role and a database for Sleepwalker, as in [Use your own
   server](database.md#use-your-own-server).
2. Create the settings file. This command makes it readable for you only:

   ```bash
   install -m 600 .env.example .env
   ```

3. Open `.env` and fill in `DATABASE_URL`, your provider keys, and a value of
   its own for each of `SCHEDULER_SECRET`, `VISIBILITY_WORKER_SECRET` and
   `ENGINE_INTERNAL_MCP_SECRET`. This prints one:

   ```bash
   openssl rand -hex 32
   ```

4. Install the dependencies, then create the tables and your account:

   ```bash
   uv sync --frozen
   uv run python manage.py setup
   ```

5. Start the engine, the worker and the MCP server, each in its own terminal.
   They read `.env` when they start:

   ```bash
   uv run uvicorn engine_service:app --port 8000
   ```

   ```bash
   uv run python visibility_probe_worker.py
   ```

   ```bash
   uv run uvicorn mcp_server_cloud:app --port 8002
   ```

   While you change the code, add `--reload` to the engine command. The worker
   logs errors until the engine is up.

6. If saved tests should run on their schedule, start this loop in another
   terminal. It hands the secret to `curl` without showing it in the list of
   processes:

   ```bash
   while true; do
     sed -n 's/^SCHEDULER_SECRET=/x-scheduler-secret: /p' .env |
       curl -sS -f -X POST -H @- -o /dev/null http://localhost:8000/v1/scheduler/tick
     sleep 600
   done
   ```

After an update, run `uv sync --frozen` and `uv run python manage.py migrate`
before you start the parts again.

To read this documentation as a site, run `npm ci` and `npm run dev` in
`apps/docs` and open `http://localhost:4321`. It needs Node.js 22.23.4 or newer,
below 25.

## Next steps

| Page | Use it for |
|---|---|
| [Configuration](configuration.md) | Every environment variable, with defaults. |
| [Database](database.md) | Your own server, encryption, backups and moving from 0.1.0. |
| [Administration](administration.md) | Accounts, API keys, MCP tokens and credits with one command. |
| [Security](security.md) | Secrets, what to expose, HTTPS and OAuth for connectors. |
| [Credits](credits.md) | The spending limit, prices and top-ups. |
| [Connect an MCP client](../mcp/setup.md) | Claude Code, Claude Desktop, Cursor and hosted connectors. |
