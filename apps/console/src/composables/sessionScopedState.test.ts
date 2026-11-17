import { beforeEach, describe, expect, it, vi } from 'vitest'

const { fetchEngineJson } = vi.hoisted(() => ({ fetchEngineJson: vi.fn() }))

vi.mock('@/lib/engineApi', () => ({ fetchEngineJson }))

import {
  clearUsageSummary,
  loadUsageSummary,
  usageSummary,
  usageSummaryLoading,
} from './useUsageSummary'
import {
  clearAccessCredentials,
  loadMcpTokens,
  mcpTokens,
  mcpTokensLoaded,
  loadApiKeys,
  apiKeys,
  apiKeysLoaded,
} from './useAccessCredentials'
import { beginUserSession, invalidateUserSession } from '@/lib/sessionState'

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(next => { resolve = next })
  return { promise, resolve }
}

beforeEach(() => {
  fetchEngineJson.mockReset()
  clearUsageSummary()
  clearAccessCredentials()
  invalidateUserSession()
})

describe('session-scoped composable state', () => {
  it('does not commit a previous account usage response after logout', async () => {
    const pending = deferred<{ credits: { available_credit_units: number } }>()
    fetchEngineJson.mockReturnValueOnce(pending.promise)
    beginUserSession('user-a')

    const request = loadUsageSummary()
    clearUsageSummary()
    invalidateUserSession()
    beginUserSession('user-b')
    pending.resolve({ credits: { available_credit_units: 99 } })
    await request

    expect(usageSummary.value).toBeNull()
    expect(usageSummaryLoading.value).toBe(false)
  })

  it.each([
    ['MCP', loadMcpTokens, mcpTokens, mcpTokensLoaded],
    ['API', loadApiKeys, apiKeys, apiKeysLoaded],
  ] as const)('does not commit previous account %s metadata after logout', async (_name, load, records, loaded) => {
    const pending = deferred<{ tokens: Array<Record<string, unknown>> }>()
    fetchEngineJson.mockReturnValueOnce(pending.promise)
    beginUserSession('user-a')

    const request = load()
    clearAccessCredentials()
    invalidateUserSession()
    beginUserSession('user-b')
    const rows = [{
        id: 'token-a',
        name: 'Old account',
        token_prefix: 'sw_mcp_live_old',
        scopes: ['reports:read'],
        status: 'active',
        created_at: null,
        last_used_at: null,
        expires_at: null,
        revoked_at: null,
      }]
    pending.resolve({ tokens: rows, keys: rows } as { tokens: Array<Record<string, unknown>> })
    await request

    expect(records.value).toEqual([])
    expect(loaded.value).toBe(false)
  })
})
