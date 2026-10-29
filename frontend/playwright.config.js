/**
 * Playwright config for the E2E suite in ./e2e.
 *
 * NOT PART OF `npm test`, AND NOT IN PULL-REQUEST CI. These tests start a Vite
 * dev server and drive a real browser, so they are minutes rather than the
 * sub-second `vitest run` that Frontend CI gates on. Run them with
 * `npm run test:e2e` before a change to routing, the workspace shell or the
 * chat composer. Wiring them into the PR gate is a deliberate decision about
 * CI time and browser-install caching, not something to do by accident -- see
 * e2e/README.md.
 *
 * The API is stubbed at the network layer; e2e/fixtures/api.js says what that
 * does and does not prove.
 */

import { defineConfig, devices } from '@playwright/test';

const PORT = Number(process.env.E2E_PORT || 5186);
const BASE_URL = `http://127.0.0.1:${PORT}`;

/* An escape hatch for sandboxes that ship their own Chromium and cannot run
   `npx playwright install` (the cloud dev containers this repo is worked on
   from are one). Unset on a normal machine and in CI, where Playwright's own
   download is used. */
const executablePath = process.env.PLAYWRIGHT_CHROMIUM_PATH || undefined;

export default defineConfig({
  testDir: './e2e',
  /* Generous because each test boots the SPA, but not unbounded: a test that
     hangs should fail, not stall the run. */
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  workers: process.env.CI ? 2 : undefined,
  reporter: process.env.CI ? [['github'], ['list']] : [['list']],

  use: {
    baseURL: BASE_URL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    launchOptions: executablePath ? { executablePath } : {},
  },

  /* Both viewports, because the workspace switch only exists on one of them
     and the sidebar only on the other. A test that is meaningful at one width
     declares that with `test.skip`. */
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } } },
    { name: 'mobile', use: { ...devices['Desktop Chrome'], viewport: { width: 390, height: 844 } } },
  ],

  webServer: {
    command: `npm run dev -- --port ${PORT} --strictPort --host 127.0.0.1`,
    url: BASE_URL,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
    stdout: 'ignore',
    stderr: 'pipe',
  },
});
