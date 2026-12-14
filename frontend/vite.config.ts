import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { offlineShell } from './scripts/offline.ts'
import { exerciseServer } from './scripts/exercise.ts'

export default defineConfig({
  plugins: [react(), tailwindcss(), offlineShell(), exerciseServer()],
  resolve: { alias: { '@': new URL('./src', import.meta.url).pathname.replace(/^\/(\w:)/, '$1') } },
})
