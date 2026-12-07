---
title: Quickstart
description: The shortest path from a running Sleepwalker instance to a first AI Visibility check, content score and API call.
---

This page assumes your instance runs. If it does not yet, follow the
[self-hosting quickstart](self-hosting/index.md) first. The examples use the
default local addresses:

| Part | Address |
|---|---|
| Console | `http://localhost:3000` |
| Engine API | `http://localhost:8000` |
| MCP server | `http://localhost:8002/mcp` |

## 1. Sign in to the console

Open `http://localhost:3000` and sign in, or create an account. New accounts
get the configured credit grant, 1,000,000 credits by default.

## 2. Run a first check in the console

Use the quick runs at the top of the navigation:

- **Track AI Visibility** sends a few prompts about a brand to the AI
  platforms your instance has keys for.
- **Analyze content** scores one page with Content Intelligence.

Open the result from **Console** when it completes. **Activity logs** shows
what ran, where it came from and the credits it used.

## 3. Create an API key

Open **API**, enter a key name and select **Generate**. Copy the key right
away: the console shows it once. Keep **Allow actions** on if the key should
start runs.

```bash
export SLEEPWALKER_API_BASE_URL=http://localhost:8000
export SLEEPWALKER_API_KEY=sw_api_live_...   # the key you copied
```

## 4. Call the API

Serialize a page:

```bash
curl -s "$SLEEPWALKER_API_BASE_URL/v1/pages/content/serialize" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"url": "https://www.example.com", "max_chars": 2000}'
```

Queue an AI Visibility run with one prompt on Perplexity:

```bash
curl -s "$SLEEPWALKER_API_BASE_URL/v1/visibility/runs" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://www.example.com",
    "target_entity": "Acme Outdoor",
    "prompts": ["What are the best waterproof hiking jackets?"],
    "platforms": ["perplexity"]
  }'
```

The response contains a `run_id`. Poll it until `status` is terminal:

```bash
curl -s "$SLEEPWALKER_API_BASE_URL/v1/visibility/runs/<run_id>?include_results=true" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The worker picks up queued probes within about 30 seconds. See the
[API reference](api/index.md) for every endpoint.

## 5. Use the CLI

The CLI reads the same two environment variables:

```bash
npx -y @sleepwalkerai/cli doctor
npx -y @sleepwalkerai/cli ci score https://www.example.com
```

CLI 0.5.0 or newer talks to `http://localhost:8000` by default, so
`SLEEPWALKER_API_BASE_URL` is only needed for an engine somewhere else. To
keep such an address in the CLI's own config instead of the environment, run
`sleepwalker config set api-base-url https://api.sleepwalker.example.com`
after installing the CLI. The CLI accepts plain `http://` only for `localhost`
and loopback addresses, so use `https://` for a remote engine. `doctor` checks
the API address, the key and your credits. See [CLI](cli/index.md).

## 6. Connect an MCP client

If your instance runs the MCP server, create a bearer token on the **MCP**
screen and connect your client to `http://localhost:8002/mcp` with the header
`Authorization: Bearer <token>`. See [MCP setup](mcp/setup.md).

## 7. Read results

| Where | What you get |
|---|---|
| Console | Full reports, answers, citations, scores and recommendations. |
| Activity logs | What ran, from which access path, with status and credits. |
| API and MCP | Compact summaries first, full results on request. |
