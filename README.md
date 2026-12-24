<p align="center">
  <img src="assets/banner.svg" alt="Sleepwalker" width="100%">
</p>

<p align="center">
  <a href="https://github.com/followanton/sleepwalker/actions/workflows/ci.yml"><img src="https://github.com/followanton/sleepwalker/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/license-AGPL--3.0-22c55e?style=flat-square" alt="AGPL-3.0 license">
  <img src="https://img.shields.io/npm/v/@sleepwalkerai/cli?color=a78bfa&label=cli&style=flat-square" alt="CLI npm version">
</p>

<p align="center">
  <b>Self-hosted AI Visibility and Content Intelligence for agents and scripts.</b><br>
  See how ChatGPT, Perplexity, Grok and Gemini mention and cite a brand, and find what your pages need for AI search.
</p>

Sleepwalker shows how AI assistants talk about a brand and what content needs
to change. It combines two workflows:

- **AI Visibility**: send prompts to ChatGPT, Perplexity, Grok and Gemini, and
  keep the full answers, citations, competitors and mention types.
- **Content Intelligence**: serialize public pages, discover what people ask
  about a topic, score content depth and freshness, and get recommendations.

AI Visibility asks the AI models through the official API of each company, with
web search turned on. The ChatGPT, Perplexity, Grok and Gemini apps can answer
the same question differently.

You run Sleepwalker yourself, with your own AI provider keys, and use it from an
MCP client, over HTTP or on the command line. It has no web interface. There
are two ways to run it:

- **Local mode.** Your MCP client, such as Claude Code, Claude Desktop or
  Cursor, starts the Sleepwalker MCP server on your computer. There is no
  Docker, database or account, and the results stay in a file on your
  computer.
- **Full app.** Docker Compose runs the MCP server, the HTTP API and a worker on
  your computer or your server. It adds tests that run every day or week, email
  alerts, the CLI, and access for other people and programs. The database comes
  with it, or you use your own: Supabase or any other PostgreSQL 14 or newer. A
  run an agent starts shows up in the API and the CLI too.

Sleepwalker is maintained when time allows. See [SUPPORT.md](SUPPORT.md) for
where to ask questions and report bugs.

<p align="center">
  <img src="assets/terminal.svg" alt="A terminal: the sleepwalker visibility run command asks Perplexity, ChatGPT and Grok about a brand and prints the result" width="100%">
</p>

## Features

- AI Visibility runs across ChatGPT (OpenAI), Perplexity, Grok (xAI) and
  Gemini, with a model choice per run and a queue that a worker processes in
  the background.
- Mention types (in the answer, in citations, exact URL, domain only), cited
  sources, competitors, and the web searches the platform reported. For Gemini,
  recording the searches is off by default.
- Content Intelligence: page serialization, trend discovery, content scoring
  and recommendations that recur across runs.
- Saved tests that run daily or weekly. Create, change and delete them from an
  MCP client, the API or the CLI. Optional email alerts tell you when a mention
  rate falls or a content score is below your limit.
- An MCP server with 22 tools, bearer tokens and optional OAuth for hosted
  connectors.
- A local mode that runs the MCP server on your computer, with 15 of the tools
  and the results in a local SQLite file.
- A credit balance per account that works as a spending limit: work the balance
  cannot cover is refused. There are no payments.
- One admin command for accounts, API keys, MCP tokens and credits, scopes for
  keys and tokens, and an audit log of API requests and MCP tool calls.
- The [`@sleepwalkerai/cli`](packages/cli/README.md) command-line client,
  including a free `okf export` that runs entirely on your machine.

## Architecture

The full app:

