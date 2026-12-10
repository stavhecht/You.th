import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";
import { VitePWA } from "vite-plugin-pwa";

export default defineConfig({
  plugins: [
    react(),
    // Installable app + offline shell. `injectRegister: "script"` registers the
    // worker from a file, not an inline script, so the production CSP still holds.
    // The worker precaches only the built js/css/html: /api is never cached
    // (articles and sign-in must be live), and media stays on the network.
    VitePWA({
      registerType: "autoUpdate",
      injectRegister: "script",
      includeAssets: ["icons/apple-touch-icon.png", "icons/favicon-48.png", "icons/favicon.svg"],
      manifest: {
        name: "You.th",
        short_name: "You.th",
        description:
          "Health, skincare and training claims read against the studies behind them.",
        start_url: "/",
        scope: "/",
        display: "standalone",
        background_color: "#fffefa",
        theme_color: "#fffefa",
        icons: [
          { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
          { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png" },
          {
            src: "/icons/maskable-512.png",
            sizes: "512x512",
            type: "image/png",
            purpose: "maskable",
          },
        ],
      },
      workbox: {
        navigateFallback: "/index.html",
        // The API (including /api/share previews) and crawler files are the server's, never the shell.
        navigateFallbackDenylist: [/^\/api\//, /^\/robots\.txt$/, /^\/sitemap\.xml$/],
      },
      // The dev server (:5173) serves the manifest and a worker too, so install can be
      // tried without a separate build + preview. Its worker caches nothing but the shell page.
      devOptions: {
        enabled: true,
        navigateFallbackAllowlist: [/^(?!\/api\/).*/],
      },
    }),
  ],
  resolve: {
    alias: { "@": path.resolve(__dirname, "./src") },
  },
  server: {
    // Proxying keeps the app same-origin in dev, so the API contract doesn't
    // change shape between dev and production. The target is configurable for
    // one reason: inside docker compose the API is `backend`, not localhost.
    // `xfwd` adds X-Forwarded-For, so the API's rate limits count the browser
    // and not this proxy. Without it every visitor shared one address, and ten
    // wrong passwords from anyone locked everyone out.
    proxy: {
      "/api": {
        target: process.env.VITE_API_PROXY_TARGET ?? "http://localhost:8000",
        xfwd: true,
      },
    },
    // Bind mounts on Docker Desktop do not deliver inotify events reliably, so
    // the container sets this and HMR keeps working. Off by default - polling
    // burns CPU for nothing when the files are local.
    watch: process.env.VITE_DEV_POLL ? { usePolling: true, interval: 300 } : undefined,
  },
});
