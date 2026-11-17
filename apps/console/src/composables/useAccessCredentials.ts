import { ref } from 'vue'
import { fetchEngineJson } from '@/lib/engineApi'
import { getUserSessionSnapshot, isUserSessionCurrent } from '@/lib/sessionState'

export interface McpTokenRecord {
  id: string
  name: string
  token_prefix: string
  scopes: string[]
  status: string
  created_at: string | null
  last_used_at: string | null
  expires_at: string | null
  revoked_at: string | null
}

export interface ApiKeyRecord {
  id: string
  name: string
  key_prefix: string
  scopes: string[]
  status: string
  created_at: string | null
  last_used_at: string | null
  expires_at: string | null
  revoked_at: string | null
}

export const mcpTokens = ref<McpTokenRecord[]>([])
export const mcpTokensLoaded = ref(false)
export const mcpTokensLoading = ref(false)
export const mcpTokensError = ref('')

export const apiKeys = ref<ApiKeyRecord[]>([])
export const apiKeysLoaded = ref(false)
export const apiKeysLoading = ref(false)
export const apiKeysError = ref('')

let inFlightMcpTokens: Promise<McpTokenRecord[]> | null = null
let inFlightApiKeys: Promise<ApiKeyRecord[]> | null = null
let requestGeneration = 0

export async function loadMcpTokens(options: { force?: boolean } = {}): Promise<McpTokenRecord[]> {
  const session = getUserSessionSnapshot()
  if (!session) throw new Error('Please log in again to continue.')
  if (inFlightMcpTokens) return inFlightMcpTokens
  if (mcpTokensLoaded.value && options.force !== true) return mcpTokens.value

  mcpTokensLoading.value = true
  mcpTokensError.value = ''
  const generation = requestGeneration

  const request = fetchEngineJson<{ tokens?: McpTokenRecord[] }>('/v1/mcp/tokens')
    .then((data) => {
      const tokens = Array.isArray(data.tokens) ? data.tokens.filter(token => token.status === 'active') : []
      if (generation === requestGeneration && isUserSessionCurrent(session)) {
        mcpTokens.value = tokens
        mcpTokensLoaded.value = true
      }
      return mcpTokens.value
    })
    .catch((err) => {
      if (generation === requestGeneration && isUserSessionCurrent(session)) {
        mcpTokensError.value = err instanceof Error ? err.message : 'Failed to load MCP tokens.'
      }
      throw err
    })
    .finally(() => {
      if (inFlightMcpTokens === request) inFlightMcpTokens = null
      if (generation === requestGeneration && isUserSessionCurrent(session)) {
        mcpTokensLoading.value = false
      }
    })
  inFlightMcpTokens = request

  return inFlightMcpTokens
}

export async function loadApiKeys(options: { force?: boolean } = {}): Promise<ApiKeyRecord[]> {
  const session = getUserSessionSnapshot()
  if (!session) throw new Error('Please log in again to continue.')
  if (inFlightApiKeys) return inFlightApiKeys
  if (apiKeysLoaded.value && options.force !== true) return apiKeys.value

  apiKeysLoading.value = true
  apiKeysError.value = ''
  const generation = requestGeneration

  const request = fetchEngineJson<{ keys?: ApiKeyRecord[] }>('/v1/api/keys')
    .then((data) => {
      const keys = Array.isArray(data.keys) ? data.keys.filter(key => key.status === 'active') : []
      if (generation === requestGeneration && isUserSessionCurrent(session)) {
        apiKeys.value = keys
        apiKeysLoaded.value = true
      }
      return apiKeys.value
    })
    .catch((err) => {
      if (generation === requestGeneration && isUserSessionCurrent(session)) {
        apiKeysError.value = err instanceof Error ? err.message : 'Failed to load API keys.'
      }
      throw err
    })
    .finally(() => {
      if (inFlightApiKeys === request) inFlightApiKeys = null
      if (generation === requestGeneration && isUserSessionCurrent(session)) {
        apiKeysLoading.value = false
      }
    })
  inFlightApiKeys = request

  return inFlightApiKeys
}

export async function preloadAccessCredentials(options: { force?: boolean } = {}): Promise<void> {
  await Promise.allSettled([
    loadMcpTokens(options),
    loadApiKeys(options),
  ])
}

export function clearAccessCredentials() {
  requestGeneration += 1
  mcpTokens.value = []
  mcpTokensLoaded.value = false
  mcpTokensLoading.value = false
  mcpTokensError.value = ''
  apiKeys.value = []
  apiKeysLoaded.value = false
  apiKeysLoading.value = false
  apiKeysError.value = ''
  inFlightMcpTokens = null
  inFlightApiKeys = null
}
