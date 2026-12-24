---
title: Database
description: Use the PostgreSQL server that comes with Sleepwalker or your own, back it up, restore it, and move from version 0.1.0.
---

Sleepwalker keeps everything in one PostgreSQL database: accounts, keys and
tokens, saved tests, runs, results and the credit ledger. Docker Compose starts
a PostgreSQL server for it. You can use a server of your own instead.

Any PostgreSQL 14 or newer works, on your own machine or from a provider.
Sleepwalker needs no extensions and no administrator rights. All its tables are
in a schema named `sleepwalker`, so it can share a database with other
applications.

Two services connect to the database: the engine and the MCP server. The admin
command `manage.py` does too. All three read the address from `DATABASE_URL`.

## The server in the stack

`scripts/setup-local-env.sh` prepares this server. In `deploy/compose/.env` it
sets `COMPOSE_PROFILES=db`, which starts the server, and writes a new password
into `POSTGRES_PASSWORD` and `DATABASE_URL`.

The `db` service runs PostgreSQL 17 and has no published port, so only the other
services can reach it. The data is in the Docker volume `sleepwalker_db-data`.
`docker compose down` keeps the volume, and `docker compose down --volumes`
deletes it.

To run SQL yourself, open a prompt in the container:

```bash
docker compose -f deploy/compose/docker-compose.yml exec db psql -U sleepwalker -d sleepwalker
```

PostgreSQL reads `POSTGRES_PASSWORD` only once, when it creates the volume. To
change the password later, change it in the database first, then write the new
one into both settings and run `up -d` again:

```bash
docker compose -f deploy/compose/docker-compose.yml exec db psql -U sleepwalker -d sleepwalker -c '\password'
```

## Use your own server

### 1. Create a role and a database

With Supabase or Neon you can skip this step and use the role that comes with
the provider's address. Otherwise, connect to your server as an administrator
and run:

```sql
CREATE ROLE sleepwalker LOGIN PASSWORD 'choose-a-password';
CREATE DATABASE sleepwalker OWNER sleepwalker;
```

To use a database that already exists, give the role a schema in it instead:

```sql
CREATE SCHEMA sleepwalker AUTHORIZATION sleepwalker;
```

The role needs either the right to create a schema in the database or a schema
named `sleepwalker` that belongs to it. It needs nothing else.

Always connect with the same role. The tables belong to the role that created
them, and other roles cannot read them.

### 2. Change the settings

In `deploy/compose/.env`, leave `COMPOSE_PROFILES` empty and set the address:

```bash
COMPOSE_PROFILES=
DATABASE_URL=postgresql://sleepwalker:choose-a-password@db.example.com:5432/sleepwalker
```

- Percent-encode special characters in the password: `%40` for `@`, `%2F` for
  `/`, `%24` for `$`.
- Leave out parameters that PostgreSQL does not know, such as `pgbouncer=true`.
- `localhost` in the address means the container itself. For a server on the
  machine that runs Docker, use `host.docker.internal` with Docker Desktop. With
  Docker Engine on Linux, use the address of the machine in your network, and
  let PostgreSQL accept connections from the containers.

### 3. Start Sleepwalker

```bash
docker compose -f deploy/compose/docker-compose.yml up -d --build --wait
docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py setup
```

The engine creates the tables when it starts. If it does not become healthy, its
log shows the reason, for example a refused connection or a missing right.

If the stack ran with its own server before, that server keeps running. This
removes its container and keeps its volume:

```bash
docker compose -f deploy/compose/docker-compose.yml --profile db rm --stop --force db
```

