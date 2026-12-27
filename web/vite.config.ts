import { defineConfig } from "vite";

export default defineConfig({
  build: { target: "es2023" },
  server: { proxy: { "/stream": { target: "ws://127.0.0.1:8080", ws: true } } },
});
