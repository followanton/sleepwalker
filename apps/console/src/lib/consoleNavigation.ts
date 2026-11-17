import type { ConsoleResultType } from './consoleRoutes'

const HISTORY_MARKER = 'sleepwalker-console-v1'

export interface ConsoleRouteHistoryState {
  marker: typeof HISTORY_MARKER
  kind: 'route'
}

export interface ConsoleResultHistoryState {
  marker: typeof HISTORY_MARKER
  kind: 'result'
  resultType: ConsoleResultType
  sessionNonce: string
  resultKey: string
}

export type ConsoleHistoryState = ConsoleRouteHistoryState | ConsoleResultHistoryState

export function routeHistoryState(): ConsoleRouteHistoryState {
  return { marker: HISTORY_MARKER, kind: 'route' }
}

function secureNavigationKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') {
    const bytes = crypto.getRandomValues(new Uint8Array(16))
    return Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('')
  }
  throw new Error('Secure browser randomness is unavailable.')
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === 'object' && !Array.isArray(value))
}

export class SessionResultRegistry<T> {
  private sessionNonce: string | null = null
  private readonly targets = new Map<string, T>()

  constructor(
    private readonly createKey: () => string = secureNavigationKey,
    private readonly maxEntries = 100,
  ) {
    if (!Number.isInteger(maxEntries) || maxEntries < 1) {
      throw new Error('Result navigation registry must retain at least one entry.')
    }
  }

  startSession(): void {
    this.targets.clear()
    this.sessionNonce = this.createKey()
  }

  clearSession(): void {
    this.targets.clear()
    this.sessionNonce = null
  }

  register(resultType: ConsoleResultType, target: T): ConsoleResultHistoryState {
    if (!this.sessionNonce) throw new Error('Result navigation requires an authenticated session.')
    const resultKey = this.createKey()
    if (this.targets.size >= this.maxEntries) {
      const oldestKey = this.targets.keys().next().value
      if (oldestKey) this.targets.delete(oldestKey)
    }
    this.targets.set(resultKey, target)
    return {
      marker: HISTORY_MARKER,
      kind: 'result',
      resultType,
      sessionNonce: this.sessionNonce,
      resultKey,
    }
  }

  resolve(resultType: ConsoleResultType, state: unknown): T | null {
    if (!this.sessionNonce || !isRecord(state)) return null
    if (state.marker !== HISTORY_MARKER || state.kind !== 'result') return null
    if (state.resultType !== resultType || state.sessionNonce !== this.sessionNonce) return null
    if (typeof state.resultKey !== 'string' || state.resultKey.length > 128) return null
    return this.targets.get(state.resultKey) ?? null
  }
}
