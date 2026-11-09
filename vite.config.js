import { defineConfig } from 'vite';
import path from 'node:path';

const root = import.meta.dirname;

export default defineConfig({
  base: './',
  root: path.resolve(root, 'client'),
  publicDir: path.resolve(root, 'client/public'),
  build: {
    outDir: path.resolve(root, 'client/dist'),
    emptyOutDir: true
  },
  server: {
    port: 3000,
    proxy: {
      '/api': 'http://127.0.0.1:4932'
    }
  }
});
