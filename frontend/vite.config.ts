import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { offlineShell } from './scripts/offline.ts'
import { exerciseServer } from './scripts/exercise.ts'

const apiProxyTarget = process.env.VITE_PROXY_API?.trim()
const apiProxy = apiProxyTarget
  ? {
      '/api': { target: apiProxyTarget, changeOrigin: false },
    }
  : undefined

export default defineConfig({
  plugins: [react(), tailwindcss(), offlineShell(), exerciseServer()],
  resolve: { alias: { '@': new URL('./src', import.meta.url).pathname.replace(/^\/(\w:)/, '$1') } },
  ...(apiProxy ? { server: { proxy: apiProxy }, preview: { proxy: apiProxy } } : {}),
})
