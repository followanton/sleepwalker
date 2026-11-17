/** AI platforms an AI Visibility test can query, in display order. */
export const VISIBILITY_PLATFORMS = [
  { id: 'perplexity', label: 'Perplexity' },
  { id: 'openai', label: 'ChatGPT' },
  { id: 'grok', label: 'Grok' },
  { id: 'gemini', label: 'Gemini' },
] as const

export type VisibilityPlatformId = (typeof VISIBILITY_PLATFORMS)[number]['id']

const KNOWN_PLATFORM_IDS: readonly string[] = VISIBILITY_PLATFORMS.map(platform => platform.id)

export function isVisibilityPlatformId(value: string): value is VisibilityPlatformId {
  return KNOWN_PLATFORM_IDS.includes(value)
}

/**
 * Reads the platform list from a GET /v1/visibility/models response. The
 * engine lists only platforms whose provider key is configured. Returns null
 * when the payload does not look like a model catalog.
 */
export function platformsFromModelCatalog(payload: unknown): VisibilityPlatformId[] | null {
  if (!payload || typeof payload !== 'object') return null
  const platforms = (payload as { platforms?: unknown }).platforms
  if (!platforms || typeof platforms !== 'object' || Array.isArray(platforms)) return null
  const listed = new Set(
    Object.entries(platforms as Record<string, unknown>)
      .filter(([, models]) => !Array.isArray(models) || models.length > 0)
      .map(([id]) => id),
  )
  return VISIBILITY_PLATFORMS.map(platform => platform.id).filter(id => listed.has(id))
}

/**
 * Keeps only platforms the engine can query, in display order. When the
 * catalog is unknown (null), every known platform stays available.
 */
export function availablePlatformIds(configured: readonly VisibilityPlatformId[] | null): VisibilityPlatformId[] {
  const all = VISIBILITY_PLATFORMS.map(platform => platform.id)
  return configured === null ? all : all.filter(id => configured.includes(id))
}

/**
 * Removes unavailable platforms from a comma-separated selection. An empty
 * result falls back to Perplexity when available, otherwise to the first
 * available platform.
 */
export function reconcilePlatformSelection(
  selection: string,
  configured: readonly VisibilityPlatformId[] | null,
): string {
  const available = availablePlatformIds(configured)
  const raw = selection.trim()
  const requested = raw === 'all' ? ['perplexity', 'openai'] : raw.split(',').map(id => id.trim())
  const kept = available.filter(id => requested.includes(id))
  if (kept.length > 0) return kept.join(',')
  if (available.includes('perplexity')) return 'perplexity'
  return available[0] ?? ''
}
