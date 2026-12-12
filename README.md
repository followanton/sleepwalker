<p align="center">
  <img src="assets/banner.svg" alt="Sleepwalker" width="100%">
</p>

<p align="center">
  <a href="https://github.com/followanton/sleepwalker/actions/workflows/ci.yml"><img src="https://github.com/followanton/sleepwalker/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/license-AGPL--3.0-22c55e?style=flat-square" alt="AGPL-3.0 license">
  <img src="https://img.shields.io/npm/v/@sleepwalkerai/cli?color=a78bfa&label=cli&style=flat-square" alt="CLI npm version">
</p>

<p align="center">
  <b>Self-hosted AI Visibility and Content Intelligence.</b><br>
  See how ChatGPT, Perplexity, Grok and Gemini mention and cite a brand, and find what your pages need for AI search.
</p>

Sleepwalker shows how AI assistants talk about a brand and what content needs
to change. It combines two workflows:

- **AI Visibility**: send prompts to ChatGPT, Perplexity, Grok and Gemini, and
  keep the full answers, citations, competitors and mention types.
- **Content Intelligence**: serialize public pages, discover what people ask
  about a topic, score content depth and freshness, and get recommendations.

You run Sleepwalker yourself and bring your own AI provider keys. There are two
ways to run it:

- **Local mode.** Your MCP client, such as Claude Code, Claude Desktop or
  Cursor, starts the Sleepwalker MCP server on your computer. There is no
  Docker, database or account, and the results stay in a file on your
  computer.
- **Full app.** Docker Compose and a Supabase database run the web console,
  the HTTP API, the MCP server and the worker. Use it from the console, the
  API, MCP clients and the CLI. A run an agent starts shows up in the console
  and in the API.

Sleepwalker is maintained when time allows. See [SUPPORT.md](SUPPORT.md) for
where to ask questions and report bugs.

<p align="center">
  <img src="assets/screenshots/dashboard.png" alt="The Sleepwalker console: tracked pages, mention rate over the last week and results per AI platform" width="100%">
</p>

## Features

- AI Visibility runs across ChatGPT (OpenAI), Perplexity, Grok (xAI) and
  Gemini, with a model choice per run and a queue that a worker processes in
  the background.
- Mention types (in the answer, in citations, exact URL, domain only), cited
  sources and competitor tracking.
- Content Intelligence: page serialization, trend discovery, content scoring
  and recommendations that recur across runs.
- Saved tests that run daily or weekly, with optional email alerts over SMTP.
- A credit ledger that meters usage per account and, by default, stops an
  account at its balance. Every new account gets a configurable grant, and
  there are no payments.
- API keys and MCP tokens with scopes, and an audit log of API key requests
  and MCP tool calls.
- An MCP server with 19 tools, bearer tokens and optional OAuth for hosted
  connectors.
- A local mode that runs the MCP server on your computer, with 15 of the tools
  and the results in a local SQLite file.
- The [`@sleepwalkerai/cli`](packages/cli/README.md) command-line client,
  including a free `okf export` that runs entirely on your machine.

## Screenshots

An AI Visibility test: the mention rate over the last runs, per platform, and
how the brand was mentioned.

<img src="assets/screenshots/visibility-test.png" alt="An AI Visibility test with the mention rate of the last five runs, platform filters and counts of mention types" width="100%">

One ChatGPT answer with its citations and the web searches ChatGPT ran before
it answered. Pages on the tracked site are highlighted.

<img src="assets/screenshots/visibility-answer.png" alt="A ChatGPT answer that names Acme Outdoor, with its citations and two web searches with their queries and pages" width="100%">

A Content Intelligence result for one page: content score, depth, freshness
and recommendations.

<img src="assets/screenshots/content-result.png" alt="A Content Intelligence result with the content score over five runs, depth and freshness ratings and recommendations" width="100%">

The screenshots use made-up example data.

## Architecture

The full app:

```text
browser ---> console (3000) ---> engine API (8000) ---> AI providers, public pages
   |                                 |  ^
   +---> Supabase Auth (54321)       |  +--- worker: runs queued probes and content runs
                                     |  +--- scheduler: calls the tick every 10 minutes
                                     |  +--- MCP server (8002) <--- MCP clients
                                     v
                           Supabase Postgres (54322)

CLI and API clients ---> engine API (8000), with an API key
```

Local mode runs only the MCP server:

```text
MCP client ---stdio---> sleepwalker_mcp.py ---> AI providers, public pages
                               |
                               v
                  ~/.sleepwalker/sleepwalker.db
```

