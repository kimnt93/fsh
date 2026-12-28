import { readFileSync } from "node:fs";
import { defineConfig } from "@playwright/test";

// One project per width in design.json; a width named `…-dark` is the same width in dark colors. Locale, time zone, color scheme and motion are fixed so a
// state renders the same way on every run; e2e/shots.spec.ts captures every state at every width.
interface Size {
  width: number;
  height: number;
}
const widths = (JSON.parse(readFileSync("design.json", "utf8")) as { widths: Record<string, Size> }).widths;

export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: "http://127.0.0.1:3000",
    locale: "en-US",
    timezoneId: "UTC",
    reducedMotion: "reduce",
  },
  projects: Object.entries(widths).map(([name, viewport]) => ({
    name,
    use: {
      viewport,
      colorScheme: name.endsWith("-dark") ? "dark" : "light",
      hasTouch: !name.startsWith("desktop"),
      isMobile: name.startsWith("mobile"),
    },
  })),
  webServer: {
    command: "npm run build:gallery && npm run preview",
    url: "http://127.0.0.1:3000",
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
});
