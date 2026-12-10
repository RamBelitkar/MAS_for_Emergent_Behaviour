import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Dev server proxies the Python backend (port 8000), so the UI code always uses relative URLs.
export default defineConfig({
  plugins: [react()],
  base: './',
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://localhost:8000',
      '/ws': { target: 'ws://localhost:8000', ws: true },
    },
  },
})