| Part | Folder | What it is |
|---|---|---|
| Engine | [`apps/engine`](apps/engine) | FastAPI API, worker, scheduler endpoint and MCP server. Python 3.12 or newer, with uv |
| Console | [`apps/console`](apps/console) | Vue web app, served as static files |
| Docs | [`apps/docs`](apps/docs) | Astro and Starlight docs site |
| Database | [`supabase`](supabase) | Supabase settings, the schema migration and seed data |
| Deployment | [`deploy/compose`](deploy/compose) | Docker Compose file and settings template |
| CLI | [`packages/cli`](packages/cli) | `@sleepwalkerai/cli`, published to npm |
| MCP | [`mcp`](mcp) | MCP server guide, registry entry and tool catalog |
| Examples | [`examples`](examples) | API and MCP examples |

The engine, worker and MCP server share one image, and the console has its
own. The images are not published to a registry yet. Docker Compose builds
them on your machine and tags them `ghcr.io/followanton/sleepwalker-engine`
and `ghcr.io/followanton/sleepwalker-console`.

## Local mode quickstart

You need Git, [uv](https://docs.astral.sh/uv/getting-started/installation/)
and API keys for OpenAI and Perplexity. Local mode is tested on Apple silicon
Macs and Linux. On an Intel Mac, uv has to build one dependency from source,
which needs a Rust toolchain. Install the server once:

```bash
git clone https://github.com/followanton/sleepwalker.git
cd sleepwalker
uv --directory apps/engine sync --frozen
```

Then add it to your MCP client. With Claude Code, run this in the same folder:

```bash
claude mcp add sleepwalker --scope user \
  -e OPENAI_API_KEY=your-openai-key \
  -e PERPLEXITY_API_KEY=your-perplexity-key \
  -- uv --directory "$PWD/apps/engine" run sleepwalker_mcp.py
```

Ask your agent, for example: "Check whether ChatGPT and Perplexity mention Acme
Outdoor (https://www.example.com) when asked for the best waterproof hiking
jackets." For Claude Desktop, Cursor, the settings and the limits, see
[Local mode](apps/docs/src/content/docs/mcp/local.md).

## Full app quickstart

This quickstart runs everything on your own computer, for you alone. You need
Docker with Docker Compose v2, the
[Supabase CLI](https://supabase.com/docs/guides/local-development/cli/getting-started)
2.84 or newer, Git, openssl, and API keys for OpenAI and Perplexity. The setup
step is a bash script, so you need macOS, Linux or WSL. Run every command from
the root of the repository.

```bash
git clone https://github.com/followanton/sleepwalker.git
cd sleepwalker
supabase start                # start the local Supabase stack in Docker
supabase db reset             # create the schema and load the seed data
scripts/setup-local-env.sh    # write deploy/compose/.env with new secrets
```

The setup script reads the local Supabase URL and keys, generates the shared
secrets with `openssl rand -hex 32`, and never prints secret values. Next, add
your AI provider keys to `deploy/compose/.env`:

```bash
OPENAI_API_KEY=
PERPLEXITY_API_KEY=
```

Then start Sleepwalker:

```bash
docker compose -f deploy/compose/docker-compose.yml up --build
```

To check that the engine is up, run this in a second terminal:

```bash
curl -s http://localhost:8000/health
```

A running engine answers with JSON in which `status` is `healthy`.

Open http://localhost:3000 and create an account. Email confirmation is off
on the local stack, and any email Supabase sends lands in the mail catcher at
http://127.0.0.1:54324. Every new account gets 1,000,000 credits by default.

To also run the MCP server on port 8002, add the `mcp` profile:

```bash
docker compose -f deploy/compose/docker-compose.yml --profile mcp up --build
```

Sleepwalker's own ports (3000, 8000 and 8002) listen on `127.0.0.1` only. The
local Supabase stack is different: it uses published keys and passwords, and
the Supabase CLI 2.x makes its database, Studio, API and mail catcher
reachable from other machines on your network. Use it only on a network you
trust, or restrict it as the
[security guide](apps/docs/src/content/docs/self-hosting/security.md#the-local-supabase-stack)
explains. The engine also logs a security warning at startup while it accepts
tokens signed with the local stack's published JWT secret.

Do not put a reverse proxy in front of this setup to share it. For an instance
that other machines reach, use
[your own Supabase project](apps/docs/src/content/docs/self-hosting/supabase.md#your-own-supabase-project)
with its own keys, then add a reverse proxy with TLS as the security guide
explains.

## AI provider keys

| Key | Enables |
|---|---|
| `OPENAI_API_KEY` | ChatGPT in AI Visibility, prompt suggestions, Content Intelligence scoring |
| `PERPLEXITY_API_KEY` | Perplexity in AI Visibility, Content Intelligence trend discovery |
| `XAI_API_KEY` | Grok in AI Visibility (optional) |
| `GEMINI_API_KEY` | Gemini in AI Visibility (optional) |

OpenAI and Perplexity are the minimum useful set. In local mode, the keys go
in your MCP client's settings. The model catalog lists only the platforms whose
key is set. The providers bill you directly, so set
spending limits in their dashboards.

## Documentation

| Page | What it covers |
|---|---|
| [Local mode](apps/docs/src/content/docs/mcp/local.md) | The MCP server on your computer, without Docker or a database |
| [Self-hosting](apps/docs/src/content/docs/self-hosting/index.md) | What you run, the full quickstart, and running without Docker |
| [Configuration](apps/docs/src/content/docs/self-hosting/configuration.md) | Every environment variable, with defaults |
| [Supabase](apps/docs/src/content/docs/self-hosting/supabase.md) | The local stack or your own Supabase project, token checks, auth emails |
| [Security](apps/docs/src/content/docs/self-hosting/security.md) | Secrets, what to expose, HTTPS, sign-up and MCP OAuth |
| [Credits](apps/docs/src/content/docs/self-hosting/credits.md) | Credits as a usage meter, grants and top-ups |
| [First steps](apps/docs/src/content/docs/quickstart.md) | A first AI Visibility check, content score and API call |

The docs site lives in `apps/docs`. To read it locally, run `npm ci` and
`npm run dev` in that folder, then open http://localhost:4321.

## Use it

**Console.** Run checks, read reports, manage saved tests, and create API keys
and MCP tokens at http://localhost:3000.

**API.** Create an API key on the API page of the console, then call the engine:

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

The response contains a `run_id`. Use it to read the run. Repeat the request
until `status` is no longer `queued` or `running`:

```bash
curl -s "http://localhost:8000/v1/visibility/runs/<run_id>?include_results=true" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

**MCP.** For local mode, see the
[local mode quickstart](#local-mode-quickstart). In the full app, start the
`mcp` profile, create a bearer token on the MCP page of the console, and
connect your client to `http://localhost:8002/mcp`. Hosted
connectors that use OAuth need a public HTTPS address. See the
[MCP server guide](mcp/README.md).

**CLI.** CLI 0.5.0 or newer talks to `http://localhost:8000` by default. The
`export` line below makes older versions do the same. The CLI uses the same API
key:

```bash
npm install -g @sleepwalkerai/cli
export SLEEPWALKER_API_BASE_URL=http://localhost:8000
sleepwalker doctor
sleepwalker visibility run https://www.example.com \
  --brand "Acme Outdoor" \
  --prompt "What are the best waterproof hiking jackets?" \
  --platform openai,perplexity \
  --watch
```

For an engine somewhere else, set `SLEEPWALKER_API_BASE_URL` to its address.
The CLI accepts plain `http://` only for `localhost` and loopback addresses,
so use `https://` for a remote engine. See the
[CLI README](packages/cli/README.md) for every command.

### Free page export

`okf export` needs no engine, account or key. It fetches one public page and
writes an [Open Knowledge Format](https://github.com/GoogleCloudPlatform/knowledge-catalog/tree/main/okf)
bundle: the page content as clean markdown, plus a technical snapshot of what
AI crawlers see (meta tags, structured data, headers, redirects and robots
directives, exactly as served).

```bash
npx -y @sleepwalkerai/cli okf export https://www.example.com
```

## Contributing

Bug reports, fixes and docs improvements are welcome.
[CONTRIBUTING.md](CONTRIBUTING.md) explains the setup and tests for each app
and the commit rules. Please follow the [code of conduct](CODE_OF_CONDUCT.md).
Report security problems privately as described in [SECURITY.md](SECURITY.md).

Plans and history: [ROADMAP.md](ROADMAP.md) and [CHANGELOG.md](CHANGELOG.md).

## License

The app is released under the
[GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0-only). If you run a
modified version for other people over a network, you must offer them its
source code. The CLI in [`packages/cli`](packages/cli) is released under the
[MIT license](packages/cli/LICENSE). Release 0.1.0 and earlier stay available
under the MIT license.

The licenses do not cover the Sleepwalker name and logo: forks and hosted
offerings should use their own name and logo. AI provider names identify the platforms Sleepwalker
works with and belong to their owners. See [NOTICE.md](NOTICE.md) for the
trademark note and third-party notices.
