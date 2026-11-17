import { describe, expect, it } from 'vitest'
import { creditNumber, formatCreditBalance, formatCredits, isUnlimitedCreditBalance } from './credits'

describe('credit formatting', () => {
  it('shows very large balances as unlimited', () => {
    expect(formatCreditBalance(1_000_000)).toBe('Unlimited')
    expect(formatCreditBalance(999_998)).toBe('Unlimited')
    expect(formatCreditBalance(25_000_000.5)).toBe('Unlimited')
    expect(isUnlimitedCreditBalance(100_000)).toBe(true)
  })

  it('shows smaller balances as numbers', () => {
    expect(formatCreditBalance(99_994)).toBe('99,994')
    expect(formatCreditBalance(12.5)).toBe('12.50')
    expect(formatCreditBalance(0)).toBe('0')
    expect(isUnlimitedCreditBalance(99_999.99)).toBe(false)
  })

  it('shows an unknown balance as a placeholder', () => {
    expect(formatCreditBalance(null)).toBe('--')
    expect(formatCreditBalance(undefined)).toBe('--')
    expect(formatCreditBalance(Number.NaN)).toBe('--')
  })

  it('parses API credit values', () => {
    expect(creditNumber('3.25')).toBe(3.25)
    expect(creditNumber('')).toBe(0)
    expect(creditNumber(null)).toBe(0)
    expect(creditNumber('n/a')).toBe(0)
    expect(formatCredits(0.001)).toBe('0')
  })
})
