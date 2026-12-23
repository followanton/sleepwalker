# Engine tests

Test business and security guarantees, not a target case count. Keep fast checks
for current behavior, and replace a misleading check before removing it. No
default test spends credits, calls an AI provider or contacts a hosted service.

## What runs where

| Suite | What it protects | Boundary |
|---|---|---|
| `pytest` (this folder) | API and MCP scopes, ownership, auth and secrets, request limits, queues, credits, CI analysis, AI Visibility, URL safety, email alerts | The database and providers are replaced by in-memory fakes; HTTP and TLS tests use loopback fixtures |
| `test_database.py`, `test_manage.py` | Queries, connections, encryption, table updates and every `manage.py` command | The part that needs a PostgreSQL server is skipped without `TEST_DATABASE_URL` |
| `test_migrations.py` | The SQL files in `migrations`: one schema, fixed search paths, no rights for other roles | Reads the files only |
| `tests/db` (Node) | Transactions, competing workers, turns between accounts, refunds, retries, deletion, permissions and the move from 0.1.0 in real SQL | A disposable embedded PostgreSQL built from `migrations` |
| `tests/backend_lifecycle_smoke.py` | `manage.py setup`, then real engine routes, the worker and the scheduler on that database | Optional, started by `tests/db/backend-lifecycle.mjs`; provider responses are synthetic |
| `tests/mcp_protocol_smoke.py` | The MCP server's Streamable HTTP protocol (`initialize`, `tools/list`, one free tool call) | No network; external boundaries are replaced in memory |

## Running the Python tests

From `apps/engine`:

```sh
uv sync
uv run pytest -q
uv run python -m tests.mcp_protocol_smoke
```

`conftest.py` disables dotenv files before application imports, clears service
and provider credentials from the environment, sets strong test values for the
shared secrets, and blocks every DNS lookup and TCP connection that is not
loopback. Fix a missing fixture instead of disabling this guard.

With `TEST_DATABASE_URL` set to the address of a PostgreSQL server, the tests that
need one run too. Its role must be allowed to create databases and roles. Every
test uses a database of its own with a random name and drops it afterwards.
[CONTRIBUTING.md](../../../CONTRIBUTING.md#database) has the commands for a
throwaway container.

Provider calls are always mocked, so `conftest.py` also treats every AI
Visibility platform as having an API key. Tests of the provider-key check set
`engine_service._configured_visibility_platforms` themselves.

## Running the database tests

From `apps/engine/tests/db` with Node 22:

```sh
npm ci
npm test
```

The harness starts PostgreSQL in a fresh temporary directory with random
passwords on a loopback port, applies `migrations`, and stops on success or
failure. The tests connect as a role that owns its database and is not a
superuser, like the one a hosted database gives you. There is no database URL
argument; never point it at a hosted database.

To include the engine lifecycle smoke, set `SW_TEST_PYTHON` to the absolute path
of the engine's Python (for example `apps/engine/.venv/bin/python` after
`uv sync`). It sets up an empty database with `manage.py` and exercises direct
and saved Content Intelligence runs, AI Visibility runs, the scheduler, deletion
and suspended accounts, with exact credit settlement. Provider responses are
synthetic.

Report which guarantees passed and which boundaries were simulated. A passing
case total is not proof that a deployment is healthy.
