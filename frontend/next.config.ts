import type { NextConfig } from "next";

function apiUpstreamOrigin() {
  const value = process.env.OPERATE_API_UPSTREAM?.trim();
  if (!value) return undefined;

  const upstream = new URL(value);
  if (
    !["http:", "https:"].includes(upstream.protocol) ||
    upstream.username ||
    upstream.password ||
    upstream.pathname !== "/" ||
    upstream.search ||
    upstream.hash ||
    (process.env.VERCEL === "1" && upstream.protocol !== "https:")
  ) {
    throw new Error("OPERATE_API_UPSTREAM must be an API origin without a path or credentials.");
  }
  return upstream.origin;
}

const config: NextConfig = {
  output: process.env.OPERATE_STANDALONE_BUILD === "1" ? "standalone" : undefined,
  poweredByHeader: false,
  outputFileTracingRoot: __dirname,
  turbopack: { root: __dirname },
  async rewrites() {
    const upstream = apiUpstreamOrigin();
    if (!upstream) return [];
    return [{ source: "/api/v1/:path*", destination: `${upstream}/api/v1/:path*` }];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Frame-Options", value: "DENY" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "no-referrer" },
          {
            key: "Content-Security-Policy",
            value: "frame-ancestors 'none'; base-uri 'self'; object-src 'none'",
          },
        ],
      },
    ];
  },
};

export default config;
