import type { NextConfig } from "next";

const config: NextConfig = {
  output: process.env.ATLAS_STANDALONE ? "standalone" : undefined, // the Docker image uses the standalone build
  poweredByHeader: false,
  outputFileTracingRoot: process.cwd(),
  async headers() {
    return [{ source: "/:path*", headers: [
      { key: "X-Content-Type-Options", value: "nosniff" },
      { key: "X-Frame-Options", value: "DENY" },
      { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
    ] }];
  },
};
export default config;
