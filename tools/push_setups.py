"""Send the post-close setups notification as a real Web Push, so it arrives with the app closed.

The app registers a push subscription (see index.html: pushSubscribe) and hands it over once;
it lands in data/egx/push_subs.json. Every refresh run then sends the same alert payload the
app already writes (tools/opps.py -> data/egx/setups_alert.json) to every stored subscription.

Keys: VAPID_PRIVATE_KEY (PEM), VAPID_PUBLIC_KEY, VAPID_SUBJECT come from repository secrets.
Nothing here is guessed: if a piece is missing the run says so and moves on.
"""
import datetime, json, os, sys, subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALERT = os.path.join(ROOT, "data", "egx", "setups_alert.json")
SUBS = os.path.join(ROOT, "data", "egx", "push_subs.json")
STATE = os.path.join(ROOT, "data", "egx", "push_last.json")


def _webpush():
    try:
        from pywebpush import webpush, WebPushException
        return webpush, WebPushException
    except Exception:
        pass
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "pywebpush"], check=True)
    except Exception as e:
        print("push: could not install pywebpush:", e)
        return None, None
    try:
        from pywebpush import webpush, WebPushException
        return webpush, WebPushException
    except Exception as e:
        print("push: pywebpush still missing:", e)
        return None, None


def main():
    try:
        alert = json.load(open(ALERT))
    except Exception as e:
        print("push: no alert file:", e)
        return
    try:
        subs = json.load(open(SUBS))
    except Exception:
        subs = []
    if not subs:
        print("push: no subscriptions stored yet — nothing to send")
        return
    # the scan settles in the afternoon; a notification at 15:25 would land before the close report
    # he reads, so the send waits for the 16:00 window and any earlier run says why it is quiet
    _now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=2)))
    if _now.hour * 60 + _now.minute < 16 * 60:
        print("push: before the 16:00 window (%02d:%02d Cairo) — nothing sent" % (_now.hour, _now.minute))
        return
    # «مواعيد الفحص» picks which scan of the day is allowed to reach the phone. Anything outside
    # those windows still computes and logs; it just does not ring.
    try:
        _rules = json.load(open(os.path.join(ROOT, "data", "egx", "radar_rules.json")))
    except Exception:
        _rules = {}
    _slots = _rules.get("slots") if isinstance(_rules.get("slots"), list) else None
    _m = _now.hour * 60 + _now.minute
    _slot = "open" if _m < 11 * 60 else ("h1" if _m < 12 * 60 else ("close" if _m >= 16 * 60 else None))
    if _slots and (_slot is None or _slot not in _slots):
        print("push: %02d:%02d is not one of the chosen scan times (%s) — logged, not sent"
              % (_now.hour, _now.minute, ",".join(_slots)))
        return
    key = os.environ.get("VAPID_PRIVATE_KEY", "").strip()
    if not key:
        print("push: VAPID_PRIVATE_KEY secret is not set — skipping")
        return
    subject = os.environ.get("VAPID_SUBJECT", "mailto:hello@alfachart.app").strip()
    # one push per alert version, so a re-run does not repeat the same notification
    stamp = alert.get("updated") or alert.get("date")
    try:
        last = json.load(open(STATE)).get("sent")
    except Exception:
        last = None
    if last == stamp:
        print("push: alert %s already sent — skipping" % stamp)
        return
    webpush, WebPushException = _webpush()
    if webpush is None:
        return
    payload = json.dumps({
        "title": alert.get("title_ar") or alert.get("title_en") or "فرص النهاردة",
        "body": alert.get("body_ar") or alert.get("body_en") or "",
        "url": alert.get("url") or "../#/opps",
        "icon": "icon-192.png",
        "badge": "icon-badge.png",
        "tag": "setups",
    }, ensure_ascii=False)
    live, dead = [], []
    for s in subs:
        try:
            r = webpush(subscription_info=s, data=payload, vapid_private_key=key,
                        vapid_claims={"sub": subject}, timeout=15)
            code = getattr(r, "status_code", None)
            print("push: sent to %s -> %s" % ((s.get("endpoint") or "")[:48], code))
            if code in (200, 201, 202) or code is None:
                live.append(s)
            else:
                dead.append(s)
        except WebPushException as e:
            code = getattr(getattr(e, "response", None), "status_code", None)
            print("push: failed %s -> %s" % ((s.get("endpoint") or "")[:48], code))
            if code in (404, 410):
                dead.append(s)          # the browser dropped this subscription
            else:
                live.append(s)          # keep it: a transient failure is not a dead endpoint
        except Exception as e:
            print("push: error", type(e).__name__, str(e)[:120])
            live.append(s)
    if dead:
        json.dump(live, open(SUBS, "w"), ensure_ascii=False, indent=1)
        print("push: dropped %d dead subscription(s)" % len(dead))
    json.dump({"sent": stamp, "at": alert.get("updated")}, open(STATE, "w"))
    print("push: done (%d live)" % len(live))


if __name__ == "__main__":
    main()
