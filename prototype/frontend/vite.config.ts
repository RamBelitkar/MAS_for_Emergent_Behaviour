import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";

// Served by the observer API at "/" (python -m observer). In dev, /api is proxied to it.
// The pixel town renderer is shared with the town app (framework-free, no other imports).
export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@pixel": fileURLToPath(new URL("../../apps/desktop/renderer/src/pixel", import.meta.url)) } },
  server: { proxy: { "/api": { target: "http://127.0.0.1:8302", ws: true } } },
  build: { outDir: "dist", emptyOutDir: true },
});
