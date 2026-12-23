---
title: Cookbook
description: Recipes for the CLI and the API, from a comparison with competitors to a build that fails when a mention rate drops.
---

The recipes use the CLI with your own engine. Install it and store your API key.
`manage.py setup` printed the key, and `keys create`
[makes another one](../self-hosting/administration.md#api-keys):

```bash
npm install -g @sleepwalkerai/cli
sleepwalker login
```

The examples use the fictional brand Acme Outdoor at `https://www.example.com`
and its fictional competitor Northwind Outfitters.

## Compare your brand with competitors

One run looks for your brand and for up to 10 competitors in the same answers:

```bash
sleepwalker visibility run https://www.example.com \
  --brand "Acme Outdoor" \
  --competitor "Northwind Outfitters" \
  --prompt "What are the best waterproof hiking jackets?" \
  --prompt "Which outdoor brands make durable tents?" \
  --platform perplexity,openai \
  --watch --json > run.json
```

`summary.mention_rate` in the file is the result for your brand.
`summary.competitor_stats` counts how many answers name each competitor or cite
a page with its name in the address. This prints both:

```bash
node -e '
  const { summary } = require("./run.json");
  console.log(`Acme Outdoor: ${summary.mentioned_count} of ${summary.total_prompts} answers`);
  for (const [name, stats] of Object.entries(summary.competitor_stats ?? {})) {
    console.log(`${name}: ${stats.total_mentions} of ${summary.total_prompts} answers`);
  }
'
```

Add `grok` and `gemini` to `--platform` if your engine has their provider keys.

## Find out what a page is missing

Look at the text that Sleepwalker reads on the page, then score it:

```bash
sleepwalker page serialize https://www.example.com/jackets
sleepwalker ci score https://www.example.com/jackets
```

`ci score` prints an overall score, the type of the page and the most important
recommendations. It does not store the result. For a report that you can read
again later, create a run:

```bash
sleepwalker ci run https://www.example.com/jackets --depth full --watch
```

The serialized text is also a clean input for your own model or pipeline.

## Watch a page and get an email

Save a test that scores the page every day, and set the score below which you
want an email:

```bash
sleepwalker tests create \
  --type content_intelligence \
  --name "Jackets page" \
  --url https://www.example.com/jackets \
  --schedule daily \
  --alert-threshold 60
```

Each run uses 3 credits.
[Saved tests](../workflows/saved-tests.md#get-alerts-by-email) explains the
email settings and how to stop the schedule.

## Fail a build when the mention rate drops

This GitHub Actions workflow checks the brand every Monday and fails when fewer
than half of the answers mention it.

The runner must reach your engine, so the engine needs a
[public HTTPS address](../self-hosting/security.md#https). Store that address and
an API key as repository secrets with the names `SLEEPWALKER_API_BASE_URL` and
`SLEEPWALKER_API_KEY`.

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

      - name: Run the check
        env:
          SLEEPWALKER_API_BASE_URL: ${{ secrets.SLEEPWALKER_API_BASE_URL }}
          SLEEPWALKER_API_KEY: ${{ secrets.SLEEPWALKER_API_KEY }}
        run: |
          npx -y @sleepwalkerai/cli visibility run https://www.example.com \
            --brand "Acme Outdoor" \
            --prompt "What are the best waterproof hiking jackets?" \
            --prompt "Which outdoor brands make durable tents?" \
            --platform perplexity,openai \
            --watch --json > run.json

      - name: Compare with the threshold
        run: |
          node -e '
            const { status, summary } = require("./run.json");
            const rate = summary?.mention_rate;
            if (!summary?.total_prompts) {
              console.error(`No answers to count. The run ended as ${status}.`);
              process.exit(1);
            }
            console.log(`mention rate: ${rate}%`);
            process.exit(rate < 50 ? 1 : 0);
          '
```

`--watch --json` prints the finished run as the API returns it.
[Get visibility run](../api/visibility/get-run.md#summary-fields) explains the
fields of `summary`.

## Call the API from your own code

The repository has a small client without dependencies for two languages. It
handles authentication, errors, polling and lists with several pages:

- [JavaScript client](https://github.com/followanton/sleepwalker/blob/main/examples/api/javascript/client.mjs)
- [Python client](https://github.com/followanton/sleepwalker/blob/main/examples/api/python/client.py)

Both read `SLEEPWALKER_API_KEY` and `SLEEPWALKER_API_BASE_URL`. This Python
example prints the mention rate of every run of a saved AI Visibility test:

```python title="Python"
from client import SleepwalkerClient

sleepwalker = SleepwalkerClient()
test_id = "11111111-1111-1111-1111-111111111111"

for run in sleepwalker.paginate(f"/v1/tests/{test_id}/runs"):
    print(run["created_at"], run["status"], run.get("mention_rate"))
```
