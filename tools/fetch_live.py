# Live session snapshot for every EGX ticker.
#
# The app cannot call a market source from the browser (no CORS, and the EGX and Mubasher
# endpoints refuse cross-origin requests), so this job runs on GitHub Actions every few
# minutes during the session and writes data/egx/live.json, which the app reads from its own
# origin. Source is TradingView's free chart socket, the same one tools/fetch_intraday.py
# uses; bars are the current session's 15-minute candles, delayed about 15 minutes.
import asyncio, json, os, random, re, string, datetime
import websockets

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "egx", "live.json")
TZ = datetime.timezone(datetime.timedelta(hours=2))


def _m(x):
    return "~m~%d~m~%s" % (len(x), x)


def _msg(f, p):
    return _m(json.dumps({"m": f, "p": p}, separators=(",", ":")))


async def last_bars(sid, n=45):
    cs = "cs_" + "".join(random.choices(string.ascii_lowercase, k=12))
    async with websockets.connect("wss://data.tradingview.com/socket.io/websocket",
                                  origin="https://www.tradingview.com", open_timeout=25,
                                  max_size=None) as ws:
        await ws.send(_msg("set_auth_token", ["unauthorized_user_token"]))
        await ws.send(_msg("chart_create_session", [cs, ""]))
        await ws.send(_msg("resolve_symbol", [cs, "sds_sym_1",
                                             '={"symbol":"EGX:%s","adjustment":"splits"}' % sid]))
        await ws.send(_msg("create_series", [cs, "sds_1", "s1", "sds_sym_1", "15", n]))
        bars = []
        while True:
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
                        bars = s
                elif j.get("m") == "series_completed":
                    return bars
                elif j.get("m") in ("symbol_error", "critical_error", "protocol_error"):
                    return bars


def prev_close(tk):
    p = os.path.join(ROOT, "data", "s", "%s.json" % tk)
    try:
        d = json.load(open(p))
        c = d.get("c") or []
        return float(c[-1]) if c and c[-1] is not None else None
    except Exception:
        return None


async def one(tk, sem, out, bars_out, today):
    async with sem:
        try:
            bars = await last_bars(tk)
        except Exception:
            return
        rows = [b.get("v") or [] for b in bars]
        rows = [v for v in rows if len(v) >= 5 and v[4] is not None]
        if not rows:
            return
        last = rows[-1]
        ts = int(last[0])
        day = datetime.datetime.fromtimestamp(ts, TZ).date()
        if day != today:          # no trade today yet
            return
        px = float(last[4])
        pc = prev_close(tk)
        vol = sum(float(v[5]) for v in rows if len(v) > 5 and v[5] is not None)
        # today's 15m candles only, so the chart inside the stock page can run with the price
        rows = [v for v in rows if datetime.datetime.fromtimestamp(int(v[0]), TZ).date() == today]
        bars_out[tk] = {
            "t": [int(v[0]) for v in rows],
            "o": [round(float(v[1]), 4) for v in rows],
            "h": [round(float(v[2]), 4) for v in rows],
            "l": [round(float(v[3]), 4) for v in rows],
            "c": [round(float(v[4]), 4) for v in rows],
            "v": [int(float(v[5])) if len(v) > 5 and v[5] is not None else 0 for v in rows],
        }
        out[tk] = {
            "last": round(px, 4),
            "prev_close": pc,
            "chg_pct": (round((px / pc - 1) * 100, 2) if pc else None),
            "vol": int(vol) if vol else None,
            "t": ts,
        }


async def main():
    syms = json.load(open(os.path.join(ROOT, "data", "egx", "symbols.json")))
    tks = [r["ticker"] for r in syms if r.get("status") != "suspended"]
    now = datetime.datetime.now(TZ)
    today = now.date()
    out = {}
    bars_out = {}
    sem = asyncio.Semaphore(8)
    await asyncio.gather(*(one(tk, sem, out, bars_out, today) for tk in tks))
    prev = {}
    try:
        prev = json.load(open(OUT))
    except Exception:
        pass
    if not out and prev.get("quotes"):
        print("no live rows this run; keeping the previous snapshot")
        return
    payload = {
        "updated": now.isoformat(timespec="seconds"),
        "session": "open" if (now.weekday() in (6, 0, 1, 2, 3) and
                              datetime.time(10, 0) <= now.time() <= datetime.time(14, 35)) else "closed",
        "source": "TradingView 15m bars (delayed ~15 min)",
        "delay_min": 15,
        "count": len(out),
        "quotes": out,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(payload, open(OUT, "w"), ensure_ascii=False, separators=(",", ":"))
    bars_payload = {"updated": payload["updated"], "session": payload["session"],
                    "delay_min": 15, "count": len(bars_out), "bars": bars_out}
    json.dump(bars_payload, open(os.path.join(os.path.dirname(OUT), "live_bars.json"), "w"),
              ensure_ascii=False, separators=(",", ":"))
    print("wrote %s: %d tickers, session=%s" % (OUT, len(out), payload["session"]))


if __name__ == "__main__":
    asyncio.run(main())
