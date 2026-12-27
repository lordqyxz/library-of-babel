import { fileURLToPath, URL } from "node:url"
import { defineConfig } from "vite"
import react from "@vitejs/plugin-react"
import tailwindcss from "@tailwindcss/vite"

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: {
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8766",
        changeOrigin: true,
        configure(proxy) {
          proxy.on("proxyReq", (req, incoming) => {
            if (incoming.headers.origin === "http://" + incoming.headers.host)
              req.setHeader("Origin", "http://127.0.0.1:8766")
          })
        },
      },
    },
  },
  build: {
    outDir: "../lab/workspace_static",
    emptyOutDir: true,
    sourcemap: false,
    rollupOptions: {
      output: { manualChunks: { react: ["react", "react-dom/client"], icons: ["lucide-react"] } },
    },
  },
})
