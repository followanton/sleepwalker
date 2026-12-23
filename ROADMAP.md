# Roadmap

Where Sleepwalker is heading as a self-hosted, open-source app. It is
maintained when time allows, so this list shows direction, not dates.

## Next

- The app image on the GitHub container registry, with a software bill of
  materials and build provenance.
- An MCP registry entry that points to that image.
- A published docs site.

## Soon

- Deployment templates for common hosting platforms.
- Higher-fidelity and multi-page OKF export (crawl and `okf validate`).

## Exploring

- A mode without the credit ledger, if self-hosters ask for it.
- Technical Monitoring.

## Shipped

- Version 0.2.0: MCP server, API and CLI only, without a web console, on any
  PostgreSQL 14 or newer.
- A setup command that creates the first account with its credits, an API key and
  an MCP token in one step.
- Saved tests that are created, changed and deleted through the API, the MCP
  server and the CLI.
- A CI job that follows the quickstart and tests the running app.
- A CLI default that points at a local engine: CLI 0.5.0 and newer talk to
  `http://localhost:8000`, so `SLEEPWALKER_API_BASE_URL` is only needed for an
  engine somewhere else.
- The full app is open source: engine, worker, scheduler, MCP server and docs,
  with a Docker Compose setup that runs on your own AI provider keys.
- Page content serialization as part of the open-source engine.
- Technical snapshot in every free, local `sleepwalker okf export`
  (`--technical` exports it alone).
- AI Visibility on any supported model: model choice per run, with a credit
  cost per model.
- Open Knowledge Format export: free, local `sleepwalker okf export`.

Have an idea? Open a feature request or start a discussion. See
[CONTRIBUTING.md](CONTRIBUTING.md).
