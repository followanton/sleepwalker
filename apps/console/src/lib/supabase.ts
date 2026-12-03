import { createClient } from '@supabase/supabase-js'
import { getRuntimeConfig } from '@/lib/runtimeConfig'

const { supabaseUrl, supabaseAnonKey } = getRuntimeConfig()

// App.vue shows a configuration message when these settings are missing. The
// placeholders only keep createClient from throwing while that message renders.
const clientUrl = supabaseUrl || 'http://127.0.0.1:54321'
const clientAnonKey = supabaseAnonKey || 'missing-anon-key'

// Auth client: owns all supabase.auth.* operations
export const supabaseAuth = createClient(clientUrl, clientAnonKey)

// Minimum length for new passwords. Matches minimum_password_length in
// supabase/config.toml; Supabase still enforces its own setting.
export const MIN_PASSWORD_LENGTH = 10

// Cached access token, kept up-to-date by the onAuthStateChange listener in App.vue
let cachedAccessToken: string | null = null

export function setAccessToken(token: string | null): void {
  cachedAccessToken = token
}

export function getAccessToken(): string | null {
  return cachedAccessToken
}

// DB client: bypasses the auth lock entirely; never call supabaseDb.auth.*
export const supabaseDb = createClient(clientUrl, clientAnonKey, {
  accessToken: async () => cachedAccessToken ?? '',
})

// Database types matching our schema

/**
 * Profile columns a signed-in user may read. The database grants SELECT per
 * column and keeps the suspension fields private, so queries must name these
 * columns: select('*') is refused.
 */
export const DB_PROFILE_COLUMNS = 'id,email,notify_email,onboarding_version,created_at,updated_at'

export interface DbProfile {
  id: string
  email: string
  notify_email: boolean
  onboarding_version: number
  created_at: string
  updated_at: string
}

export interface DbTest {
  id: string
  user_id: string
  name: string
  url: string
  rule: string | null
  extraction_mode: 'ssr' | 'csr' | 'headers' | 'sitemaps' | 'full'
  schedule: 'daily' | 'weekly' | null
  status: 'idle' | 'running' | 'pass' | 'fail' | string
  last_run: string | null
  notify: boolean
  test_type: 'technical_monitoring' | 'content_intelligence' | 'ai_citations'
  alert_threshold: number | null
  brand_name: string | null
  prompts: string[] | null
  ai_platforms: string | null
  competitors: string[] | null
  tags: string[] | null
  language: string | null
  country: string | null
  created_at: string
  updated_at: string
}

export interface DbRun {
  id: string
  test_id: string
  user_id: string
  status: string
  explanation: string | null
  rule: string | null
  run_id: string | null
  run_dir: string | null
  engine_mode: string | null
  url: string
  ca_result: Record<string, any> | null
  overall_score: number | null
  overall_band: string | null
  created_at: string
}

// Helper to convert DB test to frontend ITest format
export function dbTestToITest(dbTest: DbTest): import('@/types/test/ITest').ITest {
  return {
    id: dbTest.id,
    name: dbTest.name,
    rule: dbTest.rule,
    url: dbTest.url,
    extractionMode: dbTest.extraction_mode,
    created: dbTest.created_at,
    lastRun: dbTest.last_run || undefined,
    status: dbTest.status,
    schedule: dbTest.schedule || undefined,
    notify: dbTest.notify,
    testType: dbTest.test_type,
    alertThreshold: dbTest.alert_threshold,
    brandName: dbTest.brand_name || undefined,
    prompts: dbTest.prompts || undefined,
    aiPlatforms: dbTest.ai_platforms || 'perplexity',
    competitors: dbTest.competitors || undefined,
    tags: dbTest.tags || undefined,
    language: dbTest.language || 'en',
    country: dbTest.country || 'US',
  }
}

// Helper to convert frontend ITest to DB format for insert
export function iTestToDbInsert(test: Omit<import('@/types/test/ITest').ITest, 'id'>, userId: string): Omit<DbTest, 'id' | 'created_at' | 'updated_at'> {
  return {
    user_id: userId,
    name: test.name,
    url: test.url,
    rule: test.rule,
    extraction_mode: test.extractionMode,
    schedule: (test.schedule === 'daily' || test.schedule === 'weekly') ? test.schedule : null,
    status: test.status,
    last_run: test.lastRun || null,
    notify: test.notify ?? true,
    test_type: test.testType,
    alert_threshold: test.alertThreshold ?? null,
    brand_name: test.brandName ?? null,
    prompts: test.prompts ?? null,
    ai_platforms: test.aiPlatforms ?? null,
    competitors: test.competitors ?? null,
    tags: test.tags ?? null,
    language: test.language ?? 'en',
    country: test.country ?? 'US',
  }
}
