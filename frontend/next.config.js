/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Next gzips (and therefore BUFFERS) proxied responses; that would hold back the live Server-Sent Events stream.
  compress: false,
  webpack: (config) => {
    config.resolve.alias = {
      ...config.resolve.alias,
      canvas: false,
    };
    return config;
  },
  async rewrites() {
    const backend = process.env.BACKEND_URL || "http://localhost:8000";
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};

module.exports = nextConfig;
