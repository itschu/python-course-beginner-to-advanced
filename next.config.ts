import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Lessons are read from content/ while the site runs, so a standalone build (Hostinger) must include it.
  outputFileTracingIncludes: { "/*": ["./content/**/*"] },
  // Like pg, which Next.js already keeps out of the bundle.
  serverExternalPackages: ["mysql2"],
  experimental: {
    // Compile CSS inside the build process. The default uses a helper process that connects back over 127.0.0.1, which
    // Hostinger's build servers block. Node.js 24.13.1 and newer ignore this and use the default.
    turbopackPluginRuntimeStrategy: "workerThreads",
  },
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
