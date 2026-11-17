<template>
  <section class="access-page">
    <header class="access-header">
      <div>
        <h1>CLI</h1>
        <p>Run Sleepwalker from terminal workflows, scripts, and CI jobs.</p>
      </div>
      <div class="header-actions">
        <a class="toolbar-btn" :href="cliDocsUrl" target="_blank" rel="noreferrer">
          <BookOpen :size="14" />
          <span>Docs</span>
        </a>
        <a class="toolbar-btn" href="https://www.npmjs.com/package/@sleepwalkerai/cli" target="_blank" rel="noreferrer">
          <Package :size="14" />
          <span>npm</span>
        </a>
        <a class="toolbar-btn" href="https://github.com/followanton/sleepwalker" target="_blank" rel="noreferrer">
          <Github :size="14" />
          <span>GitHub</span>
        </a>
      </div>
    </header>

    <div class="access-grid">
      <article class="access-card access-card-wide">
        <span class="eyebrow">Command-line access</span>
        <p>
          Use the CLI when Sleepwalker should run from a terminal, local automation,
          scheduled job or CI pipeline. It uses the same API keys, credits and
          saved results as the API.
        </p>
      </article>

      <article class="access-card">
        <span class="eyebrow">Package</span>
        <code>@sleepwalkerai/cli</code>
        <button class="toolbar-btn" type="button" @click="copy('@sleepwalkerai/cli', 'package')">
          <Copy :size="14" />
          <span>{{ copiedKey === 'package' ? 'Copied' : 'Copy package' }}</span>
        </button>
      </article>

      <article class="access-card">
        <span class="eyebrow">Capabilities</span>
        <p>Page serialization, AI Visibility runs, Content Intelligence, report lookup, credits, activity and JSON output.</p>
      </article>
    </div>

    <section class="key-section">
      <div class="section-toolbar">
        <div>
          <h2>Setup</h2>
          <p>Install the CLI, point it at this engine, add an API key, then open the interactive menu.</p>
        </div>
        <button class="primary-btn" type="button" @click="$emit('selectApi')">
          Open API keys
        </button>
      </div>

      <div class="setup-list">
        <article v-for="step in setupSteps" :key="step.key" class="setup-step">
          <div class="step-index">{{ step.number }}</div>
          <div class="step-body">
            <span>{{ step.label }}</span>
            <p>{{ step.description }}</p>
            <div class="command-row">
              <code>{{ step.command }}</code>
              <button v-if="step.copyable" class="toolbar-btn" type="button" @click="copy(step.command, step.key)">
                <Copy :size="14" />
                <span>{{ copiedKey === step.key ? 'Copied' : 'Copy' }}</span>
              </button>
            </div>
          </div>
        </article>
      </div>
    </section>

    <section class="key-section">
      <div class="section-toolbar">
        <div>
          <h2>Common workflows</h2>
          <p>Use <code class="inline-code">sleepwalker menu</code> for guided terminal workflows, or run commands directly.</p>
        </div>
      </div>

      <div class="workflow-grid">
        <article v-for="workflow in workflows" :key="workflow.key" class="workflow-card">
          <span class="eyebrow">{{ workflow.type }}</span>
          <strong>{{ workflow.label }}</strong>
          <p>{{ workflow.description }}</p>
          <div class="command-row">
            <code>{{ workflow.command }}</code>
            <button class="toolbar-btn" type="button" @click="copy(workflow.command, workflow.key)">
              <Copy :size="14" />
              <span>{{ copiedKey === workflow.key ? 'Copied' : 'Copy' }}</span>
            </button>
          </div>
        </article>
      </div>
    </section>
  </section>
</template>

<script setup lang="ts">
import { onUnmounted, ref } from 'vue'
import { BookOpen, Copy, Github, Package } from 'lucide-vue-next'
import { getEngineApiBase } from '@/lib/engineApi'
import { docsLink } from '@/lib/runtimeConfig'

defineEmits<{
  (e: 'selectApi'): void
}>()

const copiedKey = ref<string | null>(null)
let copyTimer: number | undefined

const cliDocsUrl = docsLink('cli/index.md')
const engineApiUrl = getEngineApiBase()

const setupSteps = [
  {
    key: 'install',
    number: '01',
    label: 'Install',
    description: 'Install globally when you want the `sleepwalker` command available everywhere.',
    command: 'npm install -g @sleepwalkerai/cli',
    copyable: true,
  },
  {
    key: 'engine',
    number: '02',
    label: 'Point it at this engine',
    description: 'Store the engine API URL of this instance. You can also set SLEEPWALKER_API_BASE_URL.',
    command: `sleepwalker config set api-base-url ${engineApiUrl || '<engine API URL>'}`,
    copyable: Boolean(engineApiUrl),
  },
  {
    key: 'auth',
    number: '03',
    label: 'Authenticate',
    description: 'Generate an API key in Console > API, then store it locally.',
    command: 'sleepwalker auth key set sw_api_live_...',
    copyable: false,
  },
  {
    key: 'doctor',
    number: '04',
    label: 'Check connection',
    description: 'Verify the API key, engine reachability and credit balance.',
    command: 'sleepwalker doctor',
    copyable: false,
  },
  {
    key: 'menu',
    number: '05',
    label: 'Start working',
    description: 'Open the guided command menu with keyboard navigation.',
    command: 'sleepwalker menu',
    copyable: false,
  },
]

