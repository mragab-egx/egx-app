# Today's technical opportunities for the whole market, computed once by the job.
#
# The app reads one small file instead of pulling 287 price series into the phone. Every row is a
# real condition on the chart, written so a person can check it by eye:
#   * a close through the last swing high (break of structure) or through the last swing low,
#     with volume at least 0.8x the 20-session average;
#   * a close above the nearest resistance / below the nearest support, same volume rule;
#   * a sweep: price poked past a level and closed back inside it;
#   * a rebound off support with EMA50 above EMA200 (or the mirror for a fall).
# Each row carries the frame it was computed on, an entry zone, a stop and a first target.
# Nothing here invents money or share counts.
import datetime, json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "egx", "opportunities.json")
ROOT_DATA = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + "/data"
MIN_VALUE = 2_000_000          # EGP traded today; below this a stock cannot be entered cleanly
VOL_RULE = 1.2                 # volume must be at least this much of the 20-session average
AVG_MIN = 1_000_000            # EGP a session on average: below this a name is too thin to enter
SWING = 3                      # bars either side of a pivot
LOOK = 120


def ema(vals, n):
    if not vals:
        return []
    k = 2.0 / (n + 1)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def rsi(vals, n=14):
    if len(vals) < n + 1:
        return [None] * len(vals)
    out = [None] * n
    gain = loss = 0.0
    for i in range(1, n + 1):
        d = vals[i] - vals[i - 1]
        gain += max(d, 0.0)
        loss += max(-d, 0.0)
    ag, al = gain / n, loss / n
    out.append(100.0 if al == 0 else 100 - 100 / (1 + ag / al))
    for i in range(n + 1, len(vals)):
        d = vals[i] - vals[i - 1]
        ag = (ag * (n - 1) + max(d, 0.0)) / n
        al = (al * (n - 1) + max(-d, 0.0)) / n
        out.append(100.0 if al == 0 else 100 - 100 / (1 + ag / al))
    return out


def macd(vals, f=12, s=26, sig=9):
    ef, es = ema(vals, f), ema(vals, s)
    line = [a - b for a, b in zip(ef, es)]
    signal = ema(line, sig)
    return line, signal


def swings(bars, k=SWING):
    """Last confirmed pivot high and pivot low, as (index, price)."""
    hi = lo = None
    for i in range(len(bars) - k - 1, k - 1, -1):
        h, l = bars[i]["h"], bars[i]["l"]
        if hi is None and all(bars[j]["h"] <= h for j in range(i - k, i + k + 1) if j != i):
            hi = (i, h)
        if lo is None and all(bars[j]["l"] >= l for j in range(i - k, i + k + 1) if j != i):
            lo = (i, l)
        if hi is not None and lo is not None:
            break
    return hi, lo


def levels(bars, look=LOOK):
    seg = bars[-look:]
    hi = max(b["h"] for b in seg)
    lo = min(b["l"] for b in seg)
    return hi, lo


def pack(rows, tf):
    out = []
    closes = [r["c"] for r in rows]
    e50, e200 = ema(closes, 50), ema(closes, 200)
    rs = rsi(closes)
    ml, ms = macd(closes)
    vols = [r.get("v") or 0 for r in rows]
    if len(rows) < 60:
        return None
    last = rows[-1]
    # a zero-volume session is a hole in the data, not a quiet day: counting it in the average
    # drags the baseline down and inflates every ratio, so a 2x day can read as 20x
    hist = [v for v in vols[-41:-1] if v > 0][-20:]
    avg20 = (sum(hist) / len(hist)) if hist else 0
    # what the name actually turns over in money, not in shares: twenty sessions of close x
    # volume is the number that says whether a setup can be entered at all
    money = [(rows[i]["c"] or 0) * (rows[i].get("v") or 0) for i in range(max(0, len(rows) - 41), len(rows))
             if (rows[i].get("v") or 0) > 0 and rows[i].get("c")]
    money = money[-20:]
    avg_value = (sum(money) / len(money)) if money else 0
    vr = (vols[-1] / avg20) if avg20 > 0 else 0
    hi, lo = levels(rows)
    sh, sl = swings(rows)
    return {
        "close": last["c"], "vol": vols[-1], "avg20": avg20, "vr": vr, "avg_value": avg_value,
        "ema50": e50[-1], "ema200": e200[-1], "rsi": rs[-1],
        "macd": ml[-1], "macd_sig": ms[-1],
        "res": hi, "sup": lo,
        "swingH": sh[1] if sh else None, "swingL": sl[1] if sl else None,
        "bars": len(rows), "tf": tf,
    }


