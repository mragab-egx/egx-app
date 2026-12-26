# AlfaChart v2 — information architecture (structure only, no visual design)

Design study owns styling. This file fixes the sections, routes, data contracts and page anatomy so the
data layer and the design can be built against the same skeleton.

## Universe

- `symbols.json` today: 302 entries = 298 `stock` + 2 `index` + 1 `fx` + 1 `gold`.
- Of the 298 `stock` entries, 11 are EGX bond codes (`EGS…`, e.g. `EGS30AJ1C016-EGP`) → **287 named stocks**.
- The verified paid source quotes 277. Delta to settle with the data-sources task: which 10 of the 287 are
  not in that universe (suspended / delisted / renamed). Until settled the app reads `symbols.json` and shows
  whatever has bars.

## Sections and routes (hash routing, static)

| Route | Section | Source files |
|---|---|---|
| `#/egx` | Egyptian market — all names, search + sort | `data/index.json`, `symbols.json` |
| `#/stock/<ID>` | one page per stock | `data/s/<ID>.json`, `data/index.json`, `data/shal.json`, news files |
| `#/global` | Dow, Nasdaq, gold, silver, oil, BTC, ETH + their news | `data/index.json` (kinds fx/gold/crypto/index) |
| `#/inflation` | Egypt and US inflation | `data/inflation.json` (to be built) |

Default route `#/egx`. Every route must render at 360×740 portrait, 740×360 landscape, tablet and desktop
(one breakpoint-driven grid, no fixed widths).

## Per-stock page anatomy (order is fixed, styling is not)

1. Header: Arabic + English name, last price, change, session badge (`آخر جلسة: …`, red when the bar is older
   than the expected session).
2. Timeframe switch: `1D` (available now), `1H` as an add-on behind a flag until hourly depth is settled.
3. Chart: candles + EMA50/EMA200, TradingView Lightweight Charts attribution kept.
4. Key stats from `data/index.json`: last, prev, change %, bars available, source.
5. Analysis blocks already shipped: Shalboka verdict, SMC levels, Fibonacci, his own levels.
6. News / disclosures for this ticker: official EGX disclosures first, market headlines after.

## Data contracts

- `data/s/<ID>.json` — `{t:[YYYY-MM-DD], o:[], h:[], l:[], c:[], v:[]}`, newest last.
  **Now 800 bars (~3.3 years) instead of 250.** ~34 KB per file, ~10 MB for the universe.
- `data/index.json` — `{fetched_at, source, ok, tv_only, total, missing, items:[{id,name,kind,last,prev,date,n}]}`.
- `data/alerts.json` — `{updated_at, session, asof, count, alerts:[{symbol,src,kind,label,price,side,prev_close,last_close,date}]}`.
- `data/shal.json` — Shalboka verdicts per stock.
- `data/h1/<ID>/<YYYY>.json`, `data/h4/…` — intraday store, existing.
- News (not built): `data/news/market.json` (RSS headlines) and `data/news/<ID>.json` (disclosures).

## Scheduled jobs (all GitHub Actions, no server)

- `refresh-data` — Sun–Thu 13:25 UTC, pulls daily bars (TradingView socket, Yahoo fallback), writes
  `data/s/*` + `index.json` + `shal.json`, commits.
- `refresh-tv` — Sun–Thu 13:45 UTC, intraday store.
- `level-alerts` — Sun–Thu 19:15 UTC, recomputes `alerts.json` from the latest session.
- News jobs — not built.

## Blocked / open

1. Hourly history depth (3 years) — needs the paid month; daily is unblocked.
2. Egyptian disclosures feed — no verified source yet; needs an EGX disclosures scraper + a JSON contract.
3. 287 vs 277 universe delta.
4. Inflation series (Egypt + US) — no source chosen yet.
