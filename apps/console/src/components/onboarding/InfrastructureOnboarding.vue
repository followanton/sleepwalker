<template>
  <section class="onboarding-page" aria-labelledby="onboarding-title">
    <div class="onboarding-stage">
      <div v-if="step === 1" class="onboarding-step">
        <div class="step-heading">
          <span class="step-label">Welcome to Sleepwalker</span>
          <h1 id="onboarding-title">AI visibility infrastructure for every workflow</h1>
          <p>
            Run AI Visibility checks with the models you choose. Analyze page content with
            Content Intelligence. Use both through MCP, API, CLI or the console.
          </p>
        </div>

        <div class="value-grid">
          <div v-for="item in valueItems" :key="item.title" class="value-item">
            <component :is="item.icon" :size="21" :class="item.iconClass" aria-hidden="true" />
            <strong>{{ item.title }}</strong>
            <span>{{ item.description }}</span>
          </div>
        </div>
      </div>

      <div v-else-if="step === 2" class="onboarding-step">
        <div class="step-heading">
          <span class="step-label">Access</span>
          <h1 id="onboarding-title">Choose where to start</h1>
          <p>Set up one access path now. You can add the others later.</p>
        </div>

        <div class="access-grid">
          <button
            v-for="option in accessOptions"
            :key="option.view"
            class="access-option"
            type="button"
            @click="$emit('openView', option.view)"
          >
            <span class="access-option-icon">
              <component :is="option.icon" :size="20" aria-hidden="true" />
            </span>
            <span class="access-option-copy">
              <strong>{{ option.title }}</strong>
              <span>{{ option.description }}</span>
            </span>
            <span v-if="option.ready" class="access-option-status">
              <Check :size="14" aria-hidden="true" />
              {{ option.readyLabel }}
            </span>
            <ArrowRight v-else :size="17" class="access-option-arrow" aria-hidden="true" />
          </button>
        </div>
      </div>

      <div v-else class="onboarding-step credits-step">
        <div class="step-heading">
          <span class="step-label">Credits</span>
          <h1 id="onboarding-title">Your credit balance</h1>
          <p>Credits measure what Sleepwalker actions use on this instance.</p>
        </div>

        <div class="credit-balance">
          <div class="credit-balance-value">
            <strong>{{ creditsLabel }}</strong>
            <span>credits available</span>
          </div>
          <div class="credit-details">
            <p>
              Every AI Visibility model has its own credit rate. Each prompt uses the
              selected model's rate.
            </p>
            <span>
              An administrator can grant more credits.
              <a
                :href="creditsDocsUrl"
                target="_blank"
                rel="noopener noreferrer"
              >How credits work</a>
            </span>
          </div>
        </div>
      </div>
    </div>

    <div class="onboarding-error-slot" aria-live="polite">
      <p v-if="error" class="onboarding-error" role="alert">{{ error }}</p>
    </div>

    <div class="onboarding-actions">
      <button v-if="step > 1" class="secondary-action" type="button" :disabled="saving" @click="step -= 1">
        <ArrowLeft :size="16" aria-hidden="true" />
        <span>Back</span>
      </button>
      <span v-else aria-hidden="true"></span>

      <div v-if="step < 3" class="primary-actions">
        <button class="primary-action next-action" type="button" @click="step += 1">
          <span>Next</span>
        </button>
      </div>
      <div v-else class="primary-actions credit-actions">
        <button class="primary-action" type="button" :disabled="saving" @click="$emit('complete')">
          {{ saving ? 'Saving...' : 'Get started' }}
        </button>
      </div>
    </div>

    <div class="progress-dots" :aria-label="`Step ${step} of 3`">
      <div class="progress-dots-track">
        <span v-for="index in 3" :key="index" :class="['progress-dot', { active: step === index }]" />
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  ArrowLeft,
  ArrowRight,
  Check,
  FileSearch,
  KeyRound,
  Plug,
  Radar,
  Terminal,
  Workflow,
} from 'lucide-vue-next'
import type { ConsoleView } from '@/components/navigation/AppNav.vue'
import { docsLink } from '@/lib/runtimeConfig'

const props = defineProps<{
  creditsLabel: string
  hasApiKey: boolean
  hasMcpConnection: boolean
  saving?: boolean
  error?: string
}>()

defineEmits<{
  (event: 'openView', view: Extract<ConsoleView, 'mcp_access' | 'api_access' | 'cli_access'>): void
  (event: 'complete'): void
}>()

const step = ref(1)
const creditsDocsUrl = docsLink('self-hosting/credits.md')

