// Worker de entrada en Cloudflare: sirve la app de Next.js (generada por OpenNext),
// añade las cabeceras de seguridad que antes ponía vercel.json y sustituye al cron
// de Vercel que mantenía despierto Supabase (/api/keepalive).
// @ts-nocheck
import handler from "../.open-next/worker.js";

const CABECERAS = {
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "X-XSS-Protection": "1; mode=block",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "Strict-Transport-Security": "max-age=63072000",
  "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()",
  "Content-Security-Policy":
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https://images.pexels.com; media-src 'self'; font-src 'self' data:; connect-src 'self' https://*.supabase.co wss://*.supabase.co; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'; upgrade-insecure-requests",
};

export default {
  async fetch(request, env, ctx) {
    const res = await handler.fetch(request, env, ctx);
    const out = new Response(res.body, res);
    for (const [k, v] of Object.entries(CABECERAS)) if (!out.headers.has(k)) out.headers.set(k, v);
    if (new URL(request.url).pathname.startsWith("/video/")) {
      out.headers.set("Cache-Control", "public, max-age=31536000, immutable");
    }
    return out;
  },
  async scheduled(_event, env, ctx) {
    const url = (env.NEXT_PUBLIC_APP_URL || "https://app.citalista.workers.dev") + "/api/keepalive";
    ctx.waitUntil(handler.fetch(new Request(url), env, ctx));
  },
};
