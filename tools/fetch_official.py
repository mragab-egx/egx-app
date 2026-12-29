# Official EGX change per stock, taken verbatim from the exchange's own market watch.
#
# Why this exists: EGX does not compute the daily change from two consecutive closes. For thin
# names it uses a different reference, so a number the app derives itself disagrees for roughly
# eighteen stocks a session. The official column is copied, never recomputed.
#
# Two ways in, in this order:
#   1. the exchange's own market-watch endpoint (plain HTTP, no browser);
#   2. a CSV dropped into data/official/inbox/ by the scan relay, one file per session, with the
#      header `rank,ticker,close,official_change_pct,volume,trades,name`.
# The result is merged into data/egx/official_change.json, which the app reads.
import csv, datetime, json, os, re, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "egx", "official_change.json")
INBOX = os.path.join(ROOT, "data", "official", "inbox")
TZ = datetime.timezone(datetime.timedelta(hours=2))
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
API = "https://beta.egx.com.eg/api/bff/egx/market-watch?Page=%d&PageSize=25&SortBy=value&SortDescending=true"
PAGE = "https://beta.egx.com.eg/en/market/market-watch"


def get(url, timeout=25):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "application/json, text/html;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9", "Referer": PAGE})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()


def from_api():
    """Walk the pages the market-watch table walks. Returns {ticker: row} or {}."""
    out = {}
    for page in range(1, 15):
        try:
            st, body = get(API % page)
        except Exception as e:
            print("official: api page %d failed (%s)" % (page, e))
            break
        if st != 200 or not body:
            print("official: api page %d -> HTTP %s, %d bytes" % (page, st, len(body or b"")))
            break
        try:
            j = json.loads(body)
        except Exception:
            print("official: api page %d is not JSON (%d bytes)" % (page, len(body)))
            break
        items = j.get("data") or j.get("items") or j.get("results") or []
        if isinstance(items, dict):
            items = items.get("data") or []
        if not items:
            break
        for it in items:
            tk = (it.get("code") or it.get("ticker") or it.get("symbol") or "").strip().upper()
            chg = it.get("changePercent", it.get("change_pct", it.get("chg")))
            if tk and chg is not None:
                out[tk] = {"chg": round(float(chg), 4), "close": it.get("lastPrice") or it.get("close"),
                           "name": it.get("name")}
    return out


def from_inbox():
    """Read the newest relayed CSV, one row per stock, official change copied as text."""
    if not os.path.isdir(INBOX):
        return {}, None
    files = sorted(f for f in os.listdir(INBOX) if f.lower().endswith(".csv"))
    if not files:
        return {}, None
    path = os.path.join(INBOX, files[-1])
    rows = {}
    with open(path, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            tk = (r.get("ticker") or "").strip().upper()
            chg = (r.get("official_change_pct") or "").strip()
            if not tk or chg == "":
                continue
            try:
                rows[tk] = {"chg": float(chg), "close": float(r["close"]) if r.get("close") else None,
                            "name": r.get("name")}
            except ValueError:
                continue
    m = re.search(r"(\d{4}-\d{2}-\d{2})", files[-1])
    day = m.group(1) if m else datetime.datetime.now(TZ).date().isoformat()
    return rows, (day, files[-1])


def from_browser():
    """Last resort before giving up: render the table in headless Chromium, then read its CSV."""
    try:
        import render_market_watch as rmw
    except Exception as e:
        print("official: renderer not importable (%s)" % e)
        return {}, None
    try:
        if rmw.main() != 0:
            return {}, None
    except Exception as e:
        print("official: renderer failed (%s)" % e)
        return {}, None
    return from_inbox()


def main():
    rows, src = from_api(), "beta.egx.com.eg market watch"
    if not rows:
        rows, relayed = from_inbox()
        if rows:
            src = "relay: " + relayed[1]
            day = relayed[0]
        else:
            print("official: no rows from the exchange and no relayed CSV; rendering the page")
            rows, relayed = from_browser()
            if rows:
                src = "rendered: " + relayed[1]
                day = relayed[0]
            else:
                print("official: nothing to write; keeping the last file")
                return
    else:
        day = datetime.datetime.now(TZ).date().isoformat()
    payload = {"date": day, "source": src,
               "updated": datetime.datetime.now(TZ).isoformat(timespec="seconds"),
               "count": len(rows), "rows": rows}
    try:
        old = json.load(open(OUT))
        if old.get("date") == day and old.get("count", 0) > len(rows):
            print("official: keeping the fuller file from today (%d rows)" % old["count"])
            return
    except Exception:
        pass
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(payload, open(OUT, "w"), ensure_ascii=False, separators=(",", ":"))
    print("official: %d rows for %s from %s -> %s" % (len(rows), day, src, OUT))


if __name__ == "__main__":
    main()
