<template>
  <section class="access-page">
    <header class="access-header">
      <div>
        <h1>MCP</h1>
        <p>Connect agents to Sleepwalker's analysis and reporting tools.</p>
      </div>
      <div class="header-actions">
        <a class="toolbar-btn" :href="setupGuideUrl" target="_blank" rel="noreferrer">
          Setup guide
        </a>
        <button class="toolbar-btn" type="button" :disabled="loading" @click="loadTokens">
          <RefreshCw :size="14" :class="{ spinning: loading }" />
          <span>Refresh</span>
        </button>
      </div>
    </header>

    <div class="access-grid">
      <article class="access-card access-card-wide">
        <span class="eyebrow">Agent access</span>
        <p>
          Use MCP when Claude or another client should inspect reports, serialize pages,
          or start approved Sleepwalker actions from your account.
        </p>
      </article>

      <article class="access-card">
        <span class="eyebrow">Endpoint</span>
        <code>{{ endpointUrl || 'Set VITE_MCP_SERVER_URL to show the MCP endpoint' }}</code>
        <button class="toolbar-btn" type="button" :disabled="!endpointUrl" @click="copyEndpoint">
          {{ endpointCopied ? 'Copied' : 'Copy endpoint' }}
        </button>
      </article>

      <article class="access-card">
        <span class="eyebrow">Capabilities</span>
        <p>Reports, serialization, trends, scoring, prompt suggestions, and approved run creation.</p>
      </article>
    </div>

    <section class="key-section">
      <div class="section-toolbar">
        <div>
          <h2>Bearer tokens</h2>
          <p>Use bearer tokens for clients that ask for an Authorization header.</p>
        </div>
        <div class="create-stack">
          <form class="create-form" @submit.prevent="createToken">
            <input
              v-model="tokenName"
              class="access-input"
              maxlength="80"
              placeholder="Token name"
              :disabled="creating"
            />
            <button class="primary-btn" type="submit" :disabled="creating || !tokenName.trim()">
              {{ creating ? 'Generating...' : 'Generate' }}
            </button>
          </form>

          <label v-if="mcpWriteToolsEnabled" class="scope-toggle">
            <input v-model="allowActions" class="toggle-input" type="checkbox" :disabled="creating" />
            <span>
              <strong>Allow actions</strong>
              <small>Allows this token to start Sleepwalker runs and use credits.</small>
            </span>
          </label>
        </div>
      </div>

      <div v-if="createdToken" class="created-secret">
        <span>Copy this bearer token now. You will not be able to see it again.</span>
        <code>{{ createdToken }}</code>
        <button class="toolbar-btn" type="button" @click="copy(createdToken)">Copy token</button>
      </div>

      <div v-if="error" class="access-error">{{ error }}</div>
      <div v-else-if="loading && tokens.length === 0" class="access-muted">Loading MCP connections...</div>
      <div v-else class="key-table">
        <div class="key-table-row key-table-head">
          <span>Name</span>
          <span>Token</span>
          <span>Access</span>
          <span>Last used</span>
          <span></span>
        </div>
        <div v-if="tokens.length === 0" class="empty-row">No active MCP connections yet.</div>
        <div v-for="token in tokens" :key="token.id" class="key-table-row">
          <span class="key-name">{{ token.name }}</span>
          <code data-label="Token">{{ token.token_prefix }}</code>
          <span data-label="Access">{{ formatScopes(token.scopes) }}</span>
          <span data-label="Last used">{{ formatDate(token.last_used_at) }}</span>
          <button class="danger-btn" type="button" :disabled="revokingId === token.id" @click="revokeToken(token.id)">
            {{ revokingId === token.id ? 'Revoking...' : 'Revoke' }}
          </button>
        </div>
      </div>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RefreshCw } from 'lucide-vue-next'
import { fetchEngineJson } from '@/lib/engineApi'
import { docsLink, getMcpEndpointUrl, getRuntimeConfig } from '@/lib/runtimeConfig'
import {
  loadMcpTokens,
  mcpTokens as tokens,
  mcpTokensError as error,
  mcpTokensLoaded,
  mcpTokensLoading as loading,
  type McpTokenRecord,
} from '@/composables/useAccessCredentials'

const mcpWriteToolsEnabled = getRuntimeConfig().mcpEnableWriteTools
const setupGuideUrl = docsLink('mcp/setup.md')
const writeScopes = [
  'visibility:runs:create',
  'content_intelligence:runs:create',
  'pages:content:serialize',
  'visibility:prompts:suggest',
  'content_intelligence:trends:discover',
  'content_intelligence:content:score',
]

const creating = ref(false)
const revokingId = ref<string | null>(null)
const tokenName = ref('')
const createdToken = ref('')
const allowActions = ref(true)
const endpointCopied = ref(false)

const endpointUrl = computed(() => getMcpEndpointUrl())

onMounted(() => {
  if (!mcpTokensLoaded.value) void loadMcpTokens()
})

