# Hourly candles for the EGX indices.
#
# The index pages had no hourly series at all: data/i/ only ever held tickers, so the hour
# frame on EGX30/70/100 fell back to daily bars under an hourly label. TradingView's free
# chart socket answers for the indices too — EGX:EGX30, EGX:EGX70EWI, EGX:EGX100EWI — and
# returns years of 60-minute bars, so the frame can be real instead of a fallback.
#
# Same message protocol as tools/fetch_intraday.py and tools/fetch_live.py.
import asyncio, json, os, random, re, string
import websockets

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTDIR = os.path.join(ROOT, "data", "i")
INDICES = [("EGX30", "EGX:EGX30"), ("EGX70", "EGX:EGX70EWI"), ("EGX100", "EGX:EGX100EWI")]
COUNT = 500


def _m(x):
    return "~m~%d~m~%s" % (len(x), x)


def _msg(f, p):
    return _m(json.dumps({"m": f, "p": p}, separators=(",", ":")))


async def bars(sym, res="60", n=COUNT):
    cs = "cs_" + "".join(random.choices(string.ascii_lowercase, k=12))
    async with websockets.connect("wss://data.tradingview.com/socket.io/websocket",
                                  origin="https://www.tradingview.com", open_timeout=25,
                                  max_size=None) as ws:
        await ws.send(_msg("set_auth_token", ["unauthorized_user_token"]))
        await ws.send(_msg("chart_create_session", [cs, ""]))
        await ws.send(_msg("resolve_symbol", [cs, "sds_sym_1",
                                              '={"symbol":"%s","adjustment":"splits"}' % sym]))
        await ws.send(_msg("create_series", [cs, "sds_1", "s1", "sds_sym_1", res, n]))
        got = []
        for _ in range(80):
            raw = await asyncio.wait_for(ws.recv(), 25)
            for part in re.split(r"~m~\d+~m~", raw):
                if part.startswith("~h~"):
                    await ws.send(_m(part))
                    continue
                if not part.startswith("{"):
                    continue
                j = json.loads(part)
                if j.get("m") == "timescale_update":
                    s = j["p"][1].get("sds_1", {}).get("s", [])
                    if s:
                        got = s
                elif j.get("m") == "series_completed":
                    return got
                elif j.get("m") in ("symbol_error", "critical_error", "protocol_error"):
                    return got
        return got


def pack(raw):
    t, o, h, l, c, v = [], [], [], [], [], []
    for b in raw:
        row = b.get("v") or []
        if len(row) < 5:
            continue
        t.append(int(row[0])); o.append(row[1]); h.append(row[2]); l.append(row[3]); c.append(row[4])
        v.append(int(row[5]) if len(row) > 5 and row[5] else 0)
    return {"t": t, "o": o, "h": h, "l": l, "c": c, "v": v}


async def main():
    os.makedirs(OUTDIR, exist_ok=True)
    for code, sym in INDICES:
        raw = await bars(sym)
        d = pack(raw)
        if len(d["t"]) < 2:
            print("%s: no bars from %s" % (code, sym))
            continue
        p = os.path.join(OUTDIR, code + "_h1.json")
        with open(p, "w") as f:
            json.dump(d, f, separators=(",", ":"))
        print("%s: %d bars, %d -> %d, last close %s" % (code, len(d["t"]), d["t"][0], d["t"][-1], d["c"][-1]))


if __name__ == "__main__":
    asyncio.run(main())
