import { ref } from 'vue'
import { fetchEngineJson } from '@/lib/engineApi'
import { getUserSessionSnapshot, isUserSessionCurrent } from '@/lib/sessionState'
import { platformsFromModelCatalog, type VisibilityPlatformId } from '@/lib/visibilityPlatforms'

/**
 * AI platforms the engine can query, from GET /v1/visibility/models. The
 * engine lists only platforms with a configured provider key. The value stays
 * null until the catalog loads, and after a failed load, so the console keeps
 * showing every platform instead of hiding them on a temporary error.
 */
export const configuredVisibilityPlatforms = ref<VisibilityPlatformId[] | null>(null)

let inFlightRequest: Promise<VisibilityPlatformId[] | null> | null = null
let requestGeneration = 0

export async function loadVisibilityPlatforms(options: { force?: boolean } = {}): Promise<VisibilityPlatformId[] | null> {
  const session = getUserSessionSnapshot()
  if (!session) return configuredVisibilityPlatforms.value
  if (inFlightRequest) return inFlightRequest
  if (configuredVisibilityPlatforms.value && options.force !== true) return configuredVisibilityPlatforms.value

  const generation = requestGeneration
  const request = fetchEngineJson<unknown>('/v1/visibility/models')
    .then((payload) => {
      const platforms = platformsFromModelCatalog(payload)
      if (platforms && generation === requestGeneration && isUserSessionCurrent(session)) {
        configuredVisibilityPlatforms.value = platforms
      }
      return configuredVisibilityPlatforms.value
    })
    .catch((err) => {
      console.warn('Could not load the AI platform list from the engine:', err)
      return configuredVisibilityPlatforms.value
    })
    .finally(() => {
      if (inFlightRequest === request) inFlightRequest = null
    })
  inFlightRequest = request
  return request
}

export function clearVisibilityPlatforms(): void {
  requestGeneration += 1
  configuredVisibilityPlatforms.value = null
  inFlightRequest = null
}
