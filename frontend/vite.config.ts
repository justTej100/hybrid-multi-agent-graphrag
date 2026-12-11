import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { katexWoff2Only } from './katexFonts.ts';

export default defineConfig({
  plugins: [katexWoff2Only(), react()],
  server: {
    port: 5173,
    proxy: {
      '/auth': 'http://localhost:8000',
      '/documents': 'http://localhost:8000',
      '/chat': 'http://localhost:8000',
      '/search': 'http://localhost:8000',
      // /graph, /admin and /flashcards alone are pages, so a refresh must stay with Vite.
      '^/flashcards/.+': 'http://localhost:8000',
      '/logout': 'http://localhost:8000',
      '/health': 'http://localhost:8000',
      '^/admin/.+': 'http://localhost:8000',
      '/me': 'http://localhost:8000',
      '^/graph/.+': 'http://localhost:8000',
      '/sessions': 'http://localhost:8000',
      '/exercises': 'http://localhost:8000',
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
});
