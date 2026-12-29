# Dividend-adjusted daily series, one file per ticker.
#
# Every level, average and support the read card shows has to survive an ex-dividend day. Raw
# closes do not: on the day a stock pays 0.50 it "loses" 0.50 of price that nobody lost, so a raw
# series reports a breakdown that never happened. TradingView adjusts the whole history for cash
# dividends when asked (`adjustment: "dividends"`), which is the same series our other workers use.
#
# Output: data/sd/<TICKER>.json with the same shape as data/s/<TICKER>.json (t,o,h,l,c,v), so the
# app can swap one for the other without touching anything else.
import asyncio, json, os, random, re, string, sys
import websockets

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch_live as live

ROOT = live.ROOT
OUT = os.path.join(ROOT, "data", "sd")
BARS = 420


async def adjusted(sid, n=BARS):
    cs = "cs_" + "".join(random.choices(string.ascii_lowercase, k=12))
    async with websockets.connect("wss://data.tradingview.com/socket.io/websocket",
                                  origin="https://www.tradingview.com", open_timeout=25,
                                  max_size=None) as ws:
        await ws.send(live._msg("set_auth_token", ["unauthorized_user_token"]))
        await ws.send(live._msg("chart_create_session", [cs, ""]))
        await ws.send(live._msg("resolve_symbol", [cs, "sds_sym_1",
                                                  '={"symbol":"EGX:%s","adjustment":"dividends"}' % sid]))
        await ws.send(live._msg("create_series", [cs, "sds_1", "s1", "sds_sym_1", "1D", n]))
        bars = []
        while True:
            raw = await asyncio.wait_for(ws.recv(), 25)
            for part in re.split(r"~m~\d+~m~", raw):
                if part.startswith("~h~"):
                    await ws.send(live._m(part))
                    continue
                if not part.startswith("{"):
                    continue
                j = json.loads(part)
                if j.get("m") == "timescale_update":
                    s = j["p"][1].get("sds_1", {}).get("s", [])
                    if s:
                        bars = s
                elif j.get("m") == "series_completed":
                    return bars
                elif j.get("m") in ("symbol_error", "critical_error", "protocol_error"):
                    return bars


async def one(tk, sem, done):
    async with sem:
        try:
            bars = await adjusted(tk)
        except Exception:
            return
        rows = [b.get("v") or [] for b in bars]
        rows = [v for v in rows if len(v) >= 5 and v[4] is not None]
        if len(rows) < 60:
            return
        payload = {
            "t": [int(v[0]) for v in rows],
            "o": [round(float(v[1]), 4) for v in rows],
            "h": [round(float(v[2]), 4) for v in rows],
            "l": [round(float(v[3]), 4) for v in rows],
            "c": [round(float(v[4]), 4) for v in rows],
            "v": [int(float(v[5])) if len(v) > 5 and v[5] is not None else 0 for v in rows],
            "adj": "dividends",
        }
        os.makedirs(OUT, exist_ok=True)
        json.dump(payload, open(os.path.join(OUT, tk + ".json"), "w"),
                  ensure_ascii=False, separators=(",", ":"))
        done.append(tk)


async def main():
    syms = json.load(open(os.path.join(ROOT, "data", "egx", "symbols.json")))
    tks = [r["ticker"] for r in syms if r.get("status") != "suspended"]
    done = []
    sem = asyncio.Semaphore(8)
    await asyncio.gather(*(one(tk, sem, done) for tk in tks))
    print("adjusted series: %d/%d tickers -> %s" % (len(done), len(tks), OUT))


if __name__ == "__main__":
    asyncio.run(main())
