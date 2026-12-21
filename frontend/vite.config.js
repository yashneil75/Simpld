import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Dev server proxies /api to the Python backend so a plain browser can use
// relative URLs. The Tauri shell loads this server in dev and dist/ in prod.
export default defineConfig({
  plugins: [react()],
  // Relative asset paths, so dist/ works wherever it is served from.
  base: './',
  server: {
    port: 5173,
    fs: { allow: ['..'] },
    proxy: {
      '/api': {
        target: process.env.VITE_BACKEND_URL || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
});
