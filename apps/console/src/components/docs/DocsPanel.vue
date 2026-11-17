<template>
  <section class="docs-page">
    <header>
      <h1>Docs</h1>
      <p>Reference material for Sleepwalker integrations and this instance.</p>
    </header>

    <div class="docs-grid">
      <a
        v-for="link in links"
        :key="link.page"
        class="doc-row"
        :href="link.href"
        target="_blank"
        rel="noreferrer"
      >
        <span>{{ link.title }}</span>
        <small>{{ link.description }}</small>
      </a>
    </div>

    <div class="docs-grid instance-grid">
      <div class="instance-row">
        <span>Engine API</span>
        <code>{{ engineApiUrl || 'Not configured (VITE_ENGINE_API_URL)' }}</code>
      </div>
      <div class="instance-row">
        <span>MCP endpoint</span>
        <code>{{ mcpEndpointUrl || 'Not configured (VITE_MCP_SERVER_URL)' }}</code>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { docsLink, getMcpEndpointUrl, getRuntimeConfig } from '@/lib/runtimeConfig'

const links = [
  { page: 'self-hosting/index.md', title: 'Self-hosting', description: 'Run Sleepwalker with your own Supabase project and AI provider keys' },
  { page: 'mcp/setup.md', title: 'MCP setup', description: 'OAuth and bearer-token connection steps' },
  { page: 'api/index.md', title: 'API docs', description: 'Endpoints, scopes and examples' },
  { page: 'cli/index.md', title: 'CLI docs', description: 'Install, authenticate and run Sleepwalker from a terminal' },
  { page: 'self-hosting/credits.md', title: 'Credits', description: 'How credits measure usage and how to grant more' },
].map(link => ({ ...link, href: docsLink(link.page) }))

const engineApiUrl = getRuntimeConfig().engineApiUrl
const mcpEndpointUrl = getMcpEndpointUrl()
</script>

<style scoped>
.docs-page {
  width: 100%;
  max-width: var(--width-content-max);
  margin: 0 auto;
  display: grid;
  gap: 18px;
}

header h1 {
  margin: 0;
  color: var(--text-primary);
  font-size: 24px;
  font-weight: 750;
  line-height: 1.1;
}

header p {
  margin: 6px 0 0;
  color: var(--text-secondary);
  font-size: 14px;
}

.docs-grid {
  display: grid;
  padding: 16px;
  gap: 10px;
  border-radius: 14px;
  background: var(--surface-4);
}

.doc-row {
  display: grid;
  gap: 4px;
  padding: 12px;
  border: 0;
  border-radius: 12px;
  background: var(--surface-2);
  color: inherit;
  text-decoration: none;
}

.doc-row:hover {
  background: var(--interactive-hover);
}

.doc-row span {
  color: var(--text-primary);
  font-size: 14px;
  font-weight: 700;
}

.doc-row small {
  color: var(--text-muted);
  font-size: 12px;
}

.instance-row {
  display: grid;
  gap: 4px;
  padding: 12px;
  border-radius: 12px;
  background: var(--surface-2);
}

.instance-row span {
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.03em;
}

.instance-row code {
  color: var(--text-primary);
  font-size: 13px;
  overflow-wrap: anywhere;
}

.doc-row.muted {
  opacity: 0.72;
}
</style>
