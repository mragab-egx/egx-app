# Render the EGX market watch in a real browser and save the table as the official-change CSV.
#
# The exchange page returns 200 to a plain request, but its table is built by JavaScript, so a
# plain fetch sees no rows and its JSON endpoint answers 404 to anything that is not the page's
# own client. A headless Chromium closes exactly that gap. Output is the same file the scan relay
# drops: data/official/inbox/<date>.csv with
#   rank,ticker,close,official_change_pct,volume,trades,name
import csv, datetime, json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "data", "official", "inbox")
URL = "https://beta.egx.com.eg/en/market/market-watch"
TZ = datetime.timezone(datetime.timedelta(hours=2))
HEADER = ["rank", "ticker", "close", "official_change_pct", "volume", "trades", "name"]


def ensure_playwright():
    """Import playwright, installing it on a machine that does not have it yet."""
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
        return True
    except Exception:
        pass
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "playwright"],
                       check=True, timeout=600)
        subprocess.run([sys.executable, "-m", "playwright", "install", "--with-deps", "chromium"],
                       check=True, timeout=900)
        return True
    except Exception as e:
        print("official: playwright unavailable (%s)" % e)
        return False


def collect():
    """Walk every page of the table and return the rows it shows."""
    from playwright.sync_api import sync_playwright
    rows = {}
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--no-sandbox"])
        pg = b.new_page(locale="en-US")
        pg.goto(URL, wait_until="domcontentloaded", timeout=90000)
        try:
            pg.wait_for_selector("table", timeout=60000)
        except Exception as e:
            print("official: table never rendered (%s)" % e)
            b.close()
            return rows
        pg.wait_for_timeout(3000)
        try:
            diag = pg.evaluate("""() => {
                const trs = [...document.querySelectorAll('table tr')];
                return { title: document.title, tables: document.querySelectorAll('table').length,
                         trs: trs.length,
                         head: trs.slice(0, 3).map(t => t.innerText.replace(/\\s+/g, ' ').slice(0, 120)) };
            }""")
            print("official: page diag %s" % json.dumps(diag, ensure_ascii=False))
        except Exception as e:
            print("official: diag failed (%s)" % e)
        for _ in range(20):
            got = pg.eval_on_selector_all(
                "table tr",
                """els => els.map(tr => [...tr.querySelectorAll('td')].map(td => td.innerText.trim()))""")
            for c in got:
                if len(c) < 5:
                    continue
                tk = (c[0] or "").strip().upper()
                if not tk or len(tk) > 8:
                    continue
                rows[tk] = {"ticker": tk, "close": c[3], "chg": c[4],
                            "volume": c[5] if len(c) > 5 else "",
                            "trades": c[6] if len(c) > 6 else "",
                            "name": c[1] if len(c) > 1 else ""}
            nxt = pg.query_selector("button[aria-label='Next']") or \
                pg.query_selector("xpath=//button[normalize-space()='Next']")
            if not nxt or not nxt.is_enabled():
                break
            nxt.click()
            pg.wait_for_timeout(1200)
        b.close()
    return rows


def write(rows):
    os.makedirs(OUT_DIR, exist_ok=True)
    day = datetime.datetime.now(TZ).date().isoformat()
    path = os.path.join(OUT_DIR, day + ".csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=HEADER)
        w.writeheader()
        for i, r in enumerate(sorted(rows.values(), key=lambda x: x["ticker"]), 1):
            w.writerow({"rank": i, "ticker": r["ticker"], "close": r["close"],
                        "official_change_pct": str(r["chg"]).replace("%", "").strip(),
                        "volume": r["volume"], "trades": r["trades"], "name": r["name"]})
    print("official: rendered %d rows -> %s" % (len(rows), path))
    return path


def main():
    if not ensure_playwright():
        return 1
    rows = collect()
    if not rows:
        print("official: no rows rendered")
        return 1
    write(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
