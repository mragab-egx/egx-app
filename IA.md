# AlfaChart v2 — information architecture (structure only, no visual design)

Design study owns styling. This file fixes the sections, routes, data contracts, page anatomy and the
display rules the user has already decided, so the data layer and the design can be built against the same skeleton.

## Universe

`symbols.json` = 291 entries: **287 common stocks** + 2 indices (EGX30, EGX70) + USDEGP + gold.
The 11 `EGS…` bond codes were removed on 26/12; ETFs, the Bokra Taskeek bond and the `_r1/_r2`
subscription rights stay excluded (`aliases.json` → `exclude`).

Inside the 287:

- **257 have a full six-year series** (see History) — these are the working universe.
- **30 have no series at all** on the feed (TradingView returns `symbol_error`; delisted or suspended):
  ACFR, ALXD, ANCC, APPF, CID, EEP, EFAC, EGOTH, EGWA, ELAB, ENPI, GEOS, GROV, HDST, KNGC, MITR,
  MMHC, NAMI, NBCC, NFCI, NMIN, OCAP, PMSC, POCO, RMTV, SIEG, SINA, SPRK, TOUR, YAYT.
  **They stay in the universe** (they are on the official EGX register): show them at the bottom of the
  list, muted, with a «موقوف» tag and «مفيش بيانات» instead of a price, plus a filter chip to hide them.
  A search for SINA or SIEG must return the name and the reason, never an empty result.
- **BQDC and MLIC** are real companies with thin or new history (BQDC 54 bars since 2020, MLIC 16 bars
  since 2026-12-03). Show whatever they have plus the last-trade date.

Aliases (same ISIN, different code): AIHC = AIND = AIH · MATD = MMAT · ARVA = AMII. Only the live code is
fetched; `aliases.json` holds the map.

## History and freshness

- Daily bars: **six years, from 2020-01-01** to the latest session (~1,695 bars for established names).
  267 files, ~14.7 MB, ~56 KB per symbol.
- Every file stores its own last-candle date. **A price whose last candle is older than the expected session
  must be shown as stale with that last-trade date, never as today's price.** (Display work lands with the rebuild.)
- Intraday (`1H`) is a switchable add-on; depth is an open question.

## Sections and routes (hash routing, static)

| Route | Section | Source files |
|---|---|---|
| `#/egx` | Egyptian market — all 287 names, search + sort + «موقوف» filter | `data/index.json`, `symbols.json` |
| `#/stock/<ID>` | one page per stock | `data/s/<ID>.json`, `data/index.json`, `data/shal.json`, news files |
| `#/global` | Dow, Nasdaq, gold, silver, oil, BTC, ETH + their news | `data/index.json` (kinds fx/gold/crypto/index) |
| `#/inflation` | Egypt and US inflation | `data/inflation.json` (to be built) |

Default route `#/egx`. Every route must render at 360×740 portrait, 740×360 landscape, tablet and desktop.

## Per-stock page anatomy (order fixed, styling free)

1. Header: Arabic + English name, last price, change, session badge (red when the last candle is older than
   the expected session), «موقوف» tag when there is no series.
2. Timeframe switch: `1D` now, `1H` behind a flag until hourly depth is settled.
3. Chart: candles + EMA50/EMA200, TradingView Lightweight Charts attribution kept.
4. Key stats from `data/index.json`: last, prev, change %, bars available, last-trade date.
5. Analysis blocks already shipped: Shalboka verdict, SMC levels, Fibonacci, his own levels.
6. News / disclosures for this ticker: official EGX disclosures first, market headlines after.

## Data contracts

- `data/s/<ID>.json` — `{t:[YYYY-MM-DD], o:[], h:[], l:[], c:[], v:[]}`, newest last, from 2020-01-01.
- `data/index.json` — `{fetched_at, source, ok, tv_only, total, missing, items:[{id,name,kind,last,prev,date,n}]}`.
- `data/alerts.json` — `{updated_at, session, asof, count, alerts:[{symbol,src,kind,label,price,side,prev_close,last_close,date}]}`.
- `data/shal.json` — Shalboka verdicts per stock.
- `data/h1/<ID>/<YYYY>.json`, `data/h4/…` — intraday store.
- `aliases.json` — `{aliases:{code:{alias_of,isin}}, exclude:[…]}`.
- News (not built): `data/news/market.json`, `data/news/<ID>.json`.

## Scheduled jobs (GitHub Actions, no server)

- `refresh-data` — Sun–Thu 13:25 UTC: daily bars (TradingView socket, Yahoo fallback), writes `data/s/*`,
  `index.json`, `shal.json`, commits.
- `refresh-tv` — Sun–Thu 13:45 UTC: intraday store.
- `level-alerts` — Sun–Thu 19:15 UTC: recomputes `alerts.json` from the latest session.
- News jobs — not built.

## Blocked / open

1. Hourly depth (3 years) — needs the paid month; daily is unblocked.
2. Egyptian disclosures feed — no verified source yet.
3. Inflation series (Egypt + US) — no source chosen yet.