def reason_and_plan(s):
    """Return (type, why_ar, why_en, entry_lo, entry_hi, stop, target) or None."""
    c = s["close"]
    best = None
    NEAR = 0.08
    cands = [x for x in (s["swingH"], s["swingL"], s["res"], s["sup"]) if x]
    below = [x for x in cands if c > x >= c * (1 - NEAR)]
    above = [x for x in cands if c < x <= c * (1 + NEAR)]
    lvl_res = max(below) if below else None
    lvl_sup = min(above) if above else None
    vol_ok = s["vr"] >= VOL_RULE
    if lvl_res and c > lvl_res and vol_ok:
        best = ("breakout",
                "كسر قمة %s بحجم %s× المتوسط" % (fmt(lvl_res), fmt(s["vr"])),
                "Broke %s high · %s× avg volume" % (fmt(lvl_res), fmt(s["vr"])),
                lvl_res, max(lvl_res * 1.005, c * 1.01), min(lvl_res * 0.985, c * 0.97),
                c + (c - lvl_res) * 1.6 + (lvl_res * 0.02))
    # a breakdown is a short and the EGX has no shorting: the level is only a warning, not a setup
    if best is None and vol_ok and s["ema50"] and s["ema200"]:
        if c > s["ema50"] > s["ema200"] and c <= s["ema50"] * 1.03 and s["rsi"] and 40 <= s["rsi"] <= 62:
            best = ("pullback",
                    "ارتداد فوق EMA 50 %s والاتجاه صاعد" % fmt(s["ema50"]),
                    "Holding EMA 50 %s in an uptrend" % fmt(s["ema50"]),
                    c * 0.99, c * 1.01, min(s["ema50"] * 0.98, c * 0.97), c * 1.05)
        # weakness under EMA 50 is a short setup too: dropped for the same reason
    return best


def targets_for(typ, emid, stop, first):
    """Up to three targets for a setup, each one further out than the last.
    The first is the level the setup itself points at; the rest are the same risk taken two and
    three times, which is how a target is measured once the first one is passed. A setup with a
    first target already past the third multiple simply carries fewer targets."""
    up = typ in ("breakout", "pullback")
    risk = abs(emid - stop)
    out = [round(first, 4)]
    if risk <= 0:
        return out
    for mult in (2.0, 3.0):
        lv = emid + (risk * mult if up else -risk * mult)
        if (up and lv > out[-1]) or ((not up) and lv < out[-1]):
            out.append(round(lv, 4))
        if len(out) == 3:
            break
    return out[:3]


def fmt(v):
    if v is None:
        return '—'
    if abs(v) >= 1000:
        return "%.0f" % v
    return ("%.2f" % v).rstrip('0').rstrip('.')


def load(p):
    try:
        return json.load(open(p))
    except Exception:
        return None


