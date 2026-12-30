import { defineConfig } from "@playwright/test";

// Runs against a started application: E2E_URL, E2E_EMAIL, E2E_PASSWORD.
export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  fullyParallel: true,
  workers: 2,
  reporter: "line",
  use: { baseURL: process.env.E2E_URL ?? "http://localhost:3000", launchOptions: { executablePath: process.env.E2E_BROWSER }, viewport: { width: 1360, height: 900 }, screenshot: "only-on-failure" },
  projects: [
    { name: "setup", testMatch: "setup.ts" },
    { name: "app", testMatch: "*.spec.ts", dependencies: ["setup"], use: { storageState: "test-results/.session.json" } },
  ],
});
