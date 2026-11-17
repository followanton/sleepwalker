import { describe, expect, it } from 'vitest'
import { routeHistoryState, SessionResultRegistry } from './consoleNavigation'

describe('session result navigation', () => {
  it('resolves only state issued by the active session', () => {
    let key = 0
    const registry = new SessionResultRegistry<{ id: string }>(() => `key-${++key}`)
    registry.startSession()
    const state = registry.register('content', { id: 'private-test-id' })

    expect(state).not.toHaveProperty('testId')
    expect(registry.resolve('content', state)).toEqual({ id: 'private-test-id' })
    expect(registry.resolve('visibility', state)).toBeNull()
    expect(registry.resolve('content', { ...state, resultKey: 'fabricated' })).toBeNull()
    expect(registry.resolve('content', { ...state, resultKey: 'x'.repeat(129) })).toBeNull()
    expect(registry.resolve('content', { ...state, sessionNonce: 'fabricated' })).toBeNull()
  })

  it('invalidates every result target on logout or account change', () => {
    let key = 0
    const registry = new SessionResultRegistry<string>(() => `key-${++key}`)
    registry.startSession()
    const oldState = registry.register('visibility', 'user-a-result')
    registry.clearSession()
    registry.startSession()

    expect(registry.resolve('visibility', oldState)).toBeNull()
  })

  it('uses a minimal marker for ordinary route entries', () => {
    expect(routeHistoryState()).toEqual({ marker: 'sleepwalker-console-v1', kind: 'route' })
  })

  it('bounds retained targets for long-running sessions', () => {
    let key = 0
    const registry = new SessionResultRegistry<number>(() => `key-${++key}`, 2)
    registry.startSession()
    const first = registry.register('content', 1)
    registry.register('content', 2)
    const third = registry.register('content', 3)

    expect(registry.resolve('content', first)).toBeNull()
    expect(registry.resolve('content', third)).toBe(3)
  })
})