Changing the address does not move data. To take it along, restore a
[backup](#back-up) into the new database with `pg_restore --no-owner` before you
start Sleepwalker with it. The new server needs the same PostgreSQL version as
the old one, or a newer one.

### Encryption

Connections to a public host are encrypted: Sleepwalker adds `sslmode=require`
when the address has no `sslmode` of its own. These hosts count as your own
network instead: private IP addresses, names without a dot such as `db`, and
names that end in `.internal`, `.local` or `.localhost`. There, the connection
is encrypted only if the server offers it. Add `?sslmode=require` to the address
to insist on it.

`require` does not check who the server is. To check its certificate too, use
`?sslmode=verify-full&sslrootcert=/path/to/ca.pem`. In Compose, mount that file
into the `engine` and `mcp` services.

### Poolers and connections

Connection poolers such as PgBouncer work, also in transaction mode. The engine
and the MCP server each open up to 10 connections. If your server allows fewer,
set a lower `DATABASE_POOL_SIZE`.

The worker looks for new work every 30 seconds. A database that pauses when it
is idle therefore stays awake, which matters when your provider bills active
time. `VISIBILITY_WORKER_INTERVAL_SECONDS` sets a longer pause, and queued runs
then wait longer.

## Addresses of hosted databases

Copy the address from your provider and put your password into it. These are
examples. Any provider with PostgreSQL 14 or newer should work. Sleepwalker is
tested with PostgreSQL 14, 17 and 18, with PgBouncer and with the pooler that
Supabase uses, but not yet in a hosted project at one of these providers.

**Supabase.** In your project, select **Connect** and copy the address of the
transaction pooler:

```text
postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:6543/postgres
```

The session pooler on port 5432 works too, but it accepts fewer connections. The
direct address, `db.<project-ref>.supabase.co`, uses IPv6 unless your project
has an IPv4 address. Docker containers often cannot reach IPv6 addresses. Keep
the schema `sleepwalker` out of the exposed schemas in the settings of
Supabase's Data API. It is not one of them unless you add it.

**Neon.** Use either address, the direct one or the one with `-pooler` in the
host name:

```text
postgresql://<user>:<password>@<endpoint>-pooler.<region>.aws.neon.tech/<database>?sslmode=require
```

**Amazon RDS, Google Cloud SQL and others.** Use the address and the port that
the provider shows, and allow connections from the machine that runs
Sleepwalker.

## Table updates

The engine container brings the tables up to date each time it starts. Several
containers can start at the same time: one does the work and the others wait. An
update applies completely or not at all.

Without Docker, or to do it by hand, use `manage.py migrate`. See
[Administration](administration.md#migrate).

## When the database is down

While the database cannot be reached, the API and the MCP server answer `503`.
They connect again by themselves when it is back. Keys and tokens stay valid.

## Back up

This writes a backup of the server in the stack to a file that only you can
read. Sleepwalker can keep running:

```bash
(umask 077 && docker compose -f deploy/compose/docker-compose.yml exec -T db \
  pg_dump -U sleepwalker -d sleepwalker -Fc > sleepwalker-backup.dump)
```

The file contains every result and the email addresses of the accounts. Keys and
tokens are in it only as hashes, and your AI provider keys are not in it.

With a server of your own, use its backups or those of your provider. If you use
`pg_dump`, `--schema=sleepwalker` covers everything.

## Restore

Restoring replaces everything in the database of the stack. Stop the services
that use it, create an empty database, load the backup and start again:

```bash
docker compose -f deploy/compose/docker-compose.yml stop engine worker scheduler mcp
docker compose -f deploy/compose/docker-compose.yml exec db dropdb -U sleepwalker --force sleepwalker
docker compose -f deploy/compose/docker-compose.yml exec db createdb -U sleepwalker sleepwalker
docker compose -f deploy/compose/docker-compose.yml exec -T db \
  pg_restore -U sleepwalker -d sleepwalker --no-owner --exit-on-error < sleepwalker-backup.dump
docker compose -f deploy/compose/docker-compose.yml up -d --wait
```

A backup from an older version of Sleepwalker works too: the engine updates the
tables when it starts. API keys and MCP tokens work again as they were when you
made the backup. Check the list for keys you have revoked since then.

On a new machine, run the setup script and start the stack first, then restore.

## Moving from 0.1.0

Version 0.1.0 kept its data in a Supabase project, with user accounts and a web
console. Version 0.2.0 has new tables in a schema of its own and no web console.
Nothing moves by itself. You either copy your data with a script or start with
an empty database.

Begin with the new version and new settings:

1. Write down what you want to keep from `deploy/compose/.env`, above all your
   AI provider keys. The next step replaces the file.
2. Get the new version and create the new settings file:

   ```bash
   git pull
   scripts/setup-local-env.sh --force
   ```

3. Add your provider keys to the new `deploy/compose/.env`.

### Keep your data

The script copies accounts, saved tests, results, credits, API keys and MCP
tokens. It works inside the old database: Sleepwalker creates the new tables
there, next to the old ones, and the script fills them.

1. In `deploy/compose/.env`, leave `COMPOSE_PROFILES` empty and set
   `DATABASE_URL` to the address of the old database:

   - For a hosted Supabase project, take the address of its
     [pooler](#addresses-of-hosted-databases).
   - For the local stack of the Supabase CLI, take
     `postgresql://postgres:postgres@host.docker.internal:54322/postgres` with
     Docker Desktop. On Linux, put the address of the machine in place of
     `host.docker.internal`. The local stack has to keep running.

2. Start Sleepwalker. This creates the new tables, and `--remove-orphans`
   removes the container of the old web console:

   ```bash
   docker compose -f deploy/compose/docker-compose.yml up -d --build --wait --remove-orphans
   ```

3. Run the script once, instead of `manage.py setup`, with the same address:

   ```bash
   docker compose -f deploy/compose/docker-compose.yml run --rm -T db \
     psql "<address of the old database>" < apps/engine/migrations/from_0.1.0.sql
   ```

   You can also paste the file into the SQL editor of Supabase. The script
   copies everything or nothing, and ends with the number of accounts, saved
   tests and results. It stops when the new tables already have an account.

What to expect afterwards:

- API keys work as before, and so do MCP tokens that never expire.
- MCP tokens with an end date are revoked. All tokens of apps that connected
  with OAuth have one. [Connect these apps](../mcp/setup.md#oauth-connection)
  again.
- Saved tests on a schedule go on. Those that are due run within about 10
  minutes and use your provider keys.
- The old tables stay as they are.

To keep the data in the [server of the stack](#the-server-in-the-stack) from now
on, first write a backup of the new tables. `pg_dump` does not work with the
transaction pooler of a hosted project, so use port 5432 instead of 6543 in its
address:

```bash
(umask 077 && docker compose -f deploy/compose/docker-compose.yml run --rm -T db \
  pg_dump "<address of the old database>" --schema=sleepwalker -Fc > sleepwalker-backup.dump)
```

Then set `COMPOSE_PROFILES=db` and
`DATABASE_URL=postgresql://sleepwalker:<password>@db:5432/sleepwalker`, with the
value of `POSTGRES_PASSWORD` as the password. Run
`docker compose -f deploy/compose/docker-compose.yml up -d --wait` and
[restore](#restore) the backup.

### Start with an empty database

1. Start Sleepwalker and create your account. `--remove-orphans` removes the
   container of the old web console:

   ```bash
   docker compose -f deploy/compose/docker-compose.yml up -d --build --wait --remove-orphans
   docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py setup
   ```

2. Put the new token and key into your MCP clients, scripts and the CLI. The old
   ones do not work with the new database.
3. Create your saved tests again, from an MCP client, the API or the CLI.

Your Supabase project does not change, so the old results stay there until you
delete it. The local stack of the Supabase CLI keeps its data too when you stop
it with `supabase stop --project-id sleepwalker`.
