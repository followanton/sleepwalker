import { describe, expect, it } from 'vitest'
import { availablePlatformIds, platformsFromModelCatalog, reconcilePlatformSelection } from './visibilityPlatforms'

describe('visibility platforms from the engine model catalog', () => {
  it('lists only platforms the engine returns, in display order', () => {
    const payload = {
      platforms: {
        openai: [{ id: 'model-a', default: true }],
        perplexity: [{ id: 'model-b', default: true }],
        unknown_platform: [{ id: 'model-c' }],
      },
      roles: {},
    }
    expect(platformsFromModelCatalog(payload)).toEqual(['perplexity', 'openai'])
  })

  it('treats a platform without models as unavailable', () => {
    expect(platformsFromModelCatalog({ platforms: { grok: [], gemini: [{ id: 'model-d' }] } })).toEqual(['gemini'])
    expect(platformsFromModelCatalog({ platforms: {} })).toEqual([])
  })

  it('rejects payloads that are not a model catalog', () => {
    expect(platformsFromModelCatalog(null)).toBeNull()
    expect(platformsFromModelCatalog({ platforms: ['openai'] })).toBeNull()
    expect(platformsFromModelCatalog({ models: {} })).toBeNull()
  })

  it('keeps every platform available while the catalog is unknown', () => {
    expect(availablePlatformIds(null)).toEqual(['perplexity', 'openai', 'grok', 'gemini'])
    expect(availablePlatformIds(['gemini', 'openai'])).toEqual(['openai', 'gemini'])
  })

  it('drops unavailable platforms from a selection', () => {
    expect(reconcilePlatformSelection('perplexity,grok', ['perplexity', 'openai'])).toBe('perplexity')
    expect(reconcilePlatformSelection('grok', ['perplexity', 'openai'])).toBe('perplexity')
    expect(reconcilePlatformSelection('perplexity', ['openai', 'gemini'])).toBe('openai')
    expect(reconcilePlatformSelection('all', ['openai'])).toBe('openai')
    expect(reconcilePlatformSelection('perplexity', [])).toBe('')
    expect(reconcilePlatformSelection('perplexity,gemini', null)).toBe('perplexity,gemini')
  })
})
