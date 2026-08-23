import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Builds to web/dist, which the FastAPI process serves. In dev, /api is proxied to
// the local API so the front end talks to the same paths it will in production.
export default defineConfig({
  plugins: [react()],
  build: { outDir: 'dist' },
  server: {
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
})
