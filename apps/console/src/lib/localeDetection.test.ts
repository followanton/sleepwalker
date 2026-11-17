import { describe, expect, it } from 'vitest'
import { detectLocaleFromUrl } from './localeDetection'

describe('detectLocaleFromUrl', () => {
  it('does not treat ordinary path prefixes as language segments', () => {
    expect(detectLocaleFromUrl('https://www.example.com/articles/product-review')).toEqual({
      language: 'en',
      country: 'US',
      confidence: 'low',
    })
  })

  it('detects language-only paths when the locale is a complete segment', () => {
    expect(detectLocaleFromUrl('https://example.com/ar/product-review')).toEqual({
      language: 'ar',
      country: 'SA',
      confidence: 'medium',
    })
  })

  it('detects language-country paths only when the locale is a complete segment', () => {
    expect(detectLocaleFromUrl('https://example.com/en-us/products')).toEqual({
      language: 'en',
      country: 'US',
      confidence: 'high',
    })
    expect(detectLocaleFromUrl('https://example.com/en-usability')).toEqual({
      language: 'en',
      country: 'US',
      confidence: 'low',
    })
  })

  it('still detects country-code TLDs', () => {
    expect(detectLocaleFromUrl('https://acme-outdoor.nl/products')).toEqual({
      language: 'nl',
      country: 'NL',
      confidence: 'medium',
    })
  })

  it.each([
    ['https://et.example.com/products', 'high'],
    ['https://example.com/et-ee/products', 'high'],
    ['https://example.com/et/products', 'medium'],
    ['https://example.ee/products', 'medium'],
  ] as const)('detects Estonian locale from %s', (url, confidence) => {
    expect(detectLocaleFromUrl(url)).toEqual({
      language: 'et',
      country: 'EE',
      confidence,
    })
  })
})
