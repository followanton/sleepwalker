# Support

Sleepwalker is maintained when time allows. There is no paid support and no
guaranteed response time, but questions and reports are read.

## Where to go

| You want to | Use |
|---|---|
| Ask how to set up or use Sleepwalker | [GitHub Discussions](https://github.com/followanton/sleepwalker/discussions) |
| Report a bug | [A new issue](https://github.com/followanton/sleepwalker/issues/new/choose) with the bug report form |
| Suggest a feature | [A new issue](https://github.com/followanton/sleepwalker/issues/new/choose) with the feature request form |
| Report a security problem | Private reporting, as described in [SECURITY.md](SECURITY.md) |

## Before you ask

- Read the [self-hosting guide](apps/docs/src/content/docs/self-hosting/index.md)
  and the [configuration reference](apps/docs/src/content/docs/self-hosting/configuration.md).
- Search the existing issues and discussions.
- Check the state of your instance:
  `docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py status`.
- Check the service logs:
  `docker compose -f deploy/compose/docker-compose.yml logs engine worker mcp`.

## A good question or bug report

- says which version you run (release tag or commit), how you run it, and which
  database you use;
- lists the steps that lead to the problem, and what you expected instead;
- includes the relevant log lines, with API keys, tokens and passwords removed.
