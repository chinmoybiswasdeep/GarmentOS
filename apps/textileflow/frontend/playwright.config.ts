import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "e2e",
  workers: 3,
  fullyParallel: true,
  timeout: 45_000,
  reporter: "list",
  use: { baseURL: "http://localhost:3011", ...devices["Desktop Chrome"], viewport: { width: 1360, height: 900 }, screenshot: "only-on-failure" },
});
