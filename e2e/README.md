# End-to-end tests

These tests run Sleepwalker the way people use it, with real AI provider keys,
and check what comes back. They never run as part of the engine's own tests
(`apps/engine/tests`), and they cost a little money each time they call a
provider.

There are two parts:

- **Local mode** (`e2e/local`). Each test starts the stdio MCP server exactly
  as an MCP client does, with `uv --directory apps/engine run sleepwalker_mcp.py`
  and the official MCP SDK client, in a fresh data folder.
- **Full app** (`e2e/stack`). The tests talk to a running stack from the
  [README quickstart](../README.md#full-app-quickstart): the engine API, the
  worker, the scheduler, the console, the MCP server, Supabase and the CLI.

## What each part proves

### Local mode

| Test | What it proves | Provider calls |
|---|---|---:|
| `test_local_catalog.py` | The handshake works; tools/list has exactly the 15 local tools; the instructions and every tool text avoid account, credit and console wording; the model list shows the platforms whose key is set and names the variable for the others; `MCP_ENABLE_WRITE_TOOLS=false` leaves exactly the 8 tools that read stored runs, all marked read-only, and refuses the others; a tool that needs a missing key fails up front and names the variable. | 0 |
| `test_local_actions.py` | A public page serializes (with paging) without any key; loopback, private, metadata and `file:` addresses are refused; prompt suggestions work for a URL and a brand. | 1 |
| `test_local_visibility.py` | A run across every selected platform (one prompt, one probe each) returns a run ID, a status and a next action, then completes with an answer, citations, mention data and a model per platform; an idempotency key returns the same run; the prompt response tool reads one answer by index or platform and pages long text; the run list pages. A second, one-probe run on the same page and brand forms a series: the summaries compare it with the first run, and the URL lookup finds both under another spelling of the address. Cancelling a run before its probes start ends it cancelled, with no probe executed, and cancelling again changes nothing. | selected platforms + 2 |
| `test_local_content.py` | Trend discovery; content scoring without trends (so both providers are used); a Content Intelligence run at the score depth, polled to completion, with its score fields; the content run list and summaries. | 5 |
| `test_local_persistence.py` | A server stopped while it works on a three-probe run marks its unfinished runs itself, before the client's SIGTERM; after a restart on the same data folder the run reads partially completed with the error code `process_stopped` and keeps the answer that came back, the probe that never started is cancelled, and the queued Content Intelligence run failed with the same code; the data folder and database are private to the user. | 2 |

### Full app

All tests are in `test_full_app.py` and run in file order with one throwaway
account.

| Test | What it proves |
|---|---|
| Health | The engine, the MCP server (with its 19 tools, and 401 without a token) and the console are up; `config.js` carries the configured Supabase URL, anon key and engine URL and no secret; the content security policy allows the engine and Supabase. |
| Account | A confirmed account made through the Supabase Auth admin API (or by sign-up) signs in, reads its profile but not the suspension fields, and has the sign-up credit grant the schema's auth trigger creates. |
| Keys | The engine endpoints the console uses create an API key and an MCP token with the console's scopes; the lists show only display prefixes. |
| API | With the API key: serialization, a refused private address, prompt suggestions, a visibility run on every selected platform to completion with results, a Content Intelligence run, the run lists and the activity list. Credit enforcement is on by default, so each action reserves and settles its price, and the balance drops by exactly the settled credits. |
| Scheduler | A saved test made through Supabase like the console does runs on a scheduler tick sent with the scheduler secret (a wrong secret gets 401), settles its credits, and its run shows up in the saved test API. |
| MCP | With the bearer token over HTTP: initialize, 19 tools, a run started and polled through MCP, the API run visible to MCP, and the MCP run visible in the API list. |
| CLI | `sleepwalker doctor` and `sleepwalker visibility run --watch` from `packages/cli` against the engine, when Node 18.17 or newer is installed. |
| Revocation | A revoked API key and MCP token stop working at once. At the end, the session's key and token are revoked and the account is deleted. |

## Run it on your computer

From the repository root, with [uv](https://docs.astral.sh/uv/):

```bash
uv run --project apps/engine --frozen pytest e2e                       # everything
uv run --project apps/engine --frozen pytest e2e -m local              # local mode only
uv run --project apps/engine --frozen pytest e2e -m "not providers"    # no provider calls
uv run --project apps/engine --frozen pytest e2e -m stack              # the full app only
```

The suite uses the engine's locked environment and its own settings in
`e2e/pytest.ini`. It refuses to run under any other pytest configuration.
The markers are `local`, `stack`, `providers` (calls an AI provider) and
`cli` (needs Node).

### Keys

Set the provider keys in the environment, or point `SLEEPWALKER_E2E_ENV_FILE`
at a `.env` file:

```bash
export SLEEPWALKER_E2E_ENV_FILE=/path/to/keys.env
uv run --project apps/engine --frozen pytest e2e -m local
```

Only `OPENAI_API_KEY`, `PERPLEXITY_API_KEY`, `XAI_API_KEY` and
`GEMINI_API_KEY` are read from that file. Every other line, such as a model
override, is skipped without being parsed. A key in the environment wins over
the file.

A test whose keys are missing is skipped with the reason. Most local mode
checks need OpenAI and Perplexity; the AI Visibility runs use every platform
that has a key.

The suite never prints, logs or writes a key, never puts one on a command
line, and masks anything that looks like a key, token or password in test
reports and in the server logs it prints when a test fails.

### Settings

| Variable | Default | What it does |
|---|---|---|
| `SLEEPWALKER_E2E_ENV_FILE` | none | `.env` file to read the four provider keys from. |
| `SLEEPWALKER_E2E_PLATFORMS` | every platform with a key | Comma-separated platforms for AI Visibility runs, for example `perplexity,openai`. Single-probe checks use the cheapest one. |
| `SLEEPWALKER_E2E_STRICT` | off | `1` turns every skip for a missing key, tool or stack into a failure. CI sets it. |
| `SLEEPWALKER_E2E_RUN_TIMEOUT` | `600` | Seconds to wait for one run to finish. |
| `SLEEPWALKER_E2E_PAGE_URL` | `https://www.python.org/` | Public page the page tools fetch and the runs check citations against. |
| `SLEEPWALKER_E2E_BRAND`, `SLEEPWALKER_E2E_COMPETITOR`, `SLEEPWALKER_E2E_PROMPT` | `Python`, `JavaScript`, a question about beginner programming languages | The brand, competitor and prompt of the AI Visibility runs. The prompt should make answers name the brand. |
| `SLEEPWALKER_E2E_SERVER_LOG_LEVEL` | `INFO` | `LOG_LEVEL` for the local mode server. Its log is printed, masked, when a test fails. |

The full app tests read the stack's addresses and secrets from these, with
the README's local addresses as defaults:

| Variable | Default |
|---|---|
| `SLEEPWALKER_E2E_ENGINE_URL` | `http://localhost:8000` |
| `SLEEPWALKER_E2E_MCP_URL` | `http://localhost:8002/mcp` |
| `SLEEPWALKER_E2E_CONSOLE_URL` | `http://localhost:3000` |
| `SLEEPWALKER_E2E_SUPABASE_URL` | `http://127.0.0.1:54321` |
| `SLEEPWALKER_E2E_SUPABASE_ANON_KEY` | none |
| `SLEEPWALKER_E2E_SUPABASE_SERVICE_ROLE_KEY` | none |
| `SLEEPWALKER_E2E_SCHEDULER_SECRET` | none |

Instead of setting them one by one, point `SLEEPWALKER_E2E_STACK_ENV_FILE` at
`deploy/compose/.env`. The tests then read the browser addresses (`VITE_*`,
`MCP_PUBLIC_BASE_URL`), the Supabase keys and the scheduler secret from it,
and nothing else:

```bash
SLEEPWALKER_E2E_STACK_ENV_FILE=deploy/compose/.env \
  uv run --project apps/engine --frozen pytest e2e -m stack
```

Run the full app tests only against a stack you can throw away. They create
and delete an account, and the scheduler tick they send runs every saved test
on that instance that is due.

## Run it in CI

`.github/workflows/e2e.yml` runs only when started by hand (Actions, End-to-end,
Run workflow). Add the provider keys as repository secrets first:
`OPENAI_API_KEY`, `PERPLEXITY_API_KEY`, and optionally `XAI_API_KEY` and
`GEMINI_API_KEY`.

The job follows the README quickstart: `supabase start`, `supabase db reset`,
`scripts/setup-local-env.sh`, the provider keys appended to
`deploy/compose/.env`, then
`docker compose -f deploy/compose/docker-compose.yml --profile mcp up --build -d`.
It waits for the engine, the MCP server and the console, runs the full app
tests and then the local mode tests, with `SLEEPWALKER_E2E_STRICT=1`. The
inputs pick the part to run (`all`, `stack` or `local`) and the platforms.

When something fails, the job collects the Compose and Supabase logs, masks
every secret from `deploy/compose/.env` and anything key-like with
`e2e/redact_logs.py`, checks that no secret is left, and only then uploads
them. The stack is always torn down at the end.

## What a run costs

| Run | Provider calls with N platforms | With all four platforms |
|---|---:|---:|
| Local mode (`-m local`) | N + 10 | 14 |
| Full app (`-m stack`) | N + 6 | 10 |
| CI, both parts | 2N + 16 | 24 |

AI Visibility probes are web search requests to each platform; the other
calls are Perplexity trend discovery and OpenAI prompt suggestions and
scoring. As a rough estimate at list prices when this was written, a local
mode run costs about 10 to 30 US cents and a CI run well under one dollar.
Prices change, so check the provider dashboards and set spending limits
there. Use `SLEEPWALKER_E2E_PLATFORMS` to test fewer platforms, and
`-m "not providers"` for the free checks.

On the full app, the runs also use credits from the throwaway account's
grant. Credits are only a usage meter and are deleted with the account.
