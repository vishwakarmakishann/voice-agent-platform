import type { NextConfig } from "next";

const securityHeaders = [
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  // The console needs the microphone; nothing else.
  { key: "Permissions-Policy", value: "microphone=(self), camera=(), geolocation=()" },
];

/**
 * Development only: host names other than localhost the dev server is opened from (for example a
 * phone over Tailscale) may load its development resources. They are the hosts of WEB_ORIGINS,
 * the addresses the app is served at, so there is one list to keep.
 */
function devOriginHosts(): string[] {
  return (process.env.WEB_ORIGINS ?? "")
    .split(",")
    .map((origin) => origin.trim())
    .filter(Boolean)
    .map((origin) => new URL(origin).hostname);
}

const nextConfig: NextConfig = {
  // Self-contained server bundle for the Docker image.
  output: "standalone",
  poweredByHeader: false,
  // Hide the Next.js development overlay button; build and runtime errors still show in dev.
  devIndicators: false,
  allowedDevOrigins: devOriginHosts(),
  // Tailwind CSS v4 via its Turbopack loader (as set up by create-next-app).
  turbopack: {
    rules: {
      "*.css": { loaders: ["@tailwindcss/turbopack"], as: "*.css" },
    },
  },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