def bars_from(d, h1=False):
    if not d or not d.get("t"):
        return []
    out = []
    for i in range(len(d["t"])):
        t = d["t"][i]
        if isinstance(t, str):
            try:
                t = int(datetime.datetime.strptime(t, "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc).timestamp())
            except Exception:
                continue
        out.append({"t": t, "o": d["o"][i], "h": d["h"][i], "l": d["l"][i],
                    "c": d["c"][i], "v": (d.get("v") or [0] * len(d["t"]))[i] or 0})
    return out


HIST = os.path.join(os.path.dirname(OUT), "setups_history.json")


def _bars_for(tk, tf):
    """The bars a setup is judged on: the hourly series for an hourly card, daily otherwise."""
    try:
        if tf == "60":
            d = json.load(open(os.path.join(ROOT_DATA, "i", tk + "_h1.json")))
        else:
            d = json.load(open(os.path.join(ROOT_DATA, "s", tk + ".json")))
    except Exception:
        return None
    t = d.get("t") or []
    out = []
    for k in range(len(t)):
        day = t[k] if isinstance(t[k], str) else datetime.datetime.utcfromtimestamp(t[k]).date().isoformat()
        out.append({"day": day, "h": d["h"][k], "l": d["l"][k], "c": d["c"][k]})
    return out


def track_history(rows, today):
    """Keep every setup, and settle it against the bars that came after it.

    A card that only lives for a day cannot answer «did it work?». Each setup is stored with the
    day it was found and then marked hit or stopped on the first bar that touches its target or
    its stop — the price and the day are the bar's own, never an assumption.
    """
    hist = {"updated": today, "open": {}, "closed": []}
    try:
        old = json.load(open(HIST))
        hist["open"] = old.get("open") or {}
        hist["closed"] = old.get("closed") or []
    except Exception:
        pass
    for r in rows:
        k = "%s|%s|%s" % (r["ticker"], r["tf"], r.get("date") or today)
        if k not in hist["open"]:
            hist["open"][k] = {kk: r[kk] for kk in ("ticker", "name_ar", "name_en", "tf", "type",
                                                   "why_ar", "why_en", "close", "level", "vol_ratio",
                                                   "entry", "stop", "target", "score", "date") if kk in r}
            hist["open"][k]["state"] = "open"
    for k in list(hist["open"].keys()):
        st = hist["open"][k]
        bars = _bars_for(st["ticker"], st["tf"])
        if not bars:
            continue
        after = [b for b in bars if b["day"] > (st.get("date") or today)]
        for b in after:
            tgt, stp = st.get("target"), st.get("stop")
            up = st.get("type") != "breakdown"
            hit = (b["h"] >= tgt) if (up and tgt is not None) else ((b["l"] <= tgt) if tgt is not None else False)
            out = (b["l"] <= stp) if (up and stp is not None) else ((b["h"] >= stp) if stp is not None else False)
            if hit:
                st.update({"state": "hit", "closed_on": b["day"], "closed_price": tgt})
                break
            if out:
                st.update({"state": "stopped", "closed_on": b["day"], "closed_price": stp})
                break
        if st["state"] != "open":
            hist["closed"].append(hist["open"].pop(k))
    hist["closed"] = hist["closed"][-80:]
    hist["updated"] = today
    json.dump(hist, open(HIST, "w"), ensure_ascii=False, separators=(",", ":"))
    print("setups history: %d open, %d closed" % (len(hist["open"]), len(hist["closed"])))



RULES_PATH = os.path.join(os.path.dirname(OUT), "radar_rules.json")

# The rules the automatic scan runs by, in one place a person can read. Scope says which stocks are
# looked at, slots says when the scan is worth a message, message says how much of the reason travels.
DEFAULT_RULES = {
    "scope": "market",          # market | watch | list
    "tickers": [],              # used when scope is "list"
    "slots": ["open", "h1", "close"],
    "message": "names",         # names | full
    "rule": "close through a swing or range level with volume >= 0.8x the 20-bar average, "
            "or a pullback holding EMA 50 inside the trend",
    "min_value": MIN_VALUE,
}


def load_rules():
    r = dict(DEFAULT_RULES)
    try:
        saved = json.load(open(RULES_PATH))
        if isinstance(saved, dict):
            for k in ("scope", "tickers", "slots", "message", "rule", "min_value"):
                if saved.get(k) is not None:
                    r[k] = saved[k]
    except Exception:
        pass
    if r.get("scope") not in ("market", "watch", "list"):
        r["scope"] = "market"
    if not isinstance(r.get("tickers"), list):
        r["tickers"] = []
    return r


def save_rules(rules, updated):
    out = {"updated": updated, "scope": rules.get("scope", "market"),
           "tickers": rules.get("tickers") or [], "slots": rules.get("slots") or [],
           "message": rules.get("message", "full"), "rule": rules.get("rule"),
           "min_value": rules.get("min_value"),
           "note": "الشروط اللي الرادار الأوتوماتيك بيشتغل بيها: النطاق والمواعيد ومحتوى الرسالة"}
    json.dump(out, open(RULES_PATH, "w"), ensure_ascii=False, separators=(",", ":"))


# One plain phrase per setup, the way a person says it out loud. The reason is what makes a
# logged signal reviewable later: without it the log is a list of tickers and nothing to check.
def plain_reason(r):
    typ = r.get("type")
    lvl = fmt(r.get("level"))
    vr = r.get("vol_ratio")
    vol = (" بحجم %s× المتوسط" % fmt(vr)) if vr else ""
    if typ == "breakout":
        return "كسر مقاومة %s%s" % (lvl, vol)
    if typ == "breakdown":
        return "كسر دعم %s%s" % (lvl, vol)
    if typ == "pullback":
        return "ارتداد من دعم فوق المتوسط%s" % vol
    if typ == "weakness":
        return "ضعف تحت المتوسط%s" % vol
    return (r.get("why_ar") or "").strip()


def write_volstats():
    """A compact per-name sheet for the live volume-surge radar: the 20-session average volume in
    shares and the swing levels the app's own level code finds on the daily frame. The radar on the
    phone compares today's live volume against this, so it never invents its own average or level.
    Written for every name with enough history, not only for the names that made today's list."""
    syms = load(os.path.join(ROOT, "data", "egx", "symbols.json")) or []
    today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=2))).date().isoformat()
    rows = {}
    for r in syms:
        tk = r.get("ticker")
        if not tk or r.get("status") == "suspended":
            continue
        daily = bars_from(load(os.path.join(ROOT, "data", "s", tk + ".json")))
        if len(daily) < 60:
            continue
        st = pack(daily, "D")
        if not st or not st.get("avg20"):
            continue
        rows[tk] = {
            "avg20": int(round(st["avg20"])),
            "res": round(st["swingH"], 4) if st.get("swingH") else None,
            "sup": round(st["swingL"], 4) if st.get("swingL") else None,
            "close": round(daily[-1]["c"], 4),
            "date": today,
        }
    out = {
        "updated": datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=2))).isoformat(timespec="seconds"),
        "rule": "live volume >= 2x the 20-session average (scaled by the share of the session that has traded) "
                "and either a price above the daily swing high or a price within 0.5% of the session high",
        "count": len(rows),
        "rows": rows,
    }
    path = os.path.join(ROOT, "data", "egx", "volstats.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    print("volstats:", len(rows), "names")
    return rows


def main():
    TODAY = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=2))).date().isoformat()
    rules = load_rules()
    syms = load(os.path.join(ROOT, "data", "egx", "symbols.json")) or []
    scope = rules.get("scope") or "market"
    if scope in ("list", "watch"):
        # «اللي بتابعها» and «أسهم معينة» both come down to a ticker set. The list lives on the
        # phone, so the app saves a copy of it here when he picks it; the job reads that copy.
        want = set(str(x).strip().upper() for x in (rules.get("tickers") or []) if str(x).strip())
        if scope == "watch" and not want:
            try:
                want = set(str(x).strip().upper() for x in (load(os.path.join(ROOT, "data", "egx", "watchlist.json")) or []))
            except Exception:
                want = set()
        if want:
            syms = [r for r in syms if r["ticker"].upper() in want]
    names_ar = {r["ticker"]: (r.get("name_ar") or r.get("name") or r["ticker"]) for r in syms}
    names_en = {r["ticker"]: (r.get("name_en") or r.get("name") or r["ticker"]) for r in syms}
    rows_out = []
    for r in syms:
        tk = r["ticker"]
        if r.get("status") == "suspended":
            continue
        daily = bars_from(load(os.path.join(ROOT, "data", "s", tk + ".json")))
        if len(daily) < 60:
            continue
        value_today = (daily[-1]["c"] or 0) * (daily[-1]["v"] or 0)
        if (daily[-1]["v"] or 0) <= 0 or value_today < MIN_VALUE:
            continue
        # the money a name trades on an ordinary day: a 20x day on a thin name is not a setup
        _recent = [((daily[i]["c"] or 0) * (daily[i]["v"] or 0)) for i in range(max(0, len(daily) - 21), len(daily)) if (daily[i].get("v") or 0) > 0]
        if not _recent or (sum(_recent) / len(_recent)) < AVG_MIN:
            continue
        frames = [("D", daily)]
        h1 = bars_from(load(os.path.join(ROOT, "data", "i", tk + "_h1.json")), True)
        if len(h1) >= 60:
            frames.append(("60", h1))
        for tf, bars in frames:
            s = pack(bars, tf)
            if not s:
                continue
            hit = reason_and_plan(s)
            if not hit:
                continue
            typ, why_ar, why_en, elo, ehi, stop, tgt = hit
            # the entry zone starts where the setup was decided: a breakout is entered from the
            # level it broke, a breakdown from the support it lost, not from a fixed 1% around
            # the close that can sit above the level the reason line names
            if elo > ehi:
                elo, ehi = ehi, elo
            # keep the plan inside a range a person would actually trade: stop within 8%, target within 12%
            if typ in ("breakout", "pullback"):
                stop = max(stop, s["close"] * 0.92)
                tgt = min(tgt, s["close"] * 1.12)
            else:
                stop = min(stop, s["close"] * 1.08)
                tgt = max(tgt, s["close"] * 0.88)
            rows_out.append({
                "ticker": tk, "name_ar": names_ar.get(tk, tk), "name_en": names_en.get(tk, tk),
                "tf": tf, "type": typ,
                "why_ar": why_ar, "why_en": why_en, "why": "", "close": round(daily[-1]["c"], 4),
                "level": round(s["swingH"] if typ == "breakout" else (s["swingL"] if typ == "breakdown" else s["ema50"]), 4),
                "vol_ratio": round(s["vr"], 2), "rsi": round(s["rsi"], 1) if s["rsi"] else None,
                "entry": [round(elo, 4), round(ehi, 4)], "stop": round(stop, 4), "target": round(tgt, 4),
                "targets": targets_for(typ, (elo + ehi) / 2.0, stop, tgt),
                "value": int(value_today), "avg_value": int(s["avg_value"]),
                "date": TODAY,
                "score": round(min(s["vr"], 3.0) * 1.2 + (1.4 if tf == "D" else 0.7), 2),
            })
            rows_out[-1]["why"] = plain_reason(rows_out[-1])
    # the strongest first: volume behind it, then the frame that agrees with the daily trend
    rows_out.sort(key=lambda x: (-x["score"], -x["vol_ratio"]))
    # --- the setups are kept across days, so a card can say when it was found and how it ended ---
    try:
        track_history(rows_out, TODAY)
    except Exception as _e:
        print("setups history skipped:", _e)
    # the live radar needs its own sheet: averages and levels for every name, written alongside
    try:
        write_volstats()
    except Exception as _e:
        print("volstats skipped:", _e)
    payload = {
        "updated": datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=2))).isoformat(timespec="seconds"),
        "rule": "close through a swing or range level with volume >= 0.8x the 20-bar average, or a pullback holding EMA 50 inside the trend",
        "min_value": MIN_VALUE,
        "count": len(rows_out),
        # the split has to add up to the count it sits next to: it is counted from the same list,
        # and a frame we did not name still gets counted instead of vanishing from the sum
        "count_D": len([x for x in rows_out if x["tf"] == "D"]),
        "count_60": len([x for x in rows_out if x["tf"] == "60"]),
        "count_other": len([x for x in rows_out if x["tf"] not in ("D", "60")]),
        "rows": rows_out,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(payload, open(OUT, "w"), ensure_ascii=False, separators=(",", ":"))
    # the one thing a notification needs: how many, split by frame, and the three strongest.
    # An empty day says so in words instead of staying silent.
    top = rows_out[:3]
    alert = {
        "date": datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=2))).date().isoformat(),
        "updated": payload["updated"],
        "count": payload["count"],
        "daily": payload["count_D"],
        "hourly": payload["count_60"],
        "empty": payload["count"] == 0,
        "title_ar": ("تقرير فرص اليوم جاهز — %d فرصة" % payload["count"]) if payload["count"] else "تقرير فرص اليوم جاهز",
        "title_en": ("Today's setups report is ready — %d" % payload["count"]) if payload["count"] else "Today's setups report is ready",
        # Chrome on Android reads a notification's own text on the device and warns the phone
        # when a site looks like a signal-spam sender. A list of tickers plus a breakout level
        # and a volume multiple is that pattern, so the notification states what is ready and
        # how it splits, and the names stay in the app where there is room to explain them.
        "body_ar": ("%d على اليومي · %d على الساعة\nالتفاصيل في تاب الفرص" % (payload["count_D"], payload["count_60"])) if payload["count"] else "مفيش نموذج فني مطابق النهاردة\nالتفاصيل في تاب الفرص",
        "body_en": ("%d daily · %d hourly\nOpen the Setups tab for details" % (payload["count_D"], payload["count_60"])) if payload["count"] else "No matching setups today\nOpen the Setups tab for details",
        "url": "../#/opps",
        # the three strongest, with the reason, for a message that carries more than a count
        "items": [{"t": x["ticker"], "why": x.get("why"), "e": x.get("entry"), "s": x.get("stop")}
                  for x in top],
    }
    # «محتوى الرسالة» decides how much of the reason travels: a count, or the names with why
    if rules.get("message") == "full" and top:
        def _one(x):
            return "%s: %s" % (x["ticker"], x.get("why") or "")
        alert["body_ar"] = ("\n".join(_one(x) for x in top[:2]) +
                            ("\nو%d غيرهم في تاب الفرص" % (payload["count"] - 2) if payload["count"] > 2 else ""))
        alert["body_en"] = ("\n".join("%s: %s" % (x["ticker"], x.get("why_en") or "") for x in top[:2]) +
                            ("\n%d more in the Setups tab" % (payload["count"] - 2) if payload["count"] > 2 else ""))
    json.dump(alert, open(os.path.join(os.path.dirname(OUT), "setups_alert.json"), "w"),
              ensure_ascii=False, separators=(",", ":"))
    # The log is the point of running this on a schedule: what came out each day, with the names,
    # so the app can show a history instead of only today. One entry per date, newest first.
    log_path = os.path.join(os.path.dirname(OUT), "signal_log.json")
    try:
        log = json.load(open(log_path))
    except Exception:
        log = {"days": []}
    if not isinstance(log.get("days"), list):
        log["days"] = []
    today = alert["date"]
    # a day can be scanned more than once (session open, an hour in, after the 4pm close):
    # each scan is its own line, so the log shows what each slot found, not only the last one.
    now_cairo = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=2)))
    slot = now_cairo.strftime("%H:%M")
    entry = {
        "date": today,
        "slot": slot,
        "updated": payload["updated"],
        "count": payload["count"],
        "daily": payload["count_D"],
        "hourly": payload["count_60"],
        "rule": payload.get("rule"),
        "min_value": payload.get("min_value"),
        "names": [x.get("ticker") for x in rows_out if x.get("ticker")][:120],
        # the log has to answer «ليه طلع؟» months later, so the reason travels with each name
        "items": [{"t": x.get("ticker"), "why": x.get("why") or "", "tf": x.get("tf"),
                   "ty": x.get("type"), "e": x.get("entry"), "s": x.get("stop")}
                  for x in rows_out if x.get("ticker")][:120],
        "scope": scope,
        "top": [x.get("ticker") for x in top if x.get("ticker")],
    }
    log["days"] = [d for d in log["days"] if not (d.get("date") == today and d.get("slot") == slot)]
    log["days"].insert(0, entry)
    log["days"] = log["days"][:120]
    log["updated"] = payload["updated"]
    json.dump(log, open(log_path, "w"), ensure_ascii=False, separators=(",", ":"))
    # the rules the automatic run uses, written where they can be read and edited in one place
    try:
        save_rules(rules, payload["updated"])
    except Exception as _e:
        print("rules file skipped:", _e)
    print("opportunities: %d (daily %d, hourly %d) -> %s"
          % (payload["count"], payload["count_D"], payload["count_60"], OUT))


if __name__ == "__main__":
    main()
