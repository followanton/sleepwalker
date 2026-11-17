# Engine tests

Test business and security guarantees, not a target case count. Keep fast checks
for current behavior, and replace a misleading check before removing it. No
default test spends credits, calls an AI provider or contacts a hosted service.

## What runs where

| Suite | What it protects | Boundary |
|---|---|---|
| `pytest` (this folder) | API and MCP scopes, ownership, auth and secrets, request limits, queues, credits, CI analysis, AI Visibility, URL safety, email alerts | Supabase and providers are replaced by in-memory fakes; HTTP and TLS tests use loopback fixtures |
| `tests/db` (Node) | Transactions, competing workers, refunds, retries, permissions and grants in real SQL | A disposable embedded PostgreSQL built from `supabase/migrations` |
| `tests/backend_lifecycle_smoke.py` | Real engine routes through the Python REST SDK and PostgREST against that database | Optional, started by `tests/db/backend-lifecycle.mjs` |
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

Provider calls are always mocked, so `conftest.py` also treats every AI
Visibility platform as having an API key. Tests of the provider-key check set
`engine_service._configured_visibility_platforms` themselves.

## Running the database tests

From `apps/engine/tests/db` with Node 22:

```sh
npm ci
npm test
```

The harness starts PostgreSQL in a fresh temporary directory with a random
password on a loopback port, applies the baseline migration from
`supabase/migrations` plus a small Supabase fixture, and stops on success or
failure. There is no database URL argument; never point it at a hosted
database.

To include the engine lifecycle smoke, set `SW_TEST_POSTGREST` to the absolute
path of a local PostgREST binary and `SW_TEST_PYTHON` to the absolute path of
the engine's Python (for example `apps/engine/.venv/bin/python` after
`uv sync`). The smoke exercises direct and saved Content Intelligence runs,
AI Visibility runs and the scheduler, with exact credit settlement. Provider
responses and JWT issuance are synthetic; PostgREST JWT verification, two-account
row-level security, private-table denial and deletion guards are real.

Report which guarantees passed and which boundaries were simulated. A passing
case total is not proof that a deployment is healthy.
