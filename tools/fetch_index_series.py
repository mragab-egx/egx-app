# Refreshes the EGX70 / EGX100 daily series that the index screens draw.
# Yahoo has no symbol for either index, so they come from TradingView's public chart socket
# (the same free endpoint the rest of the pipeline already uses). Runs after the daily pull.
import asyncio, json, random, re, string
import websockets


def _m(x):
    return "~m~%d~m~%s" % (len(x), x)


def _msg(f, p):
    return _m(json.dumps({"m": f, "p": p}, separators=(",", ":")))


async def series(sym, n=2000):
    cs = "cs_" + "".join(random.choices(string.ascii_lowercase, k=12))
    async with websockets.connect("wss://data.tradingview.com/socket.io/websocket",
                                  origin="https://www.tradingview.com", open_timeout=25, max_size=None) as ws:
        await ws.send(_msg("set_auth_token", ["unauthorized_user_token"]))
        await ws.send(_msg("chart_create_session", [cs, ""]))
        await ws.send(_msg("resolve_symbol", [cs, "sds_sym_1", '={"symbol":"%s","adjustment":"splits"}' % sym]))
        await ws.send(_msg("create_series", [cs, "sds_1", "s1", "sds_sym_1", "1D", n]))
        bars = []
        while True:
            raw = await asyncio.wait_for(ws.recv(), 35)
            for part in re.split(r"~m~\d+~m~", raw):
                if part.startswith("~h~"):
                    await ws.send(_m(part))
                    continue
                if not part.startswith("{"):
                    continue
                j = json.loads(part)
                if j.get("m") == "timescale_update":
                    bars = j["p"][1]["sds_1"]["s"]
                if j.get("m") in ("series_completed", "symbol_error", "critical_error"):
                    return bars


for sym, out in (("EGX:EGX30", "EGX30"), ("EGX:EGX70EWI", "EGX70"), ("EGX:EGX100EWI", "EGX100"), ("EGX:SHARIAH", "SHARIA")):
    try:
        b = asyncio.run(series(sym, 2000))
        if not b:
            print("empty", sym)
            continue
        d = {"t": [int(x["v"][0]) for x in b], "o": [x["v"][1] for x in b], "h": [x["v"][2] for x in b],
             "l": [x["v"][3] for x in b], "c": [x["v"][4] for x in b], "v": [int(x["v"][5] or 0) for x in b]}
        json.dump(d, open("data/s/%s.json" % out, "w"), separators=(",", ":"))
        print(out, len(d["t"]), d["t"][0], d["t"][-1], d["c"][-1])
    except Exception as e:
        print("fail", sym, str(e)[:80])
