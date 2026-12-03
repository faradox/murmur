import { resolve } from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Two builds from one codebase:
//   vite build             -> dist/      manage UI (index.html) + browser capture (capture.html)
//   vite build --mode app  -> dist-app/  capture only, as index.html, packaged by Capacitor
const proxyTarget = process.env.VITE_PROXY_TARGET || "http://localhost:8000";

// Capacitor loads index.html, so the app build renames the capture entry.
function captureAsIndex() {
  return {
    name: "murmur-capture-as-index",
    enforce: "post",
    generateBundle(_, bundle) {
      const page = bundle["capture.html"];
      if (!page) return;
      delete bundle["capture.html"];
      this.emitFile({ type: "asset", fileName: "index.html", source: page.source });
    },
  };
}

export default defineConfig(({ mode }) => {
  const app = mode === "app";
  return {
    plugins: [react(), app && captureAsIndex()],
    build: {
      outDir: app ? "dist-app" : "dist",
      rollupOptions: {
        input: app
          ? { capture: resolve(__dirname, "capture.html") }
          : {
              manage: resolve(__dirname, "index.html"),
              capture: resolve(__dirname, "capture.html"),
            },
      },
    },
    server: {
      host: "0.0.0.0",
      port: 3000,
      watch: { usePolling: true },
      proxy: {
        "/api": { target: proxyTarget, changeOrigin: true },
      },
    },
  };
});
