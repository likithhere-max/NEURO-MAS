/** @type {import('next').NextConfig} */

// ---- Production guard -----------------------------------------------------------------------------------------------
// On Netlify (or when REQUIRE_PRODUCTION_API=1) the build must know the real backend address. Without it the site would
// silently fall back to http://localhost:8000 and every visitor's browser would try to call their own computer.
const onNetlify = process.env.NETLIFY === "true";
const strict = onNetlify || process.env.REQUIRE_PRODUCTION_API === "1";
const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL || "";

if (strict) {
  let origin = null;
  try {
    origin = new URL(apiBase);
  } catch (e) {
    /* reported below */
  }
  const problems = [];
  if (!origin) problems.push("NEXT_PUBLIC_API_BASE_URL is missing or is not a full URL");
  else {
    if (origin.protocol !== "https:") problems.push("NEXT_PUBLIC_API_BASE_URL must start with https:// (browsers block http from an https site)");
    if (/^(localhost|127\.|0\.0\.0\.0|\[::1\])/.test(origin.hostname)) problems.push("NEXT_PUBLIC_API_BASE_URL points at this computer, not at the Render service");
    if (!origin.pathname.replace(/\/+$/, "").endsWith("/api/v1")) problems.push("NEXT_PUBLIC_API_BASE_URL must end with /api/v1");
  }
  // Only NEXT_PUBLIC_ names reach the browser. A secret named like one is a leak, so the build refuses it.
  const leaked = Object.keys(process.env).filter(
    (k) => k.startsWith("NEXT_PUBLIC_") && /(SECRET|SERVICE_ROLE|GEMINI|PRIVATE|PASSWORD|API_KEY|INVITE)/i.test(k),
  );
  if (leaked.length) problems.push(`these variables would be published to every visitor: ${leaked.join(", ")}. Remove them.`);
  if (problems.length) {
    throw new Error("Production build refused:\n - " + problems.join("\n - "));
  }
}

// ---- Security headers -----------------------------------------------------------------------------------------------
// Content-Security-Policy is switched on for Netlify builds (and with ENABLE_CSP=true). The offline Expo demo build is left
// exactly as it was. The site loads nothing from other hosts: no fonts, scripts, images or analytics.
const csp = onNetlify || process.env.ENABLE_CSP === "true";
let apiOrigin = "";
try {
  apiOrigin = apiBase ? new URL(apiBase).origin : "";
} catch (e) {
  apiOrigin = "";
}

const policy = [
  "default-src 'self'",
  // Next.js writes small inline scripts for hydration; a nonce-based policy needs a middleware and dynamic rendering.
  "script-src 'self' 'unsafe-inline'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  `connect-src 'self' ${apiOrigin}`.trim(),
  "media-src 'self' blob:",
  "worker-src 'self' blob:",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
  ...(onNetlify ? ["upgrade-insecure-requests"] : []),
].join("; ");

const securityHeaders = [
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "no-referrer" },
  // the motor and voice tests need the microphone and motion sensors on this site only
  { key: "Permissions-Policy", value: "camera=(), geolocation=(), microphone=(self), accelerometer=(self), gyroscope=(self)" },
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
  ...(onNetlify ? [{ key: "Strict-Transport-Security", value: "max-age=15552000" }] : []),
  ...(csp ? [{ key: "Content-Security-Policy", value: policy }] : []),
];

const nextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

module.exports = nextConfig;