async function loadTokens() {
  try {
    await loadMcpTokens({ force: true })
  } catch {
    // Shared MCP token state stores the user-facing error.
  }
}

async function createToken() {
  const name = tokenName.value.trim()
  if (!name) return
  creating.value = true
  error.value = ''
  createdToken.value = ''
  try {
    const data = await fetchEngineJson<{ token?: string; token_record?: McpTokenRecord }>('/v1/mcp/tokens', {
      method: 'POST',
      body: JSON.stringify({
        name,
        scopes: mcpWriteToolsEnabled && allowActions.value
          ? ['tests:read', 'runs:read', ...writeScopes]
          : ['tests:read', 'runs:read'],
      }),
    })
    createdToken.value = data.token || ''
    if (data.token_record?.status === 'active') tokens.value = [data.token_record, ...tokens.value]
    tokenName.value = ''
    allowActions.value = true
  } catch (err) {
    error.value = err instanceof Error ? err.message : 'Failed to create MCP token.'
  } finally {
    creating.value = false
  }
}

async function revokeToken(id: string) {
  revokingId.value = id
  error.value = ''
  try {
    await fetchEngineJson(`/v1/mcp/tokens/${encodeURIComponent(id)}/revoke`, { method: 'POST' })
    tokens.value = tokens.value.filter(token => token.id !== id)
  } catch (err) {
    error.value = err instanceof Error ? err.message : 'Failed to revoke MCP token.'
  } finally {
    revokingId.value = null
  }
}

async function copy(value: string) {
  if (!value) return
  await navigator.clipboard.writeText(value)
}

async function copyEndpoint() {
  if (!endpointUrl.value) return
  await navigator.clipboard.writeText(endpointUrl.value)
  endpointCopied.value = true
  window.setTimeout(() => {
    endpointCopied.value = false
  }, 1600)
}

function formatDate(value: string | null): string {
  if (!value) return 'Never'
  return new Date(value).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

function formatScopes(scopes: string[] = []): string {
  const hasWriteAccess = scopes.includes('runs:write') || scopes.some(scope => writeScopes.includes(scope))
  return hasWriteAccess ? 'Reports and actions' : 'Reports only'
}
</script>

<style scoped>
.access-page {
  width: 100%;
  max-width: var(--width-content-max);
  margin: 0 auto;
  display: grid;
  gap: 18px;
}

.access-header,
.header-actions,
.section-toolbar,
.create-form,
.scope-toggle {
  display: flex;
  align-items: center;
}

.access-header,
.section-toolbar {
  justify-content: space-between;
  gap: 20px;
}

.access-header,
.section-toolbar {
  align-items: flex-start;
}

.header-actions {
  gap: 12px;
}

.access-header h1,
.key-section h2 {
  margin: 0;
  color: var(--text-primary);
  font-weight: 750;
  line-height: 1.1;
}

.access-header h1 {
  font-size: 24px;
}

.key-section h2 {
  font-size: 16px;
}

.access-header p,
.key-section p,
.access-card p {
  margin: 6px 0 0;
  color: var(--text-secondary);
  font-size: 14px;
  line-height: 1.45;
}

.access-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(280px, 0.95fr) minmax(240px, 0.8fr);
  gap: 14px;
}

.access-card {
  display: grid;
  align-content: start;
  gap: 12px;
  min-height: 132px;
  padding: 16px 18px;
  border-radius: 14px;
  background: var(--surface-4);
}

.access-card-wide {
  background: linear-gradient(180deg, var(--surface-5) 0%, var(--surface-3) 100%);
}

.eyebrow {
  display: block;
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}

.access-card code,
.created-secret code,
.key-table code {
  min-width: 0;
  overflow-wrap: anywhere;
  color: var(--text-secondary);
  font-size: 12px;
}

.access-card code {
  padding: 8px 10px;
  border-radius: 10px;
  background: var(--surface-2);
}

.key-section {
  display: grid;
  gap: 14px;
  padding: 16px;
  border: 0;
  border-radius: 14px;
  background: var(--surface-4);
}

.create-stack {
  display: grid;
  justify-items: end;
  gap: 10px;
  min-width: min(420px, 100%);
}

.create-form {
  gap: 8px;
  width: 100%;
  min-width: 0;
}

.access-input {
  flex: 1;
  min-width: 0;
  height: 38px;
  padding: 0 12px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: var(--surface-2);
  color: var(--text-primary);
  font: inherit;
  font-size: 13px;
}

.access-input:focus {
  border-color: var(--interactive-selected-border);
  outline: none;
}

.primary-btn {
  height: 38px;
  padding: 0 14px;
  border: none;
  border-radius: 8px;
  background: var(--ci-primary);
  color: #ffffff;
  font: inherit;
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
}

.toolbar-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-height: 32px;
  padding: 0 10px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: var(--surface-2);
  color: var(--text-secondary);
  font: inherit;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  text-decoration: none;
}

