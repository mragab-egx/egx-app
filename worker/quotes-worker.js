/**
 * AlfaChart — quote refresher.
 *
 * Two jobs, two clocks:
 *   EGX names + indices : POST https://scanner.tradingview.com/egypt/scan
 *                         the feed reports update_mode = delayed_streaming_900, so every EGX
 *                         price is 15 minutes delayed and the worker publishes that number.
 *                         Refreshed only inside the EGX session (10:00–14:45 Cairo, Sun–Thu).
 *   Global instruments  : Yahoo Finance chart API, refreshed every 5 minutes around the clock.
 *                         Each symbol carries its own market_time and market_state, so the app
 *                         can say "live" for crypto, "close 30/12 22:00" for a US index and
 *                         nothing at all about an EGX session.
 *
 * Storage: KV keys QUOTES/latest (EGX), QUOTES/global (global), QUOTES/last_ok.
 * A symbol that fails keeps its previous value AND its previous market_time: an old price
 * with an honest timestamp beats a dropped row.
 */

const TV_SCAN = 'https://scanner.tradingview.com/egypt/scan';
const SYMBOLS_URL = 'https://mragab-egx.github.io/egx-app/data/egx/symbols.json';
const GLOBAL = [
  ['^DJI', 'index'], ['^NDX', 'index'], ['^GSPC', 'index'],
  ['^N225', 'index'], ['^HSI', 'index'], ['000001.SS', 'index'],
  ['^TNX', 'index'], ['^VIX', 'index'],
  ['GC=F', 'commodity'], ['SI=F', 'commodity'], ['BZ=F', 'commodity'], ['CL=F', 'commodity'],
  ['DX-Y.NYB', 'fx'], ['EGP=X', 'fx'], ['BTC-USD', 'crypto'], ['ETH-USD', 'crypto'],
];
const EGX_INDICES = ['EGX30', 'EGX70EWI', 'EGX100EWI'];
function cairoStamp(sec){
  try {
    const d = new Date(sec * 1000);
    const f = new Intl.DateTimeFormat('en-CA', { timeZone:'Africa/Cairo', year:'numeric', month:'2-digit', day:'2-digit',
      hour:'2-digit', minute:'2-digit', second:'2-digit', hour12:false, timeZoneName:'longOffset' });
    const p = {};
    f.formatToParts(d).forEach(x => { p[x.type] = x.value; });
    /* the offset comes from the zone itself, so summer time reads +03:00 without a code change */
    const off = String(p.timeZoneName || 'GMT+02:00').replace('GMT', '') || '+02:00';
    return p.year + '-' + p.month + '-' + p.day + 'T' + p.hour + ':' + p.minute + ':' + p.second + off;
  } catch(e){ return new Date(sec * 1000).toISOString(); }
}
const EGX_CRON = '*/15 8-12 * * SUN-THU';
const GLOBAL_CRON = '*/5 * * * *';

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
  const u = 'https://query1.finance.yahoo.com/v8/finance/chart/' + encodeURIComponent(sym) + '?interval=1d&range=1mo';
  const r = await fetch(u, { headers: { 'user-agent': 'Mozilla/5.0 (compatible; AlfaChart/1.0)' } });
  if (!r.ok) throw new Error('yahoo_' + r.status);
  const d = await r.json();
  const res = d && d.chart && d.chart.result && d.chart.result[0];
  if (!res) throw new Error('yahoo_empty');
  const m = res.meta || {};
  if (m.regularMarketPrice == null) throw new Error('yahoo_no_price');
  const q = (res.indicators && res.indicators.quote && res.indicators.quote[0]) || {};
  const closes = (q.close || []).filter(x => x != null);
  /* the daily change comes from the series itself, never from chartPreviousClose (that one belongs
     to the day before the whole range, which prints a month's move as if it were a day's).
     If the last bar IS the live price, the previous close is the one before it; if the last bar is
     yesterday's close, that close is the previous close and the live price is today's move. */
  let prev = null;
  if(closes.length){
    const lastClose = closes[closes.length - 1];
    const sameAsLive = Math.abs(lastClose - m.regularMarketPrice) <= Math.abs(m.regularMarketPrice) * 1e-4;
    if(sameAsLive) prev = closes.length > 1 ? closes[closes.length - 2] : null;
    else prev = lastClose;
  }
  if(prev == null && m.previousClose != null) prev = m.previousClose;
  return {
    last: m.regularMarketPrice,
    prev_close: prev,
    change_pct: prev ? ((m.regularMarketPrice - prev) / prev) * 100 : null,
    market_time: m.regularMarketTime || null,
    market_state: m.marketState || null,
    prev_time: m.regularMarketPreviousClose != null && m.regularMarketTime ? null : null,
    spark: closes.slice(-20).map(x => Math.round(x * 10000) / 10000),
  };
}

