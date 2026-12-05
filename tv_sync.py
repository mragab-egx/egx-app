#!/usr/bin/env python3
# Per-timeframe TradingView store for AlfaChart.
#   4h : full depth, yearly partitions, every EGX stock symbol
#   1m : 12 months for the core names, 1500-bar rolling window for the rest
#   5m : 12 months for the watchlist, 1500-bar rolling window for the rest
# Layout: data/h4/<ID>/<YYYY>.json, data/m1/<ID>/<YYYY-MM>.json, data/m5/<ID>/<YYYY-MM>.json
# Manifest: data/tv/index.json
# Fail-soft: a failed fetch never touches stored files; the run always exits 0.
import asyncio, json, os, random, re, string, sys, datetime as dt
import websockets

DEPTH = os.environ.get("TV_DEPTH", "tail").strip().lower()          # full | tail
ONLY = [s for s in os.environ.get("TV_ONLY", "").replace(",", " ").split() if s]
PAR = int(os.environ.get("TV_PAR", "4"))
ATTEMPTS, PAUSE, RECV = 3, 3, 30
WIN = 1500
CORE = "EGAL ETEL MBSC SWDY ORAS AMOC RMDA BONY CRST ATQA MPCO MPCI".split()
WATCH = ("AALR ACGC ADCI AIFI AJWA ALUM AMES AMII AMOC APSW ARCC ATQA AXPH BIGP BIOC BONY CERA CIRA CLHO "
         "COSG CPCI CRST DGTZ EALR EEII EFIC EFID EGAL EGAS EPCO ETEL ETRS FCMD FNAR GGRN GOUR ICFC IEEC "
         "IFAP INEG INFI ISMA ISPH JUFO KABO KRDI LCSW LUTS MBEG MBSC MCQE MCRO MILS MOED MOSC MPCI MPCO "
         "MTIE NEDA NIPH OBRI OCPH OLFI ORAS ORWE PRCL RACC RMDA ROTO RUBX SCEM SIPC SKPC SMFR SPIN SPMD "
         "SVCE SWDY TALM UEFM VERT ZEOT SUGR MASR").split()
TFMAP = {"4h": "240", "1m": "1", "5m": "5"}
DIRS = {"4h": "data/h4", "1m": "data/m1", "5m": "data/m5"}
MAN = "data/tv/index.json"
KEEP_MONTHS = {"1m": 12, "5m": 12}


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def nbars(tf, mode):
    if DEPTH == "full":
        return 10000
    if tf == "4h":
        return 400
    return 1500 if mode == "win" else 2000


def m(s):
    return f"~m~{len(s)}~m~{s}"


def msg(f, p):
    return m(json.dumps({"m": f, "p": p}, separators=(",", ":")))


async def fetch(sym, tf, n):
    cs = "cs_" + "".join(random.choices(string.ascii_lowercase, k=12))
    async with websockets.connect("wss://data.tradingview.com/socket.io/websocket",
                                  origin="https://www.tradingview.com",
                                  open_timeout=20, max_size=None) as ws:
        await ws.send(msg("set_auth_token", ["unauthorized_user_token"]))
        await ws.send(msg("chart_create_session", [cs, ""]))
        await ws.send(msg("resolve_symbol", [cs, "sds_sym_1", '={"symbol":"EGX:%s","adjustment":"splits"}' % sym]))
        await ws.send(msg("create_series", [cs, "sds_1", "s1", "sds_sym_1", TFMAP[tf], n]))
        bars = None
        while True:
            r = await asyncio.wait_for(ws.recv(), RECV)
            for part in re.split(r"~m~\d+~m~", r):
                if part.startswith("~h~"):
                    await ws.send(m(part))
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
                    s = j["p"][2].get("s", []) if isinstance(j["p"][2], dict) else []
                    if s:
                        bars = s
                    return bars or []
                elif mm in ("symbol_error", "critical_error", "protocol_error"):
                    raise RuntimeError(mm)


def clean(raw):
    out = {}
    for b in raw:
        v = b.get("v") or []
        if len(v) < 5:
            continue
        try:
            t = int(v[0]); o = float(v[1]); h = float(v[2]); l = float(v[3]); c = float(v[4])
            vol = float(v[5]) if len(v) > 5 and v[5] is not None else 0.0
        except Exception:
            continue
        if min(o, h, l, c) <= 0 or h < l:
            continue
        out[t] = [t, round(o, 4), round(h, 4), round(l, 4), round(c, 4), round(vol, 2)]
    return out


def pkey(tf, t):
    g = dt.datetime.fromtimestamp(t, dt.timezone.utc)
    return g.strftime("%Y") if tf == "4h" else g.strftime("%Y-%m")


def pdir(tf, sid):
    return os.path.join(DIRS[tf], sid)


