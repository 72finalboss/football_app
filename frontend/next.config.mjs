const isCapacitorExport = process.env.CAPACITOR_BUILD === "true";

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  images: {
    unoptimized: true,
  },
  ...(isCapacitorExport
    ? {
        output: "export",
        trailingSlash: true,
      }
    : {
        async rewrites() {
          const backendUrl =
            process.env.BACKEND_INTERNAL_URL || "http://127.0.0.1:8000";
          return [
            {
              source: "/api/v1/:path*",
              destination: `${backendUrl}/api/v1/:path*`,
            },
          ];
        },
      }),
};

export default nextConfig;
