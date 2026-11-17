<template>
  <section class="console-page">
    <header class="console-page-header">
      <div>
        <h1>Activity logs</h1>
        <p>Credit usage and recorded actions for the last 30 days (UTC).</p>
      </div>
      <button class="console-link-btn" type="button" :disabled="loading" @click="load">
        <RefreshCw :size="14" :class="{ spinning: loading }" />
        <span>Refresh</span>
      </button>
    </header>

    <div v-if="error" class="console-error">{{ error }}</div>

    <div class="metric-grid">
      <div class="metric-card">
        <span>Credit usage</span>
        <strong>{{ usage?.usage_period ? formatCreditAmount(creditsUsed30d) : '-' }}</strong>
        <small v-if="availableCredits">Available: {{ availableCredits }}</small>
        <small v-else>Last 30 days</small>
      </div>
      <div class="metric-card">
        <span>MCP actions</span>
        <strong>{{ usage?.usage_period ? sourceCounts.MCP : '-' }}</strong>
        <small>Last 30 days</small>
      </div>
      <div class="metric-card">
        <span>API actions</span>
        <strong>{{ usage?.usage_period ? sourceCounts.API : '-' }}</strong>
        <small>Last 30 days</small>
      </div>
      <div class="metric-card">
        <span>CLI actions</span>
        <strong>{{ usage?.usage_period ? sourceCounts.CLI : '-' }}</strong>
        <small>Last 30 days</small>
      </div>
    </div>

    <div v-if="loading && !usage" class="console-muted">Loading activity...</div>

    <div class="charts-grid">
      <article class="chart-panel">
        <div class="chart-panel-header">
          <div>
            <h2>Credit usage</h2>
            <p>Credits used after refunds, by source.</p>
          </div>
        </div>
        <div v-if="loading && !usage" class="empty-chart">Loading credit usage...</div>
        <div v-else-if="hasCreditUsage" class="chart-shell">
          <v-chart
            class="activity-chart"
            :option="creditUsageOption"
            :init-options="chartInitOptions"
            autoresize
          />
        </div>
        <div v-else-if="!usage?.usage_period" class="empty-chart">Usage totals unavailable.</div>
        <div v-else class="empty-chart">No credit usage in the last 30 days.</div>
      </article>

      <article class="chart-panel">
        <div class="chart-panel-header">
          <div>
            <h2>Recorded actions</h2>
            <p>Actions by source over the last 30 days.</p>
          </div>
        </div>
        <div v-if="loading && !usage" class="empty-chart">Loading actions...</div>
        <div v-else-if="hasRequestActivity" class="chart-shell">
          <v-chart
            class="activity-chart"
            :option="requestVolumeOption"
            :init-options="chartInitOptions"
            autoresize
          />
        </div>
        <div v-else-if="!usage?.usage_period" class="empty-chart">Usage totals unavailable.</div>
        <div v-else class="empty-chart">No recorded actions in the last 30 days.</div>
      </article>
    </div>

    <section class="request-table">
      <div class="request-table-header">
        <div>
          <h2>Recent actions</h2>
          <p>Latest recorded actions across Sleepwalker.</p>
        </div>
      </div>

      <div class="request-table-grid request-table-head">
        <span>Time</span>
        <span>Source</span>
        <span>Action</span>
        <span>Credits used</span>
        <span>Status</span>
      </div>

      <div v-if="loading && !usage" class="request-empty">
        Loading recent actions...
      </div>
      <div v-else-if="recentRequestRows.length === 0" class="request-empty">
        No recent actions yet.
      </div>
      <div
        v-for="event in recentRequestRows"
        v-else
        :key="event.id || `${event.created_at}-${event.action_name}`"
        class="request-table-grid request-row"
      >
        <span>{{ formatDate(event.created_at) }}</span>
        <span>{{ sourceLabel(event.source) }}</span>
        <span class="request-action">{{ actionLabel(event.action_name || event.event_type) }}</span>
        <span>{{ event.settled_credit_units == null ? '-' : formatCreditAmount(numberValue(event.settled_credit_units)) }}</span>
        <span :class="['status-pill', statusClass(event.status)]">{{ statusLabel(event.status) }}</span>
      </div>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { RefreshCw } from 'lucide-vue-next'
