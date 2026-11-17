# Examples

Small, runnable examples for the Sleepwalker API and MCP server. They talk to
your own instance.

| Folder | What is in it |
|---|---|
| `api/curl` | Shell scripts for single API calls. |
| `api/python` | A dependency-free Python client and two one-call scripts. Python 3.8 or newer. |
| `api/javascript` | A dependency-free JavaScript client and two one-call scripts. Node.js 18 or newer. |
| `mcp` | Bearer token and OAuth setup for MCP clients. |
| `responses` | Simplified example outputs. See `apps/docs/src/content/docs/guides/example-outputs.md`. |

## Settings

Every API example reads two environment variables:

```bash
export SLEEPWALKER_API_BASE_URL=http://localhost:8000   # the default
export SLEEPWALKER_API_KEY=sw_api_live_...              # a key from the console's API screen
```

Then run any example, for example:

```bash
examples/api/curl/serialize-page.sh
python3 examples/api/python/create_visibility_run.py
node examples/api/javascript/client.mjs
```

The examples use the fictional brand Acme Outdoor at `https://www.example.com`.
Actions use credits on your instance. See
`apps/docs/src/content/docs/self-hosting/credits.md`.
