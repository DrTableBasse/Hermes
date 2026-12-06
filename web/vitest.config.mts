import react from "@vitejs/plugin-react"
import { fileURLToPath } from "node:url"
import { defineConfig } from "vitest/config"

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./vitest.setup.ts"],
    // 5 s par défaut : les rendus jsdom dépassent sous charge (runner CI à 2 vCPU).
    testTimeout: 20_000,
    include: ["src/**/*.test.{ts,tsx}"],
    server: { deps: { inline: ["next-intl"] } },
  },
})
