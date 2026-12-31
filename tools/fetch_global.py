# Fetches the twelve global instruments the v2 global screen needs (Yahoo chart endpoint).
# Writes data/global/quotes.json in the same shape build_v2_data.py emits.
import json, os, time, urllib.request, urllib.parse, datetime as dt

INSTR = [
    ("^DJI",   "داو جونز",        "index"),
    ("^NDX",   "ناسداك 100",      "index"),
    ("^GSPC",  "إس آند بي 500",   "index"),
    ("^N225",  "نيكاي",           "index"),
    ("^HSI",   "هانج سنج",        "index"),
    ("000001.SS","شنغهاي",        "index"),
    # the Saudi index the global tape carries
    ("^TASI.SR", "تاسي",          "index"),
    ("^TNX",   "عائد ١٠ سنين",    "index"),
    ("^VIX",   "VIX",             "index"),
    ("GC=F",   "الذهب",           "commodity"),
    ("SI=F",   "الفضة",           "commodity"),
    ("BZ=F",   "برنت",            "commodity"),
    ("CL=F",   "WTI",             "commodity"),
    ("DX-Y.NYB","DXY",            "fx"),
    ("EGP=X",  "دولار/جنيه",      "fx"),
    ("BTC-USD","بيتكوين",         "crypto"),
    ("ETH-USD","إيثريوم",         "crypto"),
]
UA = {"User-Agent": "Mozilla/5.0"}

def grab(sym, rng="1mo"):
    u = ("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(sym) +
         "?range=" + rng + "&interval=1d")
    req = urllib.request.Request(u, headers=UA)
    with urllib.request.urlopen(req, timeout=25) as r:
        j = json.loads(r.read().decode("utf-8"))
    res = (j.get("chart") or {}).get("result") or []
    if not res:
        return None
    q = res[0]["indicators"]["quote"][0]
    closes = [c for c in q["close"] if c is not None]
    # a thin month leaves the sparkline with one point: ask for a longer window before giving up
    if len(closes) < 5 and rng == "1mo":
        return grab(sym, "3mo")
    # a market that traded only once in the window still has a price: the row shows it with the
    # change left out rather than dropping the whole instrument off the screen
    if not closes:
        return None
    last = closes[-1]
    prev = closes[-2] if len(closes) > 1 else (res[0].get("meta") or {}).get("chartPreviousClose")
    spark = [round(c, 4) for c in closes[-20:]]
    # the quote's own market time, so the row can say when this price was taken
    mt = (res[0].get("meta") or {}).get("regularMarketTime")
    return {"last": round(last, 4), "prev_close": round(prev, 4),
            "change_pct": round((last - prev) / prev * 100, 2) if prev else None,
            "spark": spark, "t": int(mt) if mt else None}

def slug(sym):
    return sym.replace("^", "").replace("=", "").replace(".", "_")

def series(sym):
    """Five years of daily OHLC: the range chips are cut from this, so a one-year file left
    «سنة» and «٥ سنين» with nothing to show beyond the same twelve months."""
    u = ("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(sym) +
         "?range=5y&interval=1d")
    req = urllib.request.Request(u, headers=UA)
    with urllib.request.urlopen(req, timeout=25) as r:
        j = json.loads(r.read().decode("utf-8"))
    res = (j.get("chart") or {}).get("result") or []
    if not res:
        return None
    r0 = res[0]
    ts = r0.get("timestamp") or []
    q = r0["indicators"]["quote"][0]
    bars = []
    for i, t in enumerate(ts):
        try:
            o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        except Exception:
            continue
        if None in (o, h, l, c):
            continue
        bars.append([int(t), round(o, 4), round(h, 4), round(l, 4), round(c, 4)])
    return bars or None

out = []
os.makedirs("data/global/s", exist_ok=True)
for sym, name, group in INSTR:
    try:
        d = grab(sym)
    except Exception as e:
        print("fail", sym, str(e)[:60]); d = None
    if d:
        out.append({"symbol": sym, "name_ar": name, "group": group,
                    "last": d["last"], "change_pct": d["change_pct"], "spark": d["spark"],
                    "t": d.get("t")})
        try:
            bars = series(sym)
            if bars:
                json.dump({"t": [b[0] for b in bars], "o": [b[1] for b in bars], "h": [b[2] for b in bars],
                           "l": [b[3] for b in bars], "c": [b[4] for b in bars]},
                          open("data/global/s/%s.json" % slug(sym), "w"), separators=(",", ":"))
        except Exception as e:
            print("series fail", sym, str(e)[:50])
    time.sleep(0.3)
os.makedirs("data/global", exist_ok=True)
json.dump(out, open("data/global/quotes.json", "w"), ensure_ascii=False, separators=(",", ":"))
# When these prices were actually read. The app shows this instead of an EGX session stamp:
# gold, oil and currencies do not close with the Egyptian exchange.
try:
    import datetime as _dt
    json.dump({"updated": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
               "source": "Yahoo chart endpoint (1d bars, 5y range)", "instruments": len(out)},
              open("data/global/meta.json", "w"), ensure_ascii=False, separators=(",", ":"))
    print("global meta written:", len(out), "instruments")
except Exception as _e:
    print("global meta skipped:", _e)
print("global instruments:", len(out), "of", len(INSTR))
