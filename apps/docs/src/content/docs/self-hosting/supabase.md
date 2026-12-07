---
title: Supabase
description: Use the local Supabase stack or your own Supabase project for the Sleepwalker database and accounts, including JWT verification and auth emails.
---

Sleepwalker keeps all data in Supabase Postgres and uses Supabase Auth for
accounts. You can run the local stack that the Supabase CLI starts, or connect
your own Supabase project.

The schema is one baseline migration in `supabase/migrations`, plus reference
data in `supabase/seed.sql`. The schema includes row level security policies,
column grants and the sign-up trigger that creates each user's profile and
credit grant.

## Local stack

The local stack is the default for the [quickstart](index.md). It runs
Postgres, Auth, Studio and a mail catcher in Docker.

| Command | What it does |
|---|---|
| `supabase start` | Starts the stack with the settings in `supabase/config.toml`. |
| `supabase status` | Prints the URLs, keys and JWT secret. |
| `supabase db reset` | Recreates the local database from the migrations and the seed file. Deletes local data. |
| `supabase migration up` | Applies new migrations and keeps your data. |
| `supabase stop` | Stops the stack and keeps its data. |

| Service | Address |
|---|---|
| API | `http://127.0.0.1:54321` |
| Database | `127.0.0.1:54322` |
| Studio | `http://127.0.0.1:54323` |
| Mail catcher | `http://127.0.0.1:54324` |
| SMTP of the mail catcher | `127.0.0.1:54325` |

Which value goes where:

| From `supabase status` | Setting |
|---|---|
| API URL | `SUPABASE_URL` for services on your machine, `VITE_SUPABASE_URL` for the console. Containers use `http://host.docker.internal:54321` instead. |
| Anon key | `VITE_SUPABASE_ANON_KEY` and `SUPABASE_ANON_KEY` (MCP server). |
| Service role key | `SUPABASE_SERVICE_ROLE_KEY` (engine and MCP server). |
| JWT secret | `SUPABASE_JWT_SECRET` (engine). |

`scripts/setup-local-env.sh` copies these values into `deploy/compose/.env`
for you.

The local JWT secret, anon key and service role key are the same well-known
values on every machine, and the database password is `postgres`. They are
fine for development on your own computer and must never protect a server
that others can reach. The engine logs a security warning at startup while
`SUPABASE_JWT_SECRET` is the local default. The Supabase CLI 2.x also makes
the stack's ports reachable from other machines on your network; see
[The local Supabase stack](security.md#the-local-supabase-stack) for how to
check and restrict that.

## Your own Supabase project

Use a hosted Supabase project, or your own Supabase installation, when you run
Sleepwalker on a server.

1. Create a project and note its project reference.
2. Link the repository to it and apply the schema:

   ```bash
   supabase login
   supabase link --project-ref <project-ref>
   supabase db push --include-seed
   ```

   `db push` applies the migrations. `--include-seed` also loads
   `supabase/seed.sql`.

3. Create `deploy/compose/.env`. `scripts/setup-local-env.sh` only fills it in
   for the local stack, so copy the template yourself. The file holds secrets,
   so let only your user read it:

   ```bash
   cp deploy/compose/.env.example deploy/compose/.env
   chmod 600 deploy/compose/.env
   ```

4. In the project's API settings, copy the project URL, the anon (publishable)
   key and the service role (secret) key. Put them in the file:

   | Setting | Value |
   |---|---|
   | `SUPABASE_URL` and `VITE_SUPABASE_URL` | The project URL, for example `https://<project-ref>.supabase.co`. It replaces the local addresses in the template. |
   | `SUPABASE_ANON_KEY` and `VITE_SUPABASE_ANON_KEY` | The anon (publishable) key. |
   | `SUPABASE_SERVICE_ROLE_KEY` | The service role (secret) key. |

5. Generate the shared secrets the way the setup script does. Run this command
   three times and use one result each for `ENGINE_INTERNAL_MCP_SECRET`,
   `VISIBILITY_WORKER_SECRET` and `SCHEDULER_SECRET`:

   ```bash
   openssl rand -hex 32
   ```

6. Choose how the engine verifies sign-in tokens. For a project with JWT
   signing keys, leave `SUPABASE_JWT_SECRET` empty. For a project that still
   signs with the legacy JWT secret, set it to that secret. See
   [JWT verification](#jwt-verification).
7. In the Auth URL settings, set the site URL to your console address, for
   example `https://sleepwalker.example.com`, and add the same address to the
   allowed redirect URLs. Sign-up confirmation and password reset links
   return there.
8. Set up SMTP for auth emails. See [Auth emails](#auth-emails).

Then continue with the [quickstart](index.md) from step 5: add your AI
provider keys and start Sleepwalker.

When a new release adds migrations, run `supabase db push` again.

## JWT verification

The console signs in with Supabase Auth and sends the user's access token to
the engine. The engine verifies every token before it trusts it. It never
accepts unsigned tokens (`alg: none`) or algorithms other than the ones below.

| Your Supabase setup | What to set |
|---|---|
| Local stack | `SUPABASE_JWT_SECRET` to the JWT secret from `supabase status`. The setup script does this. |
| Project with JWT signing keys (ES256 or RS256) | Nothing. Leave `SUPABASE_JWT_SECRET` empty. The engine verifies tokens with the public keys from the project's JWKS endpoint. |
| Project that still signs with the legacy JWT secret (HS256) | `SUPABASE_JWT_SECRET` to that secret. Better: switch the project to signing keys in the Supabase dashboard and leave the variable empty. |

`SUPABASE_JWT_SECRET` must be at least 32 characters. Treat it like a
password: anyone who knows it can create valid tokens for any user.

Optionally set `SUPABASE_JWT_ISSUER` to the issuer your tokens carry, for
example `http://127.0.0.1:54321/auth/v1` for the local stack or
`https://<project-ref>.supabase.co/auth/v1` for a hosted project. The engine
then rejects tokens from any other issuer. It does not guess the issuer from
`SUPABASE_URL`, because containers and browsers reach Supabase through
different hosts.

## Auth emails

Supabase Auth sends the sign-up confirmation and password reset emails. These
are separate from the engine's alert emails, which use the
[`SMTP_*` settings](configuration.md#email-alerts).

- **Local stack.** Emails go to the mail catcher at `http://127.0.0.1:54324`.
  Email confirmation is off in `supabase/config.toml`
  (`enable_confirmations = false`), so new accounts can sign in right away. To
  send real email from the local stack, fill in the `[auth.email.smtp]`
  section of `supabase/config.toml` and restart the stack.
- **Your own project.** The built-in email sender of a hosted Supabase project
  is meant for testing and has a low hourly limit. Configure your own SMTP
  server in the project's Auth email settings before you invite other people.

If email confirmation is on, a new account gets its profile at sign-up and its
credit grant when the user confirms the email address.

## Data and backups

Everything Sleepwalker stores lives in this database: accounts, saved tests,
runs, results, API keys and MCP tokens (stored as hashes), the credit ledger
and audit events. Back it up like any Postgres database, for example with
`pg_dump` and the database URL from `supabase status`, or with your hosting
provider's backups. The local stack runs Postgres 17 (`major_version` in
`supabase/config.toml`), so `pg_dump` must be version 17 or newer.

Audit events are pruned after `AUDIT_RETENTION_DAYS` (90 days by default).
