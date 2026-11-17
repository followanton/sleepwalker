import { getAccessToken } from '@/lib/supabase'
import { getRuntimeConfig } from '@/lib/runtimeConfig'

export function getEngineApiBase(): string {
  return getRuntimeConfig().engineApiUrl
}

export function isEngineApiConfigured(): boolean {
  return Boolean(getEngineApiBase())
}

function engineErrorMessage(data: any, path: string, status: number): string {
  const detail = data?.detail
  const routeMissing = status === 404 && detail === 'Not Found'
  if (routeMissing) {
    return import.meta.env.DEV
      ? `Engine API route not found: ${path}. Restart the local backend with the latest code.`
      : 'Live usage data is unavailable.'
  }
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object') {
    if (detail.reason === 'api_write_keys_disabled') {
      return 'Action-capable API keys are not enabled on this Engine.'
    }
    if (detail.reason === 'unsupported_api_scope') {
      return 'One or more requested API scopes are not supported by this Engine.'
    }
    if (detail.reason === 'mcp_write_tokens_disabled') {
      return 'Action-capable MCP tokens are not enabled yet. Create a read-only token for now.'
    }
    if (typeof detail.message === 'string') return detail.message
  }
  return data?.error || data?.message || `Engine request failed (${status})`
}

export async function fetchEngineJson<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const base = getEngineApiBase()
  if (!base) throw new Error('The engine API URL is not configured (VITE_ENGINE_API_URL).')

  const token = getAccessToken()
  if (!token) throw new Error('Please log in again to continue.')

  const headers = new Headers(options.headers || {})
  if (!headers.has('Authorization')) headers.set('Authorization', `Bearer ${token}`)
  if (options.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')

  const resp = await fetch(`${base}${path}`, {
    ...options,
    cache: options.cache ?? 'no-store',
    headers,
  })
  const data = await resp.json().catch(() => ({}))
  if (!resp.ok) {
    throw new Error(engineErrorMessage(data, path, resp.status))
  }
  return data as T
}
