# Fetches full Arabic EGX & Global news with article bodies, summaries, and images into data/news.json.
# RSS/Atom + direct article extraction, zero paid API keys.
import json, re, time, urllib.request, urllib.parse, datetime as dt, html

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"}
EG = [
    ("amwalalghad.com", "https://www.amwalalghad.com/feed/"),
    ("hapijournal.com", "https://hapijournal.com/category/%D8%B3%D9%88%D9%82-%D9%85%D8%A7%D9%84/feed/"),
    ("alborsaanews.com", "https://alborsaanews.com/feed"),
    ("enterpriseam.com", "https://enterpriseam.com/egypt/feed/"),
    # mubasher's API is closed to us (401 «Session invalid token») and the fetcher skips it; the
    # Egyptian financial outlets that do answer (almalnews, youm7, masrawy, albawabh, dostor,
    # alarabiya, cnbcarabia, argaam, asharq) all refuse a plain client with 403/404, so the Arabic
    # breadth comes from targeted Google News queries - each one returns a full hundred items of
    # Egyptian market news that the other sources do not carry
    ("Google News", "https://news.google.com/rss/search?q=%D8%A7%D9%84%D8%A8%D9%88%D8%B1%D8%B5%D8%A9%20%D8%A7%D9%84%D9%85%D8%B5%D8%B1%D9%8A%D8%A9&hl=ar&gl=EG&ceid=EG:ar"),
    ("Google News · توزيعات", "https://news.google.com/rss/search?q=%D8%A7%D9%84%D8%A8%D9%88%D8%B1%D8%B5%D8%A9%20%D8%A7%D9%84%D9%85%D8%B5%D8%B1%D9%8A%D8%A9%20%D8%AA%D9%88%D8%B2%D9%8A%D8%B9%D8%A7%D8%AA&hl=ar&gl=EG&ceid=EG:ar"),
    ("Google News · إفصاح", "https://news.google.com/rss/search?q=%D8%A5%D9%81%D8%B5%D8%A7%D8%AD%20%D8%A7%D9%84%D8%A8%D9%88%D8%B1%D8%B5%D8%A9%20%D8%A7%D9%84%D9%85%D8%B5%D8%B1%D9%8A%D8%A9&hl=ar&gl=EG&ceid=EG:ar"),
    ("Google News · أرباح", "https://news.google.com/rss/search?q=%D8%A3%D8%B1%D8%A8%D8%A7%D8%AD%20%D8%B4%D8%B1%D9%83%D8%A7%D8%AA%20%D8%A7%D9%84%D8%A8%D9%88%D8%B1%D8%B5%D8%A9%20%D8%A7%D9%84%D9%85%D8%B5%D8%B1%D9%8A%D8%A9&hl=ar&gl=EG&ceid=EG:ar"),
]
GL = [
    ("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html"),
    ("CNBC", "https://www.cnbc.com/id/100727362/device/rss/rss.html"),
    ("CNBC", "https://www.cnbc.com/id/20910258/device/rss/rss.html"),
    ("CNBC", "https://www.cnbc.com/id/10000664/device/rss/rss.html"),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    ("Bloomberg", "https://feeds.bloomberg.com/markets/news.rss"),
    ("Bloomberg", "https://feeds.bloomberg.com/economics/news.rss"),
    ("Investing.com", "https://www.investing.com/rss/news_11.rss"),
    ("Investing.com", "https://www.investing.com/rss/news_1.rss"),
    ("Investing.com", "https://www.investing.com/rss/news_25.rss"),
    ("OilPrice", "https://oilprice.com/rss/main"),
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
]


def fetch(url, timeout=18):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def strip(x):
    if not x:
        return ""
    x = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", x, flags=re.S)
    x = re.sub(r"<[^>]+>", " ", x)
    return re.sub(r"\s+", " ", html.unescape(x)).strip()


def _abs(u, base):
    try:
        return urllib.parse.urljoin(base, html.unescape(u))
    except Exception:
        return u


