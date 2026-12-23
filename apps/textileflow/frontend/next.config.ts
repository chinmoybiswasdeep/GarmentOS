import type { NextConfig } from "next";

const api = process.env.TEXTILEFLOW_API_URL ?? "http://127.0.0.1:8010";

const config: NextConfig = {
  // Rewrites are fixed at build time, so a build for another API address gets its own folder.
  distDir: process.env.NEXT_DIST_DIR ?? ".next",
  output: process.env.NEXT_STANDALONE ? "standalone" : undefined,
  // The browser only talks to this origin, so the session cookie can stay SameSite=Strict.
  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: `${api}/api/v1/:path*` }];
  },
  async headers() {
    return [{ source: "/((?!api/).*)", headers: [
      { key: "X-Frame-Options", value: "DENY" },
      { key: "X-Content-Type-Options", value: "nosniff" },
      { key: "Referrer-Policy", value: "same-origin" },
    ] }];
  },
};
export default config;
