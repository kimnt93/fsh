import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";
import { tokens } from "./build/tokens";

// The prototype and the gallery, on invented data alone: no proxy, no API base URL, no environment
// values. And the unit tests. The product has a build of its own: vite.live.config.ts.
export default defineConfig({
  plugins: [react(), tokens()],
  build: { outDir: ".gallery" },
  server: { host: "127.0.0.1", port: 3000, strictPort: true },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["src/setupTests.ts"],
    include: ["{src,live}/**/*.test.{ts,tsx}"],
    // Process CSS, so tokens.test.ts reads the real sheets (Vitest blanks them otherwise).
    css: true,
  },
});
