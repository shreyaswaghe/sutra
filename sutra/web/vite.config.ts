import { defineConfig } from "vite";
import react from "@vitejs/plugin-react-swc";
import path from "node:path";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "/openapi.json": "http://127.0.0.1:8000",
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    rollupOptions: {
      output: {
        // Pull the plotting libs into their own chunk. Plotly is ~4MB raw and
        // ~1.4MB gzipped — it doesn't change between Sutra releases, so it
        // should live in its own cacheable file rather than getting bundled
        // into the PlotCard route chunk and re-downloaded on every app update.
        manualChunks: {
          plotly: ["plotly.js-cartesian-dist-min", "react-plotly.js", "react-plotly.js/factory"],
        },
      },
    },
  },
});
