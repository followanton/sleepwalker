<template>
  <section class="console-page">
    <header class="console-page-header">
      <div>
        <h1>Usage</h1>
        <p>{{ email || 'Your account' }}</p>
      </div>
      <div class="console-page-actions">
        <a class="console-link-btn" :href="creditsDocsUrl" target="_blank" rel="noopener noreferrer">
          <BookOpen :size="14" />
          <span>How credits work</span>
        </a>
        <button class="console-link-btn" type="button" :disabled="loading" @click="load">
          <RefreshCw :size="14" :class="{ spinning: loading }" />
          <span>Refresh</span>
        </button>
      </div>
    </header>

    <div class="usage-grid">
      <div class="usage-card usage-metric-card">
        <div class="usage-card-header">
          <h2>Credits available</h2>
        </div>
        <div class="usage-row-large">
          <strong>{{ usage ? creditsAvailable : '-' }}</strong>
          <span v-if="usage && !unlimited">credits</span>
        </div>
      </div>

      <div class="usage-card">
        <div class="usage-card-header">
          <h2>Credits used</h2>
        </div>
        <div class="usage-row-large">
          <strong>{{ usage ? creditsUsed : '-' }}</strong>
          <span v-if="usage">credits</span>
        </div>
        <div class="usage-meta-row">
          <span>Credits are counted when Sleepwalker actions run.</span>
        </div>
      </div>

      <div class="usage-card">
        <div class="usage-card-header">
          <h2>About credits</h2>
        </div>
        <p class="usage-note">
          Credits measure usage on this instance. Each AI Visibility prompt uses the credit
          rate of its model. An administrator can grant more credits.
        </p>
      </div>
    </div>

    <div v-if="usageError" class="console-error">{{ usageError }}</div>
    <div v-else-if="loading && !usage" class="console-muted">Loading usage...</div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { BookOpen, RefreshCw } from 'lucide-vue-next'
import {
  loadUsageSummary,
  usageSummary as usage,
  usageSummaryError as usageError,
  usageSummaryLoading as loading,
  type CreditLedgerRow,
} from '@/composables/useUsageSummary'
import { creditNumber, formatCreditBalance, formatCredits, isUnlimitedCreditBalance } from '@/lib/credits'
import { docsLink } from '@/lib/runtimeConfig'

defineProps<{
  email?: string
}>()

const creditsDocsUrl = docsLink('self-hosting/credits.md')

const availableCreditUnits = computed(() => creditNumber(usage.value?.credits?.available_credit_units))
const unlimited = computed(() => isUnlimitedCreditBalance(availableCreditUnits.value))
const creditsAvailable = computed(() => formatCreditBalance(availableCreditUnits.value))

const creditsUsed = computed(() => {
  const usageTotal = usage.value?.credits?.used_credit_units
  if (usageTotal !== undefined && usageTotal !== null && usageTotal !== '') {
    return formatCredits(creditNumber(usageTotal))
  }

  const usageEvents = (usage.value?.recent_usage_events || [])
    .map(event => creditNumber(event.credit_units))
    .filter(value => value > 0)

  if (usageEvents.length > 0) {
    return formatCredits(usageEvents.reduce((sum, value) => sum + value, 0))
  }

  const ledgerUsage = (usage.value?.recent_credit_ledger || [])
    .filter(row => isSpentCreditEntry(row))
    .map(row => Math.abs(creditNumber(row.credit_units)))

  return formatCredits(ledgerUsage.reduce((sum, value) => sum + value, 0))
})

onMounted(() => {
  if (!usage.value) void load()
})

async function load() {
  try {
    await loadUsageSummary({ force: true })
  } catch {
    // Shared usage state stores the user-facing error.
  }
}

function isSpentCreditEntry(row: CreditLedgerRow): boolean {
  const entryType = (row.entry_type || '').toLowerCase()
  const status = (row.status || '').toLowerCase()
  if (!['reservation', 'settlement'].includes(entryType)) return false
  if (['released', 'refunded', 'void'].includes(status)) return false
  return creditNumber(row.credit_units) < 0
}
</script>

<style scoped>
.console-page {
  width: 100%;
  max-width: var(--width-content-max);
  margin: 0 auto;
  display: grid;
  gap: 18px;
}

.console-page-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 20px;
}

.console-page-header h1,
.usage-card h2 {
  margin: 0;
  color: var(--text-primary);
}

.console-page-header h1 {
  font-size: 24px;
  font-weight: 750;
  line-height: 1.1;
}

.console-page-header p {
  margin: 6px 0 0;
  color: var(--text-secondary);
  font-size: 14px;
}

.console-page-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.usage-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}

.usage-card {
  display: grid;
  gap: 16px;
  align-content: start;
  min-height: 128px;
  padding: 16px 18px;
  border: 0;
  border-radius: 14px;
  background: var(--surface-4);
}

.usage-metric-card {
  background: linear-gradient(180deg, var(--surface-5) 0%, var(--surface-3) 100%);
}

.usage-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.usage-card h2 {
  color: var(--text-muted);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.09em;
  line-height: 1.25;
  text-transform: uppercase;
}

.usage-meta-row {
  display: grid;
  grid-template-columns: 1fr auto;
  align-items: center;
  gap: 12px;
  color: var(--text-secondary);
  font-size: 13px;
}

.usage-row-large {
  display: flex;
  align-items: baseline;
  gap: 8px;
}

.usage-row-large strong {
  color: var(--text-primary);
  font-size: 38px;
  font-weight: 750;
  letter-spacing: -0.04em;
  line-height: 0.95;
}

.usage-row-large span {
  color: var(--text-muted);
  font-size: 13px;
}

.usage-note {
  margin: 0;
  color: var(--text-muted);
  font-size: 13px;
  line-height: 1.5;
}

.console-link-btn {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  min-height: 32px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: var(--surface-2);
  color: var(--text-secondary);
  font: inherit;
  font-size: 13px;
  padding: 0 10px;
  cursor: pointer;
  text-decoration: none;
}

.console-link-btn:hover:not(:disabled) {
  background: var(--interactive-hover);
  color: var(--text-primary);
}

.console-link-btn:disabled {
  cursor: default;
  opacity: 0.65;
}

.spinning {
  animation: spin 0.9s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.console-error,
.console-muted {
  padding: 14px 16px;
  border: 1px solid var(--border);
  border-radius: 8px;
  color: var(--text-muted);
  font-size: 13px;
}

.console-error {
  color: var(--error);
  border-color: rgba(239, 68, 68, 0.28);
  background: rgba(239, 68, 68, 0.08);
}

@media (max-width: 768px) {
  .console-page-header {
    align-items: stretch;
    flex-direction: column;
  }

  .usage-grid {
    grid-template-columns: 1fr;
  }
}
</style>
