import { describe, expect, it } from 'vitest'
import {
  beginUserSession,
  getUserSessionSnapshot,
  invalidateUserSession,
  isUserSessionCurrent,
} from './sessionState'

describe('user session generations', () => {
  it('invalidates async work from a previous user', () => {
    const userA = beginUserSession('user-a')
    expect(isUserSessionCurrent(userA)).toBe(true)

    invalidateUserSession()
    const userB = beginUserSession('user-b')

    expect(isUserSessionCurrent(userA)).toBe(false)
    expect(isUserSessionCurrent(userB)).toBe(true)
    expect(getUserSessionSnapshot()).toEqual(userB)
  })
})