```text
MCP clients ------> MCP server (8002) ---+
                                         v
CLI and API clients -------------> engine API (8000) ---> AI providers, public pages
                                      |  ^
                                      |  +--- worker: runs queued probes and content runs
                                      |  +--- scheduler: calls the tick every 10 minutes
                                      v
                                  PostgreSQL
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
| Engine | [`apps/engine`](apps/engine) | FastAPI API, worker, scheduler endpoint, MCP server, database schema and admin command. Python 3.12 or newer, with uv |
| Deployment | [`deploy/compose`](deploy/compose) | Docker Compose file and settings template |
| CLI | [`packages/cli`](packages/cli) | `@sleepwalkerai/cli`, published to npm |
| MCP | [`mcp`](mcp) | MCP server guide, registry entry and tool catalog |
| Docs | [`apps/docs`](apps/docs) | Astro and Starlight docs site |
| Examples | [`examples`](examples) | API and MCP examples |
| End-to-end tests | [`e2e`](e2e) | Tests that run local mode and the full app the way people use them |

The engine, worker and MCP server share one image. It is not published to a
registry yet: Docker Compose builds it on your machine and tags it
`ghcr.io/followanton/sleepwalker-engine`.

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

This quickstart runs everything on your own computer. You need Docker with
Docker Compose 2.20.2 or newer and the Buildx plugin (Docker Desktop has both),
Git, openssl, and API keys for OpenAI and Perplexity. The setup step is a bash
script, so you need macOS, Linux or WSL. This setup is tested on Linux, with
Intel and ARM processors, but not yet with Docker Desktop on a Mac or in WSL. Run
every command from the root of the repository.

Get the code and create the settings file. The script writes
`deploy/compose/.env` with a new database password and new shared secrets, and
never prints them:

```bash
git clone https://github.com/followanton/sleepwalker.git
cd sleepwalker
scripts/setup-local-env.sh
```

Add your AI provider keys to `deploy/compose/.env`:

```bash
OPENAI_API_KEY=
PERPLEXITY_API_KEY=
```

Start Sleepwalker. The first start builds the image, which takes a few minutes:

```bash
docker compose -f deploy/compose/docker-compose.yml up -d --build --wait
```

If a service cannot start, the command ends with an error after about two
minutes. `docker compose -f deploy/compose/docker-compose.yml logs engine` then
shows the reason.

Create your account:

```bash
docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py setup
```

This prints an MCP token, an API key and the command that connects Claude Code.
Copy the token and the key: they are not shown again. The API is now at
http://localhost:8000 and the MCP server at http://localhost:8002/mcp. Go on
with [Use it](#use-it).

Both ports listen on `127.0.0.1` only, and the database has no open port. When
other machines should reach your instance, put a reverse proxy with TLS in
front of it, as the
[security guide](apps/docs/src/content/docs/self-hosting/security.md) explains.

### Choose your database

The stack starts its own PostgreSQL server and keeps the data in a Docker
volume. To use another database instead, such as Supabase or a PostgreSQL server
you already run, change two lines in `deploy/compose/.env` before the first
start:

```bash
COMPOSE_PROFILES=
DATABASE_URL=postgresql://user:password@host:5432/database
```

Sleepwalker needs PostgreSQL 14 or newer. It creates its tables when it starts,
in a schema of its own named `sleepwalker`. The
[database guide](apps/docs/src/content/docs/self-hosting/database.md) covers
databases on the same machine, backups, encryption and connection poolers.

### Set a spending limit

Your AI providers bill you for every run. In Sleepwalker every action has a
price in credits, and an account cannot spend more than its balance. The account
from `setup` starts with 1,000,000 credits, which is practically no limit. Add
`--credits 500` to the setup command to start with a small balance, and add more
later with `credits add 500` in place of `setup`.
[Credits](apps/docs/src/content/docs/self-hosting/credits.md) lists the prices.
Set limits in the dashboards of your providers as well.

### Update

Back up your database, then get the new version and start it. The engine updates
the database when it starts:

```bash
git pull
docker compose -f deploy/compose/docker-compose.yml up -d --build --wait
```

Version 0.1.0 used Supabase and had a web console. See
[Moving from 0.1.0](apps/docs/src/content/docs/self-hosting/database.md#moving-from-010).

## AI provider keys

| Key | Enables |
|---|---|
| `OPENAI_API_KEY` | ChatGPT in AI Visibility, prompt suggestions, Content Intelligence scoring |
| `PERPLEXITY_API_KEY` | Perplexity in AI Visibility, Content Intelligence trend discovery |
| `XAI_API_KEY` | Grok in AI Visibility (optional) |
| `GEMINI_API_KEY` | Gemini in AI Visibility (optional) |

OpenAI and Perplexity are the minimum useful set. In local mode, the keys go
in your MCP client's settings. The model catalog lists only the platforms whose
key is set.

## Documentation

| Page | What it covers |
|---|---|
| [Local mode](apps/docs/src/content/docs/mcp/local.md) | The MCP server on your computer, without Docker or a database |
| [Self-hosting](apps/docs/src/content/docs/self-hosting/index.md) | What you run, the full quickstart, and running without Docker |
| [Configuration](apps/docs/src/content/docs/self-hosting/configuration.md) | Every environment variable, with defaults |
| [Database](apps/docs/src/content/docs/self-hosting/database.md) | The database of the stack or your own, backups and updates |
| [Administration](apps/docs/src/content/docs/self-hosting/administration.md) | Accounts, API keys, MCP tokens and credits with one command |
| [Security](apps/docs/src/content/docs/self-hosting/security.md) | Secrets, what to expose, HTTPS, keys and tokens, and MCP OAuth |
| [Credits](apps/docs/src/content/docs/self-hosting/credits.md) | Credits as a spending limit, prices and top-ups |
| [First steps](apps/docs/src/content/docs/quickstart.md) | A first AI Visibility check, content score and API call |

The docs site lives in `apps/docs`. To read it locally, you need Node.js 22.23.4
or newer, below 25. Run `npm ci` and `npm run dev` in that folder, then open
http://localhost:4321.

## Use it

**MCP.** The setup command prints this line with your token in it. Other MCP
clients take the same address and header:

```bash
claude mcp add --transport http sleepwalker http://localhost:8002/mcp \
  --header "Authorization: Bearer sw_mcp_live_..."
```

Then ask your agent, for example: "Check every week whether ChatGPT and
Perplexity mention Acme Outdoor (https://www.example.com) when asked for the best
waterproof hiking jackets." Hosted connectors, such as Claude on the web or
ChatGPT, need a public HTTPS address and OAuth. See the
[MCP server guide](mcp/README.md).

**API.** Use the API key from the setup command:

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

**CLI.** The CLI needs Node.js 20 or newer and talks to `http://localhost:8000`
by default. `login` asks for the API key from the setup command and checks the
connection:

```bash
npm install -g @sleepwalkerai/cli
sleepwalker login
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