def _extract_rss_html_paras(raw_html):
    if not raw_html:
        return []
    raw_html = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", raw_html, flags=re.S)
    raw_html = html.unescape(raw_html)
    paras, seen = [], set()
    for p in re.findall(r"(?is)<p[^>]*>(.*?)</p>", raw_html):
        t = strip(p)
        if len(t) >= 45 and t not in seen:
            seen.add(t)
            paras.append(t)
    if not paras:
        t = strip(raw_html)
        if len(t) >= 45:
            paras.append(t)
    return paras[:20]


def _extract_rss_images(block, base_url):
    imgs = []
    for pat in (
        r'<media:content[^>]+url=["\']([^"\']+)["\']',
        r'<media:thumbnail[^>]+url=["\']([^"\']+)["\']',
        r'<enclosure[^>]+url=["\']([^"\']+)["\']',
        r'<img[^>]+src=["\']([^"\']+)["\']',
    ):
        for u in re.findall(pat, block, re.I):
            u2 = _abs(u, base_url)
            if any(k in u2.lower() for k in ("logo", "avatar", "icon", "pixel", "1x1")):
                continue
            if u2.startswith("http") and u2 not in imgs:
                imgs.append(u2)
    return imgs[:3]


def parse(xml, source):
    out = []
    for block in re.findall(r"<item[\s>].*?</item>", xml, re.S) + re.findall(r"<entry[\s>].*?</entry>", xml, re.S):
        def tag_raw(name):
            m = re.search(r"<%s(?:\s[^>]*)?>(.*?)</%s>" % (re.escape(name), re.escape(name)), block, re.S | re.I)
            return m.group(1) if m else ""

        title = strip(tag_raw("title"))
        if not title:
            continue
        link = strip(tag_raw("link"))
        if not link:
            m = re.search(r'<link[^>]*href="([^"]+)"', block)
            link = m.group(1) if m else ""
        date = strip(tag_raw("pubDate") or tag_raw("published") or tag_raw("updated"))
        ts = None
        for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z", "%Y-%m-%dT%H:%M:%S%z",
                    "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                ts = dt.datetime.strptime(date.strip(), fmt)
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=dt.timezone.utc)
                break
            except Exception:
                continue

        desc_raw = tag_raw("description") or tag_raw("summary")
        enc_raw = tag_raw("content:encoded") or tag_raw("content")
        summary = strip(desc_raw)
        if summary and (summary == title or len(summary) < 35):
            summary = ""
        rss_paras = _extract_rss_html_paras(enc_raw)
        rss_imgs = _extract_rss_images(block + " " + enc_raw + " " + desc_raw, link)

        rec = {
            "title": title,
            "url": link,
            "source": source,
            "ts": int(ts.timestamp()) if ts else None,
        }
        if summary:
            rec["summary"] = summary[:600]
        if rss_paras:
            rec["body"] = rss_paras
        if rss_imgs:
            rec["image"] = rss_imgs[0]
            if len(rss_imgs) > 1:
                rec["images"] = rss_imgs
        out.append(rec)
    return out