def load_store(tf, sid):
    rows = {}
    d = pdir(tf, sid)
    if os.path.isdir(d):
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".json"):
                continue
            try:
                j = json.load(open(os.path.join(d, fn)))
                for i in range(len(j["t"])):
                    rows[j["t"][i]] = [j["t"][i], j["o"][i], j["h"][i], j["l"][i], j["c"][i], j["v"][i]]
            except Exception:
                continue
    legacy = os.path.join(DIRS[tf], sid + ".json")
    if os.path.exists(legacy):
        try:
            j = json.load(open(legacy))
            for i in range(len(j["t"])):
                rows.setdefault(j["t"][i], [j["t"][i], j["o"][i], j["h"][i], j["l"][i], j["c"][i], j["v"][i]])
            os.remove(legacy)
        except Exception:
            pass
    return rows


def parts(tf, sid):
    d = pdir(tf, sid)
    if not os.path.isdir(d):
        return []
    return sorted(fn[:-5] for fn in os.listdir(d) if fn.endswith(".json"))


def save_store(tf, sid, rows, mode):
    if mode == "win":
        ks = sorted(rows)[-WIN:]
        rows = {k: rows[k] for k in ks}
    groups = {}
    for k, r in rows.items():
        groups.setdefault(pkey(tf, k), []).append(r)
    if mode == "ret" and tf in KEEP_MONTHS:
        keep = sorted(groups)[-KEEP_MONTHS[tf]:]
        groups = {k: groups[k] for k in keep}
    d = pdir(tf, sid)
    os.makedirs(d, exist_ok=True)
    for k, rs in groups.items():
        rs.sort()
        body = {"t": [r[0] for r in rs], "o": [r[1] for r in rs], "h": [r[2] for r in rs],
                "l": [r[3] for r in rs], "c": [r[4] for r in rs], "v": [r[5] for r in rs]}
        txt = json.dumps(body, separators=(",", ":"))
        fp = os.path.join(d, k + ".json")
        try:
            if open(fp).read() == txt:
                continue
        except Exception:
            pass
        open(fp, "w").write(txt)
    for fn in os.listdir(d):
        if fn.endswith(".json") and fn[:-5] not in groups:
            os.remove(os.path.join(d, fn))


def plan_for(sid):
    p = [("4h", "full")]
    p.append(("1m", "ret" if sid in CORE else "win"))
    p.append(("5m", "ret" if sid in WATCH else "win"))
    return p


async def sync(sid, tf, mode, st, sem):
    async with sem:
        err = ""
        for a in range(1, ATTEMPTS + 1):
            try:
                new = clean(await fetch(sid, tf, nbars(tf, mode)))
                if not new:
                    raise RuntimeError("no bars")
                old = load_store(tf, sid)
                if old and max(new) < max(old):
                    raise RuntimeError("feed behind store")
                merged = dict(old)
                merged.update(new)
                if len(merged) < len(old):
                    raise RuntimeError("merge shrank")
                save_store(tf, sid, merged, mode)
                st.setdefault(sid, {})[tf] = dict(n=len(merged), f=min(merged), l=max(merged),
                                                  p=parts(tf, sid), at=now(), fails=0)
                return
            except Exception as e:
                err = (type(e).__name__ + ": " + str(e))[:120]
                if a < ATTEMPTS:
                    await asyncio.sleep(PAUSE)
        prev = (st.get(sid) or {}).get(tf) or {}
        st.setdefault(sid, {})[tf] = dict(n=prev.get("n", 0), f=prev.get("f"), l=prev.get("l"),
                                          p=prev.get("p", []), at=prev.get("at"),
                                          fails=prev.get("fails", 0) + 1, err=err)
        print("[%s %s] FAIL %s" % (sid, tf, err), flush=True)


async def main():
    try:
        idx = json.load(open("data/index.json"))
        universe = [i["id"] for i in idx["items"] if i.get("kind") == "stock"]
    except Exception as e:
        print("fatal: cannot read data/index.json:", e)
        return
    if ONLY:
        universe = [s for s in universe if s in ONLY] or ONLY
    os.makedirs(os.path.dirname(MAN), exist_ok=True)
    try:
        man = json.load(open(MAN))
    except Exception:
        man = {}
    st = man.get("symbols") or {}
    sem = asyncio.Semaphore(PAR)
    tasks = []
    for sid in universe:
        for tf, mode in plan_for(sid):
            tasks.append(sync(sid, tf, mode, st, sem))
    print("symbols %d series %d depth %s" % (len(universe), len(tasks), DEPTH), flush=True)
    await asyncio.gather(*tasks)
    dead, counts = [], {}
    for sid in universe:
        e = st.get(sid) or {}
        if not any((e.get(tf) or {}).get("n") for tf in TFMAP):
            dead.append(sid)
        for tf in TFMAP:
            x = e.get(tf) or {}
            c = counts.setdefault(tf, dict(symbols=0, bars=0))
            if x.get("n"):
                c["symbols"] += 1
                c["bars"] += x["n"]
    json.dump({"fetched_at": now(), "source": "TradingView (unofficial)", "depth": DEPTH,
               "tf": counts, "core": CORE, "watch": WATCH, "dead": sorted(dead), "symbols": st},
              open(MAN, "w"), separators=(",", ":"))
    print("dead", len(dead), sorted(dead), flush=True)
    print("counts", json.dumps(counts), flush=True)


try:
    asyncio.run(main())
except Exception as e:
    print("fatal (soft):", e)
sys.exit(0)
