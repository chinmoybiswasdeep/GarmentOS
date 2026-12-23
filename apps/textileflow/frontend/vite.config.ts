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

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { proxy: api },
  preview: { proxy: api },
  build: { outDir: process.env.VITE_OUT_DIR ?? "dist" },
});
