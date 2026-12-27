import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  output: "standalone",
  // Next.js must not write its own notes for coding agents into the project.
  agentRules: false,
  experimental: { agentUpgrade: false },
  typedRoutes: true,
  devIndicators: false, // the floating "N" button would sit on top of the design
};

export default nextConfig;
