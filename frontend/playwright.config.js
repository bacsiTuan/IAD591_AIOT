import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests", testMatch: "**/*.spec.js", workers: 2, retries: 0,
  timeout: 30000, expect: { timeout: 12000 }, reporter: "list",
  outputDir: ".tmp/playwright",
  use: {
    baseURL: "http://127.0.0.1:5173", viewport: { width: 1440, height: 1000 },
    channel: process.env.PLAYWRIGHT_CHANNEL || (process.platform === "win32" ? "msedge" : "chromium"),
    screenshot: "only-on-failure", trace: "retain-on-failure",
  },
  webServer: {
    command: "npm run dev", url: "http://127.0.0.1:5173", reuseExistingServer: !process.env.CI,
  },
});
