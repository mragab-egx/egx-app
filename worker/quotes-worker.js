/**
 * AlfaChart — EGX quote refresher.
 *
 * Cron: every 15 minutes, Sunday–Thursday, 08:00–12:45 UTC (10:00–14:45 Cairo),
 * so it only runs inside the EGX session and sleeps the rest of the day.
 *
 * Sources (no API key for either):
 *   EGX names + EGX indices : POST https://scanner.tradingview.com/egypt/scan
 *                             the feed reports update_mode = delayed_streaming_900
 *                             → every price here is 15 minutes delayed. The worker
 *                             publishes that number, it never claims "live".
 *   Gold, oil, global indices: Yahoo Finance chart API (per-symbol delay measured
 *                             from regularMarketTime).
 *
 * Storage: one KV key, QUOTES/latest. GET /quotes serves it with a short cache.
 */

const TV_SCAN = 'https://scanner.tradingview.com/egypt/scan';
const SYMBOLS_URL = 'https://mragab-egx.github.io/egx-app/data/egx/symbols.json';
const GLOBAL = [
  ['^GSPC', 'index'], ['^DJI', 'index'], ['^IXIC', 'index'], ['^FTSE', 'index'],
  ['^GDAXI', 'index'], ['^N225', 'index'], ['^HSI', 'index'], ['000001.SS', 'index'],
  ['^TNX', 'index'], ['^VIX', 'index'],
  ['GC=F', 'commodity'], ['SI=F', 'commodity'], ['BZ=F', 'commodity'], ['CL=F', 'commodity'],
  ['DX-Y.NYB', 'fx'], ['EGP=X', 'fx'], ['BTC-USD', 'crypto'], ['ETH-USD', 'crypto'],
];
// TradingView's Egypt scanner has no Sharia index symbol (six candidates all return zero),
// so the worker asks only for the three indices that actually exist.
const EGX_INDICES = ['EGX30', 'EGX70EWI', 'EGX100EWI'];

const json = (obj, status = 200, maxAge = 0) =>
  new Response(JSON.stringify(obj), {
    status,
    headers: {
      'content-type': 'application/json; charset=utf-8',
      'access-control-allow-origin': '*',
      'access-control-allow-methods': 'GET, OPTIONS',
      'cache-control': maxAge ? `public, max-age=${maxAge}` : 'no-store',
    },
  });

async function tvQuotes(tickers) {
  const out = {};
  const chunks = [];
  for (let i = 0; i < tickers.length; i += 100) chunks.push(tickers.slice(i, i + 100));
  for (const part of chunks) {
    const body = JSON.stringify({
      symbols: { tickers: part.map(t => 'EGX:' + t) },
      columns: ['name', 'close', 'change', 'volume', 'Value.Traded', 'update_mode'],
    });
    const r = await fetch(TV_SCAN, {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'user-agent': 'Mozilla/5.0 (compatible; AlfaChart/1.0)' },
      body,
    });
    if (!r.ok) throw new Error('tv_status_' + r.status);
    const d = await r.json();
    for (const row of d.data || []) {
      const t = String(row.s || '').replace(/^EGX:/, '');
      const [name, close, change, volume, traded, mode] = row.d || [];
      if (close == null || !isFinite(close) || close <= 0) continue;
      out[t] = { c: close, chg: change, vol: volume, val: traded, mode };
    }
  }
  return out;
}

async function yahooQuote(sym) {
  const u = 'https://query1.finance.yahoo.com/v8/finance/chart/' + encodeURIComponent(sym) + '?interval=1d&range=5d';
  const r = await fetch(u, { headers: { 'user-agent': 'Mozilla/5.0 (compatible; AlfaChart/1.0)' } });
  if (!r.ok) return null;
  const d = await r.json();
  const m = d && d.chart && d.chart.result && d.chart.result[0] && d.chart.result[0].meta;
  if (!m || m.regularMarketPrice == null) return null;
  const prev = m.chartPreviousClose != null ? m.chartPreviousClose : m.previousClose;
  return {
    last: m.regularMarketPrice,
    prev_close: prev != null ? prev : null,
    change_pct: prev ? ((m.regularMarketPrice - prev) / prev) * 100 : null,
    market_time: m.regularMarketTime || null,
  };
}

async function refresh(env) {
  const started = Math.floor(Date.now() / 1000);
  const errors = [];

  let tickers = [];
  try {
    const r = await fetch(SYMBOLS_URL, { headers: { 'user-agent': 'Mozilla/5.0 (compatible; AlfaChart/1.0)' } });
    const list = await r.json();
    tickers = (Array.isArray(list) ? list : [])
      .filter(x => x && (x.status || 'active') !== 'suspended')
      .map(x => x.ticker || x.t)
      .filter(Boolean);
  } catch (e) { errors.push('symbols:' + String(e).slice(0, 60)); }

  let egx = {}, idx = {};
  if (tickers.length) {
    try { egx = await tvQuotes(tickers); } catch (e) { errors.push('tv_quotes:' + String(e).slice(0, 60)); }
    try { idx = await tvQuotes(EGX_INDICES); } catch (e) { errors.push('tv_indices:' + String(e).slice(0, 60)); }
  }

  const global = {};
  await Promise.all(GLOBAL.map(async ([sym, group]) => {
    try {
      const q = await yahooQuote(sym);
      if (q) global[sym] = Object.assign({ group }, q);
    } catch (e) { /* one symbol failing never blocks the rest */ }
  }));

  const mode = Object.values(egx).map(x => x.mode).find(Boolean) || null;
  const payload = {
    ok: Object.keys(egx).length > 0,
    as_of: started,
    as_of_cairo: new Date(started * 1000 + 2 * 3600 * 1000).toISOString().replace('Z', '+02:00'),
    delay_minutes: mode === 'delayed_streaming_900' ? 15 : null,
    source_mode: mode,
    counts: {
      asked: tickers.length,
      got: Object.keys(egx).length,
      indices: Object.keys(idx).length,
      global: Object.keys(global).length,
    },
    egx, idx, global, errors,
  };

  if (env && env.QUOTES) {
    await env.QUOTES.put('latest', JSON.stringify(payload));
    await env.QUOTES.put('last_ok', String(started));
  }
  return payload;
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(refresh(env));
  },
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (request.method === 'OPTIONS') return json({}, 204);
    if (url.pathname === '/refresh') return json(await refresh(env));
    if (url.pathname === '/health') {
      const last = env && env.QUOTES ? await env.QUOTES.get('last_ok') : null;
      return json({ ok: true, last_ok: last ? Number(last) : null });
    }
    const cached = env && env.QUOTES ? await env.QUOTES.get('latest', 'json') : null;
    if (!cached) return json({ ok: false, error: 'no_data_yet' }, 503);
    return json(cached, 200, 60);
  },
};
