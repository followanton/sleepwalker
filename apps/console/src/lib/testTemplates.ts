// Test template definitions for Quick Start
export interface TestTemplate {
  name: string
  testType: 'content_intelligence' | 'ai_citations'
  schedule?: 'manual' | 'daily' | 'weekly'
  alertThreshold?: number | null // CI only
}

// Featured templates for empty state (2 CI + 2 AC)
export const FEATURED_TEMPLATES: TestTemplate[] = [
  { name: 'Homepage CI', testType: 'content_intelligence', schedule: 'weekly', alertThreshold: 80 },
  { name: 'Blog post analysis', testType: 'content_intelligence', schedule: 'daily', alertThreshold: 70 },
  { name: 'Brand visibility', testType: 'ai_citations', schedule: 'weekly' },
  { name: 'Product mentions', testType: 'ai_citations', schedule: 'daily' },
]

