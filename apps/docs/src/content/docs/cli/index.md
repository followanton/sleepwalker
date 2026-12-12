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

The CLI needs Node.js 20 or newer.

## Point the CLI at your instance

With no setting, the CLI talks to `http://localhost:8000`, the engine address
of a default install. On the machine that runs the engine, you have nothing to
set.

For an engine on another machine, set its address. For a shell or a CI job:

```bash
export SLEEPWALKER_API_BASE_URL=https://engine.example.com
```

Or store it in the local CLI config:

```bash
sleepwalker config set api-base-url https://engine.example.com
sleepwalker config show
```

The environment variable wins over the stored value. `config show` prints the
address in use and where it comes from. Remove the stored value with
`sleepwalker config clear api-base-url`.

The CLI checks every address the same way, whether it comes from `config set`,
from the environment variable or from the config file:

- The address must start with `https://` or `http://`.
- Plain `http://` works only for `localhost` and loopback addresses, such as
  `127.0.0.1` and `[::1]`. Use `https://` for a remote engine, so the API key
  never crosses a network unencrypted.
- If the address breaks the rule, the CLI stops with an error and sends no
  request. `sleepwalker doctor` reports it as a failed check.

An address can include a path, for an engine served under a prefix such as
`https://example.com/sleepwalker`. The CLI adds `/v1/...` to it. The address
must not include a user name, password, query string or fragment, and the
CLI does not follow redirects, so requests and your API key only go to the
address you set.

Version 0.5.0 changed the default address to `http://localhost:8000`. An
address that an earlier version stored still wins over the default. To check
it, run `sleepwalker config show`. To remove it, run
`sleepwalker config clear api-base-url`.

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
| `SLEEPWALKER_API_BASE_URL` | Engine address. Defaults to `http://localhost:8000`. Plain `http://` works only for `localhost` and loopback addresses. |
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

List the models your instance offers, with their credits per probe:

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

Set the answer language and the market with `--language` and `--country`, for
example `--language de --country DE` for German answers focused on the German
market.

For retryable scripts, pass your own idempotency key:

```bash
sleepwalker visibility run https://www.example.com \
  --brand "Acme Outdoor" \
  --prompt "How is Acme Outdoor described?" \
  --platform perplexity \
  --idempotency-key acme-weekly-check-1
```

Read prompts from a file, one per line. A comma inside `--prompt` splits it
into several prompts, so use a file for prompts that contain commas:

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

`status` prints a summary of the run. Add `--json` to get the answers and
citations.

## Content Intelligence

Score a page directly:

```bash
sleepwalker ci score https://www.example.com --language de --country DE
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

`status` prints a summary of the run. Add `--json` to get the full result.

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
the engine, console, docs and examples. The CLI is MIT licensed, and the rest
of the repository is licensed under the AGPL-3.0.
