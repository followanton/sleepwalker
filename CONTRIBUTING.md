# Contributing

Thanks for helping with Sleepwalker. Bug reports, fixes, tests and docs
improvements are all welcome. The project is maintained when time allows, so
reviews can take a while.

For anything bigger than a small fix, open an issue or a discussion first, so
we can agree on the approach before you write the code. Report security
problems privately as described in [SECURITY.md](SECURITY.md), not in issues
or pull requests.

## Repository map

| Folder | What it holds |
|---|---|
| `apps/engine` | FastAPI engine, worker, scheduler endpoint, MCP server and the admin command `manage.py` (Python 3.12 or newer, with uv) |
| `apps/engine/migrations` | The database schema as numbered SQL files |
| `apps/engine/tests/db` | Tests of the database functions on an embedded PostgreSQL (Node.js) |
| `apps/docs` | Astro and Starlight docs site |
| `deploy/compose` | Docker Compose file and settings template |
| `e2e` | Tests of the full app over HTTP, MCP and the CLI |
| `packages/cli` | `@sleepwalkerai/cli`, released to npm on its own schedule |
| `mcp` | MCP server guide, registry entry and generated tool catalog |
| `scripts` | Setup, catalog and CI helper scripts |
| `examples` | API and MCP examples |

## Set up and test each part

You need Python 3.12 or newer with [uv](https://docs.astral.sh/uv/),
Node.js 22.23.4 or newer (below 25), and, for the full app, Docker with
Compose 2.20.2 or newer. Only the end-to-end tests may use the network: the
free part reads one public web page, and the paid part calls AI providers.

### Engine

```bash
cd apps/engine
uv sync --frozen --all-extras
uv run --no-sync pytest -q
```

If you change dependencies in `pyproject.toml`, run `uv lock` and commit the
updated `uv.lock`. CI fails when the two disagree.

### Database

Some engine tests need a PostgreSQL server and are skipped without one. Give
them the address of a server whose role may create databases, for example a
throwaway container. They work in databases of their own and drop them
afterwards:

```bash
docker run --rm -d --name sleepwalker-test-db -p 127.0.0.1:54329:5432 \
  -e POSTGRES_PASSWORD=test postgres:17-alpine
cd apps/engine
TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:54329/postgres \
  uv run --no-sync pytest -q
```

The tests of the database functions bring their own PostgreSQL:

```bash
cd apps/engine/tests/db
npm ci
npm test
```

Change the schema with a new file in `apps/engine/migrations`, numbered after
the last one, for example `0002_report_index.sql`. Never edit a released one:
existing databases have already run it.

### Docs

```bash
cd apps/docs
npm ci
npm run build
```

Use `npm run dev` for a live preview at http://localhost:4321.

### CLI

```bash
cd packages/cli
npm ci
npm test
npm run smoke
npm pack --dry-run
```

### MCP tool catalog

When you add, rename or remove an MCP tool, update the list in
`scripts/generate-mcp-tools.mjs` and regenerate the catalog:

```bash
node scripts/generate-mcp-tools.mjs
node scripts/generate-mcp-tools.mjs --check
```

The engine tests fail when `mcp/tools.json` and the server's tools disagree.

### The full app

Start the app with the quickstart in the [README](README.md). The
end-to-end tests then use it over HTTP, MCP and the CLI. The part that calls
no AI provider costs nothing and also runs in CI. [e2e/README.md](e2e/README.md)
explains how to run both parts.

### Secret scan

CI scans the whole git history with a pinned [gitleaks](https://github.com/gitleaks/gitleaks).
To check your commits before you push:

```bash
gitleaks git --config .gitleaks.toml --redact --verbose .
```

## Style

- Headings use sentence case: capitalize only the first word and proper nouns
  such as API, MCP, OAuth, AI Visibility and Content Intelligence.
- No em dashes anywhere, and no en dashes in prose. Use commas, colons or
  periods instead.
- Plain language, short sentences, no filler and no all-caps emphasis. This
  applies to docs, CLI output, error messages and code comments.
- Example data uses fictional brands such as Acme Outdoor and reserved domains
  such as `example.com` or `example.test`.
- Never commit secrets, tokens, `.env` files with values, personal file paths,
  or real customer names, emails or IDs.
- Keep changes focused. Do not reformat code you are not otherwise changing.
- Every security fix comes with a test.

## Commits and pull requests

- Commit with your GitHub noreply email address. GitHub explains how in
  [Setting your commit email address](https://docs.github.com/en/account-and-profile/setting-up-and-managing-your-personal-account-on-github/managing-email-preferences/setting-your-commit-email-address).
- Write plain commit messages in sentence case, without em dashes.
- Do not add `Co-authored-by` or `Signed-off-by` trailers, including the ones
  some AI coding tools add by default.
- Check your branch before you push:

  ```bash
  scripts/check-commits.sh origin/main..HEAD
  ```

- Open the pull request against `main` and fill in the template. CI runs the
  jobs for the areas you changed; the **CI result** check must pass.
- Pull requests are squash-merged.

Dependencies are updated by the maintainer in their own commits. The
repository uses GitHub's security alerts and has no automatic update pull
requests. If an alert or a release needs an update sooner, open an issue.

## License

There is no contributor license agreement and no sign-off requirement. When you
submit a contribution, you agree that it is licensed under the license of
the part you change, as the GitHub terms of service describe: the
[AGPL-3.0-only](LICENSE) for the app, and the [MIT license](packages/cli/LICENSE)
for the CLI in `packages/cli`. Only submit work that you have the right to license this way.
