import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const api = 'http://127.0.0.1:8877'
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': api,
      '/sources': api,
      '/ws': { target: api.replace('http', 'ws'), ws: true },
    },
  },
})
