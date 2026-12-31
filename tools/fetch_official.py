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
# The session record: the same official table, kept whole. This is the authority the app reads
# for a closed session's headline price, change and liquidity — never the last hourly candle.
SESS = os.path.join(ROOT, "data", "egx", "official_close.json")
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


def fill_from_series(rows, day):
    """Names the exchange published nothing for: the last close we hold, marked unofficial.

    A name with a close and a star is more use than a name that is simply absent, but the star
    has to be real: the app prints it, and the field says where the number came from.
    """
    added = 0
    try:
        syms = json.load(open(os.path.join(ROOT, "data", "egx", "symbols.json")))
    except Exception:
        return 0
    for s in syms:
        tk = (s or {}).get("ticker")
        if not tk or tk in rows:
            continue
        try:
            d = json.load(open(os.path.join(ROOT, "data", "s", tk + ".json")))
        except Exception:
            continue
        tt = d.get("t") or []
        cc = d.get("c") or []
        if not tt or not cc or cc[-1] is None:
            continue
        rows[tk] = {"close": cc[-1], "chg": None, "volume": None, "trades": None,
                    "name": s.get("name_ar") or tk, "unofficial": True, "as_of": str(tt[-1])[:10]}
        added += 1
    return added


LIQUID = ("COMI", "HRHO", "ETEL", "SWDY", "TMGH", "EAST", "ABUK", "MFPC")


def newest_series_date():
    """The newest daily bar we hold, read from a handful of liquid names."""
    best = None
    for tk in LIQUID:
        try:
            d = json.load(open(os.path.join(ROOT, "data", "s", tk + ".json")))
        except Exception:
            continue
        t = d.get("t") or []
        if t:
            day = str(t[-1])[:10]
            if best is None or day > best:
                best = day
    return best


def from_series(day):
    """The whole session from our own daily series, for the sessions the exchange publishes nothing.

    Nothing here is official: every row is starred and the record says where it came from. A name
    whose newest bar is not this session is left out rather than stamped with an older close, and a
    name we hold no series for at all (FCMD trades under FCMI now) keeps the row we already have
    with its own as_of, so the list does not lose it.
    """
    rows = {}
    try:
        syms = json.load(open(os.path.join(ROOT, "data", "egx", "symbols.json")))
    except Exception:
        syms = []
    for s in syms:
        tk = (s or {}).get("ticker")
        if not tk:
            continue
        try:
            d = json.load(open(os.path.join(ROOT, "data", "s", tk + ".json")))
        except Exception:
            continue
        tt = d.get("t") or []
        cc = d.get("c") or []
        vv = d.get("v") or []
        if not tt or not cc or cc[-1] is None or str(tt[-1])[:10] != day:
            continue
        i = len(cc) - 1
        close = cc[i]
        prev = cc[i - 1] if i > 0 else None
        chg = round((close - prev) / prev * 100, 4) if (prev not in (None, 0) and close is not None) else None
        rows[tk] = {"close": close, "chg": chg, "volume": (vv[i] if i < len(vv) else None),
                    "trades": None, "name": s.get("name_ar") or tk,
                    "unofficial": True, "as_of": day, "chg_source": "computed"}
    try:
        prev = json.load(open(SESS))
        old = prev.get("rows") or {}
        old_day = prev.get("date")
    except Exception:
        old, old_day = {}, None
    for tk, r in old.items():
        if tk in rows:
            continue
        c = dict(r)
        c["unofficial"] = True
        c["carried"] = True
        # the row keeps the day it was actually taken from, so the app can never print an old
        # close under today's date
        if not c.get("as_of"):
            c["as_of"] = old_day
        rows[tk] = c
    return rows


