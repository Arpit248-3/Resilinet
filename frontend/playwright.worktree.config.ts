import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: 'tests',
  testMatch: 'preintegration.spec.ts',
  timeout: 45_000,
  workers: 1,
  reporter: 'list',
  expect: { timeout: 8_000 },
  use: { baseURL: 'http://127.0.0.1:4178', browserName: 'chromium', reducedMotion: 'reduce' },
  globalSetup: './tests/worktree-servers.ts',
})
