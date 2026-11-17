import { describe, expect, it } from 'vitest'
import { buildCIExport, generateMarkdown, generatePlainText } from './ci-export'

describe('buildCIExport', () => {
  it('uses the active run timestamp when scores have no analysis_date', () => {
    const data = buildCIExport({
      url: 'https://example.com',
      timestamp: '2026-05-01T12:00:00.000Z',
      overall_score: 82,
      ca_result: {
        scores: {
          page_type: 'landing_page',
          sufficiency: { score: 82, reasoning: 'Strong coverage.' },
          freshness: { score: 74, reasoning: 'Mostly current.' },
          top_recommendations: ['Add customer proof.'],
          trend_scores: [{ topic: 'Evidence', gap: 'No benchmark.', recommendation: 'Publish measurements.' }],
        },
        trends: { industry: 'Software', trends: [{ topic: 'Evidence', description: 'Buyers compare results.' }] },
        prompt_satisfaction: [{ prompt: 'Which tool works?', match_reason: 'Relevant product.', gap: 'Missing proof.', action: 'Show results.' }],
      },
    })

    expect(data?.header.analyzed_at).toBe('2026-05-01T12:00:00.000Z')
    expect(data?.classification).toEqual({ page_type: 'landing page', industry: 'Software' })
    expect(data?.signals.map(signal => signal.explanation)).toEqual(['Strong coverage.', 'Mostly current.'])
    expect(data?.recommendations).toEqual(['Add customer proof.'])
    expect(data?.trends).toEqual([{ topic: 'Evidence', description: 'Buyers compare results.', gap: 'No benchmark.', action: 'Publish measurements.' }])
    expect(data?.prompt_satisfaction).toEqual([{ prompt: 'Which tool works?', match_reason: 'Relevant product.', gap: 'Missing proof.', action: 'Show results.' }])
    expect(data).not.toBeNull()
    for (const text of [generatePlainText(data!), generateMarkdown(data!)]) {
      for (const expected of ['https://example.com', 'Add customer proof.', 'Strong coverage.', 'Evidence', 'Publish measurements.', 'Which tool works?', 'Show results.']) {
        expect(text).toContain(expected)
      }
    }
  })
})
