import { defineConfig, devices } from "@playwright/test";

const baseURL = process.env.E2E_BASE_URL ?? "http://localhost:3000";

/**
 * E2E runs against a live stack: the API with LLM_PROVIDER=fake on :8000 and the web app on :3000.
 * Locally: `make api` + `make web`, then `npm run test:e2e`. CI starts both (see .github/workflows/ci.yml).
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: { baseURL, trace: "retain-on-failure" },
  projects: [
    {
      name: "desktop",
      use: { ...devices["Desktop Chrome"] },
      testIgnore: /(screenshots|demo|live|walkthrough)\.spec/,
    },
    {
      name: "screenshots",
      use: { ...devices["Desktop Chrome"] },
      testMatch: /(screenshots|demo|walkthrough)\.spec/,
    },
    // Post-deploy checks against any running site (data-agnostic): E2E_BASE_URL=https://… npm run test:live
    { name: "live", use: { ...devices["Desktop Chrome"] }, testMatch: /live\.spec/ },
    { name: "live-mobile", use: { ...devices["Pixel 7"] }, testMatch: /live\.spec/ },
  ],
});
