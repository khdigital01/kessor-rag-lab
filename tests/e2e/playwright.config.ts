import { defineConfig, devices } from "@playwright/test";

/**
 * Runs inside the rag-e2e container (mcr.microsoft.com/playwright:v1.65.1-noble) on the edge network.
 * global-setup.ts forwards 127.0.0.1:18080 to rag-proxy:8080 so the OIDC redirects to
 * http://localhost:18080 (the configured public URL) work inside the container.
 */
export default defineConfig({
  testDir: "./specs",
  timeout: 20 * 60_000,
  expect: { timeout: 30_000 },
  retries: 0,
  workers: 1,
  fullyParallel: false,
  reporter: [["list"], ["html", { outputFolder: "playwright-report", open: "never" }]],
  globalSetup: "./global-setup.ts",
  outputDir: "test-results",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:18080",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
    actionTimeout: 30_000,
    navigationTimeout: 60_000,
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1600, height: 1000 } } }],
});
