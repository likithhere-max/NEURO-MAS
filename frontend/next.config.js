/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Frame-Options", value: "DENY" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "no-referrer" },
          // the motor and voice tests need the microphone and motion sensors on this site only
          { key: "Permissions-Policy", value: "camera=(), geolocation=(), microphone=(self), accelerometer=(self), gyroscope=(self)" },
        ],
      },
    ];
  },
};

module.exports = nextConfig;
