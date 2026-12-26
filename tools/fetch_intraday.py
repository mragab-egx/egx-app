# Intraday bars for every EGX ticker, one small file per symbol per timeframe:
#   data/i/<TICKER>_h1.json   (60m, ~500 bars)
#   data/i/<TICKER>_m15.json  (15m, ~600 bars)
# The app fetches only the file for the stock being opened, so opening a stock costs one
# small request and the whole market is never downloaded. Free TradingView chart socket, no key.
import asyncio, json, os, random, re, string
import websockets

RES = {"h1": ("60", 500), "m15": ("15", 600)}
OUT = "data/i"


def _m(x):
    return "~m~%d~m~%s" % (len(x), x)


def _msg(f, p):
    return _m(json.dumps({"m": f, "p": p}, separators=(",", ":")))


async def series(sid, res, n):
    cs = "cs_" + "".join(random.choices(string.ascii_lowercase, k=12))
    async with websockets.connect("wss://data.tradingview.com/socket.io/websocket",
                                  origin="https://www.tradingview.com", open_timeout=25,
                                  max_size=None) as ws:
        await ws.send(_msg("set_auth_token", ["unauthorized_user_token"]))
        await ws.send(_msg("chart_create_session", [cs, ""]))
        await ws.send(_msg("resolve_symbol", [cs, "sds_sym_1", '={"symbol":"EGX:%s","adjustment":"splits"}' % sid]))
        await ws.send(_msg("create_series", [cs, "sds_1", "s1", "sds_sym_1", res, n]))
        bars = []
        while True:
            raw = await asyncio.wait_for(ws.recv(), 30)
            for part in re.split(r"~m~\d+~m~", raw):
                if part.startswith("~h~"):
                    await ws.send(_m(part))
                    continue
                if not part.startswith("{"):
                    continue
                j = json.loads(part)
                mm = j.get("m")
                if mm == "timescale_update":
                    s = j["p"][1].get("sds_1", {}).get("s", [])
                    if s:
                        bars = s
                elif mm == "series_completed":
                    return bars
                elif mm in ("symbol_error", "critical_error", "protocol_error"):
                    return bars


async def one(sid, name, res, n, sem, done):
    async with sem:
        try:
            raw = await series(sid, res, n)
            rows = []
            for b in raw:
                v = b.get("v") or []
                if len(v) < 5 or v[4] is None:
                    continue
                c = float(v[4]); o = v[1] if v[1] is not None else c
                h = v[2] if v[2] is not None else c; l = v[3] if v[3] is not None else c
                if min(o, h, l, c) <= 0 or h < l:
                    continue
                rows.append((int(v[0]), round(o, 2), round(h, 2), round(l, 2), round(c, 2), int(v[5] or 0)))
            rows.sort()
            if len(rows) >= 5:
                json.dump({"t": [r[0] for r in rows], "o": [r[1] for r in rows], "h": [r[2] for r in rows],
                           "l": [r[3] for r in rows], "c": [r[4] for r in rows], "v": [r[5] for r in rows]},
                          open(os.path.join(OUT, "%s_%s.json" % (sid, name)), "w"), separators=(",", ":"))
                done.append(sid)
        except Exception as e:
            print("fail", sid, name, str(e)[:60])


async def main():
    syms = json.load(open("data/egx/symbols.json"))
    tickers = [s["ticker"] for s in syms if s.get("ticker")]
    os.makedirs(OUT, exist_ok=True)
    for name, (res, n) in RES.items():
        done = []
        sem = asyncio.Semaphore(8)
        await asyncio.gather(*[one(t, name, res, n, sem, done) for t in tickers])
        print(name, "written", len(done), "of", len(tickers))


asyncio.run(main())
