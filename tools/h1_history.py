# Hourly candle history for every EGX ticker, accumulated across sessions.
#
# The live job (tools/fetch_live.py) only ever sees the session it runs in: TradingView gives
# back the current day's 15-minute candles, and the app has no hourly series to read. Reading a
# stock on the 1h frame needs weeks of hourly candles, so this job folds today's 15-minute bars
# into 1h buckets and appends them to data/egx/h1_history.json, which it never replaces.
#
# Rules that keep the file honest:
#   * a bucket that already exists is only overwritten by a run that saw at least as many
#     15-minute bars inside that hour, so a half-built hour never eats a finished one;
#   * the last hour of a running session stays marked partial (n < 4) and is completed by a
#     later run the same day;
#   * bars older than the newest KEEP_SESSIONS trading days are dropped, nothing else is;
#   * the file is written atomically and only when something actually changed.
import datetime, json, os, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE = os.path.join(ROOT, "data", "egx", "live_bars.json")
OUT = os.path.join(ROOT, "data", "egx", "h1_history.json")
TZ = datetime.timezone(datetime.timedelta(hours=2))
KEEP_SESSIONS = 45          # keep past the 40 sessions asked for, without letting the file bloat
BARS_PER_HOUR = 4           # four 15-minute candles make one hour


def _hour(ts):
    """Start of the hour a bar belongs to. EGX offsets are whole hours, so a plain epoch
    floor lands on the local hour boundary in both winter and summer time."""
    return int(ts) - (int(ts) % 3600)


def _session(ts):
    return datetime.datetime.fromtimestamp(int(ts), TZ).date().isoformat()


def aggregate(bars):
    """15-minute bars -> one 1h bar per hour, in time order."""
    order = sorted(range(len(bars["t"])), key=lambda i: bars["t"][i])
    out = {}
    for i in order:
        t = int(bars["t"][i])
        if not t:
            continue
        k = _hour(t)
        o = bars["o"][i]
        h = bars["h"][i]
        l = bars["l"][i]
        c = bars["c"][i]
        v = bars["v"][i] if i < len(bars.get("v") or []) else 0
        if o is None or c is None:
            continue
        cur = out.get(k)
        if cur is None:
            out[k] = {"t": k, "o": float(o), "h": float(h if h is not None else o),
                      "l": float(l if l is not None else o), "c": float(c),
                      "v": int(v or 0), "n": 1}
        else:
            cur["h"] = max(cur["h"], float(h if h is not None else o))
            cur["l"] = min(cur["l"], float(l if l is not None else o))
            cur["c"] = float(c)
            cur["v"] += int(v or 0)
            cur["n"] += 1
    return [out[k] for k in sorted(out)]


def merge(old, new):
    """Old buckets stay unless the new run saw at least as many 15m bars in that hour."""
    have = {int(b["t"]): b for b in old}
    added = 0
    for b in new:
        prev = have.get(b["t"])
        if prev is None:
            have[b["t"]] = b
            added += 1
        elif b["n"] >= prev.get("n", 0):
            if (abs(b["o"] - prev["o"]) > 1e-9 or abs(b["c"] - prev["c"]) > 1e-9 or
                    abs(b["h"] - prev["h"]) > 1e-9 or abs(b["l"] - prev["l"]) > 1e-9 or
                    b["v"] != prev.get("v") or b["n"] != prev.get("n", 0)):
                have[b["t"]] = b
                added += 1
    return [have[k] for k in sorted(have)], added


def _pack(rows):
    return {
        "t": [b["t"] for b in rows],
        "o": [round(b["o"], 4) for b in rows],
        "h": [round(b["h"], 4) for b in rows],
        "l": [round(b["l"], 4) for b in rows],
        "c": [round(b["c"], 4) for b in rows],
        "v": [int(b["v"]) for b in rows],
        "n": [int(b["n"]) for b in rows],
    }


def _unpack(bars):
    n = bars.get("n") or [BARS_PER_HOUR] * len(bars.get("t") or [])
    return [{"t": bars["t"][i], "o": bars["o"][i], "h": bars["h"][i], "l": bars["l"][i],
             "c": bars["c"][i], "v": bars["v"][i] if i < len(bars.get("v") or []) else 0,
             "n": n[i] if i < len(n) else BARS_PER_HOUR}
            for i in range(len(bars.get("t") or []))]


def main():
    try:
        live = json.load(open(LIVE))
    except Exception as e:
        print("h1 history skipped: no live bars (%s)" % e)
        return
    src = live.get("bars") or {}
    if not src:
        print("h1 history: live bars are empty, nothing to fold")
        return
    try:
        hist = json.load(open(OUT))
    except Exception:
        hist = {}
    old_bars = hist.get("bars") or {}
    out, added_total, changed = {}, 0, False
    for tk, b in src.items():
        try:
            rows, added = merge(_unpack(old_bars.get(tk, {})), aggregate(b))
        except Exception:
            continue
        if not rows:
            continue
        out[tk] = _pack(rows)
        added_total += added
        changed = changed or added > 0 or tk not in old_bars
    for tk, b in old_bars.items():          # keep symbols that did not print today
        if tk not in out:
            out[tk] = b
    # keep the newest KEEP_SESSIONS trading days and drop everything older
    days = sorted({_session(b["t"][i]) for b in out.values() for i in range(len(b["t"]))})
    keep = set(days[-KEEP_SESSIONS:]) if len(days) > KEEP_SESSIONS else set(days)
    for tk in list(out):
        b = out[tk]
        idx = [i for i in range(len(b["t"])) if _session(b["t"][i]) in keep]
        if len(idx) != len(b["t"]):
            out[tk] = {k: [v[i] for i in idx] for k, v in b.items()}
            changed = True
    total = sum(len(b["t"]) for b in out.values())
    payload = {
        "updated": datetime.datetime.now(TZ).isoformat(timespec="seconds"),
        "tf": "1h",
        "built_from": "15m bars folded into hourly buckets (TradingView, delayed ~15 min)",
        "bars_per_hour": BARS_PER_HOUR,
        "keep_sessions": KEEP_SESSIONS,
        "sessions": sorted(keep),
        "session_count": len(keep),
        "count": len(out),
        "total_bars": total,
        "bars": out,
    }
    if not changed:
        print("h1 history: unchanged (%d symbols, %d hourly bars, %d sessions)"
              % (len(out), total, len(keep)))
        return
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(OUT), suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, OUT)
    print("h1 history: +%d hourly bars -> %d symbols, %d hourly bars, %d sessions"
          % (added_total, len(out), total, len(keep)))


if __name__ == "__main__":
    main()
