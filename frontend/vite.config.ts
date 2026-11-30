import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // The dev stack serves the app on pmls.localtest.me so the frontend and
    // the API (pmls.localtest.me:8000) are same-site and the CSRF / refresh
    // cookies work. Vite rejects unknown Host headers by default.
    allowedHosts: ['pmls.localtest.me', 'localhost'],
  },
})