const valueItems = [
  {
    title: 'AI Visibility',
    description: 'Check prompts across specific AI models and inspect mentions, responses and citations.',
    icon: Radar,
    iconClass: 'visibility-icon',
  },
  {
    title: 'Content Intelligence',
    description: 'Score page coverage, find content gaps and get concrete recommendations.',
    icon: FileSearch,
    iconClass: 'content-icon',
  },
  {
    title: 'Built for workflows',
    description: 'Use the same actions and results from MCP, API, CLI or the console.',
    icon: Workflow,
    iconClass: 'workflow-icon',
  },
]

const accessOptions = computed(() => [
  {
    view: 'mcp_access' as const,
    title: 'MCP',
    description: 'Connect an AI assistant through OAuth or a bearer token.',
    icon: Plug,
    ready: props.hasMcpConnection,
    readyLabel: 'Connected',
  },
  {
    view: 'api_access' as const,
    title: 'API',
    description: 'Create a scoped API key for apps, scripts and scheduled jobs.',
    icon: KeyRound,
    ready: props.hasApiKey,
    readyLabel: 'Key ready',
  },
  {
    view: 'cli_access' as const,
    title: 'CLI',
    description: 'Run Sleepwalker from a terminal or CI with an API key.',
    icon: Terminal,
    ready: props.hasApiKey,
    readyLabel: 'Key ready',
  },
])
</script>

<style scoped>
.onboarding-page {
  width: 100%;
  max-width: 980px;
  min-height: 100%;
  margin: 0 auto;
  display: grid;
  grid-template-rows: 430px 18px 42px 18px;
  align-content: center;
  row-gap: 14px;
  padding: 28px 0 8px;
  letter-spacing: 0;
}

.onboarding-stage {
  height: 430px;
  min-height: 0;
}

.onboarding-step {
  width: 100%;
  height: 100%;
  display: grid;
  grid-template-rows: 150px minmax(0, 1fr);
  align-content: start;
}

.step-heading {
  max-width: 760px;
}

.step-label {
  display: block;
  margin-bottom: 10px;
  color: var(--text-muted);
  font-size: 12px;
  font-weight: 650;
  text-transform: uppercase;
}

.step-heading h1 {
  max-width: 760px;
  margin: 0;
  color: var(--text-primary);
  font-size: 32px;
  font-weight: 720;
  line-height: 1.15;
  letter-spacing: 0;
}

.step-heading p {
  max-width: 760px;
  margin: 14px 0 0;
  color: var(--text-secondary);
  font-size: 16px;
  line-height: 1.6;
}

.value-grid,
.access-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
  align-self: start;
}

.value-item {
  min-width: 0;
  min-height: 156px;
  display: grid;
  align-content: start;
  gap: 10px;
  padding: 18px;
}

.value-item strong,
.access-option-copy strong {
  color: var(--text-primary);
  font-size: 15px;
  font-weight: 650;
}

.value-item span,
.access-option-copy span {
  color: var(--text-secondary);
  font-size: 13px;
  line-height: 1.55;
}

.visibility-icon { color: var(--ac-primary); }
.content-icon { color: var(--ci-primary); }
.workflow-icon { color: var(--text-primary); }

.access-option {
  min-width: 0;
  min-height: 156px;
  display: grid;
  grid-template-columns: 32px minmax(0, 1fr) auto;
  align-content: start;
  align-items: start;
  gap: 14px;
  padding: 18px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface-3);
  color: var(--text-primary);
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: background-color 0.16s ease, border-color 0.16s ease;
}

.access-option:hover {
  border-color: var(--text-muted);
  background: var(--interactive-hover);
}

.access-option:focus-visible,
.primary-action:focus-visible,
.secondary-action:focus-visible,
.text-action:focus-visible {
  outline: 2px solid var(--text-muted);
  outline-offset: 2px;
}

.access-option-icon {
  width: 32px;
  height: 32px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--text-primary);
}

.access-option-copy {
  min-width: 0;
  display: grid;
  gap: 7px;
}

.access-option-status,
.access-option-arrow {
  color: var(--text-muted);
}

.access-option-status {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--success);
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}

.credit-balance {
  display: grid;
  grid-template-columns: minmax(210px, 0.7fr) minmax(0, 1.3fr);
  gap: 36px;
  align-self: start;
  padding: 24px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface-3);
}

.credit-balance-value {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 4px;
}

.credit-balance-value strong {
  color: var(--text-primary);
  font-size: 34px;
  font-weight: 720;
  line-height: 1;
}

.credit-balance-value span,
.credit-details span {
  color: var(--text-muted);
  font-size: 12px;
}

.credit-details {
  display: grid;
  align-content: center;
  gap: 6px;
}

