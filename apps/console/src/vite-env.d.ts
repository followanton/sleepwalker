/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_SUPABASE_URL?: string
  readonly VITE_SUPABASE_ANON_KEY?: string
  readonly VITE_ENGINE_API_URL?: string
  readonly VITE_MCP_SERVER_URL?: string
  readonly VITE_MCP_ENABLE_WRITE_TOOLS?: string
  readonly VITE_DOCS_URL?: string
}

declare module '*.vue' {
  import type { DefineComponent } from 'vue'
  const component: DefineComponent<Record<string, unknown>, Record<string, unknown>, any>
  export default component
}
