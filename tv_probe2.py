import asyncio, json, random, string, re, sys, websockets, datetime, collections, zoneinfo
TZ = zoneinfo.ZoneInfo("Africa/Cairo")
def m(s): return f"~m~{len(s)}~m~{s}"
def msg(f, p): return m(json.dumps({"m": f, "p": p}, separators=(',', ':')))
async def get(sym, tf, n):
    cs = "cs_" + ''.join(random.choices(string.ascii_lowercase, k=12))
    async with websockets.connect("wss://data.tradingview.com/socket.io/websocket", origin="https://www.tradingview.com", open_timeout=20) as ws:
        await ws.send(msg("set_auth_token", ["unauthorized_user_token"]))
        await ws.send(msg("chart_create_session", [cs, ""]))
        await ws.send(msg("resolve_symbol", [cs, "sds_sym_1", '={"symbol":"%s","adjustment":"splits"}' % sym]))
        await ws.send(msg("create_series", [cs, "sds_1", "s1", "sds_sym_1", tf, n]))
        bars = []
        while True:
            r = await asyncio.wait_for(ws.recv(), 30)
            for part in re.split(r"~m~\d+~m~", r):
                if part.startswith("~h~"): await ws.send(m(part)); continue
                if not part.startswith("{"): continue
                j = json.loads(part)
                if "m" not in j: continue
                if j["m"] == "timescale_update": bars = j["p"][1]["sds_1"]["s"]
                if j["m"] == "series_completed": return bars
                if j["m"] in ("symbol_error", "critical_error"): return j
def cz(t): return datetime.datetime.fromtimestamp(t, TZ)
for sym in sys.argv[2:]:
    for tf in sys.argv[1].split(","):
        b = asyncio.run(get(sym, tf, 50000))
        if isinstance(b, dict): print(sym, tf, "ERROR", b); continue
        ts = [x["v"][0] for x in b]
        mins = [cz(t).hour * 60 + cz(t).minute for t in ts]
        inside = sum(1 for x in mins if 600 <= x < 870)
        days = sorted({cz(t).date() for t in ts})
        wk = collections.Counter(cz(t).strftime("%a") for t in ts)
        perday = collections.Counter(cz(t).date() for t in ts)
        full = [v for k, v in perday.items() if k != days[-1] and k != days[0]]
        print(f"{sym} tf={tf} bars={len(b)} first={cz(ts[0]).isoformat()} last={cz(ts[-1]).isoformat()} sessions={len(days)} "
              f"inside10:00-14:30={inside}/{len(b)} min_time={min(mins)//60:02d}:{min(mins)%60:02d} max_time={max(mins)//60:02d}:{max(mins)%60:02d} "
              f"bars/day median={sorted(full)[len(full)//2] if full else None} weekdays={dict(wk)} last_bar={b[-1]['v']}")
