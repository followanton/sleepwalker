import { describe, expect, it } from 'vitest'
import {
  COUNTRY_OPTIONS,
  DEFAULT_COUNTRY_BY_LANGUAGE,
  formatMarketContext,
  LANGUAGE_OPTIONS,
  SUPPORTED_COUNTRY_CODES,
  SUPPORTED_LANGUAGE_CODES,
} from './marketOptions'

describe('market options', () => {
  it('exposes Estonian and Estonia as a complete locale pair', () => {
    expect(LANGUAGE_OPTIONS).toContainEqual({ code: 'et', name: 'Estonian' })
    expect(COUNTRY_OPTIONS).toContainEqual({ code: 'EE', name: 'Estonia' })
    expect(SUPPORTED_LANGUAGE_CODES.has('et')).toBe(true)
    expect(SUPPORTED_COUNTRY_CODES.has('EE')).toBe(true)
    expect(DEFAULT_COUNTRY_BY_LANGUAGE.et).toBe('EE')
    expect(formatMarketContext('et', 'EE')).toBe('Estonian / Estonia')
  })

  it('keeps locale codes unique and every language default supported', () => {
    expect(LANGUAGE_OPTIONS).toHaveLength(31)
    expect(COUNTRY_OPTIONS).toHaveLength(66)
    expect(new Set(LANGUAGE_OPTIONS.map(option => option.code)).size).toBe(LANGUAGE_OPTIONS.length)
    expect(new Set(COUNTRY_OPTIONS.map(option => option.code)).size).toBe(COUNTRY_OPTIONS.length)

    for (const language of LANGUAGE_OPTIONS) {
      const defaultCountry = DEFAULT_COUNTRY_BY_LANGUAGE[language.code]
      expect(defaultCountry, `missing default country for ${language.code}`).toBeTruthy()
      expect(SUPPORTED_COUNTRY_CODES.has(defaultCountry)).toBe(true)
    }
  })

})
