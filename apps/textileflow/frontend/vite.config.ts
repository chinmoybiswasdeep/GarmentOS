import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

// The browser calls /api on its own origin; Vite forwards it to the API, so the session cookie stays first-party.
const api = { "/api": { target: process.env.TEXTILEFLOW_API_URL ?? "http://127.0.0.1:8010" } };

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { proxy: api },
  preview: { proxy: api },
  build: { outDir: process.env.VITE_OUT_DIR ?? "dist" },
});
