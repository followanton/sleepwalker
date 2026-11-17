import { existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const SCHEME = /^[a-z][a-z0-9+.-]*:/i;
const MARKDOWN_TARGET = /^([^?#]+\.md)(#.*)?$/i;

const brokenLinks = new Set();

/**
 * Docs pages link to each other with relative Markdown paths such as
 * `../reference/errors.md#http-status-codes`. Those links work when the files
 * are read on GitHub. This Sätteri plugin rewrites them to the routes that
 * Starlight builds, for example `/reference/errors/#http-status-codes`.
 *
 * A relative `.md` link to a file that does not exist is reported, and
 * `markdownLinkCheck()` fails `npm run build` when any were found.
 */
export function markdownLinks({ docsDir, base = '/' }) {
  const root = path.resolve(docsDir);
  const prefix = base.endsWith('/') ? base : `${base}/`;

  function toRoute(url, fileURL) {
    if (!fileURL || typeof url !== 'string') return undefined;
    if (SCHEME.test(url) || url.startsWith('/') || url.startsWith('#')) return undefined;
    const match = url.match(MARKDOWN_TARGET);
    if (!match) return undefined;

    const sourceFile = fileURLToPath(fileURL);
    if (!sourceFile.startsWith(root + path.sep)) return undefined;

    const target = path.resolve(path.dirname(sourceFile), decodeURI(match[1]));
    const relative = path.relative(root, target);
    if (relative.startsWith('..') || path.isAbsolute(relative)) return undefined;
    if (!existsSync(target)) {
      const message = `${path.relative(root, sourceFile)}: "${url}" points to a missing page`;
      if (!brokenLinks.has(message)) {
        brokenLinks.add(message);
        console.warn(`[docs links] ${message}`);
      }
      return undefined;
    }

    const slug = relative
      .split(path.sep)
      .join('/')
      .replace(/\.md$/i, '')
      .replace(/(^|\/)index$/i, '');
    return `${slug ? `${prefix}${slug}/` : prefix}${match[2] ?? ''}`;
  }

  return {
    name: 'sleepwalker-markdown-links',
    link(node, ctx) {
      const route = toRoute(node.url, ctx.fileURL);
      if (route) ctx.setProperty(node, 'url', route);
    },
    definition(node, ctx) {
      const route = toRoute(node.url, ctx.fileURL);
      if (route) ctx.setProperty(node, 'url', route);
    },
  };
}

/** Fails the build when `markdownLinks()` found links to missing pages. */
export function markdownLinkCheck() {
  return {
    name: 'sleepwalker-markdown-link-check',
    hooks: {
      'astro:build:done': () => {
        if (brokenLinks.size > 0) {
          throw new Error(
            `Found ${brokenLinks.size} broken docs link(s):\n${[...brokenLinks].join('\n')}`,
          );
        }
      },
    },
  };
}
