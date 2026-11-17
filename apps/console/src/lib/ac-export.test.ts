import { describe, expect, it } from 'vitest'
import { buildACExport } from './ac-export'

describe('buildACExport', () => {
  it('uses the active run timestamp when ca_result has no analysis_date', () => {
    const data = buildACExport({
      url: 'https://example.com',
      timestamp: '2026-05-01T12:00:00.000Z',
      ca_result: {
        summary: { mention_rate: 100, total_prompts: 1, mentioned_count: 1 },
        results: [
          {
            prompt: 'Who monitors AI visibility?',
            platform: 'openai',
            response_text: 'Sleepwalker monitors AI visibility.',
            mentioned: true,
            citations: [],
          },
        ],
      },
    }, 'Sleepwalker')

    expect(data?.header.analyzed_at).toBe('2026-05-01T12:00:00.000Z')
  })

  it('exports detailed sections for every AC platform present in the run', () => {
    const data = buildACExport({
      url: 'https://example.com',
      timestamp: '2026-05-01T12:00:00.000Z',
      ca_result: {
        summary: { mention_rate: 100, total_prompts: 4, mentioned_count: 4 },
        results: ['perplexity', 'openai', 'grok', 'gemini'].map((platform) => ({
          prompt: `Prompt for ${platform}`,
          platform,
          response_text: 'Sleepwalker is mentioned.',
          mentioned: true,
          citations: [],
        })),
      },
    }, 'Sleepwalker')

    expect(data?.sections.map((section) => section.key)).toEqual([
      'perplexity',
      'openai',
      'grok',
      'gemini',
    ])
    expect(data?.sections.map((section) => section.label)).toEqual([
      'Perplexity',
      'ChatGPT',
      'Grok',
      'Gemini',
    ])
  })

  it('copies citation arrays into plain export data instead of reusing run references', () => {
    const citations = ['https://example.com/a', 'https://example.com/b']
    const data = buildACExport({
      url: 'https://example.com',
      timestamp: '2026-05-01T12:00:00.000Z',
      ca_result: {
        summary: { mention_rate: 100, total_prompts: 1, mentioned_count: 1 },
        results: [
          {
            prompt: 'Who monitors AI visibility?',
            platform: 'grok',
            response_text: 'Sleepwalker monitors AI visibility. 🚀',
            mentioned: true,
            citations,
          },
        ],
      },
    }, 'Sleepwalker')

    const exportedCitations = data?.sections[0]?.prompts[0]?.citations
    expect(exportedCitations).toEqual(citations)
    expect(exportedCitations).not.toBe(citations)
  })
})
