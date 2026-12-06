import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { fileURLToPath } from 'node:url'

export default defineConfig({
  plugins: [react()],
  build: { assetsDir: 'product-assets' },
  server: {
    host: '127.0.0.1', strictPort: true,
    fs: { allow: [fileURLToPath(new URL('.', import.meta.url)), fileURLToPath(new URL('../contracts', import.meta.url))] },
    proxy: { '/api/v1': 'http://127.0.0.1:8766' },
  },
})
