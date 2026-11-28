import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// base "./": the same build works at "/" (standalone) and behind Apache at "/labels/".
export default defineConfig({
  base: "./",
  plugins: [react()],
  server: {
    port: 5173,
    host: true,
    proxy: { "/api": "http://127.0.0.1:8765" },
  },
  build: { outDir: "dist", chunkSizeWarningLimit: 900 },
});
