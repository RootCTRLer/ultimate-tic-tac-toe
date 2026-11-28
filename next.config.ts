import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  /* config options here */
  images: {
    unoptimized: true,
  },
  cacheComponents: true,
  partialPrefetching: true,
  transpilePackages: ['three'],
  async rewrites() {
    return process.env.NODE_ENV === 'development'
      ? [{ source: '/api/play', destination: 'http://127.0.0.1:8000/api/play' }]
      : [];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
