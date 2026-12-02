import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // The app calls the API at the relative path /api (same origin), so the dev
    // server forwards it to Django. In docker compose this is http://backend:8000.
    proxy: {
      '/api': {
        target: process.env.API_PROXY_TARGET || 'http://localhost:8000',
        changeOrigin: false,
      },
      // Single sign-on endpoints used by GitLab ("Sign in with PLMS")
      '/oidc': {
        target: process.env.API_PROXY_TARGET || 'http://localhost:8000',
        changeOrigin: false,
      },
    },
  },
})