def extract_article(url):
    """Return (paragraphs, images, meta_desc). Never raises."""
    if not url or not url.startswith("http"):
        return [], [], ""
    try:
        page = fetch(url, timeout=14)
    except Exception as e:
        print("body fail", str(e)[:50])
        return [], [], ""
    if not page or len(page) < 400:
        return [], [], ""
    images = []
    for mpat in (
        r'<meta[^>]+(?:property|name)=["\']og:image["\'][^>]+content=["\']([^"\']+)',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']og:image["\']',
        r'<meta[^>]+(?:property|name)=["\']twitter:image["\'][^>]+content=["\']([^"\']+)',
    ):
        m = re.search(mpat, page, re.I)
        if m:
            u = _abs(m.group(1), url)
            if u.startswith("http") and u not in images and "logo" not in u.lower():
                images.append(u)
                break
    meta_desc = ""
    md = re.search(r'<meta[^>]+(?:property|name)=["\'](?:og:description|description)["\'][^>]+content=["\']([^"\']+)', page, re.I)
    if not md:
        md = re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:og:description|description)["\']', page, re.I)
    if md:
        meta_desc = strip(md.group(1))[:600]

    clean = re.sub(r'(?is)<(script|style|noscript|svg|iframe|form|nav|footer|aside)[^>]*>.*?</\1>', ' ', page)
    seg = clean
    in_article = False
    for pat in (
        r'(?is)<article[^>]*>(.*?)</article>',
        r'(?is)<div[^>]+class=["\'][^"\']*(?:entry-content|post-content|article-body|story-body|ArticleBody|wysiwyg)[^"\']*["\'][^>]*>(.*?)</div>',
    ):
        mm = re.search(pat, clean)
        if mm and len(mm.group(1)) > 500:
            seg = mm.group(1)
            in_article = True
            break
    paras, seen = [], set()
    for raw in re.findall(r'(?is)<p[^>]*>(.*?)</p>', seg):
        t = re.sub(r'\s+', ' ', strip(raw)).strip()
        if len(t) < 50 or t in seen:
            continue
        if any(bad in t.lower() for bad in ("cookie", "subscribe", "sign up for", "all rights reserved", "جميع الحقوق محفوظة")):
            continue
        seen.add(t)
        paras.append(t)
        if len(paras) >= 24 or sum(len(x) for x in paras) > 12000:
            break
    if in_article:
        # Pictures from the article body itself are welcome, one or many. A page that
        # never matched an article container gets no body pictures at all, so a sidebar
        # or a promo tile can never become the story's picture.
        BAD_IMG = ('logo', 'avatar', 'icon', 'emoji', 'sprite', 'advert', 'ads/', 'adserver',
                   'doubleclick', 'sponsor', 'banner', 'promo', 'thumb', 'pixel', '1x1', 'placeholder')
        for m in re.finditer(r'(?is)<img([^>]+)>', seg):
            tag = m.group(1)
            src = re.search(r'(?:data-src|src)=["\']([^"\']+)', tag)
            if not src:
                continue
            u = _abs(src.group(1), url)
            if not re.search(r'\.(jpe?g|png|webp)', u, re.I) or not u.startswith("http"):
                continue
            if any(b in u.lower() for b in BAD_IMG):
                continue
            wm = re.search(r'width=["\']?(\d+)', tag)
            hm = re.search(r'height=["\']?(\d+)', tag)
            if wm and int(wm.group(1)) < 200:
                continue
            if hm and int(hm.group(1)) < 150:
                continue
            if u not in images:
                images.append(u)
            if len(images) >= 5:
                break
    return paras, images[:5], meta_desc


STATS = []                       # per-feed counts for this run
SRC_LOG = "data/news_sources.json"
SRC_STATE = "data/news_sources_state.json"


def build(feeds, cap=40, tab="eg"):
    seen, items = set(), []
    for source, url in feeds:
        if "mubasher.info/api/" in url:
            continue
        try:
            got = parse(fetch(url), source)
            print(source, len(got))
            for g in got:
                g["_feed"] = url
            items.extend(got)
            STATS.append({"tab": tab, "source": source, "url": url, "fetched": len(got), "error": ""})
        except Exception as e:
            print("fail", source, str(e)[:60])
            STATS.append({"tab": tab, "source": source, "url": url, "fetched": 0, "error": str(e)[:90]})
    # Prefer rich feeds over stub-only Google News when sorting/capping
    out, per = [], {}
    for it in sorted(items, key=lambda x: ((0 if x.get("source") == "Google News" else 1), x.get("ts") or 0), reverse=True):
        key = re.sub(r"[^\w\u0600-\u06FF]+", " ", it["title"].lower()).strip()[:80]
        if key in seen:
            continue
        lim = 6 if it["source"] == "Google News" else 10
        if per.get(it["source"], 0) >= lim:
            continue
        seen.add(key)
        per[it["source"]] = per.get(it["source"], 0) + 1
        out.append(it)
        if len(out) >= cap:
            break
    out.sort(key=lambda x: x.get("ts") or 0, reverse=True)
    kept = {}
    for it in out:
        k = (it["source"], it.get("_feed") or "")
        kept[k] = kept.get(k, 0) + 1
    for st in STATS:
        if st["tab"] == tab:
            st["kept"] = kept.get((st["source"], st["url"]), 0)
    for it in out:
        it.pop("_feed", None)
    return out


def write_source_log():
    """Per-source log: fetched vs kept, and a feed that returns zero for a full day is
    flagged as useless. Nothing is removed from the feed list automatically."""
    now = dt.datetime.now(dt.timezone.utc)
    try:
        state = json.load(open(SRC_STATE, encoding="utf-8"))
    except Exception:
        state = {}
    rows = []
    for st in STATS:
        key = st["source"] + "|" + st["url"]
        s0 = state.get(key) or {}
        if st["fetched"] > 0:
            s0["first_zero_at"] = None
        elif not s0.get("first_zero_at"):
            s0["first_zero_at"] = now.isoformat(timespec="seconds")
        zero_h = 0.0
        if s0.get("first_zero_at"):
            try:
                zero_h = round((now - dt.datetime.fromisoformat(s0["first_zero_at"])).total_seconds() / 3600, 1)
            except Exception:
                zero_h = 0.0
        status = "ok" if st["fetched"] else ("مصدر مش مفيد" if zero_h >= 24 else "صفر مؤقت")
        s0.update({"last_run": now.isoformat(timespec="seconds"), "last_fetched": st["fetched"],
                   "kept": st.get("kept", 0), "zero_hours": zero_h, "status": status})
        state[key] = s0
        rows.append({"tab": st["tab"], "source": st["source"], "url": st["url"],
                     "fetched": st["fetched"], "kept": st.get("kept", 0),
                     "error": st.get("error", ""), "zero_hours": zero_h, "status": status})
    json.dump(state, open(SRC_STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump({"updated": int(now.timestamp()), "sources": rows},
              open(SRC_LOG, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("SOURCE LOG", json.dumps([[r["source"], r["fetched"], r["kept"], r["status"]] for r in rows], ensure_ascii=False))


SRC_AR = {
    "CNBC": "سي إن بي سي", "Investing.com": "إنفستنج.كوم", "Al Jazeera": "الجزيرة",
    "MarketWatch": "ماركت ووتش", "Bloomberg": "بلومبرج", "OilPrice": "أويل برايس",
    "Federal Reserve": "الاحتياطي الفيدرالي", "Reuters": "رويترز",
    "Google News": "جوجل نيوز", "amwalalghad.com": "أموال الغد", "hapijournal.com": "حابي",
    "alborsaanews.com": "البورصة", "enterpriseam.com": "إنتربرايز",
}
CACHE = "data/news_ar_cache.json"
try:
    cache = json.load(open(CACHE, encoding="utf-8"))
except Exception:
    cache = {}


def _get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=16) as r:
        return r.read().decode("utf-8", "ignore")


def translate(text):
    if not text or not re.search(r"[A-Za-z]", text):
        return text
    key = text[:450]
    if key in cache and cache[key]:
        return cache[key]
    q = urllib.parse.quote(text[:900])
    try:
        j = json.loads(_get("https://translate.googleapis.com/translate_a/single?client=gtx&sl=en&tl=ar&dt=t&q=" + q))
        out = "".join(seg[0] for seg in j[0] if seg and seg[0]).strip()
        if out:
            cache[key] = out
            return out
    except Exception as e:
        print("gtx fail", str(e)[:50])
    try:
        j = json.loads(_get("https://api.mymemory.translated.net/get?q=" + q + "&langpair=en|ar"))
        out = ((j.get("responseData") or {}).get("translatedText") or "").strip()
        if out and "MYMEMORY WARNING" not in out:
            cache[key] = out
            return out
    except Exception as e:
        print("mymemory fail", str(e)[:50])
    return None


def eg_source(it):
    s = it.get("source") or ""
    if s == "Google News":
        m = re.match(r"^(.*)\s-\s([^-]{3,60})$", it.get("title") or "")
        if m:
            return m.group(2).strip()
    return SRC_AR.get(s, s)


def enrich_articles(items, max_n=35):
    for it in items[:max_n]:
        if it.get("source") == "Google News":
            continue
        need_body = not (it.get("body") and len(it["body"]) >= 2)
        need_img = not it.get("image")
        if not need_body and not need_img:
            continue
        paras, imgs, mdesc = extract_article(it.get("url") or "")
        if paras and need_body:
            it["body"] = paras
        if mdesc and not it.get("summary"):
            it["summary"] = mdesc
        if imgs and need_img:
            it["image"] = imgs[0]
            if len(imgs) > 1:
                it["images"] = imgs[1:5]
        print("enriched", it.get("source"), "body", len(it.get("body") or []), "img", bool(it.get("image")), (it.get("title") or "")[:36])


def arabise(items, global_tab):
    for it in items:
        title = it.get("title") or ""
        if global_tab and re.search(r"[A-Za-z]", title):
            it["title_ar"] = translate(title)
            if it.get("summary"):
                tr_s = translate(it["summary"][:500])
                if tr_s:
                    it["summary_ar"] = tr_s
            if it.get("body"):
                # Translate paragraph by paragraph so the Arabic reader gets the whole
                # story: a single 900-char request used to cut it to the first 15%.
                out = []
                for para in it["body"][:12]:
                    para = (para or "").strip()
                    if not para:
                        continue
                    tr_p = translate(para[:900])
                    if tr_p:
                        out.append(tr_p)
                    time.sleep(0.06)
                if out:
                    it["body_ar"] = out
            time.sleep(0.08)
        else:
            it["title_ar"] = title
        it["source_ar"] = (SRC_AR.get(it.get("source") or "", it.get("source") or "")
                           if global_tab else eg_source(it))
    return items


if __name__ == "__main__":
    eg = build(EG, cap=160)   # the Egypt filter in the app keeps about half of these, so a 40 cap left the tab thin
    enrich_articles(eg, max_n=36)
    eg = arabise(eg, False)

    gl = build(GL, cap=75, tab="global")   # 3x the 25-item cap, the app view filters down to 25
    enrich_articles(gl, max_n=28)
    gl = arabise(gl, True)
    write_source_log()

    if len(cache) > 2500:
        cache = dict(list(cache.items())[-2500:])
    json.dump(cache, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    data = {"updated": int(dt.datetime.now(dt.timezone.utc).timestamp()), "eg": eg, "global": gl}
    json.dump(data, open("data/news.json", "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("DONE eg:", len(eg), "body:", sum(1 for x in eg if x.get("body") or x.get("summary")),
          "img:", sum(1 for x in eg if x.get("image")),
          "| gl:", len(gl), "body:", sum(1 for x in gl if x.get("body") or x.get("summary")),
          "img:", sum(1 for x in gl if x.get("image")))

    # The official EGX close report (trades + investor split) and the fundamentals are
    # separate scrapers that nothing scheduled. Running them here means every refresh
    # that rebuilds news.json also refreshes those two files, so a new session date
    # never leaves overview.json with trades/investors = null.
    import subprocess, sys, os
    for script in ("tools/fetch_market_overview.py", "tools/fetch_fundamentals.py"):
        if not os.path.exists(script):
            continue
        try:
            subprocess.run([sys.executable, script], check=False, timeout=900)
        except Exception as e:
            print("post-news fetch skipped:", script, e)
