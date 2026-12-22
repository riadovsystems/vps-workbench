import { fileURLToPath, URL } from 'node:url'

import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    // Локально: uvicorn app.main:app на 8000 (README, «Фронтенд»).
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
})
