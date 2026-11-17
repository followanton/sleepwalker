import { ref } from 'vue'
import { fetchEngineJson } from '@/lib/engineApi'
import { getUserSessionSnapshot, isUserSessionCurrent } from '@/lib/sessionState'

export interface UsageEvent {
  id?: string
  created_at?: string | null
  source?: string | null
  action_name?: string | null
  event_type?: string | null
  credit_units?: string | number | null
  settled_credit_units?: string | number | null
  status?: string | null
}

export interface CreditLedgerRow {
  id?: string
  created_at?: string | null
  entry_type?: string | null
  credit_units?: string | number | null
  action_name?: string | null
  status?: string | null
}

export interface UsageSummary {
  usage_period?: {
    since: string
    timezone: 'UTC'
    daily_usage: Array<{
      day: string
      source: string
      action_count: number
      settled_credit_units: string | number
      pending_credit_units: string | number
    }>
  }
  credits?: {
    available_credit_units?: string | number | null
    used_credit_units?: string | number | null
  }
  recent_usage_events?: UsageEvent[]
  recent_credit_ledger?: CreditLedgerRow[]
}

export const usageSummary = ref<UsageSummary | null>(null)
export const usageSummaryLoading = ref(false)
export const usageSummaryError = ref('')

let inFlightUsageRequest: Promise<UsageSummary> | null = null
let requestGeneration = 0

export async function loadUsageSummary(options: { force?: boolean; recentLimit?: number } = {}): Promise<UsageSummary> {
  const force = options.force === true
  const recentLimit = Number.isFinite(options.recentLimit) ? Number(options.recentLimit) : 100
  const session = getUserSessionSnapshot()
  if (!session) throw new Error('Please log in again to continue.')

  if (inFlightUsageRequest) return inFlightUsageRequest
  if (usageSummary.value && !force) return usageSummary.value

  usageSummaryLoading.value = true
  usageSummaryError.value = ''
  const generation = requestGeneration

  const request = fetchEngineJson<UsageSummary>(`/v1/usage?recent_limit=${recentLimit}`)
    .then((summary) => {
      if (generation === requestGeneration && isUserSessionCurrent(session)) {
        usageSummary.value = summary
      }
      return summary
    })
    .catch((err) => {
      if (generation === requestGeneration && isUserSessionCurrent(session)) {
        usageSummaryError.value = err instanceof Error ? err.message : 'Failed to load usage.'
      }
      throw err
    })
    .finally(() => {
      if (inFlightUsageRequest === request) inFlightUsageRequest = null
      if (generation === requestGeneration && isUserSessionCurrent(session)) {
        usageSummaryLoading.value = false
      }
    })
  inFlightUsageRequest = request

  return inFlightUsageRequest
}

export function clearUsageSummary() {
  requestGeneration += 1
  usageSummary.value = null
  usageSummaryLoading.value = false
  usageSummaryError.value = ''
  inFlightUsageRequest = null
}
