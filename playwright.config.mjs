// Browser end-to-end tests for the dashboard. Run with: npm run test:e2e
// Uses the installed Microsoft Edge (no browser download) and a dedicated server on a
// throwaway database (.e2e-data), so the dev database and dev servers are never touched.
import { defineConfig } from '@playwright/test';

const PORT = Number(process.env.E2E_PORT || 4310);

export default defineConfig({
  testDir: './e2e',
  // One server and one shared database: run tests one at a time so they don't race on data.
  workers: 1,
  fullyParallel: false,
  timeout: 30_000,
  expect: { timeout: 7_000 },
  retries: 0,
  reporter: [['list']],
  outputDir: './.e2e-data/test-results',
  use: {
    channel: 'msedge',
    baseURL: `http://localhost:${PORT}`,
    viewport: { width: 1440, height: 900 },
    trace: 'retain-on-failure',
  },
  webServer: {
    command: 'npm run build && node e2e/start-server.mjs',
    env: { E2E_PORT: String(PORT) },
    url: `http://localhost:${PORT}/health`,
    reuseExistingServer: false,
    timeout: 180_000,
    stdout: 'ignore',
    stderr: 'pipe',
  },
});
