"""Annual net income per company, with the fiscal year the source itself reports.

TradingView gives fiscal-year totals newest-first with no dates, so a year label taken from the
array position is a guess. Yahoo's fundamentals timeseries carries `asOfDate` on every figure,
which is the only reason this file exists: the app draws the annual bars against a year that the
source states, and says nothing where the source has no figure.
"""
import json, os, time, urllib.request, datetime as dt
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "egx", "annuals.json")
UA = {"User-Agent": "Mozilla/5.0"}
TYPES = "annualNetIncome"


def grab(sym):
    url = ("https://query2.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/%s"
           "?symbol=%s&type=%s&period1=%d&period2=%d"
           % (sym, sym, TYPES, 1325376000, int(time.time())))
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
            d = json.load(r)
        for item in d.get("timeseries", {}).get("result", []):
            key = "annualNetIncome"
            if key in item:
                rows = []
                for v in item[key]:
                    val = (v.get("reportedValue") or {}).get("raw")
                    day = v.get("asOfDate")
                    if val is None or not day:
                        continue
                    rows.append({"end": day, "year": int(day[:4]), "ni": val})
                rows.sort(key=lambda x: x["end"])
                return rows[-6:] if rows else None
    except Exception:
        return None
    return None


def main():
    try:
        items = json.load(open(os.path.join(ROOT, "data", "egx", "fundamentals.json")))["items"]
    except Exception as e:
        print("annuals: no fundamentals file (%s)" % e)
        return
    tickers = [t for t in items.keys()]
    out = {}
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(lambda t: (t, grab(t + ".CA")), tickers))
    for t, rows in res:
        if rows:
            out[t] = {"rows": rows}
    payload = {"updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
               "source": "Yahoo fundamentals timeseries (annualNetIncome, asOfDate)",
               "count": len(out), "items": out}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(payload, open(OUT, "w"), ensure_ascii=False, separators=(",", ":"))
    print("annuals: %d of %d companies -> %s" % (len(out), len(tickers), OUT))


if __name__ == "__main__":
    main()