const workflows = [
  {
    key: 'wf-menu',
    type: 'Interactive',
    label: 'Choose actions from a menu',
    description: 'Best first step after authentication.',
    command: 'sleepwalker menu',
  },
  {
    key: 'wf-serialize',
    type: 'Page content',
    label: 'Serialize a page',
    description: 'Return clean page content for agents, scripts or review.',
    command: 'sleepwalker page serialize https://example.com',
  },
  {
    key: 'wf-visibility',
    type: 'AI Visibility',
    label: 'Run a visibility check',
    description: 'Create a persisted run and watch until it completes.',
    command: 'sleepwalker visibility run https://example.com --brand "Example" --prompt "What is example.com used for?" --platform perplexity --watch',
  },
  {
    key: 'wf-ci',
    type: 'Content Intelligence',
    label: 'Run content intelligence',
    description: 'Create a persisted Content Intelligence run.',
    command: 'sleepwalker ci run https://example.com --depth full --watch',
  },
  {
    key: 'wf-reports',
    type: 'Reports',
    label: 'Find results by URL',
    description: 'Look up saved AI Visibility and Content Intelligence reports.',
    command: 'sleepwalker reports by-url https://example.com',
  },
  {
    key: 'wf-json',
    type: 'Automation',
    label: 'Return JSON for scripts',
    description: 'Use machine-readable output in CI jobs or internal tooling.',
    command: 'sleepwalker activity list --limit 10 --json',
  },
]

async function copy(value: string, key: string) {
  try {
    if (!navigator.clipboard?.writeText) throw new Error('Clipboard unavailable')
    await navigator.clipboard.writeText(value)
    copiedKey.value = key
    if (copyTimer) window.clearTimeout(copyTimer)
    copyTimer = window.setTimeout(() => {
      copiedKey.value = null
    }, 1600)
  } catch {
    copiedKey.value = null
  }
}

onUnmounted(() => {
  if (copyTimer) window.clearTimeout(copyTimer)
})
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
.command-row {
  display: flex;
  align-items: center;
}

.access-header,
.section-toolbar {
  justify-content: space-between;
  gap: 20px;
}

.access-header {
  align-items: flex-start;
}

.header-actions {
  gap: 12px;
  flex-wrap: wrap;
  justify-content: flex-end;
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
.access-card p,
.setup-step p,
.workflow-card p {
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

.access-card,
.key-section,
.setup-step,
.workflow-card {
  border: 0;
  border-radius: 14px;
  background: var(--surface-4);
}

.access-card {
  display: grid;
  align-content: start;
  gap: 12px;
  min-height: 132px;
  padding: 16px 18px;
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
.command-row code {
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
}

.primary-btn {
  min-height: 38px;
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
  white-space: nowrap;
}

.toolbar-btn:hover,
.toolbar-btn:focus-visible {
  background: var(--interactive-hover);
  color: var(--text-primary);
  text-decoration: none;
}

.primary-btn:hover,
.primary-btn:focus-visible {
  filter: brightness(1.04);
}

.inline-code {
  padding: 1px 5px;
  border-radius: 6px;
  background: var(--surface-2);
  color: var(--text-secondary);
  font-size: 12px;
}

.setup-list {
  display: grid;
  gap: 10px;
}

.setup-step {
  display: grid;
  grid-template-columns: 44px minmax(0, 1fr);
  gap: 14px;
  padding: 14px;
  background: var(--surface-2);
}

.step-index {
  width: 34px;
  height: 34px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 10px;
  background: var(--surface-4);
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 800;
  letter-spacing: 0.06em;
}

.step-body > span,
.workflow-card strong {
  color: var(--text-primary);
  font-size: 14px;
  font-weight: 750;
}

.command-row {
  gap: 10px;
  margin-top: 12px;
}

.command-row code {
  flex: 1;
  min-height: 36px;
  display: flex;
  align-items: center;
  padding: 9px 10px;
  border-radius: 10px;
  background: var(--surface-4);
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace;
  line-height: 1.35;
}

.workflow-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.workflow-card {
  display: grid;
  align-content: start;
  gap: 6px;
  min-width: 0;
  padding: 14px;
  background: var(--surface-2);
}

@media (max-width: 980px) {
  .access-grid,
  .workflow-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 720px) {
  .access-header,
  .section-toolbar,
  .command-row {
    align-items: stretch;
    flex-direction: column;
  }

  .header-actions {
    justify-content: flex-start;
  }

  .setup-step {
    grid-template-columns: 1fr;
  }

  .step-index {
    width: fit-content;
    padding: 0 10px;
  }

  .toolbar-btn,
  .primary-btn {
    width: 100%;
  }
}
</style>
