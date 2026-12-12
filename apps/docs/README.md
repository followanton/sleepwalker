# Sleepwalker docs

The documentation site for Sleepwalker, built with
[Astro](https://astro.build) and [Starlight](https://starlight.astro.build).
The pages are Markdown files in `src/content/docs`, and you can read them on
GitHub as well as on the built site.

## Run it locally

Requires Node.js 22.22 or newer, below 25.

```bash
cd apps/docs
npm ci
npm run dev
```

The site runs at `http://localhost:4321`.

| Command | What it does |
|---|---|
| `npm run dev` | Starts the development server with live reload. |
| `npm run build` | Builds the static site into `dist/` and checks the links between pages. |
| `npm run preview` | Serves the built site. |
| `npm run check:readability` | Prints an estimated reading ease score for each page. |

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `DOCS_SITE_URL` | `http://localhost:4321` | Public address of the site, used for canonical links and the sitemap. Set it when you host the docs. |

The build output in `dist/` is plain static files. Any static host works.

## Add or change a page

1. Create or edit a Markdown file under `src/content/docs/`. The file path is
   the page address: `self-hosting/credits.md` is served at
   `/self-hosting/credits/`, and `index.md` files serve their folder.
2. Start the file with frontmatter that has a `title` and a `description`.
3. Add the page to the `sidebar` in `astro.config.mjs` if it should appear in
   the navigation.
4. Follow the [style guide](STYLEGUIDE.md).

Link to other pages with relative Markdown paths, for example
`[Credits](../self-hosting/credits.md#enforcement)`. These links work on
GitHub, and `plugins/markdown-links.mjs` turns them into site links at build
time. `npm run build` fails when a relative link points to a page that does not
exist. The build caches rendered pages in `node_modules/.astro`; delete that
folder to check every page again.

Other parts of the repository link to these pages by path, for example the
console's help links and the root README. Keep the paths of
`index.md`, `api/index.md`, `mcp/setup.md` and the pages under `self-hosting/`
stable, or update those links in the same change.

## Content rules

- Use fictional examples, such as the brand Acme Outdoor at
  `https://www.example.com`. No real customers, brands or personal data.
- Never put real keys or tokens in examples. Write auth headers as
  `Authorization: Bearer $SLEEPWALKER_API_KEY`.
- Use `http://localhost:8000` for the engine API and `http://localhost:8002/mcp`
  for the MCP server in examples.