.credit-details p {
  margin: 0;
  color: var(--text-secondary);
  font-size: 14px;
  line-height: 1.45;
}

.credit-details span {
  margin-top: 6px;
}

.credit-details a {
  color: var(--text-secondary);
  text-decoration: underline;
  text-underline-offset: 3px;
}

.credit-details a:hover {
  color: var(--text-primary);
}

.credit-details a:focus-visible {
  outline: 2px solid var(--text-muted);
  outline-offset: 2px;
}

.onboarding-error-slot {
  min-height: 18px;
}

.onboarding-error {
  margin: 0;
  color: var(--error);
  font-size: 13px;
  line-height: 18px;
}

.onboarding-actions {
  height: 42px;
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 16px;
}

.onboarding-actions > .secondary-action,
.onboarding-actions > span {
  grid-column: 1;
  justify-self: start;
}

.onboarding-actions > .primary-actions {
  grid-column: 2;
  justify-self: end;
}

.primary-actions,
.credit-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 14px;
}

.primary-action,
.secondary-action,
.text-action {
  min-height: 40px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 10px 14px;
  border-radius: 8px;
  font: inherit;
  font-size: 13px;
  font-weight: 650;
  cursor: pointer;
}

.primary-action {
  border: 1px solid var(--text-primary);
  background: var(--text-primary);
  color: var(--bg-primary);
}

.next-action {
  min-width: 72px;
  min-height: 44px;
  padding: 11px 18px;
}

.secondary-action {
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-secondary);
}

.text-action {
  border: 0;
  background: transparent;
  color: var(--text-muted);
}

.secondary-action:hover,
.text-action:hover {
  color: var(--text-primary);
  background: var(--interactive-hover);
}

.primary-action:disabled,
.secondary-action:disabled,
.text-action:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.progress-dots {
  width: 100%;
  height: 18px;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  align-items: center;
}

.progress-dots-track {
  grid-column: 2;
  justify-self: center;
  display: flex;
  align-items: center;
  gap: 8px;
}

.progress-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--surface-18);
}

.progress-dot.active {
  background: var(--text-primary);
}

@media (max-width: 820px) {
  .onboarding-page {
    grid-template-rows: 540px 18px 42px 18px;
    align-content: start;
    padding-top: 12px;
  }

  .onboarding-stage {
    height: 540px;
  }

  .onboarding-step {
    grid-template-rows: 150px minmax(0, 1fr);
  }

  .step-heading h1 {
    font-size: 28px;
  }

  .value-grid,
  .access-grid {
    grid-template-columns: 1fr;
    gap: 12px;
  }

  .value-item {
    min-height: 118px;
    grid-template-columns: 24px minmax(0, 1fr);
    gap: 6px 12px;
  }

  .value-item span {
    grid-column: 2;
  }

  .access-option {
    min-height: 118px;
  }

  .credit-balance {
    grid-template-columns: 1fr;
    gap: 22px;
  }
}

@media (max-width: 540px) {
  .onboarding-page {
    grid-template-rows: 570px 18px 42px 18px;
  }

  .onboarding-stage {
    height: 570px;
  }

  .onboarding-step {
    grid-template-rows: 190px minmax(0, 1fr);
  }

  .step-heading h1 {
    font-size: 25px;
  }

  .step-heading p {
    font-size: 14px;
  }

  .onboarding-actions {
    height: 42px;
    grid-template-columns: minmax(0, 1fr) auto;
  }

  .onboarding-actions > span {
    display: block;
  }

  .onboarding-actions > .secondary-action {
    align-self: center;
  }

  .onboarding-actions > .primary-actions {
    grid-column: 2;
    justify-self: end;
    width: auto;
  }

  .credit-actions {
    flex-direction: row;
    gap: 8px;
  }

  .primary-action,
  .secondary-action,
  .text-action {
    width: auto;
    padding-right: 12px;
    padding-left: 12px;
  }
}

@media (max-width: 360px) {
  .onboarding-page:has(.credit-actions) {
    grid-template-rows: 570px 18px 94px 18px;
  }

  .onboarding-actions:has(.credit-actions) {
    height: 94px;
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: 40px 40px;
    align-content: space-between;
  }

  .onboarding-actions:has(.credit-actions) > .secondary-action {
    grid-column: 1;
    grid-row: 1;
  }

  .onboarding-actions > .credit-actions {
    grid-column: 1;
    grid-row: 2;
    width: 100%;
  }

  .credit-actions > * {
    flex: 1 1 0;
  }
}

@media (prefers-reduced-motion: reduce) {
  .access-option {
    transition: none;
  }
}
</style>
