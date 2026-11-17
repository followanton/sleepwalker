---
title: Cookbook
description: Runnable Sleepwalker workflows with the CLI and API, from competitor comparisons to a CI check on AI visibility.
---

Each recipe uses the CLI and your own instance. Install the CLI and point it
at your engine first:

```bash
npm install -g @sleepwalkerai/cli
export SLEEPWALKER_API_BASE_URL=http://localhost:8000
export SLEEPWALKER_API_KEY=sw_api_live_...   # an API key from your console
```

The examples use the fictional brand Acme Outdoor at `https://www.example.com`
and the fictional competitor Northwind Outfitters at `https://www.example.org`.

## Track your brand against a competitor

Run the same prompts for two entities and compare which one AI answers talk
about.

```bash
# Your brand
sleepwalker visibility run https://www.example.com \
  --brand "Acme Outdoor" \
  --prompt "What are the best waterproof hiking jackets?" \
  --prompt "Which outdoor brands make durable tents?" \
  --platform perplexity,openai \
  --watch --json > acme.json

# A competitor, same prompts
sleepwalker visibility run https://www.example.org \
  --brand "Northwind Outfitters" \
  --prompt "What are the best waterproof hiking jackets?" \
  --prompt "Which outdoor brands make durable tents?" \
  --platform perplexity,openai \
  --watch --json > northwind.json
```

Add `grok` and `gemini` to `--platform` if your instance has those keys. Both
runs appear in the console with the full evidence: the answers, the citations
and the mention type on each platform. The JSON files hold the raw numbers to
compare or chart.

## Find what a page is missing

Serialize a page, score it against current demand and read the fixes.

```bash
# 1. See what an AI engine reads on the page
sleepwalker page serialize https://www.example.com/jackets

# 2. Score it and get ranked recommendations
sleepwalker ci score https://www.example.com/jackets
```

`ci score` returns an overall score and band, the page type it detected and
the top recommendations. For a saved report you can open again, create a run:

```bash
sleepwalker ci run https://www.example.com/jackets --depth full --watch
```

The serialized content is also a clean way to feed a page to your own model or
pipeline: it drops the noise and keeps the structure.

## Fail a build when AI visibility drops

Treat brand presence in AI answers like any other check. This GitHub Actions
workflow runs a visibility check every Monday and fails when the mention rate
falls below a threshold.

The runner must reach your engine, so this needs an instance with a public
HTTPS address. Store the address and an API key as repository secrets named
`SLEEPWALKER_API_BASE_URL` and `SLEEPWALKER_API_KEY`.

```yaml
# .github/workflows/ai-visibility.yml
name: AI visibility

on:
  schedule:
    - cron: "0 9 * * 1"   # Mondays, 09:00 UTC
  workflow_dispatch:

jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/setup-node@v4
        with:
          node-version: 22

      - name: Run visibility check
        env:
          SLEEPWALKER_API_BASE_URL: ${{ secrets.SLEEPWALKER_API_BASE_URL }}
          SLEEPWALKER_API_KEY: ${{ secrets.SLEEPWALKER_API_KEY }}
        run: |
          npx -y @sleepwalkerai/cli visibility run https://www.example.com \
            --brand "Acme Outdoor" \
            --prompt "What are the best waterproof hiking jackets?" \
            --platform perplexity,openai \
            --watch --json > run.json

      - name: Enforce threshold
        run: |
          node -e '
            const run = require("./run.json");
            const rate = Number(run.summary?.mention_rate ?? 0);
            console.log(`mention rate: ${rate}%`);
            if (rate < 50) {
              console.error("AI visibility is below 50%.");
              process.exit(1);
            }
          '
```

`--watch --json` prints the finished run as the API returns it.
`summary.mention_rate` is the percentage of successful probes that mention the
brand. Adjust the prompts, platforms and threshold to your category.

## Call the API from your own code

The repository's `examples/api` folder has a small dependency-free client for
JavaScript and Python. It handles authentication, errors, run polling and
cursor pagination:

- [JavaScript client](https://github.com/followanton/sleepwalker/blob/main/examples/api/javascript/client.mjs)
- [Python client](https://github.com/followanton/sleepwalker/blob/main/examples/api/python/client.py)

Both read `SLEEPWALKER_API_BASE_URL` and `SLEEPWALKER_API_KEY`.
