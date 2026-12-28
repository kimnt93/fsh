import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { licenses } from "./build/licenses";
import { tokens } from "./build/tokens";

// The product: the files that `fsh dashboard` serves, committed as web/dist. The same sources give
// the same bytes on every computer. The policy of the server allows nothing inline, so every font
// and style is a file; names without a hash keep a change of the folder small.
export default defineConfig({
  root: "live",
  publicDir: false,
  plugins: [react(), tokens(), licenses()],
  build: {
    outDir: "../dist",
    emptyOutDir: true,
    assetsInlineLimit: 0,
    modulePreload: false,
    sourcemap: false,
    reportCompressedSize: false,
    rolldownOptions: { output: { entryFileNames: "fsh.js", chunkFileNames: "[name].js", assetFileNames: "[name][extname]" } },
  },
});
