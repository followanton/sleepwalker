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
| `apps/engine` | FastAPI engine, worker, scheduler endpoint and MCP server (Python 3.12 or newer, with uv) |
| `apps/engine/tests/db` | Database tests on an embedded Postgres (Node.js 22.12 or newer, below 25) |
| `apps/console` | Vue console (Vite, Vitest) |
| `apps/docs` | Astro and Starlight docs site |
| `supabase` | Supabase settings, migrations and seed data |
| `deploy/compose` | Docker Compose file and settings template |
| `packages/cli` | `@sleepwalkerai/cli`, released to npm on its own schedule |
| `mcp` | MCP server guide, registry entry and generated tool catalog |
| `scripts` | Setup, catalog and CI helper scripts |
| `examples` | API and MCP examples |

## Set up and test each part

You need Python 3.12 or newer with [uv](https://docs.astral.sh/uv/),
Node.js 22.22 or newer (below 25), and, for the full stack, Docker and the
Supabase CLI 2.84 or newer. Every test suite runs offline:
no test may call an AI provider, a hosted Supabase project or any other
outside service.

### Engine

```bash
cd apps/engine
uv sync --frozen --all-extras
uv run --no-sync pytest -q
```

If you change dependencies in `pyproject.toml`, run `uv lock` and commit the
updated `uv.lock`. CI fails when the two disagree.

### Database

The database tests start an embedded Postgres, so they need no Docker:

```bash
cd apps/engine/tests/db
npm ci
npm test
```

Change the schema with a new migration (for example
`supabase migration new add_report_index`) instead of editing a released one,
and check it with `supabase db reset` on the local stack.

### Console

```bash
cd apps/console
npm ci
npx vitest run
npm run typecheck
npm run build
```

For the development server, create `apps/console/.env.local` as the
[configuration reference](apps/docs/src/content/docs/self-hosting/configuration.md#console)
describes, then run `npm run dev`.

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

### Images and the full stack

CI builds both images without pushing them. To build them locally:

```bash
docker build -f apps/engine/Dockerfile apps/engine
docker build -f apps/console/Dockerfile apps/console
```

To run everything together, follow the quickstart in the [README](README.md).

### Secret scan

CI scans the whole git history with a pinned [gitleaks](https://github.com/gitleaks/gitleaks).
To check your working tree before you push:

```bash
gitleaks dir . --redact
```

## Style

- Headings use sentence case: capitalize only the first word and proper nouns
  such as API, MCP, OAuth, AI Visibility and Content Intelligence.
- No em dashes anywhere, and no en dashes in prose. Use commas, colons or
  periods instead.
- Plain language, short sentences, no filler and no all-caps emphasis. This
  applies to docs, UI text, error messages and code comments.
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