def main():
    series_day = newest_series_date()
    rows, src = from_api(), "beta.egx.com.eg market watch"
    filled = 0
    if rows:
        day = datetime.datetime.now(TZ).date().isoformat()
        official = True
        filled = fill_from_series(rows, day)
    else:
        rows, relayed = from_inbox()
        # A relayed table older than the session our series already holds is not this session's
        # official table. Mixing it with our own closes under its old date is what left a record
        # stamped 29/12 while it carried 30/12 and 31/12 closes. Below that line the record is our
        # own series alone and says so, instead of borrowing an old date to look official.
        if rows and relayed and (series_day is None or relayed[0] >= series_day):
            src = "relay: " + relayed[1]
            day = relayed[0]
            official = True
            filled = fill_from_series(rows, day)
        else:
            # the exchange's page renders no table in a real browser either (see official_down), so
            # there is no third source to try: from_browser() stays available by hand, and the
            # automatic path is our own series, named as such
            day = series_day or datetime.datetime.now(TZ).date().isoformat()
            rows = from_series(day)
            if not rows:
                print("official: nothing to write; keeping the last file")
                return
            src = "our own daily series — not the exchange's official table"
            official = False
            filled = len(rows)
            print("official: the exchange published nothing for %s; the record is our series (%d names)"
                  % (day, len(rows)))
    payload = {"date": day, "source": src, "official": official,
               "updated": datetime.datetime.now(TZ).isoformat(timespec="seconds"),
               "count": len(rows), "rows": rows,
               "official_down": {"at": "2026-12-31", "what": "beta.egx.com.eg/api/bff/egx/market-watch returns HTTP 404; the page renders no table in a real browser either"},
               "filled_from_series": filled}
    if filled and official:
        print("official: filled %d name(s) from our own series, marked unofficial" % filled)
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
    try:
        write_session(rows, day, src, official)
    except Exception as e:
        print("official-close: could not write the session record (%s)" % e)


def write_session(rows, day, src, official=True):
    """One complete record per name for the session, and a loud line about what moved.

    The table carries close, the official change, volume and trades. It does not publish a
    traded value, so that field is written as null and named in `missing` — a field is never
    dropped silently, and never invented from close x volume.
    """
    fields = ["close", "chg", "volume", "trades", "value", "name"]
    out = {}
    for tk, r in rows.items():
        try:
            vol = int(str(r.get("volume", "")).replace(",", "") or 0)
        except Exception:
            vol = None
        try:
            tr = int(str(r.get("trades", "")).replace(",", "") or 0)
        except Exception:
            tr = None
        row = {"close": r.get("close"), "chg": r.get("chg"),
               "volume": vol, "trades": tr, "value": None, "name": r.get("name")}
        if r.get("unofficial"):
            row["unofficial"] = True
            row["as_of"] = r.get("as_of")
        out[tk] = row
    prev = {}
    try:
        old = json.load(open(SESS))
        if old.get("date") == day:
            prev = old.get("rows") or {}
    except Exception:
        pass
    moved = [tk for tk, r in out.items()
             if tk in prev and prev[tk].get("close") is not None and r.get("close") is not None
             and abs(float(prev[tk]["close"]) - float(r["close"])) > 0.0001]
    n_un = len([1 for r in out.values() if r.get("unofficial")])
    payload = {"date": day, "source": src, "official": official,
               "updated": datetime.datetime.now(TZ).isoformat(timespec="seconds"),
               "count": len(out), "fields": fields, "missing": ["value"], "rows": out,
               "unofficial_count": n_un,
               "note_ar": (None if official else
                           ("سجل جلسة %s من سلسلتنا اليومية — البورصة مش منشورة ليه، وكل الأسماء معلّمة بنجمة" % day)) or
                          (("%d اسم من %d مش منشورين من البورصة — الإغلاق من سلسلتنا ومعلَّم بنجمة" % (n_un, len(out))) if n_un else None),
               "note_en": (None if official else
                           ("Session %s comes from our own daily series — the exchange published nothing for it, and every name is starred" % day)) or
                          (("%d of %d names are not published by the exchange — the close comes from our own series and is starred" % (n_un, len(out))) if n_un else None)}
    os.makedirs(os.path.dirname(SESS), exist_ok=True)
    json.dump(payload, open(SESS, "w"), ensure_ascii=False, separators=(",", ":"))
    print("official-close: wrote %d names for %s -> %s" % (len(out), day, SESS))
    if prev:
        print("official-close: %d name(s) differ from the previous record of this session%s"
              % (len(moved), (": " + ", ".join(sorted(moved)[:12])) if moved else ""))
    else:
        print("official-close: first record for %s" % day)


if __name__ == "__main__":
    main()
