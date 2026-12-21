/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "path";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  test: {
    globals: true,
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    coverage: {
      provider: "v8",
      reporter: ["text", "html"],
      exclude: ["src/test/**", "src/pages/**/Placeholder.tsx"],
    },
  },
  server: {
    host: "0.0.0.0",
    port: 5173,
    watch: {
      usePolling: true,
      interval: 1000,
    },
    proxy: {
      "/api": {
        // For a local full stack, override with VITE_PROXY_TARGET=http://localhost:8000 (the default is the compose host).
        target: process.env.VITE_PROXY_TARGET ?? "http://api-core:8000",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
      "/kms": {
        target: process.env.VITE_M0_PROXY_TARGET ?? "http://m0:8002",
        changeOrigin: true,
        bypass: (req) => {
          // Do not proxy text/html requests (page navigation); serve the SPA instead
          if (req.headers["accept"]?.includes("text/html")) return req.url;
        },
      },
      "/hitl": {
        target: process.env.VITE_M0_PROXY_TARGET ?? "http://m0:8002",
        changeOrigin: true,
        bypass: (req) => {
          if (req.headers["accept"]?.includes("text/html")) return req.url;
        },
      },
      "/chat": {
        target: process.env.VITE_M0_PROXY_TARGET ?? "http://m0:8002",
        changeOrigin: true,
        bypass: (req) => {
          if (req.headers["accept"]?.includes("text/html")) return req.url;
        },
      },
      // Fetch m3 review results — GET /review/{owner}/{repo}/{pr}. m3 uses port 8004.
      // For a local full stack, override with VITE_M3_PROXY_TARGET=http://localhost:8004 (the default is the compose host).
      // TODO(prod): in production the gateway/ingress handles m3 routing — this proxy is for local dev only.
      "/m3-api": {
        target: process.env.VITE_M3_PROXY_TARGET ?? "http://m3:8004",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/m3-api/, ""),
      },
      "/m6-api": {
        target: process.env.VITE_M6_PROXY_TARGET ?? "http://m6:8007",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/m6-api/, ""),
      },
      "/m2-api": {
        target: process.env.VITE_M2_PROXY_TARGET ?? "http://m2:8003",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/m2-api/, ""),
      },
      "/m5-api": {
        target: process.env.VITE_M5_PROXY_TARGET ?? "http://m5:8006",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/m5-api/, ""),
      },
    },
  },
});
