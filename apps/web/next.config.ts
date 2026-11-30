import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  reactStrictMode: true,
  // The app is served behind rag-proxy at http://localhost:18080 in development.
  allowedDevOrigins: ["localhost", "127.0.0.1"],
};

export default nextConfig;
