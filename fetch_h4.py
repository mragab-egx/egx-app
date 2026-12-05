# 4h bars (TradingView unofficial websocket, TF 240) -> data/h4/<ID>.json rolling store + data/h4/index.json
# Fails soft: per-symbol failures are logged, stored bars are never replaced by an empty/partial result, exit code is always 0.
import asyncio, json, os, random, re, string, sys, time, math, datetime as d
import websockets
WL = "AALR ACGC ADCI AIFI AJWA ALUM AMES AMII AMOC APSW ARCC ATQA AXPH BIGP BIOC BONY CERA CIRA CLHO COSG CPCI CRST DGTZ EALR EEII EFIC EFID EGAL EGAS EPCO ETEL ETRS FCMD FNAR GGRN GOUR ICFC IEEC IFAP INEG INFI ISMA ISPH JUFO KABO KRDI LCSW LUTS MBEG MBSC MCQE MCRO MILS MOED MOSC MPCI MPCO MTIE NEDA NIPH OBRI OCPH OLFI ORAS ORWE PRCL RACC RMDA ROTO RUBX SCEM SIPC SKPC SMFR SPIN SPMD SVCE SWDY TALM UEFM VERT ZEOT SUGR MASR".split()
WL = os.environ.get("H4_ONLY", "").split() or WL
TF = "240"; ATTEMPTS = 3; PAUSE = 3; PAR = 4; RECV_TIMEOUT = 30; MIN_BARS = 100
DIR = "data/h4"; os.makedirs(DIR, exist_ok=True)
def m(s): return f"~m~{len(s)}~m~{s}"
def msg(f, p): return m(json.dumps({"m": f, "p": p}, separators=(',', ':')))
async def get(sym):
    cs = "cs_" + ''.join(random.choices(string.ascii_lowercase, k=12))
    async with websockets.connect("wss://data.tradingview.com/socket.io/websocket", origin="https://www.tradingview.com", open_timeout=20) as ws:
        await ws.send(msg("set_auth_token", ["unauthorized_user_token"]))
        await ws.send(msg("chart_create_session", [cs, ""]))
        await ws.send(msg("resolve_symbol", [cs, "sds_sym_1", '={"symbol":"%s","adjustment":"splits"}' % sym]))
        await ws.send(msg("create_series", [cs, "sds_1", "s1", "sds_sym_1", TF, 10000]))
        bars = []
        while True:
            r = await asyncio.wait_for(ws.recv(), RECV_TIMEOUT)
            for part in re.split(r"~m~\d+~m~", r):
                if part.startswith("~h~"): await ws.send(m(part)); continue
                if not part.startswith("{"): continue
                j = json.loads(part)
                if "m" not in j: continue
                if j["m"] == "timescale_update":
                    bars = j["p"][1].get("sds_1", {}).get("s", bars)
                if j["m"] == "series_completed": return bars
                if j["m"] in ("symbol_error", "critical_error"): raise RuntimeError(j["m"] + ":" + json.dumps(j.get("p"))[:120])
def clean(raw):
    out = {}
    for b in raw:
        v = b["v"]
        try:
            t, o, h, l, c = int(v[0]), float(v[1]), float(v[2]), float(v[3]), float(v[4]); vol = float(v[5]) if len(v) > 5 and v[5] is not None else 0.0
        except Exception: continue
        if not all(math.isfinite(x) for x in (o, h, l, c)) or min(o, h, l, c) <= 0 or h < l: continue
        out[t] = [t, round(o, 4), round(h, 4), round(l, 4), round(c, 4), vol]
    return out
def load(sid):
    try:
        j = json.load(open(f"{DIR}/{sid}.json")); return {j["t"][i]: [j["t"][i], j["o"][i], j["h"][i], j["l"][i], j["c"][i], j["v"][i]] for i in range(len(j["t"]))}
    except Exception: return {}
def save(sid, rows):
    ks = sorted(rows); R = [rows[k] for k in ks]
    json.dump({"t": [r[0] for r in R], "o": [r[1] for r in R], "h": [r[2] for r in R], "l": [r[3] for r in R], "c": [r[4] for r in R], "v": [r[5] for r in R]}, open(f"{DIR}/{sid}.json", "w"), separators=(',', ':'))
async def one(sid, sem, st):
    async with sem:
        last = ""
        for a in range(1, ATTEMPTS + 1):
            try:
                new = clean(await get("EGX:" + sid))
                if len(new) < MIN_BARS: raise RuntimeError("too few bars: %d" % len(new))
                old = load(sid)
                if old and max(new) < max(old):  # feed is behind what we already hold: keep store, do not count as update
                    raise RuntimeError("feed older than store")
                merged = dict(old); merged.update(new)   # union by timestamp, fresh values win, old history is never dropped
                if len(merged) < len(old): raise RuntimeError("merge shrank")
                if merged != old: save(sid, merged)
                st[sid] = dict(status="ok", n=len(merged), added=len(merged) - len(old), first=min(merged), last=max(merged)); return
            except Exception as e:
                last = (type(e).__name__ + ": " + str(e))[:140]
                print(f"[{sid}] attempt {a}/{ATTEMPTS} failed: {last}", flush=True)
                if a < ATTEMPTS: await asyncio.sleep(PAUSE)
        old = load(sid)
        st[sid] = dict(status="fail", error=last, n=len(old), last=max(old) if old else None, first=min(old) if old else None)
async def main():
    sem = asyncio.Semaphore(PAR); st = {}
    await asyncio.gather(*[one(s, sem, st) for s in WL])
    try: prev = json.load(open(f"{DIR}/index.json"))
    except Exception: prev = {}
    items = {}
    for s in WL:
        x = st[s]
        if x["status"] == "fail":
            p = (prev.get("items") or {}).get(s, {}); x["fails"] = p.get("fails", 0) + 1; x["ok_at"] = p.get("ok_at")
        else: x["fails"] = 0; x["ok_at"] = d.datetime.now(d.timezone.utc).isoformat(timespec="seconds")
        items[s] = x
    ok = [s for s in WL if st[s]["status"] == "ok"]; bad = [s for s in WL if st[s]["status"] != "ok"]
    have = [s for s in WL if items[s]["n"]]
    json.dump({"fetched_at": d.datetime.now(d.timezone.utc).isoformat(timespec="seconds"), "source": "TradingView (unofficial)", "tf": TF, "ok": len(ok), "failed": bad, "with_bars": have, "items": items}, open(f"{DIR}/index.json", "w"), separators=(',', ':'))
    print("ok", len(ok), "failed", len(bad), bad, "with_bars", len(have), flush=True)
try: asyncio.run(main())
except Exception as e: print("fatal (soft):", e)
sys.exit(0)
