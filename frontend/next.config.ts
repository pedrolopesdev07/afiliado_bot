import type { NextConfig } from "next";

const backend = process.env.API_ORIGIN || "http://127.0.0.1:8000";
if (process.env.VERCEL && (!process.env.API_ORIGIN || new URL(backend).protocol !== "https:")) {
  throw new Error("Configure API_ORIGIN com a URL HTTPS do backend.");
}

const config: NextConfig = {
  output: "standalone",
  outputFileTracingRoot: process.cwd(),
  poweredByHeader: false,
  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: backend + "/api/v1/:path*" }];
  },
  async headers() {
    return [{ source: "/:path*", headers: [
      {key: "X-Frame-Options", value: "DENY"},
      {key: "X-Content-Type-Options", value: "nosniff"},
      {key: "Referrer-Policy", value: "no-referrer"},
      {key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()"},
      {key: "Strict-Transport-Security", value: "max-age=31536000"},
    ] }];
  },
};
export default config;
