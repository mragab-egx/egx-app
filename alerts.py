#!/usr/bin/env python3
"""Level alerts for the EGX app.

Turns price levels into data that something other than the chart can check, and
reports crossings between the previous close and the last close.

Level sources
  levels.json        hand-set levels per symbol (his own: target / resistance /
                     support / stop). Fixed prices, checked every run.
  fib                0, .236, .382, .5, .618, .786, 1 of the last 120 daily
                     bars UP TO THE PREVIOUS CLOSE. The ladder is computed from
                     the previous close so the prices being checked cannot move
                     between the two closes it compares.

Scope: his own hand-set levels are checked for every symbol. Fib ladders are
only checked for symbols on his watchlist (WATCH below), because a fib ladder
on 300 symbols produced about 35 alerts a day.

A crossing is a side change of the close against a level: yesterday's close on
one side, today's on the other. A close exactly on the level counts as a touch
from whichever side yesterday was on.

The output is idempotent: run it twice on the same data and you get the same
file. Each crossing appears on the day it happens and not again, because the
next run compares the next pair of closes.

Usage: python3 alerts.py [--data DIR] [--out FILE]
"""
import json, os, sys, argparse, datetime

FIB_RATIOS = [0, .236, .382, .5, .618, .786, 1]

# His watchlist (memory: egx-watchlist, 82 tickers plus SUGR and MASR).
# Fib alerts are limited to these; his own levels stay universal.
WATCH = set("""
AALR ACGC ADCI AIFI AJWA ALUM AMES AMII AMOC APSW ARCC ATQA AXPH BIGP BIOC BONY
CERA CIRA CLHO COSG CPCI CRST DGTZ EALR EEII EFIC EFID EGAL EGAS EPCO ETEL ETRS
FCMD FNAR GGRN GOUR ICFC IEEC IFAP INEG INFI ISMA ISPH JUFO KABO KRDI LCSW LUTS
MBEG MBSC MCQE MCRO MILS MOED MOSC MPCI MPCO MTIE NEDA NIPH OBRI OCPH OLFI ORAS
ORWE PRCL RACC RMDA ROTO RUBX SCEM SIPC SKPC SMFR SPIN SPMD SVCE SWDY TALM UEFM
VERT ZEOT SUGR MASR
""".split())

KIND_BY_WORD = [
    ("وقف", "stop"), ("هدف", "target"), ("مقاومة", "resistance"),
    ("دعم", "support"), ("فيبو", "fib"),
]


def kind_of(title):
    for word, kind in KIND_BY_WORD:
        if word in title:
            return kind
    return "level"


def side(value, price):
    """+1 above, -1 below, 0 exactly on the level."""
    if value > price:
        return 1
    if value < price:
        return -1
    return 0


def crossed(prev, last, price):
    a, b = side(prev, price), side(last, price)
    if a == 0 and b == 0:
        return None
    if a == 0:
        a = -b
    if b == 0:
        b = -a
    if a == b:
        return None
    return "up" if b > 0 else "down"


def fib_ladder(bars):
    """Same rule as the app: last 120 bars, highest high and lowest low."""
    w = bars[-120:]
    if len(w) < 30:
        return []
    hi = max(range(len(w)), key=lambda i: w[i]["h"])
    lo = min(range(len(w)), key=lambda i: w[i]["l"])
    H, L = w[hi]["h"], w[lo]["l"]
    if H == L:
        return []          # frozen series: a flat ladder means nothing
    up = lo < hi
    out = []
    for r in FIB_RATIOS:
        p = H - (H - L) * r if up else L + (H - L) * r
        out.append((r, round(p, 2)))
    return out


def load(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def bars_of(path):
    j = load(path)
    if not j or "t" not in j or "c" not in j:
        return []
    return [{"t": j["t"][i], "o": j["o"][i], "h": j["h"][i], "l": j["l"][i],
             "c": j["c"][i]} for i in range(len(j["t"]))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data")
    ap.add_argument("--levels", default="levels.json")
    ap.add_argument("--out", default=None)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    data_dir = a.data
    out_path = a.out or os.path.join(data_dir, "alerts.json")
    index = load(os.path.join(data_dir, "index.json"), {}) or {}
    levels = load(a.levels, {}) or {}
    items = index.get("items") or []
    by_id = {i["id"]: i for i in items if i.get("id")}

    alerts = []
    levels_checked = 0
    fib_checked = 0
    symbols_checked = 0

    for sym, it in sorted(by_id.items()):
        prev, last = it.get("prev"), it.get("last")
        if prev is None or last is None or it.get("n", 0) < 2:
            continue
        if not prev or not last:
            continue
        symbols_checked += 1
        date = it.get("date", "")

        # his own levels
        for lv in (levels.get(sym, {}) or {}).get("levels", []):
            price = lv.get("price")
            if not price or price <= 0:
                continue
            levels_checked += 1
            d = crossed(prev, last, price)
            if d:
                alerts.append({
                    "symbol": sym, "src": "levels",
                    "kind": kind_of(lv.get("title", "")),
                    "label": lv.get("title") or "مستوى",
                    "price": round(price, 2), "side": d,
                    "prev_close": prev, "last_close": last, "date": date,
                })

        # fib ladder from the previous close, watchlist only
        bars = bars_of(os.path.join(data_dir, "s", sym + ".json")) if sym in WATCH else []
        if len(bars) >= 31:
            ladder = fib_ladder(bars[:-1])
            for r, price in ladder:
                fib_checked += 1
                d = crossed(prev, last, price)
                if d:
                    alerts.append({
                        "symbol": sym, "src": "fib",
                        "kind": "fib",
                        "label": "فيبو %g" % r,
                        "price": price, "side": d,
                        "prev_close": prev, "last_close": last, "date": date,
                    })

    alerts.sort(key=lambda x: (x["symbol"], x["price"]))
    # the EGX session the alerts belong to: the newest date among stocks with a
    # real daily series. TV-only stubs carry today's date and must not count,
    # or a holiday would look like a new session.
    session = max([i.get("date") or "" for i in items
                   if i.get("kind") == "stock" and i.get("src") != "tv"
                   and i.get("n", 0) >= 2] or [""])
    payload = {
        "updated_at": datetime.datetime.now(datetime.timezone.utc)
        .replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "session": session,
        "fib_scope": "watchlist",
        "basis": "daily close",
        "asof": index.get("fetched_at", ""),
        "checked": {"symbols": symbols_checked, "levels": levels_checked,
                    "fib": fib_checked},
        "count": len(alerts),
        "alerts": alerts,
    }
    # never rewrite the same session: an unchanged file means the workflow makes
    # no commit, so a holiday or a failed refresh cannot re-emit yesterday's rows
    prev = load(out_path, {}) or {}
    if (prev.get("session") == payload["session"]
            and prev.get("alerts") == payload["alerts"]
            and prev.get("checked") == payload["checked"]):
        if not a.quiet:
            print("no new session (%s): %s already up to date, nothing written"
                  % (payload["session"] or "-", out_path))
        return

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=0)
    if not a.quiet:
        print("checked %d symbols, %d fixed levels, %d fib levels -> %d crossings"
              % (symbols_checked, levels_checked, fib_checked, len(alerts)))
        for x in alerts[:40]:
            print("  %s %s %s %.2f (%s->%s) %s" % (
                x["symbol"], "▲" if x["side"] == "up" else "▼", x["label"],
                x["price"], x["prev_close"], x["last_close"], x["date"]))


if __name__ == "__main__":
    main()
