import { createApp, nextTick, type App } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ActivityLogs from './ActivityLogs.vue'
import { usageSummary } from '@/composables/useUsageSummary'

vi.mock('@/composables/useUsageSummary', async () => {
  const { ref } = await import('vue')
  return { usageSummary: ref(null), usageSummaryError: ref(''), usageSummaryLoading: ref(false), loadUsageSummary: vi.fn() }
})
vi.mock('vue-echarts', () => ({ default: { props: ['option'], template: '<div class="chart-fixture" />' } }))

let app: App
let host: HTMLDivElement
beforeEach(() => {
  vi.useFakeTimers()
  vi.setSystemTime(new Date('2026-09-11T00:05:00Z'))
  host = document.createElement('div')
  document.body.append(host)
})
afterEach(() => { app?.unmount(); host.remove(); vi.useRealTimers() })

function mount(summary: any) {
  usageSummary.value = summary
  app = createApp(ActivityLogs)
  app.mount(host)
}

describe('actual credit usage', () => {
  it('uses full-period totals, not the recent sample or reserved credits', () => {
    mount({ credits: { available_credit_units: 7 },
      usage_period: { timezone: 'UTC', daily_usage: [
        { day: '2026-09-10', source: 'api', action_count: 424, settled_credit_units: 3, pending_credit_units: 9 },
      ] }, recent_usage_events: [
        { id: 'partial', created_at: '2026-09-10T23:59:00Z', source: 'api', status: 'settled', credit_units: 9, settled_credit_units: 3 },
        { id: 'released', created_at: '2026-09-10T23:58:00Z', source: 'api', status: 'released', credit_units: 6, settled_credit_units: 0 },
        { id: 'pending', created_at: '2026-09-10T23:57:00Z', source: 'api', status: 'reserved', credit_units: 9, settled_credit_units: 0 },
      ] })
    expect(Array.from(host.querySelectorAll('.metric-card strong'), el => el.textContent)).toEqual(['3', '0', '424', '0'])
    expect(Array.from(host.querySelectorAll('.request-row'), row => row.children[3].textContent)).toEqual(['3', '0', '0'])
    expect(host.querySelectorAll('.chart-fixture')).toHaveLength(2)
  })

  it('does not present a missing aggregate as zero usage', async () => {
    mount({ recent_usage_events: [] })
    expect(host.textContent).toContain('Usage totals unavailable.')
    expect(host.querySelector('.metric-card strong')?.textContent).toBe('-')
    usageSummary.value = { usage_period: { daily_usage: [] }, recent_usage_events: [] } as any
    await nextTick()
    expect(host.querySelector('.metric-card strong')?.textContent).toBe('0')
  })
})
