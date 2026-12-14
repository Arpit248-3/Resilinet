import { defineConfig } from '@playwright/test'

const baseURL = 'http://127.0.0.1:4173'
export default defineConfig({
  testDir: 'tests',
  timeout: 45_000,
  workers: 2,
  reporter: 'list',
  expect: { timeout: 8_000 },
  use: { baseURL, browserName: 'chromium', reducedMotion: 'reduce' },
  globalSetup: './tests/servers.ts',
})
