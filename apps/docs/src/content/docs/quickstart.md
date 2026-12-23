---
title: First steps
description: From the output of the setup command to a first AI Visibility check with an MCP client, the CLI and the API.
---

This page starts where the
[self-hosting quickstart](self-hosting/index.md) ends: the full app runs on your
computer, and `manage.py setup` has created your account. For the MCP server
alone, see [Local mode](mcp/local.md).

The setup command printed an MCP token and an API key:

```text
Sleepwalker is set up. Copy these two now: they are not shown again.

  MCP token  sw_mcp_live_...
  API key    sw_api_live_...
```

| | Use it for | Address |
|---|---|---|
| MCP token | AI clients such as Claude Code or Cursor | `http://localhost:8002/mcp` |
| API key | The CLI, scripts and your own programs | `http://localhost:8000` |

Keep both in a password manager. If you lose one, create another with the
[admin command](self-hosting/administration.md).

The three ways below do the same check: they ask ChatGPT and Perplexity one
question and look for a brand in the answers. Each check uses 2 credits. The
brand is fictional, so put in your own.

## Check a brand with an MCP client

Connect Claude Code with the command that setup printed, with your token in it:

```bash
claude mcp add --transport http sleepwalker http://localhost:8002/mcp \
  --header "Authorization: Bearer sw_mcp_live_..."
```

[MCP setup](mcp/setup.md) shows how to connect other clients. Then start your
client and ask:

```text
Use Sleepwalker to check whether ChatGPT and Perplexity mention Acme Outdoor (https://www.example.com) when asked for the best waterproof hiking jackets.
```

The agent starts the run, waits for it and tells you the result. The worker
looks for new work every 30 seconds, so a short run takes about a minute.

## Check it with the CLI

The CLI needs Node.js 20 or newer. `login` asks for the API key and checks the
connection:

```bash
npm install -g @sleepwalkerai/cli
sleepwalker login
```

Start the check and wait for the answers:

```bash
sleepwalker visibility run https://www.example.com \
  --brand "Acme Outdoor" \
  --prompt "What are the best waterproof hiking jackets?" \
  --platform openai,perplexity \
  --watch
```

The output ends with the result of every answer:

```text
Mention rate  50% (1 of 2 answers)

What are the best waterproof hiking jackets?
  1  openai      gpt-6-luna  not mentioned            6 sources
  2  perplexity  sonar       mentioned in the answer  9 sources, your site is one of them
```

Next, score a page. This uses 3 credits and prints a score with the most
important recommendations:

```bash
sleepwalker ci score https://www.example.com
```

[CLI](cli/index.md) describes every command.

## Check it with the API

Every request carries the API key:

```bash
export SLEEPWALKER_API_KEY=sw_api_live_...   # the key you copied

curl -s http://localhost:8000/v1/visibility/runs \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://www.example.com",
    "target_entity": "Acme Outdoor",
    "prompts": ["What are the best waterproof hiking jackets?"],
    "platforms": ["openai", "perplexity"]
  }'
```

The answer contains a `run_id`. Use it to read the run. Repeat the request until
`status` is no longer `queued` or `running`:

```bash
curl -s "http://localhost:8000/v1/visibility/runs/<run_id>?include_results=true" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

`summary.mention_rate` is the result in percent, and `ca_result.results` has the
answers. The [API reference](api/index.md) describes every endpoint.

## Go on from here

| Goal | Page |
|---|---|
| Repeat a check every day or week, with email alerts | [Saved tests](workflows/saved-tests.md) |
| See what an agent can do with Sleepwalker | [Agent walkthrough](guides/agent-walkthrough.md) |
| Limit how much Sleepwalker can spend | [Credits](self-hosting/credits.md) |
| Give another person or program access | [Administration](self-hosting/administration.md) |
| Open your instance to other machines | [Security](self-hosting/security.md) |
| Fix a run that stays `queued` | [Troubleshooting](mcp/reference/troubleshooting.md#a-run-stays-queued) |