import { use } from 'echarts/core'
import { BarChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import { SVGRenderer } from 'echarts/renderers'
import type { EChartsOption } from 'echarts'
import VChart from 'vue-echarts'
import {
  loadUsageSummary,
  usageSummary as usage,
  usageSummaryError as error,
  usageSummaryLoading as loading,
} from '@/composables/useUsageSummary'

use([BarChart, GridComponent, LegendComponent, TooltipComponent, SVGRenderer])

type SourceKey = 'Console' | 'MCP' | 'API' | 'CLI' | 'Scheduler' | 'Other'

interface DayBucket extends Record<SourceKey, number> {
  key: string
  label: string
}

const chartInitOptions = { renderer: 'svg' as const }
const SOURCE_ORDER: SourceKey[] = ['Console', 'MCP', 'API', 'CLI', 'Scheduler', 'Other']
const SOURCE_COLORS: Record<SourceKey, string> = {
  Console: '#a78bfa',
  MCP: '#22c55e',
  API: '#38bdf8',
  CLI: '#f59e0b',
  Scheduler: '#f43f5e',
  Other: '#71717a',
}

const requestEvents30d = computed(() => {
  return (usage.value?.recent_usage_events || [])
    .filter(event => isWithinLast30Days(event.created_at))
    .sort((a, b) => dateTime(b.created_at) - dateTime(a.created_at))
})

const recentRequestRows = computed(() => requestEvents30d.value.slice(0, 10))

const availableCredits = computed(() => {
  const value = usage.value?.credits?.available_credit_units
  if (value === null || value === undefined || value === '') return ''
  return formatCreditAmount(numberValue(value))
})

const dailyUsage = computed(() => usage.value?.usage_period?.daily_usage || [])
const creditsUsed30d = computed(() => dailyUsage.value.reduce(
  (sum, row) => sum + numberValue(row.settled_credit_units), 0,
))

const sourceCounts = computed(() => {
  const counts = createSourceTotals()
  for (const row of dailyUsage.value) counts[sourceLabel(row.source)] += row.action_count
  return counts
})

function aggregateBuckets(kind: 'action_count' | 'settled_credit_units') {
  const buckets = createLast30DayBuckets()
  const byKey = new Map(buckets.map(bucket => [bucket.key, bucket]))
  for (const row of dailyUsage.value) {
    const bucket = byKey.get(row.day)
    if (bucket) bucket[sourceLabel(row.source)] += numberValue(row[kind])
  }
  return buckets
}

const requestBuckets = computed(() => aggregateBuckets('action_count'))
const creditBuckets = computed(() => aggregateBuckets('settled_credit_units'))
const hasRequestActivity = computed(() => Object.values(sourceCounts.value).some(count => count > 0))
const hasCreditUsage = computed(() => creditsUsed30d.value > 0)

const requestVolumeOption = computed<EChartsOption>(() => {
  return buildBarOption(requestBuckets.value, 'Actions', value => `${value}`, true)
})

const creditUsageOption = computed<EChartsOption>(() => {
  return buildBarOption(creditBuckets.value, 'Credits', value => formatCreditAmount(value), true)
})

onMounted(() => {
  if (!usage.value) void loadUsageSummary()
})

async function load() {
  try {
    await loadUsageSummary({ force: true })
  } catch {
    // Shared usage state stores the user-facing error.
  }
}

function buildBarOption(
  buckets: DayBucket[],
  unitLabel: string,
  valueFormatter: (value: number) => string,
  stacked: boolean,
): EChartsOption {
  const activeSources = SOURCE_ORDER.filter(source => buckets.some(bucket => bucket[source] > 0))
  const seriesSources = activeSources.length > 0 ? activeSources : SOURCE_ORDER.slice(0, 4)
  const axisMax = paddedAxisMax(maxBucketValue(buckets, seriesSources, stacked), unitLabel)

  return {
    color: seriesSources.map(source => SOURCE_COLORS[source]),
    tooltip: {
      trigger: 'axis',
      confine: true,
      appendToBody: true,
      axisPointer: { type: 'shadow' },
      formatter: (params: any) => {
        const list = Array.isArray(params) ? params : [params]
        const title = list[0]?.name || ''
        const rows = list
          .filter((item: any) => Number(item.value || 0) > 0)
          .map((item: any) => `${item.marker}${item.seriesName}: ${valueFormatter(Number(item.value || 0))}`)
        return rows.length ? `${title}<br/>${rows.join('<br/>')}` : `${title}: 0 ${unitLabel.toLowerCase()}`
      },
    },
    legend: {
      data: seriesSources,
      textStyle: { color: '#a1a1aa', fontSize: 10 },
      icon: 'circle',
      itemWidth: 8,
      itemHeight: 8,
      bottom: 0,
    },
    grid: { left: 40, right: 16, top: 16, bottom: 46 },
    xAxis: {
      type: 'category',
      data: buckets.map(bucket => bucket.label),
      axisLine: { lineStyle: { color: '#3f3f46' } },
      axisLabel: { color: '#a1a1aa', fontSize: 10, interval: 4 },
    },
    yAxis: {
      type: 'value',
      max: axisMax,
      minInterval: ['Actions', 'Credits'].includes(unitLabel) ? 1 : undefined,
      axisLine: { show: false },
      splitLine: { lineStyle: { color: '#27272a' } },
      axisLabel: { color: '#a1a1aa', fontSize: 10 },
    },
    series: seriesSources.map(source => ({
      name: source,
      type: 'bar',
      stack: stacked ? unitLabel : undefined,
      emphasis: { focus: 'series' },
      data: buckets.map(bucket => Number(bucket[source].toFixed(2))),
      itemStyle: { color: SOURCE_COLORS[source], borderRadius: [2, 2, 0, 0] },
      barWidth: stacked ? '80%' : undefined,
      barMaxWidth: stacked ? 22 : 14,
    })),
  }
}

function maxBucketValue(buckets: DayBucket[], sources: SourceKey[], stacked: boolean): number {
  if (stacked) {
    return buckets.reduce((max, bucket) => {
      const total = sources.reduce((sum, source) => sum + bucket[source], 0)
      return Math.max(max, total)
    }, 0)
  }

  return buckets.reduce((max, bucket) => {
    return Math.max(max, ...sources.map(source => bucket[source]))
  }, 0)
}

function paddedAxisMax(maxValue: number, unitLabel: string): number | undefined {
  if (maxValue <= 0) return undefined
  if (unitLabel === 'Actions') {
    return Math.max(2, Math.ceil(maxValue + 1))
  }
  if (unitLabel === 'Credits') {
    return Math.max(2, Math.ceil(maxValue * 1.25))
  }
  return Number((maxValue * 1.25).toFixed(2))
}

function createSourceTotals(): Record<SourceKey, number> {
  return {
    Console: 0,
    MCP: 0,
    API: 0,
    CLI: 0,
    Scheduler: 0,
    Other: 0,
  }
}

function createLast30DayBuckets(): DayBucket[] {
  const today = new Date()
  today.setUTCHours(0, 0, 0, 0)

  return Array.from({ length: 30 }, (_, index) => {
    const date = new Date(today)
    date.setUTCDate(today.getUTCDate() - (29 - index))
    return {
      key: dayKey(date.toISOString()) || '',
      label: date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', timeZone: 'UTC' }),
      Console: 0,
      MCP: 0,
      API: 0,
      CLI: 0,
      Scheduler: 0,
      Other: 0,
    }
  })
}

function sourceLabel(value?: string | null): SourceKey {
  const normalized = (value || '').trim().toLowerCase()
  if (['mcp', 'mcp_server', 'connector'].includes(normalized)) return 'MCP'
  if (['api', 'public_api', 'rest'].includes(normalized)) return 'API'
  if (['cli', 'command_line'].includes(normalized)) return 'CLI'
  if (['scheduler', 'scheduled', 'cron'].includes(normalized)) return 'Scheduler'
  if (['dashboard', 'console', 'web', 'saved_test', 'frontend', 'app'].includes(normalized)) return 'Console'
  return normalized ? 'Other' : 'Console'
}

function actionLabel(value?: string | null): string {
  if (!value) return 'Request'
  return value
    .replace(/[._-]+/g, ' ')
    .split(' ')
    .filter(Boolean)
    .map(part => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ')
}

function statusLabel(value?: string | null): string {
  const normalized = (value || '').toLowerCase()
  if (['settled', 'completed', 'success', 'pass', 'posted'].includes(normalized)) return 'Completed'
  if (['estimated', 'reserved', 'pending', 'queued', 'running'].includes(normalized)) return 'Pending'
  if (['refunded', 'released'].includes(normalized)) return 'Refunded'
  if (['failed', 'error', 'cancelled', 'canceled', 'void'].includes(normalized)) return 'Failed'
  return 'Unknown'
}

function statusClass(value?: string | null): string {
  const normalized = (value || '').toLowerCase()
  if (['completed', 'success', 'settled', 'pass', 'posted'].includes(normalized)) return 'ok'
  if (['estimated', 'queued', 'running', 'reserved', 'pending'].includes(normalized)) return 'pending'
  if (['refunded', 'released'].includes(normalized)) return 'refunded'
  if (['failed', 'error', 'cancelled', 'canceled', 'void'].includes(normalized)) return 'bad'
  return ''
}

function formatDate(value?: string | null): string {
  if (!value) return 'No timestamp'
  return new Date(value).toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function formatCreditAmount(value: number): string {
  if (!Number.isFinite(value)) return '0'
  if (Math.abs(value) < 0.005) return '0'
  return Number.isInteger(value) ? String(value) : value.toFixed(2)
}

function numberValue(value?: string | number | null): number {
  if (value === null || value === undefined || value === '') return 0
  const parsed = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(parsed) ? parsed : 0
}

function isWithinLast30Days(value?: string | null): boolean {
  const timestamp = dateTime(value)
  if (!timestamp) return false
  const cutoff = new Date()
  cutoff.setUTCHours(0, 0, 0, 0)
  cutoff.setUTCDate(cutoff.getUTCDate() - 29)
  return timestamp >= cutoff.getTime()
}

function dateTime(value?: string | null): number {
  if (!value) return 0
  const timestamp = new Date(value).getTime()
  return Number.isFinite(timestamp) ? timestamp : 0
}

function dayKey(value?: string | null): string | null {
  if (!value) return null
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return null
  return date.toISOString().slice(0, 10)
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

.console-page-header h1 {
  margin: 0;
  color: var(--text-primary);
  font-size: 24px;
  font-weight: 750;
  line-height: 1.1;
}

.console-page-header p {
  margin: 6px 0 0;
  color: var(--text-secondary);
  font-size: 14px;
}

.console-link-btn {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  min-height: 32px;
  padding: 0 10px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: var(--surface-2);
  color: var(--text-secondary);
  font: inherit;
  font-size: 13px;
  cursor: pointer;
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

.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.metric-card {
  display: grid;
  gap: 6px;
  min-height: 118px;
  padding: 16px 18px;
  border: 0;
  border-radius: 14px;
  background: var(--surface-4);
}

.metric-card:first-child {
  background: linear-gradient(180deg, var(--surface-5) 0%, var(--surface-3) 100%);
}

.metric-card span {
  color: var(--text-muted);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.09em;
  line-height: 1.25;
  text-transform: uppercase;
}

.metric-card strong {
  color: var(--text-primary);
  font-size: 38px;
  font-weight: 750;
  letter-spacing: -0.04em;
  line-height: 0.95;
}

.metric-card small {
  align-self: end;
  color: var(--text-muted);
  font-size: 12px;
}

.charts-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.chart-panel,
.request-table {
  min-width: 0;
  border: 0;
  border-radius: 14px;
  background: var(--surface-4);
}

.chart-panel {
  display: grid;
  gap: 12px;
  padding: 16px;
}

.chart-panel-header,
.request-table-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.chart-panel h2,
.request-table h2 {
  margin: 0;
  color: var(--text-primary);
  font-size: 15px;
  font-weight: 750;
}

.chart-panel p,
.request-table p {
  margin: 4px 0 0;
  color: var(--text-muted);
  font-size: 12px;
  line-height: 1.45;
}

.chart-shell {
  height: 260px;
  min-width: 0;
}

.activity-chart {
  width: 100%;
  height: 100%;
}

.empty-chart,
.console-error,
.console-muted,
.request-empty {
  padding: 14px 16px;
  border: 1px solid var(--border);
  border-radius: 12px;
  color: var(--text-muted);
  font-size: 13px;
}

.empty-chart {
  display: grid;
  min-height: 260px;
  place-items: center;
  border-style: dashed;
}

.console-error {
  color: var(--error);
  border-color: rgba(239, 68, 68, 0.28);
  background: rgba(239, 68, 68, 0.08);
}

.request-table {
  padding: 16px;
  overflow: hidden;
}

.request-table-header {
  padding: 0 0 12px;
  border-bottom: 0;
}

.request-table-grid {
  box-sizing: border-box;
  display: grid;
  grid-template-columns:
    minmax(150px, 0.8fr)
    repeat(3, minmax(0, 1fr))
    minmax(120px, 0.8fr);
  gap: 12px;
  align-items: center;
}

.request-table-head {
  padding: 0 12px 4px;
  border-bottom: 0;
  color: var(--text-muted);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.08em;
  line-height: 1.25;
  text-transform: uppercase;
}

.request-table-head span {
  min-width: 0;
  white-space: nowrap;
}

.request-table-head span:nth-child(2),
.request-table-head span:nth-child(3),
.request-table-head span:nth-child(4),
.request-table-head span:nth-child(5),
.request-table-grid > span:nth-child(2),
.request-table-grid > span:nth-child(3),
.request-table-grid > span:nth-child(4),
.request-table-grid > span:nth-child(5) {
  justify-self: center;
  width: 100%;
  text-align: center;
}

.request-row {
  margin-top: 10px;
  padding: 12px;
  border-bottom: 0;
  border-radius: 12px;
  background: var(--surface-2);
  color: var(--text-secondary);
  font-size: 13px;
}

.request-row:last-child {
  border-bottom: none;
}

.request-action {
  width: 100%;
  min-width: 0;
  overflow: hidden;
  color: var(--text-primary);
  text-align: center;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.request-empty {
  margin: 16px;
  border-style: dashed;
  text-align: center;
}

.status-pill {
  justify-self: center;
  padding: 3px 7px;
  border-radius: 999px;
  color: var(--text-muted);
  background: var(--surface-5);
  font-size: 11px;
  font-weight: 700;
  text-transform: capitalize;
}

.status-pill.ok {
  color: #22c55e;
  background: rgba(34, 197, 94, 0.12);
}

.status-pill.pending {
  color: #f59e0b;
  background: rgba(245, 158, 11, 0.12);
}

.status-pill.refunded {
  color: #38bdf8;
  background: rgba(56, 189, 248, 0.12);
}

.status-pill.bad {
  color: #ef4444;
  background: rgba(239, 68, 68, 0.12);
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 1024px) {
  .metric-grid,
  .charts-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 768px) {
  .console-page-header {
    align-items: stretch;
    flex-direction: column;
  }

  .metric-grid,
  .charts-grid {
    grid-template-columns: 1fr;
  }

  .request-table {
    overflow-x: auto;
  }

  .request-table-grid {
    min-width: 1048px;
  }

  .console-link-btn {
    align-self: flex-start;
  }
}
</style>
