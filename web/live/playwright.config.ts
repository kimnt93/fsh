import { defineConfig } from "@playwright/test";

// The built page on the real commands; started by tests/dashboard/live.py, which says in LIVE where they are.
export default defineConfig({
  testDir: "browsers",
  outputDir: `../test-results/live`,
  fullyParallel: true,
  forbidOnly: !!process.env["CI"],
  workers: 4,
  timeout: 60_000,
  reporter: [["list"]],
  use: { locale: "en-US", timezoneId: "UTC", reducedMotion: "reduce", viewport: { width: 1280, height: 900 } },
  projects: [
    { name: "chromium", testIgnore: "walk.spec.ts", use: { browserName: "chromium", launchOptions: { args: ["--host-resolver-rules=MAP evil.test 127.0.0.1"] } } },
    { name: "firefox", testIgnore: "walk.spec.ts", use: { browserName: "firefox", launchOptions: { firefoxUserPrefs: { "network.dns.localDomains": "evil.test" } } } },
    { name: "walk", testMatch: "walk.spec.ts" },
  ],
});
