/**
 * Free Cloudflare Worker proxy for ~15-minute delayed EGX intraday candles (15m / 60m).
 *
 * Deploy free on Cloudflare Workers (100,000 req/day free), then set in config.json:
 *   { "intradayProxy": "https://<your-worker>.workers.dev" }
 *
 * Endpoint:
 *   GET /intraday?ticker=COMI&interval=15m
 * Returns columnar JSON matching AlfaChart's data/i/<TICKER>_m15.json format:
 *   { "t": [...], "o": [...], "h": [...], "l": [...], "c": [...], "v": [...] }
 */
export default {
  async fetch(request, env, ctx) {
    const cors = {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Methods': 'GET, OPTIONS',
      'Access-Control-Allow-Headers': 'Content-Type',
      'Content-Type': 'application/json; charset=utf-8',
    };
    if (request.method === 'OPTIONS') {
      return new Response(null, { status: 204, headers: cors });
    }

    const url = new URL(request.url);
    if (url.pathname !== '/intraday') {
      return new Response(JSON.stringify({ ok: true, usage: '/intraday?ticker=COMI&interval=15m' }), { status: 200, headers: cors });
    }

    const ticker = (url.searchParams.get('ticker') || '').toUpperCase().replace(/[^A-Z0-9._-]/g, '');
    const interval = url.searchParams.get('interval') === '60m' ? '60m' : '15m';
    if (!ticker) {
      return new Response(JSON.stringify({ error: 'missing ticker' }), { status: 400, headers: cors });
    }

    const cacheKey = new Request(url.toString(), request);
    const cache = caches.default;
    const hit = await cache.match(cacheKey);
    if (hit) return hit;

    const range = interval === '60m' ? '60d' : '1mo';
    const ySym = ticker.endsWith('.CA') ? ticker : `${ticker}.CA`;
    const upstream = `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(ySym)}?interval=${interval}&range=${range}`;

    try {
      const r = await fetch(upstream, {
        headers: { 'User-Agent': 'Mozilla/5.0 (compatible; AlfaChart/1.0)' },
      });
      if (!r.ok) {
        return new Response(JSON.stringify({ error: 'upstream_status', status: r.status }), { status: 502, headers: cors });
      }
      const data = await r.json();
      const res = data?.chart?.result?.[0];
      const ts = res?.timestamp || [];
      const q = res?.indicators?.quote?.[0] || {};
      const T = [], O = [], H = [], L = [], C = [], V = [];
      for (let i = 0; i < ts.length; i++) {
        const c = q.close?.[i];
        if (c == null || !isFinite(c) || c <= 0) continue;
        const o = q.open?.[i] ?? c;
        const h = q.high?.[i] ?? c;
        const l = q.low?.[i] ?? c;
        if (Math.min(o, h, l, c) <= 0 || h < l) continue;
        T.push(Math.floor(ts[i]));
        O.push(Math.round(o * 100) / 100);
        H.push(Math.round(h * 100) / 100);
        L.push(Math.round(l * 100) / 100);
        C.push(Math.round(c * 100) / 100);
        V.push(Math.floor(q.volume?.[i] || 0));
      }
      const body = JSON.stringify({ t: T, o: O, h: H, l: L, c: C, v: V, source: 'yahoo_delayed_15m' });
      const resp = new Response(body, {
        status: 200,
        headers: { ...cors, 'Cache-Control': 'public, max-age=120' },
      });
      ctx.waitUntil(cache.put(cacheKey, resp.clone()));
      return resp;
    } catch (err) {
      return new Response(JSON.stringify({ error: 'fetch_failed' }), { status: 502, headers: cors });
    }
  },
};
