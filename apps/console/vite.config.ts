/// <reference types="vitest" />
import { defineConfig, loadEnv, type Plugin } from 'vite'
import { fileURLToPath, URL } from 'url'
import vue from '@vitejs/plugin-vue'
import tailwindcss from '@tailwindcss/vite'
import { applyConnectSrc, connectSrcOrigins } from './src/lib/cspConnectSrc'

const projectRoot = fileURLToPath(new URL('.', import.meta.url))

// Adds the origins of the configured Supabase, engine and MCP URLs to the CSP
// connect-src directive in index.html. Without any of them set, the
// __SLEEPWALKER_CONNECT_SRC__ token stays in place so the console container
// can fill it in at start (see docker/entrypoint.sh).
function connectSrcPlugin(env: Record<string, string>): Plugin {
  const origins = connectSrcOrigins([env.VITE_SUPABASE_URL, env.VITE_ENGINE_API_URL, env.VITE_MCP_SERVER_URL])
  return {
    name: 'sleepwalker-connect-src',
    transformIndexHtml(html) {
      return applyConnectSrc(html, origins)
    },
  }
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, projectRoot, 'VITE_')
  return {
    plugins: [vue(), tailwindcss(), connectSrcPlugin(env)],
    clearScreen: false,
    server: {
      port: 3000,
      strictPort: true,
    },
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url))
      },
    },
    // Production bundles drop console.* and debugger statements.
    esbuild: mode === 'production' ? { drop: ['console', 'debugger'] } : {},
    build: {
      outDir: 'dist',
    },
    test: {
      environment: 'jsdom',
      include: ['src/**/*.{test,spec}.ts'],
    },
  }
})