async function refreshEgx(env) {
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
  const mode = Object.values(egx).map(x => x.mode).find(Boolean) || null;
  const payload = {
    ok: Object.keys(egx).length > 0,
    as_of: started,
    /* Cairo is +02:00 in winter and +03:00 in summer: a fixed offset stamps the wrong hour
       for half the year, so the zone is asked rather than assumed */
    as_of_cairo: cairoStamp(started),
    delay_minutes: mode === 'delayed_streaming_900' ? 15 : null,
    source_mode: mode,
    counts: { asked: tickers.length, got: Object.keys(egx).length, indices: Object.keys(idx).length },
    egx, idx, errors,
  };
  if (env && env.QUOTES) {
    if (payload.ok) {
      await env.QUOTES.put('latest', JSON.stringify(payload));
      await env.QUOTES.put('last_ok', String(started));
    }
  }
  return payload;
}

async function refreshGlobal(env) {
  const started = Math.floor(Date.now() / 1000);
  let prev = {};
  if (env && env.QUOTES) {
    try { prev = (await env.QUOTES.get('global', 'json')) || {}; } catch (e) { prev = {}; }
  }
  const prevItems = prev.items || {};
  const items = {};
  const errors = [];
  await Promise.all(GLOBAL.map(async ([sym, group]) => {
    try {
      const q = await yahooQuote(sym);
      items[sym] = Object.assign({ group }, q);
    } catch (e) {
      errors.push(sym + ':' + String(e).slice(0, 40));
      if (prevItems[sym]) items[sym] = prevItems[sym];   /* keep the old price AND its old time */
    }
  }));
  const payload = { ok: Object.keys(items).length > 0, as_of: started, source: 'yahoo', items, errors };
  if (env && env.QUOTES && payload.ok) await env.QUOTES.put('global', JSON.stringify(payload));
  return payload;
}

export default {
  async scheduled(event, env, ctx) {
    const cron = (event && event.cron) || '';
    ctx.waitUntil((async () => {
      await refreshGlobal(env);
      if (cron === EGX_CRON || /^(\*\/15)/.test(cron)) await refreshEgx(env);
    })());
  },
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (request.method === 'OPTIONS') return json({}, 204);
    if (url.pathname === '/refresh') {
      /* an open refresh endpoint is a free button for anyone to burn KV writes: it needs the
         shared secret, and a missing secret refuses instead of opening the door */
      const want = env && env.REFRESH_TOKEN ? String(env.REFRESH_TOKEN) : '';
      const got = request.headers.get('x-refresh-token') || url.searchParams.get('token') || '';
      if (!want || got !== want) return json({ error: 'unauthorized' }, 401);
      return json({ egx: await refreshEgx(env), global: await refreshGlobal(env) });
    }
    if (url.pathname === '/health') {
      const last = env && env.QUOTES ? await env.QUOTES.get('last_ok') : null;
      return json({ ok: true, last_ok: last ? Number(last) : null });
    }
    if (url.pathname === '/global') {
      const g = env && env.QUOTES ? await env.QUOTES.get('global', 'json') : null;
      if (!g) return json({ ok: false, error: 'no_global_yet' }, 503);
      return json(g, 200, 30);
    }
    const cached = env && env.QUOTES ? await env.QUOTES.get('latest', 'json') : null;
    const g = env && env.QUOTES ? await env.QUOTES.get('global', 'json') : null;
    if (!cached && !g) return json({ ok: false, error: 'no_data_yet' }, 503);
    const out = Object.assign({}, cached || { ok: true });
    if (g) out.global = g;
    return json(out, 200, 30);
  },
};
