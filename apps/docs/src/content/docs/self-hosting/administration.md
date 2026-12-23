---
title: Administration
description: Create accounts, API keys and MCP tokens, add credits and check a Sleepwalker server with the manage.py command.
---

You administer Sleepwalker with one command, `manage.py`. Whoever can run it on
the server is the administrator: it asks for no password. There is no other way
to create an account, a key or a token.

With Docker Compose, run it in the engine container, from the root of the
repository:

```bash
docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py status
```

Without Docker, run it in `apps/engine`:

```bash
uv run python manage.py status
```

The examples below, and the hints the command prints, show only the part from
`python manage.py` on. Put your prefix in front.

| Command | What it does |
|---|---|
| [`setup`](#setup) | Creates the first account, API key and MCP token. |
| [`status`](#status) | Shows what is set up and what is waiting. |
| [`keys list`, `keys create`, `keys revoke`](#api-keys) | API keys, for the API and the CLI. |
| [`tokens list`, `tokens create`, `tokens revoke`](#mcp-tokens) | MCP tokens, for MCP clients. |
| [`credits show`, `credits add`](#credits) | The credit balance, which is the spending limit. |
| [`accounts list`, `accounts create`, `accounts update`](#accounts) | Accounts and their alert emails. |
| [`migrate`](#migrate) | Creates or updates the database tables. |

Add `--help` to any of them to see its options, for example
`python manage.py keys create --help`.

## Setup

```bash
python manage.py setup
```

This creates the tables if they are missing, the first account, and one API key
and one MCP token that can do everything:

```text
Sleepwalker is set up. Copy these two now: they are not shown again.

  MCP token  sw_mcp_live_...
  API key    sw_api_live_...

Connect Claude Code (other MCP clients take the same address and header):
  claude mcp add --transport http sleepwalker http://localhost:8002/mcp \
    --header "Authorization: Bearer sw_mcp_live_..."

Use the command line tool. It asks for the API key:
  npx @sleepwalkerai/cli login

Anyone with one of them can use your AI provider keys. To take one back:
  python manage.py keys revoke <id>, or: python manage.py tokens revoke <id>
```

| Option | Meaning |
|---|---|
| `--email <address>` | Where alert emails go. You can add it later. |
| `--credits <number>` | The starting balance. The default is 1,000,000. |

The address of the MCP server comes from `MCP_PUBLIC_BASE_URL`. If no AI
provider key is set yet, a last line says so. A second `setup` changes nothing.

## Status

```bash
python manage.py status
```

```text
Database        PostgreSQL 17, up to date
Provider keys   OPENAI_API_KEY, PERPLEXITY_API_KEY
Accounts        2
Saved tests     3, 2 on a schedule, last scheduled run 2027-01-12 06:10 UTC
Queue           4 waiting, the oldest for 2 minutes
```

`Queue` counts the AI Visibility probes and Content Intelligence runs that no
worker has started. When the oldest has waited for 10 minutes or longer, the
line ends with `Is the worker running?`. `Provider keys` names the keys that are
set and never shows their values.

## API keys

The API and the CLI use API keys. They start with `sw_api_live_`.

```bash
python manage.py keys create --name "Reporting script" --read-only --expires-days 90
```

```text
New API key. Copy it now: it is not shown again.

  sw_api_live_...
```

| Option | Meaning |
|---|---|
| `--name <text>` | What the key is for, 1 to 80 characters. |
| `--read-only` | The key can read tests, runs and results. It cannot start or change anything. |
| `--scopes <list>` | Only these [scopes](../reference/scopes.md), separated by commas, for example `tests:read,tests:run`. |
| `--expires-days <days>` | The key stops working after 1 to 3,650 days. |
| `--account <email or id>` | Whose key it is. Needed only when there are several accounts. |

Without `--read-only` or `--scopes`, the key can do everything the API offers.
Without `--expires-days`, it works until you revoke it.

```bash
python manage.py keys list
```

```text
id                                    name              starts with              account            status  access      last used             expires
7d3b1c90-5a4e-4f0b-9c61-0e2f8a7b6c51  First API key     sw_api_live_Qm4xT9aB...  owner@example.com  active  everything  2027-01-12 08:41 UTC  -
c08e52a4-19f7-4d2a-8b3e-6a5d4f3c2b10  Reporting script  sw_api_live_h7Lr2KdE...  owner@example.com  active  read only   2027-01-11 06:00 UTC  2027-04-01 09:30 UTC
```

`status` is `active`, `revoked` or `expired`. `access` is `everything`,
`read only` or `some`.

```bash
python manage.py keys revoke c08e52a4-19f7-4d2a-8b3e-6a5d4f3c2b10
```

```text
Revoked: Reporting script. It stops working immediately.
```

You cannot undo this. Create a new key instead.

## MCP tokens

MCP clients use MCP tokens. They start with `sw_mcp_live_`. An API key does not
work on the MCP server, and an MCP token does not work on the API.

```bash
python manage.py tokens create --name "Cursor on my laptop"
```

```text
New MCP token. Copy it now: it is not shown again.

  sw_mcp_live_...

Connect Claude Code (other MCP clients take the same address and header):
  claude mcp add --transport http sleepwalker http://localhost:8002/mcp \
    --header "Authorization: Bearer sw_mcp_live_..."
```

The options are the same as for API keys. MCP tokens have the same scopes too,
except `tests:run`.

```bash
python manage.py tokens list
```

```text
id                                    name                      starts with              account            status  access      last used             expires
4b9e6d72-3c1f-4a85-b0d7-5e8f9a0b1c2d  First MCP token           sw_mcp_live_n2Vf8YqC...  owner@example.com  active  everything  2027-01-12 09:05 UTC  -
e15a7c38-6b2d-4e90-a4f1-7c8d9e0f1a2b  Claude (First MCP token)  sw_mcp_live_app_Zk3P...  owner@example.com  active  everything  2027-01-10 14:22 UTC  2027-02-09 14:20 UTC
```

The second line is a token that an app got through
[OAuth](security.md#mcp-oauth). Such tokens start with `sw_mcp_live_app_`. The
name shows the app and, in parentheses, the token that approved it. To take
access away from one app, revoke its own token:

```bash
python manage.py tokens revoke e15a7c38-6b2d-4e90-a4f1-7c8d9e0f1a2b
```

```text
Revoked: Claude (First MCP token). It stops working immediately.
```

When you revoke the token that approved an app, the app loses its access too:

```text
Revoked: First MCP token. It stops working immediately.
Also revoked, because this token approved it: Claude (First MCP token)
```

## Credits

Every action has a price in credits, and work the balance cannot cover is
refused. [Credits](credits.md) lists the prices.

```bash
python manage.py credits show
```

```text
Balance  999,214
Used     786
```

```bash
python manage.py credits add 50000 --note "Top-up for January"
```

```text
Added 50,000 credits.
Balance  1,049,214
Used     786
```

The amount can be from 0.01 to just below ten billion. The note is stored with
the credits. With several accounts, add `--account`.

## Accounts

One account is enough for one person or a team that shares everything. Create
more when tests, results and spending limits should be separate. A key or token
only reaches its own account. All accounts use the AI provider keys of the
server.

```bash
python manage.py accounts create --email sam@example.com --credits 10000
```

```text
New account: 9c2e7b41-5d6a-4f83-a1b2-c3d4e5f60718
Give it access with: python manage.py keys create --account 9c2e7b41-5d6a-4f83-a1b2-c3d4e5f60718
                 or: python manage.py tokens create --account 9c2e7b41-5d6a-4f83-a1b2-c3d4e5f60718
All accounts share the AI provider keys of this server.
```

Both options may be left out. Without `--credits`, the account starts with
1,000,000 credits.

```bash
python manage.py accounts list
```

```text
id                                    email              status  alerts  saved tests  credits  created
0a6f3d18-2c4b-4e57-8f90-1b2c3d4e5f60  owner@example.com  active  on      3            999,214  2026-12-23 11:58 UTC
9c2e7b41-5d6a-4f83-a1b2-c3d4e5f60718  sam@example.com    active  on      0            10,000   2027-01-05 09:12 UTC
```

### Change an account

```bash
python manage.py accounts update --email owner@example.com
```

```text
Account updated.
```

| Option | Meaning |
|---|---|
| `--email <address>` | The address for alert emails. `none` removes it. |
| `--alerts on`, `--alerts off` | Turns the alert emails of the whole account on or off. |
| `--suspend` | Its keys and tokens stop working, and its queued and scheduled work waits. |
| `--activate` | Ends the suspension. |
| `--account <email or id>` | Which account. Needed only when there are several. |

Alert emails also need the [SMTP settings](configuration.md#email-alerts) and a
saved test with an alert threshold.

There is no command that deletes an account. Suspend it instead. Its data stays.

## Migrate

```bash
python manage.py migrate
```

```text
Database updated: 0001_init
```

The command creates the database tables or brings them up to date. If there is
nothing to do, it prints `The database is up to date.` The engine container runs
it each time it starts, and `setup` runs it too. You need it only without
Docker, after an update.

## When a command fails

The command prints one line that starts with `Error:` and ends with exit code 1.
A wrong option ends with exit code 2 and shows how to use the command.

| Message | What to do |
|---|---|
| `The database tables are missing or out of date.` | Run `python manage.py migrate`. |
| `There is no account yet.` | Run `python manage.py setup`. |
| `There are several accounts.` | Add `--account` with an email address or ID from `accounts list`. |
| `the database is not available.` | The rest of the message comes from PostgreSQL. Check that the server runs and that `DATABASE_URL` is right. |
| `the database role in DATABASE_URL is not allowed to do this.` | Give the role its [rights](database.md#1-create-a-role-and-a-database), or connect with the role that created the tables. |
| `DATABASE_URL is not a valid PostgreSQL address.` | Percent-encode special characters in the password. See [Database](database.md#2-change-the-settings). |
| `Sleepwalker needs PostgreSQL 14 or newer` | Use a newer server. |
