# Notices

## License

Copyright (c) 2026 Sleepwalker AI.

The code and documentation in this repository are released under the GNU
Affero General Public License version 3 only (AGPL-3.0-only), in
[LICENSE](LICENSE), except the CLI in [packages/cli](packages/cli). The CLI is
released under the MIT license in [packages/cli/LICENSE](packages/cli/LICENSE),
and the npm package `@sleepwalkerai/cli` ships that license.

Release 0.1.0 and everything published before it were released under the MIT
license and stay available under it.

## Trademark

The licenses cover the code and the docs. They do not license the
Sleepwalker name or logo, such as the marks in [assets/brand](assets/brand) and
the favicons of the console and the docs site.

If you publish a fork or run Sleepwalker as a service for other people, use
your own name and logo, so nobody mistakes your version for this project.
Saying that your version is based on Sleepwalker, with a link to this
repository, is fine.

## AI provider names and logos

OpenAI, ChatGPT, Perplexity, xAI, Grok, Google, Gemini, Anthropic, Claude and
the Model Context Protocol are names of their respective owners, and so are
their logos. Sleepwalker uses them only to identify the platforms and clients
it works with. It is not affiliated with or endorsed by any of them.

## Third-party software

Sleepwalker depends on open-source packages, each under its own license. The
lockfiles list them: `apps/engine/uv.lock`, `apps/console/package-lock.json`,
`apps/docs/package-lock.json` and `apps/engine/tests/db/package-lock.json`.
Container images built from this repository include these packages and the
software of their base images, under their own licenses.

A few of them need a specific note:

- **jstyleson.** `apps/engine/vendor/jstyleson-0.0.2-py3-none-any.whl` is a
  wheel built from the unmodified jstyleson 0.0.2 release. It is under the MIT
  license; the copy is in `apps/engine/vendor/jstyleson-LICENSE.txt`.
- **certifi and tqdm.** The engine installs these Python packages unmodified
  from PyPI. Both are under the Mozilla Public License 2.0, and their source
  code is available on PyPI and in their upstream repositories.
- **DOMPurify.** The console uses DOMPurify, which is offered under the Mozilla
  Public License 2.0 or the Apache License 2.0. Sleepwalker uses it under the
  Apache License 2.0.
