---
title: CLI
description: Run Sleepwalker from the terminal, scripts and CI jobs against your own instance, and export pages to OKF bundles locally.
---

The Sleepwalker CLI is a command-line client for the Sleepwalker API. It sends
requests to your engine, polls when needed and prints readable or JSON output.
Runs it creates show up in the console like any other run.

One command needs no engine at all: [`okf export`](#okf-export) runs entirely
on your machine.

The package is `@sleepwalkerai/cli`. Its source lives in `packages/cli` in the
repository.

## Install

```bash
npm install -g @sleepwalkerai/cli
```

Or run one command without installing:

```bash
npx -y @sleepwalkerai/cli doctor
```

The CLI needs Node.js 18.17 or newer.

## Point the CLI at your instance

Set the API base URL to your engine. The CLI's built-in default is the former
hosted API, which no longer runs, so always set it.

For a shell or a CI job:

```bash
export SLEEPWALKER_API_BASE_URL=http://localhost:8000
```

Or store it in the local CLI config:

```bash
sleepwalker config set api-base-url http://localhost:8000
sleepwalker config show
```

`config set` only accepts `http://` for `localhost` and loopback addresses. Use
`https://` for a remote engine. The environment variable wins over the stored
value. Remove the stored value with `sleepwalker config clear api-base-url`.

Some help texts inside the CLI still mention the former hosted service. Your
console takes its place.

## Authentication

The CLI uses API keys. Create one on the **API** screen of your console, then
choose one of two setups.

For CI jobs or short-lived shells:

```bash
export SLEEPWALKER_API_KEY=sw_api_live_...   # your key
sleepwalker doctor
```

For your own machine:

```bash
sleepwalker auth key set sw_api_live_...   # your key
sleepwalker doctor
```

The stored key goes into the local CLI config file. The CLI masks it in its
output. Never commit it.

## Environment variables

| Variable | Purpose |
|---|---|
| `SLEEPWALKER_API_BASE_URL` | Engine address, for example `http://localhost:8000`. |
| `SLEEPWALKER_API_KEY` | API key for authenticated requests. |
| `SLEEPWALKER_CONFIG_DIR` | Local config directory. Defaults to `~/.sleepwalker`. Useful for tests and isolated environments. |
| `NO_COLOR` | Turn off ANSI colors. |
| `FORCE_COLOR` | Force ANSI colors in non-interactive terminals. |

## Setup check

```bash
sleepwalker init      # guided setup checklist
sleepwalker doctor    # check the address, the key, the connection and credits
sleepwalker menu      # interactive command picker
```

`doctor` checks the API key source, the API base URL, authenticated access to
your engine and, when it can reach the engine, your available and used credits.
Use `sleepwalker doctor --json` in automation.

## Read commands

Read commands do not use credits.

```bash
sleepwalker credits
sleepwalker usage
sleepwalker activity list --limit 10
sleepwalker tests list --type ai_citations
sleepwalker reports by-url https://www.example.com
```

More patterns:

```bash
sleepwalker reports by-url https://www.example.com --type content_intelligence --days 30
sleepwalker activity list --kind all --limit 20 --json
```

## Page serialization

Use page serialization when a script or agent needs the normalized content
view of a URL.

```bash
sleepwalker page serialize https://www.example.com
```

Limit the response size:

```bash
sleepwalker page serialize https://www.example.com --max-chars 4000 --offset 0
```

## AI Visibility

Suggest prompts:

```bash
sleepwalker visibility suggest-prompts https://www.example.com --brand "Acme Outdoor"
```

List the models your instance offers, with their credit prices:

```bash
sleepwalker visibility models
```

Create a run:

```bash
sleepwalker visibility run https://www.example.com \
  --brand "Acme Outdoor" \
  --prompt "What are the best waterproof hiking jackets?" \
  --platform perplexity \
  --platform openai \
  --watch
```

Pick a model with `--model`. It takes a model ID from `visibility models` or
one of the keywords `latest`, `prior` and `default`. With several platforms,
scope each value, for example `--model openai=latest`.

Set the language and market of the prompts with `--language` and `--country`,
for example `--language et --country EE` for Estonian prompts in Estonia.

For retryable scripts, pass your own idempotency key:

```bash
sleepwalker visibility run https://www.example.com \
  --brand "Acme Outdoor" \
  --prompt "How is Acme Outdoor described?" \
  --platform perplexity \
  --idempotency-key acme-weekly-check-1
```

Read prompts from a file, one per line:

```bash
sleepwalker visibility run https://www.example.com \
  --brand "Acme Outdoor" \
  --prompt-file prompts.txt \
  --platform perplexity,openai
```

Check the status later, and list recent runs:

```bash
sleepwalker visibility status <run_id> --results
sleepwalker visibility list --limit 20
```

## Content Intelligence

Score a page directly:

```bash
sleepwalker ci score https://www.example.com --language et --country EE
```

Create a saved Content Intelligence run:

```bash
sleepwalker ci run https://www.example.com --depth full --watch
```

For retryable scripts:

```bash
sleepwalker ci run https://www.example.com \
  --depth full \
  --idempotency-key acme-homepage-1
```

Check the status later, and list recent runs:

```bash
sleepwalker ci status <run_id> --result
sleepwalker ci list --limit 20
```

## Watch mode

`--watch` polls until the run reaches a terminal state. By default it stops
after 15 minutes. Change that with `--max-wait-seconds`:

```bash
sleepwalker visibility run https://www.example.com \
  --brand "Acme Outdoor" \
  --prompt "How is Acme Outdoor described?" \
  --platform perplexity \
  --watch \
  --max-wait-seconds 1800
```

If the wait limit is reached, the CLI exits with a non-zero code and tells you
which status command to run later. With `--json`, the timeout response stays
machine readable.

## JSON output

Add `--json` when another tool parses the output:

```bash
sleepwalker ci run https://www.example.com --depth full --json
```

Human output is made for reading in a terminal. JSON output is the raw API
response.

## Credits

The CLI uses the API, so:

- read commands are free;
- actions use the same credits as the API, MCP and the console;
- work that cannot complete follows the same release rules as the API;
- saved AI Visibility and Content Intelligence runs appear in the console.

See [Credits](../self-hosting/credits.md).

## OKF export

`sleepwalker okf export <url>` turns a web page into an
[Open Knowledge Format](https://github.com/GoogleCloudPlatform/knowledge-catalog/tree/main/okf)
bundle: a small folder of agent-ready Markdown (`index.md`, `log.md`, a content
concept and a technical snapshot concept) that any AI agent can read.

It runs entirely on your machine. It fetches the URL and extracts the content
locally, so it needs no engine, no account and no API key, and it uses no
credits.

```bash
sleepwalker okf export https://www.example.com
sleepwalker okf export https://www.example.com --content
sleepwalker okf export https://www.example.com --technical
sleepwalker okf export https://www.example.com --out ./my-bundle --force
sleepwalker okf export https://www.example.com --json
```

| Flag | Meaning |
| --- | --- |
| `--content` | Only the content concept. |
| `--technical` | Only the technical snapshot concept. |
| `--out <dir>` | Output folder. Defaults to `./<host>-okf`. |
| `--force` | Overwrite a folder that is not empty. |
| `--json` | Print a machine-readable summary of what was written. |

Put flags after the URL. The export removes control characters, ANSI escapes
and bidirectional overrides from hostile page content. Fetches time out after
30 seconds, and oversized pages are cut short with a note in `log.md`. Fetches
identify themselves with the user agent
`SleepwalkerCLI-OKF/<cli version> (+https://github.com/followanton/sleepwalker)`.

### The technical snapshot

Most AI crawlers do not run JavaScript. The technical snapshot records what
they see: a concept file (`<page>-technical.md`) that reconstructs the
technical layer of the page as served. It is part of every export by default.
`--technical` exports it alone, and `--content` leaves it out.

It records, in document order and with duplicates kept:

- the redirect chain, with the status of each hop and a flag for any downgrade
  from `https` to `http`, and the size of the fetched HTML;
- selected HTTP headers: content type, `X-Robots-Tag`, security, cache and
  server headers;
- the `lang` and `dir` attributes of `<html>`, meta tags, title tags,
  canonical links, `<base href>`, icon links and feed links;
- headings, hreflang alternates, Open Graph, Twitter and article tags;
- script tags in the head, plus every JSON-LD block on the page, parsed and
  written out again (invalid JSON is flagged with an excerpt);
- a summary of microdata and RDFa, links and images;
- the robots directives of the page and the response: meta robots and
  `X-Robots-Tag`.

Everything comes from the one page fetch: the snapshot makes no other
requests. Oversized sections are capped with counts, and every cap is recorded
in `log.md`.

## Source code

The CLI source is in `packages/cli` of the
[Sleepwalker repository](https://github.com/followanton/sleepwalker), next to
the engine, console, docs and examples. It is MIT licensed.
