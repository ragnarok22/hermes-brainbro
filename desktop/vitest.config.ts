import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  resolve: {
    alias: {
      '@hermes/plugin-sdk': fileURLToPath(new URL('./tests/sdk-mock.tsx', import.meta.url)),
    },
  },
  test: { environment: 'jsdom' },
})
