// Cloudflare Worker: приём визитов с сайта, просмотр статистики по токену.
// Хранилище — D1 (SQLite в Cloudflare). Бесплатно: 5 млн чтений и 100 тыс. записей в сутки.

export default {
  async fetch(request, env) {
    const cors = {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "POST, GET, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type, Authorization",
    };
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: cors });

    const url = new URL(request.url);

    // приём визита
    if (request.method === "POST" && url.pathname === "/") {
      let data = {};
      try { data = await request.json(); } catch { return json({ ok: false }, 400, cors); }
      const cf = request.cf || {};
      await env.DB.prepare(
        `INSERT INTO visits (ts, ip, country, city, region, asn_org, path, ref, lang, tz,
          screen, viewport, dpr, touch, cores, mem, ua, vid, colo)
         VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)`
      ).bind(
        Date.now(),
        request.headers.get("CF-Connecting-IP") || "",
        cf.country || "", cf.city || "", cf.region || "", cf.asOrganization || "",
        String(data.path || "").slice(0, 300),
        String(data.ref || "").slice(0, 300),
        String(data.lang || "").slice(0, 24),
        String(data.tz || "").slice(0, 48),
        String(data.screen || "").slice(0, 24),
        `${data.vw || 0}x${data.vh || 0}`,
        Number(data.dpr || 1),
        Number(data.touch || 0),
        Number(data.cores || 0),
        Number(data.mem || 0),
        String(data.ua || request.headers.get("User-Agent") || "").slice(0, 500),
        String(data.vid || "").slice(0, 40),
        cf.colo || ""
      ).run();
      return json({ ok: true }, 200, cors);
    }

    // чтение — только с токеном
    if (request.method === "GET" && url.pathname === "/api/visits") {
      const auth = request.headers.get("Authorization") || "";
      const token = auth.replace(/^Bearer\s+/i, "");
      if (!env.ADMIN_TOKEN || token !== env.ADMIN_TOKEN) return json({ ok: false, error: "unauthorized" }, 401, cors);
      const limit = Math.min(Number(url.searchParams.get("limit") || 500), 2000);
      const rows = await env.DB.prepare(
        `SELECT * FROM visits ORDER BY ts DESC LIMIT ?`
      ).bind(limit).all();
      const stats = await env.DB.prepare(
        `SELECT
           (SELECT COUNT(*) FROM visits) AS total,
           (SELECT COUNT(DISTINCT ip) FROM visits) AS uniques,
           (SELECT COUNT(*) FROM visits WHERE ts > ?) AS today,
           (SELECT COUNT(DISTINCT vid) FROM visits) AS visitors`
      ).bind(Date.now() - 86400000).first();
      return json({ ok: true, stats, visits: rows.results }, 200, cors);
    }

    return json({ ok: true, service: "warz-stats" }, 200, cors);
  },
};

function json(obj, status, cors) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", ...cors },
  });
}