.toolbar-btn:hover:not(:disabled) {
  background: var(--interactive-hover);
  color: var(--text-primary);
  text-decoration: none;
}

.primary-btn:disabled,
.toolbar-btn:disabled,
.danger-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.scope-toggle {
  align-items: flex-start;
  gap: 10px;
  justify-self: end;
  width: 100%;
  max-width: 420px;
  padding: 12px;
  border-radius: 12px;
  background: var(--surface-2);
  color: var(--text-secondary);
  cursor: pointer;
}

.scope-toggle span {
  display: grid;
  gap: 2px;
}

.scope-toggle strong {
  color: var(--text-primary);
  font-size: 13px;
}

.scope-toggle small {
  color: var(--text-muted);
  font-size: 12px;
}

.toggle-input {
  width: 36px;
  height: 20px;
  appearance: none;
  background: var(--surface-12);
  border-radius: 10px;
  position: relative;
  cursor: pointer;
  flex: 0 0 auto;
}

.toggle-input:checked {
  background: #22c55e;
}

.toggle-input::before {
  content: '';
  position: absolute;
  width: 16px;
  height: 16px;
  top: 2px;
  left: 2px;
  border-radius: 50%;
  background: var(--bg-primary);
  transition: transform 0.15s;
}

.toggle-input:checked::before {
  transform: translateX(16px);
}

.created-secret {
  display: grid;
  gap: 8px;
  padding: 12px;
  border: 0;
  border-radius: 12px;
  background: rgba(34, 197, 94, 0.08);
}

.created-secret span {
  color: #16a34a;
  font-size: 12px;
  font-weight: 700;
}

.spinning {
  animation: spin 0.9s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.access-error,
.access-muted,
.empty-row {
  padding: 14px 12px;
  border-radius: 12px;
  background: var(--surface-2);
  color: var(--text-muted);
  font-size: 13px;
}

.access-error {
  color: var(--error);
}

.key-table {
  --key-name-col: minmax(180px, 1.2fr);
  --key-token-col: minmax(140px, 0.8fr);
  --key-access-col: minmax(140px, 0.8fr);
  --key-last-used-col: minmax(120px, 0.7fr);
  --key-action-col: 88px;
  display: grid;
  gap: 10px;
  border-top: 0;
}

.key-table-row {
  box-sizing: border-box;
  display: grid;
  grid-template-columns: var(--key-name-col) var(--key-token-col) var(--key-access-col) var(--key-last-used-col) var(--key-action-col);
  align-items: center;
  gap: 12px;
  min-height: 48px;
  padding: 12px 16px;
  border-bottom: 0;
  border-radius: 12px;
  background: var(--surface-2);
  color: var(--text-secondary);
  font-size: 13px;
}

.key-table-head {
  min-height: auto;
  padding: 0 16px 4px;
  border-radius: 0;
  background: transparent;
  color: var(--text-muted);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.08em;
  line-height: 1.25;
  text-transform: uppercase;
}

.key-table-head span {
  min-width: 0;
  white-space: nowrap;
}

.key-table-head span:nth-child(2),
.key-table-head span:nth-child(3),
.key-table-head span:nth-child(4),
.key-table-row > code,
.key-table-row > span:nth-child(3),
.key-table-row > span:nth-child(4) {
  justify-self: center;
  width: 100%;
  text-align: center;
}

.key-name {
  color: var(--text-primary);
  font-weight: 650;
}

.danger-btn {
  justify-self: end;
  border: none;
  background: none;
  color: var(--error);
  font: inherit;
  font-size: 13px;
  cursor: pointer;
}

@media (max-width: 768px) {
  .access-header,
  .section-toolbar,
  .create-form {
    align-items: stretch;
    flex-direction: column;
  }

  .create-stack {
    justify-items: stretch;
    width: 100%;
  }

  .scope-toggle {
    max-width: none;
  }

  .header-actions {
    align-self: flex-start;
  }

  .access-grid {
    grid-template-columns: 1fr;
  }

  .key-table {
    gap: 10px;
  }

  .key-table-head {
    display: none;
  }

  .key-table-row {
    grid-template-columns: 1fr;
    align-items: stretch;
    gap: 10px;
    padding: 14px;
  }

  .key-name {
    font-size: 14px;
    line-height: 1.35;
  }

  .key-table-row > code,
  .key-table-row > span:nth-child(3),
  .key-table-row > span:nth-child(4) {
    display: grid;
    width: 100%;
    grid-template-columns: 86px minmax(0, 1fr);
    align-items: center;
    gap: 12px;
    justify-self: stretch;
    text-align: left;
  }

  .key-table-row > [data-label]::before {
    content: attr(data-label);
    color: var(--text-muted);
    font-size: 10px;
    font-weight: 750;
    letter-spacing: 0.08em;
    line-height: 1.2;
    text-transform: uppercase;
  }

  .danger-btn {
    justify-self: start;
  }
}
</style>
