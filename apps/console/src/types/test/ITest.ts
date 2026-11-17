export type TestType = 'technical_monitoring' | 'content_intelligence' | 'ai_citations'

/** Individual AI platform identifier for AI Citations tests.
 *  `'all'` is preserved as a legacy wire-format value (= perplexity + openai) and
 *  is never produced for new tests; new tests store a CSV like `'perplexity,grok'`
 *  in `aiPlatforms`.
 */
export type AIPlatform = 'perplexity' | 'openai' | 'grok' | 'gemini' | 'all'

export interface ITest {
  id: string
  name: string
  rule: string | null
  url: string
  extractionMode: 'ssr' | 'csr' | 'headers' | 'full' | 'sitemaps'
  created: string
  lastRun?: string
  status: 'idle' | 'running' | 'pass' | 'fail' | string
  schedule?: string
  notify?: boolean
  testType: TestType
  alertThreshold?: number | null
  /** Latest CI overall score (0-100). Only populated for content_intelligence tests. */
  lastScore?: number | null
  /** Latest CI overall band. Only populated for content_intelligence tests. */
  lastBand?: string | null
  /** Brand/company name to track in AI responses. Only for ai_citations tests. */
  brandName?: string | null
  /** User prompts to query AI engines with. Only for ai_citations tests. */
  prompts?: string[] | null
  /** AI platforms to query: single id (e.g. `'perplexity'`), CSV
   *  (e.g. `'perplexity,grok'`), or legacy `'all'`. Only for ai_citations tests. */
  aiPlatforms?: string | null
  /** Competitor names to track in AI responses. Only for ai_citations tests. */
  competitors?: string[] | null
  /** Latest AC mention rate (0-100). Only populated for ai_citations tests. */
  lastMentionRate?: number | null
  /** Latest AC total prompts count (prompt × platform). Only for ai_citations tests. */
  lastTotalPrompts?: number | null
  /** Latest AC mentioned prompts count. Only for ai_citations tests. */
  lastMentionedCount?: number | null
  /** User-defined tags for cross-domain filtering. Max 5, lowercase. */
  tags?: string[] | null
  /** Language code (ISO 639-1) for i18n. Default: 'en'. */
  language?: string
  /** Country code (ISO 3166-1 alpha-2) for i18n. Default: 'US'. */
  country?: string
}