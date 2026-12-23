# Examples

Small, runnable examples for the Sleepwalker API and MCP server. They talk to
the app that you run yourself.

| Folder | What is in it |
|---|---|
| `api/curl` | Shell scripts for single API calls. |
| `api/python` | A Python client without dependencies and two one-call scripts. Python 3.8 or newer. |
| `api/javascript` | A JavaScript client without dependencies and two one-call scripts. Node.js 18 or newer. |
| `mcp` | Bearer token and OAuth setup for MCP clients. |
| `responses` | What the API returns, with one JSON file for each action. See `apps/docs/src/content/docs/guides/example-outputs.md`. |

## Settings

Every API example reads two environment variables:

```bash
export SLEEPWALKER_API_BASE_URL=http://localhost:8000   # the default
export SLEEPWALKER_API_KEY=sw_api_live_...              # the key that setup printed
```

`python manage.py setup` prints an API key when you set up Sleepwalker. To make
another one, run this in the root of the repository:

```bash
docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py keys create --name examples
```

Then run any example:

```bash
examples/api/curl/serialize-page.sh
python3 examples/api/python/create_visibility_run.py
node examples/api/javascript/client.mjs
```

Two scripts read an ID that another call returned:

```bash
SLEEPWALKER_RUN_ID=<run_id> examples/api/curl/get-visibility-run.sh
SLEEPWALKER_TEST_ID=<test_id> examples/api/curl/get-saved-test-runs.sh
```

The examples use the fictional brand Acme Outdoor at `https://www.example.com`.
Actions use credits, and `create-saved-test.sh` creates a test that uses them
every week until you delete it or stop its schedule. See
`apps/docs/src/content/docs/self-hosting/credits.md`.
