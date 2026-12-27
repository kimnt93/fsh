import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The design runs only on mock data: no proxy, no API base URL, no environment values.
export default defineConfig({
  plugins: [react()],
  server: { host: "127.0.0.1", port: 3000, strictPort: true },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["src/setupTests.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    // Process CSS, so tokens.test.ts reads the real sheets (Vitest blanks them otherwise).
    css: true,
  },
});
