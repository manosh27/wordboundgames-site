/* wordbound-notify: stores "Get notified" signups for The Last Lexicon.
   POST /notify  {"name": "...", "email": "...", "website": ""}  ->  {"ok": true}
   "website" is a honeypot: people never see it, bots fill it in. */

const EMAIL_RE = /^[^\s@<>()",;:]+@[^\s@<>()",;:]+\.[^\s@<>()",;:]{2,}$/;

function corsHeaders(origin, env) {
  const allowed = (env.ALLOWED_ORIGINS || "").split(",").map((s) => s.trim());
  const ok = allowed.includes(origin) || /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(origin);
  return ok
    ? {
        "Access-Control-Allow-Origin": origin,
        "Access-Control-Allow-Methods": "POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type",
        "Access-Control-Max-Age": "86400",
        Vary: "Origin",
      }
    : null;
}

function reply(status, body, cors) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", ...(cors || {}) },
  });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const origin = request.headers.get("Origin") || "";
    const cors = corsHeaders(origin, env);

    if (url.pathname !== "/notify") return reply(404, { ok: false, error: "not_found" }, cors);
    if (request.method === "OPTIONS") return cors ? new Response(null, { status: 204, headers: cors }) : new Response(null, { status: 403 });
    if (request.method !== "POST") return reply(405, { ok: false, error: "method_not_allowed" }, cors);
    if (!cors) return reply(403, { ok: false, error: "forbidden" });

    const ip = request.headers.get("CF-Connecting-IP") || "unknown";
    if (env.LIMITER) {
      const { success } = await env.LIMITER.limit({ key: ip });
      if (!success) return reply(429, { ok: false, error: "rate_limited" }, cors);
    }

    let data;
    try {
      data = await request.json();
    } catch {
      return reply(400, { ok: false, error: "bad_request" }, cors);
    }
    if (!data || typeof data !== "object") return reply(400, { ok: false, error: "bad_request" }, cors);

    // Honeypot filled in: pretend it worked, store nothing.
    if (typeof data.website === "string" && data.website.trim() !== "") return reply(200, { ok: true }, cors);

    const name = typeof data.name === "string" ? data.name.trim().replace(/\s+/g, " ") : "";
    const email = typeof data.email === "string" ? data.email.trim().toLowerCase() : "";
    if (!name || name.length > 100) return reply(400, { ok: false, error: "invalid_name" }, cors);
    if (!email || email.length > 254 || !EMAIL_RE.test(email)) return reply(400, { ok: false, error: "invalid_email" }, cors);

    // Signing up twice just refreshes the name; the reply is the same either way.
    await env.DB.prepare(
      `INSERT INTO signups (name, email) VALUES (?1, ?2)
       ON CONFLICT(email) DO UPDATE SET name = excluded.name,
         updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')`
    )
      .bind(name, email)
      .run();

    return reply(200, { ok: true }, cors);
  },
};
