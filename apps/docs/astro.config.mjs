import { fileURLToPath } from 'node:url';
import { defineConfig } from 'astro/config';
import { satteri } from '@astrojs/markdown-satteri';
import starlight from '@astrojs/starlight';
import { markdownLinkCheck, markdownLinks } from './plugins/markdown-links.mjs';

// The public address of the docs site. Used for canonical URLs and the
// sitemap. Set DOCS_SITE_URL when you host the docs somewhere else.
const site = process.env.DOCS_SITE_URL || 'http://localhost:4321';

const repoUrl = 'https://github.com/followanton/sleepwalker';

// The site is static. Pagefind search compiles WebAssembly in the browser,
// which needs 'wasm-unsafe-eval'.
const contentSecurityPolicy = [
  "default-src 'self'",
  "base-uri 'self'",
  "object-src 'none'",
  "script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  "connect-src 'self'",
  "form-action 'self'",
  "frame-src 'none'",
  "worker-src 'self' blob:",
].join('; ');

const get = (slug, label) => ({ slug, label, attrs: { 'data-method': 'GET' } });
const post = (slug, label) => ({ slug, label, attrs: { 'data-method': 'POST' } });
const patch = (slug, label) => ({ slug, label, attrs: { 'data-method': 'PATCH' } });
const del = (slug, label) => ({ slug, label, attrs: { 'data-method': 'DELETE' } });

// https://astro.build/config
export default defineConfig({
  site,
  markdown: {
    // Pages link to each other with relative .md paths so the links also work
    // on GitHub. This plugin turns them into site routes at build time.
    processor: satteri({
      mdastPlugins: [
        markdownLinks({ docsDir: fileURLToPath(new URL('./src/content/docs', import.meta.url)) }),
      ],
    }),
  },
  integrations: [
    markdownLinkCheck(),
    starlight({
      title: 'Sleepwalker docs',
      description:
        'Self-host Sleepwalker and use AI Visibility and Content Intelligence from MCP clients, the API and the CLI.',
      favicon: '/favicon.svg',
      logo: {
        light: './public/sw_new_full_black.svg',
        dark: './public/sw_new_full_white.svg',
        alt: 'Sleepwalker',
        replacesTitle: true,
      },
      social: [{ icon: 'github', label: 'GitHub', href: repoUrl }],
      editLink: {
        baseUrl: `${repoUrl}/edit/main/apps/docs/`,
      },
      customCss: ['./src/styles/starlight.css'],
      head: [
        {
          tag: 'meta',
          attrs: {
            'http-equiv': 'Content-Security-Policy',
            content: contentSecurityPolicy,
          },
        },
        {
          tag: 'meta',
          attrs: {
            name: 'referrer',
            content: 'strict-origin-when-cross-origin',
          },
        },
      ],
      sidebar: [
        {
          label: 'Start here',
          items: [
            { slug: 'index', label: 'Overview' },
            { slug: 'quickstart' },
            { slug: 'core-concepts' },
          ],
        },
        {
          label: 'Self-hosting',
          items: [
            { slug: 'self-hosting', label: 'Overview and quickstart' },
            { slug: 'self-hosting/configuration' },
            { slug: 'self-hosting/database' },
            { slug: 'self-hosting/administration' },
            { slug: 'self-hosting/security' },
            { slug: 'self-hosting/credits' },
          ],
        },
        {
          label: 'Workflows',
          items: [
            { slug: 'workflows', label: 'Workflows overview' },
            { slug: 'workflows/ai-visibility' },
            { slug: 'workflows/content-intelligence' },
            { slug: 'workflows/saved-tests' },
            { slug: 'workflows/serialization' },
          ],
        },
        {
          label: 'Guides',
          items: [
            { slug: 'guides/agent-walkthrough' },
            { slug: 'guides/cookbook' },
            { slug: 'guides/example-outputs' },
          ],
        },
        {
          label: 'Access',
          items: [
            { slug: 'mcp', label: 'MCP' },
            { slug: 'mcp/local', label: 'Local mode' },
            { slug: 'mcp/setup' },
            {
              label: 'MCP tools',
              items: [
                { slug: 'mcp/tools', label: 'Tools overview' },
                { slug: 'mcp/tools/read-tools', label: 'Read tools' },
                { slug: 'mcp/tools/saved-tests', label: 'Saved tests' },
                { slug: 'mcp/tools/serialize-content', label: 'Page serialization' },
                { slug: 'mcp/tools/prompt-suggestions', label: 'Prompt suggestions' },
                { slug: 'mcp/tools/visibility-runs', label: 'AI Visibility runs' },
                { slug: 'mcp/tools/content-intelligence', label: 'Content Intelligence' },
                { slug: 'mcp/tools/run-status', label: 'Status and results' },
              ],
            },
            {
              label: 'MCP reference',
              items: [
                { slug: 'mcp/reference', label: 'Reference overview' },
                { slug: 'mcp/reference/credits', label: 'Credits' },
                { slug: 'mcp/reference/limits', label: 'Limits' },
                { slug: 'mcp/reference/troubleshooting', label: 'Troubleshooting' },
              ],
            },
            { slug: 'cli', label: 'CLI' },
          ],
        },
        {
          label: 'API reference',
          items: [
            { slug: 'api', label: 'API overview' },
            {
              label: 'GET',
              items: [
                get('api/tests/list', 'List tests'),
                get('api/tests/get', 'Get test'),
                get('api/tests/runs', 'Read results'),
                get('api/tests/reports-by-url', 'Reports by URL'),
                get('api/usage/usage', 'Usage'),
                get('api/usage/activity', 'Activity'),
                get('api/visibility/list-models', 'List visibility models'),
                get('api/visibility/list-runs', 'List visibility runs'),
                get('api/visibility/get-run', 'Get visibility run'),
                get('api/content-intelligence/list-runs', 'List content runs'),
                get('api/content-intelligence/get-run', 'Get content run'),
              ],
            },
            {
              label: 'POST',
              items: [
                post('api/tests/create', 'Create test'),
                post('api/tests/run', 'Run test'),
                post('api/pages/serialize', 'Serialize content'),
                post('api/visibility/suggest-prompts', 'Suggest prompts'),
                post('api/visibility/create-run', 'Create visibility run'),
                post('api/visibility/cancel-run', 'Cancel visibility run'),
                post('api/content-intelligence/discover-trends', 'Discover trends'),
                post('api/content-intelligence/score-content', 'Score content'),
                post('api/content-intelligence/create-run', 'Create content run'),
              ],
            },
            {
              label: 'PATCH and DELETE',
              items: [
                patch('api/tests/update', 'Change test'),
                del('api/tests/delete', 'Delete test'),
              ],
            },
          ],
        },
        {
          label: 'Reference',
          items: [
            { slug: 'reference', label: 'Reference overview' },
            { slug: 'reference/actions' },
            { slug: 'reference/scopes' },
            { slug: 'reference/enums' },
            { slug: 'reference/pagination' },
            { slug: 'reference/errors' },
            { slug: 'reference/limits' },
          ],
        },
      ],
    }),
  ],
});
