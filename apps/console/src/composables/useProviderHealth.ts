import { ref, onMounted, onUnmounted } from 'vue'
import { getRuntimeConfig } from '@/lib/runtimeConfig'

/**
 * Provider health composable.
 *
 * Polls GET /api/provider_health every 60s and exposes reactive status for the
 * four AI platforms. Backend response is shared across all users (account-wide
 * uptime signal), so a single shared state per-tab is appropriate.
 *
 * Multiple components mounting this composable share the same poll loop via
 * a module-level singleton, so the cached endpoint is polled once per tab.
 */

export type ProviderId = 'perplexity' | 'openai' | 'grok' | 'gemini'
export type ProviderStatusLabel = 'operational' | 'unstable' | 'down' | 'unknown'

export interface ProviderStatus {
  status: ProviderStatusLabel
  error_rate: number | null
  sample_size: number
  runs_considered: number
  last_seen_at: string | null
}

export interface ProviderHealthPayload {
  providers: Record<ProviderId, ProviderStatus>
  computed_at: string
}

const PLATFORMS: ProviderId[] = ['perplexity', 'openai', 'grok', 'gemini']
const POLL_MS = 60_000

function emptyPayload(): ProviderHealthPayload {
  const providers = {} as Record<ProviderId, ProviderStatus>
  for (const p of PLATFORMS) {
    providers[p] = {
      status: 'unknown',
      error_rate: null,
      sample_size: 0,
      runs_considered: 0,
      last_seen_at: null,
    }
  }
  return { providers, computed_at: new Date().toISOString() }
}

// Module-level shared state: all consumers see the same polling result.
const health = ref<ProviderHealthPayload>(emptyPayload())
const loaded = ref(false)
let timer: number | null = null
let refCount = 0
let inflight: Promise<void> | null = null

async function fetchHealth(): Promise<void> {
  const engineApiBase = getRuntimeConfig().engineApiUrl
  if (!engineApiBase) return
  if (inflight) return inflight
  inflight = (async () => {
    try {
      const resp = await fetch(`${engineApiBase}/api/provider_health`, {
        headers: { Accept: 'application/json' },
      })
      if (!resp.ok) return
      const data = (await resp.json()) as ProviderHealthPayload
      if (data && data.providers) {
        health.value = data
        loaded.value = true
      }
    } catch {
      // Status endpoint failures are non-fatal: keep the previous payload.
    } finally {
      inflight = null
    }
  })()
  return inflight
}

function platformLabel(p: ProviderId): string {
  switch (p) {
    case 'perplexity': return 'Perplexity'
    case 'openai': return 'ChatGPT'
    case 'grok': return 'Grok'
    case 'gemini': return 'Gemini'
  }
}

export function useProviderHealth() {
  function getStatus(platform: ProviderId): ProviderStatus {
    return health.value.providers[platform] ?? {
      status: 'unknown',
      error_rate: null,
      sample_size: 0,
      runs_considered: 0,
      last_seen_at: null,
    }
  }

  /** Human-readable inline warning for a platform, or null when no warning needed. */
  function getMessage(platform: ProviderId): string | null {
    const s = getStatus(platform).status
    const name = platformLabel(platform)
    if (s === 'unstable') return `${name} is currently unstable. Some prompts may fail.`
    if (s === 'down') return `${name} is currently down. Most prompts will fail.`
    return null
  }

  onMounted(() => {
    refCount += 1
    // Kick an immediate fetch on first mount so the UI has data fast.
    fetchHealth()
    if (timer === null) {
      timer = window.setInterval(fetchHealth, POLL_MS)
    }
  })

  onUnmounted(() => {
    refCount = Math.max(0, refCount - 1)
    if (refCount === 0 && timer !== null) {
      clearInterval(timer)
      timer = null
    }
  })

  return {
    health,
    loaded,
    getStatus,
    getMessage,
    platformLabel,
    PLATFORMS,
  }
}
