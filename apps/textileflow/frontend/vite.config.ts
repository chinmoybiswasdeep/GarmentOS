import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

// The browser calls /api on its own origin; Vite forwards it to the API, so the session cookie stays first-party.
// /vqc/api goes to the VisionQC API and /ft/api to the FactoryTrack API: separate services with their own databases.
const api = {
  "/api": { target: process.env.TEXTILEFLOW_API_URL ?? "http://127.0.0.1:8010" },
  "/vqc": { target: process.env.VISIONQC_API_URL ?? "http://127.0.0.1:8020", rewrite: (p: string) => p.replace(/^\/vqc/, "") },
  "/ft": { target: process.env.FACTORYTRACK_API_URL ?? "http://127.0.0.1:8030", rewrite: (p: string) => p.replace(/^\/ft/, "") },
};

// The built app as `vite preview` serves it (the browser tests use it). The development server leaves these out,
// because its hot reload needs inline scripts.
const headers = {
  "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; connect-src 'self'; font-src 'self'; frame-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "no-referrer",
  "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
};

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { proxy: api },
  preview: { proxy: api, headers },
  build: { outDir: process.env.VITE_OUT_DIR ?? "dist" },
});
