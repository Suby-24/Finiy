import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Local only: bind to loopback, never 0.0.0.0.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    // Same-origin for the browser: /api goes to the local FastAPI. Host/Origin headers are
    // forwarded unchanged (changeOrigin: false) so the backend's local-access checks apply.
    proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false } },
  },
  preview: { host: "127.0.0.1", port: 4173, strictPort: true },
});
