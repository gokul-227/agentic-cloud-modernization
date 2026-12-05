import type { NextConfig } from "next";

// Static export: the web app is a client-rendered SPA served from a CDN (architecture review 12.2).
// It talks to the API at NEXT_PUBLIC_API_URL; no Node server runs in production.
const nextConfig: NextConfig = {
  output: "export",
  trailingSlash: true,
  images: { unoptimized: true },
  turbopack: {
    rules: {
      "*.css": { loaders: ["@tailwindcss/turbopack"], as: "*.css" },
    },
  },
};

export default nextConfig;
