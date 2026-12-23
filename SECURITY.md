# Security policy

## Report a vulnerability

Please do not report security problems in public issues, discussions or pull
requests.

Report them privately through GitHub instead: open the
[Security tab](https://github.com/followanton/sleepwalker/security) of this
repository and choose **Report a vulnerability**, or go straight to the
[private report form](https://github.com/followanton/sleepwalker/security/advisories/new).
Only you and the maintainers of this repository can see the report.

A good report includes:

- the affected component and version (release tag or commit);
- what an attacker can do, and what they need first (for example an API key, an
  MCP token or network access to an internal port);
- steps or a small proof of concept that reproduce the problem;
- any fix or mitigation you have in mind.

Please test only against an instance you run yourself, never against other
people's deployments, and do not access data that is not yours.

## What happens next

Sleepwalker is maintained when time allows, so these are goals rather than
promises:

- a first reply within 7 days;
- a fix or a mitigation plan for confirmed problems, prioritized by severity;
- a GitHub security advisory for confirmed problems once a fix is available,
  crediting you if you want.

Please keep the details private until a fix is released or we agree on a date.

## Supported versions

Security fixes go into the latest release of the self-hosted app and the
latest version of `@sleepwalkerai/cli`. Please update before you report, if
you can.

## Scope

In scope: the code in this repository, including the engine API, worker,
scheduler endpoint, MCP server, local mode, admin command, database schema, the
CLI, the Dockerfile and the Docker Compose setup.

Out of scope:

- vulnerabilities in third-party services and dependencies themselves, such as
  the AI providers or the host of your database (report those to their owners; a
  problem in how Sleepwalker uses them is in scope);
- problems that need a misconfigured deployment, such as a leaked API key or
  ports opened to the internet against the docs;
- findings from automated scanners without a shown impact;
- denial of service through sheer request volume.

## Running Sleepwalker safely

The [security guide](apps/docs/src/content/docs/self-hosting/security.md)
explains how to protect a self-hosted instance. In short:

- keep your AI provider keys and the address of your database on the server,
  never in git;
- use the setup script, or `openssl rand -hex 32`, for every shared secret; the
  services refuse to start with short or placeholder secrets;
- serve the engine and the MCP server over HTTPS when anyone else can reach
  them, and keep the database and the internal routes private;
- give every person and program an API key or MCP token of its own, read-only
  when that is enough, and revoke it when it is no longer needed: whoever has
  one can use your AI provider keys;
- set a credit balance you can afford to lose and leave credit enforcement on,
  which it is by default, and set limits in the dashboards of your providers.
