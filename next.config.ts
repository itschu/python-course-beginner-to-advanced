import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Lessons are read from content/ while the site runs, so a standalone build (Hostinger) must include it.
  outputFileTracingIncludes: { "/*": ["./content/**/*"] },
  // Like pg, which Next.js already keeps out of the bundle.
  serverExternalPackages: ["mysql2"],
  async headers() {
    return [
      {
        // Always fetch the latest service worker, so updates to it reach visitors.
        source: "/sw.js",
        headers: [{ key: "Cache-Control", value: "no-cache, no-store, must-revalidate" }],
      },
    ];
  },
};

export default nextConfig;
