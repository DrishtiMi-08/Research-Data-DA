import { defineConfig, devices } from "@playwright/test";

// End-to-end tests drive a real browser against the real stack:
//   1. the API in Docker:      cd v3 && docker compose up -d
//   2. this site (started automatically below, or reused if already running)
// One worker: tests share the database and the API's rate limits.
export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  expect: { timeout: 15_000 },
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: "http://localhost:3000",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  // Uses the Microsoft Edge already installed on Windows (Chromium engine), so no
  // browser download is needed. Set PW_CHANNEL=chromium to use Playwright's own build.
  projects: [{ name: "edge", use: { ...devices["Desktop Edge"], channel: process.env.PW_CHANNEL ?? "msedge" } }],
  webServer: {
    command: "npm run dev",
    url: "http://localhost:3000",
    reuseExistingServer: true,
    timeout: 180_000,
  },
});
