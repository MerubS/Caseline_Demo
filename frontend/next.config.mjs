import { dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

/** @type {import('next').NextConfig} */
const isProd = process.env.NODE_ENV === 'production';

const nextConfig = {
  // Production builds are a static site (out/) served from S3 + CloudFront; CloudFront routes /api/* to the backend.
  ...(isProd ? { output: 'export' } : {}),
  images: { unoptimized: true },
  // This folder is the app root, even if a lockfile exists further up the tree.
  outputFileTracingRoot: dirname(fileURLToPath(import.meta.url)),
  // Local dev with NEXT_PUBLIC_API_MODE=http: forward /api/* to the backend (make api, port 8000).
  ...(!isProd
    ? {
        async rewrites() {
          return [{ source: '/api/:path*', destination: `${process.env.BACKEND_URL || 'http://localhost:8000'}/api/:path*` }];
        },
      }
    : {}),
  webpack: (config) => {
    // pdf.js has an optional Node-only "canvas" dependency the browser viewer does not need
    config.resolve.alias.canvas = false;
    return config;
  },
};

export default nextConfig;
